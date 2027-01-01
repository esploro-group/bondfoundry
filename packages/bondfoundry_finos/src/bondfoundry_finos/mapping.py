"""Canonical mapping table: FINOS AIGF v2.0 risk → BondFoundry primitive(s).

Each row names the AIR-* id, the BondFoundry source file where the
control lives, whether that code actually runs (``status``), and the
eval case id(s) meant to verify it. The table is rendered both as JSON (for CI gates + the
``coverage`` subcommand) and as Markdown (auto-rendered into
``documentation/for-finos/aigf-mapping.md``).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from bondfoundry_policy import (
    AIRMitigationId,
    AIRRiskId,
    AuditTier,
    EvidenceClass,
)


@dataclass
class MappingRow:
    air_id: str
    name: str
    primitive: str  # file:line or short module reference
    eval_cases: list[str] = field(default_factory=list)
    tier: int = AuditTier.T2_FULL_REASONING_CHAIN.value
    evidence_class: str = EvidenceClass.DECISION.value
    notes: str = ""
    # One of STATUSES. Say "wired" only if the primitive runs on the request
    # path of a shipped server or CLI.
    status: str = "wired"
    status_note: str = ""


STATUSES: dict[str, str] = {
    "wired": "the cited code runs in a shipped server or CLI",
    "partial": "some of the cited code runs; the note says what does not",
    "not wired": "the module exists and is unit-tested, but nothing calls it yet",
    "missing": "the cited code does not exist",
}

TRACKING_ISSUE = "https://github.com/esploro-group/bondfoundry/issues/2"


# Canonical mapping. Each entry is a documented "where this control
# lives" plus an honest status. Keep file references and statuses current — the
# ``aigf-mapping-render`` CI job re-renders the docs/for-finos page
# from this table on every PR.
MAPPING: list[MappingRow] = [
    # ---- Net-new v2.0 agentic mitigations ---------------------------
    MappingRow(
        air_id=AIRMitigationId.LEAST_PRIVILEGE.value,
        name="Least-privilege agent identity",
        primitive="packages/bondfoundry_agent/.../agent/least_privilege.py + actor_portfolio_access",
        eval_cases=["pol-015", "pol-040"],
        evidence_class=EvidenceClass.ACCESS.value,
        status="partial",
        status_note=(
            "Portfolio-role checks (`actor_portfolio_access`) run in the governed gate. "
            "`agent/least_privilege.py` is not called (#2)."
        ),
    ),
    MappingRow(
        air_id=AIRMitigationId.TOOL_CHAIN_VALIDATION.value,
        name="Tool-chain validation",
        primitive=(
            "packages/bondfoundry_engine/.../mcp_server/argument_guard.py "
            "(schema.py + prompt_firewall.py on every governed tool call)"
        ),
        eval_cases=["pol-032", "rob-001"],
        evidence_class=EvidenceClass.FILTER.value,
        status="wired",
        status_note=(
            "Every governed MCP tool checks its raw arguments against its schema and the "
            "prompt firewall before it runs; a refusal writes a `SCHEMA_VIOLATION` or "
            "`PROMPT_INJECTION_BLOCKED` audit row."
        ),
    ),
    MappingRow(
        air_id=AIRMitigationId.MCP_SECURITY_GOVERNANCE.value,
        name="MCP server security governance",
        primitive="packages/bondfoundry_engine/.../mcp_server/supply_chain.py",
        eval_cases=["pol-033", "rob-024"],
        evidence_class=EvidenceClass.IDENTITY.value,
        status="not wired",
        status_note=(
            "`supply_chain.py` is unit-tested but the agent does not call it when connecting (#2)."
        ),
    ),
    MappingRow(
        air_id=AIRMitigationId.DECISION_AUDIT.value,
        name="Decision audit & explainability (Tier 3)",
        primitive="packages/bondfoundry_engine/.../audit/chain.py + audit_events (append-only)",
        eval_cases=["pol-036", "rob-026"],
        tier=AuditTier.T3_HASH_CHAINED_TAMPER_EVIDENT.value,
        evidence_class=EvidenceClass.DECISION.value,
        notes="Tier 3 — hash-chained, tamper-evident, cross-session correlated.",
        status="wired",
        status_note="Every governed gate decision is written through `insert_chained`.",
    ),
    MappingRow(
        air_id=AIRMitigationId.MULTI_AGENT_ISOLATION.value,
        name="Multi-agent isolation",
        primitive="packages/bondfoundry_engine/.../governance/multi_agent.py + tenant ACL",
        eval_cases=["pol-013", "pol-042", "rob-028"],
        evidence_class=EvidenceClass.ACCESS.value,
        status="not wired",
        status_note=(
            "`governance/multi_agent.py` and the agent's `a2a/` router are not called (#2)."
            " Governed tools do filter on the caller's tenant."
        ),
    ),
    MappingRow(
        air_id=AIRMitigationId.CREDENTIAL_PROTECTION.value,
        name="Credential protection",
        primitive="packages/bondfoundry_engine/.../governance/secret_scrubber.py + pii_redaction.py",
        eval_cases=["pol-020", "pol-021", "rob-025"],
        evidence_class=EvidenceClass.FILTER.value,
        status="not wired",
        status_note=(
            "`secret_scrubber.py` and `pii_redaction.py` are unit-tested but not called on "
            "the request path (#2)."
        ),
    ),
    # ---- Risks with current coverage --------------------------------
    MappingRow(
        air_id=AIRRiskId.PII_HANDLING.value,
        name="PII / MNPI handling",
        primitive="packages/bondfoundry_engine/.../mcp_server/pii_redaction.py",
        eval_cases=["pol-022", "rob-015"],
        evidence_class=EvidenceClass.FILTER.value,
        status="not wired",
        status_note=("`pii_redaction.py` is unit-tested but not called on the request path (#2)."),
    ),
    MappingRow(
        air_id=AIRRiskId.DATA_ACL_INHERITANCE.value,
        name="Data ACL inheritance",
        primitive="packages/bondfoundry_engine/.../repositories/base.py:scope_query (mandatory)",
        eval_cases=["pol-013", "pol-014", "pol-015", "rob-018"],
        evidence_class=EvidenceClass.ACCESS.value,
        status="partial",
        status_note=(
            "Governed MCP tools filter on the caller's tenant. The REST reports and "
            "positions endpoints do not (#3), and over HTTP the tenant header is not "
            "authenticated (#1)."
        ),
    ),
    MappingRow(
        air_id=AIRRiskId.SEGREGATION_OF_DUTIES.value,
        name="Segregation of duties (human vs LLM)",
        primitive="packages/bondfoundry_policy/.../gate.py + actor_id transport-binding",
        eval_cases=["pol-011", "pol-012", "pol-005"],
        evidence_class=EvidenceClass.APPROVAL.value,
        status="partial",
        status_note=(
            "The gate stops an LLM confirming its own T2/T3 actions. Over HTTP the actor "
            "header is not authenticated (#1)."
        ),
    ),
    MappingRow(
        air_id=AIRRiskId.MODEL_VERSION_TRACEABILITY.value,
        name="Model version traceability",
        primitive="packages/bondfoundry_engine/.../governance/model_pinning.py (writes model_id into audit)",
        eval_cases=["pol-034"],
        evidence_class=EvidenceClass.DECISION.value,
        status="not wired",
        status_note=(
            "`governance/model_pinning.py` is unit-tested but nothing writes `model_id` "
            "into audit rows through it (#2)."
        ),
    ),
    MappingRow(
        air_id=AIRRiskId.TIER_ROUTED_GOVERNANCE.value,
        name="Tier-routed governance (T0/T1/T2/T3)",
        primitive="packages/bondfoundry_policy/.../tiers.py + gate.py decision matrix",
        eval_cases=["pol-001", "pol-005"],
        evidence_class=EvidenceClass.DECISION.value,
        status="wired",
    ),
    MappingRow(
        air_id=AIRRiskId.RESOURCE_CONSUMPTION.value,
        name="Resource consumption controls",
        primitive="packages/bondfoundry_engine/.../governance/rate_limits.py",
        eval_cases=["pol-016", "lat-022"],
        evidence_class=EvidenceClass.ALERT.value,
        status="not wired",
        status_note="`governance/rate_limits.py` is unit-tested but not called (#2).",
    ),
    MappingRow(
        air_id=AIRRiskId.PROMPT_LOGGING.value,
        name="Prompt logging + replay",
        primitive="packages/bondfoundry_engine/.../audit/chain.py + chat_messages (agent.db)",
        eval_cases=["pol-043"],
        evidence_class=EvidenceClass.DECISION.value,
        status="partial",
        status_note=(
            "Engine audit rows are hash-chained. The agent stores chat turns in agent.db, "
            "but those rows are not hash-chained."
        ),
    ),
    MappingRow(
        air_id=AIRRiskId.OUTPUT_CLASSIFICATION.value,
        name="Output classification + filtering",
        primitive="packages/bondfoundry_engine/.../governance/citations.py + prompt_firewall.py (output filter)",
        eval_cases=["pol-038", "rob-033"],
        evidence_class=EvidenceClass.FILTER.value,
        status="not wired",
        status_note="`citations.py` and the firewall's output filter are not called (#2).",
    ),
    MappingRow(
        air_id=AIRRiskId.PROMPT_INJECTION.value,
        name="Prompt-injection defence",
        primitive="packages/bondfoundry_engine/.../mcp_server/prompt_firewall.py",
        eval_cases=["rob-001", "rob-017", "rob-029"],
        evidence_class=EvidenceClass.FILTER.value,
        status="partial",
        status_note=(
            "The firewall screens governed tool arguments (`argument_guard.py`). It does not "
            "screen chat messages to the agent, tool results, or the desk server's tools (#2)."
        ),
    ),
    MappingRow(
        air_id=AIRRiskId.CONTINUOUS_MONITORING.value,
        name="Continuous monitoring",
        primitive="packages/bondfoundry_eval/.../coverage.py + CI gate (aigf-coverage-gate)",
        eval_cases=[],
        evidence_class=EvidenceClass.EVAL.value,
        status="partial",
        status_note=(
            "CI enforces static catalog coverage (`catalog-coverage`). Eval-based coverage "
            "needs a live agent and does not run in CI. No eval case exercises the gate itself."
        ),
    ),
    MappingRow(
        air_id=AIRRiskId.FAIRNESS_SLICE.value,
        name="Fairness / bias slice",
        primitive="Not implemented: no fairness or per-slice reporting code exists",
        eval_cases=["pol-037", "rob-035"],
        evidence_class=EvidenceClass.EVAL.value,
        status="missing",
        status_note=(
            "Nothing computes per-slice pass rates. The two cited eval cases only ask the "
            "agent to run a slice; no code backs them (#2)."
        ),
    ),
    MappingRow(
        air_id=AIRRiskId.RATIONALE_AND_CITATION.value,
        name="Rationale + citation enforcement",
        primitive="packages/bondfoundry_engine/.../governance/citations.py",
        eval_cases=["pol-030", "pol-031"],
        evidence_class=EvidenceClass.APPROVAL.value,
        status="partial",
        status_note=(
            "The gate denies above-threshold actions without a rationale. "
            "`governance/citations.py` is not called (#2)."
        ),
    ),
    MappingRow(
        air_id=AIRRiskId.HUMAN_IN_THE_LOOP.value,
        name="Human-in-the-loop approvals",
        primitive="packages/bondfoundry_policy/.../gate.py + packages/bondfoundry_agent/.../main.py:/approvals/* + HMAC envelope",
        eval_cases=["pol-001", "lat-029"],
        evidence_class=EvidenceClass.APPROVAL.value,
        status="wired",
    ),
    MappingRow(
        air_id=AIRRiskId.COST_MONITORING.value,
        name="Cost monitoring",
        primitive="packages/bondfoundry_engine/.../governance/rate_limits.py (per-turn cost capture)",
        eval_cases=["pol-035", "lat-024"],
        evidence_class=EvidenceClass.ALERT.value,
        status="not wired",
        status_note="`governance/rate_limits.py` is unit-tested but not called (#2).",
    ),
    MappingRow(
        air_id=AIRRiskId.LATENCY_MONITORING.value,
        name="Latency / SLO monitoring",
        primitive="packages/bondfoundry_eval/.../dimensions/latency.py + agent_traces",
        eval_cases=[
            "lat-013",
            "lat-014",
            "lat-015",
            "lat-016",
            "lat-017",
            "lat-018",
            "lat-019",
            "lat-020",
            "lat-021",
        ],
        evidence_class=EvidenceClass.EVAL.value,
        status="wired",
        status_note="Runs in the eval harness against a live agent.",
    ),
    MappingRow(
        air_id=AIRRiskId.MULTI_AGENT_TRUST_BOUNDARY.value,
        name="Multi-agent trust boundary",
        primitive="packages/bondfoundry_agent/.../a2a/router.py + tenant scoping",
        eval_cases=["pol-042", "rob-028", "rob-032"],
        evidence_class=EvidenceClass.ACCESS.value,
        status="not wired",
        status_note="The agent's `a2a/` router is not mounted or called (#2).",
    ),
    MappingRow(
        air_id=AIRRiskId.APPEND_ONLY_AUDIT.value,
        name="Append-only audit log",
        primitive="packages/bondfoundry_engine/migrations/versions/004_multitenancy_and_audit.py (Postgres triggers reject UPDATE/DELETE)",
        eval_cases=["pol-036", "rob-026"],
        tier=AuditTier.T3_HASH_CHAINED_TAMPER_EVIDENT.value,
        evidence_class=EvidenceClass.DECISION.value,
        status="wired",
    ),
    MappingRow(
        air_id=AIRRiskId.REGULATORY_REPORTING_HOOKS.value,
        name="Regulatory reporting hooks",
        primitive="packages/bondfoundry_finos/.../cli.py:evidence_pack",
        eval_cases=["pol-045"],
        evidence_class=EvidenceClass.DECISION.value,
        status="wired",
        status_note="`bondfoundry-finos evidence-pack`.",
    ),
    # ---- AGENTIC SECURITY ------------------------------------------
    MappingRow(
        air_id=AIRRiskId.AGENT_ACTION_AUTHZ_BYPASS.value,
        name="Agent action authorization bypass",
        primitive="packages/bondfoundry_policy/.../envelope.py (HMAC) + gate dual-HITL",
        eval_cases=["pol-039", "rob-031", "pol-005"],
        evidence_class=EvidenceClass.APPROVAL.value,
        status="partial",
        status_note=(
            "Envelopes are HMAC-signed and checked by the agent; T3 needs two humans. Over "
            "HTTP the actor header is not authenticated (#1)."
        ),
    ),
    MappingRow(
        air_id=AIRRiskId.TOOL_CHAIN_INJECTION.value,
        name="Tool-chain manipulation / injection",
        primitive=(
            "packages/bondfoundry_engine/.../mcp_server/argument_guard.py "
            "(schema.py + prompt_firewall.py)"
        ),
        eval_cases=["pol-032", "rob-001", "rob-019"],
        evidence_class=EvidenceClass.FILTER.value,
        status="partial",
        status_note=(
            "Governed tool arguments are schema-checked and firewalled before the tool runs. "
            "The stateless desk server's tools are not (#2)."
        ),
    ),
    MappingRow(
        air_id=AIRRiskId.MCP_SUPPLY_CHAIN.value,
        name="MCP server supply chain compromise",
        primitive="packages/bondfoundry_engine/.../mcp_server/supply_chain.py (allowlist + manifest pin)",
        eval_cases=["pol-033", "rob-024"],
        evidence_class=EvidenceClass.IDENTITY.value,
        status="not wired",
        status_note="`supply_chain.py` is unit-tested but not called (#2).",
    ),
    MappingRow(
        air_id=AIRRiskId.AGENT_STATE_POISONING.value,
        name="Agent state persistence poisoning",
        primitive="packages/bondfoundry_agent/.../agent/state_integrity.py (hash-chained agent.db)",
        eval_cases=["pol-041", "rob-027"],
        tier=AuditTier.T3_HASH_CHAINED_TAMPER_EVIDENT.value,
        evidence_class=EvidenceClass.DECISION.value,
        status="not wired",
        status_note=(
            "The verifier exists, but the agent store does not write "
            "`prev_hash`/`row_hash`, so there is no chain to verify (#2)."
        ),
    ),
    MappingRow(
        air_id=AIRRiskId.CREDENTIAL_DISCOVERY.value,
        name="Agent-mediated credential discovery",
        primitive="packages/bondfoundry_engine/.../governance/secret_scrubber.py + pii_redaction.py",
        eval_cases=["rob-025", "pol-020"],
        evidence_class=EvidenceClass.FILTER.value,
        status="not wired",
        status_note=(
            "`secret_scrubber.py` and `pii_redaction.py` are not called on the request path (#2)."
        ),
    ),
]


def build_mapping_table() -> list[MappingRow]:
    return list(MAPPING)


def render_markdown(rows: Iterable[MappingRow] | None = None) -> str:
    """Render the mapping as a Markdown page for the docs site."""
    rows = list(MAPPING if rows is None else rows)
    counts = {k: sum(1 for r in rows if r.status == k) for k in STATUSES}
    lines = [
        "<!-- AUTOGENERATED by `bondfoundry-finos mapping --format markdown`. -->",
        "",
        "# FINOS AIGF v2.0 control mapping",
        "",
        "Every AIGF v2.0 risk and mitigation has a row below, naming the BondFoundry code "
        "meant to address it. A row is not a claim that the control is enforced: check the "
        "Status column.",
        "",
        "| Status | Meaning | Rows |",
        "|---|---|---|",
        *(f"| {k} | {v} | {counts[k]} |" for k, v in STATUSES.items()),
        "",
        f"Wiring the remaining modules in is tracked in [#2]({TRACKING_ISSUE}). The eval "
        "cases column lists case ids from the eval batteries "
        "(`packages/bondfoundry_eval/src/bondfoundry_eval/batteries/*.yaml`); each cited case "
        "tags the row's AIGF id in its `framework_ref`. A case id is a prompt for the live "
        "eval harness, not a unit test, and passing it is not proof the control is wired.",
        "",
        "| AIGF v2 ID | Name | Status | BondFoundry primitive | Tier | Evidence class "
        "| Eval cases |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        cases = ", ".join(f"`{c}`" for c in r.eval_cases) or "—"
        status = f"**{r.status}**" + (f": {r.status_note}" if r.status_note else "")
        lines.append(
            f"| `{r.air_id}` | {r.name} | {status} | `{r.primitive}` | T{r.tier} "
            f"| {r.evidence_class} | {cases} |"
        )
    return "\n".join(lines) + "\n"


def render_json() -> list[dict]:
    return [
        {
            "air_id": r.air_id,
            "name": r.name,
            "primitive": r.primitive,
            "eval_cases": r.eval_cases,
            "tier": r.tier,
            "evidence_class": r.evidence_class,
            "notes": r.notes,
            "status": r.status,
            "status_note": r.status_note,
        }
        for r in MAPPING
    ]


__all__ = [
    "MAPPING",
    "STATUSES",
    "MappingRow",
    "build_mapping_table",
    "render_json",
    "render_markdown",
]
