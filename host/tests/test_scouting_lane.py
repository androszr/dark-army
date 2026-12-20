# host/tests/test_scouting_lane.py
"""The scouting lane (`docs/scouting.md`, *The scouting lane*): a scout card
never waits for a free agent's place, holds none and never stands in a code
card's line. Only usage limits hold it."""

import time

import pytest

from dark_army_daemon import board_queue, dispatch, launch_accounts, scouting
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon, _scout_queue_reason


# --- pure ------------------------------------------------------------------


def test_a_running_scout_holds_no_place_but_still_runs():
    scout = {"id": "s", "project": "bob", "kind": "scout",
             "link_state": "live", "column_name": "in_progress",
             "session_id": "x"}
    assert board_queue.is_scout(scout)
    assert board_queue.holds(scout) is False
    assert board_queue.run_active(scout) is True
    assert board_queue.claims([scout], "bob") == []
    assert not board_queue.is_scout({**scout, "kind": ""})


def test_every_choice_near_limit():
    now = 1000.0
    hot = {"five_hour_pct": 95.0, "five_hour_resets_at": now + 600}
    cool = {"five_hour_pct": 10.0, "five_hour_resets_at": now + 600}
    reset = {"five_hour_pct": 99.0, "five_hour_resets_at": now - 1}
    near = launch_accounts.every_choice_near_limit
    kw = dict(ceiling=90.0, seven_day_ceiling=97.0, now=now)
    # Switch off: Main alone.
    assert near([], {"main": hot}, choice="main", **kw) is True
    assert near([], {"main": cool}, choice="main", **kw) is False
    # No reading never holds; a reset window is no limit.
    assert near([], {}, choice="main", **kw) is False
    assert near([], {"main": reset}, choice="main", **kw) is False
    # Automatic: held only when every ready account is hot.
    other = [{"id": "abcd", "ready": True}]
    assert near(other, {"main": hot, "abcd": cool}, choice="auto",
                **kw) is False
    assert near(other, {"main": hot, "abcd": hot}, choice="auto",
                **kw) is True
    # An account that is not ready is not walked.
    unready = [{"id": "abcd", "ready": False}]
    assert near(unready, {"main": hot, "abcd": cool}, choice="auto",
                **kw) is True
    # Pinned: judged alone.
    assert near(other, {"main": hot, "abcd": cool}, choice="abcd",
                **kw) is False


def test_the_scout_sentence_names_usage_or_nothing():
    assert _scout_queue_reason(True, True) == (
        "Queued — Dark Army will start it when usage is back under the limit")
    assert _scout_queue_reason(False, True) == (
        "Queued — Dark Army will start it shortly")
    assert "agents" not in _scout_queue_reason(False, False)


# --- the daemon ------------------------------------------------------------


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    root = tmp_path / "proj"
    root.mkdir()
    try:
        yield d, store, root
    finally:
        store.close()


def _stub_spawn(d, monkeypatch, opened, root):
    monkeypatch.setattr(d, "_known_project_roots", lambda: {str(root)})
    monkeypatch.setattr(dispatch, "resolve_executable",
                        lambda tool: "/bin/claude")

    async def accept(root, argv, name, **_kw):
        opened.append(name)
        return True, "bob", None

    monkeypatch.setattr(dispatch, "spawn_local", accept)


def _running_code_card(d, store, root):
    card, detail = store.create({
        "title": "running", "project": "bob", "prompt": "go",
        "tool": "claude", "column_name": "in_progress", "root": str(root)})
    assert card is not None, detail
    store.update(card["id"], {"link_state": "live", "session_id": "s1"})
    d._session_states["s1"] = {"state": "working",
                               "last_event": time.time()}
    return card


def _scout(store, root, url="https://example.com/a"):
    fields = dict(scouting.page_card_fields(url, "2026-12-20"),
                  root=str(root), project="bob", tool="claude")
    card, detail = store.create(fields)
    assert card is not None, detail
    assert card["kind"] == "scout"
    return card


@pytest.mark.asyncio
async def test_a_scout_starts_in_a_full_project(daemon, monkeypatch):
    d, store, root = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, opened, root)
    _running_code_card(d, store, root)
    scout = _scout(store, root)
    monkeypatch.setattr(d, "_scout_usage_holds", lambda card=None: False)

    ok, detail = await d.dispatch_card(scout["id"])
    assert ok, detail
    assert opened, "a scout must not wait for an agent's place"


@pytest.mark.asyncio
async def test_a_scout_waits_only_on_usage_and_the_drain_takes_it_first(
        daemon, monkeypatch):
    d, store, root = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, opened, root)
    _running_code_card(d, store, root)
    held = {"on": True}
    monkeypatch.setattr(d, "_scout_usage_holds",
                        lambda card=None: held["on"])
    # A code card already queued ahead of the scout.
    code, _ = store.create({"title": "code", "project": "bob", "prompt": "go",
                            "tool": "claude", "column_name": "backlog",
                            "root": str(root)})
    store.update(code["id"], {"queue_state": "queued",
                              "queued_at": time.time() - 60})
    scout = _scout(store, root)

    ok, detail = await d.dispatch_card(scout["id"])
    assert not ok
    assert detail == ("Queued — Dark Army will start it when usage is back "
                      "under the limit")
    assert opened == []
    assert store.get(scout["id"])["queue_state"] == "queued"

    # Usage back: the drain picks the scout, ahead of the code card that
    # waits for the busy project's one place.
    held["on"] = False
    d.board_dispatch_enabled = True
    d.board_autostart_enabled = True
    picks = d._queue_decision(store.cards())
    assert picks == [scout["id"]]


def test_a_queued_scout_is_not_ahead_of_a_code_card(daemon, monkeypatch):
    d, store, root = daemon
    scout = _scout(store, root)
    store.update(scout["id"], {"queue_state": "queued",
                               "queued_at": time.time() - 60})
    code, _ = store.create({"title": "code", "project": "bob", "prompt": "go",
                            "tool": "claude", "column_name": "backlog",
                            "root": str(root)})
    assert d._slot_refusal(code, store.cards(), active=set(),
                           running_ids=set()) is False
