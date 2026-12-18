# Changelog

Notable changes to BondFoundry. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## Unreleased

### Added

- A Claude Code and Codex plugin served from this repository (`.claude-plugin/`, `.mcp.json`):
  the desk MCP server over stdio, three skills (`bond-quant-analyst`, `credit-risk-analyst`,
  `mnpi-compliance-reviewer`) and `/bondfoundry:doctor`. The agent service's role prompts now
  share their rules with the skills; `make skills-sync` copies them and a test fails on drift.
  See `documentation/integrations/agent-harnesses.md`.
- Document the public interfaces, CI compatibility matrix and upgrade steps.
  Pull requests changing `packages/`, `web/` or `config/` now require an
  Unreleased entry unless labelled `skip-changelog` (#65).

### Changed

- The built-in engine, the REST pricing API and the desk tools now settle a bond on its
  currency's lag and holiday calendar from the conventions table the QuantLib backend uses,
  instead of two weekdays for every currency
  ([#44](https://github.com/esploro-group/bondfoundry/issues/44)). This changes numbers:
  USD and GBP bonds now settle one business day after the valuation date, so when no
  `settlement_date` is given they carry one day less of accrued interest, and their prices,
  yields and risk figures move with it. Every currency now also skips its calendar's
  holidays. A currency outside the table (for example AUD) now raises an error instead of
  settling T+2; the REST API returns 422 and asks for an explicit `settlement_date`.

### Fixed

- `bondfoundry-engine` now depends on `sqlalchemy[asyncio]`, so an unlocked install
  (`uv tool install`, `pip`) that resolves SQLAlchemy 2.1 gets `greenlet` and
  `bondfoundry-mcp` starts.
- ECB euro area yield curves now use the published continuously compounded spot
  rates for discounting ([#36](https://github.com/esploro-group/bondfoundry/issues/36)).
  Curves stored before this change keep their old PAR tag and annual-compounding
  semantics; re-ingest ECB observations to replace them with the SPOT series.
- Engine and agent APIs now report their respective package versions (#21).
- Kubernetes manifests now set `BONDFOUNDRY_ENV` to `prod` or `staging`, disabling the
  development demo actor fallback. Update external secrets to supply
  `BONDFOUNDRY_SESSION_SECRET` in place of `SECRET_KEY`
  ([#35](https://github.com/esploro-group/bondfoundry/issues/35)).
- Trade and curve responses now return `created_at` as a full ISO 8601 timestamp instead of a
  date. This fixes HTTP 500 errors when validating trades created at non-midnight times and
  preserves the creation time for curves
  ([#81](https://github.com/esploro-group/bondfoundry/issues/81)).

### Security

- `PositionRepository.upsert_position` now requires a keyword-only `tenant_id` argument and scopes position lookups, creates, and updates by tenant, backed by a `(tenant_id, portfolio_id, isin, as_of)` unique constraint in migration `012_position_tenant_unique` ([#79](https://github.com/esploro-group/bondfoundry/issues/79)). Trade endpoints resolve the owning tenant from the portfolio row rather than request input.

- Invalid `BONDFOUNDRY_ENV` values now fail at startup. Use exactly `dev`, `staging`, `prod`
  or `production` (an alias for `prod`). An unset variable still defaults to `dev`
  ([#84](https://github.com/esploro-group/bondfoundry/issues/84)).

- The engine REST API no longer lets a client choose a person's tenant
  ([#61](https://github.com/esploro-group/bondfoundry/issues/61)). A `human:*` actor's tenant now
  comes from its existing `actors` row, from a verified OIDC claim named by the new
  `BONDFOUNDRY_OIDC_TENANT_CLAIM`, or from the new `BONDFOUNDRY_HUMAN_DEFAULT_TENANT` for
  single-tenant deployments. Unknown people with none of these get 403 and are not created.
  `X-Tenant-Id` is only a consistency check: a value that differs from the resolved tenant gets
  403. `llm:` and `engine:` actors are unchanged. See ADR 004.

## 0.3.0

### Added

- [FIX 4.4 gateway](documentation/integrations/oms-fix.md) for order management systems.
- Approval notifications via [Slack](documentation/integrations/slack.md)
  and [Microsoft Teams](documentation/integrations/teams.md) webhooks.
