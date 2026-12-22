"""Currency-aware settlement dates for the built-in engine (#44)."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from bondfoundry.api.routers import pricing as pricing_router
from bondfoundry.desk import analytics
from bondfoundry.domain.entities import CurvePoint, YieldCurve
from bondfoundry.engines import BondPricingEngine, CashflowEngine
from bondfoundry.engines.settlement import add_business_days, is_business_day, settlement_date
from bondfoundry.models.instrument import (
    CouponFrequency,
    DayCountConvention,
    Instrument,
    InstrumentType,
)
from bondfoundry.pricing_quantlib.conventions import SettlementCalendar
from fastapi import HTTPException


@pytest.mark.parametrize(
    ("as_of", "currency", "expected"),
    [
        # Day after Thanksgiving: USD T+1, EUR T+2.
        (date(2024, 11, 29), "USD", date(2024, 12, 2)),
        (date(2024, 11, 29), "EUR", date(2024, 12, 3)),
        # Christmas Eve 2026: Christmas is skipped.
        (date(2026, 12, 24), "USD", date(2026, 12, 28)),
        (date(2026, 12, 24), "EUR", date(2026, 12, 29)),
    ],
)
def test_issue_dates(as_of: date, currency: str, expected: date) -> None:
    assert settlement_date(as_of, currency) == expected


def test_lower_case_currency_and_sector_override() -> None:
    assert settlement_date(date(2024, 12, 16), "usd") == date(2024, 12, 17)
    assert settlement_date(date(2024, 12, 16), "USD", sector="CORP") == date(2024, 12, 17)


@pytest.mark.parametrize("sector", ["CORP", "MUNI"])
def test_usd_corp_and_muni_settle_t_plus_1(sector: str) -> None:
    # T+1 since 28 May 2024: Friday 29 Nov 2024 settles Monday 2 Dec 2024.
    assert settlement_date(date(2024, 11, 29), "USD", sector=sector) == date(2024, 12, 2)


def test_unknown_currency_fails_closed() -> None:
    with pytest.raises(KeyError, match="AUD"):
        settlement_date(date(2024, 12, 16), "AUD")


def test_zero_days_and_negative_days() -> None:
    saturday = date(2024, 12, 21)
    assert add_business_days(saturday, 0, SettlementCalendar.SIFMA) == saturday
    with pytest.raises(ValueError):
        add_business_days(saturday, -1, SettlementCalendar.SIFMA)


@pytest.mark.parametrize("days", [1.5, float("nan"), True])
def test_add_business_days_invalid(days):
    with pytest.raises(ValueError, match="non-negative integer"):
        add_business_days(
            date(2025, 1, 6),
            days,
            SettlementCalendar.SIFMA,
        )


@pytest.mark.parametrize(
    ("calendar", "holiday"),
    [
        (SettlementCalendar.SIFMA, datetime(2025, 12, 25)),
        (SettlementCalendar.TARGET2, datetime(2025, 12, 25)),
        (SettlementCalendar.TARGET2, datetime(2025, 12, 26)),
    ],
)
def test_holiday_as_datetime_is_not_a_business_day(
    calendar: SettlementCalendar, holiday: datetime
) -> None:
    assert is_business_day(holiday, calendar) is False
    assert is_business_day(holiday.date(), calendar) is False


def test_datetime_inputs_match_date_inputs_and_return_date() -> None:
    as_of = date(2026, 12, 24)
    as_of_datetime = datetime(2026, 12, 24)
    assert (
        settlement_date(as_of_datetime, "USD")
        == settlement_date(as_of, "USD")
        == date(2026, 12, 28)
    )
    assert (
        settlement_date(as_of_datetime, "EUR")
        == settlement_date(as_of, "EUR")
        == date(2026, 12, 29)
    )
    assert type(settlement_date(as_of_datetime)) is date
    assert add_business_days(as_of_datetime, 0, SettlementCalendar.SIFMA) == as_of
    assert type(add_business_days(as_of_datetime, 0, SettlementCalendar.SIFMA)) is date
    assert add_business_days(as_of_datetime, 1, SettlementCalendar.SIFMA) == date(2026, 12, 28)
    assert type(add_business_days(as_of_datetime, 1, SettlementCalendar.SIFMA)) is date


async def test_rest_price_asks_for_settlement_on_unknown_currency() -> None:
    instruments = MagicMock()
    instruments.get_by_isin = AsyncMock(return_value=_bond("AUD"))
    curve = YieldCurve(
        date=date(2024, 12, 16),
        currency="AUD",
        points=[
            CurvePoint(term=Decimal(1), rate=Decimal("0.04"), maturity_date=date(2025, 12, 16))
        ],
        type="ZERO",
    )
    curves = MagicMock()
    curves.get_latest_curve = AsyncMock(return_value=MagicMock(to_domain=lambda: curve))
    request = pricing_router.PricingRequest(isin="AU0000000001", as_of=date(2024, 12, 16))
    with pytest.raises(HTTPException) as raised:
        await pricing_router.price_bond(
            request, instruments, SimpleNamespace(tenant_id="t1"), curves
        )
    assert raised.value.status_code == 422
    assert "settlement_date" in raised.value.detail


def _bond(currency: str = "USD") -> Instrument:
    return Instrument(
        isin="US0000000001",
        issuer="test",
        currency=currency,
        instrument_type=InstrumentType.FIXED,
        coupon=Decimal("4.25"),
        frequency=CouponFrequency.SEMIANNUAL,
        day_count=DayCountConvention.ACT_ACT,
        issue_date=date(2023, 11, 15),
        maturity_date=date(2033, 11, 15),
        face_value=Decimal(100),
    )


def test_engine_default_settles_on_the_currency_rule() -> None:
    as_of = date(2024, 11, 29)
    curve = YieldCurve(
        date=as_of,
        currency="USD",
        points=[CurvePoint(term=Decimal(1), rate=Decimal("0.044"), maturity_date=as_of)],
        type="ZERO",
    )
    engine = BondPricingEngine(CashflowEngine())
    bond = _bond()
    default = engine.price_bond(bond, curve, as_of)
    explicit = engine.price_bond(bond, curve, as_of, settlement_date=date(2024, 12, 2))
    assert default == explicit


def test_desk_price_reports_the_settlement_date() -> None:
    terms = analytics.BondTerms(coupon_pct=Decimal("4.25"), maturity_date=date(2033, 11, 15))
    market = analytics.MarketInput(flat_yield_pct=Decimal("4.40"))
    out = analytics.price(terms, market, date(2024, 11, 29))
    assert out["settlement_date"] == "2024-12-02"
    eur = analytics.price(terms.model_copy(update={"currency": "EUR"}), market, date(2024, 11, 29))
    assert eur["settlement_date"] == "2024-12-03"
    override = analytics.price(terms, market, date(2024, 11, 29), date(2024, 12, 4))
    assert override["settlement_date"] == "2024-12-04"


@pytest.mark.parametrize("calendar", list(SettlementCalendar))
def test_holidays_match_quantlib_2000_to_2050(calendar: SettlementCalendar) -> None:
    ql = pytest.importorskip("QuantLib")
    ql_calendar = {
        SettlementCalendar.SIFMA: ql.UnitedStates(ql.UnitedStates.GovernmentBond),
        SettlementCalendar.TARGET2: ql.TARGET(),
        SettlementCalendar.BANK_OF_ENGLAND: ql.UnitedKingdom(),
        SettlementCalendar.JPX: ql.Japan(),
        SettlementCalendar.SIX: ql.Switzerland(),
    }[calendar]
    day = date(2000, 1, 1)
    mismatches = []
    while day <= date(2050, 12, 31):
        expected = ql_calendar.isBusinessDay(ql.Date(day.day, day.month, day.year))
        if is_business_day(day, calendar) != expected:
            mismatches.append(day)
        day += timedelta(days=1)
    assert mismatches == []
