"""Independent par/par asset-swap checks, including the settlement payment."""

from datetime import date
from decimal import Decimal as D

import pytest
from bondfoundry.desk.analytics import (
    BondTerms,
    CurveNode,
    FloatingLeg,
    MarketInput,
    asset_swap_spread,
)

SETTLE = date(2025, 3, 15)
MATURITY = date(2026, 6, 15)


def _net_pv(bp: D) -> D:
    # 6% semiannual, 30/360, bought halfway through the coupon at 92 clean.
    # The holder pays 100 - 93.50 at settlement. The par redemptions cancel.
    dates = [date(2025, 6, 15), date(2025, 9, 15), date(2025, 12, 15), date(2026, 3, 15), MATURITY]
    net = D("-6.5")
    previous = SETTLE
    for end in dates:
        df = D("1.04") ** (-D((end - SETTLE).days) / 365)
        days = D((end - previous).days)
        # First fixing deliberately differs from the flat curve's implied forward.
        interest = D("0.035") * days / 360 if previous == SETTLE else D("1.04") ** (days / 365) - 1
        net += (
            100 * (interest + bp / 10000 * days / 360) - (3 if end.month in (6, 12) else 0)
        ) * df
        previous = end
    return net


def _quantlib_bp() -> D:
    ql = pytest.importorskip("QuantLib")
    settings = ql.Settings.instance()
    old = settings.evaluationDate
    start, end = ql.Date(15, 3, 2025), ql.Date(15, 6, 2026)
    cal = ql.NullCalendar()
    dc = ql.Actual360()
    curve = ql.YieldTermStructureHandle(
        ql.FlatForward(start, 0.04, ql.Actual365Fixed(), ql.Compounded, ql.Annual)
    )
    index = ql.IborIndex(
        "BondFoundryASW",
        ql.Period(3, ql.Months),
        0,
        ql.USDCurrency(),
        cal,
        ql.Unadjusted,
        False,
        dc,
        curve,
    )
    try:
        settings.evaluationDate = start
        index.addFixing(start, 0.035)
        schedule = ql.Schedule(
            ql.Date(15, 12, 2024),
            end,
            ql.Period(ql.Semiannual),
            cal,
            ql.Unadjusted,
            ql.Unadjusted,
            ql.DateGeneration.Backward,
            False,
        )
        bond = ql.FixedRateBond(
            0, 100, schedule, [0.06], ql.Thirty360(ql.Thirty360.BondBasis), ql.Unadjusted
        )
        swap = ql.AssetSwap(True, bond, 92, index, 0, ql.Schedule(), dc, True)
        # Include today's upfront, not just future coupons.
        swap.setPricingEngine(ql.DiscountingSwapEngine(curve, True, start, start))
        return D(str(swap.fairSpread())) * 10000
    finally:
        index.clearFixings()
        settings.evaluationDate = old


TERMS = BondTerms(coupon_pct=D(6), maturity_date=MATURITY, day_count="30/360")
SWAPS = MarketInput(
    curve_name="USD swaps", source="fixture", curve_date=SETTLE, flat_yield_pct=D(4)
)
LEG = FloatingLeg(
    index="Test 3M",
    reset_frequency="quarterly",
    payment_frequency="quarterly",
    calendar="NullCalendar",
    day_count="ACT/360",
    first_fixing_pct=D("3.5"),
)


def _quote(
    price: str = "92",
    *,
    terms: BondTerms = TERMS,
    settle: date = SETTLE,
    market: MarketInput = SWAPS,
) -> dict:
    return asset_swap_spread(
        terms, D(price), settlement_date=settle, swap_market=market, floating_leg=LEG
    )


def test_reprice_including_upfront() -> None:
    q = _quote()
    assert q["convention"] == "par/par"
    assert q["rate_basis"] == "annual, ACT/365"
    assert q["swap_benchmark"] == {
        "name": "USD swaps",
        "source": "fixture",
        "date": "2025-03-15",
        "rate_pct": "4.000000",
    }
    assert "single" in q["model"]
    assert q["floating_leg"] == LEG.model_dump(mode="json")
    assert D(q["accrued_interest"]) == D("1.5")
    assert D(q["dirty_price"]) == D("93.5")
    assert D(q["upfront_per_100"]) == D("6.5")
    assert "positive paid by holder" in q["upfront_sign"]
    assert abs(_net_pv(D(q["asset_swap_spread_bp"]))) < D("1e-10")
    assert _quote(terms=TERMS.model_copy(update={"face_value": D(1000)})) == q


def test_off_par_against_quantlib() -> None:
    assert abs(D(_quote()["asset_swap_spread_bp"]) - _quantlib_bp()) < D("1e-8")


def test_premium_reverses_upfront_and_reduces_margin() -> None:
    premium = _quote("101")
    assert D(premium["upfront_per_100"]) == D("-2.5")
    assert D(premium["asset_swap_spread_bp"]) < D(_quote()["asset_swap_spread_bp"])


def test_coupon_date_excludes_todays_payment() -> None:
    # Just one fixed coupon left, two quarterly floats, no settlement payment.
    q = _quote(
        "100", settle=date(2025, 12, 15), market=MarketInput(curve_name="zero", flat_yield_pct=D(0))
    )
    assert D(q["accrued_interest"]) == D(q["upfront_per_100"]) == 0
    expected = (D(3) - D("3.5") * 90 / 360) * 360 / 182 * 100
    assert abs(D(q["asset_swap_spread_bp"]) - expected) < D("1e-8")


@pytest.mark.parametrize(
    "field,value",
    [
        ("index", " "),
        ("calendar", "TARGET"),
        ("first_fixing_pct", None),
        ("payment_frequency", "monthly"),
        ("day_count", "ACT/ACT"),
    ],
)
def test_reject_unsupported_or_unknown_leg(field: str, value: object) -> None:
    with pytest.raises(ValueError):
        FloatingLeg.model_validate({**LEG.model_dump(), field: value})


def test_reject_stubs_and_invalid_inputs() -> None:
    with pytest.raises(ValueError, match="floating leg stubs"):
        _quote(settle=date(2025, 3, 16))
    with pytest.raises(ValueError, match="fixed leg stubs"):
        _quote(terms=TERMS.model_copy(update={"issue_date": date(2024, 12, 1)}))
    with pytest.raises(ValueError, match="curve_name"):
        _quote(market=MarketInput(flat_yield_pct=D(4)))
    with pytest.raises(ValueError, match="-100%"):
        _quote(market=MarketInput(curve_name="bad", flat_yield_pct=D(-100)))
    with pytest.raises(ValueError, match="clean_price"):
        _quote("NaN")


def test_sloping_curve_and_act365() -> None:
    # At par, two quarterly payments and one fixed coupon. The second index
    # payment discounts to the difference between the two discount factors.
    curve = MarketInput(
        curve_name="test",
        curve=[
            CurveNode(tenor_years=D("0.2"), rate_pct=D(2)),
            CurveNode(tenor_years=D("0.4"), rate_pct=D(4)),
        ],
    )
    q = asset_swap_spread(
        TERMS,
        D(100),
        settlement_date=date(2025, 12, 15),
        swap_market=curve,
        floating_leg=LEG.model_copy(update={"day_count": "ACT/365"}),
    )
    t1, t2 = D(90) / 365, D(182) / 365
    df1, df2 = (1 + t1 / 10) ** -t1, D("1.04") ** -t2
    index_pv = D("3.5") * t1 * df1 + 100 * (df1 - df2)
    margin = D(q["asset_swap_spread_bp"]) / 10000
    assert abs(index_pv + margin * 100 * (t1 * df1 + (t2 - t1) * df2) - 3 * df2) < D("1e-10")
