"""CLI tests for `bondfoundry-finos policy-diff`."""

from __future__ import annotations

import json
from pathlib import Path

from bondfoundry_finos.cli import main
from click.testing import CliRunner


def test_policy_diff_cli_markdown_csv_and_json(tmp_path: Path) -> None:
    policy = tmp_path / "candidate.yaml"
    policy.write_text("materiality_usd: 500000\n", encoding="utf-8")
    rows = [
        {
            "id": 1,
            "ts": "2026-12-15T12:00:00+00:00",
            "tenant_id": "t1",
            "actor_id": "a1",
            "actor_kind": "llm",
            "portfolio_id": "p1",
            "tool": "create_trade",
            "event_type": "TOOL_INVOKE",
            "notional_usd": "600000",
            "request_payload": {
                "tool": "create_trade",
                "portfolio_id": "p1",
                "notional_usd": "600000",
                "role_for_portfolio": "trader",
            },
            "result": None,
            "rationale": "hedge",
        },
        {
            "id": 2,
            "ts": "2026-11-01T12:00:00+00:00",
            "tenant_id": "t1",
            "actor_id": "a1",
            "actor_kind": "llm",
            "portfolio_id": "p1",
            "tool": "create_trade",
            "event_type": "TOOL_INVOKE",
            "notional_usd": "900000",
            "request_payload": {"notional_usd": "900000"},
        },
    ]
    export = tmp_path / "audit.json"
    export.write_text(json.dumps(rows), encoding="utf-8")
    runner = CliRunner()

    r_md = runner.invoke(
        main,
        [
            "policy-diff",
            "--policy",
            str(policy),
            "--input",
            str(export),
            "--from",
            "2026-12-01",
            "--to",
            "2026-12-31",
            "--format",
            "markdown",
        ],
    )
    assert r_md.exit_code == 0, r_md.output
    assert "Decisions changed: 1" in r_md.output
    # November legacy row filtered out by --from/--to.

    out_csv = tmp_path / "out.csv"
    r_csv = runner.invoke(
        main,
        [
            "policy-diff",
            "--policy",
            str(policy),
            "--input",
            str(export),
            "--format",
            "csv",
            "--out",
            str(out_csv),
        ],
    )
    assert r_csv.exit_code == 0, r_csv.output
    csv_text = out_csv.read_text(encoding="utf-8")
    assert "not_replayable" in csv_text and "changed" in csv_text

    r_json = runner.invoke(
        main,
        ["policy-diff", "--policy", str(policy), "--input", str(export), "--format", "json"],
    )
    assert r_json.exit_code == 0, r_json.output
    payload = json.loads(r_json.output)
    assert payload["counts"]["changed"] == 1
    assert payload["counts"]["not_replayable"] == 1

    r_err = runner.invoke(main, ["policy-diff", "--policy", str(policy)])
    assert r_err.exit_code != 0

    export_jsonl = tmp_path / "audit.jsonl"
    export_jsonl.write_text("\n".join(json.dumps(x) for x in rows), encoding="utf-8")
    r_jsonl = runner.invoke(
        main,
        ["policy-diff", "--policy", str(policy), "--input", str(export_jsonl), "--format", "json"],
    )
    assert r_jsonl.exit_code == 0, r_jsonl.output
    assert json.loads(r_jsonl.output)["counts"]["changed"] == 1


def _trade_row(row_id: int, ts: str, notional: str = "600000") -> dict:
    return {
        "id": row_id,
        "ts": ts,
        "tenant_id": "t1",
        "actor_id": "a1",
        "actor_kind": "llm",
        "portfolio_id": "desk-a",
        "tool": "create_trade",
        "event_type": "TOOL_INVOKE",
        "notional_usd": notional,
        "request_payload": {
            "tool": "create_trade",
            "portfolio_id": "desk-a",
            "notional_usd": notional,
            "role_for_portfolio": "trader",
        },
        "result": None,
        "rationale": "desk hedge",
    }


def _csv_row_ids(csv_text: str) -> list[int]:
    import csv
    import io

    reader = list(csv.DictReader(io.StringIO(csv_text)))
    return sorted(int(r["row_id"]) for r in reader if r["status"] != "skipped")


def test_policy_diff_cli_to_date_only_covers_full_day_and_keeps_explicit_precision(
    tmp_path: Path,
) -> None:
    policy = tmp_path / "candidate.yaml"
    policy.write_text(
        "materiality_usd: 500000\nrequire_rationale_above_usd: 999999999\n", encoding="utf-8"
    )
    export = tmp_path / "audit.json"
    export.write_text(
        json.dumps(
            [
                _trade_row(1, "2026-12-31T12:00:00Z"),
                _trade_row(2, "2027-01-01T00:00:00Z"),
            ]
        ),
        encoding="utf-8",
    )
    runner = CliRunner()
    base_args = [
        "policy-diff",
        "--policy",
        str(policy),
        "--input",
        str(export),
        "--format",
        "csv",
    ]

    r_date = runner.invoke(main, [*base_args, "--to", "2026-12-31"])
    assert r_date.exit_code == 0, r_date.output
    assert _csv_row_ids(r_date.output) == [1]

    r_exact = runner.invoke(main, [*base_args, "--to", "2026-12-31T12:00:00Z"])
    assert r_exact.exit_code == 0, r_exact.output
    assert _csv_row_ids(r_exact.output) == [1]

    r_before = runner.invoke(main, [*base_args, "--to", "2026-12-31T11:59:59Z"])
    assert r_before.exit_code == 0, r_before.output
    assert _csv_row_ids(r_before.output) == []


def test_policy_diff_cli_from_date_replays_prior_notional_into_24h_ledger(
    tmp_path: Path,
) -> None:
    policy = tmp_path / "candidate.yaml"
    policy.write_text(
        "materiality_usd: 1000000\nrequire_rationale_above_usd: 999999999\n", encoding="utf-8"
    )
    export = tmp_path / "audit.json"
    export.write_text(
        json.dumps(
            [
                _trade_row(1, "2026-11-30T23:55:00Z"),
                _trade_row(2, "2026-12-01T00:05:00Z"),
            ]
        ),
        encoding="utf-8",
    )
    runner = CliRunner()
    r_json = runner.invoke(
        main,
        [
            "policy-diff",
            "--policy",
            str(policy),
            "--input",
            str(export),
            "--from",
            "2026-12-01",
            "--format",
            "json",
        ],
    )
    assert r_json.exit_code == 0, r_json.output
    payload = json.loads(r_json.output)
    assert payload["counts"]["changed"] == 1
    assert payload["counts"].get("unchanged", 0) == 0
    assert [c["row_id"] for c in payload["changes"]] == [2]
    assert payload["changes"][0]["old_decision"] == "Allow"
    assert payload["changes"][0]["new_decision"] == "RequireHumanApproval"

    r_csv = runner.invoke(
        main,
        [
            "policy-diff",
            "--policy",
            str(policy),
            "--input",
            str(export),
            "--from",
            "2026-12-01",
            "--format",
            "csv",
        ],
    )
    assert r_csv.exit_code == 0, r_csv.output
    assert _csv_row_ids(r_csv.output) == [2]


def test_policy_diff_help_states_no_postgres() -> None:
    result = CliRunner().invoke(main, ["policy-diff", "--help"])
    assert result.exit_code == 0
    assert "Postgres input is not supported yet" in result.output
