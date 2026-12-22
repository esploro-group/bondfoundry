"""Domain entities and value objects."""

from datetime import date
from decimal import Decimal
from enum import Enum
from itertools import pairwise
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CashflowType(str, Enum):
    """Type of cashflow."""

    COUPON = "coupon"
    PRINCIPAL = "principal"


class Cashflow(BaseModel):
    """Represents a bond cashflow."""

    model_config = ConfigDict(frozen=True)

    payment_date: date
    amount: Decimal = Field(gt=0)
    type: CashflowType


class PricingResult(BaseModel):
    """Result of bond pricing calculation."""

    model_config = ConfigDict(frozen=True)

    isin: str
    as_of: date
    clean_price: Decimal = Field(ge=0)
    dirty_price: Decimal = Field(ge=0)
    accrued_interest: Decimal = Field(ge=0)
    yield_to_maturity: Decimal | None = None

    @property
    def price_difference(self) -> Decimal:
        """Difference between dirty and clean price."""
        return self.dirty_price - self.clean_price


class KeyRateDuration(BaseModel):
    """Key rate duration for a specific tenor bucket."""

    model_config = ConfigDict(frozen=True)

    tenor: Decimal  # Years (e.g., 1, 2, 5, 10, 30)
    duration: Decimal  # Key rate duration at this tenor
    dv01: Decimal  # Dollar value contribution from this tenor


class RiskMeasures(BaseModel):
    """Risk metrics for a bond or portfolio."""

    model_config = ConfigDict(frozen=True)

    dv01: Decimal  # Dollar value of a 01 (1bp shift)
    duration: Decimal = Field(ge=0)  # Modified duration
    scenario_pnl: dict[str, Decimal] | None = None
    convexity: Decimal | None = None
    spread_dv01: Decimal | None = None  # Credit spread sensitivity (CS01)
    key_rate_durations: list[KeyRateDuration] | None = None  # Bucket-by-bucket analysis


class CurvePoint(BaseModel):
    """Individual point on a yield curve."""

    model_config = ConfigDict(frozen=True)

    term: Decimal = Field(gt=0)  # Years
    rate: Decimal  # As decimal (e.g., 0.05 for 5%)
    maturity_date: date

    @property
    def rate_percent(self) -> Decimal:
        """Rate as percentage."""
        return self.rate * 100


Compounding = Literal["annual", "semiannual", "continuous"]
Interpolation = Literal["linear_zero", "log_linear_discount"]
CurveDayCount = Literal["ACT/365", "ACT/360"]


def _continuous(rate: Decimal, convention: Compounding) -> Decimal:
    if convention == "continuous":
        return rate
    frequency = 2 if convention == "semiannual" else 1
    if rate <= -frequency:
        raise ValueError("compounded rate must have a positive accumulation factor")
    return frequency * (1 + rate / frequency).ln()


def _quoted(rate: Decimal, convention: Compounding) -> Decimal:
    if convention == "continuous":
        return rate
    frequency = 2 if convention == "semiannual" else 1
    return frequency * ((rate / frequency).exp() - 1)


class YieldCurve(BaseModel):
    """Yield curve with interpolation capabilities."""

    model_config = ConfigDict(frozen=True)

    date: date
    currency: str = Field(min_length=3, max_length=3)
    points: list[CurvePoint] = Field(min_length=1)
    type: Literal["PAR", "ZERO", "SPOT", "FORWARD"] = "PAR"

    compounding: Compounding = "annual"
    interpolation: Interpolation = "linear_zero"
    # Without an explicit curve clock the legacy engine uses the bond's day count.
    day_count: CurveDayCount | None = None

    @property
    def terms(self) -> list[Decimal]:
        """Get all terms in ascending order."""
        return sorted(p.term for p in self.points)

    def get_rate(self, term: Decimal) -> Decimal:
        """Interpolate in the chosen space; extrapolate flat zero rates at both ends."""
        points = sorted(self.points, key=lambda p: p.term)
        if term <= points[0].term:
            return points[0].rate
        for left, right in pairwise(points):
            if term == right.term:
                return right.rate
            if term < right.term:
                weight = (term - left.term) / (right.term - left.term)
                if self.interpolation == "linear_zero":
                    return left.rate + weight * (right.rate - left.rate)
                # -log D(t) = t times the continuously compounded zero rate.
                start = left.term * _continuous(left.rate, self.compounding)
                end = right.term * _continuous(right.rate, self.compounding)
                return _quoted((start + weight * (end - start)) / term, self.compounding)
        return points[-1].rate

    def discount_factor(self, term: Decimal, *, spread: Decimal = Decimal(0)) -> Decimal:
        """Apply the spread in the same convention as the interpolated zero."""
        rate = self.get_rate(term) + spread
        if self.compounding == "annual":
            if rate <= -1:
                raise ValueError("annual rate must exceed -100%")
            return Decimal(1) / ((Decimal(1) + rate) ** term)
        return (-term * _continuous(rate, self.compounding)).exp()


class ScenarioShift(BaseModel):
    """Defines a scenario shift to apply to yield curves."""

    model_config = ConfigDict(frozen=True)

    name: str
    shift_type: Literal["parallel", "twist", "butterfly", "custom"]
    magnitude: Decimal  # In basis points
    term_structure: dict[Decimal, Decimal] | None = None  # For custom shifts

    @model_validator(mode="after")
    def _require_term_structure_for_custom(self) -> "ScenarioShift":
        if self.shift_type == "custom" and not self.term_structure:
            raise ValueError("custom shift needs a non-empty term_structure")
        return self
