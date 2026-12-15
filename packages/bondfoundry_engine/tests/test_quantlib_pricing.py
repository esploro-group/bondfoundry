"""QuantLib backend smoke test — skipped when QuantLib isn't installed."""

from __future__ import annotations

import math
from datetime import date
from decimal import Decimal

import pytest
from bondfoundry.pricing_quantlib import QuantLibBondPricingEngine
from bondfoundry.pricing_quantlib.risk import QuantLibBondRiskEngine

pytestmark = pytest.mark.skipif(
    not QuantLibBondPricingEngine.is_available(), reason="QuantLib not installed"
)

CURVE = [
    (Decimal("0.25"), Decimal("0.043")),
    (Decimal("1"), Decimal("0.041")),
    (Decimal("2"), Decimal("0.039")),
    (Decimal("5"), Decimal("0.040")),
    (Decimal("10"), Decimal("0.0445")),
    (Decimal("30"), Decimal("0.049")),
]


def test_prices_10y_semiannual_usd_bond_near_par() -> None:
    result = QuantLibBondPricingEngine().price_bond(
        currency="USD",
        issue_date=date(2023, 11, 15),
        maturity_date=date(2033, 11, 15),
        coupon_rate=Decimal("0.0425"),
        face_value=Decimal("100"),
        coupon_frequency=2,
        yield_curve_points=CURVE,
        as_of=date(2025, 6, 2),
    )
    clean = float(result["clean"])
    assert math.isfinite(clean)
    assert abs(clean - 100.0) < 2.0
    assert result["dirty"] > result["clean"]
    assert Decimal("0.03") < result["ytm"] < Decimal("0.06")


def test_usd_treasury_accrues_over_actual_half_year() -> None:
    result = QuantLibBondPricingEngine().price_bond(
        currency="USD",
        issue_date=date(2026, 1, 15),
        maturity_date=date(2031, 1, 15),
        coupon_rate=Decimal("0.04"),
        face_value=Decimal(100),
        coupon_frequency=2,
        yield_curve_points=[(Decimal(1), Decimal("0.04")), (Decimal(10), Decimal("0.04"))],
        as_of=date(2026, 4, 29),
    )
    # T+1 settles on April 30: 105 of 181 days from January 15 to July 15.
    expected = Decimal(2) * 105 / 181
    assert result["accrued"] == pytest.approx(expected, abs=Decimal("1e-12"))


def test_usd_treasury_discounting_keeps_actual_time_to_payment() -> None:
    # One payment left. The zero curve has no coupon periods: discount the
    # July 15 payment from April 30 settlement using the existing ISDA basis.
    rate = Decimal("0.04")
    bond = {
        "currency": "USD",
        "issue_date": date(2025, 7, 15),
        "maturity_date": date(2026, 7, 15),
        "coupon_rate": rate,
        "face_value": Decimal(100),
        "coupon_frequency": 2,
        "yield_curve_points": [(Decimal(1), rate)],
        "as_of": date(2026, 4, 29),
    }
    result = QuantLibBondPricingEngine().price_bond(**bond)
    expected_dirty = Decimal(102) * (-rate * 76 / 365).exp()
    assert result["dirty"] == pytest.approx(expected_dirty, abs=Decimal("1e-12"))

    # A single curve node makes the key-rate and parallel bumps identical.
    bumped_dirty = Decimal(102) * (-(rate + Decimal("0.0001")) * 76 / 365).exp()
    expected_dv01 = pytest.approx(expected_dirty - bumped_dirty, abs=Decimal("1e-12"))
    risk = QuantLibBondRiskEngine()
    assert risk.dv01(**bond) == expected_dv01
    assert risk.key_rate_durations(**bond)[Decimal(1)] == expected_dv01
