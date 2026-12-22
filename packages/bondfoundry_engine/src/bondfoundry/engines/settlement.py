"""Settlement dates for the built-in engine, per currency.

One function, :func:`settlement_date`, used by the desk analytics, ``BondPricingEngine``
and the REST router. The settlement lag comes from the conventions table the QuantLib
backend already reads (``pricing_quantlib/conventions.py``, which does not import QuantLib),
and the date steps over weekends and the holidays of that convention's calendar.

The holiday rules below are a small table for the five calendars in the conventions table,
written to give the same business days as QuantLib's ``UnitedStates(GovernmentBond)``,
``TARGET()``, ``UnitedKingdom()``, ``Japan()`` and ``Switzerland()`` calendars. The test
``test_settlement.py`` compares every day from 2000 to 2050 against QuantLib when it is
installed. Dates outside that range, and holidays announced after this table was written,
are not checked; pass an explicit ``settlement_date`` when a desk calendar disagrees.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from functools import cache

from ..pricing_quantlib.conventions import (
    SettlementCalendar,
    convention_for_currency,
)

# ---------------------------------------------------------------------------
# Date helpers
# ---------------------------------------------------------------------------


@cache
def _easter_sunday(year: int) -> date:
    """Western (Gregorian) Easter Sunday, anonymous Gregorian algorithm."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month, day = divmod(h + ell - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """The ``n``-th ``weekday`` (Monday=0) of ``month``; ``n=-1`` for the last one."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    last = (date(year + month // 12, month % 12 + 1, 1)) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _observed_us(d: date) -> date:
    """US rule: a Saturday holiday is observed on Friday, a Sunday one on Monday."""
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


_MON, _THU = 0, 3

# ---------------------------------------------------------------------------
# Holiday rules, one function per calendar, each returning a year's weekday holidays
# ---------------------------------------------------------------------------


def _us_government_bond(year: int) -> set[date]:
    easter = _easter_sunday(year)
    days = {
        date(year, 1, 1) if date(year, 1, 1).weekday() != 6 else date(year, 1, 2),
        _nth_weekday(year, 2, _MON, 3),  # Washington's Birthday
        _nth_weekday(year, 5, _MON, -1),  # Memorial Day
        _observed_us(date(year, 7, 4)),
        _nth_weekday(year, 9, _MON, 1),  # Labor Day
        _nth_weekday(year, 10, _MON, 2),  # Columbus Day
        _nth_weekday(year, 11, _THU, 4),  # Thanksgiving
        _observed_us(date(year, 12, 25)),
    }
    if year >= 1983:
        days.add(_nth_weekday(year, 1, _MON, 3))  # Martin Luther King Jr. Day
    good_friday = easter - timedelta(days=2)
    # As in QuantLib's UnitedStates(GovernmentBond) calendar, Good Friday is a business
    # day when it falls in the first week of April.
    if good_friday.day > 7:
        days.add(good_friday)
    if year >= 2022:
        days.add(_observed_us(date(year, 6, 19)))  # Juneteenth
    veterans = date(year, 11, 11)
    if veterans.weekday() == 6:
        veterans += timedelta(days=1)
    days.add(veterans)
    days |= {d for d in _US_SPECIAL_CLOSINGS if d.year == year}
    return days


# One-off closings that QuantLib's UnitedStates(GovernmentBond) calendar also has.
_US_SPECIAL_CLOSINGS = frozenset(
    {
        date(2004, 6, 11),  # President Reagan
        date(2012, 10, 30),  # Hurricane Sandy
        date(2018, 12, 5),  # President G.H.W. Bush
    }
)


def _target(year: int) -> set[date]:
    easter = _easter_sunday(year)
    days = {date(year, 1, 1), date(year, 12, 25)}
    if year >= 2000:
        days |= {
            easter - timedelta(days=2),
            easter + timedelta(days=1),
            date(year, 5, 1),
            date(year, 12, 26),
        }
    if year in (1998, 1999, 2001):
        days.add(date(year, 12, 31))
    return days


def _united_kingdom(year: int) -> set[date]:
    easter = _easter_sunday(year)
    new_year = date(year, 1, 1)
    days = {
        new_year if new_year.weekday() < 5 else new_year + timedelta(days=7 - new_year.weekday()),
        easter - timedelta(days=2),
        easter + timedelta(days=1),
        _nth_weekday(year, 8, _MON, -1),  # Summer bank holiday
    }
    early_may = {1995: date(1995, 5, 8), 2020: date(2020, 5, 8)}
    days.add(early_may.get(year, _nth_weekday(year, 5, _MON, 1)))
    spring = {
        2002: date(2002, 6, 4),
        2012: date(2012, 6, 4),
        2022: date(2022, 6, 2),
    }
    days.add(spring.get(year, _nth_weekday(year, 5, _MON, -1)))
    christmas, boxing = date(year, 12, 25), date(year, 12, 26)
    if christmas.weekday() == 5:  # Saturday: observed Mon 27, Boxing Day Tue 28
        days |= {date(year, 12, 27), date(year, 12, 28)}
    elif christmas.weekday() == 6:  # Sunday: Boxing Day Mon 26, Christmas Tue 27
        days |= {boxing, date(year, 12, 27)}
    elif christmas.weekday() == 4:  # Friday: Boxing Day (Saturday) observed Monday 28
        days |= {christmas, date(year, 12, 28)}
    else:
        days |= {christmas, boxing}
    days |= {d for d in _UK_SPECIAL if d.year == year}
    return days


_UK_SPECIAL = frozenset(
    {
        date(1999, 12, 31),  # Millennium
        date(2002, 6, 3),  # Golden Jubilee
        date(2011, 4, 29),  # Royal wedding
        date(2012, 6, 5),  # Diamond Jubilee
        date(2022, 6, 3),  # Platinum Jubilee
        date(2022, 9, 19),  # State funeral of Queen Elizabeth II
        date(2023, 5, 8),  # Coronation of King Charles III
    }
)


def _switzerland(year: int) -> set[date]:
    easter = _easter_sunday(year)
    return {
        date(year, 1, 1),
        date(year, 1, 2),  # Berchtoldstag
        easter - timedelta(days=2),
        easter + timedelta(days=1),
        easter + timedelta(days=39),  # Ascension
        easter + timedelta(days=50),  # Whit Monday
        date(year, 5, 1),
        date(year, 8, 1),  # National Day
        date(year, 12, 25),
        date(year, 12, 26),
    }


def _equinox_day(year: int, vernal: bool) -> int:
    """Day of March (vernal) or September (autumnal) of the equinox, 1980-2099."""
    base = 20.8431 if vernal else 23.2488
    return int(base + 0.242194 * (year - 1980) - (year - 1980) // 4)


def _japan(year: int) -> set[date]:
    bank = {date(year, 1, 2), date(year, 1, 3), date(year, 12, 31)}  # bank holidays only
    fixed = {
        date(year, 1, 1),
        date(year, 2, 11),  # National Foundation Day
        date(year, 3, _equinox_day(year, vernal=True)),
        date(year, 4, 29),  # Showa Day
        date(year, 5, 3),  # Constitution Day
        date(year, 5, 4),  # Greenery Day
        date(year, 5, 5),  # Children's Day
        date(year, 9, _equinox_day(year, vernal=False)),
        date(year, 11, 3),  # Culture Day
        date(year, 11, 23),  # Labour Thanksgiving Day
    }
    if year >= 2020:
        fixed.add(date(year, 2, 23))  # Emperor's Birthday (Naruhito)
    elif year <= 2018:
        fixed.add(date(year, 12, 23))  # Emperor's Birthday (Akihito)
    if year >= 2016:  # Mountain Day
        fixed.add({2020: date(2020, 8, 10), 2021: date(2021, 8, 8)}.get(year, date(year, 8, 11)))
    moving = {
        _nth_weekday(year, 1, _MON, 2),  # Coming of Age Day
        # Respect for the Aged Day
        _nth_weekday(year, 9, _MON, 3) if year >= 2003 else date(year, 9, 15),
    }
    marine = {2020: date(2020, 7, 23), 2021: date(2021, 7, 22)}
    moving.add(
        marine.get(year, _nth_weekday(year, 7, _MON, 3) if year >= 2003 else date(year, 7, 20))
    )
    sports = {2020: date(2020, 7, 24), 2021: date(2021, 7, 23)}
    moving.add(sports.get(year, _nth_weekday(year, 10, _MON, 2)))
    named = fixed | moving | {d for d in _JP_SPECIAL if d.year == year}
    days = named | bank
    # Substitute holiday: a holiday on Sunday moves to the next day that is not a holiday.
    for d in sorted(named):
        if d.weekday() == 6:
            sub = d + timedelta(days=1)
            while sub in named:
                sub += timedelta(days=1)
            days.add(sub)
    # Citizens' holiday: a weekday between two holidays.
    for d in sorted(named):
        between = d + timedelta(days=1)
        if between not in named and between + timedelta(days=1) in named:
            days.add(between)
    return days


_JP_SPECIAL = frozenset(
    {
        date(2019, 4, 30),  # Abdication of Emperor Akihito
        date(2019, 5, 1),  # Accession of Emperor Naruhito
        date(2019, 10, 22),  # Enthronement ceremony
    }
)


_RULES: dict[SettlementCalendar, Callable[[int], set[date]]] = {
    SettlementCalendar.SIFMA: _us_government_bond,
    SettlementCalendar.TARGET2: _target,
    SettlementCalendar.BANK_OF_ENGLAND: _united_kingdom,
    SettlementCalendar.JPX: _japan,
    SettlementCalendar.SIX: _switzerland,
}


@cache
def _holidays(calendar: SettlementCalendar, year: int) -> frozenset[date]:
    return frozenset(_RULES[calendar](year))


def _as_date(day: date) -> date:
    """A plain ``date`` for a ``date`` or ``datetime`` input."""
    return day.date() if isinstance(day, datetime) else day


def is_business_day(day: date, calendar: SettlementCalendar) -> bool:
    """True if ``day`` is neither a weekend nor a holiday of ``calendar``.

    A ``datetime`` is treated as its calendar day.
    """
    day = _as_date(day)
    return day.weekday() < 5 and day not in _holidays(calendar, day.year)


def add_business_days(start: date, days: int, calendar: SettlementCalendar) -> date:
    """``start`` plus ``days`` business days of ``calendar`` (``days`` >= 0).

    A ``datetime`` ``start`` is treated as its calendar day, and the result is a plain ``date``.
    """
    if isinstance(days, bool) or not isinstance(days, int) or days < 0:
        raise ValueError(f"days must be a non-negative integer, got {days!r}")
    current = _as_date(start)
    added = 0
    while added < days:
        current += timedelta(days=1)
        if is_business_day(current, calendar):
            added += 1
    return current


def settlement_date(as_of: date, currency: str = "USD", sector: str | None = None) -> date:
    """Regular settlement date for a trade on ``as_of`` in ``currency``.

    Reads the lag and calendar from the conventions table (for example USD T+1 on the US
    government bond calendar, EUR T+2 on TARGET). Raises ``KeyError`` for a currency the
    table does not cover, like the QuantLib backend; pass an explicit settlement date
    instead. A ``datetime`` ``as_of`` is treated as its calendar day.
    """
    convention = convention_for_currency(currency.upper(), sector=sector)
    return add_business_days(_as_date(as_of), convention.settlement_days, convention.calendar)


__all__ = ["add_business_days", "is_business_day", "settlement_date"]
