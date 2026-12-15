"""Bond risk calculation engine."""

from collections.abc import Callable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from ..domain.entities import (
    CurvePoint,
    KeyRateDuration,
    RiskMeasures,
    ScenarioShift,
    YieldCurve,
)
from ..models.instrument import Instrument, InstrumentType
from .cashflow import CashflowEngine
from .pricing import BondPricingEngine

# _discount_schedule rounds the total PV to four places. Use a large face
# so that rounding is negligible even in the second difference at ±1 bp.
_REF_FACE = Decimal("100000000")
_BP = Decimal("0.0001")


class _Valuer:
    """Reprice one reference-face schedule without going through a per-100 quote."""

    def __init__(self, pricing: BondPricingEngine, instrument: Instrument, as_of: date) -> None:
        self.pricing = pricing
        self.instrument = instrument
        self.settle = pricing._add_business_days(as_of, 2)
        flows = pricing.cashflow_engine.generate_cashflows(
            instrument, self.settle, face_value=_REF_FACE
        )
        self.schedule = pricing._schedule(flows, self.settle, instrument)

    def _project(self, curve: YieldCurve) -> list[tuple[Decimal, Decimal]]:
        """Project future FRN resets on the rate curve before applying any discount spread."""
        inst = self.instrument
        if getattr(inst, "instrument_type", None) != InstrumentType.FLOATING or not self.schedule:
            return self.schedule

        # CashflowEngine emits coupons in date order followed by principal.
        # A period already under way keeps its assumed fixing. Future periods
        # earn the forward return DF(start)/DF(end)-1 plus the contractual margin.
        engine = self.pricing.cashflow_engine
        months = engine.FREQUENCY_MONTHS.get(inst.frequency, 12)
        margin = (inst.spread_bps or Decimal(0)) * _BP / (12 // months)
        start = (
            engine.year_fraction(self.settle, inst.issue_date, inst.day_count)
            if inst.issue_date > self.settle
            else Decimal(0)
        )
        projected = []
        for end, amount in self.schedule[:-1]:
            if start > 0:
                forward = curve.discount_factor(start) / curve.discount_factor(end) - 1
                amount = _REF_FACE * (forward + margin)
            projected.append((end, amount))
            start = end
        projected.append(self.schedule[-1])
        return projected

    def pv(self, curve: YieldCurve) -> Decimal:
        return self.pricing._discount_schedule(self._project(curve), curve.discount_factor)

    def spread_pvs(self, curve: YieldCurve) -> tuple[Decimal, Decimal]:
        """Widen and tighten discount spreads without moving any reset."""
        schedule = self._project(curve)

        def bumped(spread: Decimal) -> Decimal:
            return self.pricing._discount_schedule(
                schedule, lambda term: curve.discount_factor(term, spread=spread)
            )

        return bumped(_BP), bumped(-_BP)

    def cs01(self, curve: YieldCurve, notional: Decimal) -> Decimal:
        up, down = self.spread_pvs(curve)
        change = (down - up) / 2 * (notional / _REF_FACE)
        return change.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

    def discounted_pv(self, discount: Callable[[Decimal], Decimal]) -> Decimal:
        return self.pricing._discount_schedule(self.schedule, discount)


def _central_risk(
    base: Decimal, up: Decimal, down: Decimal, notional: Decimal
) -> tuple[Decimal, Decimal, Decimal]:
    """DV01, modified duration and convexity before output rounding."""
    dv01 = (down - up) / 2 * (notional / _REF_FACE)
    if base <= 0:
        return dv01, Decimal(0), Decimal(0)
    duration = (down - up) / (2 * base * _BP)
    convexity = (up + down - 2 * base) / (base * _BP * _BP)
    return dv01, duration, convexity


class BondRiskEngine:
    """Engine for bond risk calculations.

    Calculates DV01, modified duration, convexity, and scenario P&L
    using standard fixed-income risk methodologies.
    """

    # Basis point shift for DV01 calculation
    BP_SHIFT = _BP

    def __init__(
        self,
        pricing_engine: BondPricingEngine | None = None,
        cashflow_engine: CashflowEngine | None = None,
    ) -> None:
        """Initialize risk engine.

        Args:
            pricing_engine: Pricing engine instance
            cashflow_engine: Cashflow engine instance
        """
        self.cashflow_engine = cashflow_engine or CashflowEngine()
        self.pricing_engine = pricing_engine or BondPricingEngine(self.cashflow_engine)

    def calculate_dv01(
        self,
        instrument: Instrument,
        curve: YieldCurve,
        as_of: date,
        position_size: Decimal = Decimal("1"),
    ) -> Decimal:
        """Calculate DV01 (dollar value of 1 basis point).

        DV01 measures the change in value for a 1bp parallel shift in rates.

        Args:
            instrument: Bond instrument
            curve: Yield curve
            as_of: Valuation date
            position_size: Position notional (default 1)

        Returns:
            DV01 in dollar terms
        """
        return self.calculate_risk_measures(instrument, curve, as_of, position_size).dv01

    def calculate_duration(
        self,
        instrument: Instrument,
        curve: YieldCurve,
        as_of: date,
    ) -> Decimal:
        """Calculate modified duration.

        Modified duration measures percentage price sensitivity to yield changes.

        Args:
            instrument: Bond instrument
            curve: Yield curve
            as_of: Valuation date

        Returns:
            Modified duration in years
        """
        return self.calculate_risk_measures(instrument, curve, as_of).duration

    def calculate_convexity(
        self,
        instrument: Instrument,
        curve: YieldCurve,
        as_of: date,
    ) -> Decimal:
        """Calculate convexity.

        Convexity measures the curvature of price-yield relationship.

        Args:
            instrument: Bond instrument
            curve: Yield curve
            as_of: Valuation date

        Returns:
            Convexity measure
        """
        measures = self.calculate_risk_measures(instrument, curve, as_of)
        assert measures.convexity is not None
        return measures.convexity

    def calculate_spread_dv01(
        self,
        instrument: Instrument,
        curve: YieldCurve,
        as_of: date,
        position_size: Decimal = Decimal("1"),
    ) -> Decimal:
        """Calculate Spread DV01 (CS01) - credit spread sensitivity.

        Spread DV01 measures the change in value for a 1bp change in credit spread.
        For fixed rate bonds, this is similar to rate DV01 but conceptually represents
        sensitivity to spread widening/tightening.

        For floating rate notes, spread DV01 is the primary risk measure since
        rate risk resets with each coupon period.

        Args:
            instrument: Bond instrument
            curve: Yield curve
            as_of: Valuation date
            position_size: Position notional (default 1)

        Returns:
            Spread DV01 in dollar terms
        """
        valuer = _Valuer(self.pricing_engine, instrument, as_of)
        return valuer.cs01(curve, position_size * instrument.face_value)

    # Standard key rate tenors for bucket analysis
    DEFAULT_KEY_RATE_TENORS = [
        Decimal("0.5"),  # 6M
        Decimal("1"),  # 1Y
        Decimal("2"),  # 2Y
        Decimal("3"),  # 3Y
        Decimal("5"),  # 5Y
        Decimal("7"),  # 7Y
        Decimal("10"),  # 10Y
        Decimal("20"),  # 20Y
        Decimal("30"),  # 30Y
    ]

    def calculate_key_rate_durations(
        self,
        instrument: Instrument,
        curve: YieldCurve,
        as_of: date,
        position_size: Decimal = Decimal("1"),
        tenors: list[Decimal] | None = None,
    ) -> list[KeyRateDuration]:
        """Calculate key rate durations for specific tenor buckets.

        Key rate duration measures the sensitivity of bond price to a 1bp shift
        at a specific point on the yield curve, keeping other points unchanged.
        This provides granular insight into where rate risk is concentrated.

        Args:
            instrument: Bond instrument
            curve: Yield curve
            as_of: Valuation date
            position_size: Position notional (default 1)
            tenors: List of tenors to calculate KRDs for (default: standard buckets)

        Returns:
            List of KeyRateDuration for each tenor bucket
        """
        valuer = _Valuer(self.pricing_engine, instrument, as_of)
        return self._key_rates(
            valuer, curve, valuer.pv(curve), position_size * instrument.face_value, tenors
        )

    def _key_rates(
        self,
        valuer: _Valuer,
        curve: YieldCurve,
        base_price: Decimal,
        notional: Decimal,
        tenors: list[Decimal] | None = None,
    ) -> list[KeyRateDuration]:
        if tenors is None:
            tenors = self.DEFAULT_KEY_RATE_TENORS

        if base_price <= 0:
            return []

        key_rate_durations: list[KeyRateDuration] = []

        for tenor in tenors:
            up = valuer.pv(self._shift_single_tenor(curve, tenor, _BP))
            down = valuer.pv(self._shift_single_tenor(curve, tenor, -_BP))
            krd_dv01, krd, _ = _central_risk(base_price, up, down, notional)

            key_rate_durations.append(
                KeyRateDuration(
                    tenor=tenor,
                    duration=krd.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
                    dv01=krd_dv01.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
                )
            )

        return key_rate_durations

    def _shift_single_tenor(
        self,
        curve: YieldCurve,
        target_tenor: Decimal,
        shift: Decimal,
    ) -> YieldCurve:
        """Shift a single tenor point on the curve.

        Uses triangular interpolation: the shift peaks at the target tenor
        and linearly decays to zero at adjacent tenors.

        Args:
            curve: Original yield curve
            target_tenor: Tenor to shift
            shift: Shift amount in decimal (e.g., 0.0001 for 1bp)

        Returns:
            New curve with single tenor shifted
        """
        sorted_points = sorted(curve.points, key=lambda p: p.term)
        available_tenors = [p.term for p in sorted_points]

        # Find adjacent tenors for triangular interpolation
        lower_tenor = None
        upper_tenor = None
        for t in available_tenors:
            if t < target_tenor:
                lower_tenor = t
            elif t > target_tenor and upper_tenor is None:
                upper_tenor = t
                break

        shifted_points = []
        for p in sorted_points:
            # Calculate weight for this point
            weight = Decimal("0")

            if p.term == target_tenor:
                weight = Decimal("1")
            elif lower_tenor is not None and upper_tenor is not None:
                # Triangular weighting
                if lower_tenor <= p.term <= target_tenor and target_tenor != lower_tenor:
                    weight = (p.term - lower_tenor) / (target_tenor - lower_tenor)
                elif target_tenor <= p.term <= upper_tenor and upper_tenor != target_tenor:
                    weight = (upper_tenor - p.term) / (upper_tenor - target_tenor)
            elif lower_tenor is None and p.term <= target_tenor:
                # No lower bound - flat weight up to target
                weight = Decimal("1")
            elif upper_tenor is None and p.term >= target_tenor:
                # No upper bound - flat weight from target
                weight = Decimal("1")

            point_shift = shift * weight
            shifted_points.append(
                CurvePoint(
                    term=p.term,
                    rate=p.rate + point_shift,
                    maturity_date=p.maturity_date,
                )
            )

        return YieldCurve(
            date=curve.date,
            currency=curve.currency,
            points=shifted_points,
            type=curve.type,
        )

    def calculate_risk_measures(
        self,
        instrument: Instrument,
        curve: YieldCurve,
        as_of: date,
        position_size: Decimal = Decimal("1"),
        include_key_rate_durations: bool = False,
    ) -> RiskMeasures:
        """Calculate comprehensive risk measures for a bond.

        Args:
            instrument: Bond instrument
            curve: Yield curve
            as_of: Valuation date
            position_size: Position notional
            include_key_rate_durations: Whether to calculate KRDs (more expensive)

        Returns:
            RiskMeasures with DV01, duration, convexity, spread_dv01, and optionally KRDs
        """
        valuer = _Valuer(self.pricing_engine, instrument, as_of)
        notional = position_size * instrument.face_value
        base = valuer.pv(curve)
        up = valuer.pv(self._shift_curve(curve, _BP))
        down = valuer.pv(self._shift_curve(curve, -_BP))
        dv01, duration, convexity = _central_risk(base, up, down, notional)
        dv01 = dv01.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        return RiskMeasures(
            dv01=dv01,
            duration=duration.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
            convexity=convexity.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            spread_dv01=valuer.cs01(curve, notional),
            key_rate_durations=self._key_rates(valuer, curve, base, notional)
            if include_key_rate_durations
            else None,
        )

    def run_scenario(
        self,
        instrument: Instrument,
        curve: YieldCurve,
        shift: ScenarioShift,
        as_of: date,
        position_size: Decimal = Decimal("1"),
    ) -> Decimal:
        """Run scenario analysis on a single instrument.

        Args:
            instrument: Bond instrument
            curve: Base yield curve
            shift: Scenario shift to apply
            as_of: Valuation date
            position_size: Position notional

        Returns:
            Scenario P&L in dollar terms
        """
        valuer = _Valuer(self.pricing_engine, instrument, as_of)
        shifted_curve = self._apply_scenario_shift(curve, shift)
        scale = position_size * instrument.face_value / _REF_FACE
        pnl = (valuer.pv(shifted_curve) - valuer.pv(curve)) * scale
        return pnl.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def run_parallel_shift_ladder(
        self,
        instrument: Instrument,
        curve: YieldCurve,
        as_of: date,
        shifts_bp: list[int] | None = None,
        position_size: Decimal = Decimal("1"),
    ) -> dict[int, Decimal]:
        """Run parallel shift ladder analysis.

        Args:
            instrument: Bond instrument
            curve: Base yield curve
            as_of: Valuation date
            shifts_bp: List of shifts in basis points
            position_size: Position notional

        Returns:
            Dictionary mapping shift (bp) to P&L
        """
        if shifts_bp is None:
            shifts_bp = [-100, -50, -25, -10, 10, 25, 50, 100]
        valuer = _Valuer(self.pricing_engine, instrument, as_of)
        base = valuer.pv(curve)
        scale = position_size * instrument.face_value / _REF_FACE
        results: dict[int, Decimal] = {}
        for shift_bp in shifts_bp:
            shifted = self._shift_curve(curve, Decimal(shift_bp) * _BP)
            pnl = (valuer.pv(shifted) - base) * scale
            results[shift_bp] = pnl.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return results

    def _shift_curve(self, curve: YieldCurve, shift: Decimal) -> YieldCurve:
        """Apply a parallel shift to a yield curve.

        Args:
            curve: Original yield curve
            shift: Shift amount in decimal (e.g., 0.0001 for 1bp)

        Returns:
            New shifted yield curve
        """
        shifted_points = [
            CurvePoint(
                term=p.term,
                rate=p.rate + shift,
                maturity_date=p.maturity_date,
            )
            for p in curve.points
        ]

        return YieldCurve(
            date=curve.date,
            currency=curve.currency,
            points=shifted_points,
            type=curve.type,
        )

    def _apply_scenario_shift(
        self,
        curve: YieldCurve,
        shift: ScenarioShift,
    ) -> YieldCurve:
        """Apply a scenario shift to a yield curve.

        Args:
            curve: Original yield curve
            shift: Scenario shift specification

        Returns:
            Shifted yield curve
        """
        # Convert basis points to decimal
        shift_decimal = shift.magnitude / Decimal("10000")

        if shift.shift_type == "parallel":
            return self._shift_curve(curve, shift_decimal)

        elif shift.shift_type == "twist":
            # Twist: short end down, long end up (or vice versa)
            # Linear interpolation from -shift at 0Y to +shift at 30Y
            shifted_points = []
            for p in curve.points:
                # Normalize term to 0-1 range over 30 years
                term_factor = float(p.term) / 30.0
                point_shift = shift_decimal * Decimal(str(2 * term_factor - 1))
                shifted_points.append(
                    CurvePoint(
                        term=p.term,
                        rate=p.rate + point_shift,
                        maturity_date=p.maturity_date,
                    )
                )
            return YieldCurve(
                date=curve.date,
                currency=curve.currency,
                points=shifted_points,
                type=curve.type,
            )

        elif shift.shift_type == "butterfly":
            # Butterfly: middle of curve moves opposite to wings
            shifted_points = []
            for p in curve.points:
                # Peak at 5-7 year point
                term_float = float(p.term)
                if term_float <= 2:
                    factor = Decimal("1")  # Short end up
                elif term_float <= 10:
                    # Middle down
                    factor = Decimal("-1") * (
                        Decimal("1") - abs(Decimal(str(term_float)) - Decimal("6")) / Decimal("4")
                    )
                else:
                    factor = Decimal("1")  # Long end up

                point_shift = shift_decimal * factor
                shifted_points.append(
                    CurvePoint(
                        term=p.term,
                        rate=p.rate + point_shift,
                        maturity_date=p.maturity_date,
                    )
                )
            return YieldCurve(
                date=curve.date,
                currency=curve.currency,
                points=shifted_points,
                type=curve.type,
            )

        elif shift.shift_type == "custom" and shift.term_structure:
            # Custom shift with term-specific adjustments
            shifted_points = []
            for p in curve.points:
                custom_shift = shift.term_structure.get(p.term, Decimal("0"))
                custom_shift_decimal = custom_shift / Decimal("10000")
                shifted_points.append(
                    CurvePoint(
                        term=p.term,
                        rate=p.rate + custom_shift_decimal,
                        maturity_date=p.maturity_date,
                    )
                )
            return YieldCurve(
                date=curve.date,
                currency=curve.currency,
                points=shifted_points,
                type=curve.type,
            )

        else:
            # Default to parallel
            return self._shift_curve(curve, shift_decimal)
