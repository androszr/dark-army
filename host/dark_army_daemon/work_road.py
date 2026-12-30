"""Where a project's work waits, stage by stage (`docs/fleet-map-contract.md`,
*The road*). Pure: every reading comes in as a value, nothing here does I/O.

The one place that decides which stage is slowest. Both apps draw the title,
the line and the counts verbatim and never work them out again.
"""

from __future__ import annotations

import math
import re
import statistics

from . import deploys, merges

#: Cards listed per stage. The count beside them is always the whole number.
ROW_CAP = 20
LINE_CAP = 160
#: Rows of the last stage: the next deploy carries more than a pile shows.
DEPLOY_ROW_CAP = 100
#: Finished cards that make a pile worth naming.
MERGE_PILE = 3
#: Hours to clear the pile, at the last day's pace, that make it slow.
MERGE_HOURS = 8
#: With nothing landed in a day there is no pace: the oldest card's wait.
MERGE_STALE_SECONDS = 4 * 3600
TEST_AHEAD = 5
TEST_WAIT_MIN = 15
READY_PILE = 3
DAY = 86400.0

#: What is left of "…, see <path>" once the path is out.
_PATH_TAIL = re.compile(r"(?:\s*[,;:—-])?(?:\s+(?:see|in|at))?\s+<path>")
#: A card's short id in a landing's subject: `Merge card/<id>`, or several
#: cards joined and landed in one commit. Only a finished card's own counts.
_SHORT_ID = re.compile(r"\b[0-9a-f]{8}\b")
#: A stopped merge's stored note lists files and git's own words, so the road
#: says these; the card screen keeps the note. Every other line is a wait.
_STOPPED = {
    "blocked": "Stopped before the merge. Open the card for the reason.",
    "conflict": "Its changes clash with main. Open the card to fix it.",
    "checks_failed": "The merge checks failed. Open the card to fix it.",
    "unsaved": "Unsaved edits on main are in its way. Open the card to fix it.",
    "folder_dirty": "Its folder holds uncommitted work. Open the card to fix it.",
}
#: A card under Building whose own commands step back for another's merge.
SLOWED = "Slowed down while another card is tested for its merge"
#: Kinds that are not built and merged: a scout writes a report, a goal plans.
_OFF_ROAD = ("scout", "goal")


def _text(value, cap: int = LINE_CAP) -> str:
    out = " ".join(str(value or "").split())
    return out if len(out) <= cap else out[:cap - 1].rstrip() + "…"


def _said(value) -> str:
    """Another part of Dark Army's own sentence, without the file it names:
    the road goes to the phone, and no path rides it."""
    return _text(_PATH_TAIL.sub("", merges.public_text(value, 1000)))


def number(value) -> float:
    """A finite number, or 0: infinity and NaN are no JSON."""
    try:
        out = float(value or 0)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return out if math.isfinite(out) else 0.0


def _stamp(value) -> float:
    return round(number(value), 0)


def on_road(card) -> bool:
    return str((card or {}).get("kind") or "") not in _OFF_ROAD


def unmerged(card) -> bool:
    """A finished card whose work sits on a card branch and not on main."""
    return (on_road(card) and card.get("column_name") == "done"
            and bool(card.get("worktree_branch"))
            and str(card.get("merge_state") or "") != "merged")


def _merge_words(card) -> str:
    card = card or {}
    return (_STOPPED.get(str(card.get("merge_state") or ""))
            or card.get("merge_line") or "Waits for Review & merge")


def row(card, since, line="") -> dict:
    return {"id": str(card.get("id") or ""), "title": _text(card.get("title"), 120),
            "since": _stamp(since), "line": _said(line)}


def landed(log_lines, done_cards, since: float) -> list:
    """The cards that reached main after `since`, newest first, as
    `(when, card)`. A card branch's merge is read from main's own log, so one
    merged by hand counts too; a card worked on straight in the project
    reached it when it was finished."""
    by_short = {str(c.get("id") or "")[:8]: c for c in done_cards}
    found: dict = {}
    for text in log_lines:
        stamp, _, subject = str(text).partition("\t")
        when = _stamp(stamp)
        for short in _SHORT_ID.findall(subject):
            card = by_short.get(short)
            # Finished again after it landed: that work is not there yet.
            if card is not None and on_road(card) and when >= since \
                    and when >= _stamp(card.get("done_at")):
                found.setdefault(card["id"], (when, card))
    for card in done_cards:
        when = _stamp(card.get("done_at"))
        if on_road(card) and not card.get("worktree_branch") and when >= since:
            found.setdefault(card["id"], (when, card))
    return sorted(found.values(), key=lambda pair: -pair[0])


def tests(runs, ahead: int, holder, root: str, now: float):
    """The shared test line as one project sees it, or None when none of its
    runs used the line in the last day. `runs` are the line's own records."""
    prefix = str(root or "").rstrip("/") + "/"
    waits = []
    for run in runs:
        if _stamp(run.get("at")) < now - DAY \
                or not (str(run.get("cwd") or "") + "/").startswith(prefix):
            continue
        # A run that gave up waited too.
        if run.get("ended") in ("own", "gave_up"):
            waits.append(max(0.0, number(run.get("wait_s"))) / 60.0)
    if not waits:
        return None
    typical = int(round(statistics.median(waits)))
    ahead = max(0, int(ahead))
    slow = ahead >= TEST_AHEAD or (ahead > 0 and typical >= TEST_WAIT_MIN)
    line = f"A run usually waits {typical} min" if typical else "Runs start at once"
    return {"ahead": ahead, "running": bool(holder),
            "typical_min": typical, "slow": slow, "line": line}


def outgoing(hit, running: bool = False) -> dict:
    """What the next deploy carries, off the Deploy group's own reading
    (`_deploy_cache`: `(read at, entry)`). Without a reading that can be
    trusted it is not known, and `note` says why: never a 0."""
    out = {"known": False, "count": 0, "other": 0, "more": 0,
           "running": bool(running), "note": "", "cards": []}
    entry = hit[1] if hit else None
    if not hit:
        out["note"] = "Not read yet"
    elif not isinstance(entry, dict):
        out["note"] = "Not a git project"
    elif entry.get("read_failed"):
        out["note"] = "Could not be read"
    elif not entry.get("branch"):
        out["note"] = "Not on a branch"
    elif not entry.get("remote"):
        page = entry.get("page")
        lead = "Public on" if entry.get("visibility") == "public" else "On"
        out["note"] = f"{lead} {page}" if page else "No remote set"
    elif entry.get("address_only"):
        out["note"] = "The page may have work this folder lacks"
    elif not entry.get("offered") and entry.get("reason") != deploys.NOTHING_REFUSAL:
        # Another branch's cards are not what a deploy of main carries.
        out["note"] = "Not on its main branch"
    else:
        cards = sorted(entry.get("cards") or (),
                       key=lambda c: _stamp(c.get("at")) or math.inf)
        out.update(known=True, count=len(cards), other=len(entry.get("other") or ()),
                   more=int(entry.get("more") or 0),
                   cards=[row(c, c.get("at")) for c in cards[:DEPLOY_ROW_CAP]])
    return out


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def headline(road: dict, *, holds_queue: bool, paused: str, oldest: float,
             now: float) -> dict:
    """`{slow, title, line}`: the one stage worth a person's look, or that
    work flows. A stage stopped by another names the one that stops it."""
    merge, queue, build = road["merge"], road["queue"], road["building"]
    waiting, hours = merge["count"], merge["hours"]
    stale = not road["main"]["landed"] and 0 < oldest < now - MERGE_STALE_SECONDS
    if waiting >= MERGE_PILE and (holds_queue or hours >= MERGE_HOURS or stale):
        line = f"{waiting} finished cards wait to reach main."
        if holds_queue and queue["count"]:
            line += " Until some land, no queued card starts by itself."
        return {"slow": "merge", "title": "Stuck at Review & merge", "line": line}
    if paused and queue["count"]:
        return {"slow": "queue", "title": "The queue is paused", "line": _said(paused)}
    line_now = road.get("tests")
    if line_now and line_now["slow"]:
        return {"slow": "tests", "title": "Slowed by tests",
                "line": (_plural(line_now["ahead"], "test run waits", "test runs wait")
                         + f" in line. {line_now['line']}.")}
    if build["limit"] and build["count"] >= build["limit"] \
            and queue["ready"] >= READY_PILE:
        return {"slow": "building", "title": "Building is full",
                "line": f"{queue['ready']} cards are ready, and every place is taken."}
    return {"slow": "", "title": "Work is flowing", "line": "Nothing is piling up."}


def compose(project: str, cards, done_cards, *, places: dict, held: str = "",
            holds_queue: bool = False, paused: str = "", log_lines=(),
            test_line=None, slowed=frozenset(), deploy=None, now: float) -> dict:
    """One project's road. `cards` are the board's own published cards,
    `done_cards` the store's finished ones, `places` its `queue_lines` entry,
    `slowed` the short ids of the cards slowed for a merge, `deploy` what
    `outgoing` answered."""
    cards = [c for c in cards if str(c.get("project") or "") == project]
    done_cards = [c for c in done_cards if str(c.get("project") or "") == project]
    said = {c.get("id"): c for c in cards}
    prep = sum(1 for c in cards if c.get("column_name") == "prep" and on_road(c))
    queued = sorted((c for c in cards if c.get("queue_state") == "queued" and on_road(c)),
                    key=lambda c: int(c.get("queue_place") or 999))
    building = sorted((c for c in cards if c.get("column_name") == "in_progress"
                       and c.get("queue_state") != "queued" and on_road(c)),
                      key=lambda c: (c.get("being_worked") is False,
                                     _stamp(c.get("dispatched_at"))))
    # An unread log says nothing: it is not a day without a landing.
    unread = log_lines is None
    reached = landed(log_lines or (), done_cards, now - DAY)
    there = {card["id"] for _when, card in reached}
    waiting = sorted((c for c in done_cards if unmerged(c) and c["id"] not in there),
                     key=lambda c: _stamp(c.get("done_at")))
    finished = sum(1 for c in done_cards if on_road(c)
                   and _stamp(c.get("done_at")) >= now - DAY)
    hours = int(round(len(waiting) * 24.0 / len(reached))) if reached else 0
    ready = sum(1 for c in queued if c.get("queue_ready"))
    road = {
        "project": project,
        "prep": prep,
        "queue": {
            "count": len(queued), "ready": ready, "held": _said(held) if queued else "",
            "cards": [row(c, c.get("queued_at"),
                          c.get("queue_wait")
                          or ("Ready to start" if c.get("queue_ready") else ""))
                      for c in queued[:ROW_CAP]]},
        "building": {
            "count": int(places.get("taken") or 0),
            "limit": int(places.get("places") or 0),
            # A line on a card nobody works on (it takes no place), or one
            # slowed while another is tested.
            "cards": [row(c, c.get("dispatched_at"),
                          "Nobody is working on it now"
                          if c.get("being_worked") is False else
                          SLOWED if str(c.get("id") or "")[:8] in slowed else "")
                      for c in building[:ROW_CAP]]},
        "merge": {
            "count": len(waiting), "hours": hours,
            "cards": [row(c, c.get("done_at"),
                          _merge_words(said.get(c["id"])))
                      for c in waiting[:ROW_CAP]]},
        "main": {
            "landed": len(reached), "finished": finished,
            "cards": [row(c, when) for when, c in reached[:ROW_CAP]],
            "deploy": deploy or outgoing(None)},
    }
    if test_line:
        road["tests"] = test_line
    oldest = _stamp(waiting[0].get("done_at")) if waiting and not unread else 0.0
    road.update(headline(road, holds_queue=holds_queue, paused=paused,
                         oldest=oldest, now=now))
    return road
