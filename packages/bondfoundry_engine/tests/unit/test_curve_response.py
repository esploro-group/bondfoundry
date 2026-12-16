"""Curve response validation."""

from datetime import date, datetime
from decimal import Decimal

from bondfoundry.models.curve import Curve, CurvePoint, CurveSource, CurveType
from bondfoundry.schemas.curve import CurveResponse


def test_curve_response_preserves_creation_time() -> None:
    curve = Curve(
        id=1,
        date=date(2024, 1, 15),
        currency="USD",
        type=CurveType.PAR,
        source=CurveSource.MOCK,
        compounding="annual",
        interpolation="linear_zero",
        day_count=None,
        points=[
            CurvePoint(term=Decimal("1"), rate=Decimal("0.048"), maturity_date=date(2025, 1, 15))
        ],
        created_at=datetime(2024, 1, 15, 9, 30),
    )

    data = CurveResponse.model_validate(curve).model_dump(mode="json")

    assert data["date"] == "2024-01-15"
    assert data["points"][0]["maturity_date"] == "2025-01-15"
    assert data["created_at"] == "2024-01-15T09:30:00"
