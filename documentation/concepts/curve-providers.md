---
description: Yield curve providers — ECB, US Treasury, CSV, Bloomberg, Refinitiv.
---

# Curve providers

BondFoundry ingests yield curves through a common `CurveProvider` protocol. Built-in implementations:

- **ECB** — continuously compounded EUR spot rates via the ECB Data API.
- **US Treasury** — daily USD par yields from home.treasury.gov, bootstrapped to zero rates.
- **CSV** — for offline / vendored snapshots.

Planned (M8): Bloomberg BVAL, Refinitiv Eikon.

See [Building discount curves](discount-curves.md) for conventions and a sparse example.

Each provider produces a `YieldCurve` with `date`, `currency`, `type` (zero / spot / par / forward), and a list of `CurvePoint(term, rate, maturity_date)`.

Curves persist in `curves` + `curve_points`. The MCP `ingest_curve` tool (T1) enqueues a fastworker job that fetches + writes; the engine reads via `CurveRepository.get_latest_curve(currency)`.

Stale-curve detection runs every 15 minutes via `workers.schedules.stale_curve_sweep` (cron). Stale curves are flagged in the audit feed; `BONDFOUNDRY_STALE_CURVE_AUTOREFRESH=1` opts into auto-refresh.
