"""Why a waiting row waits: its turn failed, it asks, or it finished a turn.

`session_stats.waiting_reason` composes it once, `_enrich_agent_stubs`
publishes it on `waiting` rows alone, and the clients draw it without
re-deriving it. The buckets and the strip's counts are unchanged.
"""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from dark_army_daemon import daemon as daemon_module
from dark_army_daemon import session_stats as ss
from dark_army_daemon.daemon import BobDaemon
from dark_army_daemon.protocol import hook_payload_to_daemon_message

ROOT = Path(__file__).resolve().parents[2]
MAC = ROOT / "panel" / "Sources" / "BobPanel"


# --- the rule ----------------------------------------------------------------


@pytest.mark.parametrize("state, asking, card_hook, expected", [
    ("error", False, "", "failure"),
    ("error", False, "StopFailure", "failure"),
    # A retry is under way and the failure card is still up.
    ("working", False, "StopFailure", "failure"),
    ("waiting", True, "", "question"),
    # A live dialog outranks a card left from an earlier turn.
    ("working", True, "StopFailure", "question"),
    ("idle", False, "Stop", "turn"),
    ("confused", False, "Notification", "turn"),
    (None, False, "", "turn"),
])
def test_the_rule_table(state, asking, card_hook, expected):
    got = ss.waiting_reason(state, asking=asking, card_hook=card_hook)
    assert got == expected
    assert got in ss.WAITING_REASONS


def test_a_remembered_failure_is_a_failure_under_a_live_dialog():
    assert ss.waiting_reason("confused", asking=False,
                             card_hook="Notification",
                             turn_failed=True) == "failure"
    assert ss.waiting_reason("waiting", asking=True,
                             turn_failed=True) == "question"


def test_the_words_are_a_closed_set_of_three():
    assert ss.WAITING_REASONS == ("failure", "question", "turn")


# --- the publication ---------------------------------------------------------


def _session(d: BobDaemon, sid: str, state: str, hook: str = "",
             subagents=()) -> None:
    d._session_states[sid] = {
        "state": state, "last_event": time.time() - 60.0,
        "subagents": set(subagents), "cwd": "", "prompted": True,
    }
    if hook:
        d._active_notifications[sid] = {"hook": hook, "message": "m"}


def _waiting(snap: dict) -> dict:
    return {row["session_id"]: row for row in snap["waiting"]}


@pytest.mark.parametrize("state, hook, expected", [
    ("error", "StopFailure", "failure"),
    ("waiting", "", "question"),
    ("idle", "Stop", "turn"),
    ("working", "StopFailure", "failure"),
])
def test_the_daemon_publishes_the_reason(state, hook, expected):
    d = BobDaemon()
    _session(d, "s", state, hook)
    assert _waiting(d.detailed_snapshot())["s"]["waiting_reason"] == expected


def test_an_open_permission_prompt_is_a_question():
    d = BobDaemon()
    _session(d, "s", "idle", "Stop")
    d._prompts_by_session = lambda: {"s": {"request_id": "r"}}
    assert _waiting(d.detailed_snapshot())["s"]["waiting_reason"] == "question"


def test_a_codex_end_of_turn_is_not_a_question():
    """A Codex record's own `waiting` activity is an ended turn, not the hook
    stream's dialog state."""
    d = BobDaemon()
    stub = {
        "session_id": "codex-s", "project": "", "cwd": "", "state": "waiting",
        "subagents": 0, "subagent_ids": [], "pid": None, "current_tool": "",
        "kind": "interactive", "agent_activity": "waiting", "cli_name": "",
        "provider": "codex", "idle_seconds": 60.0,
        "_codex_stats": ss.SessionStats(), "_category": "waiting",
    }
    snap = d._enrich_agent_stubs([stub])
    assert _waiting(snap)["codex-s"]["waiting_reason"] == "turn"


def test_a_failed_turn_and_a_question_publish_different_reasons():
    d = BobDaemon()
    _session(d, "failed", "error", "StopFailure")
    _session(d, "asking", "waiting")
    rows = _waiting(d.detailed_snapshot())
    assert rows["failed"]["waiting_reason"] == "failure"
    assert rows["asking"]["waiting_reason"] == "question"


def test_the_key_is_absent_off_waiting_and_the_private_key_never_leaves():
    d = BobDaemon()
    _session(d, "failed", "error", "StopFailure")
    _session(d, "busy", "working")
    _session(d, "resting", "idle")
    d._finished["gone"] = {
        "finished_at": time.time() - 60.0,
        "finished_mono": time.monotonic() - 60.0,
        "end_reason": "ended",
        "stub": {
            "session_id": "gone", "project": "", "cwd": "", "state": "error",
            "subagents": 0, "subagent_ids": [], "pid": None,
            "current_tool": "", "kind": "interactive", "agent_activity": "",
            "cli_name": "", "provider": "claude", "_card_hook": "StopFailure",
        },
    }
    snap = d.detailed_snapshot()
    assert snap["running"] and snap["sleeping"] and snap["finished"]
    for bucket, rows in snap.items():
        for row in rows:
            if bucket != "waiting":
                assert "waiting_reason" not in row, bucket
            assert not [k for k in row if k.startswith("_card")], bucket
            assert "_turn_failed" not in row, bucket


def test_the_strips_counts_are_unchanged():
    d = BobDaemon()
    _session(d, "failed", "error", "StopFailure")
    _session(d, "asking", "waiting")
    d.detailed_snapshot()
    assert d._activity_counts()["attention"] == 2


# --- the hook stream ---------------------------------------------------------


@pytest.fixture
def no_waits(monkeypatch):
    """No hysteresis and no card grace: a hook shows at once."""
    monkeypatch.setattr(ss, "WAITING_HYSTERESIS_SECONDS", 0)
    monkeypatch.setattr(daemon_module, "CARD_GRACE_SECONDS", 0)


IDLE = {"hook_event_name": "Notification",
        "notification_type": "idle_prompt",
        "message": "Claude is waiting for your input"}
FAILED = {"hook_event_name": "StopFailure", "error": "server_error"}
TYPED = {"hook_event_name": "UserPromptSubmit", "prompt": "again"}
STOP = {"hook_event_name": "Stop"}


def _drive(d: BobDaemon, *payloads) -> None:
    async def run():
        for payload in payloads:
            await d._route_lifecycle(hook_payload_to_daemon_message(
                {"session_id": "s", "cwd": "", **payload}))

    asyncio.run(run())


def _failed_session(origin: str = "") -> BobDaemon:
    d = BobDaemon()
    _drive(d, {"hook_event_name": "SessionStart", "source": "startup"})
    if origin:
        d._session_states["s"]["origin"] = origin
    _drive(d, TYPED, FAILED)
    return d


def _reason(d: BobDaemon):
    row = _waiting(d.detailed_snapshot()).get("s")
    return row["waiting_reason"] if row else None


def test_the_idle_notification_leaves_a_failed_turn_failed(no_waits):
    d = _failed_session()
    assert _reason(d) == "failure"
    _drive(d, IDLE)
    assert d._active_notifications["s"]["hook"] == "Notification"
    assert _reason(d) == "failure"
    assert d._activity_counts()["attention"] == 1


@pytest.mark.parametrize("later, expected", [
    ((TYPED, STOP), "turn"),
    ((TYPED, IDLE), "turn"),
    ((STOP, IDLE), "turn"),
])
def test_a_new_prompt_or_a_later_stop_ends_the_failure(no_waits, later, expected):
    d = _failed_session()
    _drive(d, IDLE, *later)
    assert _reason(d) == expected


def test_dismissing_the_card_ends_the_failure(no_waits):
    d = _failed_session()
    _drive(d, IDLE)
    asyncio.run(d.dismiss_notification("s"))
    assert _reason(d) is None
    _drive(d, IDLE)
    assert _reason(d) == "turn"


def test_an_evicted_session_takes_its_failure_with_it(no_waits):
    d = _failed_session()
    d._forget_session("s", "evicted")
    assert "s" not in d._turn_failed()


def test_a_lead_tabs_idle_notification_still_drops_the_card(no_waits):
    """A Lead Agents reply is quiet by origin: the card goes and the row
    leaves `waiting`, so it wears no reason. Unchanged."""
    d = _failed_session(origin="mission||")
    assert _reason(d) == "failure"
    _drive(d, IDLE)
    assert "s" not in d._active_notifications
    assert _reason(d) is None


def test_a_row_the_hysteresis_holds_back_is_not_counted_twice(monkeypatch):
    monkeypatch.setattr(daemon_module, "CARD_GRACE_SECONDS", 0)
    d, tracker = _tracked()

    def push():
        d._note_waiting_reasons(d.detailed_snapshot())

    def settle():
        for key in ("last_event", "last_event_monotonic"):
            if key in d._session_states["s"]:
                d._session_states["s"][key] -= 10
        push()

    _drive(d, {"hook_event_name": "SessionStart", "source": "startup"}, TYPED)
    push()
    _drive(d, STOP)
    push()
    settle()
    _drive(d, IDLE)
    assert _waiting(d.detailed_snapshot())      # a reminder moves nothing
    _drive(d, STOP)
    assert not _waiting(d.detailed_snapshot())  # the veto this test is about
    push()
    settle()
    assert [w["reason"] for w in tracker.waits()] == ["turn"]
    # A real departure still ends the wait.
    _drive(d, TYPED)
    push()
    _drive(d, STOP)
    push()
    settle()
    assert [w["reason"] for w in tracker.waits()] == ["turn", "turn"]


# --- analytics ---------------------------------------------------------------


class _Tracker:
    def __init__(self):
        self.events = []

    def track(self, event, props=None, **_kw):
        self.events.append((event, dict(props or {})))
        return True

    def waits(self):
        return [p for e, p in self.events if e == "session_wait_started"]


def _rows(*pairs):
    return {"waiting": [
        {"session_id": sid, "waiting_reason": reason, "provider": "claude"}
        for sid, reason in pairs]}


def _tracked():
    d = BobDaemon()
    tracker = _Tracker()
    d._analytics = tracker
    return d, tracker


def test_a_wait_is_counted_once_while_its_reason_holds():
    d, tracker = _tracked()
    snap = _rows(("a", "failure"), ("b", "question"))
    d._note_waiting_reasons(snap)
    d._note_waiting_reasons(snap)
    assert tracker.waits() == [
        {"reason": "failure", "provider": "claude"},
        {"reason": "question", "provider": "claude"},
    ]


def test_a_changed_reason_and_a_returning_row_count_again():
    d, tracker = _tracked()
    d._note_waiting_reasons(_rows(("a", "turn")))
    d._note_waiting_reasons(_rows(("a", "failure")))
    assert len(tracker.waits()) == 2
    d._note_waiting_reasons(_rows())
    d._note_waiting_reasons(_rows(("a", "failure")))
    assert len(tracker.waits()) == 3


def test_a_raising_tracker_never_breaks_the_push():
    d, tracker = _tracked()

    def boom(*_a, **_kw):
        raise RuntimeError("no")

    tracker.track = boom
    d._note_waiting_reasons(_rows(("a", "failure")))


def test_the_push_counts_the_wait():
    import inspect

    source = inspect.getsource(BobDaemon._push_agents_snapshot)
    demote = source.index("self._apply_grok_finished_demote(snapshot)")
    assert source.index("self._note_waiting_reasons(snapshot)") > demote


# --- no client derives the reason --------------------------------------------


@pytest.mark.parametrize("name", [
    "TerminalTabs", "TerminalsPane", "CommRail", "PanelView"])
def test_no_tab_file_holds_reason_logic(name):
    text = (MAC / f"{name}.swift").read_text(encoding="utf-8")
    for banned in ('"StopFailure"', '"failure"', "error_kind"):
        assert banned not in text, banned
