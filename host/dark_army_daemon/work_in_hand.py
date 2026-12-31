"""The "Work in hand" card: what is in progress and what is in the queue, as
one body both apps draw (`docs/comm-composer.md`, *Work in hand*).

Pure. Stdlib, `bearings` helpers, `board`, `board_queue` and `chief` only; no
I/O and no clock of its own. The facts are read on the daemon's loop and
passed in; the body carries no reading time, so its revision moves only when
what it says does. Names are whole, and no drawn string is an id.
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Callable, Optional

from . import board, board_queue, chief
from .work_mark import WORK_MARK  # noqa: F401 - the mark's public home

#: The largest body; past it rows go (planning and ready first), counts stay.
BODY_BYTES = 24_000
NEEDS_ROWS = 5
QUEUE_ROWS = 5
READY_ROWS = 3
PLANNING_ROWS = 4
#: The first read of a mark this soon after its turn notes its counts.
COUNTS_WINDOW_SECONDS = 120.0
MAX_NOTED = 200
#: Counts sent to analytics are capped here.
MAX_COUNT = 99

FREE_SLOT = "Waits for a free slot"
NO_PLACE = "takes no place"
OPEN_BOARD = "Open the board"
UNREADABLE = "Dark Army cannot read the board right now."

CHECKERS = frozenset(("bc-verifier", "bc-bug-auditor",
                      "bc-integration-reviewer", "bc-security-reviewer"))
IMPLEMENTER = "bc-implementer"

_CARD_REASONS = {
    "decision": "waiting on your decision",
    "manual_check": "needs a manual check",
    "awaiting_review": "finished, not merged or marked reviewed yet",
}

_STATE_WORDS = {"needs": "Needs you", "building": "Building",
                "checking": "Checking", "fixing": "Fixing findings",
                "waiting": "Waiting", "reviewing": "Reviewing",
                "merging": "Merging"}


def _text(value) -> str:
    return " ".join(str(value or "").split())


def _title(card: dict) -> str:
    return _text(card.get("title")) or "a card"


def _number(value) -> float:
    try:
        out = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    return out if out == out and abs(out) != float("inf") else 0.0


def _row(**fields) -> dict:
    """A row with its empty fields left out: both apps default every key."""
    return {k: v for k, v in fields.items() if v}


def _who(card: dict, rows: dict, coordinating: dict, sid_key="session_id") -> str:
    label = _text((coordinating.get(str(card.get("id") or "")) or {}).get("label"))
    if label:
        return label
    found = rows.get(str(card.get(sid_key) or ""))
    return _text(found[1].get("nickname")) if found else ""


def _step(card: dict, rows: dict, report: Optional[dict], waiting: set) -> str:
    """What the run is doing, or "" when that is not known."""
    sid = str(card.get("session_id") or "")
    found = rows.get(sid)
    cid = str(card.get("id") or "")
    if ((found and found[0] == "waiting") or card.get("decision_due")
            or cid in waiting or (sid and sid in waiting)):
        return "needs"
    kinds = {str(h.get("subagent_type") or "")
             for h in ((found[1].get("subagent_rows") or ()) if found else ())
             if isinstance(h, dict)}
    repaired = bool(
        report and str(report.get("session_id") or "") == sid
        and (report.get("step") == "repair" or report.get("verdict") == "block"))
    if IMPLEMENTER in kinds:
        return "fixing" if repaired else "building"
    if kinds & CHECKERS:
        return "checking"
    return "fixing" if repaired else ""


def _needs_row(entry: dict, titles: dict) -> dict:
    source = entry.get("source")
    item = entry.get("item") or {}
    sid = str(item.get("session_id") or "")
    if source == "queue":
        return _row(title=_text(entry.get("title")), state="needs",
                    note=f"{_text(entry.get('who')) or 'an agent'} asks",
                    since=_number(entry.get("at")), press="answer",
                    ask_id=str(entry.get("ask_id") or ""))
    if source == "card":
        kind = str(item.get("kind") or "")
        return _row(title=_text(entry.get("title")) or "a card",
                    card_id=str(item.get("card_id") or ""), session_id=sid,
                    state="needs",
                    # A stopped card says its own words (`board_queue`).
                    note=_text(entry.get("words")) or _CARD_REASONS.get(kind, ""),
                    project=_text(item.get("project")),
                    press="answer" if kind == "decision" else "open")
    card = titles.get(sid)
    return _row(title=(card[1] if card else "") or _text(entry.get("who"))
                or "an agent",
                session_id=sid,
                state="needs", note=_text(item.get("text")),
                project=_text(item.get("project")), press="answer")


def _building(cards: list, rows: dict, coordinating: dict, steps: dict,
              waiting: set) -> list:
    found = [c for c in cards
             if c.get("column_name") == "in_progress"
             and (c.get("work_active") or c.get("run_active"))]
    found.sort(key=lambda c: not c.get("work_active"))
    out = []
    for card in found:
        cid = str(card.get("id") or "")
        out.append((card, _row(
            title=_title(card), card_id=cid,
            session_id=str(card.get("session_id") or ""),
            state=_step(card, rows, steps.get(cid), waiting),
            who=_who(card, rows, coordinating),
            since=_number(card.get("dispatched_at")),
            note=NO_PLACE if (board_queue.is_scout(card)
                              or card.get("kind") == "goal") else "",
            project=_text(card.get("project")), press="open")))
    return out


def _merge_state(card: dict) -> str:
    phase = str(card.get("review_merge_phase") or "")
    state = str(card.get("merge_state") or "")
    if phase == "reviewing":
        return "reviewing"
    if phase == "approved" or state == "merging":
        return "merging"
    if phase == "waiting" or state == "queued":
        return "waiting"
    return "reviewing" if card.get("review_merge_running") else ""


def _merging(cards: list) -> list:
    """Per project, the running one first, then by place in the line."""
    found = [(c, _merge_state(c)) for c in cards if _merge_state(c)]

    def place(pair):
        card, state = pair
        at = int(_number(card.get("review_merge_place")))
        return (_text(card.get("project")), state == "waiting",
                at if at > 0 else 10 ** 6)

    ahead: dict = {}
    out = []
    for card, state in sorted(found, key=place):
        project = _text(card.get("project"))
        before = ahead.get(project, 0)
        ahead[project] = before + 1
        out.append(_row(
            title=_title(card), card_id=str(card.get("id") or ""),
            state=state,
            note=f"behind {before}" if before and state == "waiting" else "",
            project=project, press="open"))
    return out


def _drain_order(queued: list) -> list:
    """Every project's line (`board_queue.line_order`, the order the drain and
    the Queue column use), merged: ready cards before waiting ones, then each
    project's next before anybody's second, as one drain pass takes them."""
    lines: dict = {}
    for card in queued:
        lines.setdefault(_text(card.get("project")), []).append(card)
    placed = []
    for project, rows in lines.items():
        held = {str(c.get("id") or "") for c in rows
                if board_queue.waits_on_a_card(c)}
        line = board_queue.line_order(
            rows, held, lambda c: c.get("queue_ready") is False)
        since = _number(line[0][0].get("queued_at"))
        placed += [((not ready, place, since, project), card)
                   for place, (card, ready) in enumerate(line)]
    return [card for _key, card in sorted(placed, key=lambda row: row[0])]


def _queue(cards: list) -> tuple:
    """`(groups, more, total)`: the queue in drain order, each card once,
    under the unmet card it waits for."""
    queued = _drain_order([c for c in cards
                           if c.get("queue_state") == "queued"
                           and c.get("column_name") != "done"])
    running: dict = {}
    for card in cards:
        if card.get("work_active"):
            project = _text(card.get("project"))
            running[project] = running.get(project, 0) + 1
    unmet = [[e for e in card.get("dependencies") or ()
              if isinstance(e, dict) and not e.get("met")] for card in queued]
    wanted: dict = {}
    for entries in unmet:
        for entry in entries:
            key = str(entry.get("id") or "")
            wanted[key] = wanted.get(key, 0) + 1
    groups: dict = {}
    for card, entries in zip(queued, unmet):
        row = _row(title=_title(card), card_id=str(card.get("id") or ""),
                   since=_number(card.get("queued_at")),
                   project=_text(card.get("project")), press="open")
        unblocks = 0
        if entries:
            head = max(entries, key=lambda e: wanted[str(e.get("id") or "")])
            key = ("dep", str(head.get("id") or ""))
            name = _text(head.get("title")) or "a card"
            title = f"Waits for: {name}"
            if head.get("word") == board_queue.MERGE_PENDING_WORD:
                title += " to be merged"
            others = [_text(e.get("title")) or "a card"
                      for e in entries if e is not head]
            if others:
                row["note"] = "also waits for " + " and ".join(others)
            else:
                unblocks = 1
        else:
            limit = int(_number(card.get("parallel_limit")))
            full = (limit > 0
                    and running.get(_text(card.get("project")), 0) >= limit
                    and not board_queue.is_scout(card))
            title = FREE_SLOT if full else (
                _text(card.get("queue_reason")) or "Queued")
            key = ("slot", "") if full else ("why", title)
        group = groups.setdefault(key, {
            "title": title, "unblocks": 0, "count": 0, "rows": [],
            "slot": key[0] == "slot", "at": len(groups)})
        group["unblocks"] += unblocks
        group["count"] += 1
        group["rows"].append(row)
    ordered = sorted(groups.values(), key=lambda g: (
        g["slot"], -g["unblocks"], g["at"]))
    left = QUEUE_ROWS
    out = []
    for group in ordered:
        shown = group["rows"][:left]
        left -= len(shown)
        if shown or group["slot"]:
            out.append({"title": group["title"], "unblocks": group["unblocks"],
                        "count": group["count"], "rows": shown})
    return out, len(queued) - (QUEUE_ROWS - left), len(queued)


def _ready(cards: list, rows: dict, coordinating: dict, wanted: set) -> list:
    """Planned cards that wait for a place in the queue: in board order."""
    out = []
    for card in cards:
        cid = str(card.get("id") or "")
        if (card.get("column_name") != "backlog"
                or card.get("queue_state") == "queued"
                or card.get("kind") in ("goal",)
                or str(card.get("link_state") or "") in board.LIVE_RUN_STATES
                or str(card.get("refine_state") or "") in board.LIVE_RUN_STATES
                or not _text(card.get("plan_path"))
                or not (cid in coordinating or cid in wanted)):
            continue
        out.append(_row(title=_title(card), card_id=cid,
                        who=_who(card, rows, coordinating),
                        project=_text(card.get("project")), press="open"))
    return out


def _full_queue(cards: list, ready: list) -> int:
    """The limit a ready row's Start would meet, 0 when none would: each row
    is judged against its own kind's limit, waiting or ready."""
    queued: dict = {}
    waits: dict = {}
    for card in cards:
        waits[str(card.get("id") or "")] = board_queue.waits_on_a_card(card)
        if card.get("queue_state") == "queued":
            key = (_text(card.get("project")),
                   board_queue.waits_on_a_card(card))
            queued[key] = queued.get(key, 0) + 1
    for row in ready:
        waiting = waits.get(str(row.get("card_id") or ""), False)
        limit = (board.MAX_WAITING_PER_PROJECT if waiting
                 else board.MAX_QUEUED_PER_PROJECT)
        if queued.get((row.get("project", ""), waiting), 0) >= limit:
            return limit
    return 0


def _planning(cards: list, rows: dict, coordinating: dict) -> list:
    out = []
    for card in cards:
        cid = str(card.get("id") or "")
        if card.get("column_name") == "done":
            continue
        refining = str(card.get("refine_state") or "") in board.LIVE_RUN_STATES
        if not (refining or (chief.needs_plan(card) and cid in coordinating)):
            continue
        out.append(_row(
            title=_title(card), card_id=cid,
            session_id=str(card.get("refine_session_id") or ""),
            who=_who(card, rows, coordinating, "refine_session_id"),
            project=_text(card.get("project")), press="open"))
    return out


def _all_rows(body: dict) -> list:
    out = []
    for section in ("needs", "building", "merging", "ready", "planning"):
        out.extend(body[section])
    for group in body["queue"]:
        out.extend(group["rows"])
    return out


def _size(body: dict) -> int:
    return len(json.dumps(body))


def _rev(body: dict) -> str:
    return hashlib.sha1(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]


def compose(facts: dict) -> dict:
    """`{"rev", "body", "counts"}` from the facts: `cards`, `rows`
    (`{session_id: (bucket, row)}`), `needs` (`bearings.call_entries`),
    `coordinating`, `wanted`, `steps` (`{card_id: newest report}`) and
    `last_merge`. `unreadable` alone composes a body that only says so."""
    if facts.get("unreadable"):
        body = {"unreadable": UNREADABLE, "counts": {}}
        return {"rev": _rev(body), "body": body, "counts": {}}
    cards = [c for c in facts.get("cards") or () if isinstance(c, dict)]
    rows = facts.get("rows") or {}
    coordinating = facts.get("coordinating") or {}
    steps = facts.get("steps") or {}
    entries = list(facts.get("needs") or ())
    titles = {str(c.get("session_id")): (str(c.get("id") or ""), _title(c))
              for c in cards
              if c.get("session_id") and c.get("column_name") != "done"}
    waiting: set = set()
    for entry in entries:
        item = entry.get("item") or {}
        if entry.get("source") == "session":
            waiting.add(str(item.get("session_id") or ""))
    waiting.discard("")

    needs = [_needs_row(e, titles) for e in entries]
    built = _building(cards, rows, coordinating, steps, waiting)
    building = [row for _, row in built]
    merging = _merging(cards)
    queue, queue_more, queued_total = _queue(cards)
    ready = _ready(cards, rows, coordinating, set(facts.get("wanted") or ()))
    planning = _planning(cards, rows, coordinating)

    full = _full_queue(cards, ready)

    body = {
        "needs": needs[:NEEDS_ROWS],
        "needs_more": max(0, len(needs) - NEEDS_ROWS),
        "building": building, "building_more": 0, "free": 0,
        "merging": merging, "merging_more": 0,
        "queue": queue, "queue_more": queue_more,
        "ready": ready[:READY_ROWS],
        "ready_more": max(0, len(ready) - READY_ROWS), "full": full,
        "planning": planning[:PLANNING_ROWS],
        "planning_more": max(0, len(planning) - PLANNING_ROWS),
    }

    projects = {r.get("project") for r in _all_rows(body) if r.get("project")}
    held = sum(1 for card, _ in built if card.get("work_active"))
    slots = 0
    if len(projects) == 1:
        name = next(iter(projects))
        slots = max((int(_number(c.get("parallel_limit"))) for c in cards
                     if _text(c.get("project")) == name), default=0)
    body["free"] = max(0, slots - held) if slots else 0
    counts = {"needs": len(needs), "building": len(building), "held": held,
              "slots": slots, "merging": len(merging), "queued": queued_total,
              "ready": len(ready), "planning": len(planning)}
    body["counts"] = counts
    if len(projects) <= 1:
        for row in _all_rows(body):
            row.pop("project", None)

    if not any(counts[k] for k in ("needs", "building", "merging", "queued",
                                   "ready", "planning")):
        limits = {_text(c.get("project")): int(_number(c.get("parallel_limit")))
                  for c in cards if c.get("parallel_limit")}
        line = (f"All {next(iter(limits.values()))} slots free"
                if len(limits) == 1 else "All slots free")
        body["empty"] = {"line": line,
                         "merge_at": _number(facts.get("last_merge"))}

    # Past the bound, rows go and every count stays: each one that goes is
    # in its section's "+N more".
    for section in ("planning", "ready", "merging", "building", "needs"):
        while body[section] and _size(body) > BODY_BYTES:
            body[section].pop()
            body[f"{section}_more"] += 1
    for group in reversed(body["queue"]):
        while group["rows"] and _size(body) > BODY_BYTES:
            group["rows"].pop()
            body["queue_more"] += 1

    return {"rev": _rev(body), "body": body, "counts": dict(counts)}


# --- the words: for an app that draws no card, copy and reading aloud -------


def clock(at: float) -> str:
    return time.strftime("%H:%M", time.localtime(_number(at)))


def older(at: float) -> str:
    """What an older mark says: its time, and where the newest is."""
    return f"Work in hand, as of {clock(at)}. The newest is below."


def _line(row: dict) -> str:
    said = [_STATE_WORDS.get(row.get("state", ""), ""), row.get("who", ""),
            row.get("note", ""), row.get("project", "")]
    tail = ", ".join(s for s in said if s)
    return f"- {row.get('title', '')}" + (f" ({tail})" if tail else "")


def plain(got: dict, at: float) -> str:
    """The same facts as dated text: a sentence of counts, then the names."""
    body = got.get("body") or {}
    counts = got.get("counts") or {}
    if body.get("unreadable"):
        return f"Work in hand, as of {clock(at)}: {body['unreadable']}"
    empty = body.get("empty")
    if empty:
        line = empty.get("line") or "All slots free"
        if empty.get("merge_at"):
            line += f", the last merge landed at {clock(empty['merge_at'])}"
        return (f"Work in hand, as of {clock(at)}: nothing running, nothing "
                f"queued. {line}.")
    said = []
    for key, one, many in (
            ("needs", "needs you", "need you"),
            ("building", "building", "building"),
            ("merging", "merging", "merging"), ("queued", "queued", "queued"),
            ("ready", "ready to queue", "ready to queue"),
            ("planning", "being planned", "being planned")):
        n = counts.get(key) or 0
        if n:
            said.append(f"{n} {one if n == 1 else many}")
    out = [f"Work in hand, as of {clock(at)}: {', '.join(said)}."]

    def section(head, rows, more=0, words="more"):
        if not rows and not more:
            return
        out.append("")
        out.append(f"{head}:")
        out.extend(_line(r) for r in rows)
        if more:
            out.append(f"+{more} {words} \u00b7 {OPEN_BOARD}")

    section("Needs you", body.get("needs"), body.get("needs_more"))
    section("Building", body.get("building"), body.get("building_more"))
    section("Merge line", body.get("merging"), body.get("merging_more"))
    if counts.get("queued"):
        out.extend(["", "Queue:"])
        for group in body.get("queue") or ():
            out.append(f"{group['title']}"
                       + (f" \u00b7 {group['count']}" if not group["rows"] else ""))
            out.extend(_line(r) for r in group["rows"])
        if body.get("queue_more"):
            out.append(f"+{body['queue_more']} more waiting \u00b7 {OPEN_BOARD}")
    section("Ready to queue", body.get("ready"), body.get("ready_more"))
    section("Being planned", body.get("planning"), body.get("planning_more"))
    return "\n".join(out)


def analytics_counts(counts: dict) -> dict:
    return {k: min(MAX_COUNT, int(counts.get(k) or 0))
            for k in ("needs", "building", "merging", "queued", "ready",
                      "planning")}


class PageWork:
    """What one conversation page does about the work card: the `work` key a
    new app gets, and the words and counts on every marked turn.

    `newest` is the journal's newest mark (`seq`), `noted` the in-memory
    `{(journal key, seq): counts}`, `placed` called once per mark when its
    counts are first noted."""

    def __init__(self, got: dict, newest: int, want: str, noted: dict,
                 now: float, placed: Optional[Callable] = None) -> None:
        self.got = got
        self.newest = newest
        self.noted = noted
        self.now = now
        self.placed = placed
        #: The page's `work` key, None for an app that did not ask.
        self.extra: Optional[dict] = None
        if want:
            self.extra = {"rev": got["rev"], "at": float(now // 60 * 60)}
            if want != got["rev"]:
                self.extra["body"] = got["body"]

    def apply(self, key: str, turn: dict) -> None:
        shape = turn.get("shape") or {}
        if shape.get("kind") != "work":
            return
        seq = turn.get("seq")
        ts = _number(turn.get("ts"))
        noted = self.noted.get((key, seq))
        if (noted is None and seq == self.newest and self.got["counts"]
                and 0 <= self.now - ts <= COUNTS_WINDOW_SECONDS):
            noted = self.noted[(key, seq)] = dict(self.got["counts"])
            while len(self.noted) > MAX_NOTED:
                self.noted.pop(next(iter(self.noted)), None)
            if self.placed is not None:
                self.placed(noted)
        if noted is not None:
            shape["counts"] = noted
        words = (plain(self.got, self.now) if seq == self.newest
                 else older(ts or self.now))
        above = str(shape.get("above") or "")
        turn["text"] = f"{above}\n\n{words}" if above else words
