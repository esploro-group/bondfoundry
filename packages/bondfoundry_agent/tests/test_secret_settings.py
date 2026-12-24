"""ANTHROPIC_API_KEY as SecretStr, readable from ANTHROPIC_API_KEY_FILE (#60).

The key below is an obviously fake, test-only string.
"""

from pathlib import Path

import pytest
from bondfoundry_agent.agent.loop import build_options
from bondfoundry_agent.config import AgentSettings
from bondfoundry_authlib.secret_files import SecretFileError

FAKE_KEY = "fake-anthropic-key-for-tests-only"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY_FILE", raising=False)


def test_api_key_from_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "anthropic"
    path.write_text(FAKE_KEY + "\n")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-env-key-loses")
    monkeypatch.setenv("ANTHROPIC_API_KEY_FILE", str(path))
    settings = AgentSettings(_env_file=None)
    assert settings.anthropic_api_key is not None
    assert settings.anthropic_api_key.get_secret_value() == FAKE_KEY
    assert FAKE_KEY not in repr(settings)
    assert FAKE_KEY not in settings.model_dump_json()

    options = build_options(
        settings=settings, system_prompt="p", llm_actor_id="llm:test", tenant_id="demo"
    )
    assert options.env == {"ANTHROPIC_API_KEY": FAKE_KEY}


def test_api_key_missing_file_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY_FILE", str(tmp_path / "missing"))
    with pytest.raises(SecretFileError):
        AgentSettings(_env_file=None)


def test_no_api_key_leaves_sdk_env_alone() -> None:
    settings = AgentSettings(_env_file=None)
    options = build_options(
        settings=settings, system_prompt="p", llm_actor_id="llm:test", tenant_id="demo"
    )
    assert options.env == {}
