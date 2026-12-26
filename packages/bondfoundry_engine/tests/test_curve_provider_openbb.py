"""OpenBB curve provider tests via recorded YieldCurveData fixtures and fakes."""

from __future__ import annotations

import builtins
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from bondfoundry.config import Settings
from bondfoundry.integrations import OpenBBCurveProvider
from bondfoundry.models.curve import CurveSource
from bondfoundry.services.market_data import MarketDataService

FIXTURES = Path(__file__).parent / "fixtures" / "openbb"


@dataclass
class _FakeYieldCurveRow:
    date: date
    maturity: str
    rate: float | None


class _FakeOpenBB:
    def __init__(self, rows: list[_FakeYieldCurveRow]) -> None:
        self.calls: list[dict[str, object]] = []
        self._rows = rows
        self.fixedincome = SimpleNamespace(
            government=SimpleNamespace(yield_curve=self._yield_curve)
        )

    def _yield_curve(self, **kwargs: object) -> SimpleNamespace:
        self.calls.append(kwargs)
        return SimpleNamespace(results=self._rows)


async def test_openbb_fixture_replay_tenor_mapping_and_missing_tenor():
    """Maps OpenBB maturities to bondfoundry terms and omits missing (None) tenors."""
    provider = OpenBBCurveProvider.from_fixture(FIXTURES, provider="fred")
    curve = await provider.get_curve(date(2026, 5, 27), "USD")

    assert curve is not None
    assert provider.source is CurveSource.OPENBB
    assert curve.date == date(2026, 5, 27)
    assert curve.currency == "USD"

    rates = {p.term: p.rate for p in curve.points}
    assert rates[Decimal("0.25")] == Decimal("0.0495")  # month_3
    assert rates[Decimal("0.5")] == Decimal("0.0485")  # month_6
    assert rates[Decimal("1")] == Decimal("0.0470")  # year_1
    assert Decimal("2") not in rates  # year_2 has rate=null in fixture
    assert rates[Decimal("5")] == Decimal("0.0420")
    assert rates[Decimal("7")] == Decimal("0.0425")
    assert rates[Decimal("10")] == Decimal("0.0435")
    assert rates[Decimal("20")] == Decimal("0.0455")
    assert rates[Decimal("30")] == Decimal("0.0460")
    # Points are sorted ascending by term.
    assert [p.term for p in curve.points] == sorted(p.term for p in curve.points)


async def test_openbb_date_selection_and_latest_curve():
    """Selects only the requested observation date; latest picks the max date."""
    provider = OpenBBCurveProvider.from_fixture(FIXTURES, provider="fred")

    older = await provider.get_curve(date(2026, 5, 26), "USD")
    assert older is not None
    assert older.date == date(2026, 5, 26)
    older_rates = {p.term: p.rate for p in older.points}
    assert older_rates[Decimal("10")] == Decimal("0.0430")
    assert Decimal("2") in older_rates  # present on 2026-05-26

    missing_date = await provider.get_curve(date(1999, 1, 1), "USD")
    assert missing_date is None

    latest = await provider.get_latest_curve("USD")
    assert latest is not None
    assert latest.date == date(2026, 5, 27)


async def test_openbb_ecb_percentage_normalization():
    """Percentage quotes (>1) are normalized to decimal rates."""
    provider = OpenBBCurveProvider.from_fixture(FIXTURES, provider="ecb")
    curve = await provider.get_curve(date(2026, 5, 27), "EUR")

    assert curve is not None
    rates = {p.term: p.rate for p in curve.points}
    assert rates[Decimal("0.25")] == Decimal("0.0295")
    assert rates[Decimal("10")] == Decimal("0.0285")


async def test_openbb_wrong_currency_returns_none():
    fred = OpenBBCurveProvider.from_fixture(FIXTURES, provider="fred")
    assert await fred.get_curve(date(2026, 5, 27), "EUR") is None
    assert await fred.get_latest_curve("EUR") is None

    ecb = OpenBBCurveProvider.from_fixture(FIXTURES, provider="ecb")
    assert await ecb.get_curve(date(2026, 5, 27), "USD") is None


async def test_openbb_rejects_unknown_maturity():
    """Unknown maturities raise ValueError rather than guessing."""
    fake_obb = _FakeOpenBB(
        [
            _FakeYieldCurveRow(date=date(2026, 5, 27), maturity="year_10", rate=0.0435),
            _FakeYieldCurveRow(date=date(2026, 5, 27), maturity="decade_9", rate=0.05),
        ]
    )
    provider = OpenBBCurveProvider(provider="federal_reserve", obb=fake_obb)

    with pytest.raises(ValueError, match="Unknown OpenBB maturity: 'decade_9'"):
        await provider.get_curve(date(2026, 5, 27), "USD")


async def test_openbb_invokes_sdk_with_provider_and_date():
    fake_obb = _FakeOpenBB(
        [
            _FakeYieldCurveRow(date=date(2026, 5, 27), maturity="month_3", rate=0.049),
            _FakeYieldCurveRow(date=date(2026, 5, 27), maturity="year_10", rate=0.0435),
        ]
    )
    provider = OpenBBCurveProvider(provider="federal_reserve", obb=fake_obb)

    curve = await provider.get_curve(date(2026, 5, 27), "USD")
    assert curve is not None
    assert fake_obb.calls == [{"provider": "federal_reserve", "date": "2026-05-27"}]
    assert len(curve.points) == 2


def test_openbb_rejects_unsupported_provider():
    with pytest.raises(ValueError, match="Unsupported OpenBB provider: 'bloomberg'"):
        OpenBBCurveProvider(provider="bloomberg")


async def test_openbb_missing_dependency_raises_clear_error(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "openbb":
            raise ImportError("No module named 'openbb'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    provider = OpenBBCurveProvider(provider="fred")

    with pytest.raises(ImportError, match=r"bondfoundry-engine\[openbb\]"):
        await provider.get_curve(date(2026, 5, 27), "USD")


def test_market_data_service_selects_openbb_provider():
    service = MarketDataService(
        session=MagicMock(),
        default_source="openbb",
        openbb_provider="ecb",
    )
    provider = service.get_provider("openbb")
    assert isinstance(provider, OpenBBCurveProvider)
    assert provider.provider == "ecb"
    assert provider.default_currency == "EUR"


def test_settings_supports_curve_provider_and_openbb_provider(monkeypatch):
    monkeypatch.setenv("BONDFOUNDRY_CURVE_PROVIDER", "openbb")
    monkeypatch.setenv("BONDFOUNDRY_OPENBB_PROVIDER", "federal_reserve")
    settings = Settings()
    assert settings.curve_provider == "openbb"
    assert settings.openbb_provider == "federal_reserve"
