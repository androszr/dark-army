"""The Scout Agent and the Delivery Agent open when the Chief Agent is started
(`daemon_standing_open.py`), never because Dark Army is: one of each, quietly,
and never against a Close."""

import copy
import shutil
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from tests.test_mission_control import (  # noqa: F401
    REPO, _close_all, _enrol, _real_spawn, checkout, daemon)

from dark_army_daemon import (
    chief, daemon_factory, delivery, factory_flow, mission, paths,
    scout_agent)
from dark_army_daemon.api_server import ApiServer

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def world(daemon, checkout, monkeypatch, tmp_path):  # noqa: F811
    d, _ = daemon
    for who in (chief, delivery, scout_agent):
        shutil.copy(REPO / who.BRIEF_RELPATH, checkout / who.BRIEF_RELPATH)
    _enrol(monkeypatch, checkout)
    opened: list = []
    _real_spawn(monkeypatch, d, opened)
    events: list = []
    monkeypatch.setattr(d, "track_event",
                        lambda name, props=None: events.append((name, props)))
    full = SimpleNamespace(now=False)
    monkeypatch.setattr(d, "_scout_usage_holds", lambda card=None: full.now)
    try:
        yield SimpleNamespace(d=d, opened=opened, events=events, full=full)
    finally:
        await _close_all(d)


async def _looks(d, times=4):
    for _ in range(times):
        await d._standing_look()


async def _chief(w):
    """A new start of the Chief Agent; `opened` then counts the others."""
    d = w.d
    for e in [e for e in d._mission_extras() if e.get("chief")]:
        assert (await d.close_mission_tab(e["id"]))[0]
    d._mission_attempt = 0.0
    assert (await d.open_mission_tab(chief=True))[0]
    d._mission_attempt = 0.0
    w.opened[:] = [o for o in w.opened if "chief" not in o["argv"][
        o["argv"].index("--agent") + 1]]


def _kinds(d):
    return sorted(kind for kind in ("delivery", "scout")
                  for e in d._mission_extras() if e.get(kind)
                  and (t := d._pty.get(e["handle"])) is not None
                  and not t.exited)


def _entry(d, kind):
    return next(e for e in d._mission_extras() if e.get(kind))


def _told(w):
    return [(p["agent"], p["cause"], p["outcome"]) for n, p in w.events
            if n == "standing_agent_opened"]


async def test_a_chief_start_opens_one_of_each_quietly_and_moves_no_setting(
        world):
    d = world.d
    await _chief(world)
    assert d._scout_state()["on"] is None, "nobody has chosen yet"
    before = copy.deepcopy(d._scout_state())
    d._standing_owe("chief")
    await _looks(d)
    assert _kinds(d) == ["delivery", "scout"] and len(world.opened) == 2
    assert [o["argv"][-1] for o in world.opened] == [
        delivery.QUIET_PROMPT, scout_agent.QUIET_PROMPT]
    assert "figures" not in delivery.QUIET_PROMPT
    assert d._scout_state() == before
    assert d._mission_attempt == 0.0, "no press of the person's waits for it"
    assert _told(world) == [("delivery", "chief", "opened"),
                            ("scout", "chief", "opened")]
    assert d._chief_state()["lines"] == [] and not d._active_notifications


async def test_the_opening_gives_no_new_power(world):
    d = world.d
    await _chief(world)
    await _looks(d)
    quiet = {o["argv"][o["argv"].index("--agent") + 1]: o["argv"][:-1]
             for o in world.opened}
    await _close_all(d)
    for kind in ("delivery", "scout"):
        d._mission_attempt = 0.0
        assert (await d.open_mission_tab(**{kind: True}))[0]
        argv = world.opened[-1]["argv"]
        mine = quiet[argv[argv.index("--agent") + 1]]

        def bare(args):
            at = args.index("--session-id")
            return args[:at] + args[at + 2:]
        assert bare(argv[:-1]) == bare(mine)
    assert {"delivery_open", "chief_open"} <= ApiServer.BOT_NEVER_ACTIONS


async def test_a_new_chief_start_asks_for_both_and_a_found_one_does_not(world):
    d = world.d
    assert (await d.open_mission_tab(chief=True))[0]
    await _looks(d)
    assert _kinds(d) == [], "the ten-second pause after his own opening"
    d._mission_attempt = 0.0
    await _looks(d)
    assert _kinds(d) == ["delivery", "scout"] and len(world.opened) == 3
    assert (await d.close_mission_tab(_entry(d, "delivery")["id"]))[0]
    assert (await d.close_mission_tab(_entry(d, "scout")["id"]))[0]
    # A press on his row, the record read back after a restart of Dark Army,
    # and his tab renewed on new rules (a move takes the same door).
    assert (await d.open_mission_tab(chief=True))[0]
    d._save_mission()
    d._mission = mission.load_record(paths.MISSION_PATH)
    assert (await d.open_mission_tab(chief=True))[0]
    assert (await d._spawn_mission_terminal(
        **d._rules_spawn_args(_entry(d, "chief"))))[0]
    d._mission_attempt = 0.0
    await _looks(d)
    assert not d._standing_owed and _kinds(d) == []
    assert "lead_tab_refused" not in [n for n, _ in world.events]


async def test_one_open_or_coming_back_is_left_alone(world, monkeypatch):
    d = world.d
    await _chief(world)
    await _looks(d)
    ids = {k: _entry(d, k)["id"] for k in ("delivery", "scout")}
    # His next start: the terminals are not back yet, then the same tabs are.
    await _chief(world)
    host = d._pty
    monkeypatch.setattr(d, "_pty", SimpleNamespace(
        connected=False, get=lambda handle: None))
    await _looks(d)
    assert len(world.opened) == 2 and len(d._standing_owed) == 2
    monkeypatch.setattr(d, "_pty", host)
    await _looks(d)
    assert ids == {k: _entry(d, k)["id"] for k in ids}
    assert len(world.opened) == 2 and not d._standing_owed
    assert _told(world)[-1] == ("scout", "chief", "already_open")
    # Gone, but being renewed or moved: whoever does that brings it back.
    # So is the Chief Agent himself: what he asked for waits for him.
    his = _entry(d, "chief")["id"]
    await _close_all(d)
    d._rules_running = {ids["delivery"]: {"x"}, his: {"x"}}
    monkeypatch.setattr(d, "_handoff_policy", lambda: SimpleNamespace(
        handing_off=lambda: [SimpleNamespace(lineage=f"tab:{ids['scout']}")]))
    d._standing_owe("chief")
    await _looks(d)
    assert len(world.opened) == 2 and len(d._standing_owed) == 2
    d._rules_running = {}
    await _looks(d)
    assert len(world.opened) == 2 and not d._standing_owed, "he is gone"


async def test_it_waits_for_the_switch_and_for_room_and_then_opens(world):
    d = world.d
    await _chief(world)
    d.board_dispatch_enabled = False
    await _looks(d)
    d.board_dispatch_enabled, world.full.now = True, True
    await _looks(d)
    assert not world.opened and not _told(world)
    world.full.now = False
    await _looks(d)
    assert _kinds(d) == ["delivery", "scout"]


async def test_a_closed_one_stays_closed_until_the_next_start(world):
    d = world.d
    await _chief(world)
    await d._standing_look()
    # Closed while the other is still owed, then one that was never opened.
    assert (await d.close_mission_tab(_entry(d, "delivery")["id"]))[0]
    await _looks(d)
    assert _kinds(d) == ["scout"]
    assert (await d.close_mission_tab(_entry(d, "scout")["id"]))[0]
    await _looks(d)
    assert _kinds(d) == [] and len(world.opened) == 2
    await _chief(world)
    await _looks(d)
    assert _kinds(d) == ["delivery", "scout"]
    # Closing him closes neither.
    assert (await d.close_mission_tab(_entry(d, "chief")["id"]))[0]
    await _looks(d)
    assert _kinds(d) == ["delivery", "scout"]


async def test_a_close_while_it_is_still_owed_spends_the_mark(world):
    d = world.d
    assert (await d.open_mission_tab(scout=True))[0]
    await _chief(world)
    assert (await d.close_mission_tab(_entry(d, "scout")["id"]))[0]
    d._mission_attempt = 0.0
    await _looks(d)
    assert _kinds(d) == ["delivery"]
    assert ("scout", "chief", "dropped") in _told(world)
    # His own Close, before both are open, spends what is left; an opening
    # already on its way to the lock finds nothing to do.
    await _chief(world)
    assert set(d._standing_owed) == {"delivery", "scout"}
    assert (await d.close_mission_tab(_entry(d, "chief")["id"]))[0]
    assert not d._standing_owed
    assert not (await d.open_mission_tab(quiet=True, scout=True))[0]
    await _looks(d)
    assert _kinds(d) == ["delivery"]


async def test_a_first_visit_between_two_looks_switches_the_day_on(world):
    d = world.d
    await _chief(world)
    await d._standing_look()
    d._mission_attempt = 0.0
    assert d._scout_state()["on"] is None
    assert mission.opened_kinds(d._mission) == {"chief"}, "nobody opened the other"
    assert (await d.scout_open())[0]
    assert d._scout_state()["on"] is True
    d._mission_attempt = 0.0
    await _looks(d)
    assert _kinds(d) == ["delivery", "scout"] and len(world.opened) == 2
    # Off is the person's choice: neither a visit nor an opening undoes it.
    d._scout_state()["on"] = False
    assert (await d.scout_open())[0]
    assert (await d.close_mission_tab(_entry(d, "scout")["id"]))[0]
    await _chief(world)
    await _looks(d)
    assert _kinds(d) == ["delivery", "scout"]
    assert d._scout_state()["on"] is False


async def test_a_lasting_refusal_is_tried_once_until_the_next_start(
        world, monkeypatch):
    d = world.d
    tried = []

    async def refused(**kw):
        tried.append(kw)
        return False, "Lead Agents needs Dark Army's own checkout"
    await _chief(world)
    monkeypatch.setattr(d, "open_mission_tab", refused)
    await _looks(d, 6)
    assert tried == [{"quiet": True, "delivery": True},
                     {"quiet": True, "scout": True}]
    assert not d._standing_owed


async def test_a_start_of_dark_army_opens_nobody(world):
    source = (REPO / "host/dark_army_daemon/daemon.py").read_text()
    assert "create_task(self._standing_watch())" in source
    assert "_standing_owe" not in source
    assert "_standing_open_task" not in world.d.__dict__
    assert not world.d.__dict__.get("_standing_owed")


@pytest.fixture
def factory(world, monkeypatch):
    """The Delivery Agent's own two lines, with work done today and the hour
    past the report's."""
    d = world.d
    notes: list = []
    monkeypatch.setattr(daemon_factory, "DAILY_HOUR", 0)
    monkeypatch.setattr(d, "_chief_note", notes.append)
    monkeypatch.setattr(d, "_chief_nudge", lambda: None)
    monkeypatch.setattr(d, "_board_call", AsyncMock(return_value=[]))
    monkeypatch.setattr(d, "_factory_save", AsyncMock())
    monkeypatch.setattr(factory_flow, "runs_between", lambda *a: [{}])
    d._factory_last = ({}, {}, [])
    readings = {k: factory_flow.missing() for k, _ in factory_flow.STATIONS}
    stuck = {"available": True, "count": 3, "load": 130.0, "typical": 1440.0}

    async def day():
        await d._factory_daily(readings, "", time.time())

    return SimpleNamespace(
        notes=notes, day=day, lines=lambda: d.__dict__.get("_delivery_lines") or [],
        tell=lambda: d._factory_tell("tests", stuck, 50.0))


async def test_one_that_opened_itself_gets_no_work_until_somebody_writes(
        world, factory, monkeypatch):
    d = world.d
    await _chief(world)
    await _looks(d)
    assert (await d.close_mission_tab(_entry(d, "chief")["id"]))[0]
    handle = _entry(d, "delivery")["handle"]
    assert _entry(d, "delivery")["quiet"] is True
    # With nobody to tell it is said later; with the Chief Agent, to him.
    assert factory.tell() is False
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    assert factory.tell() is True
    assert "nothing to do yet" in factory.notes[0]
    assert "dark_army_delegate" in factory.notes[0]
    await factory.day()
    assert factory.lines() == [] and not d._factory_state()["daily"]
    # An app restart reads the record back and still knows it.
    d._save_mission()
    d._mission = mission.load_record(paths.MISSION_PATH)
    assert d._delivery_untouched()
    # A line that waited from an earlier tab is held; a repair's result goes.
    d._delivery_say(delivery.bottleneck_text("Tests are stuck."))
    d._delivery_say(delivery.measured_text("It helped."))
    send = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "_delegate_send", send)
    monkeypatch.setattr(d, "_delegate_free", lambda e, addressed: True)
    await d._flush_factory()
    await d._flush_factory()
    assert [c.args[3] for c in send.await_args_list] == [
        delivery.measured_text("It helped.")]
    # Enter alone and unsent words are no message; words and Enter are.
    d.note_person_typed(handle=handle, data=b"\r")
    d.note_person_typed(handle=handle, data=b"what is slow")
    assert d._delivery_untouched()
    d.note_person_typed(handle=handle, data=b"\r")
    assert not d._delivery_untouched()
    d._factory_state()["pace"].update(
        day=time.strftime("%Y-%m-%d"), lines=["trains: 3.0 h."])
    await factory.day()
    assert any(t.startswith(delivery.DAILY) and "(1) trains: 3.0 h." in t
               for t in factory.lines())
    assert d._factory_state()["daily"]
    await d._flush_factory()
    assert "Find out why" in send.await_args.args[3]


async def test_a_press_and_a_hand_off_give_it_the_lines_as_before(
        world, factory, monkeypatch):
    d = world.d
    assert (await d.open_mission_tab(delivery=True))[0]
    assert "quiet" not in _entry(d, "delivery")
    assert factory.tell() is True and factory.notes == []
    await factory.day()
    assert len(factory.lines()) == 2
    # The Chief Agent's hand-off opens the lines; Dark Army's own do not.
    entry = _entry(d, "delivery")
    d._set_mission_extras([{**entry, "quiet": True}])
    monkeypatch.setattr(d, "reply_to_session",
                        AsyncMock(return_value=(True, "")))
    for text, still in ((delivery.measured_text("x"), True),
                        ("Look at the test line.", False)):
        ok, _ = await d._delegate_send(
            "bob", entry["session_id"], delivery.TARGET, text,
            delivery.NAME, kind="handoff", cards=[])
        assert ok and d._delivery_untouched() is still
