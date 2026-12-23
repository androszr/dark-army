"""A project may run 6 or 8 agents at once, and places five and up wait while
the Mac is busy or the usage limits are near (`docs/speed-up.md`, *The same
hold on a lasting limit above four*).

The seams are `test_speed_up.py`'s: a real `BoardStore` on a temp file, the
load and usage readings stubbed, and `_decide_queue_dispatches` as the drain.
"""

import time
from types import SimpleNamespace

import pytest

from dark_army_daemon import board_queue, dispatch, speed_up
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from dark_army_daemon import daemon as daemon_mod

ROOT = dispatch.normalise_root("/tmp/alpha")
LASTING = "Queued — past 4 agents at once"


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    d.board_dispatch_enabled = True
    d.board_autostart_enabled = True
    d.board_load_ceiling = 0          # the fallback 50 % then applies
    d.events = []
    d.track_event = lambda event, props=None, **kw: d.events.append(
        (event, dict(props or {}))) or True
    _readings(d)
    try:
        yield d, store
    finally:
        store.close()


def _readings(d, cpu=10, ram=10, pct=10.0, near=False):
    d._fleet_load_meter = SimpleNamespace(
        reading={"cpu_pct": cpu, "ram_pct": ram, "processes": 3})
    d._goal_window_reading = lambda snapshot=None, share=None: (pct, None)
    d._scout_usage_holds = lambda card=None: (
        near and str((card or {}).get("tool") or "claude") == "claude")


def _card(store, title, **kw):
    fields = {"title": title, "project": "alpha", "root": "/tmp/alpha",
              "prompt": "go", "tool": "claude", "column_name": "backlog"}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    return card


def _queue(store, card):
    store.update(card["id"], {"queue_state": "queued",
                              "queued_at": time.time()})


def _run(d, store, card, sid):
    store.update(card["id"], {"link_state": "live", "session_id": sid,
                              "column_name": "in_progress",
                              "queue_state": ""})
    d._session_states[sid] = {"state": "working", "last_event": time.time()}


def _running(d, store, n, prefix="r"):
    for i in range(n):
        _run(d, store, _card(store, f"running {prefix}{i}"), f"{prefix}{i}")


def _held(d, store, card):
    return d._slot_refusal(store.get(card["id"]), store.cards())


# --- the dial --------------------------------------------------------------


@pytest.mark.parametrize("asked,want", [
    (6, 6), (8, 8), (5, 5), (7, 7), (50, 8), (0, 1)])
def test_the_clamp_keeps_up_to_eight_on_both_dials_and_at_startup(
        daemon, asked, want):
    d, _store = daemon
    d.set_board_parallel(asked)
    assert d.board_parallel_limit == want
    d.set_board_parallel_override(ROOT, asked)
    if asked == 0:
        assert ROOT not in d.board_parallel_overrides   # 0 clears the dial
    else:
        assert d.board_parallel_overrides[ROOT] == want
    d.set_board_parallel_overrides({ROOT: asked})
    assert d.board_parallel_overrides.get(ROOT) == (
        None if asked == 0 else want)


def test_the_default_is_still_one(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    assert d.board_parallel_limit == 1
    assert daemon_mod.BOARD_PARALLEL_MAX == 8
    assert board_queue.PARALLEL_CHOICES == (1, 2, 3, 4, 6, 8)


def test_every_snapshot_shape_publishes_the_choices(daemon, monkeypatch):
    d, store = daemon
    assert d._build_board_state()["parallel_choices"] == [1, 2, 3, 4, 6, 8]

    def boom(*_a, **_k):
        raise RuntimeError("unreadable")
    monkeypatch.setattr(store, "cards", boom)
    assert d._build_board_state()["parallel_choices"] == [1, 2, 3, 4, 6, 8]
    d._board = None
    assert d._build_board_state()["parallel_choices"] == [1, 2, 3, 4, 6, 8]


# --- filling eight places ---------------------------------------------------


def test_eight_picked_and_room_fills_eight_places_one_per_pass(daemon):
    d, store = daemon
    d.set_board_parallel(8)
    queued = [_card(store, f"q{i}") for i in range(9)]
    for card in queued:
        _queue(store, card)
        time.sleep(0.002)
    started = []
    for _ in range(12):
        d._decide_queue_dispatches(store.cards())
        picks = list(d._queue_candidates)
        assert len(picks) <= 1
        if not picks:
            break
        started.append(picks[0])
        _run(d, store, store.get(picks[0]), f"s{len(started)}")
    assert started == [c["id"] for c in queued[:8]]   # never a ninth


# --- the hold above four ----------------------------------------------------


BAD = {
    "load over the fallback ceiling": dict(cpu=60),
    "unknown load": dict(cpu=None, ram=None),
    "unknown usage": dict(pct=None),
    "usage near": dict(near=True),
}


@pytest.mark.parametrize("name", sorted(BAD))
def test_a_fifth_place_is_held_by_a_bad_reading(daemon, name):
    d, store = daemon
    d.set_board_parallel(8)
    _running(d, store, 4)
    waiting = _card(store, "fifth")
    assert _held(d, store, waiting) is False
    _readings(d, **BAD[name])
    assert _held(d, store, waiting) is True


@pytest.mark.parametrize("name", sorted(BAD))
def test_the_first_four_places_never_ask(daemon, name):
    d, store = daemon
    d.set_board_parallel(8)
    _running(d, store, 3)
    waiting = _card(store, "fourth")
    _readings(d, **BAD[name])
    assert _held(d, store, waiting) is False


def test_an_exception_reads_as_an_unknown_load(daemon):
    d, store = daemon
    d.set_board_parallel(8)
    _running(d, store, 4)
    waiting = _card(store, "fifth")

    def boom(*_a, **_k):
        raise RuntimeError("no reading")
    d._goal_window_reading = boom
    assert _held(d, store, waiting) is True
    assert d._lasting_place_hold(store.get(waiting["id"])).startswith(LASTING)


def test_a_codex_card_ignores_the_usage_tests_and_obeys_the_load(daemon):
    d, store = daemon
    d.set_board_parallel(8)
    _running(d, store, 4)
    waiting = _card(store, "codex", tool="codex")
    _readings(d, pct=None, near=True)
    assert _held(d, store, waiting) is False
    _readings(d, cpu=60, pct=None, near=True)
    assert _held(d, store, waiting) is True


def test_the_persons_own_ceiling_is_the_one_used_when_set(daemon):
    d, store = daemon
    d.set_board_parallel(8)
    d.board_load_ceiling = 90
    _running(d, store, 4)
    waiting = _card(store, "fifth")
    _readings(d, cpu=60)
    assert _held(d, store, waiting) is False


def test_the_held_card_says_why_on_the_board(daemon):
    d, store = daemon
    d.set_board_parallel(8)
    _running(d, store, 4)
    waiting = _card(store, "fifth")
    _queue(store, waiting)
    _readings(d, pct=None)
    drawn = d._decorate_card_for_snapshot(
        store.get(waiting["id"]), {}, running_by_project={"alpha": 4})
    assert drawn["queue_reason"].startswith(LASTING)
    assert "five-hour" in drawn["queue_reason"]


@pytest.mark.asyncio
async def test_the_held_card_says_why_on_a_press(daemon):
    d, store = daemon
    d.set_board_parallel(8)
    _running(d, store, 4)
    waiting = _card(store, "fifth")
    _readings(d, cpu=60)
    ok, detail = await d._enqueue_card(store.get(waiting["id"]), False)
    assert ok is False
    assert detail.startswith(LASTING)
    assert "load limit" in detail


def test_the_drain_skips_a_held_fifth(daemon):
    d, store = daemon
    d.set_board_parallel(8)
    _running(d, store, 4)
    waiting = _card(store, "fifth")
    _queue(store, waiting)
    _readings(d, near=True)
    d._decide_queue_dispatches(store.cards())
    assert d._queue_candidates == []
    _readings(d)
    d._decide_queue_dispatches(store.cards())
    assert d._queue_candidates == [waiting["id"]]


# --- the mix with a speed-up ------------------------------------------------


def _sped(d, runs):
    record = speed_up.new_record(ROOT, "alpha", {
        "minutes": 120, "runs": runs, "budget": "half",
        "persons_word": "go"}, time.time())
    d._speed_up = {ROOT: record}


def test_each_place_wears_the_hold_that_owns_it(daemon):
    d, store = daemon
    d.set_board_parallel(4)
    _sped(d, 6)
    _running(d, store, 4)
    waiting = _card(store, "next")
    card = store.get(waiting["id"])
    _readings(d, cpu=None, ram=None)
    assert d._extra_place_hold(card, 4).startswith("Queued — the speed-up")
    # The dial raised mid speed-up: the limit is 8, and place five is lasting.
    d.set_board_parallel(8)
    assert d._parallel_limit_for(ROOT) == 8
    assert d._extra_place_hold(card, 5).startswith(LASTING)
    # Lowered to two: the speed-up's hold from place three.
    d.set_board_parallel(2)
    assert d._parallel_limit_for(ROOT) == 6
    assert d._extra_place_hold(card, 2).startswith("Queued — the speed-up")
    assert d._extra_place_hold(card, 1) == ""


def test_the_lasting_sentence_has_both_tails():
    kw = dict(load=None, ceiling=50, usage_known=True, usage_near=False)
    assert speed_up.lasting_hold_reason(4, autostart=True, **kw).endswith(
        "Dark Army will start it when there is room")
    assert speed_up.lasting_hold_reason(4, autostart=False, **kw).endswith(
        "press Start when there is room")
    assert speed_up.lasting_hold_reason(
        4, load={"cpu_pct": 1, "ram_pct": 1}, ceiling=50, usage_known=True,
        usage_near=False, autostart=True) == ""


# --- what is counted --------------------------------------------------------


@pytest.mark.slow                       # a real press asks git about the folder
@pytest.mark.asyncio
@pytest.mark.parametrize("running,want", [
    (3, []), (4, [{"place": 5, "limit": 8}])])
async def test_a_start_in_place_five_is_counted(
        daemon, tmp_path, monkeypatch, running, want):
    d, store = daemon
    project = tmp_path / "proj"
    (project / "plans").mkdir(parents=True)
    monkeypatch.setattr(d, "_known_project_roots", lambda: {str(project)})
    monkeypatch.setattr(dispatch, "resolve_executable",
                        lambda tool: "/bin/claude")

    async def accept(root, argv, name, **_kw):
        return True, "bob", None
    monkeypatch.setattr(dispatch, "spawn_local", accept)
    d.set_board_parallel(8)
    for i in range(running):
        _run(d, store, _card(store, f"r{i}", root=str(project)), f"r{i}")
    plan = project / "plans" / "p.md"
    plan.write_text("# p\n\n- **Stages:** bc-implementer\n")
    card = _card(store, "new", root=str(project), column_name="prep")
    store.attach_plan(card["id"], str(plan), "")
    ok, detail = await d.dispatch_card(card["id"])
    assert ok, detail
    assert [p for e, p in d.events
            if e == "card_started_above_four"] == want
