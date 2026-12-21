---
description: AIR-DET-21 Tier-3 (hash-chained, tamper-evident, cross-session correlated) decision audit — construction, verification, integrity guarantees.
---

# Tier-3 decision audit (AIR-DET-21)

FINOS AIGF v2.0 specifies four tiers of decision audit. BondFoundry targets Tier 3:

| Tier | What it requires |
|---|---|
| 0 | Zero retention |
| 1 | Decision + outcome captured |
| 2 | Full reasoning chain captured |
| **3** | **Cryptographically tamper-evident + cross-session correlation** |

## The construction

Each row in `audit_events` carries two extra columns:

- `prev_hash` — the `row_hash` of the immediately-preceding row in the same Postgres sequence
- `row_hash` — `sha256(prev_hash + "|" + canonical_json(row_minus_hashes))`, hashed as UTF-8 (the literal `|` separator is part of the hashed bytes)

`canonical_json` produces a sorted-keys JSON serialization of the row's content (everything except `prev_hash` and `row_hash` themselves). Tampering with any field changes the row's `row_hash`; the next row's `prev_hash` no longer matches; the chain breaks.

Two integrity layers stack:

1. **Postgres triggers** reject `UPDATE` and `DELETE` on `audit_events` (migration `004`). Application code cannot modify history.
2. **Hash chain** makes even direct-DB tampering by an admin detectable on the next verification pass.

## Verification

```bash
bondfoundry-finos verify-chain --side both
```

Walks the engine `audit_events` chain and the agent `agent.db` chain end-to-end. O(n) in row count; ~1 second per million rows on commodity hardware. Output is JSON:

```json
{
  "engine": {"ok": true, "rows": 12054, "head_hash": "..."},
  "agent":  {"ok": true, "rows": 4801,  "head_hash": "..."},
  "ts":     "2026-05-27T23:30:00Z"
}
```

On failure, the first divergent row id is reported plus a diff showing which field changed.

## Cross-session correlation

`correlation_id` propagates as W3C `traceparent` from the browser → agent → MCP → engine → fastworker → notifications. Every `audit_events` row carries the same `correlation_id` for the duration of a single user action chain.

This is enforced by Phase Q (OpenTelemetry tracing) and the FastMCP HTTP middleware that pulls `traceparent` into the engine contextvar before any audit row is written.

## What this defends against

| Threat | Defence |
|---|---|
| Operator app-layer tampering with audit row | Postgres `BEFORE UPDATE` / `BEFORE DELETE` triggers reject the change |
| Admin with `psql` access rewriting history | Hash chain detects divergence on the next verification pass |
| Coordinated dropping of a contiguous range of rows | Hash chain detects (next row's `prev_hash` no longer matches) |
| Reordering rows | Hash chain breaks (canonical_json includes the row id) |
| Replay across sessions (e.g. resubmitting an old approval) | `correlation_id` per session distinguishes; the `pending_approvals` state machine forbids double-resolve |

## What this does *not* defend against

- A compromised primary DB where the attacker recomputes the entire chain after rewriting. **Mitigation:** ship the hash-chain head to an out-of-band write-once store (S3 with versioning, a separate Postgres, a printed paper log). BondFoundry doesn't ship the write-once store itself — that's an operator deployment decision documented in [`for-engineers/audit-log-design.md`](../for-engineers/audit-log-design.md).
- A determined attacker with capture of the `BONDFOUNDRY_SESSION_SECRET` who can forge approval envelopes *and* DB rows simultaneously. **Mitigation:** secret rotation + separate envelope vs session secrets.

## Why Tier 3 (and not just Tier 2)

The cost of Tier 3 vs Tier 2 is a sha256 per audit row (~µs) plus an extra index (~few percent storage overhead). The benefit is that an external auditor can independently verify integrity without trusting the operator's app stack — they get a copy of the chain head from before the period, fetch the audit extract, and re-derive the head. Match means no tampering; mismatch is unforgeable evidence.

For an external audit, that property is the difference between "the operator says these events happened" and "anyone can prove these events happened."
