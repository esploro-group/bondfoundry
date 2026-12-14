"""Every run_batch column, captured on bdd78de with batch_risk.py --positions 200."""

import csv
from datetime import date
from pathlib import Path

from bondfoundry.desk.cli import load_curves, run_batch

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_seeded_batch_matches_main() -> None:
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
