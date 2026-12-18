"""Regression cases for governed risk versus the desk (#43)."""

from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from bondfoundry.desk import analytics
from bondfoundry.domain.entities import ScenarioShift
from bondfoundry.engines import BondRiskEngine
from bondfoundry.mcp_server import tools
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session

AS_OF = date(2024, 12, 17)  # USD settles T+1: Wednesday 18 December
MARKET = analytics.MarketInput(flat_yield_pct=Decimal("4.5"))
SIZE = Decimal("10000")  # 1 million on face 100


@pytest.fixture(
    params=[
        ("2025-06-30", "50.73", "0.4991", "0.73"),
        ("2029-12-31", "431.80", "4.3246", "24.28"),
        ("2054-05-15", "1512.30", "16.2576", "381.97"),
    ]
)
def bond(request):
    maturity, dv01, duration, convexity = request.param
    terms = analytics.BondTerms(coupon_pct=Decimal("4"), maturity_date=date.fromisoformat(maturity))
    desk = analytics.risk(terms, MARKET, AS_OF)
    assert (desk["dv01"], desk["modified_duration"], desk["convexity"]) == (
        dv01,
        duration,
        convexity,
    )
    return analytics.build_instrument(terms, AS_OF), analytics.build_curve(MARKET, AS_OF), desk


def check_risk(desk, dv01, duration, convexity):
    assert abs(Decimal(dv01) - Decimal(desk["dv01"])) <= Decimal("0.01")
    assert Decimal(duration) == Decimal(desk["modified_duration"])
    assert Decimal(convexity) == Decimal(desk["convexity"])


def test_risk_measures_match_desk(bond):
    inst, curve, desk = bond
    engine = BondRiskEngine()
    risk = engine.calculate_risk_measures(inst, curve, AS_OF, SIZE)
    check_risk(desk, risk.dv01, risk.duration, risk.convexity)
    assert risk.dv01 == engine.calculate_dv01(inst, curve, AS_OF, SIZE)
    assert risk.duration == engine.calculate_duration(inst, curve, AS_OF)
    assert risk.convexity == engine.calculate_convexity(inst, curve, AS_OF)
    assert risk.spread_dv01 == engine.calculate_spread_dv01(inst, curve, AS_OF, SIZE) == risk.dv01
    # The single node of a flat curve carries the entire parallel risk.
    (node,) = engine.calculate_key_rate_durations(inst, curve, AS_OF, SIZE, [Decimal(1)])
    assert (node.dv01, node.duration) == (risk.dv01, risk.duration)


async def test_governed_calculate_risk_matches_desk(bond, monkeypatch):
    inst, curve, desk = bond
    monkeypatch.setattr(tools, "_session_factory", MagicMock())
    monkeypatch.setattr(tools, "enforce", AsyncMock())
    monkeypatch.setattr(tools.InstrumentRepository, "get_by_isin", AsyncMock(return_value=inst))
    monkeypatch.setattr(tools, "_curve_for", AsyncMock(return_value=curve))
    audit = AsyncMock()
    monkeypatch.setattr(tools, "record_tool_allow", audit)
    app = FastMCP("risk-test")
    tools.register_tools(app, MagicMock())
    async with create_connected_server_and_client_session(app._mcp_server) as client:
        result = await client.call_tool(
            "calculate_risk",
            {
                "isin": inst.isin,
                "portfolio_id": "test",
                "as_of": AS_OF.isoformat(),
                "position_size": str(SIZE),
            },
        )
    assert not result.isError, result.content
    payload = result.structuredContent
    assert payload == audit.await_args.kwargs["result"]
    check_risk(desk, payload["dv01"], payload["duration"], payload["convexity"])


def test_ladder_reprices_actual_shocks_on_nonstandard_face():
    terms = analytics.BondTerms(
        coupon_pct=Decimal("4.123456"),
        maturity_date=date(2054, 5, 15),
        face_value=Decimal("1000"),
        frequency="monthly",
    )
    inst = analytics.build_instrument(terms, AS_OF)
    curve = analytics.build_curve(MARKET, AS_OF)
    shifts = [-25, -1, 0, 1, 25]
    desk = analytics.shift_ladder(terms, MARKET, AS_OF, shifts)
    ladder = BondRiskEngine().run_parallel_shift_ladder(inst, curve, AS_OF, shifts, Decimal("1000"))
    assert ladder == {row["shift_bp"]: Decimal(row["pnl"]) for row in desk["ladder"]}
    # Pin the existing desk result as well as comparing two callers of the shared valuer.
    assert ladder[1] == Decimal("-1526.78")
    shift = ScenarioShift(name="+25bp", shift_type="parallel", magnitude=Decimal(25))
    assert BondRiskEngine().run_scenario(inst, curve, shift, AS_OF, Decimal("1000")) == ladder[25]
    assert inst.face_value == Decimal("1000")


def test_no_cashflows_at_settlement():
    terms = analytics.BondTerms(coupon_pct=Decimal("4"), maturity_date=date(2024, 12, 18))
    inst = analytics.build_instrument(terms, AS_OF)
    curve = analytics.build_curve(MARKET, AS_OF)
    risk = BondRiskEngine().calculate_risk_measures(
        inst, curve, AS_OF, SIZE, include_key_rate_durations=True
    )
    assert risk.dv01 == risk.spread_dv01 == risk.duration == risk.convexity == 0
    assert risk.key_rate_durations == []
