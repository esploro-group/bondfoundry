"""Regression tests for ECB SV_C_YM spot rates."""

from datetime import date
from decimal import Decimal
from math import exp
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from bondfoundry.integrations.curve_providers import ECBCurveProvider


@pytest.mark.asyncio
async def test_ecb_spot_discount_factors():
    provider = ECBCurveProvider()
    provider.TENORS = {"3M": Decimal("0.25"), "2Y": Decimal(2), "10Y": Decimal(10)}
    client = AsyncMock()
    client.get.side_effect = [
        httpx.Response(200, json={"dataSets": [{"series": {"0": {"observations": {"0": [rate]}}}}]})
        for rate in (-0.5, 2.0, 3.5)
    ]
    with patch("httpx.AsyncClient") as factory:
        factory.return_value.__aenter__.return_value = client
        curve = await provider.get_curve(date(2024, 1, 15), "EUR")

    assert curve is not None
    assert curve.type == "SPOT"
    assert curve.compounding == "continuous"
    for term, rate in [(0.25, -0.005), (2, 0.02), (10, 0.035)]:
        # Independent hand conversion: a continuously compounded rate r is
        # the annual rate exp(r) - 1, and both must give exp(-r * t).
        annual = exp(rate) - 1
        assert float(curve.get_rate(Decimal(term))) == pytest.approx(rate, abs=1e-12)
        factor = float(curve.discount_factor(Decimal(term)))
        assert factor == pytest.approx(exp(-rate * term), abs=1e-12)
        assert factor == pytest.approx(1 / (1 + annual) ** term, abs=1e-12)
