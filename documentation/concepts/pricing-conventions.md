---
description: Pricing, settlement, curve, day-count, accrued interest, yield, and risk conventions in the built-in BondFoundry engine.
---

# Pricing conventions (built-in engine)

Desk pricing, risk, scenario, shift-ladder, and spread results from `packages/bondfoundry_engine/src/bondfoundry/desk/analytics.py` carry a `model` string summarizing the built-in engine's conventions (`MODEL_DESCRIPTION` for zero or flat-yield inputs, or the curve's compounding, interpolation, and day-count metadata for bootstrapped curves; `interpolate()` includes `model` only when `par_curve` is supplied, `asset_swap_spread()` sets its own single-curve swap string, and `cashflows()` omits `model`). This page documents what the built-in engine computes today, with direct references to the implementing functions.

## Settlement

`default_settlement()` in `packages/bondfoundry_engine/src/bondfoundry/desk/analytics.py` and `BondPricingEngine` in `packages/bondfoundry_engine/src/bondfoundry/engines/pricing.py` both call `settlement_date()` in `packages/bondfoundry_engine/src/bondfoundry/engines/settlement.py`.

`settlement_date()` looks up the currency's settlement lag and holiday calendar in `convention_for_currency()` (`packages/bondfoundry_engine/src/bondfoundry/pricing_quantlib/conventions.py`), then steps forward over weekends and calendar holidays via `add_business_days()` and `is_business_day()`:

| Currency | Default lag | Calendar (`SettlementCalendar`) |
|---|---|---|
| `USD` | T+1 | `SIFMA` (`UnitedStates.GovernmentBond`) |
| `EUR` | T+2 | `TARGET2` (`TARGET`) |
| `GBP` | T+1 | `BANK_OF_ENGLAND` (`UnitedKingdom`) |
| `JPY` | T+2 | `JPX` (`Japan`) |
| `CHF` | T+2 | `SIX` (`Switzerland`) |

`default_settlement()` and `BondPricingEngine._price_bond()` call `settlement_date()` without a `sector` argument, so only the per-currency table above applies on those paths. Direct callers of `settlement_date(..., sector=...)` can also select the sector overrides in `pricing_quantlib/conventions.py` (`USD-CORP` and `USD-MUNI` at T+1 on `SIFMA`; `EUR-CORP` at T+2 on `TARGET2`), though the built-in engine reads only the lag and calendar from that table, not its QuantLib day-count tags.

Unregistered currencies raise `KeyError` (fail closed). The built-in holiday tables are verified against QuantLib for 2000-2050; pass an explicit `settlement_date` for other currencies, dates outside that range, or newly announced holidays.

## Yield curves and discounting

`build_curve()` in `packages/bondfoundry_engine/src/bondfoundry/desk/analytics.py` turns desk `MarketInput` into a `YieldCurve` (`packages/bondfoundry_engine/src/bondfoundry/domain/entities.py`), and `YieldCurve.get_rate()` / `YieldCurve.discount_factor()` evaluate it:

- **Zero nodes or flat yield (`curve` or `flat_yield_pct`)**: `build_curve()` constructs a `YieldCurve` with `type="ZERO"` and the entity defaults `compounding="annual"`, `interpolation="linear_zero"`, and `day_count=None`. A `flat_yield_pct` becomes a single node at `tenor_years = 1`.
  - `YieldCurve.get_rate(t)` linearly interpolates zero rates between adjacent pillars and extrapolates flat beyond the shortest and longest pillars.
  - `YieldCurve.discount_factor(t, spread=0)` evaluates `1 / (1 + r(t) + spread) ** t` (raising `ValueError` if `r(t) + spread <= -1`).
- **Par curve (`par_curve`)**: `build_curve()` delegates to `ParCurve.build()` and `bootstrap_curve()` in `packages/bondfoundry_engine/src/bondfoundry/engines/curves.py`, returning a `ZERO` curve with `compounding="continuous"`, `interpolation="log_linear_discount"` (default, or `"linear_zero"`), and `day_count="ACT/365"` (default, or `"ACT/360"`).
  - Under `log_linear_discount`, `get_rate(t)` linearly interpolates `-ln D(t) = t * r_cont(t)` between pillars and extrapolates flat zeros beyond the ends.
  - `discount_factor(t, spread=0)` evaluates `exp(-t * _continuous(r(t) + spread, compounding))`, applying any spread in the curve's own compounding convention.
  - See [Building discount curves](discount-curves.md) for the bootstrap algorithm and limits.

## Time to each cash flow

Coupon dates are generated backwards from `maturity_date` in unadjusted calendar months with month-end clipping by `coupon_schedule()` in `packages/bondfoundry_engine/src/bondfoundry/engines/cashflow.py`. When `BondTerms.issue_date` is omitted, `_default_issue_date()` in `desk/analytics.py` sets it to the last regular coupon date on or before `valuation_date`.

`CashflowEngine.year_fraction()` in `packages/bondfoundry_engine/src/bondfoundry/engines/cashflow.py` computes the year fraction `t` between two dates in the requested `DayCountConvention`:

- `ACT/ACT`: ACT/ACT ISDA. Each day in `[start_date, end_date)` is divided by `366` in a leap year or `365` in a non-leap year; complete intervening calendar years contribute `1`.
- `ACT/360`: actual days divided by `360`.
- `ACT/365`: actual days divided by `365`.
- `30/360`: US bond basis (`d1 = min(d1, 30)`; `d2 = min(d2, 30)` when `d1 == 30`), divided by `360`.
- `30E/360`: European (`d1 = min(d1, 30)`, `d2 = min(d2, 30)`), divided by `360`.

**Discount clock vs. instrument clock**: in `BondPricingEngine._price_bond()` and `_schedule()` (`packages/bondfoundry_engine/src/bondfoundry/engines/pricing.py`), when `curve.day_count` is `None` (legacy zero and flat-yield curves), discount times `t` from `settlement_date` use `instrument.day_count`. When `curve.day_count` is set (such as bootstrapped par curves), discount times use `curve.day_count` from `settlement_date`, while accrued interest and `ytm_pct` stay on `instrument.day_count`.

## Accrued interest and clean / dirty prices

`CashflowEngine.calculate_accrued_interest()` in `packages/bondfoundry_engine/src/bondfoundry/engines/cashflow.py` computes accrued interest at `settlement_date`:

1. Find the surrounding coupon dates `(prev_coupon, next_coupon)` via `_find_surrounding_coupon_dates()`, using `issue_date` as the start of the first period.
2. Compute the periodic coupon via `_calculate_coupon_amount()`:
   `coupon_amount = (face_value * annual_rate / 100 / payments_per_year)` quantized to `0.0001` (`ROUND_HALF_UP`).
3. Compute `accrued = coupon_amount * Decimal(accrual_days) / Decimal(period_days)`, where both day counts come from `_day_count()` in `instrument.day_count` (actual days for `ACT/*`, 30-day-month counts for `30/360` and `30E/360`).
4. For inflation-linked bonds, multiply by `_calculate_index_ratio()` (`current_cpi / base_cpi`, floored at `1` when `deflation_floor` is enabled).
5. Quantize the result to `0.0001` (`ROUND_HALF_UP`).

Zero-coupon bonds, dates on or before `issue_date`, dates on or after `maturity_date`, and zero-length periods return `0`.

In `BondPricingEngine._price_bond()`, `dirty_price` is the discounted sum of future cash flows quantized to `0.0001` (`ROUND_HALF_UP`), and `clean_price = dirty_price - accrued`. All three are normalized to per-100 face value and quantized to `0.0001` (`ROUND_HALF_UP`).

## Yield to maturity (`ytm_pct`)

`BondPricingEngine._calculate_ytm()` in `packages/bondfoundry_engine/src/bondfoundry/engines/pricing.py` (called by `price()` and `yield_from_price()` in `desk/analytics.py`) solves for an **annually compounded** yield `y` such that:

```text
sum(cf_i / (1 + y) ** t_i) = target_dirty
```

where `t_i` is `CashflowEngine.year_fraction(settlement_date, cf_i.payment_date, instrument.day_count)` and `target_dirty = clean_price * face_value / 100 + accrued`.

- Solver: Newton-Raphson in `Decimal`, starting at `ytm = coupon / 100`, up to `100` iterations.
- Stopping criteria: the solver accepts a trial PV (quantized to `0.0001`, `ROUND_HALF_UP`) within `tolerance = 0.00001` of `target_dirty`. A derivative with `|dpv| < 0.0001` keeps the current estimate. If the trial yield leaves `[-0.1, 1]` or the iteration limit is exhausted, the solver returns `None` and the desk reports `ytm_pct: null`.
- Precision: `_calculate_ytm()` returns a decimal fraction quantized to `0.000001` (`ROUND_HALF_UP`). In `desk/analytics.py`, `price()` and `yield_from_price()` multiply by `100` and format `ytm_pct` to four decimal places (`0.0001%`, hundredths of a basis point), while `spreads()` formats `ytm_pct` to six decimal places (`0.000001%`).

### Converting between annual and semi-annual yields

US Treasury and US corporate desks quote semi-annual (bond-equivalent) yields, while the built-in engine reports an annually compounded yield. To convert between them:

```text
y_semi   = 2 * ((1 + y_annual) ** (1 / 2) - 1)
y_annual = (1 + y_semi / 2) ** 2 - 1
```

Worked example for a 5.00% semi-annual par bond priced at `100.0000` on a coupon date (zero accrued interest):

- **Semi-annual (bond-equivalent) yield**: `y_semi = 0.05` (`5.0000%`).
- **Annual yield**: `y_annual = (1 + 0.05 / 2) ** 2 - 1 = 1.025 ** 2 - 1 = 0.050625` (`5.0625%`).
- **Back to semi-annual**: `y_semi = 2 * ((1 + 0.050625) ** (1 / 2) - 1) = 2 * (1.025 - 1) = 0.05` (`5.0000%`).

For a 5% semi-annual bond (`issue_date=2025-01-15`, `maturity_date=2030-01-15`, `clean_price=100`) settling on the coupon date `settlement_date=2025-01-15` (either passed explicitly or via USD T+1 from `valuation_date=2025-01-14`), `yield_from_price()` returns `ytm_pct = "5.0625"` under `day_count="30/360"` (exact `0.5`-year coupon intervals) and `ytm_pct = "5.0630"` under `day_count="ACT/ACT"` (where actual calendar half-years vary around `0.5`, such as `181/365`, `184/365`, and `182/366` in leap years).

## Risk (`dv01`, `spread_dv01`, `modified_duration`, `convexity`, `key_rate_durations`)

`risk()` and `_risk_result()` in `packages/bondfoundry_engine/src/bondfoundry/desk/analytics.py` delegate to `_Valuer` and `_central_risk()` in `packages/bondfoundry_engine/src/bondfoundry/engines/risk.py`.

All risk metrics use central finite differences of `±1 bp` (`_BP = Decimal("0.0001")`) on dirty present value evaluated at a reference face of `_REF_FACE = 100,000,000` (so the 4-decimal PV rounding in `_discount_schedule()` is negligible even in the second difference):

- **Parallel `dv01`**: `(pv_dn - pv_up) / 2 * (notional / _REF_FACE)`, in bond currency scaled to `notional` (quantized to `0.01` in desk output, `0.0001` in `BondRiskEngine`).
- **`spread_dv01` (CS01)**: bumps the discount spread by `±1 bp` via `YieldCurve.discount_factor(term, spread=±0.0001)` without changing projected FRN resets (`_Valuer.spread_pvs()`). For fixed-rate and zero-coupon bonds this equals parallel `dv01`.
- **`modified_duration`**: `(pv_dn - pv_up) / (2 * pv0 * 0.0001)`, in years (quantized to `0.0001`).
- **`convexity`**: `(pv_up + pv_dn - 2 * pv0) / (pv0 * 0.0001 ** 2)` (quantized to `0.01`).
- **`key_rate_durations`**:
  - In `desk/analytics.py` (`risk(..., include_key_rate_durations=True)`), each node on the supplied curve is bumped individually by `±1 bp` (`_shift(curve, {i: ±_BP})`), so a flat yield produces a single bucket.
  - In `BondRiskEngine.calculate_key_rate_durations()`, default buckets (`0.5, 1, 2, 3, 5, 7, 10, 20, 30` years) are bumped with triangular interpolation across adjacent pillars (`_shift_single_tenor()`).

Curve shocks move the zero nodes in the curve's own compounding convention, not the original par quotes.

## How this differs from QuantLib and from a Bloomberg YAS screen

| Area | Built-in engine | QuantLib backend / Bloomberg YAS |
|---|---|---|
| Yield compounding | Always annual (`1 / (1 + y) ** t`) | Street convention matches coupon frequency (e.g. semi-annual for US Treasuries and corporates) |
| `ACT/ACT` day count | ACT/ACT ISDA (`year_fraction()`) and simple `accrual_days / period_days` (`calculate_accrued_interest()`) | ACT/ACT ICMA with coupon reference periods for US Treasuries and most sovereigns |
| `30/360` rules | Basic US / European 30-day rules in `_day_count()` | Full Bond Basis / NASD / ISDA end-of-month and February rules |
| Coupon schedule | Unadjusted calendar months stepped back from maturity | Business-day conventions, end-of-month flags, and explicit stub handling |
| Discount curve | Annual linear zero (legacy/flat) or continuous log-linear discount (bootstrapped par) | Instrument-native curve bootstrapping and currency-specific conventions |
| Settlement calendars | Five built-in calendars verified for 2000-2050 (`settlement.py`) | Full calendar databases and market-specific overrides |

Open practitioner questions on which conventions the built-in engine should adopt or align with street standards are tracked in [issue #11](https://github.com/esploro-group/bondfoundry/issues/11). For production deployments that need QuantLib's day-count, calendar, and street-convention yield calculations, see [QuantLib pricing backend](../for-engineers/quantlib-parity.md).
