# Bond day-count formalization

This Lake project pins the current Python `CashflowEngine._day_count` behavior for
`THIRTY_360` and `THIRTY_E_360`. It intentionally does **not** decide which market
convention is correct; that practitioner review lives in
[issue #11](https://github.com/esploro-group/bondfoundry/issues/11).

## What is proved

- `thirty360_nonneg` and `thirty360E_nonneg`: for valid dates in chronological order,
  the modeled day count is nonnegative.
- `thirty360_whole_months` and `thirty360E_whole_months`: when the start and end days are
  equal and at most 30, each complete month contributes 30 days.
- `variants_differ_iff`: under the transcribed rules, the two conventions differ exactly
  when the start day is below 30 and the end day is 31.
- `thirty360_same_date_zero` and `thirty360E_same_date_zero`: a date against itself has
  zero counted days.

`Examples.lean` checks the examples already pinned by the Python tests. In particular,
the February-end behavior is a formal reading of `cashflow.py` as it currently stands:
the implementation has no special end-of-February adjustment. This is not a claim that
the transcribed behavior matches ISDA definitions, and it does not resolve the
practitioner-review questions in
[issue #11](https://github.com/esploro-group/bondfoundry/issues/11). A future rule
change could alter February month-end starts and is outside issue #120's transcription scope.

## Checks

```bash
lake build
lake env lean BondDayCount/Audit.lean
```

`Audit.lean` reports only Lean's standard axioms for every theorem.

The shared JSON cases are also checked against Python by:

```bash
uv run pytest packages/bondfoundry_engine/tests/unit/test_day_count_lean_cases.py -q
```
