# host/tests/test_card_source.py
"""Who added a card: derived from `author` and the v40 `filed_by` column.

The four sources are `owner` (an API write, `author = 'user'`), `workflow`
(an agent filed it through the channel, `author` is a session id) and
`analytics` (the daily review, `filed_by = 'analytics'`, which wins over a
session author) and `papercut` (`filed_by = 'papercut'`, likewise). `filed_by` and `finding_key` are written by `create` alone:
`update`, the API's field filter and the channel's `add_card` cannot set them
(`docs/card-sources.md`).
"""
import pytest

from dark_army_daemon import board as board_mod
from dark_army_daemon import card_source
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon


@pytest.mark.parametrize("card, expected", [
    ({"author": "user"}, "owner"),
    ({"author": ""}, "owner"),
    ({}, "owner"),
    ({"author": "3f2a-session"}, "workflow"),
    ({"author": "3f2a-session", "filed_by": "analytics"}, "analytics"),
    ({"author": "user", "filed_by": "analytics"}, "analytics"),
    ({"author": "user", "filed_by": "something-else"}, "owner"),
    ({"author": "3f2a-session", "filed_by": "something-else"}, "workflow"),
    ({"author": "3f2a-session", "filed_by": "papercut"}, "papercut"),
    ({"author": "user", "filed_by": "papercut"}, "papercut"),
])
def test_source_of(card, expected):
    assert card_source.source_of(card) == expected


def test_finding_key_is_snake_case_kind_and_event():
    assert card_source.finding_key("improve", "board_viewed") == \
        "improve:board_viewed"
    assert card_source.finding_key("TRACK", "Setup_Checked") == \
        "track:setup_checked"
    assert card_source.finding_key("remove", "board_viewed") == ""
    assert card_source.finding_key("add", "has space") == ""
    assert card_source.finding_key("add", "x" * 65) == ""
    assert card_source.finding_key("add", "") == ""


@pytest.fixture
def store(tmp_path):
    s = BoardStore(tmp_path / "board.db")
    s.connect()
    try:
        yield s
    finally:
        s.close()


def test_create_stores_and_normalises_both_columns(store):
    card, _ = store.create({"title": "t", "project": "p", "tool": "claude",
                            "filed_by": "analytics",
                            "finding_key": "improve:board_viewed"})
    row = store.get(card["id"])
    assert row["filed_by"] == "analytics"
    assert row["finding_key"] == "improve:board_viewed"
    other, _ = store.create({"title": "u", "project": "p", "tool": "claude",
                             "filed_by": "bogus", "finding_key": "no spaces"})
    row = store.get(other["id"])
    assert row["filed_by"] == "" and row["finding_key"] == ""
    plain, _ = store.create({"title": "v", "project": "p", "tool": "claude"})
    assert store.get(plain["id"])["filed_by"] == ""


def test_neither_column_is_writable_after_create(store):
    assert "filed_by" not in BoardStore._WRITABLE
    assert "finding_key" not in BoardStore._WRITABLE
    assert "filed_by" not in board_mod.REVISED_COLUMNS
    card, _ = store.create({"title": "t", "project": "p", "tool": "claude"})
    updated, detail = store.update(card["id"], {"filed_by": "analytics"})
    assert updated is None and "writable" in detail
    assert store.get(card["id"])["filed_by"] == ""


def test_the_api_field_filter_names_neither_column():
    for name in ("filed_by", "finding_key"):
        assert name not in ApiServer._BOARD_FIELDS


@pytest.mark.asyncio
async def test_add_card_through_the_channel_cannot_set_them(tmp_path, monkeypatch):
    d = BobDaemon(headless=True)
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store

    async def fresh(port):
        return "some-session"

    monkeypatch.setattr(d, "_board_request_session_fresh", fresh)
    monkeypatch.setattr(d, "_board_author_guard", lambda port: (lambda: True))
    try:
        reply = await d._handle_board_card_request({
            "type": "board_card_request", "port": 5, "title": "a note",
            "filed_by": "analytics", "finding_key": "add:board_viewed"})
        assert reply["ok"], reply
        row = store.get(reply["card_id"])
        assert row["filed_by"] == "" and row["finding_key"] == ""
        assert card_source.source_of(row) == "workflow"
    finally:
        store.close()


def test_the_snapshot_carries_source_and_the_version_marker(tmp_path):
    d = BobDaemon(headless=True)
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    try:
        mine, _ = store.create({"title": "mine", "project": "p",
                                "tool": "claude"})
        agent, _ = store.create({"title": "agent", "project": "p",
                                 "tool": "claude", "author": "sess-1"})
        review, _ = store.create({"title": "review", "project": "p",
                                  "tool": "claude", "author": "sess-1",
                                  "filed_by": "analytics",
                                  "finding_key": "add:board_viewed"})
        state = d._build_board_state()
        by_id = {c["id"]: c for c in state["cards"]}
        assert by_id[mine["id"]]["source"] == "owner"
        assert by_id[agent["id"]]["source"] == "workflow"
        assert by_id[review["id"]]["source"] == "analytics"
        assert d._pipeline_writable()["card_source_supported"] is True
    finally:
        store.close()


def test_a_v39_file_gains_both_columns_with_empty_defaults(tmp_path):
    import sqlite3
    path = tmp_path / "v39.db"
    store = BoardStore(path)
    store.connect()
    card, _ = store.create({"title": "old", "project": "p", "tool": "claude"})
    store._conn.execute("ALTER TABLE cards DROP COLUMN filed_by")
    store._conn.execute("ALTER TABLE cards DROP COLUMN finding_key")
    store._conn.execute(
        "UPDATE schema_meta SET value = '39' WHERE key = 'version'")
    store._conn.commit()
    store.close()
    again = BoardStore(path)
    again.connect()
    try:
        names = {r[1] for r in again._conn.execute("PRAGMA table_info(cards)")}
        assert {"filed_by", "finding_key"} <= names
        row = again.get(card["id"])
        assert row["filed_by"] == "" and row["finding_key"] == ""
    finally:
        again.close()


def test_papercut_filed_by_and_finding_key_are_admitted():
    assert card_source.clean_filed_by("papercut") == "papercut"
    assert card_source.clean_filed_by("other") == ""
    assert card_source.clean_finding_key("papercut:skill:buildidea") \
        == "papercut:skill:buildidea"
    assert card_source.clean_finding_key("papercut:nope:x") == ""
    assert card_source.clean_finding_key("papercut:skill:Has Space") == ""
    assert card_source.source_of({"filed_by": "papercut", "author": "s1"}) \
        == "papercut"


@pytest.mark.asyncio
@pytest.mark.parametrize("title, expected", [
    ("Friction: x", [True]), ("friction: y", [True]), ("A plain note", [])])
async def test_a_friction_card_is_counted_with_its_pack_flag(
        tmp_path, monkeypatch, title, expected):
    from dark_army_menubar import pack_ledger
    d = BobDaemon(headless=True)
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    seen = []

    async def fresh(port):
        return "some-session"

    monkeypatch.setattr(d, "_board_request_session_fresh", fresh)
    monkeypatch.setattr(d, "_board_author_guard", lambda port: (lambda: True))
    monkeypatch.setattr(d, "track_event",
                        lambda event, props=None, **kw: seen.append((event, props)))
    monkeypatch.setattr(pack_ledger, "entry", lambda root: {"root": root})
    try:
        reply = await d._handle_board_card_request({
            "type": "board_card_request", "port": 5, "title": title})
        assert reply["ok"], reply
        assert seen == [("card_friction_filed", {"pack": p}) for p in expected]
        if expected:
            monkeypatch.setattr(pack_ledger, "entry", lambda root: None)
            await d._handle_board_card_request({
                "type": "board_card_request", "port": 5, "title": "Friction: z"})
            assert seen[-1] == ("card_friction_filed", {"pack": False})
    finally:
        store.close()


@pytest.mark.asyncio
async def test_a_raising_analytics_sender_still_leaves_the_card_filed(
        tmp_path, monkeypatch):
    d = BobDaemon(headless=True)
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store

    async def fresh(port):
        return "some-session"

    def boom(*a, **k):
        raise RuntimeError("analytics down")

    monkeypatch.setattr(d, "_board_request_session_fresh", fresh)
    monkeypatch.setattr(d, "_board_author_guard", lambda port: (lambda: True))
    monkeypatch.setattr(d, "track_event", boom)
    try:
        reply = await d._handle_board_card_request({
            "type": "board_card_request", "port": 5, "title": "Friction: x"})
        assert reply["ok"], reply
        assert store.get(reply["card_id"])["title"] == "Friction: x"
    finally:
        store.close()


def test_the_dark_army_author_reads_workflow_and_is_one_definition():
    from dark_army_daemon import daemon_repo_economy
    assert card_source.source_of({"author": "dark-army"}) == "workflow"
    assert card_source.AUTHOR_DARK_ARMY == "dark-army"
    assert card_source.AUTHOR_DARK_ARMY_NAME == "Dark Army"
    assert daemon_repo_economy.CARD_AUTHOR == card_source.AUTHOR_DARK_ARMY
