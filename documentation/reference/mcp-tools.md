---
description: Reference for every MCP tool exposed by the BondFoundry engine.
---

# MCP tools

All tools live in `mcp__bondfoundry__<name>` namespace. Each carries a tier and routes through the policy gate.

This page covers the governed server (`bondfoundry-mcp --mode governed`). The stateless desk server (`--mode desk`: pricing, risk, policy dry runs, AIGF lookups, FIX validation, no database) is described in [MCP clients](../integrations/mcp-clients.md).

## T0 — read / compute

| Tool | Args | Returns |
|---|---|---|
| `price_bond` | `isin, as_of, portfolio_id, curve_id?` | clean/dirty price + YTM |
| `calculate_risk` | `isin, as_of, portfolio_id, position_size, include_key_rate_durations?` | DV01, duration, convexity, KRD |
| `run_scenario` | `isin, as_of, portfolio_id, shift_type, magnitude_bp, position_size?` | P&L impact |
| `run_shift_ladder` | `isin, as_of, portfolio_id, shifts_bp?, position_size?` | ladder results |
| `batch_price` | `isins[], as_of, portfolio_id` | per-ISIN result + errors |
| [`bootstrap_curve`](../concepts/discount-curves.md#desk-and-mcp-inputs) | `par_curve, valuation_date, currency?, source?, portfolio_id?` | continuous zeros, discounts and interval forwards; does not store a curve |
| `interpolate_curve` | `currency, tenor` | rate |
| `list_instruments`, `get_instrument` | paginate / fetch by isin | bond rows |
| `list_positions`, `list_trades` | `portfolio_id` (+ filters) | scoped reads |
| `query_audit` | `since?, actor_id?, tool_name?, limit?` | audit feed |

## T1 — reversible writes

| Tool | Args | Side effect |
|---|---|---|
| `ingest_curve` | `currency, portfolio_id, source, curve_date?, force_update?` | enqueues fastworker job |
| `generate_eod_report` | `portfolio_id, as_of, force_recalculate?` | enqueues EOD valuation |

## T2 — above-materiality writes

| Tool | Args | Gate behaviour |
|---|---|---|
| `create_instrument` | full bond metadata | HITL above rationale threshold |
| `create_trade` | `portfolio_id, isin, side, quantity, price, trade_date, settle_date?, currency?, counterparty?, rationale?` | HITL above materiality |
| `upload_trades_csv` | `portfolio_id, rows[], rationale?` | HITL on aggregate notional |

## T3 — destructive

| Tool | Args | Gate behaviour |
|---|---|---|
| `delete_instrument` | `isin, rationale` | manager + dual-HITL |
| `purge_trades` | `portfolio_id, before_date, rationale` | manager + dual-HITL |
| `update_portfolio_policy` | `portfolio_id, materiality_usd, require_rationale_usd, llm_blocked_tools?, rationale?` | manager + dual-HITL |
