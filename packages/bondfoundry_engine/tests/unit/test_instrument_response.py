"""Instrument search response validation."""

from datetime import datetime

import pytest
from bondfoundry.models.instrument import Instrument
from bondfoundry.schemas.instrument import InstrumentCreate, InstrumentResponse
from bondfoundry.scripts.demo_book import INSTRUMENTS


@pytest.mark.parametrize("spec", INSTRUMENTS, ids=[str(row["isin"]) for row in INSTRUMENTS])
def test_demo_instrument_response(spec: dict[str, object]) -> None:
    instrument = Instrument(
        **InstrumentCreate.model_validate(spec).model_dump(),
        id=1,
        created_at=datetime(2024, 12, 16, 9, 30),
        updated_at=datetime(2024, 12, 17, 15, 45),
    )

    data = InstrumentResponse.model_validate(instrument).model_dump(mode="json")

    assert data["issue_date"] == spec["issue_date"]
    assert data["maturity_date"] == spec["maturity_date"]
    assert data["created_at"] == "2024-12-16T09:30:00"
    assert data["updated_at"] == "2024-12-17T15:45:00"
