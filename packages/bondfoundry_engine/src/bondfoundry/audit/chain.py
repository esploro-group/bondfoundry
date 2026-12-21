"""Tier-3 hash chain for ``audit_events``.

Per-row: ``row_hash = sha256(prev_hash + "|" + canonical_json(row_minus_hashes))``
(the literal ``|`` separator is part of the hashed bytes; the whole
string is encoded as UTF-8 before hashing).
``prev_hash`` is the ``row_hash`` of the immediately preceding row in the
same tenant's chain (id-ordered). The chain begins with the all-zero
hash for tenant ``T``'s first row.

The construction stacks with Postgres ``BEFORE UPDATE`` / ``BEFORE
DELETE`` triggers (migration 004): the triggers stop *application*
tampering; the chain catches *DB-admin* tampering on the next
verification pass.

Audit-chain rules:

- Canonical JSON: sorted keys, separators ``(",", ":")``, Decimals
  rendered as strings, datetimes as ``Z`` ISO. Same shape across
  languages so reviewers can re-derive in any tool.
- ``prev_hash`` is per-tenant, NOT global. A tenant's chain is
  self-contained so an evidence-pack for one tenant doesn't leak rows
  from another.
- The chain head for each tenant is reported by ``verify_chain``; ship
  the head out-of-band (S3 versioned, signed paper log, separate DB)
  to detect a full-chain rewrite by a compromised primary.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import AuditEvent

ZERO_HASH = "0" * 64


_CANONICAL_KEYS = (
    "id",
    "ts",
    "tenant_id",
    "actor_id",
    "actor_kind",
    "portfolio_id",
    "tool",
    "tier",
    "event_type",
    "notional_usd",
    "request_payload",
    "result",
    "rule_text",
    "rule_source",
    "rationale",
    "correlation_id",
    "approval_id",
    "framework_ref",
)


def _serialize(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(UTC)
        return value.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    if hasattr(value, "value"):  # Enum
        return value.value
    return value


def canonical_row_json(row: AuditEvent | dict) -> str:
    """Serialize an AuditEvent into the canonical bytes for hashing."""
    if isinstance(row, AuditEvent):
        data = {k: _serialize(getattr(row, k, None)) for k in _CANONICAL_KEYS}
        policy_sha256 = row.policy_sha256
    else:
        data = {k: _serialize(row.get(k)) for k in _CANONICAL_KEYS}
        policy_sha256 = row.get("policy_sha256")
    if policy_sha256 is not None:
        data["policy_sha256"] = _serialize(policy_sha256)
    return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)


def compute_row_hash(prev_hash: str, row: AuditEvent | dict) -> str:
    base = (prev_hash + "|" + canonical_row_json(row)).encode("utf-8")
    return hashlib.sha256(base).hexdigest()


async def _latest_row_hash(session: AsyncSession, tenant_id: str) -> str:
    stmt = (
        select(AuditEvent.row_hash)
        .where(AuditEvent.tenant_id == tenant_id, AuditEvent.row_hash.isnot(None))
        .order_by(AuditEvent.id.desc())
        .limit(1)
    )
    result = await session.execute(stmt)
    head = result.scalar_one_or_none()
    return head or ZERO_HASH


async def insert_chained(session: AsyncSession, row: AuditEvent) -> None:
    """Insert ``row`` with ``prev_hash`` + ``row_hash`` already stamped.

    ``audit_events`` is append-only (BEFORE UPDATE / DELETE triggers,
    migration 004), so the hashes must be present in the INSERT itself.
    Every hashed field is therefore fixed client-side first: ``ts`` is
    set to the current UTC second, ``notional_usd`` is quantized to the
    column scale (so the value read back hashes identically), and on
    Postgres the ``id`` is drawn from the table sequence under a
    per-tenant transaction advisory lock, so concurrent writers cannot
    fork a tenant's chain.

    On other dialects (SQLite in unit tests, no triggers) the row is
    flushed to obtain its id and the hashes are written afterwards.
    """
    if row.ts is None:
        row.ts = datetime.now(UTC).replace(microsecond=0)
    if row.notional_usd is not None:
        row.notional_usd = Decimal(row.notional_usd).quantize(Decimal("0.0001"))
    if row.framework_ref is None:
        row.framework_ref = {}

    if session.get_bind().dialect.name == "postgresql":
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:tenant))"),
            {"tenant": row.tenant_id},
        )
        if row.id is None:
            next_id = await session.execute(
                text("SELECT nextval(pg_get_serial_sequence('audit_events', 'id'))")
            )
            row.id = int(next_id.scalar_one())
        prev = await _latest_row_hash(session, row.tenant_id)
        row.prev_hash = prev
        row.row_hash = compute_row_hash(prev, row)
        session.add(row)
        await session.flush()
        return

    session.add(row)
    await session.flush()
    prev = await _latest_row_hash(session, row.tenant_id)
    row.prev_hash = prev
    row.row_hash = compute_row_hash(prev, row)
    await session.flush()


@dataclass
class HashChainResult:
    tenant_id: str
    rows: int
    ok: bool
    head_hash: str | None
    first_divergent_id: int | None = None
    first_divergent_field: str | None = None

    def to_dict(self) -> dict:
        return {
            "tenant_id": self.tenant_id,
            "rows": self.rows,
            "ok": self.ok,
            "head_hash": self.head_hash,
            "first_divergent_id": self.first_divergent_id,
            "first_divergent_field": self.first_divergent_field,
        }


async def verify_chain(session: AsyncSession, tenant_id: str) -> HashChainResult:
    """Walk a tenant's chain head-to-tail. O(n) in row count."""
    stmt = select(AuditEvent).where(AuditEvent.tenant_id == tenant_id).order_by(AuditEvent.id.asc())
    result = await session.execute(stmt)
    prev = ZERO_HASH
    count = 0
    last_hash: str | None = None
    for row in result.scalars():
        count += 1
        if row.prev_hash is None or row.row_hash is None:
            # Pre-chain row (legacy); accept + record the position so the
            # operator can backfill.
            continue
        expected = compute_row_hash(prev, row)
        if row.prev_hash != prev:
            return HashChainResult(
                tenant_id=tenant_id,
                rows=count,
                ok=False,
                head_hash=last_hash,
                first_divergent_id=row.id,
                first_divergent_field="prev_hash",
            )
        if expected != row.row_hash:
            return HashChainResult(
                tenant_id=tenant_id,
                rows=count,
                ok=False,
                head_hash=last_hash,
                first_divergent_id=row.id,
                first_divergent_field="row_hash",
            )
        prev = row.row_hash
        last_hash = row.row_hash
    return HashChainResult(tenant_id=tenant_id, rows=count, ok=True, head_hash=last_hash)


async def backfill_chain(session: AsyncSession, tenant_id: str) -> int:
    """Compute prev_hash + row_hash for any chain-less rows of a tenant.

    Returns the number of rows updated. Idempotent — already-chained
    rows keep their existing hashes (we trust the prior verification).
    """
    stmt = select(AuditEvent).where(AuditEvent.tenant_id == tenant_id).order_by(AuditEvent.id.asc())
    result = await session.execute(stmt)
    prev = ZERO_HASH
    updated = 0
    for row in result.scalars():
        if row.row_hash is not None and row.prev_hash is not None:
            prev = row.row_hash
            continue
        row.prev_hash = prev
        row.row_hash = compute_row_hash(prev, row)
        prev = row.row_hash
        updated += 1
    if updated:
        await session.flush()
    return updated


__all__ = [
    "ZERO_HASH",
    "HashChainResult",
    "backfill_chain",
    "canonical_row_json",
    "compute_row_hash",
    "insert_chained",
    "verify_chain",
]
