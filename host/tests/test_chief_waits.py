"""The Chief Agent changes what a card waits on, at the person's word
(`dark_army_change_waits`, `daemon_chief_waits.py`, `docs/chief-agent.md`,
*Changing what a card waits on*): named cards added or removed, all or
nothing, the person's words on the card, and nothing started."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import (board, channel_server, daemon_chief_waits,
                              event_log)
from tests.test_chief_agent import _pool
from tests.test_mission_control import checkout, daemon  # noqa: F401

WORD = "take the redesign off that list"
REPO = Path(__file__).resolve().parents[2]
TOOL = "dark_army_change_waits"


@pytest.fixture
def world(daemon, monkeypatch):
    d, store = daemon
    d.board_autostart_enabled = True
    _pool(d, monkeypatch, {"main": "lead-1"}, {"lead-1": "sleeping"})
    events: list = []
    monkeypatch.setattr(d, "track_event",
                        lambda e, p=None, **kw: events.append((e, p)))
    diary: list = []
    monkeypatch.setattr(d, "_log_event",
                        lambda kind, **kw: diary.append((kind, kw)))
    dispatched = AsyncMock(return_value=(True, "started"))
    monkeypatch.setattr(d, "dispatch_card", dispatched)
    d.events = events
    d.diary = diary
    d.dispatch_stub = dispatched
    return d, store


def _card(store, title="Small card", root="/tmp/p", **fields):
    card, detail = store.create({"title": title, "prompt": "do it",
                                 "tool": "claude", "project": "p",
                                 "root": root})
    assert card, detail
    if fields:
        card, detail = store.update(card["id"], fields)
        assert card, detail
    return card


def _waiting_on(store, *others, **fields):
    return _card(store, "Cancel or resend",
                 blocked_by=board.join_ids([o["id"] for o in others]),
                 **fields)


def _waits(store, card):
    return board.parse_ids(store.get(card["id"]).get("blocked_by"))


async def _change(d, card, add=(), remove=(), who="bob", word=WORD):
    return await d.chief_change_waits(who, card["id"], list(add),
                                      list(remove), word)


def _events(d):
    return [p for e, p in d.events if e == "chief_waits_changed"]


def _snap(store, card):
    got = store.get(card["id"])
    return (got.get("blocked_by"), got.get("revision"),
            len(store.messages(card["id"])))


# --- what lands ----------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("by", ["id", "title"])
async def test_add_by_id_and_by_title(world, by):
    d, store = world
    other = _card(store, "Redesign 12")
    card = _card(store, "Cancel or resend")
    got, detail = await _change(d, card, add=[other[by]])
    assert got, detail
    assert _waits(store, card) == [other["id"]]
    assert 'Added "Redesign 12"' in detail
    assert _events(d) == [{"outcome": "done", "added": 1, "removed": 0}]


@pytest.mark.asyncio
@pytest.mark.parametrize("by", ["id", "title"])
async def test_remove_by_id_and_by_title(world, by):
    d, store = world
    other = _card(store, "Redesign 12")
    card = _waiting_on(store, other)
    got, detail = await _change(d, card, remove=[other[by]])
    assert got, detail
    assert _waits(store, card) == []
    assert 'Removed "Redesign 12"' in detail
    assert "It waits on nothing now." in detail


@pytest.mark.asyncio
async def test_both_at_once_keeps_what_nobody_named(world):
    d, store = world
    kept, gone, new = (_card(store, t) for t in ("Kept", "Gone", "New"))
    card = _card(store, "Cancel or resend", blocked_by=board.join_ids(
        [kept["id"], "deleted-card-id", gone["id"]]))
    got, detail = await _change(d, card, add=["New"], remove=["Gone"])
    assert got, detail
    assert _waits(store, card) == [kept["id"], "deleted-card-id", new["id"]]
    assert _events(d) == [{"outcome": "done", "added": 1, "removed": 1}]


@pytest.mark.asyncio
async def test_a_deleted_cards_id_can_be_removed(world):
    d, store = world
    card = _card(store, "Cancel or resend", blocked_by="deleted-card-id")
    got, detail = await _change(d, card, remove=["deleted-card-id"])
    assert got, detail
    assert _waits(store, card) == []
    assert "a deleted card" in detail


@pytest.mark.asyncio
async def test_an_add_already_on_the_list_writes_nothing(world):
    d, store = world
    other = _card(store, "Redesign 12")
    card = _waiting_on(store, other)
    before = _snap(store, card)
    got, detail = await _change(d, card, add=["Redesign 12"])
    assert got and "Nothing changed" in detail
    assert _snap(store, card) == before
    assert not d.diary


# --- the refusals --------------------------------------------------------------


async def _refused(d, store, card, want, **kw):
    before = _snap(store, card)
    got, detail = await _change(d, card, **kw)
    assert got is None, detail
    assert want in detail, detail
    assert _snap(store, card) == before
    assert not d.diary
    return detail


@pytest.mark.asyncio
@pytest.mark.parametrize("who", ["lead-1", "run-1", ""])
async def test_only_the_chief_agent(world, who):
    d, store = world
    other = _card(store, "Redesign 12")
    card = _waiting_on(store, other)
    await _refused(d, store, card, "Chief Agent", remove=["Redesign 12"],
                   who=who)
    assert not _events(d)


@pytest.mark.asyncio
async def test_no_word_no_change(world):
    d, store = world
    other = _card(store, "Redesign 12")
    card = _waiting_on(store, other)
    await _refused(d, store, card, "persons_word", remove=["Redesign 12"],
                   word="  ")


@pytest.mark.asyncio
async def test_an_unknown_card_is_refused(world):
    d, _store = world
    got, detail = await d.chief_change_waits("bob", "nope", ["x"], [], WORD)
    assert got is None and "no card has that id" in detail
    assert not _events(d)


@pytest.mark.asyncio
async def test_nothing_named_is_refused(world):
    d, store = world
    card = _card(store)
    await _refused(d, store, card, "name")
    assert _events(d) == [{"outcome": "refused", "added": 0, "removed": 0}]


@pytest.mark.asyncio
async def test_one_wrong_name_changes_nothing(world):
    d, store = world
    _card(store, "Redesign 12")
    card = _card(store, "Cancel or resend")
    await _refused(d, store, card, '"Redesign 13"',
                   add=["Redesign 12", "Redesign 13"])


@pytest.mark.asyncio
async def test_a_name_matching_two_cards(world):
    d, store = world
    _card(store, "Twin")
    _card(store, "Twin")
    card = _card(store, "Cancel or resend")
    await _refused(d, store, card, "more than one", add=["Twin"])


@pytest.mark.asyncio
async def test_a_name_in_both_lists(world):
    d, store = world
    other = _card(store, "Redesign 12")
    card = _waiting_on(store, other)
    await _refused(d, store, card, "both", add=["redesign 12"],
                   remove=["Redesign 12"])
    await _refused(d, store, card, "both", add=[other["id"]],
                   remove=["Redesign 12"])


@pytest.mark.asyncio
async def test_a_remove_that_is_not_on_the_list(world):
    d, store = world
    _card(store, "Redesign 12")
    card = _card(store, "Cancel or resend")
    await _refused(d, store, card, "not on", remove=["Redesign 12"])


@pytest.mark.asyncio
@pytest.mark.parametrize("ref", ["id", "title"])
async def test_a_card_cannot_wait_on_itself(world, ref):
    d, store = world
    card = _card(store, "Cancel or resend")
    await _refused(d, store, card, "itself", add=[card[ref]])


@pytest.mark.asyncio
async def test_a_loop_is_refused_by_the_store(world):
    d, store = world
    card = _card(store, "First")
    _card(store, "Second", blocked_by=card["id"])
    await _refused(d, store, card, "wait on each other", add=["Second"])


@pytest.mark.asyncio
async def test_another_projects_card(world):
    d, store = world
    other = _card(store, "Elsewhere", root="/tmp/q")
    card = _card(store, "Cancel or resend")
    await _refused(d, store, card, "no card in this project",
                   add=[other["id"]])


@pytest.mark.asyncio
async def test_a_done_card_cannot_be_added(world):
    d, store = world
    _card(store, "Finished", column_name="done")
    card = _card(store, "Cancel or resend")
    await _refused(d, store, card, "nothing to wait for", add=["Finished"])


@pytest.mark.asyncio
async def test_a_done_card_not_merged_yet_is_not_called_finished(world):
    """Its work is not on main, so "nothing to wait for" would be untrue."""
    d, store = world
    other = _card(store, "Finished", column_name="done")
    # The run's own columns, outside the person's writable set.
    with store._lock, store._conn:
        store._conn.execute(
            "UPDATE cards SET worktree_branch = ? WHERE id = ?",
            ("card/12345678-finished", other["id"]))
    card = _card(store, "Cancel or resend")
    detail = await _refused(d, store, card, "not merged yet",
                            add=["Finished"])
    assert '"Finished"' in detail and "nothing to wait for" not in detail


@pytest.mark.asyncio
async def test_a_ninth_card_is_refused_not_dropped(world):
    d, store = world
    others = [_card(store, f"Card {n}") for n in range(8)]
    _card(store, "Ninth")
    card = _waiting_on(store, *others)
    await _refused(d, store, card, "8", add=["Ninth"])


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["add", "remove"])
async def test_nine_names_in_one_call(world, key):
    d, store = world
    card = _card(store, "Cancel or resend")
    names = [_card(store, f"Card {n}")["title"] for n in range(9)]
    await _refused(d, store, card, "8", **{key: names})


@pytest.mark.asyncio
@pytest.mark.parametrize("bad,want", [
    (5, "could not be read"), (True, "could not be read"),
    (False, "could not be read"), ({"id": "zz"}, "could not be read"),
    ([None], "could not be read"), (["  "], "could not be read"),
    ([7], "could not be read"), (["x" * 201], "at most 200 characters"),
])
@pytest.mark.parametrize("key", ["add", "remove"])
async def test_an_unreadable_half_refuses_the_whole_call(
        world, bad, want, key):
    d, store = world
    kept = _card(store, "Kept")
    _card(store, "New")
    _card(store, "x" * 200)
    card = _waiting_on(store, kept)
    lists = {"add": ["New"], "remove": ["Kept"], key: bad}
    before = _snap(store, card)
    got, detail = await d.chief_change_waits(
        "bob", card["id"], lists["add"], lists["remove"], WORD)
    assert got is None and want in detail, detail
    assert _snap(store, card) == before and not d.diary


def test_a_huge_list_is_read_no_further_than_one_too_many():
    names, refusal = daemon_chief_waits._refs(
        [f"Card {n}" for n in range(60_000)])
    assert len(names) == board.MAX_BLOCKERS + 1 and not refusal


@pytest.mark.asyncio
@pytest.mark.parametrize("column", ["in_progress", "done"])
async def test_a_running_or_finished_card(world, column):
    d, store = world
    other = _card(store, "Redesign 12")
    card = _waiting_on(store, other, column_name=column)
    await _refused(d, store, card, "waits on", remove=["Redesign 12"])


@pytest.mark.asyncio
async def test_a_card_whose_folder_is_being_made(world):
    d, store = world
    other = _card(store, "Redesign 12")
    card = _waiting_on(store, other)
    d._worktree_preparing = {card["id"]: object()}
    await _refused(d, store, card, "starting", remove=["Redesign 12"])


@pytest.mark.asyncio
async def test_a_change_in_between_is_refused_by_the_revision(
        world, monkeypatch):
    d, store = world
    other = _card(store, "Redesign 12")
    card = _card(store, "Cancel or resend")
    real = d._resolve_dependency_refs

    def raced(refs, root, exclude_id=""):
        store.update(card["id"], {"title": "Renamed meanwhile"})
        return real(refs, root, exclude_id)

    monkeypatch.setattr(d, "_resolve_dependency_refs", raced)
    got, detail = await _change(d, card, add=[other["title"]])
    assert got is None and detail
    assert _waits(store, card) == []
    assert not store.messages(card["id"]) and not d.diary


# --- nothing starts --------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_last_wait_off_a_queued_card_starts_nothing(world):
    d, store = world
    other = _card(store, "Redesign 12", column_name="backlog")
    card = _waiting_on(store, other, column_name="backlog",
                       queue_state="queued", queued_at=10.0)
    assert card["id"] not in d._queue_decision(store.cards())
    got, detail = await _change(d, card, remove=["Redesign 12"])
    assert got, detail
    assert store.get(card["id"])["queue_state"] == "queued"
    assert d.dispatch_stub.await_count == 0
    assert card["id"] in d._queue_decision(store.cards())
    assert "starts when its turn comes" in detail


@pytest.mark.asyncio
async def test_the_last_wait_off_an_unqueued_card_starts_nothing(world):
    d, store = world
    other = _card(store, "Redesign 12", column_name="backlog")
    card = _waiting_on(store, other, column_name="backlog")
    got, detail = await _change(d, card, remove=["Redesign 12"])
    assert got, detail
    assert not store.get(card["id"]).get("queue_state")
    assert store.get(card["id"])["column_name"] == "backlog"
    assert d.dispatch_stub.await_count == 0
    assert card["id"] not in d._queue_decision(store.cards())
    assert "this change itself starts nothing." in detail


@pytest.mark.asyncio
@pytest.mark.parametrize("column,fields,want", [
    ("backlog", {"goal_id": "goal-1"}, "autopilot may start it"),
    ("backlog", {"batch_id": "batch-1"}, "with its batch"),
    ("prep", {"start_when_planned": "1"}, "once it is planned"),
])
async def test_a_card_something_else_may_start_starts_nothing_here(
        world, column, fields, want):
    d, store = world
    other = _card(store, "Redesign 12", column_name="backlog")
    card = _waiting_on(store, other, column_name=column)
    # Columns outside the person's writable set.
    with store._lock, store._conn:
        for key, value in fields.items():
            store._conn.execute(f"UPDATE cards SET {key} = ? WHERE id = ?",
                                (value, card["id"]))
    got, detail = await _change(d, card, remove=["Redesign 12"])
    assert got, detail
    assert d.dispatch_stub.await_count == 0
    assert want in detail and "until Start is pressed" not in detail


@pytest.mark.asyncio
async def test_a_queued_card_with_the_drain_off_starts_nothing(world):
    d, store = world
    d.board_autostart_enabled = False
    other = _card(store, "Redesign 12", column_name="backlog")
    card = _waiting_on(store, other, column_name="backlog",
                       queue_state="queued", queued_at=10.0)
    got, detail = await _change(d, card, remove=["Redesign 12"])
    assert got, detail
    assert "waits for a press" in detail and "turn comes" not in detail


@pytest.mark.asyncio
@pytest.mark.parametrize("column,want", [("in_progress", "In progress"),
                                         ("done", "finished")])
async def test_a_start_during_the_name_lookup_is_refused(
        world, monkeypatch, column, want):
    d, store = world
    other = _card(store, "Redesign 12")
    card = _card(store, "Cancel or resend")
    real = d._resolve_dependency_refs

    def started(refs, root, exclude_id=""):
        # A dispatch's write: the revision does not step.
        store.update(card["id"], {"column_name": column}, bump=False)
        return real(refs, root, exclude_id)

    monkeypatch.setattr(d, "_resolve_dependency_refs", started)
    got, detail = await _change(d, card, add=[other["title"]])
    assert got is None and want in detail, detail
    assert store.get(card["id"])["revision"] == card["revision"]
    assert _waits(store, card) == []
    assert not store.messages(card["id"]) and not d.diary


# --- what is recorded ----------------------------------------------------------


@pytest.mark.asyncio
async def test_the_words_are_on_the_card_and_private_elsewhere(world):
    d, store = world
    other = _card(store, "Redesign 12")
    card = _waiting_on(store, other)
    await _change(d, card, remove=["Redesign 12"])
    note = store.messages(card["id"])[-1]["text"]
    assert WORD in note and 'Removed: "Redesign 12"' in note
    kind, kw = d.diary[-1]
    assert kind == "chief_waits_changed"
    assert kw["detail"] == {"added": 0, "removed": 1, "persons_word": WORD}
    assert kind in event_log.KINDS
    assert "persons_word" in event_log.PRIVATE_DETAIL_KEYS
    line = event_log.sentence(kind, title=kw["title"], detail=kw["detail"])
    assert "Chief Agent" in line and WORD not in line
    assert WORD not in json.dumps(d.events)


@pytest.mark.asyncio
async def test_the_answer_names_what_is_left_and_warns_about_the_plan(
        world, tmp_path):
    d, store = world
    gone = _card(store, "Redesign 12")
    kept = _card(store, "Kept")
    plan = tmp_path / "plan.md"
    plan.write_text("# Plan\n\n- **Depends on:** Redesign 12\n")
    card = _waiting_on(store, gone, kept)
    # `plan_path` is the attach's column, outside the person's writable set.
    with store._lock, store._conn:
        store._conn.execute("UPDATE cards SET plan_path = ? WHERE id = ?",
                            (str(plan), card["id"]))
    got, detail = await _change(d, card, remove=["Redesign 12"])
    assert got, detail
    assert 'Waits on: "Kept" (not yet)' in detail
    assert "Depends on:" in detail and "Lead" in detail


@pytest.mark.asyncio
async def test_no_plan_warning_for_a_removed_card_already_finished(
        world, tmp_path):
    """Start does not stop on a finished card its plan names, so the answer
    does not send a Lead to edit the plan for it."""
    d, store = world
    gone = _card(store, "Redesign 12", column_name="done")
    d._agents_snapshot_cache = {"running": []}
    plan = tmp_path / "plan.md"
    plan.write_text("# Plan\n\n- **Depends on:** Redesign 12\n")
    card = _waiting_on(store, gone)
    with store._lock, store._conn:
        store._conn.execute("UPDATE cards SET plan_path = ? WHERE id = ?",
                            (str(plan), card["id"]))
    got, detail = await _change(d, card, remove=["Redesign 12"])
    assert got, detail
    assert 'Removed "Redesign 12"' in detail
    assert "Depends on:" not in detail


# --- the tool --------------------------------------------------------------------


def test_the_tool_and_its_place():
    tool = channel_server.CHANGE_WAITS_TOOL
    assert tool["name"] == TOOL
    schema = tool["inputSchema"]
    assert set(schema["required"]) == {"card_id", "persons_word"}
    assert schema["properties"]["add"]["maxItems"] == board.MAX_BLOCKERS
    assert schema["properties"]["remove"]["maxItems"] == board.MAX_BLOCKERS
    verbs = list(channel_server.VERBS)
    at = verbs.index("change_waits")
    assert verbs[at - 1:at + 2] == ["speed_up", "change_waits", "cancel_card"]
    names = [t["name"] for t in channel_server.tools_for_host("claude")]
    assert names[names.index(TOOL) - 1] == "dark_army_speed_up"
    assert TOOL not in [t["name"]
                        for t in channel_server.tools_for_host("codex")]


def test_the_tool_sends_its_secret_and_passes_the_lists_whole():
    server = channel_server.ChannelServer.__new__(channel_server.ChannelServer)
    server.port, server.secret = 1, "s"
    sent = {}

    def call(msg, timeout=None):
        sent.update(msg, timeout=timeout)
        return {"ok": True, "detail": "Removed it."}

    server.call_daemon = call
    names = [str(n) for n in range(9)]
    result = server._call_change_waits(
        {"card_id": "c1", "remove": names, "persons_word": WORD})
    assert sent["type"] == "chief_waits_request" and sent["secret"] == "s"
    assert sent["remove"] == names and sent["add"] == []
    assert sent["timeout"] == channel_server.ChannelServer.CANCEL_CALL_TIMEOUT
    assert "Removed it." in json.dumps(result)
    server._call_change_waits(
        {"card_id": "c1", "remove": False, "persons_word": WORD})
    assert sent["remove"] is False
    assert server._call_change_waits({"card_id": "c1"})["isError"]
    server.call_daemon = lambda msg, timeout=None: None
    result = server._call_change_waits(
        {"card_id": "c1", "persons_word": WORD})
    assert result["isError"] and "look at the card" in json.dumps(result)


@pytest.mark.asyncio
async def test_a_remove_through_the_channel_leaves_a_note(world, monkeypatch):
    d, store = world
    other = _card(store, "Redesign 12")
    kept = _card(store, "Kept")
    card = _waiting_on(store, other, kept)
    monkeypatch.setattr(d, "_board_request_session_fresh",
                        AsyncMock(return_value="bob"))
    d._channels[7] = {"secret": "k"}
    msg = {"type": "chief_waits_request", "port": 7, "secret": "no",
           "card_id": card["id"], "add": [], "remove": ["Redesign 12"],
           "persons_word": WORD}
    bad = await d._route_channel(msg)
    assert not bad["ok"] and _waits(store, card) == [other["id"], kept["id"]]
    reply = await d._route_channel({**msg, "secret": "k"})
    assert reply["ok"], reply
    assert _waits(store, card) == [kept["id"]]
    assert WORD in store.messages(card["id"])[-1]["text"]


def test_the_rules_name_the_tool():
    for path in ("docs/chief-agent-brief.md", "docs/card-dependencies.md",
                 "docs/chief-agent.md", "docs/channel-tools.md"):
        assert TOOL in (REPO / path).read_text(), path
