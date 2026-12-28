"""The board says which Lead looks after each card (`lead_label`,
`docs/chief-agent.md`, *The Lead Agents tab coordinates the card it was
handed*). Every name and id here is made up."""

from __future__ import annotations

import json
import threading
import time

import pytest

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import chief
from tests.test_delegate_tab_names import _tabs
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)

BRAVO_TAB = "03d198fb"
TWO_FACES = {"lead-1": "Alpha", "lead-2": "Bravo"}


def _card(store, tmp_path, title="Card one", **fields):
    card, detail = store.create({"title": title, "root": str(tmp_path),
                                 "project": "p", "tool": "claude"})
    assert card, detail
    if fields:
        card, detail = store.update(card["id"], fields)
        assert card, detail
    return card


def _follow(d, card, tab=BRAVO_TAB, **extra):
    rec = {"tab": tab, "label": "Stale", "at": time.time(), "terminal": "",
           "brief": "", "column": "backlog", "unplanned": False, "q_sig": "",
           "d_sig": "", "stop_sig": "", "merge_sig": ""}
    rec.update(extra)
    d._chief_state().setdefault("coordinating", {})[card["id"]] = rec
    return rec


def _cards(d):
    return {c["id"]: c for c in d._board_state["cards"]}


async def _published(d):
    await d._publish_board()
    return _cards(d)


@pytest.mark.asyncio
async def test_a_lead_who_was_told_carries_the_stop(daemon, monkeypatch,
                                                    tmp_path):
    d, store = daemon
    _tabs(d, monkeypatch, TWO_FACES)
    monkeypatch.setattr(d, "_chief_session_id", lambda: "")
    card = _card(store, tmp_path, column_name="done")
    store.record_merge(card["id"], "conflict", "clashed")
    rec = _follow(d, card)
    seen = (await _published(d))[card["id"]]
    assert seen["needs_you"] is True
    rec["merge_sig"] = seen["merge_stop_mark"]
    assert (await _published(d))[card["id"]]["needs_you"] is False
    store.record_merge(card["id"], "", "")          # pressed again
    await d._publish_board()
    assert rec["merge_sig"] == ""
    store.record_merge(card["id"], "conflict", "clashed")
    assert (await _published(d))[card["id"]]["needs_you"] is True


# --- the right name -----------------------------------------------------------


@pytest.mark.asyncio
async def test_a_followed_card_carries_the_leads_name_and_an_unfollowed_none(
        daemon, monkeypatch, tmp_path):
    d, store = daemon
    _tabs(d, monkeypatch, TWO_FACES)
    followed = _card(store, tmp_path)
    nobody = _card(store, tmp_path, "Card two")
    _follow(d, followed)
    cards = await _published(d)
    assert cards[followed["id"]]["lead_label"] == "Bravo"
    assert "lead_label" not in cards[nobody["id"]]
    # Following a card is no start ask: those keys are the ask's alone.
    assert "start_asked_by" not in cards[followed["id"]]


@pytest.mark.asyncio
async def test_two_leads_give_two_names(daemon, monkeypatch, tmp_path):
    d, store = daemon
    _tabs(d, monkeypatch, TWO_FACES)
    first = _card(store, tmp_path)
    second = _card(store, tmp_path, "Card two")
    _follow(d, first, tab="main")
    _follow(d, second)
    cards = await _published(d)
    assert cards[first["id"]]["lead_label"] == "Alpha"
    assert cards[second["id"]]["lead_label"] == "Bravo"


@pytest.mark.asyncio
async def test_a_queued_card_a_lead_follows_carries_the_name(
        daemon, monkeypatch, tmp_path):
    d, store = daemon
    _tabs(d, monkeypatch, TWO_FACES)
    card = _card(store, tmp_path, column_name="backlog", queue_state="queued")
    _follow(d, card)
    assert (await _published(d))[card["id"]]["lead_label"] == "Bravo"


@pytest.mark.asyncio
async def test_a_renamed_tab_gives_the_new_name(daemon, monkeypatch, tmp_path):
    d, store = daemon
    _tabs(d, monkeypatch, {}, custom={BRAVO_TAB: "Docs"})
    card = _card(store, tmp_path)
    _follow(d, card, label="Old name")
    assert (await _published(d))[card["id"]]["lead_label"] == "Docs"
    _tabs(d, monkeypatch, {}, custom={BRAVO_TAB: "Release"})
    assert (await _published(d))[card["id"]]["lead_label"] == "Release"


@pytest.mark.asyncio
async def test_no_face_and_no_name_gives_the_pools_word(
        daemon, monkeypatch, tmp_path):
    d, store = daemon
    _tabs(d, monkeypatch, {})
    main = _card(store, tmp_path)
    extra = _card(store, tmp_path, "Card two")
    _follow(d, main, tab="main")
    _follow(d, extra)
    cards = await _published(d)
    assert cards[main["id"]]["lead_label"] == "main tab"
    assert cards[extra["id"]]["lead_label"] == f"tab {BRAVO_TAB}"


@pytest.mark.asyncio
async def test_a_long_name_is_cut_at_forty(daemon, monkeypatch, tmp_path):
    d, store = daemon
    _tabs(d, monkeypatch, {}, custom={BRAVO_TAB: "n" * 90})
    card = _card(store, tmp_path)
    _follow(d, card)
    assert (await _published(d))[card["id"]]["lead_label"] == "n" * 40


@pytest.mark.asyncio
async def test_the_name_is_there_without_the_chief_agent(
        daemon, monkeypatch, tmp_path):
    d, store = daemon
    _tabs(d, monkeypatch, TWO_FACES)
    monkeypatch.setattr(d, "_chief_session_id", lambda: "")
    card = _card(store, tmp_path)
    _follow(d, card)
    assert (await _published(d))[card["id"]]["lead_label"] == "Bravo"


# --- no key -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_closed_tab_leaves_no_key(daemon, monkeypatch, tmp_path):
    d, store = daemon
    _tabs(d, monkeypatch, TWO_FACES)
    card = _card(store, tmp_path)
    _follow(d, card, tab="gone-tab")
    assert "lead_label" not in (await _published(d))[card["id"]]


@pytest.mark.asyncio
async def test_a_record_over_48_hours_leaves_no_key(
        daemon, monkeypatch, tmp_path):
    d, store = daemon
    _tabs(d, monkeypatch, TWO_FACES)
    card = _card(store, tmp_path)
    _follow(d, card, at=time.time() - chief.COORDINATE_TTL_SECONDS - 60)
    assert "lead_label" not in (await _published(d))[card["id"]]


@pytest.mark.asyncio
@pytest.mark.parametrize("tab", ["main", BRAVO_TAB])
async def test_a_tab_closed_and_opened_again_inherits_nothing(
        daemon, monkeypatch, tmp_path, tab):
    d, store = daemon
    _tabs(d, monkeypatch, TWO_FACES)
    d._mission = {"handle": "term-new"}
    monkeypatch.setattr(d, "_mission_extras",
                        lambda: [{"id": BRAVO_TAB, "handle": "term-new"}])
    card = _card(store, tmp_path)
    _follow(d, card, tab=tab, terminal="term-old")
    assert "lead_label" not in (await _published(d))[card["id"]]
    _follow(d, card, tab=tab, terminal="term-new")
    assert "lead_label" in (await _published(d))[card["id"]]


@pytest.mark.asyncio
async def test_a_merged_card_has_no_key(daemon, monkeypatch, tmp_path):
    d, store = daemon
    _tabs(d, monkeypatch, TWO_FACES)
    card = _card(store, tmp_path, column_name="done")
    _follow(d, card)
    assert (await _published(d))[card["id"]]["lead_label"] == "Bravo"
    merged, detail = store.record_merge(card["id"], "merged")
    assert merged, detail
    assert "lead_label" not in (await _published(d))[card["id"]]


@pytest.mark.asyncio
async def test_a_done_cards_lead_moves_the_done_view_token(
        daemon, monkeypatch, tmp_path):
    """A client holds the Done archive until this token moves, so a new
    name on a finished card must move it, and one on a running card must
    not."""
    d, store = daemon
    _tabs(d, monkeypatch, TWO_FACES)
    finished = _card(store, tmp_path, column_name="done")
    waiting = _card(store, tmp_path, "Card two")

    async def token():
        await d._publish_board()
        got = d._board_state["done_view_token"]
        assert d.done_archive_cards()["done_view_token"] == got
        return got

    bare = await token()
    _follow(d, waiting)
    assert await token() == bare
    _follow(d, finished)
    named = await token()
    assert named != bare
    d._nicknames_shown["lead-2"] = "Delta"
    renamed = await token()
    assert renamed not in (bare, named)
    d._chief_state()["coordinating"].clear()
    assert await token() == bare


# --- reading only -------------------------------------------------------------


def test_composing_changes_no_record(daemon, monkeypatch, tmp_path):
    d, store = daemon
    _tabs(d, monkeypatch, TWO_FACES)
    live = _card(store, tmp_path)
    old = _card(store, tmp_path, "Card two")
    _follow(d, live)
    _follow(d, old, at=time.time() - chief.COORDINATE_TTL_SECONDS - 60)
    before = json.dumps(d._chief_state()["coordinating"], sort_keys=True)
    assert d._compose_card_leads() == {live["id"]: "Bravo"}
    assert json.dumps(d._chief_state()["coordinating"],
                      sort_keys=True) == before


@pytest.mark.asyncio
async def test_the_work_card_names_the_lead_the_board_names(
        daemon, monkeypatch, tmp_path):
    d, store = daemon
    _tabs(d, monkeypatch, TWO_FACES)
    live = _card(store, tmp_path)
    old = _card(store, tmp_path, "Card two")
    _follow(d, live)
    _follow(d, old, at=time.time() - chief.COORDINATE_TTL_SECONDS - 60)
    await d._publish_board()
    facts = d._work_facts()
    assert not facts.get("unreadable")
    assert facts["coordinating"] == {live["id"]: {"label": "Bravo"}}


def test_no_records_means_the_pool_is_not_read(daemon, monkeypatch):
    d, _store = daemon
    calls = []
    monkeypatch.setattr(d, "_delegate_pool", lambda target: calls.append(target))
    d._chief_state()["coordinating"] = {}
    assert d._compose_card_leads() == {}
    assert calls == []


@pytest.mark.asyncio
async def test_a_pool_that_raises_still_gives_a_board(
        daemon, monkeypatch, tmp_path):
    d, store = daemon
    _tabs(d, monkeypatch, TWO_FACES)
    card = _card(store, tmp_path)
    _follow(d, card)

    def boom(target):
        raise RuntimeError("no pool")

    monkeypatch.setattr(d, "_delegate_pool", boom)
    cards = await _published(d)
    assert "lead_label" not in cards[card["id"]]


# --- when the board is published ----------------------------------------------


class _Observer:
    def on_agents_change(self, snapshot):
        pass


def _full_pass_rig(d, monkeypatch):
    published = []
    real = d._publish_board

    async def publish():
        published.append(dict(d._compose_card_leads()))
        await real()

    monkeypatch.setattr(d, "_publish_board", publish)
    monkeypatch.setattr(d, "_reconcile_board", lambda snapshot: False)
    # The road reads main's log with git (`test_work_road.py`).
    monkeypatch.setattr(d, "_work_road_refresh", lambda: None)
    d._observers.append(_Observer())

    async def full():
        d._last_full_push_at = None
        d._last_agents_push = None
        await d._push_agents_snapshot()

    return published, full


@pytest.mark.asyncio
async def test_the_full_pass_publishes_once_after_a_change_and_not_without(
        daemon, monkeypatch, tmp_path):
    d, store = daemon
    # Named by the person's word for the tab: the full pass reassigns the
    # faces on the rows, so a stubbed face would not survive it.
    _tabs(d, monkeypatch, {}, custom={BRAVO_TAB: "Docs"})
    card = _card(store, tmp_path)
    published, full = _full_pass_rig(d, monkeypatch)
    await full()
    assert published == []
    _follow(d, card)
    await full()
    await full()
    assert published == [{card["id"]: "Docs"}]
    assert _cards(d)[card["id"]]["lead_label"] == "Docs"
    _tabs(d, monkeypatch, {}, custom={BRAVO_TAB: "Release"})
    await full()
    await full()
    assert published[1:] == [{card["id"]: "Release"}]
    d._chief_state()["coordinating"].clear()
    await full()
    await full()
    assert published[2:] == [{}]
    assert "lead_label" not in _cards(d)[card["id"]]


@pytest.mark.asyncio
async def test_the_pool_is_read_on_the_loops_thread_only(
        daemon, monkeypatch, tmp_path):
    d, store = daemon
    _tabs(d, monkeypatch, TWO_FACES)
    card = _card(store, tmp_path)
    _follow(d, card)
    threads = []
    real = d._delegate_pool

    def pool(target):
        threads.append(threading.get_ident())
        return real(target)

    monkeypatch.setattr(d, "_delegate_pool", pool)
    await d._publish_board()
    _published_list, full = _full_pass_rig(d, monkeypatch)
    d._card_leads = {}
    await full()
    assert threads
    assert set(threads) == {threading.get_ident()}


# --- the phone ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_nothing_private_goes_along_and_the_phone_gets_the_name(
        daemon, monkeypatch, tmp_path):
    d, store = daemon
    _tabs(d, monkeypatch, TWO_FACES)
    marks = ["MARK-SESSION", "MARK-BRIEF", "MARK-TERMINAL", "MARK-ASK"]
    monkeypatch.setattr(d, "_mission_extras",
                        lambda: [{"id": BRAVO_TAB, "handle": "MARK-TERMINAL"}])
    card = _card(store, tmp_path)
    _follow(d, card, session_id="MARK-SESSION", brief="MARK-BRIEF",
            terminal="MARK-TERMINAL", q_sig="MARK-ASK", d_sig="MARK-ASK",
            stop_sig="MARK-ASK")
    await d._publish_board()
    picture = api_mod.phone_picture(api_mod.ApiServer(d).state())
    for where in (d._board_state, picture):
        text = json.dumps(where, default=str)
        for mark in marks:
            assert mark not in text
    assert _cards(d)[card["id"]]["lead_label"] == "Bravo"
    shown = {c["id"]: c for c in picture["board"]["cards"]}
    assert shown[card["id"]]["lead_label"] == "Bravo"


@pytest.mark.asyncio
async def test_a_changed_name_moves_that_cards_digest_and_no_other(
        daemon, monkeypatch, tmp_path):
    d, store = daemon
    _tabs(d, monkeypatch, TWO_FACES)
    followed = _card(store, tmp_path)
    other = _card(store, tmp_path, "Card two")
    _follow(d, followed)
    await d._publish_board()
    before = api_mod._board_card_digests(d._board_state)
    d._nicknames_shown["lead-2"] = "Delta"
    await d._publish_board()
    after = api_mod._board_card_digests(d._board_state)
    assert after[followed["id"]] != before[followed["id"]]
    assert after[other["id"]] == before[other["id"]]
