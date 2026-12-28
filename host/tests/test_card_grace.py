"""A Stop nothing explains gets one more look before it becomes a card.

The card, its chime and the buzz wait `CARD_GRACE_SECONDS`; any hook for the
session in between cancels them. StopFailure is never held. Every raised
Stop / Notification card's end is recorded.
"""
import asyncio
import logging
import time

import pytest

from dark_army_daemon import daemon as daemon_mod
from dark_army_daemon.daemon import BobDaemon

GRACE = 0.05


@pytest.fixture(autouse=True)
def _grace(monkeypatch):
    monkeypatch.setattr(daemon_mod, "CARD_GRACE_SECONDS", GRACE)


def _daemon():
    d = BobDaemon()
    d._schedule_notification_sound = lambda: None  # the chime is the set
    d._session_states["s"] = {"state": "working", "last_event": time.time(),
                              "prompted": True, "subagents": set()}
    return d


def _stop(hook="Stop"):
    return {"event": "add", "hook": hook, "session_id": "s",
            "message": "Waiting for input"}


def _tool():
    return {"event": "tool_use", "hook": "PreToolUse", "session_id": "s",
            "tool_name": "Bash"}


def test_a_tool_call_within_the_grace_means_no_card_and_no_chime():
    d = _daemon()

    async def go():
        await d._handle_message(_stop())
        assert "s" not in d._active_notifications
        await d._handle_message(_tool())
        await asyncio.sleep(GRACE * 3)
    asyncio.run(go())
    assert "s" not in d._active_notifications
    assert not d._pending_sound_sessions


def test_silence_raises_the_card_after_the_grace():
    d = _daemon()

    async def go():
        await d._handle_message(_stop())
        assert "s" not in d._active_notifications
        await asyncio.sleep(GRACE * 3)
    asyncio.run(go())
    assert "s" in d._active_notifications
    assert "s" in d._pending_sound_sessions


def test_a_stop_failure_is_raised_at_once():
    d = _daemon()
    asyncio.run(d._handle_message(_stop("StopFailure")))
    assert "s" in d._active_notifications


def test_a_session_forgotten_during_the_grace_raises_nothing():
    d = _daemon()

    async def go():
        await d._handle_message(_stop())
        d._forget_session("s", "ended")
        await asyncio.sleep(GRACE * 3)
    asyncio.run(go())
    assert "s" not in d._active_notifications
    assert not d._card_grace


def test_a_card_that_is_already_showing_is_refreshed_at_once():
    d = _daemon()
    d._active_notifications["s"] = _stop()

    async def go():
        await d._handle_message(_stop("Notification"))
    asyncio.run(go())
    assert d._active_notifications["s"]["hook"] == "Notification"


def test_the_recheck_reads_the_late_transcript(tmp_path):
    import json
    tp = tmp_path / "s.jsonl"
    d = _daemon()
    d._session_states["s"]["transcript_path"] = str(tp)

    async def go():
        await d._handle_message(_stop())
        tp.write_text(json.dumps({"type": "assistant", "message": {
            "role": "assistant", "content": [{"type": "text", "text":
            "## Work done\n**Asked:** x"}]}}) + "\n")
        await asyncio.sleep(GRACE * 3)
    asyncio.run(go())
    assert "s" not in d._active_notifications
    assert d._session_states["s"]["state"] == "idle"


def test_the_end_of_a_stretch_is_logged_with_its_outcome(caplog):
    caplog.set_level(logging.INFO, logger="dark-army")
    d = _daemon()

    async def go():
        await d._handle_message(_stop())
        await asyncio.sleep(GRACE * 3)
        await d._handle_message(_tool())
    asyncio.run(go())
    assert "Needs-you ended for s: self_resumed after 0s" in caplog.text
    # A line Dark Army typed ends the next one: nobody answered it.
    d._raise_card("s", _stop())
    asyncio.run(d._handle_message({
        "event": "dismiss", "hook": "UserPromptSubmit", "session_id": "s",
        "own_prompt": True}))
    assert "Needs-you ended for s: own_prompt after" in caplog.text


@pytest.mark.parametrize("msg,outcome", [
    ({"event": "dismiss", "hook": "UserPromptSubmit"}, "person"),
    ({"event": "dismiss", "hook": "UserPromptSubmit", "machine_prompt": True},
     "machine_prompt"),
    ({"event": "dismiss", "hook": "SessionEnd"}, "ended"),
])
def test_each_way_a_stretch_ends(msg, outcome, caplog):
    caplog.set_level(logging.INFO, logger="dark-army")
    d = _daemon()

    async def go():
        d._raise_card("s", _stop())
        await d._handle_message({"session_id": "s", **msg})
    asyncio.run(go())
    assert f"Needs-you ended for s: {outcome} after" in caplog.text


def test_the_event_carries_only_closed_words_a_number_and_a_bool():
    d = _daemon()
    sent = []

    class Tracker:
        def track(self, event, props=None, **kw):
            sent.append((event, props))
    d._analytics = Tracker()
    d._session_states["s"]["origin"] = "card-start|abc|build"
    d._raise_card("s", _stop())
    d._drop_card("s", "finished")
    assert sent == [("needs_you_ended", {
        "outcome": "finished", "seconds": 0, "card_run": True,
        "cause": "turn", "row": "card", "roster": "unknown"})]


@pytest.mark.parametrize("late", [
    {"event": "subagent_stop", "hook": "SubagentStop", "agent_id": "x",
     "subagent_type": "x"},
    {"event": "compact", "hook": "PreCompact"},
    {"event": "session_start", "hook": "SessionStart", "source": "compact"},
    {"event": "tool_done", "hook": "PostToolUse", "tool_name": "Bash"},
])
def test_an_event_that_proves_nothing_does_not_cancel_the_card(late):
    d = _daemon()

    async def go():
        await d._handle_message(_stop())
        await d._handle_message({"session_id": "s", **late})
        await asyncio.sleep(GRACE * 3)
    asyncio.run(go())
    assert "s" in d._active_notifications


def test_the_recheck_honours_the_stops_own_false_verdict(tmp_path):
    import json
    tp = tmp_path / "s.jsonl"
    tp.write_text(json.dumps({"type": "assistant", "message": {
        "role": "assistant", "content": [{"type": "text", "text":
        "## Work done\n**Asked:** x"}]}}) + "\n")
    d = _daemon()
    d._session_states["s"]["transcript_path"] = str(tp)

    async def go():
        await d._handle_message({**_stop(), "quiet_report": False})
        await asyncio.sleep(GRACE * 3)
    asyncio.run(go())
    assert "s" in d._active_notifications


def test_a_recheck_that_finds_it_parked_restores_the_state():
    d = _daemon()

    async def go():
        await d._handle_message(_stop())
        assert d._session_states["s"]["state"] == "idle"
        d._session_states["s"]["subagents"] = {"late"}  # arrived unseen
        d._session_states["s"]["subagent_event_at"] = time.time()
        await asyncio.sleep(GRACE * 3)
    asyncio.run(go())
    assert "s" not in d._active_notifications
    assert d._session_states["s"]["state"] == "working"


def test_the_recheck_asks_the_one_verdict():
    d = _daemon()
    asked = []

    def verdict(session_id, msg, restamp=True):
        asked.append(msg["hook"])
        return ("", len(asked) > 1)
    d._card_verdict = verdict

    async def go():
        await d._handle_message(_stop())
        await asyncio.sleep(GRACE * 3)
    asyncio.run(go())
    assert asked == ["Stop", "Stop"]
    assert "s" not in d._active_notifications


# --- an ordinary answer calls the person --------------------------------------

def test_an_ordinary_answer_calls_whatever_an_older_hook_sent(tmp_path):
    """An older handler's `asks_nothing` and an older build's saved
    `your_turn_at` change nothing."""
    path = tmp_path / "sessions.json"
    d = _daemon()
    d._sessions_path = path
    d._session_states["s"]["your_turn_at"] = time.time()

    async def go():
        await d._handle_message({"session_id": "s", **_stop(),
                                 "asks_nothing": True, "asks_person": False,
                                 "quiet_report": False})
        await asyncio.sleep(GRACE * 3)
    asyncio.run(go())
    assert "s" in d._active_notifications
    d._session_states["s"]["last_event_monotonic"] -= 200
    row = d.detailed_snapshot()["waiting"][0]
    assert row["session_id"] == "s" and "your_turn" not in row
