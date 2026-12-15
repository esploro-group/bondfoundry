"""Bond pricing engine."""

from collections.abc import Callable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from ..domain.entities import Cashflow, PricingResult, YieldCurve
from ..models.instrument import DayCountConvention, Instrument
from .cashflow import CashflowEngine


class BondPricingEngine:
    """Engine for bond pricing calculations.

    Calculates clean price, dirty price, accrued interest, and yield to maturity
    using discounted cashflow methodology.
    """

    def __init__(self, cashflow_engine: CashflowEngine | None = None) -> None:
        """Initialize pricing engine.

        Args:
            cashflow_engine: Cashflow generator (created if not provided)
        """
        self.cashflow_engine = cashflow_engine or CashflowEngine()

    def price_bond(
        self,
        instrument: Instrument,
        curve: YieldCurve,
        as_of: date,
        settlement_date: date | None = None,
    ) -> PricingResult:
        """Price a bond using the given yield curve.

        Args:
            instrument: Bond instrument to price
            curve: Yield curve for discounting
            as_of: Valuation date
            settlement_date: Settlement date (defaults to as_of + 2 business days)

        Returns:
            PricingResult with clean price, dirty price, accrued interest
        """
        return self._price_bond(
            instrument, curve.discount_factor, as_of, settlement_date, curve=curve
        )

    def _price_bond(
        self,
        instrument: Instrument,
        discount: Callable[[Decimal], Decimal],
        as_of: date,
        settlement_date: date | None,
        *,
        curve: YieldCurve | None = None,
    ) -> PricingResult:
        # Default settlement is T+2
        if settlement_date is None:
            settlement_date = self._add_business_days(as_of, 2)

        # Generate future cashflows
        cashflows = self.cashflow_engine.generate_cashflows(instrument, settlement_date)

        if not cashflows:
            # No future cashflows - bond has matured
            return PricingResult(
                isin=instrument.isin,
                as_of=as_of,
                clean_price=Decimal("0"),
                dirty_price=Decimal("0"),
                accrued_interest=Decimal("0"),
                yield_to_maturity=None,
            )

        # Calculate dirty price (PV of all cashflows)
        schedule = self._schedule(cashflows, settlement_date, instrument)
        # Coupon accrual and annual YTM stay on the instrument clock.
        discount_schedule = (
            self._schedule(cashflows, settlement_date, instrument, curve)
            if curve and curve.day_count
            else schedule
        )
        dirty_price = self._discount_schedule(discount_schedule, discount)

        # Calculate accrued interest
        accrued = self.cashflow_engine.calculate_accrued_interest(instrument, settlement_date)

        # Clean price = dirty price - accrued interest
        clean_price = dirty_price - accrued

        # Normalize to price per 100 face value
        face_value = instrument.face_value
        clean_price_100 = (clean_price / face_value * Decimal("100")).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )
        dirty_price_100 = (dirty_price / face_value * Decimal("100")).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )
        accrued_100 = (accrued / face_value * Decimal("100")).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )

        # Calculate YTM using clean price
        ytm = self._calculate_ytm(
            instrument, clean_price_100, settlement_date, schedule=schedule, accrued=accrued
        )

        return PricingResult(
            isin=instrument.isin,
            as_of=as_of,
            clean_price=clean_price_100,
            dirty_price=dirty_price_100,
            accrued_interest=accrued_100,
            yield_to_maturity=ytm,
        )

    def price_from_yield(
        self,
        instrument: Instrument,
        yield_rate: Decimal,
        as_of: date,
        settlement_date: date | None = None,
    ) -> PricingResult:
        """Price a bond using a specific yield rate.

        Args:
            instrument: Bond instrument to price
            yield_rate: Yield to maturity as decimal (e.g., 0.05 for 5%)
            as_of: Valuation date
            settlement_date: Settlement date

        Returns:
            PricingResult with calculated prices
        """
        if settlement_date is None:
            settlement_date = self._add_business_days(as_of, 2)

        # Generate cashflows
        cashflows = self.cashflow_engine.generate_cashflows(instrument, settlement_date)

        if not cashflows:
            return PricingResult(
                isin=instrument.isin,
                as_of=as_of,
                clean_price=Decimal("0"),
                dirty_price=Decimal("0"),
                accrued_interest=Decimal("0"),
                yield_to_maturity=yield_rate,
            )

        # Calculate dirty price using flat yield
        dirty_price = self._calculate_pv_from_yield(
            cashflows, yield_rate, settlement_date, instrument
        )

        accrued = self.cashflow_engine.calculate_accrued_interest(instrument, settlement_date)

        clean_price = dirty_price - accrued

        # Normalize to per 100 face value
        face_value = instrument.face_value
        clean_price_100 = (clean_price / face_value * Decimal("100")).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )
        dirty_price_100 = (dirty_price / face_value * Decimal("100")).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )
        accrued_100 = (accrued / face_value * Decimal("100")).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )

        return PricingResult(
            isin=instrument.isin,
            as_of=as_of,
            clean_price=clean_price_100,
            dirty_price=dirty_price_100,
            accrued_interest=accrued_100,
            yield_to_maturity=yield_rate,
        )

    def _schedule(
        self,
        cashflows: list[Cashflow],
        settlement_date: date,
        instrument: Instrument,
        curve: YieldCurve | None = None,
    ) -> list[tuple[Decimal, Decimal]]:
        """Compute each payment time once, independent of the yield or bump."""
        clock = (
            DayCountConvention(curve.day_count)
            if curve and curve.day_count
            else instrument.day_count
        )
        schedule = []
        for cf in cashflows:
            term = self.cashflow_engine.year_fraction(settlement_date, cf.payment_date, clock)
            if term > 0:
                schedule.append((term, cf.amount))
        return schedule

    @staticmethod
    def _discount_schedule(
        schedule: list[tuple[Decimal, Decimal]], discount: Callable[[Decimal], Decimal]
    ) -> Decimal:
        pv = Decimal(0)
        for term, amount in schedule:
            pv += amount * discount(term)
        return pv.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

    def _calculate_pv_from_yield(
        self,
        cashflows: list[Cashflow],
        yield_rate: Decimal,
        settlement_date: date,
        instrument: Instrument,
    ) -> Decimal:
        """Calculate present value using a flat yield rate.

        Args:
            cashflows: List of future cashflows
            yield_rate: Flat yield rate as decimal
            settlement_date: Settlement date
            instrument: Bond instrument

        Returns:
            Present value as Decimal
        """
        pv = Decimal("0")

        for cf in cashflows:
            years_to_cf = self.cashflow_engine.year_fraction(
                settlement_date, cf.payment_date, instrument.day_count
            )

            if years_to_cf <= 0:
                continue

            discount_factor = Decimal("1") / ((Decimal("1") + yield_rate) ** years_to_cf)

            pv += cf.amount * discount_factor

        return pv.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

    def _calculate_ytm(
        self,
        instrument: Instrument,
        clean_price: Decimal,
        settlement_date: date,
        tolerance: Decimal = Decimal("0.00001"),
        max_iterations: int = 100,
        *,
        schedule: list[tuple[Decimal, Decimal]] | None = None,
        accrued: Decimal | None = None,
    ) -> Decimal | None:
        """Calculate yield to maturity using Newton-Raphson method.

        Args:
            instrument: Bond instrument
            clean_price: Clean price per 100 face value
            settlement_date: Settlement date
            tolerance: Convergence tolerance
            max_iterations: Maximum iterations

        Returns:
            Yield to maturity as decimal, or None if not converged
        """
        # Six fractional places preserve four decimals in the desk percentage.
        yield_quantum = Decimal("0.000001")
        # Initial guess based on coupon rate
        ytm = instrument.coupon / Decimal("100")

        if schedule is None:
            cashflows = self.cashflow_engine.generate_cashflows(instrument, settlement_date)
            if not cashflows:
                return None
            schedule = self._schedule(cashflows, settlement_date, instrument)
        # A future payment can still have zero term under 30/360. As with a
        # zero derivative, keep the initial guess rather than reporting maturity.
        if not schedule:
            return ytm.quantize(yield_quantum, rounding=ROUND_HALF_UP)
        if accrued is None:
            accrued = self.cashflow_engine.calculate_accrued_interest(instrument, settlement_date)
        target_dirty = clean_price * instrument.face_value / Decimal("100") + accrued

        # Adjacent payments often have the same time gap. Discount each gap
        # once per trial and accumulate factors in payment order, including
        # a zero gap for principal paid with the last coupon.
        previous = Decimal(0)
        intervals = []
        for term, amount in schedule:
            intervals.append((term - previous, term, amount))
            previous = term

        quantum = Decimal("0.0001")
        for _ in range(max_iterations):
            base = 1 + ytm
            log_discount = -base.ln()
            factors: dict[Decimal, Decimal] = {Decimal(0): Decimal(1)}
            discount = Decimal(1)
            pv = dpv = Decimal(0)
            for gap, term, amount in intervals:
                if gap not in factors:
                    factors[gap] = (gap * log_discount).exp()
                discount *= factors[gap]
                discounted = amount * discount
                pv += discounted
                dpv -= term * discounted
            rounded = pv.quantize(quantum, rounding=ROUND_HALF_UP)
            dpv /= base
            if abs(dpv) < quantum:
                break
            diff = rounded - target_dirty
            if abs(diff) < tolerance:
                break
            ytm -= diff / dpv
            if ytm < Decimal("-0.1") or ytm > 1:
                break
        return ytm.quantize(yield_quantum, rounding=ROUND_HALF_UP)

    @staticmethod
    def _add_business_days(start_date: date, days: int) -> date:
        """Add business days to a date (simple weekend skip).

        Args:
            start_date: Starting date
            days: Number of business days to add

        Returns:
            Resulting date
        """
        result = start_date
        added = 0

        while added < days:
            result = result + __import__("datetime").timedelta(days=1)
            # Skip weekends (5=Saturday, 6=Sunday)
            if result.weekday() < 5:
                added += 1

        return result
