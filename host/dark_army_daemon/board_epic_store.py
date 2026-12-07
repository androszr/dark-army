"""Epics: the one table and its verbs in board.db (`docs/epics.md`).

BoardStore owns the connection and the lock; this mixin adds the `epics`
table and the verbs on it, plus the single writers of the three `cards`
columns `epic_id`, `epic_rank` and `epic_pinned`.

**Who may write what.** A person's placement (`create_epic` with cards,
`rename_epic`, `delete_epic`, `set_card_epic`) pins the cards it touches;
the helper's placement is `apply_epic_regroup` alone, and the pinned guard
rides **each UPDATE's own WHERE**, so a card a person placed while the model
was thinking is never moved by the answer.
"""
from __future__ import annotations

import secrets
import time
from typing import Optional

from .dispatch import normalise_root

SCHEMA = """
CREATE TABLE IF NOT EXISTS epics (
 id TEXT PRIMARY KEY,
 root TEXT NOT NULL DEFAULT '',
 project TEXT NOT NULL DEFAULT '',
 title TEXT NOT NULL DEFAULT '',
 made_by TEXT NOT NULL DEFAULT '',
 created_at REAL NOT NULL DEFAULT 0,
 updated_at REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS epics_root ON epics(root);
"""

MAX_EPIC_TITLE_CHARS = 60
MAX_EPICS_PER_ROOT = 24

#: The columns a helper's regroup may place a card in; In progress and Done
#: are one session's and history.
_GROUPABLE = ("prep", "backlog")


def _clean_title(title) -> str:
    return " ".join(str(title or "").split())[:MAX_EPIC_TITLE_CHARS]


class EpicStoreMixin:
    def _connect_epics(self):
        self._conn.executescript(SCHEMA)

    # --- reads -----------------------------------------------------------

    def epics(self, root: str = "") -> list:
        """Every epic, oldest first; one root's when `root` is named."""
        with self._lock:
            if root:
                rows = self._conn.execute(
                    "SELECT * FROM epics WHERE root=? ORDER BY created_at, rowid",
                    (normalise_root(root),)).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM epics ORDER BY created_at, rowid").fetchall()
        return [dict(r) for r in rows]

    def get_epic(self, epic_id: str) -> Optional[dict]:
        if not epic_id:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM epics WHERE id=?", (str(epic_id),)).fetchone()
        return dict(row) if row is not None else None

    def epic_members(self, epic_id: str) -> list:
        """The epic's cards ordered by their rank (unranked last), then the
        board's own order."""
        if not epic_id:
            return []
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM cards WHERE epic_id=?", (str(epic_id),)).fetchall()
        cards = [self._row(r) for r in rows]

        def key(c):
            try:
                rank = int(c.get("epic_rank") or 0)
            except (TypeError, ValueError):
                rank = 0
            return (rank if rank > 0 else 10 ** 6,
                    float(c.get("position") or 0), str(c.get("created_at") or ""))

        cards.sort(key=key)
        return cards

    # --- person verbs ----------------------------------------------------

    def create_epic(self, root: str, project: str, title: str, by: str = "person",
                    card_ids=()) -> tuple:
        """`(epic_or_None, detail)`. With `card_ids` the cards are pinned
        into the new epic (same root only, Done refused)."""
        root = normalise_root(root or "")
        title = _clean_title(title)
        if not root:
            return None, "an epic needs a project"
        if not title:
            return None, "an epic needs a name"
        by = "person" if by != "daemon" else "daemon"
        ids = [str(i) for i in (card_ids or ()) if i]
        with self._lock:
            count = self._conn.execute(
                "SELECT COUNT(*) FROM epics WHERE root=?", (root,)).fetchone()[0]
            if count >= MAX_EPICS_PER_ROOT:
                return None, (f"a project holds at most {MAX_EPICS_PER_ROOT} "
                              "epics - delete one first")
            for cid in ids:
                row = self._conn.execute(
                    "SELECT root, column_name FROM cards WHERE id=?",
                    (cid,)).fetchone()
                if row is None:
                    return None, "no such card"
                if normalise_root(row["root"] or "") != root:
                    return None, "that card belongs to another project"
                if row["column_name"] == "done":
                    return None, "a finished card cannot join an epic"
            now = time.time()
            ident = secrets.token_hex(8)
            with self._conn:
                self._conn.execute(
                    "INSERT INTO epics(id, root, project, title, made_by,"
                    " created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                    (ident, root, str(project or ""), title, by, now, now))
                for n, cid in enumerate(ids, start=1):
                    self._conn.execute(
                        "UPDATE cards SET epic_id=?, epic_rank=?, epic_pinned='1'"
                        " WHERE id=?", (ident, str(n), cid))
        return self.get_epic(ident), "ok"

    def rename_epic(self, epic_id: str, title: str) -> tuple:
        title = _clean_title(title)
        if not title:
            return None, "an epic needs a name"
        with self._lock:
            with self._conn:
                cur = self._conn.execute(
                    "UPDATE epics SET title=?, made_by='person', updated_at=?"
                    " WHERE id=?", (title, time.time(), str(epic_id)))
            if cur.rowcount != 1:
                return None, "no such epic"
        return self.get_epic(epic_id), "ok"

    def delete_epic(self, epic_id: str) -> tuple:
        """Delete the row; its members become loose **and pinned** - the
        person took them out, so the helper must not regroup them back."""
        with self._lock:
            with self._conn:
                self._conn.execute(
                    "UPDATE cards SET epic_id='', epic_rank='', epic_pinned='1'"
                    " WHERE epic_id=?", (str(epic_id),))
                cur = self._conn.execute(
                    "DELETE FROM epics WHERE id=?", (str(epic_id),))
        if cur.rowcount != 1:
            return False, "no such epic"
        return True, "ok"

    def set_card_epic(self, card_id: str, epic_id: str, *, by: str = "person",
                      before: str = "") -> tuple:
        """The single writer of a card's epic placement. `(card_or_None,
        detail)`. `epic_id=''` takes the card out (still pinned). Inserts
        before `before` (or last) and renumbers that epic's ranks 1..n."""
        if by != "person":
            return None, "only a person places a card here"
        with self._lock:
            card = self._conn.execute(
                "SELECT * FROM cards WHERE id=?", (str(card_id),)).fetchone()
            if card is None:
                return None, "no such card"
            if card["column_name"] == "done":
                return None, "a finished card cannot join an epic"
            old = str(card["epic_id"] or "")
            epic_id = str(epic_id or "")
            if epic_id:
                epic = self._conn.execute(
                    "SELECT * FROM epics WHERE id=?", (epic_id,)).fetchone()
                if epic is None:
                    return None, "no such epic"
                if normalise_root(epic["root"] or "") != normalise_root(
                        card["root"] or ""):
                    return None, "that epic belongs to another project"
            with self._conn:
                if not epic_id:
                    self._conn.execute(
                        "UPDATE cards SET epic_id='', epic_rank='',"
                        " epic_pinned='1' WHERE id=?", (str(card_id),))
                else:
                    ordered = self._ordered_ids(epic_id, exclude=str(card_id))
                    at = len(ordered)
                    if before and before in ordered:
                        at = ordered.index(before)
                    ordered.insert(at, str(card_id))
                    self._conn.execute(
                        "UPDATE cards SET epic_id=?, epic_pinned='1' WHERE id=?",
                        (epic_id, str(card_id)))
                    self._renumber(epic_id, ordered)
                if old and old != epic_id:
                    self._renumber(old, self._ordered_ids(old))
        return self.get(card_id), "ok"

    # --- the helper's one writer ----------------------------------------

    def apply_epic_regroup(self, root: str, project: str, plan: list,
                           considered_ids) -> dict:
        """Apply a validated regroup in one transaction.

        `plan` is `[{"epic": existing_id or "", "title": str, "cards":
        [card ids in order]}]`. Every card UPDATE carries `epic_pinned=''`,
        `batch_id=''` and a Prep / Backlog column in its own WHERE. Writes no
        `revision`, `column_name`, `position` or `dispatch_error`. Returns
        counts."""
        root = normalise_root(root or "")
        made = moved = freed = 0
        now = time.time()
        proposed = set()
        with self._lock:
            with self._conn:
                existing = {r["id"]: dict(r) for r in self._conn.execute(
                    "SELECT * FROM epics WHERE root=?", (root,)).fetchall()}
                total = len(existing)
                for group in plan or []:
                    ids = [str(i) for i in group.get("cards") or []]
                    title = _clean_title(group.get("title"))
                    eid = str(group.get("epic") or "")
                    if eid and eid not in existing:
                        eid = ""
                    if not eid:
                        if total >= MAX_EPICS_PER_ROOT or not title:
                            continue
                        eid = secrets.token_hex(8)
                        self._conn.execute(
                            "INSERT INTO epics(id, root, project, title, made_by,"
                            " created_at, updated_at) VALUES (?,?,?,?,'daemon',?,?)",
                            (eid, root, str(project or ""), title, now, now))
                        existing[eid] = {"id": eid, "made_by": "daemon"}
                        total += 1
                        made += 1
                    elif title:
                        self._conn.execute(
                            "UPDATE epics SET title=?, updated_at=? WHERE id=?"
                            " AND made_by='daemon' AND title<>?",
                            (title, now, eid, title))
                    for n, cid in enumerate(ids, start=1):
                        proposed.add(cid)
                        cur = self._conn.execute(
                            "UPDATE cards SET epic_id=?, epic_rank=? WHERE id=?"
                            " AND epic_pinned='' AND batch_id=''"
                            " AND column_name IN ('prep','backlog')"
                            " AND (epic_id<>? OR epic_rank<>?)",
                            (eid, str(n), cid, eid, str(n)))
                        moved += cur.rowcount
                for cid in considered_ids or ():
                    if str(cid) in proposed:
                        continue
                    cur = self._conn.execute(
                        "UPDATE cards SET epic_id='', epic_rank='' WHERE id=?"
                        " AND epic_pinned='' AND batch_id=''"
                        " AND column_name IN ('prep','backlog') AND epic_id<>''",
                        (str(cid),))
                    freed += cur.rowcount
                self._conn.execute(
                    "DELETE FROM epics WHERE root=? AND made_by='daemon' AND"
                    " NOT EXISTS (SELECT 1 FROM cards WHERE cards.epic_id = epics.id)",
                    (root,))
                left = self._conn.execute(
                    "SELECT COUNT(*) FROM epics WHERE root=?", (root,)).fetchone()[0]
        return {"made": made, "moved": moved, "freed": freed, "epics": left}

    # --- helpers (callers hold the lock) ---------------------------------

    def _ordered_ids(self, epic_id: str, exclude: str = "") -> list:
        rows = self._conn.execute(
            "SELECT id, epic_rank, position FROM cards WHERE epic_id=?",
            (epic_id,)).fetchall()

        def key(r):
            try:
                rank = int(r["epic_rank"] or 0)
            except (TypeError, ValueError):
                rank = 0
            return (rank if rank > 0 else 10 ** 6, float(r["position"] or 0))

        return [r["id"] for r in sorted(rows, key=key) if r["id"] != exclude]

    def _renumber(self, epic_id: str, ordered: list) -> None:
        for n, cid in enumerate(ordered, start=1):
            self._conn.execute(
                "UPDATE cards SET epic_rank=? WHERE id=? AND epic_id=?",
                (str(n), cid, epic_id))


__all__ = ["EpicStoreMixin", "MAX_EPIC_TITLE_CHARS", "MAX_EPICS_PER_ROOT"]
