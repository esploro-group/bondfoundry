"""Engine configuration.

All BondFoundry settings live in BONDFOUNDRY_* env vars (see
``.env.example``). The shared session secret is also read by
``bondfoundry_authlib``; engine code never touches it directly.

Secret fields are ``SecretStr`` so they never show up in ``repr``, logs or
``model_dump``; call ``.get_secret_value()`` at the point of use. Each one
can also be supplied as ``<NAME>_FILE`` (the path of a mounted file), which
wins over ``<NAME>`` when both are set. See
``documentation/operations/secrets.md``.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated

from bondfoundry_authlib import Environment
from bondfoundry_authlib import environment as parse_environment
from bondfoundry_authlib.settings_source import SecretFileSettingsSource
from pydantic import BeforeValidator, Field, SecretStr, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

# Local-development default. Production refuses it (and any URL that keeps
# the stock ``postgres`` password); see ``validate_production_settings``.
DEFAULT_DATABASE_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/bondfoundry"
_DEFAULT_DATABASE_PASSWORD = "postgres"


def _uses_default_password(url: str) -> bool:
    try:
        return make_url(url).password == _DEFAULT_DATABASE_PASSWORD
    except ArgumentError:
        return False


class Settings(BaseSettings):
    """Engine settings."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # ---- Environment ------------------------------------------------
    environment: Annotated[Environment, BeforeValidator(parse_environment)] = Field(
        default="dev", validation_alias="BONDFOUNDRY_ENV"
    )
    log_level: str = "INFO"
    log_json: bool = True

    @field_validator("log_level", mode="before")
    @classmethod
    def _validate_log_level(cls, v: Any) -> str:
        if not isinstance(v, str):
            raise ValueError(f"LOG_LEVEL must be a string, got {type(v).__name__}")
        cleaned = v.strip().upper()
        if cleaned == "WARN":
            cleaned = "WARNING"
        elif cleaned == "FATAL":
            cleaned = "CRITICAL"
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if cleaned not in allowed:
            raise ValueError(
                f"Invalid LOG_LEVEL {v!r}. Allowed values are: {', '.join(sorted(allowed))}"
            )
        return cleaned

    # ---- Database ---------------------------------------------------
    database_url: SecretStr = SecretStr(DEFAULT_DATABASE_URL)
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
    session_secret: SecretStr = Field(
        default=SecretStr(""), validation_alias="BONDFOUNDRY_SESSION_SECRET"
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # <NAME>_FILE sits above the environment, so a mounted file wins.
        return (
            init_settings,
            SecretFileSettingsSource(settings_cls),
            env_settings,
            dotenv_settings,
            file_secret_settings,
        )

    @model_validator(mode="after")
    def validate_production_settings(self) -> Settings:
        if self.is_production:
            database_url = self.database_url.get_secret_value()
            if database_url == DEFAULT_DATABASE_URL or _uses_default_password(database_url):
                raise ValueError(
                    "DATABASE_URL uses the built-in default postgres password, which "
                    "production refuses. Set DATABASE_URL (or DATABASE_URL_FILE) to a "
                    "database user with its own password."
                )
            session_secret = self.session_secret.get_secret_value()
            if not session_secret or len(session_secret) < 32:
                raise ValueError(
                    "BONDFOUNDRY_SESSION_SECRET (or BONDFOUNDRY_SESSION_SECRET_FILE) "
                    "must be set to a 32-byte+ value in production. Generate with: "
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
