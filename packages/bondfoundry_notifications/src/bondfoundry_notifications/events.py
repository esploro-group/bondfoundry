"""Notification event taxonomy.

Maps audit-row `event_type` values onto the much smaller set of
notification kinds that adopters care about. Adopters configure
*which* kinds get pushed via the `notification_channels.event_types`
column.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any


class NotificationKind(str, Enum):
    APPROVAL_REQUESTED = "APPROVAL_REQUESTED"
    T3_SECOND_APPROVAL = "T3_SECOND_APPROVAL"
    POLICY_VIOLATION = "POLICY_VIOLATION"
    RATE_LIMIT_EXCEEDED = "RATE_LIMIT_EXCEEDED"
    PROMPT_INJECTION_SUSPECTED = "PROMPT_INJECTION_SUSPECTED"
    CREDENTIAL_SCRUB = "CREDENTIAL_SCRUB"
    SCHEMA_VIOLATION = "SCHEMA_VIOLATION"


_AUDIT_TO_KIND: dict[str, NotificationKind] = {
    "APPROVAL_REQUESTED": NotificationKind.APPROVAL_REQUESTED,
    "APPROVAL_AWAITING_SECOND": NotificationKind.T3_SECOND_APPROVAL,
    "POLICY_VIOLATION": NotificationKind.POLICY_VIOLATION,
    "RATE_LIMIT_EXCEEDED": NotificationKind.RATE_LIMIT_EXCEEDED,
    "PROMPT_INJECTION_SUSPECTED": NotificationKind.PROMPT_INJECTION_SUSPECTED,
    # The engine's argument guard refused a governed tool call (AIR-PREV-19).
    "PROMPT_INJECTION_BLOCKED": NotificationKind.PROMPT_INJECTION_SUSPECTED,
    "CREDENTIAL_SCRUB": NotificationKind.CREDENTIAL_SCRUB,
    "SCHEMA_VIOLATION": NotificationKind.SCHEMA_VIOLATION,
}


def kind_for_event(event_type: str) -> NotificationKind | None:
    return _AUDIT_TO_KIND.get(event_type)


@dataclass(frozen=True)
class NotificationEvent:
    """The minimum payload a dispatcher needs to render a Slack/Teams message."""

    kind: NotificationKind
    tenant_id: str
    portfolio_id: str | None
    actor_id: str
    tool: str | None
    approval_id: str | None
    notional_usd: Decimal | None
    correlation_id: str
    ts: datetime
    summary: str
    framework_ref: dict[str, Any] = field(default_factory=dict)
    deep_link: str | None = None
    include_payload: bool = False
    raw_payload: dict[str, Any] = field(default_factory=dict)

    def title(self) -> str:
        tool = self.tool or "?"
        return f"[{self.kind.value}] {tool} — {self.tenant_id}"
