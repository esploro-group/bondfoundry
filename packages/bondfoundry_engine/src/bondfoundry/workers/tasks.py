"""Background tasks for the BondFoundry engine.

Decorated with :func:`fastworker.task`; submit via
``await client.delay("<name>", ...)``. Handlers run synchronously
at the worker boundary but execute async repository code via
``run_async`` so they share the engine's SQLAlchemy machinery.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from datetime import date
from decimal import Decimal
from typing import Any, Literal, TypeVar, cast

from fastworker import task

logger = logging.getLogger("bondfoundry.workers.tasks")

# The instrument catalog is tenant-shared; fastworker tasks run as the
# engine actor, so they pass an explicit engine scope to the repository.
_ENGINE_TENANT_SCOPE = "engine"

T = TypeVar("T")


def run_async(coro: Coroutine[Any, Any, T]) -> T:
    """Run an async coroutine inside a sync fastworker task."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@task
def health_check_task() -> str:
    """Basic health probe; workers return their host string."""
    import socket

    return f"worker {socket.gethostname()} healthy"


@task
def ingest_curves_task(
    currencies: list[str] | None = None,
    source: str = "mock",
    force_update: bool = False,
) -> dict[str, Any]:
    logger.info(
        "Starting curve ingestion",
        extra={"currencies": currencies, "source": source},
    )

    async def _ingest() -> dict[str, Any]:
        from bondfoundry.database import get_db_session
        from bondfoundry.services import MarketDataService

        async for session in get_db_session():
            service = MarketDataService(session, default_source=source)
            result = await service.ingest_batch(
                currencies=currencies, source=source, force_update=force_update
            )
            return {
                "total": result.total_attempted,
                "successful": result.successful,
                "failed": result.failed,
                "success_rate": result.success_rate,
            }
        raise RuntimeError("Database session not available")

    out = run_async(_ingest())
    logger.info("Curve ingestion done", extra={"result": out})
    return out


@task
def ingest_curve_task(
    currency: str,
    curve_date: str | None = None,
    source: str = "mock",
    force_update: bool = False,
) -> dict[str, Any]:
    parsed = date.fromisoformat(curve_date) if curve_date else None
    logger.info(
        "Starting curve ingestion (single)",
        extra={"currency": currency, "date": str(parsed), "source": source},
    )

    async def _ingest() -> dict[str, Any]:
        from bondfoundry.database import get_db_session
        from bondfoundry.services import MarketDataService

        async for session in get_db_session():
            service = MarketDataService(session, default_source=source)
            result = await service.ingest_curve(
                currency=currency,
                curve_date=parsed,
                source=source,
                force_update=force_update,
            )
            return {
                "success": result.success,
                "curve_id": result.curve_id,
                "currency": result.currency,
                "date": result.curve_date.isoformat() if result.curve_date else None,
                "points_count": result.points_count,
                "message": result.message,
            }
        raise RuntimeError("Database session not available")

    out = run_async(_ingest())
    logger.info("Single curve ingestion done", extra={"result": out})
    return out


@task
def check_stale_curves_task(
    max_age_days: int = 1,
    auto_refresh: bool = False,
    source: str = "mock",
) -> dict[str, Any]:
    logger.info("Checking for stale curves", extra={"max_age_days": max_age_days})

    async def _check() -> dict[str, Any]:
        from bondfoundry.database import get_db_session
        from bondfoundry.services import MarketDataService

        async for session in get_db_session():
            service = MarketDataService(session, default_source=source)
            stale = await service.check_stale_curves(max_age_days=max_age_days)
            refresh_result = None
            if auto_refresh and stale:
                result = await service.ingest_batch(
                    currencies=stale, source=source, force_update=True
                )
                refresh_result = {
                    "refreshed": result.successful,
                    "failed": result.failed,
                }
            return {
                "stale_currencies": stale,
                "stale_count": len(stale),
                "refresh_result": refresh_result,
            }
        raise RuntimeError("Database session not available")

    out = run_async(_check())
    logger.info("Stale curve check done", extra={"result": out})
    return out


@task
def run_eod_task(
    portfolio_id: str,
    as_of_date: str,
    position_date: str | None = None,
    force_recalculate: bool = False,
) -> dict[str, Any]:
    logger.info(
        "Starting EOD valuation",
        extra={"portfolio_id": portfolio_id, "as_of": as_of_date},
    )

    async def _run_eod() -> dict[str, Any]:
        from bondfoundry.database import get_db_session
        from bondfoundry.services import EODWorkflowService

        async for session in get_db_session():
            service = EODWorkflowService(session)
            result = await service.run_eod_valuation(
                portfolio_id=portfolio_id,
                as_of=date.fromisoformat(as_of_date),
                position_date=(date.fromisoformat(position_date) if position_date else None),
                force_recalculate=force_recalculate,
            )
            return {
                "report_id": result.report_id,
                "portfolio_id": result.portfolio_id,
                "as_of": result.as_of.isoformat(),
                "status": result.status,
                "total_market_value": str(result.total_market_value),
                "total_dv01": str(result.total_dv01),
                "position_count": result.position_count,
                "successful": result.successful,
                "failed": result.failed,
                "errors": result.errors,
            }
        raise RuntimeError("Database session not available")

    out = run_async(_run_eod())
    logger.info("EOD valuation done", extra={"report": out.get("report_id")})
    return out


@task
def run_batch_eod_task(
    portfolio_ids: list[str],
    as_of_date: str,
    force_recalculate: bool = False,
) -> dict[str, Any]:
    logger.info(
        "Starting batch EOD",
        extra={"count": len(portfolio_ids), "as_of": as_of_date},
    )

    async def _run() -> dict[str, Any]:
        from bondfoundry.database import get_db_session
        from bondfoundry.services import EODWorkflowService

        results = []
        errors = []
        async for session in get_db_session():
            service = EODWorkflowService(session)
            for portfolio_id in portfolio_ids:
                try:
                    result = await service.run_eod_valuation(
                        portfolio_id=portfolio_id,
                        as_of=date.fromisoformat(as_of_date),
                        force_recalculate=force_recalculate,
                    )
                    results.append(
                        {
                            "portfolio_id": result.portfolio_id,
                            "report_id": result.report_id,
                            "status": result.status,
                            "total_market_value": str(result.total_market_value),
                        }
                    )
                except Exception as exc:
                    errors.append(f"{portfolio_id}: {exc}")
            return {
                "as_of": as_of_date,
                "total_portfolios": len(portfolio_ids),
                "successful": len(results),
                "failed": len(errors),
                "results": results,
                "errors": errors,
            }
        raise RuntimeError("Database session not available")

    out = run_async(_run())
    logger.info(
        "Batch EOD done",
        extra={"successful": out["successful"], "failed": out["failed"]},
    )
    return out


@task
def run_scenario_task(
    portfolio_id: str,
    as_of_date: str,
    shift_type: str = "parallel",
    magnitude_bp: int = 100,
    position_date: str | None = None,
) -> dict[str, Any]:
    logger.info(
        "Starting scenario analysis",
        extra={
            "portfolio_id": portfolio_id,
            "shift_type": shift_type,
            "magnitude_bp": magnitude_bp,
        },
    )

    async def _run() -> dict[str, Any]:
        from bondfoundry.database import get_db_session
        from bondfoundry.services import EODWorkflowService

        async for session in get_db_session():
            service = EODWorkflowService(session)
            result = await service.run_scenario_analysis(
                portfolio_id=portfolio_id,
                as_of=date.fromisoformat(as_of_date),
                shift_type=cast(Literal["parallel", "twist", "butterfly", "custom"], shift_type),
                magnitude_bp=magnitude_bp,
                position_date=(date.fromisoformat(position_date) if position_date else None),
            )
            return {
                "report_id": result.report_id,
                "portfolio_id": result.portfolio_id,
                "as_of": result.as_of.isoformat(),
                "scenario_name": result.scenario_name,
                "shift_type": result.shift_type,
                "magnitude_bp": result.magnitude_bp,
                "base_value": str(result.base_value),
                "scenario_value": str(result.scenario_value),
                "total_pnl": str(result.total_pnl),
                "pnl_percent": str(result.pnl_percent),
                "position_count": result.position_count,
            }
        raise RuntimeError("Database session not available")

    out = run_async(_run())
    logger.info("Scenario analysis done", extra={"total_pnl": out.get("total_pnl")})
    return out


@task
def run_shift_ladder_task(
    portfolio_id: str,
    as_of_date: str,
    shifts_bp: list[int] | None = None,
    position_date: str | None = None,
) -> dict[str, Any]:
    shifts_bp = shifts_bp or [-100, -50, -25, -10, 10, 25, 50, 100]
    logger.info(
        "Starting shift ladder",
        extra={"portfolio_id": portfolio_id, "shifts": shifts_bp},
    )

    async def _run() -> dict[str, Any]:
        from bondfoundry.database import get_db_session
        from bondfoundry.services import EODWorkflowService

        async for session in get_db_session():
            service = EODWorkflowService(session)
            result = await service.run_shift_ladder(
                portfolio_id=portfolio_id,
                as_of=date.fromisoformat(as_of_date),
                shifts_bp=shifts_bp,
                position_date=(date.fromisoformat(position_date) if position_date else None),
            )
            return result
        raise RuntimeError("Database session not available")

    out = run_async(_run())
    logger.info("Shift ladder done", extra={"portfolio_id": portfolio_id})
    return out


@task
def batch_pricing_task(
    isins: list[str],
    as_of_date: str,
    curve_id: int | None = None,
) -> dict[str, Any]:
    logger.info(
        "Starting batch pricing",
        extra={"count": len(isins), "as_of": as_of_date},
    )

    async def _price() -> dict[str, Any]:
        from bondfoundry.database import get_db_session
        from bondfoundry.engines import BondPricingEngine, CashflowEngine
        from bondfoundry.repositories import CurveRepository, InstrumentRepository

        async for session in get_db_session():
            instrument_repo = InstrumentRepository(session)
            curve_repo = CurveRepository(session)
            cashflow_engine = CashflowEngine()
            pricing_engine = BondPricingEngine(cashflow_engine)
            valuation_date = date.fromisoformat(as_of_date)
            results = []
            errors = []

            for isin in isins:
                try:
                    instrument = await instrument_repo.get_by_isin(
                        isin, tenant_id=_ENGINE_TENANT_SCOPE
                    )
                    if not instrument:
                        errors.append(f"{isin}: Instrument not found")
                        continue
                    if curve_id:
                        db_curve = await curve_repo.get_by_id(curve_id)
                    else:
                        db_curve = await curve_repo.get_latest_curve(instrument.currency)
                    if not db_curve:
                        errors.append(f"{isin}: No curve found for {instrument.currency}")
                        continue
                    curve = db_curve.to_domain()
                    result = pricing_engine.price_bond(instrument, curve, valuation_date)
                    results.append(
                        {
                            "isin": result.isin,
                            "clean_price": str(result.clean_price),
                            "dirty_price": str(result.dirty_price),
                            "accrued_interest": str(result.accrued_interest),
                            "ytm": (
                                str(result.yield_to_maturity) if result.yield_to_maturity else None
                            ),
                        }
                    )
                except Exception as exc:
                    errors.append(f"{isin}: {exc}")

            return {
                "as_of": as_of_date,
                "successful": len(results),
                "failed": len(errors),
                "results": results,
                "errors": errors,
            }
        raise RuntimeError("Database session not available")

    out = run_async(_price())
    logger.info(
        "Batch pricing done",
        extra={"successful": out["successful"], "failed": out["failed"]},
    )
    return out


@task
def calculate_portfolio_risk_task(
    isins: list[str],
    as_of_date: str,
    position_sizes: dict[str, str] | None = None,
) -> dict[str, Any]:
    logger.info(
        "Starting portfolio risk",
        extra={"count": len(isins), "as_of": as_of_date},
    )

    async def _calc() -> dict[str, Any]:
        from bondfoundry.database import get_db_session
        from bondfoundry.engines import BondPricingEngine, BondRiskEngine, CashflowEngine
        from bondfoundry.repositories import CurveRepository, InstrumentRepository

        async for session in get_db_session():
            instrument_repo = InstrumentRepository(session)
            curve_repo = CurveRepository(session)
            cashflow_engine = CashflowEngine()
            pricing_engine = BondPricingEngine(cashflow_engine)
            risk_engine = BondRiskEngine(pricing_engine, cashflow_engine)
            valuation_date = date.fromisoformat(as_of_date)
            results = []
            errors = []
            total_dv01 = Decimal("0")

            for isin in isins:
                try:
                    position_size = (
                        Decimal(str(position_sizes[isin]))
                        if position_sizes and isin in position_sizes
                        else Decimal("1")
                    )
                    instrument = await instrument_repo.get_by_isin(
                        isin, tenant_id=_ENGINE_TENANT_SCOPE
                    )
                    if not instrument:
                        errors.append(f"{isin}: Instrument not found")
                        continue
                    db_curve = await curve_repo.get_latest_curve(instrument.currency)
                    if not db_curve:
                        errors.append(f"{isin}: No curve found for {instrument.currency}")
                        continue
                    curve = db_curve.to_domain()
                    measures = risk_engine.calculate_risk_measures(
                        instrument, curve, valuation_date, position_size
                    )
                    results.append(
                        {
                            "isin": isin,
                            "position_size": str(position_size),
                            "dv01": str(measures.dv01),
                            "duration": str(measures.duration),
                            "convexity": (str(measures.convexity) if measures.convexity else None),
                        }
                    )
                    total_dv01 += measures.dv01
                except Exception as exc:
                    errors.append(f"{isin}: {exc}")

            return {
                "as_of": as_of_date,
                "bond_count": len(results),
                "total_dv01": str(total_dv01),
                "results": results,
                "errors": errors,
            }
        raise RuntimeError("Database session not available")

    out = run_async(_calc())
    logger.info(
        "Portfolio risk done",
        extra={"bond_count": out["bond_count"], "total_dv01": out["total_dv01"]},
    )
    return out


__all__ = [
    "batch_pricing_task",
    "calculate_portfolio_risk_task",
    "check_stale_curves_task",
    "health_check_task",
    "ingest_curve_task",
    "ingest_curves_task",
    "run_batch_eod_task",
    "run_eod_task",
    "run_scenario_task",
    "run_shift_ladder_task",
]
