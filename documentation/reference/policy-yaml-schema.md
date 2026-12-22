---
description: Reference for the config/policy.yaml schema.
---

# policy.yaml schema

```yaml
# ---- Global defaults --------------------------------------------------
materiality_usd: 1000000              # T2 routes to HITL above this
require_rationale_above_usd: 250000   # humans must record rationale above this
llm_blocked_tools: []                 # tools the LLM may never invoke

# ---- Per-portfolio overrides ----------------------------------------
portfolios:
  <tenant>:<portfolio>:
    materiality_usd: 250000           # overrides the global default
    require_rationale_above_usd: 50000
    llm_blocked_tools: [create_trade] # tool blocklist for this portfolio

# ---- Tool tiers (optional per-config registry) ----------------------
tool_tiers:
  place_order: T2                       # register a custom tool
  list_positions: T1                    # raising a built-in tier is allowed (lowering fails)

# ---- Verbatim clause text -------------------------------------------
clauses:
  <PolicyReason>:
    rule_text: "Sentence the auditor reads."
    rule_source: "policy.yaml#/clauses/<PolicyReason>"
```

`<PolicyReason>` is one of: `SOD_SAME_ACTOR`, `TENANT_SCOPE_VIOLATION`, `PORTFOLIO_ACCESS_DENIED`, `INSUFFICIENT_ROLE`, `MATERIALITY_OVER_THRESHOLD`, `LLM_BLOCKED_TOOL`, `DESTRUCTIVE_REQUIRES_HUMAN`, `DESTRUCTIVE_REQUIRES_DUAL_HITL`, `MISSING_RATIONALE`.

Missing reasons fall back to the built-in default text from `bondfoundry_policy.clauses.DEFAULT_CLAUSE_TEXT`.
