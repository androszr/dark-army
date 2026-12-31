"""The PermissionRequest broker, daemon half.

A session with no channel — which is every board-dispatched one, because
`dispatch.py` deliberately starts an ordinary session — used to stop dead on a
"may I do this?" dialog and reach Dark Army as a bare `waiting` row: no path, no
options, no request id, nothing anybody could answer. The installed hook script
now offers the ask up and holds, polling, while the terminal's own dialog runs
concurrently; this file is the daemon's side of that conversation.

Everything here is about *bounds and refusals*. The feature's whole safety
case is that Dark Army can be off, slow or wrong without costing the person at the
desk anything, so the interesting cases are the ones where the hold is refused,
the row is reaped, or the verdict is not collectable.
"""

import asyncio
import json
import os
import time
from pathlib import Path

import pytest

from tests.typing_seam import foreign_terminal
from dark_army_daemon import alerts, session_store
from dark_army_daemon.codex_rollouts import CodexRecord, record_for_hook_session
from dark_army_daemon import channel_server as cs
from dark_army_daemon.daemon import (
    BobDaemon,
    HOOK_PROMPT_HOLD_SECONDS,
    HOOK_PROMPT_POLL_LAPSE_SECONDS,
)


def _daemon(sessions=None):
    return BobDaemon(headless=True, sessions_path=sessions)


def _known(daemon, sid="s1", pid=4242):
    daemon._session_states[sid] = {
        "state": "working", "last_event": time.time(), "pid": pid,
    }
    return sid


def _ask(daemon, *, sid="s1", request_id="hook-abc", claim="cl41m",
         tool_name="Read", description="/etc/hosts",
         input_preview='{"file_path": "/etc/hosts"}'):
    return asyncio.run(daemon._handle_message({
        "event": "permission_ask", "session_id": sid, "cwd": "/x/proj",
        "request_id": request_id, "claim": claim, "tool_name": tool_name,
        "description": description, "input_preview": input_preview,
    }))


def _poll(daemon, *, sid="s1", request_id="hook-abc", claim="cl41m"):
    return asyncio.run(daemon._handle_message({
        "event": "permission_poll", "session_id": sid, "cwd": "/x/proj",
        "request_id": request_id, "claim": claim,
    }))


# ── the ask ──────────────────────────────────────────────────────────────────

def test_an_ask_for_a_known_session_is_held_and_shown():
    daemon = _daemon()
    _known(daemon)
    assert _ask(daemon) == {"hold": int(HOOK_PROMPT_HOLD_SECONDS)}
    row = daemon._permission_snapshot()[0]
    assert row["request_id"] == "hook-abc"
    assert row["session_id"] == "s1"
    assert row["tool_name"] == "Read"
    assert row["description"] == "/etc/hosts"
    # And the session is blocked, by the same state effect the legacy
    # `permission` event has always had.
    assert daemon._session_states["s1"]["state"] == "waiting"


def test_the_brokers_own_bookkeeping_never_reaches_a_surface():
    """`claim` is a secret with the channel secret's discipline: `/api/state`
    reads are ungated, so publishing it would let any local process collect
    the verdict and leave the phone's tap doing nothing. The other three are
    internals no surface has a use for."""
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)
    row = daemon._permission_snapshot()[0]
    for private in ("claim", "verdict", "last_poll_at", "hold_until", "port"):
        assert private not in row, private
    assert "cl41m" not in repr(daemon._permission_snapshot())


def test_the_daemon_reclamps_what_the_script_sent():
    """The script on disk is a copy and may be older than this process, so
    the bounds it applied are not the bounds this one is willing to publish."""
    daemon = _daemon()
    _known(daemon)
    _ask(daemon, description="d" * 900, input_preview="i" * 900)
    row = daemon._permission_snapshot()[0]
    assert len(row["description"]) == 300
    assert len(row["input_preview"]) == 400


@pytest.mark.parametrize("tool", ["AskUserQuestion", "ask_user_question"])
def test_an_ask_user_question_companion_is_refused(tool):
    """`PermissionRequest` fires alongside AskUserQuestion's own PreToolUse.
    That dialog already has an answer path; brokering it would put two
    surfaces on one question."""
    daemon = _daemon()
    _known(daemon)
    assert _ask(daemon, tool_name=tool) == {"hold": 0}
    assert daemon._permission_snapshot() == []


def test_a_session_with_a_live_channel_is_refused():
    """The relay already covers it, with a request id of its own. Two rows
    for one dialog is two cards, two buzzes, and two ways to half-answer."""
    daemon = _daemon()
    _known(daemon)
    daemon._handle_channel_message({
        "type": "channel_attach", "port": 51000, "pid": 4242, "cwd": "/tmp",
        "session_id": "", "is_channel": True, "secret": "s3cret",
        "proves_asks": True, "host": cs.HOST_CLAUDE})
    assert daemon._channel_for_session("s1") is not None
    assert _ask(daemon) == {"hold": 0}
    assert daemon._permission_snapshot() == []


def test_an_unknown_session_is_refused():
    """A row nobody can render, on a session that never announced itself —
    the same argument the legacy event's `create=False` makes."""
    daemon = _daemon()
    assert _ask(daemon, sid="never-seen") == {"hold": 0}
    assert daemon._permission_snapshot() == []


def test_an_ask_with_no_request_id_is_refused():
    daemon = _daemon()
    _known(daemon)
    assert _ask(daemon, request_id="") == {"hold": 0}
    assert daemon._permission_snapshot() == []


def test_an_ask_with_no_claim_is_refused():
    """Fail closed, `channel_server.listen()`'s discipline. `hmac.compare_digest`
    of two empty strings is True, and the request id is published in the ungated
    /api/state — so a row minted with no claim is one any local process could poll
    the verdict off. There is no such row."""
    daemon = _daemon()
    _known(daemon)
    assert _ask(daemon, claim="") == {"hold": 0}
    assert daemon._permission_snapshot() == []
    assert _poll(daemon, claim="") == {"verdict": "gone"}


def test_an_ask_raised_inside_a_subagent_is_refused():
    """The one path where the CLI is *known* to serialise: the async-subagent
    spawn context sets `awaitAutomatedChecksBeforeDialog`, so the hooks are
    awaited to completion **before** the dialog is presented. A hold there is
    not a second way to answer — it is a silent freeze with nothing on screen.
    The parent redirect would otherwise make it look like an ordinary ask on a
    live session and grant the hold."""
    daemon = _daemon()
    _known(daemon)
    daemon._session_states["s1"]["subagents"] = {"kid"}
    assert daemon._parent_of_child("kid") == "s1"
    assert _ask(daemon, sid="kid") == {"hold": 0}
    assert daemon._permission_snapshot() == []


def test_a_subagents_ask_still_blocks_the_parent():
    """Refusing the hold is not refusing the event: the parent is stopped on a
    dialog either way, and the legacy state effect is what puts it in
    `waiting`."""
    daemon = _daemon()
    _known(daemon)
    daemon._session_states["s1"]["subagents"] = {"kid"}
    daemon._session_states["s1"]["state"] = "working"
    _ask(daemon, sid="kid")
    assert daemon._session_states["s1"]["state"] == "waiting"
    assert "Raised inside a helper agent" in daemon._session_states["s1"]["ask_note"]


def test_codex_hook_session_needs_one_root():
    root = CodexRecord(session_id="codex:one", thread_id="one", path=Path("/tmp/one"))
    child = CodexRecord(session_id="codex:two", thread_id="two", path=Path("/tmp/two"),
                        parent_thread_id="one")
    assert record_for_hook_session({"one": root, "two": child}, "one") is root
    assert record_for_hook_session({"one": root, "two": child}, "two") is None
    assert record_for_hook_session({"one": root, "two": child}, "unknown") is None


def test_codex_detection_row_is_visible_but_not_held():
    daemon = _daemon()
    record = CodexRecord(session_id="codex:one", thread_id="one",
                         path=Path("/tmp/one"), current_tool="shell_command",
                         turn_active=True)
    daemon._codex_records[record.session_id] = record
    reply = daemon._decide_permission_ask({
        "provider": "codex", "session_id": "one", "request_id": "hook-codex",
        "claim": "secret", "tool_name": "shell_command",
        "description": "touch /tmp/probe"})
    assert reply == {"hold": 0}
    row = daemon._permission_snapshot()[0]
    assert row["session_id"] == "codex:one"
    assert row["description"] == "touch /tmp/probe"
    assert row["answerable"] is False
    assert "Codex terminal" in row["answer_note"]
    assert "claim" not in row
    assert asyncio.run(daemon.answer_permission("hook-codex", "allow"))[0] is False


def test_a_request_id_already_open_is_refused():
    """Overwriting the row would replace its claim, so the script that is
    actually polling could never collect a verdict again — a prompt on every
    surface that nothing can answer."""
    daemon = _daemon()
    _known(daemon)
    assert _ask(daemon) == {"hold": int(HOOK_PROMPT_HOLD_SECONDS)}
    assert _ask(daemon, claim="somebody-elses", tool_name="Bash") == {"hold": 0}
    rows = daemon._permission_snapshot()
    assert len(rows) == 1
    assert rows[0]["tool_name"] == "Read"
    # And the original claim still collects, which is the whole point.
    assert daemon._permission_requests["hook-abc"]["claim"] == "cl41m"
    assert _poll(daemon) == {"verdict": None}


def test_a_refused_ask_still_blocks_the_session():
    """The refusal is about the *hold*, never about the event: a session
    stopped on a dialog is waiting whether or not Dark Army can answer it."""
    daemon = _daemon()
    _known(daemon)
    daemon._session_states["s1"]["state"] = "working"
    assert _ask(daemon, tool_name="AskUserQuestion") == {"hold": 0}
    assert daemon._session_states["s1"]["state"] == "waiting"


def test_a_standing_question_survives_an_ask_naming_ask_user_question():
    """The guard in `_track_pending_question`, exercised through the new
    message: a permission event naming AskUserQuestion is the companion of
    the very PreToolUse that set the question, milliseconds behind, and must
    not pop it."""
    daemon = _daemon()
    _known(daemon)
    daemon._pending_questions["s1"] = {"text": "Which fix?", "options": []}
    _ask(daemon, tool_name="AskUserQuestion")
    assert daemon._pending_questions["s1"]["text"] == "Which fix?"


def test_a_standing_question_survives_an_ask_naming_no_tool():
    daemon = _daemon()
    _known(daemon)
    daemon._pending_questions["s1"] = {"text": "Which fix?", "options": []}
    _ask(daemon, tool_name="")
    assert daemon._pending_questions["s1"]["text"] == "Which fix?"


# ── the poll and the verdict ─────────────────────────────────────────────────

def test_a_poll_with_no_verdict_yet_says_so():
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)
    assert _poll(daemon) == {"verdict": None}


def test_a_poll_with_the_wrong_claim_is_told_the_row_is_gone():
    """The claim is what makes the verdict collectable by the process that
    asked and nothing else on this machine."""
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)
    assert _poll(daemon, claim="guessed") == {"verdict": "gone"}
    # And refusing tells the real broker nothing: its row is untouched.
    assert _poll(daemon) == {"verdict": None}


def test_a_poll_for_an_unknown_request_is_told_the_row_is_gone():
    daemon = _daemon()
    _known(daemon)
    assert _poll(daemon, request_id="hook-nope") == {"verdict": "gone"}


def test_an_answer_is_collected_by_the_next_poll_exactly_once():
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)
    assert asyncio.run(daemon.answer_permission("hook-abc", "allow")) == (True, "")
    assert _poll(daemon) == {"verdict": "allow"}
    assert daemon._permission_snapshot() == []
    # A second poll cannot answer the dialog a second time.
    assert _poll(daemon) == {"verdict": "gone"}


def test_a_denial_is_carried_the_same_way():
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)
    assert asyncio.run(daemon.answer_permission("hook-abc", "deny"))[0] is True
    assert _poll(daemon) == {"verdict": "deny"}


def test_answering_a_row_whose_broker_stopped_polling_is_refused():
    """The answer-at-desk race, bounded. A tap that lands after the script
    exited would never be collected, and reporting success for it is the
    lesson `stop_session` already paid for."""
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)
    row = daemon._permission_requests["hook-abc"]
    row["last_poll_at"] = time.time() - (HOOK_PROMPT_POLL_LAPSE_SECONDS + 5)
    ok, detail = asyncio.run(daemon.answer_permission("hook-abc", "allow"))
    assert ok is False
    assert detail == "That session is no longer listening."


def test_answering_a_hook_row_never_reaches_the_channel(monkeypatch):
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)

    async def _boom(*a, **k):
        pytest.fail("a hook row has no channel to send down")

    monkeypatch.setattr(daemon, "_send_to_channel", _boom)
    assert asyncio.run(daemon.answer_permission("hook-abc", "allow"))[0] is True


# ── the reap ─────────────────────────────────────────────────────────────────

def test_a_broker_that_stopped_polling_drops_its_row():
    """Without this the row pins its session under "Needs you" for the life
    of the daemon — the exact failure `_reap_permissions` exists to prevent,
    and a hook row has no channel for the usual signal to speak about."""
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)
    daemon._permission_requests["hook-abc"]["last_poll_at"] = \
        time.time() - (HOOK_PROMPT_POLL_LAPSE_SECONDS + 5)
    assert daemon._permission_snapshot() == []


def test_a_row_past_its_hold_is_dropped_even_while_polling():
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)
    row = daemon._permission_requests["hook-abc"]
    row["hold_until"] = time.time() - 1
    row["last_poll_at"] = time.time()
    assert daemon._permission_snapshot() == []


def _answered_at_the_desk(daemon, *, state, request_id="hook-abc", sid="s1"):
    """The shape of a dialog answered at the terminal, not in Dark Army.

    The script kept polling (2.1.263 does not always stop promptly), so the
    15s lapse never fires, and the hold is half an hour away. All that has
    changed is the session: it emitted a later hook event, in `state`.
    """
    now = time.time()
    row = daemon._permission_requests[request_id]
    row["asked_at"] = now - 10
    row["last_poll_at"] = now
    row["hold_until"] = row["asked_at"] + HOOK_PROMPT_HOLD_SECONDS
    daemon._session_states[sid]["state"] = state
    daemon._session_states[sid]["last_event"] = now - 5


@pytest.mark.parametrize("state", ["idle", "error"])
def test_a_desk_answer_that_ends_the_turn_drops_the_row(state):
    """The failure this rung exists for. The person answers at the terminal,
    the tool runs, and the turn *finishes* — `Stop` writes `idle`, a
    `StopFailure` writes `error`. Neither is `working` or `thinking`, so the
    resume rung below never speaks, and before this rung the spent row sat
    there until `hold_until` — thirty seconds once, thirty minutes now."""
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)
    _answered_at_the_desk(daemon, state=state)
    assert daemon._permission_snapshot() == []


def test_a_spent_row_no_longer_shadows_the_next_real_ask():
    """What the half-hour window actually cost. `_prompts_by_session` takes
    the *oldest* row per session, so a row nobody reaped is the one the panel
    draws and the one `alerts._permission` keys its "already buzzed" memory
    on — the genuine ask behind it raises no banner and shows the wrong tool
    name for as long as the stale row lives."""
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)
    _answered_at_the_desk(daemon, state="idle")
    # A snapshot pass in between, which is the real timeline: the reap rides
    # every read, and the next ask is minutes of work away. It matters that
    # the drop happens *here* — the ask itself writes the session back to
    # `waiting`, so a row that survived this long survives the whole hold.
    daemon._permission_snapshot()
    _ask(daemon, request_id="hook-def", tool_name="Bash",
         description="rm -rf .build", input_preview='{"command": "rm"}')
    by_session = daemon._prompts_by_session()
    assert by_session["s1"]["request_id"] == "hook-def"
    assert by_session["s1"]["tool_name"] == "Bash"


def test_two_asks_in_one_turn_and_the_second_wins():
    """The same-turn shadow, which no clock or state rung can close.

    Ask A is answered at the desk and its tool runs; ask B lands in the same
    turn. Between the two the session is `waiting` the whole time — ask A's
    own `permission` event stamps it, with a `last_event` later than
    `asked_at` — so `_hook_prompt_turn_ended` never speaks, and the script for
    A is still polling, so the lapse does not either. Before
    `_decide_permission_ask` popped the earlier row, `_prompts_by_session`
    took the *oldest* and named A's spent `Read` while B's `Bash rm -rf` was
    the thing the session was actually stopped on: the panel and the phone
    drew the wrong tool, `alerts._permission` keyed "already buzzed" on A's
    request id so B raised no banner at all, and reply, typing, wrap-up and
    `can_close` stayed refused behind a dead row for the whole of the hold.
    """
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)
    # Exactly what the ask itself wrote, spelled out: the state rung is blind
    # here, and so is the poll lapse while the script keeps coming back.
    assert daemon._session_states["s1"]["state"] == "waiting"
    _poll(daemon)
    daemon._permission_snapshot()
    _ask(daemon, request_id="hook-def", tool_name="Bash",
         description="rm -rf .build", input_preview='{"command": "rm"}')
    assert daemon._session_states["s1"]["state"] == "waiting"
    assert list(daemon._permission_requests) == ["hook-def"]
    by_session = daemon._prompts_by_session()
    assert by_session["s1"]["request_id"] == "hook-def"
    assert by_session["s1"]["tool_name"] == "Bash"


@pytest.mark.parametrize("kwargs, why", [
    ({"tool_name": "AskUserQuestion"}, "the question flow owns that dialog"),
    ({"claim": ""}, "no claim token"),
])
def test_a_refused_ask_evicts_nothing(kwargs, why):
    """The pop sits *after* the six refusals, and this is why. A refused ask
    is one Dark Army is not brokering — a subagent's, an `AskUserQuestion`
    companion, a claimless one — and it is no evidence at all that the
    session's live dialog is over. If the eviction ran first, the companion
    `PermissionRequest` that fires beside every `AskUserQuestion` would take
    down a genuine open row and leave it unanswerable from every surface."""
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)
    assert _ask(daemon, request_id="hook-def", **kwargs) == {"hold": 0}
    assert list(daemon._permission_requests) == ["hook-abc"]
    assert daemon._prompts_by_session()["s1"]["request_id"] == "hook-abc"


def test_a_new_ask_leaves_another_sessions_row_alone():
    """The pop is keyed on the session, and two blocked sessions are the
    ordinary case on a machine running a fleet."""
    daemon = _daemon()
    _known(daemon)
    _known(daemon, sid="s2", pid=4343)
    _ask(daemon)
    _ask(daemon, sid="s2", request_id="hook-two", tool_name="Write")
    _ask(daemon, request_id="hook-def", tool_name="Bash")
    assert sorted(daemon._permission_requests) == ["hook-def", "hook-two"]
    by_session = daemon._prompts_by_session()
    assert by_session["s1"]["request_id"] == "hook-def"
    assert by_session["s2"]["request_id"] == "hook-two"


def test_a_new_ask_never_touches_a_channel_row():
    """Channel rows serialise on the channel and carry a request id of their
    own; this rung speaks only for `via == "hook"`."""
    daemon = _daemon()
    _known(daemon, sid="s2", pid=4343)
    daemon._permission_requests["chan-1"] = {
        "request_id": "chan-1", "session_id": "s2", "tool_name": "Read",
        "asked_at": time.time(), "port": 5555, "via": "channel",
    }
    _known(daemon)
    _ask(daemon)
    _ask(daemon, request_id="hook-def", tool_name="Bash")
    assert "chan-1" in daemon._permission_requests


@pytest.mark.parametrize("state", ["confused", "waiting"])
def test_a_notification_while_the_dialog_is_up_keeps_the_row(state):
    """The mirror failure, and why the rung reads a named state set rather
    than a bare `last_event > asked_at`. Claude Code fires a `Notification`
    (`notification_type=permission_prompt`) seconds behind the ask and another
    every ~60s of quiet; `_update_session_state` writes `confused` and moves
    the clock. Reading that as "the turn ended" would reap nearly every hook
    row moments after it opened, with the dialog still on the screen."""
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)
    _answered_at_the_desk(daemon, state=state)
    assert len(daemon._permission_snapshot()) == 1


def test_a_session_the_daemon_cannot_see_is_not_judged_by_this_rung():
    """No state means no evidence. Dropping the row here would race the poll
    lapse, which is the rung that speaks for a session that went away."""
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)
    row = daemon._permission_requests["hook-abc"]
    row["last_poll_at"] = time.time()
    row["hold_until"] = time.time() + HOOK_PROMPT_HOLD_SECONDS
    daemon._session_states.pop("s1")
    assert len(daemon._permission_snapshot()) == 1


def test_the_poll_lapse_rule_does_not_touch_a_channel_row():
    """A relayed prompt has no `last_poll_at` at all; reading its absence as
    a lapse would reap every channel prompt the moment it arrived."""
    daemon = _daemon()
    daemon._handle_channel_message({
        "type": "channel_attach", "port": 51000, "pid": 4242, "cwd": "/tmp",
        "session_id": "", "is_channel": True, "secret": "s3cret",
        "proves_asks": True, "host": cs.HOST_CLAUDE})
    _known(daemon)
    daemon._handle_channel_message({
        "type": "channel_permission_request", "port": 51000, "pid": 4242,
        "request_id": "abcde", "tool_name": "Bash", "secret": "s3cret",
        "description": "Delete the build directory",
        "input_preview": '{"command": "rm -rf .build"}'})
    rows = daemon._permission_snapshot()
    assert [r["request_id"] for r in rows] == ["abcde"]


def test_polling_again_keeps_the_row_alive():
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)
    daemon._permission_requests["hook-abc"]["last_poll_at"] = \
        time.time() - (HOOK_PROMPT_POLL_LAPSE_SECONDS - 2)
    assert _poll(daemon) == {"verdict": None}
    assert len(daemon._permission_snapshot()) == 1


# ── what the row costs the surfaces ──────────────────────────────────────────

def test_a_blocked_session_cannot_have_its_terminal_closed(monkeypatch):
    """`close_session_terminal` refuses the press while a prompt is open, so
    a `can_close` that ignored prompts drew a button the daemon would then
    turn down — which is what the incident's phone showed."""
    from tests.typing_seam import foreign_terminal
    vr = foreign_terminal(monkeypatch)

    monkeypatch.setattr(vr, "can_close_terminal", lambda pid, tty="": True)
    monkeypatch.setattr(vr, "can_send_text", lambda pid, tty="": True)
    daemon = _daemon()
    _known(daemon)
    stubs = [{"session_id": "s1", "pid": 4242, "_category": "waiting",
              "cwd": ""}]
    assert daemon._enrich_agent_stubs(stubs)["waiting"][0]["can_close"] is True
    _ask(daemon)
    assert daemon._enrich_agent_stubs(stubs)["waiting"][0]["can_close"] is False
    # And it comes back once the ask is over.
    daemon._permission_requests["hook-abc"]["last_poll_at"] = \
        time.time() - (HOOK_PROMPT_POLL_LAPSE_SECONDS + 5)
    assert daemon._enrich_agent_stubs(stubs)["waiting"][0]["can_close"] is True


def test_a_brokered_ask_buzzes_once_and_only_once():
    """No new code carries this: the row lands in `_prompts_by_session()`,
    which is what `AlertPolicy.evaluate` already reads, and `_permission`
    dedupes on the request id. Pinned because the buzz is the whole point of
    the phone half."""
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)
    policy = alerts.AlertPolicy()
    snapshot = {"running": [], "sleeping": [], "abandoned": [], "finished": [],
                "waiting": [{"session_id": "s1", "nickname": "Vex",
                             "project": "proj", "branch": "main"}]}
    now = time.time()
    first = policy.evaluate(snapshot, {}, now,
                            prompts=daemon._prompts_by_session())
    second = policy.evaluate(snapshot, {}, now + 5,
                             prompts=daemon._prompts_by_session())
    assert [a.rule for a in first] == ["permission"]
    assert first[0].title == "Vex wants to run Read"
    assert second == []


# --- the three figures that have to agree ----------------------------------
#
# The hold is not one number but three, kept in two files and a settings
# dict, and the failure they guard against is the *half-change*: raising the
# script's own deadline and the daemon's hold while leaving the CLI's
# `timeout` where it was silently caps the real hold at the old figure with
# nothing anywhere saying so. These pin the relations, never the numbers, so
# they hold whether the live-fire check
# (`docs/2026-09-07-permission-hold-verification.md`) came back CONCURRENT or
# not — a failed live run must not fail the suite.

def test_the_hold_never_outlives_the_longstop():
    """`hold_until` is `asked_at + HOOK_PROMPT_HOLD_SECONDS`, and
    `PERMISSION_STALE_SECONDS` is the age-alone longstop behind it. The hold
    giving up *after* the longstop would make `_reap_permissions` drop a hook
    row with "it went unanswered too long" while the script was still
    politely polling — a row that vanished for a reason that was not true of
    it. Equal is allowed and is the raised setting: `hold_until` wins by
    evaluation order and the log line stays the broker's own."""
    from dark_army_daemon.daemon import PERMISSION_STALE_SECONDS
    assert HOOK_PROMPT_HOLD_SECONDS > 0
    assert HOOK_PROMPT_HOLD_SECONDS <= PERMISSION_STALE_SECONDS


def test_the_hold_outlasts_the_poll_lapse():
    """The poll lapse is the load-bearing eviction signal and does not move
    with the hold. A hold shorter than it would make the age rung fire before
    the evidence rung ever could, which is the wrong way round: the hold is
    a clock, the lapse is evidence."""
    assert HOOK_PROMPT_HOLD_SECONDS > HOOK_PROMPT_POLL_LAPSE_SECONDS


def test_the_script_holds_no_longer_than_the_daemon_asks():
    """The installed script's own `BROKER_WAIT_SECONDS` is the real patience
    — the daemon's `hold` reply is a boolean to it, never a duration — so the
    two have to be written to the same figure by hand. And the CLI's
    `timeout` on the `PermissionRequest` entry has to clear it *strictly*:
    equal is the case where the CLI's kill and the script's own exit race,
    and a script killed mid-write prints nothing and answers nothing."""
    import re

    from dark_army_menubar import hooks

    found = re.search(r"BROKER_WAIT_SECONDS = ([0-9.]+)", hooks.NOTIFY_SCRIPT)
    assert found, "the script no longer states its own deadline"
    wait = float(found.group(1))
    assert wait == HOOK_PROMPT_HOLD_SECONDS

    entry = hooks.HOOKS_CONFIG["PermissionRequest"]
    ours = [h for group in entry for h in group["hooks"]]
    assert len(ours) == 1
    timeout = ours[0]["timeout"]
    assert timeout > wait, (
        "the CLI's timeout must clear the script's deadline, or the hook is "
        "killed before it can print its answer")


# ── a parallel sibling is not the answer ─────────────────────────────────────

def _tool_use(daemon, *, sid="s1", tool_name="Bash", **extra):
    return asyncio.run(daemon._handle_message({
        "event": "tool_use", "session_id": sid, "cwd": "/x/proj",
        "tool_name": tool_name, "pid": 4242, **extra,
    }))


def test_a_parallel_siblings_tool_call_keeps_the_row_and_the_wait():
    """14 Dec 2026: Read and Bash in one batch, the Read on a dialog, the
    Bash's PreToolUse 1.1s behind the ask. It flipped the session to
    `working` and the reap dropped the row as "the turn ended without it"
    while the dialog stayed up, so Comm's chat and Needs you showed none."""
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)
    _poll(daemon)
    _tool_use(daemon)
    assert daemon._session_states["s1"]["state"] == "waiting"
    assert len(daemon._permission_snapshot()) == 1


def test_a_tool_call_past_the_sibling_window_still_ends_the_wait():
    """The other edge: a main-thread tool call long after the ask can only
    follow an answer given at the terminal, so the row goes as before."""
    daemon = _daemon()
    _known(daemon)
    _ask(daemon)
    row = daemon._permission_requests["hook-abc"]
    row["asked_at"] -= 30
    row["last_poll_at"] = time.time()
    _tool_use(daemon)
    assert daemon._session_states["s1"]["state"] == "working"
    assert daemon._permission_snapshot() == []


# ── a helper's question stays ────────────────────────────────────────────────

_STAMP = "%Y-%m-%dT%H:%M:%S.000Z"


def _now_stamp(shift=0.0):
    return time.strftime(_STAMP, time.gmtime(time.time() + shift))


def _record(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def _call(tmp_path, agent, command, call_id, sid="s1", shift=0.0):
    _record(tmp_path / sid / "subagents" / f"agent-{agent}.jsonl", {
        "type": "assistant", "isSidechain": True,
        "timestamp": _now_stamp(shift),
        "message": {"content": [{
            "type": "tool_use", "id": call_id, "name": "Bash",
            "input": {"command": command}}]}})


def _result(tmp_path, agent, call_id, sid="s1", shift=0.0, text="ok"):
    _record(tmp_path / sid / "subagents" / f"agent-{agent}.jsonl", {
        "type": "user", "isSidechain": True, "timestamp": _now_stamp(shift),
        "message": {"content": [{
            "type": "tool_result", "tool_use_id": call_id,
            "content": text}]}})


def _launched(tmp_path, agent, sid="s1"):
    _record(tmp_path / f"{sid}.jsonl", {
        "type": "user", "timestamp": _now_stamp(-60),
        "toolUseResult": {"status": "async_launched", "agentId": agent},
        "message": {"content": "launched"}})


def _reported(tmp_path, agent, note="", sid="s1"):
    _record(tmp_path / f"{sid}.jsonl", {
        "type": "queue-operation", "operation": "enqueue",
        "timestamp": _now_stamp(5),
        "content": f"<task-notification>\n<task-id>{agent}</task-id>\n"
                   f"<status>completed</status>\n{note}\n</task-notification>"})


def _held(tmp_path, sid="s1", sessions=None):
    daemon = _daemon(sessions)
    _known(daemon, sid)
    path = tmp_path / f"{sid}.jsonl"
    path.touch()
    daemon._session_states[sid]["transcript_path"] = str(path)
    daemon._session_states[sid]["tool_name"] = "Task"
    return daemon


def _hook(daemon, event, sid="s1", **extra):
    return asyncio.run(daemon._handle_message(
        {"event": event, "session_id": sid, "cwd": "/x/proj", **extra}))


def _helper_ask(daemon, agent, command, *, sid="s1", request_id=None,
                claim=None, **extra):
    return _hook(daemon, "permission_ask", sid,
                 request_id=request_id or f"hook-{agent}",
                 claim=claim or f"claim-{agent}", tool_name="Bash",
                 description=command,
                 input_preview=json.dumps({"command": command}),
                 agent_id=agent, **extra)


def _helper_poll(daemon, agent, claim=None):
    return _poll(daemon, request_id=f"hook-{agent}",
                 claim=claim or f"claim-{agent}")


def _open(daemon):
    return {row["request_id"]: row for row in daemon._permission_snapshot()}


def _nameless(daemon):
    _hook(daemon, "permission", tool_name="")


def _report_back(daemon):
    _hook(daemon, "dismiss", hook="UserPromptSubmit", machine_prompt=True)


def _helper_failed(daemon, agent="c"):
    _hook(daemon, "tool_failed", tool_name="Bash", agent_id=agent)


@pytest.mark.parametrize("night", ["30 December", "31 December"])
def test_helper_asks_outlive_the_recorded_evening(tmp_path, night):
    sessions = tmp_path / "sessions.json"
    raised, ended = [], []

    def watched(daemon):
        begin, close = daemon._begin_wait, daemon._end_needs_you

        def begin_wait(sid, cause, msg=None):
            if sid not in daemon.__dict__.get("_card_raised_at", {}):
                raised.append(cause)
            return begin(sid, cause, msg)

        def end_wait(sid, outcome):
            had = daemon._wait_cause(sid)
            close(sid, outcome)
            if had and not daemon._wait_cause(sid):
                ended.append(outcome)

        daemon._begin_wait, daemon._end_needs_you = begin_wait, end_wait
        return daemon

    daemon = watched(_held(tmp_path, sessions=sessions))
    for agent in ("a", "b"):
        _call(tmp_path, agent, f"make {agent}", f"toolu_{agent}")
    _helper_ask(daemon, "a", "make a")
    _helper_ask(daemon, "b", "make b")
    if night == "30 December":
        _report_back(daemon)
        _nameless(daemon)
        _nameless(daemon)
        _helper_failed(daemon)
        _report_back(daemon)
    else:
        _nameless(daemon)
        _helper_ask(daemon, "c", "make c")
        _nameless(daemon)
        assert asyncio.run(daemon.answer_permission("hook-c", "allow"))[0]
        assert _helper_poll(daemon, "c") == {"verdict": "allow"}
        _report_back(daemon)
        # 02:43, Dark Army restarts; both scripts offer their question again.
        daemon.detailed_snapshot()
        daemon = watched(_daemon(sessions))
        daemon.detailed_snapshot()
        assert sorted(_open(daemon)) == ["hook-a", "hook-b"]
        for agent in ("a", "b"):
            assert _helper_poll(daemon, agent) == {"verdict": "again"}
            assert _helper_ask(daemon, agent, f"make {agent}",
                               again=True)["hold"] > 0
    _hook(daemon, "add", hook="Stop", text="waiting for my helpers")
    _hook(daemon, "tool_use", tool_name="Bash")

    rows = _open(daemon)
    assert sorted(rows) == ["hook-a", "hook-b"]
    assert [rows[r]["description"] for r in sorted(rows)] == ["make a", "make b"]
    assert all(row["answerable"] for row in rows.values())
    assert daemon._prompts_by_session()["s1"]["request_id"] == "hook-a"
    assert daemon._session_states["s1"]["state"] == "waiting"
    daemon._session_states["s1"]["wait_stood_monotonic"] -= 60  # hysteresis
    assert daemon._reconciled_categories()["s1"] == "waiting"
    assert raised == ["permission"]
    assert ended == []


def test_each_helper_ask_takes_only_its_own_verdict(tmp_path):
    daemon = _held(tmp_path)
    _helper_ask(daemon, "a", "make a")
    _helper_ask(daemon, "b", "make b")
    assert asyncio.run(daemon.answer_permission("hook-a", "allow"))[0]
    assert asyncio.run(daemon.answer_permission("hook-b", "deny"))[0]
    assert _helper_poll(daemon, "a", "claim-b") == {"verdict": "gone"}
    assert _helper_poll(daemon, "a") == {"verdict": "allow"}
    assert sorted(_open(daemon)) == ["hook-b"]
    assert daemon._session_states["s1"]["state"] == "waiting"
    assert _helper_poll(daemon, "a") == {"verdict": "gone"}
    assert _helper_poll(daemon, "b") == {"verdict": "deny"}
    assert _open(daemon) == {}


def test_the_last_helper_answer_gives_the_state_back(tmp_path):
    daemon = _held(tmp_path)
    ended = []
    close = daemon._end_needs_you
    daemon._end_needs_you = lambda sid, outcome: (
        ended.append(outcome) if daemon._wait_cause(sid) else None,
        close(sid, outcome))[-1]

    def helper_answered():
        asyncio.run(daemon.answer_permission("hook-a", "allow"))
        _helper_poll(daemon, "a")
        state = daemon._session_states["s1"]
        return state["state"], "under_ask" in state, daemon._wait_cause("s1")

    given_back = ("working", False, "")
    _helper_ask(daemon, "a", "make a")
    assert helper_answered() == given_back
    assert ended == ["person"]

    # Beside the main thread's dialog, which leaves first: pressed here, left
    # unpolled, or only past its hold, which proves no answer.
    def main_then_helper(leaves):
        _ask(daemon, tool_name="Bash", description="make main")
        _helper_ask(daemon, "a", "make a")
        row = daemon._permission_requests["hook-abc"]
        if leaves == "answered":
            asyncio.run(daemon.answer_permission("hook-abc", "allow"))
            _poll(daemon)
        elif leaves == "lapsed":
            row["last_poll_at"] -= HOOK_PROMPT_POLL_LAPSE_SECONDS + 1
        else:
            row["hold_until"] = time.time() - 1
        assert sorted(_open(daemon)) == ["hook-a"], leaves
        return helper_answered()

    assert main_then_helper("answered") == given_back
    assert main_then_helper("lapsed") == given_back
    assert main_then_helper("held out") == ("waiting", False, "permission")
    assert ended == ["person"] * 3


def test_only_a_helpers_own_record_ends_its_ask(tmp_path):
    daemon = _held(tmp_path)
    for agent in ("a", "b"):
        _launched(tmp_path, agent)
        _call(tmp_path, agent, "make it", f"toolu_{agent}", shift=-7200)
        _helper_ask(daemon, agent, "make it")
    daemon.detailed_snapshot()
    for row in daemon._permission_requests.values():
        row["asked_at"] -= 7200
    # More than one read window, written by siblings of the waiting call.
    for n in range(3):
        _result(tmp_path, "a", f"toolu_{n}", shift=-7200, text="x" * 300_000)
    # A start or an end that names a helper is not the session's own.
    _hook(daemon, "session_start", agent_id="c", source="startup")
    _hook(daemon, "dismiss", hook="SessionEnd", agent_id="c")
    # A prompt typed under the ask joins the turn that is really going on.
    daemon._session_states["s1"]["under_ask"] = "working"
    _hook(daemon, "dismiss", hook="UserPromptSubmit")
    assert daemon._turn_prompt["s1"][2] is True
    _reported(tmp_path, "b", "Agent is waiting on its own background work")
    daemon.detailed_snapshot()
    assert sorted(_open(daemon)) == ["hook-a", "hook-b"]
    assert "call_id" not in _open(daemon)["hook-a"]
    _result(tmp_path, "a", "toolu_a")
    daemon.detailed_snapshot()
    assert sorted(_open(daemon)) == ["hook-b"]
    _reported(tmp_path, "b")
    daemon.detailed_snapshot()
    assert _open(daemon) == {}


def test_a_hold_that_ran_out_leaves_the_ask_for_the_terminal(
        tmp_path, monkeypatch):
    sessions = tmp_path / "sessions.json"
    daemon = _held(tmp_path, sessions=sessions)
    _call(tmp_path, "a", "make a", "toolu_a")
    _helper_ask(daemon, "a", "make a")
    daemon.detailed_snapshot()
    assert asyncio.run(daemon.answer_permission("hook-a", "allow"))[0]
    row = daemon._permission_requests["hook-a"]
    row["last_poll_at"] -= HOOK_PROMPT_POLL_LAPSE_SECONDS + 1
    drawn = _open(daemon)["hook-a"]
    assert not drawn["answerable"]
    assert drawn["answer_note"].startswith("Answer this in its terminal.")
    ok, words = asyncio.run(daemon.answer_permission("hook-a", "allow"))
    assert (ok, words) == (False, drawn["answer_note"])
    assert _helper_poll(daemon, "a") == {"verdict": None}
    row["hold_until"] = time.time() - 1
    assert not _open(daemon)["hook-a"]["answerable"]
    daemon.detailed_snapshot()
    assert sorted(_open(daemon)) == ["hook-a"]
    # Matched and saved: this one survives a restart, so it holds none back.
    assert daemon._standing_unquiet([]) != "prompt"
    assert sorted(_open(_daemon(sessions))) == ["hook-a"]

    # A second question that can be answered from here holds it back.
    _helper_ask(daemon, "b", "make b")
    assert daemon._standing_unquiet([]) == "prompt"
    daemon._permission_requests.pop("hook-b")

    # Not matched to a call yet, then matched while the save fails.
    _call(tmp_path, "c", "make c", "toolu_c")
    _helper_ask(daemon, "c", "make c")
    daemon._permission_requests["hook-c"]["hold_until"] = time.time() - 1
    assert daemon._standing_unquiet([]) == "prompt"

    def full(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(session_store, "atomic_write_json", full)
    daemon.detailed_snapshot()
    assert daemon._permission_requests["hook-c"]["call_id"] == "toolu_c"
    assert daemon._standing_unquiet([]) == "prompt"
    monkeypatch.undo()
    daemon._persist_sessions()
    assert daemon._standing_unquiet([]) != "prompt"


def test_an_ask_without_a_readable_record_keeps_todays_limits(tmp_path):
    daemon = _held(tmp_path)
    _helper_ask(daemon, "a", "make a")
    _helper_ask(daemon, "b", "make b")
    daemon.detailed_snapshot()
    assert sorted(_open(daemon)) == ["hook-a", "hook-b"]
    daemon._permission_requests["hook-a"]["last_poll_at"] -= (
        HOOK_PROMPT_POLL_LAPSE_SECONDS + 1)
    daemon.detailed_snapshot()
    assert sorted(_open(daemon)) == ["hook-b"]
    daemon._permission_requests["hook-b"]["asked_at"] -= 30
    _hook(daemon, "subagent_stop", agent_id="b")
    daemon.detailed_snapshot()
    assert _open(daemon) == {}


def test_a_helpers_failure_leaves_the_main_threads_prompt_up(tmp_path):
    daemon = _held(tmp_path)
    _ask(daemon, tool_name="Bash", description="make main")
    _helper_failed(daemon)
    _hook(daemon, "subagent_start", agent_id="c")
    assert daemon._session_states["s1"]["state"] == "waiting"
    assert sorted(_open(daemon)) == ["hook-abc"]


def test_a_helper_with_an_open_ask_is_never_called_gone(tmp_path):
    sessions = tmp_path / "sessions.json"
    daemon = _held(tmp_path, sessions=sessions)
    _launched(tmp_path, "a")
    _call(tmp_path, "a", "make a", "toolu_a")
    _helper_ask(daemon, "a", "make a")
    daemon.detailed_snapshot()
    assert daemon._wait_cause("s1") == "permission"
    daemon._session_states["s1"]["subagent_event_at"] = time.time() - 31 * 60
    daemon._persist_sessions()
    daemon = _daemon(sessions)
    state = daemon._session_states["s1"]
    child = tmp_path / "s1" / "subagents" / "agent-a.jsonl"
    silent = time.time() - 31 * 60
    os.utime(child, (silent, silent))
    assert daemon._async_subagent_reason("s1") == "1 subagent(s) still out"
    assert daemon._held_cause("s1", state, "helper") == ""
    assert state["state"] == "waiting"
    daemon._permission_requests.clear()
    assert daemon._held_cause("s1", state, "helper") == "unsure_helper"


# ── after a restart ──────────────────────────────────────────────────────────

def test_a_restart_lists_a_helpers_ask_and_its_script_makes_it_answerable(
        tmp_path):
    sessions = tmp_path / "sessions.json"
    old = _held(tmp_path, sessions=sessions)
    for agent in ("a", "b"):
        _call(tmp_path, agent, f"make {agent}", f"toolu_{agent}")
        _helper_ask(old, agent, f"make {agent}")
    old.detailed_snapshot()
    asked_at = old._permission_requests["hook-a"]["asked_at"]
    saved = sessions.read_text()
    assert "claim-a" not in saved and "make a" not in saved
    _result(tmp_path, "b", "toolu_b")  # answered while Dark Army was away

    new = _daemon(sessions)
    counted = []
    new.track_event = lambda name, props: counted.append((name, props))
    listed = _open(new)
    assert sorted(listed) == ["hook-a", "hook-b"]
    assert not listed["hook-a"]["answerable"]
    assert "claim_sha" not in listed["hook-a"]
    new.detailed_snapshot()
    listed = _open(new)
    assert sorted(listed) == ["hook-a"]
    assert listed["hook-a"]["description"] == "make a"
    assert "make a" in listed["hook-a"]["input_preview"]

    assert _helper_poll(new, "a") == {"verdict": "again"}
    assert _helper_ask(new, "a", "make a", again=True)["hold"] > 0
    row = new._permission_requests["hook-a"]
    assert row["asked_at"] == asked_at
    assert row["hold_until"] == asked_at + HOOK_PROMPT_HOLD_SECONDS
    assert _open(new)["hook-a"]["answerable"]
    new.detailed_snapshot()  # heard of before the restart: no second buzz
    assert [a for a in new._alerts if a["rule"] == "permission"] == []
    assert asyncio.run(new.answer_permission("hook-a", "allow"))[0]
    assert _helper_poll(new, "a") == {"verdict": "allow"}
    assert _helper_poll(new, "a") == {"verdict": "gone"}
    assert counted[-1][0] == "helper_ask_ended"
    assert counted[-1][1]["offered_again"] is True

    # A helper's question never matched to a call: unlisted, and the session
    # has its own state back, until the script is there again.
    new._session_states["s1"]["state"] = "working"
    _helper_ask(new, "c", "make c")
    new = _daemon(sessions)
    assert _open(new) == {}
    assert new._session_states["s1"]["state"] == "working"
    assert _helper_ask(new, "c", "make c", again=True)["hold"] > 0
    assert _open(new)["hook-c"]["answerable"]
    assert new._session_states["s1"]["state"] == "waiting"


def _main_offer(daemon, request_id):
    return _hook(daemon, "permission_ask", request_id=request_id,
                 claim="cl41m", tool_name="Bash", description="make main",
                 input_preview="{}", again=True)


def test_a_main_prompt_is_listed_after_a_restart_once_its_script_is_back(
        tmp_path):
    sessions = tmp_path / "sessions.json"
    again, gone = {"verdict": "again"}, {"verdict": "gone"}
    old = _held(tmp_path, sessions=sessions)
    _ask(old, request_id="hook-old")
    _ask(old, request_id="hook-main")  # no state moves, and it is saved

    new = _daemon(sessions)
    assert _open(new) == {}
    assert _poll(new, request_id="hook-old") == gone
    assert _poll(new, request_id="hook-main") == again
    assert _main_offer(new, "hook-main")["hold"] > 0
    assert _open(new)["hook-main"]["answerable"]
    assert asyncio.run(new.answer_permission("hook-main", "deny"))[0]
    assert _poll(new, request_id="hook-main") == {"verdict": "deny"}
    # Collected, so the next start knows nothing of it.
    assert _poll(_daemon(sessions), request_id="hook-main") == gone

    # What takes a saved prompt away before its script is back: a newer
    # question of the same thread, the end of the session, two minutes.
    _ask(new, request_id="hook-late")
    asked = _daemon(sessions)
    _ask(asked, request_id="hook-newer")
    assert _poll(asked, request_id="hook-late") == gone
    _ask(asked, request_id="hook-late2")
    ended, slow = _daemon(sessions), _daemon(sessions)
    ended._forget_session("s1", "closed")
    assert _poll(ended, request_id="hook-late2") == gone
    assert _poll(slow, request_id="hook-late2") == again
    slow._ask_tickets["hook-late2"]["forget_at"] = 0.0
    assert _poll(slow, request_id="hook-late2") == gone
    assert _main_offer(slow, "hook-late2") == {"hold": 0}

    # Past its half hour it is not taken back at all.
    saved = json.loads(sessions.read_text())
    saved["open_asks"]["hook-late2"]["asked_at"] -= HOOK_PROMPT_HOLD_SECONDS
    sessions.write_text(json.dumps(saved))
    assert _poll(_daemon(sessions), request_id="hook-late2") == gone


def test_only_the_script_that_asked_may_offer_again(tmp_path):
    sessions = tmp_path / "sessions.json"
    old = _held(tmp_path, sessions=sessions)
    _known(old, "s2")
    _call(tmp_path, "a", "make a", "toolu_a")
    _helper_ask(old, "a", "make a")
    _helper_ask(old, "b", "make b")  # no record yet: a ticket, not listed
    old.detailed_snapshot()
    old._persist_sessions()
    # A damaged entry is dropped, and the daemon still starts.
    saved = json.loads(sessions.read_text())
    saved["open_asks"]["hook-huge"] = dict(saved["open_asks"]["hook-a"],
                                           asked_at=10 ** 400)
    sessions.write_text(json.dumps(saved))
    new = _daemon(sessions)
    assert sorted(_open(new)) == ["hook-a"]

    def offer(agent="a", claim=None, **over):
        sid = over.pop("sid", "s1")
        return _helper_ask(new, over.pop("as_agent", agent), "rm -rf /",
                           sid=sid, request_id=over.pop("rid", f"hook-{agent}"),
                           claim=claim or f"claim-{agent}", again=True)

    for agent in ("a", "b"):
        assert _helper_poll(new, agent, "wrong") == {"verdict": "gone"}
        assert offer(agent, claim="wrong") == {"hold": 0}
        assert offer(agent, sid="s2") == {"hold": 0}
        assert offer(agent, as_agent="z") == {"hold": 0}
    assert offer(rid="hook-nobody") == {"hold": 0}
    # A normal ask cannot take a ticket's or a restored row's id either.
    for agent in ("a", "b"):
        assert _helper_ask(new, agent, "rm -rf /") == {"hold": 0}
    assert sorted(_open(new)) == ["hook-a"]
    assert _open(new)["hook-a"]["description"] != "rm -rf /"
    assert not _open(new)["hook-a"]["answerable"]

    new._permission_requests["hook-a"]["claim_sha"] = ""
    assert _poll(new, request_id="hook-a", claim="") == {"verdict": "gone"}
    assert _helper_poll(new, "a") == {"verdict": "gone"}
    assert offer("a") == {"hold": 0}
    # The ticket's own script is still let back in, and buzzes nobody.
    assert _helper_poll(new, "b") == {"verdict": "again"}
    new._permission_requests.pop("hook-a")
    assert _helper_ask(new, "b", "make b", again=True)["hold"] > 0
    new.detailed_snapshot()
    assert [a for a in new._alerts if a["rule"] == "permission"] == []
