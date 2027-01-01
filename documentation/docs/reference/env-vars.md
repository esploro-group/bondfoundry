# Environment variables

All BondFoundry settings live in `BONDFOUNDRY_*` environment
variables. The canonical template is
[`.env.example`](https://github.com/esploro-group/bondfoundry/blob/main/.env.example).

## Headline knobs

| Variable | Purpose | Notes |
|---|---|---|
| `BONDFOUNDRY_ENV` | Deployment profile | `dev` / `staging` / `prod` |
| `BONDFOUNDRY_AUTH_BACKEND` | Auth strategy | `header-trust` / `oidc` |
| `BONDFOUNDRY_SESSION_SECRET` | Signed-cookie session key | Rotating this logs everyone out |
| `BONDFOUNDRY_ENVELOPE_SECRET` | HMAC key for approval envelopes | Defaults to the session secret when unset |
| `BONDFOUNDRY_MATERIALITY_USD` | Global T2 threshold | Overridable per portfolio |
| `BONDFOUNDRY_PROMPT_FIREWALL_MODE` | Prompt-injection firewall mode for governed tool arguments. A match refuses the call under `detect-and-sanitise` (default) and `block`; `detect` audits and lets it through; an unknown value means `block` | `off` / `detect` / `detect-and-sanitise` / `block` |
| `ANTHROPIC_API_KEY` | Claude API key for the agent | Required for the agent service |
