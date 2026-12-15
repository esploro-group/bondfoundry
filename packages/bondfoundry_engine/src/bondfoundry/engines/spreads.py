"""Clean-price spreads for fixed and zero-coupon bullet bonds."""

from datetime import date
from decimal import Decimal

from ..domain.entities import YieldCurve
from ..models.instrument import Instrument, InstrumentType
from .pricing import BondPricingEngine

RATE_TOLERANCE = Decimal("1e-11")
MAX_ITERATIONS = 100


def _solve(
    schedule: list[tuple[Decimal, Decimal]], target: Decimal, curve: YieldCurve | None
) -> Decimal:
    """Solve for a constant annual rate increment. A zero base curve gives YTM."""
    # Cache the interpolations; do not round the PV to a quoted price inside the solve.
    payments = [
        (t, amount, 1 + curve.get_rate(t) if curve is not None else Decimal(1))
        for t, amount in schedule
    ]
    # Positive payments make PV decreasing and convex. Newton steps from below
    # the root stay below it. From above, guard against crossing the open
    # lower bound where the first discount factor would become undefined.
    low = -min(base for _, _, base in payments)
    trial = Decimal(0)
    for _ in range(MAX_ITERATIONS):
        pv = slope = Decimal(0)
        for term, amount, base in payments:
            discounted = amount / (base + trial) ** term
            pv += discounted
            slope -= term * discounted / (base + trial)
        step = (pv - target) / slope
        if abs(step) <= RATE_TOLERANCE and abs(pv - target) <= target * Decimal("1e-10"):
            return trial
        if pv > target:
            low = trial
        candidate = trial - step
        trial = candidate if candidate > low else (low + trial) / 2
    raise ValueError("spread solver did not converge")


def solve_spreads(
    pricing: BondPricingEngine,
    instrument: Instrument,
    curve: YieldCurve,
    settlement: date,
    clean_price: Decimal,
) -> tuple[Decimal, Decimal, Decimal]:
    """Return maturity tenor, annual YTM and Z-spread as decimals (not bp)."""
    if instrument.instrument_type not in (InstrumentType.FIXED, InstrumentType.ZERO_COUPON):
        raise ValueError("spreads require a fixed or zero-coupon bond")
    if not clean_price.is_finite() or clean_price <= 0:
        raise ValueError("clean_price must be finite and positive")
    if any(p.rate <= -1 for p in curve.points):
        raise ValueError("annual benchmark rates must exceed -100%")
    engine = pricing.cashflow_engine
    flows = engine.generate_cashflows(instrument, settlement)
    schedule = pricing._schedule(flows, settlement, instrument)
    if not schedule:
        raise ValueError("bond must have positive time to maturity at settlement")
    accrued = engine.calculate_accrued_interest(instrument, settlement)
    dirty = clean_price * instrument.face_value / 100 + accrued
    # Use the same unrounded solve for both: the regular desk YTM is rounded to
    # six decimal places, which loses precision when subtracting a benchmark.
    return schedule[-1][0], _solve(schedule, dirty, None), _solve(schedule, dirty, curve)
