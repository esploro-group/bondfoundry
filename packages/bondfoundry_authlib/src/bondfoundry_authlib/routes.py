"""FastAPI routes for the OIDC browser flow.

Endpoints (mounted under ``/auth/``):

- ``GET /auth/login`` — redirect to the IdP's authorization endpoint
- ``GET /auth/callback`` — exchange the code for tokens, validate the
  ID token, set the session cookie, redirect to the original page
- ``POST /auth/logout`` — clear the session cookie
- ``GET /auth/me`` — return the current actor's identity (used by the
  UserMenu widget in the workspace)

When the configured backend is ``header-trust`` the login/callback
routes 404 (the proxy handles auth upstream) but ``/auth/me`` still
returns the actor resolved by the middleware.
"""

from __future__ import annotations

import logging
import os
import secrets
import time
from typing import Any

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from itsdangerous import BadSignature, URLSafeTimedSerializer

from bondfoundry_authlib.backend import AuthError
from bondfoundry_authlib.environment import Environment, auth_environment
from bondfoundry_authlib.oidc import (
    OIDCConfig,
    OIDCSession,
    build_oidc_backend,
    load_oidc_config,
    oauth_client,
)
from bondfoundry_authlib.secret_files import read_secret
from bondfoundry_authlib.sessions import (
    DEFAULT_MAX_AGE_SECONDS,
    clear_session_cookie,
    get_session_from_request,
    set_session_cookie,
)
from bondfoundry_authlib.state import consume_nonce, mint_nonce

logger = logging.getLogger("bondfoundry_authlib.routes")

STATE_COOKIE_NAME = "bondfoundry_oauth_state"
STATE_TTL_SECONDS = 600  # 10 minutes


def _state_serializer() -> URLSafeTimedSerializer:
    secret = read_secret("BONDFOUNDRY_SESSION_SECRET")
    if not secret:
        raise HTTPException(
            status_code=500,
            detail="BONDFOUNDRY_SESSION_SECRET not set; cannot run OIDC flow.",
        )
    return URLSafeTimedSerializer(secret, salt="bondfoundry-oauth-state")


def _build_router(config: OIDCConfig, *, secure: bool) -> APIRouter:
    router = APIRouter(prefix="/auth", tags=["auth"])

    @router.get("/login")
    async def auth_login(request: Request, next: str = "/") -> Response:
        verifier = secrets.token_urlsafe(48)
        nonce = mint_nonce(ttl_seconds=STATE_TTL_SECONDS)
        state_token = _state_serializer().dumps(
            {"verifier": verifier, "next": next, "ts": time.time(), "nonce": nonce}
        )

        async with oauth_client(config) as client:
            url, _state = client.create_authorization_url(
                config.authorize_endpoint,
                code_challenge_method="S256",
                code_verifier=verifier,
            )

        response = RedirectResponse(url=url, status_code=302)
        response.set_cookie(
            STATE_COOKIE_NAME,
            state_token,
            max_age=STATE_TTL_SECONDS,
            httponly=True,
            samesite="lax",
            secure=secure,
            path="/auth/",
        )
        return response

    @router.get("/callback")
    async def auth_callback(request: Request, code: str, state: str = "") -> Response:
        state_cookie = request.cookies.get(STATE_COOKIE_NAME)
        if not state_cookie:
            raise HTTPException(status_code=400, detail="missing OAuth state cookie")
        try:
            state_payload = _state_serializer().loads(state_cookie, max_age=STATE_TTL_SECONDS)
        except BadSignature as exc:
            raise HTTPException(status_code=400, detail="invalid OAuth state") from exc
        verifier = state_payload["verifier"]
        next_url = state_payload.get("next", "/")
        nonce = state_payload.get("nonce")
        if not nonce or not consume_nonce(nonce):
            raise HTTPException(
                status_code=400,
                detail=(
                    "OAuth state nonce missing or already consumed — "
                    "possible replay attack or expired login attempt."
                ),
            )

        async with oauth_client(config) as client:
            token = await client.fetch_token(
                config.token_endpoint,
                code=code,
                code_verifier=verifier,
                grant_type="authorization_code",
            )

        backend = build_oidc_backend(config)
        id_token = token.get("id_token")
        if not id_token:
            raise HTTPException(
                status_code=502,
                detail="IdP did not return an id_token; check scope=openid is requested.",
            )
        try:
            claims = backend.validate_token(id_token)
            result = backend.claims_to_result(claims)
        except AuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

        now = time.time()
        session = OIDCSession(
            actor_id=result.actor_id,
            display_name=result.display_name or result.actor_id,
            issued_at=now,
            expires_at=now + DEFAULT_MAX_AGE_SECONDS,
            raw_claims=claims,
            tenant_id=result.tenant_id,
        )

        if not next_url.startswith("/"):
            next_url = "/"

        response = RedirectResponse(url=next_url, status_code=302)
        set_session_cookie(response, session, secure=secure)
        response.delete_cookie(STATE_COOKIE_NAME, path="/auth/")
        return response

    @router.post("/logout")
    async def auth_logout(request: Request, response: Response) -> Response:
        clear_session_cookie(response)
        response.status_code = 204
        return response

    @router.get("/me", response_model=None)
    async def auth_me(request: Request) -> Response | dict[str, Any]:
        session = get_session_from_request(request)
        if session is None:
            actor_id = getattr(request.state, "actor_id", None)
            if not actor_id:
                return JSONResponse(status_code=401, content={"authenticated": False})
            return {
                "authenticated": True,
                "actor_id": actor_id,
                "display_name": getattr(request.state, "display_name", actor_id),
                "claims": getattr(request.state, "auth_claims", {}),
                "backend": os.environ.get("BONDFOUNDRY_AUTH_BACKEND", "header-trust"),
            }
        return {
            "authenticated": True,
            "actor_id": session.actor_id,
            "display_name": session.display_name,
            "claims": session.raw_claims,
            "backend": "oidc",
            "tenant_id": session.tenant_id,
            "expires_at": session.expires_at,
        }

    return router


def install_auth_routes(app: FastAPI, *, env: Environment | None = None) -> None:
    """Mount the /auth/* routes on the FastAPI app.

    For ``header-trust``, mounts only ``/auth/me`` (the proxy handles
    login/logout upstream).
    """
    env = auth_environment(env)
    backend_name = os.environ.get("BONDFOUNDRY_AUTH_BACKEND", "header-trust")
    if backend_name != "oidc":
        slim = APIRouter(prefix="/auth", tags=["auth"])

        @slim.get("/me", response_model=None)
        async def auth_me_no_oidc(request: Request) -> Response | dict[str, Any]:
            actor_id = getattr(request.state, "actor_id", None)
            if not actor_id:
                return JSONResponse(
                    status_code=401,
                    content={"authenticated": False, "backend": backend_name},
                )
            return {
                "authenticated": True,
                "actor_id": actor_id,
                "display_name": getattr(request.state, "display_name", actor_id),
                "backend": backend_name,
            }

        app.include_router(slim)
        return

    config = load_oidc_config()
    app.include_router(_build_router(config, secure=env == "prod"))


__all__ = ["install_auth_routes"]
