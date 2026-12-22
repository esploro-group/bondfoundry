"""Unit tests for InstrumentCreate date order validation."""

from datetime import date

import pytest
from bondfoundry.schemas.instrument import InstrumentCreate
from pydantic import ValidationError


def _base_kwargs(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "isin": "US912828XG55",
        "issuer": "US Treasury",
        "currency": "USD",
        "coupon": 2.5,
        "frequency": "semiannual",
        "day_count": "ACT/ACT",
        "issue_date": "2022-01-15",
        "maturity_date": "2025-01-15",
    }
    payload.update(overrides)
    return payload


def test_instrument_create_rejects_maturity_before_issue() -> None:
    with pytest.raises(ValidationError, match="maturity_date must be after issue_date"):
        InstrumentCreate(**_base_kwargs(issue_date="2030-01-15", maturity_date="2025-01-15"))


def test_instrument_create_rejects_maturity_equal_to_issue() -> None:
    with pytest.raises(ValidationError, match="maturity_date must be after issue_date"):
        InstrumentCreate(**_base_kwargs(issue_date="2025-01-15", maturity_date="2025-01-15"))


def test_instrument_create_accepts_example_dates() -> None:
    inst = InstrumentCreate(**_base_kwargs())
    assert inst.issue_date == date(2022, 1, 15)
    assert inst.maturity_date == date(2025, 1, 15)
