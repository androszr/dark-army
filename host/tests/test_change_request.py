"""Reopening a finished card with what to change: the pure rules, the store,
the doors, what Start tells the next run and the Swift pins
(`docs/card-worktrees.md`, *Reopening with what to change*)."""
import json
import re
import sqlite3
import time
from pathlib import Path

import pytest

from dark_army_daemon import analytics, devices, dispatch, event_log
from dark_army_daemon import board as board_mod
from dark_army_daemon import card_change_request as ccr
from dark_army_daemon.api_server import (BOT_CHANGE_REQUEST_REFUSAL,
                                        ApiServer)
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

REPO = Path(__file__).resolve().parents[2]
WORDS = "Make the empty state one line and move the button under it"
HEAD = "What the person wants changed — this run's job:"


@pytest.fixture
def store(tmp_path):
    s = BoardStore(tmp_path / "board.db")
    s.connect()
    try:
        yield s
    finally:
        s.close()


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json", headless=True)
    s = BoardStore(tmp_path / "board.db")
    s.connect()
    d._board = s
    try:
        yield d, s
    finally:
        s.close()


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    (root / "plans").mkdir(parents=True)
    return root


def _card(store, root, planned=True, column="", name="p1", **kw):
    fields = {"title": "do the thing", "project": "bob", "prompt": "go",
              "tool": "claude", "root": str(root), "column_name": "prep"}
    fields.update(kw)
    card, why = store.create(fields)
    assert card is not None, why
    if planned:
        plan = root / "plans" / f"{name}.md"
        plan.write_text(f"# {name}\n\n- **Stages:** bc-implementer\n")
        card, why = store.attach_plan(card["id"], str(plan), "")
        assert card is not None, why
    if column:
        card, why = store.update(card["id"], {"column_name": column})
        assert card is not None, why
    return store.get(card["id"])


def _done(store, root, **kw):
    card = _card(store, root, **kw)
    store.update(card["id"], {"column_name": "done"})
    with store._lock, store._conn:
        store._conn.execute(
            "UPDATE cards SET closed_by='user', close_note='shipped' WHERE id=?",
            (card["id"],))
    return store.get(card["id"])


def _capture(d, monkeypatch, root, accept=True):
    seen = {"argv": [], "spawned": 0}
    monkeypatch.setattr(d, "_known_project_roots", lambda: {str(root)})
    monkeypatch.setattr(dispatch, "resolve_executable",
                        lambda tool: "/bin/claude")

    async def spawn(r, argv, name, **_kw):
        seen["argv"].append(list(argv))
        seen["spawned"] += 1
        if not accept:
            return False, "no terminal host", None
        return True, "opened", None

    monkeypatch.setattr(dispatch, "spawn_local", spawn)
    return seen


def _door(d):
    return ApiServer(d, port=0)


async def _reopen(d, card, words=None, column="backlog"):
    payload = {"card_id": card["id"], "column_name": column}
    if words is not None:
        payload["change_request"] = words
    status, _, body = await _door(d)._board_action("board_reset", payload)
    return status, json.loads(body)


# --- the pure rules --------------------------------------------------------------


def test_clean_blank_crlf_and_control_characters():
    assert ccr.clean("") == ("", "")
    assert ccr.clean(None) == ("", "")
    assert ccr.clean("  \n ") == ("", "")
    assert ccr.clean(" a\r\nb ") == ("a\nb", "")
    assert ccr.clean("a\x00b\tc\rd") == ("a b c d", "")


def test_clean_refuses_over_the_limit_and_never_cuts():
    words, why = ccr.clean("x" * ccr.MAX_CHARS)
    assert (len(words), why) == (3900, "")
    words, why = ccr.clean("x" * (ccr.MAX_CHARS + 1))
    assert words == "" and why == ccr.TOO_LONG_REFUSAL


def test_block_for_a_planned_card_says_the_words_come_first():
    text = ccr.block({"change_request": WORDS, "plan_path": "/p.md"})
    assert text.startswith("\n\n" + HEAD)
    assert WORDS in text
    assert "before everything above" in text
    assert "do not build it again" in text


def test_block_for_an_unplanned_card_says_they_are_the_job():
    text = ccr.block({"change_request": WORDS})
    assert WORDS in text and "may already be done" in text


def test_block_for_a_scout_card_names_the_earlier_report():
    text = ccr.block({"change_request": WORDS, "kind": "scout",
                      "report_path": "/r/report.md"})
    assert WORDS in text and "/r/report.md" in text
    assert "new report" in text


def test_block_for_a_goal_card_writes_the_words_into_progress():
    text = ccr.block({"change_request": WORDS, "kind": "goal"})
    assert WORDS in text and "progress.md" in text


def test_no_words_no_block():
    assert ccr.block({}) == ""
    assert ccr.block({"change_request": "  "}) == ""
    assert ccr.thread_note("x") == "This run was asked to change: x"


# --- the store -------------------------------------------------------------------


def test_words_and_the_move_land_in_one_update(store, project):
    card = _done(store, project)
    after, why = store.update(card["id"], {"column_name": "backlog",
                                           "change_request": "  " + WORDS})
    assert after is not None, why
    assert after["column_name"] == "backlog"
    assert after["change_request"] == WORDS
    assert after["revision"] == card["revision"] + 1


def test_too_long_leaves_the_card_done_with_its_close_fields(store, project):
    card = _done(store, project)
    after, why = store.update(card["id"], {"column_name": "backlog",
                                           "change_request": "x" * 3901})
    assert after is None and why == ccr.TOO_LONG_REFUSAL
    now = store.get(card["id"])
    assert now["column_name"] == "done" and now["closed_by"] == "user"
    assert now["close_note"] == "shipped" and now["change_request"] == ""


def test_words_on_a_card_staying_in_done_are_refused(store, project):
    card = _done(store, project)
    assert store.update(card["id"], {"change_request": WORDS}) == (
        None, ccr.DONE_REFUSAL)
    assert store.update(card["id"], {"change_request": ""})[0] is not None


def test_delivered_clears_a_match_only_and_never_bumps(store, project):
    card = _card(store, project)
    store.update(card["id"], {"change_request": WORDS})
    before = store.get(card["id"])["revision"]
    assert store.change_request_delivered(card["id"], "other words") is False
    assert store.get(card["id"])["change_request"] == WORDS
    assert store.change_request_delivered(card["id"], WORDS) is True
    after = store.get(card["id"])
    assert after["change_request"] == "" and after["revision"] == before


def test_an_older_database_gains_the_column_and_keeps_its_rows(tmp_path,
                                                               project):
    path = tmp_path / "old.db"
    s = BoardStore(path)
    s.connect()
    card = _card(s, project)
    s.close()
    raw = sqlite3.connect(path)
    raw.execute("ALTER TABLE cards DROP COLUMN change_request")
    raw.commit()
    raw.close()
    s = BoardStore(path)
    s.connect()
    try:
        got = s.get(card["id"])
        assert got["title"] == "do the thing" and got["change_request"] == ""
    finally:
        s.close()


def test_the_field_is_revised_and_the_version_is_unchanged(store):
    assert "change_request" in board_mod.REVISED_COLUMNS
    assert "change_request" in ApiServer._BOARD_FIELDS
    assert board_mod.SCHEMA_VERSION == 45


# --- the doors -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_board_reset_carries_the_words_on_loopback(daemon, project):
    d, store = daemon
    card = _done(store, project)
    status, body = await _reopen(d, card, WORDS)
    assert status == 200, body
    now = store.get(card["id"])
    assert now["column_name"] == "backlog" and now["change_request"] == WORDS


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["LAN_ACTIONS", "REMOTE_ACTIONS"])
async def test_board_reset_carries_the_words_through_a_sealed_door(
        daemon, project, door):
    d, store = daemon
    card = _done(store, project)
    srv = _door(d)
    status, _, body = await srv._sealed_run(
        "action", {"action": "board_reset", "card_id": card["id"],
                   "column_name": "backlog", "change_request": WORDS},
        "fixture", actions=getattr(srv, door), check_lease=False, record=False)
    assert status == 200, body
    assert store.get(card["id"])["change_request"] == WORDS


@pytest.mark.asyncio
async def test_a_reset_without_the_field_is_today_s_reopen(daemon, project):
    d, store = daemon
    card = _done(store, project)
    status, _ = await _reopen(d, card)
    assert status == 200
    now = store.get(card["id"])
    assert now["column_name"] == "backlog" and now["change_request"] == ""
    assert now["closed_by"] == ""


@pytest.mark.asyncio
async def test_a_merge_in_progress_refuses_and_saves_no_words(
        daemon, project, monkeypatch):
    d, store = daemon
    card = _done(store, project)
    monkeypatch.setattr(d, "_merge_move_refusal",
                        lambda before, column: "a merge is running")
    status, body = await _reopen(d, card, WORDS)
    assert status == 409 and body["detail"] == "a merge is running"
    now = store.get(card["id"])
    assert now["column_name"] == "done" and now["change_request"] == ""


def test_the_daemon_says_it_takes_the_words(daemon):
    d, _store = daemon
    assert d._pipeline_writable()["change_request_supported"] is True


# --- Start carries the words -------------------------------------------------------


@pytest.mark.slow
@pytest.mark.asyncio
async def test_reopen_with_a_sentence_then_start_tells_the_next_run(
        daemon, project, monkeypatch):
    d, store = daemon
    card = _done(store, project)
    status, _ = await _reopen(d, card, WORDS)
    assert status == 200
    seen = _capture(d, monkeypatch, project)
    ok, detail = await d.dispatch_card(card["id"])
    assert ok, detail
    prompt = seen["argv"][-1][-1]
    assert card["plan_path"] in prompt
    assert prompt.index(card["plan_path"]) < prompt.index(WORDS)
    now = store.get(card["id"])
    assert now["change_request"] == ""
    last = store.messages(card["id"])[-1]
    assert (last["author"], last["kind"]) == ("bob", "note")
    assert last["text"] == ccr.thread_note(WORDS)


@pytest.mark.slow
@pytest.mark.asyncio
async def test_the_block_is_last_even_after_a_resume_note(
        daemon, project, monkeypatch):
    d, store = daemon
    card = _card(store, project)
    store.update(card["id"], {"change_request": WORDS})
    async def resume(*_a, **_kw):
        return "\n\nRESUME NOTE"

    async def reusable(*_a, **_kw):
        return str(project)

    monkeypatch.setattr(d, "_wants_worktree", lambda _cwd: True)
    monkeypatch.setattr(d, "_reusable_worktree", reusable)
    monkeypatch.setattr(d, "_folder_occupant_sync", lambda *_a: "")
    monkeypatch.setattr(d, "_sync_pack_copies", lambda *_a: None)
    monkeypatch.setattr(d, "_resume_note", resume)
    seen = _capture(d, monkeypatch, project)
    ok, detail = await d.dispatch_card(card["id"])
    assert ok, detail
    prompt = seen["argv"][-1][-1]
    assert "RESUME NOTE" in prompt
    assert prompt.endswith(ccr.block(dict(card, change_request=WORDS)))


@pytest.mark.slow
@pytest.mark.asyncio
async def test_words_starting_with_a_dash_start_normally(
        daemon, project, monkeypatch):
    d, store = daemon
    card = _card(store, project)
    store.update(card["id"], {"change_request": "-n remove the footer"})
    seen = _capture(d, monkeypatch, project)
    ok, detail = await d.dispatch_card(card["id"])
    assert ok, detail
    assert "-n remove the footer" in seen["argv"][-1][-1]
    assert not seen["argv"][-1][-1].startswith("-")


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_refused_spawn_keeps_the_words(daemon, project, monkeypatch):
    d, store = daemon
    card = _card(store, project)
    store.update(card["id"], {"change_request": WORDS})
    seen = _capture(d, monkeypatch, project, accept=False)
    ok, _ = await d.dispatch_card(card["id"])
    assert not ok and seen["spawned"] == 1
    assert store.get(card["id"])["change_request"] == WORDS
    assert store.messages(card["id"]) == []


@pytest.mark.slow
@pytest.mark.asyncio
async def test_no_words_means_the_same_argv(daemon, project, monkeypatch):
    d, store = daemon
    card = _card(store, project)
    seen = _capture(d, monkeypatch, project)
    ok, detail = await d.dispatch_card(card["id"])
    assert ok, detail
    assert HEAD not in seen["argv"][-1][-1]
    assert store.messages(card["id"]) == []


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_queued_card_s_replay_carries_the_words_as_edited(
        daemon, project, monkeypatch):
    d, store = daemon
    card = _card(store, project)
    store.update(card["id"], {"change_request": "first words",
                              "queue_state": "queued",
                              "queued_at": time.time()})
    store.update(card["id"], {"change_request": "edited words"})
    seen = _capture(d, monkeypatch, project)
    async with d._dispatch_lock:
        ok, detail = await d._dispatch_card_locked(card["id"],
                                                   queued_replay=True)
    assert ok, detail
    prompt = seen["argv"][-1][-1]
    assert "edited words" in prompt and "first words" not in prompt


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_scout_card_start_is_told_to_answer_the_words(
        daemon, project, monkeypatch):
    d, store = daemon
    card = _card(store, project, planned=False, kind="scout")
    store.update(card["id"], {"change_request": WORDS})
    seen = _capture(d, monkeypatch, project)
    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    assert ok, detail
    prompt = seen["argv"][-1][-1]
    assert WORDS in prompt and "new report" in prompt
    assert store.get(card["id"])["change_request"] == ""


# --- several cards in one session ---------------------------------------------------


def _pair(d, store, project):
    cards = []
    for i in (1, 2):
        card = _card(store, project, name=f"p{i}", title=f"card {i}")
        store.update(card["id"], {"change_request": f"change number {i}"})
        time.sleep(0.002)
        cards.append(store.get(card["id"]))
    store.record_worktree(cards[0]["id"], "", "card/abc-one")
    return cards


async def _batch(d, store, project, monkeypatch):
    cards = _pair(d, store, project)
    seen = _capture(d, monkeypatch, project)
    ok, detail = await d.start_cards([c["id"] for c in cards])
    assert ok, detail
    head = next(c for c in cards if store.get(c["id"])["batch_rank"] == "1")
    other = next(c for c in cards if c["id"] != head["id"])
    return head, other, seen


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_batch_prompt_holds_both_cards_words_under_their_card(
        daemon, project, monkeypatch):
    d, store = daemon
    head, other, seen = await _batch(d, store, project, monkeypatch)
    prompt = seen["argv"][-1][-1]
    one = prompt.index("## Card 1 of 2")
    two = prompt.index("## Card 2 of 2")
    assert one < prompt.index(head["change_request"]) < two
    assert two < prompt.index(other["change_request"])
    assert store.get(head["id"])["change_request"] == ""
    assert store.get(other["id"])["change_request"] == other["change_request"]


async def _advance(d, store, head, monkeypatch):
    store.bind_session(head["id"], "sess-batch")
    d._session_states["sess-batch"] = {"provider": "claude", "pid": 4242,
                                       "last_event": 0}
    return await d.advance_batch_by_session("sess-batch")


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_batch_member_s_words_clear_at_its_bind(
        daemon, project, monkeypatch):
    d, store = daemon
    head, other, _ = await _batch(d, store, project, monkeypatch)
    ok, detail, _card_row = await _advance(d, store, head, monkeypatch)
    assert ok, detail
    assert store.get(other["id"])["change_request"] == ""
    assert store.messages(other["id"])[-1]["text"] == ccr.thread_note(
        other["change_request"])


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_batch_member_edited_in_between_keeps_its_words(
        daemon, project, monkeypatch):
    d, store = daemon
    head, other, _ = await _batch(d, store, project, monkeypatch)
    store.update(other["id"], {"change_request": "something else now"})
    ok, detail, _card_row = await _advance(d, store, head, monkeypatch)
    assert ok, detail
    assert store.get(other["id"])["change_request"] == "something else now"


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_batch_member_the_session_never_reaches_keeps_its_words(
        daemon, project, monkeypatch):
    d, store = daemon
    head, other, _ = await _batch(d, store, project, monkeypatch)
    await d.reset_card(head["id"], {"column_name": "backlog"})
    assert store.get(other["id"])["change_request"] == other["change_request"]
    assert store.get(other["id"])["batch_id"] == ""


# --- a start that never appeared ----------------------------------------------------


async def _started(d, store, project, monkeypatch):
    card = _card(store, project)
    store.update(card["id"], {"change_request": WORDS})
    _capture(d, monkeypatch, project)
    ok, detail = await d.dispatch_card(card["id"])
    assert ok, detail
    return store.get(card["id"])


def _give_up(d, store, card):
    later = card["dispatched_at"] + dispatch.DISPATCH_BIND_WINDOW + 1
    assert d._bind_dispatched_card(card, {}, later)


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_give_up_puts_the_words_back_beside_the_reason(
        daemon, project, monkeypatch):
    d, store = daemon
    card = await _started(d, store, project, monkeypatch)
    assert card["change_request"] == ""
    _give_up(d, store, card)
    now = store.get(card["id"])
    assert now["column_name"] == "backlog" and now["dispatch_error"]
    assert now["change_request"] == WORDS


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_give_up_never_overwrites_words_typed_meanwhile(
        daemon, project, monkeypatch):
    d, store = daemon
    card = await _started(d, store, project, monkeypatch)
    store.update(card["id"], {"change_request": "newer words"})
    _give_up(d, store, store.get(card["id"]))
    assert store.get(card["id"])["change_request"] == "newer words"


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_give_up_after_cancel_and_remove_brings_nothing_back(
        daemon, project, monkeypatch):
    d, store = daemon
    card = await _started(d, store, project, monkeypatch)
    await d.reset_card(card["id"], {"column_name": "backlog"})
    store.update(card["id"], {"change_request": ""})
    d._dispatch_attempts.clear()
    ok, detail = await d.dispatch_card(card["id"])
    assert ok, detail
    _give_up(d, store, store.get(card["id"]))
    assert store.get(card["id"])["change_request"] == ""


@pytest.mark.slow
@pytest.mark.asyncio
@pytest.mark.parametrize("fields", [{"column_name": "backlog"}, {}])
async def test_cancelling_a_start_keeps_the_words(
        daemon, project, monkeypatch, fields):
    d, store = daemon
    card = await _started(d, store, project, monkeypatch)
    await d.reset_card(card["id"], dict(fields))
    assert store.get(card["id"])["change_request"] == WORDS


@pytest.mark.slow
@pytest.mark.asyncio
async def test_dragging_a_starting_card_out_keeps_the_words(
        daemon, project, monkeypatch):
    d, store = daemon
    card = await _started(d, store, project, monkeypatch)
    moved, why = await d.reorder_card(card["id"], "backlog", "")
    assert moved is not None, why
    assert store.get(card["id"])["change_request"] == WORDS


@pytest.mark.slow
@pytest.mark.asyncio
async def test_cancelling_never_overwrites_newer_words_or_blocks_done(
        daemon, project, monkeypatch):
    d, store = daemon
    card = await _started(d, store, project, monkeypatch)
    store.update(card["id"], {"change_request": "newer words"})
    await d.reset_card(card["id"], {"column_name": "backlog"})
    assert store.get(card["id"])["change_request"] == "newer words"
    store.update(card["id"], {"change_request": ""})
    d._dispatch_attempts.clear()
    store.update(card["id"], {"change_request": WORDS})
    ok, detail = await d.dispatch_card(card["id"])
    assert ok, detail
    moved, why = await d.reset_card(card["id"], {"column_name": "done"})
    assert moved is not None, why
    assert store.get(card["id"])["change_request"] == ""


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_batch_head_edited_before_the_spawn_keeps_its_words(
        daemon, project, monkeypatch):
    d, store = daemon
    inner = d._dispatch_card_locked

    async def edited(card_id, *a, **kw):
        store.update(card_id, {"change_request": "typed meanwhile"})
        return await inner(card_id, *a, **kw)

    monkeypatch.setattr(d, "_dispatch_card_locked", edited)
    head, _other, seen = await _batch(d, store, project, monkeypatch)
    assert "typed meanwhile" not in seen["argv"][-1][-1]
    assert store.get(head["id"])["change_request"] == "typed meanwhile"


# --- the paired bot -----------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("action",
                         ["board_reset", "board_update", "board_reorder"])
async def test_the_bot_may_not_say_what_should_change(
        daemon, project, monkeypatch, action):
    d, store = daemon
    card = _done(store, project)
    monkeypatch.setattr(devices, "is_bot", lambda device: device == "bot-x")
    status, _, body = await _door(d)._lan_run(
        action, {"card_id": card["id"], "column_name": "backlog",
                 "change_request": WORDS}, device_id="bot-x")
    assert status == 403
    assert json.loads(body)["detail"] == BOT_CHANGE_REQUEST_REFUSAL
    now = store.get(card["id"])
    assert now["column_name"] == "done" and now["change_request"] == ""


@pytest.mark.asyncio
async def test_a_person_s_phone_may_say_what_should_change(
        daemon, project, monkeypatch):
    d, store = daemon
    card = _done(store, project)
    monkeypatch.setattr(devices, "is_bot", lambda device: device == "bot-x")
    status, _, body = await _door(d)._lan_run(
        "board_reset", {"card_id": card["id"], "column_name": "backlog",
                        "change_request": WORDS}, device_id="phone-1")
    assert status == 200, body
    assert store.get(card["id"])["change_request"] == WORDS


@pytest.mark.asyncio
async def test_long_words_reopen_a_finished_card_from_the_phone(
        daemon, project, monkeypatch):
    d, store = daemon
    card = _done(store, project)
    monkeypatch.setattr(devices, "is_bot", lambda device: False)
    words = ("a long pasted line\n" * 300)[:ccr.MAX_CHARS - 1] + "Z"
    status, _, body = await _door(d)._lan_run(
        "board_reset", {"card_id": card["id"], "column_name": "backlog",
                        "change_request": words}, device_id="phone-1")
    assert status == 200, body
    now = store.get(card["id"])
    assert (now["column_name"], len(now["change_request"])) == ("backlog", 3900)
    assert now["change_request"] == words
    # The note that keeps the words after a Start holds all of them.
    note = ccr.thread_note(words)
    assert len(note) <= board_mod.MAX_MESSAGE_CHARS
    store.add_message(card["id"], "bob", note, "note", "")
    assert store.messages(card["id"])[-1]["text"] == note


# --- Refine ------------------------------------------------------------------------


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_refine_of_a_reopened_card_carries_and_keeps_the_words(
        daemon, project, monkeypatch):
    d, store = daemon
    card = _card(store, project, planned=False)
    store.update(card["id"], {"change_request": WORDS})
    seen = _capture(d, monkeypatch, project)
    ok, detail = await d.refine_card(card["id"])
    assert ok, detail
    assert WORDS in seen["argv"][-1][-1]
    assert store.get(card["id"])["change_request"] == WORDS


# --- the diary and analytics --------------------------------------------------------


@pytest.mark.asyncio
async def test_card_reopened_carries_a_bool_and_never_the_words(
        daemon, project, monkeypatch):
    d, store = daemon
    seen = []
    monkeypatch.setattr(d, "_log_card_event",
                        lambda c, kind, **detail: seen.append((kind, detail)))
    card = _done(store, project)
    await _reopen(d, card, "PLANTEDSENTENCE")
    other = _done(store, project, name="p2")
    await _reopen(d, other)
    assert seen == [("card_reopened", {"with_words": True}),
                    ("card_reopened", {"with_words": False})]
    assert "PLANTEDSENTENCE" not in json.dumps(seen)
    event, props = analytics.event_from_diary(
        "card_reopened", {"detail": {"with_words": True,
                                     "text": "PLANTEDSENTENCE"}})
    assert (event, props) == ("card_reopened", {"with_words": True})
    assert "card_reopened" in event_log.KINDS
    assert event_log.sentence("card_reopened", title="T", with_words=False) == (
        "you reopened T")
    assert event_log.sentence("card_reopened", title="T", with_words=True) == (
        "you reopened T and said what should change")


def test_a_start_that_carried_words_says_another_pass():
    event, props = analytics.event_from_diary(
        "card_dispatched", {"detail": {"another_pass": True}})
    assert event == "card_started" and props == {"another_pass": True}


@pytest.mark.asyncio
async def test_a_move_between_other_columns_is_not_a_reopen(
        daemon, project, monkeypatch):
    d, store = daemon
    seen = []
    monkeypatch.setattr(d, "_log_card_event",
                        lambda c, kind, **detail: seen.append(kind))
    card = _card(store, project)
    await _reopen(d, card)
    assert seen == []


# --- the Swift pins ------------------------------------------------------------------


def _region(path):
    text = (REPO / path).read_text()
    return text[text.index("enum AnotherPass {"):]


def test_the_two_swift_copies_are_byte_equal():
    assert _region("panel/Sources/BobPanel/AnotherPass.swift") == _region(
        "ios/BobPhone/AnotherPass.swift")


def test_the_swift_limit_matches_the_daemon_s():
    text = _region("panel/Sources/BobPanel/AnotherPass.swift")
    got = re.search(r"static let maxChars = (\d+)", text)
    assert got and int(got.group(1)) == ccr.MAX_CHARS


def test_the_phone_reads_the_marker_before_it_asks():
    view = (REPO / "ios/BobPhone/CardDetailView.swift").read_text()
    assert "board.changeRequestSupported" in view
    # The page's own button stands under the state panel, before the tabs.
    page = view.split("private func summaryTab(", 1)[1]
    assert page.index("CardStatePanel(now)") < page.index(
        "PhoneCardLayout.asksForChange(") < page.index("tabs(now)")
    assert "change_request_supported" in (
        REPO / "ios/BobPhone/Models.swift").read_text()


def test_the_phone_keeps_the_typed_words_on_the_sheet_s_own_state():
    view = (REPO / "ios/BobPhone/CardDetailView.swift").read_text()
    host = (REPO / "ios/BobPhone/PhoneSheetHost.swift").read_text()
    assert "@State private var changeDraft" not in view
    assert "@State private var changeColumn" not in view
    assert "@Published var changeDraft: AnotherPass.Draft?" in host
    assert "retained.settleChange(" in view


def test_the_phone_never_sends_a_finished_card_to_an_edit_s_column():
    view = (REPO / "ios/BobPhone/CardDetailView.swift").read_text()
    assert 'let reopenTo = changeColumn == "prep" ? "prep" : "backlog"' in view
    assert "let target = done ? reopenTo : live.column" in view


def test_the_phone_raises_the_keyboard_only_for_the_press_that_opened_the_box():
    view = (REPO / "ios/BobPhone/CardDetailView.swift").read_text()
    assert ".onAppear { changeFocused = true }" not in view
    assert "guard focusChangeOnArrival else { return }" in view


def test_the_phone_parks_words_from_every_rung_and_only_for_its_own_pairing():
    host = (REPO / "ios/BobPhone/PhoneSheetHost.swift").read_text()
    place = (REPO / "ios/BobPhone/PhonePlace.swift").read_text()
    route = host.split("func route(_ receipt: PendingReceipt) {", 1)[1]
    assert route.split("\n    }\n", 1)[0].index("keepChangeWords(") >= 0
    assert "sheet.kind == .card || sheet.kind == .decision" not in host
    assert "guard pairing == identity else { return }" in place


def test_the_phone_drops_a_reopen_box_once_the_card_left_that_done_round():
    host = (REPO / "ios/BobPhone/PhoneSheetHost.swift").read_text()
    assert 'column != "done" || doneAt != asked' in host
