"""The Scout Agent and the Delivery Agent open by themselves at a start
(`daemon_standing_open.py`): one of each, quietly, and never against a Close."""

import copy
import shutil
from types import SimpleNamespace

import pytest
import pytest_asyncio
from tests.test_mission_control import (  # noqa: F401
    REPO, _close_all, _enrol, _real_spawn, checkout, daemon)

from dark_army_daemon import chief, delivery, scout_agent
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


def _kinds(d):
    return sorted(kind for kind in ("chief", "delivery", "scout")
                  for e in d._mission_extras() if e.get(kind)
                  and (t := d._pty.get(e["handle"])) is not None
                  and not t.exited)


def _entry(d, kind):
    return next(e for e in d._mission_extras() if e.get(kind))


def _told(w):
    return [(p["agent"], p["cause"], p["outcome"]) for n, p in w.events
            if n == "standing_agent_opened"]


async def test_a_start_opens_one_of_each_quietly_and_moves_no_setting(world):
    d = world.d
    for on in (None, True, False):
        d._scout_state()["on"] = on
    before = copy.deepcopy(d._scout_state())
    d._standing_owe("app")
    d._standing_owe("chief")
    await _looks(d)
    assert _kinds(d) == ["delivery", "scout"] and len(world.opened) == 2
    assert [o["argv"][-1] for o in world.opened] == [
        delivery.QUIET_PROMPT, scout_agent.QUIET_PROMPT]
    assert "figures" not in delivery.QUIET_PROMPT
    assert d._scout_state() == before
    assert d._mission_attempt == 0.0, "no press of the person's waits for it"
    assert _told(world) == [("delivery", "app", "opened"),
                            ("scout", "app", "opened")]
    assert d._chief_state()["lines"] == [] and not d._active_notifications


async def test_the_opening_gives_no_new_power(world):
    d = world.d
    d._standing_owe("app")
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


async def test_a_fresh_chief_agent_asks_for_both_and_a_found_one_does_not(world):
    d = world.d
    assert (await d.open_mission_tab(chief=True))[0]
    await _looks(d)
    assert _kinds(d) == ["chief"], "the ten-second pause after his own opening"
    d._mission_attempt = 0.0
    await _looks(d)
    assert _kinds(d) == ["chief", "delivery", "scout"]
    assert (await d.open_mission_tab(chief=True))[0]
    assert not d._standing_owed and len(world.opened) == 3
    assert "lead_tab_refused" not in [n for n, _ in world.events]


async def test_a_press_between_two_looks_still_leaves_one_of_each(world):
    d = world.d
    d._standing_owe("app")
    await d._standing_look()
    d._mission_attempt = 0.0
    assert (await d.open_mission_tab(scout=True))[0]
    d._mission_attempt = 0.0
    await _looks(d)
    assert _kinds(d) == ["delivery", "scout"] and len(world.opened) == 2


async def test_one_open_or_coming_back_is_left_alone(world, monkeypatch):
    d = world.d
    d._standing_owe("app")
    await _looks(d)
    ids = {k: _entry(d, k)["id"] for k in ("delivery", "scout")}
    # The next start: the terminals are not back yet, then the same tabs are.
    d._standing_owe("app")
    host = d._pty
    monkeypatch.setattr(d, "_pty", SimpleNamespace(
        connected=False, get=lambda handle: None))
    await _looks(d)
    assert len(world.opened) == 2 and len(d._standing_owed) == 2
    monkeypatch.setattr(d, "_pty", host)
    await _looks(d)
    assert ids == {k: _entry(d, k)["id"] for k in ids}
    assert len(world.opened) == 2 and not d._standing_owed
    assert _told(world)[-1] == ("scout", "app", "already_open")
    # Gone, but being renewed or moved: whoever does that brings it back.
    await _close_all(d)
    d._rules_running = {ids["delivery"]: {"x"}}
    monkeypatch.setattr(d, "_handoff_policy", lambda: SimpleNamespace(
        handing_off=lambda: [SimpleNamespace(lineage=f"tab:{ids['scout']}")]))
    d._standing_owe("app")
    await _looks(d)
    assert len(world.opened) == 2


async def test_it_waits_for_the_switch_and_for_room_and_then_opens(world):
    d = world.d
    d.board_dispatch_enabled = False
    d._standing_owe("app")
    await _looks(d)
    d.board_dispatch_enabled, world.full.now = True, True
    await _looks(d)
    assert not world.opened and not world.events
    world.full.now = False
    await _looks(d)
    assert _kinds(d) == ["delivery", "scout"]


async def test_a_closed_one_stays_closed_until_the_next_start(world):
    d = world.d
    d._standing_owe("app")
    await d._standing_look()
    # Closed while the other is still owed, then one that was never opened.
    assert (await d.close_mission_tab(_entry(d, "delivery")["id"]))[0]
    await _looks(d)
    assert _kinds(d) == ["scout"]
    assert (await d.close_mission_tab(_entry(d, "scout")["id"]))[0]
    await _looks(d)
    assert _kinds(d) == [] and len(world.opened) == 2
    d._standing_owe("app")
    await _looks(d)
    assert _kinds(d) == ["delivery", "scout"]


async def test_a_close_while_it_is_still_owed_spends_the_mark(world):
    d = world.d
    assert (await d.open_mission_tab(scout=True))[0]
    d._standing_owe("app")
    assert (await d.close_mission_tab(_entry(d, "scout")["id"]))[0]
    d._mission_attempt = 0.0
    await _looks(d)
    assert _kinds(d) == ["delivery"]
    assert ("scout", "app", "dropped") in _told(world)


async def test_the_persons_first_visit_still_switches_the_day_on(world):
    d = world.d
    d._standing_owe("app")
    await _looks(d)
    assert d._scout_state()["on"] is None
    assert (await d.scout_open())[0]
    assert d._scout_state()["on"] is True and len(world.opened) == 2
    d._scout_state()["on"] = False
    await d.scout_open()
    assert d._scout_state()["on"] is False


async def test_a_lasting_refusal_is_tried_once_until_the_next_start(
        world, monkeypatch):
    d = world.d
    tried = []

    async def refused(**kw):
        tried.append(kw)
        return False, "Lead Agents needs Dark Army's own checkout"
    monkeypatch.setattr(d, "open_mission_tab", refused)
    d._standing_owe("app")
    await _looks(d, 6)
    assert tried == [{"quiet": True, "delivery": True},
                     {"quiet": True, "scout": True}]
    assert not d._standing_owed


async def test_only_the_run_path_starts_the_watch(world):
    assert "_standing_open_task" not in world.d.__dict__
    assert not world.d.__dict__.get("_standing_owed")
