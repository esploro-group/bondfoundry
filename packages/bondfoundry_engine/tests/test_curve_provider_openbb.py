"""OpenBB curve adapter tests via fixture replay.

The ``openbb`` package is optional and not installed in CI; these tests replay
recorded rows (one row per tenor: ``maturity`` and ``rate`` in percent) so the
tenor mapping, the unknown-maturity error and the date selection are exercised
offline.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from bondfoundry.integrations import OpenBBCurveProvider
from bondfoundry.models.curve import CurveSource

FIXTURES = Path(__file__).parent / "fixtures" / "openbb"


async def test_openbb_fixture_replay_maps_tenors_onto_the_grid():
    provider = OpenBBCurveProvider.from_fixture(FIXTURES)
    curve = await provider.get_curve(date(2026, 5, 27), "USD")

    assert curve is not None
    assert curve.currency == "USD"
    assert provider.source is CurveSource.OPENBB
    rates = {point.term: point.rate for point in curve.points}
    assert rates[Decimal("0.25")] == Decimal("0.0495")  # 3M, normalised from %
    assert rates[Decimal("10")] == Decimal("0.0435")  # 10Y
    assert [point.term for point in curve.points] == sorted(rates)


async def test_openbb_missing_tenor_is_left_out():
    provider = OpenBBCurveProvider.from_fixture(FIXTURES)
    curve = await provider.get_curve(date(2026, 5, 27), "EUR")

    assert curve is not None
    assert {point.term for point in curve.points} == {Decimal("0.25"), Decimal("10")}


async def test_openbb_unknown_maturity_is_rejected():
    provider = OpenBBCurveProvider.from_fixture(FIXTURES)
    with pytest.raises(ValueError, match=r"2W.*not on\s+bondfoundry's tenor grid"):
        await provider.get_curve(date(2026, 5, 27), "GBP")


async def test_openbb_selects_the_curve_for_the_requested_date():
    provider = OpenBBCurveProvider.from_fixture(FIXTURES)
    curve = await provider.get_curve(date(2026, 5, 26), "USD")

    assert curve is not None
    rates = {point.term: point.rate for point in curve.points}
    assert rates[Decimal("10")] == Decimal("0.0430")

    assert await provider.get_curve(date(2026, 5, 20), "USD") is None


async def test_openbb_unknown_provider_is_rejected():
    with pytest.raises(ValueError, match="Unknown OpenBB provider"):
        OpenBBCurveProvider(openbb_provider="nope")


def test_openbb_is_selectable_in_the_market_data_service():
    from bondfoundry.services.market_data import MarketDataService

    assert MarketDataService.PROVIDERS["openbb"] is OpenBBCurveProvider
