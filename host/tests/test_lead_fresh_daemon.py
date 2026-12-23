"""A new job starts in a fresh conversation, end to end on fakes
(`docs/chief-agent.md`, *A new job starts afresh*). No real tab is touched."""

from __future__ import annotations

import asyncio
import json
import time
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import (chief, lead_fresh, lead_permission, paths,
                              session_io)
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.daemon import BobDaemon
from tests.test_lead_handoff_clear_confirm import _World
from tests.test_mission_control import checkout, daemon  # noqa: F401 — fixtures

NOTE = "Card one waits for review; nothing promised."


class Fresh(_World):
    """A Lead Agents pool on fakes: every tab's clear takes unless said."""

    def __init__(self, d, monkeypatch, tmp_path, tabs=None, *,
                 history=("l1",), handed=True, note=NOTE):
        tabs = dict(tabs or {"main": "l1"})
        monkeypatch.setattr(paths, "CHIEF_LINES_PATH",
                            tmp_path / "chief-lines.json")
        monkeypatch.setattr(paths, "CHIEF_QUEUE_PATH",
                            tmp_path / "chief-queue.json")
        super().__init__(d, monkeypatch, tabs, history=history,
                         clears=list(tabs))
        monkeypatch.setattr(chief, "HANDOVER_SETTLE_SECONDS", 0.02)
        monkeypatch.setattr(chief, "CLEAR_CONFIRM_SECONDS", 2)
        monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
        monkeypatch.setattr(d, "_log_event", lambda *a, **k: None)
        d.board_dispatch_enabled = True
        d._board_state = {"cards": []}
        self.note = note
        self.stills = []
        self.tmp = tmp_path
        state = d._chief_state()
        state["leads"] = {}
        if handed:
            for tab, sid in tabs.items():
                state["leads"][tab] = dict(lead_fresh.new_record(f"h-{tab}"),
                                           handed_at=1.0, conv=sid)
        self.reply.side_effect = self._reply

    async def _reply(self, sid, text):
        if text == lead_fresh.NOTE_ASK and self.note is not None:
            self.say(sid, self.note)
        return True, ""

    async def _wrap(self, sid, still=None):
        if still is not None:
            self.stills.append(still)
            if not still():
                return False, "busy"
        self.wrapped.append(sid)
        tab = next(t for t, s in self.tabs.items() if s == sid)
        if tab in self.clears:
            new = sid + "b"
            self.tabs[tab] = new
            self.cats[new] = "waiting"
            self.d._agents_snapshot_cache["sleeping"].append(
                {"session_id": new, "name": "Lead Agents - Ready",
                 "last_text": ""})
            if tab == "main":
                self.d._mission["session_id"] = new
            for extra in self.d._mission["extras"]:
                if extra["id"] == tab:
                    extra["session_id"] = new
        return True, ""

    def say(self, sid, words):
        for row in self.d._agents_snapshot_cache["sleeping"]:
            if row["session_id"] == sid:
                row["last_text"] = words

    def card(self, cid, title="One", column="backlog", tab="main",
             coordinate=True, hold=False, **extra):
        self.d._board_state["cards"].append(
            {"id": cid, "title": title, "column_name": column,
             "project": "p", **extra})
        state = self.d._chief_state()
        if coordinate:
            state["coordinating"][cid] = {
                "tab": tab, "terminal": f"h-{tab}", "at": time.time(),
                "label": f"tab {tab}", "column": column}
        if hold:
            state.setdefault("grants", {})[cid] = {
                "tab": tab, "terminal": f"h-{tab}", "label": f"tab {tab}",
                "at": time.time(), "how": "listed",
                "state": lead_permission.HELD, "typed": False}
        return cid

    async def hand(self, message="do the job", tab="main", new_job=True,
                   **kw):
        kw.setdefault("cards", [])
        return await self.d.chief_delegate(
            "bob", "mission", message, tab=tab, new_job=new_job, **kw)

    async def done(self, n=1, ticks=600):
        """Until `n` delegations are recorded and nothing is on its way."""
        state = self.d._chief_state()
        for _ in range(ticks):
            if (len(state["delegations"]) >= n and not state["pending"]
                    and not state.get("queue_tasks")):
                return
            await asyncio.sleep(0)
        raise AssertionError(f"never delivered: {self.typed_to()} {self.notes()}")

    async def spin(self, ticks=40):
        for _ in range(ticks):
            await asyncio.sleep(0)

    def texts(self):
        return [(c.args[0], c.args[1]) for c in self.reply.await_args_list]

    def notes(self):
        return [str(line) for line in self.d._chief_state()["lines"]]

    def started(self):
        return [p for e, p in self.events if e == "lead_job_started"]

    async def stop(self):
        state = self.d._chief_state()
        for task in list(state.get("queue_tasks", {}).values()) + [
                t for t in state["pending"].values()]:
            task.cancel()
        await asyncio.gather(*state.get("queue_tasks", {}).values(),
                             return_exceptions=True)
        await self.d._chief_saves_done()


@pytest.fixture
def world(daemon, monkeypatch, tmp_path):
    d, _store = daemon
    return Fresh(d, monkeypatch, tmp_path)


def _is_job(text):
    return "do the job" in text


@pytest.mark.asyncio
async def test_a_named_new_job_with_quiet_cards_gets_note_clear_handover_job(
        world):
    world.card("cardone1", hold=True)
    ok, detail = await world.hand()
    assert ok, detail
    assert "fresh conversation" in detail
    await world.done()
    texts = world.texts()
    assert [s for s, _ in texts] == ["l1", "l1b", "l1b"]
    assert texts[0][1] == lead_fresh.NOTE_ASK
    assert texts[1][1].startswith(chief.HANDOVER_HEAD)
    assert "cardone1" in texts[1][1] and NOTE in texts[1][1]
    assert _is_job(texts[2][1])
    assert world.wrapped == ["l1"]
    assert world.started() == [{"how": "noted", "why": "none", "named": True,
                                "cards": 1, "waited_minutes": 0}]


@pytest.mark.asyncio
async def test_the_cards_survive_and_the_next_milestone_reaches_the_tab(world):
    world.card("cardone1", hold=True)
    await world.hand()
    await world.done()
    d = world.d
    assert d._chief_state()["coordinating"]["cardone1"]["tab"] == "main"
    assert d._permission_holds("main") == 1
    assert d._coordinates_card("l1b", "cardone1")
    assert d._lead_may("l1b", d._board_state["cards"][0])[0]


@pytest.mark.asyncio
async def test_a_named_job_with_no_cards_carries_the_last_report(world):
    world.say("l1", "Shipped the sidebar.")
    await world.hand()
    await world.done()
    texts = world.texts()
    assert [s for s, _ in texts] == ["l1b", "l1b"]
    assert "Shipped the sidebar." in texts[0][1] and _is_job(texts[1][1])
    assert world.started()[0]["how"] == "cleared"


@pytest.mark.asyncio
async def test_a_lead_with_no_conversation_is_typed_to_at_once(
        daemon, monkeypatch, tmp_path):
    d, _ = daemon
    w = Fresh(d, monkeypatch, tmp_path, history=())
    ok, _detail = await w.hand()
    assert ok and w.wrapped == [] and [s for s, _ in w.texts()] == ["l1"]
    assert w.started()[0]["how"] == "fresh"


@pytest.mark.parametrize("new_job", [False, None])
@pytest.mark.asyncio
async def test_a_follow_up_and_a_missing_field_continue(world, new_job):
    ok, detail = await world.hand(new_job=new_job)
    assert ok, detail
    assert world.wrapped == [] and [s for s, _ in world.texts()] == ["l1"]
    assert world.started() == []


@pytest.mark.asyncio
async def test_an_answer_continues_the_conversation(world):
    world.d._chief_state()["open_asks"].append(
        {"id": "a1", "source": "delegate", "session_id": "l1",
         "target": "mission", "question": "Which folder?", "lane": "blocking"})
    ok, detail = await world.d.chief_delegate(
        "bob", "mission", "the second", answers_question="Which folder")
    assert ok, detail
    assert world.wrapped == [] and [s for s, _ in world.texts()] == ["l1"]


@pytest.mark.asyncio
async def test_a_continued_tab_that_holds_none_of_the_cards_is_told(world):
    cid = world.card("cardnew1", coordinate=False)

    async def board_call(verb, *args):
        return world.d._board_state["cards"]

    world.d._board_call = board_call
    ok, detail = await world.hand(new_job=False, cards=[cid])
    assert ok and "kept its conversation" in detail and "new_job" in detail


@pytest.mark.asyncio
async def test_new_job_with_replaces_is_refused_with_nothing_sent(world):
    ok, detail = await world.hand(replaces=True)
    assert not ok and "new_job" in detail and world.texts() == []


@pytest.mark.asyncio
async def test_new_job_with_answers_question_is_refused(world):
    ok, detail = await world.hand(answers_question="Which folder")
    assert not ok and "new_job" in detail and world.texts() == []


async def _goes_to_the_old(world, why):
    ok, detail = await world.hand()
    assert ok, detail
    await world.done()
    assert [s for s, _ in world.texts()] == ["l1"] and world.wrapped == []
    assert world.started()[0]["how"] == "kept"
    assert world.started()[0]["why"] == why
    told = [n for n in world.notes() if "old conversation" in n]
    assert len(told) == 1


@pytest.mark.asyncio
async def test_the_persons_draft_goes_to_the_old_conversation_at_once(world):
    world.d.note_person_typed("l1", "half a li")
    await _goes_to_the_old(world, "person")


@pytest.mark.asyncio
async def test_a_tab_never_handed_work_is_the_persons(
        daemon, monkeypatch, tmp_path):
    d, _ = daemon
    await _goes_to_the_old(
        Fresh(d, monkeypatch, tmp_path, handed=False), "person")


@pytest.mark.asyncio
async def test_the_person_gives_the_tab_back_with_the_next_job(world):
    world.d.note_person_typed("l1", "my own words\r")
    await world.hand(message="first")
    await world.done()
    world.d._chief_state()["delegations"].clear()
    await world.hand()
    await world.done()
    assert world.wrapped == ["l1"]


@pytest.mark.asyncio
async def test_its_own_open_question_goes_to_the_old_conversation(world):
    world.d._chief_state()["open_asks"].append(
        {"id": "a1", "source": "delegate", "session_id": "l1",
         "target": "mission", "question": "Which folder?"})
    await _goes_to_the_old(world, "question")


@pytest.mark.asyncio
async def test_a_card_waiting_on_an_answer_goes_to_the_old_conversation(world):
    world.card("cardone1", decision_question="ship it?")
    await _goes_to_the_old(world, "card")


@pytest.mark.asyncio
async def test_a_note_that_ends_on_a_question_keeps_the_conversation(
        daemon, monkeypatch, tmp_path):
    d, _ = daemon
    w = Fresh(d, monkeypatch, tmp_path,
              note=f"Two done.\n\n{chief.ASK_MARKER} Merge it?\n1. Yes\n2. No")
    w.card("cardone1")
    await w.hand()
    await w.done()
    assert w.wrapped == [] and w.started()[0]["why"] == "question"


@pytest.mark.asyncio
async def test_an_unanswered_note_falls_back_to_the_last_report(
        daemon, monkeypatch, tmp_path):
    d, _ = daemon
    monkeypatch.setattr(chief, "NOTE_WAIT_SECONDS", 0.05)
    w = Fresh(d, monkeypatch, tmp_path, note=None)
    w.say("l1", "Last report.")
    w.card("cardone1")
    await w.hand()
    await w.done(ticks=4000)
    assert "Last report." in w.texts()[1][1] and w.wrapped == ["l1"]


@pytest.mark.asyncio
async def test_a_background_watch_waits_and_then_clears(world, monkeypatch):
    parked = [True]
    monkeypatch.setattr(world.d, "_delegate_parked", lambda sid: parked[0])
    await world.hand()
    await world.spin()
    assert world.wrapped == [] and world.texts() == []
    assert world.d._chief_state()["holds"]["main"]["why"] == "fresh"
    parked[0] = False
    await world.done()
    assert world.wrapped == ["l1"]


@pytest.mark.asyncio
async def test_a_background_watch_past_the_limit_is_kept(world, monkeypatch):
    monkeypatch.setattr(chief, "FRESH_WAIT_SECONDS", 0.05)
    monkeypatch.setattr(world.d, "_delegate_parked", lambda sid: True)
    await world.hand()
    await world.done(ticks=4000)
    assert world.wrapped == [] and world.started()[0]["why"] == "watch"


@pytest.mark.parametrize("why", ["restart", "moving"])
@pytest.mark.asyncio
async def test_a_rebuild_or_a_move_is_waited_for(world, monkeypatch, why):
    going = [True]
    name = "_lead_restarting" if why == "restart" else "_lead_moving"
    monkeypatch.setattr(world.d, name, lambda *a: going[0])
    await world.hand()
    await world.spin()
    assert world.wrapped == [] and world.texts() == []
    going[0] = False
    await world.done()
    assert world.wrapped == ["l1"]


@pytest.mark.asyncio
async def test_a_cross_agent_message_does_not_mark_the_person(world):
    d = world.d
    d._prompt_submits["l1"] = 7            # <cross-session-message>
    d._permission_typed("l1")
    await world.hand()
    await world.done()
    assert world.wrapped == ["l1"]


@pytest.mark.asyncio
async def test_a_timer_does_not_mark_the_person_and_is_named_in_the_note(world):
    world.d._lead_timer_set("l1")
    world.d._prompt_submits["l1"] = 3      # the timer's own prompt
    await world.hand()
    await world.done()
    assert world.wrapped == ["l1"]
    assert "timer" in lead_fresh.NOTE_ASK


@pytest.mark.asyncio
async def test_a_reply_typed_in_dark_army_marks_the_person(world):
    server = ApiServer.__new__(ApiServer)
    server._daemon = world.d
    await server._reply("l1", "mine")
    assert world.d._lead_person("main", "l1")


@pytest.mark.asyncio
async def test_the_persons_keys_mark_the_tab_but_a_focus_report_does_not(world):
    d = world.d
    d.note_person_typed(handle="h-main", data=b"\x1b[I")
    assert not d._lead_person("main", "l1")
    d.note_person_typed(handle="h-main", data=b"x")
    assert d._lead_person("main", "l1")


@pytest.mark.asyncio
async def test_the_persons_keys_stop_a_clear_in_the_lane(world):
    async def late(sid, still=None):
        world.d.note_person_typed("l1", "x")
        return await Fresh._wrap(world, sid, still)

    world.d.wrap_up_session = late
    await world.hand()
    await world.done()
    assert world.wrapped == []
    assert [s for s, _ in world.texts()] == ["l1"]


@pytest.mark.asyncio
async def test_lines_behind_the_job_follow_it(world):
    await world.hand()
    world.d._delegate_queue("bob", "mission", "main", "and then this",
                            "tab main")
    for _ in range(600):
        world.d._chief_state()["delegations"].pop("l1b", None)
        await asyncio.sleep(0)
    said = [t for s, t in world.texts() if s == "l1b"]
    assert _is_job(said[-2]) and said[-1] == "and then this"


@pytest.mark.asyncio
async def test_a_milestone_overtakes_a_waiting_job(world, monkeypatch):
    parked = [True]
    monkeypatch.setattr(world.d, "_delegate_parked", lambda sid: parked[0])
    await world.hand()
    world.d._delegate_queue("bob", "mission", "main",
                            "From Dark Army, for the card one: done",
                            "tab main", kind="milestone", card="c")
    await world.spin()
    assert [s for s, _ in world.texts()] == ["l1"]
    assert "for the card" in world.texts()[0][1]
    await world.stop()


@pytest.mark.asyncio
async def test_the_note_waits_out_a_rebalance(daemon, monkeypatch, tmp_path):
    d, _ = daemon
    w = Fresh(d, monkeypatch, tmp_path, {"main": "l1", "t2": "l2"},
              history=("l1", "l2"), note=None)
    w.card("cardone1")
    d._delegate_queue("bob", "mission", "main", "do the job", "tab main",
                      tied=False, new_job=True)
    for _ in range(200):
        await asyncio.sleep(0)
        if w.texts():
            break
    w.cats["l1"] = "running"
    await w.spin()
    assert [s for s, _ in w.texts()] == ["l1"]
    await w.stop()


def _saved():
    return json.loads(paths.CHIEF_LINES_PATH.read_text())["queued"]


def _restart(tmp_path, monkeypatch, sid="l1", history=()):
    d = BobDaemon(sessions_path=tmp_path / "sessions2.json")
    d._chief_load_lines()
    w = Fresh(d, monkeypatch, tmp_path, {"main": sid}, history=history)
    d._chief_load_lines()
    return w


@pytest.mark.asyncio
async def test_restart_before_the_clear_types_the_job_once(
        world, monkeypatch, tmp_path):
    monkeypatch.setattr(world.d, "_delegate_parked", lambda sid: True)
    await world.hand()
    await world.spin()
    await world.stop()
    assert _saved()["main"][0]["new_job"] is True
    w = _restart(tmp_path, monkeypatch)
    w.d._chief_resume_lines("bob")
    await w.done()
    assert [_is_job(t) for _, t in w.texts()] == [True]


@pytest.mark.asyncio
async def test_restart_during_the_clear_keeps_the_job(
        world, monkeypatch, tmp_path):
    async def hang(*a, **k):
        await asyncio.Event().wait()

    monkeypatch.setattr(world.d, "_delegate_when_ready", hang)
    await world.hand()
    for _ in range(400):
        await asyncio.sleep(0)
        if world.d._chief_state()["pending"]:
            break
    await world.d._chief_saves_done()
    saved = _saved()["main"]
    assert len(saved) == 1 and saved[0]["new_job"] is True
    assert saved[0]["conv"] == ""
    await world.stop()
    w = _restart(tmp_path, monkeypatch, sid="l1b")
    w.d._chief_resume_lines("bob")
    await w.done()
    assert [(s, _is_job(t)) for s, t in w.texts()] == [("l1b", True)]


@pytest.mark.asyncio
async def test_restart_after_the_job_was_typed_types_nothing_again(
        world, monkeypatch, tmp_path):
    await world.hand()
    await world.done()
    await world.d._chief_saves_done()
    assert not _saved().get("main")


@pytest.mark.asyncio
async def test_a_failed_clear_reroutes_without_the_handover(
        daemon, monkeypatch, tmp_path):
    d, _ = daemon
    monkeypatch.setattr(chief, "CLEAR_CONFIRM_SECONDS", 0.05)
    w = Fresh(d, monkeypatch, tmp_path, {"main": "l1", "t2": "l2"},
              history=("l1", "l2"))
    monkeypatch.setattr(chief, "CLEAR_CONFIRM_SECONDS", 0.05)
    w.say("l1", "Only about my cards.")
    w.clears = {"t2"}
    await w.hand()
    await w.done(ticks=6000)
    to_l2 = [t for s, t in w.texts() if s.startswith("l2")]
    assert any(_is_job(t) for t in to_l2)
    assert not any("Only about my cards." in t for t in to_l2)
    assert any("did not clear" in n for n in w.notes())


@pytest.mark.asyncio
async def test_the_title_is_the_jobs(world, tmp_path):
    transcript = tmp_path / "t.jsonl"
    rows = [chief.HANDOVER_HEAD + " you still look after: x. Reply Ready.",
            chief.delegation_text("mission", "fix the sidebar")]
    transcript.write_text("".join(json.dumps(
        {"type": "user", "message": {"role": "user", "content": r}}) + "\n"
        for r in rows))
    name = world.d._mission_row_name("l1b", {}, str(transcript), "Bravo")
    assert name == "LA Bravo: fix the sidebar"


@pytest.mark.asyncio
async def test_untargeted_work_on_quiet_cards_takes_the_line_untied(world):
    world.card("cardone1")
    ok, detail = await world.d.chief_delegate("bob", "mission", "do the job")
    assert ok, detail
    entry = world.d._chief_state()["queued"]["main"][0]
    assert entry["new_job"] and entry["tied"] is False
    await world.done()
    assert world.wrapped == ["l1"] and world.started()[0]["named"] is False


@pytest.mark.asyncio
async def test_the_pick_order_with_and_without_room(
        daemon, monkeypatch, tmp_path):
    d, _ = daemon
    w = Fresh(d, monkeypatch, tmp_path,
              {"main": "l1", "t2": "l2", "t3": "l3", "t4": "l4"},
              history=("l1", "l2", "l3", "l4"))
    d._chief_state()["open_asks"].append(
        {"id": "a1", "source": "delegate", "session_id": "l1"})
    monkeypatch.setattr(d, "_delegate_parked", lambda sid: sid == "l2")
    d.note_person_typed("l3", "x")
    w.card("cardone1", tab="t4")
    pool = d._delegate_pool("mission")
    assert d._delegate_pick(pool, True)["session_id"] == "l4"
    assert d._delegate_pick(pool[:3], True) is None
    assert d._delegate_pick(pool[:3], False)["session_id"] == "l1"
    assert d._delegate_pick(pool[1:3], False)["session_id"] == "l2"
    assert d._delegate_pick(pool[2:3], False)["session_id"] == "l3"


@pytest.mark.asyncio
async def test_with_room_a_new_lead_opens_beside_the_persons_tab(
        world, monkeypatch):
    world.d.note_person_typed("l1", "x")
    opened = AsyncMock(return_value=(False, "no"))
    monkeypatch.setattr(world.d, "open_mission_tab", opened)
    ok, detail = await world.d.chief_delegate("bob", "mission", "do the job")
    assert ok, detail
    opened.assert_awaited()
    assert world.wrapped == [] and [s for s, _ in world.texts()] == ["l1"]
    assert world.started()[0]["why"] == "no_room"


@pytest.mark.asyncio
async def test_a_person_who_clears_keeps_the_new_conversation(world):
    d = world.d
    d._chief_state()["leads"]["main"]["typed_at"] = 0.0
    assert not d._lead_person("main", "l1")
    assert d._lead_person("main", "l9")        # a clear Dark Army did not send


def _during_clear(world, act, *, takes=True):
    """Run `act` while the `/clear` is being typed; `takes` False refuses it."""
    async def wrap(sid, still=None):
        done = await Fresh._wrap(world, sid, still) if takes else (False, "no")
        await act()
        return done

    world.d.wrap_up_session = wrap


@pytest.mark.parametrize("takes", [True, False])
@pytest.mark.parametrize("how", ["take_back", "switched_off"])
@pytest.mark.asyncio
async def test_a_revoke_during_the_clear_gives_nothing(world, how, takes):
    d = world.d
    other = world.card("cardzzz1", coordinate=False)

    async def act():
        if how == "take_back":
            d._permission_end_turns("main", world.tabs["main"])
        else:
            d._permission_end_all("switched_off")

    _during_clear(world, act, takes=takes)
    ok, detail = await world.hand(cards=None)
    assert ok, detail
    await world.done()
    now = world.tabs["main"]
    assert d._chief_state()["delegations"][now]["cards"] == []
    card = next(c for c in d._board_state["cards"] if c["id"] == other)
    assert not d._lead_may(now, card)[0]


@pytest.mark.parametrize("takes", [True, False])
@pytest.mark.asyncio
async def test_a_replacement_during_the_clear_withdraws_the_job(world, takes):
    d = world.d
    old = world.card("cardold1", coordinate=False)

    async def board_call(verb, *args):
        return d._board_state["cards"]

    d._board_call = board_call
    got = []

    async def act():
        got.append(await d.chief_delegate(
            "bob", "mission", "stop, the other thing", tab="main",
            replaces=True, cards=[]))

    _during_clear(world, act, takes=takes)
    ok, detail = await world.hand(cards=[old])
    assert ok, detail
    await world.done()
    await world.spin(200)
    assert got[0][0] and "Taken back, not delivered" in got[0][1]
    said = [t for _, t in world.texts()]
    assert not any(_is_job(t) for t in said)
    assert sum("stop, the other thing" in t for t in said) == 1
    assert old not in d._grants()


@pytest.mark.asyncio
async def test_a_line_of_dark_armys_takes_one_prompt_only(world):
    d = world.d
    d._prompt_submits["l1"] = 5
    d._chief_state()["handed"] = {}
    d._work()["main"] = {"terminal": "h-main", "at": time.time(), "open": True}
    await d._lead_line("l1", "x")
    d._prompt_submits["l1"] = 6
    d._permission_typed("l1")
    assert d._work()["main"]["open"]
    d._prompt_submits["l1"] = 7            # the person's own prompt
    d._permission_typed("l1")
    assert not d._work()["main"]["open"]


@pytest.mark.parametrize("refusal", [
    session_io.PTY_BUSY_REFUSAL, session_io.PTY_TYPED_NOT_SENT_REFUSAL])
@pytest.mark.parametrize("door", ["reply", "terminal"])
@pytest.mark.asyncio
async def test_words_left_on_the_line_mark_the_person(world, door, refusal):
    server = ApiServer.__new__(ApiServer)
    server._daemon = world.d
    world.reply.side_effect = None
    world.reply.return_value = (False, refusal)
    if door == "reply":
        await server._reply("l1", "half a li")
    else:
        world.d.terminal_input = AsyncMock(return_value=(False, refusal))
        await server._terminal_input("l1", "half a li", from_phone=True)
    assert world.d._lead_person("main", "l1")


@pytest.mark.parametrize("answer", [
    None, "x" * 900 + f"\n\n{chief.ASK_MARKER} Merge it?\n1. Yes\n2. No"])
@pytest.mark.asyncio
async def test_two_jobs_in_a_row_each_ask_for_their_own_note(
        daemon, monkeypatch, tmp_path, answer):
    d, _ = daemon
    asked = f"Two done.\n\n{chief.ASK_MARKER} Merge it?\n1. Yes\n2. No"
    w = Fresh(d, monkeypatch, tmp_path, note=answer or asked)
    w.card("cardone1")
    await w.hand(message="first")
    await w.done()
    assert w.wrapped == [] and w.started()[0]["why"] == "question"
    d._chief_state()["delegations"].clear()
    w.note = NOTE
    await w.hand()
    await w.done()
    assert [t for _, t in w.texts()].count(lead_fresh.NOTE_ASK) == 2
    assert w.wrapped == ["l1"]


@pytest.mark.asyncio
async def test_a_waiting_job_is_not_moved_onto_the_persons_tab_with_room(
        daemon, monkeypatch, tmp_path):
    d, _ = daemon
    w = Fresh(d, monkeypatch, tmp_path, {"main": "l1", "t2": "l2"},
              history=("l1", "l2"))
    d.note_person_typed("l2", "x")
    w.cats["l1"] = "running"
    d._delegate_queue("bob", "mission", "main", "do the job", "tab main",
                      tied=False, new_job=True)
    line = d._chief_state()["queued"]["main"]
    assert not await d._delegate_rebalance("bob", "mission", "main", line,
                                           "tab main")
    assert len(line) == 1 and w.texts() == []
    await w.stop()


@pytest.mark.parametrize("cat", ["waiting", "running"])
@pytest.mark.asyncio
async def test_the_answer_says_it_waits_only_when_the_tab_is_busy(world, cat):
    world.cats["l1"] = cat
    ok, detail = await world.hand()
    assert ok, detail
    assert ("once it finishes" in detail) == (cat == "running")
    await world.stop()


@pytest.mark.asyncio
async def test_a_clear_that_raises_leaves_the_job_first_in_line(world):
    d = world.d

    async def boom(sid, still=None):
        raise RuntimeError("boom")

    d.wrap_up_session = boom
    line = d._chief_state().setdefault("queued", {}).setdefault("main", [])
    item = {"text": "do the job", "at": time.time(), "conv": "l1",
            "tied": True, "cards": [], "kind": "handoff", "new_job": True}
    line.append(item)
    with pytest.raises(RuntimeError):
        await d._lead_clear("bob", "main", "l1", line, item, "tab main",
                            "hand-over", False, time.time())
    state = d._chief_state()
    assert line[0] is item and "main" not in state["pending_meta"]
    assert "main" not in state["clearing"] and "main" not in state["taking"]
    await d._chief_saves_done()


@pytest.mark.asyncio
async def test_a_jobs_cards_count_against_the_limit_during_its_clear(world):
    """Its `/clear` is being typed and no delivery task exists yet: a second
    hand-off must still see the first one's cards coming."""
    d = world.d
    card = world.card("cardnew1", coordinate=False)
    seen = []

    async def board_call(verb, *args):
        return d._board_state["cards"]

    d._board_call = board_call

    async def act():
        assert "main" not in d._chief_state()["pending"]
        seen.append((d._permission_incoming("main"),
                     d._permission_incoming("main", replaces=True)))

    _during_clear(world, act)
    ok, detail = await world.hand(cards=[card])
    assert ok, detail
    await world.done()
    assert seen == [([card], [])]


@pytest.mark.asyncio
async def test_restart_after_the_clear_still_types_the_handover(
        world, monkeypatch, tmp_path):
    async def hang(*a, **k):
        await asyncio.Event().wait()

    monkeypatch.setattr(world.d, "_delegate_when_ready", hang)
    world.card("cardaaa1")
    await world.hand()
    for _ in range(400):
        await asyncio.sleep(0)
        if world.d._chief_state()["pending"]:
            break
    await world.d._chief_saves_done()
    assert NOTE in _saved()["main"][0]["handover"]
    await world.stop()
    w = _restart(tmp_path, monkeypatch, sid="l1b")
    w.d._chief_resume_lines("bob")
    await w.done()
    said = [t for _, t in w.texts()]
    assert len(said) == 2
    assert said[0].startswith(chief.HANDOVER_HEAD) and NOTE in said[0]
    assert _is_job(said[1])


@pytest.mark.parametrize("carries", [True, False])
@pytest.mark.asyncio
async def test_an_account_move_keeps_whose_tab_it_is(world, carries):
    """The conversation goes along with an account hand-off; a chat replaced
    after the person's own `/clear` is theirs."""
    d = world.d
    assert not d._lead_person("main", "l1")
    d._permission_move("main", "h-main", "h-next", "l2", carries=carries)
    d._mission.update(handle="h-next", session_id="l2")
    assert d._lead_person("main", "l2") is not carries


@pytest.mark.asyncio
async def test_a_watch_started_while_the_clear_waits_its_turn_is_waited_for(
        world, monkeypatch):
    parked = []
    monkeypatch.setattr(world.d, "_delegate_parked", lambda sid: bool(parked))

    async def late(sid, still=None):
        parked.append(sid)
        return await Fresh._wrap(world, sid, still)

    world.d.wrap_up_session = late
    await world.hand()
    await world.spin()
    assert world.texts() == [] and world.wrapped == []
    assert len(world.d._chief_state()["queued"]["main"]) == 1
    parked.clear()
    world.d.wrap_up_session = world._wrap
    await world.done()
    assert world.wrapped == ["l1"]
    assert [_is_job(t) for _, t in world.texts()][-1] is True
