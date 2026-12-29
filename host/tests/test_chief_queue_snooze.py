"""Snooze and several-question items in the person's question queue
(`plans/2026-12-21-question-queue-snooze-multi.md`, `docs/chief-agent.md`,
*The question queue*): a Blocking or Risky question can be put off until
later and comes back on its own, across a restart; the Chief Agent can file
up to four related questions as one item, answered with one reply."""

from __future__ import annotations

import json
from datetime import datetime
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from dark_army_daemon import channel_server, chief, paths
from dark_army_daemon.api_server import ApiServer
from tests.test_chief_agent import _pool, chief_checkout  # noqa: F401
from tests.test_chief_queue import (  # noqa: F401 — helpers and fixtures
    ASK, _as_bob, _asked, _by, _card, _events, _rows)
from tests.test_mission_control import (  # noqa: F401 — fixtures
    _close_all, _enrol, _real_spawn, checkout, daemon)

WARSAW = ZoneInfo("Europe/Warsaw")
YES_NO = [{"label": "Yes", "detail": "go"}, {"label": "No"}]


def _epoch(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=WARSAW).timestamp()


def _local(epoch):
    return datetime.fromtimestamp(epoch, WARSAW)


def _file_blocking(d, question="Deploy it?", lane="blocking"):
    ok, ident = d.chief_queue_file("bob", question, YES_NO, lane=lane)
    assert ok, ident
    return ident


def _parts(n=4):
    return [{"question": f"Question {i}?", "header": f"Part{i}",
             "options": [{"label": f"A{i}", "detail": "first"},
                         {"label": f"B{i}"}]} for i in range(1, n + 1)]


def _wire(d, ident):
    return next(w for w in d.chief_asks_snapshot() if w["id"] == ident)


# --- the arithmetic ----------------------------------------------------------


def test_snooze_hour_adds_an_hour():
    assert chief.snooze_until("hour", 1000.0, WARSAW) == 4600.0


def test_snooze_morning_in_the_afternoon_is_tomorrow_at_nine():
    now = _epoch(2026, 12, 21, 14)
    got = _local(chief.snooze_until("morning", now, WARSAW))
    assert (got.day, got.hour, got.minute) == (22, 9, 0)


def test_snooze_morning_at_night_is_today_at_nine():
    now = _epoch(2026, 12, 21, 3)
    got = _local(chief.snooze_until("morning", now, WARSAW))
    assert (got.day, got.hour, got.minute) == (21, 9, 0)


def test_snooze_morning_keeps_nine_across_the_october_dst_change():
    # Saturday 24 Oct 2026 14:00; the clocks go back on Sunday the 25th, so
    # the night is 25 hours long. The morning is still 09:00 on the wall.
    now = _epoch(2026, 10, 24, 14)
    until = chief.snooze_until("morning", now, WARSAW)
    got = _local(until)
    assert (got.day, got.hour, got.minute) == (25, 9, 0)
    assert until - now == 20 * 3600          # the night gained an hour


def test_an_unknown_snooze_choice_raises():
    with pytest.raises(ValueError):
        chief.snooze_until("tuesday", 1000.0)


def test_the_snooze_line_is_marked_and_goes_at_once():
    assert chief.wake_class("\U0001f4a4 x") == "now"
    line = chief.snooze_line("Chief Agent", "Deploy it?",
                             _epoch(2026, 12, 22, 9), WARSAW)
    assert line.startswith("\U0001f4a4") and "09:00" in line


# --- the verb ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_blocking_item_snoozes_and_is_listed_last(daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    seen = _events(d, monkeypatch)
    first = d.chief_asks_snapshot()[0]
    ok, detail = d.chief_queue_snooze(first["id"], "hour")
    assert ok, detail
    wire = d.chief_asks_snapshot()
    assert wire[-1]["id"] == first["id"] and wire[-1]["snoozed_until"] > 0
    assert wire[0]["snoozed_until"] == 0.0
    assert ("queue_item_snoozed", {"lane": "blocking", "source": "delegate",
                                   "choice": "hour"}) in seen


@pytest.mark.asyncio
async def test_a_next_is_refused(daemon, monkeypatch):
    # Nothing new enters the `next` lane; an item filed before 22 Dec 2026
    # can still be on the list until the sweep retires it.
    d, _store = daemon
    _as_bob(d, monkeypatch)
    ident = "legacy"
    d._chief_state()["open_asks"].append(
        {"id": ident, "session_id": "bob", "question": "What next?",
         "at": 1.0, "lane": "next", "source": "chief", "options": YES_NO,
         "expires_at": 0.0})
    ok, detail = d.chief_queue_snooze(ident, "hour")
    assert not ok and "lapses" in detail
    assert _wire(d, ident)["snoozed_until"] == 0.0


@pytest.mark.asyncio
async def test_an_unknown_id_or_choice_is_refused(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    ident = _file_blocking(d)
    assert d.chief_queue_snooze("nope", "hour") == (
        False, "that question is no longer waiting")
    assert not d.chief_queue_snooze("", "hour")[0]
    assert not d.chief_queue_snooze("x" * 65, "hour")[0]
    assert not d.chief_queue_snooze(ident, "never")[0]


@pytest.mark.asyncio
async def test_bringing_back_an_awake_item_is_refused(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    ident = _file_blocking(d)
    ok, detail = d.chief_queue_snooze(ident, "wake")
    assert not ok and "not snoozed" in detail


@pytest.mark.asyncio
async def test_bring_back_now_returns_it_at_once(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    seen = _events(d, monkeypatch)
    ident = _file_blocking(d)
    assert d.chief_queue_snooze(ident, "hour")[0]
    ok, detail = d.chief_queue_snooze(ident, "wake")
    assert ok and detail == "back"
    assert _wire(d, ident)["snoozed_until"] == 0.0
    assert ("queue_item_woke", {"reason": "pressed"}) in seen


@pytest.mark.asyncio
async def test_a_snoozed_item_returns_on_time_exactly_once(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    d._agents_snapshot_cache = {}
    seen = _events(d, monkeypatch)
    ident = _file_blocking(d)
    d.chief_queue_snooze(ident, "hour")
    until = _wire(d, ident)["snoozed_until"]
    await d._chief_pass(until - 60)
    assert _wire(d, ident)["snoozed_until"] == until      # not yet
    await d._chief_pass(until + 1)
    assert _wire(d, ident)["snoozed_until"] == 0.0
    await d._chief_pass(until + 40)
    woke = [p for n, p in seen if n == "queue_item_woke"]
    assert woke == [{"reason": "time"}]


@pytest.mark.asyncio
async def test_a_snooze_survives_a_restart_and_wakes_on_the_first_pass(
        daemon, monkeypatch, tmp_path):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    ident = _file_blocking(d)
    d.chief_queue_snooze(ident, "hour")
    until = _wire(d, ident)["snoozed_until"]
    await d._chief_saves_done()
    on_disk = json.loads(paths.CHIEF_QUEUE_PATH.read_text())
    assert on_disk["snoozed"] == {ident: until}
    from dark_army_daemon.daemon import BobDaemon
    d2 = BobDaemon(sessions_path=tmp_path / "sessions2.json")
    _as_bob(d2, monkeypatch)
    d2._agents_snapshot_cache = None
    assert _wire(d2, ident)["snoozed_until"] == until
    await d2._chief_pass(until - 10)                       # still asleep
    assert _wire(d2, ident)["snoozed_until"] == until
    await d2._chief_pass(until + 5)                        # time passed in the dark
    assert _wire(d2, ident)["snoozed_until"] == 0.0


@pytest.mark.asyncio
async def test_a_card_snooze_waits_for_the_roster_before_it_is_pruned(
        daemon, monkeypatch, tmp_path):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    d._board_state = {"cards": [_card("aaaa1111")]}
    d._agents_snapshot_cache = {}
    await d._chief_pass(1000.0)
    ident = d.chief_asks_snapshot()[0]["id"]
    assert d.chief_queue_snooze(ident, "morning")[0]
    await d._chief_saves_done()
    from dark_army_daemon.daemon import BobDaemon
    d2 = BobDaemon(sessions_path=tmp_path / "sessions2.json")
    _as_bob(d2, monkeypatch)
    d2._agents_snapshot_cache = None
    d2._board_state = None
    assert ident in d2._chief_state()["snoozed"]
    await d2._chief_pass(1100.0)                  # no roster, no board yet
    assert ident in d2._chief_state()["snoozed"]
    d2._agents_snapshot_cache = {}
    d2._board_state = {"cards": [_card("aaaa1111")]}
    await d2._chief_pass(1130.0)                  # the card is derived again
    assert ident in d2._chief_state()["snoozed"]
    assert _wire(d2, ident)["snoozed_until"] > 0
    d2._board_state["cards"][0]["decision_answer"] = "yes"   # answered elsewhere
    await d2._chief_pass(1160.0)
    assert ident not in d2._chief_state()["snoozed"]


@pytest.mark.asyncio
async def test_snooze_until_tomorrow_morning_is_nine_and_returns_after_a_restart(
        daemon, monkeypatch, tmp_path):
    # The success criterion: snoozed until tomorrow morning, off the waiting
    # count, still listed with its return time, back a little after nine the
    # next morning though Dark Army restarted in between.
    d, _store = daemon
    _as_bob(d, monkeypatch)
    ident = _file_blocking(d)
    before = d.chief_asks_snapshot()
    assert len(before) == 1
    ok, detail = d.chief_queue_snooze(ident, "morning")
    assert ok, detail
    until = _wire(d, ident)["snoozed_until"]
    got = datetime.fromtimestamp(until)
    assert (got.hour, got.minute) == (9, 0)
    import time as _time
    assert 0 < until - _time.time() <= 29 * 3600
    await d._chief_saves_done()
    from dark_army_daemon.daemon import BobDaemon
    d2 = BobDaemon(sessions_path=tmp_path / "sessions2.json")
    _as_bob(d2, monkeypatch)
    d2._agents_snapshot_cache = {}
    d2._board_state = {"cards": []}
    await d2._chief_pass(until - 3600)
    assert _wire(d2, ident)["snoozed_until"] == until
    await d2._chief_pass(until + 30)
    assert _wire(d2, ident)["snoozed_until"] == 0.0
    assert [w["id"] for w in d2.chief_asks_snapshot()] == [ident]


@pytest.mark.asyncio
async def test_the_hour_reminder_is_held_while_snoozed(daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    ident = _by(d, session_id="l1")[0]["id"]
    d.chief_queue_snooze(ident, "morning")
    until = _wire(d, ident)["snoozed_until"]
    late = 1010.0 + chief.QUEUE_REMIND_SECONDS + 100
    d._agents_snapshot_cache = _rows(l1=ASK, l2=ASK + " ")
    d.push_channel_event.reset_mock()
    await d._chief_pass(late)
    await d._chief_pass(late + chief.NEWS_SECONDS)
    pushed = " ".join(c.args[1] for c in d.push_channel_event.await_args_list)
    assert pushed.count("Still waiting on the person") == 1   # only the awake one
    assert not _by(d, id=ident)[0].get("reminded")
    await d._chief_pass(max(late, until) + 100)               # it has woken
    pushed = " ".join(c.args[1] for c in d.push_channel_event.await_args_list)
    assert pushed.count("Still waiting on the person") == 1   # an hour from now
    await d._chief_pass(max(late, until) + chief.QUEUE_REMIND_SECONDS + 200)
    await d._chief_pass(max(late, until) + chief.QUEUE_REMIND_SECONDS + 200
                        + chief.NEWS_SECONDS)
    pushed = " ".join(c.args[1] for c in d.push_channel_event.await_args_list)
    assert pushed.count("Still waiting on the person") == 2


@pytest.mark.asyncio
async def test_the_chief_hears_one_line_about_a_snooze_only_while_alive(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    ident = _file_blocking(d, "Deploy it?")
    d.chief_queue_snooze(ident, "hour")
    lines = d._chief_state()["lines"]
    assert len([ln for ln in lines if ln.startswith("\U0001f4a4")]) == 1
    assert "Deploy it?" in lines[-1]
    monkeypatch.setattr(d, "_chief_session_id", lambda: "")
    d._chief_state()["lines"].clear()
    other = _file_blocking(d, "Second?")
    assert d.chief_queue_snooze(other, "morning")[0]
    assert d._chief_state()["lines"] == []


@pytest.mark.asyncio
async def test_group_bulk_ignores_a_snoozed_item(daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    for a in d._chief_state()["open_asks"]:
        a["group"] = "G"                      # one Lead's two questions
    wire = d.chief_asks_snapshot()
    assert all(w["group_bulk"] for w in wire)
    d.chief_queue_snooze(wire[0]["id"], "hour")
    after = {w["id"]: w for w in d.chief_asks_snapshot()}
    assert after[wire[0]["id"]]["group_bulk"] is False
    assert after[wire[1]["id"]]["group_bulk"] is False   # a lone one is no group


# --- several questions in one item -------------------------------------------


@pytest.mark.asyncio
async def test_four_parts_are_filed_and_part_one_is_mirrored(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    seen = _events(d, monkeypatch)
    ok, ident = d.chief_queue_file("bob", "", None, lane="blocking",
                                   questions=_parts(4))
    assert ok, ident
    wire = _wire(d, ident)
    assert len(wire["questions"]) == 4
    assert wire["question"] == "Question 1?"
    assert [o["label"] for o in wire["options"]] == ["A1", "B1"]
    assert wire["about"] == "Part1 \u00b7 Part2 \u00b7 Part3 \u00b7 Part4"
    assert ("queue_item_filed", {"source": "chief", "lane": "blocking",
                                "parts": 4, "ready": "none"}) in seen


@pytest.mark.asyncio
async def test_bad_part_lists_and_a_next_with_parts_are_refused(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    assert not d.chief_queue_file("bob", "", None, lane="blocking",
                                  questions=_parts(5))[0]
    one_option = _parts(2)
    one_option[1]["options"] = one_option[1]["options"][:1]
    assert not d.chief_queue_file("bob", "", None, lane="blocking",
                                  questions=one_option)[0]
    ok, detail = d.chief_queue_file("bob", "", None, lane="next",
                                    questions=_parts(2))
    assert not ok and "next" in detail
    assert d.chief_asks_snapshot() == []
    assert chief.parse_parts([{"question": "x"}]) == []
    assert chief.parse_parts("junk") == []


def test_the_tool_refuses_both_question_and_questions():
    sent: list = []
    server = channel_server.ChannelServer.__new__(channel_server.ChannelServer)
    server.port, server.secret = 1234, "s"
    server.call_daemon = lambda msg: sent.append(msg) or {"ok": True}
    server._tool_result = lambda text, is_error=False: {"text": text,
                                                         "err": is_error}
    assert server._call_queue_ask(
        {"question": "q?", "questions": _parts(2)})["err"]
    assert server._call_queue_ask({})["err"]
    assert sent == []
    got = server._call_queue_ask({"questions": _parts(2), "lane": "blocking"})
    assert not got["err"] and sent[0]["questions"] == _parts(2)
    assert "questions" in channel_server.QUEUE_ASK_TOOL["inputSchema"][
        "properties"]


@pytest.mark.asyncio
async def test_multi_part_answer_reaches_him_as_one_reply(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    seen = _events(d, monkeypatch)
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    ok, ident = d.chief_queue_file("bob", "", None, lane="blocking",
                                   questions=_parts(4))
    d.chief_queue_snooze(ident, "hour")        # it may be answered while snoozed
    ok, detail = await d.chief_queue_answer(
        ask_id=ident, surface="phone",
        parts=[(1, ""), (2, ""), (0, "my own words"), (1, "")])
    assert ok, detail
    assert reply.await_count == 1
    sid, text = reply.await_args.args
    assert sid == "bob"
    for head in ("Part1", "Part2", "Part3", "Part4"):
        assert head in text
    assert "A1" in text and "B2" in text and "my own words" in text
    assert d.chief_asks_snapshot() == []
    assert ident not in d._chief_state()["snoozed"]
    answered = [p for n, p in seen if n == "queue_item_answered"][0]
    assert answered["parts"] == 4 and answered["was_snoozed"] is True
    assert answered["recommended"] is False and answered["other"] is True


@pytest.mark.asyncio
async def test_multi_part_answer_with_a_part_missing_is_refused(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    _ok, ident = d.chief_queue_file("bob", "", None, lane="blocking",
                                    questions=_parts(3))
    for bad in ([(1, "")], [(1, ""), (1, ""), (0, "")],
                [(1, ""), (1, ""), (3, "")], [(1, "x"), (1, ""), (1, "")]):
        ok, detail = await d.chief_queue_answer(ask_id=ident, parts=bad)
        assert not ok and "every part" in detail, bad
    reply.assert_not_awaited()
    assert len(d.chief_asks_snapshot()) == 1
    await d._chief_saves_done()
    assert json.loads(paths.CHIEF_QUEUE_PATH.read_text())["items"][0]["id"] == ident


@pytest.mark.asyncio
async def test_multi_part_answer_by_plain_option_is_refused_in_words(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    _ok, ident = d.chief_queue_file("bob", "", None, lane="blocking",
                                    questions=_parts(2))
    ok, detail = await d.chief_queue_answer(ask_id=ident, option=1)
    assert not ok and "several parts" in detail
    ok, detail = await d.chief_queue_answer(ask_id=ident, text="all of it")
    assert not ok and "several parts" in detail
    reply.assert_not_awaited()
    assert len(d.chief_asks_snapshot()) == 1


# --- the doors and the wire ---------------------------------------------------


def test_the_snooze_is_on_every_door_and_the_bots_never_list():
    for door in (ApiServer.MISSION_ACTIONS, ApiServer.LAN_ACTIONS,
                 ApiServer.REMOTE_ACTIONS, ApiServer.BOT_NEVER_ACTIONS):
        assert "chief_queue_snooze" in door
    assert set(ApiServer.REMOTE_ACTIONS) <= set(ApiServer.LAN_ACTIONS)


@pytest.mark.asyncio
async def test_each_door_passes_its_surface_and_the_numbered_fields_parse():
    calls: list = []

    class FakeDaemon:
        def chief_queue_snooze(self, **kw):
            calls.append(("snooze", kw))
            return True, "back"

        async def chief_queue_answer(self, **kw):
            calls.append(("answer", kw))
            return True, "answered"

    api = ApiServer.__new__(ApiServer)
    api._daemon = FakeDaemon()
    status, _c, _b = await api._lan_run(
        "chief_queue_snooze", {"id": "ab12", "choice": "hour"})
    assert status == 200
    assert calls[-1] == ("snooze", {"ask_id": "ab12", "choice": "hour",
                                    "surface": "phone"})
    status, _c, _b = api._chief_queue_snooze_run(
        {"id": "ab12", "choice": "wake"}, "mac")
    assert status == 200 and calls[-1][1]["surface"] == "mac"
    n = len(calls)
    for bad in ({"id": "", "choice": "hour"}, {"id": "a", "choice": "soon"},
                {"id": 5, "choice": "hour"}, {"id": "x" * 65, "choice": "hour"}):
        assert (await api._lan_run("chief_queue_snooze", bad))[0] == 400
    assert len(calls) == n
    status, _c, _b = await api._lan_run("chief_queue_answer", {
        "id": "ab12", "option_1": "2", "text_2": "mine", "option_3": "1"})
    assert status == 200
    assert calls[-1][1]["parts"] == [(2, ""), (0, "mine"), (1, "")]
    assert calls[-1][1]["option"] == 0
    status, _c, _b = await api._lan_run("chief_queue_answer", {
        "id": "ab12", "option_2": "9"})
    assert status == 400
    status, _c, _b = await api._lan_run("chief_queue_answer", {
        "id": "ab12", "text_1": "x" * 1001})
    assert status == 400
    status, _c, _b = await api._lan_run("chief_queue_answer", {
        "id": "ab12", "option": "1"})
    assert "parts" not in calls[-1][1]


@pytest.mark.asyncio
async def test_a_snooze_refusal_is_a_409():
    class FakeDaemon:
        def chief_queue_snooze(self, **kw):
            return False, "that question is no longer waiting"

    api = ApiServer.__new__(ApiServer)
    api._daemon = FakeDaemon()
    status, _c, body = await api._lan_run(
        "chief_queue_snooze", {"id": "a", "choice": "hour"})
    assert status == 409 and "no longer waiting" in json.loads(body)["detail"]


@pytest.mark.asyncio
async def test_the_wire_carries_the_choices_and_no_session_id(
        daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    d.chief_queue_file("bob", "", None, lane="blocking", questions=_parts(2))
    d.chief_queue_snooze(d.chief_asks_snapshot()[0]["id"], "hour")
    mission = d.mission_snapshot()
    assert mission["chief_queue_snooze_choices"] == [
        {"key": "hour", "label": "For an hour"},
        {"key": "morning", "label": "Until tomorrow morning"}]
    blob = json.dumps(mission["chief_asks"])
    assert "session" not in blob and '"l1"' not in blob


# --- persistence and analytics -------------------------------------------------


def test_a_file_without_the_new_keys_loads_with_defaults_and_round_trips(
        tmp_path):
    path = tmp_path / "q.json"
    path.write_text(json.dumps({"version": 1, "items": [
        {"id": "z", "question": "Only these?", "source": "delegate"}]}))
    got = chief.load_queue(path)
    assert got[0]["questions"] == []
    assert chief.load_snoozes(path) == {}
    path.write_text(json.dumps({"items": [], "snoozed": {
        "a": 5.0, "b": "x", "c": -1, "d": True, "e": 0, "f": 9}}))
    assert chief.load_snoozes(path) == {"a": 5.0, "f": 9.0}
    path.write_text(json.dumps({"items": [], "snoozed": ["no"]}))
    assert chief.load_snoozes(path) == {}
    item = {"id": "m1", "session_id": "bob", "target": "", "who": "Chief",
            "question": "Question 1?", "about": "", "options": [],
            "at": 5.0, "lane": "blocking", "source": "chief",
            "group": "chief", "group_label": "Chief", "expires_at": 0.0,
            "card_id": "", "reminded": False, "questions": _parts(2)}
    chief.save_queue(path, [item], {"m1": 99.0})
    assert chief.load_snoozes(path) == {"m1": 99.0}
    assert chief.load_queue(path)[0]["questions"] == chief.parse_parts(
        _parts(2))
    assert json.loads(path.read_text())["version"] == 1
    chief.save_queue(path, [item])
    assert "snoozed" not in json.loads(path.read_text())


@pytest.mark.asyncio
async def test_snooze_events_carry_only_their_listed_properties(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    seen = _events(d, monkeypatch)
    ident = _file_blocking(d, "A secret question?")
    d.chief_queue_snooze(ident, "hour")
    d.chief_queue_snooze(ident, "wake")
    _ok, multi = d.chief_queue_file("bob", "", None, lane="blocking",
                                    questions=_parts(2))
    monkeypatch.setattr(d, "reply_to_session",
                        AsyncMock(return_value=(True, "")))
    await d.chief_queue_answer(ask_id=multi, parts=[(1, ""), (1, "")])
    names = {n: set(p) for n, p in seen}
    assert names["queue_item_snoozed"] == {"lane", "source", "choice"}
    assert names["queue_item_woke"] == {"reason"}
    assert names["queue_item_filed"] == {"source", "lane", "parts", "ready"}
    assert names["queue_item_answered"] == {
        "surface", "lane", "source", "recommended", "other", "bulk",
        "age_minutes", "parts", "was_snoozed"}
    blob = json.dumps(seen, default=str).lower()
    assert "secret" not in blob and "part1" not in blob and "a1" not in blob


@pytest.mark.asyncio
async def test_multi_part_answer_is_delivered_whole_or_refused(
        daemon, monkeypatch):
    # RULE: 1 => host/tests/test_chief_queue_snooze.py::test_multi_part_answer_is_delivered_whole_or_refused
    d, _store = daemon
    _as_bob(d, monkeypatch)
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    _ok, ident = d.chief_queue_file("bob", "", None, lane="blocking",
                                    questions=_parts(4))
    long = [(0, "x" * 600)] * 4                    # about 2400 joined
    ok, detail = await d.chief_queue_answer(ask_id=ident, parts=long)
    assert not ok and "shorter" in detail
    reply.assert_not_awaited()
    assert len(d.chief_asks_snapshot()) == 1       # still in the queue
    fits = [(0, "y" * 400)] * 4
    ok, detail = await d.chief_queue_answer(ask_id=ident, parts=fits)
    assert ok, detail
    text = reply.await_args.args[1]
    assert text.startswith("My answers to your 4 questions: ")
    for head in ("Part1", "Part2", "Part3", "Part4"):
        assert head in text
    assert text.count("y" * 400) == 4
