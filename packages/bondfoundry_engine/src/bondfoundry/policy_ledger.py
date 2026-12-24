"""Database-backed session-aggregate ledger shared by every engine process.

The policy gate adds each T2 call's notional to a per-(actor, portfolio)
running total over a rolling window (``bondfoundry_policy.thresholds``), so an
order split into many small calls still reaches the approval threshold. The
policy package's ``InMemoryLedgerStore`` keeps that total in one process. The
reference deployment runs several API replicas, and a restart empties memory,
so the engine keeps the entries in its database instead.

:class:`SqlLedgerStore` writes one row per contribution to
``policy_ledger_entries`` (migration ``013_policy_ledger``) and sums the
window with the database clock. ``add_and_sum`` inserts and sums inside one
transaction that first takes a Postgres transaction-level advisory lock on the
(actor, portfolio) key, so concurrent calls on any replica serialise and each
sees every contribution committed before it.

Store selection (``BONDFOUNDRY_LEDGER_STORE``):

- ``database`` or unset (default): :class:`SqlLedgerStore` on ``DATABASE_URL``.
  The governed tools already need that database for the audit log.
- ``memory``: the in-process store, for explicit single-process dev use only.
  A warning is logged at startup when it is combined with more than one worker
  (``WEB_CONCURRENCY``) or a non-dev environment.
"""

from __future__ import annotations

import logging
import os
import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from bondfoundry_policy.thresholds import (
    InMemoryLedgerStore,
    LedgerKey,
    LedgerStore,
    SessionAggregateLedger,
    set_default_ledger,
)
from sqlalchemy import Engine, Table, create_engine, delete, func, insert, select, text
from sqlalchemy.engine import Connection

from .config import Settings, get_settings
from .models.policy_ledger import PolicyLedgerEntry

logger = logging.getLogger("bondfoundry.policy_ledger")

_TABLE: Table = PolicyLedgerEntry.__table__  # type: ignore[assignment]
_LOCK_NAMESPACE = "bondfoundry:policy-ledger"

LEDGER_STORE_ENV = "BONDFOUNDRY_LEDGER_STORE"


def sync_database_url(url: str) -> str:
    """The synchronous-driver form of the engine's (usually asyncpg) database URL."""
    if url.startswith("postgresql+asyncpg://"):
        return "postgresql+psycopg2://" + url.removeprefix("postgresql+asyncpg://")
    if url.startswith("sqlite+aiosqlite://"):
        return "sqlite://" + url.removeprefix("sqlite+aiosqlite://")
    return url


class SqlLedgerStore:
    """``LedgerStore`` on a SQLAlchemy database, shared by every process that uses it.

    Synchronous because the policy gate is a synchronous function; the engine
    runs the gate in a worker thread so these calls do not block the event loop.
    """

    def __init__(self, url_or_engine: str | Engine) -> None:
        self._url = url_or_engine if isinstance(url_or_engine, str) else None
        self._engine: Engine | None = None if isinstance(url_or_engine, str) else url_or_engine
        self._engine_lock = threading.Lock()

    @property
    def engine(self) -> Engine:
        if self._engine is None:
            with self._engine_lock:
                if self._engine is None:
                    assert self._url is not None
                    url = sync_database_url(self._url)
                    kwargs: dict[str, Any] = {"pool_pre_ping": True}
                    if not url.startswith("sqlite"):
                        kwargs.update(pool_size=2, max_overflow=8)
                    self._engine = create_engine(url, **kwargs)
        return self._engine

    def dispose(self) -> None:
        if self._engine is not None:
            self._engine.dispose()

    # ---- LedgerStore ------------------------------------------------

    def add(self, key: LedgerKey, notional_usd: Decimal) -> None:
        with self.engine.begin() as conn:
            self._lock(conn, key)
            self._insert(conn, key, notional_usd, self._now(conn))

    def window_sum(self, key: LedgerKey, window_seconds: float) -> Decimal:
        with self.engine.begin() as conn:
            return self._sum(conn, key, self._now(conn) - timedelta(seconds=window_seconds))

    def add_and_sum(self, key: LedgerKey, notional_usd: Decimal, window_seconds: float) -> Decimal:
        with self.engine.begin() as conn:
            self._lock(conn, key)
            now = self._now(conn)
            cutoff = now - timedelta(seconds=window_seconds)
            # Entries older than the window can never count again; drop them.
            conn.execute(delete(_TABLE).where(*self._match(key), _TABLE.c.created_at < cutoff))
            self._insert(conn, key, notional_usd, now)
            return self._sum(conn, key, cutoff)

    def clear(self, key: LedgerKey | None = None) -> None:
        with self.engine.begin() as conn:
            if key is None:
                conn.execute(delete(_TABLE))
            else:
                self._lock(conn, key)
                conn.execute(delete(_TABLE).where(*self._match(key)))

    # ---- internals --------------------------------------------------

    @staticmethod
    def _match(key: LedgerKey) -> tuple[Any, Any]:
        return (_TABLE.c.actor_id == key.actor_id, _TABLE.c.portfolio_id == key.portfolio_id)

    @staticmethod
    def _is_postgres(conn: Connection) -> bool:
        return conn.dialect.name == "postgresql"

    def _lock(self, conn: Connection, key: LedgerKey) -> None:
        """Serialise writers on one key until this transaction ends (Postgres)."""
        if self._is_postgres(conn):
            conn.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                {"k": f"{_LOCK_NAMESPACE}\x1f{key.actor_id}\x1f{key.portfolio_id}"},
            )

    def _now(self, conn: Connection) -> datetime:
        """The database clock, so every replica measures the window the same way."""
        if self._is_postgres(conn):
            now: datetime = conn.execute(select(func.now())).scalar_one()
            return now
        return datetime.now(UTC)

    @staticmethod
    def _insert(conn: Connection, key: LedgerKey, notional_usd: Decimal, now: datetime) -> None:
        conn.execute(
            insert(_TABLE).values(
                actor_id=key.actor_id,
                portfolio_id=key.portfolio_id,
                notional_usd=notional_usd,
                created_at=now,
            )
        )

    def _sum(self, conn: Connection, key: LedgerKey, cutoff: datetime) -> Decimal:
        total = conn.execute(
            select(func.coalesce(func.sum(_TABLE.c.notional_usd), 0)).where(
                *self._match(key), _TABLE.c.created_at >= cutoff
            )
        ).scalar_one()
        return Decimal(str(total))


def _workers() -> int:
    try:
        return int(os.environ.get("WEB_CONCURRENCY", "1"))
    except ValueError:
        return 1


def build_ledger_store(settings: Settings | None = None) -> LedgerStore:
    """Pick the ledger store from ``BONDFOUNDRY_LEDGER_STORE`` and log the choice."""
    settings = settings or get_settings()
    choice = os.environ.get(LEDGER_STORE_ENV, "database").strip().lower() or "database"
    if choice == "memory":
        workers = _workers()
        if workers > 1:
            logger.warning(
                "Policy ledger is in-memory (%s=memory) with %d workers: each worker keeps "
                "its own running totals, so an order split across workers is not added up. "
                "Unset %s to use the database ledger.",
                LEDGER_STORE_ENV,
                workers,
                LEDGER_STORE_ENV,
            )
        if settings.environment != "dev":
            logger.warning(
                "Policy ledger is in-memory (%s=memory) in environment %r: running totals "
                "are not shared between replicas and are lost on restart.",
                LEDGER_STORE_ENV,
                settings.environment,
            )
        else:
            logger.info("Policy ledger: in-memory (single-process dev mode)")
        return InMemoryLedgerStore()
    if choice != "database":
        raise ValueError(f"{LEDGER_STORE_ENV} must be 'database' or 'memory', not {choice!r}")
    logger.info("Policy ledger: database (policy_ledger_entries)")
    return SqlLedgerStore(settings.database_url.get_secret_value())


_ledger: SessionAggregateLedger | None = None
_ledger_lock = threading.Lock()


def default_ledger() -> SessionAggregateLedger:
    """The engine's ledger: built on first use, then shared by the REST and MCP gates."""
    global _ledger
    if _ledger is None:
        with _ledger_lock:
            if _ledger is None:
                ledger = SessionAggregateLedger(store=build_ledger_store())
                set_default_ledger(ledger)
                _ledger = ledger
    return _ledger


def reset_default_ledger() -> None:
    """Forget the cached ledger so the next call re-reads the settings (tests)."""
    global _ledger
    with _ledger_lock:
        _ledger = None


__all__ = [
    "LEDGER_STORE_ENV",
    "SqlLedgerStore",
    "build_ledger_store",
    "default_ledger",
    "reset_default_ledger",
    "sync_database_url",
]
