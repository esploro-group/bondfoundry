"""Check desk par inputs against independent discount and forward calculations."""

from datetime import date
from decimal import Decimal as D

import pytest
from bondfoundry.desk import analytics as desk

AS_OF = date(2025, 6, 2)
QUOTES = [{"months": 24, "rate_pct": "5"}, {"months": 12, "rate_pct": "4"}]
PAR = {"quotes": QUOTES, "day_count": "ACT/360"}
ZERO = desk.BondTerms(coupon_pct=D(0), maturity_date=date(2026, 12, 4), day_count="30/360")


def test_bootstrap_reports_continuous_interval_forwards_and_reprices() -> None:
    par = desk.ParCurve.model_validate(PAR)
    result = desk.bootstrap_curve(par, AS_OF, "usd", source="sample")
    assert result["source"] == "sample"
    assert result["currency"] == "USD"
    assert result["valuation_date"] == AS_OF.isoformat()
    assert result["compounding"] == "continuous"
    assert result["interpolation"] == "log_linear_discount"
    assert result["day_count"] == "ACT/360"
    assert result["quotes"] == QUOTES
    first, second = result["pillars"]
    start, previous = D(0), D(1)
    for pillar, months in zip(result["pillars"], [12, 24], strict=True):
        assert pillar["months"] == months
        end = D(months // 12) * 365 / 360
        discount = D(pillar["discount_factor"])
        assert abs((-D(pillar["zero_rate_pct"]) * end / 100).exp() - discount) < D("1e-14")
        forward = D(pillar["forward_rate_pct"]) / 100
        assert abs(previous * (-forward * (end - start)).exp() - discount) < D("1e-14")
        previous, start = discount, end
    d1, d2 = D(first["discount_factor"]), D(second["discount_factor"])
    # Both Jun 2 -> Dec 2 coupons are 183 days into their respective years.
    short = d1 ** (D(183) / 365)
    middle = d1 * (d2 / d1) ** (D(183) / 365)
    assert abs(2 * short + 102 * d1 - 100) < D("1e-12")
    assert abs(D("2.5") * (short + d1 + middle) + D("102.5") * d2 - 100) < D("1e-12")


@pytest.mark.parametrize("interpolation", ["linear_zero", "log_linear_discount"])
def test_par_clock_and_bumps_survive_batch_and_scenarios(interpolation: str) -> None:
    market = desk.MarketInput.model_validate({"par_curve": {**PAR, "interpolation": interpolation}})
    curve = desk.build_curve(market, AS_OF)
    assert curve.interpolation == interpolation
    # Default settlement is Jun 3 (USD T+1), not the trade date. Bond clock differs from curve.
    term = D((ZERO.maturity_date - date(2025, 6, 3)).days) / 360
    value = D(1_000_000) * curve.discount_factor(term)
    price = desk.price(ZERO, market, AS_OF, quantlib_cross_check=True)
    assert "continuous" in price["model"]
    assert "clean_price" not in price["quantlib"]
    assert D(price["dirty_price"]) == (value / 10000).quantize(D("0.0001"))
    risk = desk.risk(ZERO, market, AS_OF)
    assert D(risk["market_value"]) == value.quantize(D("0.01"))
    assert desk.BatchMarket(market, AS_OF, "USD").price_and_risk(ZERO, D(1_000_000)) == (
        desk.price(ZERO, market, AS_OF),
        risk,
    )
    for shift in (-100, 100):
        expected = (value * ((-term * shift / 10000).exp() - 1)).quantize(D("0.01"))
        scenario = desk.scenario(ZERO, market, AS_OF, "parallel", shift)
        ladder = desk.shift_ladder(ZERO, market, AS_OF, [shift])
        assert D(ladder["ladder"][0]["pnl"]) == D(scenario["pnl"]) == expected


@pytest.mark.parametrize(
    "data",
    [
        {"par_curve": PAR, "flat_yield_pct": 0},
        {"par_curve": PAR, "curve": [{"tenor_years": 1, "rate_pct": 4}]},
        {"par_curve": {"quotes": []}},
        {"par_curve": {"quotes": QUOTES * 2}},
        {"par_curve": {"quotes": [{"months": 1.5, "rate_pct": 3}]}},
    ],
)
def test_invalid_markets(data: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        desk.MarketInput.model_validate(data)


def test_spreads_do_not_subtract_continuous_zeros_from_annual_yields() -> None:
    market = desk.MarketInput.model_validate({"par_curve": PAR})
    flat = desk.MarketInput(flat_yield_pct=D(4))
    with pytest.raises(ValueError, match="annual zero rates"):
        desk.spreads(ZERO, market, AS_OF, D(95))
    with pytest.raises(ValueError, match="annual zero rates"):
        desk.spreads(ZERO, flat, AS_OF, D(95), swap_market=market)


def test_par_discount_clock_does_not_change_coupon_accrual_or_yield_clock() -> None:
    bond = desk.BondTerms(coupon_pct=D(5), maturity_date=date(2027, 6, 2), day_count="30/360")
    market = desk.MarketInput.model_validate({"par_curve": PAR})
    price = desk.price(bond, market, AS_OF, settlement_date=AS_OF)
    assert D(price["clean_price"]) == 100
    assert D(price["accrued_interest"]) == 0
    assert D(price["ytm_pct"]) == D("5.0625")
    risk = desk.risk(bond, market, AS_OF, include_key_rate_durations=True)
    buckets = risk["key_rate_durations"]
    assert len(buckets) == 2
    assert abs(sum(D(bucket["dv01"]) for bucket in buckets) - D(risk["dv01"])) <= D("0.01")
