# Security policy

BondFoundry is alpha software and has not been pen-tested against a
production-grade adversary. We disclose known constraints openly so
adopters can decide what's safe for their environment.

## Reporting a vulnerability

Email `hello@esploro.group` (or open a GitHub security advisory in
this repo). Please include:

- Affected component (`bondfoundry_engine`, `bondfoundry_agent`, `bondfoundry_policy`, `bondfoundry_authlib`, `web`)
- Reproduction steps + expected vs actual behaviour
- Proof of concept where possible
- Disclosure window you'd like us to honour (we default to 90 days from acknowledgement)

### Response targets

These timelines are best-effort targets (not guarantees), grouped by [CVSS v4](https://www.first.org/cvss/v4.0/) severity:

| Severity (CVSS v4) | Acknowledgement | Triage | Fix or mitigation | Coordinated disclosure |
| --- | --- | --- | --- | --- |
| **Critical** (9.0–10.0) | 2 business days | 3 business days | 14 days | Upon fix release (up to 90 days) |
| **High** (7.0–8.9) | 3 business days | 5 business days | 30 days | Upon fix release (up to 90 days) |
| **Medium** (4.0–6.9) | 3 business days | 10 business days | 60 days | Next regular minor (up to 90 days) |
| **Low** (0.1–3.9) | 3 business days | 15 business days | Best effort | Next regular minor |

Please use email or **GitHub private vulnerability reporting** (**Security → Advisories → Report a vulnerability**) rather than opening a public issue.

Security fixes land on `main` as normal commits, and the changelog records each one. With your permission, we credit you there by your GitHub handle. We agree the timing of any public details with you, following the coordinated disclosure targets above.

## Supported versions

Only the latest minor receives security fixes during alpha. Once we cut v1.0 we'll support the latest two minors per the [versioning policy](documentation/about/versioning-and-deprecation.md).

| Version | Supported | Until |
| --- | --- | --- |
| Latest alpha minor (`0.x`) | Yes | Next minor release |
| Earlier alpha releases | No | End of support on next minor |
| `>= 1.0` latest two minors | Planned | Superseded by a newer minor |

## Trust boundary — read this before deploying

Two deployment topologies are supported. Picking the wrong one is a
critical misconfiguration:

| `BONDFOUNDRY_AUTH_BACKEND` | Required topology | Failure mode |
|---|---|---|
| `header-trust` (default) | The agent + engine REST MUST be behind a reverse proxy that validates the upstream IdP and injects `X-Actor-Id`. The proxy is the trust boundary. | If exposed to the open internet, anyone can set `X-Actor-Id` and there is no authentication at all. |
| `oidc` | The agent terminates OIDC directly. `BONDFOUNDRY_OIDC_*` must be set; JWKS verification happens on every Bearer-token request. | Token validation failures fail closed (401). |

### Tenant binding for people

The engine REST API never lets a client choose a person's tenant. A
`human:*` actor's tenant comes from its existing `actors` row, from the
verified OIDC claim named by `BONDFOUNDRY_OIDC_TENANT_CLAIM`, or from
`BONDFOUNDRY_HUMAN_DEFAULT_TENANT` when an operator sets it for a
single-tenant deployment. An unknown person with none of these gets 403
and no row is created. `X-Tenant-Id` is only checked against the
resolved tenant; a mismatch gets 403. With `header-trust`, the proxy
cannot assert a tenant, so new people need the default tenant or an
`actors` row created by an operator. See ADR 004.

### Governed MCP over HTTP

The engine MCP at `:8001` is intended for server-to-server use from the
agent service (and the FIX gateway). It reads the caller's identity from
`X-Actor-Id` and `X-Tenant-Id`, so the transport itself must be
authenticated:

- Set `BONDFOUNDRY_MCP_AUTH_TOKEN` to a long random secret. Every path
  except `/healthz` then needs `Authorization: Bearer <token>`, compared in
  constant time, before the identity headers are read; anything else gets
  401. The agent service and the FIX gateway send the token when the same
  variable is set in their environment.
- `bondfoundry-mcp --mode governed` refuses to start on a non-loopback
  address without a token unless `BONDFOUNDRY_ENV=dev`.
- The token authenticates the calling *service*, which is then trusted to
  assert the actor. Anyone holding it can act as any actor, so treat it like
  a database password and rotate it by changing it on every service.
- Without a token, new `human:*` actors are never auto-provisioned from
  HTTP headers, and requests with no `X-Actor-Id` are refused unless the
  dev-only opt-in `BONDFOUNDRY_MCP_DEV_DEMO_IDENTITY=true` is set.

Do not expose the engine MCP to the internet even with a token; keep it on
a private network. The stdio transport takes identity from the operator's
own environment and is unaffected.

## Audit log integrity

`audit_events` carries `BEFORE UPDATE` / `BEFORE DELETE` triggers that
raise. Once written, rows cannot be modified by application code.
Schema changes that drop or rewrite these triggers must be flagged in
review and recorded as a control change in the SOC 2 evidence pack.

## Known limitations (alpha)

- No rate limit on `/chat/stream` — a long-running session can consume worker capacity. We recommend pairing the agent with a reverse-proxy rate limiter.
- The fastworker control plane has no built-in auth; only expose its TCP port inside the cluster.
- The Vue UI is bundled with the agent in single-container deployments; serve from a different origin in zero-trust deployments and set CORS explicitly.
- `delete_instrument` cascades through orphaned trades/positions only via DB FKs. Backfill orphan rows before deleting historical reference data.
- Published images carry an SBOM and build provenance. Images built from version tags are
  also keylessly signed; verify them before deployment using the steps in
  [`deploy/README.md`](deploy/README.md). Main/edge images are not cosign-signed.

## Dependencies + provenance

We pin every dependency in `uv.lock`. The image workflow publishes SBOMs and provenance
for each pushed digest and signs version-tagged images with GitHub's OIDC identity. Verify
the signature and registry attestation before deploying a release image; the images are
private and require GHCR access.
