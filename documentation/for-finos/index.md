---
description: BondFoundry is the working reference implementation of FINOS AI Governance Framework v2.0. This is the entry point for compliance, risk, and AI-governance reviewers.
---

# For FINOS reviewers

BondFoundry is an unofficial, partial implementation of the [FINOS AI Governance Framework v2.0](https://air-governance-framework.finos.org/). Every governed action passes through a single pure-function policy gate; every gate decision writes an audit row carrying a structured `framework_ref` that names the AIGF controls and risks the decision relates to. It is not affiliated with or endorsed by FINOS.

## Coverage at a glance

| AIGF v2.0 surface | Status |
|---|---|
| Every v2.0 risk and agentic mitigation has a mapping row | Yes (29 rows) |
| Rows whose cited code runs in a shipped server or CLI | 7 wired, 9 partial |
| Rows whose cited module exists but is not called yet | 12 ([#2](https://github.com/esploro-group/bondfoundry/issues/2)) |
| Rows with no code behind them | 1 (fairness slicing, AIR-OP-16) |
| v2.0 agentic mitigations running | AIR-DET-21 and AIR-PREV-19 wired, AIR-PREV-18 partial; AIR-PREV-20, -22, -23 not wired |
| AIR-DET-21 Tier 3 (hash-chained, tamper-evident audit log) | Wired |
| Cross-framework refs (NIST AI RMF / NIST 800-53r5 / EU AI Act / ISO 42001 / SR 11-7 / OWASP / FFIEC / MAS) | Rendered from code |
| FINOS-template mi-*.md files | 9 drafts; none submitted |
| Coverage CI gate | Static catalog coverage at 100% in CI; the live-eval gate needs a running agent and is not in CI |

Statuses come from the generated [control mapping](aigf-mapping.md).

## What to read

1. **[The control mapping](aigf-mapping.md)** — every AIGF risk + mitigation → BondFoundry file:line → eval case. Auto-generated; the canonical view.
2. **[v2.0 agentic mitigations](aigf-v2-agentic-mitigations.md)** — deep dives on AIR-PREV-18 through AIR-PREV-23 and AIR-DET-21 Tier 3.
3. **[Cross-framework](cross-framework.md)** — one BondFoundry primitive ↔ multiple regulatory frames.
4. **[Auditor evidence kit](auditor-evidence-kit.md)** — what `bondfoundry-finos evidence-pack` produces.
5. **[Tier-3 decision audit](tier3-decision-audit.md)** — hash chain construction + verification.
6. **[RI submission status](ri-submission-status.md)** — PRs against `finos/ai-governance-framework`, doc-status tracker.
7. **[Adopt this for your domain](adopt-this-for-your-domain.md)** — swap the fixed-income workload for your own; keep the governance machinery.

## Why a reference implementation matters

[FINOS AIGF v2.0](https://www.finos.org/blog/finos-ai-governance-framework-v2.0-addressing-agentic-ai-risks-in-a-rapidly-evolving-landscape) ships 23 risks + 23 mitigations as Markdown. The format is intentionally framework-agnostic so any adopter can implement it. The cost: no runnable artifact for new adopters to study, audit, or fork.

BondFoundry is that artifact. The 12 primitives in [the mapping table](aigf-mapping.md) are each <300 lines of code; together they constitute a complete, deployable example of every v2.0 control. Adopters do not need to read the entire codebase to understand the pattern — the `for-finos/` documentation is structured around the framework taxonomy, not the implementation hierarchy.

## Engaging with us

- Open issues + PRs on [BondFoundry](https://github.com/esploro-group/bondfoundry).
- Reach the maintainers via the FINOS AI Readiness SIG (bi-weekly).
- Conformance questions: `hello@esploro.group`.
