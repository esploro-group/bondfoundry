"""Engine secrets: ``<NAME>_FILE``, ``SecretStr`` redaction and the prod DB default (#60).

Every value here is an obviously fake, test-only string.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from bondfoundry.config import DEFAULT_DATABASE_URL, Settings
from bondfoundry_authlib.secret_files import SecretFileError
from pydantic import SecretStr

FAKE_SESSION_SECRET = "ci-only-session-0123456789abcdef0123456789abcdef"
FAKE_DB_PASSWORD = "fake-db-password-for-tests"
FAKE_DB_URL = f"postgresql+asyncpg://bondfoundry:{FAKE_DB_PASSWORD}@db.example.com:5432/bf"
PROD_CORS = "https://app.example.com"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "BONDFOUNDRY_ENV",
        "DATABASE_URL",
        "DATABASE_URL_FILE",
        "BONDFOUNDRY_SESSION_SECRET",
        "BONDFOUNDRY_SESSION_SECRET_FILE",
    ):
        monkeypatch.delenv(name, raising=False)


def _write(tmp_path: Path, name: str, content: str) -> Path:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


# ---- <NAME>_FILE ------------------------------------------------------------


def test_secrets_from_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL_FILE", str(_write(tmp_path, "db", FAKE_DB_URL + "\n")))
    monkeypatch.setenv(
        "BONDFOUNDRY_SESSION_SECRET_FILE",
        str(_write(tmp_path, "session", FAKE_SESSION_SECRET + "\n")),
    )
    settings = Settings(_env_file=None)
    assert settings.database_url.get_secret_value() == FAKE_DB_URL
    assert settings.session_secret.get_secret_value() == FAKE_SESSION_SECRET


def test_env_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", FAKE_DB_URL)
    assert Settings(_env_file=None).database_url.get_secret_value() == FAKE_DB_URL


def test_file_wins_over_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:from-env@h:5432/db")
    monkeypatch.setenv("DATABASE_URL_FILE", str(_write(tmp_path, "db", FAKE_DB_URL)))
    assert Settings(_env_file=None).database_url.get_secret_value() == FAKE_DB_URL


def test_missing_file_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", FAKE_DB_URL)
    monkeypatch.setenv("DATABASE_URL_FILE", str(tmp_path / "missing"))
    with pytest.raises(SecretFileError, match="DATABASE_URL_FILE"):
        Settings(_env_file=None)


# ---- SecretStr redaction ----------------------------------------------------


def test_secret_values_redacted() -> None:
    settings = Settings(
        _env_file=None,
        database_url=SecretStr(FAKE_DB_URL),
        BONDFOUNDRY_SESSION_SECRET=FAKE_SESSION_SECRET,
    )
    for rendered in (repr(settings), str(settings), settings.model_dump_json()):
        assert FAKE_DB_PASSWORD not in rendered
        assert FAKE_SESSION_SECRET not in rendered


async def test_startup_log_line_has_no_secrets(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import bondfoundry.main as engine_main
    import bondfoundry.policy_ledger as policy_ledger

    settings = Settings(
        _env_file=None,
        database_url=SecretStr(FAKE_DB_URL),
        BONDFOUNDRY_SESSION_SECRET=FAKE_SESSION_SECRET,
        log_json=True,
    )
    monkeypatch.setattr(engine_main, "get_settings", lambda: settings)
    monkeypatch.setattr(policy_ledger, "default_ledger", lambda: None)

    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    # An earlier test (for example one that runs logging.config with
    # disable_existing_loggers) may have disabled the module logger.
    monkeypatch.setattr(engine_main.logger, "disabled", False)
    monkeypatch.setattr(engine_main.logger, "propagate", True)
    monkeypatch.setattr(engine_main.logger, "level", logging.NOTSET)
    try:
        async with engine_main.lifespan(engine_main.app):
            pass
    finally:
        for handler in root.handlers[:]:
            root.removeHandler(handler)
        for handler in saved_handlers:
            root.addHandler(handler)
        root.setLevel(saved_level)

    out = capsys.readouterr().out
    assert "Starting BondFoundry engine REST API" in out
    assert FAKE_DB_PASSWORD not in out
    assert FAKE_SESSION_SECRET not in out


# ---- Production refuses the default database password -----------------------


def test_prod_refuses_builtin_default_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BONDFOUNDRY_ENV", "prod")
    monkeypatch.setenv("BONDFOUNDRY_SESSION_SECRET", FAKE_SESSION_SECRET)
    with pytest.raises(ValueError, match="DATABASE_URL"):
        Settings(_env_file=None, cors_origins=PROD_CORS)


def test_prod_refuses_default_password_on_other_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BONDFOUNDRY_ENV", "prod")
    monkeypatch.setenv("BONDFOUNDRY_SESSION_SECRET", FAKE_SESSION_SECRET)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@postgres:5432/bf")
    with pytest.raises(ValueError, match="default postgres password"):
        Settings(_env_file=None, cors_origins=PROD_CORS)


def test_prod_error_does_not_echo_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BONDFOUNDRY_ENV", "prod")
    monkeypatch.setenv("BONDFOUNDRY_SESSION_SECRET", FAKE_SESSION_SECRET)
    with pytest.raises(ValueError) as excinfo:
        Settings(_env_file=None, cors_origins=PROD_CORS)
    assert DEFAULT_DATABASE_URL not in str(excinfo.value)


def test_prod_accepts_own_database_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BONDFOUNDRY_ENV", "prod")
    monkeypatch.setenv("BONDFOUNDRY_SESSION_SECRET", FAKE_SESSION_SECRET)
    monkeypatch.setenv("DATABASE_URL", FAKE_DB_URL)
    settings = Settings(_env_file=None, cors_origins=PROD_CORS)
    assert settings.is_production


@pytest.mark.parametrize("env", ["dev", "staging"])
def test_default_database_url_allowed_outside_prod(
    monkeypatch: pytest.MonkeyPatch, env: str
) -> None:
    monkeypatch.setenv("BONDFOUNDRY_ENV", env)
    settings = Settings(_env_file=None)
    assert settings.database_url.get_secret_value() == DEFAULT_DATABASE_URL
