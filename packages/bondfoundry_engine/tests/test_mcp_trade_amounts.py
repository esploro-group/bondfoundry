"""Trade quantities and prices from MCP tools are checked before the gate sizes them."""

from __future__ import annotations

from decimal import Decimal

import pytest
from bondfoundry.mcp_server.tools import _trade_amount


@pytest.mark.parametrize("value", ["-1", "0", "NaN", "Infinity", "abc", None, ""])
def test_quantity_must_be_positive_and_finite(value: object) -> None:
    with pytest.raises(ValueError, match="quantity must be"):
        _trade_amount(value, "quantity")


@pytest.mark.parametrize("value", ["-0.01", "NaN", "-Infinity", "x"])
def test_price_must_be_finite_and_not_negative(value: object) -> None:
    with pytest.raises(ValueError, match="price must be"):
        _trade_amount(value, "price", allow_zero=True)


def test_valid_amounts_parse() -> None:
    assert _trade_amount("1000000", "quantity") == Decimal("1000000")
    assert _trade_amount(98.5, "price", allow_zero=True) == Decimal("98.5")
    assert _trade_amount("0", "price", allow_zero=True) == Decimal("0")
