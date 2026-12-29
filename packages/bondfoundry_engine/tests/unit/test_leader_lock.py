import sys
from unittest.mock import Mock

import pytest

from bondfoundry.workers.leader_lock import DEFAULT_LOCK_KEY, _parse_lock_key, acquire_leader_lock


@pytest.mark.parametrize("raw", ["0xfa57", "0XFA57", "64087", " 64087 ", "064087"])
def test_lock_key_formats(raw):
    assert _parse_lock_key(raw) == 64087


@pytest.mark.parametrize("key", [-5, -(2**63), 0, 2**63 - 1])
def test_signed_keys(key):
    assert _parse_lock_key(str(key)) == key


@pytest.fixture
def driver(monkeypatch):
    module = Mock()
    monkeypatch.setitem(sys.modules, "psycopg2", module)
    return module


@pytest.mark.parametrize("raw", ["abc", "", "1.5", str(2**63), str(-(2**63) - 1)])
def test_invalid_setting_never_connects(monkeypatch, driver, raw):
    monkeypatch.setenv("BONDFOUNDRY_LEADER_LOCK_KEY", raw)
    with pytest.raises(ValueError, match="BONDFOUNDRY_LEADER_LOCK_KEY") as exc:
        acquire_leader_lock("postgresql://x/y")
    assert repr(raw) in str(exc.value)
    driver.connect.assert_not_called()


@pytest.mark.parametrize("key", [2**63, -(2**63) - 1])
def test_invalid_argument_never_connects(driver, key):
    with pytest.raises(ValueError, match="BONDFOUNDRY_LEADER_LOCK_KEY"):
        acquire_leader_lock("postgresql://x/y", key)
    driver.connect.assert_not_called()


@pytest.mark.parametrize(
    ("raw", "key", "expected"), [("0x10", None, 16), ("abc", 0, 0), (None, None, DEFAULT_LOCK_KEY)]
)
def test_lock_argument(monkeypatch, driver, raw, key, expected):
    if raw is None:
        monkeypatch.delenv("BONDFOUNDRY_LEADER_LOCK_KEY", raising=False)
    else:
        monkeypatch.setenv("BONDFOUNDRY_LEADER_LOCK_KEY", raw)
    acquire_leader_lock("postgresql://x/y", key)
    cursor = driver.connect.return_value.cursor.return_value
    cursor.execute.assert_called_once_with("SELECT pg_advisory_lock(%s)", (expected,))
