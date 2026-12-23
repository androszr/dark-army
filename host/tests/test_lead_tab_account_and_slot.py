# host/tests/test_lead_tab_account_and_slot.py
"""Lead Agents terminals: the account they start on and the launch slot
(21 Dec 2026, `docs/launch-accounts.md`, `docs/context-board.md`).

Alpha used to start on Main whatever Main had left, so it came up on an
account that had hit its weekly limit and answered nothing; and a Lead tab
was refused "another card in this project is already starting" while a card
or a helper happened to be binding in Dark Army's own project. Both are
rules inside the daemon: the least-used rule gains an "at its limit"
exclusion, and a Lead tab, bound by its minted session id, is no longer
held by the one-per-project launch bound."""

from __future__ import annotations

import logging
import time
from pathlib import Path

import pytest

from dark_army_daemon import daemon_board, dispatch
from dark_army_daemon import launch_accounts as la
from tests.test_launch_accounts import (  # noqa: F401 — fixtures and helpers
    ACC_ID, _accounts_on, _acc, _account_at, _lead, _main_at,
    _mission_checkout, _ready, _record_spawns, daemon, folder)

LATER = time.time() + 3600


def _connected(d, monkeypatch):
    monkeypatch.setattr(type(d._pty), "connected", property(lambda _s: True))


def _tracked(d, monkeypatch):
    seen = []
    monkeypatch.setattr(d, "track_event",
                        lambda event, props=None, **kw: seen.append(
                            (event, dict(props or {}))) or True)
    return seen


# --- the pure rule -----------------------------------------------------------


@pytest.mark.parametrize("reading,expected", [
    ({"five_hour_pct": 100.0, "five_hour_resets_at": LATER}, True),
    ({"seven_day_pct": 100.0}, True),                    # reset unknown
    ({"five_hour_pct": 100.0, "five_hour_resets_at": 1.0}, False),
    ({"five_hour_pct": 99.0, "five_hour_resets_at": LATER}, False),
    (None, None),
    ({}, None),
])
def test_at_limit(reading, expected):
    assert la.at_limit(reading, time.time()) is expected


def test_least_used_never_picks_an_account_at_its_limit():
    now = time.time()
    acc = _ready()
    full = {"five_hour_pct": 100.0, "five_hour_resets_at": LATER}
    # The incident: Main at its limit, the account at 62%.
    chosen, why = la.least_used(
        [acc], {"main": full, ACC_ID: {"five_hour_pct": 62.0}},
        enabled=True, now=now)
    assert chosen["id"] == ACC_ID and "62%" in why
    # The account at its limit weekly, Main with room: Main.
    chosen, _ = la.least_used(
        [acc], {"main": {"five_hour_pct": 50.0},
                ACC_ID: {"seven_day_pct": 100.0,
                         "seven_day_resets_at": LATER}},
        enabled=True, now=now)
    assert chosen["id"] == "main"
    # Everyone at its limit: nothing is eligible.
    chosen, why = la.least_used(
        [acc], {"main": full, ACC_ID: dict(full)}, enabled=True, now=now)
    assert chosen is None and why == "every account is at its limit"
    # An account nobody has a reading for, last, when Main is full.
    chosen, _ = la.least_used([acc], {"main": full}, enabled=True, now=now)
    assert chosen["id"] == ACC_ID
    # Switch off: Main alone, refused only at its limit.
    assert la.least_used([acc], {"main": full}, enabled=False,
                         now=now) == (None, "Main is at its limit")
    assert la.least_used([acc], {"main": {"five_hour_pct": 80.0}},
                         enabled=False, now=now) == (la.main_account(), "off")
    # A passed reset lifts it.
    passed = {"five_hour_pct": 100.0, "five_hour_resets_at": now - 1}
    assert la.least_used([acc], {"main": passed}, enabled=False,
                         now=now) == (la.main_account(), "off")


# --- the main tab's account --------------------------------------------------


@pytest.mark.asyncio
async def test_open_mission_starts_alpha_on_the_account_when_main_is_at_its_limit(
        daemon, folder, tmp_path, monkeypatch):
    d, _store = daemon
    _mission_checkout(d, monkeypatch, tmp_path)
    _connected(d, monkeypatch)
    _accounts_on(d, folder)
    _main_at(d, 100)
    _account_at(d, folder, 62)
    opened = []
    _record_spawns(monkeypatch, opened)
    seen = _tracked(d, monkeypatch)
    ok, detail = await d.open_mission()
    assert ok, detail
    assert opened[0]["argv"][0:2] == _lead(folder)
    assert ("lead_tab_account_chosen",
            {"tab": "main", "moved_off_main": True,
             "main_at_limit": True}) in seen


@pytest.mark.asyncio
async def test_open_mission_refuses_in_words_when_every_account_is_at_its_limit(
        daemon, folder, tmp_path, monkeypatch):
    d, _store = daemon
    _mission_checkout(d, monkeypatch, tmp_path)
    _connected(d, monkeypatch)
    _accounts_on(d, folder)
    _main_at(d, 100)
    _account_at(d, folder, 100)
    opened = []
    _record_spawns(monkeypatch, opened)
    seen = _tracked(d, monkeypatch)
    ok, detail = await d.open_mission()
    assert (ok, detail) == (False, daemon_board.MISSION_ALL_AT_LIMIT_REFUSAL)
    assert opened == [] and d._adhoc_launches == {}
    assert ("lead_tab_open_refused",
            {"tab": "main", "reason": "all_at_limit"}) in seen


@pytest.mark.asyncio
async def test_open_mission_with_the_switch_off_is_byte_equal_under_its_limit(
        daemon, folder, tmp_path, monkeypatch):
    d, _store = daemon
    _mission_checkout(d, monkeypatch, tmp_path)
    _connected(d, monkeypatch)
    _accounts_on(d, folder)
    d.set_launch_accounts_enabled(False)
    _main_at(d, 40)
    _account_at(d, folder, 1)
    opened = []
    _record_spawns(monkeypatch, opened)
    ok, detail = await d.open_mission()
    assert ok, detail
    argv = opened[0]["argv"]
    assert argv[0] == "/usr/local/bin/claude"
    assert not any(str(a).startswith("CLAUDE_CONFIG_DIR=") for a in argv)
    assert argv[1] == dispatch.REMOTE_CONTROL_FLAG
    assert argv.count(dispatch.REMOTE_CONTROL_FLAG) == 1


@pytest.mark.asyncio
async def test_open_mission_with_the_switch_off_refuses_a_main_at_its_limit(
        daemon, folder, tmp_path, monkeypatch):
    d, _store = daemon
    _mission_checkout(d, monkeypatch, tmp_path)
    _connected(d, monkeypatch)
    _accounts_on(d, folder)
    d.set_launch_accounts_enabled(False)
    _main_at(d, 100)
    opened = []
    _record_spawns(monkeypatch, opened)
    ok, detail = await d.open_mission()
    assert (ok, detail) == (False, daemon_board.MISSION_ALL_AT_LIMIT_REFUSAL)
    assert opened == []


@pytest.mark.asyncio
async def test_the_chiefs_tab_also_leaves_a_main_at_its_limit(
        daemon, folder, tmp_path, monkeypatch):
    d, _store = daemon
    _mission_checkout(d, monkeypatch, tmp_path)
    (tmp_path / "dark-army" / "docs" / "chief-agent-brief.md").write_text(
        (Path(__file__).resolve().parents[2] / "docs"
         / "chief-agent-brief.md").read_text())
    _connected(d, monkeypatch)
    _accounts_on(d, folder)
    _main_at(d, 100)
    _account_at(d, folder, 30)
    opened = []
    _record_spawns(monkeypatch, opened)
    seen = _tracked(d, monkeypatch)
    ok, detail = await d.open_mission_tab(chief=True)
    assert ok, detail
    assert opened[0]["argv"][0:2] == _lead(folder)
    assert ("lead_tab_account_chosen",
            {"tab": "chief", "moved_off_main": True,
             "main_at_limit": True}) in seen


@pytest.mark.asyncio
@pytest.mark.parametrize("chief", [False, True])
@pytest.mark.parametrize("switch_on", [True, False])
async def test_a_lead_and_the_chief_carry_remote_control_on_main(
        daemon, folder, tmp_path, monkeypatch, chief, switch_on):
    d, _store = daemon
    _mission_checkout(d, monkeypatch, tmp_path)
    (tmp_path / "dark-army" / "docs" / "chief-agent-brief.md").write_text(
        (Path(__file__).resolve().parents[2] / "docs"
         / "chief-agent-brief.md").read_text())
    _connected(d, monkeypatch)
    _accounts_on(d, folder)
    d.set_launch_accounts_enabled(switch_on)
    _main_at(d, 10)
    _account_at(d, folder, 50)
    for least_used in (True, False):
        opened = []
        _record_spawns(monkeypatch, opened)
        d._mission_attempt = 0.0  # past the just-started cooldown
        ok, detail, _spawned = await d._spawn_mission_terminal(
            least_used=least_used, chief=chief)
        assert ok, detail
        argv = opened[0]["argv"]
        assert argv[0:2] == ["/usr/local/bin/claude",
                             dispatch.REMOTE_CONTROL_FLAG], least_used
        assert argv.count(dispatch.REMOTE_CONTROL_FLAG) == 1


# --- the launch slot ---------------------------------------------------------


def _hold_with_card(d, store, root):
    card, detail = store.create({"title": "a card", "project": "dark-army",
                                 "root": str(root), "prompt": "go",
                                 "tool": "claude", "column_name": "backlog"})
    assert card is not None, detail
    store.update(card["id"], {"link_state": "dispatching",
                              "column_name": "in_progress",
                              "dispatched_at": time.time()})


def _hold_with_consult(d, store, root):
    d._consults["c1"] = {"project": "dark-army", "started": time.time(),
                         "session_id": ""}


def _hold_with_adhoc(d, store, root):
    d._adhoc_launches["x1"] = {"project": "dark-army", "handle": "",
                               "at": time.time()}


def _hold_with_worktree(d, store, root):
    d._worktree_preparing = {"card-9": {"project": "dark-army"}}


def _hold_with_review(d, store, root):
    d._review_launches["r1"] = {"project": "dark-army", "handle": "",
                                "at": time.time()}


@pytest.mark.asyncio
@pytest.mark.parametrize("hold", [
    _hold_with_card, _hold_with_consult, _hold_with_adhoc,
    _hold_with_worktree, _hold_with_review])
async def test_open_mission_is_not_held_off_by_a_binding_launch(
        daemon, folder, tmp_path, monkeypatch, hold):
    d, store = daemon
    _mission_checkout(d, monkeypatch, tmp_path)
    _connected(d, monkeypatch)
    root = tmp_path / "dark-army"
    hold(d, store, root)
    opened = []
    _record_spawns(monkeypatch, opened)
    ok, detail = await d.open_mission()
    assert ok, detail
    assert len(opened) == 1


@pytest.mark.asyncio
async def test_a_lead_tab_opens_while_two_projects_each_hold_a_launch(
        daemon, tmp_path, monkeypatch):
    """The machine-wide bound no longer applies to a Lead tab."""
    d, _store = daemon
    _mission_checkout(d, monkeypatch, tmp_path)
    _connected(d, monkeypatch)
    now = time.time()
    d._adhoc_launches["a"] = {"project": "one", "handle": "", "at": now}
    d._adhoc_launches["b"] = {"project": "two", "handle": "", "at": now}
    opened = []
    _record_spawns(monkeypatch, opened)
    ok, detail = await d.open_mission_tab()
    assert ok, detail
    assert len(opened) == 1


@pytest.mark.asyncio
async def test_the_cooldown_the_master_switch_and_enrolment_still_refuse(
        daemon, tmp_path, monkeypatch):
    d, _store = daemon
    _mission_checkout(d, monkeypatch, tmp_path)
    _connected(d, monkeypatch)
    opened = []
    _record_spawns(monkeypatch, opened)
    seen = _tracked(d, monkeypatch)
    ok, detail, _ = await d._spawn_mission_terminal()
    assert ok, detail
    ok, detail, _ = await d._spawn_mission_terminal()
    assert (ok, detail) == (False, dispatch.COOLDOWN_REFUSAL)
    d.board_dispatch_enabled = False
    ok, detail = await d.open_mission()
    assert not ok and "not allowed to start sessions" in detail
    d.board_dispatch_enabled = True
    from dark_army_daemon import enrollment
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: set())
    d._mission_attempt = 0.0
    ok, detail, _ = await d._spawn_mission_terminal()
    assert (ok, detail) == (False, daemon_board.MISSION_NOT_ENROLLED_REFUSAL)
    assert len(opened) == 1
    assert ("lead_tab_open_refused", {"tab": "main", "reason": "cooldown"}
            ) in seen


# --- adhoc_guard -------------------------------------------------------------


def test_adhoc_guard_lead_tab_skips_only_the_launch_bounds(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    canonical = dispatch.normalise_root(str(root))
    busy = [{"id": "adhoc:1", "project": "p"}, {"id": "adhoc:2", "project": "q"}]
    kw = dict(root=canonical, project="p", roots={canonical}, in_flight=busy,
              tool="claude", now=time.time())
    assert dispatch.adhoc_guard(**kw)[1] in (
        dispatch.PROJECT_BUSY_REFUSAL, dispatch.MACHINE_BUSY_REFUSAL)
    assert dispatch.adhoc_guard(**kw, lead_tab=True) == (True, "")
    assert dispatch.adhoc_guard(**{**kw, "last_attempt": kw["now"]},
                                lead_tab=True) == (
        False, dispatch.COOLDOWN_REFUSAL)
    assert not dispatch.adhoc_guard(**{**kw, "roots": set()},
                                    lead_tab=True)[0]
    assert not dispatch.adhoc_guard(**{**kw, "tool": ""}, lead_tab=True)[0]


# --- binding by elimination --------------------------------------------------


def _candidate(d, row, root):
    return d._candidate_matches(
        row, baseline=set(), tool="claude", project="dark-army",
        root=dispatch.normalise_root(str(root)), since=0.0, shell_pid=None)


def test_a_lead_row_is_never_a_cards_session(daemon, tmp_path, monkeypatch):
    d, _store = daemon
    root = tmp_path / "dark-army"
    root.mkdir()
    monkeypatch.setattr(d, "_bindable_candidate", lambda row: True)
    row = {"session_id": "s-card", "provider": "claude",
           "project": "dark-army", "cwd": str(root)}
    assert _candidate(d, row, root) == "match"
    assert _candidate(d, {**row, "origin_by": "mission"}, root) == "no"
    d._mission = {"session_id": "s-main", "extras": [
        {"id": "e1", "session_id": "s-extra"}]}
    assert _candidate(d, {**row, "session_id": "s-main"}, root) == "no"
    assert _candidate(d, {**row, "session_id": "s-extra"}, root) == "no"


# --- the in-flight list ------------------------------------------------------


def test_an_unbound_consult_past_the_bind_window_no_longer_holds_the_project(
        daemon):
    d, _store = daemon
    now = time.time()
    d._consults["old"] = {"project": "p", "started": now
                          - dispatch.DISPATCH_BIND_WINDOW - 1,
                          "session_id": ""}
    assert d._launch_inflight([]) == []
    d._consults["new"] = {"project": "p", "started": now, "session_id": ""}
    assert [c["id"] for c in d._launch_inflight([])] == ["consult:new"]


@pytest.mark.asyncio
async def test_a_card_start_refused_busy_logs_the_holder_kinds_only(
        daemon, tmp_path, monkeypatch, caplog):
    d, _store = daemon
    d._consults["c1"] = {"project": "secret-proj", "started": time.time(),
                         "session_id": ""}
    d._adhoc_launches["a1"] = {"project": "secret-proj", "handle": "",
                               "at": time.time()}
    in_flight = d._launch_inflight([])
    with caplog.at_level(logging.INFO):
        d._log_busy(dispatch.PROJECT_BUSY_REFUSAL, in_flight, "secret-proj")
    lines = [r.getMessage() for r in caplog.records
             if "held by" in r.getMessage()]
    assert len(lines) == 1
    assert "adhoc=1" in lines[0] and "consult=1" in lines[0]
    assert "c1" not in lines[0] and "a1" not in lines[0]
    caplog.clear()
    d._log_busy("some other refusal", in_flight, "secret-proj")
    assert not [r for r in caplog.records if "held by" in r.getMessage()]


def test_the_open_events_carry_only_the_listed_properties(daemon, monkeypatch):
    d, _store = daemon
    seen = _tracked(d, monkeypatch)
    d._track_lead_tab_account(chief=False, main=False, moved=False,
                              main_at_limit=False)
    d._track_lead_tab_refused("other", chief=True, main=False)
    assert seen == [
        ("lead_tab_account_chosen", {"tab": "extra", "moved_off_main": False,
                                     "main_at_limit": False}),
        ("lead_tab_open_refused", {"tab": "chief", "reason": "other"})]
