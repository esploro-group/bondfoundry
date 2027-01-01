"""MCP tools exposed by the BondFoundry engine.

Before a tool runs, :mod:`.argument_guard` checks its raw arguments
against the tool's schema and the prompt firewall; a refused call is
audited and never reaches the handler. Every tool then runs the policy
gate before executing. The agent loop sees one of three shapes from each
tool:

- **Success** — the structured result dict (the bond price, the trade row, …)
- **HITL envelope** — ``{"requires_human_approval": true, ...}`` when the
  gate routes the action to a human; no mutation happens.
- **PolicyViolation error** — when the gate Denies; FastMCP returns it
  as a tool error with the verbatim rule text in the message. An
  argument-guard refusal is also a tool error, whose text is the JSON
  refusal envelope (``policy_violation.reason`` is ``SCHEMA_VIOLATION``
  or ``PROMPT_INJECTION``).
"""

from __future__ import annotations

import logging
from datetime import UTC, date, timedelta
from decimal import Decimal
from typing import Any

from bondfoundry_policy import PolicyConfig
from mcp.server.fastmcp import FastMCP
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from ..database import database
from ..desk import analytics
from ..desk.analytics import ParCurve
from ..domain.entities import ScenarioShift, YieldCurve
from ..engines import BondPricingEngine, BondRiskEngine, CashflowEngine
from ..models import (
    AuditEvent,
    Curve,
    Instrument,
    Position,
    Trade,
)
from ..models.trade import TradeSide
from ..repositories import (
    CurveRepository,
    InstrumentRepository,
)
from .argument_guard import install_argument_guard
from .gate import ToolAuditScope, enforce, record_tool_allow
from .tool_docs import GOVERNED_TOOL_DOCS, tool_meta

logger = logging.getLogger("bondfoundry.mcp_server.tools")

_cashflow_engine = CashflowEngine()
_pricing_engine = BondPricingEngine(_cashflow_engine)
_risk_engine = BondRiskEngine(_pricing_engine, _cashflow_engine)


def _trade_amount(value: Any, name: str, *, allow_zero: bool = False) -> Decimal:
    """Parse a trade quantity or price; reject non-numbers, NaN, infinity and negatives."""
    try:
        amount = Decimal(str(value))
    except ArithmeticError:
        raise ValueError(f"{name} must be a number, got {value!r}") from None
    if not amount.is_finite() or amount < 0 or (amount == 0 and not allow_zero):
        bound = "zero or more" if allow_zero else "greater than zero"
        raise ValueError(f"{name} must be a finite number {bound}, got {value!r}")
    return amount


def _session_factory() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(database.get_engine(), expire_on_commit=False)


async def _curve_for(session: AsyncSession, currency: str, curve_id: int | None) -> YieldCurve:
    db_curve: Curve | None
    if curve_id:
        db_curve = (
            await session.execute(
                select(Curve).options(selectinload(Curve.points)).where(Curve.id == curve_id)
            )
        ).scalar_one_or_none()
    else:
        db_curve = await CurveRepository(session).get_latest_curve(currency)
    if db_curve is None:
        raise ValueError(f"no curve available for currency {currency!r}")
    return db_curve.to_domain()


def _decimalize(d: Decimal | None) -> str | None:
    return str(d) if d is not None else None


def register_tools(mcp: FastMCP, config: PolicyConfig) -> None:
    """Register the governed BondFoundry tools with the FastMCP app."""

    Session = _session_factory()

    # ============================================================
    # T0 — read / compute
    # ============================================================

    @mcp.tool(name="price_bond", **tool_meta("price_bond"))
    async def price_bond(
        isin: str, as_of: str, portfolio_id: str, curve_id: int | None = None
    ) -> dict[str, Any]:
        """Clean / dirty price + YTM for ``isin`` as of ``as_of``."""
        async with Session() as session:
            outcome = await enforce(
                session,
                tool="price_bond",
                config=config,
                portfolio_id=portfolio_id,
                request_payload={"isin": isin, "as_of": as_of},
            )
            inst = await InstrumentRepository(session).get_by_isin(
                isin, tenant_id=outcome.tenant_id
            )
            if inst is None:
                raise ValueError(f"instrument {isin!r} not found")
            curve = await _curve_for(session, inst.currency, curve_id)
            valuation = date.fromisoformat(as_of)
            result = _pricing_engine.price_bond(inst, curve, valuation)
            payload = {
                "isin": result.isin,
                "as_of": valuation.isoformat(),
                "clean_price": str(result.clean_price),
                "dirty_price": str(result.dirty_price),
                "accrued_interest": str(result.accrued_interest),
                "yield_to_maturity": _decimalize(result.yield_to_maturity),
                "currency": inst.currency,
            }
            await record_tool_allow(
                session,
                outcome=outcome,
                tool="price_bond",
                portfolio_id=portfolio_id,
                notional_usd=None,
                result=payload,
            )
            await session.commit()
            return payload

    @mcp.tool(name="calculate_risk", **tool_meta("calculate_risk"))
    async def calculate_risk(
        isin: str,
        as_of: str,
        portfolio_id: str,
        position_size: str = "1",
        include_key_rate_durations: bool = False,
        curve_id: int | None = None,
    ) -> dict[str, Any]:
        """DV01, modified duration, convexity, optional key-rate durations."""
        async with Session() as session:
            outcome = await enforce(
                session,
                tool="calculate_risk",
                config=config,
                portfolio_id=portfolio_id,
                request_payload={"isin": isin, "as_of": as_of},
            )
            inst = await InstrumentRepository(session).get_by_isin(
                isin, tenant_id=outcome.tenant_id
            )
            if inst is None:
                raise ValueError(f"instrument {isin!r} not found")
            curve = await _curve_for(session, inst.currency, curve_id)
            valuation = date.fromisoformat(as_of)
            measures = _risk_engine.calculate_risk_measures(
                inst,
                curve,
                valuation,
                Decimal(position_size),
                include_key_rate_durations=include_key_rate_durations,
            )
            payload = {
                "isin": isin,
                "as_of": valuation.isoformat(),
                "dv01": str(measures.dv01),
                "duration": str(measures.duration),
                "convexity": _decimalize(measures.convexity),
                "spread_dv01": _decimalize(measures.spread_dv01),
                "position_size": position_size,
                "key_rate_durations": (
                    [
                        {"tenor": str(k.tenor), "duration": str(k.duration), "dv01": str(k.dv01)}
                        for k in (measures.key_rate_durations or [])
                    ]
                    if measures.key_rate_durations
                    else None
                ),
            }
            await record_tool_allow(
                session,
                outcome=outcome,
                tool="calculate_risk",
                portfolio_id=portfolio_id,
                notional_usd=None,
                result=payload,
            )
            await session.commit()
            return payload

    @mcp.tool(name="run_scenario", **tool_meta("run_scenario"))
    async def run_scenario(
        isin: str,
        as_of: str,
        portfolio_id: str,
        shift_type: str = "parallel",
        magnitude_bp: int = 100,
        position_size: str = "1",
        curve_id: int | None = None,
    ) -> dict[str, Any]:
        """P&L impact of a yield-curve shock on a position."""
        async with Session() as session:
            outcome = await enforce(
                session,
                tool="run_scenario",
                config=config,
                portfolio_id=portfolio_id,
                request_payload={"isin": isin, "shift_type": shift_type, "bp": magnitude_bp},
            )
            inst = await InstrumentRepository(session).get_by_isin(
                isin, tenant_id=outcome.tenant_id
            )
            if inst is None:
                raise ValueError(f"instrument {isin!r} not found")
            curve = await _curve_for(session, inst.currency, curve_id)
            valuation = date.fromisoformat(as_of)
            shift = ScenarioShift(
                name=f"{shift_type} {magnitude_bp}bp",
                shift_type=shift_type,  # type: ignore[arg-type]
                magnitude=Decimal(magnitude_bp),
            )
            pnl = _risk_engine.run_scenario(inst, curve, shift, valuation, Decimal(position_size))
            payload = {
                "isin": isin,
                "as_of": valuation.isoformat(),
                "shift_type": shift_type,
                "magnitude_bp": magnitude_bp,
                "pnl": str(pnl),
            }
            await record_tool_allow(
                session,
                outcome=outcome,
                tool="run_scenario",
                portfolio_id=portfolio_id,
                notional_usd=None,
                result=payload,
            )
            await session.commit()
            return payload

    @mcp.tool(name="run_shift_ladder", **tool_meta("run_shift_ladder"))
    async def run_shift_ladder(
        isin: str,
        as_of: str,
        portfolio_id: str,
        shifts_bp: list[int] | None = None,
        position_size: str = "1",
        curve_id: int | None = None,
    ) -> dict[str, Any]:
        """P&L across a fan of parallel shifts (default ±100/50/25/10 bp)."""
        async with Session() as session:
            outcome = await enforce(
                session,
                tool="run_shift_ladder",
                config=config,
                portfolio_id=portfolio_id,
                request_payload={"isin": isin, "shifts_bp": shifts_bp},
            )
            inst = await InstrumentRepository(session).get_by_isin(
                isin, tenant_id=outcome.tenant_id
            )
            if inst is None:
                raise ValueError(f"instrument {isin!r} not found")
            curve = await _curve_for(session, inst.currency, curve_id)
            ladder = _risk_engine.run_parallel_shift_ladder(
                inst,
                curve,
                date.fromisoformat(as_of),
                shifts_bp=shifts_bp or [-100, -50, -25, -10, 10, 25, 50, 100],
                position_size=Decimal(position_size),
            )
            payload = {"isin": isin, "ladder": ladder}
            await record_tool_allow(
                session,
                outcome=outcome,
                tool="run_shift_ladder",
                portfolio_id=portfolio_id,
                notional_usd=None,
                result=None,
            )
            await session.commit()
            return payload

    @mcp.tool(name="batch_price", **tool_meta("batch_price"))
    async def batch_price(
        isins: list[str],
        as_of: str,
        portfolio_id: str,
        curve_id: int | None = None,
    ) -> dict[str, Any]:
        """Price many bonds with a single curve fetch."""
        async with Session() as session:
            outcome = await enforce(
                session,
                tool="batch_price",
                config=config,
                portfolio_id=portfolio_id,
                request_payload={"count": len(isins), "as_of": as_of},
            )
            instr_repo = InstrumentRepository(session)
            results: list[dict[str, Any]] = []
            errors: list[str] = []
            for isin in isins:
                inst = await instr_repo.get_by_isin(isin, tenant_id=outcome.tenant_id)
                if inst is None:
                    errors.append(f"{isin}: not found")
                    continue
                try:
                    curve = await _curve_for(session, inst.currency, curve_id)
                    result = _pricing_engine.price_bond(inst, curve, date.fromisoformat(as_of))
                    results.append(
                        {
                            "isin": isin,
                            "clean_price": str(result.clean_price),
                            "dirty_price": str(result.dirty_price),
                            "ytm": _decimalize(result.yield_to_maturity),
                        }
                    )
                except Exception as exc:
                    errors.append(f"{isin}: {exc}")
            payload = {
                "successful": len(results),
                "failed": len(errors),
                "results": results,
                "errors": errors,
            }
            await record_tool_allow(
                session,
                outcome=outcome,
                tool="batch_price",
                portfolio_id=portfolio_id,
                notional_usd=None,
                result={"summary": payload["successful"]},
            )
            await session.commit()
            return payload

    @mcp.tool(name="bootstrap_curve", **tool_meta("bootstrap_curve"))
    async def bootstrap_curve(
        par_curve: ParCurve,
        valuation_date: date,
        currency: str = "USD",
        source: str = "manual",
        portfolio_id: str | None = None,
    ) -> dict[str, Any]:
        """Bootstrap supplied par quotes without replacing the stored curve."""
        async with Session() as session:
            outcome = await enforce(
                session,
                tool="bootstrap_curve",
                config=config,
                portfolio_id=portfolio_id,
                request_payload={
                    "currency": currency,
                    "source": source,
                    "valuation_date": valuation_date.isoformat(),
                    "par_curve": par_curve.model_dump(mode="json"),
                },
            )
            if outcome.envelope is not None:
                return outcome.envelope
            async with ToolAuditScope(
                session,
                outcome=outcome,
                tool="bootstrap_curve",
                portfolio_id=portfolio_id,
                notional_usd=None,
            ) as scope:
                payload = analytics.bootstrap_curve(par_curve, valuation_date, currency, source)
                scope.set_result(payload)
            await session.commit()
            return payload

    @mcp.tool(name="interpolate_curve", **tool_meta("interpolate_curve"))
    async def interpolate_curve(
        currency: str, tenor: str, portfolio_id: str | None = None
    ) -> dict[str, Any]:
        """Interpolated zero rate for a tenor (e.g. ``2Y``, ``10Y``)."""
        async with Session() as session:
            outcome = await enforce(
                session,
                tool="interpolate_curve",
                config=config,
                portfolio_id=portfolio_id,
                request_payload={"ccy": currency, "tenor": tenor},
            )
            repo = CurveRepository(session)
            curve = await repo.get_latest_curve(currency)
            if curve is None:
                raise ValueError(f"no curve for {currency}")
            # Naive: pick the nearest term. Replace with engine's interpolator in v0.3.
            target = Decimal(tenor.rstrip("Y").rstrip("M") or "0")
            nearest = min(curve.points, key=lambda p: abs(p.term - target))
            payload = {"currency": currency, "tenor": tenor, "rate": str(nearest.rate)}
            await record_tool_allow(
                session,
                outcome=outcome,
                tool="interpolate_curve",
                portfolio_id=portfolio_id,
                notional_usd=None,
                result=payload,
            )
            await session.commit()
            return payload

    @mcp.tool(name="list_instruments", **tool_meta("list_instruments"))
    async def list_instruments(limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        async with Session() as session:
            outcome = await enforce(
                session,
                tool="list_instruments",
                config=config,
                request_payload={"limit": limit, "offset": offset},
            )
            rows = await InstrumentRepository(session).list_all(
                tenant_id=outcome.tenant_id, limit=limit, offset=offset
            )
            payload = [
                {
                    "isin": i.isin,
                    "issuer": i.issuer,
                    "currency": i.currency,
                    "coupon": str(i.coupon),
                    "maturity_date": i.maturity_date.isoformat(),
                }
                for i in rows
            ]
            await record_tool_allow(
                session,
                outcome=outcome,
                tool="list_instruments",
                portfolio_id=None,
                notional_usd=None,
                result={"count": len(payload)},
            )
            await session.commit()
            return payload

    @mcp.tool(name="get_instrument", **tool_meta("get_instrument"))
    async def get_instrument(isin: str) -> dict[str, Any] | None:
        async with Session() as session:
            outcome = await enforce(
                session,
                tool="get_instrument",
                config=config,
                request_payload={"isin": isin},
            )
            inst = await InstrumentRepository(session).get_by_isin(
                isin, tenant_id=outcome.tenant_id
            )
            if inst is None:
                return None
            payload = {
                "isin": inst.isin,
                "issuer": inst.issuer,
                "currency": inst.currency,
                "coupon": str(inst.coupon),
                "frequency": inst.frequency.value,
                "day_count": inst.day_count.value,
                "issue_date": inst.issue_date.isoformat(),
                "maturity_date": inst.maturity_date.isoformat(),
                "face_value": str(inst.face_value),
            }
            await record_tool_allow(
                session,
                outcome=outcome,
                tool="get_instrument",
                portfolio_id=None,
                notional_usd=None,
                result={"isin": isin},
            )
            await session.commit()
            return payload

    @mcp.tool(name="list_positions", **tool_meta("list_positions"))
    async def list_positions(portfolio_id: str, as_of: str | None = None) -> list[dict[str, Any]]:
        async with Session() as session:
            outcome = await enforce(
                session,
                tool="list_positions",
                config=config,
                portfolio_id=portfolio_id,
                request_payload={"portfolio_id": portfolio_id, "as_of": as_of},
            )
            stmt = select(Position).where(
                Position.tenant_id == outcome.tenant_id,
                Position.portfolio_id == portfolio_id,
            )
            if as_of:
                stmt = stmt.where(Position.as_of == date.fromisoformat(as_of))
            rows = (await session.execute(stmt)).scalars().all()
            payload = [
                {"isin": p.isin, "quantity": str(p.quantity), "as_of": p.as_of.isoformat()}
                for p in rows
            ]
            await record_tool_allow(
                session,
                outcome=outcome,
                tool="list_positions",
                portfolio_id=portfolio_id,
                notional_usd=None,
                result={"count": len(payload)},
            )
            await session.commit()
            return payload

    @mcp.tool(name="list_trades", **tool_meta("list_trades"))
    async def list_trades(
        portfolio_id: str, since: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        async with Session() as session:
            outcome = await enforce(
                session,
                tool="list_trades",
                config=config,
                portfolio_id=portfolio_id,
                request_payload={"portfolio_id": portfolio_id, "since": since, "limit": limit},
            )
            stmt = select(Trade).where(
                Trade.tenant_id == outcome.tenant_id,
                Trade.portfolio_id == portfolio_id,
            )
            if since:
                stmt = stmt.where(Trade.trade_date >= date.fromisoformat(since))
            stmt = stmt.order_by(Trade.trade_date.desc()).limit(limit)
            rows = (await session.execute(stmt)).scalars().all()
            payload = [
                {
                    "id": t.id,
                    "isin": t.isin,
                    "side": t.side.value,
                    "quantity": str(t.quantity),
                    "price": str(t.price),
                    "trade_date": t.trade_date.isoformat(),
                    "currency": t.currency,
                }
                for t in rows
            ]
            await record_tool_allow(
                session,
                outcome=outcome,
                tool="list_trades",
                portfolio_id=portfolio_id,
                notional_usd=None,
                result={"count": len(payload)},
            )
            await session.commit()
            return payload

    @mcp.tool(name="query_audit", **tool_meta("query_audit"))
    async def query_audit(
        since: str | None = None,
        actor_id: str | None = None,
        tool_name: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Tenant-scoped audit feed with optional filters."""
        async with Session() as session:
            outcome = await enforce(
                session,
                tool="query_audit",
                config=config,
                request_payload={
                    "since": since,
                    "actor_id": actor_id,
                    "tool": tool_name,
                    "limit": limit,
                },
            )
            stmt = select(AuditEvent).where(AuditEvent.tenant_id == outcome.tenant_id)
            if since:
                from datetime import datetime as _dt

                stmt = stmt.where(AuditEvent.ts >= _dt.fromisoformat(since).replace(tzinfo=UTC))
            if actor_id:
                stmt = stmt.where(AuditEvent.actor_id == actor_id)
            if tool_name:
                stmt = stmt.where(AuditEvent.tool == tool_name)
            stmt = stmt.order_by(AuditEvent.ts.desc()).limit(limit)
            rows = (await session.execute(stmt)).scalars().all()
            payload = [
                {
                    "id": r.id,
                    "ts": r.ts.isoformat(),
                    "actor_id": r.actor_id,
                    "tool": r.tool,
                    "tier": r.tier,
                    "event_type": r.event_type.value,
                    "portfolio_id": r.portfolio_id,
                    "rule_text": r.rule_text,
                    "rule_source": r.rule_source,
                }
                for r in rows
            ]
            return payload

    # ============================================================
    # T1 — reversible writes
    # ============================================================

    @mcp.tool(name="ingest_curve", **tool_meta("ingest_curve"))
    async def ingest_curve(
        currency: str,
        portfolio_id: str,
        source: str = "ecb",
        curve_date: str | None = None,
        force_update: bool = False,
    ) -> dict[str, Any]:
        """Enqueue a curve ingestion job. Returns the task id."""
        async with Session() as session:
            outcome = await enforce(
                session,
                tool="ingest_curve",
                config=config,
                portfolio_id=portfolio_id,
                request_payload={"currency": currency, "source": source, "force": force_update},
            )
            from bondfoundry.workers.client import get_client

            client = await get_client()
            task_id = await client.delay(
                "ingest_curve_task",
                currency=currency,
                curve_date=curve_date,
                source=source,
                force_update=force_update,
            )
            payload = {"task_id": task_id, "currency": currency, "status": "queued"}
            await record_tool_allow(
                session,
                outcome=outcome,
                tool="ingest_curve",
                portfolio_id=portfolio_id,
                notional_usd=None,
                result=payload,
            )
            await session.commit()
            return payload

    @mcp.tool(name="generate_eod_report", **tool_meta("generate_eod_report"))
    async def generate_eod_report(
        portfolio_id: str, as_of: str, force_recalculate: bool = False
    ) -> dict[str, Any]:
        """Enqueue an EOD valuation for the given portfolio + date."""
        async with Session() as session:
            outcome = await enforce(
                session,
                tool="generate_eod_report",
                config=config,
                portfolio_id=portfolio_id,
                request_payload={"portfolio_id": portfolio_id, "as_of": as_of},
            )
            from bondfoundry.workers.client import get_client

            client = await get_client()
            task_id = await client.delay(
                "run_eod_task",
                portfolio_id=portfolio_id,
                as_of_date=as_of,
                force_recalculate=force_recalculate,
            )
            payload = {
                "task_id": task_id,
                "portfolio_id": portfolio_id,
                "as_of": as_of,
                "status": "queued",
            }
            await record_tool_allow(
                session,
                outcome=outcome,
                tool="generate_eod_report",
                portfolio_id=portfolio_id,
                notional_usd=None,
                result=payload,
            )
            await session.commit()
            return payload

    # ============================================================
    # T2 — above-materiality writes (HITL routing handled by gate)
    # ============================================================

    @mcp.tool(name="create_instrument", **tool_meta("create_instrument"))
    async def create_instrument(
        isin: str,
        issuer: str,
        currency: str,
        coupon: str,
        frequency: str,
        day_count: str,
        issue_date: str,
        maturity_date: str,
        face_value: str = "100",
        rationale: str | None = None,
    ) -> dict[str, Any]:
        async with Session() as session:
            outcome = await enforce(
                session,
                tool="create_instrument",
                config=config,
                rationale=rationale,
                request_payload={"isin": isin, "issuer": issuer, "currency": currency},
            )
            if outcome.envelope is not None:
                return outcome.envelope
            from bondfoundry.models.instrument import CouponFrequency, DayCountConvention

            inst = Instrument(
                isin=isin,
                issuer=issuer,
                currency=currency,
                coupon=Decimal(coupon),
                frequency=CouponFrequency(frequency.lower()),
                day_count=DayCountConvention(day_count.upper()),
                issue_date=date.fromisoformat(issue_date),
                maturity_date=date.fromisoformat(maturity_date),
                face_value=Decimal(face_value),
            )
            session.add(inst)
            await session.flush()
            payload = {"isin": inst.isin, "id": inst.id, "currency": inst.currency}
            await record_tool_allow(
                session,
                outcome=outcome,
                tool="create_instrument",
                portfolio_id=None,
                notional_usd=None,
                result=payload,
            )
            await session.commit()
            return payload

    @mcp.tool(name="create_trade", **tool_meta("create_trade"))
    async def create_trade(
        portfolio_id: str,
        isin: str,
        side: str,
        quantity: str,
        price: str,
        trade_date: str,
        settle_date: str | None = None,
        currency: str = "USD",
        counterparty: str | None = None,
        rationale: str | None = None,
    ) -> dict[str, Any]:
        async with Session() as session:
            qty = _trade_amount(quantity, "quantity")
            px = _trade_amount(price, "price", allow_zero=True)
            notional = qty * px / Decimal("100")
            outcome = await enforce(
                session,
                tool="create_trade",
                config=config,
                portfolio_id=portfolio_id,
                notional_usd=notional,
                rationale=rationale,
                request_payload={"isin": isin, "side": side, "qty": quantity},
            )
            if outcome.envelope is not None:
                return outcome.envelope

            settle = (
                date.fromisoformat(settle_date)
                if settle_date
                else date.fromisoformat(trade_date) + timedelta(days=2)
            )
            trade = Trade(
                tenant_id=outcome.tenant_id,
                portfolio_id=portfolio_id,
                isin=isin,
                trade_date=date.fromisoformat(trade_date),
                settle_date=settle,
                side=TradeSide(side.upper()),
                quantity=qty,
                price=px,
                currency=currency,
                counterparty=counterparty,
            )
            session.add(trade)
            await session.flush()
            payload = {
                "id": trade.id,
                "isin": trade.isin,
                "portfolio_id": portfolio_id,
                "notional_usd": str(notional),
                "side": side,
            }
            await record_tool_allow(
                session,
                outcome=outcome,
                tool="create_trade",
                portfolio_id=portfolio_id,
                notional_usd=notional,
                result=payload,
            )
            await session.commit()
            return payload

    @mcp.tool(name="upload_trades_csv", **tool_meta("upload_trades_csv"))
    async def upload_trades_csv(
        portfolio_id: str, rows: list[dict[str, Any]], rationale: str | None = None
    ) -> dict[str, Any]:
        async with Session() as session:
            amounts = [
                (
                    _trade_amount(r.get("quantity"), f"rows[{i}].quantity"),
                    _trade_amount(r.get("price"), f"rows[{i}].price", allow_zero=True),
                )
                for i, r in enumerate(rows)
            ]
            notional: Decimal = sum(
                (qty * px / Decimal("100") for qty, px in amounts), Decimal("0")
            )
            outcome = await enforce(
                session,
                tool="upload_trades_csv",
                config=config,
                portfolio_id=portfolio_id,
                notional_usd=notional,
                rationale=rationale,
                request_payload={"row_count": len(rows)},
            )
            if outcome.envelope is not None:
                return outcome.envelope

            created: list[int] = []
            for r, (qty, px) in zip(rows, amounts, strict=True):
                trade = Trade(
                    tenant_id=outcome.tenant_id,
                    portfolio_id=portfolio_id,
                    isin=r["isin"],
                    trade_date=date.fromisoformat(r["trade_date"]),
                    settle_date=date.fromisoformat(r.get("settle_date") or r["trade_date"]),
                    side=TradeSide(r["side"].upper()),
                    quantity=qty,
                    price=px,
                    currency=r.get("currency", "USD"),
                    counterparty=r.get("counterparty"),
                )
                session.add(trade)
                await session.flush()
                created.append(trade.id)
            payload = {"created": len(created), "ids": created, "notional_usd": str(notional)}
            await record_tool_allow(
                session,
                outcome=outcome,
                tool="upload_trades_csv",
                portfolio_id=portfolio_id,
                notional_usd=notional,
                result={"count": len(created)},
            )
            await session.commit()
            return payload

    # ============================================================
    # T3 — destructive / irreversible (dual-HITL via gate)
    # ============================================================

    @mcp.tool(name="delete_instrument", **tool_meta("delete_instrument"))
    async def delete_instrument(isin: str, rationale: str) -> dict[str, Any]:
        async with Session() as session:
            outcome = await enforce(
                session,
                tool="delete_instrument",
                config=config,
                rationale=rationale,
                request_payload={"isin": isin},
            )
            if outcome.envelope is not None:
                return outcome.envelope
            # If we reach here, the gate returned Allow — but T3 always returns
            # RequireDualHumanApproval for humans, so this path is rare. It's
            # reached only after both approvals resolve via the agent service.
            inst = await InstrumentRepository(session).get_by_isin(
                isin, tenant_id=outcome.tenant_id
            )
            if inst is None:
                raise ValueError(f"instrument {isin!r} not found")
            await session.delete(inst)
            payload = {"deleted_isin": isin}
            await record_tool_allow(
                session,
                outcome=outcome,
                tool="delete_instrument",
                portfolio_id=None,
                notional_usd=None,
                result=payload,
            )
            await session.commit()
            return payload

    @mcp.tool(name="purge_trades", **tool_meta("purge_trades"))
    async def purge_trades(portfolio_id: str, before_date: str, rationale: str) -> dict[str, Any]:
        async with Session() as session:
            outcome = await enforce(
                session,
                tool="purge_trades",
                config=config,
                portfolio_id=portfolio_id,
                rationale=rationale,
                request_payload={"portfolio_id": portfolio_id, "before": before_date},
            )
            if outcome.envelope is not None:
                return outcome.envelope
            from sqlalchemy import delete as sqldelete

            stmt = sqldelete(Trade).where(
                Trade.tenant_id == outcome.tenant_id,
                Trade.portfolio_id == portfolio_id,
                Trade.trade_date < date.fromisoformat(before_date),
            )
            result = await session.execute(stmt)
            count = getattr(result, "rowcount", 0) or 0
            payload = {"deleted": count, "portfolio_id": portfolio_id}
            await record_tool_allow(
                session,
                outcome=outcome,
                tool="purge_trades",
                portfolio_id=portfolio_id,
                notional_usd=None,
                result=payload,
            )
            await session.commit()
            return payload

    @mcp.tool(name="update_portfolio_policy", **tool_meta("update_portfolio_policy"))
    async def update_portfolio_policy(
        portfolio_id: str,
        materiality_usd: str,
        require_rationale_usd: str,
        llm_blocked_tools: list[str] | None = None,
        rationale: str | None = None,
    ) -> dict[str, Any]:
        async with Session() as session:
            outcome = await enforce(
                session,
                tool="update_portfolio_policy",
                config=config,
                portfolio_id=portfolio_id,
                rationale=rationale,
                request_payload={"portfolio_id": portfolio_id, "materiality_usd": materiality_usd},
            )
            if outcome.envelope is not None:
                return outcome.envelope
            from ..models import PortfolioPolicy

            existing = (
                await session.execute(
                    select(PortfolioPolicy).where(PortfolioPolicy.portfolio_id == portfolio_id)
                )
            ).scalar_one_or_none()
            if existing is None:
                session.add(
                    PortfolioPolicy(
                        portfolio_id=portfolio_id,
                        materiality_usd=Decimal(materiality_usd),
                        require_rationale_usd=Decimal(require_rationale_usd),
                        llm_blocked_tools=list(llm_blocked_tools or []),
                        updated_by=outcome.actor.id,
                    )
                )
            else:
                existing.materiality_usd = Decimal(materiality_usd)
                existing.require_rationale_usd = Decimal(require_rationale_usd)
                existing.llm_blocked_tools = list(llm_blocked_tools or [])
                existing.updated_by = outcome.actor.id
            payload = {"portfolio_id": portfolio_id, "materiality_usd": materiality_usd}
            await record_tool_allow(
                session,
                outcome=outcome,
                tool="update_portfolio_policy",
                portfolio_id=portfolio_id,
                notional_usd=None,
                result=payload,
            )
            await session.commit()
            return payload

    # Schema validation + prompt firewall on every governed tool (AIR-PREV-19).
    # Raises if any governed tool is missing or has no schema.
    install_argument_guard(mcp, GOVERNED_TOOL_DOCS, Session)


__all__ = ["register_tools"]
