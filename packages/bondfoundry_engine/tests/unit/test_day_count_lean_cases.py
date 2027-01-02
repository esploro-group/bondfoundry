"""Cross-check the Lean 30/360 example cases against the Python engine."""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pytest
from bondfoundry.engines.cashflow import CashflowEngine
from bondfoundry.models.instrument import DayCountConvention

REPO_ROOT = Path(__file__).resolve().parents[4]
CASES_PATH = REPO_ROOT / "lean" / "day_count_cases.json"
EXAMPLES_PATH = REPO_ROOT / "lean" / "BondDayCount" / "Examples.lean"

_EXAMPLE_RE = re.compile(
    r"example\s*:\s*(?P<fn>thirty360E|thirty360)\s+"
    r"\(ymd\s+(?P<sy>\d+)\s+(?P<sm>\d+)\s+(?P<sd>\d+)\)\s+"
    r"\(ymd\s+(?P<ey>\d+)\s+(?P<em>\d+)\s+(?P<ed>\d+)\)\s*=\s*"
    r"(?P<expected>-?\d+)"
)


def _parse_date(value: str) -> date:
    year, month, day = map(int, value.split("-"))
    return date(year, month, day)


with CASES_PATH.open(encoding="utf-8") as f:
    CASES = json.load(f)


def _parse_lean_examples() -> list[tuple[str, date, date, int]]:
    text = EXAMPLES_PATH.read_text(encoding="utf-8")
    rows: list[tuple[str, date, date, int]] = []
    for match in _EXAMPLE_RE.finditer(text):
        function_name = "thirty360E" if match.group("fn") == "thirty360E" else "thirty360"
        start = date(int(match.group("sy")), int(match.group("sm")), int(match.group("sd")))
        end = date(int(match.group("ey")), int(match.group("em")), int(match.group("ed")))
        rows.append((function_name, start, end, int(match.group("expected"))))
    return rows


def test_lean_example_literals_match_shared_json() -> None:
    parsed = _parse_lean_examples()
    expected: list[tuple[str, date, date, int]] = []

    for case in CASES:
        start = _parse_date(str(case["start"]))
        end = _parse_date(str(case["end"]))
        expected.extend(
            [
                ("thirty360", start, end, int(case["thirty_360"])),
                ("thirty360E", start, end, int(case["thirty_e_360"])),
            ]
        )

    assert parsed == expected


@pytest.mark.parametrize("case", CASES, ids=[c["start"] + "_" + c["end"] for c in CASES])
def test_lean_day_count_cases_match_python(case: dict[str, object]) -> None:
    engine = CashflowEngine()
    start = _parse_date(str(case["start"]))
    end = _parse_date(str(case["end"]))

    assert engine._day_count(start, end, DayCountConvention.THIRTY_360) == case["thirty_360"]
    assert engine._day_count(start, end, DayCountConvention.THIRTY_E_360) == case["thirty_e_360"]
