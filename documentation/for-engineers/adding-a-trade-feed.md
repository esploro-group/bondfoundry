---
description: Wiring an OMS feed into BondFoundry's create_trade tool.
---

# Adding a trade feed

Use `create_trade` as the template. Two patterns:

## Push (OMS sends to BondFoundry)

OMS calls the engine REST `/api/v1/trades/`, `/api/v1/trades/bulk` or `/api/v1/trades/upload-csv`. Each trade, and each row of a bulk or CSV upload, goes through the same policy gate as the MCP `create_trade` and `upload_trades_csv` tools, with the caller's actor id and portfolio role:

- allowed: the trade is booked (`201`; `200` for CSV) and the audit log gets `TOOL_INVOKE` and `TOOL_ALLOW` rows;
- held for approval (an agent or engine actor above materiality, or whose rolling total crosses it): nothing is booked, the response is `202` with an `approval_id` and the signed approval envelope (bulk and CSV list held rows under `held`), and the audit log gets an `APPROVAL_REQUESTED` row carrying that `approval_id`. A human books it by resubmitting with a `rationale`;
- denied (missing role, a tool in `llm_blocked_tools`, or a human above the rationale threshold without a `rationale`): `403` with the policy clause (bulk and CSV report the row under `errors`), and the audit log gets a `POLICY_VIOLATION` row.

Every row adds to the actor's session-aggregate ledger, so splitting an order into small rows still reaches the approval threshold. The agent is informed via the audit feed.

## Pull (BondFoundry polls OMS)

A fastworker job pulls new trades on a schedule and calls `create_trade` with `actor_id = engine:scheduler`. Above-materiality trades route to HITL; an operator confirms via the workspace.

For high-volume desks, prefer push — pull introduces latency between OMS booking and HITL surface. For batch-style desks (EOD ingestion), pull is simpler.

FIX 4.4 gateway is on the v1.0 path (M9).
