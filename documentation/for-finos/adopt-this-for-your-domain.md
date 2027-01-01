---
description: BondFoundry's governance machinery is workload-agnostic. Swap fixed-income for your own domain — keep the policy gate, audit log, HITL, eval, and coverage CI.
---

# Adopt BondFoundry for your domain

BondFoundry's fixed-income engine is the demo workload. The governance machinery — the policy gate, the append-only audit log, the HITL approvals flow, the four-dimension eval harness, the AIGF v2.0 coverage gate — is workload-agnostic. This page is the recipe for forking BondFoundry and swapping in your own workload.

## What stays untouched

- `packages/bondfoundry_policy/` — pure-function gate + envelope HMAC + session ledger + AIR-id enums
- `packages/bondfoundry_authlib/` — OIDC + header-trust + signed-cookie sessions + JWKS rotation
- `packages/bondfoundry_eval/` — four-dimension harness + coverage dimension
- `packages/bondfoundry_finos/` — mapping, cross-framework, evidence pack, submission rendering, badges
- `packages/bondfoundry_engine/src/bondfoundry/{audit,governance,mcp_server/{auth,gate,supply_chain,prompt_firewall,pii_redaction,schema}}.py` — the audit chain, governance modules and MCP plumbing. Of these, `auth`, `gate`, the audit chain, `schema` and `prompt_firewall` (through `argument_guard`) run on every governed call today; `supply_chain`, `pii_redaction` and the `governance/` modules are library code that is not called yet ([#2](https://github.com/esploro-group/bondfoundry/issues/2))
- The full `documentation/for-finos/` branch — the framework-aligned docs survive any workload swap

## What you replace

- `packages/bondfoundry_engine/src/bondfoundry/engines/*.py` — the pricing + risk math (your domain logic goes here)
- `packages/bondfoundry_engine/src/bondfoundry/repositories/*.py` — your data model
- `packages/bondfoundry_engine/src/bondfoundry/mcp_server/tools.py` — your MCP tool surface
- `packages/bondfoundry_engine/src/bondfoundry/mcp_server/resources.py` — your `<your-app>://` resources
- `packages/bondfoundry_agent/src/bondfoundry_agent/skills/bond_quant_analyst.md` — your agent persona
- `packages/bondfoundry_eval/src/bondfoundry_eval/batteries/*.yaml` — your eval cases (with `framework_ref` attached)
- `web/` — your workspace UI

## The 12-step swap

1. **Fork** the repo. Rename the top-level workspace if you wish; the package names stay `bondfoundry-*` (the artifact name doesn't need to match your domain).
2. **Replace the engine math.** Delete `engines/*.py`; add your domain modules. Keep the public functions returning Decimals.
3. **Rewire repositories.** Update `models/*.py` to your schema; keep the `tenant_id` + `portfolio_id` columns (rename `portfolio_id` if your domain uses a different scope unit — `account_id`, `case_id`, `engagement_id`).
4. **Edit `bondfoundry_policy/tiers.py`** to register your tools at T0/T1/T2/T3.
5. **Edit `bondfoundry_policy/catalog.py`** to attach AIGF + cross-framework refs to each tool. The `framework_ref_for(tool)` lookup is the single point of truth.
6. **Edit `mcp_server/tools.py`** with your MCP tool handlers. Use `gate.enforce()` + `record_tool_allow()` / `record_tool_fail()` (or the `ToolAuditScope` context manager) on every state-changing tool.
7. **Edit `agent/skills/<your_persona>.md`** with your persona's prompt. Keep the `{INJECTED_AT_LOAD: policy.X}` substitutions so the gate's clause text is verbatim in the prompt.
8. **Edit `mcp_server/resources.py`** to expose your `<your-app>://status`, `<your-app>://policy`, etc. resources.
9. **Edit `bondfoundry_eval/batteries/*.yaml`** with your domain's eval cases. Every case carries a `framework_ref` pointing to the AIGF risk(s) it verifies.
10. **Edit `web/`** to render your domain. Components like `ApprovalsModal.vue`, `PolicyBanner.vue`, `TenantSwitcher.vue` work unchanged.
11. **Run `bondfoundry-finos mapping`** — regenerates `documentation/for-finos/aigf-mapping.md` against your catalog. **Run `bondfoundry-finos coverage`** — gates the build at ≥ 85%.
12. **Rebrand the README + FINOS.md.** Lead with your domain; keep the FINOS reference identity in `FINOS.md` and the `for-finos/` doc branch so external reviewers see the same story.

## Worked examples

These domains have been sketched as plausible fork targets:

- **Accounts payable + 3-way match.** Tools: `match_invoice_po_grn`, `approve_invoice_for_payment` (T2 above-threshold), `void_invoice` (T3). AIGF coverage map is nearly identical.
- **Treasury operations.** Tools: `propose_wire`, `book_wire` (T2), `reverse_wire` (T3 dual-HITL). The materiality ledger is especially apt — wire amounts split across calls are exactly the case the ledger catches.
- **KYC / EDD.** Tools: `screen_entity`, `flag_for_review` (T1), `clear_review` (T2 + dual-HITL on PEPs). PII redaction takes the headline role.
- **Customer support escalation.** Tools: `propose_refund` (T2 above-threshold), `issue_refund` (T2 with HITL), `account_close` (T3). Cost monitoring + rate limits are the key risks.

## What you do *not* fork

- The mitigation `mi-*.md` files in `submission/outputs/`. Those are BondFoundry's submissions; fork the framework above them, not the submission outputs.
- The PR submission status doc — it tracks BondFoundry's contributions to FINOS, not yours. Your fork tracks your own.

## Help

Open an issue tagged `domain-adoption` on the repo with your domain + the specific question. We try to keep adoption-pattern decisions on the public record so the next adopter benefits.
