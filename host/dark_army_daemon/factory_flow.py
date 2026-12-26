"""How work flows through Dark Army: each step's wait, and the worst step.

Pure. `daemon_factory.py` gathers the inputs and keeps the hourly history. A
step that cannot be read is `available: False`, never zero, and is never the
bottleneck.

**The rule.** `load` is the waiting a step caused in the last 24 hours, in
hours. The bottleneck is the step with the most load, among the steps where
waiting is a fault, once it is past `FLOOR_HOURS` and past `ABOVE_USUAL` times
its own usual load. Ideas, planned cards and running builds are shown and are
never it: a card waits there because nobody has pressed Start, and a build is
work. Waiting for the person is shown and never it either: only the person
shortens it, and Needs you already says so.
"""

from __future__ import annotations

import json
from statistics import median
from typing import Iterable, Optional

from . import board_queue

DAY = 86_400.0
#: `(id, label)` in the order work passes through them.
STATIONS = (
    ("idea", "Ideas"),
    ("planned", "Planned"),
    ("start", "Waiting to start"),
    ("build", "Building"),
    ("tests", "Waiting for tests"),
    ("review", "Review and merge"),
    ("restart", "Waiting for a restart"),
    ("you", "Waiting for you"),
)
LABELS = dict(STATIONS)
#: The steps that can be the bottleneck.
CANDIDATES = ("start", "tests", "review", "restart")

FLOOR_HOURS = {"start": 6.0, "tests": 10.0, "review": 6.0, "restart": 6.0}
ABOVE_USUAL = 1.25
#: How long the same step stays worst before anybody is told.
SUSTAIN_SECONDS = 600.0
#: How long the same step is not told again.
AGAIN_SECONDS = 6 * 3600.0
#: Readings a usual load needs, and how much history is kept.
MIN_USUAL = 24
HISTORY_DAYS = 14
HISTORY_EVERY = 3600.0
#: Test turns a day needs before it counts towards the usual test load.
MIN_TURNS = 20


def _num(value, default: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    value = float(value)
    return value if value == value and abs(value) != float("inf") else default


def reading(waits: Iterable[float], *, count: Optional[int] = None) -> dict:
    """A step from the seconds each of its items has waited."""
    waits = [max(0.0, _num(w)) for w in waits]
    return {"available": True,
            "count": len(waits) if count is None else int(count),
            "load": sum(min(w, DAY) for w in waits) / 3600.0,
            "typical": median(waits) if waits else 0.0}


def missing() -> dict:
    return {"available": False, "count": 0, "load": 0.0, "typical": 0.0}


# --- the test line ------------------------------------------------------------

def parse_runs(text: str) -> list:
    """The test line's record (`suite-runs.jsonl`); a damaged line is
    skipped."""
    out = []
    for line in str(text or "").splitlines():
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(row, dict) and _num(row.get("at")) > 0:
            out.append(row)
    return out


def runs_between(runs: list, start: float, end: float) -> list:
    return [r for r in runs if start <= _num(r.get("at")) < end]


def tests_reading(runs: Optional[list], waiting: Optional[list],
                  now: float) -> dict:
    """The test line over the last 24 hours. `waiting` is how long each run
    in the line now has stood there (`None`: could not be read)."""
    if runs is None:
        return missing()
    last = runs_between(runs, now - DAY, now + 60)
    if not last and waiting is None:
        return missing()
    done = [_num(r.get("wait_s")) for r in last]
    here = [max(0.0, _num(w)) for w in waiting or ()]
    return {"available": True, "count": len(here),
            "load": (sum(done) + sum(here)) / 3600.0,
            "typical": median(done) if done else 0.0}


def tests_usual(runs: Optional[list], now: float) -> Optional[float]:
    """The middle daily test wait, in hours, of the days before the last
    one. None with no full day on record."""
    loads = []
    for day in range(1, 8):
        rows = runs_between(runs or [], now - (day + 1) * DAY, now - day * DAY)
        if len(rows) >= MIN_TURNS:
            loads.append(sum(_num(r.get("wait_s")) for r in rows) / 3600.0)
    return median(loads) if loads else None


# --- the cards ----------------------------------------------------------------

def card_waits(cards: Iterable[dict], now: float) -> dict:
    """`{station: [seconds waited]}` for the steps a card stands in."""
    out: dict = {k: [] for k in ("idea", "planned", "start", "build",
                                 "review", "you")}

    def since(card, *keys) -> float:
        for key in keys:
            at = _num(card.get(key))
            if at > 0:
                return max(0.0, now - at)
        return 0.0

    for card in cards or ():
        if not isinstance(card, dict) or str(card.get("kind") or "") == "goal":
            continue
        column = str(card.get("column_name") or "")
        if column != "done" and board_queue.decision_pending(card):
            out["you"].append(since(card, "updated_at", "created_at"))
        elif str(card.get("queue_state") or "") == "queued":
            out["start"].append(since(card, "queued_at", "updated_at"))
        elif column == "in_progress":
            out["build"].append(since(card, "dispatched_at", "updated_at"))
        elif column == "done":
            if board_queue.merge_pending(card):
                out["review"].append(since(card, "done_at", "updated_at"))
        elif column in ("prep", "backlog"):
            planned = bool(str(card.get("plan_path") or "").strip())
            out["planned" if planned else "idea"].append(
                since(card, "created_at"))
    return out


# --- the usual load -----------------------------------------------------------

def add_history(rows: list, readings: dict, now: float) -> list:
    """One row an hour of the candidates' loads; old rows leave."""
    rows = [r for r in rows if isinstance(r, dict)
            and now - HISTORY_DAYS * DAY <= _num(r.get("at")) <= now + 60]
    if rows and now - _num(rows[-1].get("at")) < HISTORY_EVERY:
        return rows
    load = {k: round(v["load"], 2) for k, v in readings.items()
            if k in CANDIDATES and v.get("available")}
    return rows + [{"at": now, "load": load}]


def usual_of(rows: list, station: str, now: float) -> Optional[float]:
    """The middle load of a step in the rows older than a day; None until
    there are `MIN_USUAL`."""
    loads = [_num(r["load"].get(station), -1.0) for r in rows
             if isinstance(r, dict) and isinstance(r.get("load"), dict)
             and _num(r.get("at")) <= now - DAY]
    loads = [v for v in loads if v >= 0]
    return median(loads) if len(loads) >= MIN_USUAL else None


# --- the worst step -----------------------------------------------------------

def bottleneck(readings: dict, usual: dict) -> str:
    """The step that holds work up most, or `""`."""
    worst, most = "", 0.0
    for station in CANDIDATES:
        got = readings.get(station) or {}
        if not got.get("available"):
            continue
        load = _num(got.get("load"))
        normal = usual.get(station)
        if load < FLOOR_HOURS[station]:
            continue
        if normal is not None and load < normal * ABOVE_USUAL:
            continue
        if load > most:
            worst, most = station, load
    return worst


def watch(state: dict, worst: str, now: float) -> tuple:
    """`(state, station to tell or "")`: a step is told once it has been the
    worst for `SUSTAIN_SECONDS`, and not again for `AGAIN_SECONDS`."""
    state = dict(state or {})
    told = {k: v for k, v in dict(state.get("told") or {}).items()
            if now - _num(v) < AGAIN_SECONDS}
    if worst != state.get("worst"):
        state.update(worst=worst, since=now)
    due = ""
    if worst and worst not in told \
            and now - _num(state.get("since"), now) >= SUSTAIN_SECONDS:
        due = worst
        told[worst] = now
    state["told"] = told
    return state, due


# --- the words ----------------------------------------------------------------

def span(seconds: float) -> str:
    """`under a minute`, `24 min`, `3 h`, `2 d`: coarse, so a drawn line does
    not change every tick."""
    minutes = int(max(0.0, _num(seconds)) // 60)
    if minutes < 1:
        return "under a minute"
    if minutes < 90:
        return f"{minutes} min"
    hours = int(round(minutes / 60))
    return f"{hours} h" if hours < 48 else f"{int(round(hours / 24))} d"


def station_line(station: str, got: dict) -> str:
    if not got.get("available"):
        return "Cannot be read right now"
    count, wait = int(got.get("count") or 0), span(got.get("typical") or 0)
    if station == "tests":
        head = f"{count} in line" if count else "Nobody in line"
        return f"{head}, usually {wait} today"
    if not count:
        return "Nothing waiting" if station != "build" else "Nothing running"
    return f"{count} running, {wait}" if station == "build" \
        else f"{count} waiting, usually {wait}"


def told_line(station: str, got: dict, usual: Optional[float]) -> str:
    """The sentence a stuck step is told with."""
    load = int(round(_num(got.get("load"))))
    line = (f"{LABELS[station]} holds up most work: {load} hours of waiting "
            f"in the last 24 hours, {span(got.get('typical') or 0)} each")
    if usual is not None and usual >= 1:
        line += f" (its usual day is {int(round(usual))} hours)"
    return line + "."


def section(readings: dict, worst: str, fixes: list, *, landing: bool,
            open_: bool) -> dict:
    """The `factory` section of the snapshot. Words and counts only: no
    clock, path, commit or session id, so it changes only when a line does."""
    return {
        "available": True,
        "open": bool(open_),
        "landing": bool(landing),
        "stations": [{
            "id": key, "label": label,
            "line": station_line(key, readings.get(key) or missing()),
            "count": int((readings.get(key) or {}).get("count") or 0),
            "available": bool((readings.get(key) or {}).get("available")),
            "worst": key == worst} for key, label in STATIONS],
        "fixes": list(fixes),
    }
