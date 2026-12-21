---
description: QuantLib pricing backend — installation, parity tolerances, and the swap path away from the toy engines.
---

# QuantLib pricing backend

BondFoundry ships two pricing engines side-by-side:

| Backend | When to use | Performance | Coverage |
|---|---|---|---|
| `toy` (default) | CI, demos, FINOS reference implementation tour | very fast (<1ms per bond) | ACT/ACT ISDA, ACT/360, ACT/365, 30/360, 30E/360, per-currency settlement lag and holidays, single-currency |
| `quantlib` | Production deployments with regulatory or accounting use | ~5-15ms per bond | ACT/ACT (ISDA / AFB / ICMA), SIFMA / TARGET2 / JPX / BOE calendars, Brent YTM solver, KRD, callables, FRNs |

For what the default built-in engine computes for settlement, curves, accrued interest, annual yield, and risk, see [Pricing conventions](../concepts/pricing-conventions.md).

Selection is one environment variable:

```bash
export BONDFOUNDRY_PRICING_BACKEND=quantlib
uv sync --extra quantlib   # 50 MB wheel; one-time
```

When QuantLib isn't importable but the env asks for it, the engine
fails loud at startup. There is no silent fallback — adopters who opt
in want to know if the wheel didn't install in their environment.

## What the swap touches

- Day-count conventions per currency / sector (see
  `bondfoundry/pricing_quantlib/conventions.py`)
- Settlement calendars: `SIFMA`, `TARGET2`, `JPX`, `BankOfEngland`, `SIX`
- Zero / par curves built via `ql.ZeroCurve`
- Pricing via `ql.FixedRateBond` + `ql.DiscountingBondEngine`
- DV01 via curve perturbation (1bp parallel)
- KRD via per-tenor curve perturbation
- Nelson-Siegel + parallel + twist shifts (`scenarios.py`)
- FX conversion for cross-currency materiality (`fx.py`)

## Parity tolerances

We track parity against published QuantLib reference examples in
`packages/bondfoundry_engine/tests/parity/quantlib_examples/`. The
tolerance budget per asset class:

| Class | Clean | DV01 | KRD |
|---|---|---|---|
| US vanilla treasury | < 1e-6 | < 1e-4 | < 5e-4 |
| EUR sovereign | < 1e-6 | < 1e-4 | < 5e-4 |
| GBP gilt | < 1e-6 | < 1e-4 | < 5e-4 |
| JPY JGB | < 1e-6 | < 1e-4 | < 5e-4 |
| Callable bond | < 1e-5 | < 5e-4 | n/a |
| FRN | < 1e-5 | < 5e-4 | n/a |
| Inflation-linked | < 1e-5 | < 5e-4 | n/a |

Failures in the parity test suite are gating — a regression in
day-count handling rolls back the backend swap before it can hit prod.

## What's *not* in v0.3.0

The QuantLib adapters cover vanilla fixed-rate bonds and their risk
metrics. Callable / putable / FRN / inflation-linked schedule support
is scaffolded but parity-tested only against a small internal example
set. A production deployment validating against the regulator-published
reference bonds is the gate for moving those to "fully parity-tested."

## FINOS AIGF coverage

The pricing backend swap doesn't change the governance surface — the
gate, audit chain, eval batteries, and evidence pack are backend-
agnostic. The QuantLib swap demonstrates the workload is non-trivial
enough to survive contact with regulated bond math, supporting the
claim that the governance plumbing scales beyond a toy demo.
