#!/usr/bin/env python3
"""Fail CI if the seven day-count theorems use unexpected axioms.

``Audit.lean`` prints the axiom dependencies. Printing alone is easy to miss in a
long CI log, so this helper parses that output and enforces an exact theorem set
and axiom allow-list.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

LEAN_ROOT = Path(__file__).resolve().parents[1]
ALLOWED_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}
EXPECTED_THEOREMS = {
    "BondDayCount." + name
    for name in (
        "thirty360_nonneg",
        "thirty360E_nonneg",
        "thirty360_whole_months",
        "thirty360E_whole_months",
        "variants_differ_iff",
        "thirty360_same_date_zero",
        "thirty360E_same_date_zero",
    )
}
AXIOM_LIST_RE = re.compile(r"depends on axioms:\s*\[([^\]]*)\]")


def _canonical_theorem_name(prefix: str) -> str:
    """Normalize bare or namespace-qualified names, rejecting other namespaces."""
    tokens = prefix.strip().split()
    raw = tokens[-1] if tokens else ""
    name = raw.strip("'\"")
    if name.startswith("BondDayCount."):
        return name
    if "." not in name and name:
        return "BondDayCount." + name
    return name


def main() -> int:
    result = subprocess.run(
        ["lake", "env", "lean", "BondDayCount/Audit.lean"],
        cwd=LEAN_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )

    output = result.stdout + result.stderr
    print(output, end="")

    if result.returncode != 0:
        print(f"::error::Lean axiom audit failed with exit code {result.returncode}")
        return result.returncode

    if "sorryAx" in output:
        print("::error::sorryAx found; proofs must not use sorry/admit.")
        return 1

    reports: dict[str, set[str]] = {}
    duplicates: list[str] = []
    malformed: list[int] = []
    unexpected: set[str] = set()

    for line_number, line in enumerate(output.splitlines(), start=1):
        stripped = line.strip()
        has_list_phrase = "depends on axioms:" in stripped
        has_no_axiom_phrase = "does not depend on any axioms" in stripped.lower()
        if not (has_list_phrase or has_no_axiom_phrase):
            continue

        prefix = (
            stripped.split("depends on axioms:", 1)[0]
            if has_list_phrase
            else re.split(r"does not depend on any axioms", stripped, flags=re.IGNORECASE)[0]
        )
        name = _canonical_theorem_name(prefix)
        if not name:
            malformed.append(line_number)
            continue

        axioms: set[str] = set()
        if has_list_phrase:
            list_match = AXIOM_LIST_RE.search(stripped)
            if not list_match:
                malformed.append(line_number)
                continue
            axioms = {item.strip() for item in list_match.group(1).split(",") if item.strip()}
            unexpected.update(axioms - ALLOWED_AXIOMS)

        if name in reports:
            duplicates.append(name)
        reports[name] = axioms

    missing = sorted(EXPECTED_THEOREMS - set(reports))
    extra = sorted(set(reports) - EXPECTED_THEOREMS)
    if malformed or duplicates or missing or extra:
        print(
            "::error::Axiom report set mismatch: "
            f"expected exactly {len(EXPECTED_THEOREMS)} named theorems. "
            f"missing={missing}, extra={extra}, "
            f"duplicates={sorted(set(duplicates))}, "
            f"malformed_line_numbers={malformed}"
        )
        return 1

    if unexpected:
        print(
            "::error::Unexpected Lean axioms: "
            + ", ".join(sorted(unexpected))
            + ". Allowed: "
            + ", ".join(sorted(ALLOWED_AXIOMS))
        )
        return 1

    print(f"Axiom audit passed: {len(reports)} expected theorems, allow-list only.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
