"""Renderer tests — Slack Block Kit + Teams Adaptive Card shapes."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from bondfoundry_notifications.events import NotificationEvent, NotificationKind
from bondfoundry_notifications.slack import build_slack_block_kit
from bondfoundry_notifications.teams import build_teams_adaptive_card


def _event(**overrides) -> NotificationEvent:
    defaults = {
        "kind": NotificationKind.APPROVAL_REQUESTED,
        "tenant_id": "demo",
        "portfolio_id": "demo:treasury",
        "actor_id": "llm:s1",
        "tool": "create_trade",
        "approval_id": "A-9",
        "notional_usd": Decimal("100000000"),
        "correlation_id": "corr-1",
        "ts": datetime(2026, 5, 27, 12, 0, 0),
        "summary": "Trade of $100M routed to HITL",
        "framework_ref": {"risks_addressed": ["AIR-SEC-24", "AIR-OP-6"]},
        "deep_link": "https://workspace.example/approvals/A-9",
    }
    defaults.update(overrides)
    return NotificationEvent(**defaults)


def test_slack_block_kit_includes_required_fields():
    payload = build_slack_block_kit(_event())
    body = payload["attachments"][0]["blocks"]
    text = str(body)
    assert "create_trade" in text
    assert "A-9" in text
    assert "AIR-SEC-24" in text
    assert "$100,000,000" in text


def test_slack_block_kit_excludes_payload_by_default():
    payload = build_slack_block_kit(_event(raw_payload={"ssn": "123"}))
    assert "ssn" not in str(payload)


def test_slack_block_kit_includes_payload_when_flagged():
    payload = build_slack_block_kit(
        _event(include_payload=True, raw_payload={"isin": "US912828N225"})
    )
    assert "US912828N225" in str(payload)


def test_teams_adaptive_card_shape():
    payload = build_teams_adaptive_card(_event())
    card = payload["attachments"][0]["content"]
    assert card["type"] == "AdaptiveCard"
    facts = card["body"][2]["facts"]
    titles = [f["title"] for f in facts]
    assert "Tenant" in titles
    assert "Actor" in titles
    assert "Approval" in titles


def test_teams_action_link_renders_when_present():
    payload = build_teams_adaptive_card(_event())
    actions = payload["attachments"][0]["content"]["actions"]
    assert any(a["url"].endswith("/A-9") for a in actions)


def test_kind_color_changes_with_severity():
    approval = build_slack_block_kit(_event(kind=NotificationKind.APPROVAL_REQUESTED))
    violation = build_slack_block_kit(_event(kind=NotificationKind.POLICY_VIOLATION))
    assert approval["attachments"][0]["color"] != violation["attachments"][0]["color"]


def test_single_string_risks_addressed_not_split_into_letters():
    ev = _event(framework_ref={"risks_addressed": "AIR-SEC-24"})
    slack_fields = build_slack_block_kit(ev)["attachments"][0]["blocks"][2]["fields"]
    aigf_field = next(f for f in slack_fields if f["text"].startswith("*AIGF*\n"))
    assert aigf_field["text"] == "*AIGF*\nAIR-SEC-24"

    teams_facts = build_teams_adaptive_card(ev)["attachments"][0]["content"]["body"][2]["facts"]
    teams_aigf = next(f for f in teams_facts if f["title"] == "AIGF risks")
    assert teams_aigf["value"] == "AIR-SEC-24"
