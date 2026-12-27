"""The Chief Agent cancels a card at the person's word (`dark_army_cancel_card`,
`daemon_chief_cancel.py`, `docs/chief-agent.md`, *Cancelling a card*): out of
the queue, or its run stopped, back in Prep with the person's words, nothing
merged."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import (channel_server, chief, daemon_chief,
                              daemon_chief_cancel as cancel_mod, event_log,
                              paths, speed_up)
from tests.test_chief_agent import _pool
from tests.test_mission_control import checkout, daemon  # noqa: F401

WORD = "cancel that card, drop it"


@pytest.fixture
def world(daemon, monkeypatch, tmp_path):
    d, store = daemon
    monkeypatch.setattr(paths, "CHIEF_LINES_PATH", tmp_path / "chief-lines.json")
    _pool(d, monkeypatch, {"main": "lead-1"}, {"lead-1": "sleeping"})
    events: list = []
    monkeypatch.setattr(d, "track_event",
                        lambda e, p=None, **kw: events.append((e, p)))
    diary: list = []
    monkeypatch.setattr(d, "_log_event",
                        lambda kind, **kw: diary.append((kind, kw)))
    closed: list = []

    async def close(sid, *, check_stopped=True, own_planning=False):
        closed.append((sid, check_stopped))
        for card in store.cards():
            if card.get("session_id") == sid:
                store.update(card["id"], {"link_state": "ended"})
            if card.get("refine_session_id") == sid:
                store.update(card["id"], {"refine_state": "ended"})
        return True, ""

    monkeypatch.setattr(d, "_close_session_terminal", close)
    stop = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "stop_session_recorded", stop)
    dispatched = AsyncMock(return_value=(True, "started"))
    monkeypatch.setattr(d, "dispatch_card", dispatched)
    d.close_calls = closed
    d.events = events
    d.diary = diary
    d.stop_stub = stop
    d.dispatch_stub = dispatched
    return d, store


def _card(store, **fields):
    card, detail = store.create({"title": "Small card", "prompt": "do it",
                                 "tool": "claude", "project": "p",
                                 "root": "/tmp/p"})
    assert card, detail
    if fields:
        card, detail = store.update(card["id"], fields)
        assert card, detail
    return card


def _running(store, **kw):
    return _card(store, column_name="in_progress", session_id="run-1",
                 link_state="live", **kw)


async def _cancel(d, card, who="bob", word=WORD):
    return await d.chief_cancel_card(who, card["id"], word)


def _assert_put_down(store, card):
    got = store.get(card["id"])
    assert got["column_name"] == "prep"
    assert not got.get("queue_state") and not got.get("queued_at")
    assert not got.get("session_id") and not got.get("link_state")
    assert not got.get("refine_session_id") and not got.get("refine_state")
    assert not got.get("start_when_planned")
    assert not got.get("merge_state")
    return got


def _outcomes(d):
    return [p for e, p in d.events if e == "chief_card_cancelled"]


# --- the states ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_queued_card_leaves_the_queue_and_the_next_moves_up(world):
    d, store = world
    card = _card(store, column_name="backlog", queue_state="queued",
                 queued_at=10.0)
    got, detail = await _cancel(d, card)
    assert got, detail
    _assert_put_down(store, card)
    assert detail.startswith("Cancelled") and "merged" not in detail
    assert "queue" in detail
    assert _outcomes(d) == [{"was": "queued", "outcome": "done"}]
    assert not d.close_calls and not d.dispatch_stub.await_count


@pytest.mark.asyncio
async def test_the_drain_winning_the_race_is_followed(world, monkeypatch):
    d, store = world
    card = _card(store, column_name="backlog", queue_state="queued",
                 queued_at=10.0)
    real_unqueue = d.unqueue_card

    async def raced(cid):
        store.update(cid, {"queue_state": "", "queued_at": None,
                           "link_state": "dispatching",
                           "column_name": "in_progress"})
        return await real_unqueue(cid)

    monkeypatch.setattr(d, "unqueue_card", raced)

    async def binds(seconds):
        store.update(card["id"], {"session_id": "run-9", "link_state": "live"})

    monkeypatch.setattr(cancel_mod.asyncio, "sleep", binds)
    got, detail = await _cancel(d, card)
    assert got, detail
    assert d.close_calls == [("run-9", False)]
    _assert_put_down(store, card)


@pytest.mark.asyncio
async def test_a_running_card_has_its_agent_stopped_and_shows_nothing_merged(
        world, monkeypatch):
    d, store = world
    card = _running(store)
    monkeypatch.setattr(d._identities, "peek", lambda sid: "Watch")
    got, detail = await _cancel(d, card)
    assert got, detail
    assert d.close_calls == [("run-1", False)]
    assert not d.stop_stub.await_count
    _assert_put_down(store, card)
    assert "Watch" in detail and "stopped" in detail
    assert "Its edits stay in the project folder." in detail
    assert _outcomes(d) == [{"was": "running", "outcome": "done"}]


@pytest.mark.asyncio
async def test_a_session_with_no_window_is_stopped_by_signal(world, monkeypatch):
    d, store = world
    card = _running(store)
    monkeypatch.setattr(d, "_close_session_terminal",
                        AsyncMock(return_value=(False, "no pid")))

    async def stop(sid):
        store.update(card["id"], {"link_state": "ended"})
        return True, ""

    d.stop_stub.side_effect = stop
    got, detail = await _cancel(d, card)
    assert got, detail
    d.stop_stub.assert_awaited_once_with("run-1")
    _assert_put_down(store, card)


@pytest.mark.asyncio
async def test_a_card_being_planned_has_its_planner_stopped(world):
    d, store = world
    card = _card(store, column_name="prep", refine_session_id="plan-1",
                 refine_state="live")
    got, detail = await _cancel(d, card)
    assert got, detail
    assert d.close_calls == [("plan-1", False)]
    _assert_put_down(store, card)
    assert "planned" in detail
    assert _outcomes(d)[-1]["was"] == "planning"


@pytest.mark.asyncio
async def test_a_starting_card_is_waited_for_then_stopped(world, monkeypatch):
    d, store = world
    card = _card(store, column_name="in_progress", link_state="dispatching")

    async def binds(seconds):
        store.update(card["id"], {"session_id": "run-2", "link_state": "live"})

    monkeypatch.setattr(cancel_mod.asyncio, "sleep", binds)
    got, detail = await _cancel(d, card)
    assert got, detail
    assert d.close_calls == [("run-2", False)]
    _assert_put_down(store, card)
    assert _outcomes(d)[-1]["was"] == "starting"


@pytest.mark.asyncio
@pytest.mark.parametrize("stuck", ["dispatching", "preparing"])
async def test_a_card_that_stays_starting_is_refused_untouched(
        world, monkeypatch, stuck):
    d, store = world
    if stuck == "dispatching":
        card = _card(store, column_name="in_progress", link_state="dispatching")
    else:
        card = _card(store, column_name="backlog")
        d._worktree_preparing = {card["id"]: {}}
    monkeypatch.setattr(cancel_mod, "CANCEL_SETTLE_SECONDS", 0)
    before = store.get(card["id"])
    got, detail = await _cancel(d, card)
    assert got is None and "just starting" in detail
    assert store.get(card["id"]) == before
    assert _outcomes(d) == [{"was": "starting", "outcome": "refused"}]


@pytest.mark.asyncio
async def test_a_finished_card_waiting_in_the_merge_line_is_taken_out(world):
    d, store = world
    card = _card(store, column_name="done")
    d._card_press_waiting = {card["id"]: {"verb": "review_merge"}}
    got, detail = await _cancel(d, card)
    assert got, detail
    _assert_put_down(store, card)
    assert card["id"] not in d._card_press_waiting
    assert _outcomes(d)[-1]["was"] == "waiting"


@pytest.mark.asyncio
async def test_a_finished_unmerged_card_is_cancelled_too(world):
    d, store = world
    card = _card(store, column_name="done")
    got, detail = await _cancel(d, card)
    assert got, detail
    _assert_put_down(store, card)
    assert "nothing was undone" in detail
    assert _outcomes(d)[-1]["was"] == "finished"


@pytest.mark.asyncio
async def test_the_branch_and_folder_are_kept_and_named(world, monkeypatch):
    d, store = world
    card = _running(store)
    store.record_worktree(card["id"], "/nowhere", "card/x")
    card = store.get(card["id"])
    monkeypatch.setattr(d, "_card_built_nothing_sync", lambda c: False)
    monkeypatch.setattr(d, "_merge_trunk_sync", lambda root: "")
    got, detail = await _cancel(d, card)
    assert got, detail
    assert "branch and folder are kept" in detail
    kept = store.get(card["id"])
    assert kept["worktree_branch"] == "card/x"
    assert kept["worktree_path"] == "/nowhere"


@pytest.mark.asyncio
async def test_a_branch_with_commits_and_unsaved_edits_is_described(
        world, monkeypatch, tmp_path):
    d, store = world
    card = _running(store)
    store.record_worktree(card["id"], str(tmp_path), "card/x")
    card = store.get(card["id"])
    monkeypatch.setattr(d, "_card_built_nothing_sync", lambda c: False)
    monkeypatch.setattr(d, "_merge_trunk_sync", lambda root: "main")

    def git(argv, root, **kw):
        if "rev-list" in argv:
            return True, b"0\t2\n", ""
        return True, b" M a.py\n", ""

    monkeypatch.setattr(d, "_git_blocking", git)
    monkeypatch.setattr(d, "_cancel_root_ok", lambda root: True)
    got, detail = await _cancel(d, card)
    assert got, detail
    assert "Its branch keeps 2 commits and unsaved edits." in detail


# --- the refusals --------------------------------------------------------------


async def _refused(d, store, card, phrase, who="bob", word=WORD):
    before = store.get(card["id"])
    got, detail = await d.chief_cancel_card(who, card["id"], word)
    assert got is None and phrase in detail, detail
    assert store.get(card["id"]) == before
    assert not d.close_calls and not d.stop_stub.await_count
    return detail


@pytest.mark.asyncio
async def test_a_merged_card_is_refused(world):
    d, store = world
    card = _card(store, column_name="done")
    store.record_merge(card["id"], "merged", "")
    assert store.get(card["id"]).get("merge_state") == "merged"
    await _refused(d, store, card, "already merged")
    assert _outcomes(d) == [{"was": "finished", "outcome": "refused"}]


@pytest.mark.asyncio
async def test_a_card_whose_merge_is_running_is_refused(world):
    d, store = world
    card = _running(store)
    d._merging = {card["id"]: {"root": "/tmp/p"}}
    await _refused(d, store, card, "merge is under way")


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["reviewing", "approved"])
async def test_a_card_in_review_is_refused(world, monkeypatch, phase):
    d, store = world
    card = _card(store, column_name="done")
    monkeypatch.setattr(d, "_review_merge_phase", lambda cid: phase)
    await _refused(d, store, card, "merge is under way")


@pytest.mark.asyncio
async def test_a_running_goal_is_refused(world):
    d, store = world
    card, detail = store.create({"title": "Goal", "prompt": "x",
                                 "tool": "claude", "project": "p",
                                 "root": "/tmp/p", "kind": "goal"})
    assert card, detail
    card, detail = store.update(card["id"], {"column_name": "in_progress"})
    assert card, detail
    await _refused(d, store, card, "moving it to Backlog")


@pytest.mark.asyncio
async def test_a_card_sharing_its_agent_is_refused_with_the_count(world):
    d, store = world
    cards = [_card(store, column_name="backlog") for _ in range(3)]
    for card in cards:
        store.update(card["id"], {"batch_id": "b1"})
    assert store.get(cards[0]["id"]).get("batch_id") == "b1"
    await _refused(d, store, cards[0], "3 cards")


@pytest.mark.asyncio
@pytest.mark.parametrize("who", ["lead-1", "run-1", "support-1", ""])
async def test_nobody_but_the_chief_agent_may_cancel(world, who):
    d, store = world
    card = _running(store)
    await _refused(d, store, card, daemon_chief.CHIEF_ONLY_REFUSAL, who=who)


@pytest.mark.asyncio
async def test_no_word_is_refused(world):
    d, store = world
    card = _running(store)
    await _refused(d, store, card, "persons_word", word="   ")
    got, detail = await d.chief_cancel_card("bob", "nothing", WORD)
    assert got is None and "no card" in detail


@pytest.mark.asyncio
async def test_a_second_cancel_of_the_same_card_is_refused(world, monkeypatch):
    d, store = world
    card = _running(store)
    gate = asyncio.Event()

    async def slow(sid, **kw):
        await gate.wait()
        store.update(card["id"], {"link_state": "ended"})
        return True, ""

    monkeypatch.setattr(d, "_close_session_terminal", slow)
    first = asyncio.ensure_future(_cancel(d, card))
    for _ in range(6000):
        if d.__dict__.get("_chief_cancelling"):
            break
        await asyncio.sleep(0.005)
    got, detail = await _cancel(d, card)
    assert got is None and "already being cancelled" in detail
    gate.set()
    got, detail = await first
    assert got, detail


@pytest.mark.asyncio
async def test_a_stop_that_fails_leaves_the_card_as_it_is(world, monkeypatch):
    d, store = world
    card = _running(store)
    monkeypatch.setattr(d, "_close_session_terminal",
                        AsyncMock(return_value=(False, "nope")))
    d.stop_stub.return_value = (False, "no")
    before = store.get(card["id"])
    got, detail = await _cancel(d, card)
    assert got is None and "could not stop" in detail
    assert store.get(card["id"]) == before


@pytest.mark.asyncio
async def test_a_process_that_will_not_die_leaves_the_card(world, monkeypatch):
    d, store = world
    card = _running(store)
    monkeypatch.setattr(d, "_cancel_pid", lambda sid: 4242)
    monkeypatch.setattr(d, "_cancel_process_alive", lambda pid, provider: True)
    monkeypatch.setattr(cancel_mod, "CANCEL_STOP_SECONDS", 0)
    got, detail = await _cancel(d, card)
    assert got is None and "could not stop" in detail
    assert store.get(card["id"])["column_name"] == "in_progress"


@pytest.mark.asyncio
async def test_the_agent_closing_its_card_meanwhile_is_put_down(
        world, monkeypatch):
    d, store = world
    card = _running(store)

    async def close(sid, **kw):
        store.update(card["id"], {"column_name": "done", "link_state": "ended"})
        return True, ""

    monkeypatch.setattr(d, "_close_session_terminal", close)
    got, detail = await _cancel(d, card)
    assert got, detail
    _assert_put_down(store, card)


@pytest.mark.asyncio
async def test_a_permission_prompt_is_never_answered(world, monkeypatch):
    d, store = world
    card = _running(store)
    monkeypatch.setattr(d, "_prompts_by_session", lambda: {"run-1": {}})
    answered = AsyncMock()
    for name in ("answer_permission", "respond_permission", "reply_to_session"):
        if hasattr(d, name):
            monkeypatch.setattr(d, name, answered)
    got, detail = await _cancel(d, card)
    assert got, detail
    assert d.close_calls == [("run-1", False)]
    assert not answered.await_count


@pytest.mark.asyncio
async def test_no_merge_and_no_review_is_ever_pressed(world, monkeypatch):
    d, store = world
    boom = AsyncMock(side_effect=AssertionError("must not be pressed"))
    monkeypatch.setattr(d, "review_merge_card", boom)
    monkeypatch.setattr(d, "merge_card", boom)

    def no_git(*a, **kw):
        raise AssertionError("no git for a card with no branch")

    monkeypatch.setattr(d, "_git_blocking", no_git)
    got, detail = await _cancel(d, _running(store))
    assert got, detail
    assert not boom.await_count


# --- the record, the words, and the Lead ----------------------------------------


@pytest.mark.asyncio
async def test_the_note_the_private_word_and_the_wordless_event(world):
    d, store = world
    card = _running(store)
    store.record_worktree(card["id"], "/nowhere", "card/x")
    got, _ = await _cancel(d, card)
    assert got
    thread = store.messages(card["id"])
    assert thread[-1]["text"] == (
        f"Cancelled by the Chief Agent on your word: “{WORD}”. "
        "Nothing was merged.")
    kind, kw = d.diary[-1]
    assert kind == "chief_card_cancelled"
    assert kw["detail"]["persons_word"] == WORD
    assert "persons_word" not in event_log._public(kw)["detail"]
    line = event_log.sentence(kind, title="Small card",
                              detail=kw["detail"])
    assert "cancelled" in line and WORD not in line
    assert "chief_card_cancelled" in event_log.KINDS
    for _, props in d.events:
        assert WORD not in json.dumps(props or {})


@pytest.mark.asyncio
async def test_the_lead_following_it_is_told_and_its_milestones_dropped(
        world, monkeypatch):
    d, store = world
    card = _running(store)
    state = d._chief_state()
    state["coordinating"][card["id"]] = {"tab": "main", "label": "tab main"}
    state.setdefault("queued", {})["main"] = [
        {"kind": "milestone", "card": card["id"], "text": "stale", "at": 1.0,
         "conv": "lead-1", "target": "mission", "label": "tab main",
         "tied": True, "now": False, "withdrawn": 0}]
    queued: list = []
    monkeypatch.setattr(
        d, "_delegate_queue",
        lambda *a, **kw: (queued.append((a, kw)) or (True, "queued")))
    got, detail = await _cancel(d, card)
    assert got, detail
    assert card["id"] not in state["coordinating"]
    assert state["queued"]["main"] == []
    (args, kw), = queued
    assert args[2] == "main" and kw["now"] is True
    assert kw["kind"] == "milestone" and kw["card"] == card["id"]
    assert f"the person cancelled it: {WORD}" in args[3]
    assert "never start, merge or push it" in args[3]
    assert ("lead_coordination_routed", {"kind": "cancelled"}) in d.events


@pytest.mark.asyncio
async def test_a_cancelled_card_is_not_planned_or_offered_until_pressed(
        world):
    d, store = world
    card = _card(store, column_name="backlog", queue_state="queued",
                 queued_at=1.0)
    got, _ = await _cancel(d, card)
    assert got
    cid = card["id"]
    state = d._chief_state()
    assert cid in state["cancelled"]
    cards = store.cards()
    assert cid in d._cancelled_card_ids()
    assert speed_up.plan_candidates(cards, "/tmp/p") == [cid]
    assert speed_up.plan_candidates(
        cards, "/tmp/p", d._cancelled_card_ids()) == []
    assert chief.unplanned_prep(cards, skip_ids=d._cancelled_card_ids()) == []
    d._board_state = {"cards": store.cards()}
    d._prune_cancelled(state)
    assert cid in state["cancelled"]
    store.update(cid, {"column_name": "backlog"})          # any press
    d._board_state = {"cards": store.cards()}
    d._prune_cancelled(state)
    assert cid not in state["cancelled"]


@pytest.mark.asyncio
async def test_the_idle_lead_line_and_the_queue_sweep_leave_it_out(
        world, monkeypatch):
    d, store = world
    card = _card(store, column_name="backlog", queue_state="queued",
                 queued_at=1.0)
    await _cancel(d, card)
    store.update(card["id"], {"decision_question": "which way?"})
    cards = store.cards()
    d._board_state = {"cards": cards,
                      "projects": [{"name": "p", "root": cards[0]["root"]}]}
    state = d._chief_state()
    d._queue_cards_sweep(state, 100.0)
    assert not [a for a in state["open_asks"] if a.get("source") == "card"]
    monkeypatch.setattr(d, "_lead_idle", lambda entry, wait: True)
    monkeypatch.setattr(chief, "IDLE_LEAD_SECONDS", 0)
    assert d._idle_lead_pass(state, {}, 100.0) == []
    # The same board with a card that was not cancelled does say a line.
    other = _card(store)
    d._board_state = {**d._board_state, "cards": store.cards()}
    [line] = d._idle_lead_pass(state, {}, 101.0)
    assert other["id"] in line and card["id"] not in line


@pytest.mark.asyncio
async def test_the_list_survives_a_restart_and_an_old_file_reads_empty(world):
    d, store = world
    card = _running(store)
    await _cancel(d, card)
    await d._chief_saves_done()
    got = chief.load_lines(paths.CHIEF_LINES_PATH)
    assert card["id"] in got["cancelled"]
    paths.CHIEF_LINES_PATH.write_text('{"v": 1, "queued": {}}')
    assert chief.load_lines(paths.CHIEF_LINES_PATH)["cancelled"] == {}
    chief.save_lines(paths.CHIEF_LINES_PATH,
                     {"cancelled": {f"c{i}": float(i) for i in range(80)}})
    kept = chief.load_lines(paths.CHIEF_LINES_PATH)["cancelled"]
    assert len(kept) == 64 and "c79" in kept and "c0" not in kept


# --- the channel tool ------------------------------------------------------------


def test_the_tool_needs_the_card_and_the_persons_word():
    tool = channel_server.CANCEL_CARD_TOOL
    assert set(tool["inputSchema"]["required"]) == {"card_id", "persons_word"}
    assert channel_server.VERBS[-3:] == ("cancel_card", "waiting", "scout")
    names = [t["name"] for t in channel_server.tools_for_host(
        channel_server.HOST_CODEX, channel_server.CURRENT_NAME)]
    assert tool["name"] not in names


def test_the_tool_sends_its_secret_and_answers_with_dark_armys_words(
        monkeypatch):
    server = channel_server.ChannelServer.__new__(channel_server.ChannelServer)
    server.port, server.secret = 1, "s"
    sent = {}

    def call(msg, timeout=None):
        sent.update(msg)
        sent["timeout"] = timeout
        return {"ok": True, "detail": "Cancelled: it was waiting."}

    monkeypatch.setattr(server, "call_daemon", call, raising=False)
    result = server._call_cancel_card({"card_id": "c1", "persons_word": "drop"})
    assert sent["type"] == "chief_cancel_request" and sent["secret"] == "s"
    assert sent["timeout"] > channel_server.ChannelServer.CALL_TIMEOUT
    assert "Cancelled: it was waiting." in json.dumps(result)
    assert server._call_cancel_card({"card_id": "c1"})["isError"]


@pytest.mark.asyncio
async def test_the_request_is_answered_through_the_channel_router(
        world, monkeypatch):
    d, store = world
    card = _running(store)
    monkeypatch.setattr(d, "_board_request_session_fresh",
                        AsyncMock(return_value="bob"))
    d._channels[7] = {"secret": "k"}
    reply = await d._route_channel(
        {"type": "chief_cancel_request", "port": 7, "secret": "k",
         "card_id": card["id"], "persons_word": WORD})
    assert reply["ok"] and reply["detail"].startswith("Cancelled")
    bad = await d._route_channel(
        {"type": "chief_cancel_request", "port": 7, "secret": "no",
         "card_id": card["id"], "persons_word": WORD})
    assert not bad["ok"]


# --- a card with no branch of its own --------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("column,extra,phrase", [
    ("done", {}, "already on that folder's branch and nothing was undone"),
    ("in_progress", {"session_id": "run-1", "link_state": "live"},
     "Its edits stay in the project folder."),
    ("in_progress", {"session_id": "run-1", "link_state": "ended"},
     "Its edits stay in the project folder."),
])
async def test_with_no_branch_nothing_claims_it_was_not_merged(
        world, column, extra, phrase):
    d, store = world
    card = _card(store, column_name=column, **extra)
    got, detail = await _cancel(d, card)
    assert got, detail
    note = store.messages(card["id"])[-1]["text"]
    for words in (detail, note):
        assert "not merged" not in words
        assert "Nothing merged" not in words
        assert "Nothing was merged" not in words
        assert phrase in words


# --- shared agents ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_finished_batch_card_leaves_the_merge_line(world):
    d, store = world
    cards = [_card(store, column_name="done") for _ in range(2)]
    for card in cards:
        store.update(card["id"], {"batch_id": "b1", "session_id": "s",
                                  "link_state": "ended"})
    d._card_press_waiting = {cards[0]["id"]: {"verb": "review_merge"}}
    got, detail = await _cancel(d, cards[0])
    assert got, detail
    _assert_put_down(store, cards[0])
    assert cards[0]["id"] not in d._card_press_waiting
    assert not d.close_calls


@pytest.mark.asyncio
@pytest.mark.parametrize("state,sid", [("link_state", "session_id"),
                                       ("refine_state", "refine_session_id")])
async def test_an_agent_another_card_names_is_not_stopped(world, state, sid):
    d, store = world
    column = "in_progress" if state == "link_state" else "prep"
    card = _card(store, column_name=column, **{sid: "s1", state: "live"})
    _card(store, **{sid: "s1"})
    detail = await _refused(d, store, card, "2 cards share that agent")
    assert "Leave batch" not in detail


# --- the Lead is told whatever its line holds --------------------------------------


@pytest.mark.asyncio
async def test_a_full_line_still_takes_the_cancel_notice(world):
    d, store = world
    card = _running(store)
    state = d._chief_state()
    state["coordinating"][card["id"]] = {"tab": "main", "label": "tab main"}
    state.setdefault("queued", {})["main"] = [
        {"kind": "handoff", "card": "", "text": f"work {i}", "at": 1.0,
         "conv": "lead-1", "target": "mission", "label": "tab main",
         "tied": True, "now": False, "withdrawn": 0}
        for i in range(chief.MAX_QUEUED_PER_TAB)]
    state["queue_tasks"] = {"main": None}          # no delivery in this test
    got, detail = await _cancel(d, card)
    assert got, detail
    line = state["queued"]["main"]
    assert len(line) == chief.MAX_QUEUED_PER_TAB + 1
    assert line[0]["card"] == card["id"] and "cancelled it" in line[0]["text"]
    await d._chief_saves_done()
    kept = chief.load_lines(paths.CHIEF_LINES_PATH)["queued"]["main"]
    assert len(kept) == chief.MAX_QUEUED_PER_TAB + 1


@pytest.mark.asyncio
@pytest.mark.parametrize("sibling", ["dispatching", "live"])
async def test_a_shared_planner_is_refused_before_its_sibling_binds(
        world, sibling):
    d, store = world
    card = _card(store, column_name="prep", refine_session_id="p1",
                 refine_state="live")
    other = _card(store, column_name="prep", refine_state=sibling)
    for c in (card, other):
        store.update(c["id"], {"batch_id": "rb"})
    assert not store.get(other["id"]).get("refine_session_id")
    detail = await _refused(d, store, card, "2 cards share that agent")
    assert "Leave batch" not in detail


# --- a process that cannot be read while it exits ---------------------------------


class _Unreadable:
    """psutil on macOS for an exiting process: cmdline() raises SystemError."""

    looks = 0

    def __init__(self, pid):
        type(self).looks += 1

    def name(self):
        return "claude"

    def cmdline(self):
        raise SystemError("KERN_PROCARGS2")


@pytest.mark.asyncio
async def test_an_unreadable_process_is_looked_at_again(world, monkeypatch):
    d, store = world
    card = _running(store)
    exists = [True, True, False]
    monkeypatch.setattr(d, "_cancel_pid", lambda sid: 4242)
    monkeypatch.setattr(cancel_mod.psutil, "pid_exists",
                        lambda pid: exists.pop(0) if exists else False)
    monkeypatch.setattr(cancel_mod.psutil, "Process", _Unreadable)
    _Unreadable.looks = 0
    got, detail = await _cancel(d, card)
    assert got, detail
    _assert_put_down(store, card)
    assert _Unreadable.looks == 2, "unreadable was never read as gone"


@pytest.mark.asyncio
async def test_a_signal_that_could_not_read_the_process_is_sent_again(
        world, monkeypatch):
    from dark_army_daemon.daemon import PROCESS_UNREADABLE_REFUSAL
    d, store = world
    card = _running(store)
    monkeypatch.setattr(d, "_close_session_terminal",
                        AsyncMock(side_effect=SystemError("procargs")))
    d.stop_stub.side_effect = [SystemError("procargs"), (True, "")]
    monkeypatch.setattr(d, "_cancel_pid", lambda sid: 4242)
    alive = [True, False]
    monkeypatch.setattr(d, "_cancel_process_alive",
                        lambda pid, provider: alive.pop(0))
    got, detail = await _cancel(d, card)
    assert got, detail
    assert d.stop_stub.await_count == 2
    _assert_put_down(store, card)
    assert PROCESS_UNREADABLE_REFUSAL not in detail


def test_the_shared_process_readers_survive_an_unreadable_process(
        monkeypatch, real_pid_is_session_now):
    from dark_army_daemon import daemon as daemon_mod
    monkeypatch.setattr(daemon_mod.psutil, "Process", _Unreadable)
    assert real_pid_is_session_now(4242, "claude") is False
    assert daemon_mod._still_our_process(4242, "claude") is True


# --- beside the question queue and a replacing hand-off -----------------------


@pytest.mark.asyncio
async def test_a_cancel_takes_the_cards_ready_items_out_of_the_queue(world):
    d, store = world
    card = _card(store, column_name="backlog")
    other = _card(store, column_name="backlog")
    d._board_state = {"cards": [{**c, "plan_path": "plans/x.md"}
                                for c in (card, other)]}
    for c in (card, other):
        ok, detail = d.chief_queue_file("bob", "Start it?", ready="plan",
                                        card_id=c["id"])
        assert ok, detail
    got, detail = await _cancel(d, card)
    assert got, detail
    asks = d._chief_state()["open_asks"]
    assert [a["card_id"] for a in asks] == [other["id"]]
    assert ("queue_item_withdrawn", {"reason": "settled"}) in d.events


@pytest.mark.asyncio
@pytest.mark.parametrize("typed,waiting,kept", [
    ("milestone", "handoff", ["typed", "waiting"]),
    ("handoff", "milestone", ["typed", "waiting"]),
    ("handoff", "handoff", ["waiting"]),
])
async def test_a_refused_notice_and_a_hand_off_never_replace_each_other(
        world, monkeypatch, typed, waiting, kept):
    from dark_army_daemon.daemon import TERMINAL_PROMPT_REFUSAL
    d, _store = world
    monkeypatch.setattr(d, "_delegate_send", AsyncMock(
        return_value=(False, TERMINAL_PROMPT_REFUSAL)))
    line = [{"kind": kind, "card": "", "text": text, "at": 1.0,
             "conv": "lead-1", "target": "mission", "label": "tab main",
             "tied": True, "now": True, "withdrawn": 0}
            for kind, text in ((typed, "typed"), (waiting, "waiting"))]
    await d._delegate_mid_turn("bob", "lead-1", "mission", "tab main", line)
    assert [e["text"] for e in line] == kept
