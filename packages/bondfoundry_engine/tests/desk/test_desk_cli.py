"""Regression tests for the desk price command."""

import json
from datetime import date
from decimal import Decimal

import pytest
from bondfoundry.desk import analytics, cli

BOND = [
    "price",
    "--coupon",
    "5",
    "--maturity",
    "2028-01-15",
    "--issue",
    "2026-01-15",
    "--day-count",
    "30/360",
    "--valuation-date",
    "2026-01-13",
]
CLEAN = [*BOND, "--clean-price", "100"]


def test_clean_price_json(capsys: pytest.CaptureFixture[str]) -> None:
    terms = analytics.BondTerms(
        coupon_pct=Decimal("5"),
        maturity_date=date(2028, 1, 15),
        issue_date=date(2026, 1, 15),
        day_count="30/360",
    )
    cli.main([*CLEAN, "--json"])
    assert json.loads(capsys.readouterr().out) == analytics.yield_from_price(
        terms, Decimal("100"), date(2026, 1, 13)
    )


def test_clean_price_table(capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(CLEAN)
    output = capsys.readouterr().out
    for field in ("clean_price", "dirty_price", "accrued_interest", "ytm_pct", "settlement_date"):
        assert field in output
    assert "5.0625" in output
    assert "2026-01-15" in output
    assert "dv01" not in output


@pytest.mark.parametrize("flag", ["--flat-yield", "--curves"])
def test_clean_price_excludes_market(flag: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main([*CLEAN, flag, "5"])
    assert exc.value.code == 2
    assert "not allowed with argument --clean-price" in capsys.readouterr().err


def test_price_requires_input(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(BOND)
    assert exc.value.code == 2
    assert "--clean-price" in capsys.readouterr().err


@pytest.mark.parametrize("flag", ["--krd", "--ladder", "--quantlib"])
def test_clean_price_rejects_risk_flags(flag: str) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main([*CLEAN, flag])
    message = str(exc.value)
    assert flag in message and "--clean-price" in message
    assert len(message.splitlines()) == 1
