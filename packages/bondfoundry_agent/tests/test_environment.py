"""Deployment environment validation."""

import pytest
from bondfoundry_agent.config import AgentSettings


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
    monkeypatch.delenv("BONDFOUNDRY_AGENT_ENVIRONMENT", raising=False)
    if raw is None:
        monkeypatch.delenv("BONDFOUNDRY_ENV", raising=False)
    else:
        monkeypatch.setenv("BONDFOUNDRY_ENV", raw)
    assert AgentSettings(_env_file=None).environment == expected


@pytest.mark.parametrize("raw", ["prd", "Prod ", "prod ", "DEV", "", " "])
def test_invalid_environment(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("BONDFOUNDRY_ENV", raw)
    with pytest.raises(ValueError, match="BONDFOUNDRY_ENV"):
        AgentSettings(_env_file=None)
