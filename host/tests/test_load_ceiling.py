"""The load ceiling: Dark Army's own share of the Mac, and the gate that
holds further card starts while it is too high (`fleet_load.py`)."""

import time
from types import SimpleNamespace

import pytest

from dark_army_daemon import dispatch, fleet_load
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from dark_army_menubar.preferences import DEFAULTS


# --- pure ------------------------------------------------------------------


def test_clamp_ceiling():
    assert fleet_load.clamp_ceiling(50) == 50
    assert fleet_load.clamp_ceiling(0) == 0
    assert fleet_load.clamp_ceiling(-5) == 0
    assert fleet_load.clamp_ceiling(3) == fleet_load.CEILING_MIN
    assert fleet_load.clamp_ceiling(400) == fleet_load.CEILING_MAX
    assert fleet_load.clamp_ceiling("lots") == fleet_load.DEFAULT_CEILING
    assert fleet_load.clamp_ceiling(True) == fleet_load.DEFAULT_CEILING


def test_default_preference_is_fifty():
    assert DEFAULTS["board_load_ceiling"] == 50 == fleet_load.DEFAULT_CEILING


def test_tree_pids_walks_descendants_only():
    parent_of = {1: 0, 10: 1, 11: 10, 12: 11, 20: 1, 21: 20, 30: 1}
    assert fleet_load.tree_pids([10, 99], parent_of) == {10, 11, 12}
    assert fleet_load.tree_pids([], parent_of) == set()


def test_over_ceiling():
    assert fleet_load.over_ceiling({"cpu_pct": 50, "ram_pct": 1}, 50)
    assert fleet_load.over_ceiling({"cpu_pct": 1, "ram_pct": 60}, 50)
    assert not fleet_load.over_ceiling({"cpu_pct": 49, "ram_pct": 49}, 50)
    assert not fleet_load.over_ceiling({"cpu_pct": 99, "ram_pct": 99}, 0)
    assert not fleet_load.over_ceiling({"cpu_pct": None, "ram_pct": None}, 50)
    assert not fleet_load.over_ceiling(None, 50)


def test_load_reason_names_what_is_over():
    text = fleet_load.load_reason({"cpu_pct": 72, "ram_pct": 20}, 50, True)
    assert text.startswith("Queued — Dark Army will start it")
    assert "50%" in text and "72% of the processor" in text
    assert "memory" not in text
    off = fleet_load.load_reason({"cpu_pct": 10, "ram_pct": 55}, 50, False)
    assert off.startswith("Queued — press Start")
    assert "55% of the memory" in off


# --- the meter, with a stand-in psutil --------------------------------------


def test_rows_use_the_fair_measure_and_ram_pct_stays_resident_size(monkeypatch):
    mb = 1024 * 1024
    fake = _FakePsutil({900: (1, 0.0, 1.0, 100 * mb),
                        100: (1, 0.0, 10.0, 200 * mb)}, total=1000 * mb)
    monkeypatch.setattr(fleet_load, "psutil", fake)
    monkeypatch.setattr(fleet_load, "process_table", fake)
    monkeypatch.setattr(fleet_load.os, "getpid", lambda: 900)
    meter = fleet_load.FleetLoad(
        footprint=lambda pid: fake.procs[pid][3] // 2)
    reading = meter.read({"a": 100})
    rows = {r["session_id"]: r for r in meter.owners}
    assert rows["a"]["ram_mb"] == 100
    assert rows[fleet_load.OWN_ROW]["ram_mb"] == 50
    # The ceiling keeps its more careful count: 300 of 1000 MB.
    assert reading["ram_pct"] == 30


class _FakePsutil:
    def __init__(self, procs, cores=4, total=1000):
        # procs: {pid: (ppid, create_time, cpu_seconds, rss)}
        self.procs = procs
        self.cores = cores
        self.total = total

    def rows(self):
        """The stand-in for `process_table` too."""
        return {pid: SimpleNamespace(ppid=v[0])
                for pid, v in self.procs.items()}

    def Process(self, pid):
        if pid not in self.procs:
            raise ProcessLookupError(pid)
        ppid, created, cpu, rss = self.procs[pid]

        class _P:
            def oneshot(self_inner):
                class _C:
                    def __enter__(s):
                        return s

                    def __exit__(s, *a):
                        return False
                return _C()

            def cpu_times(self_inner):
                return SimpleNamespace(user=cpu, system=0.0)

            def create_time(self_inner):
                return created

            def memory_info(self_inner):
                return SimpleNamespace(rss=rss)
        return _P()

    def cpu_count(self):
        return self.cores

    def virtual_memory(self):
        return SimpleNamespace(total=self.total)


def test_meter_reads_cpu_share_of_the_whole_machine(monkeypatch):
    fake = _FakePsutil({100: (1, 0.0, 10.0, 200), 101: (100, 0.0, 5.0, 100),
                        500: (1, 0.0, 99.0, 400)})
    monkeypatch.setattr(fleet_load, "psutil", fake)
    monkeypatch.setattr(fleet_load, "process_table", fake)
    monkeypatch.setattr(fleet_load.os, "getpid", lambda: 999_999)
    clock = [1000.0]
    monkeypatch.setattr(fleet_load.time, "time", lambda: clock[0])
    meter = fleet_load.FleetLoad()
    first = meter.read({100})
    assert first["cpu_pct"] is None            # no delta yet, never a false 0
    assert first["ram_pct"] == 30              # (200 + 100) / 1000
    assert first["processes"] == 2             # pid 500 is not ours
    # 10 s later the tree used 20 more CPU-seconds on a 4-core Mac: 50%.
    clock[0] += 10.0
    fake.procs[100] = (1, 0.0, 25.0, 200)
    fake.procs[101] = (100, 0.0, 10.0, 100)
    assert meter.read({100})["cpu_pct"] == 50


def test_meter_splits_the_reading_by_session(monkeypatch):
    mb = 1024 * 1024
    # Dark Army (pid 900) hosts session b's tree under its own: b is still
    # its own row, and Dark Army keeps only what no session claims.
    fake = _FakePsutil({900: (1, 0.0, 1.0, 50 * mb),
                        100: (1, 0.0, 10.0, 200 * mb), 101: (100, 0.0, 5.0, 100 * mb),
                        200: (900, 0.0, 2.0, 400 * mb),
                        500: (1, 0.0, 99.0, 900 * mb)},
                       total=8000 * mb)
    monkeypatch.setattr(fleet_load, "psutil", fake)
    monkeypatch.setattr(fleet_load, "process_table", fake)
    monkeypatch.setattr(fleet_load.os, "getpid", lambda: 900)
    clock = [1000.0]
    monkeypatch.setattr(fleet_load.time, "time", lambda: clock[0])
    meter = fleet_load.FleetLoad()
    meter.read({"a": 100, "b": 200})
    first = {r["session_id"]: r for r in meter.owners}
    assert first["a"]["cpu_pct"] is None           # no delta yet
    assert first["a"]["ram_mb"] == 300 and first["a"]["processes"] == 2
    assert first["b"]["ram_mb"] == 400
    assert first[fleet_load.OWN_ROW]["ram_mb"] == 50
    assert "500" not in first and len(first) == 3  # not ours: no row
    clock[0] += 10.0
    fake.procs[100] = (1, 0.0, 30.0, 200 * mb)     # +20 s on a 4-core Mac: 50%
    fake.procs[200] = (900, 0.0, 6.0, 400 * mb)    # +4 s: 10%
    meter.read({"a": 100, "b": 200})
    assert [r["session_id"] for r in meter.owners] == ["a", "b", fleet_load.OWN_ROW]
    assert meter.owners[0]["cpu_pct"] == 50.0
    assert meter.owners[1]["cpu_pct"] == 10.0
    assert meter.owners[2]["cpu_pct"] == 0.0
    # The same busy time per core, as Activity Monitor counts it: 20 s of
    # a 10 s span is two cores, 200%; 4 s is 40%.
    assert meter.owners[0]["cpu_core_pct"] == 200.0
    assert meter.owners[1]["cpu_core_pct"] == 40.0
    assert first["a"]["cpu_core_pct"] is None      # no delta, never a false 0
    # A plain set of pids still reads the total and splits nothing.
    meter.read({100})
    assert meter.owners == []


def test_a_terminals_carrier_counts_as_dark_armys_own(monkeypatch):
    """A carrier's parent is launchd, so it is not in Dark Army's tree; the
    agent below it stays its own session's row."""
    mb = 1024 * 1024
    fake = _FakePsutil({900: (1, 0.0, 1.0, 50 * mb),
                        300: (1, 0.0, 1.0, 20 * mb),       # the carrier
                        100: (300, 0.0, 1.0, 200 * mb)},   # its agent
                       total=1000 * mb)
    monkeypatch.setattr(fleet_load, "psutil", fake)
    monkeypatch.setattr(fleet_load, "process_table", fake)
    monkeypatch.setattr(fleet_load.os, "getpid", lambda: 900)
    meter = fleet_load.FleetLoad(footprint=lambda pid: fake.procs[pid][3])
    reading = meter.read({"a": 100}, [300])
    rows = {r["session_id"]: r for r in meter.owners}
    assert rows["a"]["ram_mb"] == 200 and rows["a"]["processes"] == 1
    assert rows[fleet_load.OWN_ROW]["ram_mb"] == 70
    assert reading["processes"] == 3 and reading["ram_pct"] == 27


# --- the gate ---------------------------------------------------------------


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    try:
        yield d, store
    finally:
        store.close()


def _card(store, project, title, **kw):
    fields = {"title": title, "project": project, "root": f"/tmp/{project}",
              "prompt": "go", "tool": "claude", "column_name": "backlog"}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    return card


def _running(d, store, project, sid):
    card = _card(store, project, f"running in {project}")
    store.update(card["id"], {"link_state": "live", "session_id": sid,
                              "column_name": "in_progress"})
    d._session_states[sid] = {"state": "working", "last_event": time.time()}
    return card


def _reading(d, cpu, ram=1):
    d._fleet_load_meter = SimpleNamespace(
        reading={"cpu_pct": cpu, "ram_pct": ram, "processes": 3})


def _queue(store, card):
    store.update(card["id"], {"queue_state": "queued",
                              "queued_at": time.time()})


def test_over_the_ceiling_holds_another_projects_card(daemon):
    d, store = daemon
    d.board_autostart_enabled = True
    d.board_dispatch_enabled = True
    _running(d, store, "alpha", "s1")
    waiting = _card(store, "beta", "waiting")
    _reading(d, 80)
    assert d._slot_refusal(store.get(waiting["id"]), store.cards()) is True
    _queue(store, waiting)
    d._decide_queue_dispatches(store.cards())
    assert d._queue_candidates == []
    drawn = d._decorate_card_for_snapshot(
        store.get(waiting["id"]), {}, running_by_project={"alpha": 1})
    assert "50%" in drawn["queue_reason"] and "80%" in drawn["queue_reason"]


def test_under_the_ceiling_starts_one_card_then_settles(daemon):
    d, store = daemon
    d.board_autostart_enabled = True
    d.board_dispatch_enabled = True
    _running(d, store, "alpha", "s1")
    b = _card(store, "beta", "b")
    c = _card(store, "gamma", "c")
    _queue(store, b)
    _queue(store, c)
    _reading(d, 20)
    assert d._slot_refusal(store.get(b["id"]), store.cards()) is False
    d._decide_queue_dispatches(store.cards())
    assert len(d._queue_candidates) == 1       # one per pass under a ceiling
    d._decide_queue_dispatches(store.cards())
    assert d._queue_candidates == []           # waiting for a fresh reading
    d._load_last_pick = time.time() - fleet_load.SETTLE_SECONDS - 1
    d._decide_queue_dispatches(store.cards())
    assert len(d._queue_candidates) == 1


def test_the_first_card_always_starts(daemon):
    d, store = daemon
    d.board_autostart_enabled = True
    d.board_dispatch_enabled = True
    first = _card(store, "alpha", "first")
    _reading(d, 99, 99)
    assert d._slot_refusal(store.get(first["id"]), store.cards()) is False
    _queue(store, first)
    d._decide_queue_dispatches(store.cards())
    assert d._queue_candidates == [first["id"]]


def test_off_never_holds(daemon):
    d, store = daemon
    _running(d, store, "alpha", "s1")
    waiting = _card(store, "beta", "waiting")
    _reading(d, 99, 99)
    d.set_board_load_ceiling(0)
    assert d.board_load_ceiling == 0
    assert d._slot_refusal(store.get(waiting["id"]), store.cards()) is False


def test_an_unknown_reading_never_holds(daemon):
    d, store = daemon
    d.board_autostart_enabled = True
    d.board_dispatch_enabled = True
    _running(d, store, "alpha", "s1")
    b = _card(store, "beta", "b")
    c = _card(store, "gamma", "c")
    _queue(store, b)
    _queue(store, c)
    d._decide_queue_dispatches(store.cards())
    assert len(d._queue_candidates) == 2       # the old rule, unchanged


@pytest.mark.asyncio
async def test_a_press_over_the_ceiling_queues_with_the_reason(
        daemon, tmp_path, monkeypatch):
    d, store = daemon
    root = tmp_path / "beta"
    root.mkdir()
    _running(d, store, "alpha", "s1")
    waiting = _card(store, "beta", "waiting", root=str(root))
    opened: list = []
    monkeypatch.setattr(d, "_known_project_roots", lambda: {str(root)})
    monkeypatch.setattr(dispatch, "resolve_executable", lambda tool: "/bin/claude")

    async def accept(root, argv, name, **_kw):
        opened.append(name)
        return True, "bob", None

    monkeypatch.setattr(dispatch, "spawn_local", accept)
    _reading(d, 75)
    ok, detail = await d.dispatch_card(waiting["id"],
                                       allow_unplanned=True)
    assert ok is False and opened == [], detail
    assert store.get(waiting["id"])["queue_state"] == "queued"
    assert "75% of the processor" in detail


# --- the menu bar's setting -------------------------------------------------


def test_set_board_load_ceiling_is_a_panel_action_and_stores(monkeypatch):
    from dark_army_menubar import app as A
    assert "set_board_load_ceiling" in A.BobCompanionApp.PANEL_ACTIONS
    saved: list = []
    monkeypatch.setattr(A, "save_preferences",
                        lambda updates=None: saved.append(updates))
    applied: list = []
    instance = object.__new__(A.BobCompanionApp)
    instance._settings = {}
    instance._daemon = SimpleNamespace(
        set_board_load_ceiling=applied.append)
    instance._loop = None
    instance._set_board_load_ceiling(70)
    assert instance._settings["board_load_ceiling"] == 70
    assert saved == [{"board_load_ceiling": 70}]
    assert applied == [70]
    assert A._load_ceiling("junk") == 50
    assert A._load_ceiling(0) == 0


def test_set_suite_parallel_is_a_panel_action_and_stores_one_or_two(monkeypatch):
    from dark_army_menubar import app as A
    assert "set_suite_parallel" in A.BobCompanionApp.PANEL_ACTIONS
    saved: list = []
    monkeypatch.setattr(A, "save_preferences",
                        lambda updates=None: saved.append(updates))
    instance = object.__new__(A.BobCompanionApp)
    instance._settings = {}
    for asked, kept in ((1, 1), (2, 2), (3, 1)):
        A.BobCompanionApp.PANEL_ACTIONS["set_suite_parallel"](instance, asked)
        assert instance._settings["suite_parallel"] == kept
    assert saved == [{"suite_parallel": 1}, {"suite_parallel": 2}, {"suite_parallel": 1}]
