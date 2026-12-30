"""Dark Army's own line never submits a half-typed draft
(`docs/pty-broker-contract.md`, *A draft keeps apart*).

The pty here holds a real `Screen` and draws Claude Code's measured box; one
case at the end runs a real `PtyHost` over a small stand-in program."""

from __future__ import annotations

import asyncio
import sys
import textwrap
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import chief, input_draft, ptyhost, session_io
from dark_army_daemon import typed_line
from dark_army_daemon import daemon as dm
from dark_army_daemon.daemon import BobDaemon
from dark_army_daemon.ptyhost import PtyHost
from dark_army_daemon.vtgrid import Screen
from tests.test_chief_agent import _pool
from tests.test_input_draft import noticed_list, paint
from tests.test_mission_control import checkout, daemon  # noqa: F401 — fixtures


class BoxPty:
    """A terminal per session drawing Claude Code's box, and submitting what
    is in it on Enter."""

    def __init__(self, *sids):
        self.writes: list = []
        self.submitted: list = []
        self.boxes: dict = {sid: "" for sid in sids}
        self.screens = {sid: Screen(80, 24) for sid in sids}
        self.on_write = None
        for sid in sids:
            self._draw(sid)

    def _draw(self, sid):
        rule = "─" * 80
        rows = self.boxes[sid].split("\n")
        body = "\r\n  ".join(rows)
        self.screens[sid].feed(
            f"\x1b[2J\x1b[H{rule}\r\n❯\u00a0{body}\x1b7\x1b[7m \x1b[0m\r\n"
            f"{rule}\x1b8")

    def type_draft(self, sid, words):
        self.boxes[sid] = words
        self._draw(sid)

    @staticmethod
    def _sid(handle):
        return handle[2:]

    def write(self, handle, text="", data=None):
        sid = self._sid(handle)
        text = data.decode() if data is not None else text
        self.writes.append((sid, text))
        if self.on_write:
            self.on_write(sid, text)
        if text == "\r":
            self.submitted.append((sid, self.boxes[sid]))
            self.boxes[sid] = ""
        elif text == "\x15":
            rows = self.boxes[sid].split("\n")
            self.boxes[sid] = "\n".join(rows[:-1])
        else:
            self.boxes[sid] += text
        self._draw(sid)
        return True

    async def drain(self, handle, timeout):
        return True

    def screen(self, handle):
        return self.screens.get(self._sid(handle))

    def get(self, handle):
        sid = self._sid(handle)
        if sid not in self.boxes:
            return None
        return SimpleNamespace(exited=False, session_id=sid, handle=handle)

    def for_session(self, sid):
        return "h-" + sid if sid in self.boxes else None

    def owns(self, pid):
        return None

    def terminals(self):
        return []


def _journal(d, monkeypatch):
    intents: list = []

    async def begin(kind, sid, *a, **kw):
        intents.append(kind)
        return "a-1"

    async def nothing(*a, **kw):
        return ""

    monkeypatch.setattr(d, "_journal_begin", begin)
    monkeypatch.setattr(d, "_journal_intent", nothing)
    monkeypatch.setattr(d, "_journal_result", nothing)
    return intents


def _events(d, monkeypatch):
    events: list = []
    monkeypatch.setattr(d, "track_event",
                        lambda e, p=None, **kw: events.append((e, p)))
    return events


def _fast(monkeypatch):
    real_sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda s: real_sleep(0))


_REAL_SLEEP = asyncio.sleep       # `_fast` patches the module's own


async def _until(cond, seconds: float = 10.0):
    """Wait for `cond` in real time, never a count of loop turns: a delivery
    may sit in an executor write for longer than any count."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if cond():
            return
        await _REAL_SLEEP(0.001)
    raise AssertionError("condition never held")


def _held(d, tab: str = "main"):
    """Whether `tab`'s delivery has looked and found the draft."""
    return lambda: (d._chief_state().get("holds", {}).get(tab)
                    or {}).get("why") == "draft"


def _lead(daemon, monkeypatch, tabs, cats=None):
    d, _store = daemon
    cats = cats if cats is not None else {s: "waiting" for s in tabs.values()}
    _pool(d, monkeypatch, tabs, cats)
    monkeypatch.setattr(d, "_reconciled_categories", lambda: dict(cats))
    pty = BoxPty(*tabs.values())
    d._pty = pty
    return d, pty


DRAFT = "half typed words"


# --- each route writes nothing ----------------------------------------------


@pytest.mark.asyncio
async def test_a_line_typed_into_a_draft_is_refused(daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    pty.type_draft("l1", DRAFT)
    events = _events(d, monkeypatch)
    ok, detail = await d._terminal_line_input("h-l1", "a hand-off", "l1")
    assert (ok, detail) == (False, dm.TERMINAL_DRAFT_REFUSAL)
    assert pty.writes == [] and pty.boxes["l1"] == DRAFT
    await d._terminal_line_input("h-l1", "again", "l1")
    held = [e for e in events if e[0] == "typed_line_held"]
    assert held == [("typed_line_held",
                     {"route": "message", "seen_by": "screen"})]


@pytest.mark.asyncio
async def test_the_persons_comm_message_is_refused(daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    pty.type_draft("l1", DRAFT)
    ok, detail = await d.reply_to_session("l1", "from my phone")
    assert (ok, detail) == (False, dm.TERMINAL_DRAFT_REFUSAL)
    ok, detail = await d.terminal_input("l1", "from the panel")
    assert (ok, detail) == (False, dm.TERMINAL_DRAFT_REFUSAL)
    assert pty.writes == []


@pytest.mark.asyncio
async def test_a_bare_enter_is_the_person_submitting(daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    pty.type_draft("l1", DRAFT)
    ok, _ = await d._terminal_line_input("h-l1", "", "l1")
    assert ok and pty.submitted == [("l1", DRAFT)]


def _typing_stub(monkeypatch):
    sent: list = []

    async def send_text(pid, tty, text, newline=True, **kw):
        sent.append(text)
        return {"sent": True}

    monkeypatch.setattr(session_io, "send_text", send_text)
    monkeypatch.setattr(session_io, "can_send_text", lambda *a: True)
    return sent


ROWS = "a longer draft\nthat the person\nhas not sent"


def _goal_cards(store, sid: str = "l1") -> tuple:
    """A running goal and one card of it, both held by `sid`."""
    goal, _ = store.create({"title": "Goal: x", "project": "bob",
                            "root": "/tmp", "prompt": "go", "tool": "claude",
                            "kind": "goal", "column_name": "in_progress"})
    kid, _ = store.create({"title": "a step", "project": "bob",
                           "root": "/tmp", "prompt": "go", "tool": "claude",
                           "goal_id": goal["id"],
                           "column_name": "in_progress"})
    for card in (goal, kid):
        store.update(card["id"], {"session_id": sid, "link_state": "live"})
    return goal, kid


@pytest.mark.asyncio
@pytest.mark.parametrize("route", [
    "typed_reply", "wrap_up", "autocompact", "limit_resume", "handoff_ask",
    "analytics_review", "goal_wake", "goal_thread_wake", "card_message",
    "lead_message", "persons_wrap_up", "low_priority"])
async def test_the_kill_line_routes_write_nothing(daemon, monkeypatch, route):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"}, {"l1": "sleeping"})
    _goal, kid = _goal_cards(daemon[1])
    pty.type_draft("l1", ROWS)
    sent = _typing_stub(monkeypatch)
    intents = _journal(d, monkeypatch)
    monkeypatch.setattr(d, "_ensure_session_pid", lambda *a: 4242)
    monkeypatch.setattr(d, "_roster_pid", lambda *a: 4242)
    monkeypatch.setattr("dark_army_daemon.limit_resume.is_limit_card",
                        lambda card: True)
    if route == "low_priority":
        monkeypatch.setattr(d, "_session_provider", lambda sid: "claude")
        d._active_notifications["l1"] = {"hook": "StopFailure",
                                         "error_kind": "rate_limit"}
    if route == "typed_reply":
        result = await d._reply_by_typing("l1", "hello")
    elif route == "wrap_up":
        result = await d._wrap_up_session_now("l1", lambda: True)
    elif route == "autocompact":
        result = await d._auto_compact_now("l1", 4242, "claude")
    elif route == "limit_resume":
        result = await d._limit_resume_now("l1", 4242)
    elif route == "handoff_ask":
        result = await d._handoff_ask_now("l1", SimpleNamespace(kind="adhoc"))
    elif route == "analytics_review":
        result = await d._analytics_review_now("l1", "review")
    elif route == "goal_wake":
        result = await d._goal_wake_now("l1", "AUTOPILOT: go")
    elif route == "goal_thread_wake":
        result = await d._goal_thread_wake_now(kid["id"], "l1", "wake")
    elif route == "card_message":
        result = await d._message_card_now(kid["id"], "hello")
    elif route == "lead_message":
        result = (await d._lead_line_now("l1", "a Lead's words"))[:2]
    elif route == "persons_wrap_up":
        result = await d._wrap_up_session_now("l1")
    else:
        result = await d._low_priority_session_now("l1")
    assert result == (False, dm.TERMINAL_DRAFT_REFUSAL)
    assert sent == [] and pty.writes == [] and intents == []
    assert pty.boxes["l1"] == ROWS
    assert d._goal_thread_times() == {}, "a wake was spent on a draft"


@pytest.mark.asyncio
async def test_autopilot_waits_over_a_draft_then_sends_one_wake(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"}, {"l1": "sleeping"})
    goal, _kid = _goal_cards(daemon[1])
    pty.type_draft("l1", ROWS)

    async def send_text(pid, tty, text, newline=True, **kw):
        pty.write("h-l1", text[0])
        pty.write("h-l1", text[1:])
        pty.write("h-l1", "\r")
        return {"sent": True}

    closed: list = []

    async def close(sid, **kw):
        closed.append(sid)
        return True, ""

    monkeypatch.setattr(session_io, "send_text", send_text)
    monkeypatch.setattr(d, "push_channel_event", AsyncMock(return_value=False))
    monkeypatch.setattr(d, "close_session_terminal", close)
    monkeypatch.setattr(d, "_roster_pid", lambda *a: 4242)
    monkeypatch.setattr(d, "_ensure_session_pid", lambda *a: 4242)
    notes = lambda: [m["text"] for m in daemon[1].messages(goal["id"])]
    published: list = []

    async def publish():
        published.append(len(notes()))

    monkeypatch.setattr(d, "_publish_board", publish)
    d._goal_wakes = [("l1", "AUTOPILOT: a card finished")]
    await d._flush_goal_starts()
    assert await d._swap_unreachable_pilot("l1") == "busy"
    assert not closed and not pty.writes and notes() == []
    d.GOAL_DRAFT_NOTE_SECONDS = 0.0
    await d._flush_goal_starts()
    await d._flush_goal_starts()
    assert len(notes()) == 1 and "Autopilot is waiting" in notes()[0]
    assert published == [1], "the note's card was not published"
    assert pty.boxes["l1"] == ROWS and not closed
    pty.type_draft("l1", "")
    await d._flush_goal_starts()
    await d._flush_goal_starts()
    assert pty.submitted == [("l1", "AUTOPILOT: a card finished")]
    assert d._goal_wakes == []
    # Dark Army's own words that will not clear hold a wake too: said once.
    monkeypatch.setattr(d, "_own_words_in_box", lambda *a, **k: True)
    monkeypatch.setattr(d, "_input_line_ready", AsyncMock(return_value=False))
    d._goal_wakes = [("l1", "AUTOPILOT: another")]
    await d._flush_goal_starts()
    await d._flush_goal_starts()
    assert len(notes()) == 2 and not closed
    assert d._goal_wakes == [("l1", "AUTOPILOT: another")]


@pytest.mark.asyncio
async def test_a_dropped_lead_line_is_cleared_whole(daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    words = "a Lead's long line\nthat wraps\nover rows"
    refused: list = []

    async def send_text(pid, tty, text, newline=True, still_clear=None):
        line = session_io.note_typed("h-l1", text[1:])
        if line is not None:
            typed_line.RECORDS["h-l1"] = line
        pty.type_draft("l1", text[1:])
        refused.append("changed")
        assert not still_clear()
        return {"sent": False, "typedNotSent": True}

    monkeypatch.setattr(session_io, "send_text", send_text)
    monkeypatch.setattr(d, "_roster_pid", lambda *a: 4242)
    monkeypatch.setattr(d, "_ensure_session_pid", lambda *a: 4242)
    monkeypatch.setattr(d, "_answer_hint_on", lambda *a: False)
    _fast(monkeypatch)
    _ok, _detail, why, left, _where = await d._lead_line_now(
        "l1", words, lambda: refused[0] if refused else "")
    assert why == "changed" and left is False
    assert pty.boxes["l1"] == "" and pty.submitted == []


@pytest.mark.asyncio
async def test_a_late_refused_press_is_listed_and_a_wake_is_not(
        daemon, monkeypatch):
    d, _pty = _lead(daemon, monkeypatch, {"main": "l1"})
    refused = (False, session_io.PTY_DRAFT_REFUSAL)
    for name in ("_message_card_now", "_wrap_up_session_now",
                 "_low_priority_session_now"):
        monkeypatch.setattr(d, name, AsyncMock(return_value=refused))

    async def wake():
        return refused

    await d._steer("card_message", "l1", {"card_id": "c", "text": "from Lead"})
    await d._steer("wrap_up", "l1", {})
    await d._steer("low_priority", "l1", {})
    await d._steer("goal_wake", "l1", {}, work=wake)
    await d._steer("wrap_up", "l1", {}, work=wake)
    listed = [u.kind for u in d._steer_undelivered["l1"]]
    assert listed == ["card_message", "wrap_up", "low_priority"]


# --- hand-offs are held, then typed once -------------------------------------


@pytest.mark.asyncio
async def test_a_named_hand_off_waits_for_the_box_then_goes_alone(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    pty.type_draft("l1", DRAFT)
    _fast(monkeypatch)
    ok, detail = await d.chief_delegate("bob", "mission", "add enrolling",
                                        tab="main")
    assert ok and "unsent words in its input box" in detail, detail
    await _until(_held(d))
    state = d._chief_state()
    assert pty.writes == [] and not state["delegations"]
    assert len(state["queued"]["main"]) == 1
    pty.type_draft("l1", "")
    await _until(lambda: pty.submitted)
    assert len(pty.submitted) == 1
    assert "add enrolling" in pty.submitted[0][1]
    assert DRAFT not in pty.submitted[0][1]
    await _until(lambda: "l1" in state["delegations"])


@pytest.mark.asyncio
async def test_two_waiting_hand_offs_keep_their_order(daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    pty.type_draft("l1", DRAFT)
    _fast(monkeypatch)
    await d.chief_delegate("bob", "mission", "first job", tab="main")
    await d.chief_delegate("bob", "mission", "second job", tab="main")
    pty.type_draft("l1", "")
    await _until(lambda: "l1" in d._chief_state()["delegations"])
    d._chief_state()["delegations"].pop("l1")
    await _until(lambda: len(pty.submitted) == 2)
    assert "first job" in pty.submitted[0][1]
    assert "second job" in pty.submitted[1][1]


@pytest.mark.asyncio
async def test_an_untargeted_hand_off_goes_to_a_lead_with_an_empty_box(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1", "t2": "l2"})
    pty.type_draft("l1", DRAFT)
    ok, detail = await d.chief_delegate("bob", "mission", "look at X")
    assert ok, detail
    assert [sid for sid, _ in pty.submitted] == ["l2"]
    assert pty.boxes["l1"] == DRAFT


@pytest.mark.asyncio
async def test_a_replacing_hand_off_waits_for_the_draft(daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"}, {"l1": "running"})
    pty.type_draft("l1", DRAFT)
    _fast(monkeypatch)
    ok, detail = await d.chief_delegate("bob", "mission", "stop, do Y",
                                        tab="main", replaces=True)
    assert ok, detail
    await _until(_held(d))
    assert pty.writes == []
    pty.type_draft("l1", "")
    await _until(lambda: pty.submitted)
    assert "stop, do Y" in pty.submitted[0][1]


@pytest.mark.asyncio
async def test_a_milestone_is_held(daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    pty.type_draft("l1", DRAFT)
    _fast(monkeypatch)
    ok, detail = d._delegate_queue(
        "bob", "mission", "main", "From Dark Army, for the card X: merged",
        "tab main", kind="milestone", card="c1")
    assert ok, detail
    await _until(_held(d))
    assert pty.writes == []
    # A window over the box holds it too, and is tried once, not every tick.
    events = _events(d, monkeypatch)
    pty.type_draft("l1", "")
    paint(pty.screens["l1"], noticed_list(80))
    met = lambda: [e for e in events if e[0] == "typed_line_window_met"]
    await _until(met)
    await _until(lambda: (d._chief_state().get("holds", {}).get("main")
                          or {}).get("why") == "window")
    await _REAL_SLEEP(0.3)
    assert pty.writes == [] and len(met()) == 1
    pty.type_draft("l1", "")             # the box drawn again: it is closed
    await _until(lambda: pty.submitted)
    assert len(pty.submitted) == 1
    assert "merged" in pty.submitted[0][1]


@pytest.mark.asyncio
async def test_a_draft_that_appears_before_typing_keeps_the_item(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    pty.type_draft("l1", DRAFT)
    ready = d._delegate_ready
    seen = []

    def stale(sid, addressed=False):
        if not seen:
            seen.append(1)
            return True
        return ready(sid, addressed)

    monkeypatch.setattr(d, "_delegate_ready", stale)
    _fast(monkeypatch)
    d._delegate_queue("bob", "mission", "main", "the job", "tab main",
                      cards=["c1"])
    await _until(lambda: seen)
    await _until(_held(d))              # refused, put back, looked again
    state = d._chief_state()
    assert [e["text"] for e in state["queued"]["main"]] == ["the job"]
    assert state["queued"]["main"][0]["cards"] == ["c1"]
    assert not state["lines"]
    pty.type_draft("l1", "")
    await _until(lambda: pty.submitted)
    assert pty.submitted == [("l1", "the job")]


@pytest.mark.asyncio
async def test_a_queued_answer_is_held(daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    pty.type_draft("l1", DRAFT)
    _fast(monkeypatch)
    monkeypatch.setattr(d, "_delegate_free", lambda *a, **kw: True)
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    monkeypatch.setattr(d, "_delegate_ready", lambda *a, **kw: False)
    ok, detail = await d._queue_route(
        {"source": "mission", "target": "mission", "session_id": "l1",
         "question": "which?", "who": "Alpha", "id": ""}, "the second")
    assert ok, detail
    assert pty.writes == []
    line = d._chief_state()["queued"]["main"]
    assert line[0]["kind"] == "answer"


@pytest.mark.asyncio
async def test_the_note_ask_refused_by_a_draft_keeps_the_job(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    pty.type_draft("l1", DRAFT)
    monkeypatch.setattr(d, "_lead_block", lambda *a: "")
    monkeypatch.setattr(d, "_lead_cards", lambda tab: [{"id": "c1"}])
    monkeypatch.setattr(d, "_delegate_has_history", lambda sid: True)
    item = {"text": "new job", "at": 1.0, "new_job": True, "tied": True}
    line = [item]
    await d._lead_fresh_step("bob", "main", "l1", line, item, "tab main")
    assert line == [item] and "noted_at" not in item
    assert pty.writes == []


@pytest.mark.asyncio
async def test_no_clear_is_typed_into_a_draft_and_the_job_stays(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    pty.type_draft("l1", DRAFT)
    sent = _typing_stub(monkeypatch)
    monkeypatch.setattr(d, "_roster_pid", lambda *a: 4242)
    monkeypatch.setattr(d, "_lead_block", lambda *a: "")
    item = {"text": "new job", "at": 1.0, "new_job": True, "tied": True,
            "conv": "l1"}
    line = [item]
    await d._lead_clear("bob", "main", "l1", line, item, "tab main",
                        "HANDOVER", False, 1.0)
    assert line == [item] and sent == [] and pty.writes == []


@pytest.mark.asyncio
async def test_a_hand_over_refused_by_a_draft_is_kept(daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l2"})
    pty.type_draft("l2", DRAFT)
    monkeypatch.setattr(d, "_delegate_ready", lambda *a, **kw: True)
    _fast(monkeypatch)
    real_lead_line = d._lead_line
    tried = []

    async def lead_line(sid, text):
        tried.append(text)
        return await real_lead_line(sid, text)

    monkeypatch.setattr(d, "_lead_line", lead_line)
    d._delegate_later("bob", "mission", "main", "l1", "THE JOB", fresh=False,
                      handover="THE HANDOVER")
    await _until(lambda: len(tried) >= 2)    # refused, kept, tried again
    assert pty.writes == []
    meta = d._chief_state()["pending_meta"]["main"]
    assert meta["handover"] == "THE HANDOVER"
    pty.type_draft("l2", "")
    await _until(lambda: len(pty.submitted) == 1)
    assert pty.submitted[0][1] == "THE HANDOVER"


@pytest.mark.asyncio
async def test_the_states_line_names_the_draft(daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    pty.type_draft("l1", DRAFT)
    d._session_states["l1"] = {"state": "idle"}
    words = d._delegate_state_words(
        {"tab": "main", "session_id": "l1", "label": "tab main"})
    assert words == ("has unsent words in its input box, and Dark Army cannot "
                     "tell whose")
    assert await d._delegate_hold_why("main", "l1") == "draft"
    long, short = chief.HELD_WHY_WORDS["draft"]
    assert short == "unsent words in its input box"
    assert "draft" not in chief._HELD_REPLACEABLE
    assert "unsent words" in chief.held_back_line(
        "mission", "Alpha", "draft", ["x"])


# --- the briefing and the nudge ----------------------------------------------


@pytest.mark.asyncio
async def test_the_briefing_waits_and_keys_land_after_its_enter(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "bob"})
    monkeypatch.setattr(d, "push_channel_event", AsyncMock(return_value=False))
    pty.type_draft("bob", DRAFT)
    assert await d._chief_deliver("bob", "BRIEFING") is False
    assert pty.writes == []
    pty.type_draft("bob", "")

    def press(sid, text):
        if text == "BRIEFING":
            pty.on_write = None
            d.terminal_stream_input("h-bob", b"k")

    pty.on_write = press
    assert await d._chief_deliver("bob", "BRIEFING") is True
    assert [t for _, t in pty.writes] == ["BRIEFING", "\r", "k"]
    assert pty.submitted == [("bob", "BRIEFING")]


@pytest.mark.asyncio
async def test_the_nudge_keeps_its_attempt_on_a_draft(daemon, monkeypatch,
                                                      tmp_path):
    from tests.test_lead_never_waits import WAITS, _transcript
    import time
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"}, {"l1": "running"})
    pty.type_draft("l1", DRAFT)
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    d._session_states["l1"] = {
        "transcript_path": _transcript(tmp_path, WAITS[0], time.time() - 120),
        "state": "working"}
    state = d._chief_state()
    await d._lead_wait_nudge("main", "l1", [{"text": "x"}])
    assert pty.writes == []
    assert state["nudges"]["l1"]["calls"] == []


# --- the box holds Dark Army's own words --------------------------------------


@pytest.mark.asyncio
async def test_own_words_left_by_a_dialog_are_cleared_first(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    session_io.remember_typed("h-l1", "an earlier briefing")
    pty.type_draft("l1", "an earlier briefing")
    ok, detail = await d._terminal_line_input("h-l1", "the next line", "l1")
    assert ok, detail
    assert pty.submitted == [("l1", "the next line")]


@pytest.mark.asyncio
async def test_own_words_after_a_key_of_the_persons_hold(daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    session_io.remember_typed("h-l1", "an earlier briefing")
    pty.type_draft("l1", "an earlier briefing")
    d._terminal_raw_input("h-l1", b"!")
    monkeypatch.setattr(input_draft, "KEYS_FRESH_SECONDS", 0.0)
    pty.writes.clear()
    ok, detail = await d._terminal_line_input("h-l1", "next", "l1")
    assert (ok, detail) == (False, dm.TERMINAL_DRAFT_REFUSAL)
    assert pty.writes == []


@pytest.mark.asyncio
async def test_a_key_pressed_while_typing_holds_back_the_enter(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})

    def press(sid, text):
        if text == "the line":
            pty.on_write = None
            d._terminal_raw_input("h-l1", b"z")

    pty.on_write = press
    ok, detail = await d._terminal_line_input("h-l1", "the line", "l1")
    assert (ok, detail) == (False, dm.TERMINAL_TYPED_NOT_SENT_REFUSAL)
    assert pty.submitted == []


# --- the clear that did not take ----------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("box,wipes", [("/clear", True), (DRAFT, False),
                                       ("", False)])
async def test_the_failed_clear_wipes_only_its_own(daemon, monkeypatch,
                                                   box, wipes):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    pty.type_draft("l1", box)
    monkeypatch.setattr(d, "_delegate_reroute", AsyncMock(), raising=False)
    monkeypatch.setattr(d, "_delegate_free", lambda *a, **kw: False)
    monkeypatch.setattr(d, "open_mission_tab",
                        AsyncMock(return_value=(False, "no")))
    await d._delegate_clear_failed("bob", "mission", "main", "l1", "job")
    assert (("l1", "\x15") in pty.writes) is wipes


# --- unreadable, keys, codex ---------------------------------------------------


@pytest.mark.asyncio
async def test_an_unreadable_box_types_as_today_and_is_counted_once(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    events = _events(d, monkeypatch)
    pty.screen = lambda handle: None
    for _ in range(2):
        ok, _ = await d._terminal_line_input("h-l1", "hi", "l1")
        assert ok
    assert [e for e, _ in events].count("input_box_unread") == 1


@pytest.mark.asyncio
async def test_open_words_hold_an_unreadable_box(daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    events = _events(d, monkeypatch)
    d._terminal_raw_input("h-l1", b"ab")
    monkeypatch.setattr(input_draft, "KEYS_FRESH_SECONDS", 0.0)
    pty.screen = lambda handle: None
    pty.writes.clear()
    ok, detail = await d._terminal_line_input("h-l1", "hi", "l1")
    assert (ok, detail) == (False, dm.TERMINAL_DRAFT_REFUSAL)
    assert ("typed_line_held",
            {"route": "message", "seen_by": "keys"}) in events


@pytest.mark.asyncio
async def test_keys_just_pressed_hold_even_before_the_echo(daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    d._terminal_raw_input("h-l1", b"a")
    pty.type_draft("l1", "")
    assert d._input_draft("l1") is True


@pytest.mark.asyncio
async def test_a_codex_session_is_typed_as_today(daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    pty.type_draft("l1", DRAFT)
    monkeypatch.setattr(d, "_session_provider", lambda sid: "codex")
    assert d._input_draft("l1") is False


def test_the_memories_drop_a_terminal_that_is_gone(daemon):
    d, _ = daemon
    d._pty = BoxPty("l1")
    session_io.remember_typed("h-gone", "words")
    d._terminal_raw_input("h-l1", b"a")
    d._terminal_keys["h-gone"] = input_draft.after_keys(None, b"a", 1.0)
    d._input_draft(handle="h-l1")
    assert session_io.typed_words("h-gone") is None
    assert "h-gone" not in d._terminal_keys


# --- a real pty ----------------------------------------------------------------


STAND_IN = textwrap.dedent("""
    import codecs, os, sys, tty
    log = sys.argv[1]
    tty.setraw(0)
    text = ""
    decode = codecs.getincrementaldecoder("utf-8")().decode

    def draw():
        rule = "─" * 60
        os.write(1, ("\\x1b[2J\\x1b[H" + rule + "\\r\\n❯\\u00a0" + text
                     + "\\x1b7\\x1b[7m \\x1b[0m\\r\\n" + rule
                     + "\\x1b8").encode())

    draw()
    while True:
        data = os.read(0, 1024)
        if not data:
            break
        for ch in decode(data):
            if ch == "\\r":
                with open(log, "a") as fh:
                    fh.write(text + "\\n")
                text = ""
            elif ch == "\\x7f":
                text = text[:-1]
            elif ch == "\\x15":
                text = ""
            else:
                text += ch
        draw()
""")


@pytest.mark.slow
@pytest.mark.asyncio
async def test_real_pty_a_draft_is_never_submitted(tmp_path, monkeypatch):
    script = tmp_path / "stand_in.py"
    script.write_text(STAND_IN)
    log = tmp_path / "submitted.txt"
    log.write_text("")
    monkeypatch.setattr(input_draft, "KEYS_FRESH_SECONDS", 0.05)
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    host = PtyHost()
    ptyhost.install(host)
    d._pty = host
    handle = None
    try:
        ok, detail, pid = await host.start(
            str(tmp_path), [sys.executable, str(script), str(log)], "box")
        assert ok, detail
        handle = host.owns(pid)

        async def shows(check):
            for _ in range(1500):
                if check("\n".join(host.screen(handle).text())):
                    return True
                await asyncio.sleep(0.02)
            return False

        assert await shows(lambda t: "❯" in t)
        d.terminal_stream_input(handle, b"half typed")
        assert await shows(lambda t: "half typed" in t)
        line = "From the chief: look at X"
        ok, detail = await d._terminal_line_input(handle, line)
        assert (ok, detail) == (False, dm.TERMINAL_DRAFT_REFUSAL)
        await asyncio.sleep(0.2)
        assert log.read_text() == ""
        d.terminal_stream_input(handle, b"\x7f" * len("half typed"))
        assert await shows(
            lambda t: input_draft.read(host.screen(handle)).state == "empty")
        await asyncio.sleep(0.1)
        ok, detail = await d._terminal_line_input(handle, line)
        assert ok, detail
        for _ in range(500):
            if log.read_text():
                break
            await asyncio.sleep(0.02)
        assert log.read_text() == line + "\n"
    finally:
        if handle:
            await host.close(handle)
        ptyhost.install(None)


# --- the deadline, the person's words, the dialog, the mark -------------------


@pytest.mark.asyncio
async def test_a_draft_past_the_deadline_keeps_the_job_and_its_hand_over(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l2"})
    pty.type_draft("l2", DRAFT)
    monkeypatch.setattr(chief, "DELIVERY_WAIT_SECONDS", 0.05)
    _fast(monkeypatch)
    d._delegate_later("bob", "mission", "main", "l1", "THE JOB", fresh=False,
                      handover="THE HANDOVER", cards=["c1"])
    state = d._chief_state()
    await _until(lambda: not state["pending"] and state.get("queued", {}).get("main"))
    entry = state["queued"]["main"][0]
    assert (entry["text"], entry["handover"], entry["cards"]) == (
        "THE JOB", "THE HANDOVER", ["c1"])
    assert pty.writes == []
    assert not any("hand it over again" in x for x in state["lines"])
    pty.type_draft("l2", "")
    await _until(lambda: len(pty.submitted) == 1)
    assert pty.submitted[0][1] == "THE HANDOVER"
    monkeypatch.setattr(chief, "HANDOVER_SETTLE_SECONDS", 0.0)
    await _until(lambda: len(pty.submitted) == 2)
    assert pty.submitted[1][1] == "THE JOB"


@pytest.mark.asyncio
async def test_a_timeout_is_not_blamed_on_a_draft_already_sent(
        daemon, monkeypatch):
    cats = {"l1": "waiting"}
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"}, cats)
    pty.type_draft("l1", DRAFT)
    monkeypatch.setattr(chief, "DELIVERY_WAIT_SECONDS", 0.2)
    real_sleep = asyncio.sleep
    ticks = []

    async def sleep(seconds):
        ticks.append(1)
        if len(ticks) == 3:           # the person sends it: the turn runs
            pty.boxes["l1"] = ""
            pty._draw("l1")
            cats["l1"] = "running"
        await real_sleep(0.001)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    state = d._chief_state()
    d._delegate_later("bob", "mission", "main", "", "THE JOB", fresh=False)
    await _until(lambda: not state["pending"])
    assert not state.get("queued", {}).get("main")
    assert any("did not become ready in time" in x for x in state["lines"])


async def _dialog_during(d, pty, monkeypatch, send):
    """`send` types a line and a permission prompt opens before its Enter."""
    prompts: dict = {}
    monkeypatch.setattr(d, "_prompts_by_session", lambda: prompts)

    def open_dialog(sid, text):
        pty.on_write = None
        prompts[sid] = True

    pty.on_write = open_dialog
    result = await send()
    return prompts, result


@pytest.mark.asyncio
async def test_a_persons_line_left_unsent_is_never_cleared(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    session_io.remember_typed("h-l1", "an older line of Dark Army's")
    prompts, (ok, detail) = await _dialog_during(
        d, pty, monkeypatch,
        lambda: d.terminal_input("l1", "my own message", from_phone=True))
    assert detail == dm.TERMINAL_TYPED_NOT_SENT_REFUSAL
    assert session_io.typed_words("h-l1") is None
    prompts.clear()
    pty.writes.clear()
    ok, detail = await d._terminal_line_input("h-l1", "next", "l1")
    assert (ok, detail) == (False, dm.TERMINAL_DRAFT_REFUSAL)
    assert pty.writes == []


@pytest.mark.asyncio
async def test_a_persons_typed_reply_drops_the_memory(daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"}, {"l1": "sleeping"})
    session_io.remember_typed("h-l1", "an older line")
    monkeypatch.setattr(session_io.ptyhost, "owns", lambda pid: "h-l1")
    monkeypatch.setattr(session_io.ptyhost, "send",
                        lambda h, text, nl: {"sent": True})
    monkeypatch.setattr(session_io, "can_send_text", lambda *a: True)
    monkeypatch.setattr(d, "_roster_pid", lambda *a: 4242)
    monkeypatch.setattr(d, "_input_line_still_clear", lambda sid: False)
    await d._reply_by_typing("l1", "from me")
    assert session_io.typed_words("h-l1") is None


@pytest.mark.asyncio
async def test_dark_armys_own_line_left_unsent_is_remembered(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    prompts, ok = await _dialog_during(
        d, pty, monkeypatch, lambda: d._lead_line("l1", "a note ask"))
    assert not ok
    assert session_io.typed_words("h-l1")[0] == "a note ask"
    # The person answers the dialog with a key: the words are still its own.
    d._terminal_raw_input("h-l1", b"1")
    pty.boxes["l1"] = "a note ask"
    pty._draw("l1")
    prompts.clear()
    monkeypatch.setattr(input_draft, "KEYS_FRESH_SECONDS", 0.0)
    pty.submitted.clear()
    ok, detail = await d._terminal_line_input("h-l1", "the next line", "l1")
    assert ok, detail
    assert pty.submitted == [("l1", "the next line")]


@pytest.mark.asyncio
async def test_a_persons_retyped_line_restored_by_a_reload_goes_once(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    pty.type_draft("l1", "my lost message")
    _fast(monkeypatch)
    await d._retype_after_reload("l1", "my lost message", True)
    assert pty.submitted == [("l1", "my lost message")]


def _nudge_setup(d, monkeypatch, tmp_path):
    import time
    from tests.test_lead_never_waits import WAITS, _transcript
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    monkeypatch.setattr(d, "_may_start_directly", lambda s: True)
    d._session_states["l1"] = {
        "transcript_path": _transcript(tmp_path, WAITS[0], time.time() - 120),
        "state": "working"}


def _person_prompt(d):
    d._fast_prompted("l1", d._lead_note_turn("l1", False, False))


@pytest.mark.asyncio
async def test_the_nudge_marks_only_at_its_turn_in_the_lane(
        daemon, monkeypatch, tmp_path):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"}, {"l1": "running"})
    _nudge_setup(d, monkeypatch, tmp_path)
    gate = asyncio.Event()

    async def person():
        await gate.wait()
        return True, ""

    d._steer_nowait("autocompact", "l1", person)
    real_submit = d._steer_nowait
    queued = []

    def submit(kind, *a, **kw):
        future = real_submit(kind, *a, **kw)
        queued.append(kind)
        return future

    monkeypatch.setattr(d, "_steer_nowait", submit)
    nudge = asyncio.ensure_future(
        d._lead_wait_nudge("main", "l1", [{"text": "x"}]))
    await _until(lambda: "lead_nudge" in queued)     # behind the person's
    assert "l1" not in d.__dict__.get("_fast_lines", ())
    _person_prompt(d)
    gate.set()
    await nudge
    assert pty.submitted
    _person_prompt(d)          # the nudge's own prompt
    assert not d._fast_typed("l1")


@pytest.mark.asyncio
async def test_a_nudge_refused_for_a_draft_leaves_no_mark(
        daemon, monkeypatch, tmp_path):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"}, {"l1": "running"})
    _nudge_setup(d, monkeypatch, tmp_path)
    pty.type_draft("l1", DRAFT)
    await d._lead_wait_nudge("main", "l1", [{"text": "x"}])
    assert pty.writes == []
    _person_prompt(d)          # the person sends the draft
    assert d._fast_typed("l1")


@pytest.mark.asyncio
async def test_a_briefing_refused_by_a_prompt_leaves_no_mark(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "bob"})
    monkeypatch.setattr(d, "push_channel_event", AsyncMock(return_value=False))
    monkeypatch.setattr(d, "_prompts_by_session", lambda: {"bob": True})
    assert await d._chief_deliver("bob", "BRIEFING") is False
    assert "bob" not in d.__dict__.get("_fast_lines", ())


# --- a take-back while a line is being refused for a draft -------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("kw,history,replaces", [
    ({"tab": "main"}, False, False),            # named, plain
    ({}, False, False),                         # untargeted, typed as it is
    ({}, True, False),                          # untargeted, after a /clear
    ({"tab": "main", "new_job": True}, False, False),
    ({"tab": "main", "replaces": True}, False, True),
])
async def test_a_take_back_survives_a_draft_refusal(
        daemon, monkeypatch, kw, history, replaces):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    if history:
        monkeypatch.setattr(d, "_delegate_has_history", lambda sid: True)
        monkeypatch.setattr(d, "_lead_block", lambda *a: "")
        monkeypatch.setattr(d, "_lead_cards", lambda tab: [])
        monkeypatch.setattr(d, "_lead_person", lambda *a: False)
        monkeypatch.setattr(d, "_lead_asking", lambda sid: False)

    async def refused(*a, **k):
        d._permission_end_all("switched_off")
        return False, session_io.PTY_DRAFT_REFUSAL

    monkeypatch.setattr(d, "reply_to_session", refused)
    monkeypatch.setattr(d, "wrap_up_session", refused)
    queued = []
    real = d._delegate_queue

    def queue(*a, **k):
        queued.append(k.get("cards"))
        return real(*a, **k)

    monkeypatch.setattr(d, "_delegate_queue", queue)
    ok, detail = await d.chief_delegate("bob", "mission", "do the work", **kw)
    assert ok, detail
    assert queued == [[]]


@pytest.mark.asyncio
async def test_a_take_back_survives_a_refused_relayed_answer(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})

    async def refused(*a, **k):
        d._permission_end_all("switched_off")
        return False, session_io.PTY_DRAFT_REFUSAL

    monkeypatch.setattr(d, "reply_to_session", refused)
    queued = []
    monkeypatch.setattr(d, "_delegate_queue",
                        lambda *a, **k: queued.append(k.get("cards"))
                        or (True, "queued"))
    await d._queue_route({"source": "lead", "target": "mission",
                          "session_id": "l1", "question": "which?",
                          "who": "a Lead"}, "the first")
    assert queued == [[]]


@pytest.mark.asyncio
async def test_a_reload_does_not_take_a_piece_of_the_line_for_the_whole(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    line = "a long lost message that the person typed before the reload"
    pty.type_draft("l1", line[:55])
    _fast(monkeypatch)
    monkeypatch.setattr(dm, "TYPED_LINE_RETYPE_HOLD_SECONDS", 20)
    await d._retype_after_reload("l1", line, True)
    assert pty.writes == [] and pty.boxes["l1"] == line[:55]


@pytest.mark.asyncio
async def test_a_key_during_the_reload_delay_holds_the_retype(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    pty.type_draft("l1", "my lost message")
    _fast(monkeypatch)
    monkeypatch.setattr(dm, "TYPED_LINE_RETYPE_HOLD_SECONDS", 20)
    fast_sleep = asyncio.sleep
    pressed = []

    async def sleep(seconds):
        if not pressed:
            pressed.append(1)
            with monkeypatch.context() as quiet:     # an arrow: no echo
                quiet.setattr(pty, "write", lambda *a, **k: True)
                d._terminal_raw_input("h-l1", b"\x1b[D")
        await fast_sleep(seconds)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    monkeypatch.setattr(input_draft, "KEYS_FRESH_SECONDS", 0.0)
    await d._retype_after_reload("l1", "my lost message", True)
    assert pty.submitted == []


@pytest.mark.asyncio
async def test_a_line_withdrawn_during_its_hand_over_is_not_read(
        daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    state = d._chief_state()
    item = {"text": "a job", "at": time.time(), "handover": "THE HANDOVER",
            "tied": True, "conv": "l1"}
    other = {"text": "another job", "at": time.time(), "tied": True,
             "conv": "l1"}
    state.setdefault("queued", {})["main"] = [item]
    ready = [True]
    looked = []

    async def handover(sid, it):
        state["queued"]["main"][:] = [other]    # withdrawn and replaced
        ready[0] = False                        # and the tab moved on
        return False

    def is_ready(*a, **kw):
        if not ready[0]:
            looked.append(1)
        return ready[0]

    monkeypatch.setattr(d, "_line_handover", handover)
    monkeypatch.setattr(d, "_delegate_ready", is_ready)
    _fast(monkeypatch)
    task = asyncio.ensure_future(d._delegate_queued("bob", "mission", "main"))
    await _until(lambda: looked or pty.writes)
    task.cancel()
    assert pty.writes == [] and state["queued"]["main"] == [other]


@pytest.mark.asyncio
async def test_a_restored_line_the_person_takes_over_is_not_typed_again(
        daemon, monkeypatch):
    """The reload put the line back, the person presses a key in it and sends
    it themselves: typing it again would deliver it twice."""
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    pty.type_draft("l1", "my lost message")
    _fast(monkeypatch)
    monkeypatch.setattr(input_draft, "KEYS_FRESH_SECONDS", 0.0)
    fast_sleep = asyncio.sleep
    slept, lost = [], []

    async def sleep(seconds):
        slept.append(seconds)
        if len(slept) == 1:
            with monkeypatch.context() as quiet:     # an arrow: no echo
                quiet.setattr(pty, "write", lambda *a, **k: True)
                d._terminal_raw_input("h-l1", b"\x1b[D")
        elif len(slept) == 2:
            pty.write("h-l1", "\r")                  # sent by the person
        await fast_sleep(seconds)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    monkeypatch.setattr(d, "_lead_line_lost", lost.append)
    await d._retype_after_reload("l1", "my lost message", True)
    if pty.boxes["l1"]:                  # given up before they sent it
        pty.write("h-l1", "\r")
    assert [t for _s, t in pty.submitted] == ["my lost message"]
    assert lost == []                    # the words were never lost


def test_a_box_holds_a_line_whole_or_long_enough_to_name_itself():
    line = "a long lost message that the person typed before the reload"
    assert input_draft.holds_line("ok", "ok")
    assert not input_draft.holds_line("looking into it", "ok")
    assert input_draft.holds_line(line + " and more", line)
    assert not input_draft.holds_line(line[:55], line)
    assert not input_draft.holds_line("anything", "")


@pytest.mark.asyncio
async def test_a_reply_refused_for_a_draft_leaves_no_mark(daemon, monkeypatch):
    d, pty = _lead(daemon, monkeypatch, {"main": "l1"})
    monkeypatch.setattr(d, "_may_start_directly", lambda s: True)
    pty.type_draft("l1", DRAFT)
    ok, detail = await d.reply_to_session("l1", "a line of Dark Army's")
    assert not ok and detail == session_io.PTY_DRAFT_REFUSAL
    _person_prompt(d)          # the person sends the draft
    assert d._fast_typed("l1")


@pytest.mark.asyncio
async def test_a_refused_job_goes_behind_a_replacing_hand_off(
        daemon, monkeypatch):
    d, _pty = _lead(daemon, monkeypatch, {"main": "l1"})
    newer = {"text": "newer", "at": time.time(), "now": True}
    item = {"text": "a job", "at": time.time(), "new_job": True}
    line = [item]

    async def send(*a, **kw):
        line.insert(0, newer)            # arrived while the job was going out
        return False, session_io.PTY_DRAFT_REFUSAL

    monkeypatch.setattr(d, "_delegate_send", send)
    await d._lead_job_send("bob", "main", "l1", line, item, "tab main",
                           d._lead_job("kept", "none", True, "main"))
    assert line == [newer, item]

    async def windowed(*a, **kw):
        return False, session_io.PTY_WINDOW_REFUSAL

    monkeypatch.setattr(d, "_delegate_send", windowed)
    await d._lead_job_send("bob", "main", "l1", line, item, "tab main",
                           d._lead_job("kept", "none", True, "main"))
    assert line == [newer, item]
