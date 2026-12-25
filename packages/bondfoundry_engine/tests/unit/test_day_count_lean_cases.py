"""Cross-check the Lean 30/360 example cases against the Python engine."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from bondfoundry.engines.cashflow import CashflowEngine
from bondfoundry.models.instrument import DayCountConvention

REPO_ROOT = Path(__file__).resolve().parents[4]
CASES_PATH = REPO_ROOT / "lean" / "day_count_cases.json"


def _parse_date(value: str) -> date:
    year, month, day = map(int, value.split("-"))
    return date(year, month, day)


with CASES_PATH.open(encoding="utf-8") as f:
    CASES = json.load(f)


@pytest.mark.parametrize("case", CASES, ids=[c["start"] + "_" + c["end"] for c in CASES])
def test_lean_day_count_cases_match_python(case: dict[str, object]) -> None:
    engine = CashflowEngine()
    start = _parse_date(str(case["start"]))
    end = _parse_date(str(case["end"]))

    assert engine._day_count(start, end, DayCountConvention.THIRTY_360) == case["thirty_360"]
    assert engine._day_count(start, end, DayCountConvention.THIRTY_E_360) == case["thirty_e_360"]
