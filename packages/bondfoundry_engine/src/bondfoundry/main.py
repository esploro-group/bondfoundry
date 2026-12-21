"""FastAPI application entry point for the BondFoundry engine REST API.

Two ASGI apps live in this package:

- :data:`app` — REST API on port ``BONDFOUNDRY_ENGINE_REST_PORT`` (8000)
- ``bondfoundry.mcp_server.main:app`` — MCP server on
  ``BONDFOUNDRY_ENGINE_MCP_PORT`` (8001)

Both share the same Postgres database and use the same auth library.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from bondfoundry_authlib import install_auth_middleware, install_auth_routes
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .api.routers import curves, instruments, positions, pricing, reports, trades
from .config import get_settings
from .logging import get_logger, setup_logging
from .metrics import setup_metrics
from .middleware import setup_observability_middleware
from .schemas.common import HealthResponse

logger = get_logger(__name__)

TAGS_METADATA = [
    {"name": "instruments", "description": "Bond reference data."},
    {"name": "trades", "description": "Trade ingestion + history (tenant + portfolio scoped)."},
    {"name": "positions", "description": "Portfolio position queries."},
    {"name": "curves", "description": "Yield curve ingestion + lookups."},
    {"name": "pricing", "description": "Clean/dirty price, YTM, DV01, duration, scenarios."},
    {"name": "reports", "description": "EOD valuations and scenario reports."},
    {"name": "auth", "description": "OIDC + session management."},
]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    settings = get_settings()
    setup_logging(
        level=settings.log_level,
        json_format=settings.log_json,
        service_name="bondfoundry-engine",
    )
    logger.info(
        "Starting BondFoundry engine REST API",
        extra={"environment": settings.environment, "version": app.version},
    )
    # Pick the policy ledger store now so its choice (and any warning) is logged at start.
    from .policy_ledger import default_ledger

    default_ledger()
    yield
    logger.info("Shutting down BondFoundry engine REST API")


def create_app() -> FastAPI:
    settings = get_settings()

    from bondfoundry.observability import init_tracing
    from bondfoundry.observability.instrumentation import (
        instrument_fastapi,
        instrument_httpx,
    )

    init_tracing("bondfoundry-engine-rest")
    instrument_httpx()

    docs_url = None if (settings.is_production and settings.disable_docs_in_production) else "/docs"
    redoc_url = (
        None if (settings.is_production and settings.disable_docs_in_production) else "/redoc"
    )

    app = FastAPI(
        title="BondFoundry Engine API",
        description=(
            "Fixed-income post-trade and risk engine for BondFoundry. "
            "Tenant + portfolio scoped, authenticated via OIDC or header-trust."
        ),
        version=__version__,
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_tags=TAGS_METADATA,
        contact={"name": "BondFoundry", "url": "https://github.com/esploro-group/bondfoundry"},
        license_info={"name": "MIT", "url": "https://opensource.org/licenses/MIT"},
        lifespan=lifespan,
    )

    allow_credentials = settings.cors_origins != "*"
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=allow_credentials,
        allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Correlation-ID", "X-Tenant-Id"],
    )

    install_auth_middleware(app, env=settings.environment)
    install_auth_routes(app, env=settings.environment)
    setup_observability_middleware(
        app,
        enable_rate_limit=settings.rate_limit_enabled,
        rate_limit_rpm=settings.rate_limit_rpm,
    )
    if settings.metrics_enabled:
        setup_metrics(app)

    app.include_router(instruments.router, prefix="/api/v1")
    app.include_router(trades.router, prefix="/api/v1")
    app.include_router(positions.router, prefix="/api/v1")
    app.include_router(curves.router, prefix="/api/v1")
    app.include_router(pricing.router, prefix="/api/v1")
    app.include_router(reports.router, prefix="/api/v1")

    @app.get("/healthz", response_model=HealthResponse, tags=["health"])
    async def healthz() -> HealthResponse:
        checks: dict[str, str] = {}
        try:
            from sqlalchemy import text

            from .database import database

            async with database.get_engine().connect() as conn:
                await conn.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception as e:
            logger.error(f"Database health check failed: {e}")
            checks["database"] = "error" if settings.is_production else f"error: {str(e)[:80]}"
        all_ok = all(v == "ok" for v in checks.values())
        return HealthResponse(
            status="healthy" if all_ok else "degraded",
            service="bondfoundry-engine",
            version=app.version,
            timestamp=datetime.now(UTC).isoformat(),
            checks=checks,
        )

    @app.get("/", tags=["health"])
    async def root() -> dict[str, Any]:
        return {
            "message": "BondFoundry engine",
            "version": app.version,
            "environment": settings.environment,
            "docs": "/docs",
            "health": "/healthz",
            "metrics": "/metrics" if settings.metrics_enabled else None,
        }

    instrument_fastapi(app)
    return app


app = create_app()


def run() -> None:
    """Console-script entry point for ``bondfoundry-engine``."""
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "bondfoundry.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=not settings.is_production,
        log_level=settings.log_level.lower(),
    )
