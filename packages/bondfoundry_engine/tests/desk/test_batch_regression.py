"""Every run_batch column for the seeded batch_risk.py --positions 200 book and edge cases."""

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

from bondfoundry.desk import analytics
from bondfoundry.desk.cli import load_curves, run_batch, write_rows
from bondfoundry.engines.cashflow import coupon_schedule

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_seeded_batch_matches_main(tmp_path: Path) -> None:
    valuation = date(2024, 12, 16)
    curves = load_curves(FIXTURES.parents[3] / "examples/data/demo_curves.csv", valuation)
    actual = run_batch(FIXTURES / "batch_positions.csv", valuation, curves, None)
    with (FIXTURES / "batch_expected.csv").open(newline="") as stream:
        reader = csv.DictReader(stream)
        assert reader.fieldnames == list(actual[0])
        expected = list(reader)
    assert len(actual) == len(expected) == 200
    for row, reference in zip(actual, expected, strict=True):
        assert row == {**reference, "error": None}, row["isin"]
    # The CLI converts strings to numeric columns on export.
    write_rows(actual, tmp_path / "actual.csv", valuation)
    write_rows(expected, tmp_path / "expected.csv", valuation)
    assert (tmp_path / "actual.csv").read_bytes() == (tmp_path / "expected.csv").read_bytes()


def test_schedule_clips_at_each_month_end() -> None:
    issue, dates = coupon_schedule(date(2024, 3, 31), date(2024, 1, 30), 1)
    assert issue == date(2024, 1, 29)
    assert dates == (date(2024, 2, 29), date(2024, 3, 31))


def test_zero_term_is_not_maturity() -> None:
    terms = analytics.BondTerms(
        coupon_pct=Decimal("0"), maturity_date=date(2024, 12, 31), day_count="30/360"
    )
    market = analytics.MarketInput(flat_yield_pct=Decimal("4"))
    valuation = date(2024, 12, 26)
    assert (
        analytics.price(terms, market, valuation, settlement_date=date(2024, 12, 30))["ytm_pct"]
        == "0.0000"
    )
    assert (
        analytics.price(terms, market, valuation, settlement_date=date(2024, 12, 31))["ytm_pct"]
        is None
    )


def test_discounts_are_local_to_currency_and_batch(tmp_path: Path) -> None:
    book = tmp_path / "mixed.csv"
    currencies = ["USD", "EUR", "JPY", "USD"]
    book.write_text(
        "currency,coupon_pct,maturity_date,notional,face_value\n"
        + "".join(f"{ccy},3.125,2032-08-31,150000,137\n" for ccy in currencies)
    )
    valuation = date(2024, 12, 16)
    curves = {
        ccy: [analytics.CurveNode(tenor_years=Decimal(5), rate_pct=Decimal(rate))]
        for ccy, rate in [("USD", 4), ("EUR", 2)]
    }
    for flat in (None, Decimal("3.5")):
        rows = run_batch(book, valuation, curves, flat)
        for ccy, row in zip(currencies, rows, strict=True):
            if flat is None and ccy not in curves:
                assert "no JPY curve" in row["error"]
                continue
            market = (
                analytics.MarketInput(curve=curves[ccy])
                if flat is None
                else analytics.MarketInput(flat_yield_pct=flat)
            )
            terms = analytics.BondTerms(
                currency=ccy,
                coupon_pct=Decimal("3.125"),
                maturity_date=date(2032, 8, 31),
                face_value=Decimal(137),
            )
            quoted = analytics.price(terms, market, valuation)
            risk = analytics.risk(terms, market, valuation, Decimal(150000))
            assert row["error"] is None
            for key in ("clean_price", "dirty_price", "accrued_interest", "ytm_pct"):
                assert row[key] == quoted[key]
            for key in ("market_value", "dv01", "modified_duration", "convexity"):
                assert row[key] == risk[key]


def test_batch_edge_cases_match_main(tmp_path: Path) -> None:
    # One day from settlement to maturity, zero coupon and deep discount.
    valuation = date(2024, 12, 16)
    curves = load_curves(FIXTURES.parents[3] / "examples/data/demo_curves.csv", valuation)
    rows = run_batch(FIXTURES / "batch_edges.csv", valuation, curves, None)
    assert len(rows) == 3 and all(row["error"] is None for row in rows)
    out = tmp_path / "edges.csv"
    write_rows(rows, out, valuation)
    assert out.read_bytes() == (FIXTURES / "batch_edges_expected.csv").read_bytes()
