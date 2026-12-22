"""MCP schema validation enforces date formats and positive trade quantity."""

from __future__ import annotations

from typing import Any

import pytest
from bondfoundry.mcp_server.schema import SchemaViolation, validate_args


def _trade(**overrides: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "portfolio_id": "demo:treasury",
        "isin": "US10YT3Y2034",
        "side": "BUY",
        "quantity": "1000",
        "price": "99.5",
        "trade_date": "2026-05-28",
        "rationale": "Rebalance duration toward the benchmark target.",
        "citations": ["https://example.com/policy"],
    }
    args.update(overrides)
    return args


def test_valid_trade_passes() -> None:
    validate_args("create_trade", _trade())
    validate_args("create_trade", _trade(settle_date="2026-05-30"))
    validate_args("create_trade", _trade(settle_date=None))


@pytest.mark.parametrize("bad", ["not-a-date", "2026-13-01", "2026-02-30", "28/05/2026"])
def test_invalid_as_of_rejected(bad: str) -> None:
    with pytest.raises(SchemaViolation):
        validate_args(
            "price_bond",
            {"isin": "US10YT3Y2034", "as_of": bad, "portfolio_id": "demo:treasury"},
        )


@pytest.mark.parametrize("field", ["trade_date", "settle_date"])
def test_invalid_trade_dates_rejected(field: str) -> None:
    with pytest.raises(SchemaViolation):
        validate_args("create_trade", _trade(**{field: "2026-02-30"}))


@pytest.mark.parametrize("qty", ["0", "0.0", "000", "0.000"])
def test_zero_quantity_rejected(qty: str) -> None:
    with pytest.raises(SchemaViolation):
        validate_args("create_trade", _trade(quantity=qty))


@pytest.mark.parametrize("qty", ["1", "0.5", "10.0", "1000000", "0.001"])
def test_positive_quantity_accepted(qty: str) -> None:
    validate_args("create_trade", _trade(quantity=qty))


@pytest.mark.parametrize("qty", ["-1", "1.", ".5", "1e3", ""])
def test_malformed_quantity_rejected(qty: str) -> None:
    with pytest.raises(SchemaViolation):
        validate_args("create_trade", _trade(quantity=qty))


def test_zero_price_still_accepted() -> None:
    # The create_trade tool accepts a zero price (``allow_zero=True``).
    validate_args("create_trade", _trade(price="0"))
