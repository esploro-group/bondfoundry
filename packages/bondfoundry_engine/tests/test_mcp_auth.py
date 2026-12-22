"""HTTP authentication for the governed MCP server (issue #1).

The identity headers (``X-Actor-Id`` / ``X-Tenant-Id``) are only read after
the caller has presented the shared bearer token, when one is configured.
The demo-actor fallback is an explicit dev opt-in, and an unauthenticated
transport never auto-provisions ``human:*`` actors.
"""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from bondfoundry.mcp_server import auth
from bondfoundry.mcp_server.main import _check_http_bind
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

TOKEN = "s3cret-token-for-tests"
IDENTITY = {"X-Actor-Id": "llm:agent", "X-Tenant-Id": "demo"}

_INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "auth-test", "version": "0"},
    },
}
_MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        auth.AUTH_TOKEN_ENV,
        auth.DEMO_IDENTITY_ENV,
        "BONDFOUNDRY_ACTOR_ID",
        "BONDFOUNDRY_TENANT_ID",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(environment="dev"))


def _probe_app() -> Starlette:
    """A tiny app behind the real middleware that echoes the bound identity."""

    async def whoami(_request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "actor": auth.actor_id_var.get(),
                "tenant": auth.tenant_id_var.get(),
                "authenticated": auth.identity_authenticated_var.get(),
            }
        )

    async def healthz(_request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok"})

    app = Starlette(routes=[Route("/whoami", whoami), Route("/healthz", healthz)])
    auth.install_actor_middleware(app)
    return app


@pytest.fixture
def probe(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv(auth.AUTH_TOKEN_ENV, TOKEN)
    with TestClient(_probe_app()) as client:
        yield client


# --- bearer token ---------------------------------------------------------


def test_missing_token_is_rejected(probe: TestClient) -> None:
    r = probe.get("/whoami", headers=IDENTITY)
    assert r.status_code == 401
    assert r.headers["www-authenticate"].startswith("Bearer")


def test_forged_identity_with_wrong_token_is_rejected(probe: TestClient) -> None:
    forged = {**IDENTITY, "X-Actor-Id": "human:someone-else"}
    for header in ("Bearer wrong", f"Basic {TOKEN}", TOKEN, "Bearer ", ""):
        r = probe.get("/whoami", headers={**forged, "Authorization": header})
        assert r.status_code == 401, header


def test_right_token_binds_identity(probe: TestClient) -> None:
    r = probe.get("/whoami", headers={**IDENTITY, "Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200
    assert r.json() == {"actor": "llm:agent", "tenant": "demo", "authenticated": True}


def test_healthz_needs_no_token(probe: TestClient) -> None:
    assert probe.get("/healthz").status_code == 200


def test_token_does_not_enable_demo_fallback(probe: TestClient) -> None:
    r = probe.get("/whoami", headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 401
    assert "X-Actor-Id" in r.json()["detail"]


def test_served_app_requires_token_on_mcp(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real ``build_http_app``: /mcp is gated, /healthz is not."""
    from bondfoundry.mcp_server.server import build_app, build_http_app

    monkeypatch.setenv(auth.AUTH_TOKEN_ENV, TOKEN)
    mcp = build_app()
    with TestClient(build_http_app(mcp)) as client:
        assert client.get("/healthz").status_code == 200
        r = client.post("/mcp", json=_INITIALIZE, headers={**_MCP_HEADERS, **IDENTITY})
        assert r.status_code == 401
        r = client.post(
            "/mcp",
            json=_INITIALIZE,
            headers={**_MCP_HEADERS, **IDENTITY, "Authorization": "Bearer nope"},
        )
        assert r.status_code == 401
        r = client.post(
            "/mcp",
            json=_INITIALIZE,
            headers={**_MCP_HEADERS, **IDENTITY, "Authorization": f"Bearer {TOKEN}"},
        )
        assert r.status_code == 200
        assert r.json()["result"]["serverInfo"]["name"] == "bondfoundry-engine"


# --- demo identity opt-in -------------------------------------------------


def test_no_headers_rejected_without_demo_opt_in() -> None:
    with TestClient(_probe_app()) as client:
        r = client.get("/whoami")
    assert r.status_code == 401


def test_demo_opt_in_works_in_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(auth.DEMO_IDENTITY_ENV, "true")
    with TestClient(_probe_app()) as client:
        r = client.get("/whoami")
    assert r.status_code == 200
    assert r.json() == {"actor": "human:demo-user", "tenant": "demo", "authenticated": False}


@pytest.mark.parametrize("env", ["staging", "prod"])
def test_demo_opt_in_ignored_outside_dev(monkeypatch: pytest.MonkeyPatch, env: str) -> None:
    monkeypatch.setenv(auth.DEMO_IDENTITY_ENV, "true")
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(environment=env))
    with TestClient(_probe_app()) as client:
        r = client.get("/whoami")
    assert r.status_code == 401


def test_unauthenticated_transport_marks_identity_unauthenticated() -> None:
    with TestClient(_probe_app()) as client:
        r = client.get("/whoami", headers=IDENTITY)
    assert r.status_code == 200
    assert r.json()["authenticated"] is False


# --- human auto-provisioning ----------------------------------------------


def _empty_session() -> AsyncMock:
    """A DB session where no actor exists and the tenant lookup finds ``demo``."""
    session = AsyncMock()
    missing = MagicMock()
    missing.scalar_one_or_none.return_value = None
    tenant = MagicMock()
    tenant.scalar_one_or_none.return_value = "demo"
    session.execute.side_effect = [missing, tenant]
    session.add = MagicMock()
    return session


async def test_unauthenticated_identity_never_provisions_humans() -> None:
    session = _empty_session()
    tok = auth.identity_authenticated_var.set(False)
    try:
        with pytest.raises(PermissionError, match="not auto-provisioned"):
            await auth.resolve_or_provision(session, "human:mallory", "demo")
    finally:
        auth.identity_authenticated_var.reset(tok)
    session.add.assert_not_called()


async def test_unauthenticated_identity_still_provisions_llm_actors() -> None:
    session = _empty_session()
    actor = await auth.resolve_or_provision(session, "llm:new-agent", "demo")
    assert actor.id == "llm:new-agent"
    session.add.assert_called_once()


async def test_authenticated_identity_provisions_humans() -> None:
    session = _empty_session()
    tok = auth.identity_authenticated_var.set(True)
    try:
        actor = await auth.resolve_or_provision(session, "human:alice", "demo")
    finally:
        auth.identity_authenticated_var.reset(tok)
    assert actor.id == "human:alice"


# --- bind check -----------------------------------------------------------


def test_bind_refuses_non_loopback_without_token_outside_dev() -> None:
    with pytest.raises(SystemExit, match="BONDFOUNDRY_MCP_AUTH_TOKEN"):
        _check_http_bind("0.0.0.0", "prod", None)
    with pytest.raises(SystemExit):
        _check_http_bind("10.0.0.5", "staging", None)


@pytest.mark.parametrize(
    ("host", "env", "token"),
    [
        ("0.0.0.0", "prod", TOKEN),
        ("127.0.0.1", "prod", None),
        ("::1", "staging", None),
        ("0.0.0.0", "dev", None),
    ],
)
def test_bind_allowed(host: str, env: str, token: str | None) -> None:
    _check_http_bind(host, env, token)
