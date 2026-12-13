"""Notes waiting for a card's next run, in board.db
(`docs/card-worktrees.md`, *Notes on changed lines*).

One table, `card_line_notes`. `BoardStore` owns the connection and the lock;
this mixin adds the table and its verbs, `board_steering_store`'s shape. No
`cards` column and nothing in `_WRITABLE`, `SINGLE_WRITER`, `REVISED_COLUMNS` or
`ApiServer._BOARD_FIELDS`: a build without the table ignores it. The words sit
here only while they wait, are never on a snapshot, and go with their card at
the three deletion sites in `board.py`; `connect()` drops what is older than
`WAITING_DAYS` and what has no card.
"""
from __future__ import annotations

import secrets
import time
from typing import Optional

from . import card_line_notes

SCHEMA = """
CREATE TABLE IF NOT EXISTS card_line_notes (
 id TEXT PRIMARY KEY, card_id TEXT NOT NULL, path TEXT NOT NULL,
 side TEXT NOT NULL DEFAULT 'new', line INTEGER NOT NULL,
 tip TEXT NOT NULL DEFAULT '', text TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS card_line_notes_by_card
 ON card_line_notes(card_id, created_at);
"""


class LineNotesStoreMixin:
    def _connect_line_notes(self) -> None:
        with self._lock:
            self._conn.executescript(SCHEMA)
            cutoff = time.time() - card_line_notes.WAITING_DAYS * 86400
            self._conn.execute(
                "DELETE FROM card_line_notes WHERE created_at < ?", (cutoff,))
            self._conn.execute(
                "DELETE FROM card_line_notes WHERE card_id NOT IN "
                "(SELECT id FROM cards)")
            self._conn.commit()

    def line_notes_queue(self, card_id: str, notes: list) -> tuple:
        """Hold `notes` (already `card_line_notes.clean`ed) for the card's next
        run: `(count, "")`, or `(0, refusal)` with nothing written."""
        card_id = str(card_id)
        with self._lock:
            if self._conn.execute("SELECT 1 FROM cards WHERE id = ?",
                                  (card_id,)).fetchone() is None:
                return 0, "no such card"
            have = self._conn.execute(
                "SELECT COUNT(*) FROM card_line_notes WHERE card_id = ?",
                (card_id,)).fetchone()[0]
            if have + len(notes) > card_line_notes.MAX_WAITING:
                return 0, card_line_notes.WAITING_FULL_REFUSAL
            now = time.time()
            with self._conn:
                for i, n in enumerate(notes):
                    # A tiny step keeps the press's own order under one clock.
                    self._conn.execute(
                        "INSERT INTO card_line_notes(id, card_id, path, side,"
                        " line, tip, text, created_at) VALUES (?,?,?,?,?,?,?,?)",
                        (secrets.token_hex(8), card_id, n["path"], n["side"],
                         int(n["line"]), str(n.get("tip") or ""), n["text"],
                         now + i * 1e-6))
        return len(notes), ""

    def line_notes_waiting(self, card_id: str) -> list:
        """The card's waiting notes, oldest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM card_line_notes WHERE card_id = ?"
                " ORDER BY created_at, rowid", (str(card_id),)).fetchall()
        return [dict(r) for r in rows]

    def line_notes_delivered(self, card_id: str, ids: Optional[list]) -> int:
        """Delete exactly these ids, for this card; returns how many went."""
        ids = [str(i) for i in (ids or [])]
        if not ids:
            return 0
        removed = 0
        with self._lock:
            with self._conn:
                for i in ids:
                    cur = self._conn.execute(
                        "DELETE FROM card_line_notes WHERE id = ? AND"
                        " card_id = ?", (i, str(card_id)))
                    removed += cur.rowcount
        return removed
