"""Several finished cards as one review and one landing
(`docs/card-worktrees.md`, *Several cards as one review*).

On `test_merge_lanes.py`'s `Side` harness: a real board, a real git
repository, the real managed landing text over a stand-in
`tools/landing_check.py`, `dispatch.spawn_local` stubbed.
"""
from __future__ import annotations

import asyncio
import json
import os
import time

import pytest

from dark_army_daemon import (feature_flags, merges, project_scripts,
                              worktrees)
from tests.test_merge_lanes import (  # noqa: F401  (fixtures and helpers)
    BODY, Side, _edit_shared, side)
from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    _git, _rev, _settle, _template_repo, daemon, repo)
from tests.test_review_merge import _RUBRIC


def _id8(card):
    return worktrees.short_id(card["id"])


def _answer(cards, rubric=_RUBRIC):
    return "VERDICT: SHIP\n" + "".join(
        f"\nCARD {_id8(c)}\n\n{rubric}" for c in cards)


async def _three(side):
    return [await side.card(n) for n in ("alpha", "beta", "gamma")]


def _first_parents(side):
    return int(_git(side.repo, "rev-list", "--count", "--first-parent",
                    "main").strip())


def _events(side, monkeypatch):
    seen: list = []
    monkeypatch.setattr(side.d, "track_event",
                        lambda name, props=None, *a, **k:
                        seen.append((name, dict(props or {}))))
    return seen


async def _press(side, cards, reason="small ones", by="lead", sid="rm-batch"):
    ok, detail = await side.d.review_merge_batch(
        [c["id"] for c in cards], reason, by)
    assert ok, detail
    batch = side.d._batch_of(cards[0]["id"])
    if batch:
        entry = side.d._consults.get(batch["head"])
        if entry:
            entry["session_id"] = sid
    return detail


def _head(side, card):
    batch = side.d._batch_of(card["id"])
    assert batch, "no group holds this card"
    return side.row({"id": batch["head"]})


async def _answer_batch(side, card, text, sid="rm-batch"):
    head = _head(side, card)
    side.d._consults[head["id"]]["session_id"] = sid
    _msg, detail = await side.d.answer_card_by_session(sid, text)
    assert detail == "answered"
    await _settle(side.d)


async def _next_round(side, sid="rm-batch"):
    await side.flush_line()
    for entry in side.d._consults.values():
        if entry.get("batch"):
            entry["session_id"] = sid


def _notes(side, card):
    return " ".join(m["text"] for m in side.store.messages(card["id"]))


@pytest.mark.asyncio
async def test_three_cards_one_review_one_move(side):
    cards = await _three(side)
    before = _first_parents(side)
    await _press(side, cards)
    assert len(side.opened) == 1
    await _answer_batch(side, cards[0], _answer(cards))
    await side.flush()
    assert [side.row(c)["merge_state"] for c in cards] == ["merged"] * 3
    assert _first_parents(side) == before + 1
    assert len(side.checks()) == 1
    assert side.d._review_batches == {}
    assert sorted(side.landed()) == sorted(c["id"] for c in cards)
    merged = [d for k, _c, d in side.events if k == "card_merged"]
    assert [d["batch"] for d in merged] == [3, 3, 3]
    for card in cards:
        assert os.path.exists(os.path.join(side.repo, card["title"] + ".txt"))
        assert "Joined" in _notes(side, card)
    log = _git(side.repo, "log", "-1", "--format=%s%n%b", "main")
    assert log.startswith("Merge batch/")
    for card in cards:
        assert f"Card: {card['id']}" in log


@pytest.mark.asyncio
async def test_the_prompt_names_every_card_and_opens_as_a_review(side):
    cards = await _three(side)
    await _press(side, cards)
    prompt = side.opened[-1]["argv"][-1]
    assert prompt.startswith("You are reviewing one Dark Army board card")
    for card in cards:
        assert f"CARD {_id8(card)}" in prompt or _id8(card) in prompt
        assert card["title"] in prompt
    assert "Repairs:" in prompt and "AT FAULT:" in prompt
    assert "never run the whole host suite" in prompt


@pytest.mark.asyncio
async def test_every_member_reads_as_the_head_and_says_who_with(side):
    cards = await _three(side)
    await _press(side, cards)
    for card in cards:
        assert side.d._review_merge_running(card["id"])
        assert side.d._review_merge_phase(card["id"]) == "reviewing"
    assert side.line(cards[1]) == "" or "together with" in side.line(cards[1])
    await _answer_batch(side, cards[0], _answer(cards))
    assert side.line(cards[0]) == merges.LANDING_WAITING_LINE.format("1st")
    assert "together with" in side.line(cards[1])
    assert "alpha" in side.line(cards[1])


@pytest.mark.asyncio
async def test_a_card_waiting_in_the_line_keeps_the_oldest_place(side):
    cards = await _three(side)
    blocker = await side.card("blocker", "shared.txt")
    await side.press(blocker)
    _edit_shared(cards[1], 2)
    ok, _d = await side.d.review_merge_card(cards[1]["id"])
    assert ok
    held = side.d._card_press_waiting[cards[1]["id"]]["since"] - 100
    side.d._card_press_waiting[cards[1]["id"]]["since"] = held
    await _press(side, cards)
    batch = side.d._batch_of(cards[0]["id"])
    assert batch["since"] == held
    assert list(side.d._card_press_waiting) == [batch["head"]]


@pytest.mark.asyncio
async def test_a_clash_goes_back_to_the_line_with_its_files(side):
    cards = await _three(side)
    for card, word in ((cards[0], "one"), (cards[2], "two")):
        path = card["worktree_path"]
        with open(os.path.join(path, "shared.txt"), "w") as handle:
            handle.write(BODY.replace("line 2\n", f"line {word}\n"))
        _git(path, "add", ".")
        _git(path, "commit", "-q", "-m", "clash")
    await _press(side, cards)
    batch = side.d._batch_of(cards[0]["id"])
    assert batch["cards"] == [cards[0]["id"], cards[1]["id"]]
    assert side.d._batch_of(cards[2]["id"]) is None
    held = side.d._card_press_waiting[cards[2]["id"]]
    assert held["alone"] is True
    assert side.row(cards[2])["merge_state"] == ""
    assert "shared.txt" in _notes(side, cards[2])
    assert len(side.opened) == 1


@pytest.mark.asyncio
async def test_a_card_alone_after_a_clash_cannot_be_joined_again(side):
    cards = await _three(side)
    for card, word in ((cards[0], "one"), (cards[1], "two")):
        path = card["worktree_path"]
        with open(os.path.join(path, "shared.txt"), "w") as handle:
            handle.write(BODY.replace("line 2\n", f"line {word}\n"))
        _git(path, "add", ".")
        _git(path, "commit", "-q", "-m", "clash")
    await _press(side, cards)
    ok, detail = await side.d.review_merge_batch(
        [cards[1]["id"], cards[2]["id"]], "", "lead")
    assert not ok and "beta" in detail


@pytest.mark.asyncio
async def test_at_fault_takes_one_out_and_the_others_still_merge(side):
    cards = await _three(side)
    await _press(side, cards)
    await _answer_batch(side, cards[0], (
        f"VERDICT: STOP — broken\nAT FAULT: {_id8(cards[1])} — drops a row"))
    row = side.row(cards[1])
    assert row["merge_state"] == "blocked"
    assert "drops a row" in row["merge_note"]
    assert row["review_verdict"] == "stop"
    batch = side.d._batch_of(cards[0]["id"])
    assert batch["cards"] == [cards[0]["id"], cards[2]["id"]]
    await _next_round(side)
    assert len(side.opened) == 2
    await _answer_batch(side, cards[0], _answer([cards[0], cards[2]]))
    await side.flush()
    assert side.row(cards[0])["merge_state"] == "merged"
    assert side.row(cards[2])["merge_state"] == "merged"
    assert side.row(cards[1])["merge_state"] == "blocked"


@pytest.mark.asyncio
async def test_a_stop_naming_nobody_takes_the_group_apart(side, monkeypatch):
    cards = await _three(side)
    seen = _events(side, monkeypatch)
    await _press(side, cards)
    await _answer_batch(side, cards[0], "VERDICT: STOP — something is off")
    assert side.d._review_batches == {}
    for card in cards:
        entry = side.d._card_press_waiting[card["id"]]
        assert entry["alone"] is True and "batch" not in entry
        assert side.row(card)["merge_state"] == ""
    ok, _detail = await side.d.review_merge_batch(
        [c["id"] for c in cards], "", "lead")
    assert not ok
    assert ("review_batch_ended", {"outcome": "split", "cards": 3, "left": 0,
                                   "rounds": 0}) in seen


@pytest.mark.asyncio
async def test_an_answer_with_no_verdict_repeats_once_then_splits(side):
    cards = await _three(side)
    await _press(side, cards)
    await _answer_batch(side, cards[0], "I looked at it.")
    assert side.d._batch_of(cards[0]["id"])
    await _next_round(side)
    assert len(side.opened) == 2
    await _answer_batch(side, cards[0], "Still no verdict.")
    assert side.d._review_batches == {}


@pytest.mark.asyncio
async def test_a_group_that_answers_wait_stays_a_group_then_stops(side):
    cards = await _three(side)
    await _press(side, cards)
    wait = "VERDICT: WAIT — the test queue is slow"
    for n in (2, 3):
        await _answer_batch(side, cards[0], wait)
        head = _head(side, cards[0])
        assert not head["merge_state"] and not head["review_verdict"]
        await _next_round(side)
        assert len(side.opened) == n
        assert "Review again only what is new" in side.opened[-1]["argv"][-1]
    await _answer_batch(side, cards[0], wait)
    assert side.d._review_batches == {}
    for card in cards:
        row = side.row(card)
        assert row["merge_note"] == merges.REVIEW_SLOW_LINE_NOTE
        assert not row["review_verdict"]


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["a-card-leaves", "split"])
async def test_a_regrouped_wait_is_reviewed_whole_again(side, how):
    cards = await _three(side)
    await _press(side, cards)
    await _answer_batch(side, cards[0], "VERDICT: WAIT")
    head = _head(side, cards[0])["id"]
    assert side.d._lane_meta(head).get("waited_tip")
    if how == "split":
        await side.d._batch_split(side.d._batch_of(head), "x")
    else:
        assert await side.d._batch_take_out(head, "x")
    assert not side.d._lane_meta(head).get("waited_tip")
    await _next_round(side)
    assert len(side.opened) == 2
    assert "Review again only what is new" not in side.opened[-1]["argv"][-1]


@pytest.mark.asyncio
async def test_a_ship_missing_one_cards_form_merges_nothing(side):
    cards = await _three(side)
    before = _rev(side.repo)
    await _press(side, cards)
    await _answer_batch(side, cards[0], _answer(cards[:2]))
    await side.flush()
    assert _rev(side.repo) == before
    assert side.d._review_merge_pending == {}
    assert _id8(cards[2]) in _notes(side, _head(side, cards[0]))


@pytest.mark.asyncio
async def test_red_checks_get_a_repair_round_and_then_main(side):
    cards = await _three(side)
    await _press(side, cards)
    await _answer_batch(side, cards[0], _answer(cards))
    side.set("exit", 1)
    before = _rev(side.repo)
    await side.flush()
    assert _rev(side.repo) == before
    assert side.d._batch_of(cards[0]["id"])
    assert all(side.row(c)["merge_state"] == "" for c in cards)
    await _next_round(side)
    assert "failed" in side.opened[-1]["argv"][-1]
    side.set("exit", 0)
    await _answer_batch(side, cards[0], _answer(cards))
    await side.flush()
    assert [side.row(c)["merge_state"] for c in cards] == ["merged"] * 3


@pytest.mark.asyncio
async def test_red_checks_past_the_rounds_take_the_group_apart(side):
    cards = await _three(side)
    await _press(side, cards)
    side.set("exit", 1)
    for _round in range(merges.REVIEW_MERGE_MAX_ROUNDS):
        await _answer_batch(side, cards[0], _answer(cards))
        await side.flush()
        if not side.d._review_batches:
            break
        await _next_round(side)
    assert side.d._review_batches == {}
    for card in cards:
        assert side.d._card_press_waiting[card["id"]]["alone"]
        assert side.row(card)["review_verdict"] == ""


@pytest.mark.asyncio
async def test_a_busy_queue_three_times_stops_every_card(side):
    cards = await _three(side)
    await _press(side, cards)
    await _answer_batch(side, cards[0], _answer(cards))
    side.set("exit", 75)
    for _try in range(merges.LANDING_RETRIES):
        await side.flush()
    for card in cards:
        assert side.row(card)["merge_state"] == "blocked"
        assert side.row(card)["merge_note"] == merges.LANDING_BUSY_NOTE
    assert side.d._review_batches == {}


@pytest.mark.asyncio
async def test_main_moving_during_the_check_lands_again(side):
    cards = await _three(side)
    await _press(side, cards)
    await _answer_batch(side, cards[0], _answer(cards))
    side.set("move", "yes")
    await side.flush()
    assert side.row(cards[0])["merge_state"] == ""
    os.remove(os.path.join(side.repo, ".dark-army", "move"))
    await side.flush()
    assert [side.row(c)["merge_state"] for c in cards] == ["merged"] * 3


@pytest.mark.asyncio
async def test_a_member_whose_branch_moved_in_review_leaves(side):
    cards = await _three(side)
    await _press(side, cards)
    path = cards[1]["worktree_path"]
    _git(path, "commit", "-q", "--allow-empty", "-m", "late")
    await _answer_batch(side, cards[0], _answer(cards))
    row = side.row(cards[1])
    assert row["merge_state"] == "blocked"
    batch = side.d._batch_of(cards[0]["id"])
    assert batch["cards"] == [cards[0]["id"], cards[2]["id"]]
    assert side.d._review_merge_pending == {}
    assert side.row(cards[0])["review_verdict"] == ""


@pytest.mark.asyncio
async def test_a_member_dragged_out_of_done_in_review_leaves(side):
    cards = await _three(side)
    await _press(side, cards)
    side.store.update(cards[0]["id"], {"column_name": "backlog"}, bump=False)
    await _answer_batch(side, cards[1], _answer(cards))
    batch = side.d._batch_of(cards[1]["id"])
    assert batch["cards"] == [cards[1]["id"], cards[2]["id"]]
    assert side.d._batch_of(cards[0]["id"]) is None
    await _next_round(side)
    await _answer_batch(side, cards[1], _answer(cards[1:]))
    await side.flush()
    assert side.row(cards[1])["merge_state"] == "merged"


@pytest.mark.asyncio
async def test_a_member_moved_while_landing_is_waited_for(side):
    cards = await _three(side)
    await _press(side, cards)
    await _answer_batch(side, cards[0], _answer(cards))
    sent: list = []
    side.monkeypatch.setattr(side.d.analytics(), "track",
                             lambda e, p=None, **kw: sent.append((e, p)))
    side.d._agents_snapshot_cache = {"running": [
        {"session_id": "other", "cwd": cards[1]["worktree_path"],
         "nickname": "Rook"}]}
    await side.flush()
    assert side.d._review_merge_pending and side.d._review_batches
    head = _head(side, cards[0])["id"]
    assert "Rook has left the card's folder" in side.line(_head(side, cards[0]))
    side.d._review_merge_pending[head]["held_since"] = (
        time.time() - merges.REVIEW_MERGE_WAIT_SECONDS - 5)
    await side.flush()
    for card in cards:
        assert side.row(card)["merge_note"] == (
            "Review & merge stopped: Rook is still in the card's folder. "
            "When that is over, press MERGE.")
    assert [p for e, p in sent if e == "merge_wait_timed_out"] == [
        {"holder": "agent", "joined": True}]


@pytest.mark.asyncio
async def test_taking_a_card_out_of_the_line_leaves_the_rest_joined(side):
    cards = await _three(side)
    side.d._merging = {"x": {"root": cards[0]["root"], "since": time.time(),
                             "token": "t"}}
    await _press(side, cards)
    assert not side.opened
    ok, _detail = await side.d.unqueue_card(cards[0]["id"])
    assert ok
    batch = side.d._batch_of(cards[1]["id"])
    assert batch["cards"] == [cards[1]["id"], cards[2]["id"]]
    assert batch["head"] == cards[1]["id"]
    ok, _detail = await side.d.unqueue_card(cards[1]["id"])
    assert ok
    assert side.d._review_batches == {}
    assert list(side.d._card_press_waiting) == [cards[2]["id"]]
    assert "batch" not in side.d._card_press_waiting[cards[2]["id"]]


@pytest.mark.asyncio
async def test_a_member_dragged_out_while_waiting_leaves(side):
    cards = await _three(side)
    side.d._merging = {"x": {"root": cards[0]["root"], "since": time.time(),
                             "token": "t"}}
    await _press(side, cards)
    side.store.update(cards[0]["id"], {"column_name": "backlog"}, bump=False)
    await side.flush_line()
    batch = side.d._batch_of(cards[1]["id"])
    assert batch["head"] == cards[1]["id"]
    assert batch["head"] in side.d._card_press_waiting


@pytest.mark.asyncio
async def test_a_usage_limit_stop_keeps_the_group(side):
    cards = await _three(side)
    await _press(side, cards, sid="rm-limit")
    token = side.d._batch_of(cards[0]["id"])["token"]
    head = _head(side, cards[0])
    side.d._keep_review_limit_stop("rm-limit", {
        "at": time.time(), "until": time.time() - 1, "known": True,
        "account": "", "review": True})
    side.d._consults[head["id"]]["ended"] = "left"
    await side.d._settle_ended_reviews()
    assert side.d._batch_of(cards[0]["id"])["token"] == token
    assert side.d._card_press_waiting[head["id"]]["batch"] == token
    await _next_round(side)
    assert len(side.opened) == 2
    assert side.d._consults[head["id"]]["batch"] == token


@pytest.mark.asyncio
async def test_a_reviewer_that_leaves_without_answering_splits_after_one_try(
        side):
    cards = await _three(side)
    await _press(side, cards)
    for _try in range(2):
        head = _head(side, cards[0])
        side.d._consults[head["id"]]["ended"] = "left"
        await side.d._settle_ended_reviews()
        if side.d._review_batches:
            await _next_round(side)
    assert side.d._review_batches == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["waiting", "reviewing", "pending",
                                   "landing"])
async def test_a_restart_keeps_the_group(side, stage):
    cards = await _three(side)
    if stage == "waiting":
        side.d._merging = {"x": {"root": cards[0]["root"],
                                 "since": time.time(), "token": "t"}}
    await _press(side, cards)
    if stage in ("pending", "landing"):
        await _answer_batch(side, cards[0], _answer(cards))
    if stage == "landing":
        head = _head(side, cards[0])["id"]
        side.d._review_merge_landing = {
            head: dict(side.d._review_merge_pending.pop(head))}
    state = side.d._review_merge_state()
    batch = dict(side.d._batch_of(cards[0]["id"]))
    for name in ("_consults", "_review_batches", "_card_press_waiting",
                 "_review_merge_pending", "_review_merge_landing"):
        setattr(side.d, name, {})
    side.d._restore_review_merge_state(state)
    restored = side.d._batch_of(cards[2]["id"])
    assert restored["cards"] == batch["cards"]
    assert restored["token"] == batch["token"]
    side.d._merging = {}
    if stage == "waiting":
        await _next_round(side)
        assert len(side.opened) == 1
    if stage != "waiting" and stage != "reviewing":
        await side.flush()
        assert side.row(cards[2])["merge_state"] == "merged"


@pytest.mark.asyncio
async def test_a_damaged_group_restores_as_single_entries(side):
    cards = await _three(side)
    side.d._merging = {"x": {"root": cards[0]["root"], "since": time.time(),
                             "token": "t"}}
    await _press(side, cards)
    state = side.d._review_merge_state()
    for key in state["batches"]:
        state["batches"][key]["cards"] = "nonsense"
    side.d._review_batches = {}
    side.d._card_press_waiting = {}
    side.d._restore_review_merge_state(state)
    assert side.d._review_batches == {}
    assert all("batch" not in e for e in side.d._card_press_waiting.values())


@pytest.mark.asyncio
async def test_the_switch_stops_new_groups(side, monkeypatch):
    cards = await _three(side)
    monkeypatch.setattr(feature_flags, "enabled",
                        lambda key, **kw: key == "merge-one-by-one")
    ok, detail = await side.d.review_merge_batch(
        [c["id"] for c in cards], "", "lead")
    assert not ok and detail == merges.REVIEW_BATCH_OFF_REFUSAL
    assert not side.opened


@pytest.mark.asyncio
async def test_the_switch_lets_a_running_group_end(side, monkeypatch):
    cards = await _three(side)
    await _press(side, cards)
    await _answer_batch(side, cards[0], _answer(cards))
    monkeypatch.setattr(feature_flags, "enabled",
                        lambda key, **kw: key == "merge-one-by-one")
    await side.flush()
    assert [side.row(c)["merge_state"] for c in cards] == ["merged"] * 3


@pytest.mark.asyncio
async def test_a_dependency_in_the_wrong_order_is_put_first(side):
    cards = await _three(side)
    side.store.update(cards[0]["id"], {"blocked_by": cards[2]["id"]},
                      bump=False)
    await _press(side, cards)
    batch = side.d._batch_of(cards[0]["id"])
    order = batch["cards"]
    assert order.index(cards[2]["id"]) < order.index(cards[0]["id"])


@pytest.mark.asyncio
async def test_no_landing_check_no_group(side):
    cards = await _three(side)
    os.remove(os.path.join(side.repo, ".dark-army", "merge-check.sh"))
    ok, detail = await side.d.review_merge_batch(
        [c["id"] for c in cards], "", "lead")
    assert not ok and detail == merges.REVIEW_BATCH_NO_LANDING_REFUSAL


@pytest.mark.asyncio
async def test_a_member_is_left_alone_by_every_other_verb(side):
    cards = await _three(side)
    await _press(side, cards)
    ok, detail = await side.d.review_merge_card(cards[1]["id"])
    assert not ok and detail == merges.REVIEW_BATCH_MEMBER_REFUSAL
    ok, detail = await side.d.merge_card(cards[1]["id"])
    assert not ok and detail == merges.REVIEW_BATCH_MEMBER_REFUSAL
    ok, detail = await side.d.run_card_review(cards[1]["id"])
    assert not ok


@pytest.mark.asyncio
async def test_a_live_groups_folder_and_branch_are_left_alone(side):
    cards = await _three(side)
    await _press(side, cards)
    batch = side.d._batch_of(cards[0]["id"])
    folder = os.path.join(".worktrees", os.path.basename(batch["path"]))
    ok, detail = await side.d.remove_worktree(folder=folder, project="bob")
    assert not ok, detail
    assert os.path.isdir(batch["path"])


@pytest.mark.asyncio
async def test_a_finished_groups_folder_and_branch_go(side):
    cards = await _three(side)
    await _press(side, cards)
    batch = dict(side.d._batch_of(cards[0]["id"]))
    await _answer_batch(side, cards[0], _answer(cards))
    await side.flush()
    await side.d._batch_sweep()
    await side.d._batch_cleanup_task
    assert not os.path.isdir(batch["path"])
    assert not _git(side.repo, "branch", "--list", "review-batch/*").strip()


@pytest.mark.asyncio
async def test_a_head_with_no_stage_is_taken_apart(side, monkeypatch):
    cards = await _three(side)
    await _press(side, cards)
    head = _head(side, cards[0])["id"]
    side.d._consults.pop(head)
    await side.d._batch_sweep()
    assert side.d._review_batches
    side.d._batch_absent_since = {
        k: v - 61 for k, v in side.d._batch_absent_since.items()}
    await side.d._batch_sweep()
    assert side.d._review_batches == {}


@pytest.mark.asyncio
async def test_the_start_and_the_end_are_counted(side, monkeypatch):
    cards = await _three(side)
    seen = _events(side, monkeypatch)
    await _press(side, cards, by="chief")
    await _answer_batch(side, cards[0], _answer(cards))
    await side.flush()
    assert ("review_batch_started",
            {"cards": 3, "by": "chief", "from_line": 0}) in seen
    assert ("review_batch_ended",
            {"outcome": "merged", "cards": 3, "left": 0, "rounds": 0}) in seen


@pytest.mark.asyncio
async def test_a_one_way_ship_in_a_group_lands(side):
    cards = await _three(side)
    await _press(side, cards)
    head = side.d._batch_of(cards[0]["id"])["head"]
    started = side.d._consults[head]["review_since"] = time.time() - 1200
    seen, land = [], side.d._merge_batch_run

    async def spy(batch, reviewed):
        seen.extend(side.d._merging[c]["review_since"] for c in batch["cards"])
        await land(batch, reviewed)

    side.d._merge_batch_run = spy
    await _answer_batch(side, cards[0], _answer(
        cards, _RUBRIC.replace("two-way", "one-way")))
    await side.flush()
    assert seen == [started] * 3
    assert [side.row(c)["merge_state"] for c in cards] == ["merged"] * 3
    assert "Door: one-way" in _git(side.repo, "log", "-1", "--format=%b",
                                   "main")


@pytest.mark.asyncio
async def test_main_already_holding_the_group_only_records_the_cards(side):
    cards = await _three(side)
    await _press(side, cards)
    await _answer_batch(side, cards[0], _answer(cards))
    batch = side.d._batch_of(cards[0]["id"])
    _git(side.repo, "merge", "--ff-only", batch["branch"])
    before = _git(side.repo, "rev-parse", "main")
    await side.flush()
    assert [side.row(c)["merge_state"] for c in cards] == ["merged"] * 3
    assert _git(side.repo, "rev-parse", "main") == before
    assert side.d._review_batches == {}


# --- repairs: what a restart, a late commit or a rebuilt branch must not do ---


def _restart(side, state):
    for name in ("_consults", "_review_batches", "_card_press_waiting",
                 "_review_merge_pending", "_review_merge_landing",
                 "_batch_cleanup"):
        setattr(side.d, name, {})
    side.d._batch_building = frozenset()
    side.d._restore_review_merge_state(state)


def _on_main(side):
    return _git(side.repo, "ls-tree", "--name-only", "main").split()


def _die_after(side, monkeypatch, wanted):
    """The daemon dies right after the first git call `wanted` picks; the
    state on disk at that moment is returned in the dict."""
    real = side.d._run_git
    seen: dict = {}

    async def run(argv, root, **kw):
        out = await real(argv, root, **kw)
        if "state" not in seen and wanted([str(a) for a in argv]):
            seen["state"] = json.loads(json.dumps(
                side.d._review_merge_state()))
            raise RuntimeError("daemon died")
        return out

    monkeypatch.setattr(side.d, "_run_git", run)
    seen["real"] = real
    return seen


@pytest.mark.asyncio
@pytest.mark.parametrize("wanted", [
    lambda argv: any("Batch: " in a for a in argv),
    lambda argv: "branch" in argv and any(
        a.startswith("review-batch/") for a in argv),
], ids=["mid_combine", "branch_made"])
async def test_a_restart_mid_combine_combines_every_card_again(
        side, monkeypatch, wanted):
    cards = await _three(side)
    seen = _die_after(side, monkeypatch, wanted)
    with pytest.raises(RuntimeError):
        await side.d.review_merge_batch([c["id"] for c in cards], "", "lead")
    monkeypatch.setattr(side.d, "_run_git", seen["real"])
    batch = next(iter(seen["state"]["batches"].values()))
    assert batch["path"] == "" and seen["state"]["batch_cleanup"]
    _restart(side, seen["state"])
    await side.flush_line()
    for entry in side.d._consults.values():
        entry["session_id"] = "rm-batch"
    assert all(side.row(c)["merge_state"] == "" for c in cards)
    await _answer_batch(side, cards[0], _answer(cards))
    await side.flush()
    assert [side.row(c)["merge_state"] for c in cards] == ["merged"] * 3
    assert {"alpha.txt", "beta.txt", "gamma.txt"} <= set(_on_main(side))
    await side.d._batch_sweep()
    await side.d._batch_cleanup_task
    assert not _git(side.repo, "branch", "--list", "review-batch/*").strip()


@pytest.mark.asyncio
@pytest.mark.parametrize("landed_first", [False, True],
                         ids=["before_the_merge", "already_contained"])
async def test_a_rebuilt_group_branch_never_records_the_left_out_card(
        side, landed_first):
    cards = await _three(side)
    await _press(side, cards)
    batch = side.d._batch_of(cards[0]["id"])
    path = batch["path"]
    _git(path, "checkout", "-q", "-B", batch["branch"],
         _git(path, "rev-parse", "HEAD~1").strip())
    await _answer_batch(side, cards[0], _answer(cards))
    if landed_first:
        _git(side.repo, "merge", "--ff-only", batch["branch"])
    await side.flush()
    assert side.row(cards[2])["merge_state"] != "merged"
    assert "gamma.txt" not in _on_main(side)
    assert side.d._review_batches == {}


@pytest.mark.asyncio
async def test_a_member_main_does_not_hold_is_never_recorded(side):
    cards = await _three(side)
    await _press(side, cards)
    await _answer_batch(side, cards[0], _answer(cards))
    batch = side.d._batch_of(cards[0]["id"])
    _git(side.repo, "merge", "--ff-only", batch["branch"])
    path = side.row(cards[2])["worktree_path"]
    with open(os.path.join(path, "later.txt"), "w") as handle:
        handle.write("later\n")
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "later")
    await side.flush()
    assert [side.row(c)["merge_state"] for c in cards] == [
        "merged", "merged", "blocked"]


@pytest.mark.asyncio
async def test_a_commit_on_the_group_branch_after_the_review_stays_off_main(
        side, monkeypatch):
    cards = await _three(side)
    await _press(side, cards)
    path = side.d._batch_of(cards[0]["id"])["path"]
    await _answer_batch(side, cards[0], _answer(cards))
    real = side.d._merge_batch_start

    async def late(batch):
        with open(os.path.join(path, "late.txt"), "w") as handle:
            handle.write("unreviewed\n")
        _git(path, "add", ".")
        _git(path, "commit", "-q", "-m", "late")
        return await real(batch)

    monkeypatch.setattr(side.d, "_merge_batch_start", late)
    await side.flush()
    assert "late.txt" not in _on_main(side)
    assert [side.row(c)["merge_state"] for c in cards] == ["blocked"] * 3
    assert merges.TIP_CHANGED_REFUSAL in side.row(cards[0])["merge_note"]


def test_a_wrapped_line_starting_card_is_no_new_form():
    rubric = _RUBRIC.rstrip("\n") + "\ncard reader paths were checked\n"
    text = ("VERDICT: SHIP\n\nCARD aaaaaaaa\n\n" + rubric
            + "\nCARD bbbbbbbb\n\n" + _RUBRIC)
    answer = merges.parse_batch_answer(text, ["aaaaaaaa", "bbbbbbbb"])
    assert not any(answer["missing"].values())
    assert "card reader paths" in answer["blocks"]["aaaaaaaa"]


@pytest.mark.asyncio
async def test_the_sweep_does_not_wait_for_a_folder_to_be_removed(
        side, monkeypatch):
    cards = await _three(side)
    await _press(side, cards)
    await _answer_batch(side, cards[0], _answer(cards))
    await side.flush()
    gate = asyncio.Event()
    calls: list = []

    async def slow(token, row):
        calls.append(token)
        await gate.wait()

    monkeypatch.setattr(side.d, "_batch_remove_folder", slow)
    await asyncio.wait_for(side.d._batch_sweep(), 5)
    first = side.d._batch_cleanup_task
    await asyncio.sleep(0)
    await side.d._batch_sweep()
    assert side.d._batch_cleanup_task is first and len(calls) == 1
    gate.set()
    await first


@pytest.mark.asyncio
async def test_switching_joining_off_leaves_a_running_group_alone(
        side, monkeypatch):
    cards = await _three(side)
    await _press(side, cards)
    monkeypatch.setattr(feature_flags, "enabled",
                        lambda name, *a, **k: name == "merge-one-by-one")
    await _answer_batch(side, cards[0], "no verdict here")
    await side.flush_line()
    assert side.d._batch_of(cards[0]["id"])
    for entry in side.d._consults.values():
        entry["session_id"] = "rm-batch"
    await _answer_batch(side, cards[0], _answer(cards))
    await side.flush()
    assert [side.row(c)["merge_state"] for c in cards] == ["merged"] * 3


@pytest.mark.asyncio
async def test_deleting_the_first_card_keeps_the_others_joined(side):
    cards = await _three(side)
    await _press(side, cards)
    ok, detail = await side.d.delete_card(cards[0]["id"])
    assert ok, detail
    await side.d._batch_sweep()
    batch = side.d._batch_of(cards[1]["id"])
    assert batch and batch["cards"] == [cards[1]["id"], cards[2]["id"]]


@pytest.mark.asyncio
async def test_a_card_waiting_on_a_clashed_one_goes_with_it(side):
    cards = await _three(side)
    for card, word in ((cards[0], "one"), (cards[1], "two")):
        path = card["worktree_path"]
        with open(os.path.join(path, "shared.txt"), "w") as handle:
            handle.write(word + "\n")
        _git(path, "add", ".")
        _git(path, "commit", "-q", "-m", "clash")
    side.store._conn.execute(
        "UPDATE cards SET blocked_by = ? WHERE id = ?",
        (cards[1]["id"], cards[2]["id"]))
    side.store._conn.commit()
    await side.d.review_merge_batch([c["id"] for c in cards], "", "lead")
    assert side.d._batch_of(cards[2]["id"]) is None
    assert side.d._card_press_waiting[cards[2]["id"]]["alone"]


@pytest.mark.asyncio
async def test_a_refused_group_press_closes_no_terminal(side, monkeypatch):
    cards = await _three(side)
    closed: list = []

    async def close(cards_):
        closed.append(1)
        return set(), "", ""

    monkeypatch.setattr(side.d, "_batch_close_finished", close)
    side.store._conn.execute(
        "UPDATE cards SET decision_question = 'which?' WHERE id = ?",
        (cards[2]["id"],))
    side.store._conn.commit()
    ok, _detail = await side.d.review_merge_batch(
        [c["id"] for c in cards], "", "lead")
    assert not ok and closed == []


@pytest.mark.asyncio
async def test_a_slow_removal_never_takes_a_group_built_during_it(
        side, monkeypatch):
    cards = await _three(side)
    d = side.d
    d._batch_cleanup = {"a" * 16: {
        "root": side.repo, "path": side.repo + "/.worktrees/none",
        "branch": "review-batch/aaaaaaaa", "base": "", "tips": [],
        "tries": 0}}
    go, started = asyncio.Event(), asyncio.Event()
    real_remove, real_prepare = d._batch_remove_folder, d._prepare_worktree

    async def slow_remove(token, row):
        if token == "a" * 16:
            started.set()
            await go.wait()
        await real_remove(token, row)

    async def prepare(*args, **kwargs):
        # The pass lists the new group's row while it is being built.
        d._batch_cleanup_task = asyncio.ensure_future(d._batch_clean())
        await started.wait()
        return await real_prepare(*args, **kwargs)

    monkeypatch.setattr(d, "_batch_remove_folder", slow_remove)
    monkeypatch.setattr(d, "_prepare_worktree", prepare)
    await _press(side, cards)
    batch = dict(d._batch_of(cards[0]["id"]))
    row = {"root": side.repo, "path": batch["path"],
           "branch": batch["branch"], "base": "", "tips": [], "tries": 0}
    go.set()
    await d._batch_cleanup_task
    assert os.path.isdir(batch["path"])
    assert _git(side.repo, "branch", "--list", batch["branch"]).strip()
    # Even a row naming a live group's folder is only forgotten.
    await real_remove(batch["folder"], row)
    assert os.path.isdir(batch["path"])
    assert _git(side.repo, "branch", "--list", batch["branch"]).strip()


@pytest.mark.asyncio
async def test_a_member_whose_branch_is_already_gone_reads_merged(side):
    cards = await _three(side)
    await _press(side, cards)
    await _answer_batch(side, cards[0], _answer(cards))
    batch = side.d._batch_of(cards[0]["id"])
    _git(side.repo, "merge", "--ff-only", batch["branch"])
    card = side.row(cards[2])
    _git(side.repo, "worktree", "remove", card["worktree_path"])
    _git(side.repo, "branch", "-D", card["worktree_branch"])
    await side.flush()
    assert [side.row(c)["merge_state"] for c in cards] == ["merged"] * 3


async def _start_held_in_combine(side, monkeypatch, cards):
    """The press, stopped while the group's folder is being made."""
    d = side.d
    go, inside = asyncio.Event(), asyncio.Event()
    real = d._prepare_worktree

    async def prepare(*args, **kwargs):
        inside.set()
        await go.wait()
        return await real(*args, **kwargs)

    monkeypatch.setattr(d, "_prepare_worktree", prepare)
    press = asyncio.ensure_future(
        d.review_merge_batch([c["id"] for c in cards], "", "lead"))
    await asyncio.wait_for(inside.wait(), 20)
    return press, go


@pytest.mark.asyncio
async def test_a_card_is_never_said_to_be_out_while_it_is_being_joined(
        side, monkeypatch):
    cards = await _three(side)
    press, go = await _start_held_in_combine(side, monkeypatch, cards)
    ok, detail = await side.d.unqueue_card(cards[2]["id"])
    assert (ok, detail) == (False, merges.REVIEW_BATCH_MEMBER_REFUSAL)
    go.set()
    assert (await press)[0]
    assert len(side.d._review_batches) == 1
    assert side.d._batch_of(cards[2]["id"])["cards"] == [
        c["id"] for c in cards]


@pytest.mark.asyncio
async def test_the_line_leaves_a_group_alone_while_it_is_being_joined(
        side, monkeypatch):
    cards = await _three(side)
    press, go = await _start_held_in_combine(side, monkeypatch, cards)
    side.store.update(cards[2]["id"], {"column_name": "backlog"}, bump=False)
    await asyncio.wait_for(side.flush_line(), 20)
    go.set()
    assert (await press)[0]
    # One group, one reviewer: the card is judged out at the answer.
    assert len(side.d._review_batches) == 1 and len(side.opened) == 1
    await _answer_batch(side, cards[0], _answer(cards))
    assert side.d._batch_of(cards[2]["id"]) is None
    assert side.d._batch_of(cards[0]["id"])["cards"] == [
        cards[0]["id"], cards[1]["id"]]


@pytest.mark.asyncio
async def test_a_landing_that_could_not_start_is_tried_again(
        side, monkeypatch):
    cards = await _three(side)
    await _press(side, cards)
    await _answer_batch(side, cards[0], _answer(cards))
    real = side.d._merge_batch_start

    async def fails(batch):
        raise RuntimeError("the board is locked")

    monkeypatch.setattr(side.d, "_merge_batch_start", fails)
    with pytest.raises(RuntimeError):
        await side.d._flush_review_merge_pending()
    monkeypatch.setattr(side.d, "_merge_batch_start", real)
    await side.flush()
    assert [side.row(c)["merge_state"] for c in cards] == ["merged"] * 3


@pytest.mark.asyncio
async def test_a_message_for_any_joined_cards_review_finds_its_reviewer(side):
    cards = await _three(side)
    await _press(side, cards)
    side.d._session_states["rm-batch"] = {"state": "working"}
    assert [side.d._lead_review_session(c["id"]) for c in cards] \
        == ["rm-batch"] * 3


@pytest.mark.asyncio
@pytest.mark.parametrize("cause", ["lock", "timed_out"])
async def test_kept_review_is_not_for_a_group(side, monkeypatch, cause):
    """The review judged the joined work, so no single card keeps it."""
    cards = await _three(side)
    await _press(side, cards)
    await _answer_batch(side, cards[0], _answer(cards))
    if cause == "lock":
        side.set("exit", 75)
        for _try in range(merges.LANDING_RETRIES):
            await side.flush()
    else:
        side.set("sleep", "20")
        monkeypatch.setattr(merges, "LANDING_CHECK_TIMEOUT_SECONDS", 6.0)
        await side.flush()
    note = (merges.LANDING_BUSY_NOTE if cause == "lock"
            else merges.LANDING_TIMED_OUT_NOTE)
    assert side.d._review_batches == {}
    assert side.d._review_merge_kept == {}
    for card in cards:
        assert side.row(card)["merge_state"] == "blocked"
        assert side.line(card) == note
    side.d._review_attempts.clear()
    await side.press(cards[1])
    assert side.reviewing(cards[1])
    assert side.d._review_merge_pending == {}
