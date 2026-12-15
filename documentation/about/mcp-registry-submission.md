---
description: Status of the BondFoundry MCP server's entry for the public MCP registry.
---

# MCP registry submission

**Status: prepared, not published.** BondFoundry is not listed in the public MCP
registry yet, and it is not listed on Smithery. The entry is ready in
[`mcp/server.json`](https://github.com/esploro-group/bondfoundry/blob/main/mcp/server.json),
and CI validates it against the registry schema on every pull request.

What the entry describes:

- Name: `io.github.esploro-group/bondfoundry`
- Server: the stateless **desk** server (`bondfoundry-mcp --mode desk`): 14 read-only
  tools, 4 resources and 3 prompts. No database and no API keys.
- Package: the OCI image `ghcr.io/esploro-group/bondfoundry-mcp`, over stdio.

Publishing needs that image to be public first
([#5](https://github.com/esploro-group/bondfoundry/issues/5)). Until then, run the server
from a clone or build the image locally; see
[MCP clients](../integrations/mcp-clients.md).

The **governed** server (`--mode governed`, 19 tools over Postgres) is not part of the
registry entry. It takes the caller's identity from `X-Actor-Id` and `X-Tenant-Id`
headers without authenticating them
([#1](https://github.com/esploro-group/bondfoundry/issues/1)), so it must sit behind the
agent service or an authenticating proxy.
