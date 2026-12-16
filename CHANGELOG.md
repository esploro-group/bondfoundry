# Changelog

Notable changes to BondFoundry. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [0.3.0] - 2026-12-17

### Added

- A governed fixed-income desk with a tiered policy gate, portfolio materiality limits,
  HMAC-signed approval envelopes, dual-human approval for destructive actions, and an
  append-only, hash-chained audit log.
- Bond pricing, yield and spread measures, DV01 and key-rate risk, curve interpolation and
  scenarios, cashflows, and optional QuantLib cross-checks.
- Desk and governed MCP servers, a batch-risk CLI, an engine REST API, a Claude-backed
  agent service, and a Vue workspace with positions, audit history, and an approvals queue.
- A FIX 4.4 order gateway, Slack and Microsoft Teams approval notifications, integration
  examples, and an evaluation harness for accuracy, policy, robustness, and latency.
- FINOS AI Governance Framework v2.0 mapping, coverage checks, cross-framework references,
  chain verification, and auditor evidence-pack tooling.

### Changed

- ECB euro area yield curves use the published continuously compounded spot rates for
  discounting ([#36](https://github.com/esploro-group/bondfoundry/issues/36)). Curves stored
  before this change retain their old PAR tag and annual-compounding semantics; re-ingest ECB
  observations to replace them with the SPOT series.
- Engine and agent APIs report their respective package versions (#21).
- API trade and curve responses return full ISO 8601 `created_at` timestamps rather than
  dates (#80, #81).

### Fixed

- Bond risk calculations preserve precision until final price rounding (#46), and fixed-income
  calculations use the corrected day-count, discount-curve, spread, and asset-swap conventions
  (#37, #47, #48, #50, #51, #52, #53).
- Position queries are tenant-scoped, and plain list requests no longer require optional query
  models (#76, #78).

### Security

- Kubernetes manifests use `BONDFOUNDRY_ENV`; invalid environment values fail at startup.
  Use `dev`, `staging`, `prod`, or `production` (an alias for `prod`) (#35, #84).
- The engine REST API resolves a human actor's tenant from an existing actor row, a verified
  OIDC claim, or the configured single-tenant default. A client-supplied tenant is only a
  consistency check (#61).
- The demo actor fallback is disabled in production and staging deployments (#35).

### Upgrading

- Back up PostgreSQL and apply the engine Alembic migrations before starting the new services.
  Docker Compose runs its one-shot `migrate` service; Kubernetes deployments must run
  [`deploy/kubernetes/migration-job.yaml`](deploy/kubernetes/migration-job.yaml) and wait for
  it to complete before rollout.
- Set `BONDFOUNDRY_SESSION_SECRET` in place of `SECRET_KEY`. Set `BONDFOUNDRY_ENV` to the
  intended environment; use `prod` or `staging` for deployed environments (#35).
- Re-ingest ECB observations if stored curves should use the corrected SPOT discounting
  convention (#36).
