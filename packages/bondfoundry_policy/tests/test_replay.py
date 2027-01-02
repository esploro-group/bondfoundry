"""Fixture tests for counterfactual policy replay (#29). No DB or network."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

from bondfoundry_policy.config import load_policy_config
from bondfoundry_policy.replay import (
    render_csv,
    render_markdown,
    replay_audit_rows,
    replay_input_from_row,
)

_BASE_TS = "2026-12-01T10:00:00Z"


def _policy(tmp_path: Path, materiality: str, name: str = "policy.yaml") -> Path:
    p = tmp_path / name
    p.write_text(
        f"materiality_usd: {materiality}\nrequire_rationale_above_usd: 999999999\n",
        encoding="utf-8",
    )
    return p


def _row(
    row_id: int,
    ts: str,
    notional: str,
    recorded: str = "TOOL_INVOKE",
    role: str | None = "trader",
    include_role: bool = True,
    actor_kind: str = "llm",
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "tool": "create_trade",
        "portfolio_id": "desk-a",
        "notional_usd": notional,
    }
    if include_role:
        payload["role_for_portfolio"] = role
    result = None
    if recorded == "APPROVAL_REQUESTED":
        result = {
            "requires_human_approval": True,
            "requires_two_approvers": False,
            "policy_violation": {"reason": "MATERIALITY_OVER_THRESHOLD"},
        }
    elif recorded == "POLICY_VIOLATION":
        result = {"policy_violation": {"reason": "LLM_BLOCKED_TOOL"}}
    return {
        "id": row_id,
        "ts": ts,
        "tenant_id": "t1",
        "actor_id": "agent-1",
        "actor_kind": actor_kind,
        "portfolio_id": "desk-a",
        "tool": "create_trade",
        "event_type": recorded,
        "notional_usd": notional,
        "request_payload": payload,
        "result": result,
        "rationale": "desk hedge",
    }


def test_threshold_lower_reports_changes_and_summary(tmp_path: Path) -> None:
    base_p = _policy(tmp_path, "1000000", "base.yaml")
    cand_p = _policy(tmp_path, "500000", "candidate.yaml")
    rows = [
        _row(1, _BASE_TS, "600000", recorded="TOOL_INVOKE"),
        _row(2, "2026-12-01T10:01:00Z", "100000", recorded="TOOL_INVOKE"),
        _row(3, "2026-12-01T10:02:00Z", "900000", include_role=False),
        _row(4, "2026-12-01T10:03:00Z", "100000", recorded="TOOL_INVOKE")
        | {"event_type": "TOOL_ALLOW"},
    ]
    report = replay_audit_rows(
        rows, load_policy_config(cand_p), base_config=load_policy_config(base_p)
    )
    assert report.counts["changed"] == 2
    assert report.counts["unchanged"] == 0
    assert report.counts["not_replayable"] == 1
    assert report.counts["skipped"] == 1
    diff = report.changes[0]
    assert diff.row_id == 1
    assert diff.old_decision == "Allow"
    assert diff.new_decision == "RequireHumanApproval"
    assert diff.new_clause is not None

    md = render_markdown(report)
    assert "Decisions changed: 2" in md
    assert "create_trade" in md
    csv_rows = list(csv.reader(io.StringIO(render_csv(report))))
    assert csv_rows[0][0] == "row_id"
    assert len(csv_rows) == 4  # header + 3 non-skipped rows
    assert csv_rows[1][4] == "changed"


def test_split_trade_ledger_rebuilt_in_order_even_if_input_shuffled(tmp_path: Path) -> None:
    cand_p = _policy(tmp_path, "1000000")
    cfg = load_policy_config(cand_p)
    # Two 600k trades 5 min apart under an older $2M policy (both recorded Allow).
    r1 = _row(10, "2026-12-01T10:00:00Z", "600000", recorded="TOOL_INVOKE")
    r2 = _row(11, "2026-12-01T10:05:00Z", "600000", recorded="TOOL_INVOKE")
    rep_sorted = replay_audit_rows([r1, r2], cfg)
    rep_shuffled = replay_audit_rows([r2, r1], cfg)
    assert [d.row_id for d in rep_sorted.changes] == [11]
    assert [d.row_id for d in rep_shuffled.changes] == [11]
    assert rep_sorted.changes[0].old_decision == "Allow"
    assert rep_sorted.changes[0].new_decision == "RequireHumanApproval"


def test_replay_window_filters_report_but_keeps_prior_ledger_context(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    cand_p = _policy(tmp_path, "1000000")
    cfg = load_policy_config(cand_p)
    r1 = _row(1, "2026-11-30T23:55:00Z", "600000", recorded="TOOL_INVOKE")
    r2 = _row(2, "2026-12-01T00:05:00Z", "600000", recorded="TOOL_INVOKE")
    r3 = _row(3, "2026-12-01T02:00:00Z", "600000", recorded="TOOL_INVOKE")
    open_upper = replay_audit_rows(
        [r3, r1, r2],
        cfg,
        window_start=datetime(2026, 12, 1, tzinfo=UTC),
    )
    assert [d.row_id for d in open_upper.items] == [2, 3]

    bounded = replay_audit_rows(
        [r3, r1, r2],
        cfg,
        window_start=datetime(2026, 12, 1, tzinfo=UTC),
        window_end=datetime(2026, 12, 1, 1, 0, tzinfo=UTC),
    )
    assert [d.row_id for d in bounded.items] == [2]
    assert bounded.counts["changed"] == 1
    assert bounded.counts.get("unchanged", 0) == 0
    assert bounded.changes[0].new_decision == "RequireHumanApproval"


def test_rolling_window_uses_row_timestamps_not_wall_clock(tmp_path: Path) -> None:
    cand_p = _policy(tmp_path, "1000000")
    cfg = load_policy_config(cand_p)
    # Three 600k trades at t=0, +20h, +50h. At row 3 both earlier trades are
    # outside the 24h window, so candidate aggregate is 600k -> Allow again.
    rows = [
        _row(1, "2026-12-01T10:00:00Z", "600000", recorded="TOOL_INVOKE"),
        _row(2, "2026-12-02T06:00:00Z", "600000", recorded="TOOL_INVOKE"),
        _row(3, "2026-12-03T12:00:00Z", "600000", recorded="TOOL_INVOKE"),
    ]
    report = replay_audit_rows(rows, cfg)
    decisions = {d.row_id: d.new_decision for d in report.items}
    assert decisions[1] == "Allow"
    assert decisions[2] == "RequireHumanApproval"
    assert decisions[3] == "Allow"


def test_legacy_row_never_guessed_but_notional_counts(tmp_path: Path) -> None:
    cand_p = _policy(tmp_path, "1000000")
    cfg = load_policy_config(cand_p)
    legacy = _row(1, "2026-12-01T10:00:00Z", "800000", include_role=False)
    modern = _row(2, "2026-12-01T10:05:00Z", "300000", recorded="TOOL_INVOKE")
    report = replay_audit_rows([legacy, modern], cfg)
    legacy_item = next(d for d in report.items if d.row_id == 1)
    modern_item = next(d for d in report.items if d.row_id == 2)
    assert legacy_item.status == "not_replayable"
    assert legacy_item.new_decision is None
    # Legacy row's 800k still contributes to the session ledger: 800k + 300k > 1M.
    assert modern_item.new_decision == "RequireHumanApproval"


def test_replay_is_deterministic(tmp_path: Path) -> None:
    p1 = _policy(tmp_path, "1000000", "a.yaml")
    p2 = _policy(tmp_path, "700000", "b.yaml")
    rows = [_row(i, f"2026-12-01T10:0{i}:00Z", "300000") for i in range(1, 6)]
    r_a = replay_audit_rows(rows, load_policy_config(p2), base_config=load_policy_config(p1))
    r_b = replay_audit_rows(rows, load_policy_config(p2), base_config=load_policy_config(p1))
    assert r_a == r_b


def test_explicit_null_role_replays_deny_to_allow_when_tool_becomes_t0(tmp_path: Path) -> None:
    """A recorded None role is a real gate input (role_satisfies_tier allows None on T0)."""
    base_file = tmp_path / "base.yaml"
    base_file.write_text(
        "materiality_usd: 1000000\ntool_tiers:\n  custom_curve_tool: T1\n",
        encoding="utf-8",
    )
    cand_file = tmp_path / "cand.yaml"
    cand_file.write_text(
        "materiality_usd: 1000000\ntool_tiers:\n  custom_curve_tool: T0\n",
        encoding="utf-8",
    )
    base_cfg = load_policy_config(base_file)
    cand_cfg = load_policy_config(cand_file)
    row = {
        "id": 21,
        "ts": _BASE_TS,
        "tenant_id": "t1",
        "actor_id": "agent-1",
        "actor_kind": "llm",
        "portfolio_id": "desk-a",
        "tool": "custom_curve_tool",
        "event_type": "POLICY_VIOLATION",
        "notional_usd": "100",
        "rationale": None,
        "request_payload": {
            "tool": "custom_curve_tool",
            "portfolio_id": "desk-a",
            "notional_usd": "100",
            "role_for_portfolio": None,
            "policy_sha256": base_cfg.policy_sha256,
        },
        "result": {"policy_violation": {"reason": "INSUFFICIENT_ROLE"}},
    }
    base_report = replay_audit_rows([row], base_cfg, base_config=base_cfg)
    b_item = base_report.items[0]
    assert b_item.status == "unchanged"
    assert b_item.old_decision == "Deny" and b_item.base_decision == "Deny"
    assert b_item.old_clause == "INSUFFICIENT_ROLE"
    assert base_report.counts["not_replayable"] == 0

    cand_report = replay_audit_rows([row], cand_cfg)
    c_item = cand_report.items[0]
    assert c_item.status == "changed"
    assert c_item.old_decision == "Deny" and c_item.new_decision == "Allow"
    assert cand_report.counts["not_replayable"] == 0


def test_legacy_missing_role_counts_notional_noted_in_report(tmp_path: Path) -> None:
    cfg = load_policy_config(_policy(tmp_path, "1000000"))
    row = _row(23, _BASE_TS, "600000", include_role=False)
    report = replay_audit_rows([row], cfg)
    assert report.counts["not_replayable"] == 1
    assert report.legacy_notional_rows == 1
    assert "whether or not they passed the historical role check" in render_markdown(report)


def test_rationale_falls_back_to_request_payload() -> None:
    row = {
        "id": 22,
        "ts": _BASE_TS,
        "request_payload": {"rationale": "payload-level rationale", "tool": "create_trade"},
    }
    item = replay_input_from_row(row)
    assert item.rationale == "payload-level rationale"


def test_csv_neutralizes_formula_prefixes(tmp_path: Path) -> None:
    cfg = load_policy_config(_policy(tmp_path, "1000000"))
    malicious_pf = "=cmd|' /c calc'!A1"
    row = {
        "id": 23,
        "ts": _BASE_TS,
        "tenant_id": "t1",
        "actor_id": "agent-1",
        "actor_kind": "llm",
        "portfolio_id": malicious_pf,
        "tool": "create_trade",
        "event_type": "TOOL_INVOKE",
        "notional_usd": None,
        "request_payload": {"role_for_portfolio": None, "portfolio_id": malicious_pf},
        "result": None,
    }
    report = replay_audit_rows([row], cfg)
    text = render_csv(report)
    # The dangerous leading '=' must be neutralized with a leading apostrophe.
    assert "'=cmd" in text
    parsed = list(csv.reader(io.StringIO(text)))
    assert parsed[1][3].startswith("'=")


def test_unknown_retired_tool_row_is_not_replayable_not_crash(tmp_path: Path) -> None:
    cfg = load_policy_config(_policy(tmp_path, "1000000"))
    row = _row(24, _BASE_TS, "100000")
    row["tool"] = "tool_that_was_retired_in_2025"
    row["request_payload"]["tool"] = row["tool"]
    report = replay_audit_rows([row], cfg)
    assert report.counts["not_replayable"] == 1
    assert report.items[0].status == "not_replayable"


def test_policy_sha256_from_payload_and_mismatch_note_not_error(tmp_path: Path) -> None:
    cfg = load_policy_config(_policy(tmp_path, "1000000"))
    assert cfg.policy_sha256
    match_row = _row(1, _BASE_TS, "100")
    match_row["request_payload"]["policy_sha256"] = cfg.policy_sha256
    diff_row = _row(2, _BASE_TS, "100")
    diff_row["request_payload"]["policy_sha256"] = "0" * 64

    report = replay_audit_rows([match_row, diff_row], cfg)
    assert report.counts["not_replayable"] == 0
    assert report.policy_hash_mismatch_rows == 1
    md = render_markdown(report)
    assert "Policy hash mismatch note" in md
    assert "1 gate row(s)" in md

    same_only = replay_audit_rows([match_row], cfg)
    assert same_only.policy_hash_mismatch_rows == 0
    assert "0 gate row(s)" in render_markdown(same_only)
