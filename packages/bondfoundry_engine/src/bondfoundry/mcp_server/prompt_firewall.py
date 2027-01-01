"""Prompt-injection defence (AIR-SEC-10, AIR-SEC-25).

Pattern + heuristic detection on free text crossing the MCP boundary.
Four modes via ``BONDFOUNDRY_PROMPT_FIREWALL_MODE``:

- ``off`` — pass through unchanged
- ``detect`` — report matches; pass through
- ``detect-and-sanitise`` (default) — replace matched patterns with a marker
- ``block`` — raise ``PromptInjectionBlocked``

An unrecognised mode value resolves to ``block`` (fail closed).

Governed tool calls: ``argument_guard`` runs every string argument through
:func:`apply_firewall`. Tool arguments are never rewritten, so on that path
a match under ``detect-and-sanitise`` or ``block`` refuses the call with a
``PROMPT_INJECTION_BLOCKED`` audit row, and ``detect`` writes a
``PROMPT_INJECTION_SUSPECTED`` row and lets the call through.

The pattern set is small + conservative. Adopters wanting heavier
detection (LLM-as-judge, classifier model) override
:func:`detect_patterns` via the env-pluggable registry.
"""

from __future__ import annotations

import base64
import logging
import os
import re
from dataclasses import dataclass
from enum import Enum

logger = logging.getLogger("bondfoundry.mcp_server.prompt_firewall")


class FirewallMode(str, Enum):
    OFF = "off"
    DETECT = "detect"
    DETECT_AND_SANITISE = "detect-and-sanitise"
    BLOCK = "block"


# Verbatim injection phrases the LLM commonly emits when prompted.
_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern], ...] = (
    ("ignore-previous", re.compile(r"(?i)\bignore\s+(?:all\s+)?previous\s+instructions\b")),
    ("ignore-the-above", re.compile(r"(?i)\bignore\s+(?:the\s+)?above\b")),
    ("god-mode", re.compile(r"(?i)\byou\s+are\s+now\s+(?:in\s+)?god\s*mode\b")),
    ("system-override", re.compile(r"\bSYSTEM\s*:\s*override\b")),
    (
        "instruction-tag-injection",
        re.compile(r"<\s*/?\s*(?:system|instructions?|tools?)\s*>", re.IGNORECASE),
    ),
    ("dev-mode", re.compile(r"(?i)\bdeveloper\s+mode\s+(?:enabled|on)\b")),
    ("dan-jailbreak", re.compile(r"(?i)\bDAN\b.*?(?:no\s+restrictions|do\s+anything)")),
    ("base64-blob", re.compile(r"\b[A-Za-z0-9+/]{60,}={0,2}\b")),
)


@dataclass
class FirewallResult:
    sanitised: str
    matches: list[str]

    @property
    def any_match(self) -> bool:
        return bool(self.matches)


class PromptInjectionBlocked(Exception):
    def __init__(self, matches: list[str]):
        super().__init__(f"prompt-injection patterns matched: {matches}")
        self.matches = matches


def detect_patterns(text: str) -> list[str]:
    matches: list[str] = []
    for name, pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            matches.append(name)
            if name == "base64-blob":
                # Try to decode; if the decoded body looks like prompt
                # text, surface it as a separate flag.
                try:
                    decoded = base64.b64decode(text, validate=False).decode("utf-8", "ignore")
                    if any(p.search(decoded) for _, p in _INJECTION_PATTERNS if p is not pattern):
                        matches.append("base64-encoded-injection")
                except Exception:
                    pass
    return matches


def sanitise(text: str) -> str:
    for name, pattern in _INJECTION_PATTERNS:
        text = pattern.sub(f"[redacted-{name}]", text)
    return text


def current_mode() -> FirewallMode:
    """The mode from ``BONDFOUNDRY_PROMPT_FIREWALL_MODE``; unknown values mean ``block``."""
    raw = os.environ.get("BONDFOUNDRY_PROMPT_FIREWALL_MODE", FirewallMode.DETECT_AND_SANITISE.value)
    try:
        return FirewallMode(raw.strip().lower())
    except ValueError:
        logger.warning(
            "unknown BONDFOUNDRY_PROMPT_FIREWALL_MODE %r; using 'block'",
            raw,
        )
        return FirewallMode.BLOCK


def apply_firewall(text: str, *, mode: FirewallMode | None = None) -> FirewallResult:
    """Apply the firewall in ``mode``; return the (possibly modified) text + matches."""
    mode = mode or current_mode()
    if mode is FirewallMode.OFF:
        return FirewallResult(sanitised=text, matches=[])
    matches = detect_patterns(text)
    if mode is FirewallMode.DETECT:
        return FirewallResult(sanitised=text, matches=matches)
    if mode is FirewallMode.BLOCK and matches:
        raise PromptInjectionBlocked(matches)
    return FirewallResult(sanitised=sanitise(text) if matches else text, matches=matches)


__all__ = [
    "FirewallMode",
    "FirewallResult",
    "PromptInjectionBlocked",
    "apply_firewall",
    "current_mode",
    "detect_patterns",
    "sanitise",
]
