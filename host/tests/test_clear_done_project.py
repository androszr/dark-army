"""Clearing finished cards for **one** project, end to end on a throwaway
board: the store, the daemon, the loopback API and both sealed doors.

Every board and every Live file here is under `tmp_path`; nothing reaches the
machine's own.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time

import pytest

from dark_army_daemon import (
    attachments, board, command_receipts, enrollment, live_cards, paths, relay)
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon


@pytest.fixture(autouse=True)
def _throwaway(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "LIVE_CARDS_PATH", tmp_path / "live-cards.json")
    monkeypatch.setattr(attachments, "ATTACHMENTS_DIR", tmp_path / "attachments")


@pytest.fixture
def roots(tmp_path, monkeypatch):
    """`alpha` and `other/alpha` share a folder name; `alpha/inner` is nested
    inside `alpha`."""
    base = os.path.realpath(str(tmp_path / "work"))
    made = {"alpha": os.path.join(base, "alpha"),
            "twin": os.path.join(base, "other", "alpha"),
            "inner": os.path.join(base, "alpha", "inner"),
            "beta": os.path.join(base, "beta")}
    for path in made.values():
        os.makedirs(path, exist_ok=True)
    monkeypatch.setattr(enrollment, "enrolled_roots",
                        lambda: set(made.values()))
    return made


@pytest.fixture
def rig(tmp_path, monkeypatch):
    daemon = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    daemon._board = store
    daemon.events = []
    monkeypatch.setattr(daemon, "track_event",
                        lambda e, p=None, **kw: daemon.events.append((e, p)))
    daemon.released = []
    monkeypatch.setattr(daemon, "_defer_worktree_release",
                        lambda card, gone: daemon.released.append(card["id"]))

    async def kick():
        return None
    monkeypatch.setattr(daemon, "_kick_worktree_releases", kick)
    try:
        yield daemon, store
    finally:
        store.close()
        daemon._board = None


def _card(store, root, title="t", column="done", **extra):
    card, detail = store.create({
        "title": title, "project": os.path.basename(root) or "none",
        "root": root, "column_name": column, **extra})
    assert card is not None, detail
    return card


def _set(store, card_id, **columns):
    for name, value in columns.items():
        store._conn.execute(f"UPDATE cards SET {name} = ? WHERE id = ?",
                            (value, card_id))
    store._conn.commit()


def _scope(daemon, root):
    daemon._refresh_board_state()
    for scope in daemon._board_state["done_scopes"]:
        if scope["root"] == root:
            return scope
    return None


def _ids(store):
    return {c["id"] for c in store.cards(["done"])}


def _clear(daemon, root, scope):
    return asyncio.run(daemon.clear_done_cards(
        scope["count"], scope["token"], root=root))


def _record_live(cards, root=""):
    state, _ = live_cards.mark(
        live_cards.empty(),
        [dict(c, root=root or c.get("root", "")) for c in cards], time.time())
    paths.atomic_write_json(paths.LIVE_CARDS_PATH, state)


# --- the store -------------------------------------------------------------


def test_done_members_names_each_done_card_and_its_root(rig, roots):
    _d, store = rig
    a = _card(store, roots["alpha"])
    _card(store, roots["beta"], column="backlog")
    assert store.done_members() == [(a["id"], roots["alpha"])]


def test_project_token_never_equals_the_store_wide_token(rig, roots):
    """A board where one project owns every card: same ids, different token."""
    _d, store = rig
    a = _card(store, roots["alpha"])
    count, store_token = store.done_scope()
    project_token = BoardStore._done_project_token(roots["alpha"], [a["id"]])
    assert count == 1 and project_token != store_token
    assert len(project_token) == 64


# --- the daemon: what stays ------------------------------------------------


def test_other_projects_untouched(rig, roots, monkeypatch):
    daemon, store = rig
    kept, gone = [], []
    for key in ("alpha", "twin", "inner", "beta"):
        card = _card(store, roots[key], title=key)
        store.add_message(card["id"], "person", f"about {key}", kind="note")
        store._conn.execute(
            "INSERT INTO card_runs (card_id, run_at) VALUES (?, ?)",
            (card["id"], 1.0))
        store._conn.execute(
            "INSERT INTO card_line_notes (card_id, path, side, line, tip,"
            " text, created_at) VALUES (?,?,?,?,?,?,?)",
            (card["id"], "p", "new", 1, "s", "n", 1.0))
        store._conn.commit()
        folder = f"{key}-folder-0001"
        (attachments.ATTACHMENTS_DIR / folder).mkdir(parents=True)
        (attachments.ATTACHMENTS_DIR / folder / "f.txt").write_text("x")
        _set(store, card["id"], attachments=f"{folder}/f.txt",
             worktree_path=os.path.join(roots[key], ".worktrees", "card-x"))
        (gone if key == "alpha" else kept).append((key, card["id"]))

    ok, deleted, detail = _clear(daemon, roots["alpha"],
                                 _scope(daemon, roots["alpha"]))

    assert ok, detail
    assert deleted == 1
    assert store.get(gone[0][1]) is None
    assert daemon.released == [gone[0][1]]
    assert not (attachments.ATTACHMENTS_DIR / "alpha-folder-0001").exists()
    for key, cid in kept:
        assert store.get(cid) is not None
        assert [m["text"] for m in store.messages(cid)] == [f"about {key}"]
        assert store._conn.execute(
            "SELECT COUNT(*) FROM card_line_notes WHERE card_id = ?",
            (cid,)).fetchone()[0] == 1
        assert store._conn.execute(
            "SELECT COUNT(*) FROM card_runs WHERE card_id = ?",
            (cid,)).fetchone()[0] == 1
        assert (attachments.ATTACHMENTS_DIR / f"{key}-folder-0001").is_dir()


def test_other_projects_untouched_for_the_nested_project(rig, roots):
    daemon, store = rig
    outer = _card(store, roots["alpha"])
    inner = _card(store, roots["inner"])
    ok, deleted, _ = _clear(daemon, roots["inner"],
                            _scope(daemon, roots["inner"]))
    assert ok and deleted == 1
    assert _ids(store) == {outer["id"]}
    assert store.get(inner["id"]) is None


def test_two_projects_with_one_name_stay_apart(rig, roots):
    daemon, store = rig
    _card(store, roots["alpha"])
    _card(store, roots["twin"])
    _card(store, roots["twin"])
    daemon._refresh_board_state()
    scopes = {s["root"]: s for s in daemon._board_state["done_scopes"]}
    assert scopes[roots["alpha"]]["count"] == 1
    assert scopes[roots["twin"]]["count"] == 2
    assert scopes[roots["alpha"]]["project"] == "alpha"
    assert scopes[roots["twin"]]["project"] == "alpha"


def test_a_card_folder_root_counts_for_its_project(rig, roots):
    daemon, store = rig
    card = _card(store, roots["alpha"])
    _set(store, card["id"], root=os.path.join(
        roots["alpha"], ".worktrees", "card-12345678"))
    ok, deleted, _ = _clear(daemon, roots["alpha"],
                            _scope(daemon, roots["alpha"]))
    assert ok and deleted == 1


def test_scope_counts_live_and_retired(rig, roots):
    daemon, store = rig
    shown = _card(store, roots["alpha"])
    retired = _card(store, roots["alpha"])
    _card(store, roots["alpha"])
    state, _ = live_cards.mark(live_cards.empty(), [shown], time.time())
    state, _ = live_cards.mark(state, [retired], time.time() - 30 * 86400)
    paths.atomic_write_json(paths.LIVE_CARDS_PATH, state)
    scope = _scope(daemon, roots["alpha"])
    assert (scope["count"], scope["live"], scope["retired"]) == (3, 1, 1)


# --- refusals: nothing is deleted ------------------------------------------


def test_stale_count_refuses(rig, roots):
    daemon, store = rig
    _card(store, roots["alpha"])
    scope = _scope(daemon, roots["alpha"])
    _card(store, roots["alpha"])
    before = _ids(store)
    ok, deleted, detail = _clear(daemon, roots["alpha"], scope)
    assert not ok and deleted == 0 and "changed" in detail
    assert _ids(store) == before


def test_equal_count_swap_refuses(rig, roots):
    daemon, store = rig
    first = _card(store, roots["alpha"])
    second = _card(store, roots["alpha"], column="backlog")
    scope = _scope(daemon, roots["alpha"])
    store.move(first["id"], "backlog")
    store.move(second["id"], "done")
    before = _ids(store)
    ok, deleted, _ = _clear(daemon, roots["alpha"], scope)
    assert not ok and deleted == 0
    assert _ids(store) == before


def test_store_wide_token_with_a_root_refuses(rig, roots):
    daemon, store = rig
    _card(store, roots["alpha"])
    count, token = store.done_scope()
    ok, deleted, _ = asyncio.run(daemon.clear_done_cards(
        count, token, root=roots["alpha"]))
    assert not ok and deleted == 0
    assert len(_ids(store)) == 1


def test_project_token_without_a_root_refuses(rig, roots):
    """Even where one project owns every card."""
    daemon, store = rig
    _card(store, roots["alpha"])
    scope = _scope(daemon, roots["alpha"])
    ok, deleted, _ = asyncio.run(daemon.clear_done_cards(
        scope["count"], scope["token"]))
    assert not ok and deleted == 0
    assert len(_ids(store)) == 1


def test_live_run_in_the_project_refuses(rig, roots):
    daemon, store = rig
    running = _card(store, roots["alpha"])
    _card(store, roots["alpha"])
    _set(store, running["id"], link_state="live")
    ok, deleted, detail = _clear(daemon, roots["alpha"],
                                 _scope(daemon, roots["alpha"]))
    assert not ok and deleted == 0
    assert detail == board.live_run_clear_refusal(1)
    assert len(_ids(store)) == 2


def test_live_run_in_another_project_does_not_block(rig, roots):
    daemon, store = rig
    _card(store, roots["alpha"])
    other = _card(store, roots["beta"])
    _set(store, other["id"], refine_state="live")
    ok, deleted, detail = _clear(daemon, roots["alpha"],
                                 _scope(daemon, roots["alpha"]))
    assert ok, detail
    assert deleted == 1
    assert _ids(store) == {other["id"]}


@pytest.mark.parametrize("name", ["unknown", "subfolder", "worktree",
                                  "blank", "unenrolled"])
def test_a_root_that_is_not_an_enrolled_project_is_refused(rig, roots, name,
                                                           tmp_path):
    daemon, store = rig
    _card(store, roots["alpha"])
    scope = _scope(daemon, roots["alpha"])
    wanted = {
        "unknown": str(tmp_path / "nowhere"),
        "subfolder": os.path.join(roots["beta"], "src"),
        "worktree": os.path.join(roots["alpha"], ".worktrees", "card-1"),
        "blank": "",
        "unenrolled": os.path.dirname(roots["alpha"]),
    }[name]
    ok, deleted, detail = asyncio.run(daemon.clear_done_cards(
        scope["count"], scope["token"], root=wanted))
    assert not ok and deleted == 0 and detail
    assert len(_ids(store)) == 1


def test_a_card_with_no_root_is_only_in_the_every_project_set(rig, roots):
    daemon, store = rig
    loose = _card(store, "")
    _card(store, roots["alpha"])
    daemon._refresh_board_state()
    assert [s["count"] for s in daemon._board_state["done_scopes"]] == [1]
    ok, _, _ = _clear(daemon, roots["alpha"], _scope(daemon, roots["alpha"]))
    assert ok
    assert _ids(store) == {loose["id"]}
    ok, deleted, _ = asyncio.run(daemon.clear_done_cards(*store.done_scope()))
    assert ok and deleted == 1


def test_clearing_done_changes_no_live_record(rig, roots):
    daemon, store = rig
    card = _card(store, roots["alpha"])
    _record_live([card])
    before = paths.LIVE_CARDS_PATH.read_bytes()
    ok, _, _ = _clear(daemon, roots["alpha"], _scope(daemon, roots["alpha"]))
    assert ok
    assert paths.LIVE_CARDS_PATH.read_bytes() == before


def test_the_board_publishes_scopes_and_the_marker_on_every_shape(
        rig, roots, monkeypatch):
    daemon, store = rig
    _card(store, roots["alpha"])
    state = daemon._build_board_state()
    assert state["clear_done_project_writable"] is True
    assert state["done_scopes"][0]["root"] == roots["alpha"]
    daemon._board = None
    shut = daemon._build_board_state()
    assert shut["done_scopes"] == [] and shut["clear_done_project_writable"]
    daemon._board = store
    monkeypatch.setattr(store, "cards", lambda *a, **k: (_ for _ in ()).throw(
        RuntimeError))
    daemon._board_state = {}
    assert daemon._build_board_state()["done_scopes"] == []


def test_analytics_names_no_project(rig, roots):
    daemon, store = rig
    card = _card(store, roots["alpha"])
    _record_live([card])
    _clear(daemon, roots["alpha"], _scope(daemon, roots["alpha"]))
    asyncio.run(daemon.clear_done_cards(*store.done_scope()))
    done = [p for e, p in daemon.events if e == "done_cards_cleared"]
    assert done[0] == {"scope": "project", "outcome": "done", "count": 1,
                       "shown_live": 1}
    assert done[1]["scope"] == "all"
    assert all("root" not in p and "project" not in p.values() for p in done[1:])


# --- the API: loopback and both sealed doors -------------------------------


def _server(daemon):
    srv = object.__new__(ApiServer)
    srv._daemon = daemon
    srv._receipts = command_receipts.CommandReceipts()
    return srv


def _call(door, srv, action, payload, monkeypatch):
    if door == "loopback":
        if action == "live_clear":
            return asyncio.run(srv._review_run(action, payload))
        return asyncio.run(srv._board_action(action, payload))
    away = door == "away"
    monkeypatch.setattr(relay, "lease_valid", lambda _d: True)
    return asyncio.run(srv._sealed_run(
        "action", {"action": action, **payload}, "device",
        actions=ApiServer.REMOTE_ACTIONS if away else ApiServer.LAN_ACTIONS,
        check_lease=away, record=False))


DOORS = ("loopback", "home", "away")


@pytest.mark.parametrize("door", DOORS)
def test_root_absent_is_every_project_at_each_door(rig, roots, door,
                                                   monkeypatch):
    daemon, store = rig
    _card(store, roots["alpha"])
    _card(store, roots["beta"])
    count, token = store.done_scope()
    status, _, body = _call(door, _server(daemon), "board_clear_done",
                            {"expected_count": str(count),
                             "expected_done_token": token}, monkeypatch)
    assert status == 200, body
    assert _ids(store) == set()


@pytest.mark.parametrize("door", DOORS)
def test_a_named_root_clears_that_project_at_each_door(rig, roots, door,
                                                       monkeypatch):
    daemon, store = rig
    _card(store, roots["alpha"])
    other = _card(store, roots["beta"])
    scope = _scope(daemon, roots["alpha"])
    status, _, body = _call(door, _server(daemon), "board_clear_done",
                            {"expected_count": scope["count"],
                             "expected_done_token": scope["token"],
                             "root": roots["alpha"]}, monkeypatch)
    assert status == 200, body
    assert _ids(store) == {other["id"]}


@pytest.mark.parametrize("door", DOORS)
@pytest.mark.parametrize("bad", [None, "", "   ", 7, ["x"], "x" * 1025])
def test_a_malformed_root_is_400_not_every_project(rig, roots, door, bad,
                                                   monkeypatch):
    daemon, store = rig
    _card(store, roots["alpha"])
    count, token = store.done_scope()
    status, _, _ = _call(door, _server(daemon), "board_clear_done",
                         {"expected_count": count,
                          "expected_done_token": token, "root": bad},
                         monkeypatch)
    assert status == 400
    assert len(_ids(store)) == 1


@pytest.mark.parametrize("bad", [None, "", 7, ["x"], "x" * 1025])
def test_a_malformed_live_root_is_400(rig, roots, bad, monkeypatch):
    daemon, store = rig
    card = _card(store, roots["alpha"])
    _record_live([card])
    before = paths.LIVE_CARDS_PATH.read_bytes()
    status, _, _ = _call("loopback", _server(daemon), "live_clear",
                         {"root": bad}, monkeypatch)
    assert status == 400
    assert paths.LIVE_CARDS_PATH.read_bytes() == before


@pytest.mark.parametrize("door", ("home", "away"))
def test_live_clear_stays_refused_on_the_phone_doors(rig, roots, door,
                                                     monkeypatch):
    daemon, store = rig
    card = _card(store, roots["alpha"])
    _record_live([card])
    before = paths.LIVE_CARDS_PATH.read_bytes()
    status, _, _ = _call(door, _server(daemon), "live_clear",
                         {"root": roots["alpha"]}, monkeypatch)
    assert status == 404
    assert paths.LIVE_CARDS_PATH.read_bytes() == before


def test_live_clear_for_one_project_at_loopback(rig, roots, monkeypatch):
    daemon, store = rig
    a = _card(store, roots["alpha"])
    b = _card(store, roots["beta"])
    _record_live([a, b])
    status, _, body = _call("loopback", _server(daemon), "live_clear",
                            {"root": roots["alpha"]}, monkeypatch)
    assert status == 200, body
    assert json.loads(body)["detail"] == \
        "Hid 1 from Live for alpha. No card was deleted."
    state = live_cards.load(paths.LIVE_CARDS_PATH)
    assert state["cards"][a["id"]]["cleared"]
    assert not state["cards"][b["id"]]["cleared"]
    assert _ids(store) == {a["id"], b["id"]}
    assert ("live_cards_hidden",
            {"scope": "project", "outcome": "done", "count": 1}) \
        in daemon.events


# --- the every-project "shown under Live" number ---------------------------


def test_done_live_counts_cards_in_no_project_scope(rig, roots, tmp_path):
    """A card with no folder or an unenrolled one is cleared by the
    every-project clear, so it is in that clear's Live number."""
    daemon, store = rig
    scoped = _card(store, roots["alpha"])
    loose = _card(store, "")
    stray = _card(store, str(tmp_path / "gone"))
    other = _card(store, roots["beta"], column="backlog")
    _record_live([scoped, loose, stray, other])
    daemon._refresh_board_state()
    state = daemon._board_state
    assert state["done_live"] == 3
    assert sum(s["live"] for s in state["done_scopes"]) == 1


def test_done_live_is_unknown_not_zero_when_unread(rig, roots, monkeypatch):
    daemon, store = rig
    _card(store, roots["alpha"])
    monkeypatch.setattr(store, "done_members", _boom)
    state = daemon._build_board_state()
    assert state["done_scopes"] == [] and state["done_live"] is None
    daemon._board = None
    assert daemon._build_board_state()["done_live"] is None


def _boom(*_a, **_k):
    raise RuntimeError("no read")


# --- a root no filesystem takes --------------------------------------------


@pytest.mark.parametrize("bad", ["/tmp/a\x00b", "/tmp/\ud800"])
def test_an_unreadable_root_is_not_an_enrolled_project(rig, roots, bad):
    daemon, store = rig
    card = _card(store, roots["alpha"])
    _record_live([card])
    ok, deleted, detail = asyncio.run(daemon.clear_done_cards(
        *store.done_scope(), root=bad))
    assert not ok and deleted == 0 and "not an enrolled project" in detail
    ok, detail = asyncio.run(daemon.clear_live(root=bad))
    assert not ok and "not an enrolled project" in detail
    assert len(_ids(store)) == 1


# --- Lead Agents, nothing stubbed between the hand-off and the board --------


def _on_handoff(daemon, monkeypatch):
    monkeypatch.setattr(daemon, "_is_chief_session", lambda sid: False)
    monkeypatch.setattr(daemon, "mission_snapshot", lambda: {
        "session_id": "lead-main", "alive": True, "tabs": []})
    monkeypatch.setattr(daemon, "_log_event", lambda kind, **kw: None)
    daemon._chief_state()["delegations"]["lead-main"] = {"target": "mission"}


def _ask(daemon, action, **args):
    return asyncio.run(daemon.handoff_action("lead-main", action, {
        "persons_word": "clear done for alpha", **args}))


def test_delete_done_for_real_refusal_then_pair_then_delete(rig, roots,
                                                            monkeypatch):
    daemon, store = rig
    _on_handoff(daemon, monkeypatch)
    mine = _card(store, roots["alpha"])
    theirs = _card(store, roots["twin"])
    ok, detail, _ = _ask(daemon, "delete_done", root=roots["alpha"])
    assert not ok and roots["alpha"] in detail
    assert _ids(store) == {mine["id"], theirs["id"]}
    count = int(re.search(r"expected_count (\d+)", detail).group(1))
    token = re.search(r"expected_token ([0-9a-f]{64})", detail).group(1)
    ok, detail, _ = _ask(daemon, "delete_done", root=roots["alpha"],
                         expected_count=count, expected_token=token)
    assert ok, detail
    assert _ids(store) == {theirs["id"]}


def test_a_failed_read_is_not_an_empty_project(rig, roots, monkeypatch):
    daemon, store = rig
    _on_handoff(daemon, monkeypatch)
    _card(store, roots["alpha"])
    monkeypatch.setattr(store, "done_members", _boom)
    ok, detail, _ = _ask(daemon, "delete_done", root=roots["alpha"])
    assert not ok
    assert detail == "Dark Army could not read Done; nothing was cleared"


@pytest.mark.parametrize("action", ["delete_done", "hide_live"])
def test_a_handoff_with_an_unreadable_root_is_refused(rig, roots, monkeypatch,
                                                      action):
    daemon, store = rig
    _on_handoff(daemon, monkeypatch)
    _card(store, roots["alpha"])
    ok, detail, _ = _ask(daemon, action, root="/tmp/a\x00b")
    assert not ok and detail == "that folder is not an enrolled project"
