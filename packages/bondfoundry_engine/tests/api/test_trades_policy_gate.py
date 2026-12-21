"""The REST trade routes run every trade through the same policy gate as the MCP tools.

``POST /api/v1/trades/``, ``/trades/bulk`` and ``/trades/upload-csv`` must hold
above-materiality trades for approval instead of booking them, deny what the
gate denies, write the gate's audit row and count every bulk or CSV row toward
the session-aggregate ledger.

Runs against the scratch database DATABASE_URL names (CI provides one),
migrated in place; skipped without it.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import pytest
from bondfoundry_policy import PolicyConfig, SessionAggregateLedger
from bondfoundry_policy.thresholds import InMemoryLedgerStore
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL"), reason="needs DATABASE_URL pointing at a scratch Postgres"
)

MATERIALITY = Decimal("1000000")
RATIONALE_ABOVE = Decimal("250000")


@dataclass(frozen=True)
class Desk:
    tenant: str
    portfolio: str
    isin: str
    human: str
    agent: str


def _config(llm_blocked: frozenset[str] = frozenset()) -> PolicyConfig:
    return PolicyConfig(
        materiality_usd=MATERIALITY,
        require_rationale_above_usd=RATIONALE_ABOVE,
        llm_blocked_tools=llm_blocked,
    )


@pytest.fixture
def desk() -> Desk:
    suffix = uuid.uuid4().hex[:10]
    return Desk(
        tenant=f"gate-{suffix}",
        portfolio=f"gate-{suffix}:rates",
        isin=f"XS{suffix.upper()}",
        human=f"human:trader-{suffix}",
        agent=f"llm:agent-{suffix}",
    )


@pytest.fixture
async def db(migrated_api_url: str, desk: Desk) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    from bondfoundry.models import (
        Actor,
        ActorKind,
        ActorPortfolioAccess,
        Instrument,
        Portfolio,
        PortfolioRole,
        Tenant,
    )
    from bondfoundry.models.instrument import CouponFrequency, DayCountConvention

    engine = create_async_engine(migrated_api_url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        session.add(Tenant(id=desk.tenant, name=desk.tenant))
        await session.flush()
        session.add(
            Portfolio(id=desk.portfolio, tenant_id=desk.tenant, name="Rates", base_ccy="USD")
        )
        session.add(Actor(id=desk.human, kind=ActorKind.HUMAN, tenant_id=desk.tenant))
        session.add(Actor(id=desk.agent, kind=ActorKind.LLM, tenant_id=desk.tenant))
        session.add(
            Instrument(
                isin=desk.isin,
                issuer="Gate Test Treasury",
                currency="USD",
                coupon=Decimal("4.0"),
                frequency=CouponFrequency.SEMIANNUAL,
                day_count=DayCountConvention.ACT_ACT,
                issue_date=date(2024, 1, 15),
                maturity_date=date(2034, 1, 15),
                face_value=Decimal("100"),
            )
        )
        await session.flush()
        for actor_id in (desk.human, desk.agent):
            session.add(
                ActorPortfolioAccess(
                    actor_id=actor_id, portfolio_id=desk.portfolio, role=PortfolioRole.TRADER
                )
            )
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
def config() -> Iterator[list[PolicyConfig]]:
    """Mutable holder so a test can swap the policy before calling the API."""
    yield [_config()]


@pytest.fixture
async def client(
    db: async_sessionmaker[AsyncSession],
    config: list[PolicyConfig],
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[AsyncClient]:
    from bondfoundry.api.routers.trades import get_policy_config
    from bondfoundry.database import get_db_session
    from bondfoundry.main import app
    from bondfoundry.mcp_server import gate

    monkeypatch.setenv("BONDFOUNDRY_AUTH_BACKEND", "header-trust")
    monkeypatch.setenv("BONDFOUNDRY_ENV", "prod")
    monkeypatch.setenv(
        "BONDFOUNDRY_SESSION_SECRET", "test-only-secret-0123456789abcdef0123456789abcdef"
    )
    # A fresh ledger per test, as in a freshly started process.
    ledger = SessionAggregateLedger(store=InMemoryLedgerStore())
    monkeypatch.setattr(gate, "default_ledger", lambda: ledger)

    async def _session() -> AsyncIterator[AsyncSession]:
        async with db() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db_session] = _session
    app.dependency_overrides[get_policy_config] = lambda: config[0]
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            yield c
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_policy_config, None)


def _headers(desk: Desk, actor_id: str) -> dict[str, str]:
    return {"X-Actor-Id": actor_id, "X-Tenant-Id": desk.tenant}


def _trade(desk: Desk, quantity: str, price: str = "100", **extra: str) -> dict[str, str]:
    return {
        "portfolio_id": desk.portfolio,
        "isin": desk.isin,
        "trade_date": "2026-01-15",
        "settle_date": "2026-01-16",
        "side": "BUY",
        "quantity": quantity,
        "price": price,
        "currency": "USD",
        **extra,
    }


async def _trade_count(db: async_sessionmaker[AsyncSession], desk: Desk) -> int:
    from bondfoundry.models import Trade

    async with db() as session:
        rows = (
            (await session.execute(select(Trade).where(Trade.portfolio_id == desk.portfolio)))
            .scalars()
            .all()
        )
        return len(rows)


async def _audit(db: async_sessionmaker[AsyncSession], desk: Desk) -> list[tuple[str, str, str]]:
    """(event_type, tool, actor_id) for every audit row in the desk's tenant, in order."""
    from bondfoundry.models import AuditEvent

    async with db() as session:
        rows = (
            (
                await session.execute(
                    select(AuditEvent)
                    .where(AuditEvent.tenant_id == desk.tenant)
                    .order_by(AuditEvent.id)
                )
            )
            .scalars()
            .all()
        )
        return [(r.event_type.value, r.tool, r.actor_id) for r in rows]


async def test_small_trade_still_books_and_is_audited(
    client: AsyncClient, db: async_sessionmaker[AsyncSession], desk: Desk
) -> None:
    resp = await client.post(
        "/api/v1/trades/", json=_trade(desk, "100000"), headers=_headers(desk, desk.human)
    )
    assert resp.status_code == 201, resp.text
    assert Decimal(str(resp.json()["quantity"])) == Decimal("100000")
    assert await _trade_count(db, desk) == 1
    assert await _audit(db, desk) == [
        ("TOOL_INVOKE", "create_trade", desk.human),
        ("TOOL_ALLOW", "create_trade", desk.human),
    ]


async def test_agent_over_materiality_is_held_not_booked(
    client: AsyncClient, db: async_sessionmaker[AsyncSession], desk: Desk
) -> None:
    resp = await client.post(
        "/api/v1/trades/",
        json=_trade(desk, "1000000000000"),
        headers=_headers(desk, desk.agent),
    )
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["status"] == "pending_approval"
    assert body["reason"] == "MATERIALITY_OVER_THRESHOLD"
    assert body["approval_id"]
    assert body["envelope"]["approval_id"] == body["approval_id"]
    assert body["envelope"]["sig"].startswith("v1:")
    assert await _trade_count(db, desk) == 0

    from bondfoundry.models import AuditEvent

    async with db() as session:
        row = (
            await session.execute(select(AuditEvent).where(AuditEvent.tenant_id == desk.tenant))
        ).scalar_one()
    assert row.event_type.value == "APPROVAL_REQUESTED"
    assert row.approval_id == body["approval_id"]
    assert row.notional_usd == Decimal("1000000000000")
    assert row.row_hash is not None


async def test_human_over_materiality_without_rationale_is_denied(
    client: AsyncClient, db: async_sessionmaker[AsyncSession], desk: Desk
) -> None:
    resp = await client.post(
        "/api/v1/trades/",
        json=_trade(desk, "1000000000000"),
        headers=_headers(desk, desk.human),
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"]["policy_violation"]["reason"] == "MISSING_RATIONALE"
    assert await _trade_count(db, desk) == 0
    assert await _audit(db, desk) == [("POLICY_VIOLATION", "create_trade", desk.human)]


async def test_human_with_rationale_books_and_rationale_is_audited(
    client: AsyncClient, db: async_sessionmaker[AsyncSession], desk: Desk
) -> None:
    resp = await client.post(
        "/api/v1/trades/",
        json=_trade(desk, "2000000", rationale="Approved rebalance into the 10y"),
        headers=_headers(desk, desk.human),
    )
    assert resp.status_code == 201, resp.text
    assert await _trade_count(db, desk) == 1

    from bondfoundry.models import AuditEvent

    async with db() as session:
        invoke = (
            await session.execute(
                select(AuditEvent)
                .where(AuditEvent.tenant_id == desk.tenant)
                .order_by(AuditEvent.id)
                .limit(1)
            )
        ).scalar_one()
    assert invoke.rationale == "Approved rebalance into the 10y"


async def test_agent_blocked_by_llm_blocked_tools_is_denied(
    client: AsyncClient,
    db: async_sessionmaker[AsyncSession],
    desk: Desk,
    config: list[PolicyConfig],
) -> None:
    config[0] = _config(llm_blocked=frozenset({"create_trade", "upload_trades_csv"}))
    single = await client.post(
        "/api/v1/trades/", json=_trade(desk, "100"), headers=_headers(desk, desk.agent)
    )
    assert single.status_code == 403, single.text
    assert single.json()["detail"]["policy_violation"]["reason"] == "LLM_BLOCKED_TOOL"

    bulk = await client.post(
        "/api/v1/trades/bulk",
        json={"trades": [_trade(desk, "100"), _trade(desk, "200")]},
        headers=_headers(desk, desk.agent),
    )
    assert bulk.status_code == 201, bulk.text
    body = bulk.json()
    assert body["created"] == 0
    assert len(body["errors"]) == 2
    assert all("LLM_BLOCKED_TOOL" in e for e in body["errors"])
    assert await _trade_count(db, desk) == 0
    assert await _audit(db, desk) == [
        ("POLICY_VIOLATION", "create_trade", desk.agent),
        ("POLICY_VIOLATION", "upload_trades_csv", desk.agent),
        ("POLICY_VIOLATION", "upload_trades_csv", desk.agent),
    ]


async def test_actor_without_portfolio_grant_is_denied(
    client: AsyncClient, db: async_sessionmaker[AsyncSession], desk: Desk
) -> None:
    stranger = f"llm:stranger-{uuid.uuid4().hex[:8]}"
    resp = await client.post(
        "/api/v1/trades/", json=_trade(desk, "100"), headers=_headers(desk, stranger)
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"]["policy_violation"]["reason"] == "INSUFFICIENT_ROLE"
    assert await _trade_count(db, desk) == 0


async def test_bulk_rows_are_each_gated_and_split_order_is_held(
    client: AsyncClient, db: async_sessionmaker[AsyncSession], desk: Desk
) -> None:
    # 12 rows of $100K: each is far below the $1M materiality bar, but the
    # running total crosses it on row 11, so rows 11 and 12 must be held.
    rows = [_trade(desk, "100000") for _ in range(12)]
    resp = await client.post(
        "/api/v1/trades/bulk", json={"trades": rows}, headers=_headers(desk, desk.agent)
    )
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["created"] == 10
    assert [h["row"] for h in body["held"]] == [11, 12]
    assert {h["reason"] for h in body["held"]} == {"MATERIALITY_OVER_THRESHOLD"}
    assert body["errors"] == []
    assert await _trade_count(db, desk) == 10

    events = await _audit(db, desk)
    assert events.count(("TOOL_INVOKE", "upload_trades_csv", desk.agent)) == 10
    assert events.count(("TOOL_ALLOW", "upload_trades_csv", desk.agent)) == 10
    assert events.count(("APPROVAL_REQUESTED", "upload_trades_csv", desk.agent)) == 2


async def test_split_order_across_requests_is_held(
    client: AsyncClient, db: async_sessionmaker[AsyncSession], desk: Desk
) -> None:
    for _ in range(10):
        ok = await client.post(
            "/api/v1/trades/", json=_trade(desk, "100000"), headers=_headers(desk, desk.agent)
        )
        assert ok.status_code == 201, ok.text
    held = await client.post(
        "/api/v1/trades/", json=_trade(desk, "100000"), headers=_headers(desk, desk.agent)
    )
    assert held.status_code == 202, held.text
    assert await _trade_count(db, desk) == 10


async def test_csv_rows_are_each_gated(
    client: AsyncClient, db: async_sessionmaker[AsyncSession], desk: Desk
) -> None:
    header = "portfolio_id,isin,trade_date,settle_date,side,quantity,price,currency\n"
    small = f"{desk.portfolio},{desk.isin},2026-01-15,2026-01-16,BUY,100000,100,USD\n"
    huge = f"{desk.portfolio},{desk.isin},2026-01-15,2026-01-16,BUY,1000000000000,100,USD\n"
    csv_body = header + small + huge + small
    resp = await client.post(
        "/api/v1/trades/upload-csv",
        files={"file": ("trades.csv", csv_body.encode(), "text/csv")},
        headers=_headers(desk, desk.agent),
    )
    assert resp.status_code == 202, resp.text
    body = resp.json()
    # Row 2 is held on its own size; it also pushes the window total over the
    # bar, so row 3 is held too.
    assert body["created"] == 1
    assert [h["row"] for h in body["held"]] == [2, 3]
    assert await _trade_count(db, desk) == 1
    events = await _audit(db, desk)
    assert events.count(("APPROVAL_REQUESTED", "upload_trades_csv", desk.agent)) == 2
    assert events.count(("TOOL_ALLOW", "upload_trades_csv", desk.agent)) == 1


async def test_human_csv_split_needs_rationale_once_total_crosses(
    client: AsyncClient, db: async_sessionmaker[AsyncSession], desk: Desk
) -> None:
    header = "portfolio_id,isin,trade_date,settle_date,side,quantity,price,currency\n"
    row = f"{desk.portfolio},{desk.isin},2026-01-15,2026-01-16,BUY,200000,100,USD\n"
    resp = await client.post(
        "/api/v1/trades/upload-csv",
        files={"file": ("trades.csv", (header + row * 6).encode(), "text/csv")},
        headers=_headers(desk, desk.human),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["created"] == 5
    assert len(body["errors"]) == 1
    assert body["errors"][0].startswith("Row 6: denied by policy (MISSING_RATIONALE)")
    assert await _trade_count(db, desk) == 5
