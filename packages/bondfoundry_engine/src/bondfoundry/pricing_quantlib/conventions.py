"""Day-count + settlement conventions per currency / sector.

Looked up from a single table. Adopters whose desk uses different
conventions (e.g. private credit on ACT/360) extend this table; the
rest of the QuantLib adapters read through ``convention_for_currency``
so the upgrade is local.

Day-count strings match QuantLib's own names so adopters can compare
output against published reference data without an extra translation
table.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class DayCount(str, Enum):
    """QuantLib day-count tags."""

    ACT_ACT_ISDA = "ActualActual.ISDA"
    ACT_ACT_AFB = "ActualActual.AFB"
    ACT_ACT_ICMA = "ActualActual.ISMA"
    ACT_360 = "Actual360"
    ACT_365_FIXED = "Actual365Fixed"
    THIRTY_360_BOND = "Thirty360.BondBasis"
    THIRTY_360_EU = "Thirty360.European"


class SettlementCalendar(str, Enum):
    """QuantLib calendar tags."""

    SIFMA = "UnitedStates.GovernmentBond"  # US Treasury / agency
    TARGET2 = "TARGET"  # EUR sovereign
    BANK_OF_ENGLAND = "UnitedKingdom"  # GBP gilts
    JPX = "Japan"  # JPY JGBs
    SIX = "Switzerland"  # CHF Confederation


@dataclass(frozen=True)
class Convention:
    currency: str
    day_count: DayCount
    calendar: SettlementCalendar
    settlement_days: int
    curve_day_count: DayCount | None = None

    @property
    def discount_day_count(self) -> DayCount:
        return self.curve_day_count or self.day_count


_CONVENTIONS_BY_CURRENCY: dict[str, Convention] = {
    # ICMA needs coupon reference periods. Keep the USD zero curve on ISDA.
    "USD": Convention(
        "USD",
        DayCount.ACT_ACT_ICMA,
        SettlementCalendar.SIFMA,
        1,
        curve_day_count=DayCount.ACT_ACT_ISDA,
    ),
    "EUR": Convention("EUR", DayCount.ACT_ACT_ICMA, SettlementCalendar.TARGET2, 2),
    "GBP": Convention("GBP", DayCount.ACT_ACT_ICMA, SettlementCalendar.BANK_OF_ENGLAND, 1),
    "JPY": Convention("JPY", DayCount.ACT_ACT_ISDA, SettlementCalendar.JPX, 2),
    "CHF": Convention("CHF", DayCount.ACT_ACT_ICMA, SettlementCalendar.SIX, 2),
}

# A handful of common deviations from currency defaults — adopters
# typically extend this rather than touching the per-currency map.
_OVERRIDES_BY_SECTOR: dict[str, Convention] = {
    # US corporates and munis moved to T+1 regular-way settlement on
    # 28 May 2024 (SEC Rule 15c6-1 as amended; MSRB Rule G-15). The
    # overrides stay for the 30/360 day count, which differs from USD.
    "USD-CORP": Convention("USD", DayCount.THIRTY_360_BOND, SettlementCalendar.SIFMA, 1),
    "USD-MUNI": Convention("USD", DayCount.THIRTY_360_BOND, SettlementCalendar.SIFMA, 1),
    "EUR-CORP": Convention("EUR", DayCount.ACT_365_FIXED, SettlementCalendar.TARGET2, 2),
}


def convention_for_currency(currency: str, *, sector: str | None = None) -> Convention:
    """Return the QuantLib convention for ``currency`` (optionally per sector)."""
    currency = currency.strip().upper()
    sector = sector.strip().upper() if sector else None
    key = f"{currency}-{sector}" if sector else None
    if key and key in _OVERRIDES_BY_SECTOR:
        return _OVERRIDES_BY_SECTOR[key]
    if currency in _CONVENTIONS_BY_CURRENCY:
        return _CONVENTIONS_BY_CURRENCY[currency]
    # Fail closed — refuse to price what we don't have a convention for.
    raise KeyError(
        f"no day-count / calendar convention registered for currency {currency!r} "
        f"(sector={sector!r}). Extend bondfoundry.pricing_quantlib.conventions."
    )


def day_count_for(currency: str, *, sector: str | None = None) -> DayCount:
    return convention_for_currency(currency, sector=sector).day_count


def settlement_days_for(currency: str, *, sector: str | None = None) -> int:
    return convention_for_currency(currency, sector=sector).settlement_days


__all__ = [
    "Convention",
    "DayCount",
    "SettlementCalendar",
    "convention_for_currency",
    "day_count_for",
    "settlement_days_for",
]
