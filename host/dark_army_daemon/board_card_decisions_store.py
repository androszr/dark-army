"""The decisions a card's plan recorded, in board.db
(`plans/2026-12-06-decision-records-revisit-if.md`).

One table, `card_decisions`: the question a planning interview asked, the
options, the one chosen, who chose it (`person` or `assumed`), the plan's date
and one line of why. `BoardStore` owns the connection and the lock; this mixin
adds the table and its verbs, `board_run_steps_store`'s shape. No `cards`
column and nothing in `_WRITABLE`, `SINGLE_WRITER`, `REVISED_COLUMNS` or
`ApiServer._BOARD_FIELDS`: a build without the table ignores it, and a
surface that could write it could put words in the person's mouth about a
choice they never made.

`seed_card_decisions` is the only writer — the plan attach's seam
(`BobDaemon._seed_from_plan`) calls it — and it **replaces** the card's
`source = 'plan'` rows in one transaction, so planning a card again leaves one
set, not two. The `source` column leaves room for a second named writer later.
The name is `card_decisions` on purpose: `decision_store.py` is the phone's
answered-ask history in another database.
"""
from __future__ import annotations

import json
import time
import uuid

#: Dark Army's record of somebody's words, `MAX_CLOSE_NOTE_CHARS`' argument:
#: clamped, never refused.
MAX_CARD_DECISIONS = 12
MAX_DECISION_QUESTION_CHARS = 400
MAX_DECISION_OPTIONS = 6
MAX_DECISION_OPTION_CHARS = 120
MAX_DECISION_CHOSEN_CHARS = 200
MAX_DECISION_WHY_CHARS = 300

#: `person` or `assumed`; anything else reads as `assumed`.
DECIDED_BY = ("person", "assumed")

# No comment inside the column list: `card_runs`' SQLite-3.45 reason.
SCHEMA = """
CREATE TABLE IF NOT EXISTS card_decisions (
    id TEXT PRIMARY KEY, card_id TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    question TEXT NOT NULL DEFAULT '', options TEXT NOT NULL DEFAULT '',
    chosen TEXT NOT NULL DEFAULT '', decided_by TEXT NOT NULL DEFAULT '',
    why TEXT NOT NULL DEFAULT '', decided_on TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'plan', plan_path TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL, reopened_at REAL DEFAULT NULL
);
CREATE INDEX IF NOT EXISTS decisions_by_card
    ON card_decisions(card_id, position);
"""


def _clamp(text, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit]


def clean_record(record: dict) -> dict:
    """One record, clamped and normalised; `{}` when it names no question."""
    record = record or {}
    question = _clamp(record.get("question"), MAX_DECISION_QUESTION_CHARS)
    if not question:
        return {}
    options = [o for o in (_clamp(o, MAX_DECISION_OPTION_CHARS)
                           for o in (record.get("options") or [])) if o]
    by = str(record.get("by") or record.get("decided_by") or "").strip().lower()
    return {
        "question": question,
        "options": options[:MAX_DECISION_OPTIONS],
        "chosen": _clamp(record.get("chosen"), MAX_DECISION_CHOSEN_CHARS),
        "by": by if by in DECIDED_BY else "assumed",
        "why": _clamp(record.get("why"), MAX_DECISION_WHY_CHARS),
        "decided_on": _clamp(record.get("decided_on"), 10),
    }


def _public(row) -> dict:
    row = dict(row)
    try:
        options = json.loads(row.get("options") or "[]")
    except (TypeError, ValueError):
        options = []
    if not isinstance(options, list):
        options = []
    reopened_at = row.get("reopened_at")
    return {
        "id": row["id"], "position": int(row.get("position") or 0),
        "question": row.get("question") or "",
        "options": [str(o) for o in options],
        "chosen": row.get("chosen") or "",
        "decided_by": row.get("decided_by") or "assumed",
        "why": row.get("why") or "",
        "decided_on": row.get("decided_on") or "",
        "source": row.get("source") or "plan",
        "reopened": reopened_at is not None,
        "reopened_at": reopened_at,
    }


class CardDecisionsStoreMixin:
    def _connect_card_decisions(self) -> None:
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.execute(
                "DELETE FROM card_decisions WHERE card_id NOT IN "
                "(SELECT id FROM cards)")
            self._conn.commit()

    def seed_card_decisions(self, card_id: str, records, plan_path: str) -> tuple:
        """Replace the card's plan records with `records` (as
        `board_workflow.parse_interview_record` reads them): `(count, "")`, or
        `(None, words)` with nothing written for a card that is missing. One
        transaction — the delete and the inserts land together or not at all.
        An empty list clears the card's plan records. Never steps `revision`:
        Dark Army's bookkeeping, not a person's edit."""
        card_id = str(card_id)
        cleaned = [r for r in (clean_record(r) for r in (records or [])) if r]
        cleaned = cleaned[:MAX_CARD_DECISIONS]
        with self._lock:
            if self._conn.execute("SELECT 1 FROM cards WHERE id = ?",
                                  (card_id,)).fetchone() is None:
                return None, "no such card"
            now = time.time()
            with self._conn:
                self._conn.execute(
                    "DELETE FROM card_decisions WHERE card_id = ?"
                    " AND source = 'plan'", (card_id,))
                for position, r in enumerate(cleaned):
                    self._conn.execute(
                        "INSERT INTO card_decisions(id, card_id, position,"
                        " question, options, chosen, decided_by, why,"
                        " decided_on, source, plan_path, created_at)"
                        " VALUES (?,?,?,?,?,?,?,?,?,'plan',?,?)",
                        (uuid.uuid4().hex, card_id, position, r["question"],
                         json.dumps(r["options"]), r["chosen"], r["by"],
                         r["why"], r["decided_on"], str(plan_path or ""), now))
        return len(cleaned), ""

    def card_decisions(self, card_id: str) -> list:
        """The card's decisions in the order the plan wrote them, each with
        `options` as a list and `reopened` as a bool."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM card_decisions WHERE card_id = ?"
                " ORDER BY position, created_at, rowid",
                (str(card_id),)).fetchall()
        return [_public(r) for r in rows]

    #: What a refused reopen says, in words both clients draw verbatim.
    REOPEN_CARD_REFUSAL = ("only a card waiting in Prep or Backlog, not "
                           "queued, can have a decision reopened")
    REOPEN_DONE_REFUSAL = "that decision is already reopened"

    def reopen_card_decision(self, card_id: str, decision_id: str) -> tuple:
        """A person reopens one recorded decision: `(card_or_None, detail)`.

        One transaction under the lock, the guard in the WHERE (the board's
        single-writer shape): the card must be in Prep or Backlog, not queued
        (a queued Prep card with a plan would still be started by the drain),
        with no live run and no refinement in flight, and the decision must be
        the card's own and not yet reopened. It then sets `reopened_at`,
        moves a Backlog card to Prep and **clears the card's plan** (`plan_path`
        and its approval pair), so the next Refine is admitted by
        `refine_guard` and `attach_plan` exactly as they are today. That makes
        this the second named writer of `plan_path`, **clear only**; it can
        never set one. `revision` steps: this is a person's change. The
        decision rows stay (the reopened one marked) until the next attach
        replaces the card's `source = 'plan'` rows. Deletes nothing else, so
        the WHERE is the whole re-check.
        """
        card_id, decision_id = str(card_id), str(decision_id)
        with self._lock:
            card = self.get(card_id)
            if card is None:
                return None, "no such card"
            row = self._conn.execute(
                "SELECT reopened_at FROM card_decisions WHERE id = ?"
                " AND card_id = ?", (decision_id, card_id)).fetchone()
            if row is None:
                return None, "no such decision on that card"
            if row["reopened_at"] is not None:
                return None, self.REOPEN_DONE_REFUSAL
            now = time.time()
            with self._conn:
                cur = self._conn.execute(
                    "UPDATE cards SET column_name = 'prep', plan_path = '',"
                    " plan_approved = '', plan_approved_at = NULL,"
                    " updated_at = ?, revision = revision + 1"
                    " WHERE id = ? AND column_name IN ('prep', 'backlog')"
                    " AND queue_state != 'queued'"
                    " AND link_state NOT IN ('dispatching', 'live')"
                    " AND refine_state NOT IN ('dispatching', 'live')",
                    (now, card_id))
                if cur.rowcount == 0:
                    return None, self.REOPEN_CARD_REFUSAL
                self._conn.execute(
                    "UPDATE card_decisions SET reopened_at = ?"
                    " WHERE id = ? AND card_id = ? AND reopened_at IS NULL",
                    (now, decision_id, card_id))
        return self.get(card_id), "reopened"

    def reopened_decisions(self, card_id: str) -> list:
        """The card's reopened decisions, for the next Refine's prompt."""
        return [d for d in self.card_decisions(card_id) if d["reopened"]]
