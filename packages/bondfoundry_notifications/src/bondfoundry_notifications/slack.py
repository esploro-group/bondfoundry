"""Slack Block Kit renderer."""

from __future__ import annotations

from .events import NotificationEvent, NotificationKind

_COLOR_BY_KIND: dict[NotificationKind, str] = {
    NotificationKind.APPROVAL_REQUESTED: "#fbbf24",  # amber
    NotificationKind.T3_SECOND_APPROVAL: "#f59e0b",
    NotificationKind.POLICY_VIOLATION: "#dc2626",  # red
    NotificationKind.RATE_LIMIT_EXCEEDED: "#dc2626",
    NotificationKind.PROMPT_INJECTION_SUSPECTED: "#7c3aed",  # violet
    NotificationKind.CREDENTIAL_SCRUB: "#7c3aed",
    NotificationKind.SCHEMA_VIOLATION: "#7c3aed",
}


def build_slack_block_kit(event: NotificationEvent) -> dict:
    fields = [
        {"type": "mrkdwn", "text": f"*Tenant*\n`{event.tenant_id}`"},
        {"type": "mrkdwn", "text": f"*Actor*\n`{event.actor_id}`"},
    ]
    if event.tool:
        fields.append({"type": "mrkdwn", "text": f"*Tool*\n`{event.tool}`"})
    if event.portfolio_id:
        fields.append({"type": "mrkdwn", "text": f"*Portfolio*\n`{event.portfolio_id}`"})
    if event.notional_usd is not None:
        fields.append({"type": "mrkdwn", "text": f"*Notional*\n${event.notional_usd:,.0f}"})
    if event.approval_id:
        fields.append({"type": "mrkdwn", "text": f"*Approval*\n`{event.approval_id}`"})
    raw_risks = event.framework_ref.get("risks_addressed")
    if raw_risks:
        items = [raw_risks] if isinstance(raw_risks, str) else list(raw_risks)
        risks = ", ".join(str(item) for item in items[:5])
        fields.append({"type": "mrkdwn", "text": f"*AIGF*\n{risks}"})

    blocks: list[dict] = [
        {"type": "header", "text": {"type": "plain_text", "text": event.title()}},
        {"type": "section", "text": {"type": "mrkdwn", "text": event.summary}},
        {"type": "section", "fields": fields},
    ]

    if event.deep_link:
        blocks.append(
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Open in workspace"},
                        "url": event.deep_link,
                        "style": "primary",
                    }
                ],
            }
        )

    if event.include_payload and event.raw_payload:
        # Trim to keep the message under Slack's 3000-char limit per block.
        snippet = str(event.raw_payload)[:1500]
        blocks.append(
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"```{snippet}```"},
            }
        )

    return {
        "text": event.title(),  # fallback for clients that don't render Block Kit
        "attachments": [
            {
                "color": _COLOR_BY_KIND.get(event.kind, "#6b7280"),
                "blocks": blocks,
            }
        ],
    }


__all__ = ["build_slack_block_kit"]
