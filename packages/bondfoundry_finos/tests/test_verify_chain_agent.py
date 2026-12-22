"""`verify-chain --side agent` output and exit codes."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from bondfoundry_agent.agent.state_integrity import (
    _CHAINED_TABLES,
    ZERO_HASH,
    compute_row_hash,
)
from bondfoundry_finos.cli import main
from click.testing import CliRunner


def _make_store(path: Path, *, hash_columns: bool, hashed: bool = True) -> None:
    cx = sqlite3.connect(path)
    cx.row_factory = sqlite3.Row
    for table, cols in _CHAINED_TABLES.items():
        defs = ", ".join("id INTEGER PRIMARY KEY" if c == "id" else c for c in cols)
        extra = ", prev_hash TEXT, row_hash TEXT" if hash_columns else ""
        cx.execute(f"CREATE TABLE {table} ({defs}{extra})")
        prev = ZERO_HASH
        for i in (1, 2):
            values = [i if c == "id" else f"{c}-{i}" for c in cols]
            marks = ", ".join("?" for _ in cols)
            cx.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({marks})", values)
            if hash_columns and hashed:
                row = cx.execute(f"SELECT * FROM {table} WHERE id = ?", (i,)).fetchone()
                rh = compute_row_hash(prev, row, cols)
                cx.execute(
                    f"UPDATE {table} SET prev_hash = ?, row_hash = ? WHERE id = ?",
                    (prev, rh, i),
                )
                prev = rh
    cx.commit()
    cx.close()


def _run(*args: str):
    return CliRunner().invoke(main, ["verify-chain", *args])


def test_not_chained_tables_reported_and_exit_zero(tmp_path: Path) -> None:
    db = tmp_path / "agent.db"
    _make_store(db, hash_columns=False)
    result = _run("--side", "agent", "--agent-db", str(db))
    assert result.exit_code == 0, result.output
    assert "agent tables are not hash-chained yet" in result.output
    assert "agent[chat_messages]: 2 rows, not hash-chained yet" in result.output


def test_valid_chain_exit_zero(tmp_path: Path) -> None:
    db = tmp_path / "agent.db"
    _make_store(db, hash_columns=True)
    result = _run("--side", "agent", "--agent-db", str(db))
    assert result.exit_code == 0, result.output
    assert "not hash-chained" not in result.output
    assert "agent[chat_messages]: 2 rows verified" in result.output


def test_missing_row_hashes_exit_nonzero(tmp_path: Path) -> None:
    db = tmp_path / "agent.db"
    _make_store(db, hash_columns=True, hashed=False)
    result = _run("--side", "agent", "--agent-db", str(db))
    assert result.exit_code == 1
    assert "divergence at id=1" in result.output


def test_missing_table_exit_nonzero(tmp_path: Path) -> None:
    db = tmp_path / "agent.db"
    _make_store(db, hash_columns=True)
    cx = sqlite3.connect(db)
    cx.execute("DROP TABLE agent_traces")
    cx.commit()
    cx.close()
    result = _run("--side", "agent", "--agent-db", str(db))
    assert result.exit_code == 1
    assert "agent[agent_traces]: table or hash columns missing" in result.output


@pytest.mark.parametrize("side", ["agent", "both"])
def test_missing_store_fails_when_side_given(tmp_path: Path, side: str) -> None:
    db = tmp_path / "agent.db"
    result = _run("--side", side, "--agent-db", str(db))
    assert result.exit_code == 1
    assert "cannot verify" in result.output
    assert not db.exists()


def test_missing_store_skipped_with_default_side(tmp_path: Path) -> None:
    db = tmp_path / "agent.db"
    result = _run("--agent-db", str(db))
    assert result.exit_code == 0, result.output
    assert "skipping" in result.output
    assert not db.exists()
