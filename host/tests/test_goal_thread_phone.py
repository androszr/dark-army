# host/tests/test_goal_thread_phone.py
"""A goal's thread on the phone's card screen: the sealed `card` read carries
it when asked with `thread=1` (goal cards only), bounded by count and bytes,
and the phone draws it through a rule pinned byte-equal to the panel's.

D1-D9 are the daemon at the sealed-door seams; S1-S7 read the Swift source.
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest

from dark_army_daemon import api_server
from dark_army_daemon.api_server import (CARD_SYNC_MAX_BYTES,
                                         PHONE_THREAD_MAX_BYTES,
                                         PHONE_THREAD_POSTS, ApiServer)
from dark_army_daemon.board import BoardStore
from tests.swift_source import block, read, squashed

from tests.test_lan_access import (  # noqa: F401  (fixtures)
    _home_post, _pair_plain, ledger, machine, ports, server, token_path,
    _no_fleet_snapshot)

ROOT = Path(__file__).resolve().parents[2]
PANEL_RULE = ROOT / "panel/Sources/BobPanel/GoalThreadRule.swift"
PHONE_DETAIL = ROOT / "ios/BobPhone/CardDetailView.swift"
PANEL_CAST = ROOT / "panel/Sources/BobPanel/Cast.swift"
PHONE_CAST = ROOT / "ios/BobPhone/Cast.swift"
CLOSED_KEYS = {"id", "author", "author_name", "kind", "via", "text",
               "delivery", "created_at"}


def _store(daemon, tmp_path):
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    daemon._board = store
    return store


def _card(store, **kw):
    fields = {"title": "a card", "project": "bob", "root": "/tmp",
              "prompt": "go", "tool": "claude", "column_name": "in_progress"}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    return card


def _goal_with_posts(store, n=2, text="hello"):
    goal = _card(store, title="Goal: ship it", kind="goal")
    gid = goal["id"]
    store.add_message(gid, "sess-abc", text, "question", "terminal")
    for i in range(n):
        row, detail = store.add_message(
            gid, "sess-abc", f"{text} {i}", "post", "goal_thread",
            delivery="Woke Ada; told Bo")
        assert row is not None, detail
    return gid


async def _sealed(srv, lan_port, key, query, n=1):
    status, body = await _home_post(lan_port, key, "card", {"query": query}, n)
    assert status == 200
    return json.loads(body)


@pytest.mark.asyncio
async def test_the_sealed_read_carries_the_goal_posts_the_mac_shows(
        server, tmp_path):
    srv, daemon, (_lp, lan_port) = server
    daemon.lan_access_enabled = True
    await srv.start_lan()
    store = _store(daemon, tmp_path)
    try:
        gid = _goal_with_posts(store)
        store.add_message(gid, "user", "go on", "post", "goal_thread")
        paired = await _pair_plain(lan_port)
        answer = await _sealed(srv, lan_port, paired["key"],
                               f"card={gid}&thread=1")
        thread = answer["thread"]
        assert thread["available"] is True
        posts = thread["posts"]
        assert len(posts) == 3
        assert posts[0]["author"] == "agent"
        assert posts[0]["author_name"] == daemon._identities.peek("sess-abc")
        assert posts[0]["delivery"] == "Woke Ada; told Bo"
        assert posts[0]["text"] == "hello 0"
        assert posts[-1]["author"] == "user"
        assert posts[-1]["author_name"] == ""
        # The same rows the Mac's loopback read serves.
        loop = srv._card_collect(gid, with_plan=False)
        mac = [m for m in loop["cards"][0]["messages"]
               if m["via"] == "goal_thread"]
        assert [(p["text"], p["delivery"], p["id"]) for p in posts] == \
            [(m["text"], m["delivery"], m["id"]) for m in mac]
        assert [p["author_name"] for p in posts[:2]] == \
            [m["author_name"] for m in mac[:2]]
    finally:
        store.close()
        daemon._board = None


@pytest.mark.asyncio
async def test_the_same_read_away_gives_the_same_thread(server, tmp_path):
    srv, daemon, (_lp, lan_port) = server
    daemon.lan_access_enabled = True
    daemon.remote_access_enabled = True
    await srv.start_lan()
    store = _store(daemon, tmp_path)
    try:
        gid = _goal_with_posts(store)
        paired = await _pair_plain(lan_port)
        home = await _sealed(srv, lan_port, paired["key"],
                             f"card={gid}&thread=1")
        status, _c, out = await srv._remote_run(
            "card", {"query": f"card={gid}&thread=1"}, paired["device_id"])
        assert status == 200
        assert json.loads(out)["thread"] == home["thread"]
    finally:
        store.close()
        daemon._board = None


@pytest.mark.asyncio
async def test_only_goal_thread_rows_ride_and_a_note_rides_as_a_note(
        server, tmp_path):
    srv, daemon, _p = server
    store = _store(daemon, tmp_path)
    try:
        gid = _goal_with_posts(store, n=1)
        store.add_message(gid, "sess-abc", "yes", "answer", "session")
        store.add_message(gid, "bob", "held a wake", "note", "goal_thread")
        out = srv._card_collect(gid, with_plan=True, with_thread=True)
        posts = out["thread"]["posts"]
        assert [p["kind"] for p in posts] == ["post", "note"]
        assert all(p["via"] == "goal_thread" for p in posts)
        assert posts[1]["author"] == "bob"
    finally:
        store.close()
        daemon._board = None


@pytest.mark.asyncio
async def test_the_thread_is_bounded_by_count_and_bytes(server, tmp_path):
    srv, daemon, _p = server
    store = _store(daemon, tmp_path)
    try:
        goal = _card(store, title="Goal: long", kind="goal")
        gid = goal["id"]
        for i in range(200):
            row, detail = store.add_message(
                gid, "sess-abc", ("漢" * 3990) + f"{i:06d}", "post",
                "goal_thread")
            assert row is not None, detail
        thread = srv._card_collect(
            gid, with_plan=True, with_thread=True)["thread"]
        assert len(thread["posts"]) <= PHONE_THREAD_POSTS
        assert len(json.dumps(thread)) <= PHONE_THREAD_MAX_BYTES + 200
        newest = store.messages(gid)[-1]
        assert thread["posts"][-1]["id"] == newest["id"]
        assert thread["total"] == 200
        assert thread["more"] is True
        small = _goal_with_posts(store, n=3)
        t2 = srv._card_collect(small, with_plan=True, with_thread=True)["thread"]
        assert t2["more"] is False and t2["total"] == 3
    finally:
        store.close()
        daemon._board = None


@pytest.mark.asyncio
async def test_a_non_goal_or_an_unasked_read_and_the_sweep_carry_no_thread(
        server, tmp_path):
    srv, daemon, _p = server
    store = _store(daemon, tmp_path)
    try:
        plain = _card(store, title="plain")
        store.add_message(plain["id"], "sess-abc", "x", "post", "goal_thread")
        gid = _goal_with_posts(store)
        assert "thread" not in srv._card_collect(
            plain["id"], with_plan=True, with_thread=True)
        assert "thread" not in srv._card_collect(gid, with_plan=True)
        page = srv._cards_sync_page([gid], {}, CARD_SYNC_MAX_BYTES)
        assert "thread" not in json.dumps(page)
        assert "messages" not in page["cards"][0]
        status, _c, body = await srv._card_report_for(f"card={gid}")
        assert status == 200 and "thread" not in json.loads(body)
        status, _c, body = await srv._card_report_for(f"card={gid}&thread=1")
        assert "thread" in json.loads(body)
    finally:
        store.close()
        daemon._board = None


@pytest.mark.asyncio
async def test_the_post_shape_is_closed_and_leaks_no_session_id(
        server, tmp_path):
    srv, daemon, _p = server
    store = _store(daemon, tmp_path)
    try:
        gid = _goal_with_posts(store)
        thread = srv._card_collect(
            gid, with_plan=True, with_thread=True)["thread"]
        for post in thread["posts"]:
            assert set(post) <= CLOSED_KEYS
            assert "sess-abc" not in json.dumps(post.get("author"))
        assert "sess-abc" not in json.dumps(thread)
        assert '"card_id"' not in json.dumps(thread)
    finally:
        store.close()
        daemon._board = None


@pytest.mark.asyncio
async def test_the_loopback_card_read_is_unchanged(server, tmp_path):
    srv, daemon, _p = server
    store = _store(daemon, tmp_path)
    try:
        gid = _goal_with_posts(store)
        out = srv._card_collect(gid, with_plan=False)
        card = out["cards"][0]
        assert [m["kind"] for m in card["messages"]] == \
            ["question", "post", "post"]
        assert card["messages"][0]["author_name"] == \
            daemon._identities.peek("sess-abc")
        assert "thread" not in out
    finally:
        store.close()
        daemon._board = None


@pytest.mark.asyncio
async def test_a_failing_thread_read_is_stated_and_the_card_still_answers(
        server, tmp_path, monkeypatch):
    srv, daemon, _p = server
    store = _store(daemon, tmp_path)
    try:
        gid = _goal_with_posts(store)

        def boom(self, store_, card_id):
            raise RuntimeError("no")
        monkeypatch.setattr(ApiServer, "_thread_rows", boom)
        status, _c, body = await srv._card_report_for(f"card={gid}&thread=1")
        assert status == 200
        out = json.loads(body)
        assert out["cards"][0]["id"] == gid
        assert out["thread"]["available"] is False
        assert out["thread"]["reason"] == "the goal's thread could not be read"
    finally:
        store.close()
        daemon._board = None


def test_one_shaping_of_the_rows():
    src = inspect.getsource(ApiServer._card_collect)
    assert src.count("self._thread_rows(") == 2
    assert "peek(" not in src
    assert "peek(" in inspect.getsource(ApiServer._thread_rows)
    assert callable(api_server._phone_thread)


# --- Swift source pins ------------------------------------------------------


def _rule(text):
    return squashed(block(text, "enum GoalThreadRule {"))


def test_the_phone_rule_is_written_exactly_as_the_panels():
    panel = read(PANEL_RULE)
    phone = read(PHONE_DETAIL)
    assert _rule(panel) == _rule(phone)
    assert "import SwiftUI" not in panel and "import AppKit" not in panel
    doctored = phone.replace('"posted"', '"wrote"')
    assert _rule(panel) != _rule(doctored)


def test_the_cast_nickname_rule_is_written_exactly_as_the_panels():
    start = "static func character(forNickname"
    panel = squashed(block(read(PANEL_CAST), start))
    phone = squashed(block(read(PHONE_CAST), start))
    assert panel == phone
    # Staff answer before the roster, or a name is hashed to a stranger.
    assert panel.index("leadFaces.contains(") < panel.index("names.first")
    assert panel != squashed(block(
        read(PHONE_CAST).replace("&*", "*"), start))


def test_the_card_screen_asks_for_the_thread_on_goal_cards_only():
    detail = squashed(read(PHONE_DETAIL))
    assert "client.fetchCard(id, thread: card.kind == \"goal\")" in detail
    for name in ("AgentDetailView.swift", "QuickDecisionsView.swift"):
        text = squashed(read(ROOT / "ios/BobPhone" / name))
        for chunk in text.split("fetchCard(")[1:]:
            assert "thread:" not in chunk.split(")")[0]
    assert read(ROOT / "ios/BobPhone/Client.swift").count('"&thread=1"') == 1


def test_the_models_decode_the_thread_tolerantly():
    models = read(ROOT / "ios/BobPhone/Models.swift")
    flat = squashed(models)
    assert "thread = c.maybe(.thread)" in flat
    assert "threadCount = c.value(.threadCount, 0)" in flat
    assert 'case threadCount = "thread_count"' in flat
    post = squashed(block(models, "struct GoalThreadPost"))
    assert post.count("c.value(") >= 8
    assert "c.maybe(" not in post


def test_the_phone_draws_the_face_and_the_name():
    text = squashed(read(PHONE_DETAIL))
    assert "GoalThreadRule.isPost(" in text
    assert "GoalThreadRule.name(" in text
    assert "PixelMark(character: Cast.character(forNickname:" in text
    assert "onChange(of: card.threadCount)" in text
    has = block(read(PHONE_DETAIL), "func hasContent(")
    assert "!goalPosts.isEmpty" in squashed(has)


def test_the_panel_draws_through_the_rule():
    sheet = read(ROOT / "panel/Sources/BobPanel/BoardCardSheet.swift")
    row = squashed(block(sheet, "func threadRow("))
    assert "GoalThreadRule.isPost(" in row
    assert 'msg.via == "goal_thread"' not in row


def test_no_phone_file_was_added():
    pbx = read(ROOT / "ios/BobPhone.xcodeproj/project.pbxproj")
    assert "GoalThreadRule" not in pbx
