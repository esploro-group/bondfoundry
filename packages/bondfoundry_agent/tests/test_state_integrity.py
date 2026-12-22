"""verify_agent_chain fails closed on missing database, tables and hashes,
and reports tables without hash columns as not hash-chained yet."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from bondfoundry_agent.agent.state_integrity import (
    _CHAINED_TABLES,
    ZERO_HASH,
    compute_row_hash,
    verify_agent_chain,
)


def _create_tables(cx: sqlite3.Connection, tables: list[str]) -> None:
    for table in tables:
        cols = _CHAINED_TABLES[table]
        defs = ", ".join("id INTEGER PRIMARY KEY" if c == "id" else f"{c}" for c in cols)
        cx.execute(f"CREATE TABLE {table} ({defs}, prev_hash TEXT, row_hash TEXT)")


def _insert_chained(cx: sqlite3.Connection, table: str, n: int, *, hash_rows: bool = True) -> None:
    cols = _CHAINED_TABLES[table]
    prev = ZERO_HASH
    for i in range(1, n + 1):
        values = [i if c == "id" else f"{c}-{i}" for c in cols]
        placeholders = ", ".join("?" for _ in cols)
        cx.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders})", values)
        if not hash_rows:
            continue
        row = cx.execute(f"SELECT * FROM {table} WHERE id = ?", (i,)).fetchone()
        rh = compute_row_hash(prev, row, cols)
        cx.execute(
            f"UPDATE {table} SET prev_hash = ?, row_hash = ? WHERE id = ?",
            (prev, rh, i),
        )
        prev = rh
    cx.commit()


def _connect(path: Path) -> sqlite3.Connection:
    cx = sqlite3.connect(path)
    cx.row_factory = sqlite3.Row
    return cx


def _by_table(path: Path) -> dict:
    return {r.table: r for r in verify_agent_chain(path)}


def test_valid_chain_ok(tmp_path: Path) -> None:
    db = tmp_path / "agent.db"
    cx = _connect(db)
    _create_tables(cx, list(_CHAINED_TABLES))
    for table in _CHAINED_TABLES:
        _insert_chained(cx, table, 3)
    cx.close()
    results = _by_table(db)
    assert all(r.ok for r in results.values())
    assert all(r.rows == 3 and r.head_hash for r in results.values())
    assert all(r.chained and r.status == "ok" for r in results.values())


def test_missing_database_not_ok_and_not_created(tmp_path: Path) -> None:
    db = tmp_path / "missing" / "agent.db"
    results = verify_agent_chain(db)
    assert [r.table for r in results] == list(_CHAINED_TABLES)
    assert all(not r.ok and r.status == "failed" for r in results)
    assert not db.exists()

    db2 = tmp_path / "agent.db"
    assert all(not r.ok for r in verify_agent_chain(db2))
    assert not db2.exists()


def test_missing_table_not_ok(tmp_path: Path) -> None:
    db = tmp_path / "agent.db"
    cx = _connect(db)
    _create_tables(cx, ["chat_messages"])
    _insert_chained(cx, "chat_messages", 2)
    cx.close()
    results = _by_table(db)
    assert results["chat_messages"].ok
    assert not results["agent_traces"].ok
    assert not results["pending_approvals"].ok


def test_table_without_hash_columns_reported_not_chained(tmp_path: Path) -> None:
    db = tmp_path / "agent.db"
    cx = _connect(db)
    cx.execute("CREATE TABLE chat_messages (id INTEGER PRIMARY KEY, session_id TEXT)")
    cx.execute("INSERT INTO chat_messages (id, session_id) VALUES (1, 's'), (2, 's')")
    cx.commit()
    cx.close()
    results = _by_table(db)
    result = results["chat_messages"]
    assert result.chained is False
    assert result.status == "not_chained"
    assert result.ok
    assert result.rows == 2
    assert result.head_hash is None
    assert result.to_dict()["status"] == "not_chained"
    assert result.to_dict()["chained"] is False
    # Tables that are absent still fail.
    assert results["agent_traces"].status == "failed"
    assert results["agent_traces"].chained


def test_table_with_one_hash_column_not_ok(tmp_path: Path) -> None:
    db = tmp_path / "agent.db"
    cx = _connect(db)
    cx.execute("CREATE TABLE chat_messages (id INTEGER PRIMARY KEY, row_hash TEXT)")
    cx.commit()
    cx.close()
    result = _by_table(db)["chat_messages"]
    assert result.chained
    assert not result.ok
    assert result.status == "failed"


def test_row_with_missing_hash_not_ok(tmp_path: Path) -> None:
    db = tmp_path / "agent.db"
    cx = _connect(db)
    _create_tables(cx, list(_CHAINED_TABLES))
    for table in _CHAINED_TABLES:
        _insert_chained(cx, table, 3)
    cx.execute("UPDATE chat_messages SET row_hash = NULL WHERE id = 2")
    cx.commit()
    cx.close()
    result = _by_table(db)["chat_messages"]
    assert not result.ok
    assert result.first_divergent_id == 2
    assert result.chained
    assert result.status == "failed"


def test_unhashed_rows_not_skipped(tmp_path: Path) -> None:
    db = tmp_path / "agent.db"
    cx = _connect(db)
    _create_tables(cx, ["chat_messages"])
    _insert_chained(cx, "chat_messages", 2, hash_rows=False)
    cx.close()
    result = _by_table(db)["chat_messages"]
    assert not result.ok
    assert result.first_divergent_id == 1


def test_tampered_row_not_ok(tmp_path: Path) -> None:
    db = tmp_path / "agent.db"
    cx = _connect(db)
    _create_tables(cx, list(_CHAINED_TABLES))
    for table in _CHAINED_TABLES:
        _insert_chained(cx, table, 3)
    cx.execute("UPDATE agent_traces SET kind = 'changed' WHERE id = 2")
    cx.commit()
    cx.close()
    result = _by_table(db)["agent_traces"]
    assert not result.ok
    assert result.first_divergent_id == 2


def test_database_opened_read_only(tmp_path: Path) -> None:
    db = tmp_path / "agent.db"
    cx = _connect(db)
    _create_tables(cx, list(_CHAINED_TABLES))
    cx.close()
    before = db.read_bytes()
    verify_agent_chain(db)
    assert db.read_bytes() == before
    assert not (tmp_path / "agent.db-journal").exists()
