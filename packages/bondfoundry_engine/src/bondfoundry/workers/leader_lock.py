"""Postgres advisory-lock leader election for the fastworker control plane.

Run two or more `bondfoundry-control-plane` processes against the
same Postgres; exactly one holds the advisory lock and serves. The
others block on `pg_advisory_lock(0xfa57)` and take over within
seconds of the leader dying.

No new dependency: Postgres advisory locks are session-scoped, so
when the holder dies (TCP RST or graceful shutdown) the lock is
released and the next contender's `pg_advisory_lock` call returns.
"""

from __future__ import annotations

import logging
import os
import time

logger = logging.getLogger("bondfoundry.workers.leader_lock")

# 0xfa57 — signed 64-bit key, configurable in decimal or hex (0x...).
# Adopters running multiple BondFoundry deployments against the same
# Postgres set BONDFOUNDRY_LEADER_LOCK_KEY to a per-deployment value
# so the leader-election scopes are independent.
DEFAULT_LOCK_KEY = 0xFA57


def _parse_lock_key(raw: str) -> int:
    value = raw.strip()
    error = (
        "BONDFOUNDRY_LEADER_LOCK_KEY must be a signed 64-bit integer "
        f"in decimal or 0x hexadecimal form, got {raw!r}"
    )
    try:
        key = int(value, 16 if value.startswith(("0x", "0X")) else 10)
    except ValueError as exc:
        raise ValueError(error) from exc
    if not -(2**63) <= key < 2**63:
        raise ValueError(error)
    return key


def acquire_leader_lock(database_url: str, key: int | None = None) -> None:
    """Block until this process holds the leader lock.

    Returns when acquired. The caller keeps the returned psycopg2
    connection alive for the lifetime of the leader role — closing it
    releases the lock, which is exactly what we want on shutdown.
    """
    import psycopg2  # local import — only needed in this path

    raw = str(key) if key is not None else os.getenv("BONDFOUNDRY_LEADER_LOCK_KEY")
    lock_key = DEFAULT_LOCK_KEY if raw is None else _parse_lock_key(raw)
    conn = psycopg2.connect(_to_psycopg2_url(database_url))
    conn.autocommit = True
    cur = conn.cursor()
    logger.info("waiting for fastworker leader lock %#x ...", lock_key)
    start = time.monotonic()
    # pg_advisory_lock is blocking by design — server-side condition
    # variables wake every contender when the lock frees.
    cur.execute("SELECT pg_advisory_lock(%s)", (lock_key,))
    elapsed = time.monotonic() - start
    logger.info("acquired fastworker leader lock %#x after %.2fs", lock_key, elapsed)
    # Intentional: we leak the connection. Its session-scoped lock is
    # the leader claim; let process exit clean it up.


def _to_psycopg2_url(database_url: str) -> str:
    """Strip async dialect prefix so psycopg2 can parse the URL."""
    return database_url.replace("postgresql+asyncpg://", "postgresql://")


__all__ = ["DEFAULT_LOCK_KEY", "acquire_leader_lock"]
