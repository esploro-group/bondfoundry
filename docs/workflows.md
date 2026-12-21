# Workflows

This guide explains the primary operational workflows implemented in BondFoundry. Each section covers the trigger, steps, and outputs, helping contributors reason about orchestration and testing.

## Authentication

All API endpoints (except health checks) require authentication in production mode.

### API Key Authentication

Include the `X-API-Key` header with a valid API key:

```bash
curl -X GET http://localhost:8000/api/v1/instruments/ \
  -H "X-API-Key: your-api-key"
```

### Configuration

API keys are configured via the `API_KEYS` environment variable (comma-separated):

```bash
export API_KEYS="key1,key2,key3"
```

### Unauthenticated Endpoints

The following endpoints do not require authentication:
- `GET /health` - Health check
- `GET /metrics` - Prometheus metrics (restrict via network policy in production)

### Rate Limiting

Requests are rate-limited per IP address. Rate limit headers are returned:
- `X-RateLimit-Limit` - Maximum requests per minute
- `X-RateLimit-Remaining` - Remaining requests in current window

## 1. Trade Ingestion
**Triggers:**
- REST `POST /api/v1/trades/`
- CSV upload `POST /api/v1/trades/upload-csv`
- Queue consumer receiving trade events

The REST and CSV routes run every trade (every row, for bulk and CSV) through the
policy gate before booking it. Above-materiality trades from agent or engine actors
return `202` with an `approval_id` and are not booked; denied trades return `403`
with the policy clause. Humans above the rationale threshold send a `rationale` field
(or CSV column). See `documentation/for-engineers/adding-a-trade-feed.md`.

**API Example:**
```bash
# Create a trade
curl -X POST http://localhost:8000/api/v1/trades/ \
  -H "Content-Type: application/json" \
  -H "X-API-Key: your-api-key" \
  -d '{
    "portfolio_id": "PORTFOLIO_001",
    "isin": "US912828XG55",
    "trade_date": "2024-01-15",
    "settle_date": "2024-01-17",
    "side": "buy",
    "quantity": 1000000,
    "price": 99.50
  }'
```

**Response:**
```json
{
  "id": 1,
  "portfolio_id": "PORTFOLIO_001",
  "isin": "US912828XG55",
  "trade_date": "2024-01-15",
  "settle_date": "2024-01-17",
  "side": "buy",
  "quantity": 1000000,
  "price": 99.50,
  "created_at": "2024-01-15T10:30:00Z"
}
```

**Steps:**
1. Validate payload with Pydantic schemas (side, quantity, ISIN, portfolio, dates).
2. Persist trade rows to Postgres.
3. Emit an event/enqueue job to recompute positions or flag EOD recalculation.
4. Optionally update intraday positions immediately for low-latency views.

**Outputs:**
- New trade records.
- Position delta jobs queued.
- Audit logs referencing ingestion source.

## 2. Position Aggregation
**Trigger:** Trade ingestion event or scheduled EOD run.

**Steps:**
1. Fetch trades for `(portfolio, isin)` up to the `as_of` date.
2. Sum signed quantities and compute net position.
3. Store/update `Position` rows with quantity and optional cost basis.

**Outputs:**
- Updated `positions` table for target portfolios.
- Metrics used downstream by pricing/risk jobs.

## 3. End-of-Day (EOD) Risk
**Trigger:** API call `POST /api/v1/reports/eod` or scheduled cron.

**API Example:**
```bash
# Run EOD valuation
curl -X POST http://localhost:8000/api/v1/reports/eod \
  -H "Content-Type: application/json" \
  -H "X-API-Key: your-api-key" \
  -d '{
    "portfolio_id": "PORTFOLIO_001",
    "as_of": "2024-01-15",
    "force_recalculate": false
  }'
```

**Response:**
```json
{
  "report_id": 123,
  "portfolio_id": "PORTFOLIO_001",
  "as_of": "2024-01-15",
  "status": "completed",
  "total_market_value": "100000000.00",
  "total_dv01": "8500.0000",
  "position_count": 50,
  "successful": 50,
  "failed": 0,
  "errors": []
}
```

**Steps:**
1. API receives request or worker pulls queued job.
2. Load positions for portfolio as of the specified date.
3. For each position:
   - Build cashflows from instrument definition (handles fixed, floating, and zero coupon bonds).
   - Interpolate yield curve and price the bond (clean, dirty, accrued interest).
   - Compute full risk measures: DV01, duration, convexity, spread DV01 (CS01).
4. Aggregate totals (market value, DV01) and persist report plus per-instrument entries.
5. Return report with status and summary metrics.

**Outputs:**
- `reports` row of type `eod`.
- `report_items` rows per instrument (includes convexity and spread_dv01).
- Summary with total market value and risk metrics.

## 4. Scenario Analysis
**Trigger:** `POST /api/v1/reports/scenario` or `POST /api/v1/pricing/scenario`.

**API Example (Portfolio Scenario):**
```bash
# Run +100bp parallel shift scenario
curl -X POST http://localhost:8000/api/v1/reports/scenario \
  -H "Content-Type: application/json" \
  -d '{
    "portfolio_id": "PORTFOLIO_001",
    "as_of": "2024-01-15",
    "shift_type": "parallel",
    "magnitude_bp": 100
  }'
```

**Response:**
```json
{
  "report_id": 124,
  "portfolio_id": "PORTFOLIO_001",
  "as_of": "2024-01-15",
  "scenario_name": "parallel +100bp",
  "shift_type": "parallel",
  "magnitude_bp": 100,
  "base_value": "100000000.00",
  "scenario_value": "91500000.00",
  "total_pnl": "-8500000.00",
  "pnl_percent": "-8.50",
  "position_count": 50
}
```

**API Example (Single Bond Scenario):**
```bash
# Run scenario on single bond
curl -X POST http://localhost:8000/api/v1/pricing/scenario \
  -H "Content-Type: application/json" \
  -d '{
    "isin": "US912828XG55",
    "as_of": "2024-01-15",
    "shift_type": "parallel",
    "magnitude_bp": 100,
    "position_size": 1000000
  }'
```

**Steps:**
1. Validate scenario spec (shift magnitude/direction, curve bucket, optional custom shocks).
2. Duplicate base curve and apply transformation (parallel shift, twist, butterfly).
3. Reprice affected positions with shifted curve.
4. Compute P&L deltas relative to base case; persist in `reports` table as `scenario` type.

**Outputs:**
- Scenario report with aggregated P&L and per-instrument breakdown.
- Traceable job metadata for reproducibility.

## 5. Market Data Ingestion
**Trigger:** Scheduler (APScheduler or cron) or manual API call `POST /api/v1/curves/ingest`.

**API Example:**
```bash
# Ingest curve for EUR using mock provider
curl -X POST http://localhost:8000/api/v1/curves/ingest \
  -H "Content-Type: application/json" \
  -d '{
    "currency": "EUR",
    "source": "mock",
    "force_update": false
  }'
```

**Response:**
```json
{
  "success": true,
  "curve_id": 45,
  "currency": "EUR",
  "curve_date": "2024-01-15",
  "points_count": 12,
  "message": "Curve ingested successfully"
}
```

**Steps:**
1. Resolve provider implementation based on request (e.g., `ecb`, `mock`, `static_csv`).
2. Fetch raw data (HTTP, file, cached payload).
3. Parse into normalized curve points.
4. Store `Curve` header + `CurvePoint` rows for specified date/currency.
5. Optionally trigger downstream pricing recalculations or cache invalidations.

**Outputs:**
- Fresh curve entries ready for pricing.
- Provider diagnostics captured for data-quality monitoring.

## 6. Reporting Consumption
**Trigger:** REST `GET /api/v1/reports/` or UI dashboard polling.

**API Example:**
```bash
# Get specific report with all items
curl http://localhost:8000/api/v1/reports/123

# Get latest EOD for a portfolio
curl "http://localhost:8000/api/v1/reports/portfolio/PORTFOLIO_001/latest?report_type=eod"

# List reports with filters
curl "http://localhost:8000/api/v1/reports/?portfolio_id=PORTFOLIO_001&as_of=2024-01-15"
```

**Response (Report with Items):**
```json
{
  "id": 123,
  "portfolio_id": "PORTFOLIO_001",
  "as_of": "2024-01-15",
  "type": "eod",
  "status": "completed",
  "payload": {
    "total_market_value": "100000000.00",
    "total_dv01": "8500.0000"
  },
  "created_at": "2024-01-15T18:30:00Z",
  "items": [
    {
      "id": 1,
      "isin": "US912828XG55",
      "quantity": 1000000,
      "clean_price": "99.5000",
      "dirty_price": "100.2500",
      "market_value": "1002500.00",
      "dv01": "85.0000",
      "duration": "4.5000",
      "convexity": "0.2500",
      "spread_dv01": "85.0000"
    }
  ]
}
```

**Steps:**
1. Query `reports`/`report_items` for requested portfolio/date.
2. Return serialized JSON with totals, per-instrument metrics, and metadata (job ID, run timestamp).
3. UI renders tables/graphs; notebooks consume same API for reproducible analytics.

**Outputs:**
- Client-visible risk summaries.
- Consistent API contract powering UI/notebooks.

## 7. Risk Calculations

BondFoundry provides comprehensive risk analytics through the pricing API.

### Single Bond Risk
```bash
# Get full risk metrics for a bond
curl -X POST http://localhost:8000/api/v1/pricing/risk \
  -H "Content-Type: application/json" \
  -d '{
    "isin": "US912828XG55",
    "as_of": "2024-01-15",
    "position_size": 1000000
  }'
```

**Response:**
```json
{
  "isin": "US912828XG55",
  "as_of": "2024-01-15",
  "dv01": 45.23,
  "duration": 4.52,
  "convexity": 23.45,
  "spread_dv01": 45.23,
  "position_size": 1000000
}
```

### Risk Metrics Explained

| Metric | Description |
| --- | --- |
| `dv01` | Dollar value change for 1bp parallel rate shift |
| `duration` | Modified duration (percentage price sensitivity) |
| `convexity` | Second-order price sensitivity (curvature) |
| `spread_dv01` | Dollar value change for 1bp spread widening (CS01) |
| `key_rate_durations` | Bucket-by-bucket sensitivity analysis |

### Rate and spread shocks

`spread_dv01` (CS01) is half the difference between the PV at −1bp and
+1bp of additional discount spread, holding the benchmark and projected
coupons fixed. Positive means a loss on widening. The risk tools bump around
zero additional spread, not around a spread inferred from a traded price.
For a fixed-rate bullet on a flat curve, agreement with parallel DV01 within
1% is a sanity check: neither shock changes the coupons. The fixed/zero
coupon desk reuses the spread revaluations for parallel DV01.

For a floating-rate note, the governed risk engine uses one curve for
projection and discounting. A rate shock changes the forward return between
future reset and payment dates; a spread shock does not. The contractual
margin stays fixed in both. Resets occur at coupon period starts. A period
already started at settlement retains the cashflow engine's assumed 4%
reference rate, not a historical fixing. This projection is specific to risk;
it does not supply a fixing history or a separate forwarding curve.

### Desk spreads from a clean price

For a fixed-rate or zero-coupon bullet, pass `spreads` a clean price per 100.
The desk adds accrued interest at settlement and solves for the annual yield
and Z-spread using the same remaining cash flows. All spreads are in basis points.

```bash
uv run bondfoundry-desk spreads --coupon 4.25 --maturity 2033-11-15 --clean-price 98.50 \
  --curves examples/data/demo_curves.csv --valuation-date 2024-12-17 --json
```

With the default ACT/ACT (ISDA) discounting, this example returns `g_spread_bp`
31.7684 and `z_spread_bp` 30.4517.
Add `--swap-curves` with a second CSV in either supported curve layout for
I-spread. The CLI reports the file name and, for dated curves, the latest
observation on or before valuation for the bond currency. A flat yield in
percent (`--flat-yield`) can stand in for the benchmark.

The desk MCP tool `bond_spreads` takes the same `bond`, `valuation_date` and
`curve` or `flat_yield_pct` inputs as `price_bond`, plus `clean_price`.
Set `curve_name`, `source` and `curve_date` to identify the benchmark.
Optional `swap_market` accepts the same curve inputs and labels, for example
`{"curve_name": "USD swaps", "flat_yield_pct": 4.5}`. Unknown observation
dates are null, not inferred from the valuation date.

- **G-spread** subtracts the supplied benchmark rate from the yield. The desk
  uses the settlement-to-maturity tenor (`benchmark_tenor_years`), interpolating
  linearly between rates and holding the endpoint rate flat outside the curve.
  It does not select the nearest on-the-run security. Check `benchmark` to see
  which curve was used.
- **I-spread** uses the same tenor and method on an explicit `swap_market`.
  Without a swap curve the result omits I-spread.
- **Z-spread** adds a constant to every supplied zero rate so the discounted
  cash flows match the dirty price. The result reports the solver tolerance
  and iteration cap.

`rate_basis` applies to the yield and **both** input curves: annual compounding
with the bond's day count (default ACT/ACT), regardless of coupon frequency.
Convert quotes on other bases before calling the desk. For example, with the
same day count a nominal 4% compounded semiannually is 4.04% annual, not 4%.

### Par/par asset swaps (desk Python API)

The holder buys a fixed-rate bullet, pays its remaining coupons and receives
an index plus `asset_swap_spread_bp` on 100 par. The signed settlement
payment `upfront_per_100` is **100 minus dirty price**. Positive means the
holder pays; negative means the holder receives. Here 92 clean plus 1.50
accrued costs 93.50, so the holder pays another 6.50 at settlement.

```python
from datetime import date
from decimal import Decimal
from bondfoundry.desk.analytics import BondTerms, FloatingLeg, MarketInput, asset_swap_spread

quote = asset_swap_spread(
    BondTerms(coupon_pct=6, maturity_date=date(2026, 6, 15), day_count="30/360"),
    Decimal("92"),
    settlement_date=date(2025, 3, 15),
    swap_market=MarketInput(curve_name="USD swaps", flat_yield_pct=4),
    floating_leg=FloatingLeg(
        index="Test 3M", reset_frequency="quarterly", payment_frequency="quarterly",
        day_count="ACT/360", calendar="NullCalendar", first_fixing_pct=Decimal("3.5"),
    ),
)
print(quote["asset_swap_spread_bp"])  # 855.46879162
```

Settlement on a coupon date excludes that coupon from the buyer's cash flows
and accrued interest is zero. The desk uses regular schedules counted back
from maturity, without business-day adjustment (`NullCalendar`). Settlement
must start a full floating period. Stubs and proceeds swaps are unsupported.

Supply a known fixing in percent at settlement. The simple term index resets
at each period start and pays at the end (matching frequencies, ACT/360 or
ACT/365). `index` labels the series; it does not fetch fixings. One named
swap zero curve projects later periods and discounts both legs from settlement
(`rate_basis`: annual, ACT/365). Rates interpolate linearly, flat outside the
nodes. `swap_benchmark` identifies this curve and its maturity rate. There is
no G-spread fallback. The margin makes the PV of floating receipts equal to
the PV of fixed coupons plus the signed upfront; par redemptions cancel.

### Key Rate Durations
```bash
# Get risk with key rate durations
curl -X POST http://localhost:8000/api/v1/pricing/risk \
  -H "Content-Type: application/json" \
  -d '{
    "isin": "US912828XG55",
    "as_of": "2024-01-15",
    "position_size": 1000000,
    "include_key_rate_durations": true
  }'
```

**Response:**
```json
{
  "isin": "US912828XG55",
  "as_of": "2024-01-15",
  "dv01": 45.23,
  "duration": 4.52,
  "convexity": 23.45,
  "spread_dv01": 45.23,
  "position_size": 1000000,
  "key_rate_durations": [
    {"tenor": 1, "duration": 0.85, "dv01": 8.5},
    {"tenor": 2, "duration": 1.2, "dv01": 12.0},
    {"tenor": 3, "duration": 1.8, "dv01": 18.0},
    {"tenor": 5, "duration": 0.67, "dv01": 6.73}
  ]
}
```

### Instrument Type Considerations

- **Fixed Rate Bonds**: DV01 and spread DV01 are approximately equal
- **Floating Rate Notes**: Spread DV01 is the primary risk measure (rate risk resets each period)
- **Zero Coupon Bonds**: Higher duration for same maturity (no coupon pull-to-par effect)
- **Inflation-Linked Bonds**: Cash flows adjusted by index ratio (current_cpi / base_cpi)

## 8. Developer Workflow
**Trigger:** Contributor pulls repo or opens PR.

**Steps:**
1. Use `docker compose up` for infra deps (Postgres, Redis).
2. Run `uv sync` and `pre-commit install`.
3. Implement feature, adding tests in `tests/unit`, `tests/integration`, or `tests/api`.
4. Execute `pytest`, `mypy`, `ruff` locally.
5. Update docs/CHANGELOG as needed, open PR.

**Outputs:**
- Consistent contributor experience.
- CI-ready branches with proper documentation hooks.
