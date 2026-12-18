"""Independent cash flow and term structure checks."""

from datetime import date
from decimal import Decimal as D

import pytest
from bondfoundry.domain.entities import CurvePoint, YieldCurve
from bondfoundry.engines.curves import ParQuote, bootstrap_curve

START = date(2024, 1, 15)
QUOTES = [
    ParQuote(months=m, rate=D(r)) for m, r in [(24, ".05"), (6, "-.003"), (60, ".041"), (12, ".03")]
]


def test_curve_equivalent_compounding():
    for t in map(D, ["0", ".25", "1", "1.5", "2", "3"]):
        factors = []
        for convention, rates in [
            ("annual", [D(".04"), D(".06")]),
            ("semiannual", [2 * (x.sqrt() - 1) for x in (D("1.04"), D("1.06"))]),
            ("continuous", [D("1.04").ln(), D("1.06").ln()]),
        ]:
            curve = YieldCurve(
                date=START,
                currency="USD",
                type="ZERO",
                compounding=convention,
                interpolation="log_linear_discount",
                points=[
                    CurvePoint(term=D(i), rate=r, maturity_date=date(2024 + i, 1, 15))
                    for i, r in enumerate(rates, 1)
                ],
            )
            factors.append(curve.discount_factor(t))
        assert max(factors) - min(factors) < D("1e-10")


@pytest.mark.parametrize("method", ["linear_zero", "log_linear_discount"])
def test_curve_reprices_unsorted_par_quotes(method):
    result = bootstrap_curve(START, "USD", QUOTES, source="test", interpolation=method)
    curve = result.curve
    assert result.source == "test" and list(result.quotes) == QUOTES
    assert curve == bootstrap_curve(START, "USD", QUOTES[::-1], interpolation=method).curve
    for q in QUOTES:
        dates = [date(2024 + i // 2, 7 if i % 2 else 1, 15) for i in range(1, q.months // 6 + 1)]
        discounts = [curve.discount_factor(D((d - START).days) / 365) for d in dates]
        assert abs(100 * discounts[-1] + 50 * q.rate * sum(discounts) - 100) < D("1e-8")
        assert abs(2 * (1 - discounts[-1]) / sum(discounts) - q.rate) < D("1e-10")


def test_curve_quantlib_sparse_bootstrap():
    ql = pytest.importorskip("QuantLib")
    curve = bootstrap_curve(START, "USD", QUOTES).curve
    settings = ql.Settings.instance()
    previous = settings.evaluationDate
    try:
        start = ql.Date(15, 1, 2024)
        settings.evaluationDate = start
        helpers = []
        for q in QUOTES:
            schedule = ql.Schedule(
                start,
                start + ql.Period(q.months, ql.Months),
                ql.Period(ql.Semiannual),
                ql.NullCalendar(),
                ql.Unadjusted,
                ql.Unadjusted,
                ql.DateGeneration.Backward,
                False,
            )
            helpers.append(
                ql.FixedRateBondHelper(
                    ql.QuoteHandle(ql.SimpleQuote(100)),
                    0,
                    100,
                    schedule,
                    [float(q.rate)],
                    ql.Thirty360(ql.Thirty360.BondBasis),
                    ql.Unadjusted,
                )
            )
        reference = ql.PiecewiseLogLinearDiscount(start, helpers, ql.Actual365Fixed())
        for i in range(1, 11):
            end = start + ql.Period(6 * i, ql.Months)
            t = D(end - start) / 365
            zero = reference.zeroRate(end, ql.Actual365Fixed(), ql.Continuous).rate()
            assert abs(curve.get_rate(t) - D(str(zero))) < D("0.000001")
    finally:
        settings.evaluationDate = previous


def test_curve_short_stub_and_clock():
    quote = ParQuote(months=3, rate=D(".042"))
    curve = bootstrap_curve(date(2023, 11, 30), "USD", [quote], day_count="ACT/360").curve
    (point,) = curve.points
    assert point.maturity_date == date(2024, 2, 29)
    assert point.term == D(91) / 360
    assert abs(curve.discount_factor(point.term) * (1 + quote.rate / 4) - 1) < D("1e-15")


def test_curve_rejects_ambiguous_and_impossible_inputs():
    with pytest.raises(ValueError, match="distinct tenors"):
        bootstrap_curve(START, "USD", [QUOTES[0], QUOTES[0]])
    with pytest.raises(ValueError, match="exhaust par"):
        bootstrap_curve(START, "USD", [QUOTES[1], ParQuote(months=12, rate=D("2"))])


def test_curve_missing_coupon_uses_log_discount_by_default():
    curve = bootstrap_curve(START, "USD", [QUOTES[0], QUOTES[-1]]).curve
    t1, t2 = curve.terms
    t = D((date(2025, 7, 15) - START).days) / 365
    weight = (t - t1) / (t2 - t1)
    expected = curve.discount_factor(t1) ** (1 - weight) * curve.discount_factor(t2) ** weight
    assert abs(curve.discount_factor(t) - expected) < D("1e-15")


def test_curve_storage_preserves_conventions() -> None:
    from bondfoundry.models.curve import Curve, CurveSource, CurveType
    from bondfoundry.models.curve import CurvePoint as StoredPoint
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    engine = create_engine("sqlite://")
    Curve.metadata.create_all(engine, tables=[Curve.__table__, StoredPoint.__table__])
    curve = bootstrap_curve(START, "USD", QUOTES).curve
    with Session(engine) as session:
        row = Curve(
            date=START,
            currency="USD",
            source=CurveSource.UST,
            type=CurveType.ZERO,
            day_count=curve.day_count,
            compounding=curve.compounding,
            interpolation=curve.interpolation,
            points=[StoredPoint(**p.model_dump()) for p in curve.points],
        )
        session.add(row)
        session.commit()
        restored = row.to_domain()
    assert restored.compounding == "continuous"
    assert restored.interpolation == "log_linear_discount"
    assert restored.day_count == "ACT/365"
    assert abs(restored.discount_factor(D("1.5")) - curve.discount_factor(D("1.5"))) < D("1e-12")


@pytest.mark.parametrize("convention", ["annual", "semiannual", "continuous"])
def test_curve_clock_distinct_from_bond_clock(convention: str) -> None:
    from bondfoundry.desk.analytics import BondTerms, build_instrument
    from bondfoundry.engines.pricing import BondPricingEngine
    from bondfoundry.engines.risk import BondRiskEngine
    from bondfoundry.engines.spreads import solve_spreads

    settle, maturity = date(2024, 1, 16), date(2025, 1, 16)  # USD T+1
    bond = build_instrument(
        BondTerms(coupon_pct=D(0), maturity_date=maturity, day_count="30/360", face_value=D(100)),
        START,
    )
    t = D(366) / 360
    curve = YieldCurve(
        date=START,
        currency="USD",
        type="ZERO",
        day_count="ACT/360",
        compounding=convention,
        points=[CurvePoint(term=t, rate=D(".04"), maturity_date=maturity)],
    )
    pricing = BondPricingEngine()
    result = pricing.price_bond(bond, curve, START)
    expected = 100 * curve.discount_factor(t)
    assert abs(result.clean_price - expected) < D(".0001")
    assert abs(result.yield_to_maturity - (100 / expected - 1)) < D(".000002")
    bp = D(".0001")
    dv01 = 50 * (curve.discount_factor(t, spread=-bp) - curve.discount_factor(t, spread=bp))
    assert abs(BondRiskEngine().calculate_dv01(bond, curve, START) - dv01) < D(".0001")
    shifted = 100 * curve.discount_factor(t, spread=37 * bp)
    tenor, ytm, z = solve_spreads(pricing, bond, curve, settle, shifted)
    assert tenor == t
    assert abs(ytm - (100 / shifted - 1)) < D("1e-10")
    assert abs(z - 37 * bp) < D("1e-10")
