"""The Bearings digest: four fixed sections, composed once on the daemon.

Pure. Stdlib plus `chief`, `inbox_ack`, `live_activity`, `merges` and
`board_queue`'s open-project rule. No I/O, no clock of its own (`now` is a
parameter), nothing imported from `daemon`. Lead Agents and the phone read
the same body; neither composes it.

Four sections, always in `SECTIONS` order, each always present: an empty
one carries its sentence rather than disappearing. A digest is a complete
snapshot, never a delta. Needs your call admits only actionable entries
(the Inbox's five wire kinds plus a closed card awaiting review).

Worst case `MAX_ITEMS` × 4 × `MAX_WORDS` is well under `CARD_SYNC_MAX_BYTES`
(300_000); there is no second cap here.
"""

from __future__ import annotations

from . import board_queue, chief, inbox_ack, live_activity, merges
from .board_queue import in_open_projects

SECTIONS = (
    ("needs_your_call", "Needs your call", "Nobody needs your call."),
    ("recently_landed", "Recently landed", "Nothing has landed lately."),
    ("underway", "Underway", "Nothing is underway."),
    ("coming_next", "Coming next", "Nothing is lined up next."),
)

LANDED_KINDS = ("card_done", "card_plan_attached", "card_plan_approved")

#: Rank of Needs your call, most urgent first.
CALL_KINDS = (
    "permission", "question", "decision", "ended_work", "manual_check",
    "waiting",
    "awaiting_review",
)

MAX_ITEMS = 40
MAX_EVENTS = 200
MAX_WORDS = 160

ITEM_KEYS = ("text", "kind", "card_id", "session_id", "project", "at")

_BUCKET_STATE = {
    "running": "working",
    "waiting": "waiting on you",
    "sleeping": "asleep",
}


def compose(*, snapshot, prompts, notified, cards, acks, events,
            diary_available, since=None, now, skip_sessions=(),
            queue=None, chief_on=False, projects=(), asks=(0, 0)) -> dict:
    """One digest. Equal inputs produce equal dicts and equal ``text``.
    ``queue`` is the awake question queue; None where it could not be read,
    and then no number of decisions is stated. ``asks`` is how many permission
    prompts and questions are open on screen, for the same line.
    ``projects`` is the board's published open projects; only Coming next
    reads it, the other sections and the tally count every card."""
    skip = _skip_set(skip_sessions)
    tally_counts = tally(snapshot, cards)
    sections = [
        _section("needs_your_call", needs_your_call(
            snapshot, prompts, notified, cards, acks, skip, queue, chief_on)),
        _section("recently_landed", recently_landed(events, since)),
        _section("underway", underway(
            snapshot, cards, skip,
            _his_to_merge(cards, acks, queue) if chief_on else ())),
        _section("coming_next", coming_next(cards, projects)),
    ]
    return {
        "available": True,
        "generated_at": now,
        "since": since,
        "diary_available": bool(diary_available),
        "tally": tally_counts,
        "sections": sections,
        "text": render(sections, tally=tally_counts,
                       waiting="" if queue is None
                       else chief.waiting_line(queue, *asks)),
    }


def render(sections, tally=None, waiting: str = "") -> str:
    """``## <title>`` then items or the empty sentence, trailing newline.

    Given a ``tally``, its line, then ``waiting``'s where given, and a blank
    line come before the first section.
    """
    blocks = []
    if tally is not None:
        blocks.append("\n".join(filter(None, (tally_line(tally), waiting))))
    for section in sections or ():
        title = str(section.get("title") or "")
        items = section.get("items") or []
        lines = [f"## {title}"]
        if items:
            for item in items:
                lines.append(f"- {item.get('text') or ''}")
        else:
            lines.append(str(section.get("empty") or ""))
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def needs_your_call(snapshot, prompts, notified, cards, acks,
                    skip_sessions=(), queue=(),
                    chief_on=False) -> list[dict]:
    """Actionable waiters only: permission, question, look, check, stopped,
    awaiting review, and the awake items of the person's question queue.
    Nothing FYI."""
    return [entry["item"] for entry in call_entries(
        snapshot, prompts, notified, cards, acks, skip_sessions, queue,
        chief_on)]


def call_entries(snapshot, prompts, notified, cards, acks,
                 skip_sessions=(), queue=(), chief_on=False) -> list[dict]:
    """`needs_your_call` before it is rendered, in the same order: each entry
    holds the digest's `item` and where it came from (`source` `session` /
    `queue` / `card`), for the work card (`work_in_hand.py`)."""
    snapshot = snapshot or {}
    prompts = prompts or {}
    skip = _skip_set(skip_sessions)
    ack_set = _ack_set(acks)
    rows = _row_map(snapshot)
    items: list[tuple[int, tuple, str, dict]] = []
    extras: dict[int, dict] = {}

    for waiter in live_activity.waiters(snapshot, prompts, notified, cards):
        sid = str(waiter.get("session_id") or "")
        if not sid or sid in skip:
            continue
        if waiter.get("card_id"):
            # A parked decision's face: the card's own entry below says it.
            continue
        kind = str(waiter.get("kind") or "")
        wire = "waiting" if kind == "attention" else kind
        if wire not in ("permission", "question", "waiting"):
            continue
        found = rows.get(sid)
        row = found[1] if found else waiter
        who = _who(row)
        if wire == "permission":
            prompt = prompts.get(sid) if isinstance(prompts.get(sid), dict) else {}
            tool = str((prompt or {}).get("tool_name") or "a tool").strip() or "a tool"
            description = str((prompt or {}).get("description") or "").strip()
            text = f"{who} wants to run {tool}"
            if description:
                text += f": {description}"
        elif wire == "question":
            asked = _first_question(row)
            text = f"{who} asked: {asked}" if asked else f"{who} asked"
        else:
            text = f"{who} stopped and is waiting on you{_in(row.get('project'))}"
        fp_kind = inbox_ack.session_kind_and_fp(
            permission=bool(prompts.get(sid)),
            questions=inbox_ack.question_list(row),
            waiting=True,
        )
        if fp_kind and ("s:" + sid, fp_kind[0], fp_kind[1]) in ack_set:
            continue
        item = _item(text=text, kind=wire, session_id=sid,
                     project=str(row.get("project") or ""))
        extras[id(item)] = {"source": "session", "who": who}
        items.append(_rank_item(wire, who, sid, item))

    merge_listed: set[str] = set()
    for ask in queue or ():
        # A card item's card is listed below.
        if not isinstance(ask, dict) or ask.get("source") == "card":
            continue
        ident = str(ask.get("id") or "")
        who = str(ask.get("who") or "").strip() or "an agent"
        if ask.get("ready") == "merge":
            merge_listed.add(str(ask.get("card_id") or ""))
        item = _item(text=f"{who} asks: {ask.get('question') or ''}",
                     kind="question")
        extras[id(item)] = {"source": "queue", "who": who, "ask_id": ident,
                            "title": str(ask.get("question") or ""),
                            "at": ask.get("at")}
        items.append(_rank_item("question", who, ident, item))

    seen_cards: set[str] = set()
    for card in _card_list(cards):
        cid = str(card.get("id") or "")
        if not cid or cid in seen_cards:
            continue
        seen_cards.add(cid)
        title = str(card.get("title") or "").strip() or "a card"
        project = str(card.get("project") or "")
        kind_fp = inbox_ack.card_kind_and_fp(card)
        if kind_fp:
            kind, fp = kind_fp
            if ("c:" + cid, kind, fp) in ack_set:
                continue
            if kind == "decision":
                text = f"{title} is waiting on your decision"
            elif kind == "ended_work":
                text = f"{title}: {board_queue.needs_you_words(card)}"
            else:
                text = f"{title} needs a manual check"
        elif (_awaits_review(card) and not card.get("goal_merging")
              and cid not in merge_listed
              and not _merge_underway(card)
              # The Chief Agent's to have merged while he runs (`underway`).
              and not (chief_on and merges.awaits_press(card))):
            # A card whose Review & merge is already waiting, reviewing or
            # merging is Dark Army's to finish: it shows under Underway,
            # never here, or the Chief proposes pressing it again.
            # A running goal's finished card is Dark Army's to Review &
            # merge (`goal_merging`); it is the person's only once that
            # merge stops, which clears the flag.
            closer = str(card.get("closed_by_name") or "").strip() or "its assistant"
            # A merged close is stamped reviewed by the merge itself
            # (`BoardStore.record_merge`), so what reaches here is finished
            # work nobody has merged or marked reviewed yet — say exactly that.
            stopped = board_queue.stop_mark_kind(card.get("merge_stop_mark"))
            if stopped in board_queue.MERGE_STOP_WORDS:
                tail = ("not merged: "
                        f"{board_queue.MERGE_STOP_WORDS[stopped][0]}")
            elif str(card.get("review_verdict") or "") == "stop":
                tail = f"not merged: {merges.stop_words(card)}"
            else:
                tail = "not merged or marked reviewed yet"
            text = f"{closer} finished {title} — {tail}"
            kind = "awaiting_review"
        else:
            continue
        item = _item(text=text, kind=kind, card_id=cid,
                     session_id=str(card.get("session_id") or ""),
                     project=project)
        extras[id(item)] = {"source": "card", "title": title}
        if kind == "ended_work":
            extras[id(item)]["words"] = board_queue.needs_you_words(card)
        items.append(_rank_item(kind, title, cid, item))

    items.sort(key=lambda row: row[:3])
    return [{**extras[id(row[3])], "item": row[3]}
            for row in items[:MAX_ITEMS]]


def recently_landed(events, since=None) -> list[dict]:
    """Diary rows already newest-first; ``since`` narrows this section alone."""
    out = []
    bound = None if since is None else _finite(since)
    for event in events or ():
        if not isinstance(event, dict):
            continue
        if str(event.get("kind") or "") not in LANDED_KINDS:
            continue
        ts = _finite(event.get("ts"))
        if bound is not None and not (ts > bound):
            continue
        out.append(_item(
            text=str(event.get("text") or ""),
            kind=str(event.get("kind") or ""),
            card_id=str(event.get("card_id") or ""),
            session_id=str(event.get("session_id") or ""),
            project=str(event.get("project") or ""),
            at=ts if ts else None,
        ))
        if len(out) >= MAX_ITEMS:
            break
    return out


_GONE = "its assistant has gone"
_QUEUED = "queued to start again"

#: The four counts of the digest's first line: cards, never sessions.
TALLY_KEYS = ("running", "queued", "stuck", "waiting_on_merge")


def _card_state(card: dict, rows: dict) -> str:
    """What an In progress card's assistant is doing, in Underway's words."""
    sid = str(card.get("session_id") or "")
    bucket_row = rows.get(sid)
    bucket = bucket_row[0] if bucket_row else ""
    link = str(card.get("link_state") or "")
    if str(card.get("queue_state") or "") == "queued":
        return _QUEUED
    if link == "dispatching" or _preparing(card):
        return "starting"
    if card.get("goal_on") and bucket and bucket not in ("running", "waiting"):
        # A running goal's pilot idles between wakes by design: the goal
        # is on, whatever its session is doing right now.
        return "autopilot on, between cards"
    if bucket in _BUCKET_STATE:
        return _BUCKET_STATE[bucket]
    return _GONE


def _preparing(card: dict) -> bool:
    """Whether the card's folder is being prepared for a start."""
    prep = card.get("worktree_prepare")
    return isinstance(prep, dict) and prep.get("state") == "running"


def _waits_to_start(card: dict) -> bool:
    """`board_queue.waits_to_start` read off a published card."""
    return (str(card.get("queue_state") or "") == "queued"
            or _preparing(card))


def _run_stuck(health) -> bool:
    """Whether the run keeps repeating one failing call (`run_health`'s
    `stuck`, absent below three). Its `attention` is also true of a large
    context or many fix rounds, which is a run at work."""
    return bool(isinstance(health, dict) and health.get("stuck"))


def _card_stuck(card: dict, rows: dict) -> bool:
    if _waits_to_start(card):
        return False
    return _card_state(card, rows) == _GONE or _run_stuck(card.get("run_health"))


def tally(snapshot, cards) -> dict:
    """Cards by state: running, queued, stuck and waiting on merge.

    Counts cards (never sessions, so the strip's buckets are not derived a
    second way): In progress is stuck when its assistant has gone or its run
    keeps repeating one failing call, else running; a queued Backlog card is queued; a closed
    Done card not yet reviewed is waiting on merge.
    """
    rows = _row_map(snapshot or {})
    out = {key: 0 for key in TALLY_KEYS}
    for card in _card_list(cards):
        column = str(card.get("column_name") or "")
        if column == "in_progress" and _waits_to_start(card):
            out["queued"] += 1
        elif column == "in_progress":
            out["stuck" if _card_stuck(card, rows) else "running"] += 1
        elif column == "backlog" and str(card.get("queue_state") or "") == "queued":
            out["queued"] += 1
        elif _awaits_review(card):
            out["waiting_on_merge"] += 1
    return out


def tally_line(t) -> str:
    """``Tally: N running · N queued · N stuck · N waiting on merge``."""
    t = t if isinstance(t, dict) else {}

    def count(key):
        try:
            return max(0, int(t.get(key) or 0))
        except (TypeError, ValueError):
            return 0

    return (f"Tally: {count('running')} running · {count('queued')} queued · "
            f"{count('stuck')} stuck · {count('waiting_on_merge')} waiting on merge")


def _his_to_merge(cards, acks, queue) -> list[dict]:
    """The finished cards the Chief Agent has merged without asking: pressable
    (`merges.awaits_press`), with no hand check open and no ready merge filed
    for the person."""
    listed = {str(a.get("card_id") or "") for a in queue or ()
              if isinstance(a, dict) and a.get("ready") == "merge"}
    return [card for card in _card_list(cards)
            if _awaits_review(card) and merges.awaits_press(card)
            and str(card.get("id") or "") not in listed
            and not inbox_ack.card_kind_and_fp(card)]


def underway(snapshot, cards, skip_sessions=(), his=()) -> list[dict]:
    """In-progress cards in board order, then unbound running sessions."""
    snapshot = snapshot or {}
    skip = _skip_set(skip_sessions)
    rows = _row_map(snapshot)
    card_list = _card_list(cards)
    bound_sids = {str(card.get("session_id") or "")
                  for card in card_list if card.get("session_id")}
    refine_of = {}
    for card in card_list:
        rid = str(card.get("refine_session_id") or "")
        if rid:
            refine_of.setdefault(rid, card)

    out: list[dict] = []
    for card in card_list:
        if str(card.get("column_name") or "") != "in_progress":
            continue
        title = str(card.get("title") or "").strip() or "a card"
        project = str(card.get("project") or "")
        sid = str(card.get("session_id") or "")
        bucket_row = rows.get(sid)
        if bucket_row:
            bucket, row = bucket_row
            who = str(row.get("nickname") or "").strip() or "nobody yet"
        else:
            bucket, row = "", None
            who = "nobody yet"
        state = _card_state(card, rows)
        text = f"{who} is on {title}{_in(project)} — {state}"
        health = card.get("run_health") if isinstance(card.get("run_health"), dict) else {}
        klass = str((health or {}).get("class") or "").strip()
        if klass:
            text += f", {klass} run"
        # The last run's warning says nothing about one that waits to start.
        if _run_stuck(health) and not _waits_to_start(card):
            text += ", needs attention"
        out.append(_item(
            text=text, kind="card", card_id=str(card.get("id") or ""),
            session_id=sid, project=project,
        ))
        if len(out) >= MAX_ITEMS:
            return out

    # Finished cards whose Review & merge is already underway: Dark Army is
    # on them, so they are underway, not the person's call.
    for card in card_list:
        if str(card.get("column_name") or "") != "done":
            continue
        words = _merge_underway_words(card)
        if not words:
            continue
        title = str(card.get("title") or "").strip() or "a card"
        project = str(card.get("project") or "")
        out.append(_item(
            text=f"{title}{_in(project)} — {words}", kind="merging",
            card_id=str(card.get("id") or ""),
            session_id=str(card.get("review_session_id") or ""),
            project=project,
        ))
        if len(out) >= MAX_ITEMS:
            return out

    for card in his:
        title = str(card.get("title") or "").strip() or "a card"
        project = str(card.get("project") or "")
        out.append(_item(
            text=(f"{title}{_in(project)} \u2014 finished, waiting for the "
                  "Chief Agent to have it merged"),
            kind="merging", card_id=str(card.get("id") or ""),
            session_id=str(card.get("session_id") or ""), project=project,
        ))
        if len(out) >= MAX_ITEMS:
            return out

    extras: list[tuple[tuple, str, dict]] = []
    for row in snapshot.get("running") or []:
        if not isinstance(row, dict):
            continue
        sid = str(row.get("session_id") or "")
        if not sid or sid in skip or sid in bound_sids:
            continue
        who = _who(row)
        project = str(row.get("project") or "")
        refine_card = refine_of.get(sid)
        if refine_card is not None:
            if str(refine_card.get("column_name") or "") != "prep":
                continue
            title = str(refine_card.get("title") or "").strip() or "a card"
            text = f"{who} is refining {title}{_in(project)}"
            kind = "refining"
            card_id = str(refine_card.get("id") or "")
        else:
            work = str(row.get("card_title") or row.get("name") or "").strip() or "something"
            text = f"{who} is working{_in(project)} on {work}"
            kind = "session"
            card_id = ""
        extras.append((
            live_activity.title_key(who), sid,
            _item(text=text, kind=kind, card_id=card_id, session_id=sid,
                  project=project),
        ))
    extras.sort(key=lambda row: row[:2])
    for _key, _sid, item in extras:
        out.append(item)
        if len(out) >= MAX_ITEMS:
            break
    return out


def coming_next(cards, projects) -> list[dict]:
    """Only cards of `projects`, the board's open ones (`in_open_projects`),
    left out before the list is cut to `MAX_ITEMS`. Queued cards first, by
    project and place in line (`queue_place`), then the rest of Backlog in
    board order. A queued scout is stored in Prep and is listed with the
    queued; any other Prep card has no plan and is not next. A queued card
    without a place sorts as Backlog order has it."""
    rows = in_open_projects(_card_list(cards), projects)
    queued = sorted(
        (c for c in rows
         if str(c.get("queue_state") or "") == "queued"
         and str(c.get("column_name") or "") in ("backlog", "prep")
         and c.get("queue_place")),
        key=lambda c: (str(c.get("project") or ""), int(c["queue_place"])))
    placed = {id(c) for c in queued}
    rest = [c for c in rows if id(c) not in placed
            and str(c.get("column_name") or "") == "backlog"]
    out = []
    for card in queued + rest:
        title = str(card.get("title") or "").strip() or "a card"
        project = str(card.get("project") or "")
        text = f"{title}{_in(project)}"
        if str(card.get("queue_state") or "") == "queued":
            reason = str(card.get("queue_reason") or "").strip()
            if reason:
                text += f" — {reason}"
        else:
            error = str(card.get("dispatch_error") or "").strip()
            if error:
                text += f" — {error}"
        out.append(_item(
            text=text, kind="card", card_id=str(card.get("id") or ""),
            session_id=str(card.get("session_id") or ""),
            project=project,
        ))
        if len(out) >= MAX_ITEMS:
            break
    return out


def _section(key: str, items: list) -> dict:
    _key, title, empty = next(s for s in SECTIONS if s[0] == key)
    return {"key": key, "title": title, "items": items, "empty": empty}


def _item(*, text, kind, card_id="", session_id="", project="", at=None) -> dict:
    return {
        "text": _clip_words(text),
        "kind": str(kind or ""),
        "card_id": str(card_id or ""),
        "session_id": str(session_id or ""),
        "project": str(project or ""),
        "at": at,
    }


def _rank_item(kind: str, title: str, ident: str, item: dict):
    order = CALL_KINDS.index(kind) if kind in CALL_KINDS else len(CALL_KINDS)
    return (order, live_activity.title_key(title), ident, item)


def _who(row) -> str:
    """Nickname, else card title, else name, else "an agent"."""
    if not isinstance(row, dict):
        return "an agent"
    nickname = str(row.get("nickname") or "").strip()
    if nickname:
        return nickname
    title = str(row.get("card_title") or "").strip()
    if title:
        return title
    name = str(row.get("name") or "").strip()
    if name:
        return name
    return "an agent"


def _in(project) -> str:
    project = str(project or "").strip()
    return f" in {project}" if project else ""


def _clip_words(text: str) -> str:
    """Flatten interior newlines, then clip to `MAX_WORDS`.

    `event_log.sentence`'s manner: `" ".join(text.split())` so a description
    that carries `## Recently landed` cannot split `render` into extra
    headings. A clip is the ellipsis alone.
    """
    words = str(text or "").split()
    if len(words) <= MAX_WORDS:
        return " ".join(words)
    return " ".join(words[:MAX_WORDS]) + "…"


def _first_question(row) -> str:
    questions = row.get("questions") if isinstance(row, dict) else None
    if not isinstance(questions, list):
        return ""
    for question in questions:
        if isinstance(question, dict):
            text = str(question.get("text") or "").strip()
            if text:
                return text
    return ""


def _awaits_review(card: dict) -> bool:
    if str(card.get("column_name") or "") != "done":
        return False
    if not str(card.get("closed_by") or ""):
        return False
    return not card.get("reviewed_at")


#: What a Review & merge underway on a card is called in Underway, by the
#: snapshot's `review_merge_phase`, then its `merge_state`.
_MERGE_PHASE_WORDS = {
    "waiting": "Review & merge waiting its turn",
    "reviewing": "Review & merge reviewing",
    "approved": "Review & merge approved, merging",
}
_MERGE_STATE_WORDS = {
    "queued": "merge queued",
    "merging": "merging",
}


def _merge_underway_words(card: dict) -> str:
    """The words for a Review & merge or merge already underway on a card,
    or `""` when none is. Read off the board snapshot's own fields."""
    phase = str(card.get("review_merge_phase") or "")
    if phase in _MERGE_PHASE_WORDS:
        return _MERGE_PHASE_WORDS[phase]
    state = str(card.get("merge_state") or "")
    if state in _MERGE_STATE_WORDS:
        return _MERGE_STATE_WORDS[state]
    if card.get("review_merge_running"):
        return "Review & merge running"
    return ""


def _merge_underway(card: dict) -> bool:
    return bool(_merge_underway_words(card))


def _card_list(cards) -> list:
    return [card for card in (cards or ()) if isinstance(card, dict)]


def _row_map(snapshot: dict) -> dict:
    out = {}
    for bucket in live_activity.LIVE_BUCKETS + ("finished",):
        for row in snapshot.get(bucket) or []:
            if not isinstance(row, dict):
                continue
            sid = str(row.get("session_id") or "")
            if sid and sid not in out:
                out[sid] = (bucket, row)
    return out


def _ack_set(acks) -> set:
    return inbox_ack.ack_set(acks)


def _skip_set(skip_sessions) -> set:
    return {str(sid) for sid in (skip_sessions or ()) if str(sid or "")}


def _finite(value) -> float:
    try:
        stamp = float(value)
    except (TypeError, ValueError):
        return 0.0
    if stamp != stamp or stamp in (float("inf"), float("-inf")):
        return 0.0
    return stamp


__all__ = [
    "SECTIONS", "LANDED_KINDS", "CALL_KINDS", "MAX_ITEMS", "MAX_EVENTS",
    "MAX_WORDS", "ITEM_KEYS",
    "compose", "render", "needs_your_call", "recently_landed", "underway",
    "coming_next", "tally", "tally_line", "TALLY_KEYS",
]
