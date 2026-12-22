"""Least-privilege runtime allowlist (AIR-PREV-18).

At session-create the agent computes:

  allowed_tools = global_tool_catalog ∩ session.allowed_by_grants

The agent loop filters every Claude tool proposal against the set;
out-of-band tool names get an immediate ``LEAST_PRIVILEGE_BLOCK``
return value + an audit row. The engine's policy gate would also
catch the bypass, but a client-side check catches forged tool names
before they hit the MCP transport.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

logger = logging.getLogger("bondfoundry_agent.agent.least_privilege")

# The agent registers the engine MCP server under this name (see
# ``agent.loop.build_options``), so the Claude SDK exposes its tools as
# ``mcp__bondfoundry__<name>``. Only that prefix maps back to a bare name.
BONDFOUNDRY_MCP_SERVER = "bondfoundry"
BONDFOUNDRY_TOOL_PREFIX = f"mcp__{BONDFOUNDRY_MCP_SERVER}__"


@dataclass(frozen=True)
class AllowedToolSet:
    """The tools an agent session may invoke."""

    session_id: str
    tools: frozenset[str]

    def is_allowed(self, tool: str) -> bool:
        # Exact match first (covers both bare and fully-qualified entries).
        if tool in self.tools:
            return True
        # Tool names in the Claude SDK are prefixed `mcp__bondfoundry__<name>`;
        # only BondFoundry's own server prefix maps to an allowed bare name.
        if tool.startswith(BONDFOUNDRY_TOOL_PREFIX):
            bare = tool[len(BONDFOUNDRY_TOOL_PREFIX) :]
            return bool(bare) and "__" not in bare and bare in self.tools
        return False

    def block_reason(self, tool: str) -> str:
        return (
            f"tool {tool!r} not in this session's allowed set; "
            "out-of-band invocation refused (AIR-PREV-18)."
        )


def compute_allowed_tools(
    *,
    global_catalog: list[str],
    grants_by_portfolio: dict[str, str],
    portfolio_ids: list[str] | None = None,
    blocked_tools: set[str] | None = None,
) -> set[str]:
    """Compute the effective tool set for a session.

    ``grants_by_portfolio`` maps each portfolio the actor can access to
    their role (``viewer`` / ``trader`` / ``manager``). The session
    inherits the broadest role across the selected portfolios.

    ``blocked_tools`` is the per-portfolio policy override
    (``llm_blocked_tools`` in ``policy.yaml``).
    """
    if portfolio_ids:
        roles = {grants_by_portfolio.get(p) for p in portfolio_ids if p in grants_by_portfolio}
    else:
        roles = set(grants_by_portfolio.values())
    roles.discard(None)

    has_manager = "manager" in roles
    has_trader = has_manager or "trader" in roles

    allowed: set[str] = set()
    for tool in global_catalog:
        if blocked_tools and tool in blocked_tools:
            continue
        # T3 destructive tools are manager-only.
        if tool in {"delete_instrument", "purge_trades", "update_portfolio_policy"}:
            if has_manager:
                allowed.add(tool)
            continue
        # T1/T2 write tools require at least trader.
        if tool in {
            "ingest_curve",
            "generate_eod_report",
            "create_instrument",
            "create_trade",
            "upload_trades_csv",
        }:
            if has_trader:
                allowed.add(tool)
            continue
        # T0 read tools available to anyone with a grant.
        if roles:
            allowed.add(tool)
    return allowed


__all__ = [
    "BONDFOUNDRY_MCP_SERVER",
    "BONDFOUNDRY_TOOL_PREFIX",
    "AllowedToolSet",
    "compute_allowed_tools",
]
