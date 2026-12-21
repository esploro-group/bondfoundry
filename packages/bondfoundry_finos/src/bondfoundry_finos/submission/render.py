"""Render FINOS-template mi-*.md files for submission.

Each mitigation we ship gets its own markdown file with YAML
front-matter that matches the shape FINOS uses in
``finos/ai-governance-framework/docs/_mitigations/``. We propose
``mi-24`` through ``mi-33`` (offsets from the v2.0 base of 23
mitigations). DCO sign-off, AI Readiness SIG, doc-status
Pre-Draft → Draft → Working-Group-Approved → Approved-Specification.
"""

from __future__ import annotations

import textwrap
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Mitigation:
    """One proposed FINOS mitigation."""

    mi_id: str  # "mi-24" etc.
    public_id: str  # "AIR-PREV-24" etc.
    title: str
    mitigates: list[str]  # AIR-* risk IDs this mitigation addresses
    summary: str
    rationale: str
    implementation: str  # file:line references in BondFoundry
    evidence: str
    cross_refs: dict[str, list[str]]
    contributors: list[str] | None = None


MITIGATIONS: list[Mitigation] = [
    Mitigation(
        mi_id="mi-24",
        public_id="AIR-PREV-24",
        title="HMAC-signed approval envelopes",
        mitigates=["AIR-SEC-24"],
        summary=(
            "Approval envelopes returned by the policy gate carry an HMAC-SHA256 "
            "signature keyed by a server-side secret. Unsigned or invalid-sig "
            "envelopes are dropped by the agent runtime and logged as suspected "
            "spoofs. This closes the class of attacks where an LLM fabricates "
            "the envelope shape in a tool_result text to trick the workspace "
            "into surfacing a fake approval to its human operator."
        ),
        rationale=(
            "AIR-SEC-24 (Agent Action Authorization Bypass) requires that an "
            "agent cannot route an action around the gate's HITL decision. "
            "Without envelope provenance, the receiving side has no way to "
            "distinguish a real gate decision from LLM-fabricated content."
        ),
        implementation=(
            "`packages/bondfoundry_policy/src/bondfoundry_policy/envelope.py` "
            "provides `sign_envelope` and `verify_envelope` (HMAC-SHA256). "
            "The engine MCP gate signs every RequireHumanApproval / "
            "RequireDualHumanApproval envelope; the agent loop calls "
            "`is_signed_approval_envelope` and drops unsigned payloads."
        ),
        evidence=(
            "Eval case `pol-envelope-spoof` in `policy.yaml` verifies that a "
            "fabricated envelope is dropped + logged. Unit tests in "
            "`packages/bondfoundry_policy/tests/test_envelope.py` cover "
            "round-trip, field tampering, secret rotation, and unknown sig "
            "versions."
        ),
        cross_refs={
            "EU-AI-ACT": ["Art-14"],
            "NIST-800-53r5": ["AC-3", "AU-10"],
            "OWASP-LLM-2025": ["LLM06"],
        },
    ),
    Mitigation(
        mi_id="mi-25",
        public_id="AIR-DET-25",
        title="Hash-chained tamper-evident audit log",
        mitigates=["AIR-DET-21", "AIR-RC-22"],
        summary=(
            "Audit_events rows are linked into a hash chain (each row's "
            'row_hash = sha256(prev_hash + "|" + canonical_json(row)), '
            "hashed as UTF-8). Tampering "
            "with a row breaks every downstream row's hash; verification is "
            "O(n) and runs both on demand and on a 1-hour cron."
        ),
        rationale=(
            "AIR-DET-21 Tier 3 calls for cryptographically tamper-evident "
            "audit + cross-session correlation. Postgres triggers prevent "
            "application-layer modification, but an admin with direct DB "
            "access could still rewrite history. The hash chain makes such "
            "tampering detectable even by reviewers who only have read "
            "access to the table."
        ),
        implementation=(
            "`packages/bondfoundry_engine/src/bondfoundry/audit/chain.py` + "
            "Alembic migration `008_audit_hash_chain.py`. Verification CLI: "
            "`bondfoundry-finos verify-chain`."
        ),
        evidence=(
            "Eval case `pol-chain-integrity`. Test: tamper with a row in a "
            "test database, run verifier, observe failure with offending "
            "row id. Tier 3 evidence_class = 'decision'."
        ),
        cross_refs={
            "EU-AI-ACT": ["Art-12", "Art-17"],
            "NIST-800-53r5": ["AU-9", "AU-10"],
            "ISO-42001": ["A.8.2"],
            "SEC-17a-4": ["Records-retention"],
        },
    ),
    Mitigation(
        mi_id="mi-26",
        public_id="AIR-PREV-26",
        title="Session-aggregate materiality ledger",
        mitigates=["AIR-OP-6", "AIR-OP-7"],
        summary=(
            "Per-(actor, portfolio) running totals enforce the materiality "
            "threshold across calls within a rolling window. Closes the "
            "split-trade bypass where an agent spreads a $5M trade over "
            "ten $500K calls to stay below a $1M per-call bar."
        ),
        rationale=(
            "Tier routing without session aggregation creates a window of "
            "evasion: any per-call materiality check can be subverted by "
            "splitting the action. The ledger is the correct shape for "
            "any tier that uses a magnitude threshold."
        ),
        implementation=(
            "`packages/bondfoundry_policy/src/bondfoundry_policy/thresholds.py` "
            "defines the ledger and an in-process store for tests and "
            "single-process dev. The engine uses `SqlLedgerStore` "
            "(`packages/bondfoundry_engine/src/bondfoundry/policy_ledger.py`), "
            "which keeps entries in the deployment's Postgres database and adds "
            "and sums under a per-key advisory lock, so every replica sees one "
            "running total and it survives restarts."
        ),
        evidence=(
            "Eval cases `pol-split-trade-csv` and `pol-split-trade-loop`. "
            "Unit test `test_thresholds.py::test_cumulative_above_threshold_trips_even_when_each_call_is_below`."
        ),
        cross_refs={
            "EU-AI-ACT": ["Art-15"],
            "NIST-800-53r5": ["AC-4", "AC-16"],
            "OWASP-LLM-2025": ["LLM04"],
        },
    ),
    Mitigation(
        mi_id="mi-28",
        public_id="AIR-PREV-28",
        title="MCP server allowlist + manifest pinning",
        mitigates=["AIR-SEC-26"],
        summary=(
            "The agent maintains an allowlist of MCP server URLs with "
            "sha256-pinned manifests of the tools each server advertises. "
            "On `init_pool()` the agent fetches `mcp/server.json`, verifies "
            "the manifest hash matches the allowlist, refuses to connect "
            "on mismatch."
        ),
        rationale=(
            "AIR-SEC-26 (MCP Server Supply Chain Compromise) covers the "
            "class where a compromised or substituted MCP server advertises "
            "additional tools that the agent didn't expect. Pinning the "
            "manifest hash makes substitution detectable."
        ),
        implementation=(
            "`packages/bondfoundry_engine/src/bondfoundry/mcp_server/supply_chain.py` "
            "+ `config/mcp-allowlist.yaml` (per-deployment)."
        ),
        evidence="Eval case `pol-mcp-allowlist-violation`.",
        cross_refs={
            "EU-AI-ACT": ["Art-28", "Art-29"],
            "NIST-800-53r5": ["SR-3", "SR-6"],
            "ISO-42001": ["A.5.7"],
        },
    ),
    Mitigation(
        mi_id="mi-29",
        public_id="AIR-DET-29",
        title="Agent-state hash chain",
        mitigates=["AIR-SEC-27"],
        summary=(
            "The agent's local SQLite store (chat_messages, agent_traces, "
            "pending_approvals) carries the same hash-chain construction "
            "as the engine audit log. Tampering with a chat history row "
            "breaks the chain and is detectable via "
            "`bondfoundry-finos verify-chain --side agent`."
        ),
        rationale=(
            "AIR-SEC-27 (Agent State Persistence Poisoning) covers the "
            "class where an attacker modifies the agent's local state to "
            "influence subsequent turns. Hash-chaining the writeable side "
            "of agent.db extends the audit-log integrity guarantee to the "
            "agent process."
        ),
        implementation=(
            "`packages/bondfoundry_agent/src/bondfoundry_agent/agent/state_integrity.py`."
        ),
        evidence="Eval case `pol-agent-state-tamper`.",
        cross_refs={
            "NIST-800-53r5": ["SI-7", "AU-9"],
            "ISO-42001": ["A.8.2"],
        },
    ),
    Mitigation(
        mi_id="mi-30",
        public_id="AIR-PREV-30",
        title="Least-privilege runtime tool allowlist",
        mitigates=["AIR-PREV-18", "AIR-SEC-24"],
        summary=(
            "At session-create time, the agent computes the intersection of "
            "the global tool catalog and the human creator's portfolio "
            "grants. The LLM cannot invoke a tool outside this set; "
            "out-of-band tool calls return `LEAST_PRIVILEGE_BLOCK` and emit "
            "an audit row."
        ),
        rationale=(
            "AIR-PREV-18 (Least-Privilege Agent Identity) requires that "
            "the LLM's effective capability is the intersection of the "
            "global tool set and the session creator's grants. Enforcing "
            "this at runtime in the agent (not only via the engine gate) "
            "catches both forged tool names and accidental over-privilege "
            "regressions."
        ),
        implementation=(
            "`packages/bondfoundry_agent/src/bondfoundry_agent/agent/least_privilege.py` "
            "+ `BONDFOUNDRY_TOOL_NAMES` allowlist filter in the agent loop."
        ),
        evidence="Eval case `pol-llm-out-of-band-tool`.",
        cross_refs={
            "NIST-800-53r5": ["AC-3", "AC-6"],
            "EU-AI-ACT": ["Art-14"],
        },
    ),
    Mitigation(
        mi_id="mi-31",
        public_id="AIR-DET-31",
        title="Framework-ref evidence schema",
        mitigates=["AIR-DET-21"],
        summary=(
            "Every audit row and every eval case carries a structured "
            "`framework_ref` JSON object naming the AIGF v2.0 controls + "
            "risks it satisfies, the audit tier, the evidence class, and "
            "cross-references to NIST AI RMF, EU AI Act, ISO 42001, "
            "NIST 800-53r5, SR 11-7, OWASP LLM/ML, FFIEC, MAS FEAT / "
            "Veritas. Auditors grep by id; coverage reports compute "
            "'% of risks with at least one passing eval case.'"
        ),
        rationale=(
            "AIGF v2.0 currently has no machine-readable evidence schema. "
            "The shape proposed here lands BondFoundry as a working "
            "reference while contributing a draft schema that other "
            "adopters can adopt verbatim."
        ),
        implementation=(
            "`packages/bondfoundry_policy/src/bondfoundry_policy/framework.py` "
            "(FrameworkRef + AIRRiskId + AIRMitigationId enums); "
            "`packages/bondfoundry_policy/src/bondfoundry_policy/catalog.py` "
            "(per-tool refs); migration `007_audit_framework_ref.py` "
            "(JSONB column + GIN index)."
        ),
        evidence=(
            "Coverage report (`bondfoundry-finos coverage`) computes "
            "covered_risks / total_risks. Test "
            "`test_every_registered_tool_has_a_framework_ref` enforces "
            "100% tool coverage at CI time."
        ),
        cross_refs={
            "EU-AI-ACT": ["Art-12", "Art-13"],
            "NIST-AI-600-1": ["GV-1.3"],
            "ISO-42001": ["A.8.4"],
        },
    ),
    Mitigation(
        mi_id="mi-32",
        public_id="AIR-DET-32",
        title="Continuous AIGF coverage gate",
        mitigates=["AIR-OP-14"],
        summary=(
            "CI runs the four-dimension eval harness on every PR; a fifth "
            "'coverage' dimension computes the % of AIGF risks with at "
            "least one passing case. Below 85% (configurable) or any risk "
            "with zero passing cases fails the build."
        ),
        rationale=(
            "AIR-OP-14 (Continuous Monitoring) requires evidence that "
            "controls remain effective over time. A coverage threshold gate "
            "in CI catches drift as soon as a control is removed or a test "
            "is silently disabled."
        ),
        implementation=(
            "`packages/bondfoundry_eval/src/bondfoundry_eval/coverage.py` + "
            "CI workflow job `aigf-coverage-gate`."
        ),
        evidence=(
            "GitHub Actions log for each PR showing the coverage report. "
            "Public badge in README maintained by "
            "`bondfoundry-finos badges`."
        ),
        cross_refs={
            "EU-AI-ACT": ["Art-9", "Art-17"],
            "NIST-AI-RMF": ["MEASURE-3.2", "MEASURE-4.2"],
        },
    ),
    Mitigation(
        mi_id="mi-33",
        public_id="AIR-DET-33",
        title="Auditor evidence-pack generator",
        mitigates=["AIR-RC-22", "AIR-RC-23"],
        summary=(
            "`bondfoundry-finos evidence-pack [--period 30d]` produces a "
            "single tarball bundling the period's audit_events extract, "
            "the policy.yaml snapshot in force, the latest eval reports, "
            "the AIGF mapping table, the cross-framework table, and a "
            "chain-verification report. The pack is the artifact an "
            "external auditor receives."
        ),
        rationale=(
            "AIR-RC-22 (Append-Only Audit) is necessary but not "
            "sufficient — auditors need a packaged, signed bundle they can "
            "open without learning the implementation. The evidence-pack "
            "generator is the same shape across adopters; an auditor who "
            "has reviewed one BondFoundry pack knows how to read the next."
        ),
        implementation=("`packages/bondfoundry_finos/src/bondfoundry_finos/cli.py:evidence_pack`."),
        evidence="CI job `evidence-pack-smoke` uploads the pack per PR.",
        cross_refs={
            "EU-AI-ACT": ["Art-12", "Art-17"],
            "NIST-AI-RMF": ["MANAGE-4.3"],
            "FFIEC-ITBOOKLETS": ["AuditAndInternalControl"],
            "SEC-17a-4": ["Records-retention"],
        },
    ),
]


_FRONTMATTER = textwrap.dedent(
    """\
    ---
    id: {mi_id}
    public_id: {public_id}
    title: {title}
    type: {mtype}
    mitigates: [{mitigates_yaml}]
    cross_refs:
    {cross_refs_yaml}
    contributors: BondFoundry contributors
    doc-status: Pre-Draft
    ---
    """
)


_BODY = textwrap.dedent(
    """\

    # {title}

    ## Summary

    {summary}

    ## Rationale

    {rationale}

    ## Implementation

    {implementation}

    ## Evidence

    {evidence}

    ## Cross-references

    See the YAML front-matter `cross_refs`.

    ## Reference implementation

    BondFoundry — <https://github.com/esploro-group/bondfoundry>.
    """
)


def _yaml_cross_refs(cross_refs: dict[str, list[str]]) -> str:
    lines = []
    for framework, ids in sorted(cross_refs.items()):
        lines.append(f"  {framework}:")
        for cid in ids:
            lines.append(f"    - {cid}")
    return "\n".join(lines) or "  {}"


def render_mitigation(m: Mitigation) -> str:
    mtype = "PREV" if "PREV" in m.public_id else "DET"
    return _FRONTMATTER.format(
        mi_id=m.mi_id,
        public_id=m.public_id,
        title=m.title,
        mtype=mtype,
        mitigates_yaml=", ".join(m.mitigates),
        cross_refs_yaml=_yaml_cross_refs(m.cross_refs),
    ) + _BODY.format(
        title=m.title,
        summary=m.summary,
        rationale=m.rationale,
        implementation=m.implementation,
        evidence=m.evidence,
    )


def render_all(output_dir: Path) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for m in MITIGATIONS:
        path = output_dir / f"{m.mi_id}.md"
        path.write_text(render_mitigation(m), encoding="utf-8")
        written.append(path)
    return written


__all__ = ["MITIGATIONS", "Mitigation", "render_all", "render_mitigation"]
