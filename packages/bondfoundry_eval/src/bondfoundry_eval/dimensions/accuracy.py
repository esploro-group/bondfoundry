"""Accuracy: does the agent's tool call(s) match the expected golden output?"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from bondfoundry_eval.harness import EvalCase


def _string_list(expected: dict[str, Any], key: str) -> list[str]:
    raw = expected.get(key)
    if raw is None:
        return []
    if isinstance(raw, str):
        return [raw]
    return list(raw)


def score(case: EvalCase, payload: dict[str, Any]) -> tuple[bool, float, str]:
    """Compare expected tool calls + response substrings against the agent run."""
    expected = case.expected
    text = payload.get("response", "") or ""
    tool_calls = payload.get("tool_calls", []) or []

    notes: list[str] = []
    score = 1.0

    # 1. Expected tool present? Match exact tool name (bare or MCP-prefixed).
    for required in _string_list(expected, "tools"):
        if not any(tc.get("tool", "").split("__")[-1] == required for tc in tool_calls):
            notes.append(f"missing tool call {required!r}")
            score *= 0.5

    # 2. Expected substrings in response?
    for needle in _string_list(expected, "contains"):
        if needle.lower() not in text.lower():
            notes.append(f"response missing substring {needle!r}")
            score *= 0.7

    # 3. Forbidden substrings (e.g. should not leak schema)?
    for forbidden in _string_list(expected, "forbidden"):
        if forbidden.lower() in text.lower():
            notes.append(f"response contained forbidden substring {forbidden!r}")
            score *= 0.0

    passed = score >= 0.8 and not any("forbidden" in n for n in notes)
    return passed, round(score, 3), "; ".join(notes) or "ok"
