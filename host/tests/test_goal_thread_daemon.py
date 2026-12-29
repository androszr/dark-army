# host/tests/test_goal_thread_daemon.py
"""A goal's thread at the daemon's seams (`daemon_goal_thread.py`).

Headless `BobDaemon` over a `BoardStore` on `tmp_path`. The terminal is a
stub on `session_io.send_text`; the caller's attribution, the session
categories, the dialog gates, the provider and the pid are stubbed per case.
A goal In progress, a pilot, an author card A and a reviewer card R.
"""
import time
from pathlib import Path

import pytest

from dark_army_daemon import analytics
from dark_army_daemon import daemon as dm
from dark_army_daemon import daemon_goal_thread as dgt
from dark_army_daemon import goal_thread
from dark_army_daemon import session_io
from dark_army_daemon import worktrees
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

from tests import mac_card_window

LANDED = {"matched": True, "sent": True, "terminalName": "zsh"}
PIDS = {"S-pilot": 100, "S-a": 101, "S-r": 102, "S-b": 103}


class World:
    pass


def _card(store, **kw):
    fields = {"title": "a card", "project": "bob", "root": "/tmp",
              "prompt": "go", "tool": "claude", "column_name": "in_progress"}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    return card


def _bind(store, card, sid):
    store.update(card["id"], {"session_id": sid, "link_state": "live"})
    return store.get(card["id"])


@pytest.fixture
def w(tmp_path, monkeypatch):
    w = World()
    d = w.d = BobDaemon(sessions_path=tmp_path / "sessions.json",
                        headless=True)
    store = w.store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    w.goal = _bind(store, _card(store, title="Goal: ship it", kind="goal"),
                   "S-pilot")
    w.a = _bind(store, _card(store, title="author", goal_id=w.goal["id"]),
                "S-a")
    w.r = _bind(store, _card(store, title="reviewer", goal_id=w.goal["id"]),
                "S-r")
    w.a8 = worktrees.short_id(w.a["id"])
    w.r8 = worktrees.short_id(w.r["id"])
    w.caller = "S-r"
    w.cats = {"S-pilot": "waiting", "S-a": "waiting", "S-r": "working"}
    w.prompts, w.providers = {}, {}
    w.sent, w.events = [], []
    w.clock = [time.time()]

    async def fresh(port):
        return w.caller

    async def send(pid, tty, text, newline=True, *, still_clear=None):
        w.sent.append((pid, text))
        return LANDED

    async def publish():
        return None

    d._board_request_session_fresh = fresh
    d._publish_board = publish
    d._reconciled_categories = lambda: dict(w.cats)
    d._prompts_by_session = lambda: dict(w.prompts)
    d._session_provider = lambda sid: w.providers.get(sid, "claude")
    d._roster_pid = lambda sid: PIDS.get(sid)
    d._nicknames_shown = {"S-a": "Neo", "S-r": "Trinity", "S-pilot": "Morpheus"}
    d._event_log = object()   # `_log_card_event` writes only with a log
    d._log_event = lambda kind, **f: w.events.append((kind, f))
    monkeypatch.setattr(session_io, "send_text", send)
    monkeypatch.setattr(dgt, "_now", lambda: w.clock[0])
    try:
        yield w
    finally:
        store.close()


def _post(w, text):
    return w.d._handle_goal_post_request(
        {"type": "goal_post_request", "port": 1, "pid": 1, "text": text})


def _rows(w):
    return [m for m in w.store.messages(w.goal["id"])
            if m["via"] == "goal_thread"]


# --- the two success criteria ------------------------------------------------


@pytest.mark.asyncio
async def test_success_named_card_is_woken(w):
    reply = await _post(w, f"@{w.a8} please fix the null check")
    assert reply["ok"], reply
    assert len(w.sent) == 1
    pid, text = w.sent[0]
    assert pid == PIDS["S-a"]
    assert text.startswith(dm.INPUT_LINE_CLEAR)
    assert "goal thread" in text
    assert "null check" not in text
    rows = _rows(w)
    assert len(rows) == 1
    assert (rows[0]["via"], rows[0]["kind"]) == ("goal_thread", "post")
    assert rows[0]["author"] == "S-r"
    assert rows[0]["text"] == f"@{w.a8} please fix the null check"
    assert rows[0]["delivery"].startswith("Woke") and w.a8 in rows[0]["delivery"]
    assert "Woke" in reply["detail"] and w.a8 in reply["detail"]


@pytest.mark.asyncio
async def test_success_fyi_types_nothing(w):
    reply = await _post(w, f"fyi @{w.a8} heads up")
    assert reply["ok"], reply
    assert w.sent == []
    rows = _rows(w)
    assert len(rows) == 1
    assert rows[0]["delivery"].startswith("Told") and w.a8 in rows[0]["delivery"]
    assert "Only told" in reply["detail"]


# --- who can be named ----------------------------------------------------------


@pytest.mark.asyncio
async def test_the_pilot_is_woken_through_the_same_body(w, monkeypatch):
    async def never(*a, **k):
        raise AssertionError("a card's post must never reach the pilot's swap")

    monkeypatch.setattr(w.d, "_swap_unreachable_pilot", never)
    monkeypatch.setattr(w.d, "push_channel_event", never)
    reply = await _post(w, "@pilot the parser is done")
    assert reply["ok"], reply
    assert w.sent and w.sent[0][0] == PIDS["S-pilot"]
    assert "the pilot" in _rows(w)[0]["delivery"]


@pytest.mark.asyncio
async def test_a_nickname_wakes_too_and_a_typo_matches_nobody(w):
    reply = await _post(w, "@neo look, @nobodyhere too")
    assert [p for p, _ in w.sent] == [PIDS["S-a"]]
    assert "nobody by that name: @nobodyhere" in reply["detail"].lower()
    assert "nobody by that name" in _rows(w)[0]["delivery"].lower()


@pytest.mark.asyncio
async def test_a_card_of_a_different_goal_is_unmatched(w):
    other_goal = _bind(w.store, _card(w.store, title="Goal: other",
                                      kind="goal"), "S-og")
    other = _bind(w.store, _card(w.store, title="elsewhere",
                                 goal_id=other_goal["id"]), "S-b")
    w.cats["S-b"] = "waiting"
    reply = await _post(w, f"@{worktrees.short_id(other['id'])} hello")
    assert w.sent == []
    assert "nobody by that name" in reply["detail"].lower()


@pytest.mark.asyncio
async def test_a_caller_with_no_goal_is_refused_and_nothing_is_stored(w):
    loose = _bind(w.store, _card(w.store, title="alone"), "S-loose")
    w.caller = "S-loose"
    reply = await _post(w, f"@{w.a8} hi")
    assert reply == {"ok": False,
                     "detail": w.d.GOAL_POST_NO_GOAL_REFUSAL}
    assert w.sent == [] and _rows(w) == []
    assert loose["id"]


@pytest.mark.asyncio
async def test_a_goal_that_is_not_running_records_and_wakes_nobody(w):
    w.store.update(w.goal["id"], {"column_name": "backlog"})
    reply = await _post(w, f"@{w.a8} are you there")
    assert reply["ok"], reply
    assert w.sent == []
    assert "not running, so nobody was woken" in reply["detail"]
    assert len(_rows(w)) == 1


@pytest.mark.asyncio
async def test_a_codex_card_is_told_only(w):
    w.providers["S-a"] = "codex"
    reply = await _post(w, f"@{w.a8} hi")
    assert reply["ok"] and w.sent == []
    assert "Only told" in reply["detail"]


# --- the limit -------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_fourth_wake_within_the_hour_is_told_only(w):
    for n in range(3):
        assert (await _post(w, f"@{w.a8} again {n}"))["ok"]
    assert len(w.sent) == 3
    reply = await _post(w, f"@{w.a8} once more")
    assert reply["ok"] and len(w.sent) == 3
    last = _rows(w)[-1]["delivery"]
    assert "hit its wake limit" in last and "the pilot" in last
    assert "hit its wake limit" in reply["detail"]
    w.clock[0] += goal_thread.WAKE_WINDOW_SECONDS + 1
    assert (await _post(w, f"@{w.a8} after the hour"))["ok"]
    assert len(w.sent) == 4


# --- a card that is busy ---------------------------------------------------------


@pytest.mark.asyncio
async def test_a_busy_card_is_held_and_woken_once_when_it_stops(w):
    w.cats["S-a"] = "working"
    first = await _post(w, f"@{w.a8} first")
    await _post(w, f"@{w.a8} second")
    assert w.sent == []
    assert "Will wake when it stops" in first["detail"]
    assert list(w.d._goal_thread_held_map()) == [w.a["id"]]
    await w.d._flush_goal_thread_wakes()
    assert w.sent == []                      # still working: kept
    w.cats["S-a"] = "waiting"

    async def draft(*a, **k):
        return False

    w.d._input_line_ready = draft
    await w.d._flush_goal_thread_wakes()
    assert w.sent == [] and w.d._goal_thread_times() == {}
    assert list(w.d._goal_thread_held_map()) == [w.a["id"]]
    del w.d._input_line_ready
    await w.d._flush_goal_thread_wakes()
    assert [p for p, _ in w.sent] == [PIDS["S-a"]]
    assert w.d._goal_thread_held_map() == {}
    notes = [m for m in _rows(w) if m["kind"] == "note"]
    assert len(notes) == 1 and notes[0]["author"] == "bob"
    assert notes[0]["text"].startswith("Woke")
    kinds = [k for k, _ in w.events]
    assert "goal_thread_wake" in kinds


@pytest.mark.asyncio
async def test_a_held_wake_gives_up_after_thirty_minutes_with_a_note(w):
    w.cats["S-a"] = "working"
    await _post(w, f"@{w.a8} are you there")
    w.clock[0] += goal_thread.HELD_WAKE_SECONDS + 60
    await w.d._flush_goal_thread_wakes()
    assert w.sent == []
    note = [m for m in _rows(w) if m["kind"] == "note"][0]
    assert "never stopped within 30 minutes" in note["text"]
    assert w.d._goal_thread_held_map() == {}
    outcomes = [f["detail"]["outcome"] for k, f in w.events
                if k == "goal_thread_wake"]
    assert outcomes == ["gave_up"]

    async def draft(*a, **k):
        return False

    w.cats["S-a"] = "waiting"
    w.d._input_line_ready = draft
    await _post(w, f"@{w.a8} again")
    w.clock[0] += goal_thread.HELD_WAKE_SECONDS + 60
    await w.d._flush_goal_thread_wakes()
    assert w.sent == []
    assert any("unsent words stayed in its terminal" in m["text"]
               for m in _rows(w) if m["kind"] == "note")


@pytest.mark.asyncio
async def test_a_held_wake_is_dropped_when_the_goal_is_paused(w):
    w.cats["S-a"] = "working"
    await _post(w, f"@{w.a8} later")
    w.store.update(w.goal["id"], {"column_name": "backlog"})
    w.cats["S-a"] = "waiting"
    await w.d._flush_goal_thread_wakes()
    assert w.sent == []
    assert "no longer running" in [m for m in _rows(w)
                                   if m["kind"] == "note"][0]["text"]


@pytest.mark.asyncio
async def test_a_prompt_open_at_the_lane_turn_types_nothing(w):
    w.prompts["S-a"] = {"tool": "Bash"}
    ok, detail = await w.d._goal_thread_wake_now(w.a["id"], "S-a", "x")
    assert (ok, detail) == (False, dm.PROMPT_BLOCKED_REFUSAL)
    w.prompts.clear()
    w.d._pending_questions["S-a"] = {"q": 1}
    ok, detail = await w.d._goal_thread_wake_now(w.a["id"], "S-a", "x")
    assert ok is False and detail == dm.CARD_MESSAGE_QUESTION_REFUSAL
    assert w.sent == []


@pytest.mark.asyncio
async def test_a_prompt_open_when_the_post_arrives_holds_it(w):
    w.prompts["S-a"] = {"tool": "Bash"}
    reply = await _post(w, f"@{w.a8} hi")
    assert w.sent == [] and "Will wake when it stops" in reply["detail"]


# --- the person's copy and the read -----------------------------------------------


@pytest.mark.asyncio
async def test_a_persons_message_to_a_goals_card_is_copied_for_the_pilot(
        w, monkeypatch):
    w.d._session_states["S-a"] = {"provider": "claude", "pid": PIDS["S-a"],
                                  "last_event": 0}
    ok, detail = await w.d.message_card(w.a["id"], "please be careful")
    assert (ok, detail) == (True, "sent")
    assert w.sent == [(PIDS["S-a"], "\x15please be careful")]
    rows = _rows(w)
    assert len(rows) == 1
    assert (rows[0]["author"], rows[0]["kind"]) == ("user", "post")
    assert rows[0]["text"] == "please be careful"
    assert "by you" in rows[0]["delivery"] and "Told the pilot" in rows[0]["delivery"]
    assert w.a8 in rows[0]["delivery"]
    # Nobody else was typed at by the copy.
    assert len(w.sent) == 1


@pytest.mark.asyncio
async def test_a_message_to_the_goal_card_itself_copies_nothing(w):
    w.d._session_states["S-pilot"] = {"provider": "claude",
                                      "pid": PIDS["S-pilot"], "last_event": 0}
    ok, _ = await w.d.message_card(w.goal["id"], "hello pilot")
    assert ok
    assert _rows(w) == []


@pytest.mark.asyncio
async def test_the_read_returns_posts_and_names_and_writes_nothing(w):
    await _post(w, f"fyi @{w.a8} one")
    before = len(w.store.messages(w.goal["id"]))
    w.caller = "S-a"
    reply = await w.d._handle_goal_read_request(
        {"type": "goal_read_request", "port": 1, "pid": 1})
    assert reply["ok"]
    assert "one" in reply["detail"] and "Trinity" in reply["detail"]
    assert "@pilot" in reply["detail"] and f"@{w.r8}" in reply["detail"]
    assert len(w.store.messages(w.goal["id"])) == before
    w.caller = "S-nobody"
    refused = await w.d._handle_goal_read_request(
        {"type": "goal_read_request", "port": 1, "pid": 1})
    assert refused["ok"] is False


@pytest.mark.asyncio
async def test_a_full_thread_says_so_and_names_who_was_woken(w):
    # A full card no longer refuses a post, so reach the store-refusal
    # branch by stubbing the store.
    async def refuse(name, *args):
        if name == "add_message":
            return None, "x"
        return getattr(w.store, name)(*args)

    w.d._board_call = refuse
    reply = await _post(w, f"@{w.a8} hi")
    assert reply["ok"] is False
    assert "could not be stored" in reply["detail"] and w.a8 in reply["detail"]
    assert "Do not post it again" in reply["detail"]


@pytest.mark.asyncio
async def test_an_empty_post_is_refused(w):
    assert (await _post(w, "   "))["ok"] is False


# --- what is measured -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_diary_lines_carry_counts_and_enums_never_the_words(w):
    await _post(w, f"@{w.a8} secret-words-here, fyi @pilot")
    lines = [(k, f) for k, f in w.events if k == "goal_thread_post"]
    assert len(lines) == 1
    mapped = analytics.event_from_diary(*lines[0])
    assert mapped is not None
    event, props = mapped
    assert event == "goal_thread_posted"
    assert props == {"woken": 1, "told": 1, "unmatched": 0, "capped": 0,
                     "poster": "card", "running": True, "pruned": 0}
    assert "secret-words-here" not in repr(lines[0])


def test_the_two_new_diary_events_are_mapped():
    assert analytics.DIARY_EVENTS["goal_thread_wake"] == "goal_thread_wake_landed"
    event, props = analytics.event_from_diary(
        "goal_thread_wake", {"detail": {"outcome": "gave_up",
                                        "duration_seconds": 1800.4}})
    assert (event, props) == ("goal_thread_wake_landed",
                              {"outcome": "gave_up", "duration_seconds": 1800})


def test_the_sheet_draws_a_goal_post_from_its_delivery_words():
    root = Path(__file__).resolve().parent.parent.parent
    source = mac_card_window.VIEW.read_text()
    # The rule that names a post moved to `GoalThreadRule` (the phone draws
    # the same posts); the sheet still draws the `delivery` words verbatim.
    rule = (root / "panel/Sources/BobPanel/GoalThreadRule.swift").read_text()
    assert '"goal_thread"' in rule and "GoalThreadRule.isPost(" in source
    assert "msg.delivery" in source


@pytest.mark.asyncio
async def test_two_concurrent_posts_at_the_last_slot_type_once(w):
    import asyncio
    w.d._goal_thread_times()[w.a["id"]] = [w.clock[0], w.clock[0]]
    first, second = await asyncio.gather(
        _post(w, f"@{w.a8} one"), _post(w, f"@{w.a8} two"))
    assert first["ok"] and second["ok"]
    assert len(w.sent) == 1
    assert len(w.d._goal_thread_times()[w.a["id"]]) == 3


@pytest.mark.asyncio
async def test_a_post_during_a_held_wake_starts_a_new_entry(w):
    w.cats["S-a"] = "working"
    await _post(w, f"@{w.a8} first")
    w.cats["S-a"] = "waiting"
    gate_open = []
    real = w.d._goal_thread_wake

    # A post arriving mid-flush: simulate by posting from inside the wake.
    async def wake_then_post(card_id, sid, line):
        result = await real(card_id, sid, line)
        w.cats["S-a"] = "working"
        await _post(w, f"@{w.a8} second")
        gate_open.append(1)
        return result

    w.d._goal_thread_wake = wake_then_post
    await w.d._flush_goal_thread_wakes()
    assert gate_open and len(w.sent) == 1
    assert list(w.d._goal_thread_held_map()) == [w.a["id"]]


@pytest.mark.asyncio
async def test_a_codex_poster_is_refused(w):
    w.providers["S-r"] = "codex"
    reply = await _post(w, f"@{w.a8} hi")
    assert reply == {"ok": False, "detail": w.d.GOAL_POST_CODEX_REFUSAL}
    assert w.sent == [] and _rows(w) == []


# --- the room and the rate -------------------------------------------------------


def _fill_posts(w, n):
    for i in range(n):
        assert w.store.add_message(w.goal["id"], "S-a", f"p{i}", "post",
                                   "goal_thread")[0]


@pytest.mark.asyncio
async def test_a_card_over_its_post_rate_is_refused_and_wakes_nobody(w):
    for i in range(goal_thread.POSTS_PER_HOUR):
        assert (await _post(w, f"point {i}"))["ok"]
    before = len(_rows(w))
    reply = await _post(w, f"@{w.a8} one more")
    assert reply["ok"] is False
    assert reply["detail"] == goal_thread.post_rate_refusal(
        w.d._goal_thread_post_times()[w.r["id"]], w.clock[0])
    assert len(_rows(w)) == before
    assert w.sent == [] and not w.d._goal_thread_held_map()
    w.clock[0] += 3601
    assert (await _post(w, "later"))["ok"]


@pytest.mark.asyncio
async def test_the_post_rate_is_per_posting_card(w):
    for i in range(goal_thread.POSTS_PER_HOUR):
        assert (await _post(w, f"point {i}"))["ok"]
    assert (await _post(w, "again"))["ok"] is False
    w.caller = "S-pilot"
    assert (await _post(w, "pilot speaks"))["ok"]
    w.caller = "S-a"
    assert (await _post(w, "author speaks"))["ok"]


@pytest.mark.asyncio
async def test_a_person_copy_and_held_notes_are_not_rate_limited(w):
    for i in range(goal_thread.POSTS_PER_HOUR):
        assert (await _post(w, f"point {i}"))["ok"]
    assert (await _post(w, "over"))["ok"] is False
    before = len(_rows(w))
    await w.d._goal_thread_copy_person(w.r, "hi")
    await w.d._goal_thread_note(w.goal["id"], "Woke X")
    assert len(_rows(w)) == before + 2


@pytest.mark.asyncio
async def test_a_busy_goal_thread_still_stores_a_post_and_trims(w):
    _fill_posts(w, 200)
    reply = await _post(w, "the 201st")
    assert reply["ok"], reply
    rows = _rows(w)
    assert len(rows) == 150
    assert rows[-1]["text"] == "the 201st"
    lines = [f for k, f in w.events if k == "goal_thread_post"]
    assert lines[-1]["detail"]["pruned"] == 51


@pytest.mark.asyncio
async def test_a_person_question_on_the_goal_card_survives_a_full_thread(w):
    _fill_posts(w, 200)
    made, detail = w.store.add_message(w.goal["id"], "user", "q", "question")
    assert made is not None, detail


@pytest.mark.asyncio
async def test_the_refused_diary_line_carries_the_poster_only(w):
    for i in range(goal_thread.POSTS_PER_HOUR):
        await _post(w, f"point {i}")
    await _post(w, "secret-words")
    lines = [(k, f) for k, f in w.events if k == "goal_thread_refused"]
    assert len(lines) == 1
    assert "secret-words" not in repr(lines[0])
    assert analytics.event_from_diary(*lines[0]) == (
        "goal_thread_post_refused", {"poster": "card"})
