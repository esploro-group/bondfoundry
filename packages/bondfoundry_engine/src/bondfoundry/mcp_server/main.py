"""Console-script entry point for ``bondfoundry-mcp``.

Examples::

    # Zero-setup analytics + governance tools for Claude / Cursor / VS Code (stdio)
    bondfoundry-mcp --mode desk

    # Same server over streamable HTTP at http://127.0.0.1:8765/mcp
    bondfoundry-mcp --mode desk --transport streamable-http --port 8765

    # The governed, Postgres-backed engine boundary (what docker compose runs)
    bondfoundry-mcp                       # == --mode governed --transport streamable-http

    # Governed server over stdio; identity comes from the environment
    BONDFOUNDRY_ACTOR_ID=human:alice BONDFOUNDRY_TENANT_ID=demo \\
        bondfoundry-mcp --mode governed --transport stdio
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections.abc import Sequence

from .. import __version__ as _engine_version

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _check_http_bind(host: str, environment: str, token: str | None) -> None:
    """Refuse an unauthenticated governed HTTP listener on a non-loopback host.

    Without ``BONDFOUNDRY_MCP_AUTH_TOKEN`` the transport trusts the
    ``X-Actor-Id`` / ``X-Tenant-Id`` headers from anyone who can reach it.
    That is only acceptable on loopback, or in local development.
    """
    if token or host in _LOOPBACK_HOSTS:
        return
    if environment == "dev":
        logging.getLogger(__name__).warning(
            "Governed MCP HTTP is listening on %s without BONDFOUNDRY_MCP_AUTH_TOKEN; "
            "any client that can reach it can assert any actor. Development only.",
            host,
        )
        return
    sys.exit(
        f"bondfoundry-mcp: refusing to serve the governed MCP server on {host} without "
        f"authentication (BONDFOUNDRY_ENV={environment}). Set BONDFOUNDRY_MCP_AUTH_TOKEN "
        "to a shared secret (callers send it as 'Authorization: Bearer <token>'), "
        "or bind to 127.0.0.1."
    )


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="bondfoundry-mcp",
        description="BondFoundry MCP server (desk analytics or the governed engine boundary).",
    )
    p.add_argument(
        "--mode",
        choices=["governed", "desk"],
        default=os.environ.get("BONDFOUNDRY_MCP_MODE", "governed"),
        help="desk: stateless analytics + governance tools, no database. "
        "governed: policy-gated, Postgres-backed engine tools (default).",
    )
    p.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default=os.environ.get("BONDFOUNDRY_MCP_TRANSPORT"),
        help="Default: stdio for --mode desk, streamable-http for --mode governed.",
    )
    p.add_argument("--host", default=None, help="HTTP bind host.")
    p.add_argument("--port", type=int, default=None, help="HTTP port.")
    p.add_argument("--version", action="version", version=f"%(prog)s {_engine_version}")
    return p


def _serve_http(app: object, host: str, port: int) -> None:
    import uvicorn

    uvicorn.run(app, host=host, port=port, log_level="info")  # type: ignore[arg-type]


def _run_desk(transport: str, host: str | None, port: int | None) -> None:
    from .desk_server import build_desk_app

    mcp = build_desk_app(host=host or "127.0.0.1", port=port or 8765)
    if transport == "stdio":
        mcp.run(transport="stdio")
        return
    from starlette.requests import Request
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    async def healthz(_request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "server": "bondfoundry-desk"})

    app = mcp.streamable_http_app()
    app.router.routes.append(Route("/healthz", healthz, methods=["GET"]))
    _serve_http(app, mcp.settings.host, mcp.settings.port)


def _run_governed(transport: str, host: str | None, port: int | None) -> None:
    from bondfoundry.observability import init_tracing
    from bondfoundry.observability.instrumentation import instrument_httpx

    from ..config import get_settings
    from .auth import (
        actor_id_var,
        configured_auth_token,
        identity_authenticated_var,
        tenant_id_var,
    )
    from .server import build_app, build_http_app

    if transport != "stdio":
        # Fail before any setup work: no unauthenticated non-loopback listener.
        _check_http_bind(
            host or get_settings().api_host, get_settings().environment, configured_auth_token()
        )

    init_tracing("bondfoundry-engine-mcp")
    instrument_httpx()
    mcp = build_app()
    # Pick the policy ledger store now so its choice (and any warning) is logged at start.
    from ..policy_ledger import default_ledger

    default_ledger()

    if transport == "stdio":
        env = get_settings().environment
        actor = os.environ.get("BONDFOUNDRY_ACTOR_ID")
        tenant = os.environ.get("BONDFOUNDRY_TENANT_ID")
        if not actor and env == "dev":
            logging.getLogger(__name__).warning(
                "Demo actor fallback enabled (environment=%s, backend=stdio)", env
            )
            actor = os.environ.get("BONDFOUNDRY_DEMO_HUMAN_ACTOR", "human:demo-user")
            tenant = tenant or os.environ.get("BONDFOUNDRY_DEMO_TENANT", "demo")
        if not actor or not tenant:
            sys.exit(
                "bondfoundry-mcp: governed stdio needs BONDFOUNDRY_ACTOR_ID and "
                "BONDFOUNDRY_TENANT_ID (identity is bound to the transport, never the payload)."
            )
        # Context set before anyio.run() is inherited by every request task.
        actor_id_var.set(actor)
        tenant_id_var.set(tenant)
        # stdio identity comes from the operator's own environment.
        identity_authenticated_var.set(True)
        mcp.run(transport="stdio")
        return

    _serve_http(build_http_app(mcp), host or mcp.settings.host, port or mcp.settings.port)


def run(argv: Sequence[str] | None = None) -> None:
    """Run the selected BondFoundry MCP server."""
    args = _parser().parse_args(argv)
    transport = args.transport or ("stdio" if args.mode == "desk" else "streamable-http")
    if args.mode == "desk":
        _run_desk(transport, args.host, args.port)
    else:
        _run_governed(transport, args.host, args.port)


if __name__ == "__main__":
    run()
