"""A question stays in the person's queue until they answer, dismiss or snooze
it (or its asker takes it back), and something ready for their pick joins it
once (`plans/2026-12-22-questions-stay-until-answered.md`)."""

from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import bearings, channel_server, chief, paths
from tests.test_chief_agent import chief_checkout  # noqa: F401
from tests.test_chief_queue import (ASK, _as_bob, _asked, _by, _events, _rows)
from tests.test_mission_control import (  # noqa: F401 — fixtures
    _close_all, _enrol, _real_spawn, checkout, daemon)

OTHER = ("Done. Question for the Chief Agent: Which colour?\n"
         "1. Red\n2. Blue")
LINK = "https://example.com/design/1"


def _reply(d, monkeypatch, ok=True):
    reply = AsyncMock(return_value=(ok, "" if ok else "a dialog is open"))
    monkeypatch.setattr(d, "reply_to_session", reply)
    return reply


def _pushed(d):
    return " ".join(c.args[1] for c in d.push_channel_event.await_args_list)


def _sids(d):
    return [a["session_id"] for a in d._chief_state()["open_asks"]]


async def _turn(d, now, **words):
    """Both Leads end a turn on these words; unnamed ones keep a quiet one."""
    rows = {"l1": "quiet", "l2": "quiet"}
    rows.update(words)
    d._agents_snapshot_cache = _rows(**rows)
    d.push_channel_event.reset_mock()
    await d._chief_pass(now)


def _say(*lines):
    return "I looked.\n" + "\n".join(lines)


def _card(cid, column="backlog", **kw):
    card = {"id": cid, "column_name": column, "title": f"Card {cid}",
            "project": "p", "plan_path": "plans/x.md", "link_state": "",
            "queue_state": "", "merge_state": "", "worktree_branch": ""}
    card.update(kw)
    return card


def _board(d, *cards):
    d._board_state = {"cards": list(cards)}


# --- a question stays --------------------------------------------------------


@pytest.mark.asyncio
async def test_a_lead_handed_more_work_keeps_its_question_and_gets_the_answer(
        daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    reply = _reply(d, monkeypatch)
    ok, detail = await d.chief_delegate("bob", "mission", "more work",
                                        tab="main")
    assert ok, detail
    assert "Which folder?" in detail                 # still open, said so
    assert "l1" in _sids(d)
    ask = _by(d, session_id="l1")[0]
    d._chief_state()["delegations"].clear()
    ok, detail = await d.chief_queue_answer(ask_id=ask["id"], option=1)
    assert ok, detail
    assert reply.await_args.args[0] == "l1"
    assert "l1" not in _sids(d)


@pytest.mark.asyncio
async def test_a_busy_line_hand_off_settles_nothing(daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    monkeypatch.setattr(d, "_delegate_free", lambda entry, **kw: False)
    monkeypatch.setattr(d, "_delegate_queue", lambda *a, **kw: (True, "queued"))
    ok, _ = await d.chief_delegate("bob", "mission", "later", tab="main")
    assert ok
    assert sorted(_sids(d)) == ["l1", "l2"]


@pytest.mark.asyncio
async def test_the_lead_running_again_keeps_its_question(daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    d._agents_snapshot_cache = {
        "running": [{"session_id": "l1"}],
        "sleeping": [{"session_id": "l2", "last_text": ASK + " "}]}
    await d._chief_pass(1020.0)
    assert sorted(_sids(d)) == ["l1", "l2"]


@pytest.mark.asyncio
async def test_a_second_question_is_kept_beside_the_first(daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    await _turn(d, 1020.0, l1=OTHER, l2=ASK + " ")
    assert sorted(a["question"] for a in _by(d, session_id="l1")) == [
        "Which colour?", "Which folder?"]


@pytest.mark.asyncio
async def test_the_same_question_again_is_one_item(daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    state = d._chief_state()
    first = _by(d, session_id="l1")[0]
    d._chief_ask_open(state, "l1", "mission", "tab main", ASK, 5000.0)
    (again,) = _by(d, session_id="l1")
    assert again["at"] == first["at"]


@pytest.mark.asyncio
async def test_the_oldest_leaves_past_the_cap_and_he_is_told(
        daemon, monkeypatch):
    d, _store = daemon
    seen = _events(d, monkeypatch)
    _as_bob(d, monkeypatch)
    monkeypatch.setattr(chief, "MAX_OPEN_ASKS", 2)
    for n in range(3):
        d.chief_queue_file("bob", f"Decide {n}?", [{"label": "a"}])
    assert [a["question"] for a in d._chief_state()["open_asks"]] == [
        "Decide 1?", "Decide 2?"]
    assert ("queue_item_withdrawn", {"reason": "overflow"}) in seen
    assert any("Decide 0?" in ln for ln in d._chief_state()["held_notes"])


@pytest.mark.asyncio
async def test_a_question_survives_a_restart(daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    await d._chief_saves_done()
    loaded = chief.load_queue(paths.CHIEF_QUEUE_PATH)
    assert {a["session_id"] for a in loaded} == {"l1", "l2"}
    assert all(a["digest"] for a in loaded)


@pytest.mark.asyncio
async def test_a_closed_tab_keeps_the_question_and_he_hears_once(
        daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    d._agents_snapshot_cache = _rows(l2=ASK + " ")
    d.push_channel_event.reset_mock()
    for n in range(4):
        await d._chief_pass(2000.0 + n * 100)
    assert "l1" in _sids(d)
    assert _by(d, session_id="l1")[0]["gone"] is True
    assert _pushed(d).count("conversation that asked has ended") == 1


@pytest.mark.asyncio
async def test_an_answer_for_a_closed_tab_goes_to_the_chief(
        daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    reply = _reply(d, monkeypatch)
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [
        {"tab": "main", "session_id": "l1-new", "label": "tab main"}])
    ask = _by(d, session_id="l1")[0]
    ok, detail = await d.chief_queue_answer(ask_id=ask["id"], option=1)
    assert ok, detail
    sid, text = reply.await_args.args
    assert sid == "bob" and "Which folder?" in text and "Docs" in text
    assert "l1" not in _sids(d)


@pytest.mark.asyncio
async def test_a_closed_tab_with_the_chief_closed_keeps_the_question(
        daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [])
    monkeypatch.setattr(d, "_chief_session_id", lambda: "")
    ask = _by(d, session_id="l1")[0]
    ok, detail = await d.chief_queue_answer(ask_id=ask["id"], option=1)
    assert not ok and "has ended" in detail
    assert "l1" in _sids(d)


@pytest.mark.asyncio
async def test_a_free_tab_with_no_question_is_cleared_first(
        daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch, l2="quiet")
    monkeypatch.setattr(d, "_delegate_has_history", lambda sid: True)
    pool = d._delegate_pool("mission")
    assert d._delegate_pick(pool)["session_id"] == "l2"
    assert d._delegate_pick(pool[:1])["session_id"] == "l1"   # never blocks


# --- taking it back ----------------------------------------------------------


def test_withdrawal_reads_the_line_and_ignores_quotes_and_code():
    assert chief.withdrawal(_say("Question withdrawn: answered in chat")) == [
        ("", "answered in chat")]
    assert chief.withdrawal(
        _say('**Question withdrawn ("Which folder"):** moot')) == [
            ("Which folder", "moot")]
    for text in ("```\nQuestion withdrawn: x\n```",
                 "> Question withdrawn: x",
                 "Say `Question withdrawn: x` when done.",
                 "    Question withdrawn: x",
                 "The question withdrawn: x was mine."):
        assert chief.withdrawal(text) == [], text


@pytest.mark.asyncio
async def test_a_withdrawal_with_a_reason_removes_it_and_tells_him(
        daemon, monkeypatch):
    d, _store = daemon
    seen = _events(d, monkeypatch)
    await _asked(d, monkeypatch)
    await _turn(d, 1020.0, l1=_say("Question withdrawn: answered in chat"),
                l2=ASK + " ")
    assert _sids(d) == ["l2"]
    assert ("queue_item_withdrawn", {"reason": "lead"}) in seen
    lines = d._chief_state()["lines"]
    assert any("took back" in ln and "answered in chat" in ln
               for ln in lines) or "answered in chat" in _pushed(d)


@pytest.mark.asyncio
async def test_a_withdrawal_without_a_reason_removes_nothing(
        daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    await _turn(d, 1020.0, l1=_say("Question withdrawn:"), l2=ASK + " ")
    assert sorted(_sids(d)) == ["l1", "l2"]
    said = " ".join(d._chief_state()["lines"]) + _pushed(d)
    assert "gave no reason" in said


@pytest.mark.asyncio
async def test_several_open_need_the_first_words(daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    await _turn(d, 1020.0, l1=OTHER, l2=ASK + " ")
    await _turn(d, 1030.0, l1=_say("Question withdrawn: moot"), l2=ASK + " ")
    assert len(_by(d, session_id="l1")) == 2
    assert "which" in (" ".join(d._chief_state()["lines"]) + _pushed(d)).lower()
    await _turn(d, 1040.0,
                l1=_say('Question withdrawn ("Which colour"): moot'),
                l2=ASK + " ")
    assert [a["question"] for a in _by(d, session_id="l1")] == ["Which folder?"]


@pytest.mark.asyncio
async def test_a_withdrawn_question_may_be_asked_again(daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    await _turn(d, 1020.0, l1=_say("Question withdrawn: moot"), l2=ASK + " ")
    assert _sids(d) == ["l2"]
    await _turn(d, 1030.0, l1="Still stuck. " + ASK, l2=ASK + " ")
    assert sorted(_sids(d)) == ["l1", "l2"]


@pytest.mark.asyncio
async def test_a_turn_that_withdraws_and_asks_again_keeps_the_new_one(
        daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    words = _say("Question withdrawn: reworded") + "\n\n" + OTHER
    await _turn(d, 1020.0, l1=words, l2=ASK + " ")
    assert [a["question"] for a in _by(d, session_id="l1")] == ["Which colour?"]
    d._chief_state()["asked"].clear()                  # as after a restart
    await _turn(d, 1030.0, l1=words, l2=ASK + " ")
    assert [a["question"] for a in _by(d, session_id="l1")] == ["Which colour?"]


@pytest.mark.asyncio
async def test_a_superseded_report_still_withdraws(daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    d._chief_state()["delegations"]["l1"] = {
        "target": "mission", "at": 1015.0, "before": "quiet", "submits": 0,
        "label": "tab main", "seen_working": True}
    d._prompt_submits = {"l1": 5}
    await _turn(d, 1020.0, l1=_say("Question withdrawn: done already"),
                l2=ASK + " ")
    assert _sids(d) == ["l2"]


# --- answers_question --------------------------------------------------------


@pytest.mark.asyncio
async def test_answers_question_settles_the_one(daemon, monkeypatch):
    d, _store = daemon
    seen = _events(d, monkeypatch)
    await _asked(d, monkeypatch)
    _reply(d, monkeypatch)
    ok, detail = await d.chief_delegate(
        "bob", "mission", "the person said docs", tab="main",
        answers_question="Which folder")
    assert ok, detail
    assert _sids(d) == ["l2"]
    assert ("queue_item_withdrawn", {"reason": "chief_answered"}) in seen


@pytest.mark.asyncio
async def test_answers_question_with_no_match_sends_nothing(
        daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    reply = _reply(d, monkeypatch)
    ok, detail = await d.chief_delegate(
        "bob", "mission", "x", tab="main", answers_question="Which day")
    assert not ok and "no open question" in detail
    reply.assert_not_awaited()
    assert sorted(_sids(d)) == ["l1", "l2"]


@pytest.mark.asyncio
async def test_a_refused_send_settles_nothing(daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    _reply(d, monkeypatch, ok=False)
    ok, _ = await d.chief_delegate(
        "bob", "mission", "x", tab="main", answers_question="Which folder")
    assert not ok
    assert sorted(_sids(d)) == ["l1", "l2"]


def test_the_delegate_tool_carries_answers_question():
    props = channel_server.DELEGATE_TOOL["inputSchema"]["properties"]
    assert "answers_question" in props
    assert {"cards", "takes_back"} <= set(props)
    queue = channel_server.QUEUE_ASK_TOOL["inputSchema"]["properties"]
    assert {"ready", "link", "card_id"} <= set(queue)


# --- ready items -------------------------------------------------------------


def test_clean_link_takes_https_only():
    assert chief.clean_link(LINK) == LINK
    for bad in ("http://example.com/x", "file:///tmp/x", "https://",
                "https://u@example.com/", "https://example.com/\n",
                "https://example.com/" + "a" * 500, "javascript:alert(1)",
                "https://exa%6Dple.com/", "https://example.com%00.evil.io/"):
        assert chief.clean_link(bad) is None, bad
    assert chief.clean_link("") == ""


@pytest.mark.asyncio
async def test_a_ready_design_is_filed_once_across_a_restart(
        daemon, monkeypatch):
    d, _store = daemon
    seen = _events(d, monkeypatch)
    _as_bob(d, monkeypatch)
    ok, ident = d.chief_queue_file("bob", "Pick the design?", ready="design",
                                   link=LINK)
    assert ok, ident
    assert dict(seen)["queue_item_filed"]["ready"] == "design"
    wire = d.chief_asks_snapshot()[0]
    assert (wire["ready"], wire["link"], wire["card_id"]) == ("design", LINK, "")
    ok, detail = d.chief_queue_file("bob", "Again?", ready="design", link=LINK)
    assert not ok and "already asked" in detail
    d.chief_ask_dismiss(ident)
    await d._chief_saves_done()
    del d.__dict__["_chief"]                              # a restart
    ok, detail = d.chief_queue_file("bob", "Again?", ready="design", link=LINK)
    assert not ok and "already asked" in detail


def test_a_ready_design_needs_a_link_and_a_bad_link_is_refused(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    assert not d.chief_queue_file("bob", "Pick?", ready="design")[0]
    assert not d.chief_queue_file("bob", "Pick?", link="http://x.io")[0]
    assert not d.chief_queue_file("bob", "Pick?", ready="party")[0]
    assert d.chief_queue_file("bob", "Look?", link=LINK)[0]   # an ordinary one


def test_a_next_step_is_still_refused(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    ok, detail = d.chief_queue_file("bob", "Next?", lane="next", ready="design",
                                    link=LINK)
    assert not ok and detail == chief.NEXT_REFUSAL


@pytest.mark.parametrize("card,accepted", [
    (_card("a"), True),
    (_card("a", plan_path=""), False),
    (_card("a", queue_state="queued"), False),
    (_card("a", link_state="live"), False),
    (_card("a", "in_progress"), False),
])
def test_a_ready_plan_needs_a_waiting_planned_card(
        daemon, monkeypatch, card, accepted):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    _board(d, card)
    ok, _ = d.chief_queue_file("bob", "Start it?", ready="plan", card_id="a")
    assert ok is accepted


@pytest.mark.parametrize("card,accepted", [
    (_card("m", "done", worktree_branch="card/m"), True),
    (_card("m", "done"), False),
    (_card("m", "done", worktree_branch="b", merge_state="merged"), False),
    (_card("m", "done", worktree_branch="b", review_merge_phase="reviewing"),
     False),
    (_card("m", "backlog", worktree_branch="b"), False),
])
def test_a_ready_merge_needs_an_unmerged_done_branch(
        daemon, monkeypatch, card, accepted):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    _board(d, card)
    ok, _ = d.chief_queue_file("bob", "Merge it?", ready="merge", persons_word="show me first", card_id="m")
    assert ok is accepted


@pytest.mark.asyncio
async def test_a_ready_merge_asks_again_for_a_new_tip(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    _board(d, _card("m", "done", worktree_branch="b"))
    ok, ident = d.chief_queue_file("bob", "Merge?", ready="merge", persons_word="show me first",
                                   card_id="m", tip="aaa")
    assert ok
    d.chief_ask_dismiss(ident)
    assert not d.chief_queue_file("bob", "Merge?", ready="merge", persons_word="show me first",
                                  card_id="m", tip="aaa")[0]
    assert d.chief_queue_file("bob", "Merge?", ready="merge", persons_word="show me first",
                              card_id="m", tip="bbb")[0]


@pytest.mark.asyncio
async def test_a_ready_item_leaves_by_itself(daemon, monkeypatch):
    d, _store = daemon
    seen = _events(d, monkeypatch)
    _as_bob(d, monkeypatch)
    _board(d, _card("a"), _card("m", "done", worktree_branch="b"))
    assert d.chief_queue_file("bob", "Start?", ready="plan", card_id="a")[0]
    assert d.chief_queue_file("bob", "Merge?", ready="merge", persons_word="show me first", card_id="m")[0]
    state = d._chief_state()
    await d._queue_ready_sweep(state)
    assert len(state["open_asks"]) == 2
    _board(d, _card("a", link_state="dispatching"),
           _card("m", "done", worktree_branch="b", merge_state="merged"))
    await d._queue_ready_sweep(state)
    assert state["open_asks"] == []
    assert seen.count(("queue_item_withdrawn", {"reason": "settled"})) == 2


@pytest.mark.asyncio
async def test_the_ready_sweep_waits_for_a_board_and_reads_the_store(
        daemon, monkeypatch):
    d, store = daemon
    _as_bob(d, monkeypatch)
    _board(d, _card("m", "done", worktree_branch="b"))
    assert d.chief_queue_file("bob", "Merge?", ready="merge", persons_word="show me first", card_id="m")[0]
    state = d._chief_state()
    d._board_state = {}
    await d._queue_ready_sweep(state)
    assert len(state["open_asks"]) == 1
    _board(d)                                    # trimmed off the snapshot
    monkeypatch.setattr(store, "get", lambda cid: _card(
        "m", "done", worktree_branch="b"))
    await d._queue_ready_sweep(state)
    assert len(state["open_asks"]) == 1
    monkeypatch.setattr(store, "get", lambda cid: None)
    await d._queue_ready_sweep(state)
    assert state["open_asks"] == []


@pytest.mark.asyncio
async def test_a_board_that_cannot_be_read_keeps_a_ready_item(
        daemon, monkeypatch):
    d, store = daemon
    _as_bob(d, monkeypatch)
    _board(d, _card("m", "done", worktree_branch="b"))
    assert d.chief_queue_file("bob", "Merge?", ready="merge", persons_word="show me first", card_id="m")[0]
    state = d._chief_state()

    def broken(cid):
        raise OSError("disk")

    monkeypatch.setattr(store, "get", broken)
    await d._queue_ready_sweep(state)            # the pass goes on
    assert len(state["open_asks"]) == 1
    monkeypatch.setattr(store, "get", lambda cid: None)
    d._board_state = {"available": False, "cards": []}
    await d._queue_ready_sweep(state)
    assert len(state["open_asks"]) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("free", [True, False])
async def test_a_replacing_hand_off_settles_only_what_it_answers(
        daemon, monkeypatch, free):
    d, _store = daemon
    await _asked(d, monkeypatch)
    _reply(d, monkeypatch)
    monkeypatch.setattr(d, "_delegate_free", lambda entry, **kw: free)
    monkeypatch.setattr(d, "_delegate_queued", AsyncMock())
    ok, detail = await d.chief_delegate("bob", "mission", "changed: go left",
                                        tab="main", replaces=True)
    assert ok, detail
    assert "Which folder?" in detail and "l1" in _sids(d)
    ok, detail = await d.chief_delegate(
        "bob", "mission", "Docs", tab="main", replaces=True,
        answers_question="Which folder")
    assert ok, detail
    assert _sids(d) == ["l2"]


@pytest.mark.asyncio
async def test_the_channel_request_files_a_ready_card(daemon, monkeypatch):
    d, store = daemon
    _as_bob(d, monkeypatch)
    monkeypatch.setattr(d, "_board_request_session_fresh",
                        AsyncMock(return_value="bob"))
    monkeypatch.setattr(store, "get", lambda cid: _card(
        "m", "done", worktree_branch="b", review_tip="t1"))
    d._channels[1] = {"secret": "s3"}
    reply = await d._handle_chief_queue_request(
        {"port": 1, "secret": "s3", "question": "Merge?", "ready": "merge",
         "persons_word": "show me first",
         "card_id": "m"})
    assert reply["ok"], reply
    assert "merge:m@t1" in d._chief_state()["ready_asked"]


# --- the hour ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_hour_sends_one_line_for_three_items_once(
        daemon, monkeypatch):
    d, _store = daemon
    seen = _events(d, monkeypatch)
    await _asked(d, monkeypatch)
    d.chief_queue_file("bob", "Third?", [{"label": "a"}])
    for a in d._chief_state()["open_asks"]:
        a["at"] = 1000.0
    d.push_channel_event.reset_mock()
    await d._chief_pass(1000.0 + chief.QUEUE_REMIND_SECONDS - 10)
    assert "Still waiting" not in _pushed(d)
    await d._chief_pass(1000.0 + chief.QUEUE_REMIND_SECONDS + 100)
    await d._chief_pass(1000.0 + chief.QUEUE_REMIND_SECONDS + 100
                        + chief.NEWS_SECONDS)
    pushed = _pushed(d)
    assert pushed.count("Still waiting on the person after an hour") == 1
    assert "3 items" in pushed and "do not ask again" in pushed
    assert ("queue_item_reminded", {"count": 3}) in seen
    d.push_channel_event.reset_mock()
    await d._chief_pass(1000.0 + chief.QUEUE_REMIND_SECONDS + 9000)
    assert "Still waiting" not in _pushed(d)


@pytest.mark.asyncio
async def test_the_hour_is_quiet_while_snoozed_and_counts_from_the_wake(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    d.chief_queue_file("bob", "Put off?", [{"label": "a"}])
    state = d._chief_state()
    item = state["open_asks"][0]
    item["at"] = 1000.0
    state["snoozed"][item["id"]] = 50_000.0
    d._queue_remind(state, 40_000.0)
    assert not item["reminded"]
    d._agents_snapshot_cache = {}
    state["cards_baselined"] = True
    d._queue_snooze_sweep(state, 50_000.0)
    d._queue_remind(state, 50_000.0 + 60)
    assert not item["reminded"]
    d._queue_remind(state, 50_000.0 + chief.QUEUE_REMIND_SECONDS + 1)
    assert item["reminded"]


@pytest.mark.asyncio
async def test_the_hour_wakes_the_briefer_without_an_event(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    d.chief_queue_file("bob", "Waiting?", [{"label": "a"}])
    at = d._chief_state()["open_asks"][0]["at"]
    wait = d._chief_wait_seconds(at + 100)
    assert wait is not None
    assert wait == pytest.approx(chief.QUEUE_REMIND_SECONDS - 100, abs=2)


def test_the_hour_constant_and_the_line_is_bounded():
    assert chief.QUEUE_REMIND_SECONDS == 3600
    line = chief.queue_remind_line(
        [{"who": "w" * 200, "question": "q" * 900} for _ in range(40)])
    assert len(line) <= 900 and line.endswith("do not ask again.")


# --- the digest --------------------------------------------------------------


def _calls(queue, cards=()):
    return bearings.needs_your_call({}, {}, [], list(cards), [], queue=queue)


def test_the_digest_lists_a_waiting_question_with_no_session_id():
    (item,) = _calls([{"id": "q1", "source": "delegate", "session_id": "l1",
                       "who": "Bravo", "question": "Which folder?"}])
    assert item["text"] == "Bravo asks: Which folder?"
    assert item["kind"] == "question" and item["session_id"] == ""


def test_the_digest_has_no_duplicate_for_a_card():
    done = _card("m", "done", closed_by="s", closed_by_name="Cipher",
                 worktree_branch="b")
    plain = _calls([], [done])
    assert len(plain) == 1
    listed = _calls([{"id": "q", "source": "chief", "who": "Chief Agent",
                      "question": "Merge?", "ready": "merge", "card_id": "m"},
                     {"id": "c", "source": "card", "who": "Card m",
                      "question": "Pick?"}], [done])
    assert [i["text"] for i in listed] == ["Chief Agent asks: Merge?"]


@pytest.mark.asyncio
async def test_the_digest_leaves_a_snoozed_item_out(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    _ok, first = d.chief_queue_file("bob", "Awake one?", [{"label": "a"}])
    _ok, second = d.chief_queue_file("bob", "Sleeping one?", [{"label": "a"}])
    d._chief_state()["snoozed"][second] = 9e9
    text = str(d.bearings_snapshot())
    assert "Awake one?" in text and "Sleeping one?" not in text


# --- repairs from the audit ---------------------------------------------------


@pytest.mark.asyncio
async def test_a_quote_from_the_other_target_sends_nothing(
        daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    reply = _reply(d, monkeypatch)
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [
        {"tab": "s1", "session_id": "sup", "label": "Echo"}])
    ok, detail = await d.chief_delegate(
        "bob", "support", "Docs it is", answers_question="Which folder")
    assert not ok and "no open question" in detail
    reply.assert_not_awaited()
    assert sorted(_sids(d)) == ["l1", "l2"]


@pytest.mark.asyncio
async def test_a_closed_askers_answer_goes_to_no_other_lead(
        daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch, l2="quiet")
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [
        {"tab": "t2", "session_id": "l2", "label": "Bravo"}])
    hand = AsyncMock(return_value=(True, "handed"))
    monkeypatch.setattr(d, "_delegate_hand", hand)
    ok, detail = await d.chief_delegate(
        "bob", "mission", "Docs", answers_question="Which folder")
    assert not ok and "has ended" in detail
    hand.assert_not_awaited()
    assert _sids(d) == ["l1"]
    # Naming a tab is his own choice, and settles the one question.
    ok, detail = await d.chief_delegate(
        "bob", "mission", "Docs", tab="t2", answers_question="Which folder")
    assert ok, detail
    assert _sids(d) == []


@pytest.mark.asyncio
async def test_a_cards_reminder_is_not_repeated_after_a_restart(
        daemon, monkeypatch):
    d, _store = daemon
    seen = _events(d, monkeypatch)
    _as_bob(d, monkeypatch)
    card = _card("w", "active", decision_question="Ship it?")
    _board(d, card)
    state = d._chief_state()
    d._queue_cards_sweep(state, 1000.0)
    d._queue_remind(state, 1000.0 + chief.QUEUE_REMIND_SECONDS + 1)
    assert ("queue_item_reminded", {"count": 1}) in seen
    await d._chief_saves_done()
    d.__dict__.pop("_chief")                      # a restart
    state = d._chief_state()
    d._queue_cards_sweep(state, 9000.0)
    (item,) = state["open_asks"]
    assert item["reminded"] is True
    # Answered: the mark is pruned with the item.
    _board(d, _card("w", "active"))
    d._queue_cards_sweep(state, 9100.0)
    await d._chief_saves_done()
    assert chief.load_reminded_cards(paths.CHIEF_QUEUE_PATH) == set()


@pytest.mark.asyncio
@pytest.mark.parametrize("extra", [
    {"ready": "design", "link": LINK}, {"link": LINK}, {"card_id": "m"}])
async def test_a_wrong_secret_files_no_ready_item_or_link(
        daemon, monkeypatch, extra):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    monkeypatch.setattr(d, "_board_request_session_fresh",
                        AsyncMock(return_value="bob"))
    d._channels[1] = {"secret": "right"}
    for secret in ("wrong", ""):
        reply = await d._handle_chief_queue_request(
            {"port": 1, "secret": secret, "question": "Look?", **extra})
        assert not reply["ok"], reply
    assert not d._chief_state()["open_asks"]
    # A plain question still files from an older channel with no secret.
    reply = await d._handle_chief_queue_request(
        {"port": 1, "question": "Which?"})
    assert reply["ok"], reply


def test_the_channel_sends_its_secret_with_a_filing(monkeypatch):
    server = channel_server.ChannelServer.__new__(channel_server.ChannelServer)
    server.port, server.secret = 5, "sh"
    sent = []
    monkeypatch.setattr(server, "call_daemon",
                        lambda msg: sent.append(msg) or {"ok": True},
                        raising=False)
    server._call_queue_ask({"question": "q?"})
    assert sent[0]["secret"] == "sh"


def test_an_old_done_card_a_queue_item_names_rides_the_board(
        daemon, monkeypatch):
    d, store = daemon
    _as_bob(d, monkeypatch)
    card, detail = store.create({"title": "old", "column_name": "done"})
    assert card, detail
    monkeypatch.setattr(store, "done_since", lambda *a, **kw: [])
    monkeypatch.setattr(store, "done_awaiting_review", lambda *a, **kw: [])
    cid = card["id"]
    assert cid not in [c["id"] for c in d._build_board_state()["cards"]]
    ok, ident = d.chief_queue_file("bob", "Look?", card_id=cid,
                                   card=dict(card))
    assert ok, ident
    (row,) = [c for c in d._build_board_state()["cards"] if c["id"] == cid]
    assert not row.get("done_preview")
    d.chief_ask_dismiss(ident)
    assert cid not in [c["id"] for c in d._build_board_state()["cards"]]


def _clearing(d, monkeypatch, tab="main"):
    """Dark Army's `/clear` of `tab` is in flight; the pool still shows the
    old conversation."""
    d._chief_state()["pending"][tab] = object()
    queue = []
    monkeypatch.setattr(d, "_delegate_queue",
                        lambda *a, **kw: queue.append(a) or (True, "queued"))
    return queue


@pytest.mark.asyncio
async def test_an_answer_during_a_clear_goes_to_the_chief(
        daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch)
    reply = _reply(d, monkeypatch)
    queue = _clearing(d, monkeypatch)
    ask = _by(d, session_id="l1")[0]
    ok, detail = await d.chief_queue_answer(ask_id=ask["id"], option=1)
    assert ok, detail
    sid, text = reply.await_args.args
    assert sid == "bob" and "Which folder?" in text
    assert reply.await_count == 1 and not queue


@pytest.mark.asyncio
@pytest.mark.parametrize("tab", ["", "main"])
async def test_answers_question_during_a_clear_sends_nothing(
        daemon, monkeypatch, tab):
    d, _store = daemon
    await _asked(d, monkeypatch, l2="quiet")
    reply = _reply(d, monkeypatch)
    queue = _clearing(d, monkeypatch)
    ok, detail = await d.chief_delegate(
        "bob", "mission", "Docs", tab=tab, answers_question="Which folder")
    assert not ok and "has ended" in detail
    reply.assert_not_awaited()
    assert not queue and "l1" in _sids(d)


@pytest.mark.asyncio
async def test_a_tab_is_clearing_while_the_clear_is_typed(
        daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    monkeypatch.setattr(d, "_delegate_parked", lambda sid: False)
    monkeypatch.setattr(d, "_delegate_has_history", lambda sid: True)
    seen = []

    async def wrap(sid, still=None):
        seen.append(d._asker_clearing("main"))
        return False, "no"

    monkeypatch.setattr(d, "wrap_up_session", wrap)
    await d._delegate_hand_free(
        "bob", "mission", {"tab": "main", "session_id": "l1",
                           "label": "Alpha"}, "work")
    assert seen == [True] and not d._asker_clearing("main")


@pytest.mark.asyncio
async def test_an_old_card_joining_for_open_is_not_told_as_new(
        daemon, monkeypatch):
    d, store = daemon
    _as_bob(d, monkeypatch)
    card, detail = store.create({"title": "ancient", "column_name": "done"})
    assert card, detail
    monkeypatch.setattr(store, "done_since", lambda *a, **kw: [])
    monkeypatch.setattr(store, "done_awaiting_review", lambda *a, **kw: [])
    d._agents_snapshot_cache = {}
    d._board_state = d._build_board_state()
    await d._chief_pass(1000.0)
    d.push_channel_event.reset_mock()
    ok, ident = d.chief_queue_file("bob", "Look?", card_id=card["id"],
                                   card=dict(card))
    assert ok, ident
    d._board_state = d._build_board_state()
    assert card["id"] in [c["id"] for c in d._board_state["cards"]]
    d.chief_ask_dismiss(ident)          # before the next look, frame unbuilt
    await d._chief_pass(9000.0)
    assert "New card" not in _pushed(d)


# --- held with him first (`docs/chief-agent.md`) ----------------------------


async def _held(d, monkeypatch, now, words=ASK):
    """A Lead's ordinary question, filed while the Chief Agent is open."""
    _as_bob(d, monkeypatch)
    monkeypatch.setattr(d, "_deliver_batch", lambda batch: d.rows.extend(batch))
    d.rows = []
    d._agents_snapshot_cache = _rows(l1="quiet", l2="quiet")
    await d._chief_pass(now - 10)
    d._agents_snapshot_cache = _rows(l1=words, l2="quiet")
    await d._chief_pass(now)
    (item,) = _by(d, session_id="l1")
    assert d.chief_asks_snapshot() == []
    return item


@pytest.mark.parametrize("how", ["pass_on", "filed"])
@pytest.mark.asyncio
async def test_he_passes_a_question_on(daemon, monkeypatch, how):
    d, _store = daemon
    # He cannot be briefed, so the held line stays gathered.
    monkeypatch.setattr(d, "_chief_deliver", AsyncMock(return_value=False))
    item = await _held(d, monkeypatch, time.time())
    ident, options = item["id"], item["options"]
    lines = d._chief_state()["lines"]
    assert any(chief.HELD_HEAD in line for line in lines)
    monkeypatch.setattr(d, "_board_request_session_fresh",
                        AsyncMock(return_value="bob"))
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
    d._channels[1] = {"secret": "s"}
    if how == "pass_on":
        msg = {"port": 1, "pass_on": "Which folder?"}
        assert (await d._handle_chief_queue_request(msg))["ok"] is False
        assert d.chief_asks_snapshot() == []
        reply = await d._handle_chief_queue_request({**msg, "secret": "s"})
        assert reply["ok"], reply
    else:
        ok, detail = d.chief_queue_file("bob", "Which folder?", [])
        assert ok, detail
    (only,) = d.chief_asks_snapshot()
    assert only["id"] == ident and only["options"] == options
    assert _by(d, session_id="l1")[0]["id"] == ident
    assert len(d._chief_state()["open_asks"]) == 1
    assert len(d.rows) == 1
    # The line that said it was his is no longer waiting to be sent.
    assert not any(chief.HELD_HEAD in line for line in d._chief_state()["lines"])


@pytest.mark.asyncio
async def test_his_answer_wins_over_the_clock(daemon, monkeypatch):
    d, _store = daemon
    now = time.time()
    item = await _held(d, monkeypatch, now)
    entered, go, ok = asyncio.Event(), asyncio.Event(), [True]

    async def hand(*args, **kwargs):
        entered.set()
        await go.wait()
        return ok[0], "" if ok[0] else "it is busy"

    monkeypatch.setattr(d, "_delegate_hand", hand)

    async def answer(quote="Which folder?"):
        return await d.chief_delegate(
            "bob", "mission", "Use Docs.\nMore.", tab="main",
            answers_question=quote)

    monkeypatch.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
    task = asyncio.create_task(answer())
    await entered.wait()
    d._queue_holds_check(now + chief.HOLD_SECONDS + 5)
    refused, words = d.chief_queue_snooze(item["id"], "wake")
    assert not refused and words == "The Chief Agent is answering this one now."
    # The deadline passes while he is still typing: not the person's yet.
    _by(d, session_id="l1")[0]["held_until"] = time.time() - 1
    assert d.chief_asks_snapshot() == [] and d.chief_queue_awake() == []
    answered = await d.chief_queue_answer(item["id"], option=1)
    assert answered == (False, words)
    assert d.chief_ask_dismiss(item["id"]) == (False, words)
    assert d.chief_queue_snooze(item["id"], "hour") == (False, words)
    go.set()
    assert (await task)[0]
    assert d.rows == [] and _by(d, session_id="l1") == []
    (done,) = d.chief_held_snapshot()["settled"]
    assert done["question"] == "Which folder?" and done["answer"] == "Use Docs."

    # A delivery that fails after the deadline shows the question, once.
    item = await _held(d, monkeypatch, time.time(), OTHER)
    entered.clear()
    go.clear()
    ok[0] = False
    task = asyncio.create_task(answer("Which colour?"))
    await entered.wait()
    _by(d, session_id="l1")[0]["held_until"] = time.time() - 1
    go.set()
    assert not (await task)[0]
    d._queue_holds_check(time.time() + 1)
    assert len(d.rows) == 1
    assert [a["id"] for a in d.chief_asks_snapshot()] == [item["id"]]


@pytest.mark.asyncio
async def test_the_full_queue_never_drops_a_held_question(daemon, monkeypatch):
    d, _store = daemon
    now = time.time()
    item = await _held(d, monkeypatch, now)
    monkeypatch.setattr(chief, "MAX_OPEN_ASKS", 1)
    for n in range(2):
        d.chief_queue_file("bob", f"Decide {n}?", [{"label": "a"}])
    assert item["id"] in [a["id"] for a in d._chief_state()["open_asks"]]
    d._queue_holds_check(now + chief.HOLD_SECONDS + 1)
    assert item["id"] in [a["id"] for a in d.chief_asks_snapshot()]
