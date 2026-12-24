"""Tests for notification key loading and audit-to-notification event mapping."""

from __future__ import annotations

import base64
import os

import pytest
from bondfoundry_notifications.channels import _get_key
from bondfoundry_notifications.events import _AUDIT_TO_KIND, NotificationKind, kind_for_event
from cryptography.fernet import Fernet


def test_get_key_missing_or_empty_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BONDFOUNDRY_NOTIFICATIONS_KEY", raising=False)
    with pytest.raises(RuntimeError, match="is required"):
        _get_key()

    monkeypatch.setenv("BONDFOUNDRY_NOTIFICATIONS_KEY", "")
    with pytest.raises(RuntimeError, match="is required"):
        _get_key()


def test_get_key_invalid_base64_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BONDFOUNDRY_NOTIFICATIONS_KEY", "abc")
    with pytest.raises(RuntimeError, match="not valid base64"):
        _get_key()


def test_get_key_wrong_length_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    short = base64.urlsafe_b64encode(b"short").decode()
    monkeypatch.setenv("BONDFOUNDRY_NOTIFICATIONS_KEY", short)
    with pytest.raises(RuntimeError, match="exactly 32 bytes"):
        _get_key()


def test_get_key_valid_32_byte_key_works_with_fernet(monkeypatch: pytest.MonkeyPatch) -> None:
    valid = base64.b64encode(os.urandom(32)).decode()
    monkeypatch.setenv("BONDFOUNDRY_NOTIFICATIONS_KEY", valid)
    key = _get_key()
    fernet = Fernet(key)
    token = fernet.encrypt(b"https://hooks.example.test/notify")
    assert fernet.decrypt(token) == b"https://hooks.example.test/notify"


def test_kind_for_event_maps_all_known_audit_events() -> None:
    assert kind_for_event("APPROVAL_AWAITING_SECOND") is NotificationKind.T3_SECOND_APPROVAL
    for event_type, expected_kind in _AUDIT_TO_KIND.items():
        assert kind_for_event(event_type) is expected_kind


def test_kind_for_event_returns_none_for_unknown_or_empty() -> None:
    assert kind_for_event("TRADE_BOOKED") is None
    assert kind_for_event("") is None


def test_get_key_from_file(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """BONDFOUNDRY_NOTIFICATIONS_KEY_FILE wins and its trailing newline is stripped (#60)."""
    key = base64.urlsafe_b64encode(b"\x01" * 32).decode()
    path = tmp_path / "notifications-key"
    path.write_text(key + "\n")
    monkeypatch.setenv("BONDFOUNDRY_NOTIFICATIONS_KEY", "abc")
    monkeypatch.setenv("BONDFOUNDRY_NOTIFICATIONS_KEY_FILE", str(path))
    assert _get_key() == key.encode()


def test_get_key_missing_file_raises(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BONDFOUNDRY_NOTIFICATIONS_KEY_FILE", str(tmp_path / "missing"))
    with pytest.raises(RuntimeError, match="does not exist"):
        _get_key()
