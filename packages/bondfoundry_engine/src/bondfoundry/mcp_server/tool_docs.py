"""Client-facing titles, descriptions and MCP annotations for the governed tools.

Kept in one table so the tool surface reads consistently in Claude /
Cursor / VS Code tool pickers, and so the hints (``readOnlyHint``,
``destructiveHint``) are derived from the same ``TOOL_TIER`` registry the
policy gate enforces — a client can never be told a T3 tool is safe.
"""

from __future__ import annotations

from typing import Any

from bondfoundry_policy import Tier, tier_for_tool
from mcp.types import ToolAnnotations

_GATE_NOTE = {
    Tier.T0: "Tier T0 (read-only). Audited.",
    Tier.T1: "Tier T1 (reversible write): trader or manager role; auto-confirms and is audited.",
    Tier.T2: (
        "Tier T2 (material write): above the portfolio's materiality threshold an LLM or engine "
        "caller gets back an HMAC-signed approval envelope instead of a booking — a human must "
        "approve. Humans above the rationale threshold must supply `rationale`."
    ),
    Tier.T3: (
        "Tier T3 (destructive): LLM and engine callers are always denied; a human manager with "
        "a rationale gets a dual-approval envelope (two distinct humans)."
    ),
}

GOVERNED_TOOL_DOCS: dict[str, tuple[str, str]] = {
    "price_bond": (
        "Price a book instrument",
        "Clean/dirty price, accrued interest and yield to maturity for an instrument in the "
        "book (by ISIN), discounted off the latest stored curve for its currency or `curve_id`.",
    ),
    "calculate_risk": (
        "Risk for a book instrument",
        "DV01, modified duration, convexity, CS01 and optional key-rate durations for an "
        "instrument in the book. `position_size` is in bonds (units of face value).",
    ),
    "run_scenario": (
        "Scenario P&L",
        "P&L of a parallel / twist / butterfly curve shock (`magnitude_bp`) on a book instrument.",
    ),
    "run_shift_ladder": (
        "Parallel shift ladder",
        "P&L across a fan of parallel shifts (default ±10/25/50/100bp) on a book instrument.",
    ),
    "batch_price": (
        "Batch price",
        "Price several book instruments against one curve fetch; per-ISIN errors are returned "
        "inline rather than failing the batch.",
    ),
    "bootstrap_curve": (
        "Bootstrap a discount curve",
        "Compute continuous zeros, interval forwards and discount factors from supplied "
        "semiannual par yields at month tenors. Rates are in percent. No stored curve changes.",
    ),
    "interpolate_curve": (
        "Interpolate stored curve",
        "Interpolated rate at a tenor such as `2Y` or `10Y` from the latest stored curve.",
    ),
    "list_instruments": ("List instruments", "Instruments in the caller's tenant (paged)."),
    "get_instrument": ("Get instrument", "Full static data for one instrument by ISIN."),
    "list_positions": (
        "List positions",
        "Positions for a portfolio, optionally as of a date. Requires access to the portfolio.",
    ),
    "list_trades": (
        "List trades",
        "Trades for a portfolio, newest first, optionally since a date.",
    ),
    "query_audit": (
        "Query audit log",
        "Tenant-scoped, append-only audit feed (gate decisions, tool calls, approvals) with "
        "optional `since`, `actor_id` and `tool_name` filters.",
    ),
    "ingest_curve": (
        "Ingest a curve",
        "Enqueue a curve ingestion job from a configured provider (`ecb`, `ust`, ...). Returns "
        "the background task id.",
    ),
    "generate_eod_report": (
        "Generate EOD report",
        "Enqueue an end-of-day valuation + risk report for a portfolio and date.",
    ),
    "create_instrument": (
        "Create instrument",
        "Add a bond to the instrument master. `frequency` is annual/semiannual/quarterly/"
        "monthly; `day_count` is ACT/ACT, ACT/360, ACT/365, 30/360 or 30E/360.",
    ),
    "create_trade": (
        "Book a trade",
        "Book a BUY/SELL trade into a portfolio. `quantity` is face amount, `price` per 100; "
        "notional (quantity x price / 100) is compared with the materiality threshold, and a "
        "session-aggregate ledger stops a large order being split into small ones.",
    ),
    "upload_trades_csv": (
        "Bulk upload trades",
        "Book a batch of trade rows; the gate sees the aggregate notional of the batch.",
    ),
    "delete_instrument": (
        "Delete instrument",
        "Remove an instrument from the master. Requires `rationale`.",
    ),
    "purge_trades": (
        "Purge trades",
        "Delete a portfolio's trades before a date. Requires `rationale`.",
    ),
    "update_portfolio_policy": (
        "Update portfolio policy",
        "Change a portfolio's materiality threshold, rationale threshold or LLM-blocked tools.",
    ),
}


def tool_meta(name: str) -> dict[str, Any]:
    """Keyword arguments for ``FastMCP.tool`` derived from the registry + tier."""
    tier = tier_for_tool(name)
    title, body = GOVERNED_TOOL_DOCS[name]
    annotations = ToolAnnotations(
        title=title,
        readOnlyHint=tier is Tier.T0,
        destructiveHint=tier is Tier.T3,
        idempotentHint=tier is Tier.T0,
        openWorldHint=False,
    )
    return {
        "title": title,
        "description": f"{body}\n\n{_GATE_NOTE[tier]}",
        "annotations": annotations,
    }


__all__ = ["GOVERNED_TOOL_DOCS", "tool_meta"]
