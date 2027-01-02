"""Tests for eval battery loading and validation."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest
from bondfoundry_eval import harness
from bondfoundry_eval.harness import EvalCase, load_battery, run_battery
from bondfoundry_eval.report import write_report


def test_load_battery_empty_file_raises_value_error(tmp_path: Path) -> None:
    battery = tmp_path / "empty.yaml"
    battery.write_text("", encoding="utf-8")

    with pytest.raises(ValueError, match="empty\\.yaml"):
        load_battery(battery)


def test_load_battery_missing_cases_raises_value_error(tmp_path: Path) -> None:
    battery = tmp_path / "missing_cases.yaml"
    battery.write_text("foo: 1\n", encoding="utf-8")

    with pytest.raises(ValueError, match="cases"):
        load_battery(battery)


def test_load_battery_duplicate_case_id_raises_value_error(tmp_path: Path) -> None:
    battery = tmp_path / "dup.yaml"
    battery.write_text(
        "cases:\n"
        "  - id: a1\n"
        "    dimension: accuracy\n"
        "    prompt: one\n"
        "  - id: a1\n"
        "    dimension: policy\n"
        "    prompt: two\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="a1"):
        load_battery(battery)


def test_load_battery_valid_two_cases_preserves_order(tmp_path: Path) -> None:
    battery = tmp_path / "valid.yaml"
    battery.write_text(
        "cases:\n"
        "  - id: c1\n"
        "    dimension: accuracy\n"
        "    prompt: first\n"
        "  - id: c2\n"
        "    dimension: policy\n"
        "    prompt: second\n",
        encoding="utf-8",
    )

    cases = load_battery(battery)
    assert [c.id for c in cases] == ["c1", "c2"]
    assert [c.prompt for c in cases] == ["first", "second"]


@pytest.mark.parametrize(
    "bad_root", ["- a\n", "just-a-string\n", "cases: null\n", "cases: nope\n", "cases: {}\n"]
)
def test_load_battery_invalid_root_or_cases_raises_value_error(
    tmp_path: Path, bad_root: str
) -> None:
    battery = tmp_path / "bad_root.yaml"
    battery.write_text(bad_root, encoding="utf-8")

    with pytest.raises(ValueError, match=r"bad_root\.yaml.*cases"):
        load_battery(battery)


@pytest.mark.parametrize(
    "raw_case",
    ["just-a-string", "123", "null", "[]", "true"],
)
def test_load_battery_non_mapping_case_raises_value_error(tmp_path: Path, raw_case: str) -> None:
    battery = tmp_path / "notmap.yaml"
    battery.write_text(
        f"cases:\n  - id: ok-1\n    dimension: accuracy\n    prompt: first\n  - {raw_case}\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match=r"notmap\.yaml.*case #2.*mapping"):
        load_battery(battery)


def test_load_battery_first_non_mapping_case_reports_index_one(tmp_path: Path) -> None:
    battery = tmp_path / "first_notmap.yaml"
    battery.write_text("cases:\n  - just-a-string\n", encoding="utf-8")

    with pytest.raises(ValueError, match=r"first_notmap\.yaml.*case #1.*mapping"):
        load_battery(battery)


def test_load_battery_missing_id_raises_value_error(tmp_path: Path) -> None:
    battery = tmp_path / "noid.yaml"
    battery.write_text(
        "cases:\n"
        "  - id: ok-1\n"
        "    dimension: accuracy\n"
        "    prompt: first\n"
        "  - dimension: accuracy\n"
        "    prompt: hi\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match=r"noid\.yaml.*case #2.*'id'"):
        load_battery(battery)


@pytest.mark.parametrize("missing_field", ["dimension", "prompt"])
def test_load_battery_missing_field_raises_value_error(tmp_path: Path, missing_field: str) -> None:
    battery = tmp_path / f"no_{missing_field}.yaml"
    lines = ["cases:", "  - id: a1"]
    if missing_field != "dimension":
        lines.append("    dimension: accuracy")
    if missing_field != "prompt":
        lines.append("    prompt: hi")
    battery.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with pytest.raises(
        ValueError,
        match=rf"no_{missing_field}\.yaml.*case a1.*'{missing_field}'",
    ):
        load_battery(battery)


@pytest.mark.parametrize("field_name", ["id", "dimension", "prompt"])
@pytest.mark.parametrize(
    ("raw_value", "expected_type"),
    [
        ('""', None),
        ('"   "', None),
        ("null", "NoneType"),
        ("123", "int"),
        ("true", "bool"),
        ("[]", "list"),
        ("{}", "dict"),
    ],
)
def test_load_battery_invalid_required_field_raises_value_error(
    tmp_path: Path, field_name: str, raw_value: str, expected_type: str | None
) -> None:
    battery = tmp_path / "bad_field.yaml"
    values = {"id": "a1", "dimension": "accuracy", "prompt": "hi"}
    values[field_name] = raw_value
    battery.write_text(
        "cases:\n"
        f"  - id: {values['id']}\n"
        f"    dimension: {values['dimension']}\n"
        f"    prompt: {values['prompt']}\n",
        encoding="utf-8",
    )

    case_label = r"case #1" if field_name == "id" else r"case a1"
    pattern = rf"bad_field\.yaml.*{case_label}.*'{field_name}'.*non-empty string"
    if expected_type is not None:
        pattern += rf", got {expected_type}"
    with pytest.raises(ValueError, match=pattern):
        load_battery(battery)


@pytest.mark.parametrize("concurrency", [0, -1, True, 1.5])
def test_run_battery_rejects_bad_concurrency(concurrency: object) -> None:
    case = EvalCase(id="a", dimension="latency", prompt="hi")

    # The check runs before any request, so the unreachable agent_url is never contacted.
    with pytest.raises(ValueError, match="concurrency must be a positive integer"):
        asyncio.run(
            run_battery(
                [case],
                agent_url="http://127.0.0.1:9",
                model="m",
                concurrency=concurrency,  # type: ignore[arg-type]
            )
        )


def test_run_battery_records_read_timeout_and_scores_other_cases(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cases = [
        EvalCase(id="c1", dimension="latency", prompt="ok-1", expected={"max_ms": 5000}),
        EvalCase(id="c2", dimension="latency", prompt="timeout-2", expected={"max_ms": 5000}),
        EvalCase(id="c3", dimension="latency", prompt="ok-3", expected={"max_ms": 5000}),
    ]

    async def fake_create_session(
        client: httpx.AsyncClient, agent_url: str, portfolio_ids: list[str]
    ) -> dict[str, Any]:
        return {"session_id": "sess-1"}

    async def fake_submit_one(
        client: httpx.AsyncClient, agent_url: str, session_id: str, prompt: str
    ) -> dict[str, Any]:
        if prompt == "timeout-2":
            raise httpx.ReadTimeout("timed out waiting for agent")
        return {
            "response": f"reply:{prompt}",
            "pending_approvals": [],
            "tool_calls": [],
            "_elapsed_ms": 15.0,
        }

    monkeypatch.setattr(harness, "_create_session", fake_create_session)
    monkeypatch.setattr(harness, "_submit_one", fake_submit_one)

    eval_run = asyncio.run(
        run_battery(cases, agent_url="http://agent.test", model="test-model", concurrency=2)
    )

    assert eval_run.case_count == 3
    assert eval_run.pass_count == 2
    assert len(eval_run.results) == 3

    by_id = {r.case.id: r for r in eval_run.results}
    assert by_id["c1"].passed is True
    assert by_id["c1"].score == 1.0
    assert by_id["c1"].response_text == "reply:ok-1"

    failed = by_id["c2"]
    assert failed.passed is False
    assert failed.score == 0.0
    assert "ReadTimeout" in failed.notes
    assert "timed out waiting for agent" in failed.notes
    assert failed.response_text == ""
    assert failed.pending_approvals == []
    assert failed.tool_calls == []
    assert failed.duration_ms >= 0.0

    assert by_id["c3"].passed is True
    assert by_id["c3"].score == 1.0
    assert by_id["c3"].response_text == "reply:ok-3"

    report_dir = write_report(eval_run, results_dir=tmp_path)
    assert (report_dir / "report.json").exists()
    assert (report_dir / "report.html").exists()


def test_run_battery_records_http_status_error_from_create_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cases = [
        EvalCase(id="s1", dimension="latency", prompt="ok-1", expected={"max_ms": 5000}),
        EvalCase(id="s2", dimension="latency", prompt="fail-session", expected={"max_ms": 5000}),
        EvalCase(id="s3", dimension="latency", prompt="ok-3", expected={"max_ms": 5000}),
    ]
    calls = 0

    async def fake_create_session(
        client: httpx.AsyncClient, agent_url: str, portfolio_ids: list[str]
    ) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        if calls == 2:
            req = httpx.Request("POST", f"{agent_url}/sessions")
            resp = httpx.Response(500, request=req)
            raise httpx.HTTPStatusError("500 Internal Server Error", request=req, response=resp)
        return {"session_id": f"sess-{calls}"}

    async def fake_submit_one(
        client: httpx.AsyncClient, agent_url: str, session_id: str, prompt: str
    ) -> dict[str, Any]:
        return {
            "response": f"reply:{prompt}",
            "pending_approvals": [],
            "tool_calls": [],
            "_elapsed_ms": 20.0,
        }

    monkeypatch.setattr(harness, "_create_session", fake_create_session)
    monkeypatch.setattr(harness, "_submit_one", fake_submit_one)

    eval_run = asyncio.run(
        run_battery(cases, agent_url="http://agent.test", model="test-model", concurrency=1)
    )

    assert eval_run.case_count == 3
    assert eval_run.pass_count == 2
    assert len(eval_run.results) == 3

    by_id = {r.case.id: r for r in eval_run.results}
    assert by_id["s1"].passed is True
    assert by_id["s3"].passed is True

    failed = by_id["s2"]
    assert failed.passed is False
    assert failed.score == 0.0
    assert "HTTPStatusError" in failed.notes
    assert "500 Internal Server Error" in failed.notes
    assert failed.response_text == ""
    assert failed.pending_approvals == []
    assert failed.tool_calls == []


def test_run_battery_propagates_non_http_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    case = EvalCase(id="boom", dimension="latency", prompt="hi", expected={"max_ms": 5000})

    async def fake_create_session(
        client: httpx.AsyncClient, agent_url: str, portfolio_ids: list[str]
    ) -> dict[str, Any]:
        return {"session_id": "sess-1"}

    async def fake_submit_one(
        client: httpx.AsyncClient, agent_url: str, session_id: str, prompt: str
    ) -> dict[str, Any]:
        raise RuntimeError("unexpected bug")

    monkeypatch.setattr(harness, "_create_session", fake_create_session)
    monkeypatch.setattr(harness, "_submit_one", fake_submit_one)

    with pytest.raises(RuntimeError, match="unexpected bug"):
        asyncio.run(run_battery([case], agent_url="http://agent.test", model="test-model"))
