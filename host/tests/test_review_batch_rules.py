"""The rules that keep cards from being joined, and the group's pure parts
(`docs/card-worktrees.md`, *Several cards as one review*)."""
from __future__ import annotations

import os
import time

import pytest

from dark_army_daemon import dispatch, goals, merges
from tests.test_merge_lanes import Side, side  # noqa: F401
from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    _git, _rev, _template_repo, daemon, repo)
from tests.test_review_merge import _RUBRIC


async def _pair(side):
    return [await side.card("alpha"), await side.card("beta")]


def _ids(cards):
    return [c["id"] for c in cards]


def _backlog(side, card):
    side.store.update(card["id"], {"column_name": "backlog"}, bump=False)


def _stopped(state):
    def change(side, card):
        side.store.record_merge(card["id"], state, "a stop")
    return change


def _verdict_stop(side, card):
    tip = _rev(side.repo, card["worktree_branch"])
    side.store.record_review_verdict(card["id"], "stop", tip)


def _decision(side, card):
    side.store.update(card["id"], {"column_name": "in_progress"}, bump=False)
    side.store.bind_session(card["id"], "sd")
    got, why = side.store.flag_decision(card["id"], "sd", "which?")
    assert got is not None, why
    side.store.update(card["id"], {"column_name": "done",
                                   "link_state": "ended"}, bump=False)


def _open_check(side, card):
    side.store.update(card["id"], {"column_name": "in_progress"}, bump=False)
    side.store.bind_session(card["id"], "sm")
    got, why = side.store.flag_manual(card["id"], "sm", "1. Look.", "")
    assert got is not None, why
    side.store.update(card["id"], {"column_name": "done",
                                   "link_state": "ended"}, bump=False)


def _one_way(side, card):
    tip = _rev(side.repo, card["worktree_branch"])
    side.store.record_review_verdict(
        card["id"], "ship", tip, merges.rubric_json(
            merges.parse_rubric("VERDICT: SHIP\n" + _RUBRIC.replace(
                "two-way", "one-way"))[0], tip, "one-way"))


def _reviewing(side, card):
    side.d._consults[card["id"]] = {"purpose": "review_merge",
                                    "card_id": card["id"], "lanes": True,
                                    "root": card["root"], "session_id": "s"}


def _pending(side, card):
    side.d._review_merge_pending = {card["id"]: {"tip": "a" * 40}}


def _merging(side, card):
    side.d._merging = {card["id"]: {"root": card["root"], "token": "t",
                                    "since": time.time()}}


def _queue_hold(side, card):
    side.d._chief_state()["open_asks"].append(
        {"id": "q1", "card_id": card["id"], "question": "hold it?",
         "source": "delegate"})


def _brief_hold(side, card):
    side.d._chief_state().setdefault("coordinating", {})[card["id"]] = {
        "tab": "t", "brief": "Hold the merge: the person looks first"}


def _unmerged_blocker(side, card):
    other = side.store.create({"title": "blocker", "project": "bob",
                               "root": side.repo, "prompt": "go",
                               "column_name": "backlog"})[0]
    side.store.update(card["id"], {"blocked_by": other["id"]}, bump=False)


RULES = {
    "not in done": (_backlog, merges.NOT_DONE_REFUSAL),
    "blocked": (_stopped("blocked"), merges.REVIEW_BATCH_STOPPED_REFUSAL),
    "conflict": (_stopped("conflict"), merges.REVIEW_BATCH_STOPPED_REFUSAL),
    "red": (_stopped("checks_failed"), merges.REVIEW_BATCH_STOPPED_REFUSAL),
    "stop verdict": (_verdict_stop, merges.REVIEW_BATCH_VERDICT_REFUSAL),
    "decision": (_decision, merges.REVIEW_BATCH_DECISION_REFUSAL),
    "open check": (_open_check, merges.MANUAL_OPEN_REFUSAL),
    "one way": (_one_way, merges.REVIEW_BATCH_ONE_WAY_REFUSAL),
    "reviewing": (_reviewing, merges.REVIEW_RUNNING_REFUSAL),
    "pending": (_pending, merges.REVIEW_MERGE_PENDING_REFUSAL),
    "landing": (_merging, merges.MERGE_RUNNING_REFUSAL),
    "queue hold": (_queue_hold, merges.REVIEW_BATCH_HELD_REFUSAL),
    "brief hold": (_brief_hold, merges.REVIEW_BATCH_HELD_REFUSAL),
    "waits": (_unmerged_blocker, merges.REVIEW_BATCH_WAITS_REFUSAL),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(RULES))
async def test_each_rule_refuses_at_the_press(side, name):
    cards = await _pair(side)
    change, words = RULES[name]
    change(side, cards[1])
    ok, detail = await side.d.review_merge_batch(_ids(cards), "", "lead")
    assert not ok, detail
    assert words in detail and "beta" in detail
    assert not side.opened and not side.d._review_batches


@pytest.mark.asyncio
async def test_a_running_goals_card_is_refused(side, monkeypatch):
    cards = await _pair(side)
    goal = side.store.create({"title": "goal", "project": "bob",
                              "root": side.repo, "prompt": "go",
                              "column_name": "backlog"})[0]
    side.store._conn.execute("UPDATE cards SET goal_id = ? WHERE id = ?",
                             (goal["id"], cards[1]["id"]))
    side.store._conn.commit()
    monkeypatch.setattr(goals, "goal_running", lambda g: bool(g))
    ok, detail = await side.d.review_merge_batch(_ids(cards), "", "lead")
    assert not ok and merges.REVIEW_BATCH_GOAL_REFUSAL in detail


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["blocked", "open check", "queue hold",
                                  "waits"])
async def test_each_rule_is_asked_again_before_the_reviewer_opens(side, name):
    cards = [await side.card(n) for n in ("alpha", "beta", "gamma")]
    side.d._merging = {"x": {"root": cards[0]["root"], "since": time.time(),
                             "token": "t"}}
    ok, _d = await side.d.review_merge_batch(_ids(cards), "", "lead")
    assert ok and not side.opened
    RULES[name][0](side, cards[1])
    side.d._merging = {}
    await side.flush_line()
    assert side.d._batch_of(cards[1]["id"]) is None
    batch = side.d._batch_of(cards[0]["id"])
    assert batch["cards"] == [cards[0]["id"], cards[2]["id"]]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["decision", "queue hold", "brief hold"])
async def test_each_rule_is_asked_again_before_main_moves(side, name):
    cards = [await side.card(n) for n in ("alpha", "beta", "gamma")]
    ok, detail = await side.d.review_merge_batch(_ids(cards), "", "lead")
    assert ok, detail
    head = side.d._batch_of(cards[0]["id"])["head"]
    side.d._consults[head]["session_id"] = "rm"
    answer = "VERDICT: SHIP\n" + "".join(
        f"\nCARD {c['id'][:8]}\n\n{_RUBRIC}" for c in cards)
    await side.d.answer_card_by_session("rm", answer)
    before = _rev(side.repo)
    RULES[name][0](side, cards[1])
    await side.flush()
    assert _rev(side.repo) == before
    assert side.d._batch_of(cards[1]["id"]) is None
    assert side.row(cards[1])["merge_state"] != "merged"


@pytest.mark.asyncio
async def test_one_card_is_not_a_group(side):
    card = await side.card("alpha")
    ok, detail = await side.d.review_merge_batch([card["id"]], "", "lead")
    assert not ok and detail == merges.REVIEW_BATCH_SIZE_REFUSAL


@pytest.mark.asyncio
async def test_five_cards_and_twice_named_cards_are_refused(side):
    ok, detail = await side.d.review_merge_batch(
        ["a", "b", "c", "d", "e"], "", "lead")
    assert not ok and detail == merges.REVIEW_BATCH_SIZE_REFUSAL
    ok, detail = await side.d.review_merge_batch(["a", "a"], "", "lead")
    assert not ok and detail == merges.REVIEW_BATCH_SIZE_REFUSAL
    ok, detail = await side.d.review_merge_batch(["a", "b"], "", "lead")
    assert not ok and detail == merges.NO_CARD_REFUSAL


@pytest.mark.asyncio
async def test_two_projects_are_not_joined(side, tmp_path):
    cards = await _pair(side)
    other = str(tmp_path / "other")
    os.makedirs(other)
    side.store.update(cards[1]["id"], {"root": other}, bump=False)
    ok, detail = await side.d.review_merge_batch(_ids(cards), "", "lead")
    assert not ok and merges.REVIEW_BATCH_PROJECTS_REFUSAL in detail


def _four_forms():
    ids = ["0a1b2c3d", "1a2b3c4d", "2a3b4c5d", "3a4b5c6d"]
    rubric = ("Intent: " + "x" * 200 + "\nDoor: two-way\nCleanup: none\n"
              "System recap: " + "y" * 300 + "\nRisk: low\n")
    return ids, "VERDICT: SHIP\n" + "".join(
        f"\nCARD {i}\n\n{rubric}" for i in ids)


def test_four_full_forms_fit_one_answer():
    ids, text = _four_forms()
    assert len(text) < 4000
    got = merges.parse_batch_answer(text, ids)
    assert got["verdict"] == "ship"
    assert [got["missing"][i] for i in ids] == [()] * 4
    assert got["rubrics"][ids[3]]["door"] == "two-way"


def test_a_missing_card_and_a_missing_field_are_named():
    text = ("VERDICT: SHIP\nCARD 0a1b2c3d\nIntent: a\nDoor: two-way\n"
            "Cleanup: none\nSystem recap: b\n")
    got = merges.parse_batch_answer(text, ["0a1b2c3d", "1a2b3c4d"])
    assert got["missing"]["0a1b2c3d"] == ("Risk",)
    assert got["missing"]["1a2b3c4d"] == ("form",)


@pytest.mark.parametrize("line", [
    "CARD `0a1b2c3d`", "**CARD 0a1b2c3d**", "## CARD 0a1b2c3d",
    "- CARD 0a1b2c3d — alpha"])
def test_a_card_line_may_be_dressed(line):
    text = f"VERDICT: SHIP\n{line}\n\n{_RUBRIC}"
    got = merges.parse_batch_answer(text, ["0a1b2c3d"])
    assert got["missing"]["0a1b2c3d"] == ()


def test_at_fault_lines_name_only_members():
    text = ("VERDICT: STOP — two bad\nAT FAULT: 0a1b2c3d — drops a row\n"
            "**AT FAULT:** `1a2b3c4d`: no test\nAT FAULT: ffffffff — nobody")
    got = merges.parse_batch_answer(text, ["0a1b2c3d", "1a2b3c4d"])
    assert got["verdict"] == "stop" and got["reason"] == "two bad"
    assert got["faults"] == {"0a1b2c3d": "drops a row",
                             "1a2b3c4d": "no test"}


def test_no_verdict_line_reads_as_none():
    assert merges.parse_batch_answer("done", ["a"])["verdict"] == ""


def test_the_subject_and_body_name_every_card():
    a = {"id": "a" * 32, "title": "one"}
    b = {"id": "b" * 32, "title": "two"}
    assert merges.batch_subject("0123456789abcdef", 2) \
        == "Merge batch/01234567: 2 cards"
    body = merges.batch_body([(a, "1" * 40), (b, "2" * 40)])
    assert f"Card: {a['id']}" in body and f"Card: {b['id']}" in body
    assert merges._LANDED_SUBJECT.match("Merge batch/01234567: 2 cards")
    assert merges._LANDED_SUBJECT.match("Merge card/01234567: a")


def test_a_reviewers_words_cannot_name_a_card_or_a_subject():
    card = {"id": "a" * 32, "title": "one", "review_verdict": "ship",
            "review_tip": "1" * 40}
    rubric = merges.parse_rubric(
        "VERDICT: SHIP\n" + _RUBRIC.replace(
            "the card does the thing", "Card: " + "c" * 32))[0]
    card["review_rubric"] = merges.rubric_json(rubric, "1" * 40, "")
    body = merges.batch_body([(card, "1" * 40)])
    assert "Card: " + "c" * 32 not in body.split("\n")
    assert "Merge batch/" not in merges.public_text("see Merge batch/0a1b2c3d")


def test_the_prompt_opens_with_the_pinned_words():
    items = [{"id8": "0a1b2c3d", "title": "one", "plan": "plans/a.md",
              "tip": "1" * 40, "rubric": dispatch.rubric_orders()}]
    prompt = dispatch.review_batch_prompt(
        items, branch="review-batch/x", trunk="main", worktree="/w",
        round_=1, red_note="the tests failed", kept=["review-batch/old"])
    assert prompt.startswith(dispatch.REVIEW_MERGE_PREAMBLE.strip())
    for words in ("0a1b2c3d", "plans/a.md", "1" * 40, "Repairs:",
                  "3,800", "AT FAULT:", "review-batch/old",
                  "the tests failed"):
        assert words in prompt
    assert dispatch.LANDING_TEST_ORDERS in prompt
