"""How a board too big for one check-in reaches the iPhone.

The phone refuses a frame past a fixed size, and installed builds cannot be
told a bigger one, so a long board is made to fit here: empty fields go
first, waiting Prep and Backlog cards become short rows (everything the list
draws, none of the long text), finished cards make room (the phone fetches
those by the `done` read), and only then are open cards left out, counted
per project so the phone can say so and ask for them (`open_cards`).

A waiting card carries no face of the agent that might take it (the phone
draws the area's usual lead), and each card's rows are prepared once
(`Prepared`), so a check-in on which the board did not change touches none.

Pure: no I/O and no clock. Every dict handed out is new or, once prepared,
never changed; the state is shared by every phone.
`docs/transport-contract.md`, *A board too big for one check-in*.
"""
from __future__ import annotations

import json
import marshal

# What the phone's `BoardCard` decoder reads for an absent key, where that is
# not "" or nil (`ios/BobPhone/Models.swift`). A field equal to its default
# need not travel. Fields the phone reads with `maybe` are never listed: a
# false or a zero there means something an absent key does not.
# `test_phone_big_board.py` holds this table to the Swift source.
DEFAULTS = {
    **dict.fromkeys((
        "thread_count", "outcome_revision", "run_step_count",
        "review_merge_place", "start_asked_at", "plan_approved_at",
        "created_at", "done_at", "revision", "parallel_limit"), 0),
    **dict.fromkeys((
        "manual_check_due", "review_running", "merge_offered",
        "review_merge_offered", "review_merge_running", "merge_fix_running",
        "needs_you", "prompt_truncated", "summary_truncated", "done_preview",
        "goal_on", "goal_merging"), False),
    "run_active": True,
    "work_active": True,
    "outcome_status": "unaccepted",
    "crew": {},
    "dependencies": [],
    "dependents": [],
}
# Never dropped, whatever they hold.
ALWAYS = frozenset({"id", "title", "project", "column_name", "outcome_status",
                    # Published only beside a sentence; the phone's default
                    # for it is a word, not "".
                    "decision_send_word"})
# The daemon's own bookkeeping, which no phone build reads.
UNREAD = frozenset({
    "position", "updated_at", "dispatched_at", "session_ended_at",
    "decision_session_id", "manual_session_id", "worktree_path",
    "crew_trail", "finding_key", "run_account", "attachments", "isolation",
    "author_name", "merge_stop_mark", "batch_id", "decision_answer_by",
    "decision_delivery", "decision_mark", "epic_pinned", "evidence_path",
    "filed_by", "goal_card_limit", "goal_id", "loop_renewed_until",
    "route_step", "step_model", "unblocks_line", "worktree_note",
})
# Likewise on an epic row.
EPIC_UNREAD = frozenset({"made_by"})
# A mark the phone reads as true when it is absent, but only beside the words
# it belongs to: with no words, a false one says nothing.
_BESIDE = {"decision_due": "decision_question", "no_work_due": "no_work_note"}

# What a short row leaves out. A drop list on purpose: a rare field with a
# real value survives. `dependencies` must never join it: the phone writes a
# card's waits back from that list, so a trimmed one would delete them.
# `run_active` / `work_active` read true when absent, which is safe only
# because a short row has no session (`stays_whole`).
SHORT_DROPS = frozenset({
    "prompt", "summary", "summary_truncated", "workflow", "agent_trail",
    "crew", "dependents", "dependents_line", "dependency_line", "blocked_by",
    "issue", "run_figures", "run_health", "work_record", "account_line",
    "refine_session_id", "run_active", "work_active", "author",
})

# Any of these on an open card means somebody or something is on it.
_ASKS = ("needs_you", "decision_due", "manual_check_due", "start_ask_id")
_BUSY = _ASKS + ("queue_state", "no_work_due", "session_id", "link_state",
                 "refine_state", "dispatch_error", "kind", "batch")
# Open cards leave in steps of this many, so a check-in a few bytes longer or
# shorter does not move the set that is left out, and the phone does not
# fetch it again.
LEAVE_STEP = 25


def _same(value, default) -> bool:
    return value == default and isinstance(value, bool) == isinstance(
        default, bool)


def lean(card: dict) -> dict:
    """`card` without what the phone would read the same if it were absent."""
    out = {}
    for key, value in card.items():
        if key not in ALWAYS:
            if key in UNREAD or value is None or value == "":
                continue
            if key in DEFAULTS and _same(value, DEFAULTS[key]):
                continue
            if value is False and key in _BESIDE and not card.get(_BESIDE[key]):
                continue
        elif key == "outcome_status" and value == DEFAULTS[key]:
            continue
        out[key] = value
    return out


def short(card: dict, shared_limit=None) -> dict:
    """A waiting card as the list needs it. An empty prompt beside
    `prompt_truncated` is how the phone knows the row is short.
    `shared_limit` is the board's own agent limit: a card with the same one
    need not repeat it."""
    out = {k: v for k, v in lean(card).items() if k not in SHORT_DROPS}
    # What it waits for is named on the list itself.
    if card.get("dependency_line") and any(
            isinstance(d, dict) and not d.get("met")
            for d in card.get("dependencies") or ()):
        out["dependency_line"] = card["dependency_line"]
    if out.get("parallel_limit") == shared_limit:
        out.pop("parallel_limit", None)
    out["prompt_truncated"] = True
    return out


def stays_whole(card: dict) -> bool:
    """A card that is running, in line, or waiting on a person: never
    shortened and never left out."""
    column = card.get("column_name")
    if card.get("review_running") or card.get("review_merge_running") \
            or card.get("merge_fix_running") or card.get("review_merge_place") \
            or card.get("merge_spot"):
        return True
    if column == "done":
        # Its own old session or kind is no reason to keep a finished card;
        # a merge under way or a person waited on is.
        return card.get("merge_state") not in (None, "", "merged") or any(
            card.get(key) for key in _ASKS)
    return column not in ("prep", "backlog") or any(
        card.get(key) for key in _BUSY)


def _age(card: dict, field: str) -> float:
    try:
        return float(card.get(field) or card.get("created_at") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def size(value) -> int:
    """How many bytes `value` adds to the picture's JSON embedded in a JSON
    string: the compact length plus one for each quote and backslash."""
    text = json.dumps(value, separators=(",", ":"))
    return len(text) + text.count('"') + text.count("\\")


class _Entry:
    """One card, prepared. `plain` is the card as a board that fits sends it,
    `row` as one that does not. Nothing here is changed once handed out."""

    __slots__ = ("key", "shared", "source", "whole", "plain", "_row",
                 "_sizes", "digests")

    def __init__(self, source, plain, whole, shared, key):
        self.source, self.plain, self.whole = source, plain, whole
        self.shared, self.key = shared, key
        self._row = None
        self._sizes: dict[bool, int] = {}
        self.digests: dict[bool, tuple] = {}

    @property
    def row(self):
        if self._row is None:
            card = self.plain
            if not isinstance(card, dict):
                self._row = card
            elif self.whole or card.get("column_name") == "done":
                self._row = lean(card)
            else:
                self._row = short(card, self.shared)
        return self._row

    def bytes(self, fitted: bool) -> int:
        out = self._sizes.get(fitted)
        if out is None:
            out = self._sizes[fitted] = size(self.row if fitted
                                             else self.plain)
        return out


def prepare(card, shared_limit=None, key=None) -> _Entry:
    """One card's entry: the only per-card work there is."""
    if not isinstance(card, dict):
        return _Entry(card, card, True, shared_limit, key)
    whole = stays_whole(card)
    plain = card
    if not whole and "lead_face" in card:
        plain = {k: v for k, v in card.items() if k != "lead_face"}
    return _Entry(card, plain, whole, shared_limit, key)


def _key(card):
    """What says a card is the one already prepared. Not `==`: `True`, `1`
    and `1.0` are equal in Python and different in JSON."""
    try:
        return marshal.dumps(card, 2)
    except ValueError:
        return None


class Prepared:
    """One board variant kept between boards, replaced each time, so memory
    is bounded by one board."""

    def __init__(self):
        self._source = None
        self._entries: list = []
        self._cards: dict = {}
        self._sent: dict = {}

    def entries(self, board: dict) -> list:
        """The entries of `board`'s cards, in order. The same board object is
        answered without touching a card; on a new one a card with an
        unchanged key reuses its entry."""
        if board is self._source:
            return self._entries
        shared = board.get("parallel_limit")
        entries, cards = [], {}
        for card in board["cards"]:
            cid = card.get("id") if isinstance(card, dict) else None
            if not isinstance(cid, str):
                entries.append(prepare(card, shared))
                continue
            key = _key(card)
            entry = self._cards.get(cid)
            if entry is None or key is None or entry.key != key \
                    or entry.shared != shared:
                entry = prepare(card, shared, key)
            entries.append(entry)
            cards[cid] = entry
        self._source, self._entries, self._cards = board, entries, cards
        self._sent = {}
        return entries

    def digests(self, card, digest):
        """`digest(card)`, remembered where `card` is a dict this board handed
        out; computed afresh for any other."""
        if not self._sent:
            for entry in self._entries:
                self._sent[id(entry.plain)] = (entry, False)
                if entry._row is not None:
                    self._sent[id(entry._row)] = (entry, True)
        found = self._sent.get(id(card))
        if found is not None:
            entry, fitted = found
            if card is (entry._row if fitted else entry.plain):
                out = entry.digests.get(fitted)
                if out is None:
                    out = entry.digests[fitted] = digest(card)
                return out
        return digest(card)

    def forget_sent(self) -> None:
        """Rows are built as they are first needed, so the map of what was
        handed out is made again after a fit."""
        self._sent = {}


def _epics(board: dict) -> dict:
    epics = board.get("epics")
    if not isinstance(epics, list) or not any(
            isinstance(e, dict) and EPIC_UNREAD & e.keys() for e in epics):
        return board
    return dict(board, epics=[
        {k: v for k, v in e.items() if k not in EPIC_UNREAD}
        if isinstance(e, dict) else e for e in epics])


def fit(picture: dict, limit: int, measure,
        held: Prepared | None = None) -> tuple[dict, list[dict], int]:
    """`(picture, left_out, withheld)`: the picture made to fit `limit` as
    `measure` counts it, the open cards that did not fit (as rows, in board
    order) and how many cards are missing in all, finished ones included.

    A waiting card's `lead_face` and an epic's `made_by` are left out of every
    picture. A picture that fits and holds neither is returned as it is. One
    still over with nothing left to give is returned too: `relay.seal_frame`
    refuses it and the phone is told why. `held` keeps the prepared cards
    between calls."""
    board = picture.get("board")
    if not isinstance(board, dict):
        return picture, [], 0
    slim = _epics(board)
    cards = board.get("cards")
    if not isinstance(cards, list) or not cards:
        if slim is not board:
            picture = dict(picture, board=slim)
        return picture, [], 0
    held = held if held is not None else Prepared()
    entries = held.entries(board)
    held.forget_sent()
    # Everything but the cards; each card then adds its size and a comma.
    rest = measure(dict(picture, board=dict(slim, cards=[])))
    commas = len(entries) - 1
    if rest + commas + sum(e.bytes(False) for e in entries) <= limit:
        plain = [e.plain for e in entries]
        if slim is board and all(p is c for p, c in zip(plain, cards)):
            return picture, [], 0
        return dict(picture, board=dict(slim, cards=plain)), [], 0
    done, prep, backlog = [], [], []
    tiers = {"done": done, "prep": prep, "backlog": backlog}
    for entry in entries:
        if not entry.whole:
            tiers[entry.source.get("column_name")].append(entry)

    def rebuilt(gone: set[int]) -> dict:
        return dict(picture, board=dict(slim, cards=[
            e.row for e in entries if id(e) not in gone]))

    over = rest + commas + sum(e.bytes(True) for e in entries) - limit
    gone: set[int] = set()
    done.sort(key=lambda e: _age(e.source, "done_at"))
    for entry in done:
        if over <= 0:
            break
        # A row's own JSON; its string quotes stand in for the separator.
        over -= entry.bytes(True) + 2
        gone.add(id(entry))
    waiting = (sorted(prep, key=lambda e: _age(e.source, "updated_at"))
               + sorted(backlog, key=lambda e: _age(e.source, "updated_at")))
    leaving: set[int] = set()
    for entry in waiting:
        if over <= 0 and len(leaving) % LEAVE_STEP == 0:
            break
        over -= entry.bytes(True) + 2
        leaving.add(id(entry))
    gone |= leaving
    left_out = [e.row for e in entries if id(e) in leaving]
    return rebuilt(gone), left_out, len(gone)


def _is_short(card) -> bool:
    return isinstance(card, dict) and bool(card.get("prompt_truncated")) \
        and not card.get("prompt")


def step(cards) -> str:
    """How far a fitted board had to give way: `short` once any row is one."""
    return "short" if any(map(_is_short, cards or ())) else "whole"


def places(cards, sent, left_out) -> list[int]:
    """For each left-out row, how many of the `sent` cards stand before it in
    `cards`, the board's own order: where the phone puts it back."""
    here = {c.get("id") for c in sent if isinstance(c, dict)}
    gone = {row.get("id") for row in left_out}
    out, before = [], 0
    for card in cards:
        cid = card.get("id") if isinstance(card, dict) else None
        if cid in gone:
            out.append(before)
        elif cid in here:
            before += 1
    return out


# What a reader that has no way to ask for the rest is told.
SHORTENED_NOTE = ("Cards marked \"shortened\" have their prompt, summary and "
                  "some details left out to fit. They are not empty: the "
                  "whole card is on the Mac.")


def say_shortened(board: dict) -> dict:
    """`board` with its short rows marked in words a model reads, for the
    paired bot. The phone knows them by shape and is sent no mark."""
    cards = board.get("cards")
    if not isinstance(cards, list) or step(cards) != "short":
        return board
    return dict(board, shortened_note=SHORTENED_NOTE, cards=[
        dict(c, shortened=True) if _is_short(c) else c for c in cards])


def tally(rows: list[dict]) -> dict[str, dict[str, int]]:
    """How many cards are left out, by project and column."""
    out: dict[str, dict[str, int]] = {}
    for row in rows:
        one = out.setdefault(str(row.get("project") or ""), {})
        column = str(row.get("column_name") or "")
        one[column] = one.get(column, 0) + 1
    return out
