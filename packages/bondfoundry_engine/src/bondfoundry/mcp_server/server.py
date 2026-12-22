"""FastMCP factory for the *governed* BondFoundry engine MCP server.

Exposes the policy-gated tool surface (see ``tool_docs.py``) and the
``bondfoundry://`` resources over streamable HTTP at ``/mcp`` (or stdio). The agent service calls this server with two transport-
bound headers: ``X-Actor-Id`` and ``X-Tenant-Id``. Identity cannot
travel in the payload — the LLM cannot impersonate. When
``BONDFOUNDRY_MCP_AUTH_TOKEN`` is set, callers must also present
``Authorization: Bearer <token>`` before those headers are read.
"""

from __future__ import annotations

import logging

from bondfoundry_policy import PolicyConfig, load_policy_config
from mcp.server.fastmcp import FastMCP
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from .. import __version__
from ..config import get_settings
from .auth import install_actor_middleware
from .resources import register_resources
from .tools import register_tools

logger = logging.getLogger("bondfoundry.mcp_server.server")

SERVER_NAME = "bondfoundry-engine"
SERVER_INSTRUCTIONS = (
    "BondFoundry engine MCP. Use the bondfoundry:// resources for read-only "
    "context (KPIs, policy, instruments, portfolios, positions, trades, "
    "audit, reports). Use the registered tools to price, calculate risk, "
    "ingest curves, book trades, and generate EOD reports. Every state-"
    "changing tool routes through the policy gate — above-materiality "
    "actions return an approval envelope rather than executing; quote the "
    "verbatim rule_text + rule_source on every refusal."
)


def build_app(config: PolicyConfig | None = None) -> FastMCP:
    """Construct and configure the FastMCP app."""
    settings = get_settings()
    cfg = config or load_policy_config(settings.policy_file)

    mcp = FastMCP(
        name=SERVER_NAME,
        instructions=SERVER_INSTRUCTIONS,
        host=settings.api_host,
        port=settings.mcp_port,
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
    )
    # Report the BondFoundry version in serverInfo (FastMCP defaults to the SDK's).
    mcp._mcp_server.version = __version__
    register_tools(mcp, cfg)
    register_resources(mcp, cfg)

    logger.info(
        "FastMCP app constructed",
        extra={
            "server_name": SERVER_NAME,
            "tools_registered": len(mcp._tool_manager.list_tools()),
        },
    )
    return mcp


async def _healthz(_request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok", "server": SERVER_NAME})


def build_http_app(mcp: FastMCP) -> Starlette:
    """Streamable-HTTP ASGI app with auth + identity middleware and ``/healthz``.

    ``/healthz`` is always public. Every other path needs the bearer token
    when ``BONDFOUNDRY_MCP_AUTH_TOKEN`` is set (see :mod:`.auth`).

    ``FastMCP.run("streamable-http")`` builds a fresh Starlette app on every
    call, so middleware must be installed on the app we actually serve.
    """
    app = mcp.streamable_http_app()
    app.router.routes.append(Route("/healthz", _healthz, methods=["GET"]))
    install_actor_middleware(app)
    return app
