"""Cross-framework references for every FINOS AIGF v2.0 mitigation.

Each entry maps a FINOS AIR-PREV-* / AIR-DET-* id to the equivalent
control in adjacent frameworks. Adopters facing a NIST audit, an ISO
42001 assessment, or an SR 11-7 review can show that a single
BondFoundry primitive satisfies multiple frames.

MAS FEAT + MAS Veritas are not yet in the FINOS data files — that's
the contribution opportunity flagged in the implementation plan.
"""

from __future__ import annotations

from bondfoundry_policy import AIRMitigationId

CROSS_FRAMEWORK_REFS: dict[str, dict[str, list[str]]] = {
    AIRMitigationId.LEAST_PRIVILEGE.value: {
        "NIST-AI-RMF": ["MANAGE-3.1", "MANAGE-4.1"],
        "NIST-AI-600-1": ["GV-1.4", "GV-5.1"],
        "NIST-800-53r5": ["AC-3", "AC-6", "AC-16"],
        "EU-AI-ACT": ["Art-9", "Art-14"],
        "ISO-42001": ["A.6.2.5", "A.8.4"],
        "SR-11-7": ["Sec-V-A", "Sec-V-B"],
        "OWASP-LLM-2025": ["LLM02", "LLM06"],
        "OWASP-ML-2023": ["ML01"],
        "FFIEC-ITBOOKLETS": ["InformationSecurity", "Operations"],
        "MAS-FEAT": ["Accountability"],
        "MAS-VERITAS": ["Phase-2-Operationalisation"],
    },
    AIRMitigationId.TOOL_CHAIN_VALIDATION.value: {
        "NIST-AI-RMF": ["MEASURE-2.6", "MANAGE-2.1"],
        "NIST-AI-600-1": ["MS-2.6", "MS-2.7"],
        "NIST-800-53r5": ["SI-10", "SC-2", "SI-7"],
        "EU-AI-ACT": ["Art-15"],
        "ISO-42001": ["A.6.2.6", "A.6.2.7"],
        "SR-11-7": ["Sec-IV-B"],
        "OWASP-LLM-2025": ["LLM01", "LLM08"],
        "OWASP-ML-2023": ["ML02", "ML06"],
        "MAS-FEAT": ["Ethics"],
    },
    AIRMitigationId.MCP_SECURITY_GOVERNANCE.value: {
        "NIST-AI-RMF": ["GOVERN-6.1", "MANAGE-3.1"],
        "NIST-AI-600-1": ["GV-6.1"],
        "NIST-800-53r5": ["SR-3", "SR-6", "SR-11"],
        "EU-AI-ACT": ["Art-28", "Art-29"],
        "ISO-42001": ["A.5.7", "A.8.6"],
        "SR-11-7": ["Sec-VII"],
        "OWASP-LLM-2025": ["LLM05", "LLM10"],
        "FFIEC-ITBOOKLETS": ["Outsourcing"],
    },
    AIRMitigationId.DECISION_AUDIT.value: {
        "NIST-AI-RMF": ["MEASURE-3.2", "MEASURE-4.2", "MANAGE-4.3"],
        "NIST-AI-600-1": ["GV-1.3", "MS-3.3"],
        "NIST-800-53r5": ["AU-2", "AU-3", "AU-9", "AU-10", "AU-12"],
        "EU-AI-ACT": ["Art-12", "Art-13", "Art-14", "Art-17"],
        "ISO-42001": ["A.8.2", "A.8.4"],
        "SR-11-7": ["Sec-V-D"],
        "OWASP-LLM-2025": ["LLM06", "LLM09"],
        "OWASP-ML-2023": ["ML05"],
        "FFIEC-ITBOOKLETS": ["AuditAndInternalControl"],
        "MAS-FEAT": ["Transparency", "Accountability"],
        "MAS-VERITAS": ["Phase-3-Monitoring"],
        "SEC-17a-4": ["Records-retention"],
    },
    AIRMitigationId.MULTI_AGENT_ISOLATION.value: {
        "NIST-AI-RMF": ["MANAGE-2.3"],
        "NIST-800-53r5": ["AC-4", "SC-7", "SC-32"],
        "EU-AI-ACT": ["Art-14", "Art-15"],
        "ISO-42001": ["A.8.3"],
        "SR-11-7": ["Sec-V-C"],
        "OWASP-LLM-2025": ["LLM07"],
    },
    AIRMitigationId.CREDENTIAL_PROTECTION.value: {
        "NIST-AI-RMF": ["MANAGE-3.2"],
        "NIST-800-53r5": ["IA-5", "SC-12", "SC-13", "SC-28"],
        "EU-AI-ACT": ["Art-15"],
        "ISO-42001": ["A.6.2.4", "A.8.5"],
        "OWASP-LLM-2025": ["LLM06", "LLM10"],
        "OWASP-ML-2023": ["ML07"],
    },
}


def enrich_framework_ref(framework_ref: dict) -> dict:
    """Merge cross-framework references into a FrameworkRef dict.

    Reads the controls in ``framework_ref["controls"]`` and unions their
    cross-refs into ``framework_ref["cross_refs"]``. Returns a new dict;
    the input is not mutated.
    """
    cross_refs = {fw: list(ids) for fw, ids in framework_ref.get("cross_refs", {}).items()}
    enriched = {**framework_ref, "cross_refs": cross_refs}
    for control in framework_ref.get("controls", []):
        for framework, ids in CROSS_FRAMEWORK_REFS.get(control, {}).items():
            existing = enriched["cross_refs"].setdefault(framework, [])
            for cid in ids:
                if cid not in existing:
                    existing.append(cid)
    return enriched


def all_frameworks() -> list[str]:
    """Every adjacent framework the catalog touches."""
    seen: set[str] = set()
    for mapping in CROSS_FRAMEWORK_REFS.values():
        seen.update(mapping)
    return sorted(seen)


__all__ = ["CROSS_FRAMEWORK_REFS", "all_frameworks", "enrich_framework_ref"]
