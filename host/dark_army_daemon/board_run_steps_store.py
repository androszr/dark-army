"""The steps a card's build run reported, in board.db
(`plans/2026-12-19-card-run-path-marks.md`, `card_run_steps.py`).

One table, `card_run_steps`. `BoardStore` owns the connection and the lock;
this mixin adds the table and its verbs, `board_line_notes_store`'s shape. No
`cards` column and nothing in `_WRITABLE`, `SINGLE_WRITER`, `REVISED_COLUMNS`
or `ApiServer._BOARD_FIELDS`: a build without the table ignores it. Rows hold
enums and small integers only (`card_run_steps.clean`), keep the newest
`MAX_ROWS_PER_CARD` per card and go with their card at the three deletion
sites in `board.py`; `connect()` drops what has no card.
"""
from __future__ import annotations

import time

from . import card_run_steps

SCHEMA = """
CREATE TABLE IF NOT EXISTS card_run_steps (
 card_id TEXT NOT NULL, session_id TEXT NOT NULL DEFAULT '',
 ts REAL NOT NULL, step TEXT NOT NULL, verdict TEXT NOT NULL DEFAULT '',
 round INTEGER NOT NULL DEFAULT 0, cause TEXT NOT NULL DEFAULT '',
 reason TEXT NOT NULL DEFAULT '', repairs INTEGER, gate_attempts INTEGER
);
CREATE INDEX IF NOT EXISTS card_run_steps_by_card
 ON card_run_steps(card_id, ts);
"""

_COLUMNS = ("ts, session_id, step, verdict, round, cause, reason, repairs, "
            "gate_attempts")


class RunStepsStoreMixin:
    def _connect_run_steps(self) -> None:
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.execute(
                "DELETE FROM card_run_steps WHERE card_id NOT IN "
                "(SELECT id FROM cards)")
            self._conn.commit()

    def record_run_step(self, card_id: str, session_id: str,
                        fields: dict) -> tuple:
        """Keep one report (already `card_run_steps.clean`ed) for the card:
        `(row, "")`, or `(None, "no such card")` with nothing written. The
        card is then trimmed to its newest `MAX_ROWS_PER_CARD` in the same
        transaction."""
        card_id = str(card_id)
        with self._lock:
            if self._conn.execute("SELECT 1 FROM cards WHERE id = ?",
                                  (card_id,)).fetchone() is None:
                return None, "no such card"
            now = time.time()
            with self._conn:
                self._conn.execute(
                    "INSERT INTO card_run_steps(card_id, session_id, ts, step,"
                    " verdict, round, cause, reason, repairs, gate_attempts)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (card_id, str(session_id or ""), now, fields["step"],
                     fields.get("verdict") or "", int(fields.get("round") or 0),
                     fields.get("cause") or "", fields.get("reason") or "",
                     fields.get("repairs"), fields.get("gate_attempts")))
                self._conn.execute(
                    "DELETE FROM card_run_steps WHERE card_id = ? AND rowid"
                    " NOT IN (SELECT rowid FROM card_run_steps WHERE"
                    " card_id = ? ORDER BY ts DESC, rowid DESC LIMIT ?)",
                    (card_id, card_id, card_run_steps.MAX_ROWS_PER_CARD))
        return {"card_id": card_id, "session_id": str(session_id or ""),
                "ts": now, **{k: fields.get(k) for k in (
                    "step", "verdict", "round", "cause", "reason", "repairs",
                    "gate_attempts")}}, ""

    def run_steps_for(self, card_id: str) -> list:
        """The card's reports, oldest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT " + _COLUMNS + " FROM card_run_steps WHERE card_id = ?"
                " ORDER BY ts, rowid", (str(card_id),)).fetchall()
        return [dict(r) for r in rows]

    def latest_run_steps(self, card_ids) -> dict:
        """`{card_id: its newest report}`, with the session that sent it."""
        ids = [str(i) for i in card_ids or () if i][:200]
        if not ids:
            return {}
        marks = ",".join("?" * len(ids))
        with self._lock:
            rows = self._conn.execute(
                "SELECT card_id, " + _COLUMNS + " FROM card_run_steps WHERE"
                f" card_id IN ({marks}) ORDER BY ts, rowid", ids).fetchall()
        return {str(r["card_id"]): dict(r) for r in rows}

    def run_step_counts(self) -> dict:
        """`{card_id: how many reports}`, one `GROUP BY` for a whole frame."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT card_id, COUNT(*) FROM card_run_steps"
                " GROUP BY card_id").fetchall()
        return {str(r[0]): int(r[1]) for r in rows}
