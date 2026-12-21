"""Query parameter regression tests for the trades list."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from bondfoundry.api.dependencies import (
    get_instrument_repository,
    get_position_repository,
    get_trade_repository,
)
from bondfoundry.api.routers.trades import router
from bondfoundry.auth.deps import get_actor
from bondfoundry.models.trade import TradeSide
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient


def _scalar_result(value: object) -> MagicMock:
    result = MagicMock()
    result.scalar_one_or_none.return_value = value
    return result


class _NoAuditScope:
    """Stand-in for ToolAuditScope when the session is a mock."""

    def __init__(self, *_args: object, **_kwargs: object) -> None:
        pass

    async def __aenter__(self) -> "_NoAuditScope":
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    def set_result(self, _result: object) -> None:
        pass


@pytest.mark.no_db
async def test_create_trade_uses_portfolio_owner_tenant_and_rejects_cross_tenant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bondfoundry.api.routers import trades as trades_router
    from bondfoundry_policy import Allow, PolicyConfig

    gate = AsyncMock(return_value=SimpleNamespace(envelope=None, decision=Allow()))
    monkeypatch.setattr(trades_router, "gate_trade", gate)
    monkeypatch.setattr(trades_router, "ToolAuditScope", _NoAuditScope)

    app = FastAPI()
    app.dependency_overrides[trades_router.get_policy_config] = lambda: PolicyConfig(
        materiality_usd=Decimal("1000000"),
        require_rationale_above_usd=Decimal("250000"),
        llm_blocked_tools=frozenset(),
    )
    app.include_router(router, prefix="/api/v1")

    instrument_repo = AsyncMock()
    instrument_repo.get_by_isin.return_value = SimpleNamespace(isin="US912828XG55")

    trade_repo = AsyncMock()
    trade_repo.session = AsyncMock()
    trade_repo.create.return_value = SimpleNamespace(
        id=1,
        portfolio_id="desk-a",
        isin="US912828XG55",
        trade_date=date(2026, 1, 15),
        settle_date=date(2026, 1, 17),
        side=TradeSide.BUY,
        quantity=Decimal("100"),
        price=Decimal("99.50"),
        currency="USD",
        counterparty=None,
        source="api",
        created_at="2026-01-15T10:00:00",
        signed_quantity=Decimal("100"),
    )
    trade_repo.get_for_position_calculation.return_value = [trade_repo.create.return_value]
    position_repo = AsyncMock()

    app.dependency_overrides[get_instrument_repository] = lambda: instrument_repo
    app.dependency_overrides[get_trade_repository] = lambda: trade_repo
    app.dependency_overrides[get_position_repository] = lambda: position_repo
    app.dependency_overrides[get_actor] = lambda: SimpleNamespace(tenant_id="tenant-a")

    payload = {
        "portfolio_id": "desk-a",
        "isin": "US912828XG55",
        "trade_date": "2026-01-15",
        "settle_date": "2026-01-17",
        "side": "BUY",
        "quantity": "100",
        "price": "99.50",
        "currency": "USD",
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        trade_repo.session.execute.return_value = _scalar_result("tenant-a")
        ok = await client.post("/api/v1/trades/", json=payload)
        assert ok.status_code == 201, ok.text
        gate.assert_awaited_once()
        assert gate.await_args.kwargs["tool"] == "create_trade"
        position_repo.upsert_position.assert_awaited_once_with(
            portfolio_id="desk-a",
            isin="US912828XG55",
            as_of=date(2026, 1, 15),
            tenant_id="tenant-a",
            quantity=Decimal("100"),
            cost_basis=Decimal("99.50"),
        )
        trade_repo.get_for_position_calculation.assert_awaited_once_with(
            "desk-a", "US912828XG55", date(2026, 1, 15), tenant_id="tenant-a"
        )

        # Cross-tenant or nonexistent portfolio must be rejected before writing
        trade_repo.session.execute.return_value = _scalar_result(None)
        denied = await client.post(
            "/api/v1/trades/", json={**payload, "portfolio_id": "other-tenant-desk"}
        )
        assert denied.status_code == 404
        assert position_repo.upsert_position.await_count == 1
        # The portfolio check runs before the gate, so nothing was gated.
        assert gate.await_count == 1


@pytest.mark.no_db
async def test_list_trades() -> None:
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    repository = AsyncMock()
    repository.list_for_tenant.return_value = []
    repository.get_by_isin.return_value = []
    repository.get_by_portfolio.return_value = []
    repository.get_by_date_range.return_value = []
    app.dependency_overrides[get_trade_repository] = lambda: repository
    app.dependency_overrides[get_actor] = lambda: SimpleNamespace(tenant_id="test")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/trades/")
        assert response.status_code == 200, response.text
        assert response.json() == {"items": [], "total": 0, "limit": 100, "offset": 0}
        repository.list_for_tenant.assert_awaited_once_with(tenant_id="test", limit=100, offset=0)

        response = await client.get("/api/v1/trades/?isin=US912828XG55&limit=5&offset=10")
        assert response.status_code == 200, response.text
        repository.get_by_isin.assert_awaited_once_with(
            "US912828XG55", tenant_id="test", limit=5, offset=10
        )

        response = await client.get("/api/v1/trades/?portfolio_id=desk&limit=5&offset=10")
        assert response.status_code == 200, response.text
        repository.get_by_portfolio.assert_awaited_once_with(
            "desk", tenant_id="test", limit=5, offset=10
        )

        response = await client.get(
            "/api/v1/trades/?trade_date_from=2026-01-01&trade_date_to=2026-01-31"
        )
        assert response.status_code == 200, response.text
        repository.get_by_date_range.assert_awaited_once_with(
            date(2026, 1, 1), date(2026, 1, 31), portfolio_id=None, tenant_id="test", limit=100
        )
