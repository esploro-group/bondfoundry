# BondFoundry MCP server: install and connect

`bondfoundry-mcp` is a [Model Context Protocol](https://modelcontextprotocol.io) server
with two modes:

| Mode | What it is | Needs |
|---|---|---|
| `desk` | 16 read-only tools: bond pricing, yield, spreads, single-bond and batch risk (DV01, duration, convexity, key-rate DV01), cashflows, curve scenarios, policy-gate dry runs, FINOS AIGF lookups, audit-chain verification, FIX 4.4 order validation. 4 resources, 3 prompts. Stateless. | Nothing but Python. No database, no API keys. |
| `governed` | 20 tools over a Postgres book of record (instruments, positions, trades, curves, reports). Every call passes the policy gate (tiers T0 to T3, materiality, rationale, human approval) and writes a hash-chained, append-only audit row. | Postgres and the BondFoundry stack (`docker compose up`). |

Both speak **stdio** and **streamable HTTP** (`/mcp`, with `/healthz`). Desktop and IDE
clients should use `desk` over stdio. Every snippet below was run against this
repository.

> **Install source.** `pip install bondfoundry` does not work yet: the 0.3.0 release on
> PyPI depends on packages that were never uploaded
> ([#4](https://github.com/esploro-group/bondfoundry/issues/4)). The snippets run the
> server from a clone with [`uv`](https://docs.astral.sh/uv/getting-started/installation/):
>
> ```sh
> git clone https://github.com/esploro-group/bondfoundry
> cd bondfoundry && uv sync
> ```
>
> Replace `/path/to/bondfoundry` below with the absolute path of that clone. The other
> option is a container image you build from the clone (see "With Docker" below). The
> `Publish images` workflow pushes `ghcr.io/esploro-group/bondfoundry-mcp` on each `v*`
> tag, but that image is not public yet
> ([#5](https://github.com/esploro-group/bondfoundry/issues/5)).

For Claude Code and Codex, the plugin in this repository wraps the desk server with skills
for a bond quant analyst, a credit risk analyst and an MNPI compliance reviewer: see
[Coding agents](../documentation/integrations/agent-harnesses.md).

## Desk tools

| Tool | What it returns |
|---|---|
| `price_bond` | Clean and dirty price, accrued interest, yield to maturity; optional QuantLib cross-check. |
| `yield_from_price` | Yield to maturity solved from a clean price. |
| `bond_spreads` | G- and Z-spread from a clean price, plus I-spread with `swap_market`, in basis points. |
| `bond_risk` | Market value, DV01, CS01, modified duration, convexity; key-rate DV01 per curve node on request. |
| `batch_risk` | Batch price and risk (plus currency totals and per-row errors) for up to 500 positions in one call. |
| `bond_cashflows` | Remaining coupon and principal cashflows after settlement. |
| `run_scenario` | P&L under a parallel, twist or butterfly curve shock, plus the shocked curve. |
| `run_shift_ladder` | P&L across a fan of parallel shifts (default ±10/25/50/100bp). |
| `bootstrap_curve` | Convert par yields in percent at month tenors to continuous zeros, discount factors and interval forwards. |
| `interpolate_curve` | Interpolated rate at a tenor on a supplied curve. |
| `check_policy` | Dry run of the policy gate: Allow / RequireHumanApproval / RequireDualHumanApproval / Deny, with the rule text and AIGF ids. |
| `list_governed_tools` | The governed tools with their tier and mapped AIGF controls and risks. |
| `aigf_lookup` | A FINOS AI Governance Framework v2.0 risk or mitigation (`AIR-*`) and where BondFoundry implements it. |
| `verify_audit_chain` | Re-derives a hash-chained audit export and reports the first divergent row. |
| `validate_fix_order` | Checks a FIX 4.4 NewOrderSingle (SOH, `\|` or `^` delimited) and shows how the gateway would translate it. |
| `build_fix_order` | Builds a FIX 4.4 NewOrderSingle for a bond. |

Resources: `bondfoundry://desk/policy`, `bondfoundry://desk/tools`,
`bondfoundry://desk/aigf-mapping`, `bondfoundry://desk/model`.
Prompts: `price_and_risk`, `pre_trade_check`, `explain_control`.

For zero nodes and flat yields, the analytics use a plain DCF model (linear-interpolated curve, annual compounding,
day-count year fractions, per-currency settlement lag and holiday calendar), described in full by the
`bondfoundry://desk/model` resource. They are for analysis and testing, not a
substitute for a validated pricing library.

## Claude Code

```sh
claude mcp add bondfoundry -- \
  uv run --directory /path/to/bondfoundry bondfoundry-mcp --mode desk
```

Add `--scope project` to write it to a shared `.mcp.json`. The prompts appear as slash
commands, for example `/mcp__bondfoundry__price_and_risk`.

With Docker, build the image from the clone first:

```sh
docker build -f Dockerfile.mcp -t bondfoundry-mcp .
claude mcp add bondfoundry -- docker run -i --rm bondfoundry-mcp
```

## Claude Desktop

Settings, Developer, Edit Config (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "bondfoundry": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/bondfoundry", "bondfoundry-mcp", "--mode", "desk"]
    }
  }
}
```

If Claude Desktop cannot find `uv`, use its absolute path (`which uv`).

## Cursor

`~/.cursor/mcp.json` (all projects) or `.cursor/mcp.json` (one project) takes the same
`mcpServers` block as Claude Desktop.

## VS Code (GitHub Copilot agent mode)

`.vscode/mcp.json`:

```json
{
  "servers": {
    "bondfoundry": {
      "type": "stdio",
      "command": "uv",
      "args": ["run", "--directory", "/path/to/bondfoundry", "bondfoundry-mcp", "--mode", "desk"]
    }
  }
}
```

## Streamable HTTP

Desk server:

```sh
uv run bondfoundry-mcp --mode desk --transport streamable-http --port 8765
# endpoint: http://127.0.0.1:8765/mcp   probe: http://127.0.0.1:8765/healthz
claude mcp add --transport http bondfoundry-desk http://127.0.0.1:8765/mcp
```

Governed server (what `docker compose up` runs as `engine-mcp` on port 8001):

```sh
export DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/bondfoundry
uv run alembic -c packages/bondfoundry_engine/alembic.ini upgrade head
uv run bondfoundry-seed --demo-book
export BONDFOUNDRY_MCP_AUTH_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
uv run bondfoundry-mcp --mode governed --host 127.0.0.1 --port 8001

claude mcp add --transport http bondfoundry http://127.0.0.1:8001/mcp \
  -H "Authorization: Bearer $BONDFOUNDRY_MCP_AUTH_TOKEN" \
  -H "X-Actor-Id: human:you" -H "X-Tenant-Id: demo"
```

Each HTTP request names its caller with `X-Actor-Id` (`human:<id>`, `llm:<id>` or
`engine:<id>`) and `X-Tenant-Id`. The policy gate decides by actor kind and portfolio
role, and the audit log records the actor. With `BONDFOUNDRY_MCP_AUTH_TOKEN` set, every
path except `/healthz` needs `Authorization: Bearer <token>` before those headers are
read (the agent service and the FIX gateway send it when the variable is set). The
server will not listen on a non-loopback address without a token unless
`BONDFOUNDRY_ENV=dev`. The token authenticates the calling service, which is trusted to
name the actor, so keep the server on loopback or a private network either way. Without
a token, new `human:*` actors are not auto-provisioned, and requests with no
`X-Actor-Id` are refused unless you opt in to the demo actor for local development with
`BONDFOUNDRY_ENV=dev BONDFOUNDRY_MCP_DEV_DEMO_IDENTITY=true`. A single user should prefer
stdio, below.

The governed server also runs over stdio, taking its identity from the environment:

```sh
BONDFOUNDRY_ACTOR_ID=human:you BONDFOUNDRY_TENANT_ID=demo \
  uv run bondfoundry-mcp --mode governed --transport stdio
```

## Docker

```sh
docker build -f Dockerfile.mcp -t bondfoundry-mcp .
docker run -i --rm bondfoundry-mcp                       # desk, stdio
docker run --rm -p 8765:8765 bondfoundry-mcp \
  --mode desk --transport streamable-http --host 0.0.0.0  # desk, HTTP
```

## Agent frameworks

Working examples that launch this server over stdio, each with a `--smoke` mode that
needs no API key:

- OpenAI Agents SDK: [`examples/integrations/openai_agents/desk_agent.py`](../examples/integrations/openai_agents/desk_agent.py)
- LangChain / LangGraph: [`examples/integrations/langchain/desk_tools.py`](../examples/integrations/langchain/desk_tools.py)

`bash scripts/smoke/integrations.sh` runs both, plus the CLI and notebook checks.

## MCP Registry

[`server.json`](server.json) is the registry entry for
`io.github.esploro-group/bondfoundry`. It points at the OCI image, whose
`io.modelcontextprotocol.server.name` label matches. It is valid against the
2025-12-11 schema (CI checks it) but **not published yet**: publishing needs the image
tag to exist on GHCR and the repository to be public. Then:

```sh
mcp-publisher login github
mcp-publisher publish mcp/server.json
```
