"""Router tests against the real governed MCP server and agent approval endpoints.

The engine side runs in-process (see ``conftest.governed_engine``): the
router speaks MCP streamable HTTP to the real ``/mcp`` endpoint and the
real ``create_trade`` handler + policy gate decide. The approval side
runs the real agent FastAPI app. Nothing mocks the HTTP layer.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from bondfoundry_fix.fields import ParsedNewOrder
from bondfoundry_fix.order_router import OrderRouter, _fix_date_to_iso, decision_from_tool_payload
from bondfoundry_fix.session_mapping import FixSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp import FastMCP

from mcp import ClientSession

REPO_ROOT = Path(__file__).resolve().parents[3]
ENGINE_BASE = "http://engine.test"
AGENT_BASE = "http://agent.test"


def _session(**overrides: Any) -> FixSession:
    fields: dict[str, Any] = {
        "sender_comp_id": "OMS01",
        "target_comp_id": "BONDFOUNDRY",
        "tenant_id": "demo",
        "portfolio_id": "demo:treasury",
        "fix_actor_id": "engine:fix:oms01",
    }
    fields.update(overrides)
    return FixSession(**fields)


def _order(qty: str = "1000", price: str | None = "99.5", cl_ord_id: str = "C-1") -> ParsedNewOrder:
    return ParsedNewOrder(
        cl_ord_id=cl_ord_id,
        isin="US912828N225",
        side="BUY",
        quantity=Decimal(qty),
        price=Decimal(price) if price is not None else None,
        ord_type="LIMIT",
        time_in_force=None,
        settl_date=None,
        account=None,
        transact_time="20260527-12:00:00",
    )


def _router(engine: Any, **kwargs: Any) -> OrderRouter:
    return OrderRouter(
        mcp_url=f"{ENGINE_BASE}/mcp",
        http_client_factory=engine.client_factory(),
        **kwargs,
    )


# ---------------------------------------------------------------------------
# create_trade over MCP against the governed server
# ---------------------------------------------------------------------------


async def test_router_books_trade_through_governed_server(governed_engine) -> None:
    decision = await _router(governed_engine).route_new_order(_order(), session=_session())

    assert decision.decision == "Allow"
    assert decision.accepted is True
    assert decision.pending is False
    assert decision.booked_trade_id is not None
    # The real handler booked one trade, under the FIX session's identity.
    (trade,) = governed_engine.rows
    assert str(trade.id) == decision.booked_trade_id
    assert trade.isin == "US912828N225"
    assert trade.portfolio_id == "demo:treasury"
    assert trade.tenant_id == "demo"
    assert str(trade.trade_date) == "2026-05-27"
    assert {e.actor_id for e in governed_engine.audit} == {"engine:fix:oms01"}


async def test_router_returns_pending_above_materiality(governed_engine) -> None:
    # 2,000,000 face at 99.5 is ~1.99m notional, over the 1m materiality bar.
    decision = await _router(governed_engine).route_new_order(
        _order(qty="2000000"), session=_session()
    )

    assert decision.decision == "RequireHumanApproval"
    assert decision.accepted is True
    assert decision.pending is True
    envelope = decision.approval_envelope
    assert envelope is not None
    assert envelope["requires_human_approval"] is True
    assert envelope["requires_two_approvers"] is False
    assert envelope["sig"].startswith("v1:")
    assert envelope["op"]["tool"] == "create_trade"
    assert envelope["policy_violation"]["reason"] == "MATERIALITY_OVER_THRESHOLD"
    assert governed_engine.rows == []  # nothing booked


async def test_router_rejects_policy_deny(governed_engine) -> None:
    governed_engine.roles.clear()  # FIX actor has no role on the portfolio

    decision = await _router(governed_engine).route_new_order(_order(), session=_session())

    assert decision.decision == "Deny"
    assert decision.accepted is False
    assert decision.pending is False
    assert "INSUFFICIENT_ROLE" in (decision.reject_reason or "")
    assert governed_engine.rows == []


async def test_router_rejects_unallowed_tool(governed_engine) -> None:
    decision = await _router(governed_engine).route_new_order(
        _order(), session=_session(allowed_tools=())
    )
    assert decision.accepted is False
    assert "not allowed" in (decision.reject_reason or "")
    assert governed_engine.audit == []  # never reached the server


async def test_router_rejects_market_order_without_price(governed_engine) -> None:
    decision = await _router(governed_engine).route_new_order(
        _order(price=None), session=_session()
    )
    assert decision.accepted is False
    assert "price" in (decision.reject_reason or "").lower()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("20250102", "2025-01-02"),
        ("20250102-10:00:00", "2025-01-02"),
        ("20250102-10:00:00.123", "2025-01-02"),
        ("20250102junk", None),
        ("2025010299", None),
        ("2025-01-02", None),
        ("20251301", None),
        ("", None),
    ],
)
def test_fix_date_to_iso_strict_format(raw: str, expected: str | None) -> None:
    assert _fix_date_to_iso(raw) == expected


async def test_router_rejects_invalid_settl_date(governed_engine) -> None:
    order = replace(_order(), settl_date="20251301")
    decision = await _router(governed_engine).route_new_order(order, session=_session())
    assert decision.accepted is False
    assert "SettlDate (64)" in (decision.reject_reason or "")
    assert governed_engine.rows == []
    assert governed_engine.audit == []


async def test_router_rejects_malformed_transact_time(governed_engine) -> None:
    order = replace(_order(), transact_time="20250102junk")
    decision = await _router(governed_engine).route_new_order(order, session=_session())
    assert decision.accepted is False
    assert "TransactTime (60)" in (decision.reject_reason or "")
    assert governed_engine.rows == []
    assert governed_engine.audit == []


MCP_TOKEN = "fix-router-mcp-token"


@pytest.fixture
def mcp_token(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("BONDFOUNDRY_MCP_AUTH_TOKEN", MCP_TOKEN)
    return MCP_TOKEN


async def test_router_sends_configured_token(mcp_token, governed_engine) -> None:
    """With the token set on both sides, the router authenticates and books."""
    decision = await _router(governed_engine).route_new_order(_order(), session=_session())
    assert decision.decision == "Allow"
    assert len(governed_engine.rows) == 1


@pytest.mark.parametrize("token", ["", "wrong-token"])
async def test_router_without_valid_token_is_refused(mcp_token, governed_engine, token) -> None:
    decision = await _router(governed_engine, mcp_auth_token=token).route_new_order(
        _order(), session=_session()
    )
    assert decision.accepted is False
    assert "401" in (decision.reject_reason or "")
    assert governed_engine.rows == []
    assert governed_engine.audit == []


async def test_router_rejects_unreachable_server() -> None:
    router = OrderRouter(mcp_url="http://127.0.0.1:1/mcp", timeout=10.0)
    decision = await router.route_new_order(_order(), session=_session())
    assert decision.accepted is False
    assert decision.pending is False
    assert decision.decision is None
    assert "transport" in (decision.reject_reason or "").lower()


async def test_router_rejects_wrong_endpoint(governed_engine) -> None:
    # The old router posted to /tools/call, which the server doesn't serve.
    router = OrderRouter(
        mcp_url=f"{ENGINE_BASE}/tools/call",
        http_client_factory=governed_engine.client_factory(),
    )
    decision = await router.route_new_order(_order(), session=_session())
    assert decision.accepted is False
    assert governed_engine.rows == []


async def test_router_rejects_unrecognised_result() -> None:
    """A 200 with a result of unknown shape is rejected, never treated as Allow."""
    # Same transport settings as the governed server's build_app.
    stand_in = FastMCP("not-governed", host="0.0.0.0", stateless_http=True, json_response=True)

    @stand_in.tool(name="create_trade")
    def create_trade(
        portfolio_id: str, isin: str, side: str, quantity: str, price: str, trade_date: str
    ) -> dict[str, Any]:
        return {"status": "ok"}

    app = stand_in.streamable_http_app()

    def factory(headers: dict[str, str]) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=ENGINE_BASE, headers=headers
        )

    async with stand_in.session_manager.run():
        router = OrderRouter(mcp_url=f"{ENGINE_BASE}/mcp", http_client_factory=factory)
        decision = await router.route_new_order(_order(), session=_session())
    assert decision.accepted is False
    assert "unrecognised" in (decision.reject_reason or "")


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (
            {"requires_human_approval": True, "requires_two_approvers": True, "sig": "v1:x"},
            "RequireDualHumanApproval",
        ),
        ({"requires_human_approval": True, "sig": "v1:x"}, "RequireHumanApproval"),
        ({"requires_human_approval": True}, None),  # unsigned envelope
        ({"id": 7, "isin": "US912828N225"}, "Allow"),
        ({}, None),
    ],
)
def test_decision_from_tool_payload(payload: dict[str, Any], expected: str | None) -> None:
    decision = decision_from_tool_payload(payload)
    assert decision.decision == expected
    assert decision.accepted is (expected is not None)


# ---------------------------------------------------------------------------
# Approval resolution against the real agent service
# ---------------------------------------------------------------------------


async def _call_governed(
    engine: Any, tool: str, args: dict[str, Any], actor_id: str, tenant_id: str
) -> dict[str, Any]:
    """What the agent's ``mcp_client.call_tool`` does, over the in-process engine."""
    headers = {"X-Actor-Id": actor_id, "X-Tenant-Id": tenant_id}
    async with (
        engine.client_factory()(headers) as http,
        streamable_http_client(f"{ENGINE_BASE}/mcp", http_client=http) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        result = await session.call_tool(tool, args)
    if isinstance(result.structuredContent, dict):
        return result.structuredContent
    return {"text": "\n".join(getattr(c, "text", "") for c in result.content)}


@dataclass
class AgentService:
    app: Any
    seed: Callable[[str, dict[str, Any], dict[str, Any]], None]


@pytest.fixture
async def agent(
    governed_engine: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AgentService]:
    pytest.importorskip("bondfoundry_agent.main")
    from bondfoundry_agent import mcp_client
    from bondfoundry_agent.config import AgentSettings
    from bondfoundry_agent.main import create_app
    from bondfoundry_agent.store import db as agent_db
    from bondfoundry_agent.store.repos import PendingApprovalRepo, SessionRepo

    async def call_tool(
        url: str, tool_name: str, args: dict[str, Any], actor_id: str, tenant_id: str
    ) -> dict[str, Any]:
        return await _call_governed(governed_engine, tool_name, args, actor_id, tenant_id)

    monkeypatch.setattr(mcp_client, "call_tool", call_tool)
    monkeypatch.delenv("BONDFOUNDRY_AUTH_BACKEND", raising=False)
    settings = AgentSettings(
        _env_file=None,
        db_path=tmp_path / "agent.db",
        policy_file=REPO_ROOT / "config" / "policy.yaml",
        environment="dev",
    )
    app = create_app(settings)

    def seed(approval_id: str, envelope: dict[str, Any], tool_args: dict[str, Any]) -> None:
        cx = agent_db.connect(settings.db_path)
        try:
            with agent_db.tx(cx):
                if SessionRepo.get(cx, "sess-fix") is None:
                    SessionRepo.create(
                        cx,
                        "sess-fix",
                        "human:alice",
                        "llm:sess-fix",
                        "demo",
                        ["demo:treasury"],
                        "test",
                    )
                PendingApprovalRepo.create(
                    cx,
                    approval_id=approval_id,
                    session_id="sess-fix",
                    tool="create_trade",
                    portfolio_id="demo:treasury",
                    reason=envelope["policy_violation"]["reason"],
                    envelope=envelope,
                    tool_args=tool_args,
                    requires_two_approvers=bool(envelope.get("requires_two_approvers")),
                )
        finally:
            cx.close()

    yield AgentService(app=app, seed=seed)


def _approval_router(engine: Any, agent_app: Any) -> OrderRouter:
    """Router whose HTTP clients reach the engine and agent apps by host."""

    def factory(headers: dict[str, str]) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            mounts={
                ENGINE_BASE: httpx.ASGITransport(app=engine.app),
                AGENT_BASE: httpx.ASGITransport(app=agent_app),
            },
            headers=headers,
        )

    return OrderRouter(
        mcp_url=f"{ENGINE_BASE}/mcp",
        approvals_url=AGENT_BASE,
        http_client_factory=factory,
    )


_BIG_ORDER_ARGS = {
    "portfolio_id": "demo:treasury",
    "isin": "US912828N225",
    "side": "BUY",
    "quantity": "2000000",
    "price": "99.5",
    "trade_date": "2026-05-27",
    "rationale": "FIX order C-9 from OMS01",
}


async def test_approval_resolution_books_trade(governed_engine, agent) -> None:
    governed_engine.roles[("human:alice", "demo:treasury")] = "trader"
    router = _approval_router(governed_engine, agent.app)

    pending = await router.route_new_order(
        _order(qty="2000000", cl_ord_id="C-9"), session=_session()
    )
    assert pending.pending is True and pending.approval_envelope is not None
    agent.seed("apr-1", pending.approval_envelope, _BIG_ORDER_ARGS)

    resolved = await router.resolve_approval(
        approval_id="apr-1", approver_actor_id="human:alice", tenant_id="demo"
    )

    assert resolved.decision == "Allow"
    assert resolved.accepted is True
    assert resolved.pending is False
    (trade,) = governed_engine.rows
    assert resolved.booked_trade_id == str(trade.id)
    assert trade.quantity == Decimal("2000000")


async def test_approval_rejection_rejects_order(governed_engine, agent) -> None:
    router = _approval_router(governed_engine, agent.app)
    pending = await router.route_new_order(_order(qty="2000000"), session=_session())
    assert pending.approval_envelope is not None
    agent.seed("apr-2", pending.approval_envelope, _BIG_ORDER_ARGS)

    resolved = await router.resolve_approval(
        approval_id="apr-2", approver_actor_id="human:alice", tenant_id="demo", decision="reject"
    )

    assert resolved.accepted is False
    assert resolved.reject_reason == "approval rejected"
    assert governed_engine.rows == []


async def test_dual_approval_waits_for_second_approver(governed_engine, agent) -> None:
    governed_engine.roles[("human:bob", "demo:treasury")] = "trader"
    router = _approval_router(governed_engine, agent.app)
    pending = await router.route_new_order(_order(qty="2000000"), session=_session())
    assert pending.approval_envelope is not None
    agent.seed(
        "apr-3", {**pending.approval_envelope, "requires_two_approvers": True}, _BIG_ORDER_ARGS
    )

    first = await router.resolve_approval(
        approval_id="apr-3", approver_actor_id="human:alice", tenant_id="demo"
    )
    assert first.pending is True and first.accepted is True
    assert governed_engine.rows == []

    second = await router.resolve_approval(
        approval_id="apr-3", approver_actor_id="human:bob", tenant_id="demo"
    )
    assert second.accepted is True and second.pending is False
    assert second.booked_trade_id is not None


async def test_unknown_approval_is_rejected(governed_engine, agent) -> None:
    router = _approval_router(governed_engine, agent.app)
    resolved = await router.resolve_approval(
        approval_id="does-not-exist", approver_actor_id="human:alice", tenant_id="demo"
    )
    assert resolved.accepted is False
    assert "404" in (resolved.reject_reason or "")


async def test_unreachable_approval_service_is_rejected() -> None:
    router = OrderRouter(approvals_url="http://127.0.0.1:1", timeout=10.0)
    resolved = await router.resolve_approval(
        approval_id="apr-1", approver_actor_id="human:alice", tenant_id="demo"
    )
    assert resolved.accepted is False
    assert "approval resolution failed" in (resolved.reject_reason or "")
