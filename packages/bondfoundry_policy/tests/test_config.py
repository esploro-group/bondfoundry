"""Tests for the policy.yaml loader."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from bondfoundry_policy import PolicyReason, load_policy_config


@pytest.fixture
def policy_yaml(tmp_path: Path) -> Path:
    f = tmp_path / "policy.yaml"
    f.write_text(
        """
        materiality_usd: 1500000
        require_rationale_above_usd: 100000
        llm_blocked_tools: [delete_instrument, purge_trades]

        portfolios:
          acme:credit:
            materiality_usd: 300000
            llm_blocked_tools: [create_trade]
          acme:jpy:
            materiality_usd: 90000000
            require_rationale_above_usd: 1000000

        clauses:
          MATERIALITY_OVER_THRESHOLD:
            rule_text: "Custom buy-side text — auditor reads this verbatim."
            rule_source: "policy.yaml#/clauses/MATERIALITY_OVER_THRESHOLD"
        """,
        encoding="utf-8",
    )
    return f


def test_load_globals(policy_yaml: Path) -> None:
    cfg = load_policy_config(policy_yaml)
    assert cfg.materiality_usd == Decimal("1500000")
    assert cfg.require_rationale_above_usd == Decimal("100000")
    assert cfg.llm_blocked_tools == frozenset({"delete_instrument", "purge_trades"})


def test_per_portfolio_overrides(policy_yaml: Path) -> None:
    cfg = load_policy_config(policy_yaml)
    assert cfg.effective_materiality("acme:credit") == Decimal("300000")
    assert cfg.effective_materiality("acme:jpy") == Decimal("90000000")
    assert cfg.effective_materiality("acme:unknown") == Decimal("1500000")
    assert cfg.effective_rationale_threshold("acme:jpy") == Decimal("1000000")


def test_per_portfolio_llm_blocklist_merges_global(policy_yaml: Path) -> None:
    cfg = load_policy_config(policy_yaml)
    blocked = cfg.llm_blocked_for("acme:credit")
    # Global blocks + per-portfolio block all present.
    assert "delete_instrument" in blocked
    assert "purge_trades" in blocked
    assert "create_trade" in blocked


def test_clause_text_override(policy_yaml: Path) -> None:
    cfg = load_policy_config(policy_yaml)
    clause = cfg.clauses[PolicyReason.MATERIALITY_OVER_THRESHOLD]
    assert clause.rule_text.startswith("Custom buy-side text")
    assert clause.rule_source == "policy.yaml#/clauses/MATERIALITY_OVER_THRESHOLD"


def test_unknown_clause_name_raises(tmp_path: Path) -> None:
    f = tmp_path / "policy.yaml"
    f.write_text("clauses:\n  NOT_A_REAL_REASON: {rule_text: x}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="unknown PolicyReason"):
        load_policy_config(f)


def test_policy_sha256_tracks_file_bytes(policy_yaml: Path) -> None:
    import hashlib

    cfg = load_policy_config(policy_yaml)
    assert cfg.policy_sha256 == hashlib.sha256(policy_yaml.read_bytes()).hexdigest()

    policy_yaml.write_text("materiality_usd: 2000000\n", encoding="utf-8")
    updated = load_policy_config(policy_yaml)
    assert updated.policy_sha256 != cfg.policy_sha256


def test_single_string_llm_blocked_tools_top_level_and_portfolio(tmp_path: Path) -> None:
    f = tmp_path / "policy.yaml"
    f.write_text(
        """
        llm_blocked_tools: create_trade
        portfolios:
          acme:credit:
            llm_blocked_tools: cancel_trade
        """,
        encoding="utf-8",
    )
    cfg = load_policy_config(f)
    assert cfg.llm_blocked_tools == frozenset({"create_trade"})
    assert cfg.llm_blocked_for(None) == frozenset({"create_trade"})
    assert cfg.llm_blocked_for("acme:credit") == frozenset({"create_trade", "cancel_trade"})


@pytest.mark.parametrize(
    "content",
    [
        "llm_blocked_tools: 42\n",
        "llm_blocked_tools: [create_trade, 7]\n",
        "portfolios:\n  acme:credit:\n    llm_blocked_tools: 42\n",
    ],
)
def test_invalid_llm_blocked_tools_raises(tmp_path: Path, content: str) -> None:
    f = tmp_path / "policy.yaml"
    f.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match="must be a tool name or a list of tool names"):
        load_policy_config(f)
