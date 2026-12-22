"""Tests for the tool→tier registry + role helper."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from bondfoundry_policy.config import PolicyConfig, load_policy_config
from bondfoundry_policy.gate import ActorContext, Allow, OpContext, RequireHumanApproval, evaluate
from bondfoundry_policy.tiers import TOOL_TIER, Tier, role_satisfies_tier, tier_for_tool


def test_every_tool_has_a_tier() -> None:
    for tool, tier in TOOL_TIER.items():
        assert isinstance(tier, Tier), f"{tool} has non-Tier value {tier!r}"


def test_tier_for_tool_known() -> None:
    assert tier_for_tool("price_bond") is Tier.T0
    assert tier_for_tool("create_trade") is Tier.T2
    assert tier_for_tool("delete_instrument") is Tier.T3


def test_tier_for_tool_unknown_raises() -> None:
    with pytest.raises(ValueError, match="not registered"):
        tier_for_tool("definitely_not_a_real_tool")


@pytest.mark.parametrize(
    "role,tier,ok",
    [
        (None, Tier.T0, True),
        ("viewer", Tier.T0, True),
        ("viewer", Tier.T1, False),
        ("trader", Tier.T1, True),
        ("trader", Tier.T2, True),
        ("trader", Tier.T3, False),
        ("manager", Tier.T3, True),
        (None, Tier.T1, False),
    ],
)
def test_role_satisfies_tier(role: str | None, tier: Tier, ok: bool) -> None:
    assert role_satisfies_tier(role, tier) is ok


def test_load_policy_config_tool_tiers_and_evaluate(tmp_path: Path) -> None:
    policy_file = tmp_path / "policy.yaml"
    policy_file.write_text(
        "tool_tiers:\n  custom_report: T0\n  place_order: T2\n  list_positions: T1\n",
        encoding="utf-8",
    )
    cfg = load_policy_config(policy_file)

    assert cfg.tier_and_source_for("custom_report") == (Tier.T0, "config")
    assert cfg.tier_and_source_for("place_order") == (Tier.T2, "config")
    assert cfg.tier_and_source_for("list_positions") == (Tier.T1, "config")
    assert cfg.tier_and_source_for("price_bond") == (Tier.T0, "built-in")

    op_custom = OpContext.from_config(tool="custom_report", config=cfg)
    assert op_custom.tier is Tier.T0
    d_custom = evaluate(
        op=op_custom,
        actor=ActorContext(id="u1", kind="human", tenant_id="t1", role_for_portfolio="viewer"),
        rationale="run custom report",
        config=cfg,
    )
    assert isinstance(d_custom, Allow)
    assert d_custom.tier_source == "config"

    op_order = OpContext.from_config(
        tool="place_order",
        config=cfg,
        notional_usd=Decimal("2000000"),
    )
    assert op_order.tier is Tier.T2
    d_order = evaluate(
        op=op_order,
        actor=ActorContext(id="u2", kind="llm", tenant_id="t1", role_for_portfolio="trader"),
        rationale="submit order",
        config=cfg,
    )
    assert isinstance(d_order, RequireHumanApproval)
    assert d_order.tier_source == "config"

    op_builtin = OpContext.from_config(tool="price_bond", config=cfg)
    assert op_builtin.tier is Tier.T0
    d_builtin = evaluate(
        op=op_builtin,
        actor=ActorContext(id="u1", kind="human", tenant_id="t1", role_for_portfolio="viewer"),
        rationale="price bond",
        config=cfg,
    )
    assert isinstance(d_builtin, Allow)
    assert d_builtin.tier_source == "built-in"


def _empty_config() -> PolicyConfig:
    return PolicyConfig(
        materiality_usd=Decimal("1000000"),
        require_rationale_above_usd=Decimal("100000"),
        llm_blocked_tools=frozenset(),
    )


def test_config_unregistered_tool_raises() -> None:
    cfg = _empty_config()
    with pytest.raises(ValueError, match="not registered"):
        cfg.tier_for("unknown_tool")
    with pytest.raises(ValueError, match="not registered"):
        OpContext.from_config(tool="unknown_tool", config=cfg)


def test_lowering_builtin_tier_rejected_at_load(tmp_path: Path) -> None:
    policy_file = tmp_path / "policy.yaml"
    policy_file.write_text("tool_tiers:\n  create_trade: T0\n", encoding="utf-8")
    with pytest.raises(ValueError, match="cannot lower built-in tool"):
        load_policy_config(policy_file)


@pytest.mark.parametrize(
    "yaml_content",
    [
        "tool_tiers:\n  - custom_tool\n",
        "tool_tiers:\n  custom_tool: T9\n",
        "tool_tiers:\n  '': T1\n",
    ],
)
def test_malformed_tool_tiers_fails_config_load(tmp_path: Path, yaml_content: str) -> None:
    policy_file = tmp_path / "policy.yaml"
    policy_file.write_text(yaml_content, encoding="utf-8")
    with pytest.raises(ValueError):
        load_policy_config(policy_file)


def test_register_tools_conflicting_tier_raises_and_is_isolated() -> None:
    base = _empty_config()
    updated = base.register_tools({"place_order": Tier.T1})

    assert updated.tier_for("place_order") is Tier.T1
    with pytest.raises(ValueError, match="not registered"):
        base.tier_for("place_order")
    assert "place_order" not in TOOL_TIER

    # Same tier idempotent, different tier raises
    same = updated.register_tools({"place_order": "T1"})
    assert same.tier_for("place_order") is Tier.T1
    with pytest.raises(ValueError, match="already registered"):
        updated.register_tools({"place_order": Tier.T2})


def test_evaluate_uses_config_tier_even_when_op_context_has_lower_tier() -> None:
    cfg = _empty_config().register_tools({"place_order": Tier.T2})
    decision = evaluate(
        op=OpContext(tool="place_order", tier=Tier.T0, notional_usd=Decimal("2000000")),
        actor=ActorContext(id="llm:agent", kind="llm", tenant_id="t1", role_for_portfolio="trader"),
        rationale="submit large order",
        config=cfg,
    )
    assert isinstance(decision, RequireHumanApproval)
    assert decision.tier_source == "config"
