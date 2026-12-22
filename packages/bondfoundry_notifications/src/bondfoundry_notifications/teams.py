"""Microsoft Teams Adaptive Card renderer."""

from __future__ import annotations

from .events import NotificationEvent, NotificationKind

_STYLE_BY_KIND: dict[NotificationKind, str] = {
    NotificationKind.APPROVAL_REQUESTED: "warning",
    NotificationKind.T3_SECOND_APPROVAL: "warning",
    NotificationKind.POLICY_VIOLATION: "attention",
    NotificationKind.RATE_LIMIT_EXCEEDED: "attention",
    NotificationKind.PROMPT_INJECTION_SUSPECTED: "attention",
    NotificationKind.CREDENTIAL_SCRUB: "attention",
    NotificationKind.SCHEMA_VIOLATION: "attention",
}


def build_teams_adaptive_card(event: NotificationEvent) -> dict:
    facts = [
        {"title": "Tenant", "value": event.tenant_id},
        {"title": "Actor", "value": event.actor_id},
    ]
    if event.tool:
        facts.append({"title": "Tool", "value": event.tool})
    if event.portfolio_id:
        facts.append({"title": "Portfolio", "value": event.portfolio_id})
    if event.notional_usd is not None:
        facts.append({"title": "Notional", "value": f"${event.notional_usd:,.0f}"})
    if event.approval_id:
        facts.append({"title": "Approval", "value": event.approval_id})
    raw_risks = event.framework_ref.get("risks_addressed")
    if raw_risks:
        items = [raw_risks] if isinstance(raw_risks, str) else list(raw_risks)
        facts.append(
            {"title": "AIGF risks", "value": ", ".join(str(item) for item in items[:5])}
        )

    body: list[dict] = [
        {
            "type": "TextBlock",
            "text": event.title(),
            "size": "Large",
            "weight": "Bolder",
            "color": "Default",
        },
        {"type": "TextBlock", "text": event.summary, "wrap": True},
        {"type": "FactSet", "facts": facts},
    ]
    if event.include_payload and event.raw_payload:
        body.append(
            {
                "type": "TextBlock",
                "text": f"```{str(event.raw_payload)[:1500]}```",
                "wrap": True,
                "fontType": "Monospace",
            }
        )

    actions: list[dict] = []
    if event.deep_link:
        actions.append(
            {
                "type": "Action.OpenUrl",
                "title": "Open in workspace",
                "url": event.deep_link,
            }
        )

    return {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "content": {
                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "type": "AdaptiveCard",
                    "version": "1.4",
                    "msteams": {"width": "Full"},
                    "style": _STYLE_BY_KIND.get(event.kind, "default"),
                    "body": body,
                    "actions": actions,
                },
            }
        ],
    }


__all__ = ["build_teams_adaptive_card"]
