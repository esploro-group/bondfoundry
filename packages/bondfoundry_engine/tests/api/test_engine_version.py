"""Engine version reporting."""

import pytest
from bondfoundry import main
from httpx import ASGITransport, AsyncClient


@pytest.mark.no_db
async def test_root_reports_package_version(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "__version__", "9.8.7")
    app = main.create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/", headers={"X-Actor-Id": "human:test"})
    assert response.status_code == 200, response.text
    assert response.json()["version"] == "9.8.7"
