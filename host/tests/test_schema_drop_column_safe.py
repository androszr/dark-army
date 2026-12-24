"""Every table the daemon creates can drop its last column on any SQLite.

SQLite before 3.5x drops a table's *last* column by walking backwards from the
column's name to the nearest comma and cutting from there to the `)`. When a
`--` comment holding a comma sits just above that column, the walk stops
inside the comment, the comment swallows the `)`, and `ALTER TABLE … DROP
COLUMN` fails with "incomplete input". The newer SQLite on a developer's Mac
parses it fine, so only CI (Python's bundled, older SQLite) saw it — Release
0.8.0 went red on `card_messages.delivery` that way. The older-file tests
across the suite fake an old `board.db` with exactly that DROP, so this
check reads every `CREATE TABLE` in the daemon's source and refuses the shape
on every SQLite, whichever version runs the suite.
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

DAEMON = Path(__file__).resolve().parents[1] / "dark_army_daemon"
#: The remote board's tables: Postgres runs them, never SQLite.
_POSTGRES = {"offsite.py"}
_CREATE = re.compile(
    r"CREATE TABLE(?: IF NOT EXISTS)? (\w+)\s*\(.*?\n\s*\);?", re.S)


def _line_before(sql: str, index: int) -> str:
    return sql[sql.rfind("\n", 0, index) + 1:index]


def _old_sqlite_cut_lands_in_a_comment(sql: str, last: str) -> bool:
    """Replay older SQLite's backward walk for the last column `last`."""
    hits = [m for m in re.finditer(
        r'(?<![\w"])"?' + re.escape(last) + r'"?\s', sql)
        if "--" not in _line_before(sql, m.start())]
    assert hits, f"cannot find column {last!r} in {sql!r}"
    i = hits[-1].start()
    while sql[i] != ",":
        i -= 1
    return "--" in _line_before(sql, i) or "/*" in sql[i:hits[-1].start()]


def _tables():
    for path in sorted(DAEMON.rglob("*.py")):
        if path.name in _POSTGRES:
            continue
        for match in _CREATE.finditer(path.read_text(encoding="utf-8")):
            yield path.name, match.group(1), match.group(0)


def test_the_scan_finds_the_daemon_schemas():
    names = {table for _, table, _ in _tables()}
    assert {"cards", "card_messages", "card_runs", "turns"} <= names


def test_no_table_breaks_drop_column_on_older_sqlite():
    bad = []
    for filename, table, create in _tables():
        conn = sqlite3.connect(":memory:")
        try:
            conn.executescript(create)
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
            sql = conn.execute(
                "SELECT sql FROM sqlite_master WHERE name = ?",
                (table,)).fetchone()[0]
        finally:
            conn.close()
        if len(cols) > 1 and _old_sqlite_cut_lands_in_a_comment(sql, cols[-1]):
            bad.append(f"{filename}: {table}.{cols[-1]}")
    assert not bad, (
        "a comment holding a comma sits just above a table's last column; "
        "older SQLite's DROP COLUMN cuts inside it. Move the comment above "
        "the CREATE TABLE: " + ", ".join(bad))


def test_the_replay_catches_the_release_0_8_0_shape():
    sql = ("CREATE TABLE t (\n    a TEXT,\n    -- words, with a comma\n"
           "    b TEXT\n)")
    assert _old_sqlite_cut_lands_in_a_comment(sql, "b")
    assert not _old_sqlite_cut_lands_in_a_comment(
        "CREATE TABLE t (\n    a TEXT,\n    b TEXT\n)", "b")
