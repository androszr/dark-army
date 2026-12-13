"""The GitHub-issue ledger in board.db (`docs/agent-issues.md`).

One table, `card_issues`, keyed on the card. `BoardStore` owns the connection
and the lock; this mixin adds the table and the single-writer verbs on it.

`card_runs`' rule applies: **a record a surface could write proves nothing.**
No `cards` column, nothing in `_WRITABLE` or `ApiServer._BOARD_FIELDS`; only
the daemon's own verbs below move a row. Every text column is
`NOT NULL DEFAULT ''`, so an older-shaped table (a column short) still reads.
The rows go with their card at the three deletion sites in `board.py` and are
swept for orphans in `connect()`.
"""
from __future__ import annotations

import time
from typing import Optional

from . import issue_report

SCHEMA = """
CREATE TABLE IF NOT EXISTS card_issues (
 card_id TEXT PRIMARY KEY, state TEXT NOT NULL DEFAULT '',
 severity TEXT NOT NULL DEFAULT '', labels TEXT NOT NULL DEFAULT '',
 from_card TEXT NOT NULL DEFAULT '', from_run_at TEXT NOT NULL DEFAULT '',
 from_session TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '',
 number TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
 created_at REAL NOT NULL DEFAULT 0, updated_at REAL NOT NULL DEFAULT 0
);
"""
#: After the columns are made good: an older-shaped table may lack the
#: columns this names.
INDEX = ("CREATE INDEX IF NOT EXISTS card_issues_by_run "
         "ON card_issues(from_card, from_run_at)")

#: `state`'s closed vocabulary. `held` waits for a person; `opening` is a press
#: in flight; the other three are results.
STATES = ("held", "opening", "opened", "duplicate", "failed")
RESULT_STATES = ("opened", "duplicate", "failed", "held")
RESTART_NOTE = ("Dark Army restarted while opening this — check GitHub "
                "before pressing again")

_TEXT_COLUMNS = ("state", "severity", "labels", "from_card", "from_run_at",
                 "from_session", "url", "number", "note")


class IssueStoreMixin:
    def _connect_issues(self) -> None:
        with self._lock:
            self._conn.executescript(SCHEMA)
            have = {r["name"] for r in self._conn.execute(
                "PRAGMA table_info(card_issues)").fetchall()}
            for col in _TEXT_COLUMNS:
                if col not in have:
                    self._conn.execute(
                        "ALTER TABLE card_issues ADD COLUMN %s TEXT NOT NULL "
                        "DEFAULT ''" % col)
            for col in ("created_at", "updated_at"):
                if col not in have:
                    self._conn.execute(
                        "ALTER TABLE card_issues ADD COLUMN %s REAL NOT NULL "
                        "DEFAULT 0" % col)
            self._conn.execute(INDEX)
            # A restart in the middle of a press: the issue may or may not
            # exist on GitHub, and the card must not claim either.
            self._conn.execute(
                "UPDATE card_issues SET state='failed', note=?, updated_at=? "
                "WHERE state='opening'", (RESTART_NOTE, time.time()))
            self._conn.execute(
                "DELETE FROM card_issues WHERE card_id NOT IN "
                "(SELECT id FROM cards)")
            self._conn.commit()

    def create_issue_row(self, card_id: str, severity: str = "",
                         labels=(), from_card: str = "",
                         from_run_at: str = "", from_session: str = "") -> bool:
        now = time.time()
        with self._lock:
            with self._conn:
                cur = self._conn.execute(
                    "INSERT OR IGNORE INTO card_issues(card_id, state, severity,"
                    " labels, from_card, from_run_at, from_session, created_at,"
                    " updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    (str(card_id), "held", str(severity or ""),
                     ",".join(str(x) for x in labels or ()),
                     str(from_card or ""), str(from_run_at or ""),
                     str(from_session or ""), now, now))
        return cur.rowcount == 1

    def claim_issue(self, card_id: str) -> bool:
        """`held` or `failed` becomes `opening`. False means somebody else has
        it (opening) or it is done (opened, duplicate), or there is no row."""
        with self._lock:
            with self._conn:
                cur = self._conn.execute(
                    "UPDATE card_issues SET state='opening', updated_at=? "
                    "WHERE card_id=? AND state IN ('held','failed')",
                    (time.time(), str(card_id)))
        return cur.rowcount == 1

    def record_issue(self, card_id: str, state: str, url: str = "",
                     number="", note: str = "") -> bool:
        """The result of a press, written only while the row is `opening`."""
        if state not in RESULT_STATES:
            return False
        with self._lock:
            with self._conn:
                cur = self._conn.execute(
                    "UPDATE card_issues SET state=?, url=?, number=?, note=?,"
                    " updated_at=? WHERE card_id=? AND state='opening'",
                    (state, str(url or ""),
                     str(number if number not in (None, 0) else ""),
                     str(note or "")[:issue_report.MAX_NOTE_CHARS],
                     time.time(), str(card_id)))
        return cur.rowcount == 1

    def issue_row(self, card_id: str) -> Optional[dict]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM card_issues WHERE card_id=?",
                (str(card_id),)).fetchone()
        return dict(row) if row else None

    def issue_card_ids(self) -> set:
        with self._lock:
            return {r[0] for r in self._conn.execute(
                "SELECT card_id FROM card_issues").fetchall()}

    def issues_from_run(self, from_card: str, from_run_at: str,
                        from_session: str = "") -> int:
        """Reports one run has filed. A run bound to a card is that card and
        its `dispatched_at`; one with no card is its session id."""
        with self._lock:
            if from_card:
                row = self._conn.execute(
                    "SELECT COUNT(*) FROM card_issues WHERE from_card=? AND "
                    "from_run_at=?", (str(from_card), str(from_run_at))).fetchone()
            else:
                row = self._conn.execute(
                    "SELECT COUNT(*) FROM card_issues WHERE from_card='' AND "
                    "from_session=?", (str(from_session),)).fetchone()
        return int(row[0])

    def issue_heads(self) -> dict:
        """`{card_id: {state, url, number, labels, line, from_card}}`, one
        locked read per frame. The words come from `issue_report.line_for`."""
        with self._lock:
            rows = self._conn.execute("SELECT * FROM card_issues").fetchall()
        out = {}
        for r in rows:
            row = dict(r)
            number = str(row.get("number") or "")
            n = int(number) if number.isdigit() else 0
            state = str(row.get("state") or "")
            out[row["card_id"]] = {
                "state": state,
                "url": str(row.get("url") or ""),
                "number": n,
                "labels": [x for x in str(row.get("labels") or "").split(",") if x],
                "line": issue_report.line_for(state, n, row.get("note") or ""),
                "from_card": str(row.get("from_card") or ""),
            }
        return out
