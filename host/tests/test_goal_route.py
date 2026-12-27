# host/tests/test_goal_route.py
"""A goal's pilot files its whole route and Dark Army walks it
(`plans/2026-12-17-daemon-walks-goal-route.md`).

What must hold: the route is filed all or nothing (a fault of any kind
leaves the board's card count where it was); a revision closes only the
waiting steps it leaves out; on a routed goal a finished step costs no pilot
wake, a stuck step holds only the steps that build on it, a starting or live
step still holds the goal, the pilot is woken once for judgement and once
when the route is exhausted; a goal with no route behaves exactly as before.
"""
import os
import time

import pytest

from dark_army_daemon import analytics, board_queue, goals
from dark_army_daemon import channel_server as cs
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

from tests.test_goals import NOW, _charter_file, _goal, _kid, _reading


# ── the store and the request handler ──────────────────────────────────


@pytest.fixture
def board_daemon(tmp_path, monkeypatch):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    root = tmp_path / "proj"
    root.mkdir()
    d._handle_channel_message({
        "type": "channel_attach", "port": 51000, "pid": 4242,
        "cwd": str(root), "session_id": "s1", "is_channel": True,
        "secret": "x", "host": cs.HOST_CLAUDE})
    d._session_states["s1"] = {"pid": 4242, "last_event": 0, "project": "bob"}
    d._agents_snapshot_cache = {"running": [
        {"session_id": "s1", "cwd": str(root), "project": "bob"}]}
    real = os.path.realpath(str(root))
    monkeypatch.setattr(d, "_known_project_roots", lambda: {real})
    monkeypatch.setattr(d, "_board_projects",
                        lambda: [{"name": "bob", "root": real}])

    async def publish():
        return None

    monkeypatch.setattr(d, "_publish_board", publish)
    events = []
    monkeypatch.setattr(d, "_log_card_event",
                        lambda card, kind, session_id="", **detail:
                        events.append((kind, detail)))
    d.events = events
    try:
        yield d, store, root
    finally:
        store.close()


def _goal_card(store, root, session="s1"):
    goal, _ = store.create({"title": "Goal: X", "kind": "goal",
                            "column_name": "in_progress", "root": str(root),
                            "project": "bob", "tool": "claude"})
    store.update(goal["id"], {"session_id": session, "link_state": "live"})
    return goal


def _plans(root, n):
    folder = root / "goals" / "x" / "plans"
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for i in range(1, n + 1):
        path = folder / f"{i:02d}.md"
        path.write_text(f"# Step {i}\n")
        out.append(str(path))
    return out


def _steps(plans, deps=None):
    deps = deps or {}
    return [{"key": f"s{i}", "title": f"Step {i}", "summary": f"does {i}",
             "plan": plan, "depends_on": deps.get(f"s{i}", [])}
            for i, plan in enumerate(plans, 1)]


def _route(d, steps, secret="x", **extra):
    msg = {"type": "board_route_request", "port": 51000, "secret": secret,
           "steps": steps, "keep": []}
    msg.update(extra)
    return d._handle_board_route_request(msg)


@pytest.mark.asyncio
async def test_a_five_step_route_files_five_planned_cards(board_daemon):
    d, store, root = board_daemon
    goal = _goal_card(store, root)
    plans = _plans(root, 5)
    reply = await _route(d, _steps(plans, {"s2": ["s1"], "s3": ["s1", "s2"],
                                           "s5": ["s4"]}))
    assert reply["ok"] is True, reply
    assert reply["filed"] == 5 and reply["replaced"] == 0
    kids = [c for c in store.cards() if c["goal_id"] == goal["id"]]
    assert len(kids) == 5
    by_place = {int(c["route_step"]): c for c in kids}
    assert sorted(by_place) == [1, 2, 3, 4, 5]
    for place, card in by_place.items():
        assert card["column_name"] == "backlog"
        assert card["plan_path"].endswith(f"{place:02d}.md")
        assert card["tool"] == "claude"
        assert card["author"] == "s1"
    assert by_place[1]["blocked_by"] == ""
    assert by_place[2]["blocked_by"] == by_place[1]["id"]
    assert set(by_place[3]["blocked_by"].split("\n")) == {
        by_place[1]["id"], by_place[2]["id"]}
    assert by_place[5]["blocked_by"] == by_place[4]["id"]
    assert ("autopilot_route_filed", {"status": "filed", "count": 5,
                                      "removed": 0}) in d.events


def _bad_cycle(plans, root, store):
    return _steps(plans, {"s1": ["s2"], "s2": ["s1"]})


def _bad_missing_plan(plans, root, store):
    steps = _steps(plans)
    steps[1]["plan"] = str(root / "goals" / "x" / "plans" / "nope.md")
    return steps


def _bad_outside(plans, root, store):
    steps = _steps(plans)
    outside = root.parent / "elsewhere.md"
    outside.write_text("# not mine\n")
    steps[0]["plan"] = str(outside)
    return steps


def _bad_no_plan(plans, root, store):
    steps = _steps(plans)
    steps[2]["plan"] = ""
    return steps


def _bad_unknown_dep(plans, root, store):
    return _steps(plans, {"s2": ["ghost"]})


def _bad_other_goal(plans, root, store):
    other, _ = store.create({"title": "Goal: Y", "kind": "goal",
                             "column_name": "in_progress", "root": str(root),
                             "project": "bob"})
    child, _ = store.create({"title": "alien", "goal_id": other["id"],
                             "root": str(root)})
    return _steps(plans, {"s2": [child["id"]]})


def _bad_duplicate_keys(plans, root, store):
    steps = _steps(plans)
    steps[1]["key"] = "s1"
    return steps


def _bad_same_plan(plans, root, store):
    steps = _steps(plans)
    steps[1]["plan"] = steps[0]["plan"]
    return steps


def _bad_too_many(plans, root, store):
    return _steps(_plans(root, 21))


def _bad_cap(plans, root, store):
    goal = [c for c in store.cards() if c["kind"] == "goal"][0]
    for n in range(38):
        store.create({"title": f"old {n}", "goal_id": goal["id"],
                      "root": str(root)})
    return _steps(plans)


@pytest.mark.asyncio
@pytest.mark.parametrize("make, status", [
    (_bad_cycle, "refused_cycle"),
    (_bad_missing_plan, "refused_plan"),
    (_bad_outside, "refused_plan"),
    (_bad_no_plan, "refused_shape"),
    (_bad_unknown_dep, "refused_dependency"),
    (_bad_other_goal, "refused_dependency"),
    (_bad_duplicate_keys, "refused_shape"),
    (_bad_same_plan, "refused_shape"),
    (_bad_too_many, "refused_shape"),
    (_bad_cap, "refused_cap"),
])
async def test_a_faulty_route_files_nothing(board_daemon, make, status):
    d, store, root = board_daemon
    _goal_card(store, root)
    plans = _plans(root, 3)
    steps = make(plans, root, store)
    before = len(store.cards())
    reply = await _route(d, steps)
    assert reply["ok"] is False and reply["detail"]
    assert len(store.cards()) == before, "nothing is put on the board"
    assert any(kind == "autopilot_route_filed" and det["status"] == status
               for kind, det in d.events), d.events


@pytest.mark.asyncio
async def test_a_caller_that_pilots_no_goal_is_refused(board_daemon):
    d, store, root = board_daemon
    _goal_card(store, root, session="someone-else")
    before = len(store.cards())
    reply = await _route(d, _steps(_plans(root, 2)))
    assert reply["ok"] is False
    assert "pilot" in reply["detail"]
    assert len(store.cards()) == before


@pytest.mark.asyncio
async def test_a_request_without_the_secret_is_refused(board_daemon):
    d, store, root = board_daemon
    _goal_card(store, root)
    before = len(store.cards())
    for secret in ("", "wrong"):
        reply = await _route(d, _steps(_plans(root, 2)), secret=secret)
        assert reply["ok"] is False
    assert len(store.cards()) == before


@pytest.mark.asyncio
async def test_a_keep_id_that_is_running_is_refused(board_daemon):
    d, store, root = board_daemon
    goal = _goal_card(store, root)
    running, _ = store.create({"title": "run", "goal_id": goal["id"],
                               "root": str(root), "column_name": "in_progress"})
    store.update(running["id"], {"link_state": "live"})
    before = len(store.cards())
    reply = await _route(d, _steps(_plans(root, 2)), keep=[running["id"]])
    assert reply["ok"] is False
    assert len(store.cards()) == before


def test_the_store_verb_is_all_or_nothing(tmp_path, monkeypatch):
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    try:
        goal, _ = store.create({"title": "G", "kind": "goal",
                                "column_name": "in_progress", "root": "/r"})
        calls = []
        real = store._outcome_seed

        def flaky(card, historical=False):
            calls.append(card["id"])
            if len(calls) == 3:
                raise RuntimeError("disk")
            return real(card, historical)

        monkeypatch.setattr(store, "_outcome_seed", flaky)
        before = len(store.cards())
        steps = [{"key": f"k{i}", "title": f"t{i}", "summary": "",
                  "plan": f"/r/{i}.md", "depends_on": []} for i in range(5)]
        with pytest.raises(RuntimeError):
            store.file_route(goal["id"], "/r", steps, [], "s1", NOW)
        assert len(store.cards()) == before
    finally:
        store.close()


def _routed_store(tmp_path):
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    goal, _ = store.create({"title": "Goal: X", "kind": "goal",
                            "column_name": "in_progress", "root": "/r"})
    steps = [{"key": f"k{i}", "title": f"t{i}", "summary": "",
              "plan": f"/r/{i}.md", "depends_on": []} for i in range(1, 6)]
    result, _ = store.file_route(goal["id"], "/r", steps, [], "s1", NOW)
    return store, goal, result["cards"]


def test_a_revision_closes_the_waiting_steps_it_drops(tmp_path):
    store, goal, cards = _routed_store(tmp_path)
    try:
        keep, run, done, drop = cards[0], cards[1], cards[2], cards[3]
        store.update(run["id"], {"column_name": "in_progress"},)
        store.update(run["id"], {"link_state": "live", "session_id": "r"},
                     bump=False)
        store.update(done["id"], {"column_name": "done"})
        plain, _ = store.create({"title": "plain", "goal_id": goal["id"],
                                 "root": "/r", "column_name": "backlog"})
        retire = [c["id"] for c in (drop, cards[4])]
        result, words = store.file_route(
            goal["id"], "/r",
            [{"key": "n", "title": "new", "summary": "", "plan": "/r/n.md",
              "depends_on": [keep["id"]]}], retire, "s1", NOW,
            note_author="bob")
        assert result is not None, words
        assert result["retired"] == retire
        for cid in retire:
            card = store.get(cid)
            assert card["column_name"] == "done"
            assert card["route_step"] == "replaced"
            notes = [m for m in store.messages(cid) if m["author"] == "bob"]
            assert len(notes) == 1 and "Replaced by a revision" in notes[0]["text"]
        for card in (keep, run, done, plain):
            now = store.get(card["id"])
            assert now["route_step"] != "replaced"
        assert store.get(keep["id"])["column_name"] == "backlog"
        assert store.get(run["id"])["column_name"] == "in_progress"
        assert store.get(plain["id"])["column_name"] == "backlog"
        new = result["cards"][0]
        assert new["route_step"] == "6", "places continue after the highest"
        assert new["blocked_by"] == keep["id"]
    finally:
        store.close()


def test_a_step_that_started_makes_the_whole_revision_refuse(tmp_path):
    store, goal, cards = _routed_store(tmp_path)
    try:
        store.update(cards[1]["id"], {"link_state": "dispatching"}, bump=False)
        before = len(store.cards())
        result, words = store.file_route(
            goal["id"], "/r",
            [{"key": "n", "title": "new", "summary": "", "plan": "/r/n.md",
              "depends_on": []}],
            [cards[0]["id"], cards[1]["id"]], "s1", NOW)
        assert result is None and words == store.ROUTE_MOVED_REFUSAL
        assert len(store.cards()) == before
        assert store.get(cards[0]["id"])["route_step"] == "1", \
            "the step retired first is put back with the rest"
        assert store.get(cards[0]["id"])["column_name"] == "backlog"
    finally:
        store.close()


def test_route_step_is_a_single_writer_column_and_not_writable():
    from dark_army_daemon import board
    assert board.SINGLE_WRITER["route_step"] == "file_route"
    assert "route_step" not in board.BoardStore._WRITABLE
    assert "route_step" not in board.REVISED_COLUMNS
    # `route_step` took no version of its own; v43 is the partner columns'.
    assert board.SCHEMA_VERSION == 45


# ── the walk ───────────────────────────────────────────────────────────


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d.board_dispatch_enabled = True
    d.board_autostart_enabled = True
    yield d


def _step(cid, place, column="backlog", deps=(), **kw):
    return _kid(cid, column, route_step=str(place),
                blocked_by="\n".join(deps), **kw)


def _merged(cid, place, **kw):
    return _step(cid, place, "done", worktree_branch=f"card/{cid}",
                 merge_state="merged", **kw)


def _walk(daemon, tmp_path, cards, passes=1):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    out = None
    for _ in range(passes):
        out = daemon._goal_decision([goal] + cards, active=set(), now=NOW)
    return out


def test_routed_done_does_not_wake(daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    before = [_step("a", 1, "in_progress", link_state="live"),
              _step("b", 2, deps=["a"])]
    daemon._goal_decision([goal] + before, active={"a"}, now=NOW)
    after = [_merged("a", 1), _step("b", 2, deps=["a"])]
    starts, wakes = daemon._goal_decision([goal] + after, active=set(),
                                          now=NOW)
    assert wakes == [], "a merged step costs no pilot wake"
    assert starts == ["b"], "the next step starts by itself"


def test_a_non_routed_goal_still_wakes_on_every_done_card(daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    daemon._goal_decision([goal, _kid("a", "in_progress", link_state="live")],
                          active={"a"}, now=NOW)
    done = _kid("a", "done", worktree_branch="card/a", merge_state="merged",
                close_note="all good")
    starts, wakes = daemon._goal_decision([goal, done, _kid("b")],
                                          active=set(), now=NOW)
    assert starts == ["b"]
    assert wakes == [("pilot", 'AUTOPILOT: the card "card a" is done: '
                      'all good Update progress.md, then file the next '
                      'cards or finish the goal (finishing writes a dated pilot '
                      'lesson first).')]


def test_a_non_routed_goal_still_holds_whole_while_a_card_is_stopped(
        daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    cards = [_kid("a", "in_progress", link_state="ended"), _kid("b")]
    assert daemon._goal_decision([goal] + cards, active=set(),
                                 now=NOW)[0] == []


def test_a_stopped_step_wakes_once_and_holds_only_its_dependents(
        daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    live = [_step("a", 1, "in_progress", link_state="live"),
            _step("b", 2, deps=["a"]), _step("c", 3, deps=["b"]),
            _step("d", 4)]
    daemon._goal_decision([goal] + live, active={"a"}, now=NOW)
    ended = [_step("a", 1, "in_progress", link_state="ended")] + live[1:]
    starts, wakes = daemon._goal_decision([goal] + ended, active=set(),
                                          now=NOW)
    assert starts == ["d"], "b and c build on a; d does not"
    assert wakes == [("pilot", goals.ROUTE_STOPPED.format(title="card a"))]
    _, wakes = daemon._goal_decision([goal] + ended, active=set(), now=NOW)
    assert wakes == [], "once"


def test_a_live_step_still_holds_every_other_start(daemon, tmp_path):
    starts, wakes = _walk(daemon, tmp_path, [
        _step("a", 1, "in_progress", link_state="live"), _step("b", 2)])
    assert starts == []


def test_a_queued_or_unmerged_step_still_holds_the_goal(daemon, tmp_path):
    assert _walk(daemon, tmp_path, [
        _step("a", 1, queue_state="queued"), _step("b", 2)])[0] == []
    assert _walk(daemon, tmp_path, [
        _step("a", 1, "done", worktree_branch="card/a", merge_state=""),
        _step("b", 2)])[0] == [], "its merge is still to come"


def test_a_parked_step_holds_only_its_dependents(daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    quiet = [_step("a", 1, "in_progress", link_state="live"),
             _step("b", 2, deps=["a"]), _step("c", 3)]
    daemon._goal_decision([goal] + quiet, active={"a"}, now=NOW)
    parked = [_step("a", 1, "in_progress", link_state="live",
                    decision_question="q")] + quiet[1:]
    starts, wakes = daemon._goal_decision([goal] + parked, active={"a"},
                                          now=NOW)
    assert starts == ["c"]
    assert len(wakes) == 1 and "waiting for the person's decision" in wakes[0][1]


def test_a_merge_left_to_the_person_wakes_once_and_holds_dependents_only(
        daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    pending = [_step("a", 1, "done", worktree_branch="card/a", merge_state=""),
               _step("b", 2, deps=["a"]), _step("c", 3)]
    daemon._goal_decision([goal] + pending, active=set(), now=NOW)
    conflict = [_step("a", 1, "done", worktree_branch="card/a",
                      merge_state="conflict")] + pending[1:]
    starts, wakes = daemon._goal_decision([goal] + conflict, active=set(),
                                          now=NOW)
    assert starts == ["c"]
    assert wakes == [("pilot", goals.ROUTE_MERGE_HELD.format(title="card a"))]
    assert daemon._goal_decision([goal] + conflict, active=set(),
                                 now=NOW)[1] == []


def test_a_stop_before_its_last_try_still_holds_the_goal(daemon, tmp_path):
    cards = [_step("a", 1, "done", worktree_branch="card/a", merge_state="",
                   review_verdict="stop"), _step("b", 2)]
    assert _walk(daemon, tmp_path, cards)[0] == []
    daemon._goal_merge_tries = {"a": (daemon.GOAL_STOP_TRIES, NOW)}
    assert _walk(daemon, tmp_path, cards)[0] == ["b"], "its tries are spent"


def test_ready_follows_route_place_not_board_order(daemon, tmp_path):
    cards = [_step("late", 3, priority="9"), _step("first", 1),
             _step("mid", 2)]
    assert _walk(daemon, tmp_path, cards)[0] == ["first"]


def test_the_route_end_wakes_once_when_everything_is_merged(
        daemon, tmp_path):
    cards = [_merged("a", 1), _merged("b", 2, close_note="x")]
    _walk(daemon, tmp_path, cards)
    assert daemon._goal_pilot_nudges == [
        ("pilot", "g1", (frozenset({"a", "b"}), frozenset()),
         goals.ROUTE_END_DONE)]
    key = daemon._goal_pilot_nudges[0][2]
    daemon._goal_nudged = {"g1": key}
    _walk(daemon, tmp_path, cards)
    assert daemon._goal_pilot_nudges == [], "not again on the next pass"
    more = cards + [_merged("c", 3)]
    _walk(daemon, tmp_path, more)
    assert len(daemon._goal_pilot_nudges) == 1, "the key changed"


def test_a_held_route_end_names_the_stuck_steps(daemon, tmp_path):
    cards = [_step("a", 1, "in_progress", link_state="ended", title="Alpha"),
             _step("b", 2, deps=["a"])]
    _walk(daemon, tmp_path, cards)
    (pilot, gid, key, line), = daemon._goal_pilot_nudges
    assert line == goals.ROUTE_END_HELD.format(n=1, titles='"Alpha"')


def test_a_routed_goal_with_no_pilot_walks_on_and_relaunches_only_when_done(
        daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path), session_id="")
    starts, _ = daemon._goal_decision(
        [goal, _step("a", 1)], active=set(), now=NOW)
    assert starts == ["a"]
    assert daemon._goal_pilot_relaunches == []
    daemon._goal_decision([goal, _merged("a", 1)], active=set(), now=NOW)
    assert daemon._goal_pilot_relaunches == ["g1"]


def test_a_step_cooling_off_is_not_an_exhausted_route(daemon, tmp_path):
    daemon._goal_attempts = {"a": NOW - 5}
    _walk(daemon, tmp_path, [_step("a", 1)])
    assert daemon._goal_pilot_nudges == []


def test_transitions_are_kept_unfiltered_for_the_watch(daemon, tmp_path):
    _reading(daemon, 10)
    goal = _goal(plan_path=_charter_file(tmp_path))
    daemon._goal_decision([goal, _step("a", 1, "in_progress",
                                       link_state="live")],
                          active={"a"}, now=NOW)
    daemon._goal_decision([goal, _merged("a", 1)], active=set(), now=NOW)
    assert [(k["id"], what) for _g, k, what in daemon._goal_transitions] == [
        ("a", "done")]


# ── analytics ──────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_delivered_wake_is_counted_and_a_busy_one_is_not(
        daemon, monkeypatch, tmp_path):
    logged = []
    goal = _goal(plan_path=_charter_file(tmp_path))
    outcomes = iter(["busy", "delivered"])

    async def call(verb, *args, **kw):
        return goal if verb == "get" else []

    async def reach(session_id, line):
        return next(outcomes)

    monkeypatch.setattr(daemon, "_board_call", call)
    monkeypatch.setattr(daemon, "_reach_goal_pilot", reach)
    daemon._event_log = object()
    monkeypatch.setattr(daemon, "_log_event",
                        lambda kind, **fields: logged.append(
                            (kind, fields["detail"])))
    line = goals.ROUTE_STOPPED.format(title="x")
    daemon._goal_wake_meta = {("pilot", line): ("g1", "stopped", "route")}
    daemon._goal_wakes = [("pilot", line)]
    await daemon._flush_goal_starts()
    assert logged == [], "a busy wake is held, not counted"
    assert daemon._goal_wakes == [("pilot", line)]
    await daemon._flush_goal_starts()
    assert logged == [("autopilot_pilot_woken", {
        "kind": "stopped", "mode": "route", "status": "delivered"})]


def test_the_two_new_diary_kinds_send_only_enums_and_counts():
    assert analytics.event_from_diary("autopilot_pilot_woken", {
        "detail": {"kind": "stopped", "mode": "route", "status": "typed",
                   "title": "Add the secret"}}) == (
        "autopilot_pilot_woken",
        {"kind": "stopped", "mode": "route", "status": "typed"})
    event, props = analytics.event_from_diary("autopilot_route_filed", {
        "detail": {"status": "refused_cycle", "count": 0, "removed": 2,
                   "title": "x y z"}})
    assert event == "autopilot_route_filed"
    assert props == {"status": "refused_cycle", "count": 0, "removed": 2}
    event, props = analytics.event_from_diary("card_merged", {
        "detail": {"mode": "goal_route", "trunk": "main"}})
    assert props == {"mode": "goal_route"}


def test_route_helpers():
    assert goals.route_place({"route_step": "3"}) == 3
    assert goals.route_place({"route_step": "replaced"}) is None
    assert goals.route_place({}) is None
    assert goals.route_replaced({"route_step": "replaced"})
    assert goals.has_route([{"route_step": "1"}])
    assert not goals.has_route([{"route_step": ""}, {}])


def test_the_goal_line_leaves_replaced_steps_out_of_the_counts():
    kids = [_kid("a", "done"), _kid("b"),
            _kid("c", "done", route_step="replaced")]
    line = goals.goal_line(_goal(), kids, {}, None, None, now=NOW)
    assert "1 of 2 done" in line
    plain = goals.goal_line(_goal(), kids[:2], {}, None, None, now=NOW)
    assert "1 of 2 done" in plain
    assert board_queue.decision_pending(_goal()) is False
    assert time.time() > 0


# ── the repair dispatch: guard, in-memory preparing, clamps, dependants ──


@pytest.mark.asyncio
async def test_a_stale_attribution_guard_files_nothing(board_daemon,
                                                       monkeypatch):
    d, store, root = board_daemon
    _goal_card(store, root)
    monkeypatch.setattr(d, "_board_author_guard", lambda port: (lambda: False))
    before = len(store.cards())
    reply = await _route(d, _steps(_plans(root, 2)))
    assert reply == {"ok": False,
                     "detail": "Dark Army could not tell which session asked"}
    assert len(store.cards()) == before
    assert ("autopilot_route_filed", {"status": "refused_not_pilot",
                                      "count": 0, "removed": 0}) in d.events


@pytest.mark.asyncio
async def test_a_step_preparing_its_folder_is_never_retired(board_daemon):
    d, store, root = board_daemon
    goal = _goal_card(store, root)
    assert (await _route(d, _steps(_plans(root, 2))))["ok"]
    first = [c for c in store.cards() if c["goal_id"] == goal["id"]][0]
    # Memory only: the store's WHERE cannot see it, so the handler must.
    real = d._route_waiting
    d._route_waiting = lambda card, preparing=(): real(card, ())
    d._worktree_preparing = {first["id"]: {}}
    reply = await _route(d, _steps(_plans(root, 1)[:1]))
    assert reply["ok"] is False
    assert store.get(first["id"])["route_step"] != "replaced"
    assert any(det.get("status") == "refused_moved" for _k, det in d.events)


@pytest.mark.asyncio
async def test_the_handler_clamps_what_the_channel_script_would(board_daemon):
    d, store, root = board_daemon
    goal = _goal_card(store, root)
    plans = _plans(root, 2)
    steps = _steps(plans)
    steps[0]["title"] = "t" * 500
    steps[0]["summary"] = "s" * 900
    steps[1]["depends_on"] = ["s1"] * 40
    reply = await _route(d, steps)
    assert reply["ok"] is True, reply
    kids = {int(c["route_step"]): c for c in store.cards()
            if c["goal_id"] == goal["id"]}
    assert len(kids[1]["title"]) == 120 and len(kids[1]["summary"]) == 400
    odd = await _route(d, _steps(_plans(root, 3)[2:3]), keep=["x" * 500] * 50)
    assert odd["ok"] is False and len(odd["detail"]) < 300, \
        "a forged keep list is clipped, then refused as no waiting step"
    many = _steps(_plans(root, 3)[:2])
    many[0]["depends_on"] = [f"d{i}" for i in range(30)]
    refused = await _route(d, many)
    assert refused["ok"] is False


@pytest.mark.asyncio
async def test_a_revision_cannot_replace_what_a_kept_step_waits_on(
        board_daemon):
    d, store, root = board_daemon
    goal = _goal_card(store, root)
    plans = _plans(root, 4)
    assert (await _route(d, _steps(plans[:3], {"s2": ["s1"],
                                               "s3": ["s2"]})))["ok"]
    kids = {int(c["route_step"]): c for c in store.cards()
            if c["goal_id"] == goal["id"]}
    # Replace step 1, keep step 2 (which waits on it) and step 3.
    keep = [kids[2]["id"], kids[3]["id"]]
    before = len(store.cards())
    reply = await _route(d, _steps(plans[3:4]), keep=keep)
    assert reply["ok"] is False
    assert "replace" in reply["detail"]
    assert len(store.cards()) == before
    assert store.get(kids[1]["id"])["route_step"] == "1"
    assert any(det.get("status") == "refused_dependency"
               for _k, det in d.events)


def test_the_held_route_end_names_an_unmet_dependency_with_no_stuck_step(
        daemon, tmp_path, monkeypatch):
    cards = [_step("a", 1, deps=["x"])]
    monkeypatch.setattr(daemon, "_unmet_dependencies",
                        lambda *a, **k: True)
    _walk(daemon, tmp_path, cards)
    (pilot, gid, key, line), = daemon._goal_pilot_nudges
    assert "an unmet dependency" in line and "()" not in line


def test_wake_meta_survives_a_concurrent_pop_and_trims_the_oldest(daemon):
    daemon._remember_wake_meta({("p", "l0"): ("g", "done", "cards")})
    assert daemon._pop_wake_meta(("p", "l0")) == ("g", "done", "cards")
    daemon._remember_wake_meta({("p", f"l{i}"): ("g", "x", "route")
                                for i in range(250)})
    store = daemon._goal_wake_meta
    assert len(store) == 200
    assert ("p", "l249") in store and ("p", "l0") not in store
    assert ("p", "l49") not in store and ("p", "l50") in store
    assert daemon._pop_wake_meta(("p", "nope")) is None


@pytest.mark.asyncio
async def test_a_route_with_one_big_step_files_nothing_and_names_it(
        board_daemon):
    d, store, root = board_daemon
    goal = _goal_card(store, root)
    plans = _plans(root, 2)
    listed = "".join(f"{n}. Thing {n}.\n" for n in range(1, 10))
    with open(plans[1], "w") as handle:
        handle.write("# Step 2\n\n## How I'll build it\n\n" + listed)
    reply = await _route(d, _steps(plans))
    assert reply["ok"] is False
    assert '"s2"' in reply["detail"] and "9 things to build" in reply["detail"]
    assert "Nothing was filed" in reply["detail"]
    assert "split_card" not in reply["detail"]
    assert [c for c in store.cards() if c["goal_id"] == goal["id"]] == []
    assert ("autopilot_route_filed", {"status": "refused_size", "count": 0,
                                      "removed": 0}) in d.events


@pytest.mark.asyncio
@pytest.mark.parametrize("raised, filed", [(True, True), (False, False)])
async def test_card_limit_of_the_goal_bounds_the_route(board_daemon, raised,
                                                       filed):
    d, store, root = board_daemon
    goal = _goal_card(store, root)
    for n in range(38):
        store.create({"title": f"old {n}", "goal_id": goal["id"],
                      "root": str(root)})
    if raised:
        store.set_goal_card_limit(goal["id"], 60)
    before = len(store.cards())
    reply = await _route(d, _steps(_plans(root, 3)))
    assert reply["ok"] is filed, reply
    assert len(store.cards()) == before + (3 if filed else 0)
    if not filed:
        assert "may file 40" in reply["detail"]
        assert [(k, f["status"]) for k, f in d.events] == [
            ("autopilot_route_filed", "refused_cap")]


def test_card_limit_the_store_refuses_past_max_children(tmp_path):
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    try:
        goal, _ = store.create({"title": "G", "kind": "goal",
                                "column_name": "in_progress", "root": "/r"})
        steps = [{"key": f"k{i}", "title": f"t{i}", "summary": "",
                  "plan": f"/r/{i}.md", "depends_on": []} for i in range(3)]
        result, words = store.file_route(goal["id"], "/r", steps, [], "s1",
                                         NOW, max_children=2)
        assert result is None
        assert words == goals.limit_refusal(0, 3, "the route", 2)
        assert len(store.cards()) == 1
    finally:
        store.close()
