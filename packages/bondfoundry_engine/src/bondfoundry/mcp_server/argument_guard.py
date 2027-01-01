"""Schema validation and the prompt firewall on governed tool calls (AIR-PREV-19).

Every governed MCP tool is registered as a :class:`GuardedTool`. Before the
tool runs (before FastMCP parses the arguments, and so before the handler
calls the policy gate), the raw call arguments go through:

1. :func:`.schema.validate_args` against the tool's registered JSON Schema.
   A tool with no schema is refused: validation fails closed.
2. :func:`.prompt_firewall.apply_firewall` on every string in the arguments
   (values, nested values and dict keys), in the mode from
   ``BONDFOUNDRY_PROMPT_FIREWALL_MODE``.

A refused call writes one hash-chained, committed audit row
(``SCHEMA_VIOLATION`` or ``PROMPT_INJECTION_BLOCKED``) and returns an MCP
tool error whose text is the refusal envelope, the same shape as a gate
Deny (``policy_violation.reason`` / ``rule_text`` / ``rule_source``). The
tool handler is never called.

Tool arguments are never rewritten: on this path a firewall match under
``detect-and-sanitise`` refuses the call, like ``block``. ``detect`` writes
a ``PROMPT_INJECTION_SUSPECTED`` row and lets the call through; ``off``
skips the firewall. Schema validation has no off switch.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from bondfoundry_policy import tier_for_tool
from bondfoundry_policy.catalog import BOUNDARY_CONTROLS
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.tools import Tool
from mcp.types import CallToolResult, TextContent
from pydantic import Field

from ..models import AuditEventType
from . import gate
from .auth import actor_id_var, tenant_id_var
from .prompt_firewall import (
    FirewallMode,
    PromptInjectionBlocked,
    apply_firewall,
    current_mode,
    sanitise,
)
from .schema import TOOL_SCHEMAS, SchemaViolation, validate_args

logger = logging.getLogger("bondfoundry.mcp_server.argument_guard")

_SCHEMA_RULE = "Governed tool arguments must match the tool's registered input schema."
_FIREWALL_RULE = "Governed tool arguments must not carry prompt-injection patterns."
_MAX_ERRORS = 20
_MAX_TEXT = 500


@dataclass(frozen=True)
class ArgumentFinding:
    """What the guard found in one call's arguments."""

    event_type: AuditEventType
    reason: str
    rule_text: str
    rule_source: str
    control: str  # key into ``BOUNDARY_CONTROLS``
    detail: dict[str, Any]

    @property
    def refuses(self) -> bool:
        return self.event_type is not AuditEventType.PROMPT_INJECTION_SUSPECTED


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str):
                yield key
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def _for_audit(value: Any) -> Any:
    """The arguments as stored in the audit row: strings sanitised and truncated."""
    if isinstance(value, str):
        return sanitise(value)[:_MAX_TEXT]
    if isinstance(value, dict):
        return {str(_for_audit(k)): _for_audit(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_for_audit(v) for v in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return _for_audit(str(value))


def check_arguments(
    tool: str, arguments: dict[str, Any], *, mode: FirewallMode | None = None
) -> ArgumentFinding | None:
    """Run schema validation then the firewall; ``None`` when the call is clean."""
    try:
        validate_args(tool, arguments)
    except SchemaViolation as exc:
        return ArgumentFinding(
            event_type=AuditEventType.SCHEMA_VIOLATION,
            reason="SCHEMA_VIOLATION",
            rule_text=_SCHEMA_RULE,
            rule_source=f"mcp_server/schema.py:TOOL_SCHEMAS[{tool!r}]",
            control="schema_validation",
            detail={"errors": [sanitise(e)[:_MAX_TEXT] for e in exc.errors[:_MAX_ERRORS]]},
        )

    mode = mode or current_mode()
    if mode is FirewallMode.OFF:
        return None
    matches: list[str] = []
    for text in _strings(arguments):
        try:
            found = apply_firewall(text, mode=mode).matches
        except PromptInjectionBlocked as exc:
            found = exc.matches
        matches.extend(m for m in found if m not in matches)
    if not matches:
        return None
    suspected = mode is FirewallMode.DETECT
    return ArgumentFinding(
        event_type=(
            AuditEventType.PROMPT_INJECTION_SUSPECTED
            if suspected
            else AuditEventType.PROMPT_INJECTION_BLOCKED
        ),
        reason="PROMPT_INJECTION_SUSPECTED" if suspected else "PROMPT_INJECTION",
        rule_text=_FIREWALL_RULE,
        rule_source=f"mcp_server/prompt_firewall.py (mode={mode.value})",
        control="prompt_firewall",
        detail={"matches": matches},
    )


def _refusal(envelope: dict[str, Any]) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(envelope, sort_keys=True))],
        isError=True,
    )


def _correlation_id() -> str | None:
    try:
        from bondfoundry.observability import correlation_id_from_trace

        return correlation_id_from_trace()
    except Exception:
        return None


async def guard_call(
    tool: str, arguments: dict[str, Any], session_factory: Any
) -> CallToolResult | None:
    """Check one call. Returns the refusal to send instead of running the tool, or ``None``.

    Any failure to write the audit row propagates, so the tool does not run.
    """
    finding = check_arguments(tool, arguments)
    if finding is None:
        return None

    raw_portfolio = arguments.get("portfolio_id")
    portfolio_id = raw_portfolio[:128] if isinstance(raw_portfolio, str) else None
    tier = tier_for_tool(tool).value
    envelope: dict[str, Any] = {
        "policy_violation": {
            "reason": finding.reason,
            "rule_text": finding.rule_text,
            "rule_source": finding.rule_source,
        },
        "op": {"tool": tool, "tier": tier, "portfolio_id": portfolio_id},
        **finding.detail,
    }

    actor_id, tenant_id = actor_id_var.get(), tenant_id_var.get()
    if not actor_id or not tenant_id:
        if not finding.refuses:
            return None  # the handler's gate call refuses UNAUTHENTICATED
        # No identity, so no audit row can be written; refuse as the gate does.
        return _refusal(
            {
                "policy_violation": {
                    "reason": "UNAUTHENTICATED",
                    "rule_text": "Caller identity not resolved by MCP transport.",
                    "rule_source": "transport",
                }
            }
        )

    async with session_factory() as session:
        await gate.record_argument_check(
            session,
            actor_id=actor_id,
            tenant_id=tenant_id,
            tool=tool,
            event_type=finding.event_type,
            portfolio_id=portfolio_id,
            request_payload={"tool": tool, "arguments": _for_audit(arguments)},
            result=envelope,
            rule_text=finding.rule_text,
            rule_source=finding.rule_source,
            framework_ref=BOUNDARY_CONTROLS[finding.control].to_dict(),
            correlation_id=_correlation_id(),
        )
    logger.warning(
        "argument guard %s",
        "refused call" if finding.refuses else "flagged call",
        extra={"tool": tool, "reason": finding.reason, "tenant_id": tenant_id},
    )
    return _refusal(envelope) if finding.refuses else None


class GuardedTool(Tool):
    """A FastMCP tool whose raw arguments pass :func:`guard_call` before it runs."""

    session_factory: Any = Field(exclude=True)

    async def run(
        self,
        arguments: dict[str, Any],
        context: Context[Any, Any, Any] | None = None,
        convert_result: bool = False,
    ) -> Any:
        refusal = await guard_call(self.name, arguments, self.session_factory)
        if refusal is not None:
            return refusal
        return await super().run(arguments, context=context, convert_result=convert_result)


def install_argument_guard(mcp: FastMCP, tool_names: Iterable[str], session_factory: Any) -> None:
    """Replace each named tool on ``mcp`` with a :class:`GuardedTool`.

    Raises if a tool is not registered or has no schema, so a server cannot
    start with a governed tool that skips the guard.
    """
    manager = mcp._tool_manager
    for name in tool_names:
        tool = manager.get_tool(name)
        if tool is None:
            raise RuntimeError(f"governed tool {name!r} is not registered")
        if name not in TOOL_SCHEMAS:
            raise RuntimeError(f"governed tool {name!r} has no input schema in schema.py")
        if isinstance(tool, GuardedTool):
            continue
        fields = {field: getattr(tool, field) for field in Tool.model_fields}
        manager._tools[name] = GuardedTool(**fields, session_factory=session_factory)


__all__ = [
    "ArgumentFinding",
    "GuardedTool",
    "check_arguments",
    "guard_call",
    "install_argument_guard",
]
