"""A Review & merge that stops, or ends, without a verdict
(`docs/card-worktrees.md`, *Review and merge*).

Built on `test_merge_card.py`'s seams: a real `BoardStore` on a temp file, a
real git repository, `dispatch.spawn_local` and the terminal close stubbed,
account readings set in memory and snapshot dicts passed to
`_bind_consults`.
"""

from __future__ import annotations

import asyncio
import os
import threading
import time

import pytest

from dark_army_daemon import chief, dispatch, merges, paths
from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    _done_card, _git, _git_calls, _stub_spawn, _template_repo, daemon, repo)
from tests.test_review_merge import _SHIP, _stub_close

_MAIN_TRANSCRIPT = os.path.expanduser("~/.claude/projects/p/main.jsonl")


def _main_at(d, pct, *, resets=3600.0):
    d._session_metrics["main-1"] = {
        "five_hour_pct": pct, "five_hour_resets_at": time.time() + resets,
        "received_at": time.time(), "transcript_path": _MAIN_TRANSCRIPT}


def _room_returns(d):
    """Every reset has passed: the reading's and the remembered stops'."""
    _main_at(d, 100, resets=-1.0)
    d._review_limit_stops = {
        k: {**v, "until": time.time() - 1.0}
        for k, v in d._review_limit_stops.items()}


def _stop(d, sid):
    d._track_review_limit_stop("add", "StopFailure", sid, {
        "hook": "StopFailure", "error_kind": "rate_limit",
        "message": "You've hit your limit"})


async def _setup(daemon, repo, monkeypatch, **kw):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo, **kw)
    return d, store, card, opened


async def _press(d, card):
    d._review_attempts.clear()  # the tests run inside the start cooldown
    return await d.review_merge_card(card["id"])


async def _flush(d):
    d._review_attempts.clear()
    await d._flush_card_press_waiting()


async def _reviewing(d, card, sid="rm-1"):
    d._consults[card["id"]]["session_id"] = sid


async def _leaves(d):
    """The reviewer is gone from the fleet: the executor marks, the loop
    settles."""
    d._agents_snapshot_cache = {}
    d._bind_consults({}, time.time())
    await d._settle_ended_reviews()


def _sits(d, sid):
    d._agents_snapshot_cache = {"waiting": [{"session_id": sid}]}


def _waiting(d, card):
    return (d._card_press_waiting or {}).get(card["id"])


def _notes(store, card):
    return [m["text"] for m in store.messages(card["id"])]


def _events(d, monkeypatch):
    seen: list = []
    monkeypatch.setattr(d, "track_event",
                        lambda event, props=None, **_kw:
                        seen.append((event, dict(props or {}))) or True)
    return seen


@pytest.mark.asyncio
async def test_all_accounts_spent_waits_and_says_so(daemon, repo, monkeypatch):
    d, store, card, opened = await _setup(daemon, repo, monkeypatch)
    seen = _events(d, monkeypatch)
    _main_at(d, 100)
    ok, detail = await _press(d, card)
    assert (ok, detail) == (True, merges.REVIEW_NO_ROOM_NOTE)
    assert opened == [] and card["id"] not in d._consults
    entry = _waiting(d, card)
    assert entry["why"] == "queued" and entry["room"] is True
    line = d._merge_line(store.get(card["id"]))
    assert "waiting for an account with room, 1st in line" in line
    assert "about " in line
    await _flush(d)
    await _flush(d)
    assert opened == [] and _waiting(d, card)
    assert seen == [("review_held_no_room",
                     {"cause": "before_start", "reset_known": True})]


@pytest.mark.asyncio
async def test_a_passed_reset_is_reviewed_again_once(daemon, repo,
                                                     monkeypatch):
    d, _store, card, opened = await _setup(daemon, repo, monkeypatch)
    _main_at(d, 100)
    await _press(d, card)
    _room_returns(d)
    await _flush(d)
    await _flush(d)
    assert len(opened) == 1
    assert _waiting(d, card) is None
    assert d._consults[card["id"]]["purpose"] == "review_merge"


@pytest.mark.asyncio
async def test_a_limit_stop_keeps_its_place_and_is_reviewed_again(
        daemon, repo, monkeypatch):
    """21 Dec: the stop, the notification dismissed, the terminal closed."""
    d, store, card, opened = await _setup(daemon, repo, monkeypatch)
    later = await _done_card(d, store, repo, title="later", file="d.txt")
    _main_at(d, 99)
    assert (await _press(d, card))[0]
    place = d._consults[card["id"]]["line_since"]
    await _reviewing(d, card)
    await _press(d, later)
    assert _waiting(d, later)["since"] > place
    _stop(d, "rm-1")
    d._track_review_limit_stop("add", "Notification", "rm-1",
                               {"hook": "Notification"})
    d._track_review_limit_stop("dismiss", "SessionEnd", "rm-1", {})
    d._drop_card("rm-1", "person")
    await _leaves(d)
    entry = _waiting(d, card)
    assert entry["since"] == place and entry["room"] is True
    assert card["id"] not in d._consults
    assert d._review_merge_line(entry["root"]) == [card["id"], later["id"]]
    assert merges.REVIEW_LIMIT_REQUEUED_NOTE in _notes(store, card)
    assert not store.get(card["id"])["merge_state"]
    await _flush(d)
    assert len(opened) == 1
    _room_returns(d)
    await _flush(d)
    await _flush(d)
    assert len(opened) == 2
    assert d._consults[card["id"]]["line_since"] == place
    assert later["id"] not in d._consults
    assert merges.REVIEW_RESUMED_ORDERS in opened[1]["argv"][-1]
    assert merges.REVIEW_RESUMED_ORDERS not in opened[0]["argv"][-1]


@pytest.mark.asyncio
async def test_a_stop_on_a_near_account_holds_even_at_99_percent(
        daemon, repo, monkeypatch):
    d, _store, card, opened = await _setup(daemon, repo, monkeypatch)
    _main_at(d, 99)
    await _press(d, card)
    await _reviewing(d, card)
    _stop(d, "rm-1")
    await _leaves(d)
    await _flush(d)
    assert len(opened) == 1 and _waiting(d, card)["room"]


@pytest.mark.asyncio
async def test_a_stop_elsewhere_says_nothing_about_a_review(
        daemon, repo, monkeypatch):
    d, _store, card, opened = await _setup(daemon, repo, monkeypatch)
    _stop(d, "someone-else")
    ok, _ = await _press(d, card)
    assert ok and len(opened) == 1


def test_a_prompt_a_tool_or_a_stop_forgets_the_limit_stop(daemon):
    d, _store = daemon
    for event, hook in (("dismiss", "UserPromptSubmit"), ("tool_use", "PreToolUse"),
                        ("add", "Stop")):
        _stop(d, "rm-1")
        d._track_review_limit_stop(event, hook, "rm-1",
                                   {"hook": hook, "agent_id": "helper"})
        assert "rm-1" in d._review_limit_stops
        d._track_review_limit_stop(event, hook, "rm-1", {"hook": hook})
        assert "rm-1" not in d._review_limit_stops


@pytest.mark.asyncio
async def test_the_hook_intake_remembers_the_stop_and_names_it(daemon):
    d, _store = daemon
    await d._handle_message({
        "event": "add", "hook": "StopFailure", "session_id": "s-lim",
        "error_kind": "rate_limit", "message": "You've hit your limit",
        "project": "bob"})
    assert d._review_limit_stops["s-lim"]["account"] == "main"
    assert d._attention_reason("error", "add", "StopFailure", "",
                               "rate_limit") == "usage_limit"
    assert d._attention_reason("error", "add", "StopFailure", "",
                               "server_error") == "api_error"


def _resume_due(d, sid, seconds):
    from dark_army_daemon import limit_resume
    policy = d.__dict__.setdefault("_limit_resume",
                                   limit_resume.LimitResumePolicy())
    policy._episodes[sid] = limit_resume._Episode(
        due_at=time.time() + seconds, known=True)


def _aged(d, sid):
    d._review_limit_stops = {
        **d._review_limit_stops,
        sid: {**d._review_limit_stops[sid], "at": time.time() - 120}}


async def _stopped_and_open(daemon, repo, monkeypatch):
    d, store, card, opened = await _setup(daemon, repo, monkeypatch)
    _main_at(d, 99)
    await _press(d, card)
    await _reviewing(d, card)
    _stop(d, "rm-1")
    _sits(d, "rm-1")
    return d, store, card, opened


@pytest.mark.asyncio
async def test_an_open_reviewer_with_a_near_resume_is_left(
        daemon, repo, monkeypatch):
    d, _store, card, _opened = await _stopped_and_open(daemon, repo,
                                                       monkeypatch)
    closed = _stub_close(d, monkeypatch)
    _aged(d, "rm-1")
    _resume_due(d, "rm-1", 600)
    await d._settle_ended_reviews()
    assert closed == [] and card["id"] in d._consults


@pytest.mark.asyncio
async def test_a_far_resume_closes_it_and_keeps_its_place(
        daemon, repo, monkeypatch):
    d, _store, card, opened = await _stopped_and_open(daemon, repo,
                                                      monkeypatch)
    closed = _stub_close(d, monkeypatch)
    place = d._consults[card["id"]]["line_since"]
    _resume_due(d, "rm-1", 6000)
    await d._settle_ended_reviews()
    assert closed == []  # inside the first minute
    _aged(d, "rm-1")
    await d._settle_ended_reviews()
    assert closed == ["rm-1"]
    assert card["id"] not in d._consults
    assert _waiting(d, card)["since"] == place
    assert len(opened) == 1


@pytest.mark.asyncio
async def test_three_refused_closes_stop_the_card(daemon, repo, monkeypatch):
    d, store, card, _opened = await _stopped_and_open(daemon, repo,
                                                      monkeypatch)
    tried: list = []

    async def refuse(sid, **kw):
        tried.append(kw)
        return False, "no"

    monkeypatch.setattr(d, "close_session_terminal", refuse)
    for n in range(3):
        _aged(d, "rm-1")
        d._review_limit_stops["rm-1"].pop("tried_at", None)
        assert card["id"] in d._consults
        await d._settle_ended_reviews()
    assert tried == [{"check_stopped": False}] * 3
    assert card["id"] not in d._consults and _waiting(d, card) is None
    row = store.get(card["id"])
    assert row["merge_state"] == "blocked"
    assert row["merge_note"] == merges.REVIEW_LIMIT_STOPPED_NOTE


@pytest.mark.asyncio
async def test_an_open_prompt_means_no_close(daemon, repo, monkeypatch):
    d, _store, card, _opened = await _stopped_and_open(daemon, repo,
                                                       monkeypatch)
    closed: list = []

    async def inner(sid, **kw):
        closed.append(sid)
        return True, ""

    monkeypatch.setattr(d, "_close_session_terminal", inner)
    monkeypatch.setattr(d, "_prompts_by_session", lambda: {"rm-1": [{}]})
    _aged(d, "rm-1")
    await d._settle_ended_reviews()
    assert closed == [] and card["id"] in d._consults
    assert _waiting(d, card) is None


@pytest.mark.asyncio
async def test_a_verdict_wins_over_the_settle(daemon, repo, monkeypatch):
    d, store, card, opened = await _setup(daemon, repo, monkeypatch)
    _stub_close(d, monkeypatch)
    await _press(d, card)
    await _reviewing(d, card)
    _stop(d, "rm-1")
    gate, entered = asyncio.Event(), asyncio.Event()
    real = d._board_call

    async def held(verb, *args, **kw):
        if verb == "add_message" and "answer" in args:
            entered.set()
            await gate.wait()
        return await real(verb, *args, **kw)

    monkeypatch.setattr(d, "_board_call", held)
    answer = asyncio.ensure_future(d.answer_card_by_session("rm-1", _SHIP))
    await entered.wait()
    await _leaves(d)
    assert card["id"] in d._consults and _waiting(d, card) is None
    gate.set()
    assert (await answer)[1] == "answered"
    await d._settle_ended_reviews()
    assert card["id"] in d._review_merge_pending
    assert _waiting(d, card) is None and card["id"] not in d._consults
    assert len(opened) == 1


@pytest.mark.asyncio
async def test_a_verdict_wins_over_a_waiting_repeat(daemon, repo, monkeypatch):
    d, store, card, _opened = await _setup(daemon, repo, monkeypatch)
    _stub_close(d, monkeypatch)
    await _press(d, card)
    d._queue_review_merge(card["id"], "x", since=0.0)
    store.record_merge(card["id"], "blocked", merges.REVIEW_UNJUDGED_NOTE)
    await d._review_merge_from_answer(
        card["id"], {"session_id": "rm-1"}, _SHIP)
    assert _waiting(d, card) is None
    assert card["id"] in d._review_merge_pending
    assert not store.get(card["id"])["merge_note"]


@pytest.mark.asyncio
async def test_one_review_at_once_after_a_requeue(daemon, repo, monkeypatch):
    d, _store, card, opened = await _setup(daemon, repo, monkeypatch)
    await _press(d, card)
    await _reviewing(d, card)
    _stop(d, "rm-1")
    d._agents_snapshot_cache = {}
    d._bind_consults({}, time.time())
    # Marked, not settled: the turn is still this card's.
    assert (await _press(d, card))[0] is False
    await d._settle_ended_reviews()
    await d._settle_ended_reviews()
    _room_returns(d)
    await _flush(d)
    again = await _press(d, card)
    assert again[0] is False
    await _flush(d)
    assert len(opened) == 2 and list(d._consults) == [card["id"]]
    assert _waiting(d, card) is None


async def _limit_round(d, card, n):
    sid = f"rm-{n}"
    await _reviewing(d, card, sid)
    _stop(d, sid)
    await _leaves(d)


@pytest.mark.asyncio
async def test_the_fourth_stop_is_final_and_a_fresh_press_starts_over(
        daemon, repo, monkeypatch):
    d, store, card, opened = await _setup(daemon, repo, monkeypatch)
    seen = _events(d, monkeypatch)
    await _press(d, card)
    for n in range(1, 4):
        await _limit_round(d, card, n)
        assert _waiting(d, card), n
        await _flush(d)  # held for room: no repeat is counted
        await _flush(d)
        _room_returns(d)
        await _flush(d)
        assert len(opened) == n + 1
    await _limit_round(d, card, 4)
    row = store.get(card["id"])
    assert _waiting(d, card) is None and card["id"] not in d._consults
    assert row["merge_note"] == merges.REVIEW_LIMIT_STOPPED_NOTE
    assert merges.unjudged_cause(row["merge_note"]) == "usage limit"
    ended = [p for e, p in seen if e == "review_ended_unjudged"]
    assert [p["outcome"] for p in ended] == ["requeued"] * 3 + ["stopped"]
    assert ended[-1] == {"cause": "usage_limit", "outcome": "stopped",
                         "repeats": 4}
    held = [p for e, p in seen if e == "review_held_no_room"]
    assert [p["cause"] for p in held] == ["limit_stop"] * 3
    _room_returns(d)
    await _press(d, card)
    await _limit_round(d, card, 5)
    assert _waiting(d, card)
    assert d._lane_meta(card["id"])["limit_stops"] == 1


@pytest.mark.asyncio
async def test_another_end_is_blocked_once_and_not_repeated(
        daemon, repo, monkeypatch):
    d, store, card, opened = await _setup(daemon, repo, monkeypatch)
    seen = _events(d, monkeypatch)
    await _press(d, card)
    await _reviewing(d, card)
    await _leaves(d)
    await _leaves(d)
    await _flush(d)
    row = store.get(card["id"])
    assert row["merge_state"] == "blocked"
    assert row["merge_note"] == merges.REVIEW_UNJUDGED_NOTE
    assert merges.unjudged_cause(row["merge_note"]) == "no verdict"
    assert merges.unjudged_cause("Review & merge stopped: other") == ""
    assert len(opened) == 1 and _waiting(d, card) is None
    assert seen == [("review_ended_unjudged",
                     {"cause": "other", "outcome": "stopped", "repeats": 0})]


@pytest.mark.asyncio
async def test_a_reviewer_that_never_appeared_says_so(daemon, repo,
                                                      monkeypatch):
    d, store, card, _opened = await _setup(daemon, repo, monkeypatch)
    await _press(d, card)
    d._bind_consults({}, time.time() + dispatch.DISPATCH_BIND_WINDOW + 5)
    assert d._consults[card["id"]]["ended"] == "never_appeared"
    await d._settle_ended_reviews()
    assert store.get(card["id"])["merge_note"] == merges.REVIEW_UNJUDGED_NOTE


@pytest.mark.asyncio
async def test_a_running_goals_card_is_left_to_the_goal(daemon, repo,
                                                        monkeypatch):
    d, store = daemon
    goal, detail = store.create({
        "title": "Goal: x", "project": "bob", "root": repo, "prompt": "go",
        "tool": "claude", "column_name": "in_progress", "kind": "goal"})
    assert goal is not None, detail
    d, store, card, _opened = await _setup(daemon, repo, monkeypatch,
                                           goal_id=goal["id"])
    seen = _events(d, monkeypatch)
    await _press(d, card)
    await _reviewing(d, card)
    await _leaves(d)
    assert card["id"] not in d._consults
    assert not store.get(card["id"])["merge_state"]
    assert "the helper left without answering" in _notes(store, card)
    assert seen[-1][1]["outcome"] == "left_to_goal"


@pytest.mark.parametrize("purpose", ["review", "ask"])
def test_an_ask_and_a_plain_review_keep_todays_note(daemon, purpose):
    d, store = daemon
    card, _ = store.create({"title": "t", "project": "bob", "root": "/tmp",
                            "prompt": "go", "tool": "claude",
                            "column_name": "done"})
    d._consults[card["id"]] = {"session_id": "h-1", "purpose": purpose}
    assert d._bind_consults({}, time.time()) is True
    assert card["id"] not in d._consults
    assert _notes(store, card) == ["the helper left without answering"]


@pytest.mark.asyncio
async def test_a_restart_keeps_the_place_and_the_stop(daemon, repo,
                                                      monkeypatch):
    d, store, card, opened = await _setup(daemon, repo, monkeypatch)
    _main_at(d, 99)
    await _press(d, card)
    await _reviewing(d, card)
    _stop(d, "rm-1")
    place = d._consults[card["id"]]["line_since"]
    await d._save_review_merge_state()
    assert paths.REVIEW_MERGE_STATE_PATH.exists()
    d._consults, d._review_limit_stops = {}, {}
    d._restore_review_merge_state()
    assert d._consults[card["id"]]["line_since"] == place
    assert d._review_limit_stops["rm-1"]["review"] is True
    d._bind_consults({}, time.time())
    assert not d._consults[card["id"]].get("ended")  # the grace stands first
    d._bind_consults({}, time.time() + 1000)
    await d._save_review_merge_state()
    d._consults = {}
    d._restore_review_merge_state()
    assert d._consults[card["id"]]["ended"] == "left"
    await d._settle_ended_reviews()
    assert _waiting(d, card)["since"] == place
    await d._save_review_merge_state()
    d._card_press_waiting = {}
    d._restore_review_merge_state()
    assert _waiting(d, card)["room"] is True and len(opened) == 1


@pytest.mark.asyncio
async def test_a_file_without_the_new_keys_restores(daemon, repo, monkeypatch):
    d, store, card, _opened = await _setup(daemon, repo, monkeypatch)
    d._restore_review_merge_state({"consults": {card["id"]: {
        "session_id": "rm-1", "purpose": "review_merge", "started": 1234.0,
        "root": repo}}})
    assert "line_since" not in d._consults[card["id"]]
    assert d._review_limit_stops == {}
    _stop(d, "rm-1")
    d._bind_consults({}, time.time() + 1000)
    await d._settle_ended_reviews()
    assert _waiting(d, card)["since"] == 1234.0


@pytest.mark.asyncio
async def test_a_room_held_press_runs_no_git_on_a_push(daemon, repo,
                                                       monkeypatch):
    d, store, card, _opened = await _setup(daemon, repo, monkeypatch)
    _main_at(d, 100)
    await _press(d, card)
    calls = _git_calls(d, monkeypatch)
    gates: list = []

    def gate(*_a, **kw):
        if kw.get("busy", True):  # the press's gate, not the card's drawing
            gates.append(1)
        return "", "", "", ""

    monkeypatch.setattr(d, "_merge_gate_sync", gate)
    await _flush(d)
    assert calls == [] and gates == []
    _main_at(d, 100, resets=7200)
    was = _waiting(d, card)["room_until"]
    await _flush(d)
    assert _waiting(d, card)["room_until"] >= was and gates == []


@pytest.mark.asyncio
async def test_a_card_that_leaves_done_while_held_is_dropped(
        daemon, repo, monkeypatch):
    d, store, card, opened = await _setup(daemon, repo, monkeypatch)
    _main_at(d, 100)
    await _press(d, card)
    store.update(card["id"], {"column_name": "backlog"})
    await _flush(d)
    assert _waiting(d, card) is None and opened == []


_NO_VERDICT = "I looked at the branch and could not finish."


@pytest.mark.asyncio
async def test_an_answer_without_a_verdict_is_blocked_once(daemon, repo,
                                                           monkeypatch):
    d, store, card, opened = await _setup(daemon, repo, monkeypatch)
    seen = _events(d, monkeypatch)
    await _press(d, card)
    await _reviewing(d, card)
    for _ in range(merges.REVIEW_FORM_TRIES):
        assert (await d.answer_card_by_session("rm-1", _NO_VERDICT))[1] \
            == merges.REVIEW_NO_VERDICT_REFUSAL
    assert (await d.answer_card_by_session("rm-1", _NO_VERDICT))[1] \
        == "answered"
    await d.answer_card_by_session("rm-1", _NO_VERDICT)
    await d._settle_ended_reviews()
    await _flush(d)
    row = store.get(card["id"])
    assert row["merge_state"] == "blocked"
    assert row["merge_note"] == merges.REVIEW_UNJUDGED_NOTE
    assert len(opened) == 1 and _waiting(d, card) is None
    assert seen == [("review_ended_unjudged",
                     {"cause": "other", "outcome": "stopped", "repeats": 0})]


@pytest.mark.asyncio
async def test_an_answer_without_a_verdict_leaves_a_goals_card_to_it(
        daemon, repo, monkeypatch):
    d, store = daemon
    goal, detail = store.create({
        "title": "Goal: x", "project": "bob", "root": repo, "prompt": "go",
        "tool": "claude", "column_name": "in_progress", "kind": "goal"})
    assert goal is not None, detail
    d, store, card, _opened = await _setup(daemon, repo, monkeypatch,
                                           goal_id=goal["id"])
    seen = _events(d, monkeypatch)
    await _press(d, card)
    await _reviewing(d, card)
    for _ in range(merges.REVIEW_FORM_TRIES + 1):
        await d.answer_card_by_session("rm-1", _NO_VERDICT)
    assert not store.get(card["id"])["merge_state"]
    assert seen[-1][1]["outcome"] == "left_to_goal"


@pytest.mark.asyncio
@pytest.mark.parametrize("repeat", [True, False])
async def test_an_answer_without_a_verdict_and_a_waiting_press(
        daemon, repo, monkeypatch, repeat):
    d, store, card, _opened = await _setup(daemon, repo, monkeypatch)
    await _press(d, card)
    d._queue_review_merge(card["id"], "x", since=0.0, repeat=repeat)
    d._consults.pop(card["id"])
    await d._review_merge_from_answer(card["id"], {}, _NO_VERDICT)
    if repeat:
        assert _waiting(d, card) is None
        assert store.get(card["id"])["merge_state"] == "blocked"
    else:
        assert _waiting(d, card)["since"] == 0.0
        assert not store.get(card["id"])["merge_state"]


@pytest.mark.asyncio
async def test_a_press_on_the_repeat_makes_it_the_persons(daemon, repo,
                                                          monkeypatch):
    d, _store, card, _opened = await _setup(daemon, repo, monkeypatch)
    d._queue_review_merge(card["id"], "x", since=0.0, repeat=True)
    assert (await d.review_merge_card(card["id"]))[0]
    assert "repeat" not in _waiting(d, card)


@pytest.mark.parametrize("note, words", [
    (merges.REVIEW_LIMIT_STOPPED_NOTE, "a usage limit"),
    (merges.REVIEW_UNJUDGED_NOTE, "a review with no verdict"),
])
@pytest.mark.asyncio
async def test_the_stop_reason_reaches_the_chief_and_the_lead(
        daemon, repo, monkeypatch, note, words):
    """Through the published board, which never carries the note."""
    d, store, card, _opened = await _setup(daemon, repo, monkeypatch)
    before = chief.card_marks(d._build_board_state()["cards"])
    store.record_merge(card["id"], "blocked", note)
    d._board_state = d._build_board_state()
    published = next(c for c in d._board_state["cards"]
                     if c["id"] == card["id"])
    assert "merge_note" not in published
    lines, _ = chief.diff(before, chief.card_marks(d._board_state["cards"]),
                          {}, {})
    assert any(words in line for line in lines)

    queued: list = []
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [
        {"tab": "main", "session_id": "lead-main", "label": "main tab"}])
    monkeypatch.setattr(d, "_delegate_queue",
                        lambda _sid, _target, _tab, text, _label, **_kw:
                        queued.append(text) or (True, "queued"))
    monkeypatch.setattr(d, "_chief_save_lines", lambda: None)
    d._chief_state()["coordinating"] = {card["id"]: {
        "tab": "main", "at": 1000.0, "column": "done"}}
    d._coordination_pass(d._chief_state(), {}, 1010.0, "bob")
    assert len(queued) == 1 and words in queued[0]


@pytest.mark.asyncio
async def test_room_returned_stops_the_card_saying_it_waits_for_room(
        daemon, repo, monkeypatch):
    d, store, card, opened = await _setup(daemon, repo, monkeypatch)
    _main_at(d, 100)
    await _press(d, card)
    assert _waiting(d, card)["room"] is True
    place = _waiting(d, card)["since"]
    _room_returns(d)
    monkeypatch.setattr(d, "_merge_gate_sync", lambda *_a, **_kw:
                        (merges.CARD_LIVE_REFUSAL, "", "", ""))
    await _flush(d)
    entry = _waiting(d, card)
    assert entry["since"] == place
    assert "room" not in entry and "room_until" not in entry
    assert entry["held_since"] >= place and opened == []


@pytest.mark.asyncio
async def test_a_restart_behind_a_room_held_repeat_keeps_the_stop(
        daemon, repo, monkeypatch):
    d, store, card, opened = await _setup(daemon, repo, monkeypatch)
    _main_at(d, 99)
    await _press(d, card)
    await _reviewing(d, card)
    _stop(d, "rm-1")
    await _leaves(d)
    assert _waiting(d, card)["room"] is True and d._consults == {}
    await d._save_review_merge_state()
    d._card_press_waiting, d._review_limit_stops = {}, {}
    d._restore_review_merge_state()
    assert d._review_limit_stops["rm-1"]["review"] is True
    await _flush(d)
    assert len(opened) == 1 and _waiting(d, card)["room"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("limited", [True, False])
async def test_the_settle_steps_note_is_written_off_the_loop(
        daemon, repo, monkeypatch, limited):
    d, store, card, _opened = await _setup(daemon, repo, monkeypatch)
    await _press(d, card)
    await _reviewing(d, card)
    if limited:
        _stop(d, "rm-1")
    threads: list = []
    write = store.add_message

    def spy(*args, **kwargs):
        threads.append(threading.current_thread())
        return write(*args, **kwargs)

    monkeypatch.setattr(store, "add_message", spy)
    await _leaves(d)
    assert threads and threading.current_thread() not in threads


# -- a reviewer that answers "wait": the test line was slow ---------------------

_WAIT = "VERDICT: WAIT — the test queue is slow\nThe host suite is left."


def _tip(repo, store, card):
    return _git(repo, "rev-parse", store.get(card["id"])["worktree_branch"]).strip()


async def _waits(d, card, sid="rm-1"):
    await _reviewing(d, card, sid)
    await d.answer_card_by_session(sid, _WAIT)


@pytest.mark.asyncio
async def test_slow_line_wait_keeps_the_place_and_stores_no_verdict(
        daemon, repo, monkeypatch):
    d, store, card, opened = await _setup(daemon, repo, monkeypatch)
    closed = _stub_close(d, monkeypatch)
    seen = _events(d, monkeypatch)
    later = await _done_card(d, store, repo, title="later", file="d.txt")
    await _press(d, card)
    place = d._consults[card["id"]]["line_since"]
    tip = _tip(repo, store, card)
    await _reviewing(d, card)
    await _press(d, later)
    await d.answer_card_by_session("rm-1", _WAIT)
    row = store.get(card["id"])
    assert _waiting(d, card)["since"] == place
    assert d._review_merge_line(_waiting(d, card)["root"]) == [card["id"], later["id"]]
    assert not row["review_verdict"] and not row["merge_state"]
    assert d._review_merge_pending == {}
    assert closed == ["rm-1"]
    assert merges.REVIEW_SLOW_LINE_REQUEUED_NOTE in _notes(store, card)
    assert ("review_ended_unjudged",
            {"cause": "slow_line", "outcome": "requeued", "repeats": 1}) in seen
    await _flush(d)
    assert len(opened) == 2
    prompt = opened[1]["argv"][-1]
    assert merges.REVIEW_WAITED_ORDERS.format(tip) in prompt
    assert tip not in opened[0]["argv"][-1]
    assert d._consults[card["id"]]["line_since"] == place
    assert not d._lane_meta(card["id"]).get("waited_tip")


@pytest.mark.asyncio
async def test_slow_line_third_wait_stops_and_a_fresh_press_starts_over(
        daemon, repo, monkeypatch):
    d, store, card, opened = await _setup(daemon, repo, monkeypatch)
    _stub_close(d, monkeypatch)
    seen = _events(d, monkeypatch)
    await _press(d, card)
    for n in (1, 2):
        await _waits(d, card, f"rm-{n}")
        assert _waiting(d, card), n
        await _flush(d)
    assert len(opened) == 3
    await _waits(d, card, "rm-3")
    row = store.get(card["id"])
    assert _waiting(d, card) is None and card["id"] not in d._consults
    assert row["merge_state"] == "blocked"
    assert row["merge_note"] == merges.REVIEW_SLOW_LINE_NOTE
    assert not row["review_verdict"]
    assert merges.unjudged_cause(row["merge_note"]) == "slow test line"
    ended = [p for e, p in seen if e == "review_ended_unjudged"]
    assert [p["outcome"] for p in ended] == ["requeued", "requeued", "stopped"]
    assert ended[-1] == {"cause": "slow_line", "outcome": "stopped", "repeats": 3}
    await _press(d, card)
    await _waits(d, card, "rm-4")
    assert _waiting(d, card)
    assert d._lane_meta(card["id"])["slow_line"] == 1


@pytest.mark.asyncio
async def test_slow_line_on_a_goals_card_is_no_stop(daemon, repo, monkeypatch):
    d, store = daemon
    goal, detail = store.create({
        "title": "Goal: x", "project": "bob", "root": repo, "prompt": "go",
        "tool": "claude", "column_name": "in_progress", "kind": "goal"})
    assert goal is not None, detail
    d, store, card, _opened = await _setup(daemon, repo, monkeypatch,
                                           goal_id=goal["id"])
    _stub_close(d, monkeypatch)
    seen = _events(d, monkeypatch)
    await _press(d, card)
    for n in (1, 2, 3):
        await _waits(d, card, f"rm-{n}")
        await _flush(d)
    assert not store.get(card["id"])["merge_state"]
    assert seen[-1][1] == {"cause": "slow_line", "outcome": "left_to_goal",
                           "repeats": 3}


@pytest.mark.asyncio
async def test_slow_line_a_card_that_left_done_is_dropped(daemon, repo,
                                                          monkeypatch):
    d, store, card, _opened = await _setup(daemon, repo, monkeypatch)
    _stub_close(d, monkeypatch)
    await _press(d, card)
    await _reviewing(d, card)
    store.record_merge(card["id"], "merged")
    await d.answer_card_by_session("rm-1", _WAIT)
    assert _waiting(d, card) is None


@pytest.mark.asyncio
async def test_slow_line_a_restart_keeps_the_place_the_count_and_the_tip(
        daemon, repo, monkeypatch):
    d, store, card, opened = await _setup(daemon, repo, monkeypatch)
    _stub_close(d, monkeypatch)
    await _press(d, card)
    place = d._consults[card["id"]]["line_since"]
    tip = _tip(repo, store, card)
    await _waits(d, card)
    await d._save_review_merge_state()
    d._consults, d._card_press_waiting, d._review_merge_meta = {}, {}, {}
    d._restore_review_merge_state()
    assert _waiting(d, card)["since"] == place
    assert d._lane_meta(card["id"])["slow_line"] == 1
    assert d._lane_meta(card["id"])["waited_tip"] == tip


@pytest.mark.asyncio
@pytest.mark.parametrize("answer, verdict", [
    (_SHIP, "ship"), ("VERDICT: STOP — red", "stop")])
async def test_slow_line_wait_then_a_verdict_is_that_verdict(
        daemon, repo, monkeypatch, answer, verdict):
    d, store, card, _opened = await _setup(daemon, repo, monkeypatch)
    _stub_close(d, monkeypatch)
    await _press(d, card)
    await _waits(d, card)
    await _flush(d)
    await _reviewing(d, card, "rm-2")
    await d.answer_card_by_session("rm-2", answer)
    assert store.get(card["id"])["review_verdict"] == verdict
    assert (card["id"] in d._review_merge_pending) is (verdict == "ship")
    assert not d._lane_meta(card["id"]).get("slow_line")


@pytest.mark.asyncio
async def test_slow_line_wait_from_a_run_review_changes_nothing(daemon, repo,
                                                               monkeypatch):
    d, store, card, _opened = await _setup(daemon, repo, monkeypatch)
    d._consults[card["id"]] = {"session_id": "h-1", "purpose": "review"}
    await d.answer_card_by_session("h-1", _WAIT)
    assert not store.get(card["id"])["review_verdict"]
    assert not store.get(card["id"])["merge_state"]
    assert _waiting(d, card) is None
