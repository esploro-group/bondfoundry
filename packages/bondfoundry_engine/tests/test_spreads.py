"""Desk spread quotes, including independent repricing and optional QuantLib parity."""

from datetime import date
from decimal import Decimal as D

import pytest
from bondfoundry.desk.analytics import (
    BondTerms,
    CurveNode,
    MarketInput,
    build_curve,
    build_instrument,
    price,
    risk,
    spreads,
)
from bondfoundry.engines import BondRiskEngine
from bondfoundry.models.instrument import InstrumentType

AS_OF = date(2024, 12, 17)  # USD settles T+1: Wednesday 18 December
CURVE = MarketInput(
    curve=[
        CurveNode(tenor_years=D(t), rate_pct=D(r)) for t, r in [(1, "3.6"), (5, "4.1"), (20, "4.8")]
    ]
)


@pytest.mark.parametrize(
    "coupon,year,frequency,face,bp",
    [
        ("0", 2033, "annual", 100, "117.25"),
        ("2.5", 2032, "semiannual", 1000, "-42.625"),
        ("6", 2040, "quarterly", 100, "0"),
        ("4.25", 2035, "annual", 100, "215.5"),
        ("7", 2045, "semiannual", 5000, "52.14"),
        ("5", 2038, "monthly", 100, "-10"),
    ],
)
def test_z_spread_round_trip(coupon: str, year: int, frequency: str, face: int, bp: str) -> None:
    terms = BondTerms.model_validate(
        {
            "coupon_pct": coupon,
            "maturity_date": date(year, 11, 15),
            "frequency": frequency,
            "face_value": face,
        }
    )
    # Price using ordinary engine discounting on shifted nodes, not the solver's PV.
    assert CURVE.curve
    shifted = MarketInput(
        curve=[
            CurveNode(tenor_years=n.tenor_years, rate_pct=n.rate_pct + D(bp) / 100)
            for n in CURVE.curve
        ]
    )
    quote = price(terms, shifted, AS_OF)
    if coupon != "0":
        assert D(quote["accrued_interest"]) > 0
    result = spreads(terms, CURVE, AS_OF, D(quote["clean_price"]))
    assert abs(D(result["z_spread_bp"]) - D(bp)) < D("0.001")
    assert result["rate_basis"] == "annual, ACT/ACT"
    assert "i_spread_bp" not in result
    assert "swap_benchmark" not in result


def test_interpolated_spreads_use_settlement_and_distinct_curves() -> None:
    terms = BondTerms(coupon_pct=D(0), maturity_date=date(2027, 12, 18), day_count="30/360")
    clean = D(100) / D("1.05") ** 3
    market = CURVE.model_copy(
        update={"curve_name": "Example USD", "source": "demo.csv", "curve_date": AS_OF}
    )
    swaps = MarketInput(flat_yield_pct=D("4.125"), curve_name="USD swaps")
    result = spreads(terms, market, AS_OF, clean, swap_market=swaps)
    assert result["settlement_date"] == "2024-12-18"
    assert result["rate_basis"] == "annual, 30/360"
    assert D(result["benchmark_tenor_years"]) == 3
    assert result["benchmark_method"] == "linear interpolation at maturity, flat outside curve"
    assert result["benchmark"] == {
        "name": "Example USD",
        "source": "demo.csv",
        "date": "2024-12-17",
        "rate_pct": "3.850000",
    }
    assert result["swap_benchmark"]["name"] == "USD swaps"
    assert D(result["g_spread_bp"]) == D(result["z_spread_bp"]) == 115
    assert D(result["i_spread_bp"]) == D("87.5")


@pytest.mark.parametrize("clean", ["0", "-1", "NaN", "Infinity"])
def test_invalid_spread_price(clean: str) -> None:
    with pytest.raises(ValueError, match="clean_price"):
        spreads(BondTerms(coupon_pct=D(1), maturity_date=date(2030, 1, 1)), CURVE, AS_OF, D(clean))


def test_spread_matured_at_settlement() -> None:
    with pytest.raises(ValueError, match="settlement"):
        spreads(BondTerms(coupon_pct=D(1), maturity_date=date(2024, 12, 18)), CURVE, AS_OF, D(100))


def test_z_spread_quantlib() -> None:
    ql = pytest.importorskip("QuantLib")
    settle = ql.Date(18, 12, 2024)
    dc = ql.Thirty360(ql.Thirty360.BondBasis)
    schedule = ql.Schedule(
        ql.Date(18, 9, 2024),
        ql.Date(18, 9, 2032),
        ql.Period(ql.Semiannual),
        ql.NullCalendar(),
        ql.Unadjusted,
        ql.Unadjusted,
        ql.DateGeneration.Backward,
        False,
    )
    bond = ql.FixedRateBond(0, 100, schedule, [0.0425], dc, ql.Unadjusted)
    base = ql.FlatForward(settle, 0.035, dc, ql.Compounded, ql.Annual)
    clean = ql.BondPrice(98.5, ql.BondPrice.Clean)
    expected = ql.BondFunctions.zSpread(bond, clean, base, dc, ql.Compounded, ql.Annual, settle)
    terms = BondTerms(coupon_pct=D("4.25"), maturity_date=date(2032, 9, 18), day_count="30/360")
    result = spreads(terms, MarketInput(flat_yield_pct=D("3.5")), AS_OF, D("98.5"))
    assert abs(D(result["z_spread_bp"]) - D(str(expected)) * 10000) < D("0.1")


@pytest.mark.parametrize("rate", ["-0.3", "1.25"])
def test_spread_outside_standard_yield_range(rate: str) -> None:
    # A premium large enough for the first unconstrained Newton step to cross -100%,
    # or a discount implying a yield over 100%. Neither should get clipped.
    terms = BondTerms(coupon_pct=D(0), maturity_date=date(2029, 12, 18), day_count="30/360")
    clean = D(100) / (1 + D(rate)) ** 5
    result = spreads(terms, MarketInput(flat_yield_pct=D(3)), AS_OF, clean)
    assert D(result["z_spread_bp"]) == D(rate) * 10000 - 300


def test_invalid_benchmark() -> None:
    with pytest.raises(ValueError, match="benchmark rates"):
        spreads(
            BondTerms(coupon_pct=D(4), maturity_date=date(2030, 3, 1)),
            MarketInput(flat_yield_pct=D(-100)),
            AS_OF,
            D(98),
        )


def test_spread_dv01_fixed_flat_curve_sanity() -> None:
    terms = BondTerms(coupon_pct=D("4.25"), maturity_date=date(2033, 11, 15))
    market = MarketInput(flat_yield_pct=D("4"))
    inst = build_instrument(terms, AS_OF)
    curve = build_curve(market, AS_OF)
    measures = BondRiskEngine().calculate_risk_measures(inst, curve, AS_OF, D(10000))
    assert measures.spread_dv01 is not None
    assert abs(measures.spread_dv01 - measures.dv01) < measures.dv01 * D("0.01")
    assert D(risk(terms, market, AS_OF)["spread_dv01"]) == measures.spread_dv01.quantize(D("0.01"))


def test_spread_dv01_freezes_future_resets_only_for_spread() -> None:
    # Settlement is Dec 18. Three annual payments, a fixed first reference
    # of 4%, two forwards at 5%, and a contractual 100 bp margin throughout.
    terms = BondTerms(
        coupon_pct=D(5),
        maturity_date=date(2027, 12, 18),
        frequency="annual",
        day_count="30/360",
        face_value=D(1000),
    )
    inst = build_instrument(terms, AS_OF)
    inst.instrument_type = InstrumentType.FLOATING
    inst.spread_bps = D(100)
    curve = build_curve(MarketInput(flat_yield_pct=D(5)), AS_OF)
    engine = BondRiskEngine()
    measures = engine.calculate_risk_measures(inst, curve, AS_OF, D(1000))

    def pv(bump: D, reset: bool) -> D:
        base = D("1.05") + bump
        coupon = D("0.06") + (bump if reset else 0)
        return D(1000000) * (D("0.05") / base + coupon / base**2 + (1 + coupon) / base**3)

    bp = D("0.0001")
    cs01 = (pv(-bp, False) - pv(bp, False)) / 2
    dv01 = (pv(-bp, True) - pv(bp, True)) / 2
    assert measures.spread_dv01 == engine.calculate_spread_dv01(inst, curve, AS_OF, D(1000))
    assert measures.spread_dv01 is not None
    assert abs(measures.spread_dv01 - cs01) < D("0.0001")
    assert abs(measures.dv01 - dv01) < D("0.0001")
    assert measures.spread_dv01 > 2 * measures.dv01 > 0


def test_spread_floater_rate_exposure_stops_at_first_reset() -> None:
    # With no margin, all payments after the first reset are worth par at
    # that reset, even on a sloping curve. No rate risk at the long nodes.
    terms = BondTerms(
        coupon_pct=D(4), maturity_date=date(2034, 12, 18), day_count="30/360", frequency="annual"
    )
    inst = build_instrument(terms, AS_OF)
    inst.instrument_type = InstrumentType.FLOATING
    inst.spread_bps = D(0)
    curve = build_curve(CURVE, AS_OF)
    engine = BondRiskEngine()
    measures = engine.calculate_risk_measures(inst, curve, AS_OF, D(10000))
    buckets = engine.calculate_key_rate_durations(inst, curve, AS_OF, D(10000), curve.terms)
    assert buckets[0].dv01 == measures.dv01 > 0
    assert all(bucket.dv01 == 0 for bucket in buckets[1:])
    assert measures.spread_dv01 is not None and measures.spread_dv01 > 5 * measures.dv01
