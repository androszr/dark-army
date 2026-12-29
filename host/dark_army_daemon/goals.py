# host/dark_army_daemon/goals.py
"""Goals and autopilot — the pure half (`plans/2026-12-05-autopilot-goals.md`).

A **goal** is a board card of kind `goal`. Its plan is a short **charter**
(`goals/<YYYY-MM-DD>-<slug>/charter.md` in the project) whose answer block
says what the goal is, when it is done, the deadline and the budget. Pressing
START on the goal card is the person's one deliberate gesture: it opens the
goal's **pilot** (`/autopilot <charter>`), which plans the goal into ordinary
cards and files them with their plans. Every card the pilot files carries the
goal's id (`goal_id`) and is started by Dark Army on its own — through the
same `dispatch_card` a press uses, every gate re-run — while:

* the goal card is **In progress** (moving it back to Backlog pauses the goal;
  START again resumes it; Done ends it),
* the deadline has not passed and the goal has no more cards than its card
  limit (`card_limit`: `MAX_GOAL_CARDS` unless the person raised it), and
* the account's **five-hour window** is under the charter's budget share
  (`BUDGET_SHARES`). An unknown reading holds too: the budget fails closed.

The budget is decided here, by Dark Army, never by the pilot. A card already
running is not stopped when the window climbs past the share; nothing new
starts until it falls (the window resets).

Pure module: stdlib only. It parses, judges and words; the daemon reads the
files and the board and acts.
"""

from __future__ import annotations

import os
import re
import stat
import time
from datetime import datetime
from typing import Iterable, Mapping, Optional

from . import board_queue

KIND_GOAL = "goal"

#: The budget words the interview offers, and the share of the five-hour
#: window under which autopilot may start a card.
BUDGET_SHARES = {"light": 25, "half": 50, "most": 80}
DEFAULT_BUDGET = "half"

#: A goal files at most this many cards. Past it, nothing more starts and the
#: goal line says so: a runaway pilot is bounded by the board, not by itself.
#: The person may raise one goal's number (`card_limit`), never a session.
MAX_GOAL_CARDS = 40
#: The highest number a goal's limit may be raised to.
GOAL_CARDS_CEILING = 100

#: A pilot files at most this many steps in one route call
#: (`BoardStore.file_route`); the channel script restates it, since it runs
#: with no package beside it.
MAX_ROUTE_STEPS = 20

#: The charter's answer block: `- **Key:** value` lines, read case-blind.
_LINE_RE = re.compile(r"^\s*[-*]\s+\*\*([^*:]+):\*\*\s*(.*?)\s*$")
CHARTER_KEYS = ("goal", "done when", "for whom", "never", "deadline",
                "budget", "merge", "permissions",
                # A standing loop's own lines (`loops.py`): the number it
                # keeps, the week it runs to and its open-card cap. An older
                # build reads none of them and refuses the charter
                # (`CHARTER_UNFIT`), so a downgrade starts nothing.
                "keeps", "renews", "open cards")
REQUIRED_KEYS = ("goal", "done when", "deadline", "budget")
#: How far into the file the block may start; the block is at the top.
_HEAD_LINES = 60

CHARTER_MALFORMED = "that charter is not in the goal shape — "


def parse_charter(text: str) -> dict:
    """The answer block as `{key: value}`, keys lower-cased. Never raises."""
    out: dict = {}
    for line in str(text or "").splitlines()[:_HEAD_LINES]:
        match = _LINE_RE.match(line)
        if not match:
            continue
        key = match.group(1).strip().lower()
        if key in CHARTER_KEYS and key not in out:
            out[key] = match.group(2).strip()
    return out


def deadline_epoch(value: str) -> Optional[float]:
    """End of the deadline day (local time), or None when unreadable."""
    try:
        day = datetime.strptime(str(value or "").strip()[:10], "%Y-%m-%d")
    except ValueError:
        return None
    return day.replace(hour=23, minute=59, second=59).timestamp()


#: What a running goal card says when its charter cannot be read or no
#: longer parses: autopilot starts nothing until it can (fails closed).
CHARTER_UNFIT = "Autopilot waits — the charter cannot be read"


def check_charter(fields: Mapping) -> list:
    """What is wrong with a parsed charter, as short phrases; `[]` when fit.
    A charter with a `Keeps:` line is a standing loop's and is judged by the
    loop's own required lines (`loops.check_loop`)."""
    if str((fields or {}).get("keeps") or "").strip():
        from . import loops  # lazy: `loops` imports this module
        return loops.check_loop(fields)
    problems = []
    for key in REQUIRED_KEYS:
        if not str(fields.get(key) or "").strip():
            problems.append(f"no {key.title()} line")
    budget = str(fields.get("budget") or "").strip().lower()
    if budget and budget_share(budget) is None:
        problems.append("Budget must be light, half or most")
    deadline = str(fields.get("deadline") or "").strip()
    if deadline and deadline_epoch(deadline) is None:
        problems.append("Deadline must be a date like 2026-12-19")
    return problems


def budget_share(word: str) -> Optional[int]:
    """`light`/`half`/`most` → 25/50/80; a bare number 1–100 is accepted too
    (a person who typed "60%"); anything else None."""
    text = str(word or "").strip().lower().rstrip("%").strip()
    if text in BUDGET_SHARES:
        return BUDGET_SHARES[text]
    if text.isascii() and text.isdigit() and 1 <= int(text) <= 100:
        return int(text)
    return None


# ── reading the charter, cached by file identity ───────────────────────

_cache: dict = {}


def read_charter(path: str, root: str = "") -> dict:
    """The parsed answer block of the charter at `path`, `{}` when it cannot
    be read. Cached on `(mtime_ns, size)`, so the reconcile's per-frame calls
    cost a stat. Blocking: call it on the executor.

    The path is stored on a card and the file sits in a folder agents write
    to, so the read trusts neither: with `root`, a path whose real location
    is outside it reads as `{}`; the open is non-blocking and only a regular
    file is read, so a FIFO planted in the charter's place cannot wedge the
    thread. `{}` fails closed — `check_charter` refuses it, and a goal with
    no fit charter starts nothing."""
    path = str(path or "")
    if not path:
        return {}
    if root:
        try:
            real = os.path.realpath(path)
            base = os.path.realpath(root)
        except (OSError, ValueError):
            return {}
        if not real.startswith(base.rstrip(os.sep) + os.sep):
            return {}
    try:
        st = os.stat(path)
    except OSError:
        _cache.pop(path, None)
        return {}
    stamp = (st.st_mtime_ns, st.st_size)
    hit = _cache.get(path)
    if hit and hit[0] == stamp:
        return dict(hit[1])
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return {}
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return {}
        with os.fdopen(fd, "rb") as handle:
            fd = -1
            text = handle.read(64 * 1024).decode("utf-8", errors="replace")
    except OSError:
        return {}
    finally:
        if fd >= 0:
            os.close(fd)
    fields = parse_charter(text)
    if len(_cache) > 64:
        _cache.clear()
    _cache[path] = (stamp, fields)
    return dict(fields)


# ── the reading of the five-hour window ────────────────────────────────


def window_reading(metrics: Optional[Mapping]) -> tuple:
    """`(pct, resets_at)` from an account's reading
    (`launch_accounts.reading`); `(None, None)` for a missing one."""
    metrics = metrics or {}
    pct = metrics.get("five_hour_pct")
    reset = metrics.get("five_hour_resets_at")
    pct = float(pct) if isinstance(pct, (int, float)) and not isinstance(pct, bool) else None
    reset = float(reset) if isinstance(reset, (int, float)) and not isinstance(reset, bool) else None
    return pct, reset


def _clock(epoch: Optional[float]) -> str:
    if not epoch:
        return ""
    return datetime.fromtimestamp(epoch).strftime("%H:%M")


def budget_hold(share: Optional[int], pct: Optional[float],
                resets_at: Optional[float], now: float) -> str:
    """`""` when a goal card may start now, else the sentence saying why not.

    A reset instant already in the past means the window the reading came
    from has ended, and a new one starts empty: it reads as 0%. Holding for
    a fresh reading instead stalled an idle goal for good — nothing running
    means nothing produces one.
    """
    if share is None:
        share = BUDGET_SHARES[DEFAULT_BUDGET]
    if pct is None:
        return ("Autopilot waits — Dark Army has no five-hour usage reading "
                "yet; it comes with any running Claude session")
    if resets_at is not None and resets_at <= now:
        return ""
    if pct >= share:
        until = _clock(resets_at)
        when = f" until {until}" if until else ""
        return (f"Autopilot paused{when} — the five-hour window is at "
                f"{pct:.0f}% of your {share}%")
    return ""


# ── what the goal card and its cards say ───────────────────────────────


def goal_children(goal_id: str, cards: Iterable[Mapping]) -> list:
    gid = str(goal_id or "")
    if not gid:
        return []
    return [c for c in cards or () if str(c.get("goal_id") or "") == gid]


def route_place(card: Optional[Mapping]) -> Optional[int]:
    """The place of a card in its goal's filed route, `None` for a card that
    is no step (or a replaced one, whose place is spent)."""
    text = str((card or {}).get("route_step") or "").strip()
    return int(text) if text.isascii() and text.isdigit() else None


def route_replaced(card: Optional[Mapping]) -> bool:
    """A step a later revision of the route replaced before it started."""
    return str((card or {}).get("route_step") or "") == "replaced"


def has_route(children: Iterable[Mapping]) -> bool:
    """Whether the pilot filed this goal a route (any step, replaced or
    not): such a goal is walked in route order, and the pilot is woken for
    judgement only. A goal with none is walked the old way."""
    return any(route_place(c) is not None or route_replaced(c)
               for c in children or ())


def awaiting_merge(card: Optional[Mapping]) -> bool:
    """A finished card whose branch is not on main yet. The goal's next card
    waits for it — it would otherwise start from a main without this work.
    While the goal runs, Dark Army presses Review & merge on it by itself
    (`auto_merge_ready`); what that cannot land waits for the person."""
    card = card or {}
    return (str(card.get("column_name") or "") == "done"
            and bool(str(card.get("worktree_branch") or ""))
            and str(card.get("merge_state") or "") != "merged")


def auto_merge_ready(card: Optional[Mapping]) -> bool:
    """A goal's finished card Dark Army may Review & merge by itself: it
    awaits its merge and no merge has been tried on it yet (`merge_state`
    empty: a conflict, failed checks or a block is the person's). A review
    that said STOP gets one more press (`_goal_merge_picks`), since a STOP
    can be the folder's — tests that could not run — rather than the
    code's. The pilot session itself still never merges; this is the daemon
    pressing the person's Review & merge verb under the goal's START."""
    card = card or {}
    return (awaiting_merge(card)
            and not str(card.get("merge_state") or ""))


def goal_running(goal: Optional[Mapping]) -> bool:
    """A goal is on while its card stands In progress and its own pilot has
    not parked a question for the person (`board_queue.decision_pending`)."""
    goal = goal or {}
    return (str(goal.get("kind") or "") == KIND_GOAL
            and str(goal.get("column_name") or "") == "in_progress"
            and not board_queue.decision_pending(goal))


#: How long after its pilot closed the goal Dark Army keeps merging the
#: goal's finished cards (`goal_finishing`).
FINISHING_SECONDS = 24 * 3600.0


def goal_finishing(goal: Optional[Mapping], now: Optional[float] = None) -> bool:
    """A goal its **own pilot** closed (`dark_army_close_card`: Done, with
    `closed_by` the goal card's own session) within `FINISHING_SECONDS`.
    Nothing new starts, but its finished cards still merge: closing the goal
    while its last card's Review & merge was under way used to strand that
    card (13 Dec 2026), so a pilot waited a whole wake to close. A goal the
    person moved to Done carries no `closed_by` and stops at once."""
    goal = goal or {}
    if (str(goal.get("kind") or "") != KIND_GOAL
            or str(goal.get("column_name") or "") != "done"):
        return False
    closer = str(goal.get("closed_by") or "")
    if not closer or closer != str(goal.get("session_id") or ""):
        return False
    done_at = goal.get("done_at")
    if not isinstance(done_at, (int, float)) or isinstance(done_at, bool):
        return False
    now = time.time() if now is None else now
    return 0 <= now - float(done_at) <= FINISHING_SECONDS


def goal_merges_on(goal: Optional[Mapping], now: Optional[float] = None) -> bool:
    """Whether Dark Army may Review & merge this goal's finished cards by
    itself: while it runs, and while it is finishing (`goal_finishing`)."""
    return goal_running(goal) or goal_finishing(goal, now)


def card_limit(goal: Optional[Mapping]) -> int:
    """How many cards this goal may file: the goal card's `goal_card_limit`
    when it is a number above `MAX_GOAL_CARDS` (held to the ceiling), else
    `MAX_GOAL_CARDS`. The one reader of the column."""
    text = str((goal or {}).get("goal_card_limit") or "")
    if text.isascii() and text.isdigit() and int(text) > MAX_GOAL_CARDS:
        return min(int(text), GOAL_CARDS_CEILING)
    return MAX_GOAL_CARDS


def limit_refusal(count: int, adds: int, what: str, limit: int) -> str:
    """`""` when `adds` more cards stay within `limit`, else why not. The
    route handler sorts refusals by the words `may file`."""
    if count + adds <= limit:
        return ""
    return (f"that passes this goal's card limit: it has {count} cards, "
            f"{what} adds {adds}, and it may file {limit}. Only the person "
            "can raise the limit")


def stop_reason(charter: Mapping, children_count: int, now: float,
                limit: Optional[int] = None) -> str:
    """A reason no further card of this goal may start, `""` for none.
    A loop is exempt from the card cap and has no deadline: its week is
    judged by `loops.stop_reason`, which `_goal_allows` asks for it."""
    if str((charter or {}).get("keeps") or "").strip():
        return ""
    deadline = deadline_epoch(str((charter or {}).get("deadline") or ""))
    if deadline is not None and now > deadline:
        return "Autopilot stopped — the deadline has passed"
    limit = MAX_GOAL_CARDS if limit is None else limit
    if children_count > limit:
        return (f"Autopilot stopped — this goal has {children_count} cards, "
                f"more than the {limit} it may file")
    return ""


def days_left(charter: Mapping, now: float) -> Optional[int]:
    """Calendar days from today to the deadline day; 0 on the day itself."""
    deadline = deadline_epoch(str((charter or {}).get("deadline") or ""))
    if deadline is None:
        return None
    today = datetime.fromtimestamp(now).date()
    return max(0, (datetime.fromtimestamp(deadline).date() - today).days)


def goal_line(goal: Mapping, children: list, charter: Mapping,
              pct: Optional[float], resets_at: Optional[float],
              running_ids: Iterable[str] = (), now: Optional[float] = None) -> str:
    """The one line the goal card wears, composed here, drawn verbatim.

    `AUTOPILOT · 6 of 11 done · 2 running · window 31% of 50% · 9 days left`
    while on; the reason in place of the window figure while held; `GOAL ·`
    with the same counts while the card is off (Prep / Backlog / Done).
    """
    now = time.time() if now is None else now
    # A step the route replaced is left out of the counts (byte-identical
    # for a goal with none) but still counts toward the card cap.
    every = len(children)
    children = [c for c in children if not route_replaced(c)]
    done = sum(1 for c in children if str(c.get("column_name") or "") == "done")
    running_set = set(running_ids or ())
    running = sum(1 for c in children
                  if str(c.get("column_name") or "") == "in_progress"
                  and (str(c.get("link_state") or "") in ("dispatching", "live")
                       or str(c.get("id") or "") in running_set))
    parts = []
    on = goal_running(goal)
    if str(goal.get("column_name") or "") == "done":
        parts.append("GOAL FINISHED")
    else:
        parts.append("AUTOPILOT" if on else "GOAL · autopilot off")
    parts.append(f"{done} of {len(children)} done" if children else "no cards yet")
    if running:
        parts.append(f"{running} running")
    auto = (sum(1 for c in children if auto_merge_ready(c))
            if on or goal_finishing(goal, now) else 0)
    held = sum(1 for c in children if awaiting_merge(c)) - auto
    if auto:
        parts.append(f"{auto} merging")
    if held:
        parts.append(f"{held} waiting for your MERGE")
    if on:
        share = budget_share(str(charter.get("budget") or "")) or \
            BUDGET_SHARES[DEFAULT_BUDGET]
        stop = (CHARTER_UNFIT if check_charter(charter)
                else stop_reason(charter, every, now, card_limit(goal)))
        hold = stop or ("" if auto or held else
                        budget_hold(share, pct, resets_at, now))
        if hold:
            parts.append(hold)
        elif pct is not None:
            parts.append(f"window {pct:.0f}% of {share}%")
        left = days_left(charter, now)
        if left is not None and not stop:
            parts.append("last day" if left == 0 else
                         "1 day left" if left == 1 else f"{left} days left")
    return " · ".join(parts)


# ── what a routed goal's pilot hears ───────────────────────────────────

ROUTE_STOPPED = (
    "AUTOPILOT: the step \"{title}\" stopped before reaching Done. Only the "
    "steps that build on it wait; the rest of the route goes on. Note it in "
    "progress.md, then file a smaller fix step, revise the route, or leave "
    "it for the person.")
ROUTE_MERGE_HELD = (
    "AUTOPILOT: the step \"{title}\" is finished but its merge is left for "
    "the person (a STOP, a conflict or failed checks). Only the steps that "
    "build on it wait. Note it in progress.md; never merge it yourself.")
ROUTE_END_DONE = (
    "AUTOPILOT: every step of the route is done and merged. Check the "
    "Done-when outcomes, then finish the goal or file more steps with "
    "dark_army_file_route.")
ROUTE_END_HELD = (
    "AUTOPILOT: nothing more of the route can start: {n} steps wait on stuck "
    "steps ({titles}). Revise the route around them, or leave them for the "
    "person and finish what you can.")


def child_mark(goal: Optional[Mapping], status: str = "") -> str:
    """The `AUTO` mark a goal's card wears: where the card stands in its
    goal (`autopilot_view.step_readings`, e.g. `Step 4 of 15 · running`)
    first, so a one-line clip loses the goal's long title rather than the
    state, then the goal it belongs to."""
    title = str((goal or {}).get("title") or "").strip()
    parts = ["AUTO"] + [p for p in (str(status or "").strip(), title) if p]
    return " · ".join(parts)


# ── the prompts ────────────────────────────────────────────────────────


def pilot_prompt(card: Mapping) -> str:
    """What START on a goal card opens: the pilot, on its charter — or, for a
    goal filed without one, the interview that writes it first."""
    card = card or {}
    path = str(card.get("plan_path") or "").strip()
    title = str(card.get("title") or "").strip()
    if not path:
        idea = str(card.get("summary") or "").strip() or title
        return (f"/goal {idea}\n\nThis goal card has no charter yet: run the "
                "interview, write the charter and attach it to this card with "
                "dark_army_attach_plan, then continue as its pilot with "
                "/autopilot <charter path>.")
    return (f"/autopilot {path}\n\nYou are the pilot of the goal "
            f"\"{title}\". Read the charter, its progress.md and the pilot "
            "lessons first.")


#: The lines a goal's card opens with, above the ordinary implement handoff.
CHILD_PREAMBLE = (
    "AUTOPILOT — this card belongs to the goal \"{goal}\" and nobody is "
    "watching it run. A two-way choice (cheap to reverse) is yours: choose "
    "the option you would recommend and list it under a "
    "\"## Decisions made without you\" heading in your report. A one-way "
    "choice (expensive to undo: a stored data shape, a public contract, "
    "deleting user data) that the plan does not settle is never yours: call "
    "dark_army_needs_decision with the question and the options, then stop "
    "and leave the card open. Otherwise finish with the verification the "
    "plan names, then close the card yourself. Never push, tag or release. "
    "A Supersedes line in the plan is Dark Army's to carry out once this "
    "card merges: never file a card to close the cards it names."
)


def child_preamble(goal_title: str, taste: str = "") -> str:
    text = CHILD_PREAMBLE.format(goal=str(goal_title or "this goal").strip())
    # The taste canvas line (`taste_canvas.handoff_line`) rides inside the
    # preamble for a goal's card; empty leaves the text byte-identical.
    return f"{text} {taste}" if taste else text


#: The lines a goal card's *planning* run carries, below the `/buildidea`
#: line. `CHILD_PREAMBLE`'s sibling for Refine: without it a pilot-filed
#: card's planning run interviewed nobody through AskUserQuestion and sat on
#: Needs you, though the goal's START had already delegated the choice.
PLAN_PREAMBLE = (
    "AUTOPILOT — this card belongs to the goal \"{goal}\" and nobody is "
    "watching its planning run. Ask no interview questions and never call "
    "AskUserQuestion: settle each open question yourself with the option you "
    "would recommend, record it as an assumption and list it in the plan "
    "under a \"## Decisions made without you\" heading. Fix a preflight BLOCK "
    "by iterating the plan; never stop to offer iterate or stop. A one-way "
    "choice (expensive to undo: a stored data shape, a public contract, "
    "deleting user data) that the card does not settle is never yours: call "
    "dark_army_needs_decision with the question and the options, then stop. "
    "Otherwise attach the plan and close out as plan mode always does."
)


def plan_preamble(goal_title: str) -> str:
    return PLAN_PREAMBLE.format(goal=str(goal_title or "this goal").strip())


def charter_problems_sentence(problems: list) -> str:
    return CHARTER_MALFORMED + "; ".join(problems)
