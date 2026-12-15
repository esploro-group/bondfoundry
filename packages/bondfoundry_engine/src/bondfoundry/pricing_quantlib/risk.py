"""QuantLib-backed risk engine — DV01, convexity, KRD."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .conventions import convention_for_currency
from .pricing import (
    QuantLibBondPricingEngine,
    _add_years,
    _import_quantlib,
    _resolve_calendar,
    _resolve_day_count,
    _to_ql_date,
)


class QuantLibBondRiskEngine:
    """DV01 / convexity / KRD using QuantLib's analytics.

    Same constructor surface as the toy engine — drop-in.
    """

    @classmethod
    def is_available(cls) -> bool:
        return QuantLibBondPricingEngine.is_available()

    def dv01(
        self,
        *,
        currency: str,
        issue_date: date,
        maturity_date: date,
        coupon_rate: Decimal,
        face_value: Decimal,
        coupon_frequency: int,
        yield_curve_points: list[tuple[Decimal, Decimal]],
        as_of: date,
        sector: str | None = None,
    ) -> Decimal:
        ql = _import_quantlib()
        if ql is None:
            raise RuntimeError("QuantLib is not installed")
        conv = convention_for_currency(currency, sector=sector)
        ql.Settings.instance().evaluationDate = _to_ql_date(ql, as_of)
        calendar = _resolve_calendar(ql, conv.calendar.value)
        day_count = _resolve_day_count(ql, conv.discount_day_count.value)

        bond = self._build_bond(
            ql,
            currency,
            issue_date,
            maturity_date,
            coupon_rate,
            face_value,
            coupon_frequency,
            sector,
        )
        ts = self._zero_curve_handle(ql, yield_curve_points, as_of, calendar, day_count)
        bond.setPricingEngine(ql.DiscountingBondEngine(ts))

        # PV01 ≈ price change for a 1bp parallel shift in the curve.
        base_price = bond.cleanPrice()
        shifted = [(t, r + Decimal("0.0001")) for t, r in yield_curve_points]
        ts_up = self._zero_curve_handle(ql, shifted, as_of, calendar, day_count)
        bond.setPricingEngine(ql.DiscountingBondEngine(ts_up))
        up_price = bond.cleanPrice()
        return Decimal(str(base_price - up_price)) * face_value / Decimal("100")

    def key_rate_durations(
        self,
        *,
        currency: str,
        issue_date: date,
        maturity_date: date,
        coupon_rate: Decimal,
        face_value: Decimal,
        coupon_frequency: int,
        yield_curve_points: list[tuple[Decimal, Decimal]],
        as_of: date,
        sector: str | None = None,
    ) -> dict[Decimal, Decimal]:
        """Tenor-bucketed durations: shift one tenor at a time."""
        result: dict[Decimal, Decimal] = {}
        ql = _import_quantlib()
        if ql is None:
            raise RuntimeError("QuantLib is not installed")
        conv = convention_for_currency(currency, sector=sector)
        ql.Settings.instance().evaluationDate = _to_ql_date(ql, as_of)
        calendar = _resolve_calendar(ql, conv.calendar.value)
        day_count = _resolve_day_count(ql, conv.discount_day_count.value)

        bond = self._build_bond(
            ql,
            currency,
            issue_date,
            maturity_date,
            coupon_rate,
            face_value,
            coupon_frequency,
            sector,
        )
        base_ts = self._zero_curve_handle(ql, yield_curve_points, as_of, calendar, day_count)
        bond.setPricingEngine(ql.DiscountingBondEngine(base_ts))
        base_price = bond.cleanPrice()

        for idx, (tenor, rate) in enumerate(yield_curve_points):
            shifted = list(yield_curve_points)
            shifted[idx] = (tenor, rate + Decimal("0.0001"))
            shifted_ts = self._zero_curve_handle(ql, shifted, as_of, calendar, day_count)
            bond.setPricingEngine(ql.DiscountingBondEngine(shifted_ts))
            shifted_price = bond.cleanPrice()
            result[tenor] = Decimal(str(base_price - shifted_price)) * face_value / Decimal("100")
        return result

    def _build_bond(
        self,
        ql: Any,
        currency: str,
        issue_date: date,
        maturity_date: date,
        coupon_rate: Decimal,
        face_value: Decimal,
        coupon_frequency: int,
        sector: str | None,
    ) -> Any:
        conv = convention_for_currency(currency, sector=sector)
        calendar = _resolve_calendar(ql, conv.calendar.value)
        day_count = _resolve_day_count(ql, conv.day_count.value)
        schedule = ql.Schedule(
            _to_ql_date(ql, issue_date),
            _to_ql_date(ql, maturity_date),
            ql.Period(int(12 / coupon_frequency), ql.Months),
            calendar,
            ql.ModifiedFollowing,
            ql.ModifiedFollowing,
            ql.DateGeneration.Backward,
            False,
        )
        return ql.FixedRateBond(
            conv.settlement_days,
            float(face_value),
            schedule,
            [float(coupon_rate)],
            day_count,
        )

    def _zero_curve_handle(
        self,
        ql: Any,
        points: list[tuple[Decimal, Decimal]],
        as_of: date,
        calendar: Any,
        day_count: Any,
    ) -> Any:
        dates = [_to_ql_date(ql, as_of)]
        rates = [float(points[0][1])]
        for term, rate in points:
            dt = ql.Date.from_date(_add_years(as_of, float(term)))
            dates.append(dt)
            rates.append(float(rate))
        zero_curve = ql.ZeroCurve(dates, rates, day_count, calendar)
        return ql.YieldTermStructureHandle(zero_curve)


__all__ = ["QuantLibBondRiskEngine"]
