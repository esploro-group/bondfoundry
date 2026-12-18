"""QuantLib-backed pricing engines (production backend).

The toy engines under ``bondfoundry.engines`` ship for fast unit tests
and a believable demo workload. Real deployments flip
``BONDFOUNDRY_PRICING_BACKEND=quantlib`` and the engine factory in
``engines/__init__.py`` returns these adapters instead.

What this module gets you over the toy engines:

- Day-count via ``ql.Actual360 / ActualActual / Thirty360`` per
  ISDA/AFB/ICMA conventions, not a wall-clock fudge.
- Settlement calendars (SIFMA, TARGET2, JPX, BankOfEngland, custom)
  via ``ql.Calendar``. The toy engine reads the same lags and uses a small
  holiday table for these calendars (``engines/settlement.py``).
- Brent solver for YTM. Survives negative rates and non-USD bonds.
- Nelson-Siegel / spline shifts via ``ql.FittedBondDiscountCurve``.
- Callable / putable / FRN schedules via ``ql.CallableFixedRateBond``
  and ``ql.FloatingRateBond``.

The QuantLib pip wheel (~50 MB) is an *optional* dependency. The
adapters fall back gracefully when ``QuantLib`` isn't importable so
unit tests don't need it installed.
"""

from .conventions import (
    DayCount,
    SettlementCalendar,
    convention_for_currency,
    day_count_for,
    settlement_days_for,
)
from .fx import FXConverter, convert_to_usd
from .pricing import QuantLibBondPricingEngine
from .risk import QuantLibBondRiskEngine
from .scenarios import nelson_siegel_shift, parallel_shift, twist_shift

__all__ = [
    "DayCount",
    "FXConverter",
    "QuantLibBondPricingEngine",
    "QuantLibBondRiskEngine",
    "SettlementCalendar",
    "convention_for_currency",
    "convert_to_usd",
    "day_count_for",
    "nelson_siegel_shift",
    "parallel_shift",
    "settlement_days_for",
    "twist_shift",
]
