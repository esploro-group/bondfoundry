"""A human actor's tenant comes from the IdP or the database, never the client (#61).

Runs against the scratch database DATABASE_URL names (CI provides one),
migrated in place. Without DATABASE_URL these write tenant rows, so they
skip rather than touch the local POSTGRES_* fallback database.
"""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import AsyncIterator, Iterator

import pytest
from bondfoundry_authlib.oidc import OIDCSession
from bondfoundry_authlib.sessions import SESSION_COOKIE_NAME, encode_session
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"), reason="needs DATABASE_URL pointing at a scratch Postgres"
)

# Any route that takes ActorDep will do; this one is a read with no side effects.
PROBE = "/api/v1/instruments/search/no-such-issuer"


@pytest.fixture
def tenants() -> tuple[str, str]:
    """Two fresh tenant ids per test, so reruns never collide."""
    suffix = uuid.uuid4().hex[:8]
    return f"fund-a-{suffix}", f"fund-b-{suffix}"


@pytest.fixture
async def db(
    migrated_api_url: str, tenants: tuple[str, str]
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    from bondfoundry.models import Tenant

    engine = create_async_engine(migrated_api_url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        for tid in tenants:
            session.add(Tenant(id=tid, name=tid))
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def client(db: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncClient]:
    from bondfoundry.database import get_db_session
    from bondfoundry.main import app

    async def _session() -> AsyncIterator[AsyncSession]:
        async with db() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db_session] = _session
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
    finally:
        app.dependency_overrides.pop(get_db_session, None)


@pytest.fixture(autouse=True)
def _auth_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("BONDFOUNDRY_AUTH_BACKEND", "header-trust")
    monkeypatch.setenv("BONDFOUNDRY_ENV", "prod")
    monkeypatch.setenv(
        "BONDFOUNDRY_SESSION_SECRET", "test-only-secret-0123456789abcdef0123456789abcdef"
    )
    monkeypatch.delenv("BONDFOUNDRY_HUMAN_DEFAULT_TENANT", raising=False)
    yield


async def _actor_tenant(db: async_sessionmaker[AsyncSession], actor_id: str) -> str | None:
    from bondfoundry.models import Actor

    async with db() as session:
        row = (
            await session.execute(select(Actor).where(Actor.id == actor_id))
        ).scalar_one_or_none()
        return row.tenant_id if row else None


async def _add_actor(db: async_sessionmaker[AsyncSession], actor_id: str, tenant_id: str) -> None:
    from bondfoundry.models import Actor, ActorKind

    async with db() as session, session.begin():
        session.add(Actor(id=actor_id, kind=ActorKind.HUMAN, tenant_id=tenant_id))


def _session_cookie(actor_id: str, tenant_id: str | None) -> dict[str, str]:
    now = time.time()
    session = OIDCSession(
        actor_id=actor_id,
        display_name="Test User",
        issued_at=now,
        expires_at=now + 3600,
        raw_claims={"sub": actor_id.rsplit(":", 1)[-1]},
        tenant_id=tenant_id,
    )
    return {SESSION_COOKIE_NAME: encode_session(session)}


def _human() -> str:
    return f"human:oidc:{uuid.uuid4().hex[:12]}"


# --- unknown humans are not provisioned into a client-chosen tenant ----------


async def test_unknown_human_with_client_chosen_tenant_is_refused(
    client: AsyncClient, db: async_sessionmaker[AsyncSession], tenants: tuple[str, str]
) -> None:
    actor = _human()
    r = await client.get(PROBE, headers={"X-Actor-Id": actor, "X-Tenant-Id": tenants[1]})
    assert r.status_code == 403
    assert await _actor_tenant(db, actor) is None


async def test_unknown_human_without_any_tenant_source_is_refused(
    client: AsyncClient, db: async_sessionmaker[AsyncSession]
) -> None:
    actor = _human()
    r = await client.get(PROBE, headers={"X-Actor-Id": actor})
    assert r.status_code == 403
    assert await _actor_tenant(db, actor) is None


# --- tenant from the verified OIDC claim -------------------------------------


async def test_claim_tenant_provisions_unknown_human(
    client: AsyncClient, db: async_sessionmaker[AsyncSession], tenants: tuple[str, str]
) -> None:
    actor = _human()
    client.cookies.update(_session_cookie(actor, tenants[0]))
    r = await client.get(PROBE)
    assert r.status_code == 200, r.text
    assert await _actor_tenant(db, actor) == tenants[0]


async def test_claim_tenant_with_matching_header_is_allowed(
    client: AsyncClient, db: async_sessionmaker[AsyncSession], tenants: tuple[str, str]
) -> None:
    actor = _human()
    client.cookies.update(_session_cookie(actor, tenants[0]))
    r = await client.get(PROBE, headers={"X-Tenant-Id": tenants[0]})
    assert r.status_code == 200, r.text


async def test_claim_tenant_with_mismatching_header_is_403(
    client: AsyncClient, db: async_sessionmaker[AsyncSession], tenants: tuple[str, str]
) -> None:
    actor = _human()
    client.cookies.update(_session_cookie(actor, tenants[0]))
    r = await client.get(PROBE, headers={"X-Tenant-Id": tenants[1]})
    assert r.status_code == 403
    assert await _actor_tenant(db, actor) is None


async def test_claim_tenant_disagreeing_with_existing_row_is_403(
    client: AsyncClient, db: async_sessionmaker[AsyncSession], tenants: tuple[str, str]
) -> None:
    actor = _human()
    await _add_actor(db, actor, tenants[0])
    client.cookies.update(_session_cookie(actor, tenants[1]))
    r = await client.get(PROBE)
    assert r.status_code == 403
    assert await _actor_tenant(db, actor) == tenants[0]


async def test_claim_naming_unknown_tenant_is_403(
    client: AsyncClient, db: async_sessionmaker[AsyncSession]
) -> None:
    actor = _human()
    client.cookies.update(_session_cookie(actor, f"no-such-{uuid.uuid4().hex[:8]}"))
    r = await client.get(PROBE)
    assert r.status_code == 403
    assert await _actor_tenant(db, actor) is None


# --- tenant from an existing actor row ---------------------------------------


async def test_existing_human_uses_row_tenant(
    client: AsyncClient, db: async_sessionmaker[AsyncSession], tenants: tuple[str, str]
) -> None:
    actor = _human()
    await _add_actor(db, actor, tenants[0])
    r = await client.get(PROBE, headers={"X-Actor-Id": actor})
    assert r.status_code == 200, r.text
    r = await client.get(PROBE, headers={"X-Actor-Id": actor, "X-Tenant-Id": tenants[0]})
    assert r.status_code == 200, r.text


async def test_existing_human_with_mismatching_header_is_403(
    client: AsyncClient, db: async_sessionmaker[AsyncSession], tenants: tuple[str, str]
) -> None:
    actor = _human()
    await _add_actor(db, actor, tenants[0])
    r = await client.get(PROBE, headers={"X-Actor-Id": actor, "X-Tenant-Id": tenants[1]})
    assert r.status_code == 403


# --- single-tenant default ---------------------------------------------------


async def test_default_tenant_provisions_unknown_human(
    client: AsyncClient,
    db: async_sessionmaker[AsyncSession],
    tenants: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BONDFOUNDRY_HUMAN_DEFAULT_TENANT", tenants[0])
    actor = _human()
    r = await client.get(PROBE, headers={"X-Actor-Id": actor, "X-Tenant-Id": tenants[1]})
    assert r.status_code == 403
    assert await _actor_tenant(db, actor) is None

    r = await client.get(PROBE, headers={"X-Actor-Id": actor})
    assert r.status_code == 200, r.text
    assert await _actor_tenant(db, actor) == tenants[0]


# --- machine actors are unchanged --------------------------------------------


@pytest.mark.parametrize("kind", ["llm", "engine"])
async def test_machine_actor_is_still_auto_provisioned_from_header(
    client: AsyncClient,
    db: async_sessionmaker[AsyncSession],
    tenants: tuple[str, str],
    kind: str,
) -> None:
    actor = f"{kind}:{uuid.uuid4().hex[:12]}"
    r = await client.get(PROBE, headers={"X-Actor-Id": actor, "X-Tenant-Id": tenants[1]})
    assert r.status_code == 200, r.text
    assert await _actor_tenant(db, actor) == tenants[1]

    r = await client.get(PROBE, headers={"X-Actor-Id": actor, "X-Tenant-Id": tenants[0]})
    assert r.status_code == 403
