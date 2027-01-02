"""New audit rows must carry role_for_portfolio and policy_sha256 for replay (#29)."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from bondfoundry.mcp_server.gate import PolicyViolation, enforce_as
from bondfoundry_policy.config import PolicyConfig, default_clauses
from bondfoundry_policy.gate import Allow, Deny


def _cfg() -> PolicyConfig:
    return PolicyConfig(
        materiality_usd=Decimal("1000000"),
        require_rationale_above_usd=Decimal("250000"),
        llm_blocked_tools=frozenset(),
        portfolio_materiality_overrides={},
        portfolio_rationale_overrides={},
        portfolio_llm_blocked_tools={},
        clauses=default_clauses(),
        tool_tiers={},
        blackouts=(),
        policy_sha256="ab" * 32,
    )


async def test_enforce_as_records_role_and_policy_hash_on_audit_payload() -> None:
    recorded: list[object] = []

    async def fake_add_chained(session: object, event: object) -> None:
        recorded.append(event)

    actor = SimpleNamespace(id="llm:agent-1", kind=SimpleNamespace(value="llm"))
    session = SimpleNamespace(commit=AsyncMock())

    with (
        patch(
            "bondfoundry.mcp_server.gate.resolve_or_provision",
            new=AsyncMock(return_value=actor),
        ),
        patch("bondfoundry.mcp_server.gate._role_for", new=AsyncMock(return_value="trader")),
        patch("bondfoundry.mcp_server.gate._add_chained", new=fake_add_chained),
        patch(
            "bondfoundry.mcp_server.gate.evaluate",
            return_value=Allow(tier_source="built-in"),
        ),
    ):
        outcome = await enforce_as(
            session,  # type: ignore[arg-type]
            actor_id="llm:agent-1",
            tenant_id="tenant-1",
            tool="price_bond",
            config=_cfg(),
            portfolio_id="pf-1",
            notional_usd=Decimal("1000"),
        )

    assert outcome.role == "trader"
    assert len(recorded) == 1
    payload = recorded[0].request_payload  # type: ignore[attr-defined]
    assert payload["role_for_portfolio"] == "trader"
    assert payload["policy_sha256"] == "ab" * 32
    assert payload["notional_usd"] == "1000"


async def test_enforce_as_deny_also_records_role_for_replay() -> None:
    recorded: list[object] = []

    async def fake_add_chained(session: object, event: object) -> None:
        recorded.append(event)

    actor = SimpleNamespace(id="llm:agent-1", kind=SimpleNamespace(value="llm"))
    session = SimpleNamespace(commit=AsyncMock())

    with (
        patch(
            "bondfoundry.mcp_server.gate.resolve_or_provision",
            new=AsyncMock(return_value=actor),
        ),
        patch("bondfoundry.mcp_server.gate._role_for", new=AsyncMock(return_value=None)),
        patch("bondfoundry.mcp_server.gate._add_chained", new=fake_add_chained),
        patch(
            "bondfoundry.mcp_server.gate.evaluate",
            return_value=Deny(_cfg().clauses[next(iter(_cfg().clauses))], tier_source=None),
        ),
    ):
        with pytest.raises(PolicyViolation):
            await enforce_as(
                session,  # type: ignore[arg-type]
                actor_id="llm:agent-1",
                tenant_id="tenant-1",
                tool="create_trade",
                config=_cfg(),
                portfolio_id="pf-1",
                notional_usd=Decimal("500"),
            )

    assert len(recorded) == 1
    assert "role_for_portfolio" in recorded[0].request_payload  # type: ignore[attr-defined]
