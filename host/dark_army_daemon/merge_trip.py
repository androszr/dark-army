"""The merge-conflict trip: a project whose merges keep stopping pauses its
own automatic starts until a person presses Resume.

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

A trips table is `{root: entry}` and is **replaced, never mutated**: every
function here returns a new dict and leaves its argument alone, because the
executor reads the table the loop wrote.

An entry reads `{"results": [{"card", "state", "at"}], "tripped_at": float,
"cards": [card id], "resumed_at": float}`; `tripped_at > 0` is the pause.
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

#: The sentence a held card shows. It must not begin with the plan gate's two
#: refusals (`PLAN_GATE_REFUSAL`, `PLAN_CHANGED_REFUSAL`), which both clients
#: match by prefix.
QUEUE_REASON = (
    "Queued — paused: merges in this project keep stopping ({bad} of the "
    "last {window}). Press Resume on the board to let Dark Army start it, "
    "or press Start yourself.")


#: More finished cards than this waiting to merge, and the project starts
#: nothing by itself: another finished card would only join the line.
WAITING_MOST = 4
WAITING_REASON = (
    "Queued — paused: {n} finished cards are waiting to merge. Dark Army "
    "starts it when {most} or fewer wait, or press Start yourself.")
LANDING_REASON = (
    "Queued — paused for a few minutes: a finished card is being tested for "
    "its merge. Dark Army starts it after that, or press Start yourself.")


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


def note(trips, root: str, card_id: str, state: str, now: float):
    """`(new_trips, tripped)` after one merge attempt reached `state`.

    A state outside `COUNTED_STATES`, an empty root or card, and a root that
    is already tripped all leave the table as it was."""
    table = dict(trips) if isinstance(trips, dict) else {}
    if state not in COUNTED_STATES or not root or not card_id:
        return table, False
    entry = table.get(root)
    if _tripped_at(entry) > 0:
        return table, False
    rows = [r for r in _results(entry) if r.get("card") != card_id]
    rows.append({"card": str(card_id), "state": state, "at": float(now)})
    rows = rows[-WINDOW:]
    fresh = {"results": rows, "tripped_at": 0.0, "cards": [],
             "resumed_at": float((entry or {}).get("resumed_at") or 0)
             if isinstance(entry, dict) else 0.0}
    bad = [r for r in rows if r.get("state") in BAD_STATES]
    tripped = len(bad) >= TRIP_AT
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
                   "resumed_at": float(now)}
    return table, before


def queue_reason(entry) -> str:
    return QUEUE_REASON.format(bad=bad_count(entry), window=WINDOW)


def line(entry, titles=None) -> str:
    """The sentence both clients draw verbatim, naming the cards whose merges
    stopped by title (`titles` maps card id to title)."""
    titles = titles if isinstance(titles, dict) else {}
    names = []
    for cid in (entry.get("cards") if isinstance(entry, dict) else None) or []:
        names.append(str(titles.get(cid) or "a deleted card"))
    head = ("Automatic starts are paused: %d of the last %d merges stopped"
            % (bad_count(entry), WINDOW))
    if names:
        head += " (" + ", ".join(names) + ")"
    return head + ". Press Resume to let them carry on."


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
            "cards": cards, "resumed_at": resumed_at}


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
    "held", "bad_count", "trip_state", "note", "resume", "queue_reason",
    "line", "to_json", "load",
]
