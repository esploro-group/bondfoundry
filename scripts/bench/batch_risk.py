"""Time the desk's CSV price + risk path, without key rates or a ladder."""

import argparse
import csv
from datetime import date
from decimal import Decimal
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from time import perf_counter

from bondfoundry.desk.cli import load_curves, run_batch

AS_OF = date(2024, 12, 16)
CURVES = Path(__file__).resolve().parents[2] / "examples/data/demo_curves.csv"


def write_book(path: Path, positions: int, seed: int) -> None:
    rng = Random(seed)
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["isin", "coupon_pct", "maturity_date", "currency", "notional"])
        for i in range(positions):
            maturity = date(rng.randint(2026, 2054), rng.randint(1, 12), rng.randint(1, 28))
            coupon = Decimal(rng.randint(1, 64)) / 8
            writer.writerow([f"XX{i:010d}", coupon, maturity, "USD", rng.randint(1, 50) * 100000])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--positions", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=30)
    parser.add_argument("--save-book", type=Path, help="Keep the generated input CSV")
    args = parser.parse_args()
    if args.positions < 1:
        parser.error("--positions must be positive")
    curves = load_curves(CURVES, AS_OF)
    with TemporaryDirectory() as tmp:
        path = args.save_book or Path(tmp) / "positions.csv"
        write_book(path, args.positions, args.seed)
        start = perf_counter()
        rows = run_batch(path, AS_OF, curves, None)
        elapsed = perf_counter() - start
    if len(rows) != args.positions:
        raise SystemExit(f"Expected {args.positions} rows, got {len(rows)}")
    for row in rows:
        if row["error"] or row["ytm_pct"] is None:
            raise SystemExit(
                f"Incomplete result for {row['isin']}: {row['error'] or 'missing yield'}"
            )
    print(f"{len(rows)} positions in {elapsed:.3f}s ({len(rows) / elapsed:.1f} positions/s)")


if __name__ == "__main__":
    main()
