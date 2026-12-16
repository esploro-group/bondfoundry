"""Agent version reporting."""

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient


async def test_healthz_reports_package_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BONDFOUNDRY_AGENT_DB_PATH", str(tmp_path / "agent.db"))
    policy = Path(__file__).resolve().parents[3] / "config" / "policy.yaml"
    monkeypatch.setenv("BONDFOUNDRY_AGENT_POLICY_FILE", str(policy))
    from bondfoundry_agent import main

    monkeypatch.setattr(main, "__version__", "8.7.6")
    app = main.create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/healthz")
    assert response.status_code == 200, response.text
    assert response.json()["version"] == "8.7.6"
