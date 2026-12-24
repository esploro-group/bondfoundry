"""``<NAME>_FILE`` secret resolution (#60).

Every value here is an obviously fake, test-only string.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest
from bondfoundry_authlib.oidc import load_oidc_config
from bondfoundry_authlib.secret_files import SecretFileError, read_secret, secret_from_file
from bondfoundry_authlib.sessions import _serializer

NAME = "BONDFOUNDRY_TEST_SECRET"
ENV_VALUE = "fake-env-value-not-a-secret"
FILE_VALUE = "fake-file-value-not-a-secret"


def _write(tmp_path: Path, content: str, name: str = "secret") -> Path:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


def test_env_only() -> None:
    assert read_secret(NAME, environ={NAME: ENV_VALUE}) == ENV_VALUE


def test_file_only(tmp_path: Path) -> None:
    path = _write(tmp_path, FILE_VALUE)
    assert read_secret(NAME, environ={f"{NAME}_FILE": str(path)}) == FILE_VALUE


def test_file_wins_when_both_set(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    path = _write(tmp_path, FILE_VALUE)
    with caplog.at_level(logging.WARNING, logger="bondfoundry_authlib.secret_files"):
        value = read_secret(NAME, environ={NAME: ENV_VALUE, f"{NAME}_FILE": str(path)})
    assert value == FILE_VALUE
    # The overlap is logged by name; neither value is.
    assert f"{NAME}_FILE" in caplog.text
    assert ENV_VALUE not in caplog.text
    assert FILE_VALUE not in caplog.text


def test_missing_file_fails_loudly(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist"
    with pytest.raises(SecretFileError, match="does not exist"):
        # No silent fallback to the plain variable or the default.
        read_secret(
            NAME, default="fallback", environ={NAME: ENV_VALUE, f"{NAME}_FILE": str(missing)}
        )


def test_directory_fails_loudly(tmp_path: Path) -> None:
    with pytest.raises(SecretFileError, match="directory"):
        read_secret(NAME, environ={f"{NAME}_FILE": str(tmp_path)})


@pytest.mark.skipif(not hasattr(os, "getuid") or os.getuid() == 0, reason="root can read any file")
def test_unreadable_file_fails_loudly(tmp_path: Path) -> None:
    path = _write(tmp_path, FILE_VALUE)
    path.chmod(0)
    try:
        with pytest.raises(SecretFileError, match="cannot read"):
            read_secret(NAME, environ={f"{NAME}_FILE": str(path)})
    finally:
        path.chmod(0o600)


def test_empty_file_fails_loudly(tmp_path: Path) -> None:
    path = _write(tmp_path, "\n")
    with pytest.raises(SecretFileError, match="empty"):
        read_secret(NAME, environ={f"{NAME}_FILE": str(path)})


@pytest.mark.parametrize("ending", ["\n", "\r\n", "\n\n"])
def test_trailing_newline_stripped(tmp_path: Path, ending: str) -> None:
    path = _write(tmp_path, FILE_VALUE + ending)
    assert read_secret(NAME, environ={f"{NAME}_FILE": str(path)}) == FILE_VALUE


def test_other_whitespace_kept(tmp_path: Path) -> None:
    path = _write(tmp_path, f" {FILE_VALUE} \n")
    assert read_secret(NAME, environ={f"{NAME}_FILE": str(path)}) == f" {FILE_VALUE} "


def test_empty_file_variable_counts_as_unset() -> None:
    env = {NAME: ENV_VALUE, f"{NAME}_FILE": ""}
    assert secret_from_file(NAME, env) is None
    assert read_secret(NAME, environ=env) == ENV_VALUE


def test_default_only_when_neither_set() -> None:
    assert read_secret(NAME, default="fallback", environ={}) == "fallback"


def test_error_message_does_not_leak_value(tmp_path: Path) -> None:
    path = _write(tmp_path, "\r\n")
    with pytest.raises(SecretFileError) as excinfo:
        read_secret(NAME, environ={NAME: ENV_VALUE, f"{NAME}_FILE": str(path)})
    assert ENV_VALUE not in str(excinfo.value)


def test_session_secret_from_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _write(tmp_path, "ci-only-0123456789abcdef0123456789abcdef\n")
    monkeypatch.delenv("BONDFOUNDRY_SESSION_SECRET", raising=False)
    monkeypatch.setenv("BONDFOUNDRY_SESSION_SECRET_FILE", str(path))
    token = _serializer().dumps({"k": "v"})
    assert _serializer().loads(token) == {"k": "v"}


def test_session_secret_missing_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BONDFOUNDRY_SESSION_SECRET", "ci-only-0123456789abcdef0123456789abcdef")
    monkeypatch.setenv("BONDFOUNDRY_SESSION_SECRET_FILE", str(tmp_path / "missing"))
    with pytest.raises(SecretFileError):
        _serializer()


def test_oidc_client_secret_from_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _write(tmp_path, FILE_VALUE + "\n")
    monkeypatch.setenv("BONDFOUNDRY_OIDC_ISSUER", "https://idp.example.com")
    monkeypatch.setenv("BONDFOUNDRY_OIDC_CLIENT_ID", "client-id")
    monkeypatch.setenv("BONDFOUNDRY_OIDC_REDIRECT_URI", "https://app.example.com/auth/callback")
    monkeypatch.delenv("BONDFOUNDRY_OIDC_CLIENT_SECRET", raising=False)
    monkeypatch.setenv("BONDFOUNDRY_OIDC_CLIENT_SECRET_FILE", str(path))
    config = load_oidc_config()
    assert config.client_secret == FILE_VALUE
    # The dataclass repr must not print the secret.
    assert FILE_VALUE not in repr(config)
