"""A bounded diary of what happened on this Mac, for the phone to read later.

`/api/state` describes *now*. A run that began, ended, errored or blocked on a
permission ask while the phone was asleep left nothing anybody could read
afterwards — and most of what happens, happens while nobody is looking. This
is the daemon's own append-only journal of those moments, with the display
fields resolved and the sentence composed **at write time**, so every surface
that reads it draws the Mac's own words rather than composing its own.

Three properties, each load-bearing:

* **One file, loaded whole.** `event-log.jsonl` under the state directory
  (`paths._PRIVATE_FILES`, 0600), at most `MAX_ENTRIES` lines and nothing
  older than `RETENTION_SECONDS`. It is read into a `deque` on `open()` and
  reads are answered from memory — `recent()` costs no I/O, which is the
  property that matters for a read fetched behind a poll. One line is
  appended per event. The deque is trimmed on **every** append, so a read
  never sees more than `MAX_ENTRIES` or anything older than a day; the
  *file* is rewritten atomically (`tmp` + `os.replace`) only when an age
  prune dropped something or the on-disk line count has run `PRUNE_SLACK`
  past the cap — never once per append at the cap, which was a full
  rewrite and fsync per event while `recent()` waited on the lock.
* **The sentence is composed here and nowhere else.** `sentence()` is the one
  place a human line about an event is written; the daemon hands in fields
  and the phone shows `text` verbatim. Never an id: `who` is the nickname,
  then the title, then the provider, then "an agent".
* **Nothing secret can get in.** `append` refuses an unknown kind and any
  `FORBIDDEN_KEYS` member at the top level or anywhere inside `detail` — the
  broker's permission row carries `claim`, the channel's carries `port`, and
  a caller that copied `**row` would have leaked one. Callers copy named
  keys; this is the second fence.

The lock covers both the deque and the file, so an append from the executor
and a read from the loop never interleave half a line.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import threading
import time
from collections import deque
from pathlib import Path
from typing import Optional

from .paths import EVENT_LOG_PATH

logger = logging.getLogger(__name__)

#: Nothing older than a day is ever returned or kept.
RETENTION_SECONDS = 86400
#: And never more lines than this, oldest dropped first.
MAX_ENTRIES = 500
#: How far past the cap the *file* may run before it is rewritten. The deque
#: is trimmed on every append; the file is compacted only once it has grown
#: this many surplus lines, so a diary sitting at the cap costs one appended
#: line per event rather than a rewrite of every line.
PRUNE_SLACK = 50

#: Every kind of moment the diary records. `append` refuses anything else.
KINDS = (
    "session_start",
    "session_end",
    "session_error",
    "permission_ask",
    "permission_resolved",
    "card_dispatched",
    "card_done",
    "card_manual",
    # A person recording Passed or Failed on a manual check file — the
    # outcome, never the file's path.
    "card_manual_outcome",
    # A one-way question parked on a card, and the person's answer — the
    # card only, never the question or the answer.
    "card_decision",
    "card_decision_answered",
    # A plan's interview copied onto its card — the card and two counts,
    # never a question or an answer.
    "card_decisions",
    # A person reopened one recorded decision — the card only.
    "card_decision_reopened",
    # A finished card sent back out of Done — whether words came with it,
    # never the words.
    "card_reopened",
    "card_dispatch_failed",
    "card_plan_attached",
    "card_plan_approved",
    # A refinement found nothing to plan and left its reason on the card
    # (`flag_no_work`) — the card only, never the reason.
    "card_no_work",
    # A too-big card split into stages, or a split refused
    # (`docs/card-size.md`): a status, a count and a bool, never a path.
    "card_split",
    "card_work_recorded",
    # A burst of refused knocks at the phone doors (`access_log.py`). The
    # access log holds the whole record; this is the diary's one line so
    # Recently and Catch up mention it.
    "access_burst",
    # Review and merge (`docs/card-worktrees.md`): a landed merge, one that
    # stopped, and a review's verdict. Words only, never a path.
    "card_merged",
    "card_merge_blocked",
    # A merge's checks ended on the merge commit: how, and how long.
    "card_merge_check",
    "card_review_verdict",
    # A landed merge's cleanup card (`merge_cleanup.py`): filed, left out
    # because one already waits, or not writable. Words only.
    "card_cleanup_filed",
    "card_cleanup_skipped",
    "card_cleanup_failed",
    # A review's words for the merge commit had private text or an issue
    # reference replaced (`merges.public_text`): a count and a kind only.
    "merge_body_scrubbed",
    # A step Dark Army was in the middle of when it was restarted and will
    # not repeat (`docs/action-journal.md`). Words only.
    "action_interrupted",
    # The steering queue (`docs/steering-queue.md`): a message that waited
    # through a restart and was not typed, and one that was typed after it.
    # Words are never in the entry.
    "steer_not_delivered",
    "steer_replayed",
    # A person took a waiting message back, or sent an undelivered one again.
    "steer_cancelled",
    "steer_resent",
    # Autopilot's own trouble and acts (`autopilot_view.py`): a pilot swapped
    # for a fresh one, a Review & merge it pressed and was refused, one it
    # started. The goal's card or the goal card itself; words only.
    "autopilot_pilot_swapped",
    "autopilot_merge_refused",
    "autopilot_merge_started",
    # An older card a goal's merged card replaced, closed by autopilot
    # (`daemon_board._close_superseded`).
    "autopilot_card_superseded",
    # A finished scouting whose report is home left Done by itself
    # (`daemon_scouting._clear_scouting`). Its title only.
    "card_scouting_cleared",
    # A goal pilot's wake delivered, and a route call answered
    # (`daemon_board._flush_goal_starts`, `_handle_board_route_request`).
    # A fixed kind, mode and status; never a title or the wake's words.
    "autopilot_pilot_woken",
    "autopilot_route_filed",
    # A goal's thread (`daemon_goal_thread.py`): a post stored, and a held
    # wake that landed, gave up or was dropped. Counts and fixed words only,
    # never the post's text.
    "goal_thread_post",
    "goal_thread_refused",
    "goal_thread_wake",
    # An account hand-off (`account_handoff.py`): a session replaced by one
    # on another Claude account, and one that gave up. Words only.
    "session_handed_off",
    "session_handoff_failed",
    # How a move before the limit ended (the Chief Agent and Lead Agents).
    "session_moved_early",
    # A person's switch of a limited session to the local model: moved, and
    # gave up. Words only.
    "session_switched_local",
    "session_switch_local_failed",
    # The local model (`local_usage.py`, `docs/local-model.md`): a local
    # session that left the fleet, a start refused because Ollama could not
    # serve it, and a finished speed test. Fixed words and numbers only.
    "local_run_ended",
    "local_launch_refused",
    "local_speed_tested",
    # The model router (`router_models.py`, `docs/local-model.md`): its
    # reading changed, a start went through it, a start was refused. Fixed
    # words and numbers only.
    "model_router_changed",
    "router_launch_started",
    "router_launch_refused",
    # Split traffic (`split_proxy.py`): the mode changed. An enum only.
    "local_split_changed",
    # The daily analytics review (`analytics_review.py`): the day's review
    # sent, closed or missed, and each card Lead Agents proposed with its
    # outcome. Counts and fixed words only, never an event name or a title.
    "analytics_review",
    "analytics_proposal",
    # An agent's papercut (`papercut.py`): a fixed status and subject kind
    # only, never the words.
    "papercut_report",
    # Review notes sent from a card's changes (`card_line_notes.py`): a count,
    # a file count and `typed` or `held`. The notes' words are never in it.
    "card_diff_notes",
    # A new card folder that received the person's copy list's items
    # (`docs/card-worktrees.md`, *The copy-on-write copies*). Counts and a
    # fixed word only.
    "card_seeded",
    # A card run's work record shows a taste canvas added or changed
    # (`taste_canvas.made_in`, `docs/agent-pack.md`). Counts and a fixed
    # word only; no path or slug.
    "card_taste_canvas",
    # The "Run with a partner" switch flipped, and what the partner did on a
    # run (`docs/agents.md`, *Running a card with a partner*). A state word,
    # the assistant and counts only; never a path, a brief or a cost amount.
    "card_partner_switched",
    "card_partner_handoffs",
    # The merge-conflict trip (`merge_trip.py`): a project's automatic starts
    # paused, resumed by a person or by itself. A project and counts only,
    # never a title.
    "merge_trip",
    "merge_trip_resumed",
    "merge_trip_healed",
    # Review & merge all on a project's unmerged branches
    # (`DeployVerbsMixin.merge_all_branches`): a count only, never a name.
    "branch_merge_all",
    # Lead Agents tidying the board at the person's word
    # (`BoardVerbsMixin.tidy_cards`): counts only, never an id or a title.
    "board_tidy",
    # A person's (or their Lead's) new score on a queued card, after
    # `update_card` re-placed it: `outcome` is a fixed word, never an id or a
    # title.
    "queue_rescored",
    # A standing loop (`docs/standing-loops.md`): the person renewed it, its
    # week ran out, a day's reading was stored for it, and its pilot was
    # refused a card. Counts and fixed words only, never a project's path.
    "loop_renewed",
    "loop_lapsed",
    "loop_reading",
    "loop_card_refused",
    # The Chief Agent (`docs/chief-agent.md`): a briefing delivered, a card
    # he started, a Review & merge pressed or a Done made on his hand-off,
    # work handed to a delegate, a Lead Agents hand-off press, and a tab
    # opened. Fixed words, a card's title and counts; never a message's words.
    # 21 Dec 2026: these were logged from the start but never listed, so
    # `append` refused every one and the diary had no trace of him.
    "chief_briefing_sent",
    "chief_card_started",
    "chief_card_reviewed",
    "chief_card_done",
    "chief_card_cancelled",
    "chief_waits_changed",
    "chief_delegated",
    "handoff_action",
    "mission_tab_opened",
    # A fast track's start or take back, with the person's word.
    "fast_track_asked",
    # One per Rebuild & restart, saying whose decision it was.
    "app_rebuilt",
    # The terminal keeper (`pty_broker`) stopped, one per stop
    # (`daemon_broker_stop.py`). A cause, a count, the clock time and a
    # force-quit app's name; never a path.
    "terminal_host_stopped",
)

#: Every key an entry may carry. The phone's `LogEntry` decodes exactly these
#: and the drift test imports the tuple, so a key added here without a Swift
#: counterpart fails a test rather than silently going undrawn.
PUBLISHED_KEYS = (
    "id", "ts", "kind", "text", "project", "nickname", "title",
    "session_id", "card_id", "detail",
)

#: Keys that must never appear in an entry, at any depth. `claim` is the
#: permission broker's secret, `port` is the channel's internal address, and
#: the other three are the names a secret is most often stored under.
FORBIDDEN_KEYS = ("claim", "port", "token", "key", "secret")
#: Detail keys kept in the file on this Mac and never handed to a reader:
#: `handoff_action`'s quoted word of the person (`docs/chief-agent.md`, *What a
#: hand-off may do*: written to the diary, never sent anywhere).
PRIVATE_DETAIL_KEYS = ("persons_word",)


def _public(entry: dict) -> dict:
    """A copy of an entry for a reader: its detail without the private keys."""
    detail = {k: v for k, v in dict(entry.get("detail") or {}).items()
              if k not in PRIVATE_DETAIL_KEYS}
    return dict(entry, detail=detail)

#: A permission ask's description is clipped in the sentence, not refused.
MAX_DESCRIPTION_CHARS = 80


# --- the sentence -------------------------------------------------------------

def _duration(seconds) -> str:
    try:
        total = int(float(seconds))
    except (TypeError, ValueError):
        return ""
    if total < 0:
        return ""
    if total < 60:
        return f"{total}s"
    minutes, secs = divmod(total, 60)
    if minutes < 60:
        return f"{minutes}m {secs}s" if secs else f"{minutes}m"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes}m" if minutes else f"{hours}h"


def _who(fields: dict, *, use_title: bool = True) -> str:
    """The subject of a sentence, never an id.

    Session entries fall back to the row's title (the session's own name),
    then the provider. Card entries skip the title — there it is the *card's*
    title, and "the work finished the card the work" is not a sentence — and
    fall back to the tool the card names."""
    nickname = str(fields.get("nickname") or "").strip()
    if nickname:
        return nickname
    if use_title:
        title = str(fields.get("title") or "").strip()
        if title:
            return title
    provider = str(fields.get("provider") or fields.get("tool") or "").strip()
    if provider:
        return provider
    return "an agent"


def _in(project: str) -> str:
    project = str(project or "").strip()
    return f" in {project}" if project else ""


def _autopilot_sentence(kind: str, merged: dict, title: str) -> str:
    """The autopilot kinds' lines. Free text (a refusal's words) has any
    path-shaped token made an ellipsis and is clipped: the diary reaches the
    phone and holds no path."""
    import re
    what = ("merge of the one-way SHIP" if merged.get("one_way")
            else "Review & merge")
    name = title or "a card"
    if kind == "autopilot_pilot_swapped":
        return f"Autopilot swapped the unreachable pilot of {name} for a fresh one"
    if kind == "autopilot_merge_started":
        return f"Autopilot started the {what} of {name}"
    if kind == "autopilot_card_superseded":
        return f"Autopilot closed {name}: a goal card replaced it"
    if kind == "autopilot_pilot_woken":
        return f"Autopilot woke the pilot of {name}"
    if kind == "autopilot_route_filed":
        count = merged.get("count")
        if str(merged.get("status") or "") == "filed" and isinstance(
                count, int):
            return f"The pilot of {name} filed a route of {count} steps"
        return f"The pilot of {name} was refused a route"
    reason = " ".join(str(merged.get("reason") or "").split())
    reason = re.sub(r"(?<![\w.:])(?:~|\.\.?)?/[^\s,;)\]]+", "…", reason)
    if len(reason) > 120:
        reason = reason[:119].rstrip() + "…"
    head = f"Autopilot's {what} of {name} was refused"
    return f"{head} — {reason}" if reason else head


def _loop_sentence(kind: str, merged: dict, title: str) -> str:
    """The standing loop kinds' lines (`docs/standing-loops.md`). Fixed words
    and a count only: a refusal's `reason` is one of a closed set and the
    sentence never carries a path or the pilot's words."""
    name = title or "a loop"
    try:
        count = max(int(merged.get("count") or 0), 0)
    except (TypeError, ValueError):
        count = 0
    if kind == "loop_renewed":
        return f"You kept {name} going for a week"
    if kind == "loop_lapsed":
        plural = "" if count == 1 else "s"
        return (f"{name} paused: its week ran out with {count} open "
                f"card{plural}")
    if kind == "loop_reading":
        return f"{name} took today's reading: {count}"
    why = {
        "lapsed": "its week has run out",
        "cap": "it already has its open cards",
        "week_cap": "it filed its cards for the week",
        "no_reading": "there is no recent reading",
        "in_line": "its number is back in line",
        "duplicate": "another loop keeps the same number",
        "route": "a loop files one card at a time, never a route",
    }.get(str(merged.get("reason") or ""), "its rules turned it away")
    return f"{name} was refused a card: {why}"


_CHIEF_KINDS = ("chief_briefing_sent", "chief_card_started",
                "chief_card_reviewed", "chief_card_done", "chief_delegated",
                "chief_card_cancelled", "chief_waits_changed",
                "handoff_action", "mission_tab_opened")


def _chief_sentence(kind: str, merged: dict, title: str) -> str:
    """The Chief Agent's diary lines. A card's title at most; never the
    words of a briefing, a delegation or the person's quoted word."""
    card = title or "a card"
    if kind == "chief_briefing_sent":
        try:
            count = int(merged.get("count") or 0)
        except (TypeError, ValueError):
            count = 0
        noun = "change" if count == 1 else "changes"
        return f"The Chief Agent was briefed on {count} {noun}"
    if kind == "chief_card_started":
        return f"The Chief Agent started {card}"
    if kind == "chief_card_reviewed":
        return f"Review & merge was pressed for {card} for the Chief Agent"
    if kind == "chief_card_cancelled":
        return f"The Chief Agent cancelled {card}"
    if kind == "chief_waits_changed":
        return f"The Chief Agent changed what {card} waits on"
    if kind == "chief_card_done":
        text = f"{card} was moved to Done on the Chief Agent's hand-off"
        return text + (", with a check left for you"
                       if merged.get("manual_check") else "")
    if kind == "chief_delegated":
        who = ("Support Agents" if merged.get("kind") == "support"
               else "the Delivery Agent" if merged.get("kind") == "delivery"
               else "the Scout Agent" if merged.get("kind") == "scout"
               else "Lead Agents")
        return f"The Chief Agent handed work to {who}"
    if kind == "handoff_action":
        action = str(merged.get("action") or "a press").replace("_", " ")
        on = f" on {title}" if title else ""
        if merged.get("by") == "chief" and action == "message":
            did = "refused" if merged.get("ok") is False else "sent"
            return f"The Chief Agent's message{on} was {did}"
        if merged.get("ok") is False:
            return f"Lead Agents' {action}{on} was refused"
        return f"Lead Agents pressed {action}{on} on the Chief Agent's hand-off"
    tab = {"chief": "The Chief Agent's tab", "support": "A Support Agents tab",
           "local": "A local Lead Agents tab",
           "delivery": "The Delivery Agent's tab", "scout": "The Scout Agent's tab"}.get(
        str(merged.get("kind") or ""), "A Lead Agents tab")
    return f"{tab} was opened"


def _terminal_host_sentence(merged: dict) -> str:
    """Why the terminal keeper stopped, in fixed words: the cause, the clock
    time, a force-quit app's name and the count. Every detail may be absent."""
    reason = str(merged.get("reason") or "unknown")
    when = str(merged.get("when") or "")
    app = str(merged.get("app_name") or "") or "an app"
    count = merged.get("count")
    host = "Dark Army's terminal host"
    if reason == "force_quit":
        text = (f"{app} was force-quit, and macOS closed everything started "
                "alongside it")
    elif reason == "signal":
        number = merged.get("signal")
        said = f" (signal {number})" if number else ""
        text = f"something outside Dark Army ended its terminal host{said}"
    elif reason == "idle":
        text = f"{host} closed by itself: nothing was using it"
    elif reason == "stranded":
        text = f"{host} closed by itself: nothing could reach it any more"
    elif reason == "shutdown":
        text = f"{host} was told to stop"
    elif reason == "kill_switch":
        text = "you pressed the kill switch, which ended " + host
    elif reason == "crashed":
        text = f"{host} crashed"
    elif reason == "exited":
        status = merged.get("exit_code")
        said = f" with exit status {status}" if status is not None else ""
        text = f"{host} ended{said}"
    elif reason == "mac_restart":
        text = f"{host} stopped when the Mac restarted"
    elif str(merged.get("via") or "") == "startup":
        text = (f"{host} stopped while Dark Army was not running, and left "
                "no reason")
    else:
        text = f"{host} stopped and left no reason"
    text = f"At {when} {text}" if when else text[:1].upper() + text[1:]
    if reason == "idle" or not isinstance(count, int):
        return text
    if count <= 0:
        return f"{text}: no agent terminal was open"
    plural = "" if count == 1 else "s"
    return f"{text}: {count} agent terminal{plural} ended"


def sentence(kind: str, **fields) -> str:
    """The one human line about an event. Detail keys may ride either at the
    top level or inside ``detail``; the top level wins on a clash."""
    merged = dict(fields.get("detail") or {})
    merged.update({k: v for k, v in fields.items() if k != "detail"})
    project = merged.get("project", "")
    title = str(merged.get("title") or "").strip()

    if kind == "fast_track_asked":
        card = title or "a card"
        if merged.get("action") == "take_back":
            return f"A fast track of {card} is being taken back"
        return f"A fast track of {card} started"
    if kind == "terminal_host_stopped":
        return _terminal_host_sentence(merged)
    if kind == "app_rebuilt":
        by = {"chief": "the Chief Agent's decision",
              "person_word": "on your word"}.get(
            str(merged.get("decided_by") or ""), "you pressed it")
        return f"Dark Army was rebuilt and restarted: {by}"
    if kind == "session_start":
        return f"{_who(merged)} started{_in(project)}"
    if kind == "session_end":
        text = f"{_who(merged)} finished{_in(project)}"
        duration = _duration(merged.get("duration_seconds"))
        if duration:
            text += f" after {duration}"
        cost = merged.get("cost")
        if isinstance(cost, (int, float)) and cost > 0:
            text += f", ${cost:.2f}"
        reason = str(merged.get("end_reason") or "").strip()
        if reason and reason != "ended":
            text += f" — {reason}"
        return text
    if kind == "session_error":
        if merged.get("reason") == "usage_limit":
            return f"{_who(merged)} stopped on its usage limit{_in(project)}"
        return f"{_who(merged)} hit an API error{_in(project)}"
    if kind == "permission_ask":
        tool = str(merged.get("tool") or "a tool")
        text = f"{_who(merged)} wants to run {tool}"
        description = " ".join(str(merged.get("description") or "").split())
        if description:
            if len(description) > MAX_DESCRIPTION_CHARS:
                description = description[:MAX_DESCRIPTION_CHARS - 1] + "…"
            text += f": {description}"
        return text
    if kind == "permission_resolved":
        tool = str(merged.get("tool") or "a tool")
        outcome = str(merged.get("outcome") or "")
        head = f"{_who(merged)}'s {tool}"
        if outcome in ("allow", "allowed"):
            return f"{head} was allowed"
        if outcome in ("deny", "denied"):
            return f"{head} was denied"
        why = str(merged.get("why") or "").strip()
        return f"{head} lapsed — {why}" if why else f"{head} lapsed"
    if kind == "card_dispatched":
        tool = str(merged.get("tool") or "an assistant")
        return f"{title or 'a card'} started with {tool}{_in(project)}"
    if kind == "card_done":
        closed_by = str(merged.get("closed_by") or "")
        if closed_by == "user":
            return f"{title or 'a card'} was moved to Done by hand"
        if closed_by == "terminal_close":
            # A person pressed Close terminal on the session this card was
            # dispatched from. `closed_by` here is a diary detail key and has
            # never been the store column, which holds a session id.
            return f"{title or 'a card'} was finished when its terminal was closed"
        return f"{_who(merged, use_title=False)} finished the card {title or ''}".rstrip()
    if kind == "card_manual":
        return f"{title or 'a card'} needs a manual check"
    if kind == "card_decision":
        return f"{title or 'a card'} is waiting on your decision"
    if kind == "card_decision_answered":
        return f"you answered the decision on {title or 'a card'}"
    if kind == "card_reopened":
        said = (" and said what should change"
                if merged.get("with_words") else "")
        return f"you reopened {title or 'a card'}{said}"
    if kind == "card_decision_reopened":
        return f"you reopened a decision on {title or 'a card'}"
    if kind == "card_decisions":
        return f"the plan's decisions were recorded on {title or 'a card'}"
    if kind == "card_manual_outcome":
        outcome = str(merged.get("status") or "").strip().lower()
        word = outcome if outcome in ("passed", "failed") else "recorded"
        if outcome == "unchecked":
            # Settled when Review & merge starts, before any merge: the
            # sentence never claims the card merged.
            word = "not checked"
        text = f"{title or 'a card'}: manual check {word}"
        note = " ".join(str(merged.get("note") or "").split())
        if note and note.lower() != "none":
            if len(note) > MAX_DESCRIPTION_CHARS:
                note = note[:MAX_DESCRIPTION_CHARS - 1] + "…"
            text += f" — {note}"
        return text
    if kind == "card_dispatch_failed":
        error = str(merged.get("error") or "").strip()
        head = f"{title or 'a card'} could not start"
        return f"{head} — {error}" if error else head
    if kind == "card_plan_attached":
        return f"{_who(merged, use_title=False)} attached a plan to {title or 'a card'}"
    if kind == "card_no_work":
        return f"{_who(merged, use_title=False)} found nothing to plan for {title or 'a card'}"
    if kind == "card_split":
        if str(merged.get("status") or "") == "split":
            count = merged.get("count")
            many = f"{count} stages" if isinstance(count, int) else "stages"
            return f"{title or 'a card'} was split into {many}"
        return f"A split of {title or 'a card'} was refused"
    if kind == "card_plan_approved":
        return f"somebody approved the plan on {title or 'a card'}"
    if kind == "card_work_recorded":
        # A glance at Recently says a record landed, so nobody has to open
        # the card to find out whether one exists. Dark Army's own observation, and
        # the sentence says so — "wrote down what changed", never "changed".
        who = _who(merged, use_title=False)
        files = merged.get("files")
        head = f"Dark Army wrote down what {who} changed{_in(project)}"
        try:
            count = int(files)
        except (TypeError, ValueError):
            count = -1
        if count == 0:
            return f"{head}: nothing"
        if count > 0:
            return f"{head}: {count} file" + ("s" if count != 1 else "")
        return head
    if kind == "card_merged":
        return f"{title or 'a card'} was merged into the main line{_in(project)}"
    if kind == "card_merge_blocked":
        state = str(merged.get("state") or "")
        word = {"conflict": "stopped on a conflict",
                "checks_failed": "stopped on failed checks"}.get(
                    state, "was turned away")
        return f"The merge of {title or 'a card'} {word}"
    if kind == "card_merge_check":
        word = {"passed": "passed", "failed": "failed",
                "timed_out": "ran out of time",
                "lock_wait": "could not run: the test queue was busy"}.get(
                    str(merged.get("status") or ""), "ended")
        return f"The merge checks of {title or 'a card'} {word}{_in(project)}"
    if kind == "card_cleanup_filed":
        return (f"Dark Army filed a cleanup card after "
                f"{title or 'a card'} was merged{_in(project)}")
    if kind == "card_cleanup_skipped":
        return (f"Dark Army filed no cleanup card after "
                f"{title or 'a card'} was merged: one already waits"
                f"{_in(project)}")
    if kind == "card_cleanup_failed":
        return (f"Dark Army could not file the cleanup card after "
                f"{title or 'a card'} was merged{_in(project)}")
    if kind == "merge_body_scrubbed":
        return (f"Dark Army cleaned private text out of the review of "
                f"{title or 'a card'}{_in(project)}")
    if kind == "card_review_verdict":
        verdict = str(merged.get("verdict") or "").upper()
        word = {"SHIP": "ship it", "STOP": "stop"}.get(verdict, "no verdict")
        gaps = str(merged.get("missing") or "").strip()
        if verdict == "SHIP" and gaps:
            return (f"The review of {title or 'a card'} says ship it but left "
                    f"out {gaps}, so nothing merged")
        if verdict == "SHIP" and str(merged.get("door") or "") == "one-way":
            return (f"The review of {title or 'a card'} says ship it — a "
                    "one-way change, merging as you pressed")
        return f"The review of {title or 'a card'} says {word}"
    if kind == "action_interrupted":
        from .action_journal import INTERRUPTED_WORDS
        words = INTERRUPTED_WORDS.get(str(merged.get("kind") or ""), "an action")
        who = str(merged.get("nickname") or "").strip()
        if not who:
            return f"{words[:1].upper()}{words[1:]} was interrupted by a Dark Army restart"
        return f"{who}: {words} interrupted by a Dark Army restart"
    if kind in ("steer_not_delivered", "steer_replayed"):
        from .steering import WORDS
        what = WORDS.get(str(merged.get("kind") or ""), "a message")
        source = "the phone" if str(merged.get("source") or "") == "phone" \
            else "the Mac"
        who = str(merged.get("nickname") or "").strip() or "a session"
        if kind == "steer_replayed":
            return (f"{who}: {what} from {source} was typed after Dark Army "
                    "restarted")
        text = (f"{who}: {what} from {source} was not delivered \u2014 Dark "
                "Army restarted before typing it")
        why = str(merged.get("why") or "").strip()
        return f"{text} ({why})" if why else text
    if kind in ("steer_cancelled", "steer_resent"):
        from .steering import WORDS
        what = WORDS.get(str(merged.get("kind") or ""), "a message")
        source = "the phone" if str(merged.get("source") or "") == "phone" \
            else "the Mac"
        who = str(merged.get("nickname") or "").strip() or "a session"
        did = ("was cancelled before it was typed"
               if kind == "steer_cancelled" else "was sent again")
        return f"{who}: {what} from {source} {did}"
    if kind in ("autopilot_pilot_swapped", "autopilot_merge_refused",
                "autopilot_merge_started", "autopilot_card_superseded",
                "autopilot_pilot_woken", "autopilot_route_filed"):
        return _autopilot_sentence(kind, merged, title)
    if kind == "card_scouting_cleared":
        return (f"Cleared the finished scouting {title or 'of a page'}; its "
                "ideas are on the Scouting page")
    if kind == "goal_thread_post":
        def _n(key: str) -> int:
            try:
                return max(int(merged.get(key) or 0), 0)
            except (TypeError, ValueError):
                return 0
        who = {"pilot": "The pilot", "person": "A person"}.get(
            str(merged.get("poster") or ""), "A card")
        woken, told = _n("woken"), _n("told")
        text = f"{who} posted on the thread of {title or 'a goal'}"
        if woken or told:
            text += f", woke {woken} and told {told}"
        return text
    if kind == "goal_thread_refused":
        who = "The pilot's" if str(merged.get("poster") or "") == "pilot" \
            else "A card's"
        return (f"{who} post on the thread of {title or 'a goal'} was "
                "refused: it was over its hourly limit")
    if kind == "goal_thread_wake":
        outcome = str(merged.get("outcome") or "")
        return {
            "typed": f"A held wake on the thread of {title or 'a goal'} "
                     "was typed",
            "gave_up": f"A held wake on the thread of {title or 'a goal'} "
                       "gave up: the card never stopped",
        }.get(outcome, f"A held wake on the thread of {title or 'a goal'} "
                       "was dropped")
    if kind == "card_seeded":
        try:
            count = int(merged.get("count") or 0)
        except (TypeError, ValueError):
            count = 0
        if str(merged.get("status") or "") == "unsupported_disk":
            return ("A new card folder got no copied packages \u2014 its "
                    "project is not on an APFS disk")
        plural = "" if count == 1 else "s"
        return f"A new card folder received {count} copied item{plural}"
    if kind == "card_taste_canvas":
        who = _who(merged, use_title=False)
        if str(merged.get("status") or "") == "new":
            return f"{who} made a taste canvas{_in(project)}"
        return f"{who} updated the taste canvas{_in(project)}"
    if kind == "card_partner_switched":
        state = "on" if str(merged.get("state") or "") == "on" else "off"
        return f"A person turned the partner {state} for {title or 'a card'}"
    if kind == "card_partner_handoffs":
        try:
            count = int(merged.get("count") or 0)
        except (TypeError, ValueError):
            count = 0
        noun = "check loop" if count == 1 else "check loops"
        return f"The partner took {count} {noun} on {title or 'a card'}"
    if kind in ("merge_trip", "merge_trip_resumed", "merge_trip_healed"):
        where = str(project or "").strip() or "a project"
        if kind == "merge_trip_healed":
            return (f"Automatic starts in {where} resumed by themselves: the "
                    "stopped cards have merged")
        if kind == "merge_trip_resumed":
            return f"Automatic starts in {where} resumed"
        try:
            count = int(merged.get("count") or 0)
        except (TypeError, ValueError):
            count = 0
        return (f"Automatic starts in {where} paused: {count} of the last 5 "
                "merges stopped")
    if kind == "branch_merge_all":
        where = str(project or "").strip() or "a project"
        try:
            count = int(merged.get("count") or 0)
        except (TypeError, ValueError):
            count = 0
        noun = "branch" if count == 1 else "branches"
        return f"A person started merging all {count} {noun} in {where}"
    if kind == "board_tidy":
        def _n(key):
            try:
                return int(merged.get(key) or 0)
            except (TypeError, ValueError):
                return 0
        return (f"Lead Agents tidied the board: {_n('removed')} removed, "
                f"{_n('count')} re-scored")
    if kind == "queue_rescored":
        outcome = str(merged.get("outcome") or "")
        if outcome == "moved":
            return "A queued card's new score moved it in its project's line"
        if outcome == "missed":
            return ("A queued card's new score could not move it: it had "
                    "already left the line")
        return "A queued card's new score kept its place in its project's line"
    if kind in ("loop_renewed", "loop_lapsed", "loop_reading",
                "loop_card_refused"):
        return _loop_sentence(kind, merged, title)
    if kind in _CHIEF_KINDS:
        return _chief_sentence(kind, merged, title)
    if kind == "analytics_review":
        status = str(merged.get("status") or "")
        reason = str(merged.get("reason") or "").replace("_", " ")
        try:
            count = int(merged.get("count") or 0)
        except (TypeError, ValueError):
            count = 0
        if status == "sent":
            return "The daily analytics review was sent to Lead Agents"
        if status == "closed":
            plural = "" if count == 1 else "s"
            return (f"The daily analytics review closed with {count} "
                    f"suggested card{plural}")
        text = ("The daily analytics review failed"
                if status == "failed" else "The daily analytics review was missed")
        return f"{text} ({reason})" if reason else text
    if kind == "analytics_proposal":
        status = str(merged.get("status") or "")
        kind_word = str(merged.get("kind") or "")
        what = f"a {kind_word} card" if kind_word else "a card"
        return {
            "filed": f"The daily analytics review filed {what} in Prep",
            "duplicate": f"The daily analytics review's {kind_word or 'card'} "
                         "suggestion repeated one already on the board",
            "capped": "The daily analytics review hit its three-card limit "
                      "for a project",
        }.get(status, f"The daily analytics review's {kind_word or 'card'} "
                      "suggestion was refused")
    if kind == "papercut_report":
        status = str(merged.get("status") or "")
        kind_word = str(merged.get("kind") or "")
        about = ("something else" if kind_word in ("", "other")
                 else f"a {kind_word}")
        text = {
            "filed": f"An agent filed a papercut about {about}",
            "folded": "An agent's papercut was added to the card already "
                      "on the board",
            "capped": "An agent's papercut was over its limit",
        }.get(status, "An agent's papercut was turned down")
        if merged.get("mirror") in ("filed", "folded"):
            text += " — also sent to Dark Army's own board"
        return text
    if kind == "card_diff_notes":
        try:
            count = int(merged.get("count") or 0)
        except (TypeError, ValueError):
            count = 0
        plural = "" if count == 1 else "s"
        what = f"{count} review note{plural} on {title or 'a card'}"
        if str(merged.get("status") or "") == "held":
            return f"{what} {'is' if count == 1 else 'are'} waiting for its next run"
        return f"{what} {'was' if count == 1 else 'were'} sent to its agent"
    if kind == "local_run_ended":
        if str(merged.get("status") or "") == "errors":
            return "A session on the local model ended with errors"
        return "A session on the local model finished"
    if kind == "local_launch_refused":
        why = ("Ollama was not running"
               if str(merged.get("reason") or "") == "down"
               else "Ollama did not list that model")
        return f"A start on the local model was refused: {why}"
    if kind == "model_router_changed":
        state = str(merged.get("state") or "")
        words = {"off": "The model router was switched off",
                 "down": "The model router is not answering",
                 "needs_key": "The model router asks for a client key",
                 "no_model": "The model router answers but lists no model",
                 "up": "The model router is answering"}
        return words.get(state, "The model router changed")
    if kind == "local_split_changed":
        words = {"off": "Split traffic was switched off: everything goes to Anthropic",
                 "background": "Quick background turns now run on the local model",
                 "helpers": "Background turns and helpers now run on the local model"}
        return words.get(str(merged.get("mode") or ""),
                         "Split traffic changed")
    if kind == "router_launch_started":
        return "An agent was started through the model router"
    if kind == "router_launch_refused":
        why = {"off": "it is switched off",
               "down": "it was not answering"}.get(
                   str(merged.get("reason") or ""),
                   "it did not offer that model")
        return f"A start through the model router was refused: {why}"
    if kind == "local_speed_tested":
        if str(merged.get("status") or "") == "ok":
            return "The local model's speed was measured"
        return "The local model's speed test did not finish"
    if kind == "session_switched_local":
        return f"{_who(merged)} was moved to the local model after its usage limit"
    if kind == "session_switch_local_failed":
        reason = str(merged.get("reason") or "").replace("_", " ")
        text = f"The switch of {_who(merged)} to the local model stopped"
        return f"{text} ({reason})" if reason else text
    if kind in ("session_handed_off", "session_handoff_failed"):
        mode = str(merged.get("mode") or "")
        why = {"five_hour": "its five-hour limit",
               "seven_day": "its seven-day limit",
               "rate_limit": "its usage limit"}.get(mode, "a hand-off by hand")
        if kind == "session_handed_off":
            if mode == "approaching":
                return (f"{_who(merged)} was moved to another account before "
                        "its limit")
            return f"{_who(merged)} was handed to another account at {why}"
        reason = str(merged.get("reason") or "").replace("_", " ")
        text = f"The hand-off of {_who(merged)} to another account stopped"
        return f"{text} ({reason})" if reason else text
    if kind == "session_moved_early":
        if str(merged.get("outcome") or "") == "moved":
            return (f"{_who(merged)} was moved to another account before its "
                    "limit")
        reason = str(merged.get("reason") or "").replace("_", " ")
        text = f"The early move of {_who(merged)} to another account stopped"
        return f"{text} ({reason})" if reason else text
    if kind == "access_burst":
        # `door` is the label (`access_log.door_label`, "Wi-Fi") and the
        # sentence supplies the noun; `peer` is an address or a paired
        # device id, never a key or a channel id.
        peer = str(merged.get("peer") or "").strip() or "an unknown source"
        door = str(merged.get("door") or "").strip() or "phone"
        try:
            count = int(merged.get("count") or 0)
        except (TypeError, ValueError):
            count = 0
        try:
            window = int(merged.get("window_seconds") or 0)
        except (TypeError, ValueError):
            window = 0
        minutes = max(1, (window + 59) // 60)
        plural = "s" if minutes != 1 else ""
        return (f"Dark Army refused {count} connection attempts from {peer} "
                f"at the {door} door in {minutes} minute{plural}")
    return ""


# --- the store -----------------------------------------------------------------

def _has_forbidden(value, depth: int = 0) -> Optional[str]:
    """The first forbidden key found anywhere in ``value``, or None."""
    if depth > 8:
        return None
    if isinstance(value, dict):
        for k, v in value.items():
            if str(k) in FORBIDDEN_KEYS:
                return str(k)
            hit = _has_forbidden(v, depth + 1)
            if hit:
                return hit
    elif isinstance(value, (list, tuple)):
        for v in value:
            hit = _has_forbidden(v, depth + 1)
            if hit:
                return hit
    return None


def _plain(value):
    """JSON-safe copy of a detail value; anything exotic becomes its str."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_plain(v) for v in value]
    return str(value)


class EventLog:
    """The diary. `open()` before use; every method is thread-safe."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self._path = Path(path) if path is not None else EVENT_LOG_PATH
        self._lock = threading.Lock()
        self._entries: deque = deque()
        #: Lines on disk, which runs ahead of `len(self._entries)` between
        #: rewrites; the rewrite rule reads it, nothing else does.
        self._lines = 0
        self._closed = False

    @property
    def path(self) -> Path:
        return self._path

    # -- lifecycle --

    def open(self) -> None:
        """Load the file — tolerating a truncated last line and unknown keys —
        then prune. A file that will not parse at all is started afresh."""
        entries: list = []
        lines = 0
        try:
            with open(self._path, "r", encoding="utf-8") as fh:
                for line in fh:
                    lines += 1
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue        # a half-written tail, or noise
                    if not isinstance(row, dict) or "id" not in row:
                        continue
                    entries.append({k: row[k] for k in PUBLISHED_KEYS if k in row})
        except FileNotFoundError:
            pass
        except OSError:
            logger.warning("event log unreadable; starting empty", exc_info=True)
        entries.sort(key=lambda e: float(e.get("ts") or 0.0))
        with self._lock:
            self._entries = deque(entries)
            self._lines = lines
            self._closed = False
            # Anything the load dropped — too old, over the cap — is rewritten
            # out at once, so the file on disk is the diary from the start.
            if any(self._prune_locked()):
                self._rewrite()

    def close(self) -> None:
        with self._lock:
            self._closed = True

    # -- writes --

    def append(self, kind: str, **fields) -> Optional[dict]:
        """Record one moment. Returns the entry, or None on a refusal."""
        if kind not in KINDS:
            logger.warning("event log refused unknown kind %r", kind)
            return None
        hit = _has_forbidden(fields)
        if hit:
            logger.warning("event log refused a %s entry carrying %r", kind, hit)
            return None
        detail = fields.get("detail")
        detail = _plain(detail) if isinstance(detail, dict) else {}
        entry = {
            "id": secrets.token_hex(6),
            "ts": float(fields.get("ts") or time.time()),
            "kind": kind,
            "text": sentence(kind, **fields),
            "project": str(fields.get("project") or ""),
            "nickname": str(fields.get("nickname") or ""),
            "title": str(fields.get("title") or ""),
            "session_id": str(fields.get("session_id") or ""),
            "card_id": str(fields.get("card_id") or ""),
            "detail": detail,
        }
        with self._lock:
            if self._closed:
                return None
            self._entries.append(entry)
            self._write_line(entry)
            aged, _capped = self._prune_locked()
            if aged or self._lines >= MAX_ENTRIES + PRUNE_SLACK:
                self._rewrite()
        return _public(entry)

    def prune(self) -> bool:
        """Drop what is too old or too many. True when something went; the
        file is rewritten whenever it did."""
        with self._lock:
            dropped = any(self._prune_locked())
            if dropped:
                self._rewrite()
            return dropped

    # -- reads --

    def recent(self, since: Optional[float] = None,
               limit: Optional[int] = None) -> list:
        """Newest first; ``ts`` strictly greater than ``since`` when given;
        at most ``limit``. Copies, so a caller may not reach the deque.

        The retention floor is applied here too, read-only: the age prune
        runs only on a write, so after a quiet day the deque still holds
        yesterday, and "nothing older than a day is ever returned" has to
        hold on a read as well."""
        floor = time.time() - RETENTION_SECONDS
        with self._lock:
            rows = [r for r in self._entries
                    if float(r.get("ts") or 0.0) >= floor]
        rows.reverse()
        if since is not None:
            rows = [r for r in rows if float(r.get("ts") or 0.0) > float(since)]
        if limit is not None:
            rows = rows[:max(0, int(limit))]
        return [_public(r) for r in rows]

    def last_ts(self, session_id: str, kind: str) -> Optional[float]:
        """The `ts` of the newest entry of ``kind`` about ``session_id``, or
        None. One walk under the lock; the daemon's enrich loop asks it
        whether a row's own `started_at` predates the finish already on
        record, so a stale-evicted session returning under the same id does
        not read as a second start."""
        if not session_id:
            return None
        with self._lock:
            for entry in reversed(self._entries):
                if entry.get("kind") == kind and entry.get("session_id") == session_id:
                    try:
                        return float(entry.get("ts") or 0.0)
                    except (TypeError, ValueError):
                        return None
        return None

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    # -- internals, lock held --

    def _prune_locked(self) -> tuple:
        """Trim the deque; never touches the file. Returns ``(aged, capped)``.
        `append` rewrites on ``aged`` alone — a line older than a day is one
        `open()` would read back, so it must leave the file at once — and
        lets the cap's surplus run to `PRUNE_SLACK`; `open()` and `prune()`
        rewrite on either."""
        floor = time.time() - RETENTION_SECONDS
        aged = False
        while self._entries and float(self._entries[0].get("ts") or 0.0) < floor:
            self._entries.popleft()
            aged = True
        capped = False
        while len(self._entries) > MAX_ENTRIES:
            self._entries.popleft()
            capped = True
        return aged, capped

    def _write_line(self, entry: dict) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self._path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
                fh.flush()
            self._lines += 1
        except OSError:
            logger.warning("event log append failed", exc_info=True)

    def _rewrite(self) -> None:
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                for entry in self._entries:
                    fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self._path)
            self._lines = len(self._entries)
        except OSError:
            logger.warning("event log rewrite failed", exc_info=True)
            try:
                os.unlink(tmp)
            except OSError:
                pass
