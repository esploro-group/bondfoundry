"""FastAPI auth middleware — resolves every request to an actor_id.

Runs after FastAPI's routing layer parses the request but before the
view handler runs. The resolved ``actor_id`` (and full :class:`AuthResult`
when available) lands on ``request.state`` for downstream handlers.
``request.state.tenant_id`` holds the tenant from a verified OIDC tenant
claim, or None when no credential vouches for one. It is never taken
from a request header.

Public paths (no auth required, no actor binding):

- ``/healthz`` — health probes
- ``/auth/*`` — the OIDC login dance
- ``/static/*`` — bundled assets
- ``/docs``, ``/openapi.json``, ``/redoc`` — FastAPI auto-docs

Everything else requires auth. The backend (header-trust or oidc) is
resolved via :func:`bondfoundry_authlib.backend.get_auth_backend`.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse

from bondfoundry_authlib.backend import AuthError, AuthResult, get_auth_backend
from bondfoundry_authlib.environment import Environment, auth_environment
from bondfoundry_authlib.sessions import get_session_from_request

logger = logging.getLogger("bondfoundry_authlib.middleware")

PUBLIC_PATH_PREFIXES: tuple[str, ...] = (
    "/healthz",
    "/auth/",
    "/static/",
    "/favicon.ico",
    "/docs",
    "/openapi.json",
    "/redoc",
)


def _is_public(path: str) -> bool:
    return any(path == p.rstrip("/") or path.startswith(p) for p in PUBLIC_PATH_PREFIXES)


def install_auth_middleware(app: FastAPI, *, env: Environment | None = None) -> None:
    """Install the auth middleware. Safe to call once per FastAPI app."""
    env = auth_environment(env)
    backend_name = os.environ.get("BONDFOUNDRY_AUTH_BACKEND", "header-trust")

    demo_fallback = env == "dev" and backend_name == "header-trust"
    if demo_fallback:
        logger.warning(
            "Demo actor fallback enabled (environment=%s, backend=%s)", env, backend_name
        )

    @app.middleware("http")
    async def auth_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        path = request.url.path
        if _is_public(path):
            return await call_next(request)

        # 1. Browser session via signed cookie (the OIDC happy path).
        session = get_session_from_request(request)
        if session is not None:
            request.state.actor_id = session.actor_id
            request.state.display_name = session.display_name
            request.state.auth_claims = session.raw_claims
            request.state.tenant_id = session.tenant_id
            return await call_next(request)

        # 2. Header-trust / OIDC bearer fallback (server-to-server / API).
        try:
            backend = get_auth_backend(backend_name)
            result: AuthResult = backend.resolve(dict(request.headers))
            request.state.actor_id = result.actor_id
            request.state.display_name = result.display_name or result.actor_id
            request.state.auth_claims = result.claims or {}
            request.state.tenant_id = result.tenant_id
            return await call_next(request)
        except AuthError as exc:
            # 3. Dev fallback: when BONDFOUNDRY_ENV=dev AND backend is
            # header-trust, allow unauthenticated requests through as
            # the demo actor. Keeps `make demo` + tests usable without
            # a proxy or cookie. Staging/prod refuses so operators get
            # an explicit signal that auth isn't wired.
            if demo_fallback:
                logger.info("Demo actor fallback used for %s %s", request.method, path)
                request.state.actor_id = os.environ.get(
                    "BONDFOUNDRY_DEMO_HUMAN_ACTOR", "human:demo-user"
                )
                request.state.display_name = "Demo User"
                request.state.auth_claims = {}
                request.state.tenant_id = None
                return await call_next(request)

            logger.info("auth refused %s %s: %s", request.method, path, exc)
            accept = request.headers.get("accept", "").lower()
            if "text/html" in accept:
                return RedirectResponse(url="/auth/login", status_code=302)
            return JSONResponse(
                status_code=401,
                content={"detail": str(exc), "backend": backend_name},
            )


__all__ = ["PUBLIC_PATH_PREFIXES", "install_auth_middleware"]
