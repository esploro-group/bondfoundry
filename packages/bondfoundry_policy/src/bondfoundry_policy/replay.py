"""Counterfactual policy replay over exported gate-decision audit rows.

Pure functions, no I/O and no database imports. Given an iterable of audit
rows (or :class:`ReplayInput` objects) and two :class:`PolicyConfig`s, rebuild
the session-aggregate ledger in chronological order using each row's own
timestamp and re-evaluate the gate under the candidate policy.

Rows written before ``role_for_portfolio`` was recorded on the audit payload
are reported as ``not_replayable`` (their notional still contributes to the
session ledgers so later split-trade totals are not distorted); they are
never guessed from actor id.
"""

from __future__ import annotations

import csv
import io
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from bondfoundry_policy.config import PolicyConfig
from bondfoundry_policy.gate import (
    ActorContext,
    Allow,
    Decision,
    Deny,
    OpContext,
    RequireDualHumanApproval,
    RequireHumanApproval,
    _gate_notional,
    _resolve_tier,
    evaluate,
)
from bondfoundry_policy.thresholds import LedgerKey, SessionAggregateLedger
from bondfoundry_policy.tiers import Tier

# Audit event types that record the initial decision of the policy gate.
_GATE_EVENT_TYPES = frozenset({"TOOL_INVOKE", "POLICY_VIOLATION", "APPROVAL_REQUESTED"})


@dataclass(frozen=True)
class ReplayInput:
    """One gate invocation reconstructed from an audit row."""

    row_id: int | str
    ts: datetime
    tenant_id: str
    actor_id: str
    actor_kind: str
    tool: str
    portfolio_id: str | None
    notional_usd: Decimal | None
    rationale: str | None
    role_for_portfolio: str | None  # None for legacy rows or a recorded None role
    has_role: bool  # True when role_for_portfolio key was recorded (None is valid)
    recorded_decision: str | None = None
    recorded_clause: str | None = None
    recorded_policy_sha256: str | None = None


@dataclass(frozen=True)
class DecisionDiff:
    """Replay outcome for a single row."""

    row_id: int | str
    ts: datetime
    tool: str
    portfolio_id: str | None
    actor_id: str
    status: str  # "changed" | "unchanged" | "not_replayable" | "skipped"
    old_decision: str | None
    old_clause: str | None
    new_decision: str | None
    new_clause: str | None
    base_decision: str | None = None  # baseline policy replay when base_config given


@dataclass
class ReplayReport:
    """Aggregate of a replay run with per-tool and per-portfolio summaries."""

    candidate_policy_sha256: str | None
    base_policy_sha256: str | None = None
    policy_hash_mismatch_rows: int = 0
    legacy_notional_rows: int = 0
    items: list[DecisionDiff] = field(default_factory=list)
    counts: Counter[str] = field(default_factory=Counter)
    changed_by_tool: Counter[str] = field(default_factory=Counter)
    changed_by_portfolio: Counter[str] = field(default_factory=Counter)
    total_by_tool: Counter[str] = field(default_factory=Counter)
    total_by_portfolio: Counter[str] = field(default_factory=Counter)

    @property
    def changes(self) -> list[DecisionDiff]:
        """Only the rows whose decision changed."""
        return [d for d in self.items if d.status == "changed"]


class _ReplayLedgerStore:
    """A LedgerStore clocked by audit row timestamps, not wall time.

    ``InMemoryLedgerStore`` calls ``time.time()`` on every write and read, so
    replaying rows spread over days at replay speed collapses the rolling
    window. This store advances an explicit clock cursor before each gate
    call, making rolling-window eviction match the original timeline.
    """

    def __init__(self) -> None:
        self.now_epoch: float = 0.0
        self._entries: dict[LedgerKey, list[tuple[float, Decimal]]] = {}

    def add(self, key: LedgerKey, notional_usd: Decimal) -> None:
        self._entries.setdefault(key, []).append((self.now_epoch, notional_usd))

    def add_and_sum(self, key: LedgerKey, notional_usd: Decimal, window_seconds: float) -> Decimal:
        self.add(key, notional_usd)
        return self.window_sum(key, window_seconds)

    def window_sum(self, key: LedgerKey, window_seconds: float) -> Decimal:
        cutoff = self.now_epoch - window_seconds
        entries = self._entries.get(key)
        if not entries:
            return Decimal("0")
        live = [(ts, amt) for ts, amt in entries if ts >= cutoff]
        self._entries[key] = live
        return sum((amt for _ts, amt in live), Decimal("0"))

    def clear(self, key: LedgerKey | None = None) -> None:
        if key is None:
            self._entries.clear()
        else:
            self._entries.pop(key, None)


def _parse_ts(value: object) -> datetime:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        raise ValueError(f"invalid audit timestamp {value!r}")
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _decision_parts(decision: Decision) -> tuple[str, str | None]:
    if isinstance(decision, Allow):
        return "Allow", None
    if isinstance(decision, Deny):
        return "Deny", decision.clause.reason.value
    if isinstance(decision, RequireHumanApproval):
        return "RequireHumanApproval", decision.clause.reason.value
    if isinstance(decision, RequireDualHumanApproval):
        return "RequireDualHumanApproval", decision.clause.reason.value
    raise TypeError(f"unexpected decision type {type(decision)!r}")


def _recorded_decision(row: Mapping[str, Any]) -> tuple[str | None, str | None]:
    ev = row.get("event_type")
    if ev is not None and hasattr(ev, "value"):
        ev = ev.value
    ev_str = str(ev) if ev is not None else ""
    result = row.get("result") or {}
    if not isinstance(result, Mapping):
        result = {}
    pv = result.get("policy_violation") or {}
    reason = pv.get("reason") if isinstance(pv, Mapping) else None
    clause_label = str(reason) if reason else None
    if ev_str == "TOOL_INVOKE":
        return "Allow", None
    if ev_str == "POLICY_VIOLATION":
        return "Deny", clause_label
    if ev_str == "APPROVAL_REQUESTED":
        if result.get("requires_two_approvers"):
            return "RequireDualHumanApproval", clause_label
        return "RequireHumanApproval", clause_label
    return None, None


def replay_input_from_row(row: Mapping[str, Any]) -> ReplayInput:
    """Build a :class:`ReplayInput` from an exported audit row dict.

    Key presence of ``role_for_portfolio`` in ``request_payload`` (or on the row)
    marks the row as recorded by the live gate, with ``None`` a valid recorded
    role value. Only legacy rows where the key is absent get ``has_role=False``
    (replayed as ``not_replayable``).
    """
    payload = row.get("request_payload") or {}
    if not isinstance(payload, Mapping):
        payload = {}
    has_role = ("role_for_portfolio" in payload) or ("role_for_portfolio" in row)
    raw_role = (
        payload["role_for_portfolio"]
        if "role_for_portfolio" in payload
        else row.get("role_for_portfolio")
    )
    if raw_role is None:
        role: str | None = None
    else:
        role = str(raw_role).strip() or None
    raw_notional = (
        payload.get("notional_usd")
        if payload.get("notional_usd") is not None
        else row.get("notional_usd")
    )
    notional: Decimal | None = None
    if raw_notional not in (None, ""):
        try:
            notional = Decimal(str(raw_notional))
        except InvalidOperation:
            notional = None
    recorded_dec, recorded_clause = _recorded_decision(row)
    actor_kind = row.get("actor_kind") or payload.get("actor_kind") or "llm"
    return ReplayInput(
        row_id=row.get("id", 0),
        ts=_parse_ts(row["ts"]),
        tenant_id=str(row.get("tenant_id", "default")),
        actor_id=str(row.get("actor_id", "unknown")),
        actor_kind=str(actor_kind),
        tool=str(row.get("tool") or payload.get("tool") or ""),
        portfolio_id=row.get("portfolio_id") or payload.get("portfolio_id"),
        notional_usd=notional,
        rationale=row.get("rationale") or payload.get("rationale"),
        role_for_portfolio=role,
        has_role=has_role,
        recorded_decision=recorded_dec,
        recorded_clause=str(recorded_clause) if recorded_clause else None,
        recorded_policy_sha256=(
            str(row.get("policy_sha256") or payload.get("policy_sha256"))
            if (row.get("policy_sha256") or payload.get("policy_sha256"))
            else None
        ),
    )


def _is_gate_row(row: Mapping[str, Any], item: ReplayInput) -> bool:
    ev = row.get("event_type")
    if ev is not None and hasattr(ev, "value"):
        ev = ev.value
    # Fixture rows may omit event_type but carry an explicit decision label.
    if ev is None:
        return item.recorded_decision is not None
    return str(ev) in _GATE_EVENT_TYPES


def _contribute_legacy_notional(
    item: ReplayInput, config: PolicyConfig, store: _ReplayLedgerStore
) -> None:
    """Add a legacy row's notional to the ledger without assigning a role.

    ``evaluate`` checks role before contributing to the ledger; calling it
    with ``role=None`` would therefore drop the legacy row's notional and
    understate later aggregate totals. Because legacy rows do not store the
    recorded role input, their notional is counted whether or not they passed
    the historical role check (may slightly overstate later totals; under-counting
    would be worse). Mirrors gate.py's T2 contribution condition.
    """
    # Same tier resolution as the live gate (config override + built-in floor),
    # so the historical ledger only accumulates T2 notionals exactly as evaluate does.
    op = OpContext.from_config(
        tool=item.tool,
        config=config,
        portfolio_id=item.portfolio_id,
        notional_usd=item.notional_usd,
        is_destructive=False,
    )
    effective_tier, _ = _resolve_tier(op, config)
    if effective_tier is not Tier.T2 or not item.portfolio_id:
        return
    notional = _gate_notional(item.notional_usd)
    if notional.is_finite() and notional > 0:
        store.now_epoch = item.ts.timestamp()
        ledger = SessionAggregateLedger(store=store)
        ledger.contribute_and_check(
            actor_id=item.actor_id,
            portfolio_id=item.portfolio_id,
            notional_usd=notional,
            threshold_usd=config.effective_materiality(item.portfolio_id),
        )


def _evaluate_one(
    item: ReplayInput, config: PolicyConfig, store: _ReplayLedgerStore
) -> tuple[str, str | None]:
    store.now_epoch = item.ts.timestamp()
    ledger = SessionAggregateLedger(store=store)
    op = OpContext.from_config(
        tool=item.tool,
        config=config,
        portfolio_id=item.portfolio_id,
        notional_usd=item.notional_usd,
        is_destructive=False,
    )
    actor = ActorContext(
        id=item.actor_id,
        kind=item.actor_kind,
        tenant_id=item.tenant_id,
        role_for_portfolio=item.role_for_portfolio if item.has_role else None,
    )
    decision = evaluate(
        op=op,
        actor=actor,
        rationale=item.rationale,
        config=config,
        ledger=ledger,
        now=item.ts,
    )
    return _decision_parts(decision)


def replay_audit_rows(
    rows: Iterable[Mapping[str, Any] | ReplayInput],
    candidate_config: PolicyConfig,
    *,
    base_config: PolicyConfig | None = None,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
) -> ReplayReport:
    """Replay audit rows in chronological order and compare decisions.

    ``old_decision`` is the historically recorded decision (what happened).
    When ``base_config`` is supplied, a base ledger is also rebuilt in order
    and its decision is reported in ``base_decision``. Legacy rows without a
    recorded ``role_for_portfolio`` contribute T2 notional to the ledger whether
    or not they passed the historical role check (noted in the report).

    When ``window_start`` / ``window_end`` are set, only rows inside that
    inclusive window are added to report items and counters, but earlier rows
    are still replayed into the rolling session ledgers first so pre-window
    T2 notional (e.g. the last 24 hours) still feeds split-trade totals.
    """
    materialised: list[tuple[Mapping[str, Any], ReplayInput]] = []
    for entry in rows:
        if isinstance(entry, ReplayInput):
            raw: Mapping[str, Any] = {"event_type": "TOOL_INVOKE", "ts": entry.ts}
            materialised.append((raw, entry))
        else:
            materialised.append((entry, replay_input_from_row(entry)))
    # Stable chronological sort: rows sharing a timestamp keep input order.
    materialised.sort(key=lambda pair: pair[1].ts)

    if window_start is not None and window_start.tzinfo is None:
        window_start = window_start.replace(tzinfo=UTC)
    if window_end is not None and window_end.tzinfo is None:
        window_end = window_end.replace(tzinfo=UTC)

    report = ReplayReport(
        base_policy_sha256=base_config.policy_sha256 if base_config else None,
        candidate_policy_sha256=candidate_config.policy_sha256,
    )
    cand_store = _ReplayLedgerStore()
    base_store = _ReplayLedgerStore()

    for raw_row, item in materialised:
        if window_end is not None and item.ts > window_end:
            break
        in_window = window_start is None or item.ts >= window_start
        if not _is_gate_row(raw_row, item):
            if in_window:
                report.counts["skipped"] += 1
            continue
        # A policy_sha256 mismatch is noted in the report, never raised as an error.
        if (
            in_window
            and item.recorded_policy_sha256
            and candidate_config.policy_sha256
            and item.recorded_policy_sha256 != candidate_config.policy_sha256
        ):
            report.policy_hash_mismatch_rows += 1

        # A tool retired/renamed since the export fails tier resolution. Report
        # that row instead of aborting the whole replay on one historical name.
        try:
            probe_op = OpContext.from_config(
                tool=item.tool,
                config=candidate_config,
                portfolio_id=item.portfolio_id,
                notional_usd=item.notional_usd,
            )
            _resolve_tier(probe_op, candidate_config)
        except (KeyError, ValueError):
            if not in_window:
                continue
            report.counts["not_replayable"] += 1
            report.items.append(
                DecisionDiff(
                    row_id=item.row_id,
                    ts=item.ts,
                    tool=item.tool,
                    portfolio_id=item.portfolio_id,
                    actor_id=item.actor_id,
                    status="not_replayable",
                    old_decision=item.recorded_decision,
                    old_clause=item.recorded_clause,
                    new_decision=None,
                    new_clause=None,
                    base_decision=None,
                )
            )
            continue

        # Evaluate in order so both ledgers accumulate in chronological order.
        # Legacy rows without a recorded role are never guessed, but their
        # notional is fed to both ledgers so later split-trade windows stay exact.
        if item.has_role:
            cand_label, cand_clause = _evaluate_one(item, candidate_config, cand_store)
            base_label: str | None = None
            if base_config is not None:
                base_label, _ = _evaluate_one(item, base_config, base_store)
        else:
            cand_label, cand_clause = "", None
            base_label = None
            if in_window:
                report.legacy_notional_rows += 1
            _contribute_legacy_notional(item, candidate_config, cand_store)
            if base_config is not None:
                _contribute_legacy_notional(item, base_config, base_store)

        if not in_window:
            continue

        if not item.has_role:
            status = "not_replayable"
            report.counts[status] += 1
            report.items.append(
                DecisionDiff(
                    row_id=item.row_id,
                    ts=item.ts,
                    tool=item.tool,
                    portfolio_id=item.portfolio_id,
                    actor_id=item.actor_id,
                    status=status,
                    old_decision=item.recorded_decision,
                    old_clause=item.recorded_clause,
                    new_decision=None,
                    new_clause=None,
                    base_decision=base_label,
                )
            )
            continue

        old_label = item.recorded_decision or base_label
        new_label: str | None = cand_label
        if old_label is None:
            # No recorded decision and no baseline config replayed: never guess an old state.
            status = "not_replayable"
            report.counts[status] += 1
            report.items.append(
                DecisionDiff(
                    row_id=item.row_id,
                    ts=item.ts,
                    tool=item.tool,
                    portfolio_id=item.portfolio_id,
                    actor_id=item.actor_id,
                    status=status,
                    old_decision=None,
                    old_clause=None,
                    new_decision=None,
                    new_clause=None,
                    base_decision=None,
                )
            )
            continue
        status = "changed" if old_label != new_label else "unchanged"
        report.counts[status] += 1
        report.total_by_tool[item.tool] += 1
        report.total_by_portfolio[str(item.portfolio_id or "(none)")] += 1
        if status == "changed":
            report.changed_by_tool[item.tool] += 1
            report.changed_by_portfolio[str(item.portfolio_id or "(none)")] += 1

        report.items.append(
            DecisionDiff(
                row_id=item.row_id,
                ts=item.ts,
                tool=item.tool,
                portfolio_id=item.portfolio_id,
                actor_id=item.actor_id,
                status=status,
                old_decision=old_label,
                old_clause=item.recorded_clause,
                new_decision=new_label,
                new_clause=cand_clause if status == "changed" else None,
                base_decision=base_label,
            )
        )
    return report


_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_cell(value: object) -> str:
    """Neutralize spreadsheet formula injection in externally controlled text."""
    text = "" if value is None else str(value)
    if text.startswith(_CSV_FORMULA_PREFIXES):
        return "'" + text
    return text


def _md_cell(value: object) -> str:
    """Escape a value before placing it in a Markdown table cell."""
    text = "" if value is None else str(value)
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def render_csv(report: ReplayReport) -> str:
    """Render non-skipped replay results as CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "row_id",
            "ts",
            "tool",
            "portfolio_id",
            "status",
            "old_decision",
            "old_clause",
            "new_decision",
            "new_clause",
        ]
    )
    for d in report.items:
        if d.status == "skipped":
            continue
        writer.writerow(
            [
                _csv_cell(d.row_id),
                _csv_cell(d.ts.isoformat()),
                _csv_cell(d.tool),
                _csv_cell(d.portfolio_id),
                _csv_cell(d.status),
                _csv_cell(d.old_decision),
                _csv_cell(d.old_clause),
                _csv_cell(d.new_decision),
                _csv_cell(d.new_clause),
            ]
        )
    return buf.getvalue()


def render_markdown(report: ReplayReport) -> str:
    """Render a compact change-request attachment with summary tables."""
    lines = [
        "# Policy replay diff",
        "",
        f"- Candidate policy sha256: `{report.candidate_policy_sha256 or 'unknown'}`",
        f"- Policy hash mismatch note (informational only, not an error): "
        f"{report.policy_hash_mismatch_rows} gate row(s) recorded under a different policy hash.",
        f"- Rows replayed (unchanged): {report.counts['unchanged']}",
        f"- **Decisions changed: {report.counts['changed']}**",
        f"- Not replayable (legacy rows missing `role_for_portfolio`): {report.counts['not_replayable']}",
        f"- Legacy ledger note: {report.legacy_notional_rows} row(s) without recorded "
        "`role_for_portfolio` contribute T2 notional whether or not they passed the historical role check.",
        f"- Skipped (non-gate events): {report.counts['skipped']}",
        "",
        "## Changes by tool",
        "",
        "| Tool | Changed | Replayed |",
        "| --- | ---: | ---: |",
    ]
    for tool in sorted(report.total_by_tool):
        lines.append(
            f"| `{_md_cell(tool)}` | {report.changed_by_tool[tool]} "
            f"| {report.total_by_tool[tool]} |"
        )
    lines += [
        "",
        "## Changes by portfolio",
        "",
        "| Portfolio | Changed | Replayed |",
        "| --- | ---: | ---: |",
    ]
    for pf in sorted(report.total_by_portfolio):
        lines.append(
            f"| `{_md_cell(pf)}` | {report.changed_by_portfolio[pf]} "
            f"| {report.total_by_portfolio[pf]} |"
        )
    lines += [
        "",
        "## Changed decisions",
        "",
        "| Row | Time (UTC) | Tool | Portfolio | Old decision (clause) | New decision (clause) |",
        "| ---: | --- | --- | --- | --- | --- |",
    ]
    for d in report.changes:
        old = f"{_md_cell(d.old_decision or '?')} ({_md_cell(d.old_clause or '-')})"
        new = f"{_md_cell(d.new_decision or '?')} ({_md_cell(d.new_clause or '-')})"
        lines.append(
            f"| {_md_cell(d.row_id)} | {d.ts.isoformat()} | `{_md_cell(d.tool)}` | "
            f"`{_md_cell(d.portfolio_id or '-')}` | {old} | {new} |"
        )
    return "\n".join(lines) + "\n"


__all__ = [
    "DecisionDiff",
    "ReplayInput",
    "ReplayReport",
    "render_csv",
    "render_markdown",
    "replay_audit_rows",
    "replay_input_from_row",
]
