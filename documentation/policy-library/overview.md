---
description: BondFoundry policy library — starter policies for common buy-side desk shapes.
---

# Policy library overview

Starter policies for common desk shapes. Each entry ships a markdown explainer + a `*.yaml` you can copy verbatim into `config/policy.yaml`.

| Starter | Materiality | Notable overrides |
|---|---|---|
| [Rates desk](starter-policies/rates-desk.md) | $5M | High; long-only treasury book |
| [Credit desk](starter-policies/credit-desk.md) | $1M | Tighter; LLM blocked from `delete_instrument` always |
| [Multi-strategy fund](starter-policies/multi-strategy-fund.md) | $2M | Per-strategy portfolio overrides |
| [Treasury asset manager](starter-policies/treasury-asset-manager.md) | $10M | Higher; institutional-scale |
| [Hedge fund (FI arb)](starter-policies/hedge-fund-fixed-income-arb.md) | $500K | Low; high-touch desk |
| [Family office](starter-policies/family-office.md) | $250K | Conservative; small team |
| [Pension fund](starter-policies/pension-fund.md) | $25M | Very high; quarterly rebalance cadence |
| [Sovereign wealth](starter-policies/sovereign-wealth.md) | $50M+ | Highest; jurisdictional overrides |
| [Pre-launch fund](starter-policies/pre-launch-fund.md) | $100K | Lowest; controls-buildout phase |

## Try a starter policy

A starter policy can be tried without any database, using the desk CLI. Point
`BONDFOUNDRY_POLICY_FILE` at the YAML file and ask for a decision:

```sh
BONDFOUNDRY_POLICY_FILE=documentation/policy-library/starter-policies/pension-fund.yaml \
    uv run bondfoundry-desk policy --tool create_trade --actor-kind llm --role trader \
    --notional 15000000 --portfolio pension:credit
```

This asks for human approval, because `pension:credit` overrides materiality
to 10,000,000. Without `--portfolio`, the same trade is allowed, because the
fund-wide threshold is 25,000,000.
