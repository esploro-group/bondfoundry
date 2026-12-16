# Changelog

Notable changes to BondFoundry. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## Unreleased

### Added

- `bondfoundry-desk price --clean-price` now calculates yield to maturity from a
  clean price per 100 face ([#41](https://github.com/esploro-group/bondfoundry/issues/41)).

### Fixed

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
