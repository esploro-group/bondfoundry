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

from enum import Enum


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


def tier_for_tool(tool: str) -> Tier:
    """Return the registered tier for ``tool``; raise if not registered.

    Failing loudly is intentional: any new tool MUST be assigned a tier
    in :data:`TOOL_TIER` before it can be invoked through the gate.
    """
    try:
        return TOOL_TIER[tool]
    except KeyError as exc:
        raise ValueError(
            f"tool {tool!r} is not registered in TOOL_TIER. "
            f"Add it to bondfoundry_policy/tiers.py before exposing it "
            f"through the MCP server."
        ) from exc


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


__all__ = ["TOOL_TIER", "Tier", "role_satisfies_tier", "tier_for_tool"]
