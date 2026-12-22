"""Cashflow generation engine for fixed-income instruments."""

from calendar import monthrange
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from ..domain.entities import Cashflow, CashflowType
from ..models.instrument import (
    CouponFrequency,
    DayCountConvention,
    Instrument,
    InstrumentType,
)


def coupon_schedule(maturity: date, start: date, months: int) -> tuple[date, tuple[date, ...]]:
    """Last regular date at/before start and subsequent payments, oldest first.

    Step backwards one period at a time to retain relativedelta's month-end clipping.
    """
    if months <= 0:
        raise ValueError("coupon period must be positive")
    dates = []
    current = maturity
    while current > start:
        dates.append(current)
        year, month = divmod(current.year * 12 + current.month - 1 - months, 12)
        day = current.day
        if day > 28:
            day = min(day, monthrange(year, month + 1)[1])
        current = date(year, month + 1, day)
    return current, tuple(reversed(dates))


class CashflowEngine:
    """Engine for generating bond cashflows.

    Generates coupon and principal cashflows based on instrument
    characteristics including frequency, day count convention, and dates.

    Supports:
    - Fixed rate bonds: Coupon = face_value * coupon_rate / payments_per_year
    - Floating rate notes: Coupon = face_value * (reference_rate + spread) / payments_per_year
    - Zero coupon bonds: No coupons, only principal at maturity
    """

    # Coupon frequency to months mapping
    FREQUENCY_MONTHS = {
        CouponFrequency.ANNUAL: 12,
        CouponFrequency.SEMIANNUAL: 6,
        CouponFrequency.QUARTERLY: 3,
        CouponFrequency.MONTHLY: 1,
    }

    def generate_cashflows(
        self,
        instrument: Instrument,
        as_of: date,
        reference_rate: Decimal | None = None,
        current_cpi: Decimal | None = None,
        *,
        face_value: Decimal | None = None,
    ) -> list[Cashflow]:
        """Generate all future cashflows for an instrument.

        Args:
            instrument: Bond instrument
            as_of: Valuation date (only cashflows after this date returned)
            reference_rate: Current reference rate for FRNs (as decimal, e.g., 0.05 for 5%)
                           If None, uses a default assumption based on instrument spread.
            current_cpi: Current CPI value for inflation-linked bonds. If None, uses
                        a default assumption (5% inflation since issuance).
            face_value: Optional reference face for risk, applied before coupon rounding.

        Returns:
            List of future cashflows (coupons + principal)
        """
        if face_value is None:
            face_value = instrument.face_value
        cashflows: list[Cashflow] = []

        # Handle zero coupon bonds - no coupons, only principal
        instrument_type = getattr(instrument, "instrument_type", None)
        if instrument_type == InstrumentType.ZERO_COUPON:
            if instrument.maturity_date > as_of:
                cashflows.append(
                    Cashflow(
                        payment_date=instrument.maturity_date,
                        amount=face_value,
                        type=CashflowType.PRINCIPAL,
                    )
                )
            return cashflows

        # Calculate index ratio for inflation-linked bonds
        index_ratio = self._calculate_index_ratio(instrument, current_cpi)

        # Generate coupon cashflows
        coupon_dates = self._generate_coupon_dates(instrument)
        coupon_amount = self._calculate_coupon_amount(
            instrument, reference_rate, face_value=face_value
        )

        # Apply index ratio to coupons for inflation-linked bonds
        if instrument_type == InstrumentType.INFLATION_LINKED:
            coupon_amount = (coupon_amount * index_ratio).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )

        for payment_date in coupon_dates:
            if payment_date > as_of:
                cashflows.append(
                    Cashflow(
                        payment_date=payment_date,
                        amount=coupon_amount,
                        type=CashflowType.COUPON,
                    )
                )

        # Add principal at maturity (inflation-adjusted for linkers)
        if instrument.maturity_date > as_of:
            principal_amount = face_value
            if instrument_type == InstrumentType.INFLATION_LINKED:
                principal_amount = (face_value * index_ratio).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            cashflows.append(
                Cashflow(
                    payment_date=instrument.maturity_date,
                    amount=principal_amount,
                    type=CashflowType.PRINCIPAL,
                )
            )

        # Sort by payment date
        return sorted(cashflows, key=lambda cf: cf.payment_date)

    def _calculate_index_ratio(
        self,
        instrument: Instrument,
        current_cpi: Decimal | None = None,
    ) -> Decimal:
        """Calculate the index ratio for inflation-linked bonds.

        Index ratio = current_cpi / base_cpi

        Args:
            instrument: Bond instrument
            current_cpi: Current CPI value

        Returns:
            Index ratio (1.0 for non-inflation-linked bonds)
        """
        instrument_type = getattr(instrument, "instrument_type", None)
        if instrument_type != InstrumentType.INFLATION_LINKED:
            return Decimal("1")

        base_cpi = getattr(instrument, "base_cpi", None)
        deflation_floor = getattr(instrument, "deflation_floor", True)

        if base_cpi is None or base_cpi == 0:
            # Default to no adjustment if base CPI not set
            return Decimal("1")

        if current_cpi is None:
            # Default assumption: 5% cumulative inflation since issuance
            current_cpi = base_cpi * Decimal("1.05")

        # Calculate index ratio with explicit Decimal type
        index_ratio: Decimal = Decimal(str(current_cpi)) / Decimal(str(base_cpi))

        # Apply deflation floor if enabled
        if deflation_floor and index_ratio < Decimal("1"):
            index_ratio = Decimal("1")

        return index_ratio

    def calculate_accrued_interest(
        self,
        instrument: Instrument,
        settlement_date: date,
        reference_rate: Decimal | None = None,
        current_cpi: Decimal | None = None,
    ) -> Decimal:
        """Calculate accrued interest as of settlement date.

        For fixed rate bonds, uses the instrument's coupon rate.
        For floating rate notes, uses reference_rate + spread.
        For zero coupon bonds, returns zero.
        For inflation-linked bonds, adjusts by the index ratio.

        Args:
            instrument: Bond instrument
            settlement_date: Settlement date for accrual calculation
            reference_rate: Current reference rate for FRNs (as decimal)
            current_cpi: Current CPI for inflation-linked bonds

        Returns:
            Accrued interest amount per face value unit
        """
        # Zero coupon bonds have no accrued interest
        instrument_type = getattr(instrument, "instrument_type", None)
        if instrument_type == InstrumentType.ZERO_COUPON:
            return Decimal("0")

        if settlement_date <= instrument.issue_date:
            return Decimal("0")

        if settlement_date >= instrument.maturity_date:
            return Decimal("0")

        # Find the previous and next coupon dates
        prev_coupon, next_coupon = self._find_surrounding_coupon_dates(instrument, settlement_date)

        # Calculate day count fraction
        accrual_days = self._day_count(prev_coupon, settlement_date, instrument.day_count)
        period_days = self._day_count(prev_coupon, next_coupon, instrument.day_count)

        if period_days == 0:
            return Decimal("0")

        # Accrued = coupon * (days accrued / days in period)
        coupon_amount = self._calculate_coupon_amount(instrument, reference_rate)
        accrued = coupon_amount * Decimal(accrual_days) / Decimal(period_days)

        # Apply index ratio for inflation-linked bonds
        if instrument_type == InstrumentType.INFLATION_LINKED:
            index_ratio = self._calculate_index_ratio(instrument, current_cpi)
            accrued = accrued * index_ratio

        return accrued.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

    def _generate_coupon_dates(self, instrument: Instrument) -> list[date]:
        """Generate all coupon payment dates from issue to maturity.

        Args:
            instrument: Bond instrument

        Returns:
            List of coupon payment dates
        """
        months = self.FREQUENCY_MONTHS.get(instrument.frequency, 12)
        _, payments = coupon_schedule(instrument.maturity_date, instrument.issue_date, months)
        return list(payments)

    def _calculate_coupon_amount(
        self,
        instrument: Instrument,
        reference_rate: Decimal | None = None,
        *,
        face_value: Decimal | None = None,
    ) -> Decimal:
        """Calculate periodic coupon payment amount.

        For fixed rate bonds, uses the instrument's coupon rate.
        For floating rate notes, uses reference_rate + spread.

        Args:
            instrument: Bond instrument
            reference_rate: Current reference rate for FRNs (as decimal)

        Returns:
            Coupon amount per period
        """
        # Number of payments per year
        payments_per_year = Decimal(12 // self.FREQUENCY_MONTHS.get(instrument.frequency, 12))

        # Determine annual coupon rate
        instrument_type = getattr(instrument, "instrument_type", None)
        is_floating = instrument_type == InstrumentType.FLOATING

        if is_floating:
            # Floating rate note: coupon = reference_rate + spread
            # spread_bps is in basis points, convert to percentage
            spread_bps = getattr(instrument, "spread_bps", None) or Decimal("0")
            spread_pct = spread_bps / Decimal("100")  # Convert bps to percentage

            if reference_rate is not None:
                # Reference rate is in decimal (e.g., 0.05 for 5%)
                ref_rate_pct = reference_rate * Decimal("100")
            else:
                # Default assumption: use a reasonable market rate (e.g., 4%)
                ref_rate_pct = Decimal("4.0")

            annual_rate = ref_rate_pct + spread_pct
        else:
            # Fixed rate bond: use the coupon rate directly
            annual_rate = instrument.coupon

        if face_value is None:
            face_value = instrument.face_value
        annual_coupon = face_value * annual_rate / Decimal("100")
        return (annual_coupon / payments_per_year).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )

    def calculate_frn_coupon(
        self,
        instrument: Instrument,
        reference_rate: Decimal,
    ) -> Decimal:
        """Calculate FRN coupon for a given reference rate.

        This is a convenience method for explicitly calculating floating rate coupons.

        Args:
            instrument: Floating rate note instrument
            reference_rate: Current reference rate (as decimal, e.g., 0.05 for 5%)

        Returns:
            Coupon amount per period

        Raises:
            ValueError: If ``instrument`` is not a floating rate note.
        """
        if getattr(instrument, "instrument_type", None) != InstrumentType.FLOATING:
            raise ValueError("calculate_frn_coupon needs a floating rate note")
        return self._calculate_coupon_amount(instrument, reference_rate)

    def _find_surrounding_coupon_dates(
        self,
        instrument: Instrument,
        target_date: date,
    ) -> tuple[date, date]:
        """Find the coupon dates before and after target date.

        Args:
            instrument: Bond instrument
            target_date: Date to find surrounding coupons for

        Returns:
            Tuple of (previous_coupon_date, next_coupon_date)
        """
        coupon_dates = self._generate_coupon_dates(instrument)

        # Add issue date as a reference point for first period
        all_dates = [instrument.issue_date, *coupon_dates]

        prev_date = instrument.issue_date
        next_date = instrument.maturity_date

        for d in all_dates:
            if d <= target_date:
                prev_date = d
            if d > target_date:
                next_date = d
                break

        return prev_date, next_date

    def _day_count(
        self,
        start_date: date,
        end_date: date,
        convention: DayCountConvention,
    ) -> int:
        """Calculate day count between two dates using specified convention.

        Args:
            start_date: Start of period
            end_date: End of period
            convention: Day count convention

        Returns:
            Number of days per convention
        """
        if (
            convention == DayCountConvention.ACT_ACT
            or convention == DayCountConvention.ACT_360
            or convention == DayCountConvention.ACT_365
        ):
            return (end_date - start_date).days

        elif convention in (DayCountConvention.THIRTY_360, DayCountConvention.THIRTY_E_360):
            # 30/360 conventions
            d1 = min(start_date.day, 30)
            d2 = min(end_date.day, 30) if d1 == 30 else end_date.day

            if convention == DayCountConvention.THIRTY_E_360:
                d1 = min(start_date.day, 30)
                d2 = min(end_date.day, 30)

            return (
                360 * (end_date.year - start_date.year)
                + 30 * (end_date.month - start_date.month)
                + (d2 - d1)
            )

        else:
            # Default to actual days
            return (end_date - start_date).days

    def year_fraction(
        self,
        start_date: date,
        end_date: date,
        convention: DayCountConvention,
    ) -> Decimal:
        """Calculate year fraction between two dates.

        Args:
            start_date: Start of period
            end_date: End of period
            convention: Day count convention

        Returns:
            Fraction of year as Decimal
        """
        if convention == DayCountConvention.ACT_ACT:
            # ACT/ACT ISDA: each day in [start, end) belongs to its own calendar year.
            if end_date < start_date:
                return -self.year_fraction(end_date, start_date, convention)

            start_days = 366 if self._is_leap_year(start_date.year) else 365
            if start_date.year == end_date.year:
                return Decimal((end_date - start_date).days) / start_days

            # Each complete intervening year contributes exactly one.
            first = (date(start_date.year + 1, 1, 1) - start_date).days
            whole_years = end_date.year - start_date.year - 1
            last = (end_date - date(end_date.year, 1, 1)).days
            end_days = 366 if self._is_leap_year(end_date.year) else 365
            return Decimal(first) / start_days + whole_years + Decimal(last) / end_days

        days = self._day_count(start_date, end_date, convention)
        if convention == DayCountConvention.ACT_360:
            return Decimal(days) / Decimal(360)

        elif convention == DayCountConvention.ACT_365:
            return Decimal(days) / Decimal(365)

        elif convention in (DayCountConvention.THIRTY_360, DayCountConvention.THIRTY_E_360):
            return Decimal(days) / Decimal(360)

        else:
            return Decimal(days) / Decimal(365)

    @staticmethod
    def _is_leap_year(year: int) -> bool:
        """Check if year is a leap year."""
        return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
