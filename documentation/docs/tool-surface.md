# Tool surface

BondFoundry registers 15 MCP tools, each carrying a tier and an AIGF
`framework_ref`. Tier routing is by reversibility, not by role.

| Tier | Tools | Materiality routing |
|---|---|---|
| T0 read | `price_bond`, `calculate_risk`, `run_scenario`, `list_*`, `get_*`, `query_audit` | n/a |
| T1 reversible | `ingest_curve`, `generate_eod_report`, `flag_exception` | auto-confirm; audited |
| T2 above-materiality | `create_instrument`, `create_trade`, `upload_trades_csv` | HITL above threshold; session-aggregate ledger closes the split-trade bypass |
| T3 destructive | `delete_instrument`, `purge_trades`, `update_portfolio_policy` | manager-only, dual-HITL, rationale required, LLM denied outright |

## Tier semantics

- **T0 read.** No state change. The agent is free to chain these.
- **T1 reversible.** State change that can be undone by a follow-up
  action. Auto-confirmed and audited.
- **T2 above-materiality.** Routed through a HITL queue when above
  the configured materiality threshold. A session-aggregate ledger
  closes the split-trade bypass — many small trades that sum above
  threshold still trigger HITL. The engine keeps the ledger in Postgres,
  so the total is shared by every replica and survives restarts.
- **T3 destructive.** Manager-only. Dual-HITL with SoD. Rationale
  required. The LLM is denied outright at the gate.
