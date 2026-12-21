"""Stateless desk toolkit: bond analytics, policy dry-runs, AIGF lookup, FIX helpers.

Backs the ``bondfoundry-mcp --mode desk`` MCP server and the
``bondfoundry-desk`` CLI. Nothing in this package touches a database.
"""

from . import analytics, fix, governance
from .analytics import BondTerms, CurveNode, MarketInput, ParCurve, ParNode

__all__ = [
    "BondTerms",
    "CurveNode",
    "MarketInput",
    "ParCurve",
    "ParNode",
    "analytics",
    "fix",
    "governance",
]
