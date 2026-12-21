---
description: What does an MCP server for fixed-income look like — tools + resources + identity contract?
---

# What does an MCP server for fixed-income look like?

BondFoundry's `bondfoundry-engine` MCP server is one reference. The contract:

- **20 tools across T0/T1/T2/T3** — read/compute, reversible writes, above-materiality writes (HITL), destructive (dual-HITL).
- **10 resources** under `bondfoundry://`: status, policy, instruments, portfolios, positions, latest curves, trades, reports, audit feed, actors.
- **Two transport-bound headers**: `X-Actor-Id` + `X-Tenant-Id`. Identity never comes from tool arguments, so the LLM cannot name a different actor. The server does not authenticate these headers itself ([#1](https://github.com/esploro-group/bondfoundry/issues/1)); put it behind the agent service or an authenticating proxy.
- **Streamable-http transport** at `/mcp`. Stateless HTTP; one session per `(url, actor, tenant)` from the agent's pool.

A registry entry for the stateless desk server is prepared in `mcp/server.json` but not yet published (see [MCP registry submission](../about/mcp-registry-submission.md)). Adopters with their own engine can build a similar MCP layer and reuse the policy gate from the `bondfoundry-policy` package. It is not on PyPI yet ([#4](https://github.com/esploro-group/bondfoundry/issues/4)), so install it from a clone: `uv pip install ./packages/bondfoundry_policy`.
