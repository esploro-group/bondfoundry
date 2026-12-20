"""Session-aggregate materiality ledger.

The gate's per-call materiality check is bypassable by splitting a
trade across many sub-threshold calls. ``upload_trades_csv`` was the
obvious offender — bulk-load 10 × $200K rows under a $1M materiality
and you never crossed the bar on any single check.

This ledger tracks per-actor + per-portfolio cumulative notional inside
a rolling window. The gate compares ``ledger.sum(window) + this_call``
against the effective threshold; once the running total crosses, the
gate routes to HITL regardless of any single call's size.

Implementation notes:

- The ledger lives in-process for now (a dict keyed by (actor_id, portfolio_id)).
  A multi-process deployment writes through to Postgres via the engine
  (deferred to Phase D; the in-process ledger is correct for single-worker
  deploys and for tests). The `SessionAggregateLedger` interface lets the
  engine swap in a Postgres-backed implementation without touching the gate.
- Entries older than ``window`` are evicted on access; the data structure
  is intentionally simple (deque per key) since the cardinality is small
  (one entry per actor-portfolio pair).
- Concurrency: callers wrap the contribute/check pair in an ``asyncio.Lock``
  per (actor, portfolio) where atomic-ish behaviour matters. The dict
  operations themselves are atomic in CPython.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol


@dataclass(frozen=True)
class LedgerKey:
    actor_id: str
    portfolio_id: str


@dataclass
class LedgerEntry:
    ts: float  # epoch seconds
    notional_usd: Decimal


class LedgerStore(Protocol):
    """Abstract interface so engine can substitute a Postgres-backed ledger."""

    def add(self, key: LedgerKey, notional_usd: Decimal) -> None: ...
    def window_sum(self, key: LedgerKey, window_seconds: float) -> Decimal: ...
    def clear(self, key: LedgerKey | None = None) -> None: ...


class InMemoryLedgerStore:
    """Default in-process ledger. Good for single-worker deploys + tests."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[LedgerKey, deque[LedgerEntry]] = {}

    def add(self, key: LedgerKey, notional_usd: Decimal) -> None:
        with self._lock:
            self._entries.setdefault(key, deque()).append(
                LedgerEntry(ts=time.time(), notional_usd=notional_usd)
            )

    def window_sum(self, key: LedgerKey, window_seconds: float) -> Decimal:
        cutoff = time.time() - window_seconds
        with self._lock:
            entries = self._entries.get(key)
            if not entries:
                return Decimal("0")
            # Evict expired entries from the left.
            while entries and entries[0].ts < cutoff:
                entries.popleft()
            return sum((e.notional_usd for e in entries), Decimal("0"))

    def clear(self, key: LedgerKey | None = None) -> None:
        with self._lock:
            if key is None:
                self._entries.clear()
            else:
                self._entries.pop(key, None)


@dataclass
class SessionAggregateLedger:
    """Adapter the gate uses; wraps a ``LedgerStore`` with a default window.

    The window defaults to 24 hours (86400 s) — long enough that a desk
    splitting a single trade can't outrun it within a session, short
    enough that the materiality bar resets daily.
    """

    store: LedgerStore = field(default_factory=InMemoryLedgerStore)
    window_seconds: float = 86400.0

    def contribute_and_check(
        self,
        *,
        actor_id: str,
        portfolio_id: str,
        notional_usd: Decimal,
        threshold_usd: Decimal,
    ) -> tuple[bool, Decimal]:
        """Add ``notional_usd`` to the ledger; return (over_threshold, running_total).

        The gate calls this for every T2 contribution. When the running
        total in the window crosses ``threshold_usd`` the gate routes
        to HITL — even if the single-call notional was below.
        """
        key = LedgerKey(actor_id=actor_id, portfolio_id=portfolio_id)
        self.store.add(key, notional_usd)
        running = self.store.window_sum(key, self.window_seconds)
        return running > threshold_usd, running

    def peek(self, *, actor_id: str, portfolio_id: str) -> Decimal:
        """Read-only: what's the current running total in the window?"""
        return self.store.window_sum(
            LedgerKey(actor_id=actor_id, portfolio_id=portfolio_id),
            self.window_seconds,
        )

    def reset(self, *, actor_id: str | None = None, portfolio_id: str | None = None) -> None:
        """Clear one actor/portfolio pair, or the whole ledger when neither is given.

        Raises ``ValueError`` when only one of ``actor_id`` and ``portfolio_id`` is
        given, rather than clearing every other actor's running total.
        """
        if (actor_id is None) != (portfolio_id is None):
            raise ValueError(
                "reset() needs both actor_id and portfolio_id to clear one pair, "
                "or neither to clear the whole ledger"
            )
        if actor_id is not None and portfolio_id is not None:
            self.store.clear(LedgerKey(actor_id=actor_id, portfolio_id=portfolio_id))
        else:
            self.store.clear()


# Module-global singleton so the gate has a stable handle. Tests reset it.
_default_ledger = SessionAggregateLedger()


def default_ledger() -> SessionAggregateLedger:
    return _default_ledger


__all__ = [
    "InMemoryLedgerStore",
    "LedgerEntry",
    "LedgerKey",
    "LedgerStore",
    "SessionAggregateLedger",
    "default_ledger",
]
