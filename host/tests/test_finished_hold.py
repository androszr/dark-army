"""When Dark Army may close a finished step's terminal by itself
(`finished_hold.py`, `daemon_finished_hold.py`): the rule, and the last look
on the loop right before the close. Closing somebody's conversation is the
worst outcome, so every doubt keeps it open."""

from __future__ import annotations

import time

import pytest

from dark_army_daemon import finished_hold, input_draft
from dark_army_daemon.daemon import BobDaemon

#: A flagged agent with nothing open: the shape that may be closed.
CLEAR = dict(bucket="waiting", prompt=False, question=False, decision=False,
             helper=False, lost_stop=False, hook_state=True, failed=False,
             asked=False, quiet_seconds=60.0)


def test_what_keeps_a_finished_agent_open():
    def why(**over):
        return finished_hold.why_open(**{**CLEAR, **over})

    assert why() == ""
    assert why(bucket="running", lost_stop=True) == ""
    assert why(prompt=True, question=True) == "prompt"
    assert why(question=True, decision=True) == "question"
    assert why(decision=True, helper=True) == "decision"
    assert why(helper=True, hook_state=False) == "helper"
    assert why(hook_state=False, failed=True) == "unknown"
    assert why(failed=True, asked=True) == "failed"
    assert why(asked=True, quiet_seconds=1.0) == "asked"
    assert why(quiet_seconds=finished_hold.QUIET_SECONDS - 1) == "settling"
    assert why(bucket="running") == "working"
    assert why(bucket="running", lost_stop=True, asked=True) == "asked"
    # A normal finish closes as before, whatever its report happens to ask.
    late = dict(asked=True, failed=True, hook_state=False, quiet_seconds=0.0)
    assert why(bucket="sleeping", **late) == why(bucket="finished", **late) == ""
    assert set(finished_hold.WORDS) == {
        "prompt", "question", "decision", "helper", "unknown", "failed",
        "asked", "settling", "working", "typing", "other_agent", "starting",
        "project_held", "other"} and all(finished_hold.WORDS.values())


@pytest.mark.asyncio
async def test_the_last_look_leaves_it_open(tmp_path, monkeypatch):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    card = {"id": "c1", "column_name": "done", "session_id": "s1",
            "link_state": "live"}
    closed, box = [], [input_draft.EMPTY]

    async def board_call(verb, *args, **kw):
        return card

    async def close(sid, **kw):
        closed.append(sid)
        return True, ""

    monkeypatch.setattr(d, "_board_call", board_call)
    monkeypatch.setattr(d, "close_session_terminal", close)
    monkeypatch.setattr(d, "_draft_handle", lambda sid, handle="": "h1")
    monkeypatch.setattr(d, "_input_draft", lambda sid="", handle="": False)
    monkeypatch.setattr(d, "_read_input_box",
                        lambda handle: input_draft.Reading(box[0]))
    monkeypatch.setattr(d, "_roster_word", lambda sid: "idle")

    def arm(state="idle", bucket="waiting", quiet=60.0):
        d._agents_snapshot_cache = {bucket: [{"session_id": "s1"}]}
        d._session_states["s1"] = {
            "state": state, "provider": "claude",
            "last_event_monotonic": time.monotonic() - quiet}

    async def look():
        closed.clear()
        return await d._close_finished_agent(card, "s1")

    arm()
    assert await look() == (True, "") and closed == ["s1"]
    arm(state="thinking")
    assert await look() is None and not closed
    # A permission dialog with no prompt row (a restart forgot it).
    arm(state="waiting")
    d._session_states["s1"]["current_tool"] = "Bash"
    d._agents_snapshot_cache["waiting"][0]["waiting_reason"] = "question"
    assert await look() is None and not closed
    # A screen that cannot be read, or no terminal to read at all.
    arm()
    box[0] = input_draft.UNREAD
    assert await look() is None and not closed
    box[0] = input_draft.EMPTY
    monkeypatch.setattr(d, "_draft_handle", lambda sid, handle="": "")
    assert await look() is None and not closed
    monkeypatch.setattr(d, "_draft_handle", lambda sid, handle="": "h1")
    arm()
    d._pending_questions["s1"] = {"text": "Which?"}
    assert await look() is None and not closed
    d._pending_questions.clear()
    monkeypatch.setattr(d, "_input_draft", lambda sid="", handle="": True)
    assert await look() is None and not closed
    monkeypatch.setattr(d, "_input_draft", lambda sid="", handle="": False)
    d.__dict__["_box_key_at"] = {"h1": time.monotonic()}
    assert await look() is None and not closed
    d.__dict__["_box_key_at"] = {}
    # A lost Stop: the row reads as working, nothing heard since the restart.
    arm(state="working", bucket="running")
    d._restored_at = time.monotonic() - 120
    d._session_states["s1"]["last_event_monotonic"] = d._restored_at
    box[0] = input_draft.UNREAD                 # a dialog is on the screen
    assert await look() is None and not closed
    box[0] = input_draft.EMPTY
    assert await look() == (True, "") and closed == ["s1"]
