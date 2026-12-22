"""Strict per-tool JSON Schema validation (AIR-SEC-25, AIR-PREV-19).

Every MCP tool publishes a JSON Schema; the MCP layer validates tool
args against it before ``enforce()``. Violations write a
``SCHEMA_VIOLATION`` audit row + return a 400-shaped error.

Schemas live in a single registry so the catalog renderer + the
``bondfoundry-finos`` mapping output can introspect them.
"""

from __future__ import annotations

from typing import Any

# Minimal JSON Schema definitions for the BondFoundry tool surface.
# `jsonschema` library validates at runtime. Keep schemas tight —
# unknown args are rejected.

_ISIN = {"type": "string", "minLength": 12, "maxLength": 12, "pattern": "^[A-Z0-9]{12}$"}
_PORTFOLIO_ID = {"type": "string", "minLength": 3, "maxLength": 128}
_AS_OF = {"type": "string", "format": "date"}
_DECIMAL_STRING = {"type": "string", "pattern": "^[0-9]+(?:\\.[0-9]+)?$"}
# Strictly positive decimal: at least one non-zero digit. Trade quantity
# must be > 0 (``_trade_amount`` in ``tools.py``); price may be zero there,
# so ``price`` keeps ``_DECIMAL_STRING``.
_POSITIVE_DECIMAL_STRING = {
    "type": "string",
    "pattern": "^(?=[0-9.]*[1-9])[0-9]+(?:\\.[0-9]+)?$",
}
_RATIONALE = {"type": "string", "minLength": 20, "maxLength": 2000}
_CITATIONS = {
    "type": "array",
    "items": {"type": "string", "pattern": "^[a-z][a-z0-9+.-]*://"},
    "minItems": 1,
}


TOOL_SCHEMAS: dict[str, dict[str, Any]] = {
    "price_bond": {
        "type": "object",
        "required": ["isin", "as_of", "portfolio_id"],
        "additionalProperties": False,
        "properties": {
            "isin": _ISIN,
            "as_of": _AS_OF,
            "portfolio_id": _PORTFOLIO_ID,
            "curve_id": {"type": ["integer", "null"]},
        },
    },
    "calculate_risk": {
        "type": "object",
        "required": ["isin", "as_of", "portfolio_id"],
        "additionalProperties": False,
        "properties": {
            "isin": _ISIN,
            "as_of": _AS_OF,
            "portfolio_id": _PORTFOLIO_ID,
            "position_size": _DECIMAL_STRING,
            "include_key_rate_durations": {"type": "boolean"},
            "curve_id": {"type": ["integer", "null"]},
        },
    },
    "create_trade": {
        "type": "object",
        "required": [
            "portfolio_id",
            "isin",
            "side",
            "quantity",
            "price",
            "trade_date",
            "rationale",
            "citations",
        ],
        "additionalProperties": False,
        "properties": {
            "portfolio_id": _PORTFOLIO_ID,
            "isin": _ISIN,
            "side": {"type": "string", "enum": ["BUY", "SELL"]},
            "quantity": _POSITIVE_DECIMAL_STRING,
            "price": _DECIMAL_STRING,
            "trade_date": _AS_OF,
            "settle_date": {"oneOf": [_AS_OF, {"type": "null"}]},
            "currency": {"type": "string", "minLength": 3, "maxLength": 3},
            "counterparty": {"type": ["string", "null"], "maxLength": 200},
            "rationale": _RATIONALE,
            "citations": _CITATIONS,
        },
    },
    "delete_instrument": {
        "type": "object",
        "required": ["isin", "rationale", "citations"],
        "additionalProperties": False,
        "properties": {
            "isin": _ISIN,
            "rationale": _RATIONALE,
            "citations": _CITATIONS,
        },
    },
}


class SchemaViolation(ValueError):
    def __init__(self, tool: str, errors: list[str]):
        super().__init__(f"schema violation for tool {tool!r}: {errors}")
        self.tool = tool
        self.errors = errors


def validate_args(tool: str, args: dict[str, Any]) -> None:
    """Validate ``args`` against the tool's schema. Raises on mismatch.

    Tools without a registered schema return silently — coverage is a
    separate concern surfaced via ``bondfoundry-finos coverage`` so
    operators see which tools still need schemas.
    """
    schema = TOOL_SCHEMAS.get(tool)
    if schema is None:
        return
    try:
        import jsonschema  # lazy import — only required when schemas exist
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "jsonschema package required for MCP arg validation; "
            "install via `uv pip install jsonschema`"
        ) from exc

    # Draft 2020-12 treats ``format`` as an annotation unless a FormatChecker
    # is supplied; pass one so ``"format": "date"`` is enforced.
    validator = jsonschema.Draft202012Validator(
        schema, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER
    )
    errors = [e.message for e in validator.iter_errors(args)]
    if errors:
        raise SchemaViolation(tool, errors)


def tools_with_schemas() -> list[str]:
    return sorted(TOOL_SCHEMAS)


def tools_missing_schemas(known_tools: list[str]) -> list[str]:
    return [t for t in known_tools if t not in TOOL_SCHEMAS]


__all__ = [
    "TOOL_SCHEMAS",
    "SchemaViolation",
    "tools_missing_schemas",
    "tools_with_schemas",
    "validate_args",
]
