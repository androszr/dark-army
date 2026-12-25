"""Speed up: more agents on one project for a while, on the person's word to
the Chief Agent (`docs/speed-up.md`).

Pure and stdlib only, bar the two sibling modules whose constants it reuses
(`goals.BUDGET_SHARES`, `dispatch.normalise_root`). Nothing here reads the
board, the clock or the machine: every function is handed what it judges, so
the daemon's mixin (`daemon_speed_up.py`) owns every side effect and this
file owns every rule.

A speed-up is a plain dict **record**, replaced and never mutated (the
executor reads it while the loop writes it): `root`, `project`, `started_at`,
`ends_at`, `runs`, `budget`, `persons_word` (memory only, never on a wire and
never logged), `refining` (frozenset of card ids), `to_start` (frozenset),
`skipped` (frozenset of ids a refine refused), `planned_ids`,
`refine_at` ({id: when}), `extra_runs`, `planned`,
`load_holds`, `empty_since`.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Iterable, Mapping, Optional

from . import dispatch, fleet_load, goals

#: The hard ceiling on building runs (and, with the planning runs, on
#: everything the speed-up has going). A second, temporary bound beside
#: `BOARD_PARALLEL_MAX`; the project's own limit is never lowered by it.
SPEED_UP_CEILING = 6
DEFAULT_RUNS = 4
MIN_RUNS = 2
DEFAULT_MINUTES = 120
MIN_MINUTES = 30
MAX_MINUTES = 480
#: Planning runs the speed-up keeps going at once.
SPEED_UP_MAX_PLANNING = 2
#: The load ceiling the extra places obey when the person switched theirs off.
SPEED_UP_LOAD_CEILING = 50
#: How long a project may have nothing left to start or plan before it ends.
EMPTY_GRACE_SECONDS = 120
#: Parallel parts a sped-up card may split into (`implement.md`).
SPLIT_MAX = 3
#: Speed-ups at once, machine-wide. The wire is a list so a later card can
#: widen it.
SPEED_UP_MAX_ACTIVE = 1
#: The words a speed-up may end for.
END_REASONS = ("expired", "stopped", "empty", "budget", "switched_off")
#: Who pressed Stop, as the analytics enum.
STOP_BY = ("chief", "mac", "phone", "person", "none")

MAX_WORD_CHARS = 400

END_WORDS = {
    "expired": "the time ran out",
    "stopped": "it was stopped",
    "empty": "there was nothing left to start or plan",
    "budget": "the usage budget was spent",
    "switched_off": "card starting was switched off",
}

BUDGET_NAMES = {"light": "Light", "half": "Half", "most": "Most"}

NO_WORD_REFUSAL = ("quote the person's own words in persons_word — a "
                   "speed-up starts only on their word")
LONG_WORD_REFUSAL = f"persons_word is over {MAX_WORD_CHARS} characters"
NO_PROJECT_REFUSAL = "name the project to speed up"
BUDGET_REFUSAL = "budget is one of light, half or most"
NOT_LIVE_REFUSAL = "no speed-up is on for that project"


def _whole(value, default: int, low: int, high: int) -> int:
    """`value` as an int clamped into `low..high`; `default` when it is not a
    whole number. A bool is not a number here."""
    if isinstance(value, bool):
        return default
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, n))


def parse_request(args: Optional[Mapping], action: str = "start") -> tuple:
    """`(request, refusal)` from the tool's arguments. Exactly one is empty.

    `start` clamps `minutes` into 30..480 (default 120) and `runs` into
    2..`SPEED_UP_CEILING` (default 4), takes a budget word from
    `goals.BUDGET_SHARES` (default `half`) and needs the person's quoted
    words, 1..400 characters. `stop` needs none of that."""
    args = args if isinstance(args, Mapping) else {}
    project = str(args.get("project") or "").strip()[:200]
    root = str(args.get("root") or "").strip()[:1024]
    if action == "stop":
        return {"project": project, "root": root}, ""
    if action != "start":
        return None, "action is start or stop"
    if not project and not root:
        return None, NO_PROJECT_REFUSAL
    word = str(args.get("persons_word") or "").strip()
    if not word:
        return None, NO_WORD_REFUSAL
    if len(word) > MAX_WORD_CHARS:
        return None, LONG_WORD_REFUSAL
    budget = args.get("budget")
    budget = goals.DEFAULT_BUDGET if budget in (None, "") else str(
        budget).strip().lower()
    if budget not in goals.BUDGET_SHARES:
        return None, BUDGET_REFUSAL
    return {
        "project": project,
        "root": root,
        "minutes": _whole(args.get("minutes"), DEFAULT_MINUTES,
                          MIN_MINUTES, MAX_MINUTES),
        "runs": _whole(args.get("runs"), DEFAULT_RUNS, MIN_RUNS,
                       SPEED_UP_CEILING),
        "budget": budget,
        "persons_word": word,
    }, ""


def new_record(root: str, project: str, request: Mapping, now: float) -> dict:
    """The record a start makes. `persons_word` rides memory only."""
    return {
        "root": str(root), "project": str(project),
        "started_at": float(now),
        "ends_at": float(now) + 60.0 * int(request["minutes"]),
        "runs": int(request["runs"]),
        "budget": str(request["budget"]),
        "persons_word": str(request.get("persons_word") or ""),
        "refining": frozenset(), "to_start": frozenset(),
        "skipped": frozenset(), "planned_ids": frozenset(),
        "refine_at": {},
        "extra_runs": 0, "planned": 0, "load_holds": 0,
        "empty_since": 0.0,
    }


def share_for(record: Optional[Mapping]) -> int:
    """The budget's share of the five-hour window, in percent."""
    word = str((record or {}).get("budget") or goals.DEFAULT_BUDGET)
    return goals.BUDGET_SHARES.get(word, goals.BUDGET_SHARES[goals.DEFAULT_BUDGET])


def live(record: Optional[Mapping], now: float) -> bool:
    """Whether `record` is a speed-up still inside its time."""
    if not isinstance(record, Mapping):
        return False
    try:
        return float(now) < float(record.get("ends_at") or 0.0)
    except (TypeError, ValueError):
        return False


def lifted_limit(base: int, record: Optional[Mapping], now: float) -> int:
    """The project's limit while sped up: `base`, raised to the record's
    `runs` (never above `SPEED_UP_CEILING`), never below `base`. A pure,
    in-memory read: `_parallel_limit_for` calls it everywhere."""
    base = int(base)
    if not live(record, now):
        return base
    try:
        want = int(record.get("runs") or 0)
    except (TypeError, ValueError):
        return base
    return max(base, min(want, SPEED_UP_CEILING))


def plan_candidates(cards: Iterable[Mapping], root: str,
                    refining: Iterable[str] = ()) -> list:
    """Prep build cards of `root` with no plan, in board order: not a scout
    or a goal, no goal or batch, not being refined, nothing waiting on a
    person's refinement, and no `no_work_note`. Ids only."""
    want = dispatch.normalise_root(str(root or ""))
    skip = set(refining or ())
    out = []
    for card in cards or ():
        if str(card.get("column_name") or "") != "prep":
            continue
        if dispatch.normalise_root(str(card.get("root") or "")) != want:
            continue
        if str(card.get("plan_path") or "").strip():
            continue
        if str(card.get("kind") or "") in ("scout", goals.KIND_GOAL):
            continue
        if str(card.get("goal_id") or "") or str(card.get("batch_id") or ""):
            continue
        if str(card.get("refine_state") or ""):
            continue
        if str(card.get("no_work_note") or "").strip():
            continue
        cid = str(card.get("id") or "")
        if cid and cid not in skip:
            out.append(cid)
    return out


def load_ceiling(person_ceiling) -> int:
    """The ceiling the extra places obey: the person's own, or
    `SPEED_UP_LOAD_CEILING` when they switched theirs off."""
    try:
        ceiling = int(person_ceiling or 0)
    except (TypeError, ValueError):
        ceiling = 0
    return ceiling or SPEED_UP_LOAD_CEILING


def budget_spent(share: int, pct: Optional[float],
                 resets_at: Optional[float], now: float) -> bool:
    """The five-hour reading is known and at or over the share. An unknown
    reading is a hold, never an end."""
    if pct is None:
        return False
    if resets_at is not None and resets_at <= now:
        return False
    return pct >= share


def hold_reason(record: Optional[Mapping], *, load: Optional[Mapping],
                ceiling: int, pct: Optional[float],
                resets_at: Optional[float], usage_near: bool, now: float,
                autostart: bool = True) -> str:
    """`""` when an extra place may start, else the sentence a waiting card
    wears. Holds, never ends: an unknown load or five-hour reading holds
    (fail closed), over the load ceiling holds, a spent budget holds (the
    wind-down ends it) and the person's own usage limits hold."""
    if not live(record, now):
        return ""
    spent = ""
    if pct is not None and budget_spent(share_for(record), pct, resets_at,
                                        now):
        spent = (f"the five-hour window is at {pct:.0f}% of the "
                 f"{share_for(record)}% budget")
    why = _why_held(load, ceiling, usage_known=pct is not None,
                    usage_near=usage_near, spent=spent)
    if not why:
        return ""
    return (f"{_QUEUED}the speed-up adds no more agents while {why}; "
            f"{_tail(autostart)}")


def lasting_hold_reason(places: int, *, load: Optional[Mapping], ceiling: int,
                        usage_known: bool, usage_near: bool,
                        autostart: bool = True) -> str:
    """`""` when a place past `places` of a lasting limit may start, else the
    sentence a waiting card wears: `hold_reason`'s tests without a budget."""
    why = _why_held(load, ceiling, usage_known=usage_known,
                    usage_near=usage_near)
    if not why:
        return ""
    return (f"{_QUEUED}past {int(places)} agents at once Dark Army adds no "
            f"more while {why}; {_tail(autostart)}")


def batch_hold_sentence(held: str) -> str:
    """A queued card's hold sentence reworded for a batch, which is never
    queued and nothing starts later: the same reason, without that opening
    and ending."""
    reason = held.removeprefix(_QUEUED).rsplit("; ", 1)[0]
    return f"{reason} — try again when there is room"


#: How every queued card's hold sentence opens.
_QUEUED = "Queued — "


def _why_held(load: Optional[Mapping], ceiling: int, *, usage_known: bool,
              usage_near: bool, spent: str = "") -> str:
    """The first test that holds, in order: load unknown, load over, usage
    unknown, budget spent, usage near."""
    load = load or {}
    if not any(load.get(k) is not None for k in ("cpu_pct", "ram_pct")):
        return "Dark Army has no reading of the Mac's load yet"
    if fleet_load.over_ceiling(load, int(ceiling)):
        return f"the Mac is over its {int(ceiling)}% load limit"
    if not usage_known:
        return "Dark Army has no five-hour usage reading yet"
    if spent:
        return spent
    if usage_near:
        return "your usage limits are near"
    return ""


def _tail(autostart: bool) -> str:
    return ("Dark Army will start it when there is room" if autostart
            else "press Start when there is room")


def end_reason(record: Optional[Mapping], now: float, *,
               dispatch_enabled: bool = True, budget_over: bool = False,
               usage_near: bool = False, work_left: bool = True) -> str:
    """One of `END_REASONS` or `""`. `stopped` is never decided here: a Stop
    replaces the record away at once. `empty` needs the record's
    `empty_since` older than `EMPTY_GRACE_SECONDS` and `work_left` false."""
    if not isinstance(record, Mapping):
        return ""
    if not live(record, now):
        return "expired"
    if not dispatch_enabled:
        return "switched_off"
    if budget_over or usage_near:
        return "budget"
    since = float(record.get("empty_since") or 0.0)
    if not work_left and since and now - since >= EMPTY_GRACE_SECONDS:
        return "empty"
    return ""


def minutes_left(record: Mapping, now: float) -> int:
    return max(0, int(math.ceil((float(record.get("ends_at") or 0.0) - now)
                                / 60.0)))


def left_words(record: Mapping, now: float) -> str:
    mins = minutes_left(record, now)
    return f"{mins // 60}h{mins % 60:02d}"


def clock(epoch: float) -> str:
    return datetime.fromtimestamp(float(epoch)).strftime("%H:%M")


def budget_name(record: Mapping) -> str:
    return BUDGET_NAMES.get(str(record.get("budget") or ""), "Half")


def wire(record: Mapping, running: int, planning: int, now: float,
         limit: Optional[int] = None) -> dict:
    """The closed set of fields the clients draw. `line` is drawn verbatim."""
    cap = int(limit) if limit is not None else lifted_limit(
        1, record, now)
    running = max(0, int(running))
    planning = max(0, int(planning))
    line = (f"Sped up · {running} of {cap} running · "
            f"{left_words(record, now)} left · budget {budget_name(record)}")
    if planning > 0:
        line += f" · planning {planning}"
    return {
        "project": str(record.get("project") or ""),
        "root": str(record.get("root") or ""),
        "running": running,
        "limit": cap,
        "planning": planning,
        "ends_at": float(record.get("ends_at") or 0.0),
        "budget": str(record.get("budget") or ""),
        "line": line,
    }


def chief_start_line(record: Mapping, base: int) -> str:
    """The Chief Agent's start line: Dark Army's own, never the person's
    words."""
    project = str(record.get("project") or "a project")
    return (f"⏩ Sped up {project}: up to {int(record.get('runs') or 0)} "
            f"cards at once instead of {int(base)}, until "
            f"{clock(record.get('ends_at') or 0)}, budget "
            f"{budget_name(record)}. Nothing running is ever stopped.")


def chief_end_line(record: Mapping, why: str) -> str:
    project = str(record.get("project") or "a project")
    words = END_WORDS.get(why, why or "it ended")
    return (f"⏹ Speed-up on {project} ended — {words}; "
            f"{int(record.get('extra_runs') or 0)} extra runs, "
            f"{int(record.get('planned') or 0)} cards planned ahead. "
            f"Nothing running was stopped.")
