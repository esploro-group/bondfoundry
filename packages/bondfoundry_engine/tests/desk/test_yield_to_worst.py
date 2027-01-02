"""Yield to worst for callable / putable desk bonds (discrete workout scenarios)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

from bondfoundry.desk.analytics import (
    BondTerms,
    CallPutEntry,
    yield_from_price,
    yield_to_worst,
)

VD = date(2025, 6, 2)
MATURITY = date(2030, 6, 15)


def _callable(
    coupon: str, call_price: str = "102.5", call_date: date = date(2027, 6, 15)
) -> BondTerms:
    return BondTerms(
        coupon_pct=D(coupon),
        maturity_date=MATURITY,
        issue_date=date(2025, 6, 2),
        call_schedule=[CallPutEntry(exercise_date=call_date, price=D(call_price))],
    )


def test_high_price_high_coupon_worst_case_is_the_call() -> None:
    # Premium-price callable: the issuer can call at 102.5, so the investor's
    # worst path is the call date; its yield to call is below the bullet yield.
    terms = _callable("6.0")
    result = yield_to_worst(terms, D("116.5986"), VD)

    assert result["workout_type"] == "call"
    assert result["workout_date"] == "2027-06-15"
    assert result["workout_price"] == "102.5000"

    by_type = {s["type"]: s for s in result["scenarios"]}
    assert by_type["call"]["selected"] is True
    assert by_type["bullet"]["selected"] is False
    assert D(by_type["call"]["ytm_pct"]) < D(by_type["bullet"]["ytm_pct"])
    assert result["ytw_pct"] == by_type["call"]["ytm_pct"]


def test_discount_bond_worst_case_is_maturity() -> None:
    # Discount-price bond: the call at 102.5 is out of the money for the holder,
    # so holding to maturity is the worst (lowest-yield) path.
    terms = _callable("2.0")
    result = yield_to_worst(terms, D("84.0365"), VD)

    assert result["workout_type"] == "bullet"
    assert result["workout_date"] == MATURITY.isoformat()

    by_type = {s["type"]: s for s in result["scenarios"]}
    assert by_type["bullet"]["selected"] is True
    assert D(by_type["bullet"]["ytm_pct"]) < D(by_type["call"]["ytm_pct"])
    assert result["ytw_pct"] == by_type["bullet"]["ytm_pct"]


def test_plain_bond_without_schedule_reports_bullet_yield_as_worst() -> None:
    terms = BondTerms(coupon_pct=D("4.25"), maturity_date=date(2033, 5, 15))
    price = D("101.8903")
    result = yield_to_worst(terms, price, date(2024, 12, 16))

    assert result["workout_type"] == "bullet"
    assert len(result["scenarios"]) == 1
    assert result["scenarios"][0]["selected"] is True
    # No call / put schedule: yield to worst equals the bullet YTM.
    priced = yield_from_price(terms, price, date(2024, 12, 16))
    assert result["ytw_pct"] == priced["ytm_pct"]


def test_put_scenario_is_reported_but_excluded_from_worst_case() -> None:
    # A premium put (103) on a high-price bond would otherwise offer the lowest
    # yield; puts must stay in scenarios but never lower the worst-case yield.
    terms = BondTerms(
        coupon_pct=D("6.0"),
        maturity_date=MATURITY,
        issue_date=date(2025, 6, 2),
        put_schedule=[CallPutEntry(exercise_date=date(2027, 6, 15), price=D("103.0"))],
    )
    result = yield_to_worst(terms, D("116.5986"), VD)

    by_type = {s["type"]: s for s in result["scenarios"]}
    assert "put" in by_type
    assert by_type["put"]["selected"] is False
    # The worst case is never the put, even if its yield is the lowest on the day.
    assert result["workout_type"] != "put"
    assert result["ytw_pct"] == by_type["bullet"]["ytm_pct"]


def test_make_whole_and_american_calls_are_skipped_not_priced() -> None:
    terms = BondTerms(
        coupon_pct=D("5.0"),
        maturity_date=MATURITY,
        issue_date=date(2025, 6, 2),
        call_schedule=[
            CallPutEntry(exercise_date=date(2027, 3, 15), price=D("105.0"), kind="make_whole"),
            CallPutEntry(exercise_date=date(2027, 6, 15), price=D("102.5"), kind="american"),
        ],
    )
    result = yield_to_worst(terms, D("100.0"), VD)

    # Neither exercise style enters the discrete workout scenarios.
    assert [s["type"] for s in result["scenarios"]] == ["bullet"]
    skipped = {(s["type"], s["date"]) for s in result["skipped"]}
    assert skipped == {
        ("call", "2027-03-15"),
        ("call", "2027-06-15"),
    }
    assert all("make_whole" in s["reason"] or "american" in s["reason"] for s in result["skipped"])


def test_call_date_on_or_before_settlement_is_skipped() -> None:
    terms = BondTerms(
        coupon_pct=D("5.0"),
        maturity_date=MATURITY,
        issue_date=date(2025, 6, 2),
        call_schedule=[
            CallPutEntry(exercise_date=date(2025, 5, 15), price=D("102.5")),
        ],
    )
    result = yield_to_worst(
        terms,
        D("100.0"),
        VD,
        settlement_date=date(2025, 6, 2),
    )

    assert [s["type"] for s in result["scenarios"]] == ["bullet"]
    assert result["skipped"][0]["reason"] == "exercise date is on or before settlement"


def test_exercise_price_scales_with_face_value() -> None:
    # face_value=1000 must give the same yields as face 100: the exercise price
    # is per 100 and the principal scales by face_value/100.
    common = {"coupon_pct": D("6.0"), "maturity_date": MATURITY, "issue_date": date(2025, 6, 2)}
    face100 = BondTerms(
        **common,
        call_schedule=[CallPutEntry(exercise_date=date(2027, 6, 15), price=D("102.5"))],
    )
    face1000 = BondTerms(
        **common,
        face_value=D("1000"),
        call_schedule=[CallPutEntry(exercise_date=date(2027, 6, 15), price=D("102.5"))],
    )
    price = D("116.5986")
    r100 = yield_to_worst(face100, price, VD)
    r1000 = yield_to_worst(face1000, price, VD)

    assert r1000["ytw_pct"] == r100["ytw_pct"]
    by100 = {s["type"]: s for s in r100["scenarios"]}
    by1000 = {s["type"]: s for s in r1000["scenarios"]}
    assert by1000["call"]["ytm_pct"] == by100["call"]["ytm_pct"]
