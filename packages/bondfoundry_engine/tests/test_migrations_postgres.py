"""Alembic migrations apply cleanly and the ORM's enum columns match Postgres.

Runs against ``DATABASE_URL`` when it points at a reachable Postgres (the CI
``test`` job provides one); skipped otherwise. The database is migrated in
place, so point it at a scratch database.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from sqlalchemy import Enum as SAEnum
from sqlalchemy import create_engine, text

ENGINE_DIR = Path(__file__).resolve().parents[1]


def _sync_url() -> str | None:
    url = os.environ.get("DATABASE_URL", "")
    if not url.startswith("postgresql"):
        return None
    return url.replace("postgresql+asyncpg://", "postgresql://")


def _reachable(url: str) -> bool:
    try:
        with create_engine(url).connect() as conn:
            conn.execute(text("select 1"))
        return True
    except Exception:
        return False


URL = _sync_url()
pytestmark = pytest.mark.skipif(
    URL is None or not _reachable(URL), reason="needs DATABASE_URL pointing at Postgres"
)


def test_upgrade_head_and_enum_labels_match_models() -> None:
    from alembic import command
    from alembic.config import Config
    from bondfoundry.models import Base

    cfg = Config(str(ENGINE_DIR / "alembic.ini"))
    command.upgrade(cfg, "head")

    assert URL is not None
    with create_engine(URL).connect() as conn:
        rows = conn.execute(
            text(
                "select t.typname, e.enumlabel from pg_type t join pg_enum e on e.enumtypid = t.oid"
            )
        ).all()
    labels: dict[str, set[str]] = {}
    for typ, label in rows:
        labels.setdefault(typ, set()).add(label)

    problems = []
    for table in Base.metadata.tables.values():
        for col in table.columns:
            if isinstance(col.type, SAEnum) and col.type.name:
                stored = set(col.type.enums)  # what SQLAlchemy will write
                missing = stored - labels.get(col.type.name, set())
                if missing:
                    problems.append(f"{table.name}.{col.name} ({col.type.name}): {sorted(missing)}")
    assert not problems, "ORM enum values missing from Postgres:\n" + "\n".join(problems)


def test_chained_insert_respects_append_only_trigger() -> None:
    """Hashes go in with the INSERT, so the append-only trigger never fires."""
    import asyncio
    from decimal import Decimal

    from bondfoundry.audit.chain import insert_chained, verify_chain
    from bondfoundry.models import Actor, AuditEvent, Tenant
    from bondfoundry.models.actor import ActorKind
    from bondfoundry.models.audit import AuditEventType
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    assert URL is not None
    tenant = "test-chain-pg"

    async def run() -> None:
        engine = create_async_engine(URL.replace("postgresql://", "postgresql+asyncpg://"))
        try:
            async with async_sessionmaker(engine)() as session:
                session.add(Tenant(id=tenant, name="chain test"))
                session.add(Actor(id="test:chain", kind=ActorKind.HUMAN, tenant_id=tenant))
                await session.flush()
                for event_type in (AuditEventType.TOOL_INVOKE, AuditEventType.TOOL_ALLOW):
                    await insert_chained(
                        session,
                        AuditEvent(
                            tenant_id=tenant,
                            actor_id="test:chain",
                            actor_kind="human",
                            tool="price_bond",
                            tier="T0",
                            event_type=event_type,
                            notional_usd=Decimal("1000000"),
                            request_payload={"isin": "XS0000000000", "qty": 1.5},
                        ),
                    )
                # Re-read from the database so the hash is checked against stored values.
                session.expire_all()
                result = await verify_chain(session, tenant)
                assert result.ok, result.to_dict()
                assert result.rows == 2
                await session.rollback()
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_policy_denial_is_audited_even_when_caller_discards_session() -> None:
    """A Deny leaves a committed POLICY_VIOLATION row before the error is raised.

    Tool handlers do not commit on error, so the gate must make the denial
    durable itself. Uses a fresh tenant because audit rows cannot be deleted.
    """
    import asyncio
    import uuid
    from decimal import Decimal

    from bondfoundry.mcp_server.auth import actor_id_var, tenant_id_var
    from bondfoundry.mcp_server.gate import PolicyViolation, enforce
    from bondfoundry.models import AuditEvent, Tenant
    from bondfoundry.models.audit import AuditEventType
    from bondfoundry_policy.config import PolicyConfig
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    assert URL is not None
    run_id = uuid.uuid4().hex[:8]
    tenant = f"test-deny-{run_id}"
    config = PolicyConfig(
        materiality_usd=Decimal("1000000"),
        require_rationale_above_usd=Decimal("250000"),
        llm_blocked_tools=frozenset(),
    )

    async def run() -> None:
        engine = create_async_engine(URL.replace("postgresql://", "postgresql+asyncpg://"))
        Session = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with Session() as session:
                session.add(Tenant(id=tenant, name="deny test"))
                await session.commit()
            actor_id_var.set(f"llm:test-agent-{run_id}")
            tenant_id_var.set(tenant)
            async with Session() as session:
                with pytest.raises(PolicyViolation):
                    await enforce(session, tool="delete_instrument", config=config)
                await session.rollback()  # what a failing handler's scope does
            async with Session() as session:
                rows = (
                    (
                        await session.execute(
                            select(AuditEvent).where(AuditEvent.tenant_id == tenant)
                        )
                    )
                    .scalars()
                    .all()
                )
            assert [r.event_type for r in rows] == [AuditEventType.POLICY_VIOLATION]
            assert rows[0].tool == "delete_instrument"
            assert rows[0].row_hash is not None
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_argument_guard_refusal_is_a_committed_chained_row() -> None:
    """A schema-violating governed call leaves one chained SCHEMA_VIOLATION row (#2)."""
    import asyncio
    import json
    import uuid

    from bondfoundry.mcp_server.argument_guard import guard_call
    from bondfoundry.mcp_server.auth import actor_id_var, tenant_id_var
    from bondfoundry.models import AuditEvent, Tenant
    from bondfoundry.models.audit import AuditEventType
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    assert URL is not None
    run_id = uuid.uuid4().hex[:8]
    tenant = f"test-guard-{run_id}"

    async def run() -> None:
        engine = create_async_engine(URL.replace("postgresql://", "postgresql+asyncpg://"))
        Session = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with Session() as session:
                session.add(Tenant(id=tenant, name="guard test"))
                await session.commit()
            actor_id_var.set(f"llm:test-agent-{run_id}")
            tenant_id_var.set(tenant)
            refusal = await guard_call(
                "delete_instrument", {"isin": "short", "rationale": "cleanup"}, Session
            )
            assert refusal is not None and refusal.isError
            envelope = json.loads(refusal.content[0].text)
            assert envelope["policy_violation"]["reason"] == "SCHEMA_VIOLATION"
            async with Session() as session:
                rows = (
                    (
                        await session.execute(
                            select(AuditEvent).where(AuditEvent.tenant_id == tenant)
                        )
                    )
                    .scalars()
                    .all()
                )
            assert [r.event_type for r in rows] == [AuditEventType.SCHEMA_VIOLATION]
            assert rows[0].tool == "delete_instrument"
            assert rows[0].row_hash is not None
        finally:
            await engine.dispose()

    asyncio.run(run())
