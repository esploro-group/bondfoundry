"""Append-only audit log.

Every state-mutating tool call writes one row before executing and
another after — or, on a policy violation, a single ``POLICY_VIOLATION``
row carrying the verbatim rule text. Postgres triggers reject UPDATE
and DELETE on this table; reproducibility relies on the rows being
unchanged once written.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    func,
    text,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import BaseNoTimestamps


class AuditEventType(str, Enum):
    TOOL_INVOKE = "TOOL_INVOKE"
    TOOL_ALLOW = "TOOL_ALLOW"
    TOOL_FAIL = "TOOL_FAIL"
    POLICY_VIOLATION = "POLICY_VIOLATION"
    APPROVAL_REQUESTED = "APPROVAL_REQUESTED"
    APPROVAL_RESOLVED = "APPROVAL_RESOLVED"
    T3_SECOND_APPROVAL = "T3_SECOND_APPROVAL"
    # Argument guard on governed MCP tool calls (AIR-PREV-19): refusals
    # written before the tool runs, and firewall matches in ``detect`` mode.
    SCHEMA_VIOLATION = "SCHEMA_VIOLATION"
    PROMPT_INJECTION_BLOCKED = "PROMPT_INJECTION_BLOCKED"
    PROMPT_INJECTION_SUSPECTED = "PROMPT_INJECTION_SUSPECTED"


class AuditEvent(BaseNoTimestamps):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    tenant_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tenants.id"), nullable=False, index=True
    )
    actor_id: Mapped[str] = mapped_column(
        String(200), ForeignKey("actors.id"), nullable=False, index=True
    )
    actor_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    portfolio_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    tool: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    tier: Mapped[str] = mapped_column(String(8), nullable=False)
    event_type: Mapped[AuditEventType] = mapped_column(
        SQLEnum(AuditEventType), nullable=False, index=True
    )
    notional_usd: Mapped[Decimal | None] = mapped_column(Numeric(20, 4), nullable=True)
    request_payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    rule_text: Mapped[str | None] = mapped_column(String, nullable=True)
    rule_source: Mapped[str | None] = mapped_column(String(200), nullable=True)
    rationale: Mapped[str | None] = mapped_column(String, nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approval_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # FINOS AIGF v2.0 reference — controls/risks/tier/evidence_class/cross_refs.
    # Populated from bondfoundry_policy.catalog.framework_ref_for(tool).
    framework_ref: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"), default=dict
    )
    policy_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # AIR-DET-21 Tier 3: per-tenant hash chain. Populated by
    # ``bondfoundry.audit.chain.insert_chained`` before the INSERT (the
    # table is append-only). Walking the chain in id order detects DB-level
    # tampering that bypasses the BEFORE UPDATE/DELETE triggers.
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    row_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
