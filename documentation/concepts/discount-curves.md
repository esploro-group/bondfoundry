# From par yields to discount factors

A two-year bond pays a coupon at 18 months. If the market quotes only one
and two years, what discounts that coupon? Its discount depends on the very
two-year point we are solving for. Interpolate **inside** the solve rather
than making up an 18-month quote.

## Two quotes, four payments

These are illustrative annual coupon fractions. Input order does not matter.

```python
from datetime import date
from decimal import Decimal as D
from bondfoundry.engines.curves import ParQuote, bootstrap_curve

start = date(2024, 1, 15)
fit = bootstrap_curve(start, "USD", [
    ParQuote(months=24, rate=D("0.05")),
    ParQuote(months=12, rate=D("0.03")),
], source="example")
curve = fit.curve
payments = [date(2024, 7, 15), date(2025, 1, 15),
            date(2025, 7, 15), date(2026, 1, 15)]
df = [curve.discount_factor(D((d - start).days) / 365) for d in payments]
for q in fit.quotes:
    factors = df[:q.months // 6]
    price = 100 * factors[-1] + 50 * q.rate * sum(factors)
    assert abs(price - 100) < D("1e-8")
    print(q.months, price)
```

| Payment | Discount factor | Continuous zero (%) |
| --- | ---: | ---: |
| 6M | 0.985301241 | 2.969707 |
| 1Y | 0.970660573 | 2.969707 |
| 18M | 0.937544014 | 4.303368 |
| 2Y | 0.905036443 | 4.982178 |

The one-year bond pays 1.50 and 101.50 per 100 face. For the second bond,
solve `2.50 × (D6 + D12 + D18) + 102.50 × D24 = 100`. At each trial zero,
`D18 = D12 ** (1 - w) × D24 ** w`, with `w = 181 / 365` from the actual
dates. Only the 1Y and 2Y zeros become pillars. The first zero extends back
to the origin, so D6 is not an independent parameter either.

## Conventions and limits

- `bootstrap_curve` uses Decimal bisection, not QuantLib. It returns a `ZERO`
  curve with continuous rates, the source label and the original quotes in
  input order. Use `fit.model_dump_json()` to retain that construction record.
  Duplicate tenors and inputs that cannot be fitted raise `ValueError`.
- The default `log_linear_discount` keeps discounts positive and implies a
  constant continuous forward within each interval. For `linear_zero`,
  interpolate the quoted zero rates instead. Both extrapolate flat zeros.
  Negative yields are allowed; discounts need not decrease.
- For term `t` in years and decimal zero `r`, the discount is `exp(-r*t)`
  (continuous), `(1+r/2)**(-2*t)` (semiannual) or `(1+r)**(-t)` (annual).
  Parallel rate bumps and Z-spreads are in the curve's quoted convention.
  Decimal pricing measures discount times from settlement using the curve
  clock, not the coupon or annual YTM clock. Construction measures times from
  the quote date. The default is ACT/365 fixed; ACT/360 is selectable.
- Synthetic bonds start at par on the quote date. Dates advance in calendar
  months from that date, capped at month end, without holiday adjustment.
  Coupons pay half the annual rate every six months. An initial stub of `m`
  months pays `rate * m / 12`, including a single payment below six months.
  This is a model for published par yields, not a reconstruction of actual
  Treasury bill auctions, exchange calendars or the issuer's fitting process.
- Existing unannotated `YieldCurve` inputs keep annual compounding, linear
  rates and the instrument day count. A legacy `PAR` label alone does not
  trigger conversion. Use the builder for actual par quotes.

## Provider data

`ECBCurveProvider` reads EUR `SV_C_YM.SR_…` spot series as continuous rates.
`USTCurveProvider` reads the [Treasury daily par yield CSV](https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/2024/all?type=daily_treasury_yield_curve&field_tdr_date_value=2024&page&_format=csv)
for the requested year. `from_csv(text, date)` returns the construction
record for that exact observation or `None` if absent. The CI fixture contains
the header and December 16, 2024 row. Both providers convert percent to
fractions and use ACT/365 fixed. Ingestion stores the resulting curve, not
the raw download.

Apply Alembic revision `011_curve_conventions` before ingestion. This widens
pillar precision and adds compounding, interpolation and day count to stored
curves. Existing rows keep their historical interpretation; explicitly
re-ingest old ECB dates to replace legacy `PAR` data with `SPOT` data.
Downgrading drops convention metadata and rounds fitted points.

## Desk and MCP inputs

Call `bootstrap_curve` with the same arguments on either server:

```json
{
  "valuation_date": "2024-12-16",
  "currency": "USD",
  "par_curve": {"quotes": [{"months": 6, "rate_pct": "4"}, {"months": 24, "rate_pct": "5"}]}
}
```

The first payment is 102 per 100 face, so its discount factor is 100/102.
`pillars` are sorted by maturity. Each `forward_rate_pct` is the continuously compounded
average rate from `forward_start_years` to `tenor_years`, starting at time zero for the
first pillar. Like `zero_rate_pct`, it is in percent. The governed tool is T0: the gate
and audit still apply, but it does not install a new curve in the book.

On the desk server pass the same `par_curve` and `valuation_date` to `price_bond`,
`bond_risk`, `run_scenario`, `run_shift_ladder` or `interpolate_curve`. Omit `curve`
and `flat_yield_pct`. Shocks apply to the resulting zero nodes, not to par quotes.
Do not pass the returned continuous zeros back as annual zero nodes. The optional
`price_bond` QuantLib cross-check does not support par inputs.
