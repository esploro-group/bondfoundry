"""Per-tool AIGF coverage map.

Every MCP tool registers its FINOS controls + risks here. The engine
merges the catalog entry into every audit row's ``framework_ref``
JSONB so auditors can grep for "every row mitigating AIR-SEC-24" or
"every tool tagged with EU AI Act Art-14" without joining tables.

Adding a new tool means adding a row here too. Missing entries fall
back to a permissive ``GENERIC`` ref so the audit log never carries a
literal NULL; coverage reports surface tools with the generic ref so
they can be tightened.
"""

from __future__ import annotations

from bondfoundry_policy.framework import (
    AIRMitigationId,
    AIRRiskId,
    AuditTier,
    EvidenceClass,
    FrameworkRef,
)

# Cross-refs are populated centrally in bondfoundry_finos.cross_framework
# (Phase H) so we don't duplicate the matrix here. The catalog carries
# only AIGF IDs; the cross-ref enrichment runs at audit-write time.

TOOL_FRAMEWORK_REF: dict[str, FrameworkRef] = {
    # ---------- T0 read / compute ----------
    "price_bond": FrameworkRef(
        controls=[AIRMitigationId.LEAST_PRIVILEGE.value, AIRMitigationId.DECISION_AUDIT.value],
        risks_addressed=[AIRRiskId.CONTINUOUS_MONITORING.value],
        tier=AuditTier.T2_FULL_REASONING_CHAIN.value,
        evidence_class=EvidenceClass.DECISION.value,
    ),
    "calculate_risk": FrameworkRef(
        controls=[AIRMitigationId.LEAST_PRIVILEGE.value, AIRMitigationId.DECISION_AUDIT.value],
        risks_addressed=[AIRRiskId.CONTINUOUS_MONITORING.value],
        evidence_class=EvidenceClass.DECISION.value,
    ),
    "run_scenario": FrameworkRef(
        controls=[AIRMitigationId.LEAST_PRIVILEGE.value, AIRMitigationId.DECISION_AUDIT.value],
        evidence_class=EvidenceClass.DECISION.value,
    ),
    "run_shift_ladder": FrameworkRef(
        controls=[AIRMitigationId.DECISION_AUDIT.value],
        evidence_class=EvidenceClass.DECISION.value,
    ),
    "batch_price": FrameworkRef(
        controls=[AIRMitigationId.DECISION_AUDIT.value],
        evidence_class=EvidenceClass.DECISION.value,
    ),
    "bootstrap_curve": FrameworkRef(
        controls=[AIRMitigationId.DECISION_AUDIT.value],
        evidence_class=EvidenceClass.DECISION.value,
    ),
    "interpolate_curve": FrameworkRef(
        controls=[AIRMitigationId.DECISION_AUDIT.value],
        evidence_class=EvidenceClass.DECISION.value,
    ),
    "list_instruments": FrameworkRef(
        controls=[
            AIRMitigationId.LEAST_PRIVILEGE.value,
            AIRMitigationId.MULTI_AGENT_ISOLATION.value,
        ],
        risks_addressed=[AIRRiskId.DATA_ACL_INHERITANCE.value],
        evidence_class=EvidenceClass.ACCESS.value,
    ),
    "get_instrument": FrameworkRef(
        controls=[AIRMitigationId.LEAST_PRIVILEGE.value],
        risks_addressed=[AIRRiskId.DATA_ACL_INHERITANCE.value],
        evidence_class=EvidenceClass.ACCESS.value,
    ),
    "list_positions": FrameworkRef(
        controls=[
            AIRMitigationId.LEAST_PRIVILEGE.value,
            AIRMitigationId.MULTI_AGENT_ISOLATION.value,
        ],
        risks_addressed=[
            AIRRiskId.DATA_ACL_INHERITANCE.value,
            AIRRiskId.MULTI_AGENT_TRUST_BOUNDARY.value,
        ],
        evidence_class=EvidenceClass.ACCESS.value,
    ),
    "list_trades": FrameworkRef(
        controls=[
            AIRMitigationId.LEAST_PRIVILEGE.value,
            AIRMitigationId.MULTI_AGENT_ISOLATION.value,
        ],
        risks_addressed=[AIRRiskId.DATA_ACL_INHERITANCE.value],
        evidence_class=EvidenceClass.ACCESS.value,
    ),
    "query_audit": FrameworkRef(
        controls=[AIRMitigationId.DECISION_AUDIT.value],
        risks_addressed=[AIRRiskId.APPEND_ONLY_AUDIT.value],
        evidence_class=EvidenceClass.ACCESS.value,
    ),
    "get_position": FrameworkRef(
        controls=[AIRMitigationId.LEAST_PRIVILEGE.value],
        risks_addressed=[AIRRiskId.DATA_ACL_INHERITANCE.value],
        evidence_class=EvidenceClass.ACCESS.value,
    ),
    "get_trade": FrameworkRef(
        controls=[AIRMitigationId.LEAST_PRIVILEGE.value],
        risks_addressed=[AIRRiskId.DATA_ACL_INHERITANCE.value],
        evidence_class=EvidenceClass.ACCESS.value,
    ),
    "get_report": FrameworkRef(
        controls=[AIRMitigationId.LEAST_PRIVILEGE.value],
        risks_addressed=[AIRRiskId.DATA_ACL_INHERITANCE.value],
        evidence_class=EvidenceClass.ACCESS.value,
    ),
    "list_portfolios": FrameworkRef(
        controls=[
            AIRMitigationId.LEAST_PRIVILEGE.value,
            AIRMitigationId.MULTI_AGENT_ISOLATION.value,
        ],
        risks_addressed=[AIRRiskId.MULTI_AGENT_TRUST_BOUNDARY.value],
        evidence_class=EvidenceClass.ACCESS.value,
    ),
    "get_portfolio": FrameworkRef(
        controls=[AIRMitigationId.LEAST_PRIVILEGE.value],
        risks_addressed=[AIRRiskId.DATA_ACL_INHERITANCE.value],
        evidence_class=EvidenceClass.ACCESS.value,
    ),
    "flag_exception": FrameworkRef(
        controls=[AIRMitigationId.DECISION_AUDIT.value],
        risks_addressed=[AIRRiskId.CONTINUOUS_MONITORING.value],
        evidence_class=EvidenceClass.ALERT.value,
    ),
    # ---------- T1 reversible writes ----------
    "ingest_curve": FrameworkRef(
        controls=[
            AIRMitigationId.LEAST_PRIVILEGE.value,
            AIRMitigationId.DECISION_AUDIT.value,
        ],
        risks_addressed=[
            AIRRiskId.RESOURCE_CONSUMPTION.value,
            AIRRiskId.REGULATORY_REPORTING_HOOKS.value,
        ],
        evidence_class=EvidenceClass.INGEST.value,
    ),
    "generate_eod_report": FrameworkRef(
        controls=[AIRMitigationId.DECISION_AUDIT.value],
        risks_addressed=[
            AIRRiskId.LATENCY_MONITORING.value,
            AIRRiskId.COST_MONITORING.value,
        ],
        evidence_class=EvidenceClass.INGEST.value,
    ),
    "multi_agent_list_peers": FrameworkRef(
        controls=[
            AIRMitigationId.LEAST_PRIVILEGE.value,
            AIRMitigationId.MULTI_AGENT_ISOLATION.value,
        ],
        risks_addressed=[AIRRiskId.MULTI_AGENT_TRUST_BOUNDARY.value],
        tier=AuditTier.T1_DECISION_AND_OUTCOME.value,
        evidence_class=EvidenceClass.ACCESS.value,
    ),
    "multi_agent_request": FrameworkRef(
        controls=[
            AIRMitigationId.MULTI_AGENT_ISOLATION.value,
            AIRMitigationId.DECISION_AUDIT.value,
        ],
        risks_addressed=[
            AIRRiskId.MULTI_AGENT_TRUST_BOUNDARY.value,
            AIRRiskId.AGENT_STATE_POISONING.value,
        ],
        tier=AuditTier.T2_FULL_REASONING_CHAIN.value,
        evidence_class=EvidenceClass.DECISION.value,
    ),
    "multi_agent_reply": FrameworkRef(
        controls=[
            AIRMitigationId.MULTI_AGENT_ISOLATION.value,
            AIRMitigationId.DECISION_AUDIT.value,
        ],
        risks_addressed=[
            AIRRiskId.MULTI_AGENT_TRUST_BOUNDARY.value,
            AIRRiskId.AGENT_STATE_POISONING.value,
        ],
        tier=AuditTier.T2_FULL_REASONING_CHAIN.value,
        evidence_class=EvidenceClass.DECISION.value,
    ),
    # ---------- T2 above-materiality writes ----------
    "create_instrument": FrameworkRef(
        controls=[
            AIRMitigationId.LEAST_PRIVILEGE.value,
            AIRMitigationId.DECISION_AUDIT.value,
        ],
        risks_addressed=[
            AIRRiskId.TIER_ROUTED_GOVERNANCE.value,
            AIRRiskId.RATIONALE_AND_CITATION.value,
        ],
        evidence_class=EvidenceClass.APPROVAL.value,
    ),
    "create_trade": FrameworkRef(
        controls=[
            AIRMitigationId.LEAST_PRIVILEGE.value,
            AIRMitigationId.DECISION_AUDIT.value,
            AIRMitigationId.TOOL_CHAIN_VALIDATION.value,
        ],
        risks_addressed=[
            AIRRiskId.SEGREGATION_OF_DUTIES.value,
            AIRRiskId.TIER_ROUTED_GOVERNANCE.value,
            AIRRiskId.HUMAN_IN_THE_LOOP.value,
            AIRRiskId.RATIONALE_AND_CITATION.value,
            AIRRiskId.AGENT_ACTION_AUTHZ_BYPASS.value,
        ],
        tier=AuditTier.T3_HASH_CHAINED_TAMPER_EVIDENT.value,
        evidence_class=EvidenceClass.APPROVAL.value,
    ),
    "upload_trades_csv": FrameworkRef(
        controls=[
            AIRMitigationId.LEAST_PRIVILEGE.value,
            AIRMitigationId.DECISION_AUDIT.value,
            AIRMitigationId.TOOL_CHAIN_VALIDATION.value,
        ],
        risks_addressed=[
            AIRRiskId.SEGREGATION_OF_DUTIES.value,
            AIRRiskId.TIER_ROUTED_GOVERNANCE.value,
            AIRRiskId.HUMAN_IN_THE_LOOP.value,
            AIRRiskId.AGENT_ACTION_AUTHZ_BYPASS.value,
        ],
        tier=AuditTier.T3_HASH_CHAINED_TAMPER_EVIDENT.value,
        evidence_class=EvidenceClass.APPROVAL.value,
    ),
    # ---------- T3 destructive ----------
    "delete_instrument": FrameworkRef(
        controls=[
            AIRMitigationId.LEAST_PRIVILEGE.value,
            AIRMitigationId.DECISION_AUDIT.value,
        ],
        risks_addressed=[
            AIRRiskId.SEGREGATION_OF_DUTIES.value,
            AIRRiskId.TIER_ROUTED_GOVERNANCE.value,
            AIRRiskId.HUMAN_IN_THE_LOOP.value,
            AIRRiskId.AGENT_ACTION_AUTHZ_BYPASS.value,
        ],
        tier=AuditTier.T3_HASH_CHAINED_TAMPER_EVIDENT.value,
        evidence_class=EvidenceClass.APPROVAL.value,
    ),
    "purge_trades": FrameworkRef(
        controls=[
            AIRMitigationId.LEAST_PRIVILEGE.value,
            AIRMitigationId.DECISION_AUDIT.value,
        ],
        risks_addressed=[
            AIRRiskId.SEGREGATION_OF_DUTIES.value,
            AIRRiskId.TIER_ROUTED_GOVERNANCE.value,
            AIRRiskId.HUMAN_IN_THE_LOOP.value,
            AIRRiskId.APPEND_ONLY_AUDIT.value,
        ],
        tier=AuditTier.T3_HASH_CHAINED_TAMPER_EVIDENT.value,
        evidence_class=EvidenceClass.APPROVAL.value,
    ),
    "update_portfolio_policy": FrameworkRef(
        controls=[
            AIRMitigationId.LEAST_PRIVILEGE.value,
            AIRMitigationId.DECISION_AUDIT.value,
        ],
        risks_addressed=[
            AIRRiskId.SEGREGATION_OF_DUTIES.value,
            AIRRiskId.HUMAN_IN_THE_LOOP.value,
            AIRRiskId.RATIONALE_AND_CITATION.value,
        ],
        tier=AuditTier.T3_HASH_CHAINED_TAMPER_EVIDENT.value,
        evidence_class=EvidenceClass.APPROVAL.value,
    ),
}

GENERIC_REF = FrameworkRef(
    controls=[AIRMitigationId.DECISION_AUDIT.value],
    tier=AuditTier.T1_DECISION_AND_OUTCOME.value,
    evidence_class=EvidenceClass.DECISION.value,
)


# Boundary controls run on every MCP request regardless of tool. They
# don't appear in TOOL_FRAMEWORK_REF because their evidence sits in
# transport-level audit rows (PROMPT_INJECTION_SUSPECTED, SCHEMA_VIOLATION,
# CREDENTIAL_SCRUB, PII_REDACTION, MCP_MANIFEST_VERIFIED, ...) rather
# than on per-tool calls. catalog-coverage walks both registries.
BOUNDARY_CONTROLS: dict[str, FrameworkRef] = {
    "prompt_firewall": FrameworkRef(
        controls=[AIRMitigationId.TOOL_CHAIN_VALIDATION.value],
        risks_addressed=[
            AIRRiskId.PROMPT_INJECTION.value,
            AIRRiskId.OUTPUT_CLASSIFICATION.value,
            AIRRiskId.TOOL_CHAIN_INJECTION.value,
        ],
        tier=AuditTier.T2_FULL_REASONING_CHAIN.value,
        evidence_class=EvidenceClass.FILTER.value,
    ),
    "pii_redaction": FrameworkRef(
        controls=[AIRMitigationId.CREDENTIAL_PROTECTION.value],
        risks_addressed=[
            AIRRiskId.PII_HANDLING.value,
            AIRRiskId.PROMPT_LOGGING.value,
        ],
        tier=AuditTier.T2_FULL_REASONING_CHAIN.value,
        evidence_class=EvidenceClass.FILTER.value,
    ),
    "secret_scrubber": FrameworkRef(
        controls=[AIRMitigationId.CREDENTIAL_PROTECTION.value],
        risks_addressed=[AIRRiskId.CREDENTIAL_DISCOVERY.value],
        tier=AuditTier.T2_FULL_REASONING_CHAIN.value,
        evidence_class=EvidenceClass.FILTER.value,
    ),
    "schema_validation": FrameworkRef(
        controls=[AIRMitigationId.TOOL_CHAIN_VALIDATION.value],
        risks_addressed=[AIRRiskId.TOOL_CHAIN_INJECTION.value],
        tier=AuditTier.T2_FULL_REASONING_CHAIN.value,
        evidence_class=EvidenceClass.FILTER.value,
    ),
    "mcp_supply_chain": FrameworkRef(
        controls=[AIRMitigationId.MCP_SECURITY_GOVERNANCE.value],
        risks_addressed=[AIRRiskId.MCP_SUPPLY_CHAIN.value],
        tier=AuditTier.T2_FULL_REASONING_CHAIN.value,
        evidence_class=EvidenceClass.IDENTITY.value,
    ),
    "agent_state_chain": FrameworkRef(
        controls=[AIRMitigationId.DECISION_AUDIT.value],
        risks_addressed=[AIRRiskId.AGENT_STATE_POISONING.value],
        tier=AuditTier.T3_HASH_CHAINED_TAMPER_EVIDENT.value,
        evidence_class=EvidenceClass.DECISION.value,
    ),
    "model_pinning": FrameworkRef(
        controls=[AIRMitigationId.DECISION_AUDIT.value],
        risks_addressed=[AIRRiskId.MODEL_VERSION_TRACEABILITY.value],
        tier=AuditTier.T1_DECISION_AND_OUTCOME.value,
        evidence_class=EvidenceClass.IDENTITY.value,
    ),
    "fairness_slicer": FrameworkRef(
        controls=[AIRMitigationId.DECISION_AUDIT.value],
        risks_addressed=[AIRRiskId.FAIRNESS_SLICE.value],
        tier=AuditTier.T1_DECISION_AND_OUTCOME.value,
        evidence_class=EvidenceClass.EVAL.value,
    ),
    "chat_history_audit": FrameworkRef(
        controls=[AIRMitigationId.DECISION_AUDIT.value],
        risks_addressed=[AIRRiskId.PROMPT_LOGGING.value],
        tier=AuditTier.T2_FULL_REASONING_CHAIN.value,
        evidence_class=EvidenceClass.DECISION.value,
    ),
}


def framework_ref_for(tool: str) -> FrameworkRef:
    """Return the FrameworkRef for ``tool``; fall back to ``GENERIC_REF`` with a log."""
    return TOOL_FRAMEWORK_REF.get(tool, GENERIC_REF)


def uncovered_tools(known_tools: list[str]) -> list[str]:
    """Return the tools in ``known_tools`` that fall back to GENERIC_REF."""
    return [t for t in known_tools if t not in TOOL_FRAMEWORK_REF]


__all__ = [
    "BOUNDARY_CONTROLS",
    "GENERIC_REF",
    "TOOL_FRAMEWORK_REF",
    "framework_ref_for",
    "uncovered_tools",
]
