"""Actor + tenant identity for MCP requests.

Identity is bound by the transport, not by tool payload — tools never
accept an ``actor_id`` field. Sources, in order:

  HTTP (streamable-http transport) — ``X-Actor-Id`` + ``X-Tenant-Id`` headers
  stdio                            — ``BONDFOUNDRY_ACTOR_ID`` + ``BONDFOUNDRY_TENANT_ID`` env vars
"""

from __future__ import annotations

import contextvars
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp

from ..config import get_settings
from ..models import Actor, ActorKind, Tenant

logger = logging.getLogger("bondfoundry.mcp_server.auth")

actor_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "bondfoundry_mcp_actor_id", default=None
)
tenant_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "bondfoundry_mcp_tenant_id", default=None
)


@dataclass(frozen=True)
class ResolvedActor:
    actor: Actor
    tenant_id: str


def _derive_kind(actor_id: str) -> ActorKind:
    head = actor_id.split(":", 1)[0]
    try:
        return ActorKind(head)
    except ValueError as exc:
        raise PermissionError(
            f"actor_id {actor_id!r} has no recognised kind prefix; "
            "expected human:* / llm:* / engine:*"
        ) from exc


async def resolve_or_provision(session: AsyncSession, actor_id: str, tenant_id: str) -> Actor:
    """Look up the actor row; auto-provision missing LLM/engine actors."""
    result = await session.execute(select(Actor).where(Actor.id == actor_id))
    actor = result.scalar_one_or_none()
    if actor is not None:
        if actor.tenant_id != tenant_id:
            raise PermissionError(
                f"actor {actor_id!r} belongs to tenant {actor.tenant_id!r}; "
                f"request claimed tenant {tenant_id!r}"
            )
        actor.last_seen_at = datetime.now(tz=UTC)
        await session.flush()
        return actor

    # Make sure the tenant exists before provisioning a new actor inside it.
    tenant = (
        await session.execute(select(Tenant.id).where(Tenant.id == tenant_id))
    ).scalar_one_or_none()
    if tenant is None:
        raise PermissionError(f"unknown tenant {tenant_id!r}")

    actor = Actor(
        id=actor_id,
        kind=_derive_kind(actor_id),
        display_name=actor_id,
        tenant_id=tenant_id,
        last_seen_at=datetime.now(tz=UTC),
    )
    session.add(actor)
    await session.flush()
    return actor


class _ActorMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, *, demo_fallback: bool) -> None:
        super().__init__(app)
        self.demo_fallback = demo_fallback

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.url.path == "/healthz":
            return await call_next(request)

        actor_id = request.headers.get("x-actor-id") or os.environ.get("BONDFOUNDRY_ACTOR_ID")
        tenant_id = request.headers.get("x-tenant-id") or os.environ.get("BONDFOUNDRY_TENANT_ID")
        if not actor_id and self.demo_fallback:
            logger.info("Demo actor fallback used for %s %s", request.method, request.url.path)
            actor_id = os.environ.get("BONDFOUNDRY_DEMO_HUMAN_ACTOR", "human:demo-user")
            tenant_id = tenant_id or os.environ.get("BONDFOUNDRY_DEMO_TENANT", "demo")

        if not actor_id:
            return JSONResponse(status_code=401, content={"detail": "missing X-Actor-Id header"})
        if not tenant_id:
            return JSONResponse(status_code=400, content={"detail": "missing X-Tenant-Id header"})

        actor_tok = actor_id_var.set(actor_id)
        tenant_tok = tenant_id_var.set(tenant_id)
        try:
            return await call_next(request)
        finally:
            actor_id_var.reset(actor_tok)
            tenant_id_var.reset(tenant_tok)


def install_actor_middleware(app: Starlette) -> None:
    """Pull ``X-Actor-Id`` + ``X-Tenant-Id`` headers into contextvars.

    Refuses requests without an actor id in prod; in dev (``BONDFOUNDRY_ENV=dev``)
    falls back to the demo actor/tenant pair so interactive testing
    works without a header chain.
    """
    env = get_settings().environment
    if env == "dev":
        logger.warning("Demo actor fallback enabled (environment=%s, backend=header-trust)", env)
    app.add_middleware(_ActorMiddleware, demo_fallback=env == "dev")
