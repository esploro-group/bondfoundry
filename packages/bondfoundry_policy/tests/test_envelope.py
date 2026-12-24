"""Sign + verify approval envelopes."""

from __future__ import annotations

import pytest
from bondfoundry_policy.envelope import (
    is_signed_approval_envelope,
    sign_envelope,
    verify_envelope,
)


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "BONDFOUNDRY_ENVELOPE_SECRET",
        "test-only-envelope-secret-0123456789abcdef0123456789abcdef",
    )


def _env() -> dict:
    return {
        "requires_human_approval": True,
        "policy_violation": {
            "reason": "MATERIALITY_OVER_THRESHOLD",
            "rule_text": "Above materiality; HITL required.",
            "rule_source": "policy.yaml#/clauses/MATERIALITY_OVER_THRESHOLD",
        },
        "op": {"tool": "create_trade", "tier": "T2", "notional_usd": "5000000"},
    }


def test_sign_then_verify_roundtrip() -> None:
    signed = sign_envelope(_env())
    assert signed["sig"].startswith("v1:")
    assert verify_envelope(signed) is True
    assert is_signed_approval_envelope(signed) is True


def test_unsigned_envelope_fails() -> None:
    env = _env()
    assert verify_envelope(env) is False
    assert is_signed_approval_envelope(env) is False


def test_modified_field_invalidates_signature() -> None:
    signed = sign_envelope(_env())
    signed["op"]["notional_usd"] = "1"  # LLM tried to lower the bar
    assert verify_envelope(signed) is False
    assert is_signed_approval_envelope(signed) is False


def test_extra_key_invalidates_signature() -> None:
    signed = sign_envelope(_env())
    signed["extra"] = "smuggled"
    assert verify_envelope(signed) is False


def test_secret_rotation_invalidates(monkeypatch: pytest.MonkeyPatch) -> None:
    signed = sign_envelope(_env())
    monkeypatch.setenv(
        "BONDFOUNDRY_ENVELOPE_SECRET",
        "different-secret-after-rotation-0123456789abcdef0123456789abcdef",
    )
    assert verify_envelope(signed) is False


def test_no_secret_set_raises_on_sign(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BONDFOUNDRY_ENVELOPE_SECRET", raising=False)
    monkeypatch.delenv("BONDFOUNDRY_SESSION_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="ENVELOPE_SECRET"):
        sign_envelope(_env())


def test_fallback_to_session_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BONDFOUNDRY_ENVELOPE_SECRET", raising=False)
    monkeypatch.setenv(
        "BONDFOUNDRY_SESSION_SECRET",
        "fallback-session-secret-0123456789abcdef0123456789abcdef",
    )
    signed = sign_envelope(_env())
    assert verify_envelope(signed) is True


def test_is_signed_approval_envelope_requires_flag() -> None:
    # A signed dict that isn't shaped like an approval envelope must
    # still return False from the convenience helper.
    signed = sign_envelope({"some": "other_payload"})
    assert verify_envelope(signed) is True
    assert is_signed_approval_envelope(signed) is False


def test_unknown_sig_version_rejected() -> None:
    signed = sign_envelope(_env())
    signed["sig"] = "v2:" + signed["sig"].split(":", 1)[1]
    assert verify_envelope(signed) is False


def test_malformed_sig_field_rejected() -> None:
    bad = {**_env(), "sig": "not-a-real-sig"}
    assert verify_envelope(bad) is False


def test_session_secret_fallback_from_file(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A session secret supplied only as a mounted file still signs envelopes (#60)."""
    path = tmp_path / "session"
    path.write_text("fake-file-session-secret-0123456789abcdef0123456789abcdef\n")
    monkeypatch.delenv("BONDFOUNDRY_ENVELOPE_SECRET", raising=False)
    monkeypatch.delenv("BONDFOUNDRY_SESSION_SECRET", raising=False)
    monkeypatch.setenv("BONDFOUNDRY_SESSION_SECRET_FILE", str(path))
    assert verify_envelope(sign_envelope(_env())) is True


def test_envelope_secret_missing_file_raises(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BONDFOUNDRY_ENVELOPE_SECRET_FILE", str(tmp_path / "missing"))
    with pytest.raises(RuntimeError, match="BONDFOUNDRY_ENVELOPE_SECRET_FILE"):
        sign_envelope(_env())
