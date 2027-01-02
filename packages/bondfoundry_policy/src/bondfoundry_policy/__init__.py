"""BondFoundry policy gate — the single chokepoint for governed actions.

A FINOS AI Governance Framework v2.0 reference implementation. Every
gate decision carries a :class:`FrameworkRef` pointing to the AIGF
controls + risks it satisfies. See :mod:`bondfoundry_policy.framework`
for the AIR-* id catalogue.
"""

from bondfoundry_policy.catalog import (
    GENERIC_REF,
    TOOL_FRAMEWORK_REF,
    framework_ref_for,
    uncovered_tools,
)
from bondfoundry_policy.clauses import PolicyClause, PolicyReason
from bondfoundry_policy.config import (
    BlackoutEffect,
    BlackoutWindow,
    PolicyConfig,
    load_policy_config,
)
from bondfoundry_policy.envelope import (
    is_signed_approval_envelope,
    sign_envelope,
    verify_envelope,
)
from bondfoundry_policy.framework import (
    AIRMitigationId,
    AIRRiskId,
    AuditTier,
    EvidenceClass,
    FrameworkRef,
    all_mitigations,
    all_risks,
)
from bondfoundry_policy.gate import (
    ActorContext,
    Allow,
    Decision,
    Deny,
    OpContext,
    RequireDualHumanApproval,
    RequireHumanApproval,
    evaluate,
)
from bondfoundry_policy.replay import (
    DecisionDiff,
    ReplayReport,
    replay_audit_rows,
)
from bondfoundry_policy.replay import (
    render_csv as replay_render_csv,
)
from bondfoundry_policy.replay import (
    render_markdown as replay_render_markdown,
)
from bondfoundry_policy.thresholds import (
    SessionAggregateLedger,
    default_ledger,
    set_default_ledger,
)
from bondfoundry_policy.tiers import (
    TOOL_TIER,
    Tier,
    TierSource,
    role_satisfies_tier,
    tier_and_source_for_tool,
    tier_for_tool,
)

__all__ = [
    "GENERIC_REF",
    "TOOL_FRAMEWORK_REF",
    "TOOL_TIER",
    "AIRMitigationId",
    "AIRRiskId",
    "ActorContext",
    "Allow",
    "AuditTier",
    "BlackoutEffect",
    "BlackoutWindow",
    "Decision",
    "DecisionDiff",
    "Deny",
    "EvidenceClass",
    "FrameworkRef",
    "OpContext",
    "PolicyClause",
    "PolicyConfig",
    "PolicyReason",
    "ReplayReport",
    "RequireDualHumanApproval",
    "RequireHumanApproval",
    "SessionAggregateLedger",
    "Tier",
    "TierSource",
    "all_mitigations",
    "all_risks",
    "default_ledger",
    "evaluate",
    "framework_ref_for",
    "is_signed_approval_envelope",
    "load_policy_config",
    "replay_audit_rows",
    "replay_render_csv",
    "replay_render_markdown",
    "role_satisfies_tier",
    "set_default_ledger",
    "sign_envelope",
    "tier_and_source_for_tool",
    "tier_for_tool",
    "uncovered_tools",
    "verify_envelope",
]
