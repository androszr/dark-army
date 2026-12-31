"""The merge-conflict trip through the daemon: the count at the recorded-merge
seams, the hold every automatic start asks, the reason on a waiting card,
Resume and the restart (`daemon_merge_trip.py`, `merge_trip.py`)."""

import asyncio
import json
import os
import time

import pytest

from dark_army_daemon import (board, dispatch, fast_track, merge_trip, merges,
                              paths, suite_line)
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from dark_army_daemon.event_log import EventLog


@pytest.fixture
def daemon(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "MERGE_TRIP_PATH", tmp_path / "merge-trip.json")
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d.board_dispatch_enabled = True
    d.board_autostart_enabled = True
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    d._event_log = EventLog(tmp_path / "events.db")

    async def _noop(*a, **kw):
        return None
    monkeypatch.setattr(d, "_publish_board", _noop)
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


def _queue(store, card):
    store.update(card["id"], {"queue_state": "queued",
                              "queued_at": time.time()})


def _done(store, project, title):
    return _card(store, project, title, column_name="done",
                 worktree_branch=f"card/{title}")


async def _trip(d, store, project, n=3, state="conflict"):
    cards = []
    for i in range(n):
        card = _done(store, project, f"{project}-done-{i}")
        cards.append(card)
        await d._merge_stop(card["id"], state, "stopped")
    return cards


def _events(d, kind):
    return [e for e in d._event_log.recent(200) if e.get("kind") == kind]


@pytest.mark.asyncio
async def test_three_conflicts_hold_this_project_and_not_another(daemon):
    d, store = daemon
    done = await _trip(d, store, "alpha")
    waiting_a = _card(store, "alpha", "waiting in alpha")
    waiting_b = _card(store, "beta", "waiting in beta")
    _queue(store, waiting_a)
    _queue(store, waiting_b)
    root_a = dispatch.normalise_root("/tmp/alpha")
    assert merge_trip.held(d._merge_trips, root_a)
    assert d._merge_trips[root_a]["cards"] == [c["id"] for c in done]

    d._decide_queue_dispatches(store.cards())
    assert d._queue_candidates == [waiting_b["id"]]

    drawn = d._decorate_card_for_snapshot(store.get(waiting_a["id"]), {})
    assert drawn["queue_reason"] == merge_trip.queue_reason(
        d._merge_trips[root_a])
    assert drawn["queue_reason"].startswith("Queued — paused")
    other = d._decorate_card_for_snapshot(store.get(waiting_b["id"]), {})
    assert not other["queue_reason"].startswith("Queued — paused")


@pytest.mark.asyncio
async def test_two_conflicts_hold_nothing(daemon):
    d, store = daemon
    await _trip(d, store, "alpha", n=2)
    waiting = _card(store, "alpha", "waiting")
    _queue(store, waiting)
    d._decide_queue_dispatches(store.cards())
    assert d._queue_candidates == [waiting["id"]]


@pytest.mark.asyncio
async def test_a_blocked_stop_and_one_card_repeating_do_not_trip(daemon):
    d, store = daemon
    for i in range(4):
        await d._merge_stop(_done(store, "alpha", f"b{i}")["id"],
                            "blocked", "refused")
    one = _done(store, "alpha", "same")
    for _ in range(4):
        await d._merge_stop(one["id"], "conflict", "again")
    assert d._auto_start_hold("/tmp/alpha") == ""


@pytest.mark.asyncio
async def test_a_root_through_a_symlink_or_slash_is_the_same_project(
        daemon, tmp_path):
    d, store = daemon
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    for i in range(3):
        card = _card(store, "alpha", f"d{i}", root=str(link) + "/",
                     column_name="done")
        await d._merge_stop(card["id"], "checks_failed", "red")
    assert d._auto_start_hold(str(real))
    assert d._auto_start_hold(str(link))
    assert d._auto_start_hold(str(real) + "/")


@pytest.mark.asyncio
async def test_flush_skips_a_candidate_tripped_after_the_decision(
        daemon, monkeypatch):
    d, store = daemon
    waiting = _card(store, "alpha", "waiting")
    _queue(store, waiting)
    d._decide_queue_dispatches(store.cards())
    assert d._queue_candidates == [waiting["id"]]
    await _trip(d, store, "alpha")
    started: list = []

    async def fake_dispatch(card_id, **kw):
        started.append(card_id)
        return True, ""
    monkeypatch.setattr(d, "dispatch_card", fake_dispatch)
    await d._flush_queue_dispatches()
    assert started == []
    assert store.get(waiting["id"])["queue_state"] == "queued"


@pytest.mark.asyncio
async def test_the_drain_started_card_still_flows_after_resume(
        daemon, monkeypatch):
    d, store = daemon
    await _trip(d, store, "alpha")
    waiting = _card(store, "alpha", "waiting")
    _queue(store, waiting)
    started: list = []

    async def fake_dispatch(card_id, **kw):
        started.append(card_id)
        return True, ""
    monkeypatch.setattr(d, "dispatch_card", fake_dispatch)
    ok, detail = await d.resume_merge_trip("/tmp/alpha")
    assert ok, detail
    assert started == [waiting["id"]]


@pytest.mark.asyncio
async def test_merged_counts_as_a_verdict_and_heals_a_place(daemon):
    d, store = daemon
    cards = await _trip(d, store, "alpha", n=2)
    root = dispatch.normalise_root("/tmp/alpha")
    await d._note_merge_outcome(store.get(cards[0]["id"]), "merged")
    assert [r["state"] for r in d._merge_trips[root]["results"]] == [
        "conflict", "merged"]
    third = _done(store, "alpha", "third")
    await d._merge_stop(third["id"], "conflict", "x")
    assert not d._auto_start_hold("/tmp/alpha")


@pytest.mark.asyncio
async def test_the_table_is_replaced_never_mutated(daemon):
    d, store = daemon
    first = _done(store, "alpha", "one")
    await d._merge_stop(first["id"], "conflict", "x")
    seen = d._merge_trips
    snapshot = json.dumps(seen, sort_keys=True)
    await d._merge_stop(_done(store, "alpha", "two")["id"], "conflict", "x")
    assert json.dumps(seen, sort_keys=True) == snapshot
    assert d._merge_trips is not seen


def _goal(root, **kw):
    card = {"id": "g1", "kind": "goal", "title": "Goal", "root": root,
            "column_name": "in_progress", "plan_path": "",
            "session_id": "pilot"}
    card.update(kw)
    return card


def _kid(cid, root, column="backlog", **kw):
    card = {"id": cid, "goal_id": "g1", "title": f"card {cid}", "root": root,
            "column_name": column, "plan_path": f"/p/{cid}.md",
            "link_state": "", "queue_state": "", "dispatch_error": ""}
    card.update(kw)
    return card


@pytest.mark.asyncio
async def test_a_goal_in_a_paused_project_starts_nothing_and_merges_nothing(
        daemon, monkeypatch):
    d, store = daemon
    await _trip(d, store, "alpha")
    monkeypatch.setattr(d, "_goal_allows", lambda *a, **k: True)
    cards = [_goal("/tmp/alpha"), _kid("a", "/tmp/alpha")]
    starts, wakes = d._goal_decision(cards, active=set(), now=1000.0)
    assert starts == []
    cards_b = [_goal("/tmp/beta"), _kid("a", "/tmp/beta")]
    starts, _ = d._goal_decision(cards_b, active=set(), now=1000.0)
    assert starts == ["a"]

    def done_kid(root):
        return _kid("d", root, "done", worktree_branch="card/d",
                    merge_state="")
    assert d._goal_merge_picks([_goal("/tmp/alpha"), done_kid("/tmp/alpha")],
                               now=1000.0) == []
    assert d._goal_merge_picks([_goal("/tmp/beta"), done_kid("/tmp/beta")],
                               now=1000.0) == ["d"]


@pytest.mark.asyncio
async def test_a_wake_still_goes_in_a_paused_project(daemon, monkeypatch):
    d, store = daemon
    await _trip(d, store, "alpha")
    monkeypatch.setattr(d, "_goal_allows", lambda *a, **k: True)
    goal = _goal("/tmp/alpha")
    d._goal_decision([goal, _kid("a", "/tmp/alpha", "in_progress",
                                  link_state="live")], active=set(), now=1.0)
    ended = [goal, _kid("a", "/tmp/alpha", "in_progress",
                        link_state="ended")]
    _, wakes = d._goal_decision(ended, active=set(), now=2.0)
    assert len(wakes) == 1 and "stopped before reaching Done" in wakes[0][1]


@pytest.mark.asyncio
async def test_start_when_planned_in_a_paused_project_joins_the_line(
        daemon, monkeypatch):
    d, store = daemon
    await _trip(d, store, "alpha")
    card = _card(store, "alpha", "planned", start_when_planned="1")
    started: list = []

    async def fake_dispatch(card_id, **kw):
        started.append(card_id)
        return True, ""
    monkeypatch.setattr(d, "dispatch_card", fake_dispatch)
    await d._auto_start_after_refine(card["id"])
    got = store.get(card["id"])
    assert started == []
    assert got["queue_state"] == "queued"
    assert not got.get("dispatch_error")
    assert got.get("start_when_planned") in ("", None, 0)
    drawn = d._decorate_card_for_snapshot(got, {})
    assert drawn["queue_reason"].startswith("Queued — paused")


@pytest.mark.asyncio
async def test_start_when_planned_elsewhere_still_dispatches(
        daemon, monkeypatch):
    d, store = daemon
    await _trip(d, store, "alpha")
    card = _card(store, "beta", "planned", start_when_planned="1")
    started: list = []

    async def fake_dispatch(card_id, **kw):
        started.append(card_id)
        return True, ""
    monkeypatch.setattr(d, "dispatch_card", fake_dispatch)
    await d._auto_start_after_refine(card["id"])
    assert started == [card["id"]]


@pytest.mark.asyncio
async def test_a_persons_start_in_a_paused_project_still_starts_it(
        daemon, tmp_path, monkeypatch):
    d, store = daemon
    root = tmp_path / "alpha"
    root.mkdir()
    for i in range(3):
        card = _card(store, "alpha", f"d{i}", root=str(root),
                     column_name="done")
        await d._merge_stop(card["id"], "conflict", "x")
    assert d._auto_start_hold(str(root))
    waiting = _card(store, "alpha", "mine", root=str(root))
    opened: list = []
    monkeypatch.setattr(d, "_known_project_roots", lambda: {str(root)})
    monkeypatch.setattr(d, "_isolation_for", lambda root: False)
    monkeypatch.setattr(d, "_schedule_work_baseline", lambda *a, **k: None)
    monkeypatch.setattr(dispatch, "resolve_executable",
                        lambda tool: "/bin/claude")

    async def accept(root, argv, name, **_kw):
        opened.append(name)
        return True, "bob", None
    monkeypatch.setattr(dispatch, "spawn_local", accept)
    ok, detail = await d.dispatch_card(waiting["id"], allow_unplanned=True)
    assert ok, detail
    assert opened


@pytest.mark.asyncio
async def test_resume_releases_logs_and_a_second_is_refused(
        daemon, monkeypatch):
    d, store = daemon
    await _trip(d, store, "alpha")
    waiting = _card(store, "alpha", "waiting")
    _queue(store, waiting)
    started: list = []

    async def fake_dispatch(card_id, **kw):
        started.append(card_id)
        return True, ""
    monkeypatch.setattr(d, "dispatch_card", fake_dispatch)
    ok, detail = await d.resume_merge_trip("/tmp/alpha/")
    assert ok
    assert not d._auto_start_hold("/tmp/alpha")
    assert started == [waiting["id"]]
    await asyncio.sleep(0.2)
    resumed = _events(d, "merge_trip_resumed")
    assert len(resumed) == 1
    assert resumed[0]["detail"]["count"] == 1
    ok, detail = await d.resume_merge_trip("/tmp/alpha")
    assert not ok and detail == merge_trip.RESUME_NOT_TRIPPED_REFUSAL
    ok, detail = await d.resume_merge_trip("  ")
    assert not ok and detail == merge_trip.RESUME_NO_ROOT_REFUSAL
    # The window starts afresh: one more conflict does not pause again.
    await d._merge_stop(_done(store, "alpha", "x")["id"], "conflict", "x")
    assert not d._auto_start_hold("/tmp/alpha")


@pytest.mark.asyncio
async def test_the_diary_hears_each_trip_once(daemon):
    d, store = daemon
    await _trip(d, store, "alpha", n=5)
    await asyncio.sleep(0.2)
    rows = _events(d, "merge_trip")
    assert len(rows) == 1
    assert rows[0]["detail"] == {"count": 3, "state": "conflict"}


@pytest.mark.asyncio
async def test_a_fresh_daemon_still_holds_the_project(daemon, tmp_path):
    d, store = daemon
    a, b, c = await _trip(d, store, "alpha")
    assert paths.MERGE_TRIP_PATH.is_file()
    assert oct(paths.MERGE_TRIP_PATH.stat().st_mode & 0o777) == "0o600"
    await _land(d, store, a)
    await _land(d, store, b)
    fresh = BobDaemon(sessions_path=tmp_path / "sessions2.json")
    assert not fresh._auto_start_hold("/tmp/alpha")
    fresh._restore_merge_trips()
    assert fresh._auto_start_hold("/tmp/alpha")
    paused = fresh._merge_trips
    # What landed before the restart still counts: the last cause ends it.
    _without_board(fresh)
    await _land(fresh, store, c)
    assert not fresh._auto_start_hold("/tmp/alpha")
    fresh._merge_trips = paused                     # and Resume ends it too
    ok, _ = await fresh.resume_merge_trip("/tmp/alpha")
    assert ok
    assert not fresh._auto_start_hold("/tmp/alpha")


def _without_board(fresh):
    async def _noop(*a, **kw):
        return None
    fresh._publish_board = _noop
    fresh._drain_queue_now = _noop


@pytest.mark.asyncio
async def test_the_snapshot_publishes_the_trip_and_nothing_per_pass(daemon):
    d, store = daemon
    assert d._merge_trips_snapshot([], store.cards()) == []
    done = await _trip(d, store, "alpha")
    projects = [{"name": "alpha", "root": dispatch.normalise_root(
        "/tmp/alpha")}]
    rows = d._merge_trips_snapshot(projects, store.cards())
    assert len(rows) == 1
    row = rows[0]
    assert row["project"] == "alpha" and row["bad"] == 3 and row["window"] == 5
    assert [c["id"] for c in row["cards"]] == [c["id"] for c in done]
    assert all(c["state"] == "conflict" for c in row["cards"])
    assert row["line"].startswith("Automatic starts are paused")
    assert row == d._merge_trips_snapshot(projects, store.cards())[0]
    store.delete(done[0]["id"])
    gone = d._merge_trips_snapshot(projects, store.cards())[0]
    assert gone["cards"][0]["title"] == "a deleted card"


@pytest.mark.asyncio
async def test_the_inbox_knows_the_project_while_it_is_paused(daemon):
    from dark_army_daemon import inbox_ack
    d, store = daemon
    await _trip(d, store, "alpha")
    root = dispatch.normalise_root("/tmp/alpha")
    key = "p:" + root
    assert key in d._inbox_live_keys()
    kind, fp = d._inbox_live(key)
    assert kind == "merge_trip"
    assert fp == inbox_ack.fingerprint(
        "merge_trip", inbox_ack.merge_trip_material(
            root, d._merge_trips[root]["tripped_at"]))
    ok, _ = await d.ack_inbox(key, kind, fp)
    assert ok
    await d.resume_merge_trip(root)
    assert d._inbox_live(key) is None
    assert key not in d._inbox_live_keys()


def test_the_workable_marker_is_published(daemon):
    d, _ = daemon
    assert d._pipeline_writable()["merge_trip_resume_writable"] is True
    assert d._build_board_state_unmemoised()["merge_trips"] == []


@pytest.mark.asyncio
async def test_start_when_planned_in_a_paused_project_with_a_full_line_says_so(
        daemon, monkeypatch):
    d, store = daemon
    await _trip(d, store, "alpha")
    for i in range(board.MAX_QUEUED_PER_PROJECT):
        _queue(store, _card(store, "alpha", f"q{i}"))
    card = _card(store, "alpha", "planned", start_when_planned="1")
    started: list = []

    async def fake_dispatch(card_id, **kw):
        started.append(card_id)
        return True, ""
    monkeypatch.setattr(d, "dispatch_card", fake_dispatch)
    await d._auto_start_after_refine(card["id"])
    got = store.get(card["id"])
    assert started == []
    assert got["queue_state"] != "queued"
    assert got["dispatch_error"]          # the orange line, not a silent drop


@pytest.mark.asyncio
async def test_start_when_planned_with_launching_off_takes_the_normal_refusal(
        daemon, monkeypatch):
    d, store = daemon
    await _trip(d, store, "alpha")
    d.board_dispatch_enabled = False
    card = _card(store, "alpha", "planned", start_when_planned="1")
    await d._auto_start_after_refine(card["id"])
    got = store.get(card["id"])
    assert got["queue_state"] != "queued"
    assert "not allowed to start" in got["dispatch_error"]


def test_a_late_write_never_puts_an_older_table_on_disk(daemon):
    """Two saves queued on different workers may take the file lock in either
    order: whichever writes last must write the table as it stands then, so a
    fresh pause is never overwritten by the copy before it."""
    d, _store = daemon
    root = dispatch.normalise_root("/tmp/alpha")
    before, _ = merge_trip.note({}, root, "c1", "conflict", 1.0)
    paused = before
    for cid in ("c2", "c3"):
        paused, tripped = merge_trip.note(paused, root, cid, "conflict", 2.0)
    assert tripped
    d._merge_trips = paused
    # The save submitted for the older table runs after the newer one.
    d._write_merge_trips()
    d._write_merge_trips()
    assert merge_trip.held(merge_trip.load(paths.MERGE_TRIP_PATH), root)


def _press(root, why="queued"):
    return {"verb": "review_merge", "why": why, "root": root, "since": 1.0}


@pytest.mark.asyncio
async def test_five_cards_waiting_to_merge_hold_their_project_alone(daemon):
    d, store = daemon
    alpha = dispatch.normalise_root("/tmp/alpha")
    ours, other = _card(store, "alpha", "ours"), _card(store, "beta", "other")
    _queue(store, ours)
    _queue(store, other)
    d._card_press_waiting = {f"w{i}": _press(alpha) for i in range(3)}
    d._review_merge_pending = {"p": {"root": alpha}}
    assert d._auto_start_hold("/tmp/alpha") == ""
    d._card_press_waiting = {**d._card_press_waiting, "w3": _press(alpha)}
    assert d._auto_start_hold("/tmp/alpha").startswith(
        "Queued — paused: 5 finished cards are waiting to merge.")
    assert await d._auto_start_hold_for_card(ours["id"])
    d._decide_queue_dispatches(store.cards())
    assert d._queue_candidates == [other["id"]]


def _line(lock, kind, **kw):
    """One holder line of the test line, as this process would write it."""
    row = {"pid": os.getpid(), "kind": kind, "since": time.time(),
           "front": True}
    row.update(kw)
    lock.write_text(json.dumps(row) + "\n")


def test_only_a_merges_main_or_mac_tests_hold_starts(
        daemon, monkeypatch, tmp_path):
    d, store = daemon
    lock, second = tmp_path / "line", tmp_path / "line.2"
    monkeypatch.setenv(suite_line.LOCK_ENV, str(lock))
    alpha = dispatch.normalise_root("/tmp/alpha")
    d._merging, d._lane_roots = {"c": {"root": alpha}}, {alpha: True}
    card = _card(store, "beta", "other")
    _queue(store, card)

    def look():
        changed = d._reconcile_board({})
        return changed, d._queue_candidates == [card["id"]]

    def words():
        return d._decorate_card_for_snapshot(
            store.get(card["id"]), {})["queue_reason"]

    assert look()[1]
    _line(lock, "host")
    assert look() == (True, False)
    assert "main tests" in words() and "few minutes" not in words()
    lock.unlink()
    _line(second, "panel")
    assert not look()[1] and "Mac app tests" in words()
    # The gap between two sets of tests still counts, for a minute.
    second.unlink()
    assert not look()[1]
    with monkeypatch.context() as m:
        m.setattr(merge_trip, "BETWEEN_SUITES_SECONDS", 0)
        assert look()[1]
    _line(lock, "host")
    assert not look()[1]
    _line(lock, "phone")
    assert look() == (True, True)
    _line(lock, "host", front=False)
    assert look()[1]
    # A line older than the process on its number is a run that is over.
    _line(lock, "host", since=1.0)
    assert look()[1]
    lock.write_text("not json\n")
    assert not look()[1] and words() == merge_trip.LANDING_REASON
    # The iPhone run ends that hold, so the next one is the line's own.
    _line(lock, "phone")
    assert look()[1]
    _line(lock, "")
    assert not look()[1]
    _line(lock, "phone")
    assert look()[1]
    # A line whose process is gone (no Mac process has this number).
    _line(lock, "host", pid=99999999)
    assert look()[1]
    _line(lock, "host")
    d._merging = {}
    assert look()[1]


_LANDED = merges.MERGED_NOTE.format("main", "abcd1234")


async def _land(d, store, card, note=_LANDED):
    """A merge recorded and heard by the counter, as `_merge_land` does."""
    store.record_merge(card["id"], "merged", note)
    await d._note_merge_outcome(store.get(card["id"]), "merged")


async def _paused_with_a_waiting_card(d, store, monkeypatch):
    cards = await _trip(d, store, "alpha")
    waiting = _card(store, "alpha", "waiting")
    _queue(store, waiting)
    started: list = []

    async def fake_dispatch(card_id, **kw):
        started.append(card_id)
        return True, ""
    monkeypatch.setattr(d, "dispatch_card", fake_dispatch)
    return cards, waiting, started


async def _look(d, store):
    d._consider_merge_trips(store.cards())
    await d._flush_merge_trip_landings()


def _row(d, store):
    return d._merge_trips_snapshot([], store.cards())[0]


@pytest.mark.asyncio
async def test_the_pause_ends_by_itself_and_the_queue_drains(
        daemon, monkeypatch):
    d, store = daemon
    (a, b, c), waiting, started = await _paused_with_a_waiting_card(
        d, store, monkeypatch)
    root = dispatch.normalise_root("/tmp/alpha")
    await _land(d, store, a)
    await _land(d, store, b)
    assert d._auto_start_hold("/tmp/alpha") and started == []
    assert [r["state"] for r in _row(d, store)["cards"]] == [
        "merged", "merged", "conflict"]
    await _land(d, store, c)
    assert not d._auto_start_hold("/tmp/alpha")
    assert started == [waiting["id"]]
    assert len(d._merge_trips[root]["results"]) == 3          # kept
    assert "p:" + root not in d._inbox_live_keys()
    await asyncio.sleep(0.2)
    healed = _events(d, "merge_trip_healed")
    assert len(healed) == 1 and healed[0]["detail"]["count"] == 1
    assert _events(d, "merge_trip_resumed") == []


@pytest.mark.asyncio
async def test_other_stops_during_the_pause_hold_it_until_the_count_falls(
        daemon, monkeypatch):
    d, store = daemon
    (a, b, c), waiting, started = await _paused_with_a_waiting_card(
        d, store, monkeypatch)
    x, y, z = (_done(store, "alpha", n) for n in "xyz")
    await _land(d, store, a)
    await d._merge_stop(x["id"], "conflict", "x")
    await _land(d, store, b)
    await d._merge_stop(y["id"], "conflict", "y")
    await d._merge_stop(z["id"], "checks_failed", "z")
    await _land(d, store, c)
    assert d._auto_start_hold("/tmp/alpha") and started == []
    root = dispatch.normalise_root("/tmp/alpha")
    assert [r["card"] for r in d._merge_trips[root]["results"]] == [
        x["id"], b["id"], y["id"], z["id"], c["id"]]
    await _land(d, store, _done(store, "alpha", "d"))
    assert not d._auto_start_hold("/tmp/alpha")
    assert started == [waiting["id"]]


@pytest.mark.asyncio
async def test_a_cause_sent_back_or_deleted_keeps_the_pause(
        daemon, monkeypatch):
    d, store = daemon
    (a, b, c), waiting, started = await _paused_with_a_waiting_card(
        d, store, monkeypatch)
    await _land(d, store, a)
    await _land(d, store, b)
    store.record_merge(c["id"], "", "")
    store.update(c["id"], {"column_name": "backlog"})
    await _look(d, store)
    assert d._auto_start_hold("/tmp/alpha") and started == []
    store.delete(c["id"])
    await _look(d, store)
    assert d._auto_start_hold("/tmp/alpha")
    assert "A deleted card can no longer merge" in _row(d, store)["line"]
    ok, detail = await d.resume_merge_trip("/tmp/alpha")
    assert ok, detail
    assert started == [waiting["id"]]


@pytest.mark.asyncio
async def test_a_landing_the_counter_never_heard_ends_it_on_the_next_pass(
        daemon, monkeypatch):
    d, store = daemon
    (a, b, c), waiting, started = await _paused_with_a_waiting_card(
        d, store, monkeypatch)
    await _land(d, store, a)
    await _land(d, store, b)
    store.record_merge(c["id"], "merged", _LANDED)
    d._consider_merge_trips(store.cards())
    store.record_merge(c["id"], "", "")             # lifted before the flush
    await d._flush_merge_trip_landings()
    assert d._auto_start_hold("/tmp/alpha") and started == []
    store.record_merge(c["id"], "merged", _LANDED)
    d._consider_merge_trips(store.cards())
    store.update(c["id"], {"root": "/tmp/beta"})    # moved before the flush
    await d._flush_merge_trip_landings()
    assert d._auto_start_hold("/tmp/alpha") and started == []
    d._consider_merge_trips(store.cards())          # landed in another project
    assert d._merge_trip_looks == []
    await d._flush_merge_trip_landings()
    assert d._auto_start_hold("/tmp/alpha") and started == []
    store.update(c["id"], {"root": "/tmp/alpha"})
    await _look(d, store)
    assert not d._auto_start_hold("/tmp/alpha")
    assert started == [waiting["id"]]


@pytest.mark.asyncio
async def test_a_merged_mark_without_a_landing_keeps_the_pause(
        daemon, monkeypatch):
    d, store = daemon
    (a, b, c), waiting, started = await _paused_with_a_waiting_card(
        d, store, monkeypatch)
    await _land(d, store, a)
    await _land(d, store, b)
    await _land(d, store, c, merges.ALREADY_MERGED_NOTE)
    await _look(d, store)
    assert d._auto_start_hold("/tmp/alpha") and started == []
    await _land(d, store, c,
                fast_track.NOTE_TAKEN_BACK.format("main", "abcd1234"))
    await _look(d, store)
    assert d._auto_start_hold("/tmp/alpha") and started == []
    assert _row(d, store)["line"].endswith(
        "Dark Army did not merge alpha-done-2 itself, so they resume only "
        "when you press Resume.")
    ok, detail = await d.resume_merge_trip("/tmp/alpha")
    assert ok, detail
    assert started == [waiting["id"]]


@pytest.mark.asyncio
async def test_a_cause_taken_back_after_landing_keeps_the_pause(
        daemon, tmp_path, monkeypatch):
    d, store = daemon
    monkeypatch.setattr(paths, "FAST_TRACKS_PATH", tmp_path / "fast.json")
    (a, b, c), waiting, started = await _paused_with_a_waiting_card(
        d, store, monkeypatch)
    root = dispatch.normalise_root("/tmp/alpha")
    commit = "abcd1234" * 5
    landed = fast_track.NOTE_LANDED.format("main", merges.sha8(commit), 4)
    await _land(d, store, a, landed)
    d._fast_tracks = {a["id"]: {
        "card": a["id"], "root": "/tmp/alpha", "path": "", "branch": "",
        "commit": commit, "stage": "landed"}}

    async def _noop(*args, **kw):
        return None
    for name in ("_fast_move_branch", "_fast_tidy", "_lead_note",
                 "_fast_say"):
        monkeypatch.setattr(d, name, _noop)
    await d._fast_took_back(a["id"], "main", "ef567890" * 5)
    assert d._merge_trips[root]["landed"] == []
    # A quit before the board or the counter heard it: the pass neither
    # counts the old landing nor leaves it counted.
    store.record_merge(a["id"], "merged", landed)
    await _look(d, store)
    assert d._merge_trips[root]["landed"] == []
    d._merge_trips = merge_trip.saw_landed(d._merge_trips, root, [a["id"]])
    await _look(d, store)
    assert d._merge_trips[root]["landed"] == []
    store.record_merge(
        a["id"], "merged", fast_track.NOTE_TAKEN_BACK.format("main", "ef567890"))
    await _land(d, store, b)
    await d._merge_stop(b["id"], "conflict", "again")   # stays counted
    await _land(d, store, c)
    await _look(d, store)
    assert d._merge_trips[root]["landed"] == [b["id"], c["id"]]
    assert d._auto_start_hold("/tmp/alpha") and started == []
    assert _row(d, store)["line"].endswith(
        "so they resume only when you press Resume.")


@pytest.mark.asyncio
async def test_an_old_cause_card_keeps_its_title(daemon):
    d, store = daemon
    await _trip(d, store, "alpha")
    row = d._merge_trips_snapshot([], [])[0]          # none of them published
    assert [c["title"] for c in row["cards"]] == [
        "alpha-done-0", "alpha-done-1", "alpha-done-2"]
    assert "deleted" not in row["line"]
    # A published card never carries `merge_note`: a landing the counter has
    # not heard yet must not read as somebody else's merge.
    first = d._merge_trips_snapshot([], store.cards())[0]["cards"][0]["id"]
    store.record_merge(first, "merged", _LANDED)
    published = d._decorate_card_for_snapshot(store.get(first), {})
    assert published["merge_state"] == "merged"
    assert "merge_note" not in published
    row = d._merge_trips_snapshot([], [published])[0]
    assert "did not merge" not in row["line"]
