"""The merge-conflict trip: a project whose merges keep stopping pauses its
own automatic starts until a person presses Resume, or until the cards that
stopped have all landed and stops are rare again.

The rule is pure and has no I/O beyond `load` / `to_json`; the daemon's
`daemon_merge_trip.MergeTripMixin` holds the state, the seam
(`_auto_start_hold`) and the verb. The contract is `docs/card-worktrees.md`,
*Merges that keep stopping pause a project's automatic starts*.

**What counts.** Only `merged`, `conflict` and `checks_failed` are a verdict on
whether the code lands; `blocked` is a refusal that says nothing about two
runs writing the same files, so it neither counts nor takes a place. A card
has **one place** in the window: its newer result replaces its older one, so
"3 of 5" means three different cards and a card that merged after a conflict
heals its own bad place.

**While paused** results are still recorded, and `landed` names the cause cards
whose merge Dark Army has made since (`landed_here`). The pause ends by itself
only when every card in `cards` is in `landed` **and** fewer than `TRIP_AT` of
the window are stops (`healed`); the results are then kept.

A trips table is `{root: entry}` and is **replaced, never mutated**: every
function here returns a new dict and leaves its argument alone, because the
executor reads the table the loop wrote.

An entry reads `{"results": [{"card", "state", "at"}], "tripped_at": float,
"cards": [card id], "landed": [card id], "resumed_at": float}`;
`tripped_at > 0` is the pause.
Card ids and roots only, never a title.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger("dark-army.merge-trip")

#: The window: the last this-many attempts that reached a verdict.
WINDOW = 5
#: The trip: this many bad results inside the window.
TRIP_AT = 3
#: The two stored states a bad result carries.
BAD_STATES = ("conflict", "checks_failed")
#: The three states that take a place in the window.
COUNTED_STATES = BAD_STATES + ("merged",)
#: Roots kept in the file; the least recently active are dropped first.
MAX_ROOTS = 64

RESUME_NO_ROOT_REFUSAL = "name the project to resume"
RESUME_NOT_TRIPPED_REFUSAL = "This project's automatic starts are not paused."

#: How the note of a landing Dark Army made itself begins
#: (`merges.MERGED_NOTE`, `fast_track.NOTE_LANDED`).
LANDED_PREFIX = "Merged into "

#: How the note of a change Dark Army took back begins
#: (`fast_track.NOTE_TAKEN_BACK`).
TAKEN_BACK_PREFIX = "Taken back on "

#: The sentence a held card shows. It must not begin with the plan gate's two
#: refusals (`PLAN_GATE_REFUSAL`, `PLAN_CHANGED_REFUSAL`), which both clients
#: match by prefix.
QUEUE_REASON = (
    "Queued — paused since {stopped} of the last {window} merges in this "
    "project stopped. Dark Army starts it by itself once those cards have "
    "merged and fewer than {trip} of the last {window} merges are stops, or "
    "press Resume on the board, or press Start yourself.")


#: More finished cards than this waiting to merge, and the project starts
#: nothing by itself: another finished card would only join the line.
WAITING_MOST = 4
WAITING_REASON = (
    "Queued — paused: {n} finished cards are waiting to merge. Dark Army "
    "starts it when {most} or fewer wait, or press Start yourself.")
#: The feature flag that brings back the pause for the whole of a merge.
PAUSE_WHOLE_FLAG = "pause-starts-whole-merge"
#: The gap between two sets of a merge's tests still counts as testing.
BETWEEN_SUITES_SECONDS = 60

#: How all three sentences of a merge's pause begin (`finished_hold` finds them).
LANDING_OPENING = "Queued — paused while a finished card"
_TESTS_REASON = (
    LANDING_OPENING + "'s {} tests run for its merge. Dark Army starts it "
    "when they end, or press Start yourself.")
_SUITE_REASONS = {"host": _TESTS_REASON.format("main"),
                  "panel": _TESTS_REASON.format("Mac app")}
#: Said when the tests under way are unknown, or with the switch on.
LANDING_REASON = (
    LANDING_OPENING + " is tested for its merge. Dark Army starts it when "
    "that ends, or press Start yourself.")


def tests_seen(before, found: str, now: float) -> tuple:
    """`(kind, at)` after one look found `found` (`suite_line.merge_run`):
    main, Mac app and unreadable runs are held as seen now; nothing found
    keeps the last one for `BETWEEN_SUITES_SECONDS`; iPhone tests end it."""
    if found in ("host", "panel", "unknown"):
        return found, now
    if not found and before[0] and now - before[1] < BETWEEN_SUITES_SECONDS:
        return before
    return "", 0.0


def landing_reason(kind: str, whole: bool) -> str:
    """What a start waits for while a merge is under way, or `""`. `whole`
    is the switch: every merge under way holds, tests or none."""
    if kind in _SUITE_REASONS:
        return _SUITE_REASONS[kind]
    return LANDING_REASON if kind == "unknown" or whole else ""


def _results(entry) -> list:
    rows = entry.get("results") if isinstance(entry, dict) else None
    return [dict(r) for r in rows if isinstance(r, dict)] \
        if isinstance(rows, list) else []


def _tripped_at(entry) -> float:
    try:
        return float(entry.get("tripped_at") or 0) \
            if isinstance(entry, dict) else 0.0
    except (TypeError, ValueError):
        return 0.0


def held(trips, root: str) -> bool:
    """True while the root's automatic starts are paused."""
    if not isinstance(trips, dict) or not root:
        return False
    return _tripped_at(trips.get(root)) > 0


def bad_count(entry) -> int:
    return sum(1 for r in _results(entry) if r.get("state") in BAD_STATES)


def trip_state(entry) -> str:
    """`conflict`, `checks_failed` or `mixed`: what the bad results say."""
    states = {r.get("state") for r in _results(entry)
              if r.get("state") in BAD_STATES}
    if len(states) == 1:
        return next(iter(states))
    return "mixed"


def _ids(entry, key: str) -> list:
    raw = entry.get(key) if isinstance(entry, dict) else None
    return [c for c in raw if isinstance(c, str)] \
        if isinstance(raw, list) else []


def note(trips, root: str, card_id: str, state: str, now: float):
    """`(new_trips, tripped)` after one merge attempt reached `state`.

    A state outside `COUNTED_STATES` and an empty root or card leave the table
    as it was. A paused root records the result and stays paused, `tripped`
    False."""
    table = dict(trips) if isinstance(trips, dict) else {}
    if state not in COUNTED_STATES or not root or not card_id:
        return table, False
    entry = table.get(root)
    rows = [r for r in _results(entry) if r.get("card") != card_id]
    rows.append({"card": str(card_id), "state": state, "at": float(now)})
    rows = rows[-WINDOW:]
    paused = _tripped_at(entry) > 0
    fresh = {"results": rows, "tripped_at": _tripped_at(entry),
             "cards": _ids(entry, "cards") if paused else [],
             "landed": _ids(entry, "landed") if paused else [],
             "resumed_at": float((entry or {}).get("resumed_at") or 0)
             if isinstance(entry, dict) else 0.0}
    bad = [r for r in rows if r.get("state") in BAD_STATES]
    tripped = not paused and len(bad) >= TRIP_AT
    if tripped:
        fresh["tripped_at"] = float(now)
        fresh["cards"] = [r["card"] for r in bad]
    table.pop(root, None)          # most recently active last
    table[root] = fresh
    while len(table) > MAX_ROOTS:
        # Drop the least recently active root that is not paused; a pause is
        # the one thing the file must not forget.
        victim = next((k for k, v in table.items()
                       if _tripped_at(v) <= 0), None)
        if victim is None:
            victim = next(iter(table))
        del table[victim]
    return table, tripped


def landed_here(card) -> bool:
    """True for a card whose branch Dark Army itself merged. `merged` alone is
    also written for a branch with nothing to merge and for a change taken
    back, so the note is read too."""
    return isinstance(card, dict) \
        and str(card.get("merge_state") or "") == "merged" \
        and str(card.get("merge_note") or "").startswith(LANDED_PREFIX)


def saw_landed(trips, root: str, card_ids):
    """The table after Dark Army landed `card_ids`: for a paused root, the
    ones among its causes join `landed` and their own place in the window, if
    they still have one, reads `merged`. No place is added."""
    table = dict(trips) if isinstance(trips, dict) else {}
    entry = table.get(root)
    if _tripped_at(entry) <= 0:
        return table
    causes = _ids(entry, "cards")
    found = [c for c in card_ids or () if c in causes]
    if not found:
        return table
    landed = _ids(entry, "landed")
    rows = _results(entry)
    for r in rows:
        if r.get("card") in found:
            r["state"] = "merged"
    table[root] = dict(entry, results=rows, landed=landed + [
        c for c in dict.fromkeys(found) if c not in landed])
    return table


def taken_back(card) -> bool:
    """True for a card whose note says its change was taken off the main line.
    Not the opposite of `landed_here`: a landed card that stops again on a
    second pass stays counted."""
    return isinstance(card, dict) \
        and str(card.get("merge_note") or "").startswith(TAKEN_BACK_PREFIX)


def took_back(trips, root: str, card_ids):
    """The table with `card_ids` out of a paused root's `landed`: a change
    taken back no longer counts towards ending the pause. The window is left
    as it is."""
    table = dict(trips) if isinstance(trips, dict) else {}
    entry = table.get(root)
    if _tripped_at(entry) <= 0:
        return table
    landed = _ids(entry, "landed")
    kept = [c for c in landed if c not in set(card_ids or ())]
    if len(kept) != len(landed):
        table[root] = dict(entry, landed=kept)
    return table


def healed(entry) -> bool:
    """True when a pause's cause is gone: every card that caused it has landed
    and fewer than `TRIP_AT` of the window are stops. At least `TRIP_AT`
    causes, so a damaged, empty `cards` never passes as an empty "all"."""
    if _tripped_at(entry) <= 0:
        return False
    causes = set(_ids(entry, "cards"))
    return (len(causes) >= TRIP_AT
            and causes <= set(_ids(entry, "landed"))
            and bad_count(entry) < TRIP_AT)


def end_if_healed(trips, root: str, now: float):
    """`(new_trips, entry_or_None)`: a healed pause ended, with the entry as
    it stood; the results are kept."""
    table = dict(trips) if isinstance(trips, dict) else {}
    entry = table.get(root)
    if not healed(entry):
        return table, None
    table[root] = {"results": _results(entry), "tripped_at": 0.0, "cards": [],
                   "landed": [], "resumed_at": float(now)}
    return table, dict(entry)


def resume(trips, root: str, now: float):
    """`(new_trips, entry_or_None)`: the entry as it stood when it was
    paused (for the diary), or None when the root was not paused. The window
    starts afresh."""
    table = dict(trips) if isinstance(trips, dict) else {}
    entry = table.get(root)
    if _tripped_at(entry) <= 0:
        return table, None
    before = dict(entry)
    table[root] = {"results": [], "tripped_at": 0.0, "cards": [],
                   "landed": [], "resumed_at": float(now)}
    return table, before


def _stopped_at_trip(entry) -> int:
    """How many stops started the pause, which stays true while the window
    moves on."""
    return len(_ids(entry, "cards")) or TRIP_AT


def queue_reason(entry) -> str:
    return QUEUE_REASON.format(stopped=_stopped_at_trip(entry), window=WINDOW,
                               trip=TRIP_AT)


def line(entry, titles=None, by_hand=()) -> str:
    """The sentence both clients draw verbatim: the cards whose merges stopped
    by title, and what the pause still waits for.

    `titles` maps card id to title for the cards the board holds, so an id
    missing from it is a deleted card; `None` means unknown, never deleted.
    `by_hand` names the cards reading merged that Dark Army did not merge."""
    known = isinstance(titles, dict)
    causes = _ids(entry, "cards")

    def name(cid) -> str:
        if known and cid in titles:
            return str(titles[cid] or "an untitled card")
        return "a deleted card" if known else "a card"

    head = ("Automatic starts are paused since %d of the last %d merges "
            "stopped" % (_stopped_at_trip(entry), WINDOW))
    if causes and known:
        head += " (" + ", ".join(name(c) for c in causes) + ")"
    head += "."
    press = " Press Resume to let them carry on now."
    if not causes:
        return head + press
    landed = set(_ids(entry, "landed"))
    waiting = [c for c in causes if c not in landed]
    if known and any(c not in titles for c in waiting):
        return head + (" A deleted card can no longer merge, so they resume "
                       "only when you press Resume.")
    hand = [c for c in waiting if c in set(by_hand or ())]
    if hand:
        return head + (" Dark Army did not merge %s itself, so they resume "
                       "only when you press Resume."
                       % ", ".join(name(c) for c in hand))
    if not waiting:
        return head + (" Those cards have merged, but %d of the last %d merges "
                       "are stops. They resume by themselves once fewer than "
                       "%d are." % (bad_count(entry), WINDOW, TRIP_AT)) + press
    if len(waiting) < len(causes):
        start = (" Still to merge: %s. Once that is done"
                 % ", ".join(name(c) for c in waiting))
    else:
        start = " Once those cards have merged"
    return head + start + (" and fewer than %d of the last %d merges are "
                           "stops, they resume by themselves."
                           % (TRIP_AT, WINDOW)) + press


def to_json(trips) -> dict:
    roots = {}
    for root, entry in (trips or {}).items():
        if not isinstance(root, str) or not root or not isinstance(entry, dict):
            continue
        roots[root] = {
            "results": _results(entry),
            "tripped_at": _tripped_at(entry),
            "cards": [str(c) for c in entry.get("cards") or []
                      if isinstance(c, str)],
            "landed": _ids(entry, "landed"),
            "resumed_at": _tripped_at({"tripped_at": entry.get("resumed_at")}),
        }
    return {"schema": 1, "roots": roots}


def _read_entry(raw) -> Optional[dict]:
    if not isinstance(raw, dict):
        return None
    rows = []
    for r in raw.get("results") or []:
        if not isinstance(r, dict):
            continue
        card, state = r.get("card"), r.get("state")
        if not isinstance(card, str) or not card \
                or state not in COUNTED_STATES:
            continue
        try:
            at = float(r.get("at") or 0)
        except (TypeError, ValueError):
            at = 0.0
        rows.append({"card": card, "state": state, "at": at})
    try:
        tripped_at = float(raw.get("tripped_at") or 0)
        resumed_at = float(raw.get("resumed_at") or 0)
    except (TypeError, ValueError):
        return None
    cards = raw.get("cards")
    cards = [c for c in cards if isinstance(c, str)] \
        if isinstance(cards, list) else []
    return {"results": rows[-WINDOW:], "tripped_at": tripped_at,
            "cards": cards, "landed": _ids(raw, "landed"),
            "resumed_at": resumed_at}


def load(path) -> dict:
    """The table off disk: `{}` for a missing, damaged or non-dict file; an
    entry that does not read is skipped and an unknown key is ignored."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    roots = data.get("roots") if isinstance(data, dict) else None
    if not isinstance(roots, dict):
        return {}
    out = {}
    for root, raw in roots.items():
        entry = _read_entry(raw)
        if isinstance(root, str) and root and entry is not None:
            out[root] = entry
    while len(out) > MAX_ROOTS:
        del out[next(iter(out))]
    return out


__all__ = [
    "WINDOW", "TRIP_AT", "BAD_STATES", "COUNTED_STATES", "MAX_ROOTS",
    "RESUME_NO_ROOT_REFUSAL", "RESUME_NOT_TRIPPED_REFUSAL", "QUEUE_REASON",
    "LANDED_PREFIX", "TAKEN_BACK_PREFIX", "taken_back", "took_back", "held",
    "bad_count", "trip_state", "note",
    "landed_here", "saw_landed", "healed", "end_if_healed", "resume",
    "queue_reason", "line", "to_json", "load",
]
