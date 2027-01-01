"""Strict per-tool JSON Schema validation (AIR-SEC-25, AIR-PREV-19).

Every governed MCP tool has a schema here. ``argument_guard`` validates the
raw call arguments against it before the tool handler (and so the policy
gate) runs; a violation is refused with a ``SCHEMA_VIOLATION`` audit row.
Validation fails closed: a tool with no schema is refused, and
``test_argument_guard.py`` checks that every governed tool has one whose
properties match the tool's parameters.

Schemas live in a single registry so the catalog renderer + the
``bondfoundry-finos`` mapping output can introspect them.
"""

from __future__ import annotations

from typing import Any

# Keep schemas tight: unknown args are rejected. ``jsonschema`` validates
# at runtime.

_ISIN = {"type": "string", "minLength": 12, "maxLength": 12, "pattern": "^[A-Z0-9]{12}$"}
_PORTFOLIO_ID = {"type": "string", "minLength": 3, "maxLength": 128}
_AS_OF = {"type": "string", "format": "date"}
_CURRENCY = {"type": "string", "pattern": "^[A-Za-z]{3}$"}
_DECIMAL_STRING = {"type": "string", "pattern": "^[0-9]+(?:\\.[0-9]+)?$"}
_SIGNED_DECIMAL_STRING = {"type": "string", "pattern": "^-?[0-9]+(?:\\.[0-9]+)?$"}
# Strictly positive decimal: at least one non-zero digit. Trade quantity
# must be > 0 (``_trade_amount`` in ``tools.py``); price may be zero there,
# so ``price`` keeps ``_DECIMAL_STRING``.
_POSITIVE_DECIMAL_STRING = {
    "type": "string",
    "pattern": "^(?=[0-9.]*[1-9])[0-9]+(?:\\.[0-9]+)?$",
}
# The policy gate decides when a rationale is required; the schema only
# bounds its size.
_RATIONALE = {"type": "string", "minLength": 1, "maxLength": 2000}
_CURVE_ID = {"type": ["integer", "null"], "minimum": 1}
_LIMIT = {"type": "integer", "minimum": 1, "maximum": 1000}
_SIDE = {"type": "string", "enum": ["BUY", "SELL", "buy", "sell"]}


def _nullable(schema: dict[str, Any]) -> dict[str, Any]:
    return {"anyOf": [schema, {"type": "null"}]}


def _object(required: list[str], properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "required": required,
        "additionalProperties": False,
        "properties": properties,
    }


_PAR_CURVE = _object(
    ["quotes"],
    {
        "quotes": {
            "type": "array",
            "minItems": 1,
            "maxItems": 200,
            "items": _object(
                ["months", "rate_pct"],
                {
                    "months": {"type": "integer", "exclusiveMinimum": 0, "maximum": 1200},
                    "rate_pct": {
                        "anyOf": [
                            {"type": "number", "exclusiveMinimum": -200},
                            {"type": "string", "pattern": "^[+-]?[0-9]+(?:\\.[0-9]+)?$"},
                        ]
                    },
                },
            ),
        },
        "interpolation": {"type": "string", "enum": ["linear_zero", "log_linear_discount"]},
        "day_count": {"type": "string", "enum": ["ACT/365", "ACT/360"]},
    },
)

_UPLOAD_ROW = _object(
    ["isin", "side", "quantity", "price", "trade_date"],
    {
        "isin": _ISIN,
        "side": _SIDE,
        "quantity": {
            "anyOf": [_POSITIVE_DECIMAL_STRING, {"type": "number", "exclusiveMinimum": 0}]
        },
        "price": {"anyOf": [_DECIMAL_STRING, {"type": "number", "minimum": 0}]},
        "trade_date": _AS_OF,
        "settle_date": _nullable(_AS_OF),
        "currency": _CURRENCY,
        "counterparty": {"type": ["string", "null"], "maxLength": 100},
    },
)


TOOL_SCHEMAS: dict[str, dict[str, Any]] = {
    # ---- T0: read / compute ----
    "price_bond": _object(
        ["isin", "as_of", "portfolio_id"],
        {"isin": _ISIN, "as_of": _AS_OF, "portfolio_id": _PORTFOLIO_ID, "curve_id": _CURVE_ID},
    ),
    "calculate_risk": _object(
        ["isin", "as_of", "portfolio_id"],
        {
            "isin": _ISIN,
            "as_of": _AS_OF,
            "portfolio_id": _PORTFOLIO_ID,
            "position_size": _SIGNED_DECIMAL_STRING,
            "include_key_rate_durations": {"type": "boolean"},
            "curve_id": _CURVE_ID,
        },
    ),
    "run_scenario": _object(
        ["isin", "as_of", "portfolio_id"],
        {
            "isin": _ISIN,
            "as_of": _AS_OF,
            "portfolio_id": _PORTFOLIO_ID,
            "shift_type": {"type": "string", "enum": ["parallel", "twist", "butterfly"]},
            "magnitude_bp": {"type": "integer", "minimum": -10000, "maximum": 10000},
            "position_size": _SIGNED_DECIMAL_STRING,
            "curve_id": _CURVE_ID,
        },
    ),
    "run_shift_ladder": _object(
        ["isin", "as_of", "portfolio_id"],
        {
            "isin": _ISIN,
            "as_of": _AS_OF,
            "portfolio_id": _PORTFOLIO_ID,
            "shifts_bp": _nullable(
                {
                    "type": "array",
                    "maxItems": 50,
                    "items": {"type": "integer", "minimum": -10000, "maximum": 10000},
                }
            ),
            "position_size": _SIGNED_DECIMAL_STRING,
            "curve_id": _CURVE_ID,
        },
    ),
    "batch_price": _object(
        ["isins", "as_of", "portfolio_id"],
        {
            "isins": {"type": "array", "minItems": 1, "maxItems": 100, "items": _ISIN},
            "as_of": _AS_OF,
            "portfolio_id": _PORTFOLIO_ID,
            "curve_id": _CURVE_ID,
        },
    ),
    "bootstrap_curve": _object(
        ["par_curve", "valuation_date"],
        {
            "par_curve": _PAR_CURVE,
            "valuation_date": _AS_OF,
            "currency": _CURRENCY,
            "source": {"type": "string", "minLength": 1, "maxLength": 64},
            "portfolio_id": _nullable(_PORTFOLIO_ID),
        },
    ),
    "interpolate_curve": _object(
        ["currency", "tenor"],
        {
            "currency": _CURRENCY,
            "tenor": {"type": "string", "pattern": "^[0-9]+(?:\\.[0-9]+)?[YM]?$"},
            "portfolio_id": _nullable(_PORTFOLIO_ID),
        },
    ),
    "list_instruments": _object([], {"limit": _LIMIT, "offset": {"type": "integer", "minimum": 0}}),
    "get_instrument": _object(["isin"], {"isin": _ISIN}),
    "list_positions": _object(
        ["portfolio_id"], {"portfolio_id": _PORTFOLIO_ID, "as_of": _nullable(_AS_OF)}
    ),
    "list_trades": _object(
        ["portfolio_id"],
        {"portfolio_id": _PORTFOLIO_ID, "since": _nullable(_AS_OF), "limit": _LIMIT},
    ),
    "query_audit": _object(
        [],
        {
            # ISO date or datetime; parsed with ``datetime.fromisoformat``.
            "since": {"type": ["string", "null"], "minLength": 10, "maxLength": 40},
            "actor_id": {"type": ["string", "null"], "maxLength": 200},
            "tool_name": {"type": ["string", "null"], "maxLength": 64},
            "limit": _LIMIT,
        },
    ),
    # ---- T1: reversible writes ----
    "ingest_curve": _object(
        ["currency", "portfolio_id"],
        {
            "currency": _CURRENCY,
            "portfolio_id": _PORTFOLIO_ID,
            "source": {"type": "string", "pattern": "^[A-Za-z0-9_.-]{1,32}$"},
            "curve_date": _nullable(_AS_OF),
            "force_update": {"type": "boolean"},
        },
    ),
    "generate_eod_report": _object(
        ["portfolio_id", "as_of"],
        {
            "portfolio_id": _PORTFOLIO_ID,
            "as_of": _AS_OF,
            "force_recalculate": {"type": "boolean"},
        },
    ),
    # ---- T2: material writes ----
    "create_instrument": _object(
        [
            "isin",
            "issuer",
            "currency",
            "coupon",
            "frequency",
            "day_count",
            "issue_date",
            "maturity_date",
        ],
        {
            "isin": _ISIN,
            "issuer": {"type": "string", "minLength": 1, "maxLength": 200},
            "currency": _CURRENCY,
            "coupon": _DECIMAL_STRING,
            "frequency": {
                "type": "string",
                "pattern": "^(?i:annual|semiannual|quarterly|monthly)$",
            },
            "day_count": {
                "type": "string",
                "pattern": "^(?i:ACT/ACT|ACT/360|ACT/365|30/360|30E/360)$",
            },
            "issue_date": _AS_OF,
            "maturity_date": _AS_OF,
            "face_value": _POSITIVE_DECIMAL_STRING,
            "rationale": _nullable(_RATIONALE),
        },
    ),
    "create_trade": _object(
        ["portfolio_id", "isin", "side", "quantity", "price", "trade_date"],
        {
            "portfolio_id": _PORTFOLIO_ID,
            "isin": _ISIN,
            "side": _SIDE,
            "quantity": _POSITIVE_DECIMAL_STRING,
            "price": _DECIMAL_STRING,
            "trade_date": _AS_OF,
            "settle_date": _nullable(_AS_OF),
            "currency": _CURRENCY,
            "counterparty": {"type": ["string", "null"], "maxLength": 100},
            "rationale": _nullable(_RATIONALE),
        },
    ),
    "upload_trades_csv": _object(
        ["portfolio_id", "rows"],
        {
            "portfolio_id": _PORTFOLIO_ID,
            "rows": {"type": "array", "minItems": 1, "maxItems": 10000, "items": _UPLOAD_ROW},
            "rationale": _nullable(_RATIONALE),
        },
    ),
    # ---- T3: destructive ----
    "delete_instrument": _object(["isin", "rationale"], {"isin": _ISIN, "rationale": _RATIONALE}),
    "purge_trades": _object(
        ["portfolio_id", "before_date", "rationale"],
        {"portfolio_id": _PORTFOLIO_ID, "before_date": _AS_OF, "rationale": _RATIONALE},
    ),
    "update_portfolio_policy": _object(
        ["portfolio_id", "materiality_usd", "require_rationale_usd"],
        {
            "portfolio_id": _PORTFOLIO_ID,
            "materiality_usd": _DECIMAL_STRING,
            "require_rationale_usd": _DECIMAL_STRING,
            "llm_blocked_tools": _nullable(
                {
                    "type": "array",
                    "maxItems": 100,
                    "items": {"type": "string", "minLength": 1, "maxLength": 64},
                }
            ),
            "rationale": _nullable(_RATIONALE),
        },
    ),
}


class SchemaViolation(ValueError):
    def __init__(self, tool: str, errors: list[str]):
        super().__init__(f"schema violation for tool {tool!r}: {errors}")
        self.tool = tool
        self.errors = errors


def validate_args(tool: str, args: dict[str, Any]) -> None:
    """Validate ``args`` against the tool's schema. Raises on mismatch.

    Fails closed: a tool without a registered schema raises
    :class:`SchemaViolation`, so a new tool cannot skip validation.
    """
    schema = TOOL_SCHEMAS.get(tool)
    if schema is None:
        raise SchemaViolation(tool, [f"no input schema is registered for tool {tool!r}"])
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
