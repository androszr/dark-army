# host/dark_army_daemon/autopilot_view.py
"""The Autopilot page's content (`plans/2026-12-13-autopilot-page.md`).

One page lists every goal that ran or runs; choosing one shows its progress,
the order of its cards and how each fared, what needs the person and what
went wrong. **Every word is composed here** and both clients draw them
verbatim — a client never derives a state, a chip or a sentence. The
composition is pure: the daemon hands in the board's cards, the event log's
entries and the two files' text (read with `read_text`, bounded and kept
inside the project's root), and gets dicts back.

What never leaves this module: an absolute path, a token, a key, the raw
rubric JSON. Free text from a reviewer or a merge note passes `scrub`, which
turns anything path-shaped into an ellipsis and clips every string.
"""

from __future__ import annotations

import os
import re
import stat
import time
from datetime import datetime
from typing import Iterable, Mapping, Optional

from . import board, board_queue, dispatch, finished_hold, goals, loops, merges

#: The most goals the list shows, and the most rows each detail list shows.
MAX_GOALS = 50
MAX_CARDS = 60
MAX_TROUBLE = 20
MAX_NEEDS = 12
MAX_OUTCOMES = 12
MAX_NEXT = 8
#: A card waiting longer than this for its merge is trouble.
LONG_WAIT_SECONDS = 15 * 60
#: The charter and `progress.md` are read at most this far.
MAX_FILE_BYTES = 64 * 1024

TITLE_CHARS = 120
LINE_CHARS = 200
RECAP_CHARS = 180
RISK_CHARS = 160

#: Event-log kinds the page reads about a goal's cards.
EVENT_KINDS = ("autopilot_pilot_swapped", "autopilot_merge_refused",
               "autopilot_merge_started")

CHIP_WORDS = {
    "planning": "planning",
    "planned": "planned",
    "queued": "queued",
    "building": "building",
    "stalled": "stopped short",
    "decision": "needs a decision",
    "finished": "finished",
    "reviewing": "reviewing",
    "merging": "merging",
    "merged": "merged",
    "stopped": "review said STOP",
    "conflict": "merge conflict",
    "checks_failed": "checks failed",
    "blocked": "merge turned away",
    "done": "done",
    "replaced": "replaced",
    # A route step's own reading, never a card chip: a Backlog step whose
    # start was refused for good (the daemon counts it stuck).
    "refused": "could not start",
}

_PATHISH = re.compile(r"(?<![\w.:])(?:~|\.\.?)?/[^\s,;)\]]+")


def scrub(text, limit: int = LINE_CHARS) -> str:
    """One line of free text, whitespace folded, anything path-shaped made an
    ellipsis, clipped to `limit`. Never raises."""
    line = " ".join(str(text or "").split())
    line = _PATHISH.sub("…", line)
    if len(line) > limit:
        line = line[:max(0, limit - 1)].rstrip() + "…"
    return line


def _num(value) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _when(epoch) -> str:
    value = _num(epoch)
    if not value:
        return ""
    try:
        return datetime.fromtimestamp(value).strftime("%-d %b, %H:%M")
    except (OverflowError, OSError, ValueError):
        return ""


def _span(seconds: float) -> str:
    minutes = max(0, int(seconds // 60))
    if minutes < 60:
        return f"{minutes} min"
    hours, rest = divmod(minutes, 60)
    if hours >= 48:
        return f"{hours // 24} days"
    return f"{hours} h {rest} min" if rest else f"{hours} h"


# ── reading the two files ──────────────────────────────────────────────

def read_text(path: str, root: str) -> str:
    """A text file's first `MAX_FILE_BYTES`, `""` for anything unreadable.
    A file whose real location is outside `root` reads as empty, and so does
    any file when `root` is empty: the containment fails closed. The open is
    non-blocking and only a regular file is read (`goals.read_charter`
    rules). Blocking: executor only."""
    path = str(path or "")
    root = str(root or "")
    if not path or not root:
        return ""
    try:
        real = os.path.realpath(path)
        base = os.path.realpath(root)
        if not real.startswith(base.rstrip(os.sep) + os.sep):
            return ""
        fd = os.open(real, os.O_RDONLY | os.O_NONBLOCK)
    except (OSError, ValueError):
        return ""
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return ""
        with os.fdopen(fd, "rb") as handle:
            fd = -1
            return handle.read(MAX_FILE_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return ""
    finally:
        if fd >= 0:
            os.close(fd)


def progress_path(charter_path: str) -> str:
    """`progress.md` beside the charter, `""` where there is no charter."""
    charter_path = str(charter_path or "")
    if not charter_path:
        return ""
    return os.path.join(os.path.dirname(charter_path), "progress.md")


# ── one card ───────────────────────────────────────────────────────────

def _is_goal(card: Mapping) -> bool:
    return str(card.get("kind") or "") == goals.KIND_GOAL


def goal_state(goal: Mapping, children: list, lapsed: bool = False,
               permission: bool = False) -> tuple:
    """`(state, words)` for a goal card. States: `running`, `waiting`
    (its own pilot parked a question, or `permission`: its own agent has an
    open permission question), `paused`, `idle` (not started yet),
    `finished`, and `lapsed` (a standing loop whose week ran out and waits
    for **Keep going for a week**)."""
    column = str(goal.get("column_name") or "")
    if column == "done":
        return "finished", "Finished"
    if lapsed:
        return "lapsed", "Paused \u2014 renew to resume"
    if column == "in_progress":
        if permission or board_queue.decision_pending(goal):
            return "waiting", "Waiting on you"
        return "running", "Running"
    if children:
        return "paused", "Paused"
    return "idle", "Not started"


def card_chip(card: Mapping, *, goal_on: bool = False, merging: bool = False,
              reviewing: bool = False) -> str:
    """The one word a card's row wears (a key of `CHIP_WORDS`)."""
    column = str(card.get("column_name") or "")
    merge_state = str(card.get("merge_state") or "")
    verdict = str(card.get("review_verdict") or "")
    if goals.route_replaced(card):
        return "replaced"
    if merge_state == "merged":
        return "merged"
    if column == "done":
        if merge_state in ("conflict", "checks_failed", "blocked"):
            return merge_state
        if not str(card.get("worktree_branch") or ""):
            return "done"
        if merging:
            return "merging"
        if reviewing:
            return "reviewing"
        if verdict == "stop":
            return "stopped"
        if verdict == "ship":
            return "merging" if goal_on else "finished"
        return "reviewing" if goal_on else "finished"
    if board_queue.decision_pending(card):
        return "decision"
    if column == "in_progress":
        if str(card.get("link_state") or "") in ("dispatching", "live"):
            return "building"
        if str(card.get("queue_state") or "") == "queued":
            return "queued"
        return "stalled"
    if str(card.get("queue_state") or "") == "queued":
        return "queued"
    if column == "backlog":
        return "planned"
    return "planning"


def _minutes_words(figures: Mapping) -> str:
    seconds = _num((figures or {}).get("active_seconds"))
    if seconds is None:
        return ""
    return f"{int(seconds // 60)} min working"


def _cost_words(figures: Mapping) -> str:
    cost = _num((figures or {}).get("cost_usd"))
    if cost is None:
        return ""
    return f"${cost:.2f}"


def _health_words(health) -> tuple:
    if not isinstance(health, Mapping):
        return "", False
    word = str(health.get("class") or "").strip()
    return (f"{word} run" if word else ""), bool(health.get("attention"))


def _card_row(card: Mapping, number: int, chip: str) -> dict:
    rubric = merges.load_rubric(card.get("review_rubric"),
                                card.get("review_tip"))
    verdict = str(card.get("review_verdict") or "")
    health, attention = _health_words(card.get("run_health"))
    figures = card.get("run_figures")
    figures = figures if isinstance(figures, Mapping) else {}
    note = scrub(card.get("merge_note"), LINE_CHARS) \
        if chip in ("conflict", "checks_failed", "blocked") else ""
    return {
        "card_id": str(card.get("id") or ""),
        "number": number,
        "title": scrub(card.get("title"), TITLE_CHARS),
        "chip": chip,
        "chip_words": CHIP_WORDS.get(chip, chip),
        "run_health": health,
        "attention": attention,
        "cost_words": _cost_words(figures),
        "minutes_words": _minutes_words(figures),
        "verdict": verdict.upper() if verdict in ("ship", "stop") else "",
        "door": str(rubric.get("door") or ""),
        "risk": scrub(rubric.get("risk"), RISK_CHARS),
        "recap": scrub(rubric.get("recap"), RECAP_CHARS),
        "note": note,
    }


# ── the list ───────────────────────────────────────────────────────────

def goal_list(cards: Iterable[Mapping], now: Optional[float] = None,
              loop_info: Optional[Mapping] = None,
              permission_ids: Iterable[str] = ()) -> list:
    """Every goal card as a list row, newest first. Never raises on a
    damaged card. `loop_info` maps a standing loop's goal id to
    `{"lapsed": bool}` (the daemon read its charter); a goal not in it is no
    loop. `permission_ids` are the cards whose agent waits for a permission
    answer."""
    loop_info = loop_info or {}
    permission_ids = set(permission_ids or ())
    now = time.time() if now is None else now
    cards = [c for c in cards or () if isinstance(c, Mapping)]
    rows = []
    for goal in cards:
        if not _is_goal(goal):
            continue
        kids = goals.goal_children(str(goal.get("id") or ""), cards)
        loop = loop_info.get(str(goal.get("id") or ""))
        state, words = goal_state(
            goal, kids, lapsed=bool(loop and loop.get("lapsed")),
            permission=str(goal.get("id") or "") in permission_ids)
        # A step a later route replaced is left out of both counts.
        kids = [k for k in kids if not goals.route_replaced(k)]
        done = sum(1 for k in kids
                   if str(k.get("merge_state") or "") == "merged"
                   or (str(k.get("column_name") or "") == "done"
                       and not str(k.get("worktree_branch") or "")))
        line = str(goal.get("goal_line") or "")
        if not line:
            line = goals.goal_line(goal, kids, {}, None, None, now=now)
        rows.append({
            "id": str(goal.get("id") or ""),
            "title": scrub(goal.get("title"), TITLE_CHARS),
            "project": scrub(goal.get("project"), 60),
            "state": state,
            "state_words": words,
            "goal_line": scrub(line, 240),
            "loop": loop is not None,
            "done": done,
            "total": len(kids),
            "started_at": _num(goal.get("dispatched_at")),
            "updated_at": _num(goal.get("updated_at"))
            or _num(goal.get("created_at")),
            "_sort": _num(goal.get("created_at")) or 0.0,
        })
    rows.sort(key=lambda r: r["_sort"], reverse=True)
    for row in rows:
        row.pop("_sort", None)
    return rows[:MAX_GOALS]


# ── the detail ─────────────────────────────────────────────────────────

def _outcomes(charter: Mapping, progress_text: str) -> list:
    raw = str((charter or {}).get("done when") or "")
    out = []
    progress = str(progress_text or "").lower()
    for part in raw.split("|"):
        words = scrub(part, LINE_CHARS)
        if not words:
            continue
        head = words.split(" — ")[0].strip().lower()
        met = None
        if head and progress:
            # Met only when progress.md says so about this very outcome:
            # a line naming it with "complete" / "met" / "done". Anything
            # else is left undetermined, never guessed false.
            for line in progress.splitlines():
                if head in line and re.search(
                        r"\b(complete|completed|met|achieved)\b", line):
                    met = True
                    break
        out.append({"words": words, "met": met})
    return out[:MAX_OUTCOMES]


def _next_lines(progress_text: str) -> list:
    lines = []
    inside = False
    for raw in str(progress_text or "").splitlines():
        stripped = raw.strip()
        if stripped.startswith("#"):
            inside = stripped.lstrip("#").strip().lower() == "next"
            continue
        if inside and stripped[:1] in ("-", "*") or (
                inside and re.match(r"\d+\.\s", stripped)):
            text = re.sub(r"^(?:[-*]|\d+\.)\s+", "", stripped)
            text = scrub(text, LINE_CHARS)
            if text:
                lines.append(text)
    return lines[:MAX_NEXT]


def goal_detail(goal: Mapping, children: Iterable[Mapping],
                events: Iterable[Mapping], charter_text: str,
                progress_text: str, now: Optional[float] = None, *,
                merging_ids: Iterable[str] = (),
                reviewing_ids: Iterable[str] = (),
                permission_ids: Iterable[str] = (),
                quiet_ids=frozenset(),
                loop_readings: Optional[Iterable[Mapping]] = None,
                merge_waits: Optional[Mapping] = None) -> dict:
    """The whole detail of one goal. Every list is capped; a damaged or
    absent charter, progress file or rubric leaves its part empty and no
    other. For a standing loop (`Keeps:` in its charter) `loop_readings` is
    the ledger's rows for its number and project, and the detail gains the
    `loop` block (`{}` for a goal)."""
    now = time.time() if now is None else now
    goal = goal if isinstance(goal, Mapping) else {}
    gid = str(goal.get("id") or "")
    kids = [c for c in children or () if isinstance(c, Mapping)]
    kids.sort(key=lambda c: _num(c.get("created_at")) or 0.0)
    routed = goals.has_route(kids)
    if routed:
        # Route order: the steps by place, whatever the board's order says,
        # then any card that is no step, then the replaced ones last.
        kids.sort(key=lambda c: (
            2 if goals.route_replaced(c)
            else 0 if goals.route_place(c) is not None else 1,
            goals.route_place(c) or 0))
    merging_ids = set(merging_ids or ())
    reviewing_ids = set(reviewing_ids or ())
    permission_ids = set(permission_ids or ())
    charter = goals.parse_charter(charter_text)
    charter_ok = bool(charter) and not goals.check_charter(charter)
    is_loop = loops.is_loop(charter)
    loop_lapsed = bool(is_loop and charter_ok
                       and loops.lapsed(goal, charter, now))
    state, state_words = goal_state(goal, kids, lapsed=loop_lapsed,
                                    permission=gid in permission_ids)
    on = goals.goal_running(goal)
    readings = list(loop_readings or ())
    line = str(goal.get("goal_line") or "")
    if not line:
        line = (loops.loop_line(goal, kids, charter, readings, None, None,
                                now)
                if is_loop else
                goals.goal_line(goal, kids, charter, None, None, now=now))

    rows = []
    chips = {}
    for number, kid in enumerate(kids, start=1):
        kid_id = str(kid.get("id") or "")
        chip = card_chip(kid, goal_on=on, merging=kid_id in merging_ids,
                         reviewing=kid_id in reviewing_ids)
        chips[kid_id] = chip
        rows.append(_card_row(kid, number, chip))
    route_header = ""
    if routed:
        route_header = _route_rows(kids, rows, chips)
    merged = sum(1 for r in rows if r["chip"] in ("merged", "done"))
    running = sum(1 for r in rows if r["chip"] == "building")

    left = goals.days_left(charter, now) if charter else None
    deadline = ""
    if charter:
        epoch = goals.deadline_epoch(str(charter.get("deadline") or ""))
        if epoch is not None:
            deadline = datetime.fromtimestamp(epoch).strftime("%-d %b %Y")
    loop_block = {}
    deadline_words = f"Deadline {deadline}" if deadline else ""
    days_words = ("" if left is None else "Last day" if left == 0
                  else "1 day left" if left == 1 else f"{left} days left")
    if is_loop and charter_ok:
        loop_block = _loop_block(goal, kids, charter, readings, now,
                                 loop_lapsed)
        # A loop has no deadline: the header's two lines carry its week.
        deadline_words = loop_block["renews_words"]
        days_words = _loop_days_words(goal, charter, now, loop_lapsed)
    budget = str(charter.get("budget") or "").strip().lower()
    header = {
        "id": gid,
        "title": scrub(goal.get("title"), TITLE_CHARS),
        "project": scrub(goal.get("project"), 60),
        "state": state,
        "state_words": state_words,
        "goal_line": scrub(line, 240),
        "done": merged,
        "total": sum(1 for r in rows if r["chip"] != "replaced"),
        "running": running,
        "route_words": route_header,
        "deadline_words": deadline_words,
        "days_words": days_words,
        "budget_words": (f"Budget: {budget} of each five-hour window"
                         if budget in goals.BUDGET_SHARES else ""),
        "charter_ok": charter_ok,
        "goal_for": scrub(charter.get("goal"), 240) if charter else "",
    }

    needs = _needs_you(goal, kids, rows, chips, permission_ids, state,
                       quiet_ids)
    if loop_block:
        _loop_needs(goal, charter, needs, now, loop_lapsed)
    trouble = _trouble(goal, kids, rows, chips, events or (), now,
                       merge_waits or {})
    return {
        "header": header,
        "loop": loop_block,
        "needs_you": needs[:MAX_NEEDS],
        "cards": rows[:MAX_CARDS],
        "cards_hidden": max(0, len(rows) - MAX_CARDS),
        "trouble": trouble[:MAX_TROUBLE],
        "charter": {"outcomes": _outcomes(charter, progress_text),
                    "next": _next_lines(progress_text)},
    }


def _loop_days_words(goal: Mapping, charter: Mapping, now: float,
                     lapsed: bool) -> str:
    if lapsed:
        return "Paused"
    ended = loops.end_day(goal, charter)
    today = datetime.fromtimestamp(now).date()
    if ended is None:
        return ""
    left = max(0, (ended - today).days)
    return ("Last day" if left == 0 else "1 day left" if left == 1
            else f"{left} days left")


def _loop_block(goal: Mapping, kids: list, charter: Mapping, readings: list,
                now: float, lapsed: bool) -> dict:
    """A standing loop's readings and bounds, as numbers and words — never a
    path, a root or a token (`docs/sealed-reads-contract.md`)."""
    number = loops.number_of(charter)
    bound = loops.bound_of(charter)
    judged = loops.judge(charter, readings, now)
    rows = []
    for row in sorted((r for r in readings if isinstance(r, Mapping)),
                      key=lambda r: str(r.get("day") or ""),
                      reverse=True):
        day = loops.iso_date(row.get("day"))
        value = row.get("value")
        if (day is None or isinstance(value, bool)
                or not isinstance(value, int) or bound is None):
            continue
        rows.append({"day_words": loops.day_words(day), "value": value,
                     "in_line": value <= bound})
        if len(rows) >= loops.VIEW_READINGS:
            break
    if judged["latest"] is None:
        latest = "No reading yet"
    else:
        word = ("in line" if judged["in_line"] else "over"
                ) if judged["fresh"] else "too old to act on"
        latest = f"{judged['latest']} on {loops.day_words(judged['day'])}" \
                 f" ({word})"
    ended = loops.end_day(goal, charter)
    done = str(goal.get("column_name") or "") == "done"
    return {
        "number_words": loops.number_words(number),
        "bound": bound if bound is not None else 0,
        "unit_words": loops.number_short(number),
        "latest_words": latest,
        "in_line": bool(judged["in_line"]),
        "readings": rows,
        "open": len(loops.open_cards(kids)),
        "cap": loops.open_limit(charter),
        "renews_words": (("Week ended " if lapsed else "Week ends ")
                         + loops.day_words(ended)) if ended else "",
        "lapsed": lapsed,
        "renew_offered": not done,
    }


def _loop_needs(goal: Mapping, charter: Mapping, needs: list, now: float,
                lapsed: bool) -> None:
    """A paused loop, or one whose week ends today, is the person's to
    renew: one Needs you line, first."""
    gid = str(goal.get("id") or "")
    if str(goal.get("column_name") or "") == "done":
        return
    if lapsed:
        words = ("This loop is paused \u2014 Keep going for a week "
                 "resumes it")
    elif loops.ends_today(goal, charter, now):
        words = "This loop's week ends today"
    else:
        return
    needs.insert(0, {"kind": "renew", "words": scrub(words, LINE_CHARS),
                     "card_id": gid, "verb": "open_card"})


#: The chips of a step that has stopped short of merging: it holds the steps
#: that build on it, and nothing else.
_STUCK_CHIPS = ("stalled", "decision", "stopped", "conflict", "checks_failed",
                "blocked", "refused")


def _route_rows(kids: list, rows: list, chips: dict) -> str:
    """Give each row of a routed goal its `step`, `route_state` and
    `route_words`, and return the header's `route_words`. Pure: it reads only
    the cards and chips it is handed.

    `route_state`: `done`, `running`, `next` (the first startable step in
    route order), `waiting` (builds on a step not yet done), `held` (it has
    stopped itself, or builds — directly or through another step — on one
    that has), `replaced`, or `""` for a card that is no step."""
    # The daemon's own predicate: a Backlog card with a lasting start error
    # (the no-assistant refusal is cured at Start and holds nothing).
    chips = dict(chips)
    for k in kids:
        if (str(k.get("column_name") or "") == "backlog"
                and str(k.get("dispatch_error") or "")
                and not dispatch.stale_no_tool_error(k)
                and not goals.route_replaced(k)):
            chips[str(k.get("id") or "")] = "refused"
    place = {str(k.get("id") or ""): goals.route_place(k) for k in kids}
    kid_by_id = {str(k.get("id") or ""): k for k in kids}
    title_of = {str(k.get("id") or ""): scrub(k.get("title"), TITLE_CHARS)
                for k in kids}

    def deps(kid_id: str) -> list:
        return [d for d in board.parse_ids(kid_by_id[kid_id].get("blocked_by"))
                if d in kid_by_id and not goals.route_replaced(kid_by_id[d])]

    def name(kid_id: str) -> str:
        n = place.get(kid_id)
        return f"step {n}" if n is not None else f"\"{title_of.get(kid_id, '')}\""

    def stuck_ancestor(kid_id: str, seen: set) -> str:
        for dep in deps(kid_id):
            if dep in seen:
                continue
            seen.add(dep)
            if chips.get(dep) in _STUCK_CHIPS:
                return dep
            found = stuck_ancestor(dep, seen)
            if found:
                return found
        return ""

    state = {}
    words = {}
    next_taken = False
    next_title = ""
    for kid in kids:
        kid_id = str(kid.get("id") or "")
        n = place.get(kid_id)
        chip = chips.get(kid_id, "")
        if chip == "replaced":
            state[kid_id], words[kid_id] = "replaced", "Replaced by a later route"
            continue
        if n is None:
            state[kid_id], words[kid_id] = "", ""
            continue
        head = f"Step {n}"
        if chip in ("merged", "done"):
            state[kid_id], words[kid_id] = "done", f"{head} · done"
        elif chip in ("building", "reviewing", "merging"):
            state[kid_id], words[kid_id] = "running", f"{head} · running"
        elif chip == "finished":
            # Finished, its merge still to come (a goal that is off): the
            # daemon holds the route on it as on a running step.
            state[kid_id], words[kid_id] = "running", f"{head} · finished"
        elif chip in _STUCK_CHIPS:
            state[kid_id] = "held"
            words[kid_id] = f"{head} · {CHIP_WORDS.get(chip, chip)}"
        else:
            stuck = stuck_ancestor(kid_id, set())
            if stuck:
                state[kid_id] = "held"
                words[kid_id] = (f"{head} · held by {name(stuck)} "
                                 f"({CHIP_WORDS.get(chips.get(stuck), '')})")
                continue
            unmet = [d for d in deps(kid_id)
                     if chips.get(d) not in ("merged", "done")]
            if unmet:
                state[kid_id] = "waiting"
                words[kid_id] = f"{head} · after {name(unmet[0])}"
            elif chip in ("planned", "queued") and not next_taken:
                next_taken = True
                next_title = title_of.get(kid_id, "")
                state[kid_id], words[kid_id] = "next", f"{head} · next"
            else:
                state[kid_id], words[kid_id] = "waiting", f"{head} · waiting"
    for row in rows:
        kid_id = row["card_id"]
        row["step"] = place.get(kid_id) or 0
        row["route_state"] = state.get(kid_id, "")
        row["route_words"] = words.get(kid_id, "")
    steps = [v for k, v in state.items() if v not in ("", "replaced")]
    if not steps:
        return ""
    parts = [f"Route: {steps.count('done')} of {len(steps)} done"]
    if steps.count("running"):
        parts.append(f"{steps.count('running')} running")
    if next_title:
        parts.append(f"next: \"{next_title}\"")
    if steps.count("held"):
        parts.append(f"{steps.count('held')} held")
    return " · ".join(parts)


#: The tone a board card's AUTO mark is drawn in, by its step's reading:
#: `warn` (amber — stuck, somebody has to look), `quiet` (dim — finished or
#: replaced), `""` (the accent — running, next or waiting its turn).
_WARN_STATES = ("held",)
_QUIET_STATES = ("done", "replaced")
_WARN_CHIPS = _STUCK_CHIPS
_QUIET_CHIPS = ("merged", "done", "replaced")


def step_readings(kids: Iterable[Mapping], goal_on: bool,
                  merging_ids: Iterable[str] = ()) -> dict:
    """Where each of one goal's cards stands, for the AUTO mark the board
    card wears: `{card id: (status words, tone)}`. The Autopilot page's own
    reading (`card_chip`, `_route_rows`), so the board and the page never
    disagree; a route step reads `Step 4 of 15 · running`, a card that is no
    step its chip's words. While autopilot is off a step that would start
    next or waits its turn says so. Pure."""
    kids = [k for k in kids or () if isinstance(k, Mapping)]
    if not kids:
        return {}
    merging_ids = set(merging_ids or ())
    routed = goals.has_route(kids)
    if routed:
        # Route order, as the page draws it: the first startable step in
        # this order is the one `_route_rows` calls next.
        kids = sorted(kids, key=lambda c: (
            2 if goals.route_replaced(c)
            else 0 if goals.route_place(c) is not None else 1,
            goals.route_place(c) or 0))
    chips = {str(k.get("id") or ""): card_chip(
        k, goal_on=goal_on, merging=str(k.get("id") or "") in merging_ids)
        for k in kids}
    rows = [{"card_id": str(k.get("id") or "")} for k in kids]
    if routed:
        _route_rows(kids, rows, chips)
    total = sum(1 for k in kids if goals.route_place(k) is not None)
    out = {}
    for kid, row in zip(kids, rows):
        kid_id = row["card_id"]
        state = str(row.get("route_state") or "")
        words = str(row.get("route_words") or "")
        n = row.get("step") or 0
        if words and n:
            head = f"Step {n}"
            if words.startswith(head):
                words = f"Step {n} of {total}" + words[len(head):]
            # A tile read in passing: plainer words than the page's list.
            if state == "next":
                words = f"Step {n} of {total} · up next"
            elif state == "waiting" and " · after " in words:
                words = words.replace(" · after ", " · waits for ", 1)
            elif state == "waiting":
                # Nothing it builds on is open: only the one-at-a-time
                # route order holds it behind the step that is up next.
                words = f"Step {n} of {total} · ready, waits its turn"
            if not goal_on and state in ("next", "waiting"):
                words += " · autopilot off"
            tone = ("warn" if state in _WARN_STATES
                    else "quiet" if state in _QUIET_STATES else "")
        elif words:
            tone = "quiet" if state in _QUIET_STATES else ""
        else:
            chip = chips.get(kid_id, "")
            words = CHIP_WORDS.get(chip, "")
            tone = ("warn" if chip in _WARN_CHIPS
                    else "quiet" if chip in _QUIET_CHIPS else "")
        out[kid_id] = (words, tone)
    return out


def _needs_you(goal, kids, rows, chips, permission_ids, state,
               quiet_ids=frozenset()) -> list:
    """`quiet_ids`: cards whose parked question is with a Lead or the Chief
    Agent (`lead_route.py`), so not the person's yet."""
    out = []
    by_id = {r["card_id"]: r for r in rows}

    def item(kind, words, card_id):
        out.append({"kind": kind, "words": scrub(words, LINE_CHARS),
                    "card_id": card_id, "verb": "open_card"})

    gid = str(goal.get("id") or "")
    if gid in permission_ids:
        item("permission", "The goal's own agent waits for a permission answer",
             gid)
    if state == "waiting" and board_queue.decision_pending(goal):
        item("goal_decision",
             "The pilot parked a question for you on the goal card", gid)
    if state == "paused":
        item("paused", "Autopilot is paused — START on the goal card "
             "resumes it", gid)
    for kid in kids:
        kid_id = str(kid.get("id") or "")
        row = by_id.get(kid_id) or {}
        label = f"#{row.get('number', '')} {row.get('title', '')}".strip()
        chip = chips.get(kid_id, "")
        if kid_id in permission_ids:
            item("permission", f"{label} is waiting for a permission answer",
                 kid_id)
        elif chip == "decision" and kid_id not in quiet_ids:
            item("decision", f"{label} is waiting on your decision", kid_id)
        elif chip == "stopped":
            item("stop", f"{label}: the review said STOP — look before it "
                 "merges", kid_id)
        elif chip == "conflict":
            item("conflict", f"{label} stopped on a merge conflict", kid_id)
        elif chip == "checks_failed":
            item("checks_failed", f"{label} stopped on failed checks", kid_id)
        elif chip == "blocked":
            item("blocked", f"{label}: the merge was turned away", kid_id)
        elif chip == "stalled":
            item("stalled", f"{label} stopped before reaching Done", kid_id)
    manual = [k for k in kids
              if str(k.get("manual_steps") or "").strip()
              and str(k.get("column_name") or "") == "done"]
    if manual:
        first = str(manual[0].get("id") or "")
        count = len(manual)
        numbers = ", ".join(f"#{by_id.get(str(k.get('id') or ''), {}).get('number', '')}"
                            for k in manual[:6])
        words = (f"{count} card{'s' if count != 1 else ''} "
                 f"{'wait' if count != 1 else 'waits'} for a real-screen "
                 f"look ({numbers})")
        item("manual", words, first)
    return out


def _trouble(goal, kids, rows, chips, events, now, merge_waits) -> list:
    out = []
    by_id = {r["card_id"]: r for r in rows}
    ids = {str(goal.get("id") or "")} | set(by_id)

    def add(at, words, card_id="", held=None, severity="trouble"):
        out.append({"at": at, "when_words": _when(at),
                    "words": scrub(words, LINE_CHARS), "card_id": card_id,
                    "held_minutes": held, "severity": severity})

    for kid in kids:
        kid_id = str(kid.get("id") or "")
        row = by_id.get(kid_id) or {}
        label = f"#{row.get('number', '')} {row.get('title', '')}".strip()
        chip = chips.get(kid_id, "")
        done_at = _num(kid.get("done_at"))
        updated = _num(kid.get("updated_at")) or done_at or 0.0
        if chip == "stopped":
            add(updated, f"The review of {label} said STOP", kid_id)
        elif chip == "conflict":
            add(updated, f"{label} stopped on a merge conflict", kid_id)
        elif chip == "checks_failed":
            add(updated, f"{label} stopped on failed checks", kid_id)
        elif chip == "blocked":
            add(updated, f"The merge of {label} was turned away", kid_id)
        elif chip == "stalled":
            add(updated, f"{label} stopped before reaching Done", kid_id)
        if done_at:
            if chip == "merged":
                wait = updated - done_at
                if wait > LONG_WAIT_SECONDS:
                    add(updated, f"{label} waited about {_span(wait)} between "
                        "finishing and merging", kid_id, int(wait // 60))
            elif str(kid.get("column_name") or "") == "done" \
                    and str(kid.get("worktree_branch") or ""):
                wait = now - done_at
                held = merge_waits.get(kid_id) or {}
                since = _num(held.get("since"))
                if since is not None and held.get("words") \
                        and now - since >= finished_hold.HELD_SECONDS:
                    # A short title, so the reason survives the line's clip.
                    name = scrub(label, 50)
                    add(done_at, f"{name} has waited {_span(wait)} for its "
                        f"merge: {held.get('words') or ''}", kid_id,
                        int(wait // 60))
                elif wait > LONG_WAIT_SECONDS:
                    add(done_at, f"{label} has waited {_span(wait)} for its "
                        "merge so far", kid_id, int(wait // 60))
        elif str(kid.get("column_name") or "") == "backlog":
            # The goal's ready next step, kept back by a project hold.
            held = merge_waits.get(kid_id) or {}
            since = _num(held.get("since"))
            if since is not None and now - since >= finished_hold.HELD_SECONDS:
                add(since, f"{scrub(label, 50)} has waited "
                    f"{_span(now - since)} to start: {held.get('words') or ''}",
                    kid_id, int((now - since) // 60))
    for event in events:
        if not isinstance(event, Mapping):
            continue
        kind = str(event.get("kind") or "")
        if kind not in EVENT_KINDS:
            continue
        if str(event.get("card_id") or "") not in ids:
            continue
        detail = event.get("detail")
        detail = detail if isinstance(detail, Mapping) else {}
        if kind == "autopilot_merge_started":
            if not detail.get("one_way"):
                continue
            severity = "note"
        else:
            severity = "trouble"
        at = _num(event.get("ts")) or 0.0
        add(at, str(event.get("text") or ""), str(event.get("card_id") or ""),
            None, severity)
    out.sort(key=lambda r: r["at"] or 0.0, reverse=True)
    return out


#: The longest opening prompt `fix_prompt` composes, in characters.
FIX_PROMPT_CHARS = 3000
#: The most trouble lines the prompt carries.
FIX_PROMPT_LINES = 12


def fix_prompt(detail) -> str:
    """The opening prompt of **Fix with an agent** on the Autopilot page, or
    `""` when the goal's Trouble section is empty.

    Composed only from words the page already shows — the goal's title, its
    project name and each Trouble entry's `words`, all `scrub`bed of paths —
    so no path, token or rubric reaches the assistant's command line. Bounded
    to `FIX_PROMPT_CHARS`, and it opens with a letter, never `-`
    (`dispatch.prompt_refusal`)."""
    detail = detail if isinstance(detail, Mapping) else {}
    header = detail.get("header")
    header = header if isinstance(header, Mapping) else {}
    entries = detail.get("trouble")
    lines = []
    for entry in entries if isinstance(entries, (list, tuple)) else ():
        if not isinstance(entry, Mapping):
            continue
        words = scrub(entry.get("words"), LINE_CHARS).strip()
        if not words:
            continue
        when = scrub(entry.get("when_words"), 40).strip()
        note = " (a note, not a failure)" if entry.get("severity") == "note" else ""
        lines.append(f"- {words}{note}" + (f" ({when})" if when else ""))
        if len(lines) >= FIX_PROMPT_LINES:
            break
    if not lines:
        return ""
    title = scrub(header.get("title"), TITLE_CHARS) or "this goal"
    project = scrub(header.get("project"), 60) or "this project"
    text = (
        f"Autopilot is running the goal \"{title}\" in the project "
        f"{project} and has hit trouble. Its Trouble list reads:\n\n"
        + "\n".join(lines) + "\n\n"
        "Work out the root cause of each. Then (1) fix whatever lies in this "
        "project, and (2) make the fix hold for any future autopilot work "
        "here: put what a pilot or a card run needs to know into the "
        "project's CLAUDE.md or its agent notes, wherever those are read "
        "first, so the same trouble does not come back. If a cause lies in "
        "Dark Army's own autopilot rather than in this project, do not try "
        "to patch it here; name it clearly in your final report instead."
    )
    text = text.lstrip("-• \t\n")
    return text[:FIX_PROMPT_CHARS]
