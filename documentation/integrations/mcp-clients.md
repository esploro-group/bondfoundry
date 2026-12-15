---
description: Connect Claude Code, Claude Desktop, Cursor and VS Code to the BondFoundry MCP server.
---

# MCP clients

`bondfoundry-mcp` runs in two modes:

- **`desk`**: 14 read-only tools (bond pricing, yield, spreads, risk, cashflows, curve scenarios,
  policy-gate dry runs, FINOS AIGF lookups, audit-chain verification, FIX 4.4
  validation), 4 resources and 3 prompts. Stateless: no database, no API keys. This is
  the mode for desktop and IDE clients.
- **`governed`**: the 19 policy-gated tools over the Postgres book of record described in
  [MCP tools](../reference/mcp-tools.md). This is what `docker compose up` runs.

Both speak stdio and streamable HTTP (`/mcp`, plus `/healthz`).

![A stdio MCP session against the desk server](../assets/screenshots/mcp-desk-session.png)

The BondFoundry packages are not on PyPI yet. Clone the repository, run `uv sync`, and
use the clone's absolute path in place of `/path/to/bondfoundry` below.

## Claude Code

```sh
claude mcp add bondfoundry -- \
  uv run --directory /path/to/bondfoundry bondfoundry-mcp --mode desk
```

Add `--scope project` to share it through `.mcp.json`. Prompts appear as slash commands,
for example `/mcp__bondfoundry__price_and_risk`.

## Claude Desktop and Cursor

`claude_desktop_config.json` (Settings, Developer, Edit Config), or `~/.cursor/mcp.json`:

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

## VS Code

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

```sh
uv run bondfoundry-mcp --mode desk --transport streamable-http --port 8765
# http://127.0.0.1:8765/mcp
```

The governed server listens on port 8001 in the compose stack. Each request names its
caller with `X-Actor-Id` (`human:`, `llm:` or `engine:` prefix) and `X-Tenant-Id`. These
headers are not authenticated by the MCP transport, so keep the governed server on a
private network behind the BondFoundry agent or an authenticating proxy.

```sh
claude mcp add --transport http bondfoundry http://127.0.0.1:8001/mcp \
  -H "X-Actor-Id: human:you" -H "X-Tenant-Id: demo"
```

## Container image

```sh
docker build -f Dockerfile.mcp -t bondfoundry-mcp .
docker run -i --rm bondfoundry-mcp          # desk mode over stdio
```

The `Publish images` workflow pushes it as `ghcr.io/esploro-group/bondfoundry-mcp` on
each `v*` tag, but that image is not public yet
([#5](https://github.com/esploro-group/bondfoundry/issues/5)), so build it locally as
above. The MCP Registry entry prepared in `mcp/server.json` (name
`io.github.esploro-group/bondfoundry`) points at that image and has not been published.

The full install guide, with every snippet, is
[`mcp/README.md`](https://github.com/esploro-group/bondfoundry/blob/main/mcp/README.md).
