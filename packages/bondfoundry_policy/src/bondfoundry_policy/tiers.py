"""Tier enum + the tool→tier registry.

Tiers route every state-changing tool through the policy gate by its
reversibility class:

- **T0** read-only — no audit row needed beyond the standard request log
- **T1** reversible — auto-confirms but writes an audit row for replay
- **T2** above-materiality reversible — routes to HITL when notional > materiality
- **T3** destructive / irreversible — dual-HITL required; LLM and engine actors denied

Add tools to ``TOOL_TIER`` only; the gate reads from this dict via
:func:`tier_for_tool` so a missing entry fails loudly rather than
defaulting to T0.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import Enum
from typing import Any, Literal

TierSource = Literal["built-in", "config"]


class Tier(str, Enum):
    T0 = "T0"
    T1 = "T1"
    T2 = "T2"
    T3 = "T3"


TOOL_TIER: dict[str, Tier] = {
    # ---- T0 read-only --------------------------------------------------
    "price_bond": Tier.T0,
    "calculate_risk": Tier.T0,
    "run_scenario": Tier.T0,
    "run_shift_ladder": Tier.T0,
    "batch_price": Tier.T0,
    "bootstrap_curve": Tier.T0,
    "interpolate_curve": Tier.T0,
    "list_instruments": Tier.T0,
    "get_instrument": Tier.T0,
    "list_positions": Tier.T0,
    "get_position": Tier.T0,
    "list_trades": Tier.T0,
    "get_trade": Tier.T0,
    "get_report": Tier.T0,
    "list_portfolios": Tier.T0,
    "get_portfolio": Tier.T0,
    "query_audit": Tier.T0,
    # ---- T1 reversible writes -----------------------------------------
    "ingest_curve": Tier.T1,
    "generate_eod_report": Tier.T1,
    "flag_exception": Tier.T1,
    "multi_agent_request": Tier.T1,
    "multi_agent_reply": Tier.T1,
    "multi_agent_list_peers": Tier.T0,
    # ---- T2 above-materiality writes ----------------------------------
    "create_instrument": Tier.T2,
    "create_trade": Tier.T2,
    "upload_trades_csv": Tier.T2,
    # ---- T3 destructive / irreversible --------------------------------
    "delete_instrument": Tier.T3,
    "purge_trades": Tier.T3,
    "update_portfolio_policy": Tier.T3,
}


_TIER_RANK: dict[Tier, int] = {
    Tier.T0: 0,
    Tier.T1: 1,
    Tier.T2: 2,
    Tier.T3: 3,
}


def parse_tier(value: Any) -> Tier:
    """Parse a Tier enum or string ('T0'..'T3'); raise ValueError otherwise."""
    if isinstance(value, Tier):
        return value
    if isinstance(value, str):
        try:
            return Tier(value)
        except ValueError as exc:
            raise ValueError(
                f"invalid tier {value!r}; expected one of {[t.value for t in Tier]}"
            ) from exc
    raise ValueError(f"invalid tier {value!r}; expected one of {[t.value for t in Tier]}")


def validate_tool_tiers(raw_tiers: Mapping[str, Any]) -> dict[str, Tier]:
    """Validate a tool->tier mapping and reject lowering built-in tiers."""
    if not isinstance(raw_tiers, Mapping):
        raise ValueError("tool_tiers must be a mapping of tool_name -> tier")
    validated: dict[str, Tier] = {}
    for tool_name, raw_tier in raw_tiers.items():
        if not isinstance(tool_name, str) or not tool_name.strip():
            raise ValueError(f"tool_tiers key must be a non-empty string, got {tool_name!r}")
        tier = parse_tier(raw_tier)
        if tool_name in TOOL_TIER and _TIER_RANK[tier] < _TIER_RANK[TOOL_TIER[tool_name]]:
            raise ValueError(
                f"cannot lower built-in tool {tool_name!r} from {TOOL_TIER[tool_name].value} to {tier.value}"
            )
        validated[tool_name] = tier
    return validated


def tier_and_source_for_tool(
    tool: str, *, config_tiers: Mapping[str, Tier] | None = None
) -> tuple[Tier, TierSource]:
    """Return ``(tier, source)`` for ``tool``; raise if not registered."""
    if config_tiers and tool in config_tiers:
        return config_tiers[tool], "config"
    try:
        return TOOL_TIER[tool], "built-in"
    except KeyError as exc:
        raise ValueError(
            f"tool {tool!r} is not registered in TOOL_TIER or PolicyConfig.tool_tiers. "
            f"Register it in policy.yaml under tool_tiers: or in bondfoundry_policy/tiers.py "
            f"before exposing it through the MCP server."
        ) from exc


def tier_for_tool(tool: str, *, config_tiers: Mapping[str, Tier] | None = None) -> Tier:
    """Return the registered tier for ``tool``; raise if not registered.

    Failing loudly is intentional: any new tool MUST be assigned a tier
    before it can be invoked through the gate.
    """
    tier, _ = tier_and_source_for_tool(tool, config_tiers=config_tiers)
    return tier


def role_satisfies_tier(role: str | None, tier: Tier) -> bool:
    """True when ``role`` is sufficient for ``tier``.

    - T0: any role (or None — public read after auth)
    - T1, T2: trader or manager
    - T3: manager only
    """
    if tier is Tier.T0:
        return True
    if tier in (Tier.T1, Tier.T2):
        return role in ("trader", "manager")
    if tier is Tier.T3:
        return role == "manager"
    return False


__all__ = [
    "TOOL_TIER",
    "Tier",
    "TierSource",
    "parse_tier",
    "role_satisfies_tier",
    "tier_and_source_for_tool",
    "tier_for_tool",
    "validate_tool_tiers",
]
