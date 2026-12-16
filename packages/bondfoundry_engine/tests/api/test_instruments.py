"""Integration tests for instrument API endpoints."""

from uuid import uuid4

import pytest
from bondfoundry.database import database
from bondfoundry.main import app
from httpx import ASGITransport, AsyncClient


class TestInstrumentAPI:
    """Test instrument API endpoints."""

    @pytest.fixture
    async def client(self):
        """Create test client."""
        transport = ASGITransport(app=app)
        headers = {"X-Actor-Id": "human:demo-user"}
        try:
            async with AsyncClient(
                transport=transport, base_url="http://test", headers=headers
            ) as client:
                yield client
        finally:
            # Pooled asyncpg connections belong to this test's event loop.
            await database.close()

    @pytest.fixture
    def sample_instrument(self):
        """Sample instrument data."""
        return {
            "isin": "US" + uuid4().hex[:10].upper(),
            "issuer": "US Treasury",
            "currency": "USD",
            "coupon": 2.5,
            "frequency": "semiannual",
            "day_count": "ACT/ACT",
            "issue_date": "2022-01-15",
            "maturity_date": "2025-01-15",
            "face_value": 100,
            "calendar": "US",
        }

    async def test_create_instrument(self, client: AsyncClient, sample_instrument):
        """Test creating an instrument."""
        response = await client.post("/api/v1/instruments/", json=sample_instrument)

        assert response.status_code == 201
        data = response.json()
        assert data["isin"] == sample_instrument["isin"]
        assert data["issuer"] == sample_instrument["issuer"]
        assert data["currency"] == sample_instrument["currency"]
        assert "id" in data
        assert "created_at" in data

    async def test_create_duplicate_instrument(self, client: AsyncClient, sample_instrument):
        """Test creating duplicate instrument returns conflict."""
        # Create first instrument
        response1 = await client.post("/api/v1/instruments/", json=sample_instrument)
        assert response1.status_code == 201

        # Try to create duplicate
        response2 = await client.post("/api/v1/instruments/", json=sample_instrument)
        assert response2.status_code == 409
        assert "already exists" in response2.json()["detail"]

    async def test_get_instrument(self, client: AsyncClient, sample_instrument):
        """Test getting an instrument by ISIN."""
        # Create instrument first
        create_response = await client.post("/api/v1/instruments/", json=sample_instrument)
        assert create_response.status_code == 201

        # Get instrument
        isin = sample_instrument["isin"]
        response = await client.get(f"/api/v1/instruments/{isin}")

        assert response.status_code == 200
        data = response.json()
        assert data["isin"] == isin
        assert data["issuer"] == sample_instrument["issuer"]

    async def test_get_nonexistent_instrument(self, client: AsyncClient):
        """Test getting non-existent instrument returns 404."""
        response = await client.get("/api/v1/instruments/NONEXISTENT123")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"]

    async def test_list_instruments(self, client: AsyncClient, sample_instrument):
        """Test listing instruments with pagination."""
        # Create instrument first
        create_response = await client.post("/api/v1/instruments/", json=sample_instrument)
        assert create_response.status_code == 201

        # List instruments
        response = await client.get("/api/v1/instruments/")

        assert response.status_code == 200
        data = response.json()
        assert "items" in data
        assert "total" in data
        assert "limit" in data
        assert "offset" in data
        assert len(data["items"]) >= 1

        # Check first item structure
        first_item = data["items"][0]
        assert "isin" in first_item
        assert "issuer" in first_item
        assert "currency" in first_item

    async def test_update_instrument(self, client: AsyncClient, sample_instrument):
        """Test updating an instrument."""
        # Create instrument first
        create_response = await client.post("/api/v1/instruments/", json=sample_instrument)
        assert create_response.status_code == 201

        # Update instrument
        isin = sample_instrument["isin"]
        update_data = {"issuer": "Updated Issuer", "coupon": 3.0}
        response = await client.put(f"/api/v1/instruments/{isin}", json=update_data)

        assert response.status_code == 200
        data = response.json()
        assert data["issuer"] == "Updated Issuer"
        assert data["coupon"] == "3.000000"  # Decimal column, scale 6, serialised as string
        # Other fields should remain unchanged
        assert data["currency"] == sample_instrument["currency"]

    async def test_delete_instrument(self, client: AsyncClient, sample_instrument):
        """Test deleting an instrument."""
        # Create instrument first
        create_response = await client.post("/api/v1/instruments/", json=sample_instrument)
        assert create_response.status_code == 201

        # Delete instrument
        isin = sample_instrument["isin"]
        response = await client.delete(f"/api/v1/instruments/{isin}")
        assert response.status_code == 204

        # Verify it's gone
        get_response = await client.get(f"/api/v1/instruments/{isin}")
        assert get_response.status_code == 404

    async def test_search_instruments(self, client: AsyncClient, sample_instrument):
        """Test searching instruments."""
        # Create instrument first
        create_response = await client.post("/api/v1/instruments/", json=sample_instrument)
        assert create_response.status_code == 201

        # Search by issuer
        response = await client.get("/api/v1/instruments/search/Treasury")

        assert response.status_code == 200
        data = response.json()
        assert len(data) >= 1
        assert any(item["issuer"] == "US Treasury" for item in data)

    async def test_bulk_upload(self, client: AsyncClient):
        """Test bulk uploading instruments."""
        instruments = [
            {
                "isin": "US" + uuid4().hex[:10].upper(),
                "issuer": "US Treasury",
                "currency": "USD",
                "coupon": 2.5,
                "frequency": "semiannual",
                "day_count": "ACT/ACT",
                "issue_date": "2022-01-15",
                "maturity_date": "2025-01-15",
            },
            {
                "isin": "DE" + uuid4().hex[:10].upper(),
                "issuer": "Federal Republic of Germany",
                "currency": "EUR",
                "coupon": 0.0,
                "frequency": "annual",
                "day_count": "ACT/ACT",
                "issue_date": "2019-03-08",
                "maturity_date": "2029-03-11",
            },
        ]

        upload_data = {"instruments": instruments, "overwrite_existing": False}

        response = await client.post("/api/v1/instruments/bulk", json=upload_data)

        assert response.status_code == 201
        data = response.json()
        assert data["created"] == 2
        assert data["updated"] == 0
        assert len(data["errors"]) == 0
        assert data["total"] == 2

    async def test_invalid_instrument_data(self, client: AsyncClient):
        """Test creating instrument with invalid data."""
        invalid_data = {
            "isin": "TOOLONG123456",  # ISIN too long
            "issuer": "",  # Empty issuer
            "currency": "INVALID",  # Invalid currency code
            "coupon": -1,  # Negative coupon
            "frequency": "invalid_frequency",
            "day_count": "invalid_daycount",
            "issue_date": "invalid-date",
            "maturity_date": "2025-01-15",
        }

        response = await client.post("/api/v1/instruments/", json=invalid_data)
        assert response.status_code == 422

        # Check that validation errors are returned
        error_data = response.json()
        assert "detail" in error_data
