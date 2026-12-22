"""AllowedToolSet matches exact names or BondFoundry's own MCP prefix only."""

from __future__ import annotations

from bondfoundry_agent.agent.least_privilege import (
    BONDFOUNDRY_TOOL_PREFIX,
    AllowedToolSet,
)
from bondfoundry_agent.agent.loop import BONDFOUNDRY_TOOL_NAMES


def _allowed(*tools: str) -> AllowedToolSet:
    return AllowedToolSet(session_id="s1", tools=frozenset(tools))


def test_bare_name_allowed() -> None:
    assert _allowed("price_bond").is_allowed("price_bond")


def test_bondfoundry_prefixed_name_allowed() -> None:
    assert _allowed("price_bond").is_allowed("mcp__bondfoundry__price_bond")


def test_fully_qualified_entry_allowed() -> None:
    assert _allowed("mcp__bondfoundry__price_bond").is_allowed("mcp__bondfoundry__price_bond")


def test_other_server_prefix_not_allowed() -> None:
    allowed = _allowed("price_bond")
    assert not allowed.is_allowed("mcp__other__price_bond")
    assert not allowed.is_allowed("mcp__bondfoundry_x__price_bond")
    assert not allowed.is_allowed("other__price_bond")


def test_nested_segments_not_allowed() -> None:
    allowed = _allowed("price_bond")
    assert not allowed.is_allowed("mcp__bondfoundry__other__price_bond")
    assert not allowed.is_allowed("mcp__bondfoundry__")


def test_unlisted_tool_not_allowed() -> None:
    assert not _allowed("price_bond").is_allowed("mcp__bondfoundry__create_trade")
    assert not _allowed("price_bond").is_allowed("create_trade")


def test_prefix_matches_agent_registration() -> None:
    # The loop registers the engine server as "bondfoundry"; the prefix must agree.
    assert all(name.startswith(BONDFOUNDRY_TOOL_PREFIX) for name in BONDFOUNDRY_TOOL_NAMES)
    bare = {n[len(BONDFOUNDRY_TOOL_PREFIX) :] for n in BONDFOUNDRY_TOOL_NAMES}
    allowed = _allowed(*bare)
    assert all(allowed.is_allowed(n) for n in BONDFOUNDRY_TOOL_NAMES)
