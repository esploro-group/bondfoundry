"""Actor + tenant identity for MCP requests.

Identity is bound by the transport, not by tool payload — tools never
accept an ``actor_id`` field. Sources, in order:

  HTTP (streamable-http transport) — ``X-Actor-Id`` + ``X-Tenant-Id`` headers
  stdio                            — ``BONDFOUNDRY_ACTOR_ID`` + ``BONDFOUNDRY_TENANT_ID`` env vars

HTTP authentication: set ``BONDFOUNDRY_MCP_AUTH_TOKEN`` and every request
except ``/healthz`` must carry ``Authorization: Bearer <token>`` (compared in
constant time). The token authenticates the *calling service* (the agent
service, the FIX gateway); that service then asserts the actor and tenant in
the identity headers. Without a token the HTTP transport trusts its network:
it then refuses to auto-provision new ``human:*`` actors, and ``bondfoundry-mcp``
refuses to listen on a non-loopback address outside ``BONDFOUNDRY_ENV=dev``.

The ``human:demo-user`` fallback for requests with no identity headers is an
explicit local-development opt-in: it needs both ``BONDFOUNDRY_ENV=dev`` and
``BONDFOUNDRY_MCP_DEV_DEMO_IDENTITY=true``.
"""

from __future__ import annotations

import contextvars
import hmac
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
# True when the identity in the two vars above came from an authenticated
# source: a request that passed the bearer-token check, or the operator's own
# environment on stdio. Unauthenticated identity never creates human actors.
identity_authenticated_var: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "bondfoundry_mcp_identity_authenticated", default=False
)

AUTH_TOKEN_ENV = "BONDFOUNDRY_MCP_AUTH_TOKEN"
DEMO_IDENTITY_ENV = "BONDFOUNDRY_MCP_DEV_DEMO_IDENTITY"
_PUBLIC_PATHS = frozenset({"/healthz"})
_TRUTHY = frozenset({"1", "true", "yes", "on"})


def configured_auth_token() -> str | None:
    """The shared bearer token for the HTTP transport, or ``None`` if unset."""
    token = os.environ.get(AUTH_TOKEN_ENV, "").strip()
    return token or None


def demo_identity_enabled() -> bool:
    """Whether the ``human:demo-user`` fallback is on (dev + explicit opt-in)."""
    if get_settings().environment != "dev":
        return False
    return os.environ.get(DEMO_IDENTITY_ENV, "").strip().lower() in _TRUTHY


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

    kind = _derive_kind(actor_id)
    if kind is ActorKind.HUMAN and not identity_authenticated_var.get():
        raise PermissionError(
            f"unknown human actor {actor_id!r}; human actors are not auto-provisioned "
            f"from an unauthenticated transport (set {AUTH_TOKEN_ENV} or seed the actor)"
        )

    # Make sure the tenant exists before provisioning a new actor inside it.
    tenant = (
        await session.execute(select(Tenant.id).where(Tenant.id == tenant_id))
    ).scalar_one_or_none()
    if tenant is None:
        raise PermissionError(f"unknown tenant {tenant_id!r}")

    actor = Actor(
        id=actor_id,
        kind=kind,
        display_name=actor_id,
        tenant_id=tenant_id,
        last_seen_at=datetime.now(tz=UTC),
    )
    session.add(actor)
    await session.flush()
    return actor


class _BearerTokenMiddleware(BaseHTTPMiddleware):
    """Require ``Authorization: Bearer <token>`` on every non-public path."""

    def __init__(self, app: ASGIApp, *, token: str) -> None:
        super().__init__(app)
        self._token = token.encode()

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.url.path in _PUBLIC_PATHS:
            return await call_next(request)
        scheme, _, presented = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(
            presented.strip().encode(), self._token
        ):
            return JSONResponse(
                status_code=401,
                content={"detail": "missing or invalid bearer token"},
                headers={"WWW-Authenticate": 'Bearer realm="bondfoundry-mcp"'},
            )
        return await call_next(request)


class _ActorMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, *, demo_fallback: bool, authenticated: bool) -> None:
        super().__init__(app)
        self.demo_fallback = demo_fallback
        self.authenticated = authenticated

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.url.path in _PUBLIC_PATHS:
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
        auth_tok = identity_authenticated_var.set(self.authenticated)
        try:
            return await call_next(request)
        finally:
            actor_id_var.reset(actor_tok)
            tenant_id_var.reset(tenant_tok)
            identity_authenticated_var.reset(auth_tok)


def install_actor_middleware(app: Starlette) -> None:
    """Authenticate the caller, then pull ``X-Actor-Id`` + ``X-Tenant-Id`` into contextvars.

    With ``BONDFOUNDRY_MCP_AUTH_TOKEN`` set, a bearer-token check runs first
    (outermost), so unauthenticated requests never reach the identity headers
    or the MCP app. Requests without an actor id are refused unless the
    explicit dev opt-in (``BONDFOUNDRY_ENV=dev`` and
    ``BONDFOUNDRY_MCP_DEV_DEMO_IDENTITY=true``) supplies the demo actor.
    """
    env = get_settings().environment
    token = configured_auth_token()
    demo_fallback = demo_identity_enabled()
    if demo_fallback:
        logger.warning(
            "Demo actor fallback enabled (environment=%s, %s=true)", env, DEMO_IDENTITY_ENV
        )
    if token is None:
        logger.warning(
            "Governed MCP HTTP transport has no %s; X-Actor-Id / X-Tenant-Id are trusted "
            "from the network. Bind to loopback or set the token.",
            AUTH_TOKEN_ENV,
        )
    # Starlette runs the last-added middleware first: add the identity layer,
    # then the token check so it wraps it.
    app.add_middleware(
        _ActorMiddleware, demo_fallback=demo_fallback, authenticated=token is not None
    )
    if token is not None:
        app.add_middleware(_BearerTokenMiddleware, token=token)
