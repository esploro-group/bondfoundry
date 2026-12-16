"""Agent service settings (env-driven)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated

from bondfoundry_authlib import Environment
from bondfoundry_authlib import environment as parse_environment
from pydantic import AliasChoices, BeforeValidator, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AgentSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="BONDFOUNDRY_AGENT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    db_path: Path = Path("./data/agent.db")
    port: int = 9000
    model: str = "claude-opus-4-7"
    eval_model: str = "claude-sonnet-4-6"

    # Engine MCP endpoint — env name kept un-prefixed so docker-compose can
    # set it once across all services.
    engine_mcp_url: str = os.environ.get("BONDFOUNDRY_ENGINE_MCP_URL", "http://localhost:8001/mcp")
    policy_file: Path = Path(os.environ.get("BONDFOUNDRY_POLICY_FILE", "config/policy.yaml"))

    environment: Annotated[Environment, BeforeValidator(parse_environment)] = Field(
        default="dev",
        validation_alias=AliasChoices("BONDFOUNDRY_ENV", "BONDFOUNDRY_AGENT_ENVIRONMENT"),
    )


def load_agent_settings() -> AgentSettings:
    return AgentSettings()
