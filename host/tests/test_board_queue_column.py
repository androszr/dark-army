# host/tests/test_board_queue_column.py
"""The Queue column's places: one order, the drain's own (`line_order`).

Seam: a `BoardStore` on a temp file behind the real daemon, with
`dispatch.spawn_local` stubbed. Nothing here touches the real board.
"""

import asyncio
import json
import re
import time
from pathlib import Path

import pytest

from dark_army_daemon import bearings, board, board_queue, dispatch, work_in_hand
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

from tests.test_board_queue import _hear, _make, _plan, _stub_spawn

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "proj"
    (folder / "plans").mkdir(parents=True)
    return folder


@pytest.fixture
def daemon(tmp_path, root, monkeypatch):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    d.board_dispatch_enabled = True
    d.board_autostart_enabled = True
    d.board_load_ceiling = 0
    d._agents_snapshot_cache = {"running": [], "waiting": [], "sleeping": [],
                                "finished": []}
    monkeypatch.setattr(d, "_scout_usage_holds", lambda card=None: False)
    monkeypatch.setattr(d, "_known_project_roots", lambda: {str(root)})
    try:
        yield d, store
    finally:
        store.close()


def _queued(store, root, title, at, *, project="bob", rank=None, kind="",
            blocked_by=(), **kw):
    fields = dict(title=title, root=str(root), project=project)
    if kind == "scout":
        fields.update(kind="scout", column_name="prep")
    fields.update(kw)
    card = _make(store, **fields)
    if blocked_by:
        card, detail = store.update(
            card["id"], {"blocked_by": ",".join(blocked_by)})
        assert card is not None, detail
    updates = {"queue_state": "queued", "queued_at": 1000.0 + at}
    card, detail = store.update(card["id"], updates)
    assert card is not None, detail
    if rank is not None:
        with store._lock:
            store._conn.execute("UPDATE cards SET queue_rank = ? WHERE id = ?",
                                (rank, card["id"]))
            store._conn.commit()
    return card["id"]


def _done_dep(store, root, title="old", **extra):
    card = _make(store, title=title, root=str(root))
    store.update(card["id"], {"column_name": "done", **extra})
    return card["id"]


def _open_dep(store, root, title="A"):
    return _make(store, title=title, root=str(root))["id"]


def _merge_pending_dep(store, root, title="M"):
    cid = _done_dep(store, root, title)
    with store._lock:
        store._conn.execute(
            "UPDATE cards SET worktree_branch = 'card/x', merge_state = '' "
            "WHERE id = ?", (cid,))
        store._conn.commit()
    return cid


def _frame(d):
    return d._build_board_state()


def _by_id(frame):
    return {c["id"]: c for c in frame["cards"]}


def _places(d, project="bob"):
    """The queued cards of one project as `(id, place, ready)` by place."""
    rows = [c for c in _frame(d)["cards"]
            if c.get("queue_state") == "queued" and c.get("project") == project]
    rows.sort(key=lambda c: c["queue_place"])
    return [(c["id"], c["queue_place"], c["queue_ready"]) for c in rows]


def _drain(d, store):
    """Take the drain's pick, mark it finished, repeat: the start order."""
    picks = []
    while True:
        got = d._queue_decision(store.cards())
        if not got:
            return picks
        picks.extend(got)
        for cid in got:
            store.update(cid, {"queue_state": "", "queued_at": None,
                               "column_name": "done"})


def _ready_by_place(d, *projects):
    """The published order of ready cards, project by project interleaved as
    one pass per place takes them."""
    lines = [[i for i, _p, ready in _places(d, p) if ready] for p in projects]
    out = []
    while any(lines):
        for line in lines:
            if line:
                out.append(line.pop(0))
    return out


def _board_mixed(store, root):
    return [_queued(store, root, "third", 3), _queued(store, root, "first", 1),
            _queued(store, root, "second", 2)]


def _board_hand_ranks(store, root):
    a = _queued(store, root, "a", 1)
    b = _queued(store, root, "b", 2, rank=0.5)
    c = _queued(store, root, "c", 3, rank=1.0001 + 1000)
    return [a, b, c]


def _board_waiting_first(store, root):
    dep = _open_dep(store, root)
    return [_queued(store, root, "w", 1, blocked_by=[dep]),
            _queued(store, root, "r1", 2), _queued(store, root, "r2", 3)]


def _board_waiting_middle(store, root):
    dep = _open_dep(store, root)
    return [_queued(store, root, "r1", 1),
            _queued(store, root, "w", 2, blocked_by=[dep]),
            _queued(store, root, "r2", 3)]


def _board_waiting_last(store, root):
    dep = _open_dep(store, root)
    return [_queued(store, root, "r1", 1),
            _queued(store, root, "w", 2, blocked_by=[dep])]


def _board_merge_pending(store, root):
    dep = _merge_pending_dep(store, root)
    return [_queued(store, root, "w", 1, blocked_by=[dep]),
            _queued(store, root, "r", 2)]


def _board_scout(store, root):
    return [_queued(store, root, "code", 1),
            _queued(store, root, "scout", 2, kind="scout")]


def _board_two_scouts(store, root):
    return [_queued(store, root, "code", 1),
            _queued(store, root, "s1", 2, kind="scout"),
            _queued(store, root, "s2", 3, kind="scout")]


def _board_two_projects(store, root):
    return [_queued(store, root, "a1", 1), _queued(store, root, "a2", 3),
            _queued(store, root, "b1", 2, project="other"),
            _queued(store, root, "b2", 4, project="other")]


BOARDS = {
    "mixed_times": (_board_mixed, False),
    "hand_ranks": (_board_hand_ranks, False),
    "waiting_first": (_board_waiting_first, False),
    "waiting_middle": (_board_waiting_middle, False),
    "waiting_last": (_board_waiting_last, False),
    "merge_pending": (_board_merge_pending, False),
    "scout_free": (_board_scout, False),
    "scout_held": (_board_scout, True),
    "two_scouts_held": (_board_two_scouts, True),
    "two_scouts_free": (_board_two_scouts, False),
    "two_projects": (_board_two_projects, False),
}


@pytest.mark.parametrize("name", sorted(BOARDS))
def test_emptying_the_queue_takes_the_published_places(
        daemon, root, monkeypatch, name):
    d, store = daemon
    build, scout_held = BOARDS[name]
    monkeypatch.setattr(d, "_scout_usage_holds",
                        lambda card=None: scout_held)
    build(store, root)
    projects = sorted({c["project"] for c in store.cards()
                       if c["queue_state"] == "queued"})
    expected = _ready_by_place(d, *projects)
    waiting = {i for p in projects for i, _n, ready in _places(d, p)
               if not ready}
    picks = _drain(d, store)
    assert picks == expected
    assert not set(picks) & waiting


def test_a_waiting_card_stands_above_every_ready_one(daemon, root):
    d, store = daemon
    w, r1, r2 = _board_waiting_first(store, root)
    assert _places(d) == [(r1, 1, True), (r2, 2, True), (w, 3, False)]
    assert _by_id(_frame(d))[w]["queue_wait"] == 'Waits for "A"'


def test_nothing_is_ready_when_every_card_waits(daemon, root):
    d, store = daemon
    dep = _open_dep(store, root)
    other = _open_dep(store, root, "B")
    w1 = _queued(store, root, "w1", 1, blocked_by=[dep, other])
    _queued(store, root, "w2", 2, blocked_by=[dep])
    assert d._queue_decision(store.cards()) == []
    assert not any(ready for _i, _n, ready in _places(d))
    assert _by_id(_frame(d))[w1]["queue_wait"] == 'Waits for "A" and 1 more'


def test_a_merge_pending_dependency_says_to_be_merged(daemon, root):
    d, store = daemon
    w, _r = _board_merge_pending(store, root)
    assert _by_id(_frame(d))[w]["queue_wait"] == 'Waits for "M" to be merged'


def test_a_held_scout_says_it_waits_for_usage(daemon, root, monkeypatch):
    d, store = daemon
    monkeypatch.setattr(d, "_scout_usage_holds", lambda card=None: True)
    code, scout = _board_scout(store, root)
    assert _places(d) == [(code, 1, True), (scout, 2, False)]
    assert (_by_id(_frame(d))[scout]["queue_wait"]
            == "Waits until usage is back under the limit")


def test_a_queued_scout_stays_stored_in_prep(daemon, root):
    d, store = daemon
    _code, scout = _board_scout(store, root)
    card = _by_id(_frame(d))[scout]
    assert card["column_name"] == "prep"
    assert card["queue_place"] == 1


def test_only_queued_cards_carry_a_place(daemon, root):
    d, store = daemon
    _queued(store, root, "q", 1)
    plain = _make(store, title="plain", root=str(root))
    card = _by_id(_frame(d))[plain["id"]]
    assert not {"queue_place", "queue_ready", "queue_wait"} & set(card)


@pytest.mark.parametrize("hold", ["full", "load", "merge", "speed_up", "off"])
def test_the_holds_change_when_and_never_who(daemon, root, monkeypatch, hold):
    d, store = daemon
    ids = _board_mixed(store, root)
    before = _places(d)
    assert [i for i, _n, _r in before] == [ids[1], ids[2], ids[0]]
    if hold == "full":
        running = _make(store, title="running", root=str(root))
        store.update(running["id"], {"link_state": "live", "session_id": "s1",
                                     "column_name": "in_progress"})
        _hear(d, "s1")
    elif hold == "load":
        monkeypatch.setattr(d, "_load_holds", lambda *a, **k: True)
    elif hold == "merge":
        monkeypatch.setattr(d, "_auto_start_hold", lambda *a, **k: "paused")
    elif hold == "speed_up":
        monkeypatch.setattr(d, "_speed_up_hold_for", lambda *a, **k: "held")
    else:
        d.board_autostart_enabled = False
    assert _places(d) == before


def test_a_dependency_in_an_old_done_card_outside_the_frame_does_not_hold(
        daemon, root):
    d, store = daemon
    dep = _done_dep(store, root)
    with store._lock:
        store._conn.execute(
            "UPDATE cards SET done_at = 1, closed_by = '' WHERE id = ?", (dep,))
        store._conn.commit()
    w = _queued(store, root, "w", 1, blocked_by=[dep])
    frame = _frame(d)
    assert dep not in _by_id(frame)
    assert _by_id(frame)[w]["queue_ready"] is True


@pytest.mark.asyncio
async def test_a_move_changes_the_published_places(daemon, root):
    d, store = daemon
    a, b, c = (_queued(store, root, t, n) for n, t in enumerate("abc", 1))
    order = lambda: [i for i, _n, _r in _places(d)]
    assert order() == [a, b, c]
    # Sooner: before the ready card one place ahead.
    ok, detail = await d.move_queued_card(c, b)
    assert ok, detail
    assert order() == [a, c, b]
    # Later: before the ready card two places behind, or the back.
    ok, detail = await d.move_queued_card(a, b)
    assert ok, detail
    assert order() == [c, a, b]
    # Next: before the first card of its kind.
    ok, detail = await d.move_queued_card(b, c)
    assert ok, detail
    assert order() == [b, c, a]
    ok, detail = await d.move_queued_card(b, "")
    assert ok, detail
    assert order() == [c, a, b]


def test_the_stored_columns_and_counts_are_as_before(daemon, root, monkeypatch):
    d, store = daemon
    _board_scout(store, root)
    _queued(store, root, "more", 5)
    frame = _frame(d)
    assert board.COLUMNS == ("prep", "backlog", "in_progress", "done")
    assert frame["counts"]["backlog"] == 2 and frame["counts"]["prep"] == 1
    assert frame["queue_column_supported"] is True


def test_queue_lines_follow_the_limit(daemon, root, monkeypatch):
    d, store = daemon
    monkeypatch.setattr(d, "_board_projects",
                        lambda: [{"name": "bob", "root": str(root)},
                                 {"name": "empty", "root": str(root / "e")}])
    _board_mixed(store, root)
    _queued(store, root, "w", 4, blocked_by=[_open_dep(store, root)])
    _queued(store, root, "m", 5, blocked_by=[_merge_pending_dep(store, root)])
    monkeypatch.setattr(board, "MAX_QUEUED_PER_PROJECT", 7)
    running = _make(store, title="running", root=str(root))
    store.update(running["id"], {"link_state": "live", "session_id": "s1",
                                 "column_name": "in_progress"})
    _hear(d, "s1")
    lines = {e["project"]: e for e in _frame(d)["queue_lines"]}
    assert lines["bob"] == {"project": "bob", "root": str(root), "queued": 3,
                            "waiting": 2, "queue_limit": 7, "taken": 1,
                            "places": d._parallel_limit_for(str(root))}
    assert lines["empty"]["queued"] == 0 and lines["empty"]["taken"] == 0


def test_the_boardless_shapes_carry_no_lines(daemon):
    d, store = daemon
    d._board = None
    shut = d._build_board_state()
    assert shut["queue_lines"] == [] and shut["queue_column_supported"] is True
    d._board = object()
    d._board_state = {}
    broken = d._build_board_state()
    assert broken["queue_lines"] == []


@pytest.mark.asyncio
async def test_a_repeat_press_names_the_published_place(
        daemon, root, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, opened, root)
    w, r1, r2 = _board_waiting_first(store, root)
    ok, detail = await d.dispatch_card(r2, allow_unplanned=True)
    assert not ok and "second in line" in detail
    ok, detail = await d.dispatch_card(w, allow_unplanned=True)
    assert not ok and '"A" is done' in detail
    assert "place frees up" not in detail
    assert opened == []


def test_coming_next_and_work_in_hand_follow_the_places(daemon, root):
    d, store = daemon
    dep = _open_dep(store, root, "dep")
    w = _queued(store, root, "waits", 1, blocked_by=[dep])
    r = _queued(store, root, "ready", 2)
    s = _queued(store, root, "scout", 3, kind="scout")
    cards = _frame(d)["cards"]
    queued_ids = [i["card_id"] for i in bearings.coming_next(
        cards, [{"name": "bob", "root": str(root)}])][:3]
    assert queued_ids == [s, r, w]
    groups, _more, total = work_in_hand._queue(cards)
    assert total == 3
    rows = [row["card_id"] for g in groups for row in g["rows"]]
    assert sorted(rows, key=queued_ids.index) == queued_ids
    ready_rows = [c for c in rows if c != w]
    assert ready_rows == [s, r]


def test_an_older_reader_sees_every_key_it_had(daemon, root, monkeypatch):
    d, store = daemon
    w, _r1, _r2 = _board_waiting_first(store, root)
    with_places = _by_id(_frame(d))[w]
    monkeypatch.setattr(d, "_publish_queue_places", lambda *a, **k: [])
    without = _by_id(_frame(d))[w]
    added = set(with_places) - set(without)
    assert added == {"queue_place", "queue_ready", "queue_wait"}
    assert {k: with_places[k] for k in without} == without


def _shared(path):
    text = (REPO / path).read_text()
    return text[text.index("\nenum BoardQueueLine"):]


def test_both_copies_of_the_rule_are_equal():
    assert (_shared("panel/Sources/BobPanel/BoardQueueLine.swift")
            == _shared("ios/BobPhone/BoardQueueLine.swift"))
