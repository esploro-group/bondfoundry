"""Unit tests for domain entities."""

from datetime import date
from decimal import Decimal

import pytest
from bondfoundry.domain.entities import (
    Cashflow,
    CashflowType,
    CurvePoint,
    PricingResult,
    RiskMeasures,
    ScenarioShift,
    YieldCurve,
)


class TestCashflow:
    """Test Cashflow entity."""

    def test_create_coupon_cashflow(self):
        """Test creating a coupon cashflow."""
        cashflow = Cashflow(
            payment_date=date(2024, 6, 15), amount=Decimal("2.5"), type=CashflowType.COUPON
        )

        assert cashflow.payment_date == date(2024, 6, 15)
        assert cashflow.amount == Decimal("2.5")
        assert cashflow.type == CashflowType.COUPON

    def test_create_principal_cashflow(self):
        """Test creating a principal cashflow."""
        cashflow = Cashflow(
            payment_date=date(2025, 6, 15), amount=Decimal("100"), type=CashflowType.PRINCIPAL
        )

        assert cashflow.type == CashflowType.PRINCIPAL
        assert cashflow.amount == Decimal("100")

    def test_amount_must_be_positive(self):
        """Test that amount must be positive."""
        with pytest.raises(ValueError):
            Cashflow(payment_date=date(2024, 6, 15), amount=Decimal("-1"), type=CashflowType.COUPON)


class TestPricingResult:
    """Test PricingResult entity."""

    def test_create_pricing_result(self):
        """Test creating a pricing result."""
        result = PricingResult(
            isin="US912828XG55",
            as_of=date(2024, 1, 15),
            clean_price=Decimal("98.5"),
            dirty_price=Decimal("99.2"),
            accrued_interest=Decimal("0.7"),
        )

        assert result.isin == "US912828XG55"
        assert result.clean_price == Decimal("98.5")
        assert result.dirty_price == Decimal("99.2")
        assert result.accrued_interest == Decimal("0.7")

    def test_price_difference_property(self):
        """Test price difference calculation."""
        result = PricingResult(
            isin="US912828XG55",
            as_of=date(2024, 1, 15),
            clean_price=Decimal("98.5"),
            dirty_price=Decimal("99.2"),
            accrued_interest=Decimal("0.7"),
        )

        assert result.price_difference == Decimal("0.7")

    def test_prices_must_be_non_negative(self):
        """Test that prices must be non-negative."""
        with pytest.raises(ValueError):
            PricingResult(
                isin="US912828XG55",
                as_of=date(2024, 1, 15),
                clean_price=Decimal("-1"),
                dirty_price=Decimal("99.2"),
                accrued_interest=Decimal("0.7"),
            )


class TestRiskMeasures:
    """Test RiskMeasures entity."""

    def test_create_risk_measures(self):
        """Test creating risk measures."""
        measures = RiskMeasures(
            dv01=Decimal("25.5"),
            duration=Decimal("2.8"),
            scenario_pnl={"parallel_up_100": Decimal("-250.0")},
        )

        assert measures.dv01 == Decimal("25.5")
        assert measures.duration == Decimal("2.8")
        assert measures.scenario_pnl["parallel_up_100"] == Decimal("-250.0")

    def test_duration_must_be_non_negative(self):
        """Test that duration must be non-negative."""
        with pytest.raises(ValueError):
            RiskMeasures(dv01=Decimal("25.5"), duration=Decimal("-1"))


class TestCurvePoint:
    """Test CurvePoint entity."""

    def test_create_curve_point(self):
        """Test creating a curve point."""
        point = CurvePoint(
            term=Decimal("2.0"), rate=Decimal("0.035"), maturity_date=date(2026, 1, 15)
        )

        assert point.term == Decimal("2.0")
        assert point.rate == Decimal("0.035")
        assert point.maturity_date == date(2026, 1, 15)

    def test_rate_percent_property(self):
        """Test rate percentage conversion."""
        point = CurvePoint(
            term=Decimal("2.0"), rate=Decimal("0.035"), maturity_date=date(2026, 1, 15)
        )

        assert point.rate_percent == Decimal("3.5")

    def test_term_must_be_positive(self):
        """Test that term must be positive."""
        with pytest.raises(ValueError):
            CurvePoint(term=Decimal("0"), rate=Decimal("0.035"), maturity_date=date(2026, 1, 15))


class TestYieldCurve:
    """Test YieldCurve entity."""

    def test_create_yield_curve(self):
        """Test creating a yield curve."""
        points = [
            CurvePoint(term=Decimal("1"), rate=Decimal("0.02"), maturity_date=date(2025, 1, 15)),
            CurvePoint(term=Decimal("2"), rate=Decimal("0.025"), maturity_date=date(2026, 1, 15)),
            CurvePoint(term=Decimal("5"), rate=Decimal("0.035"), maturity_date=date(2029, 1, 15)),
        ]

        curve = YieldCurve(date=date(2024, 1, 15), currency="USD", points=points, type="PAR")

        assert curve.date == date(2024, 1, 15)
        assert curve.currency == "USD"
        assert len(curve.points) == 3
        assert curve.type == "PAR"

    def test_terms_property(self):
        """Test terms property returns sorted terms."""
        points = [
            CurvePoint(term=Decimal("5"), rate=Decimal("0.035"), maturity_date=date(2029, 1, 15)),
            CurvePoint(term=Decimal("1"), rate=Decimal("0.02"), maturity_date=date(2025, 1, 15)),
            CurvePoint(term=Decimal("2"), rate=Decimal("0.025"), maturity_date=date(2026, 1, 15)),
        ]

        curve = YieldCurve(date=date(2024, 1, 15), currency="USD", points=points)

        assert curve.terms == [Decimal("1"), Decimal("2"), Decimal("5")]

    def test_get_rate_exact_match(self):
        """Test getting rate for exact term match."""
        points = [
            CurvePoint(term=Decimal("1"), rate=Decimal("0.02"), maturity_date=date(2025, 1, 15)),
            CurvePoint(term=Decimal("2"), rate=Decimal("0.025"), maturity_date=date(2026, 1, 15)),
        ]

        curve = YieldCurve(date=date(2024, 1, 15), currency="USD", points=points)

        assert curve.get_rate(Decimal("2")) == Decimal("0.025")

    def test_get_rate_interpolation(self):
        """Test getting rate with linear interpolation."""
        points = [
            CurvePoint(term=Decimal("1"), rate=Decimal("0.02"), maturity_date=date(2025, 1, 15)),
            CurvePoint(term=Decimal("3"), rate=Decimal("0.03"), maturity_date=date(2027, 1, 15)),
        ]

        curve = YieldCurve(date=date(2024, 1, 15), currency="USD", points=points)

        # Should interpolate to 0.025 (midpoint)
        assert curve.get_rate(Decimal("2")) == Decimal("0.025")

    def test_get_rate_extrapolation(self):
        """Test getting rate with extrapolation."""
        points = [
            CurvePoint(term=Decimal("1"), rate=Decimal("0.02"), maturity_date=date(2025, 1, 15)),
            CurvePoint(term=Decimal("2"), rate=Decimal("0.025"), maturity_date=date(2026, 1, 15)),
        ]

        curve = YieldCurve(date=date(2024, 1, 15), currency="USD", points=points)

        # Extrapolation: below range should return first rate
        assert curve.get_rate(Decimal("0.5")) == Decimal("0.02")

        # Extrapolation: above range should return last rate
        assert curve.get_rate(Decimal("10")) == Decimal("0.025")

    def test_discount_factor(self):
        """Test discount factor calculation."""
        points = [
            CurvePoint(term=Decimal("1"), rate=Decimal("0.05"), maturity_date=date(2025, 1, 15))
        ]

        curve = YieldCurve(date=date(2024, 1, 15), currency="USD", points=points)

        # DF = 1 / (1 + 0.05)^1 = 1 / 1.05 ≈ 0.952381
        df = curve.discount_factor(Decimal("1"))
        expected = Decimal("1") / (Decimal("1.05"))
        assert abs(df - expected) < Decimal("0.000001")

    def test_currency_length_validation(self):
        """Test currency code length validation."""
        points = [
            CurvePoint(term=Decimal("1"), rate=Decimal("0.02"), maturity_date=date(2025, 1, 15))
        ]

        with pytest.raises(ValueError):
            YieldCurve(
                date=date(2024, 1, 15),
                currency="US",  # Too short
                points=points,
            )

        with pytest.raises(ValueError):
            YieldCurve(
                date=date(2024, 1, 15),
                currency="USDX",  # Too long
                points=points,
            )

    def test_must_have_points(self):
        """Test that curve must have at least one point."""
        with pytest.raises(ValueError):
            YieldCurve(date=date(2024, 1, 15), currency="USD", points=[])


class TestScenarioShift:
    """Test ScenarioShift entity."""

    def test_create_parallel_shift(self):
        """Test creating a parallel shift scenario."""
        shift = ScenarioShift(
            name="Parallel Up 100bp", shift_type="parallel", magnitude=Decimal("100")
        )

        assert shift.name == "Parallel Up 100bp"
        assert shift.shift_type == "parallel"
        assert shift.magnitude == Decimal("100")
        assert shift.term_structure is None

    def test_create_custom_shift(self):
        """Test creating a custom shift scenario."""
        shift = ScenarioShift(
            name="Custom Twist",
            shift_type="custom",
            magnitude=Decimal("50"),
            term_structure={Decimal("1"): Decimal("25"), Decimal("5"): Decimal("75")},
        )

        assert shift.shift_type == "custom"
        assert shift.term_structure[Decimal("1")] == Decimal("25")
        assert shift.term_structure[Decimal("5")] == Decimal("75")

    @pytest.mark.parametrize("term_structure", [None, {}])
    def test_custom_shift_requires_non_empty_term_structure(self, term_structure):
        """Test that custom shifts reject missing or empty term_structure."""
        from pydantic import ValidationError

        with pytest.raises(ValidationError, match="custom shift needs a non-empty term_structure"):
            ScenarioShift(
                name="Invalid Custom",
                shift_type="custom",
                magnitude=Decimal("100"),
                term_structure=term_structure,
            )
