"""API database selection and reachability, without a running Postgres."""

from unittest.mock import MagicMock

import pytest

# Root pytest uses importlib mode; package-local pytest imports tests directly.
if __package__:
    from . import conftest
else:
    import conftest


@pytest.mark.parametrize(
    ("url", "reachable", "expected"),
    [
        ("postgresql+asyncpg://ci/bondfoundry_test", True, "run"),
        ("postgresql://ci/bondfoundry_test", False, "fail"),
        (None, True, "run"),
        (None, False, "skip"),
    ],
)
def test_api_database_action(
    monkeypatch: pytest.MonkeyPatch, url: str | None, reachable: bool, expected: str
) -> None:
    if url is None:
        monkeypatch.delenv("DATABASE_URL", raising=False)
    else:
        monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("POSTGRES_HOST", "local")
    monkeypatch.setenv("POSTGRES_PORT", "5433")
    monkeypatch.setenv("POSTGRES_DB", "scratch")
    monkeypatch.setenv("POSTGRES_USER", "tester")
    monkeypatch.setenv("POSTGRES_PASSWORD", "secret")
    create_engine = MagicMock()
    monkeypatch.setattr(conftest, "create_engine", create_engine)
    if not reachable:
        create_engine.return_value.connect.side_effect = OSError("unreachable")

    local = "postgresql://tester:secret@local:5433/scratch"
    if expected == "fail":
        with pytest.raises(pytest.fail.Exception, match="DATABASE_URL is unreachable"):
            conftest.require_api_database_url()
    elif expected == "skip":
        with pytest.raises(pytest.skip.Exception, match="PostgreSQL not available"):
            conftest.require_api_database_url()
    else:
        assert conftest.require_api_database_url() == (url or local)

    assert create_engine.call_args.args[0] == ("postgresql://ci/bondfoundry_test" if url else local)
    create_engine.return_value.connect.assert_called_once_with()
