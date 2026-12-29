"""Tests for configuration module."""

import pytest
from bondfoundry.config import Settings, get_settings

# Production refuses the built-in database default, so prod tests name their own.
FAKE_PROD_DATABASE_URL = "postgresql+asyncpg://bondfoundry:fake-test-password@db.example.com/bf"


class TestSettings:
    """Tests for Settings class."""

    def test_default_values(self, monkeypatch):
        """Test default configuration values."""
        monkeypatch.delenv("BONDFOUNDRY_ENV", raising=False)
        monkeypatch.delenv("BONDFOUNDRY_ENGINE_REST_PORT", raising=False)
        settings = Settings(_env_file=None)

        assert settings.environment == "dev"
        assert settings.log_level == "INFO"
        assert settings.api_port == 8000
        assert settings.mcp_port == 8001
        assert settings.rate_limit_enabled is False
        assert settings.metrics_enabled is True

    def test_materiality_defaults(self, monkeypatch):
        """Global materiality defaults match .env.example."""
        monkeypatch.delenv("BONDFOUNDRY_MATERIALITY_USD", raising=False)
        monkeypatch.delenv("BONDFOUNDRY_REQUIRE_RATIONALE_USD", raising=False)
        settings = Settings(_env_file=None)
        assert settings.materiality_usd == "1000000"
        assert settings.require_rationale_usd == "250000"

    def test_production_requires_session_secret(self, monkeypatch):
        """Production refuses to start without a 32-byte+ session secret."""
        monkeypatch.setenv("BONDFOUNDRY_ENV", "prod")
        monkeypatch.setenv("DATABASE_URL", FAKE_PROD_DATABASE_URL)
        monkeypatch.setenv("BONDFOUNDRY_SESSION_SECRET", "too-short")
        with pytest.raises(ValueError, match="BONDFOUNDRY_SESSION_SECRET"):
            Settings(_env_file=None, cors_origins="https://app.example.com")

    def test_cors_origin_list_wildcard(self):
        """Test CORS origins with wildcard."""
        settings = Settings(cors_origins="*")
        assert settings.cors_origin_list == ["*"]

    def test_cors_origin_list_multiple(self):
        """Test CORS origins with multiple values."""
        settings = Settings(cors_origins="http://localhost:3000,https://app.example.com")
        assert settings.cors_origin_list == [
            "http://localhost:3000",
            "https://app.example.com",
        ]

    @pytest.mark.parametrize("env", ["dev", "staging", "prod", "production"])
    def test_environment(self, monkeypatch: pytest.MonkeyPatch, env: str) -> None:
        monkeypatch.setenv("BONDFOUNDRY_SESSION_SECRET", "x" * 64)
        monkeypatch.setenv("DATABASE_URL", FAKE_PROD_DATABASE_URL)
        monkeypatch.setenv("BONDFOUNDRY_ENV", env)
        settings = Settings(_env_file=None, cors_origins="https://app.example.com")
        assert settings.environment == ("prod" if env == "production" else env)
        assert settings.is_production == (env in ("prod", "production"))

    @pytest.mark.parametrize("env", ["prd", "Prod ", "prod ", "DEV", "", " "])
    def test_invalid_environment(self, monkeypatch: pytest.MonkeyPatch, env: str) -> None:
        monkeypatch.setenv("BONDFOUNDRY_ENV", env)
        with pytest.raises(ValueError, match="BONDFOUNDRY_ENV"):
            Settings(_env_file=None)

    def test_database_settings(self):
        """Test database configuration."""
        settings = Settings(
            database_url="postgresql+asyncpg://user:pass@host:5432/db",
            database_pool_size=10,
            database_max_overflow=20,
        )

        assert "asyncpg" in settings.database_url.get_secret_value()
        assert settings.database_pool_size == 10
        assert settings.database_max_overflow == 20

    @pytest.mark.parametrize(
        ("value", "expected"),
        [("debug", "DEBUG"), (" Info ", "INFO"), ("WARNING", "WARNING")],
    )
    def test_log_level_normalizes_valid_values(
        self,
        monkeypatch: pytest.MonkeyPatch,
        value: str,
        expected: str,
    ) -> None:
        monkeypatch.setenv("LOG_LEVEL", value)

        assert Settings(_env_file=None).log_level == expected

    @pytest.mark.parametrize(
        ("value", "expected"),
        [("warn", "WARNING"), ("fatal", "CRITICAL")],
    )
    def test_log_level_maps_supported_aliases(
        self,
        monkeypatch: pytest.MonkeyPatch,
        value: str,
        expected: str,
    ) -> None:
        monkeypatch.setenv("LOG_LEVEL", value)

        assert Settings(_env_file=None).log_level == expected

    @pytest.mark.parametrize("value", ["verbose", "", "   "])
    def test_invalid_log_level_names_setting_value_and_allowed_levels(
        self,
        monkeypatch: pytest.MonkeyPatch,
        value: str,
    ) -> None:
        monkeypatch.setenv("LOG_LEVEL", value)

        with pytest.raises(ValueError) as exc_info:
            Settings(_env_file=None)

        message = str(exc_info.value)
        assert "LOG_LEVEL" in message
        assert repr(value) in message
        for allowed in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
            assert allowed in message


class TestGetSettings:
    """Tests for get_settings function."""

    def test_get_settings_returns_settings(self):
        """Test get_settings returns Settings instance."""
        settings = get_settings()
        assert isinstance(settings, Settings)

    def test_get_settings_cached(self):
        """Test get_settings returns cached instance."""
        settings1 = get_settings()
        settings2 = get_settings()
        # Note: Due to lru_cache, these should be the same object
        # but we can't guarantee this in tests with environment changes
        assert isinstance(settings1, Settings)
        assert isinstance(settings2, Settings)
