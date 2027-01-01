# Configuration

All BondFoundry settings live in `BONDFOUNDRY_*` environment
variables. See [`.env.example`](https://github.com/esploro-group/bondfoundry/blob/main/.env.example)
in the repo for the full template, and the
[reference page](reference/env-vars.md) for the headline knobs.

## Headline knobs

- `BONDFOUNDRY_ENV` — `dev` / `staging` / `prod`.
- `BONDFOUNDRY_AUTH_BACKEND` — `header-trust` / `oidc`.
- `BONDFOUNDRY_SESSION_SECRET` — rotate to log everyone out.
- `BONDFOUNDRY_ENVELOPE_SECRET` — HMAC key for approval envelopes
  (defaults to `BONDFOUNDRY_SESSION_SECRET` when unset).
- `BONDFOUNDRY_MATERIALITY_USD` — global T2 threshold (overridable
  per portfolio).
- `BONDFOUNDRY_PROMPT_FIREWALL_MODE` —
  `off` / `detect` / `detect-and-sanitise` / `block` (default
  `detect-and-sanitise`; an unknown value means `block`). The governed MCP
  server runs every tool call's string arguments through the firewall before
  the tool runs. Tool arguments are never rewritten, so a match under
  `detect-and-sanitise` or `block` refuses the call and writes a
  `PROMPT_INJECTION_BLOCKED` audit row; `detect` writes a
  `PROMPT_INJECTION_SUSPECTED` row and lets the call through; `off` skips
  the firewall. Argument-schema validation always runs.

## Secrets handling

Secrets are read from environment variables only — no keyring, no
encrypted file. Rotating `BONDFOUNDRY_SESSION_SECRET` invalidates all
existing sessions; rotating `BONDFOUNDRY_ENVELOPE_SECRET` invalidates
all pending HITL approvals.
