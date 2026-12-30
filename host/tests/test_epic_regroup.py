"""The daemon half of epics: triggers, debounce, schedule, fail-closed.

A real `BoardStore` on a temp file, `_run_epic_helper` monkeypatched (the one
seam), the clock injected. `docs/epics.md`.
"""

import json
from pathlib import Path

import pytest

from dark_army_daemon import daemon_board, dispatch
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon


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


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "proj"
    r.mkdir()
    return dispatch.normalise_root(str(r))


def _card(store, root, title, column="prep", **kw):
    fields = {"title": title, "project": "proj", "root": root,
              "column_name": column}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    return card


def _answer(*groups):
    return json.dumps({"epics": [
        {"epic": "new", "title": t, "cards": c} for t, c in groups]})


def _helper(monkeypatch, d, reply, calls=None):
    async def fake(prompt):
        if calls is not None:
            calls.append(prompt)
        return reply
    monkeypatch.setattr(d, "_run_epic_helper", fake)


async def _drain(d):
    task = d._epic_task
    if task is not None:
        await task


def _arrive(d, store, root, n=3, now=0.0):
    d._epic_live = True
    cards = [_card(store, root, f"card {i}") for i in range(n)]
    for c in cards:
        d._consider_epic_arrival(c)
    return cards


@pytest.mark.asyncio
async def test_arrivals_group_after_debounce(daemon, root, monkeypatch):
    d, store = daemon
    calls: list = []
    _helper(monkeypatch, d, _answer(("Login flow", ["C3", "C1", "C2"])), calls)
    cards = _arrive(d, store, root)
    await d._flush_epic_regroups(now=1000.0)
    assert d._epic_task is None, "inside the debounce nothing runs"
    await d._flush_epic_regroups(now=1000.0 + daemon_board.EPIC_DEBOUNCE_SECONDS + 1)
    await _drain(d)
    assert len(calls) == 1
    epics = store.epics(root)
    assert len(epics) == 1 and epics[0]["title"] == "Login flow"
    members = store.epic_members(epics[0]["id"])
    assert [m["id"] for m in members] == [cards[2]["id"], cards[0]["id"],
                                          cards[1]["id"]]
    status = d._epic_regroup_status()
    assert status["note"].startswith("grouped") and not status["running"]


@pytest.mark.asyncio
async def test_twenty_arrivals_are_one_helper_call(daemon, root, monkeypatch):
    d, store = daemon
    calls: list = []
    _helper(monkeypatch, d, _answer(("A", ["C1", "C2"])), calls)
    d._epic_live = True
    for i in range(20):
        c = _card(store, root, f"c{i}")
        d._consider_epic_arrival(c)
        await d._flush_epic_regroups(now=1000.0 + i)
    await d._flush_epic_regroups(now=1000.0 + 20 + daemon_board.EPIC_DEBOUNCE_SECONDS)
    await _drain(d)
    await d._flush_epic_regroups(now=5000.0)
    await _drain(d)
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_the_max_wait_caps_a_steady_trickle(daemon, root, monkeypatch):
    d, store = daemon
    calls: list = []
    _helper(monkeypatch, d, _answer(("A", ["C1", "C2"])), calls)
    d._epic_live = True
    now = 1000.0
    # A new card every 100 s keeps pushing the debounce out, until the cap.
    for i in range(8):
        d._consider_epic_arrival(_card(store, root, f"c{i}"))
        await d._flush_epic_regroups(now=now)
        await _drain(d)
        now += 100
    assert calls, "the cap forced a run inside ten minutes"


@pytest.mark.asyncio
async def test_the_first_reconcile_after_start_triggers_nothing(
        daemon, root, monkeypatch):
    d, store = daemon
    _helper(monkeypatch, d, _answer(("A", ["C1", "C2"])))
    for i in range(3):
        _card(store, root, f"old {i}")
    monkeypatch.setattr(d, "_known_project_roots", lambda: {root})
    cards = store.cards()
    d._epic_live = d._epic_ran_once
    d._epic_ran_once = True
    for c in cards:
        d._consider_epic_arrival(c)
    assert d._epic_arrivals == [] and len(d._epic_seen) == 3
    d._epic_live = d._epic_ran_once
    d._consider_epic_arrival(_card(store, root, "new one"))
    assert len(d._epic_arrivals) == 1


@pytest.mark.asyncio
async def test_scouts_goals_and_done_cards_are_not_arrivals(daemon, root):
    d, store = daemon
    d._epic_live = True
    d._consider_epic_arrival(_card(store, root, "scout", kind="scout"))
    d._consider_epic_arrival(_card(store, root, "done", column="done"))
    assert d._epic_arrivals == []


@pytest.mark.asyncio
async def test_the_schedule_fires_once_and_the_fingerprint_skips_a_second_call(
        daemon, root, monkeypatch):
    d, store = daemon
    calls: list = []
    _helper(monkeypatch, d, _answer(("A", ["C1", "C2"])), calls)
    for i in range(3):
        _card(store, root, f"c{i}")
    await d._flush_epic_regroups(now=1000.0)
    assert not calls, "a never-run ledger waits ten minutes after start"
    start = 1000.0 + daemon_board.EPIC_FIRST_PASS_SECONDS
    await d._flush_epic_regroups(now=start)
    await _drain(d)
    assert len(calls) == 1
    await d._flush_epic_regroups(now=start + 60)
    await _drain(d)
    assert len(calls) == 1, "once per twelve hours"
    later = start + daemon_board.EPIC_SCHEDULE_SECONDS + 1
    await d._flush_epic_regroups(now=later)
    await _drain(d)
    assert len(calls) == 1, "nothing changed, so no model call"
    _card(store, root, "another")
    await d._flush_epic_regroups(now=later + daemon_board.EPIC_SCHEDULE_SECONDS + 2)
    await _drain(d)
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_switch_off_stops_automatic_runs_but_the_press_still_runs(
        daemon, root, monkeypatch):
    d, store = daemon
    calls: list = []
    _helper(monkeypatch, d, _answer(("A", ["C1", "C2"])), calls)
    d.board_epics_enabled = False
    _arrive(d, store, root)
    await d._flush_epic_regroups(now=1000.0)
    await d._flush_epic_regroups(now=1000.0 + 10 ** 6)
    await _drain(d)
    assert calls == []
    assert await d.request_epic_regroup()
    await _drain(d)
    assert len(calls) == 1 and len(store.epics(root)) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("reply, words", [
    (None, "could not reach the helper model"),
    ("I think they all belong together", "not usable"),
    ('{"epics": []}', "not usable"),
])
async def test_a_dead_or_nonsense_helper_changes_nothing_and_says_so(
        daemon, root, monkeypatch, reply, words):
    d, store = daemon
    _helper(monkeypatch, d, reply)
    for i in range(3):
        _card(store, root, f"c{i}")
    before = [dict(c) for c in store.cards()]
    await d.request_epic_regroup()
    await _drain(d)
    assert [dict(c) for c in store.cards()] == before
    assert store.epics(root) == []
    assert words in d._epic_regroup_status()["note"]


@pytest.mark.asyncio
async def test_a_card_pinned_during_the_helper_run_stays_put(
        daemon, root, monkeypatch):
    d, store = daemon
    cards = [_card(store, root, f"c{i}") for i in range(3)]
    mine = store.create_epic(root, "proj", "Mine", "person")[0]

    async def slow(prompt):
        store.set_card_epic(cards[0]["id"], mine["id"])   # a person, mid-run
        return _answer(("Auto", ["C1", "C2", "C3"]))

    monkeypatch.setattr(d, "_run_epic_helper", slow)
    await d.request_epic_regroup()
    await _drain(d)
    assert store.get(cards[0]["id"])["epic_id"] == mine["id"]
    assert store.get(cards[1]["id"])["epic_id"] not in ("", mine["id"])


@pytest.mark.asyncio
async def test_a_dependency_is_ordered_after_what_it_waits_on(
        daemon, root, monkeypatch):
    d, store = daemon
    a = _card(store, root, "a")
    b = _card(store, root, "b")
    store.update(a["id"], {"blocked_by": b["id"]})
    _helper(monkeypatch, d, _answer(("Pair", ["C1", "C2"])))
    await d.request_epic_regroup()
    await _drain(d)
    epic = store.epics(root)[0]
    assert [m["id"] for m in store.epic_members(epic["id"])] == [b["id"], a["id"]]


@pytest.mark.asyncio
async def test_a_regroup_never_dispatches_anything(daemon, root, monkeypatch):
    d, store = daemon
    _helper(monkeypatch, d, _answer(("A", ["C1", "C2"])))

    def boom(*a, **k):
        raise AssertionError("a regroup must never launch")

    async def aboom(*a, **k):
        raise AssertionError("a regroup must never launch")

    monkeypatch.setattr(dispatch, "spawn_local", aboom)
    monkeypatch.setattr(d, "dispatch_card", aboom)
    monkeypatch.setattr(d, "start_cards", aboom)
    monkeypatch.setattr(d, "start_epic", aboom)
    monkeypatch.setattr(d, "_dispatch_card_locked", aboom)
    for i in range(3):
        _card(store, root, f"c{i}")
    before = {c["id"]: (c["column_name"], c["dispatch_error"])
              for c in store.cards()}
    await d.request_epic_regroup()
    await _drain(d)
    assert {c["id"]: (c["column_name"], c["dispatch_error"])
            for c in store.cards()} == before
    assert len(store.epics(root)) == 1


@pytest.mark.asyncio
async def test_the_snapshot_carries_epics_and_the_regroup_status(
        daemon, root, monkeypatch):
    d, store = daemon
    monkeypatch.setattr(d, "_claiming_session_ids", lambda: set())
    a, b = _card(store, root, "a"), _card(store, root, "b")
    store.create_epic(root, "proj", "Mine", "person", [a["id"], b["id"]])
    state = d._build_board_state()
    assert [e["title"] for e in state["epics"]] == ["Mine"]
    assert set(state["epics"][0]) == {"id", "root", "project", "title", "made_by"}
    assert set(state["epic_regroup"]) == {"running", "last_at", "note", "enabled"}
    by = {c["id"]: c for c in state["cards"]}
    assert by[a["id"]]["epic_id"] == state["epics"][0]["id"]
    assert by[a["id"]]["epic_rank"] == "1"
    # Hiding epics is a view: the flag goes out, the epics still do.
    assert state["show_epics"] is True
    d.board_show_epics = False
    hidden = d._build_board_state()
    assert hidden["show_epics"] is False
    assert hidden["epics"] == state["epics"]


@pytest.mark.asyncio
async def test_the_helper_runs_with_no_tools_in_a_scratch_folder_not_the_state_dir(
        daemon, monkeypatch):
    from dark_army_daemon import agents_poll, paths
    d, _ = daemon
    seen = {}

    class Proc:
        returncode = 0

        async def communicate(self):
            return b"{}", b""

    async def fake_exec(*argv, **kw):
        seen["argv"], seen["cwd"] = list(argv), kw["cwd"]
        return Proc()

    monkeypatch.setattr(agents_poll, "find_claude_binary", lambda: "/bin/claude")
    monkeypatch.setattr(daemon_board.asyncio, "create_subprocess_exec", fake_exec)
    assert await d._run_epic_helper("PROMPT") == "{}"
    assert seen["argv"][-2:] == ["--tools", ""]
    assert Path(seen["cwd"]) != Path(paths.STATE_DIR)
    assert not Path(seen["cwd"]).exists(), "the scratch folder is removed"


@pytest.mark.asyncio
async def test_the_real_reconcile_path_remembers_first_and_queues_after(
        daemon, root):
    d, store = daemon
    for i in range(3):
        _card(store, root, f"old {i}")
    d._reconcile_board({"running": []})
    assert d._epic_arrivals == [] and len(d._epic_seen) == 3
    _card(store, root, "new one")
    d._reconcile_board({"running": []})
    assert len(d._epic_arrivals) == 1


@pytest.mark.asyncio
async def test_an_unchanged_scheduled_skip_keeps_the_note_every_cycle(
        daemon, root, monkeypatch):
    d, store = daemon
    calls: list = []
    _helper(monkeypatch, d, _answer(("A", ["C1", "C2"])), calls)
    for i in range(3):
        _card(store, root, f"c{i}")
    await d._regroup_epics_for(root, "proj", scheduled=True)
    note = d._epic_regroup_status()["note"]
    fp = d._epic_state.get(root)["fingerprint"]
    assert note.startswith("grouped") and fp and len(calls) == 1
    for _ in range(3):
        await d._regroup_epics_for(root, "proj", scheduled=True)
        assert len(calls) == 1
        assert d._epic_state.get(root)["fingerprint"] == fp
        assert d._epic_regroup_status()["note"] == note


@pytest.mark.asyncio
async def test_switching_off_drops_runs_already_debounced_but_keeps_a_press(
        daemon, root, monkeypatch):
    d, store = daemon
    calls: list = []
    _helper(monkeypatch, d, _answer(("A", ["C1", "C2"])), calls)
    _arrive(d, store, root)
    await d._flush_epic_regroups(now=1000.0)
    assert d._epic_due
    d.board_epics_enabled = False
    await d._flush_epic_regroups(now=1000.0 + 10 ** 6)
    await _drain(d)
    assert calls == [] and d._epic_due == {}


@pytest.mark.asyncio
async def test_a_board_longer_than_one_window_is_shown_whole(
        daemon, root, monkeypatch):
    """The first sixty in board order once left most of a long Prep unseen:
    Backlog's grouped cards filled the window. Every eligible card now
    reaches the helper, the ungrouped ones first."""
    from dark_army_daemon import card_epics
    d, store = daemon
    calls: list = []
    _helper(monkeypatch, d, _answer(("A", ["C1", "C2"])), calls)
    backlog = [_card(store, root, f"backlog {i}", column="backlog")
               for i in range(card_epics.MAX_INPUT_CARDS)]
    store.create_epic(root, "proj", "Old", "person",
                      [c["id"] for c in backlog[:2]])
    prep = [_card(store, root, f"prep {i}") for i in range(30)]
    await d._regroup_epics_for(root, "proj", force=True)
    assert len(calls) == 2
    shown = "".join(calls)
    for c in prep:
        assert c["title"] in shown
    assert "prep 0" in calls[0], "ungrouped cards go in the first window"
    assert d._epic_regroup_status()["note"].startswith("grouped")


@pytest.mark.asyncio
async def test_an_unreached_helper_keeps_no_fingerprint(daemon, root, monkeypatch):
    d, store = daemon
    _helper(monkeypatch, d, None)
    for i in range(3):
        _card(store, root, f"c{i}")
    await d._regroup_epics_for(root, "proj", scheduled=True)
    assert d._epic_state.get(root)["fingerprint"] == ""
    assert d._epic_regroup_status()["note"].startswith("could not reach")


def test_windows_cover_every_card_loose_first_and_are_bounded():
    from dark_army_daemon import card_epics
    n = card_epics.MAX_INPUT_CARDS
    cards = ([{"id": f"g{i}", "epic_id": "e"} for i in range(n)]
             + [{"id": f"p{i}", "epic_pinned": "1"} for i in range(3)]
             + [{"id": f"l{i}"} for i in range(n + 5)])
    w = card_epics.windows(cards)
    flat = [i for chunk in w for i in chunk]
    assert sorted(flat) == sorted(c["id"] for c in cards)
    assert flat[:n + 5] == [f"l{i}" for i in range(n + 5)]
    assert all(len(chunk) <= n for chunk in w)
    huge = [{"id": f"x{i}"} for i in range(n * (card_epics.MAX_REGROUP_WINDOWS + 2))]
    assert len(card_epics.windows(huge)) == card_epics.MAX_REGROUP_WINDOWS
    assert card_epics.windows([]) == []
