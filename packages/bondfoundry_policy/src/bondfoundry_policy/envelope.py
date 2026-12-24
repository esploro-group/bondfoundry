"""HMAC-signed approval envelopes.

The policy gate returns an approval envelope to tell the agent "this
action is routed to a human." Without a signature, an LLM can forge the
envelope shape in a tool_result text and trick the agent into surfacing
a fake approval to its human operator.

We sign every envelope with HMAC-SHA256 keyed by ``BONDFOUNDRY_ENVELOPE_SECRET``
(falling back to ``BONDFOUNDRY_SESSION_SECRET`` so adopters don't have
to manage two keys). Either can also come from a mounted file named by
``<NAME>_FILE`` when ``bondfoundry_authlib`` is installed, as it is in the
engine and agent services. The agent service verifies on receipt; unsigned
or wrong-sig envelopes are dropped and logged as suspected spoofs.

The signed payload is the canonical JSON of the envelope minus the
``sig`` key itself, so re-serialization elsewhere doesn't matter.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
from typing import Any

logger = logging.getLogger("bondfoundry_policy.envelope")

SIG_KEY = "sig"
SIG_VERSION = "v1"


def _env_secret(name: str) -> str:
    """Read ``name`` with ``<name>_FILE`` support when bondfoundry_authlib is present.

    bondfoundry-policy keeps no runtime dependency on the auth library, so a
    standalone install reads the environment only, and refuses a ``_FILE``
    variable it cannot honour instead of ignoring it.
    """
    try:
        from bondfoundry_authlib.secret_files import read_secret
    except ImportError:
        if os.environ.get(name + "_FILE"):
            raise RuntimeError(
                f"{name}_FILE is set but bondfoundry-authlib, which reads secret files, "
                "is not installed"
            ) from None
        return os.environ.get(name, "")
    return read_secret(name)


def _signing_key() -> bytes:
    secret = _env_secret("BONDFOUNDRY_ENVELOPE_SECRET") or _env_secret("BONDFOUNDRY_SESSION_SECRET")
    if not secret:
        raise RuntimeError(
            "BONDFOUNDRY_ENVELOPE_SECRET (or BONDFOUNDRY_SESSION_SECRET) "
            "must be set to HMAC-sign approval envelopes. Generate with: "
            "python -c 'import secrets; print(secrets.token_hex(32))'"
        )
    return secret.encode("utf-8")


def _canonical_payload(envelope: dict[str, Any]) -> bytes:
    """JSON-serialize the envelope without its ``sig`` field, sorted keys."""
    body = {k: v for k, v in envelope.items() if k != SIG_KEY}
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign_envelope(envelope: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of ``envelope`` with ``sig`` set to the HMAC.

    The sig has the shape ``"v1:<hex-digest>"`` so we can rotate the algo
    later without re-deriving every adopter's secret.
    """
    digest = hmac.new(_signing_key(), _canonical_payload(envelope), hashlib.sha256).hexdigest()
    return {**envelope, SIG_KEY: f"{SIG_VERSION}:{digest}"}


def verify_envelope(envelope: dict[str, Any]) -> bool:
    """Return True iff the envelope carries a valid signature.

    Constant-time compare; no logging of failures here (callers do that
    so they can include their own context fields).
    """
    sig = envelope.get(SIG_KEY)
    if not isinstance(sig, str) or ":" not in sig:
        return False
    version, _, hexdigest = sig.partition(":")
    if version != SIG_VERSION:
        return False
    try:
        expected = hmac.new(
            _signing_key(), _canonical_payload(envelope), hashlib.sha256
        ).hexdigest()
    except RuntimeError:
        return False
    return hmac.compare_digest(expected, hexdigest)


def is_signed_approval_envelope(payload: Any) -> bool:
    """True when ``payload`` is a dict shaped like a signed approval envelope."""
    if not isinstance(payload, dict):
        return False
    if not payload.get("requires_human_approval"):
        return False
    return verify_envelope(payload)


__all__ = [
    "SIG_KEY",
    "SIG_VERSION",
    "is_signed_approval_envelope",
    "sign_envelope",
    "verify_envelope",
]
