"""Review & merge survives a daemon restart (a Rebuild & restart mid-batch).

The in-flight pieces — the bound reviewer, a SHIP waiting to merge and a
press waiting its turn — are saved to `review-merge.json` and taken back on
start, so the card stays "running" instead of being offered again.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import time

import pytest

from dark_army_daemon import merges, paths
from dark_army_daemon.daemon import BobDaemon
from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    _done_card, _settle, _stub_spawn, _template_repo, daemon, repo)
from tests.test_review_merge import _SHIP, _gone, _sitting, _stub_close


def _forget(d):
    """What a restart loses: every in-memory piece."""
    d._consults = {}
    d._review_merge_pending = {}
    d._card_press_waiting = {}
    d._review_merge_saved = None


def _running(d, store, cid):
    row = store.get(cid)
    snap = d._decorate_card_for_snapshot(d._trim_card_for_snapshot(row), {})
    return snap.get("review_merge_running") is True


@pytest.mark.asyncio
async def test_a_bound_reviewer_comes_back_and_its_ship_still_merges(
        daemon, repo, monkeypatch):
    d, store = daemon
    _stub_spawn(d, monkeypatch, repo, [])
    closed = _stub_close(d, monkeypatch)
    card = await _done_card(d, store, repo)
    ok, _ = await d.review_merge_card(card["id"])
    assert ok
    d._consults[card["id"]]["session_id"] = "rm-1"
    d._consults[card["id"]]["review_since"] = 5.0
    await d._save_review_merge_state()
    saved = json.loads(paths.REVIEW_MERGE_STATE_PATH.read_text())
    assert saved["consults"][card["id"]]["session_id"] == "rm-1"

    _forget(d)
    assert not _running(d, store, card["id"])   # the bug: offered again
    d._restore_review_merge_state()
    assert _running(d, store, card["id"])
    assert d._consults[card["id"]]["review_since"] == 5.0

    _, detail = await d.answer_card_by_session("rm-1", _SHIP)
    assert detail == "answered"
    assert card["id"] in d._review_merge_pending
    assert closed == ["rm-1"]


@pytest.mark.asyncio
async def test_an_unbound_reviewer_is_never_saved(daemon, repo, monkeypatch):
    d, store = daemon
    _stub_spawn(d, monkeypatch, repo, [])
    card = await _done_card(d, store, repo)
    assert (await d.review_merge_card(card["id"]))[0]
    await d._save_review_merge_state()
    saved = json.loads(paths.REVIEW_MERGE_STATE_PATH.read_text())
    assert saved["consults"] == {}


@pytest.mark.asyncio
async def test_pending_merge_and_waiting_press_come_back(daemon, repo):
    d, store = daemon
    card = await _done_card(d, store, repo)
    cid = card["id"]
    d._review_merge_pending = {cid: {"tip": "abc", "session_id": "rm-1",
                                     "since": 1.0}}
    d._card_press_waiting = {"other": {"verb": "review_merge", "tip": "",
                                       "since": 2.0, "why": "queued"},
                             "closing": {"verb": "review_merge", "tip": "",
                                         "since": 3.0}}
    await d._save_review_merge_state()
    _forget(d)
    before = time.time()
    d._restore_review_merge_state()
    assert d._review_merge_pending[cid]["tip"] == "abc"
    # A wait starts afresh: the time Dark Army was down is nobody's.
    assert d._review_merge_pending[cid]["since"] >= before
    assert d._card_press_waiting["closing"]["held_since"] >= before
    assert d._card_press_waiting["closing"]["since"] == 3.0
    # A press in the line keeps its place and is not timed.
    assert d._card_press_waiting["other"]["since"] == 2.0
    assert "held_since" not in d._card_press_waiting["other"]
    assert d._card_press_waiting["other"]["why"] == "queued"
    assert _running(d, store, cid)


@pytest.mark.asyncio
async def test_the_line_keeps_its_order_across_a_restart(daemon, repo):
    """The file is written with sorted keys, so the order is the press time
    (`since`), never the card id."""
    d, store = daemon
    root = repo
    d._card_press_waiting = {
        "zzz": {"verb": "review_merge", "since": 1.0, "why": "queued",
                "root": root},
        "aaa": {"verb": "review_merge", "since": 2.0, "why": "queued",
                "root": root},
        # From an older build: no root, still counted in the line.
        "mmm": {"verb": "review_merge", "since": 3.0, "why": "queued"},
    }
    await d._save_review_merge_state()
    _forget(d)
    d._restore_review_merge_state()
    assert d._review_merge_line(root) == ["zzz", "aaa", "mmm"]
    assert d._review_merge_place({"id": "aaa", "root": root}) == 2


def test_a_restored_reviewer_is_not_dropped_before_the_fleet_lists_it(daemon):
    d, _store = daemon
    d._restore_review_merge_state({"consults": {"c1": {
        "session_id": "rm-1", "purpose": "review_merge", "started": 1.0}}})
    import time
    assert d._bind_consults({}, time.time()) is False
    assert "c1" in d._consults
    assert d._bind_consults({}, time.time() + 1000) is True
    # A Review & merge is only marked: the loop's settle step drops it or
    # gives the card its place back.
    assert d._consults["c1"]["ended"] == "left"
    assert d._bind_consults({}, time.time() + 1000) is False


@pytest.mark.parametrize("raw", [None, [], {"consults": "x"},
                                 {"consults": {"c": {"purpose": "review"}}},
                                 {"pending": {"c": 3}}, {"version": 99}])
def test_a_damaged_or_newer_file_restores_nothing(daemon, raw):
    d, _store = daemon
    if raw is None:
        paths.REVIEW_MERGE_STATE_PATH.write_text("{not json")
        d._restore_review_merge_state()
    else:
        d._restore_review_merge_state(raw)
    assert d._consults == {} and d._review_merge_pending == {}


@pytest.mark.asyncio
async def test_a_one_way_ship_pending_merge_survives_a_restart(
        daemon, repo, tmp_path, monkeypatch):
    """A one-way SHIP arms its merge like any SHIP, and the pending merge
    survives a restart through the saved state."""
    from dark_army_daemon import merges
    from dark_army_daemon.board import BoardStore
    from dark_army_daemon.daemon import BobDaemon
    from tests.test_review_merge import _SHIP_ONE_WAY
    d, store = daemon
    _stub_spawn(d, monkeypatch, repo, [])
    _stub_close(d, monkeypatch)
    card = await _done_card(d, store, repo)
    assert (await d.review_merge_card(card["id"]))[0]
    d._consults[card["id"]]["session_id"] = "rm-1"
    # The consult was saved with the plan's door before the answer.
    await d._save_review_merge_state()
    saved = json.loads(paths.REVIEW_MERGE_STATE_PATH.read_text())
    assert saved["consults"][card["id"]]["plan_door"] == ""
    await d.answer_card_by_session("rm-1", _SHIP_ONE_WAY)
    assert card["id"] in d._review_merge_pending
    await d._save_review_merge_state()
    store.close()

    fresh = BobDaemon(sessions_path=tmp_path / "sessions2.json")
    reopened = BoardStore(tmp_path / "board.db")
    reopened.connect()
    fresh._board = reopened
    try:
        fresh._restore_review_merge_state()
        assert card["id"] in fresh._review_merge_pending
        row = reopened.get(card["id"])
        snap = fresh._decorate_card_for_snapshot(
            fresh._trim_card_for_snapshot(row), {})
        assert snap["merge_line"] == merges.REVIEW_MERGE_WAITING_LINE
        assert "review_rubric" not in snap
    finally:
        reopened.close()
        store.connect()  # the fixture closes it again


# -- the merge line held for a Rebuild & restart --------------------------------

def _hold(d):
    d._rb_phase = "building"
    d._standing_hold_sync()


def _release(d):
    d._rb_phase = ""
    d._standing_hold_sync()


@pytest.mark.asyncio
async def test_waiting_presses_and_a_held_merge_come_back_in_order(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    cards = [await _done_card(d, store, repo, f"c{n}", file=f"{n}.txt")
             for n in range(4)]
    d._rb_phase = "waiting"
    for card in cards[:3]:
        ok, detail = await d.review_merge_card(card["id"])
        assert ok and detail == merges.REVIEW_MERGE_QUEUED_NOTE
    assert opened == []
    _hold(d)
    ok, detail = await d.merge_card(cards[3]["id"])
    assert (ok, detail) == (True, merges.HELD_FOR_RESTART_NOTE)
    assert d._merge_line(store.get(cards[3]["id"])) \
        == merges.HELD_FOR_RESTART_LINE
    line = [c["id"] for c in cards[:3]]
    assert d._review_merge_line() == line
    since = {k: v["since"] for k, v in d._card_press_waiting.items()}
    await d._flush_card_press_waiting()
    assert opened == [] and len(d._card_press_waiting) == 4
    await d._save_review_merge_state()
    _forget(d)
    d._rb_phase = ""
    d._rb_held_since = None
    d._restore_review_merge_state()
    assert d._review_merge_line() == line
    assert {k: v["since"] for k, v in d._card_press_waiting.items()} == since
    await d._flush_card_press_waiting()
    await _settle(d)
    assert store.get(cards[3]["id"])["merge_state"] == "merged"
    assert len(opened) == 1
    assert d._consults[cards[0]["id"]]["purpose"] == "review_merge"


@pytest.mark.asyncio
async def test_two_held_merges_both_land(daemon, repo, monkeypatch):
    d, store = daemon
    a = await _done_card(d, store, repo, "a", file="a.txt")
    b = await _done_card(d, store, repo, "b", file="b.txt")
    _hold(d)
    for card in (a, b):
        assert (await d.merge_card(card["id"]))[0]
    _release(d)
    await d._flush_card_press_waiting()
    await _settle(d)
    await d._flush_card_press_waiting()
    await _settle(d)
    assert store.get(a["id"])["merge_state"] == "merged"
    assert store.get(b["id"])["merge_state"] == "merged"
    assert not d._card_press_waiting


@pytest.mark.asyncio
async def test_no_ship_times_out_because_of_the_hold(daemon, repo,
                                                     monkeypatch):
    d, store = daemon
    now = [1_000_000.0]
    monkeypatch.setattr(d, "_standing_now", lambda: now[0])
    monkeypatch.setattr("time.time", lambda: now[0])
    card = await _done_card(d, store, repo)
    d._review_merge_pending = {card["id"]: {
        "tip": "x", "since": now[0], "held_since": now[0] - 5}}
    d._card_press_waiting = {"c": {"verb": "merge", "tip": "",
                                   "since": 5.0, "held_since": 5.0}}
    _hold(d)
    now[0] += merges.REVIEW_MERGE_WAIT_SECONDS + 100
    await d._flush_review_merge_pending()
    assert card["id"] in d._review_merge_pending
    _release(d)
    assert d._review_merge_pending[card["id"]]["since"] == now[0]
    assert d._review_merge_pending[card["id"]]["held_since"] == now[0] - 5
    assert d._card_press_waiting["c"]["held_since"] == now[0]
    assert d._card_press_waiting["c"]["since"] == 5.0


@pytest.mark.asyncio
async def test_a_held_merge_with_the_assistant_open_stays_held(
        daemon, repo, monkeypatch):
    d, store = daemon
    _stub_close(d, monkeypatch)
    a = await _done_card(d, store, repo, "a", file="a.txt")
    b = await _done_card(d, store, repo, "b", file="b.txt")
    _hold(d)
    assert (await d.merge_card(a["id"]))[0]
    b = _sitting(d, store, b)
    assert (await d.merge_card(b["id"]))[0]
    assert d._card_press_waiting[b["id"]]["why"] == "restart"
    _gone(d, store, b)
    _release(d)
    for _ in range(3):
        await d._flush_card_press_waiting()
        await _settle(d)
    assert store.get(a["id"])["merge_state"] == "merged"
    assert store.get(b["id"])["merge_state"] == "merged"


# -- side by side: a landing cut in the middle ---------------------------------

@pytest.mark.asyncio
async def test_a_landing_cut_in_the_middle_lands_after_the_restart(
        daemon, repo, monkeypatch):
    from tests.test_merge_card import _git, _rev, _settle
    from tests.test_merge_lanes import Side, _project
    d, store = daemon
    _project(repo, monkeypatch)
    side = Side(d, store, repo, monkeypatch)
    card = await side.card("alpha")
    await side.press(card)
    await side.ship(card)
    cid = card["id"]

    async def quit_mid_merge(*a, **kw):
        # The folder as a quit leaves it: detached, the merge unfinished.
        _git(card["worktree_path"], "checkout", "-q", "--detach", _rev(repo))
        raise asyncio.CancelledError

    with monkeypatch.context() as m:
        m.setattr(d, "_merge_run", quit_mid_merge)
        await d._flush_review_merge_pending()
        await _settle(d)
    saved = json.loads(paths.REVIEW_MERGE_STATE_PATH.read_text())
    assert saved["landing"][cid]["lanes"] is True and saved["pending"] == {}

    _forget(d)
    d._review_merge_landing = {}
    d._review_merge_meta = {}
    d._merging = {}
    d._restore_review_merge_state()
    assert d._review_merge_pending[cid]["tip"] == saved["landing"][cid]["tip"]
    await d._flush_review_merge_pending()
    await _settle(d)
    assert store.get(cid)["merge_state"] == "merged"
    assert d._review_merge_landing == {}

    # A plain merge cut off the same way has no landing: it is said instead.
    # One main already holds reads merged, even with its branch gone.
    plain, held, landed = [await side.card(n)
                           for n in ("beta", "gamma", "delta")]
    _git(repo, "merge", "-q", "--no-ff", "-m", "by hand",
         held["worktree_branch"])

    async def quit_after_land(card_id, *a, **kw):
        if card_id == landed["id"]:
            d._merging = {**d._merging,
                          card_id: {**d._merging[card_id], "landed": True}}
        raise asyncio.CancelledError

    with monkeypatch.context() as m:
        m.setattr(d, "_merge_run", quit_after_land)
        m.setattr(d, "_merging_refusal", lambda *a: "")
        m.setattr(d, "_merge_gate_sync",
                  lambda card, **kw: ("", str(repo), "", ""))
        for card in (plain, held, landed):
            assert (await d._merge_start(card["id"]))[0]
            await d._save_review_merge_state()
        for card in (plain, held, landed):
            with pytest.raises(asyncio.CancelledError):
                await d._merge_card_task(card["id"], str(repo),
                                         d._merging[card["id"]]["token"])
    await d._save_review_merge_state()
    _git(landed["worktree_path"], "checkout", "-q", "--detach")
    _git(repo, "branch", "-q", "-D", landed["worktree_branch"])
    d._merging, d._merges_cut_short = {}, {}
    d._restore_review_merge_state()
    await d._settle_cut_short_merges()
    assert store.get(plain["id"])["merge_note"] == merges.MERGE_CUT_SHORT_NOTE
    assert store.get(held["id"])["merge_state"] == "merged"
    assert store.get(landed["id"])["merge_state"] == "merged"
    assert d._merges_cut_short == {}

    # A crash after the land, the branch gone, leaves no cancel to note it:
    # the file already says landed when the tidy starts.
    last = await side.card("epsilon")
    on_disk = []

    async def tidy(*a, **kw):
        on_disk.append(json.loads(
            paths.REVIEW_MERGE_STATE_PATH.read_text())["cut_landed"])
        return True, True

    with monkeypatch.context() as m:
        m.setattr(d, "_merge_tidy", tidy)
        m.setattr(d, "_merge_gate_sync",
                  lambda card, **kw: ("", str(repo), "", ""))
        assert (await d._merge_start(last["id"]))[0]
        await d._merge_land(store.get(last["id"]), str(repo),
                            last["worktree_path"], last["worktree_branch"],
                            "main", "merged")
    assert on_disk == [[last["id"]]]

    # The start settles them with the board open and before its first picture.
    source = inspect.getsource(BobDaemon.run)
    assert (source.index("self._board.connect")
            < source.index("self._settle_cut_short_merges")
            < source.index("self._refresh_board_state"))


@pytest.mark.asyncio
async def test_an_entry_with_no_marker_holds_the_line_alone(
        daemon, repo, monkeypatch):
    from tests.test_merge_lanes import Side, _project
    d, store = daemon
    _project(repo, monkeypatch)
    side = Side(d, store, repo, monkeypatch)
    old, new = await side.card("alpha"), await side.card("beta")
    d._restore_review_merge_state({
        "consults": {old["id"]: {"session_id": "rm-old",
                                 "purpose": "review_merge",
                                 "root": old["root"], "started": 1.0,
                                 "something_newer": 7}},
        "something_newer": {"x": 1}})
    assert "lanes" not in d._consults[old["id"]]
    await side.press(new)
    assert not side.reviewing(new)


@pytest.mark.asyncio
async def test_the_hand_order_comes_back_after_a_restart(daemon):
    d, _store = daemon
    entry = {"verb": "review_merge", "why": "queued", "root": "/r"}
    d._card_press_waiting = {"a": {**entry, "since": 1.0e10},
                             "b": {**entry, "since": 1.0e10 + 1}}
    d._merge_hand_order = {"/r": ("b", "a", "c")}
    d._merge_hold_reasons = {"c": "waits for the restart"}
    await d._save_review_merge_state()
    _forget(d)
    d._merge_hand_order = {}
    d._merge_hold_reasons = {}
    d._restore_review_merge_state()
    assert d._review_merge_line("/r") == ["b", "a"]
    assert d._merge_hold_reasons == {"c": "waits for the restart"}


def test_a_file_without_a_hand_order_or_with_a_bad_one_loads(daemon):
    d, _store = daemon
    d._restore_review_merge_state({"version": 1})
    assert d._merge_hand_order == {}
    d._restore_review_merge_state({"hand_order": {"/r": "ab", "/s": [1],
                                                  "/t": ["x"]}})
    assert d._merge_hand_order == {"/t": ("x",)}
    d._restore_review_merge_state({"hand_order": ["x"]})
    assert d._merge_hand_order == {"/t": ("x",)}
    d._restore_review_merge_state({"hand_reasons": ["x"]})
    # Read back as public words, clipped.
    d._restore_review_merge_state({"hand_reasons": {"a": 1, "b": "why\u202e"}})
    assert d._merge_hold_reasons == {"b": "why"}
