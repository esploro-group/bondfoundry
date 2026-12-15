"""Pytest configuration and shared fixtures."""

import os

import pytest


# Check if integration services are available
def is_postgres_available() -> bool:
    """Check if PostgreSQL is available."""
    try:
        import psycopg2

        conn = psycopg2.connect(
            host=os.getenv("POSTGRES_HOST", "localhost"),
            port=int(os.getenv("POSTGRES_PORT", "5432")),
            database=os.getenv("POSTGRES_DB", "bondfoundry"),
            user=os.getenv("POSTGRES_USER", "postgres"),
            password=os.getenv("POSTGRES_PASSWORD", "postgres"),
            connect_timeout=2,
        )
        conn.close()
        return True
    except Exception:
        return False


def is_redis_available() -> bool:
    """Check if Redis is available."""
    try:
        import redis

        r = redis.Redis(
            host=os.getenv("REDIS_HOST", "localhost"),
            port=int(os.getenv("REDIS_PORT", "6379")),
            socket_timeout=2,
        )
        r.ping()
        return True
    except Exception:
        return False


def is_api_available() -> bool:
    """Check if the API server is running."""
    try:
        import httpx

        response = httpx.get(
            f"http://{os.getenv('API_HOST', 'localhost')}:{os.getenv('API_PORT', '8000')}/health",
            timeout=2,
        )
        return response.status_code == 200
    except Exception:
        return False


# Register markers
def pytest_configure(config):
    """Register custom markers."""
    config.addinivalue_line("markers", "no_db: API test that needs no database")
    config.addinivalue_line(
        "markers", "integration: marks tests as integration tests (require running services)"
    )
    config.addinivalue_line("markers", "requires_postgres: marks tests that require PostgreSQL")
    config.addinivalue_line(
        "markers",
        "uses_database_url: test runs against DATABASE_URL and skips itself when unreachable",
    )
    config.addinivalue_line("markers", "requires_redis: marks tests that require Redis")
    config.addinivalue_line("markers", "requires_api: marks tests that require the API server")


# Auto-skip integration tests when services unavailable
def pytest_collection_modifyitems(config, items):
    """Skip integration tests if services are not available."""
    postgres_available = None
    redis_available = None
    api_available = None

    for item in items:
        # Check for API integration tests (in tests/api/). Tests marked
        # uses_database_url connect via DATABASE_URL (as CI provides) and
        # skip themselves, so the POSTGRES_* probe does not apply to them.
        if (
            "tests/api" in str(item.fspath)
            and not item.get_closest_marker("uses_database_url")
            and not item.get_closest_marker("no_db")
        ):
            if postgres_available is None:
                postgres_available = is_postgres_available()
            if not postgres_available:
                item.add_marker(
                    pytest.mark.skip(
                        reason="PostgreSQL not available (start with docker-compose up)"
                    )
                )

        # Check for smoke tests that require running services
        if "test_smoke" in str(item.fspath):
            if "redis" in item.name:
                if redis_available is None:
                    redis_available = is_redis_available()
                if not redis_available:
                    item.add_marker(pytest.mark.skip(reason="Redis not available"))
            elif "postgres" in item.name:
                if postgres_available is None:
                    postgres_available = is_postgres_available()
                if not postgres_available:
                    item.add_marker(pytest.mark.skip(reason="PostgreSQL not available"))
            elif "api" in item.name:
                if api_available is None:
                    api_available = is_api_available()
                if not api_available:
                    item.add_marker(
                        pytest.mark.skip(
                            reason="API server not available (start with docker-compose up)"
                        )
                    )

        # Check explicit markers
        if item.get_closest_marker("requires_postgres"):
            if postgres_available is None:
                postgres_available = is_postgres_available()
            if not postgres_available:
                item.add_marker(pytest.mark.skip(reason="PostgreSQL not available"))

        if item.get_closest_marker("requires_redis"):
            if redis_available is None:
                redis_available = is_redis_available()
            if not redis_available:
                item.add_marker(pytest.mark.skip(reason="Redis not available"))

        if item.get_closest_marker("requires_api"):
            if api_available is None:
                api_available = is_api_available()
            if not api_available:
                item.add_marker(pytest.mark.skip(reason="API server not available"))
