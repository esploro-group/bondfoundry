"""Engine configuration.

All BondFoundry settings live in BONDFOUNDRY_* env vars (see
``.env.example``). The shared session secret is also read by
``bondfoundry_authlib``; engine code never touches it directly.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated

from bondfoundry_authlib import Environment
from bondfoundry_authlib import environment as parse_environment
from pydantic import BeforeValidator, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Engine settings."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # ---- Environment ------------------------------------------------
    environment: Annotated[Environment, BeforeValidator(parse_environment)] = Field(
        default="dev", validation_alias="BONDFOUNDRY_ENV"
    )
    log_level: str = "INFO"
    log_json: bool = True

    # ---- Database ---------------------------------------------------
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/bondfoundry"
    database_pool_size: int = 5
    database_max_overflow: int = 10

    # ---- API bind ---------------------------------------------------
    api_host: str = "0.0.0.0"
    api_port: int = Field(default=8000, validation_alias="BONDFOUNDRY_ENGINE_REST_PORT")
    mcp_port: int = Field(default=8001, validation_alias="BONDFOUNDRY_ENGINE_MCP_PORT")

    # ---- CORS -------------------------------------------------------
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # ---- Rate limiting (transport-level, not policy) ----------------
    rate_limit_enabled: bool = False
    rate_limit_rpm: int = 60

    # ---- Metrics ----------------------------------------------------
    metrics_enabled: bool = True

    # ---- Policy file ------------------------------------------------
    policy_file: Path = Field(
        default=Path("config/policy.yaml"),
        validation_alias="BONDFOUNDRY_POLICY_FILE",
    )

    # ---- Materiality (global defaults; overridable per-portfolio) ---
    materiality_usd: str = Field(default="1000000", validation_alias="BONDFOUNDRY_MATERIALITY_USD")
    require_rationale_usd: str = Field(
        default="250000", validation_alias="BONDFOUNDRY_REQUIRE_RATIONALE_USD"
    )

    # ---- Fastworker -------------------------------------------------
    fastworker_control_plane: str = Field(
        default="tcp://localhost:6000",
        validation_alias="BONDFOUNDRY_FASTWORKER_CONTROL_PLANE",
    )
    fastworker_workers: int = Field(default=4, validation_alias="BONDFOUNDRY_FASTWORKER_WORKERS")

    # ---- Market data providers --------------------------------------
    ecb_api_base_url: str = "https://data.ecb.europa.eu/api/data"
    ust_api_base_url: str = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service"

    # ---- Limits -----------------------------------------------------
    disable_docs_in_production: bool = True
    max_upload_size_mb: int = 10
    max_csv_rows: int = 10000

    # ---- Auth shared with bondfoundry_authlib (validated at startup) -
    session_secret: str = Field(default="", validation_alias="BONDFOUNDRY_SESSION_SECRET")

    @model_validator(mode="after")
    def validate_production_settings(self) -> Settings:
        if self.is_production:
            if not self.session_secret or len(self.session_secret) < 32:
                raise ValueError(
                    "BONDFOUNDRY_SESSION_SECRET must be set to a 32-byte+ "
                    "value in production. Generate with: "
                    "python -c 'import secrets; print(secrets.token_hex(32))'"
                )
            if self.cors_origins == "*":
                raise ValueError(
                    "CORS_ORIGINS cannot be '*' in production. "
                    "Specify allowed origins as comma-separated list."
                )
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        if self.cors_origins == "*":
            return ["*"]
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_production(self) -> bool:
        return self.environment == "prod"


@lru_cache
def get_settings() -> Settings:
    return Settings()
