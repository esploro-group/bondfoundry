"""The session-aggregate ledger is shared through the database.

Two store instances on one database stand in for two API replicas (or one
replica before and after a restart). The Postgres tests run against the
scratch database DATABASE_URL names (CI provides one) and skip without it;
the SQLite and selection tests always run.
"""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from bondfoundry.models.policy_ledger import PolicyLedgerEntry
from bondfoundry.policy_ledger import (
    SqlLedgerStore,
    build_ledger_store,
    sync_database_url,
)
from bondfoundry_policy import SessionAggregateLedger
from bondfoundry_policy.thresholds import InMemoryLedgerStore, LedgerKey
from sqlalchemy import create_engine, insert

needs_postgres = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"), reason="needs DATABASE_URL pointing at a scratch Postgres"
)


def _key() -> LedgerKey:
    suffix = uuid.uuid4().hex[:12]
    return LedgerKey(actor_id=f"llm:ledger-{suffix}", portfolio_id=f"ledger-{suffix}:book")


@pytest.fixture
def pg_url(migrated_api_url: str) -> str:
    return migrated_api_url


@pytest.fixture
def two_replicas(pg_url: str) -> Iterator[tuple[SqlLedgerStore, SqlLedgerStore]]:
    a, b = SqlLedgerStore(pg_url), SqlLedgerStore(pg_url)
    try:
        yield a, b
    finally:
        a.dispose()
        b.dispose()


@needs_postgres
def test_two_replicas_see_the_same_aggregate(
    two_replicas: tuple[SqlLedgerStore, SqlLedgerStore],
) -> None:
    a, b = two_replicas
    key = _key()
    threshold = Decimal("1000000")
    replica_a = SessionAggregateLedger(store=a)
    replica_b = SessionAggregateLedger(store=b)

    over, total = replica_a.contribute_and_check(
        actor_id=key.actor_id,
        portfolio_id=key.portfolio_id,
        notional_usd=Decimal("600000"),
        threshold_usd=threshold,
    )
    assert (over, total) == (False, Decimal("600000"))
    # The second half of the order lands on the other replica.
    over, total = replica_b.contribute_and_check(
        actor_id=key.actor_id,
        portfolio_id=key.portfolio_id,
        notional_usd=Decimal("600000"),
        threshold_usd=threshold,
    )
    assert (over, total) == (True, Decimal("1200000"))
    assert replica_a.peek(actor_id=key.actor_id, portfolio_id=key.portfolio_id) == Decimal(
        "1200000"
    )


@needs_postgres
def test_concurrent_increments_do_not_lose_updates(
    two_replicas: tuple[SqlLedgerStore, SqlLedgerStore],
) -> None:
    """40 concurrent $100K contributions over two replicas: no lost or merged reads."""
    a, b = two_replicas
    key = _key()
    ledgers = [SessionAggregateLedger(store=a), SessionAggregateLedger(store=b)]
    threshold = Decimal("1000000")

    def contribute(i: int) -> tuple[bool, Decimal]:
        return ledgers[i % 2].contribute_and_check(
            actor_id=key.actor_id,
            portfolio_id=key.portfolio_id,
            notional_usd=Decimal("100000"),
            threshold_usd=threshold,
        )

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(contribute, range(40)))

    totals = sorted(total for _, total in results)
    # Each call saw a distinct running total, so the add and the read were atomic.
    assert totals == [Decimal("100000") * n for n in range(1, 41)]
    # Exactly the calls after the tenth crossed the $1M bar.
    assert sum(1 for over, _ in results if over) == 30
    assert a.window_sum(key, 86400) == Decimal("4000000")


@needs_postgres
def test_aggregate_survives_a_restart(pg_url: str) -> None:
    key = _key()
    before = SqlLedgerStore(pg_url)
    SessionAggregateLedger(store=before).contribute_and_check(
        actor_id=key.actor_id,
        portfolio_id=key.portfolio_id,
        notional_usd=Decimal("900000"),
        threshold_usd=Decimal("1000000"),
    )
    before.dispose()

    after = SqlLedgerStore(pg_url)
    try:
        over, total = SessionAggregateLedger(store=after).contribute_and_check(
            actor_id=key.actor_id,
            portfolio_id=key.portfolio_id,
            notional_usd=Decimal("200000"),
            threshold_usd=Decimal("1000000"),
        )
        assert (over, total) == (True, Decimal("1100000"))
    finally:
        after.dispose()


@needs_postgres
def test_entries_outside_the_window_do_not_count_and_clear_is_per_key(pg_url: str) -> None:
    key, other = _key(), _key()
    store = SqlLedgerStore(pg_url)
    try:
        with store.engine.begin() as conn:
            conn.execute(
                insert(PolicyLedgerEntry.__table__).values(
                    actor_id=key.actor_id,
                    portfolio_id=key.portfolio_id,
                    notional_usd=Decimal("5000000"),
                    created_at=datetime.now(UTC) - timedelta(days=2),
                )
            )
        assert store.add_and_sum(key, Decimal("1"), 86400) == Decimal("1")
        store.add(other, Decimal("7"))
        store.clear(key)
        assert store.window_sum(key, 86400) == Decimal("0")
        assert store.window_sum(other, 86400) == Decimal("7")
    finally:
        store.dispose()


def test_sqlite_store_shares_totals_between_instances(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'ledger.db'}"
    engine = create_engine(url)
    PolicyLedgerEntry.__table__.create(engine)
    engine.dispose()

    key = _key()
    a, b = SqlLedgerStore(url), SqlLedgerStore(url)
    try:
        assert a.add_and_sum(key, Decimal("250000.5"), 60) == Decimal("250000.5")
        assert b.add_and_sum(key, Decimal("100000"), 60) == Decimal("350000.5")
        assert a.window_sum(key, 60) == Decimal("350000.5")
        b.clear()
        assert a.window_sum(key, 60) == Decimal("0")
    finally:
        a.dispose()
        b.dispose()


def test_sync_database_url() -> None:
    assert (
        sync_database_url("postgresql+asyncpg://u:p@h:5432/db")
        == "postgresql+psycopg2://u:p@h:5432/db"
    )
    assert sync_database_url("postgresql://u:p@h/db") == "postgresql://u:p@h/db"
    assert sync_database_url("sqlite+aiosqlite:///x.db") == "sqlite:///x.db"


def test_database_store_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BONDFOUNDRY_LEDGER_STORE", raising=False)
    assert isinstance(build_ledger_store(), SqlLedgerStore)
    monkeypatch.setenv("BONDFOUNDRY_LEDGER_STORE", "database")
    assert isinstance(build_ledger_store(), SqlLedgerStore)


def test_memory_store_only_when_asked_and_warns_with_workers(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("BONDFOUNDRY_LEDGER_STORE", "memory")
    monkeypatch.setenv("WEB_CONCURRENCY", "4")
    # Alembic's fileConfig (run by the migration fixture) disables existing loggers.
    monkeypatch.setattr(logging.getLogger("bondfoundry.policy_ledger"), "disabled", False)
    with caplog.at_level(logging.WARNING, logger="bondfoundry.policy_ledger"):
        store = build_ledger_store()
    assert isinstance(store, InMemoryLedgerStore)
    assert any("4 workers" in r.getMessage() for r in caplog.records)


def test_unknown_store_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BONDFOUNDRY_LEDGER_STORE", "redis")
    with pytest.raises(ValueError, match="BONDFOUNDRY_LEDGER_STORE"):
        build_ledger_store()
