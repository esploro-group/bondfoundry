"""Deployment environment shared by settings and authentication."""

import os
from typing import Literal

Environment = Literal["dev", "staging", "prod"]


def environment(value: str | None = None) -> Environment:
    """Validate an exact settings value or read BONDFOUNDRY_ENV directly."""
    if value is None:
        value = os.environ.get("BONDFOUNDRY_ENV", "dev")
    if value == "dev":
        return "dev"
    if value == "staging":
        return "staging"
    if value in ("prod", "production"):
        return "prod"
    raise ValueError(
        f"Invalid BONDFOUNDRY_ENV {value!r}. Expected dev, staging, prod or production."
    )


def auth_environment(env: Environment | None) -> Environment:
    """Reject explicit auth settings that conflict with the process environment."""
    if env is None:
        return environment()

    explicit = environment(env)
    raw = os.environ.get("BONDFOUNDRY_ENV")
    if raw is not None and environment(raw) != explicit:
        raise ValueError(f"Explicit auth env {env!r} does not match BONDFOUNDRY_ENV={raw!r}.")
    return explicit
