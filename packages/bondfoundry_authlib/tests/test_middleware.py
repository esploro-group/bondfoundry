"""Auth middleware behaviour: public paths, session, dev fallback, prod 401."""

from __future__ import annotations

import logging
import time

import pytest
from bondfoundry_authlib.middleware import install_auth_middleware
from bondfoundry_authlib.oidc import OIDCSession
from bondfoundry_authlib.sessions import SESSION_COOKIE_NAME, encode_session
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _session_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "BONDFOUNDRY_SESSION_SECRET",
        "test-only-secret-0123456789abcdef0123456789abcdef",
    )


def make_app() -> FastAPI:
    """App that echoes the actor_id resolved by middleware."""
    app = FastAPI()
    install_auth_middleware(app)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok"}

    @app.get("/whoami")
    def whoami(request: Request) -> dict:
        return {
            "actor_id": getattr(request.state, "actor_id", None),
            "display_name": getattr(request.state, "display_name", None),
        }

    return app


def test_public_path_bypasses_auth() -> None:
    client = TestClient(make_app())
    r = client.get("/healthz")
    assert r.status_code == 200


def test_dev_fallback_when_unauth_and_header_trust(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="bondfoundry_authlib.middleware")
    monkeypatch.setenv("BONDFOUNDRY_ENV", "dev")
    monkeypatch.setenv("BONDFOUNDRY_AUTH_BACKEND", "header-trust")
    client = TestClient(make_app())
    r = client.get("/whoami")
    assert r.status_code == 200
    assert r.json()["actor_id"] == "human:demo-user"
    client.get("/whoami")
    client.get("/whoami", headers={"X-Actor-Id": "human:alice"})
    client.get("/healthz")
    records = [r for r in caplog.records if r.name == "bondfoundry_authlib.middleware"]
    assert [(r.levelno, r.message) for r in records] == [
        (logging.WARNING, "Demo actor fallback enabled (environment=dev, backend=header-trust)"),
        (logging.INFO, "Demo actor fallback used for GET /whoami"),
        (logging.INFO, "Demo actor fallback used for GET /whoami"),
    ]


@pytest.mark.parametrize("env", ["staging", "prod", "production"])
def test_non_dev_refuses_unauth_request(monkeypatch: pytest.MonkeyPatch, env: str) -> None:
    monkeypatch.setenv("BONDFOUNDRY_ENV", env)
    monkeypatch.setenv("BONDFOUNDRY_AUTH_BACKEND", "header-trust")
    client = TestClient(make_app())
    r = client.get("/whoami", headers={"Accept": "application/json"})
    assert r.status_code == 401


def test_header_trust_resolves_actor_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BONDFOUNDRY_ENV", "prod")
    monkeypatch.setenv("BONDFOUNDRY_AUTH_BACKEND", "header-trust")
    client = TestClient(make_app())
    r = client.get("/whoami", headers={"X-Actor-Id": "human:oidc:abc"})
    assert r.status_code == 200
    assert r.json()["actor_id"] == "human:oidc:abc"


def test_session_cookie_short_circuits_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BONDFOUNDRY_ENV", "prod")
    monkeypatch.setenv("BONDFOUNDRY_AUTH_BACKEND", "header-trust")
    client = TestClient(make_app())

    now = time.time()
    sess = OIDCSession(
        actor_id="human:oidc:carol",
        display_name="Carol",
        issued_at=now,
        expires_at=now + 3600,
        raw_claims={},
    )
    client.cookies.set(SESSION_COOKIE_NAME, encode_session(sess))

    r = client.get("/whoami")
    assert r.status_code == 200
    assert r.json()["actor_id"] == "human:oidc:carol"
    assert r.json()["display_name"] == "Carol"


def test_browser_unauth_redirects_to_login(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BONDFOUNDRY_ENV", "prod")
    monkeypatch.setenv("BONDFOUNDRY_AUTH_BACKEND", "header-trust")
    client = TestClient(make_app())
    r = client.get("/whoami", headers={"Accept": "text/html"}, follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "/auth/login"


def test_docs_path_public(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BONDFOUNDRY_ENV", "prod")
    monkeypatch.setenv("BONDFOUNDRY_AUTH_BACKEND", "header-trust")
    client = TestClient(make_app())
    r = client.get("/openapi.json")
    assert r.status_code == 200
