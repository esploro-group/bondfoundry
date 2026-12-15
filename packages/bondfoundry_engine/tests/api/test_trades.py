"""Query parameter regression tests for the trades list."""

from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from bondfoundry.api.dependencies import get_trade_repository
from bondfoundry.api.routers.trades import router
from bondfoundry.auth.deps import get_actor
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient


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
