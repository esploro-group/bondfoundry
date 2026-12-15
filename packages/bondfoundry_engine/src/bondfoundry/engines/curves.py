"""Construct zero curves from synthetic, newly issued semiannual par bonds."""

from calendar import monthrange
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from ..domain.entities import CurveDayCount, CurvePoint, Interpolation, YieldCurve


class ParQuote(BaseModel):
    """Annual coupon fraction, not percent. Short tenors have one prorated coupon."""

    model_config = ConfigDict(frozen=True)
    months: int = Field(gt=0, le=1200, strict=True)
    rate: Decimal = Field(gt=-2, allow_inf_nan=False)


class CurveConstruction(BaseModel):
    """Keep the original quote order separate from the sorted zero pillars."""

    model_config = ConfigDict(frozen=True)
    source: str = Field(min_length=1)
    quotes: tuple[ParQuote, ...]
    curve: YieldCurve


def _advance(start: date, months: int) -> date:
    years, offset = divmod(start.month - 1 + months, 12)
    year, month = start.year + years, offset + 1
    return date(year, month, min(start.day, monthrange(year, month)[1]))


def _solve_pillar(curve: YieldCurve, payments: list[tuple[Decimal, Decimal]]) -> CurvePoint:
    """Bracket a continuous zero, allowing negative yields and discounts above one."""
    pillar = curve.points[-1]
    earlier = curve.points[-2].term if len(curve.points) > 1 else Decimal(0)
    known = sum(
        (amount * curve.discount_factor(t) for t, amount in payments if t <= earlier), Decimal(0)
    )
    pending = [(t, amount) for t, amount in payments if t > earlier]
    if known >= 1:
        raise ValueError(f"earlier coupons already exhaust par at {pillar.maturity_date}")

    def residual(rate: Decimal) -> Decimal:
        point = pillar.model_copy(update={"rate": rate})
        trial = curve.model_copy(update={"points": [*curve.points[:-1], point]})
        return known + sum(amount * trial.discount_factor(t) for t, amount in pending) - 1

    low, high = Decimal(-1), Decimal(1)
    for _ in range(8):
        if residual(low) >= 0 and residual(high) <= 0:
            break
        low, high = low * 2, high * 2
    else:
        raise ValueError(f"cannot bracket par at {pillar.maturity_date}")
    for _ in range(100):
        rate = (low + high) / 2
        error = residual(rate)
        if abs(error) < Decimal("1e-18"):
            return pillar.model_copy(update={"rate": rate})
        if error > 0:
            low = rate
        else:
            high = rate
    raise ValueError(f"par solve did not converge at {pillar.maturity_date}")


def bootstrap_curve(
    as_of: date,
    currency: str,
    quotes: list[ParQuote],
    *,
    source: str = "manual",
    interpolation: Interpolation = "log_linear_discount",
    day_count: CurveDayCount = "ACT/365",
) -> CurveConstruction:
    """Fit discount factors with the final interpolator inside each par equation.

    Unadjusted dates measured from as_of. Full coupons pay half the annual rate;
    a short first coupon pays months/12. The curve clock only affects discounting.
    """
    if not quotes or len({q.months for q in quotes}) != len(quotes):
        raise ValueError("expected non-empty par quotes with distinct tenors")
    denominator = Decimal(365 if day_count == "ACT/365" else 360)
    points: list[CurvePoint] = []
    for quote in sorted(quotes, key=lambda q: q.months):
        payments = []
        previous = 0
        for month in range((quote.months - 1) % 6 + 1, quote.months + 1, 6):
            maturity = _advance(as_of, month)
            term = (maturity - as_of).days / denominator
            coupon = quote.rate * (month - previous) / 12
            payments.append((term, coupon + int(month == quote.months)))
            previous = month
        pillar = CurvePoint(term=term, rate=Decimal(0), maturity_date=maturity)
        curve = YieldCurve(
            date=as_of,
            currency=currency,
            points=[*points, pillar],
            type="ZERO",
            compounding="continuous",
            interpolation=interpolation,
            day_count=day_count,
        )
        points.append(_solve_pillar(curve, payments))
    return CurveConstruction(
        source=source, quotes=tuple(quotes), curve=curve.model_copy(update={"points": points})
    )
