---
description: Complete reference for every BONDFOUNDRY_* environment variable.
---

# Environment variables

The canonical list — see `.env.example` for copy-paste-ready defaults.

Each secret (`DATABASE_URL`, `BONDFOUNDRY_SESSION_SECRET`,
`BONDFOUNDRY_ENVELOPE_SECRET`, `BONDFOUNDRY_OIDC_CLIENT_SECRET`,
`ANTHROPIC_API_KEY`, `BONDFOUNDRY_NOTIFICATIONS_KEY`) can instead be read from
a file named by `<NAME>_FILE`; the file wins when both are set. See
[Secrets](../operations/secrets.md).

## Core

| Var | Default | Purpose |
|---|---|---|
| `BONDFOUNDRY_ENV` | `dev` | `dev` / `staging` / `prod` — drives banner + auth fallback |
| `DATABASE_URL` | `postgresql+asyncpg://...` | Async SQLAlchemy connection string; or `DATABASE_URL_FILE`. The local default is refused when `BONDFOUNDRY_ENV=prod` |
| `LOG_LEVEL` | `INFO` |  |
| `LOG_JSON` | `true` |  |

## Ports

| Var | Default | Purpose |
|---|---|---|
| `BONDFOUNDRY_ENGINE_REST_PORT` | `8000` | engine REST |
| `BONDFOUNDRY_ENGINE_MCP_PORT` | `8001` | engine MCP |
| `BONDFOUNDRY_AGENT_PORT` | `9000` | agent service |
| `BONDFOUNDRY_FASTWORKER_CONTROL_PLANE` | `tcp://0.0.0.0:6000` | NNG bind for control plane; subworkers point at the same address |

## Auth

| Var | Default | Purpose |
|---|---|---|
| `BONDFOUNDRY_AUTH_BACKEND` | `header-trust` | `header-trust` / `oidc` |
| `BONDFOUNDRY_SESSION_SECRET` | (required) | itsdangerous signing key; or `BONDFOUNDRY_SESSION_SECRET_FILE` |
| `BONDFOUNDRY_DEMO_HUMAN_ACTOR` | `human:demo-user` | dev fallback identity |
| `BONDFOUNDRY_MCP_AUTH_TOKEN` | unset | shared bearer token for the governed MCP over HTTP; when set, every path except `/healthz` needs `Authorization: Bearer <token>`. Required outside dev on a non-loopback bind. The agent and FIX gateway send it when set |
| `BONDFOUNDRY_MCP_DEV_DEMO_IDENTITY` | unset | `true` lets governed MCP HTTP requests with no `X-Actor-Id` run as `BONDFOUNDRY_DEMO_HUMAN_ACTOR`; ignored unless `BONDFOUNDRY_ENV=dev` |
| `BONDFOUNDRY_DEMO_TENANT` | `demo` | dev fallback tenant for `llm:` and `engine:` actors; never used for humans |
| `BONDFOUNDRY_HEADER_TRUST_HEADER` | `x-actor-id` | header carrying actor id |
| `BONDFOUNDRY_HEADER_TRUST_PREFIX` | `human:proxy` | prefix prepended to bare values |
| `BONDFOUNDRY_OIDC_ISSUER` | — | IdP issuer URL |
| `BONDFOUNDRY_OIDC_CLIENT_ID` | — |  |
| `BONDFOUNDRY_OIDC_CLIENT_SECRET` | — | or `BONDFOUNDRY_OIDC_CLIENT_SECRET_FILE` |
| `BONDFOUNDRY_OIDC_REDIRECT_URI` | — | usually `https://host/auth/callback` |
| `BONDFOUNDRY_OIDC_SCOPES` | `openid profile email` |  |
| `BONDFOUNDRY_OIDC_ACTOR_CLAIM` | `sub` | which claim becomes the actor id suffix |
| `BONDFOUNDRY_OIDC_TENANT_CLAIM` | unset | verified claim that names a human's tenant; sign-in fails if it is set and missing |
| `BONDFOUNDRY_HUMAN_DEFAULT_TENANT` | unset | engine REST: tenant for new human actors with no tenant claim (single-tenant deployments); unset means they are refused |

## Policy

| Var | Default | Purpose |
|---|---|---|
| `BONDFOUNDRY_MATERIALITY_USD` | `1000000` | global materiality threshold |
| `BONDFOUNDRY_REQUIRE_RATIONALE_USD` | `250000` | rationale required above this |
| `BONDFOUNDRY_POLICY_FILE` | `config/policy.yaml` | path to the loaded policy file |

## Agent + LLM

| Var | Default | Purpose |
|---|---|---|
| `BONDFOUNDRY_AGENT_MODEL` | `claude-opus-4-7` | Claude model id used by the agent |
| `BONDFOUNDRY_EVAL_MODEL` | `claude-sonnet-4-6` | model used for eval scoring |
| `BONDFOUNDRY_AGENT_DB_PATH` | `./data/agent.db` | SQLite agent.db |
| `BONDFOUNDRY_ENGINE_MCP_URL` | `http://localhost:8001/mcp` | MCP endpoint the agent connects to |
| `ANTHROPIC_API_KEY` | (required for agent) | or `ANTHROPIC_API_KEY_FILE` |
