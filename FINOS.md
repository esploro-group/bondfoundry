# BondFoundry and the FINOS AI Governance Framework v2.0

> BondFoundry is an independent open-source project. It implements and maps controls to
> the FINOS AI Governance Framework (AIGF) v2.0, but it is not a FINOS project and is not
> affiliated with or endorsed by FINOS. No mitigation has been submitted to FINOS yet; see
> [RI submission status](documentation/for-finos/ri-submission-status.md).

**Where things stand.** Every AIGF v2.0 risk and agentic mitigation has a row in the
[control mapping](documentation/for-finos/aigf-mapping.md), and each row now says whether
the code it cites actually runs. Of the 29 rows, 7 are wired, 9 are partial, 12 cite
modules that exist and are unit-tested but that no server calls yet, and 1 (fairness
slicing) has no code behind it. Of the six v2.0 agentic mitigations, the Tier-3 hash-chained audit
log (AIR-DET-21) and tool-chain validation (AIR-PREV-19) are wired, least privilege
(AIR-PREV-18) is partial, and the other three are not wired. Wiring them in is tracked in
[#2](https://github.com/esploro-group/bondfoundry/issues/2). Every eval case id the mapping
cites is a case in the eval batteries, and a test fails if one is not.
Adjacent frameworks cross-referenced: NIST AI RMF, NIST AI 600-1, NIST SP 800-53r5, EU AI
Act, ISO/IEC 42001, SR 11-7, FFIEC IT Handbook, OWASP LLM Top-10 2025, OWASP ML Top-10
2023, MAS FEAT, MAS Veritas, SEC Rule 17a-4.

## Supply-chain evidence

| Area | CI evidence |
|---|---|
| Dependency vulnerability monitoring | [`dependency-audit`](.github/workflows/dependency-audit.yml) audits the frozen Python workspace and production npm dependencies on pull requests and weekly. Reviewed exceptions, if any, must include an advisory ID, reason and review date in [`dependency-advisories.json`](security/dependency-advisories.json). |

## What this is

BondFoundry is an unofficial, partial implementation of the [FINOS AI Governance Framework v2.0](https://air-governance-framework.finos.org/). Every gate decision, every audit row, and every eval case carries a structured `framework_ref` naming the AIGF v2.0 risks and mitigations it relates to. Auditors `grep` by AIR-ID; the evidence-pack generator bundles everything an external reviewer needs.

The fixed-income workload (pricing, risk, curves, trades, positions, reports) is the demo that proves the governance plumbing survives a non-trivial domain. Adopters fork BondFoundry, swap the workload for their own (AP, treasury, KYC, customer support), and inherit the governance machinery pre-mapped to FINOS.

## Why us

When this was written we were not aware of a runnable reference implementation of AIGF v2.0. [`finos/aigf-mcp-server`](https://github.com/finos/aigf-mcp-server) only serves framework content. [`ai-reference-architecture-library`](https://github.com/finos/ai-reference-architecture-library) is diagrams. BondFoundry aims to fill that gap with a runnable implementation that maps every v2.0 risk to a concrete primitive in code, with a four-dimension eval harness and a CI gate on catalog coverage. It is not there yet: see the status column in the mapping.

## Navigation

- **[The control mapping](documentation/for-finos/aigf-mapping.md)** — FINOS AIR-id → BondFoundry file → status → eval case. Auto-generated from `bondfoundry-finos mapping`.
- **[The v2.0 agentic mitigations](documentation/for-finos/aigf-v2-agentic-mitigations.md)** — deep dives on AIR-PREV-18..23 and AIR-DET-21 Tier 3.
- **[Cross-framework](documentation/for-finos/cross-framework.md)** — one BondFoundry primitive ↔ NIST AI RMF / NIST 800-53r5 / EU AI Act / ISO 42001 / SR 11-7 / OWASP LLM-Top-10 / FFIEC / MAS FEAT / MAS Veritas / SEC 17a-4 control(s).
- **[Auditor evidence kit](documentation/for-finos/auditor-evidence-kit.md)** — what `bondfoundry-finos evidence-pack` produces.
- **[RI submission status](documentation/for-finos/ri-submission-status.md)** — PR tracker for the FINOS AI Readiness SIG.
- **[Adopt this for your domain](documentation/for-finos/adopt-this-for-your-domain.md)** — swap the fixed-income engine for your workload.
- **[Tier-3 decision audit deep dive](documentation/for-finos/tier3-decision-audit.md)** — hash-chain construction + verification.

## Tooling

```bash
# Show the mapping.
bondfoundry-finos mapping --format markdown

# Compute AIGF risk coverage from the latest eval run.
bondfoundry-finos coverage --threshold 0.85

# Bundle audit + policy + eval + control mapping for an auditor.
bondfoundry-finos evidence-pack --period 30d

# Verify the Tier-3 hash chain.
bondfoundry-finos verify-chain --side both

# Render FINOS-template mi-*.md files for PR submission.
bondfoundry-finos submission render

# Print the NIST / EU AI Act / ISO 42001 / SR 11-7 / OWASP cross-refs.
bondfoundry-finos cross-framework --format markdown

# Generate SVG coverage badges.
bondfoundry-finos badges
```

## Contributing to FINOS

Draft mitigation write-ups for `finos/ai-governance-framework`. None has been submitted.
mi-28, mi-29 and mi-30 describe modules that are not wired in yet (#2) and should not be
submitted until they are.

- `mi-24` HMAC-signed approval envelopes (AIR-SEC-24 reinforcement)
- `mi-25` Hash-chained tamper-evident audit log (AIR-DET-21 Tier-3 RI)
- `mi-26` Session-aggregate materiality ledger (AIR-OP-6, AIR-OP-7)
- `mi-28` MCP server allowlist + manifest pinning (AIR-SEC-26 RI)
- `mi-29` Agent-state hash chain (AIR-SEC-27 RI)
- `mi-30` Least-privilege runtime check (AIR-PREV-18 RI)
- `mi-31` `framework_ref` evidence schema (proposed standard)
- `mi-32` Continuous AIGF coverage gate (AIR-OP-14 RI)
- `mi-33` Auditor evidence-pack generator (AIR-RC-22, AIR-RC-23)

Rendered mitigation files live at [`packages/bondfoundry_finos/src/bondfoundry_finos/submission/outputs/`](packages/bondfoundry_finos/src/bondfoundry_finos/submission/outputs/).

We follow the FINOS AI Readiness SIG bi-weekly meeting cadence; DCO sign-off; doc-status `Pre-Draft → Draft → Working-Group-Approved → Approved-Specification`.

## License + governance

MIT. See [`LICENSE`](LICENSE), [`SECURITY.md`](SECURITY.md), [`COMPLIANCE.md`](COMPLIANCE.md), [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md).
