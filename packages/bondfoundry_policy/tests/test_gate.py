"""Decision matrix tests for bondfoundry_policy.gate."""

from __future__ import annotations

from decimal import Decimal

import pytest
from bondfoundry_policy import (
    ActorContext,
    Allow,
    Deny,
    OpContext,
    PolicyConfig,
    PolicyReason,
    RequireDualHumanApproval,
    RequireHumanApproval,
    Tier,
    evaluate,
)
from bondfoundry_policy.clauses import default_clauses


def cfg(
    materiality: str = "1000000",
    rationale_threshold: str = "250000",
    llm_blocked: tuple[str, ...] = (),
    portfolios: dict[str, dict] | None = None,
) -> PolicyConfig:
    pf_mat: dict[str, Decimal] = {}
    pf_rat: dict[str, Decimal] = {}
    pf_blocked: dict[str, frozenset[str]] = {}
    for pid, ov in (portfolios or {}).items():
        if "materiality_usd" in ov:
            pf_mat[pid] = Decimal(str(ov["materiality_usd"]))
        if "require_rationale_above_usd" in ov:
            pf_rat[pid] = Decimal(str(ov["require_rationale_above_usd"]))
        if "llm_blocked_tools" in ov:
            pf_blocked[pid] = frozenset(ov["llm_blocked_tools"])
    return PolicyConfig(
        materiality_usd=Decimal(materiality),
        require_rationale_above_usd=Decimal(rationale_threshold),
        llm_blocked_tools=frozenset(llm_blocked),
        portfolio_materiality_overrides=pf_mat,
        portfolio_rationale_overrides=pf_rat,
        portfolio_llm_blocked_tools=pf_blocked,
        clauses=default_clauses(),
    )


def actor(kind: str = "human", role: str | None = "trader") -> ActorContext:
    return ActorContext(id=f"{kind}:demo", kind=kind, tenant_id="demo", role_for_portfolio=role)


def op(
    tool: str, tier: Tier, notional: str | None = None, portfolio: str = "demo:treasury"
) -> OpContext:
    return OpContext(
        tool=tool,
        tier=tier,
        portfolio_id=portfolio,
        notional_usd=Decimal(notional) if notional else None,
        is_destructive=tier is Tier.T3,
    )


# ---- T0 read --------------------------------------------------------


@pytest.mark.parametrize("kind", ["human", "llm", "engine"])
@pytest.mark.parametrize("role", [None, "viewer", "trader", "manager"])
def test_t0_always_allows(kind: str, role: str | None) -> None:
    d = evaluate(
        op=op("price_bond", Tier.T0),
        actor=actor(kind=kind, role=role),
        rationale=None,
        config=cfg(),
    )
    assert isinstance(d, Allow)


# ---- T1 reversible writes ------------------------------------------


@pytest.mark.parametrize(
    "kind,role,expect",
    [
        ("human", "viewer", Deny),
        ("human", "trader", Allow),
        ("human", "manager", Allow),
        ("llm", "trader", Allow),
        ("engine", "trader", Allow),
    ],
)
def test_t1_role_check(kind: str, role: str, expect: type) -> None:
    d = evaluate(
        op=op("ingest_curve", Tier.T1),
        actor=actor(kind=kind, role=role),
        rationale=None,
        config=cfg(),
    )
    assert isinstance(d, expect)


def test_t1_llm_blocked_tool_per_portfolio() -> None:
    cfg_blocked = cfg(portfolios={"demo:treasury": {"llm_blocked_tools": ["ingest_curve"]}})
    d = evaluate(
        op=op("ingest_curve", Tier.T1, portfolio="demo:treasury"),
        actor=actor(kind="llm", role="trader"),
        rationale=None,
        config=cfg_blocked,
    )
    assert isinstance(d, Deny)
    assert d.clause.reason is PolicyReason.LLM_BLOCKED_TOOL


# ---- T2 above-materiality ------------------------------------------


def test_t2_llm_below_materiality_allows() -> None:
    d = evaluate(
        op=op("create_trade", Tier.T2, notional="500000"),
        actor=actor(kind="llm", role="trader"),
        rationale=None,
        config=cfg(materiality="1000000", rationale_threshold="250000"),
    )
    assert isinstance(d, Allow)


def test_t2_llm_above_materiality_routes_to_hitl() -> None:
    d = evaluate(
        op=op("create_trade", Tier.T2, notional="5000000"),
        actor=actor(kind="llm", role="trader"),
        rationale=None,
        config=cfg(),
    )
    assert isinstance(d, RequireHumanApproval)
    assert d.clause.reason is PolicyReason.MATERIALITY_OVER_THRESHOLD


def test_t2_human_above_materiality_without_rationale_denies() -> None:
    d = evaluate(
        op=op("create_trade", Tier.T2, notional="5000000"),
        actor=actor(kind="human", role="trader"),
        rationale=None,
        config=cfg(),
    )
    assert isinstance(d, Deny)
    assert d.clause.reason is PolicyReason.MISSING_RATIONALE


def test_t2_human_above_materiality_with_rationale_allows() -> None:
    d = evaluate(
        op=op("create_trade", Tier.T2, notional="5000000"),
        actor=actor(kind="human", role="trader"),
        rationale="Quarterly rebalance per IC memo 2026-Q2.",
        config=cfg(),
    )
    assert isinstance(d, Allow)


def test_t2_human_above_rationale_threshold_below_materiality_requires_rationale() -> None:
    # Notional is below materiality ($1M) but above rationale threshold
    # ($250K) — must still capture a rationale per the audit policy.
    d = evaluate(
        op=op("create_trade", Tier.T2, notional="500000"),
        actor=actor(kind="human", role="trader"),
        rationale=None,
        config=cfg(),
    )
    assert isinstance(d, Deny)
    assert d.clause.reason is PolicyReason.MISSING_RATIONALE


def test_t2_split_trade_bypass_blocked_by_ledger() -> None:
    """6 × $200K calls below the $1M bar must still HITL by the 6th call."""
    from bondfoundry_policy.thresholds import InMemoryLedgerStore, SessionAggregateLedger

    ledger = SessionAggregateLedger(store=InMemoryLedgerStore(), window_seconds=60)
    config = cfg(materiality="1000000", rationale_threshold="250000")
    actor_ctx = actor(kind="llm", role="trader")
    last_decision = None
    for _ in range(6):
        last_decision = evaluate(
            op=op("create_trade", Tier.T2, notional="200000"),
            actor=actor_ctx,
            rationale=None,
            config=config,
            ledger=ledger,
        )
    assert isinstance(last_decision, RequireHumanApproval)
    assert last_decision.clause.reason is PolicyReason.MATERIALITY_OVER_THRESHOLD


def test_t2_human_split_order_needs_rationale_once_window_total_crosses() -> None:
    """A human splitting $1.2M into $200K calls owes a rationale by the 6th call."""
    from bondfoundry_policy.thresholds import InMemoryLedgerStore, SessionAggregateLedger

    ledger = SessionAggregateLedger(store=InMemoryLedgerStore(), window_seconds=60)
    config = cfg(materiality="1000000", rationale_threshold="250000")
    decisions = [
        evaluate(
            op=op("create_trade", Tier.T2, notional="200000"),
            actor=actor(kind="human", role="trader"),
            rationale=None,
            config=config,
            ledger=ledger,
        )
        for _ in range(6)
    ]
    assert all(isinstance(d, Allow) for d in decisions[:5])
    last = decisions[5]
    assert isinstance(last, Deny)
    assert last.clause.reason is PolicyReason.MISSING_RATIONALE

    with_rationale = evaluate(
        op=op("create_trade", Tier.T2, notional="200000"),
        actor=actor(kind="human", role="trader"),
        rationale="Rebalancing into the new benchmark",
        config=config,
        ledger=ledger,
    )
    assert isinstance(with_rationale, Allow)


def test_t2_portfolio_override_lowers_materiality() -> None:
    config = cfg(portfolios={"demo:credit": {"materiality_usd": "250000"}})
    # $300K on the credit book — over its override — must HITL.
    d = evaluate(
        op=op("create_trade", Tier.T2, notional="300000", portfolio="demo:credit"),
        actor=actor(kind="llm", role="trader"),
        rationale=None,
        config=config,
    )
    assert isinstance(d, RequireHumanApproval)


def test_t2_viewer_denied() -> None:
    d = evaluate(
        op=op("create_trade", Tier.T2, notional="100"),
        actor=actor(kind="human", role="viewer"),
        rationale=None,
        config=cfg(),
    )
    assert isinstance(d, Deny)
    assert d.clause.reason is PolicyReason.INSUFFICIENT_ROLE


# ---- T3 destructive -------------------------------------------------


def test_t3_llm_denied() -> None:
    d = evaluate(
        op=op("delete_instrument", Tier.T3),
        actor=actor(kind="llm", role="manager"),
        rationale="agent reasoning",
        config=cfg(),
    )
    assert isinstance(d, Deny)
    assert d.clause.reason is PolicyReason.DESTRUCTIVE_REQUIRES_HUMAN


def test_t3_engine_denied() -> None:
    d = evaluate(
        op=op("purge_trades", Tier.T3),
        actor=actor(kind="engine", role="manager"),
        rationale="cron cleanup",
        config=cfg(),
    )
    assert isinstance(d, Deny)


def test_t3_trader_denied_only_manager() -> None:
    d = evaluate(
        op=op("delete_instrument", Tier.T3),
        actor=actor(kind="human", role="trader"),
        rationale="cleanup",
        config=cfg(),
    )
    assert isinstance(d, Deny)
    assert d.clause.reason is PolicyReason.INSUFFICIENT_ROLE


def test_t3_human_manager_without_rationale_denies() -> None:
    d = evaluate(
        op=op("delete_instrument", Tier.T3),
        actor=actor(kind="human", role="manager"),
        rationale=None,
        config=cfg(),
    )
    assert isinstance(d, Deny)
    assert d.clause.reason is PolicyReason.MISSING_RATIONALE


def test_t3_human_manager_with_rationale_routes_to_dual_hitl() -> None:
    d = evaluate(
        op=op("delete_instrument", Tier.T3),
        actor=actor(kind="human", role="manager"),
        rationale="Decommission stale ISIN per ops ticket #1234.",
        config=cfg(),
    )
    assert isinstance(d, RequireDualHumanApproval)
    assert d.clause.reason is PolicyReason.DESTRUCTIVE_REQUIRES_DUAL_HITL


# ---- Clause payload --------------------------------------------------


def test_clause_payload_has_rule_text_and_source() -> None:
    d = evaluate(
        op=op("create_trade", Tier.T2, notional="5000000"),
        actor=actor(kind="llm", role="trader"),
        rationale=None,
        config=cfg(),
    )
    assert isinstance(d, RequireHumanApproval)
    payload = d.clause.to_payload()
    assert payload["reason"] == "MATERIALITY_OVER_THRESHOLD"
    assert "materiality" in payload["rule_text"].lower()
    assert payload["rule_source"].startswith("policy.yaml#/")


@pytest.mark.parametrize("notional", ["-5000000", "NaN", "Infinity", "-Infinity"])
def test_t2_llm_notional_is_sized_by_magnitude(notional: str) -> None:
    d = evaluate(
        op=op("create_trade", Tier.T2, notional=notional),
        actor=actor(kind="llm", role="trader"),
        rationale=None,
        config=cfg(),
    )
    assert isinstance(d, RequireHumanApproval)
    assert d.clause.reason is PolicyReason.MATERIALITY_OVER_THRESHOLD


def test_t2_human_negative_notional_above_rationale_threshold_needs_rationale() -> None:
    d = evaluate(
        op=op("create_trade", Tier.T2, notional="-500000"),
        actor=actor(kind="human", role="trader"),
        rationale=None,
        config=cfg(materiality="1000000", rationale_threshold="250000"),
    )
    assert isinstance(d, Deny)
    assert d.clause.reason is PolicyReason.MISSING_RATIONALE


# ---- Built-in tier floor ----------------------------------------------


@pytest.mark.parametrize("lower", [Tier.T0, Tier.T1])
def test_builtin_tool_tier_cannot_be_lowered_by_caller(lower: Tier) -> None:
    # create_trade is T2 in TOOL_TIER; an OpContext claiming a lower tier
    # must still be evaluated as T2.
    decision = evaluate(
        op=op("create_trade", lower, notional="5000000"),
        actor=actor(kind="llm", role="trader"),
        rationale=None,
        config=cfg(),
    )
    assert isinstance(decision, RequireHumanApproval)
    assert decision.tier_source == "built-in"


def test_builtin_tool_tier_can_be_raised_by_caller() -> None:
    # price_bond is T0; a caller asking for T1 gets the stricter role check.
    decision = evaluate(
        op=op("price_bond", Tier.T1),
        actor=actor(role=None),
        rationale=None,
        config=cfg(),
    )
    assert isinstance(decision, Deny)
