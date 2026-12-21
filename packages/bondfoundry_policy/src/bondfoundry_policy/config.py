"""PolicyConfig — static parameters resolved at startup, frozen at runtime.

Constructed once when ``config/policy.yaml`` loads; passed by reference
into every :func:`bondfoundry_policy.gate.evaluate` call.

Per-portfolio overrides honour the convention from multi-jurisdiction
buy-side desks: a JPY-base portfolio shouldn't be measured against a
USD-base sibling's materiality threshold.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import yaml

from bondfoundry_policy.clauses import (
    DEFAULT_CLAUSE_TEXT,
    PolicyClause,
    PolicyReason,
    default_clauses,
)


@dataclass(frozen=True)
class PolicyConfig:
    """Static policy parameters resolved at startup."""

    materiality_usd: Decimal
    require_rationale_above_usd: Decimal
    llm_blocked_tools: frozenset[str]
    portfolio_materiality_overrides: dict[str, Decimal] = field(default_factory=dict)
    portfolio_rationale_overrides: dict[str, Decimal] = field(default_factory=dict)
    portfolio_llm_blocked_tools: dict[str, frozenset[str]] = field(default_factory=dict)
    clauses: dict[PolicyReason, PolicyClause] = field(default_factory=default_clauses)
    policy_sha256: str | None = None

    def effective_materiality(self, portfolio_id: str | None) -> Decimal:
        """Per-portfolio materiality override → global default."""
        if portfolio_id is None:
            return self.materiality_usd
        return self.portfolio_materiality_overrides.get(portfolio_id, self.materiality_usd)

    def effective_rationale_threshold(self, portfolio_id: str | None) -> Decimal:
        if portfolio_id is None:
            return self.require_rationale_above_usd
        return self.portfolio_rationale_overrides.get(
            portfolio_id, self.require_rationale_above_usd
        )

    def llm_blocked_for(self, portfolio_id: str | None) -> frozenset[str]:
        if portfolio_id is None:
            return self.llm_blocked_tools
        per_pf = self.portfolio_llm_blocked_tools.get(portfolio_id, frozenset())
        return self.llm_blocked_tools | per_pf


def load_policy_config(path: Path) -> PolicyConfig:
    """Load + parse ``config/policy.yaml``.

    Minimum-viable schema (extensible):

    ```yaml
    materiality_usd: 1000000
    require_rationale_above_usd: 250000
    llm_blocked_tools: []
    portfolios:
      acme:credit:
        materiality_usd: 250000
        llm_blocked_tools: [create_trade]
    clauses:
      MATERIALITY_OVER_THRESHOLD:
        rule_text: "Notional exceeds materiality; HITL required."
        rule_source: "policy.yaml#/clauses/MATERIALITY_OVER_THRESHOLD"
    ```

    Missing top-level fields fall back to defaults. Missing clause text
    falls back to :data:`DEFAULT_CLAUSE_TEXT`.
    """
    raw_bytes = path.read_bytes()
    policy_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    raw = yaml.safe_load(raw_bytes.decode("utf-8")) or {}

    materiality = Decimal(str(raw.get("materiality_usd", "1000000")))
    rationale = Decimal(str(raw.get("require_rationale_above_usd", "250000")))
    blocked = frozenset(raw.get("llm_blocked_tools") or ())

    pf_section = raw.get("portfolios") or {}
    pf_materiality: dict[str, Decimal] = {}
    pf_rationale: dict[str, Decimal] = {}
    pf_blocked: dict[str, frozenset[str]] = {}
    for pf_id, settings in pf_section.items():
        if "materiality_usd" in settings:
            pf_materiality[pf_id] = Decimal(str(settings["materiality_usd"]))
        if "require_rationale_above_usd" in settings:
            pf_rationale[pf_id] = Decimal(str(settings["require_rationale_above_usd"]))
        if "llm_blocked_tools" in settings:
            pf_blocked[pf_id] = frozenset(settings["llm_blocked_tools"])

    clauses = default_clauses()
    for reason_name, override in (raw.get("clauses") or {}).items():
        try:
            reason = PolicyReason(reason_name)
        except ValueError as exc:
            raise ValueError(
                f"policy.yaml: unknown PolicyReason {reason_name!r}. "
                f"Valid values: {[r.value for r in PolicyReason]}"
            ) from exc
        text = override.get("rule_text") or DEFAULT_CLAUSE_TEXT[reason]
        source = override.get("rule_source") or f"policy.yaml#/clauses/{reason.value}"
        clauses[reason] = PolicyClause(reason=reason, rule_text=text, rule_source=source)

    return PolicyConfig(
        materiality_usd=materiality,
        require_rationale_above_usd=rationale,
        llm_blocked_tools=blocked,
        portfolio_materiality_overrides=pf_materiality,
        portfolio_rationale_overrides=pf_rationale,
        portfolio_llm_blocked_tools=pf_blocked,
        clauses=clauses,
        policy_sha256=policy_sha256,
    )


__all__ = ["PolicyConfig", "load_policy_config"]
