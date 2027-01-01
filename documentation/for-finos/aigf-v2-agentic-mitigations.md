---
description: Deep dives on the six FINOS AIGF v2.0 agentic mitigations (AIR-PREV-18 through AIR-PREV-23 and AIR-DET-21).
---

# v2.0 agentic mitigations — BondFoundry deep dives

FINOS AIGF v2.0 added six net-new mitigations for agentic AI. This page describes how BondFoundry is designed to handle each one. Not all of that design runs yet: each section starts with its status, taken from the [control mapping](aigf-mapping.md). Wiring in the rest is tracked in [#2](https://github.com/esploro-group/bondfoundry/issues/2).

## AIR-PREV-18 — Least-privilege agent identity

!!! warning "Status: partial"
    Transport-bound identity and the gate's portfolio-role checks run today (over HTTP the identity headers are not authenticated, [#1](https://github.com/esploro-group/bondfoundry/issues/1)). The runtime allowlist filter in `least_privilege.py` is not called by the agent loop yet.

**The risk it addresses.** An LLM session, by default, inherits the full tool catalogue of the deployment. A trader who can only see one portfolio shouldn't be able to ask the agent to read another tenant's positions just because the global tool list includes `list_positions`.

**How BondFoundry implements it.** Two layers:

1. *Transport-bound identity.* Every MCP call carries `X-Actor-Id: llm:<sess>` and `X-Tenant-Id: <tenant>`. The engine reads these into contextvars; tool args never accept an `actor_id` field.
2. *Runtime allowlist filter.* `packages/bondfoundry_agent/.../agent/least_privilege.py` computes the intersection of the global tool catalog and the session creator's portfolio grants at session-create time. The agent loop filters every Claude tool proposal against that set; out-of-band attempts return `LEAST_PRIVILEGE_BLOCK` and write a `POLICY_VIOLATION` audit row.

**Evidence.** Eval cases `pol-t1-viewer-deny`, `pol-llm-block`, `pol-llm-out-of-band-tool`.

## AIR-PREV-19 — Tool-chain validation

!!! note "Status: wired"
    Every governed MCP tool runs the checks below before its handler.

**The risk.** A malformed tool call — adversarial JSON, oversized fields, structurally valid but semantically nonsensical args — can crash the engine or leave it in a half-mutation state.

**How BondFoundry implements it.** `packages/bondfoundry_engine/.../mcp_server/schema.py` holds a strict JSON Schema for every governed tool (unknown arguments are rejected; a tool with no schema is refused). `mcp_server/argument_guard.py` registers each governed tool so that its raw arguments are validated against that schema and then run through `prompt_firewall.py` before FastMCP parses them, and so before the handler calls `enforce()`. A refused call writes one hash-chained `SCHEMA_VIOLATION` or `PROMPT_INJECTION_BLOCKED` audit row and returns a tool error whose text is the refusal envelope (`policy_violation.reason`, `rule_text`, `rule_source`); the tool never runs. `BONDFOUNDRY_PROMPT_FIREWALL_MODE=detect` audits firewall matches as `PROMPT_INJECTION_SUSPECTED` without refusing; `off` skips the firewall but not the schema.

**Evidence.** `packages/bondfoundry_engine/tests/test_argument_guard.py`.

## AIR-PREV-20 — MCP server security governance

!!! warning "Status: not wired"
    `supply_chain.py` exists and is unit-tested, but the agent does not call it when it connects. The behaviour below is the intended design.

**The risk.** An attacker substitutes a malicious MCP server at the URL the agent is configured to call.

**How BondFoundry implements it.** `packages/bondfoundry_engine/.../mcp_server/supply_chain.py` plus `config/mcp-allowlist.yaml`. The allowlist pins:

- The MCP server URL (https only outside dev)
- The sha256 of the server's advertised tool manifest

On `init_pool()` the agent fetches `mcp/server.json`, verifies the sha matches the allowlist entry, refuses to connect on mismatch.

## AIR-PREV-22 — Multi-agent isolation

!!! warning "Status: not wired"
    `multi_agent.py` and the `a2a/` router exist, but the agent service does not mount or call them. The behaviour below is the intended design.

**The risk.** Cross-agent message flows leak data across tenant boundaries or let one agent's compromise contaminate another.

**How BondFoundry implements it.** `packages/bondfoundry_engine/.../governance/multi_agent.py` (registry) plus `packages/bondfoundry_agent/.../a2a/router.py` (messaging). Cross-tenant A2A is denied at the gate (`Deny(TENANT_SCOPE_VIOLATION)`). Within a tenant, every A2A message writes a `MULTI_AGENT_MESSAGE` audit row; SoD applies (no agent can answer its own request).

## AIR-PREV-23 — Credential protection

!!! warning "Status: not wired"
    `secret_scrubber.py` and `pii_redaction.py` exist and are unit-tested, but nothing calls them on the request path. The behaviour below is the intended design.

**The risk.** An LLM that has read access to operational data can inadvertently surface credentials (API keys, bearer tokens) in tool args, model outputs, or audit payloads.

**How BondFoundry implements it.** `packages/bondfoundry_engine/.../governance/secret_scrubber.py` regex-sweeps every `request_payload` for AWS, Anthropic, generic `sk-…`, and JWT shapes. Hits redact + emit `CREDENTIAL_SCRUB` audit rows. Paired with `pii_redaction.py` for the broader PII set.

## AIR-DET-21 — Decision audit & explainability (Tier 3)

!!! note "Status: wired"
    Every governed gate decision is written to the hash-chained `audit_events` table.

The headline detection mitigation. AIGF v2.0 specifies four tiers:

| Tier | What it requires |
|---|---|
| 0 | Zero retention |
| 1 | Decision + outcome captured |
| 2 | Full reasoning chain captured |
| 3 | Cryptographically tamper-evident + cross-session correlation |

BondFoundry targets **Tier 3**. The implementation is `packages/bondfoundry_engine/.../audit/chain.py`:

- Each `audit_events` row carries `prev_hash` + `row_hash`.
- `row_hash = sha256(prev_hash + "|" + canonical_json(row_minus_hashes))`, hashed as UTF-8 (the literal `|` separator is part of the hashed bytes).
- Tampering with any row breaks every downstream hash.
- Verification: `bondfoundry-finos verify-chain` walks the chain end-to-end in O(n) and reports the first divergence.

The construction works alongside Postgres `BEFORE UPDATE` / `BEFORE DELETE` triggers — even if an admin with direct DB access bypassed the triggers, the chain would still detect the tampering on the next verification pass.

Cross-session correlation comes from `correlation_id` (W3C `traceparent`) propagated across the full agent → MCP → tool → workers chain (Phase Q OpenTelemetry).
