# host/tests/test_maintenance_runs.py
"""Scheduled maintenance on the daemon: the clock, the lock, the day ledger
and the card rung (`daemon_maintenance.py`, docs/maintenance-runs.md).

`dispatch.spawn_local` is stubbed to record its argv and stamp, the clock is
a fixed local time and the ledger sits under pytest's temp state folder. No
real session is started and nothing outside `tmp_path` is written.
"""

import json
import os
from datetime import datetime, timedelta

import pytest

from dark_army_daemon import daemon_board
from dark_army_daemon import dispatch
from dark_army_daemon import enrollment
from dark_army_daemon import maintenance
from dark_army_daemon import origin
from dark_army_daemon import paths
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from dark_army_menubar import dev_build

NIGHT = datetime(2026, 12, 7, 3, 30)
LATER = NIGHT + timedelta(days=1)
PORT = 51000
PID = 4343


@pytest.fixture
def env(tmp_path, monkeypatch):
    checkout = tmp_path / "dark-army"
    checkout.mkdir()
    canonical = dispatch.normalise_root(str(checkout))
    monkeypatch.setattr(paths, "MAINTENANCE_PATH", tmp_path / "maintenance.json")
    monkeypatch.setattr(dev_build, "find_repo_root", lambda: checkout)
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: {canonical})
    monkeypatch.setattr(enrollment, "enrolled_label",
                        lambda cwd: "dark-army")
    monkeypatch.setattr(dispatch, "resolve_executable",
                        lambda tool: f"/usr/local/bin/{tool}")
    opened = []

    async def local(root, argv, name, *, stamp="", **_kw):
        opened.append({"root": root, "argv": list(argv), "name": name,
                       "stamp": stamp,
                       "ledger": json.loads(
                           (tmp_path / "maintenance.json").read_text())
                       if (tmp_path / "maintenance.json").exists() else None})
        return True, "terminal", 4242

    monkeypatch.setattr(dispatch, "spawn_local", local)
    return {"checkout": canonical, "opened": opened, "tmp": tmp_path}


def _daemon(env, *, enabled=True, now=NIGHT, dispatch_on=True):
    d = BobDaemon(sessions_path=env["tmp"] / "sessions.json")
    d.board_dispatch_enabled = dispatch_on
    d.maintenance_enabled = enabled
    d._maintenance_now = lambda: now
    d._maintenance_reading = (5.0, NIGHT.timestamp() + 3600)
    d._running = True
    store = BoardStore(env["tmp"] / "board.db")
    store.connect()
    d._board = store
    d._store = store
    return d


@pytest.fixture
def daemon(env):
    d = _daemon(env)
    try:
        yield d
    finally:
        d._store.close()


# ── the clock ──────────────────────────────────────────────────────────


def test_constructing_a_daemon_starts_no_scheduler_and_is_off(env):
    d = BobDaemon(sessions_path=env["tmp"] / "sessions.json")
    assert d._maintenance_task is None
    assert d.maintenance_enabled is False
    assert d.maintenance_chores == {"docs": True, "sweep": True,
                                    "crew": False, "full_tests": False}


@pytest.mark.asyncio
async def test_a_due_chore_spawns_once_across_two_ticks(daemon, env):
    assert await daemon._maintenance_tick() == "docs"
    assert await daemon._maintenance_tick() == ""   # sweep: cooldown, docs: ran
    docs = [o for o in env["opened"] if "docs" in o["name"] or True]
    assert sum(1 for o in env["opened"]
               if origin.parse(o["stamp"]).get("stage") == "docs") == 1
    assert len(docs) >= 1


@pytest.mark.asyncio
async def test_a_restart_does_not_run_it_again_the_same_day(daemon, env):
    assert await daemon._maintenance_tick() == "docs"
    fresh = _daemon(env)
    try:
        assert fresh._maintenance_runs["runs"][0]["chore"] == "docs"
        env["opened"].clear()
        # Even with the cooldown out of the way, docs has its day written.
        assert await fresh._maintenance_tick() == "sweep"
        assert [origin.parse(o["stamp"])["stage"] for o in env["opened"]] == [
            "sweep"]
        env["opened"].clear()
        assert await fresh._maintenance_tick() == ""
        assert env["opened"] == []
    finally:
        fresh._store.close()


@pytest.mark.asyncio
async def test_the_next_day_runs_again(daemon, env):
    assert await daemon._maintenance_tick() == "docs"
    daemon._pty.get = lambda handle: None
    daemon._maintenance_now = lambda: LATER
    daemon._maintenance_attempt = 0.0
    daemon._adhoc_launches.clear()      # a day later the bind window is long over
    assert await daemon._maintenance_tick() == "docs"


@pytest.mark.asyncio
async def test_dispatch_off_spawns_nothing(env):
    d = _daemon(env, dispatch_on=False)
    try:
        assert await d._maintenance_tick() == ""
        assert env["opened"] == []
        ok, detail = await d.start_maintenance("docs")
        assert not ok and "not allowed to start sessions" in detail
        assert d._maintenance_runs["runs"] == []
    finally:
        d._store.close()


@pytest.mark.asyncio
async def test_the_master_switch_off_spawns_nothing(env):
    d = _daemon(env, enabled=False)
    try:
        assert await d._maintenance_tick() == ""
        assert env["opened"] == []
    finally:
        d._store.close()


@pytest.mark.asyncio
async def test_over_the_share_or_outside_the_window_spawns_nothing(daemon, env):
    daemon._maintenance_reading = (80.0, NIGHT.timestamp() + 3600)
    assert await daemon._maintenance_tick() == ""
    daemon._maintenance_reading = (5.0, NIGHT.timestamp() + 3600)
    daemon._maintenance_now = lambda: datetime(2026, 12, 7, 12, 0)
    assert await daemon._maintenance_tick() == ""
    assert env["opened"] == []


@pytest.mark.asyncio
async def test_a_chore_switched_off_is_skipped(daemon, env):
    daemon.maintenance_chores = {"docs": False, "sweep": True}
    assert await daemon._maintenance_tick() == "sweep"


# ── the spawn ──────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_stamp_the_argv_and_the_folder(daemon, env):
    assert await daemon._maintenance_tick() == "docs"
    (call,) = env["opened"]
    run = daemon._maintenance_runs["runs"][0]
    assert call["stamp"] == origin.stamp("maintenance", run["id"], "docs")
    assert origin.parse(call["stamp"])["by"] == "maintenance"
    assert call["root"] == env["checkout"]
    assert call["name"] == maintenance.pty_name(run["id"])
    docs = maintenance.chore_by_id("docs")
    argv = call["argv"]
    assert argv[-1] == docs.opening_prompt
    assert argv.index("--agent") > argv.index("--allowed-tools")
    rules = list(docs.allowed_tools(env["checkout"]))
    start = argv.index("--allowed-tools") + 1
    assert argv[start:start + len(rules)] == rules
    assert "Read" not in argv
    assert argv[argv.index("--name") + 1] == "Maintenance: Docs check"
    # Runs on Main, with Remote Control on like every Claude session.
    assert argv[1] == "--remote-control="
    assert argv.count("--remote-control=") == 1
    assert origin.sentence("maintenance") == (
        "Dark Army opened this terminal for scheduled maintenance")


@pytest.mark.asyncio
async def test_the_day_is_written_before_the_spawn(daemon, env):
    assert await daemon._maintenance_tick() == "docs"
    seen = env["opened"][0]["ledger"]
    assert seen is not None
    assert [(r["chore"], r["state"]) for r in seen["runs"]] == [
        ("docs", "starting")]
    final = json.loads((env["tmp"] / "maintenance.json").read_text())
    assert [r["state"] for r in final["runs"]] == ["started"]
    assert (os.stat(env["tmp"] / "maintenance.json").st_mode & 0o777) == 0o600


@pytest.mark.asyncio
async def test_the_run_blocks_a_card_start_in_the_same_project(daemon, env):
    assert await daemon._maintenance_tick() == "docs"
    assert len(daemon._adhoc_launches) == 1
    entry = next(iter(daemon._adhoc_launches.values()))
    assert entry["project"] == "dark-army" and entry["root"] == env["checkout"]
    in_flight = daemon._launch_inflight([])
    assert [c["project"] for c in in_flight] == ["dark-army"]
    card = {"id": "c1", "title": "t", "column_name": "backlog",
            "tool": "claude", "project": "dark-army", "root": env["checkout"],
            "prompt": "do it"}
    ok, detail = dispatch.guard(card, roots=[env["checkout"]],
                                in_flight=in_flight, now=1e12)
    assert not ok and dispatch.is_transient(detail)


@pytest.mark.asyncio
async def test_a_transient_refusal_retries_and_a_lasting_one_does_not(
        daemon, env, monkeypatch):
    async def busy(root, argv, name, *, stamp="", **_kw):
        return False, dispatch.MACHINE_BUSY_REFUSAL, None

    monkeypatch.setattr(dispatch, "spawn_local", busy)
    assert await daemon._maintenance_tick() == ""
    assert daemon._maintenance_runs["runs"] == []      # the mark was removed
    monkeypatch.setattr(dispatch, "spawn_local", _recording(env))
    assert await daemon._maintenance_tick() == "docs"   # retried the same night
    daemon._adhoc_launches.clear()

    async def gone(root, argv, name, *, stamp="", **_kw):
        return False, "that project folder is not there any more", None

    monkeypatch.setattr(dispatch, "spawn_local", gone)
    daemon._maintenance_attempt = 0.0
    daemon._adhoc_launches.clear()
    assert await daemon._maintenance_tick() == ""       # sweep, lasting failure
    sweep = maintenance.last_run(daemon._maintenance_runs, "sweep")
    assert sweep["state"] == "failed"
    assert sweep["line"] == "that project folder is not there any more"
    monkeypatch.setattr(dispatch, "spawn_local", _recording(env))
    daemon._maintenance_attempt = 0.0
    daemon._adhoc_launches.clear()
    assert await daemon._maintenance_tick() == ""       # the mark stays
    section = daemon.maintenance_snapshot()
    line = next(c["line"] for c in section["chores"] if c["id"] == "sweep")
    assert "not there any more" in line


def _recording(env):
    async def local(root, argv, name, *, stamp="", **_kw):
        env["opened"].append({"root": root, "argv": list(argv), "name": name,
                              "stamp": stamp, "ledger": None})
        return True, "terminal", 4242
    return local


@pytest.mark.asyncio
async def test_an_open_terminal_from_yesterday_holds_tonights_run(daemon, env):
    assert await daemon._maintenance_tick() == "docs"
    daemon._maintenance_now = lambda: LATER
    daemon._maintenance_attempt = 0.0
    daemon._adhoc_launches.clear()

    class Alive:
        exited = False

    handle = "pty-1"
    run = daemon._maintenance_runs["runs"][0]
    daemon._maintenance_runs = maintenance.with_run(
        daemon._maintenance_runs, {**run, "handle": handle})
    daemon._pty.get = lambda h: Alive() if h == handle else None
    assert await daemon._maintenance_tick() == "sweep"   # docs waits
    holds = daemon._maintenance_holds(LATER, daemon._maintenance_reading)
    assert holds["docs"] == maintenance.TERMINAL_OPEN_HOLD
    Alive.exited = True
    daemon._maintenance_attempt = 0.0
    daemon._adhoc_launches.clear()
    assert await daemon._maintenance_tick() == "docs"


@pytest.mark.asyncio
async def test_one_start_per_tick(daemon, env):
    assert await daemon._maintenance_tick() == "docs"
    assert len(env["opened"]) == 1


@pytest.mark.asyncio
async def test_a_terminal_host_that_is_down_starts_nothing_and_marks_nothing(
        daemon, env, monkeypatch):
    monkeypatch.setattr(type(daemon._pty), "connected",
                        property(lambda self: False))
    ok, detail = await daemon.start_maintenance("docs")
    assert not ok and "terminal host" in detail
    assert daemon._maintenance_runs["runs"] == [] and env["opened"] == []


# ── the section ────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_snapshot_carries_no_slash_handle_or_run_id(daemon, env):
    assert await daemon._maintenance_tick() == "docs"
    run = daemon._maintenance_runs["runs"][0]
    daemon._maintenance_runs = maintenance.with_run(
        daemon._maintenance_runs, {**run, "handle": "pty-99"})
    section = daemon.maintenance_snapshot()
    assert section["available"] is True and section["enabled"] is True
    blob = json.dumps(section)
    assert "/" not in blob and "pty-99" not in blob and run["id"] not in blob
    docs = next(c for c in section["chores"] if c["id"] == "docs")
    assert docs["line"].startswith("Last ran 2026-12-07 at ")


@pytest.mark.asyncio
async def test_the_surfaces_are_woken_when_a_line_changes_and_not_on_the_clock(
        daemon, env):
    woke = []
    daemon._notify_board = lambda: woke.append(1)
    daemon._maintenance_notify()
    first = len(woke)
    daemon._maintenance_notify()
    daemon._maintenance_now = lambda: NIGHT + timedelta(minutes=5)
    daemon._maintenance_notify()
    assert len(woke) == first == 1
    daemon.maintenance_enabled = False
    daemon._maintenance_notify()
    assert len(woke) == 2


# ── the card rung ──────────────────────────────────────────────────────


async def _card_session(daemon, env, *, stamp, cwd=None, sid="s1"):
    from dark_army_daemon import channel_server as cs
    cwd = cwd or env["checkout"]
    daemon._handle_channel_message({
        "type": "channel_attach", "port": PORT, "pid": PID, "cwd": cwd,
        "session_id": "", "is_channel": True, "secret": "",
        "host": cs.HOST_CLAUDE})
    daemon._session_states[sid] = {"pid": PID, "last_event": 0,
                                   "origin": stamp, "cwd": cwd}
    daemon._agents_snapshot_cache = {"waiting": [{
        "session_id": sid, "cwd": cwd, "project": "dark-army"}]}
    daemon._known_project_roots = lambda: {env["checkout"]}
    daemon._board_projects = lambda: [{"name": "dark-army",
                                       "root": env["checkout"]}]


def _ask(daemon, **fields):
    return daemon._handle_board_card_request({
        "type": "board_card_request", "port": PORT, "title": "A finding",
        "summary": "s", "notes": "From report: x", **fields})


@pytest.mark.asyncio
async def test_a_maintenance_session_files_one_prep_card_a_day(daemon, env):
    await _card_session(daemon, env,
                        stamp=origin.stamp("maintenance", "ab12cd34", "docs"))
    first = await _ask(daemon)
    assert first["ok"] is True and first["column"] == "prep"
    second = await _ask(daemon, title="Another")
    assert second == {"ok": False,
                      "detail": maintenance.MAINTENANCE_CARD_CAP_REFUSAL}
    cards = daemon._store.cards()
    assert [c["column_name"] for c in cards] == ["prep"]
    assert daemon._maintenance_runs["cards"] == {"docs": "2026-12-07"}
    saved = json.loads((env["tmp"] / "maintenance.json").read_text())
    assert saved["cards"] == {"docs": "2026-12-07"}
    # The next day it may file again.
    daemon._maintenance_now = lambda: LATER
    assert (await _ask(daemon, title="Tomorrow"))["ok"] is True


@pytest.mark.asyncio
async def test_a_plan_or_a_goal_from_a_maintenance_session_creates_nothing(
        daemon, env):
    await _card_session(daemon, env,
                        stamp=origin.stamp("maintenance", "ab12cd34", "sweep"))
    plan = os.path.join(env["checkout"], "plans", "x.md")
    os.makedirs(os.path.dirname(plan))
    with open(plan, "w") as handle:
        handle.write("# Plan\n")
    refused = await _ask(daemon, plan="plans/x.md")
    assert refused == {"ok": False,
                       "detail": maintenance.MAINTENANCE_PREP_ONLY_REFUSAL}
    goal = await _ask(daemon, kind="goal")
    assert goal["ok"] is False
    assert goal["detail"] == maintenance.MAINTENANCE_PREP_ONLY_REFUSAL
    assert daemon._store.cards() == []
    assert daemon._maintenance_runs["cards"] == {}
    # A refused plan did not use the day's one card.
    assert (await _ask(daemon))["ok"] is True


@pytest.mark.asyncio
async def test_a_failed_create_gives_the_days_card_back(daemon, env):
    await _card_session(daemon, env,
                        stamp=origin.stamp("maintenance", "ab12cd34", "docs"))
    real = daemon.create_card

    async def refuse(fields, **kw):
        return None, "the board said no"

    daemon.create_card = refuse
    assert (await _ask(daemon))["ok"] is False
    assert daemon._maintenance_runs["cards"] == {}
    daemon.create_card = real
    assert (await _ask(daemon))["ok"] is True


@pytest.mark.asyncio
async def test_a_forged_stamp_for_an_unknown_chore_only_restricts_the_forger(
        daemon, env):
    await _card_session(daemon, env,
                        stamp=origin.stamp("maintenance", "ab12cd34", "nope"))
    refused = await _ask(daemon)
    assert refused["ok"] is False and "chore" in refused["detail"]
    assert daemon._store.cards() == []


@pytest.mark.asyncio
async def test_a_session_with_no_stamp_is_unaffected(daemon, env):
    await _card_session(daemon, env, stamp="")
    assert (await _ask(daemon))["ok"] is True
    assert (await _ask(daemon, title="second"))["ok"] is True
    assert len(daemon._store.cards()) == 2
    assert daemon._maintenance_runs["cards"] == {}


@pytest.mark.asyncio
async def test_another_origin_is_unaffected_too(daemon, env):
    await _card_session(daemon, env, stamp=origin.stamp("mission"))
    assert (await _ask(daemon))["ok"] is True
    assert (await _ask(daemon, title="second"))["ok"] is True


# ── the menu-bar app's side: preferences, setters and the tables ───────


def _app(monkeypatch, settings=None):
    from types import SimpleNamespace
    from dark_army_menubar import app as A

    saved = []
    woke = []
    monkeypatch.setattr(A, "save_preferences",
                        lambda updates: saved.append(dict(updates)))
    instance = object.__new__(A.BobCompanionApp)
    instance._settings = dict(settings or {})
    instance._loop = None
    instance._daemon = SimpleNamespace(
        maintenance_enabled=False, maintenance_hour=3,
        maintenance_chores={"docs": True, "sweep": True},
        _maintenance_notify=lambda: woke.append(1))
    return instance, saved, woke


def test_the_defaults_are_off_and_not_in_the_first_run_set():
    from dark_army_menubar import first_run, preferences
    assert preferences.DEFAULTS["maintenance_enabled"] is False
    assert preferences.DEFAULTS["maintenance_hour"] == 3
    assert preferences.DEFAULTS["maintenance_docs"] is True
    assert preferences.DEFAULTS["maintenance_sweep"] is True
    assert preferences.DEFAULTS["maintenance_crew"] is False
    assert preferences.DEFAULTS["maintenance_full_tests"] is False
    # An older preferences file names no such key: the chore stays off.
    assert maintenance.prefs(True, 3, {"docs": True})["chores"][
        "full_tests"] is False
    assert not any("maintenance" in key
                   for key in first_run.FIRST_RUN_PREFERENCES)


def test_the_master_setter_stores_and_feeds_the_daemon(monkeypatch):
    app, saved, _ = _app(monkeypatch)
    app._set_maintenance(True)
    assert saved == [{"maintenance_enabled": True}]
    assert app._daemon.maintenance_enabled is True
    app._set_maintenance(False)
    assert app._daemon.maintenance_enabled is False


def test_a_chore_setter_replaces_the_dict_whole_and_ignores_a_stranger(
        monkeypatch):
    app, saved, _ = _app(monkeypatch)
    before = app._daemon.maintenance_chores
    app._set_maintenance_chore("sweep", False)
    assert saved == [{"maintenance_sweep": False}]
    assert app._daemon.maintenance_chores == {"docs": True, "sweep": False,
                                              "crew": False,
                                              "full_tests": False}
    assert app._daemon.maintenance_chores is not before
    assert before == {"docs": True, "sweep": True}      # never mutated
    app._set_maintenance_chore("../../etc", True)
    assert saved == [{"maintenance_sweep": False}]


def test_the_hour_setter_clamps_and_is_a_panel_verb_only(monkeypatch):
    from dark_army_menubar.app import BobCompanionApp
    app, saved, _ = _app(monkeypatch)
    app._set_maintenance_hour(5)
    assert app._daemon.maintenance_hour == 5
    app._set_maintenance_hour("garbage")
    assert app._daemon.maintenance_hour == maintenance.DEFAULT_HOUR
    assert saved[0] == {"maintenance_hour": 5}
    assert "set_maintenance_hour" in BobCompanionApp.PANEL_ACTIONS
    assert "maintenance_hour" not in BobCompanionApp.PREFERENCE_REQUESTS


def test_a_phones_chore_request_goes_through_the_same_setter(monkeypatch):
    from dark_army_menubar.app import BobCompanionApp
    app, saved, _ = _app(monkeypatch)
    BobCompanionApp.PREFERENCE_REQUESTS["maintenance_chore"](
        app, {"chore": "docs", "enabled": False})
    assert saved == [{"maintenance_docs": False}]
    assert app._daemon.maintenance_chores["docs"] is False
    BobCompanionApp.PREFERENCE_REQUESTS["maintenance_chore"](app, "junk")
    assert len(saved) == 1


def test_a_setter_wakes_the_surfaces_over_the_loop_when_there_is_one(
        monkeypatch):
    app, _, woke = _app(monkeypatch)
    hops = []

    class Loop:
        def call_soon_threadsafe(self, fn):
            hops.append(fn)

    app._loop = Loop()
    app._set_maintenance(True)
    assert len(hops) == 1
    hops[0]()
    assert woke == [1]


def test_request_preference_hands_the_two_keys_to_an_observer():
    d = BobDaemon.__new__(BobDaemon)
    seen = []
    d._observers_implementing = lambda name: True
    d._notify_observers = lambda name, *args: seen.append((name, args))
    assert d.request_preference("maintenance", True)[0] is True
    assert d.request_preference(
        "maintenance_chore", {"chore": "docs", "enabled": False})[0] is True
    assert [s[1][0] for s in seen] == ["maintenance", "maintenance_chore"]
    assert d.request_preference("maintenance_hour", 4)[0] is False


# ── bound 7 holds on the attach route too ──────────────────────────────


def _write_plan(env, rel):
    path = os.path.join(env["checkout"], rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write("# Plan\n")
    return path


@pytest.mark.asyncio
async def test_a_maintenance_session_cannot_attach_a_plan_and_leave_prep(
        daemon, env):
    await _card_session(daemon, env,
                        stamp=origin.stamp("maintenance", "ab12cd34", "docs"))
    assert (await _ask(daemon))["ok"] is True
    _write_plan(env, "scout/2026-12-07-maintenance-docs/plan.md")
    reply = await daemon._handle_board_attach_request({
        "type": "board_attach_request", "port": PORT,
        "path": "scout/2026-12-07-maintenance-docs/plan.md"})
    assert reply == {"ok": False,
                     "detail": maintenance.MAINTENANCE_PREP_ONLY_REFUSAL}
    (card,) = daemon._store.cards()
    assert card["column_name"] == "prep" and not card["plan_path"]
    # The verb itself refuses too, so no second route can skip it.
    again, detail = await daemon.attach_plan_by_session("s1", "plans/x.md")
    assert again is None and detail == maintenance.MAINTENANCE_PREP_ONLY_REFUSAL


@pytest.mark.asyncio
async def test_an_unstamped_sessions_attach_is_unaffected(daemon, env):
    await _card_session(daemon, env, stamp="")
    assert (await _ask(daemon))["ok"] is True
    _write_plan(env, "plans/work.md")
    reply = await daemon._handle_board_attach_request({
        "type": "board_attach_request", "port": PORT, "path": "plans/work.md"})
    assert reply["ok"] is True, reply
    (card,) = daemon._store.cards()
    assert card["column_name"] == "backlog"


# ── the argv carries the deny list, and Lead Agents' does not ─────


@pytest.mark.asyncio
async def test_the_argv_denies_what_the_project_allow_list_would_let_through(
        daemon, env):
    root = env["checkout"]
    os.makedirs(os.path.join(root, ".claude"))
    with open(os.path.join(root, ".claude", "settings.json"), "w") as handle:
        json.dump({"permissions": {"allow": [
            "Bash(git commit:*)", "Bash(.venv/bin/pytest:*)",
            "Bash(some new wrapper:*)", "mcp__dark-army"]}}, handle)
    assert await daemon._maintenance_tick() == "docs"
    argv = env["opened"][0]["argv"]
    start = argv.index("--disallowed-tools") + 1
    denied = argv[start:argv.index("--agent")]
    assert argv.index("--allowed-tools") < argv.index("--disallowed-tools") \
        < argv.index("--agent")
    for rule in ("Bash(git commit:*)", "Bash(.venv/bin/pytest:*)",
                 "Bash(some new wrapper:*)",
                 "mcp__dark-army__dark_army_attach_plan",
                 "mcp__bob__bob_attach_plan"):
        assert rule in denied, rule
    assert "mcp__dark-army__dark_army_add_card" not in denied
    assert argv[-1] == maintenance.chore_by_id("docs").opening_prompt


def test_mission_controls_argv_is_unchanged_by_the_deny_parameter():
    base = dispatch.mission_argv("/x/claude", "{}", ["Grep"], "a", "p")
    assert "--disallowed-tools" not in base
    assert base == dispatch.mission_argv("/x/claude", "{}", ["Grep"], "a", "p",
                                         disallowed_tools=())
    denied = dispatch.mission_argv("/x/claude", "{}", ["Grep"], "a", "p",
                                   disallowed_tools=["Bash(git commit:*)"])
    assert denied[denied.index("--disallowed-tools") + 1] == "Bash(git commit:*)"
    assert denied[-1] == "p" and denied.index("--agent") > denied.index(
        "--disallowed-tools")


# ── the card's day follows the run, not the calendar ───────────────────


def test_a_card_filed_after_the_window_closes_counts_for_the_runs_own_day():
    ledger = maintenance.with_run(maintenance.empty_ledger(), {
        "id": "r1", "chore": "docs", "day": "2026-12-07", "state": "started"})
    after_close = datetime(2026, 12, 8, 9, 0)      # hour-23 window, 09:00 next day
    assert maintenance.card_day(ledger, "docs", after_close, 23) == "2026-12-07"
    ledger = maintenance.with_card(ledger, "docs",
                                   maintenance.card_day(ledger, "docs",
                                                        after_close, 23))
    # Tomorrow night's own window is a new day and may file.
    assert maintenance.card_allowed(
        ledger, "docs", maintenance.card_day(
            ledger, "docs", datetime(2026, 12, 8, 23, 30), 23))
    # No run at all: the calendar day.
    assert maintenance.card_day(maintenance.empty_ledger(), "docs",
                                after_close, 23) == "2026-12-08"


def test_a_lasting_refusal_naming_the_home_folder_is_redacted_in_the_line():
    home = os.path.expanduser("~")
    ledger = maintenance.with_run(maintenance.empty_ledger(), {
        "id": "r1", "chore": "docs", "day": "2026-12-07", "started_at": 1.0,
        "state": "failed", "line": f"cannot open {home}/Code/x"})
    said = maintenance.line(maintenance.chore_by_id("docs"), ledger, "")
    assert home not in said and "~" in said
    section = maintenance.snapshot(maintenance.prefs(True, 3, {}), ledger, {})
    assert home not in json.dumps(section) and "/" not in json.dumps(section)


@pytest.mark.asyncio
async def test_an_unenrolled_checkout_says_so_instead_of_ready(
        daemon, env, monkeypatch):
    """A lasting refusal before the spawn keeps the night's mark and its
    words: the line names why nothing ran, never "Ready" while every tick is
    refused, and the next tick does not try again."""
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: set())
    assert await daemon._maintenance_tick() == ""
    docs = maintenance.last_run(daemon._maintenance_runs, "docs")
    assert docs["state"] == "failed"
    from dark_army_daemon import daemon_maintenance
    assert docs["line"] == daemon_maintenance.MAINTENANCE_NOT_ENROLLED_REFUSAL
    section = daemon.maintenance_snapshot()
    line = next(c["line"] for c in section["chores"] if c["id"] == "docs")
    assert "not enrolled" in line and "Ready" not in line
    assert env["opened"] == []
    ok, detail = await daemon.start_maintenance("docs")
    assert not ok and detail.startswith("Done for tonight")
