"""Pytest configuration and shared fixtures."""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import URL, create_engine, text
from sqlalchemy.pool import NullPool


def _local_postgres_url() -> str:
    return URL.create(
        "postgresql",
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        database=os.getenv("POSTGRES_DB", "bondfoundry"),
        username=os.getenv("POSTGRES_USER", "postgres"),
        password=os.getenv("POSTGRES_PASSWORD", "postgres"),
    ).render_as_string(hide_password=False)


def is_postgres_available(url: str | None = None) -> bool:
    """Check PostgreSQL using the sync driver, including for async app URLs."""
    try:
        if url is None:
            url = _local_postgres_url()
        url = url.replace("postgresql+asyncpg://", "postgresql://", 1)
        if not url.startswith("postgresql://"):
            return False
        engine = create_engine(url, connect_args={"connect_timeout": 2}, poolclass=NullPool)
        with engine.connect() as conn:
            conn.execute(text("select 1"))
        return True
    except Exception:
        return False


def api_database_action(url: str | None, reachable: bool) -> str:
    if reachable:
        return "run"
    return "fail" if url is not None else "skip"


def require_api_database_url() -> str:
    url = os.getenv("DATABASE_URL")
    action = api_database_action(url, is_postgres_available(url))
    if action == "fail":
        pytest.fail("DATABASE_URL is unreachable for API tests", pytrace=False)
    if action == "skip":
        pytest.skip("PostgreSQL not available (start with docker-compose up)")
    return url if url is not None else _local_postgres_url()


@pytest.fixture(scope="session")
def api_database_url() -> str:
    return require_api_database_url()


@pytest.fixture(autouse=True)
def _require_database(request: pytest.FixtureRequest) -> None:
    api_dir = Path(__file__).parent / "api"
    if api_dir in request.path.parents and not request.node.get_closest_marker("no_db"):
        request.getfixturevalue("migrated_api_url")


@pytest.fixture(scope="module")
def migrated_api_url(api_database_url: str) -> Iterator[str]:
    """Migrate the scratch database DATABASE_URL names, as CI provides.

    The local POSTGRES_* fallback may point at a developer's real database,
    so it is never migrated here; that path keeps its previous behaviour.
    """
    from bondfoundry.config import get_settings
    from pydantic import SecretStr

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(get_settings(), "database_url", SecretStr(api_database_url))
        if os.getenv("DATABASE_URL"):
            from alembic import command
            from alembic.config import Config

            engine_dir = Path(__file__).resolve().parents[1]
            command.upgrade(Config(str(engine_dir / "alembic.ini")), "head")
        yield api_database_url.replace("postgresql://", "postgresql+asyncpg://", 1)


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
    config.addinivalue_line("markers", "requires_redis: marks tests that require Redis")
    config.addinivalue_line("markers", "requires_api: marks tests that require the API server")


# Auto-skip integration tests when services unavailable
def pytest_collection_modifyitems(config, items):
    """Skip integration tests if services are not available."""
    postgres_available = None
    redis_available = None
    api_available = None

    for item in items:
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
