"""Deployment environment validation."""

from collections.abc import Callable

import pytest
from bondfoundry_authlib import environment, install_auth_middleware, install_auth_routes
from bondfoundry_authlib.environment import Environment
from fastapi import FastAPI


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, "dev"),
        ("dev", "dev"),
        ("staging", "staging"),
        ("prod", "prod"),
        ("production", "prod"),
    ],
)
def test_environment(monkeypatch: pytest.MonkeyPatch, raw: str | None, expected: str) -> None:
    if raw is None:
        monkeypatch.delenv("BONDFOUNDRY_ENV", raising=False)
    else:
        monkeypatch.setenv("BONDFOUNDRY_ENV", raw)
    assert environment() == expected


@pytest.mark.parametrize("raw", ["prd", "Prod ", "prod ", "DEV", "", " "])
def test_invalid_environment(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("BONDFOUNDRY_ENV", raw)
    with pytest.raises(ValueError, match="BONDFOUNDRY_ENV"):
        environment()


@pytest.mark.parametrize("install", [install_auth_middleware, install_auth_routes])
@pytest.mark.parametrize(
    ("process_env", "error"),
    [("prod", "does not match BONDFOUNDRY_ENV"), ("prd", "Invalid BONDFOUNDRY_ENV")],
)
def test_explicit_dev_rejects_process_env(
    monkeypatch: pytest.MonkeyPatch, install: Callable[..., None], process_env: str, error: str
) -> None:
    monkeypatch.setenv("BONDFOUNDRY_ENV", process_env)
    with pytest.raises(ValueError, match=error):
        install(FastAPI(), env="dev")


@pytest.mark.parametrize("install", [install_auth_middleware, install_auth_routes])
@pytest.mark.parametrize(("env", "process_env"), [("prod", "production"), ("dev", None)])
def test_explicit_env_matches_or_process_env_unset(
    monkeypatch: pytest.MonkeyPatch,
    install: Callable[..., None],
    env: Environment,
    process_env: str | None,
) -> None:
    monkeypatch.setenv("BONDFOUNDRY_AUTH_BACKEND", "header-trust")
    if process_env is None:
        monkeypatch.delenv("BONDFOUNDRY_ENV", raising=False)
    else:
        monkeypatch.setenv("BONDFOUNDRY_ENV", process_env)
    install(FastAPI(), env=env)
