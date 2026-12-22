"""Stateless governance helpers: policy dry-run, tool catalogue, AIGF lookup, chain verify.

These call the same pure functions the governed MCP server uses
(:func:`bondfoundry_policy.evaluate`, the ``TOOL_TIER`` registry, the
``TOOL_FRAMEWORK_REF`` catalogue, :func:`bondfoundry.audit.chain.compute_row_hash`)
without a database. A dry-run decision here is exactly the decision the
gate would return for the same inputs — it does not record an audit row,
create an approval envelope, or mutate anything.
"""

from __future__ import annotations

import os
import re
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from bondfoundry_policy import (
    TOOL_FRAMEWORK_REF,
    TOOL_TIER,
    ActorContext,
    Allow,
    Deny,
    OpContext,
    PolicyConfig,
    RequireDualHumanApproval,
    RequireHumanApproval,
    evaluate,
    framework_ref_for,
    load_policy_config,
    tier_for_tool,
)

from ..audit.chain import ZERO_HASH, compute_row_hash

_AIGF_ID_RE = re.compile(r"air-[a-z]+-\d+")

ActorKind = Literal["human", "llm", "engine"]
Role = Literal["viewer", "trader", "manager"]

TIER_MEANING = {
    "T0": "read-only / compute — always allowed once the actor is authenticated",
    "T1": "reversible write — trader or manager; auto-confirms, audited",
    "T2": "material write — HITL approval above the portfolio's materiality threshold",
    "T3": "destructive — human manager only, rationale required, dual human approval",
}


def _default_policy_path() -> Path | None:
    env = os.environ.get("BONDFOUNDRY_POLICY_FILE")
    candidates = [Path(env)] if env else []
    candidates.append(Path("config/policy.yaml"))
    for p in candidates:
        if p.is_file():
            return p
    return None


@lru_cache(maxsize=8)
def _load(path: str | None) -> PolicyConfig:
    if path is None:
        return PolicyConfig(
            materiality_usd=Decimal("1000000"),
            require_rationale_above_usd=Decimal("250000"),
            llm_blocked_tools=frozenset(),
        )
    return load_policy_config(Path(path))


def policy_config(path: str | Path | None = None) -> tuple[PolicyConfig, str]:
    """Load the policy file (``BONDFOUNDRY_POLICY_FILE`` or ``config/policy.yaml``).

    Falls back to built-in defaults when no file is found. Returns the
    config and a human-readable source label.
    """
    resolved = Path(path) if path else _default_policy_path()
    cfg = _load(str(resolved) if resolved else None)
    return cfg, str(resolved) if resolved else "built-in defaults"


def check_policy(
    tool: str,
    actor_kind: ActorKind,
    role: Role | None = None,
    notional_usd: Decimal | None = None,
    portfolio_id: str | None = None,
    rationale: str | None = None,
    config: PolicyConfig | None = None,
) -> dict[str, Any]:
    """Dry-run the policy gate for a proposed action and explain the decision."""
    source = "caller-supplied"
    if config is None:
        config, source = policy_config()
    tier = tier_for_tool(tool)
    decision = evaluate(
        op=OpContext(
            tool=tool,
            tier=tier,
            portfolio_id=portfolio_id,
            notional_usd=notional_usd,
            is_destructive=tier.value == "T3",
        ),
        actor=ActorContext(
            id=f"{actor_kind}:dry-run",
            kind=actor_kind,
            tenant_id="dry-run",
            role_for_portfolio=role,
        ),
        rationale=rationale,
        config=config,
        ledger=None,
    )
    clause: dict[str, str] | None = None
    if isinstance(decision, Allow):
        kind = "Allow"
    elif isinstance(decision, RequireHumanApproval):
        kind, clause = "RequireHumanApproval", decision.clause.to_payload()
    elif isinstance(decision, RequireDualHumanApproval):
        kind, clause = "RequireDualHumanApproval", decision.clause.to_payload()
    elif isinstance(decision, Deny):
        kind, clause = "Deny", decision.clause.to_payload()
    else:  # pragma: no cover - exhaustive over Decision
        kind = type(decision).__name__
    return {
        "decision": kind,
        "tool": tool,
        "tier": tier.value,
        "tier_meaning": TIER_MEANING[tier.value],
        "clause": clause,
        "effective_materiality_usd": str(config.effective_materiality(portfolio_id)),
        "effective_rationale_threshold_usd": str(
            config.effective_rationale_threshold(portfolio_id)
        ),
        "framework_ref": framework_ref_for(tool).to_dict(),
        "policy_source": source,
        "policy_sha256": config.policy_sha256,
        "note": (
            "Dry run: no audit row, approval envelope or session-aggregate ledger update. "
            "The live gate also aggregates notional across a session to close split-trade bypasses."
        ),
    }


def governed_tools() -> list[dict[str, Any]]:
    """Every tool the governed server can route, with its tier and AIGF references."""
    rows = []
    for tool, tier in sorted(TOOL_TIER.items(), key=lambda kv: (kv[1].value, kv[0])):
        ref = TOOL_FRAMEWORK_REF.get(tool)
        rows.append(
            {
                "tool": tool,
                "tier": tier.value,
                "tier_meaning": TIER_MEANING[tier.value],
                "aigf_controls": list(ref.controls) if ref else [],
                "aigf_risks": list(ref.risks_addressed) if ref else [],
            }
        )
    return rows


def aigf_lookup(query: str) -> dict[str, Any]:
    """Find FINOS AIGF v2.0 ids (``AIR-SEC-24``) or keywords in the BondFoundry mapping."""
    from bondfoundry_finos.cross_framework import CROSS_FRAMEWORK_REFS
    from bondfoundry_finos.mapping import MAPPING
    from bondfoundry_policy import AIRMitigationId, AIRRiskId

    q = query.strip().lower()
    if not q:
        raise ValueError("query must not be empty")
    is_id_query = _AIGF_ID_RE.fullmatch(q) is not None
    names = {m.value: m.name.replace("_", " ").lower() for m in AIRMitigationId}
    names.update({r.value: r.name.replace("_", " ").lower() for r in AIRRiskId})

    rows = []
    for row in MAPPING:
        if is_id_query:
            if row.air_id.lower() != q:
                continue
        else:
            hay = f"{row.air_id} {row.name} {row.primitive} {row.notes}".lower()
            if q not in hay:
                continue
        rows.append(
            {
                "air_id": row.air_id,
                "name": row.name,
                "where_in_code": row.primitive,
                "status": row.status,
                "status_note": row.status_note,
                "eval_cases": list(row.eval_cases),
                "audit_tier": row.tier,
                "evidence_class": row.evidence_class,
                "notes": row.notes,
                "cross_framework": CROSS_FRAMEWORK_REFS.get(row.air_id, {}),
            }
        )
    if is_id_query:
        matched_ids = {r["air_id"] for r in rows} | {k for k in names if k.lower() == q}
    else:
        matched_ids = {r["air_id"] for r in rows} | {
            k for k, v in names.items() if q in k.lower() or q in v
        }
    tools = [
        t["tool"]
        for t in governed_tools()
        if matched_ids & (set(t["aigf_controls"]) | set(t["aigf_risks"]))
    ]
    return {
        "query": query,
        "framework": "FINOS AI Governance Framework v2.0",
        "mapping": rows,
        "ids": sorted(matched_ids),
        "tools_tagged": tools,
    }


def verify_audit_chain(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Re-compute the sha256 chain over exported ``audit_events`` rows, per tenant."""
    by_tenant: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_tenant.setdefault(str(row.get("tenant_id")), []).append(row)
    results = []
    for tenant, tenant_rows in sorted(by_tenant.items()):
        tenant_rows.sort(key=lambda r: r["id"])
        prev = ZERO_HASH
        result: dict[str, Any] = {"tenant_id": tenant, "rows": len(tenant_rows), "ok": True}
        for row in tenant_rows:
            if row.get("prev_hash") != prev:
                result.update(ok=False, first_divergent_id=row["id"], field="prev_hash")
                break
            if row.get("row_hash") != compute_row_hash(prev, row):
                result.update(ok=False, first_divergent_id=row["id"], field="row_hash")
                break
            prev = row["row_hash"]
        result["head_hash"] = prev
        results.append(result)
    return {"ok": all(r["ok"] for r in results), "tenants": results}


__all__ = [
    "TIER_MEANING",
    "aigf_lookup",
    "check_policy",
    "governed_tools",
    "policy_config",
    "verify_audit_chain",
]
