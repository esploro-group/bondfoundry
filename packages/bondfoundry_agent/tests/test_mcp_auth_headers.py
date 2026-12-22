"""The agent authenticates to the governed engine MCP server when configured."""

import pytest
from bondfoundry_agent.agent.loop import build_options
from bondfoundry_agent.config import AgentSettings
from bondfoundry_agent.mcp_client import engine_mcp_headers


def test_headers_without_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BONDFOUNDRY_MCP_AUTH_TOKEN", raising=False)
    assert engine_mcp_headers("llm:agent", "demo") == {
        "X-Actor-Id": "llm:agent",
        "X-Tenant-Id": "demo",
    }


def test_headers_with_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BONDFOUNDRY_MCP_AUTH_TOKEN", " tok-123 ")
    headers = engine_mcp_headers("llm:agent", "demo")
    assert headers["Authorization"] == "Bearer tok-123"
    assert headers["X-Actor-Id"] == "llm:agent"


def test_agent_sdk_server_config_carries_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BONDFOUNDRY_MCP_AUTH_TOKEN", "tok-123")
    options = build_options(
        settings=AgentSettings(_env_file=None),
        system_prompt="x",
        llm_actor_id="llm:agent",
        tenant_id="demo",
    )
    server = options.mcp_servers["bondfoundry"]  # type: ignore[index]
    assert server["headers"]["Authorization"] == "Bearer tok-123"
