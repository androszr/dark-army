"""Review & merge on a Done card: a finished assistant still in its terminal,
the queue of presses in one project, and the rounds when the main line
overtakes a SHIP.

Split out of `test_review_merge.py` so the two run side by side; built on
`test_merge_card.py`'s seams (a real `BoardStore` on a temp file, a real git
repository, `dispatch.spawn_local` stubbed). Helpers stay in their modules and
are imported here.
"""

from __future__ import annotations

import importlib.util
import os
import time
from pathlib import Path

import pytest

from dark_army_daemon import dispatch, input_draft, merges
from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    _done_card, _git, _make, _settle, _stub_spawn, _template_repo, daemon, repo)
from tests.test_review_merge import (  # noqa: F401  (fixtures and helpers)
    _armed, _gone, _open_check_card, _ship_round, _sitting, _snap, _stub_close)
from tests.test_review_merge_restart import _forget

TOOL = Path(__file__).resolve().parents[2] / "tools" / "suite_lock.py"


# -- The card's own assistant finished but still sits in its terminal --

@pytest.mark.asyncio
async def test_review_merge_closes_a_finished_assistant_then_starts(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    closed = _stub_close(d, monkeypatch)
    card = await _done_card(d, store, repo)
    _sitting(d, store, card)
    ok, detail = await d.review_merge_card(card["id"])
    assert (ok, detail) == (True, merges.CLOSING_FINISHED_NOTE)
    assert closed == ["own-1"] and opened == []
    snap = _snap(d, store, card["id"])
    assert snap["review_merge_running"] is True
    assert snap["merge_line"] == merges.CLOSING_FINISHED_LINE
    assert snap["review_merge_offered"] is False
    # A second press while it closes changes nothing.
    assert (await d.review_merge_card(card["id"]))[1] \
        == merges.CLOSING_FINISHED_NOTE
    assert closed == ["own-1"]
    # Still open: nothing starts.
    await d._flush_card_press_waiting()
    assert opened == [] and card["id"] in d._card_press_waiting
    # Gone: the review starts once.
    _gone(d, store, card)
    await d._flush_card_press_waiting()
    assert len(opened) == 1
    assert d._consults[card["id"]]["purpose"] == "review_merge"
    assert card["id"] not in d._card_press_waiting
    await d._flush_card_press_waiting()
    assert len(opened) == 1


@pytest.mark.asyncio
async def test_a_working_assistant_is_never_closed(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    closed = _stub_close(d, monkeypatch)
    card = await _done_card(d, store, repo)
    _sitting(d, store, card, "running")
    assert await d.review_merge_card(card["id"]) \
        == (False, merges.CARD_LIVE_REFUSAL)
    assert await d.merge_card(card["id"]) \
        == (False, merges.CARD_LIVE_REFUSAL)
    assert closed == [] and opened == []
    assert not d._card_press_waiting


@pytest.mark.asyncio
async def test_a_flagged_finished_step_is_reviewed_after_a_restart(
        daemon, repo, monkeypatch):
    """28 Dec 2026: Dark Army restarted as a step finished; its agent came
    back flagged as waiting and the goal's merge never began."""
    d, store = daemon
    d.board_dispatch_enabled = d.board_autostart_enabled = True
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    closed = _stub_close(d, monkeypatch)
    goal = _make(store, repo, title="Goal: x", kind="goal",
                 column_name="in_progress")
    card = await _done_card(d, store, repo, goal_id=goal["id"])
    _sitting(d, store, card, "waiting")
    d._agents_snapshot_cache["waiting"][0]["waiting_reason"] = "turn"
    d._session_states["own-1"] = {
        "state": "idle", "provider": "claude",
        "last_event_monotonic": time.monotonic() - 60}
    # Its hosted terminal, the input box empty.
    monkeypatch.setattr(d, "_draft_handle", lambda sid, handle="": "h1")
    monkeypatch.setattr(d, "_read_input_box",
                        lambda h: input_draft.Reading(input_draft.EMPTY))
    await d._save_review_merge_state()
    _forget(d)
    d._restore_review_merge_state()

    async def goal_pass():
        d._goal_merge_candidates = d._goal_merge_picks(store.cards())
        await d._flush_goal_merges()

    await goal_pass()
    assert closed == ["own-1"] and opened == []
    await goal_pass()
    assert closed == ["own-1"]
    _gone(d, store, card)
    await d._flush_card_press_waiting()
    assert len(opened) == 1
    assert d._consults[card["id"]]["purpose"] == "review_merge"


@pytest.mark.asyncio
async def test_a_refused_close_refuses_the_press_in_its_words(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    _sitting(d, store, card)

    async def refuse(session_id, **kw):
        return False, "It is asking a permission question."

    monkeypatch.setattr(d, "close_session_terminal", refuse)
    assert await d.review_merge_card(card["id"]) \
        == (False, "It is asking a permission question.")
    assert not d._card_press_waiting


@pytest.mark.asyncio
async def test_merge_closes_a_finished_assistant_then_merges(
        daemon, repo, monkeypatch):
    d, store = daemon
    closed = _stub_close(d, monkeypatch)
    card = await _done_card(d, store, repo)
    _sitting(d, store, card)
    ok, detail = await d.merge_card(card["id"])
    assert (ok, detail) == (True, merges.CLOSING_FINISHED_NOTE)
    assert closed == ["own-1"]
    snap = _snap(d, store, card["id"])
    assert snap["merge_offered"] is False
    assert "review_merge_running" not in snap
    _gone(d, store, card)
    await d._flush_card_press_waiting()
    await _settle(d)
    assert store.get(card["id"])["merge_state"] == "merged"
    assert not d._card_press_waiting


@pytest.mark.asyncio
@pytest.mark.parametrize("verb", ["review_merge", "merge"])
async def test_an_assistant_already_gone_inside_the_grace_waits_not_refuses(
        daemon, repo, monkeypatch, verb):
    """28 Nov 2026: three Done cards whose terminals were already closed
    still read `live` for `BOARD_SESSION_GRACE`; Review & merge all refused
    each as "still running" with nothing left to close."""
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    closed = _stub_close(d, monkeypatch)
    card = await _done_card(d, store, repo)
    store.update(card["id"], {"link_state": "live", "session_id": "own-1"},
                 bump=False)
    d._agents_snapshot_cache = {}
    press = d.review_merge_card if verb == "review_merge" else d.merge_card
    ok, detail = await press(card["id"])
    assert (ok, detail) == (True, merges.CLOSING_FINISHED_NOTE)
    assert closed == [] and opened == []
    assert card["id"] in d._card_press_waiting
    # Still `live` on the board: the press keeps waiting.
    await d._flush_card_press_waiting()
    assert card["id"] in d._card_press_waiting
    # The grace runs out and the link turns `ended`: the press runs.
    _gone(d, store, card)
    await d._flush_card_press_waiting()
    await _settle(d)
    assert card["id"] not in d._card_press_waiting
    if verb == "review_merge":
        assert d._consults[card["id"]]["purpose"] == "review_merge"
    else:
        assert store.get(card["id"])["merge_state"] == "merged"


@pytest.mark.asyncio
async def test_a_live_link_with_a_session_in_the_folder_still_refuses(
        daemon, repo, monkeypatch):
    """The wait is only for a link whose session has gone: one working in
    the card's folder keeps the refusal."""
    d, store = daemon
    closed = _stub_close(d, monkeypatch)
    card = await _done_card(d, store, repo)
    store.update(card["id"], {"link_state": "live", "session_id": "own-1"},
                 bump=False)
    d._agents_snapshot_cache = {"running": [
        {"session_id": "other-2", "cwd": card["worktree_path"]}]}
    assert await d.review_merge_card(card["id"]) \
        == (False, merges.CARD_LIVE_REFUSAL)
    assert closed == [] and not d._card_press_waiting


@pytest.mark.asyncio
async def test_a_terminal_that_never_closes_stops_in_words(
        daemon, repo, monkeypatch):
    d, store = daemon
    _stub_close(d, monkeypatch)
    card = await _done_card(d, store, repo)
    _sitting(d, store, card)
    await d.review_merge_card(card["id"])
    d._card_press_waiting[card["id"]]["since"] = (
        time.time() - merges.CLOSING_FINISHED_WAIT_SECONDS - 1)
    d._review_merge_auto = {card["id"]: 0}      # a SHIP's own merge waited
    await d._flush_card_press_waiting()
    assert not d._card_press_waiting
    row = store.get(card["id"])
    assert row["merge_state"] == "blocked"
    assert row["merge_note"] == merges.CLOSING_FINISHED_TIMEOUT_NOTE
    assert d._merge_stop_now(row)               # over, so it can be listed


@pytest.mark.asyncio
async def test_three_presses_in_one_project_each_start_in_turn(
        daemon, repo, monkeypatch):
    """The 15 Nov report: three Review & merge presses, one review ran and
    another stopped on "another card in this project is already starting".
    Each now waits its turn and starts once the one before has bound."""
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    closed = _stub_close(d, monkeypatch)
    cards = [await _done_card(d, store, repo, title=f"card {n}",
                              file=f"f{n}.txt") for n in range(3)]
    rows = []
    for n, card in enumerate(cards):
        sid = f"own-{n}"
        store.update(card["id"], {"link_state": "live", "session_id": sid},
                     bump=False)
        rows.append({"session_id": sid, "cwd": card["worktree_path"]})
    d._agents_snapshot_cache = {"sleeping": rows}
    for card in cards:
        assert (await d.review_merge_card(card["id"]))[0] is True
    assert sorted(closed) == ["own-0", "own-1", "own-2"]
    for card in cards:
        store.update(card["id"], {"link_state": "ended"}, bump=False)
    d._agents_snapshot_cache = {}
    started: list = []
    for _round in range(3):
        await d._flush_card_press_waiting()
        # One at a time: a bound helper still holds the project's turn.
        for cid, entry in d._consults.items():
            if not entry.get("session_id"):
                entry["session_id"] = f"bound-{cid[:4]}"
                started.append(cid)
        assert len(opened) == len(started) == _round + 1
        await d._flush_card_press_waiting()
        assert len(opened) == _round + 1
        # The helper answers STOP and retires: the next may start.
        d._consults.pop(started[-1])
    assert started == [c["id"] for c in cards]   # first come, first served
    assert not d._card_press_waiting
    for card in cards:
        assert store.get(card["id"])["merge_state"] in ("", None)


@pytest.mark.asyncio
async def test_a_queued_review_says_its_place_and_never_times_out(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    first = await _done_card(d, store, repo, title="one", file="a.txt")
    second = await _done_card(d, store, repo, title="two", file="b.txt")
    third = await _done_card(d, store, repo, title="three", file="c.txt")
    assert (await d.review_merge_card(first["id"]))[0] is True
    for card in (second, third):
        ok, detail = await d.review_merge_card(card["id"])
        assert (ok, detail) == (True, merges.REVIEW_MERGE_QUEUED_NOTE)
    snap = _snap(d, store, third["id"])
    assert snap["merge_line"] == merges.REVIEW_MERGE_PLACE_LINE.format("2nd")
    assert snap["review_merge_place"] == 2
    assert snap["review_merge_running"] is True
    assert _snap(d, store, second["id"])["review_merge_place"] == 1
    assert "review_merge_place" not in _snap(d, store, first["id"])
    # A long first run (bound, so no launch holds the project) does not
    # drop the cards behind it, however long it takes.
    d._consults[first["id"]]["session_id"] = "rm-1"
    for card in (second, third):
        d._card_press_waiting[card["id"]]["since"] -= (
            merges.REVIEW_MERGE_WAIT_SECONDS + 60)
    await d._flush_card_press_waiting()
    assert set(d._card_press_waiting) == {second["id"], third["id"]}
    assert store.get(second["id"])["merge_state"] in ("", None)
    assert len(opened) == 1
    # A merge of the project under way is a wait too, never a stop.
    d._consults.pop(first["id"])
    d._merging = {first["id"]: {"root": dispatch.normalise_root(
        first["root"]), "since": time.time(), "token": "t"}}
    await d._flush_card_press_waiting()
    assert set(d._card_press_waiting) == {second["id"], third["id"]}
    assert len(opened) == 1
    # The person takes the head out; the next moves up and starts.
    ok, detail = await d.unqueue_card(second["id"])
    assert (ok, detail) == (True, merges.REVIEW_MERGE_UNQUEUED_NOTE)
    assert _snap(d, store, third["id"])["review_merge_place"] == 1
    d._merging = {}
    await d._flush_card_press_waiting()
    assert len(opened) == 2 and third["id"] in d._consults
    assert not d._card_press_waiting
    assert second["id"] not in d._consults


@pytest.mark.asyncio
async def test_a_head_held_by_its_own_blocker_does_not_freeze_the_line(
        daemon, repo, monkeypatch):
    """The head of the line kept from starting by something of its own (a
    terminal in its worktree) waits `CLOSING_FINISHED_WAIT_SECONDS` from
    when it first blocked, then stops with words, and the next card starts.
    Only another card's turn is an untimed wait."""
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    first = await _done_card(d, store, repo, title="one", file="a.txt")
    second = await _done_card(d, store, repo, title="two", file="b.txt")
    third = await _done_card(d, store, repo, title="three", file="c.txt")
    assert (await d.review_merge_card(first["id"]))[0] is True
    for card in (second, third):
        assert (await d.review_merge_card(card["id"]))[0] is True
    d._consults.pop(first["id"])
    real_gate = d._merge_gate_sync

    def gate(card, **kw):
        if card["id"] == second["id"]:
            return merges.CARD_LIVE_REFUSAL, "", "", ""
        return real_gate(card, **kw)
    monkeypatch.setattr(d, "_merge_gate_sync", gate)
    # Long in line already: the clock starts at the block, not the press.
    d._card_press_waiting[second["id"]]["since"] -= 10_000
    await d._flush_card_press_waiting()
    assert set(d._card_press_waiting) == {second["id"], third["id"]}
    assert len(opened) == 1
    d._card_press_waiting[second["id"]]["held_since"] -= (
        merges.CLOSING_FINISHED_WAIT_SECONDS + 1)
    await d._flush_card_press_waiting()
    assert second["id"] not in d._card_press_waiting
    assert store.get(second["id"])["merge_state"] == "blocked"
    await d._flush_card_press_waiting()
    assert third["id"] in d._consults and len(opened) == 2


@pytest.mark.asyncio
async def test_a_held_press_is_not_repeated_while_nothing_moves(
        daemon, repo, monkeypatch):
    """Each repeat ran git and rebuilt the whole board, for every card in the
    line, on every agents push (26 Dec 2026). A still line does neither; a
    moved branch, a freed turn or `PRESS_RETRY_SECONDS` presses again."""
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    first = await _done_card(d, store, repo, title="one", file="a.txt")
    second = await _done_card(d, store, repo, title="two", file="b.txt")
    for card in (first, second):
        assert (await d.review_merge_card(card["id"]))[0] is True
    d._consults[first["id"]]["session_id"] = "rm-1"
    presses, published = [], []
    real_press, real_publish = d.review_merge_card, d._publish_board

    async def press(cid, **kw):
        presses.append(cid)
        return await real_press(cid, **kw)

    async def publish():
        published.append(1)
        await real_publish()
    monkeypatch.setattr(d, "review_merge_card", press)
    monkeypatch.setattr(d, "_publish_board", publish)
    await d._flush_card_press_waiting()
    settled = len(published)
    for _ in range(5):
        await d._flush_card_press_waiting()
    assert presses == [second["id"]]
    assert len(published) == settled
    # A branch of the project moved: asked again, and still no board frame.
    _git(repo, "branch", "elsewhere")
    await d._flush_card_press_waiting()
    assert len(presses) == 2 and len(published) == settled
    # The bound on what the mark cannot see.
    monkeypatch.setattr(d, "PRESS_RETRY_SECONDS", 0.0)
    await d._flush_card_press_waiting()
    assert len(presses) == 3
    monkeypatch.setattr(d, "PRESS_RETRY_SECONDS", 30.0)
    # The turn comes free: it starts on the very next push.
    d._consults.pop(first["id"])
    await d._flush_card_press_waiting()
    assert second["id"] in d._consults
    assert not d._card_press_waiting


def test_ordinal_words():
    assert [merges.ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22)] \
        == ["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st",
            "22nd"]


@pytest.mark.asyncio
async def test_the_done_view_token_moves_with_merge_work(
        daemon, repo, monkeypatch):
    """The 15 Nov phone report: merged cards still drew the merge icon,
    because the phone's held Done column refetches only when the view token
    moves, and a merge (no revision step) never moved it."""
    d, store = daemon
    _stub_spawn(d, monkeypatch, repo, [])
    card = await _done_card(d, store, repo)
    cid = card["id"]

    def token():
        return d._done_view_now(store.done_tokens()[2])

    t0 = token()
    store.record_merge(cid, "merged", "Merged.")
    t1 = token()
    assert t1 != t0
    store.clear_worktree(cid, branch=True)
    t2 = token()
    assert t2 != t1
    d._card_press_waiting = {cid: {"verb": "review_merge", "why": "queued"}}
    t3 = token()
    assert t3 != t2
    d._card_press_waiting = {}
    assert token() == t2
    # The frame and the archive page stamp the same token, or a phone
    # would refetch the archive on every frame.
    d._card_press_waiting = {cid: {"verb": "merge"}}
    assert d._build_board_state()["done_view_token"] \
        == d.done_archive_cards()["done_view_token"] == token()


@pytest.mark.asyncio
async def test_a_new_review_merge_clears_an_earlier_stop(
        daemon, repo, monkeypatch):
    d, store = daemon
    _stub_spawn(d, monkeypatch, repo, [])
    card = await _done_card(d, store, repo)
    store.record_merge(card["id"], "blocked", "Stopped: something earlier")
    ok, _detail = await d.review_merge_card(card["id"])
    assert ok
    assert store.get(card["id"])["merge_state"] == ""
    assert "merge_line" not in _snap(d, store, card["id"])


@pytest.mark.asyncio
async def test_review_merge_needs_no_live_session_or_window_only_enrolment(
        daemon, repo, monkeypatch):
    """An enrolled project with nothing running in it is dispatchable: the
    real `_known_project_roots` (no stub) reads the ledger, and the run opens
    through the own spawner. "Review & merge all" presses this same verb per
    card, so it rides the same rule."""
    from dark_army_daemon import enrollment
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    monkeypatch.undo()  # drop the roots stub; keep the fixtures' own wiring
    monkeypatch.setattr(dispatch, "resolve_executable", lambda tool: f"/bin/{tool}")

    async def accept(spawn_root, argv, name, **kw):
        opened.append({"root": spawn_root, "kw": dict(kw)})
        return True, "opened", 4242

    monkeypatch.setattr(dispatch, "spawn_local", accept)
    card, _path = await _open_check_card(d, store, repo)
    d._agents_snapshot_cache = {}
    real = os.path.realpath(repo)
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: {real})
    assert real in d._known_project_roots()
    ok, detail = await d.review_merge_card(card["id"])
    assert ok, detail
    assert len(opened) == 1  # through `spawn_local`, the own terminal


# --- the main line overtakes a SHIP ---------------------------------------------


def test_the_orders_bring_the_main_line_in_before_the_review():
    prompt = dispatch.review_merge_prompt(
        {"title": "t"}, branch="card/x", trunk="main", worktree="/w")
    assert "`git merge main`" in prompt
    assert prompt.index("`git merge main`") < prompt.index("/review card/x")
    retry = dispatch.review_merge_prompt(
        {"title": "t"}, branch="card/x", trunk="main", worktree="/w",
        retry_note="Merge needs you: conflicts in a.txt.")
    assert "already reviewed and said SHIP" in retry
    assert "conflicts in a.txt" in retry and "`git merge main`" in retry
    assert "/review card/x" not in retry
    assert retry.rstrip().endswith("bob-tldr or bob-actions blocks.")


def _orders(project_name="t", **kw):
    return dispatch.review_merge_prompt(
        {"title": project_name}, branch="card/x", trunk="main",
        worktree="/w", **kw)


def test_both_rounds_say_when_to_test():
    """Small runs while fixing, then each suite whole, once, on the last
    commit; the text is in the order of the work."""
    first, retry = _orders(), _orders(retry_note="Merge needs you: moved.")
    for prompt in (first, retry):
        assert dispatch.REVIEW_TEST_ORDERS in prompt
        assert "Run the tests the project" not in prompt
        assert (prompt.index("`git merge main`")
                < prompt.index("Commit the fixes on the card branch")
                < prompt.index(dispatch.REVIEW_TEST_ORDERS))
        assert ("A test you could not run for any other reason is a STOP, "
                "never a SHIP") in prompt
    orders = dispatch.REVIEW_TEST_ORDERS
    for words in ("CLAUDE.md", "run each of those suites whole, once",
                  "one after another", "on that last commit",
                  "makes that run stale", "never answer STOP for it"):
        assert words in orders


@pytest.mark.parametrize("kw", [{}, {"retry_note": "Merge needs you: moved."},
                                {"red_note": "the check failed."}],
                         ids=["first", "retry", "red"])
@pytest.mark.parametrize("landing", [False, True], ids=["review", "landing"])
def test_slow_line_orders_are_in_every_round(kw, landing):
    prompt = _orders(landing_runs_all=landing, **kw)
    assert dispatch.SLOW_LINE_ORDERS in prompt
    assert "third wait" not in prompt
    assert "`VERDICT: WAIT — the test queue is slow`" in prompt


def test_slow_line_three_hours_is_the_tools_own_bound():
    spec = importlib.util.spec_from_file_location("suite_lock_orders", TOOL)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    assert tool.WAIT_MOST == 3 * 3600
    assert "three hours" in dispatch.SLOW_LINE_ORDERS
    for orders in (dispatch.REVIEW_TEST_ORDERS, dispatch.LANDING_TEST_ORDERS):
        assert orders.rstrip().endswith(dispatch.SLOW_LINE_ORDERS)
    for words in ("pytest", "suite_lock", "host/", "-n 8", "gate.sh"):
        assert words not in dispatch.SLOW_LINE_ORDERS


def test_slow_line_is_not_excused_by_the_landing_orders():
    orders = dispatch.LANDING_TEST_ORDERS
    assert "A test the queue" not in orders
    assert ("A run still waiting for its turn is not that: follow the next "
            "rule. " + dispatch.SLOW_LINE_ORDERS) in orders


def test_slow_line_orders_are_in_a_joined_review_too():
    prompt = dispatch.review_batch_prompt(
        [{"id8": "aaaaaaaa", "title": "t", "tip": "c" * 40, "rubric": "r"}],
        branch="review-batch/x", trunk="main", worktree="/w",
        waited_note="WAITED-NOTE")
    assert dispatch.SLOW_LINE_ORDERS in prompt and "WAITED-NOTE" in prompt
    assert "`VERDICT: WAIT — the test queue is slow`" in prompt


def test_a_goal_cards_review_gets_the_same_test_orders():
    card = {"title": "t", "goal_id": "G", "manual_steps": "1. Drive."}
    prompt = dispatch.review_merge_prompt(
        card, branch="card/x", trunk="main", worktree="/w")
    assert dispatch.REVIEW_TEST_ORDERS in prompt


def test_the_orders_name_no_command_of_this_project():
    """The prompt goes to every project: Dark Army's command lives in its
    own CLAUDE.md."""
    for prompt in (_orders("other"),
                   _orders("other", retry_note="Merge needs you: moved.")):
        for words in ("pytest", "suite_lock", "host/", "-n 8"):
            assert words not in prompt, words


def test_a_goal_cards_open_check_is_made_by_the_reviewer():
    """Autopilot merges a goal's cards itself, so nobody makes the manual
    check: the helper is ordered to make each step, by driver or test."""
    card = {"title": "t", "goal_id": "G", "manual_steps": "1. Drive north.",
            "manual_check_path": "/p/manual-check/x/check.md"}
    prompt = dispatch.review_merge_prompt(
        card, branch="card/x", trunk="main", worktree="/w")
    assert "goal on autopilot" in prompt
    assert "1. Drive north." in prompt and "/p/manual-check/x" in prompt
    assert "Left for a person:" in prompt
    assert prompt.index("1. Drive north.") < prompt.index("Standing orders")
    assert prompt.rstrip().endswith("bob-tldr or bob-actions blocks.")
    # An ordinary card, or a goal card with no open check, gets none.
    for plain in ({"title": "t", "manual_steps": "1. Drive."},
                  {"title": "t", "goal_id": "G"}):
        assert "goal on autopilot" not in dispatch.review_merge_prompt(
            plain, branch="card/x", trunk="main", worktree="/w")
    long = dict(card, manual_steps="x" * 9000)
    assert len(dispatch.goal_check_orders(long)) < 5000


def test_trunk_moved_is_read_whatever_the_trunk():
    assert merges.trunk_moved(merges.TRUNK_MOVED_REFUSAL.format("main"))
    assert merges.trunk_moved(merges.TRUNK_MOVED_REFUSAL.format("trunk"))
    assert not merges.trunk_moved("Merge needs you: conflicts.")
    assert not merges.trunk_moved("")


@pytest.mark.asyncio
async def test_a_ship_overtaken_by_the_main_line_starts_the_next_round(
        daemon, repo, monkeypatch):
    """The 30 Nov loop: three cards pressed together, the first lands, the
    others' merges conflict — and each used to need Fix, a new review and
    another press. Now Dark Army starts the next round itself, a bounded
    number of times."""
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    _stub_close(d, monkeypatch)
    monkeypatch.setattr(d, "_session_inside", lambda p: False)
    card = await _done_card(d, store, repo, file="a.txt", text="branch\n")
    ok, _ = await d.review_merge_card(card["id"])
    assert ok and len(opened) == 1
    assert "/review " in opened[0]["argv"][-1]
    # Another card lands on main between the review and the merge.
    with open(os.path.join(repo, "a.txt"), "w") as handle:
        handle.write("main edit\n")
    _git(repo, "commit", "-q", "-am", "another card landed")
    await _ship_round(d, store, card, "rm-r1")
    assert len(opened) == 2, "the next round starts by itself"
    prompt = opened[1]["argv"][-1]
    assert "already reviewed and said SHIP" in prompt and "a.txt" in prompt
    assert d._consults[card["id"]]["round"] == 1
    assert store.get(card["id"])["merge_state"] == ""
    # Still overtaken (nothing resolved in this test): one more round...
    await _ship_round(d, store, card, "rm-r2")
    assert len(opened) == 3
    assert d._consults[card["id"]]["round"] == 2
    # ...and past the limit the conflict stands, offering Fix.
    await _ship_round(d, store, card, "rm-r3")
    assert len(opened) == 3
    row = store.get(card["id"])
    assert row["merge_state"] == "conflict"
    assert card["id"] not in d._consults


@pytest.mark.asyncio
async def test_a_person_press_starts_the_count_afresh(daemon, repo, monkeypatch):
    d, store = daemon
    d._review_merge_rounds = {"abc": 2}
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo)
    d._review_merge_rounds[card["id"]] = 2
    ok, _ = await d.review_merge_card(card["id"])
    assert ok
    assert card["id"] not in d._review_merge_rounds
    assert d._consults[card["id"]]["round"] == 0
    assert "/review " in opened[0]["argv"][-1]


@pytest.mark.asyncio
async def test_a_landed_merge_starts_no_round(daemon, repo, monkeypatch):
    d, store = daemon
    card = await _armed(d, store, repo, monkeypatch)
    monkeypatch.setattr(d, "_session_inside", lambda p: False)
    spawned: list = []

    async def no_round(*a, **kw):
        spawned.append(a)
        return True, ""

    monkeypatch.setattr(d, "_review_merge_next_round", no_round)
    await d._flush_review_merge_pending()
    await _settle(d)
    assert store.get(card["id"])["merge_state"] == "merged"
    assert spawned == [] and not d._review_merge_auto


# -- the order of the line (`merge_order`) --

@pytest.mark.asyncio
async def test_places_follow_priority_and_a_hand_order(
        daemon, repo, monkeypatch):
    d, store = daemon
    cards = [await _done_card(d, store, repo, title=f"card {n}",
                              file=f"f{n}.txt") for n in range(3)]
    root = dispatch.normalise_root(repo)
    now = time.time()
    d._card_press_waiting = {
        c["id"]: {"verb": "review_merge", "why": "queued", "root": root,
                  "since": now - 30 + n} for n, c in enumerate(cards)}
    ids = [c["id"] for c in cards]
    store.update(ids[2], {"priority": "90"}, bump=False)
    await d._line_facts_refresh()
    assert d._review_merge_line(root) == [ids[2], ids[0], ids[1]]
    assert d._review_merge_place(cards[2]) == 1
    d._merge_hand_order = {root: (ids[1], ids[0])}
    assert d._review_merge_line(root) == [ids[1], ids[0], ids[2]]
    d._drop_card_press_waiting(ids[1])
    assert d._merge_hand_order == {root: (ids[0],)}
    d._drop_card_press_waiting(ids[0])
    assert d._merge_hand_order == {}
