# bondfoundry-policy

> Pure-function policy gate for AI agents — the single chokepoint every state-changing tool call passes through. Allow / RequireHumanApproval / Deny, with verbatim rule clauses and JSON-pointer source locations.

[![PyPI](https://img.shields.io/pypi/v/bondfoundry-policy.svg)](https://pypi.org/project/bondfoundry-policy/)
[![Python](https://img.shields.io/pypi/pyversions/bondfoundry-policy.svg)](https://pypi.org/project/bondfoundry-policy/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![FINOS AIGF v2.0](https://img.shields.io/badge/FINOS-AIGF%20v2.0-blue)](https://air.finos.org/)

**Docs**: <https://docs.esploro.group/bondfoundry/> · **Source**: <https://github.com/esploro-group/bondfoundry> · **Issues**: <https://github.com/esploro-group/bondfoundry/issues>

## What is this?

`bondfoundry-policy` is the **governance chokepoint** for any AI agent that needs to take real-world action. It exposes one pure function — `evaluate(...) -> Decision` — that classifies a proposed tool call against a YAML policy and returns `Allow`, `RequireHumanApproval`, `RequireDualHumanApproval`, or `Deny`. Every decision carries the verbatim rule clause that fired and a JSON-pointer back to its source location, so auditors can replay any historical decision against the policy file as it was at the time.

The gate has **zero runtime dependencies** beyond the standard library and `pyyaml`. It is designed to be embedded into any workflow that needs the same governance shape: AP automation, customer support, KYC, treasury, model promotion — not just bond trading. Tiers (T0 read / T1 reversible / T2 above-materiality / T3 destructive), session-aggregate materiality ledgers, HMAC-signed approval envelopes, segregation-of-duties checks, and FINOS AIR framework references are all primitives shipped here.

## Install

> **Not installable from PyPI yet.** The 0.3.0 release on PyPI depends on packages that
> were never uploaded, so `pip install` fails
> ([#4](https://github.com/esploro-group/bondfoundry/issues/4)). Until a working release
> is out, use a clone of the repository:
>
> ```bash
> git clone https://github.com/esploro-group/bondfoundry
> cd bondfoundry
> uv sync --all-extras --all-packages
> ```
>
> Once a release is published, these commands will work:

```bash
pip install bondfoundry-policy
# or
uv add bondfoundry-policy
```

## Quickstart

```python
from bondfoundry_policy import (
    evaluate, OpContext, ActorContext, PolicyConfig, Tier, load_policy_config,
)

config = load_policy_config("config/policy.yaml")  # or use a default PolicyConfig

decision = evaluate(
    op=OpContext(tool="create_trade", tier=Tier.T2,
                 portfolio_id="demo:treasury", notional_usd=2_000_000),
    actor=ActorContext(id="human:alice", kind="human", tenant_id="demo",
                       role_for_portfolio="trader"),
    rationale="Cover EUR maturity 2026-06-15",
    config=config,
)

match decision:
    case Allow():                       proceed()
    case RequireHumanApproval(clause):  surface_approval(clause)
    case RequireDualHumanApproval(c):   surface_dual_approval(c)
    case Deny(clause):                  log_violation(clause)
```

Every `clause` carries the verbatim rule text and a JSON-pointer into the source YAML — exactly what an auditor needs to replay a decision months later.

## Use cases

- **Wrap an LLM tool-call boundary** — call `evaluate(...)` before letting an agent execute any state-changing function, regardless of which agent framework you use (Claude, OpenAI, LangChain, MCP).
- **Embed governance in non-AI workflows** — apply the same tier model to RPA bots, scheduled jobs, or human-only flows that need a uniform approval surface.
- **Audit-traceable approvals** — every `RequireHumanApproval` produces an HMAC-signed envelope; `sign_envelope` / `verify_envelope` give you tamper-evident approval records.
- **Materiality ledgers** — track session-aggregate notional across many small actions to enforce per-session caps without per-call thresholds. The bundled `InMemoryLedgerStore` lives in one process; if more than one process or replica runs the gate, plug in a shared `LedgerStore` (implement `add_and_sum` atomically) and install it with `set_default_ledger`. The BondFoundry engine ships a Postgres one (`bondfoundry.policy_ledger.SqlLedgerStore`).
- **FINOS AIGF v2.0 mapping** — every Tier and tool exports a `FrameworkRef`, so coverage tooling (e.g. `bondfoundry-finos`) can map your code to AIR risks without extra wiring.

## Decision types

| Decision | When it fires | What the caller does |
|---|---|---|
| `Allow()` | Read-only (T0) or pre-approved low-risk (T1) | Execute the tool |
| `RequireHumanApproval(clause)` | Above-materiality (T2) | Pause; surface envelope to a human approver |
| `RequireDualHumanApproval(clause)` | Destructive (T3) | Require two distinct human approvers (segregation of duties) |
| `Deny(clause)` | Policy hard-block | Refuse and emit a `POLICY_VIOLATION` audit row |

## Frameworks

Every clause carries a `FrameworkRef` keyed to FINOS AIR v2.0 (e.g. `AIR-OP-6`, `AIR-DET-21`). Adjacent obligations covered: NIST AI RMF, EU AI Act, ISO/IEC 42001, SR 11-7, MAR, FCA SYSC 19F.2, SEC Rule 17a-4, FFIEC IT Handbook, OWASP LLM Top-10 (2025).

## Where it fits

`bondfoundry-policy` has no runtime dependencies on other BondFoundry packages — it is the foundation. The engine ([`bondfoundry-engine`](https://pypi.org/project/bondfoundry-engine/)), the agent ([`bondfoundry-agent`](https://pypi.org/project/bondfoundry-agent/)), the FIX gateway ([`bondfoundry-fix`](https://pypi.org/project/bondfoundry-fix/)), and the compliance tooling ([`bondfoundry-finos`](https://pypi.org/project/bondfoundry-finos/)) all import from here.

## Links

- Documentation: <https://docs.esploro.group/bondfoundry/>
- Source: <https://github.com/esploro-group/bondfoundry>
- Issues: <https://github.com/esploro-group/bondfoundry/issues>
- Changelog: <https://github.com/esploro-group/bondfoundry/blob/main/ROADMAP.md>
- FINOS AIR: <https://air.finos.org/>

## License

MIT — see [LICENSE](./LICENSE).
