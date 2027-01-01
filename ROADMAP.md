# Roadmap

BondFoundry 0.3.0 is alpha software. Planned work is tracked as GitHub
[milestones](https://github.com/esploro-group/bondfoundry/milestones) and on the
[roadmap board](https://github.com/orgs/esploro-group/projects/1). This page says where the
project is going and why; the issues hold the detail. Issues labelled
[`roadmap`](https://github.com/esploro-group/bondfoundry/issues?q=is%3Aissue+is%3Aopen+label%3Aroadmap)
are larger pieces of work, each with design questions to settle first. They are good to own
end to end: comment on the issue to claim one, and propose an approach in
[Discussions](https://github.com/esploro-group/bondfoundry/discussions/categories/ideas) before
writing a large pull request.

## 0.4: a governed stack you can trust

[Milestone](https://github.com/esploro-group/bondfoundry/milestone/1). Make what the README
promises true before adding more.

- The governed MCP server authenticates its callers and binds them to a tenant
  ([#1](https://github.com/esploro-group/bondfoundry/issues/1),
  [#3](https://github.com/esploro-group/bondfoundry/issues/3); design in
  [Discussions #15](https://github.com/esploro-group/bondfoundry/discussions/15)).
- The FINOS AIGF mapping claims only controls that run on governed calls
  ([#2](https://github.com/esploro-group/bondfoundry/issues/2),
  [#7](https://github.com/esploro-group/bondfoundry/issues/7)).
- `pip install bondfoundry`, the container images and `docker compose` work as documented
  ([#4](https://github.com/esploro-group/bondfoundry/issues/4),
  [#5](https://github.com/esploro-group/bondfoundry/issues/5),
  [#8](https://github.com/esploro-group/bondfoundry/issues/8),
  [#20](https://github.com/esploro-group/bondfoundry/issues/20)).
- FIX orders reach `create_trade` through the policy gate
  ([#6](https://github.com/esploro-group/bondfoundry/issues/6)).
- The pricing conventions have been checked by a practitioner
  ([#10](https://github.com/esploro-group/bondfoundry/issues/10),
  [#11](https://github.com/esploro-group/bondfoundry/issues/11)).

## 0.5: curves, spreads and limits a desk can check

[Milestone](https://github.com/esploro-group/bondfoundry/milestone/2). Make the analytics and
the policy gate useful to a real fixed-income desk.

| Issue | What | Size |
|---|---|---|
| [#26](https://github.com/esploro-group/bondfoundry/issues/26) | Build discount curves from market instruments, with stated compounding and interpolation | L |
| [#27](https://github.com/esploro-group/bondfoundry/issues/27) | G-, I- and Z-spread, and a CS01 that bumps the spread | M |
| [#28](https://github.com/esploro-group/bondfoundry/issues/28) | Pre-trade investment guideline checks (issuer, rating, duration, currency) in the policy gate | L |
| [#29](https://github.com/esploro-group/bondfoundry/issues/29) | Replay past audit rows under a candidate policy and report which decisions would change | M |
| [#30](https://github.com/esploro-group/bondfoundry/issues/30) | Book-level risk at least 10x faster | M |
| [#31](https://github.com/esploro-group/bondfoundry/issues/31) | Per-tenant notification channels in Postgres, catch-up after downtime, signed webhooks | M |

## Later: more instruments and production deployment

[Milestone](https://github.com/esploro-group/bondfoundry/milestone/3). Directions we expect to
take after 0.5. Each needs a design discussion before code.

| Issue | What | Size |
|---|---|---|
| [#32](https://github.com/esploro-group/bondfoundry/issues/32) | Callable and putable bonds: yield to worst, OAS, effective duration | L |
| [#33](https://github.com/esploro-group/bondfoundry/issues/33) | FRNs on overnight rates compounded in arrears, and inflation-linked bonds from real fixings | L |
| [#34](https://github.com/esploro-group/bondfoundry/issues/34) | Kubernetes deployment of the full governed stack, tested on kind in CI | L |

Also on the longer list, without issues yet: submitting mitigations to the FINOS AI Readiness
SIG once the controls they describe are wired in (playbook in
[`documentation/for-finos/how-to-submit.md`](documentation/for-finos/how-to-submit.md)),
credentialled CI lanes for the Bloomberg and Refinitiv adapters, cross-replica delivery for the
A2A message bus, and moving JWT handling off the deprecated `authlib.jose`.

## What exists today

- **Analytics.** A Decimal DCF engine for fixed-rate and zero-coupon bonds: price, yield,
  accrued, DV01, duration, convexity, key-rate DV01, parallel / twist / butterfly scenarios,
  five day-count conventions. An optional QuantLib cross-check for vanilla fixed-rate bonds.
  The instrument model has fields for FRNs and inflation-linked bonds, but they are not priced
  from market data yet (#33), and callables are not modelled (#32).
- **Market data.** Curve providers for the ECB, a static CSV cube, Bloomberg (HAPI and
  `blpapi`) and Refinitiv RDP; the vendor adapters are tested against recorded fixtures only.
  There is no US Treasury provider yet (#26).
- **Governance.** A pure-function policy gate with tiers, roles, materiality and a
  session-aggregate ledger; HMAC-signed approval envelopes with dual approval for destructive
  actions; an append-only, hash-chained audit log; argument-schema validation and the prompt
  firewall on every governed tool call, with audited refusals. Several other controls in the FINOS mapping
  are library code that the servers do not call yet (#2); the mapping gives each row a status.
- **Surfaces.** A stateless desk MCP server and CLI, a governed MCP server over Postgres, an
  agent service, a Vue workspace with an approvals queue, a FIX 4.4 acceptor (not yet connected
  to `create_trade`, #6), Slack and Teams notifications, OpenTelemetry tracing.
- **Evaluation.** Accuracy, policy, robustness and latency batteries with AIGF coverage
  reporting; the live-eval coverage check needs a running agent and is not in CI.

## Out of scope

- Managed-service or SaaS hosting. BondFoundry stays self-hosted.
- Live trading without adopter-side validation of the pricing maths.
- Replacing an order management, book-of-record or risk system. BondFoundry is meant to sit
  alongside whatever already runs the desk.
