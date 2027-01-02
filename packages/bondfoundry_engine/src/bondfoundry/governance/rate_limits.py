"""Per-actor + per-tenant rate / cost caps (AIR-OP-7, AIR-OP-19).

Token-bucket per ``(actor_id, tool, window)`` plus a daily cost cap
per ``(tenant_id, day)``. In-process implementation suitable for
single-worker deploys; Postgres-backed adapter lands later for HA.

Breaches emit a ``RATE_LIMIT_EXCEEDED`` audit row + a ``RateLimitExceeded``
exception that the MCP gate translates into HTTP 429.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from decimal import Decimal


class RateLimitExceeded(Exception):
    """Raised when a token bucket has insufficient capacity."""

    def __init__(self, *, actor_id: str, tool: str, retry_after: float):
        super().__init__(
            f"rate limit exceeded for actor={actor_id!r} tool={tool!r}; "
            f"retry after {retry_after:.1f}s"
        )
        self.actor_id = actor_id
        self.tool = tool
        self.retry_after = retry_after


@dataclass
class TokenBucket:
    """Classic token bucket. Thread-safe."""

    capacity: float
    refill_per_second: float
    _tokens: float = field(init=False)
    _last_refill: float = field(init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)

    def __post_init__(self) -> None:
        self._tokens = self.capacity
        self._last_refill = time.time()

    def try_consume(self, amount: float = 1.0) -> bool:
        with self._lock:
            self._refill()
            if self._tokens >= amount:
                self._tokens -= amount
                return True
            return False

    def consume_or_raise(self, *, actor_id: str, tool: str, amount: float = 1.0) -> None:
        if self.try_consume(amount):
            return
        deficit = amount - self._tokens
        retry_after = deficit / max(self.refill_per_second, 1e-9)
        raise RateLimitExceeded(actor_id=actor_id, tool=tool, retry_after=retry_after)

    def _refill(self) -> None:
        now = time.time()
        elapsed = now - self._last_refill
        self._tokens = min(self.capacity, self._tokens + elapsed * self.refill_per_second)
        self._last_refill = now


@dataclass
class DailyCostLedger:
    """Per-tenant cumulative cost cap in USD."""

    cap_usd: Decimal
    _by_tenant_day: dict[tuple[str, str], Decimal] = field(default_factory=dict, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)

    def record(self, *, tenant_id: str, cost_usd: Decimal, day: str | None = None) -> bool:
        if not cost_usd.is_finite() or cost_usd < 0:
            raise ValueError("cost_usd must be a finite, non-negative amount")
        day = day or time.strftime("%Y-%m-%d", time.gmtime())
        key = (tenant_id, day)
        with self._lock:
            current = self._by_tenant_day.get(key, Decimal("0")) + cost_usd
            if current > self.cap_usd:
                return False
            self._by_tenant_day[key] = current
            return True

    def peek(self, *, tenant_id: str, day: str | None = None) -> Decimal:
        day = day or time.strftime("%Y-%m-%d", time.gmtime())
        with self._lock:
            return self._by_tenant_day.get((tenant_id, day), Decimal("0"))

    def reset(self) -> None:
        with self._lock:
            self._by_tenant_day.clear()


_default_cost_ledger = DailyCostLedger(cap_usd=Decimal("50"))


def default_cost_ledger() -> DailyCostLedger:
    return _default_cost_ledger


__all__ = [
    "DailyCostLedger",
    "RateLimitExceeded",
    "TokenBucket",
    "default_cost_ledger",
]
