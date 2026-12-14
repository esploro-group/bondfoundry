"""Tests that the starter policies load and match their pages.

The values in the table below are copied from the summary at the top of
each starter policy page in documentation/policy-library/starter-policies/.
If a page and its YAML file drift apart, this test fails.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from bondfoundry_policy import load_policy_config

STARTER_POLICIES = (
    Path(__file__).resolve().parents[3]
    / "documentation"
    / "policy-library"
    / "starter-policies"
)

# name: (materiality, rationale threshold, LLM blocked tools, one override)
# The override is a (portfolio, materiality) pair, or None where the file
# has no per-portfolio overrides.
EXPECTED: dict[str, tuple[str, str, frozenset[str], tuple[str, str] | None]] = {
    "credit-desk": (
        "1000000",
        "100000",
        frozenset({"delete_instrument", "purge_trades"}),
        None,
    ),
    "family-office": (
        "250000",
        "25000",
        frozenset(
            {"create_trade", "delete_instrument", "purge_trades", "update_portfolio_policy"}
        ),
        None,
    ),
    "hedge-fund-fixed-income-arb": (
        "500000",
        "50000",
        frozenset({"create_trade", "upload_trades_csv"}),
        None,
    ),
    "multi-strategy-fund": (
        "2000000",
        "250000",
        frozenset(),
        ("fund:credit", "500000"),
    ),
    "pension-fund": (
        "25000000",
        "2500000",
        frozenset(),
        ("pension:credit", "10000000"),
    ),
    "pre-launch-fund": (
        "100000",
        "10000",
        frozenset(
            {
                "create_trade",
                "create_instrument",
                "upload_trades_csv",
                "delete_instrument",
                "purge_trades",
                "update_portfolio_policy",
            }
        ),
        None,
    ),
    "rates-desk": (
        "5000000",
        "500000",
        frozenset(),
        ("demo:treasury", "25000000"),
    ),
    "sovereign-wealth": (
        "50000000",
        "5000000",
        frozenset(),
        ("swf:jpy", "35000000"),
    ),
    "treasury-asset-manager": (
        "10000000",
        "1000000",
        frozenset(),
        None,
    ),
}


def test_every_starter_policy_is_covered() -> None:
    on_disk = {path.stem for path in STARTER_POLICIES.glob("*.yaml")}
    assert on_disk == set(EXPECTED)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_starter_policy_matches_its_page(name: str) -> None:
    materiality, rationale, blocked, override = EXPECTED[name]
    cfg = load_policy_config(STARTER_POLICIES / f"{name}.yaml")
    assert cfg.effective_materiality(None) == Decimal(materiality)
    assert cfg.effective_rationale_threshold(None) == Decimal(rationale)
    assert cfg.llm_blocked_for(None) == blocked
    if override is not None:
        portfolio, override_materiality = override
        assert cfg.effective_materiality(portfolio) == Decimal(override_materiality)
