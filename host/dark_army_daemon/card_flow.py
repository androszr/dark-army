"""The Map's Flow view, one lane per moving card (`docs/fleet-map-contract.md`,
*Flow*). Pure: every reading comes in as a value, nothing here does I/O.

The one place that says which step a card is at, how long it has been there,
what is usual in its project and whether it is slow or stopped. Both apps draw
it and move the clock on; neither works any of it out again.
"""

from __future__ import annotations

import time

from . import cast, waiting_places, work_road
from .board_lifecycle import nearest_rank

#: id, name, short, left to right.
COLUMNS = (
    ("start", "Start", "Start"),
    ("build", "Build", "Build"),
    ("check", "Check", "Check"),
    ("repair", "Repair", "Repair"),
    ("wait", "Wait to merge", "Wait"),
    ("merge", "Review & merge", "Merge"),
    ("main", "In main", "Main"),
)
COLUMN_IDS = tuple(c[0] for c in COLUMNS)

#: Which column each step's face stands in.
COLUMN_OF = {"plan": "start", "queue": "start", "build": "build",
             "build_check": "build", "check": "check", "repair": "repair",
             "wait": "wait", "merge": "merge", "main": "main"}
#: The step a column's usual mark is counted on.
COLUMN_STEP = {"start": "queue", "build": "build", "check": "check",
               "repair": "repair", "wait": "wait", "merge": "merge"}

CHECKER_ENDINGS = ("-verifier", "-bug-auditor", "-integration-reviewer",
                   "-security-reviewer", "-app-reviewer")

#: The fewest past stretches that make a "usual".
USUAL_MIN = 10
USUAL_DAYS = 30
#: A Claude run with no builder or checker after this long reports no steps.
SILENT_AFTER = 15 * 60
#: A review this soon after a stop still shows the stop.
RETRY_SECONDS = 8 * 60
MERGED_SECONDS = 12 * 60
FAILED_SECONDS = 10 * 60
QUEUED_LANES = 3
MAX_LANES = 60

NO_STEPS_LINE = "This run reports no steps"
NOBODY_LINE = "Nobody is working on it now"
#: Exits that prove nothing about the code: the wait ran out, a stuck run, a
#: command that could not start. `tools/suite_lock.py`, `_test_failure`.
NOT_A_FAILURE = (75, 76, 126, 127)

_DOING = {"plan": "Being planned", "queue": "Waiting to start",
          "build": "Building", "build_check": "Building and checking",
          "check": "Checking", "repair": "Repairing",
          "wait": "Waits to merge", "merge": "Review & merge", "main": "In main"}

_REVIEWS = ("reviewing", "merging")


def helper_class(name) -> str:
    """`build`, `check` or `""` for a helper type, by the end of its name."""
    text = str(name or "")
    if text.endswith("-implementer"):
        return "build"
    return "check" if text.endswith(CHECKER_ENDINGS) else ""


def _number(value) -> float:
    return work_road.number(value)


def story(run: dict, moments) -> list:
    """The stretches of one run as `(step, start, end)`; `end` is None while it
    goes. `run` is `{start, end, silent}`. After the first repair the run stays
    in `repair` until it ends; a finished run with no checker is `build_check`,
    never `build`."""
    start, end = run["start"], run.get("end")
    marks = sorted(
        (m["ts"], m["kind"]) for m in moments
        if m["kind"] in ("flow_checking", "flow_repairing")
        and m["ts"] >= start - 1 and (end is None or m["ts"] <= end))
    check = next((t for t, k in marks if k == "flow_checking"), None)
    repair = next((t for t, k in marks if k == "flow_repairing"), None)
    if check is None and repair is None:
        if end is not None or run.get("silent"):
            return [("build_check", start, end)]
        return [("build", start, None)]
    out = [("build", start, check if check is not None else repair)]
    if check is not None:
        out.append(("check", check, repair if repair is not None else end))
    if repair is not None:
        out.append(("repair", repair, end))
    return out


def _by_card(rows) -> dict:
    out: dict = {}
    for row in rows or ():
        out.setdefault(row.get("card_id"), []).append(row)
    return out


def _past_stretches(history: dict):
    """Every finished stretch the records hold, as `(root, step, start, end)`."""
    moments = _by_card(history.get("moments"))
    attempts = _by_card(history.get("attempts"))
    for row in history.get("queue") or ():
        if row.get("disposition", "completed") == "completed" \
                and row.get("started_at") and row.get("ended_at"):
            yield row["root"], "queue", row["started_at"], row["ended_at"]
    for cid in set(moments) | set(attempts):
        marks = sorted(moments.get(cid, ()), key=lambda m: m["ts"])
        asked = None
        for mark in marks:
            if mark["kind"] == "refine_started":
                asked = mark["ts"]
            elif mark["kind"] == "plan_attached" and asked is not None:
                yield mark["root"], "plan", asked, mark["ts"]
                asked = None
        review = None
        for mark in marks:
            if mark["kind"] == "flow_merge_review":
                # A later round names its press's start as the reason.
                review = float(mark.get("reason") or mark["ts"])
            elif mark["kind"] == "flow_merge_stopped":
                review = None
            elif mark["kind"] == "flow_merged":
                if review is not None:
                    yield mark["root"], "merge", review, mark["ts"]
                review = None
        runs = sorted(attempts.get(cid, ()), key=lambda a: a["started_at"])
        for index, run in enumerate(runs):
            end = run.get("ended_at")
            if run.get("disposition") != "completed" or not end:
                continue
            for step, since, until in story(
                    {"start": run["started_at"], "end": end}, marks):
                yield run["root"], step, since, until
            later = runs[index + 1]["started_at"] if index + 1 < len(runs) else None
            for mark in marks:
                if mark["kind"] in ("flow_merge_review", "flow_merged") \
                        and mark["ts"] >= end and (later is None or mark["ts"] < later):
                    yield run["root"], "wait", end, mark["ts"]
                    break


def usual(history: dict, now: float) -> dict:
    """`{(root, step): (half, slow_at, count)}` over the last 30 days."""
    lengths: dict = {}
    for root, step, since, until in _past_stretches(history or {}):
        if until >= now - USUAL_DAYS * work_road.DAY and until > since:
            lengths.setdefault((root, step), []).append(until - since)
    return {key: (nearest_rank(values, 0.5), nearest_rank(values, 0.85), len(values))
            for key, values in lengths.items()}


def _known(table: dict, root: str, step: str):
    """`(half, slow_at)` where enough runs stand behind them, else None."""
    hit = table.get((root, step))
    return (hit[0], hit[1]) if hit and hit[2] >= USUAL_MIN else None


def reason(card: dict, spot) -> str:
    """Why a card waits, in one sentence, or `""`. The one place."""
    if card.get("queue_state") == "queued":
        return work_road._said(card.get("queue_wait") or card.get("queue_reason"))
    stopped = work_road._STOPPED.get(str(card.get("merge_state") or ""))
    if stopped:
        return stopped
    if card.get("column_name") != "done":
        return ""
    spot = spot or {}
    why = str(spot.get("why") or "")
    if spot.get("state") == "line":
        return work_road._said("In the line to merge" + (f", {why}" if why else ""))
    if spot.get("state") == "held":
        return work_road._said(why or "Held back from merging")
    return work_road._said(card.get("merge_line") or "Waits for Review & merge")


def _note(card: dict, tickets, runs, now: float) -> str:
    folder = str(card.get("worktree_path") or "")
    if not folder:
        return ""
    waiting = [joined for cwd, joined in tickets or ()
               if waiting_places.runs_in(folder, [cwd])]
    if waiting:
        return "in the test line " + span(now - min(waiting))
    newest, ended = None, 0.0
    for run in runs or ():
        if not waiting_places.runs_in(folder, [str(run.get("cwd") or "")]):
            continue
        at = sum(_number(run.get(k)) for k in ("at", "wait_s", "held_s"))
        if at >= ended:
            newest, ended = run, at
    if newest is not None and _failed(newest) and now - ended <= FAILED_SECONDS:
        return "a test run failed"
    return ""


def _failed(run: dict) -> bool:
    code = run.get("code")
    return (run.get("ended") == "own" and isinstance(code, int)
            and 0 < code < 128 and code not in NOT_A_FAILURE)


def span(seconds: float) -> str:
    """`41 min`, `2 h 05`, `9 h`, the words the clients use too."""
    minutes = max(0, int(round(_number(seconds) / 60.0)))
    if minutes < 60:
        return f"{minutes} min"
    hours, rest = divmod(minutes, 60)
    return f"{hours} h" if hours > 9 or not rest else f"{hours} h {rest:02d}"


def _newest_run(card: dict, attempts) -> dict:
    if attempts:
        run = max(attempts, key=lambda a: a["started_at"])
        return {"start": run["started_at"], "end": run.get("ended_at")}
    start = _number(card.get("dispatched_at"))
    return {"start": start, "end": None}


def _lane(card: dict, facts: dict, marks: list, attempts: list, queue: list,
          table: dict, now: float):
    """One card's lane, or None when it is not moving."""
    cid = str(card.get("id") or "")
    column = card.get("column_name")
    state_word = str(card.get("merge_state") or "")
    spot = card.get("merge_spot") or {}
    step, since, run_stories, doing, line = "", 0.0, [], "", ""
    state = ""
    past: list = []
    if column == "done" and state_word == "merged":
        landed = max((m["ts"] for m in marks if m["kind"] == "flow_merged"),
                     default=None)
        if landed is None or now - landed > MERGED_SECONDS:
            return None
        step, since, state = "main", landed, "merged"
    elif card.get("queue_state") == "queued":
        step, since = "queue", _number(card.get("queued_at"))
        line = reason(card, spot)
    elif card.get("refine_state") in ("dispatching", "live") \
            and column != "done":
        asked = [m["ts"] for m in marks if m["kind"] == "refine_started"]
        step = "plan"
        since = max(asked) if asked else _number(card.get("updated_at"))
    elif column == "in_progress":
        pass
    elif not work_road.unmerged(card):
        return None

    run = _newest_run(card, attempts)
    built = bool(column in ("in_progress", "done") and run["start"])
    if built:
        if column == "done":
            run["end"] = run["end"] or _number(card.get("done_at")) or None
        silent = run["end"] is None and (
            str(card.get("tool") or "claude") != "claude"
            or (cid not in (facts.get("reported") or ())
                and now - run["start"] >= SILENT_AFTER))
        run["silent"] = silent
        run_stories = story(run, marks)

    stops = [m for m in marks if m["kind"] == "flow_merge_stopped"
             and m["ts"] >= run["start"]]
    stop = max(stops, key=lambda m: m["ts"]) if stops else None

    if not step and column == "in_progress":
        if run_stories:
            step, since = run_stories[-1][0], run_stories[-1][1]
        else:
            step, since = "build", _number(card.get("updated_at"))
        if card.get("being_worked") is False:
            state, line = "waiting", NOBODY_LINE
        elif step == "build_check":
            line = NO_STEPS_LINE
    elif not step:
        finished = _number(card.get("done_at"))
        # The press's first start: the spot's own clock restarts as the press
        # moves from reviewer to landing, and between its rounds.
        review = _number(card.get("review_since")) or None
        if not review and spot.get("state") in _REVIEWS:
            review = _number(spot.get("since")) or None
        if state_word in work_road._STOPPED:
            step, state = "merge", "stopped"
            since = stop["ts"] if stop else finished
            line = reason(card, spot)
        elif review is not None:
            step, since = "merge", review
            round_at = _number(card.get("round_started")) or review
            if stop is not None and stop["ts"] < round_at \
                    and now - round_at < RETRY_SECONDS:
                state = "retrying"
                line = work_road._STOPPED.get(str(stop.get("reason") or ""), "")
        else:
            step, since, state = "wait", finished, "waiting"
            line = reason(card, spot)

    lane_column = COLUMN_OF[step]
    index = COLUMN_IDS.index(lane_column)
    if step not in ("plan", "queue"):
        waited = [q for q in queue if q.get("ended_at") and q.get("started_at")
                  and q["ended_at"] <= run["start"] + 1
                  and q["ended_at"] > q["started_at"]]
        if waited and built:
            last = max(waited, key=lambda q: q["ended_at"])
            past.append({"column": "start",
                         "seconds": int(last["ended_at"] - last["started_at"])})
        for name, began, ended in run_stories:
            if ended is None or (name == step and column == "in_progress"):
                continue
            past.append({"column": COLUMN_OF[name], "seconds": int(ended - began)})
        if step in ("merge", "main") and run.get("end"):
            review = max((m["ts"] for m in marks
                          if m["kind"] == "flow_merge_review"
                          and m["ts"] >= run["end"]), default=None)
            began = min((m["ts"] for m in marks
                         if m["kind"] == "flow_merge_review"
                         and m["ts"] >= run["end"]), default=None)
            if began is not None and review is not None:
                past.append({"column": "wait",
                             "seconds": int(max(0, began - run["end"]))})
    skipped = []
    names = [s[0] for s in run_stories]
    if names:
        if "build_check" in names:
            skipped.append("check")
        elif "check" not in names and index > COLUMN_IDS.index("check"):
            skipped.append("check")
        if "repair" not in names and index > COLUMN_IDS.index("repair"):
            skipped.append("repair")

    known = _known(table, card.get("root_key") or card.get("root"), step)
    age = max(0.0, now - since) if since else 0.0
    if not state:
        state = "waiting" if lane_column in ("start", "wait") else "moving"
    if known and state in ("waiting", "moving") and age > known[1]:
        state = "slow"

    doing = _DOING[step]
    if state == "stopped":
        doing = "Stopped"
    elif state == "retrying":
        doing = "Stopped, trying again"
    elif step == "repair":
        rounds = [m for m in marks if m["kind"] == "flow_repairing"
                  and m["ts"] >= run["start"] - 1]
        last = max((m for m in marks if m["kind"] in
                    ("flow_checking", "flow_repairing")), key=lambda m: m["ts"])
        if last["kind"] == "flow_checking":
            doing = "Checking the repair"
        elif len(rounds) > 1:
            doing = f"Repairing, round {len(rounds)}"

    if column == "done":
        session = str(card.get("review_session_id") or card.get("session_id") or "")
    elif step == "plan":
        session = str(card.get("refine_session_id") or "")
    else:
        session = str(card.get("session_id") or "")
    rows = facts.get("rows") or {}
    face = cast.character_for(rows[session], session) if session in rows else ""

    return {
        "id": cid,
        "title": work_road._text(card.get("title"), 120),
        "project": str(card.get("project") or ""),
        "column": lane_column,
        "step": step,
        "state": state,
        "since": round(since),
        "known": bool(known),
        "half": round(known[0]) if known else 0,
        "slow_at": round(known[1]) if known else 0,
        "doing": doing,
        "line": line,
        "note": "" if step == "main" else _note(
            card, facts.get("tickets"), facts.get("runs"), now),
        "face": face,
        "past": past,
        "skipped": skipped,
    }


def _say(lanes: list, now: float) -> dict:
    if not lanes:
        return {"tone": "empty", "line": "Nothing is moving.", "lane": ""}
    stopped = [x for x in lanes if x["state"] in ("stopped", "retrying")]
    slow = [x for x in lanes if x["state"] == "slow"]
    ok = len(lanes) - len(stopped) - len(slow)
    parts = []
    if stopped:
        parts.append(f"{len(stopped)} stopped")
    if slow:
        parts.append(f"{len(slow)} slower than usual")
    if ok:
        parts.append(f"{ok} in the normal range")
    worst = ""
    if stopped:
        worst = min(stopped, key=lambda x: x["since"])["id"]
    elif slow:
        worst = max(slow, key=lambda x: now - x["since"] - x["slow_at"])["id"]
    return {"tone": "stopped" if stopped else "slow" if slow else "calm",
            "line": ", ".join(parts), "lane": worst}


def compose(facts: dict, *, usual: dict, now: float) -> dict:
    """The whole answer. `facts`: `cards` (the board's own, each with
    `root_key`), `history` (`flow_history`), `rows` (session id to nickname),
    `reported` (card ids that named a builder or checker), `tickets` (folder
    and join time of each waiting test run), `runs` (the test line's records)
    and `projects` (the names asked for; none is all)."""
    wanted = set(facts.get("projects") or ())
    cards = [c for c in facts.get("cards") or ()
             if work_road.on_road(c)
             and (not wanted or str(c.get("project") or "") in wanted)]
    history = facts.get("history") or {}
    moments = _by_card(history.get("moments"))
    attempts = _by_card(history.get("attempts"))
    queue = _by_card(history.get("queue"))

    queued = sorted(
        (c for c in cards if c.get("queue_state") == "queued"),
        key=lambda c: (int(c.get("queue_place") or 999), _number(c.get("queued_at"))))
    folded = {str(c.get("id")) for c in queued[QUEUED_LANES:]}
    lanes = []
    for card in cards:
        cid = str(card.get("id") or "")
        if cid in folded:
            continue
        lane = _lane(card, facts, moments.get(cid, []), attempts.get(cid, []),
                     queue.get(cid, []), usual, now)
        if lane:
            lanes.append(lane)
    lanes.sort(key=lambda x: (-COLUMN_IDS.index(x["column"]), x["since"], x["id"]))

    projects = {str(c.get("project") or "") for c in cards} if wanted else \
        {lane["project"] for lane in lanes}
    one_root = ""
    if len(projects) == 1:
        one_root = next((c.get("root_key") or c.get("root") for c in cards
                         if str(c.get("project") or "") in projects), "")
    columns = []
    for cid, name, short in COLUMNS:
        hit = _known(usual, one_root, COLUMN_STEP.get(cid, "")) if one_root else None
        columns.append({"id": cid, "name": name, "short": short,
                        "half": round(hit[0]) if hit else 0})

    since = list(time.localtime(now))
    since[3:6] = (0, 0, 0)
    midnight = time.mktime(tuple(since[:8]) + (-1,))
    roots = {str(c.get("root_key") or c.get("root") or "") for c in cards}

    def mine(path) -> bool:
        return not wanted or any(waiting_places.runs_in(root, [path])
                                 for root in roots if root)

    today = [m for m in history.get("moments") or ()
             if m["ts"] >= midnight and (not wanted or m.get("root") in roots)]
    counted = {kind: sum(1 for m in today if m["kind"] == kind)
               for kind in ("flow_merged", "flow_merge_stopped", "flow_repairing")}
    failed = sum(1 for r in facts.get("runs") or ()
                 if _number(r.get("at")) >= midnight and _failed(r)
                 and mine(str(r.get("cwd") or "")))
    more = max(0, len(queued) - QUEUED_LANES)
    return {
        "available": True,
        "reason": "",
        "now": round(now),
        "truncated": False,
        "say": _say(lanes, now),
        "columns": columns,
        "waiting": {
            "count": len(queued),
            "more": more,
            "oldest": round(min((_number(c.get("queued_at")) for c in queued),
                                default=0)),
            "line": f"{more} more waiting to start" if more else "",
        },
        "lanes": lanes[:MAX_LANES],
        "more": max(0, len(lanes) - MAX_LANES),
        "since_start": {
            "since": round(midnight),
            "merged": counted["flow_merged"],
            "stopped": counted["flow_merge_stopped"],
            "repairs": counted["flow_repairing"],
            "failed_tests": failed,
            "in_test_line": sum(1 for cwd, _ in facts.get("tickets") or ()
                                if mine(cwd)),
        },
    }

