# host/tests/test_loop_renew.py
"""A standing loop's renewal (`BoardStore.renew_loop`, `LoopsMixin.renew_loop`,
the loopback verb `board_loop_renew`; `docs/standing-loops.md`).

What must hold: the renewal lives on the card in a column only `renew_loop`
writes, so an agent that edits the charter or calls `board_update` cannot
renew a loop; the press never shortens a week and is idempotent within a
day; it refuses in words a card that is no loop or is finished; and only the
person's desk token on the Mac's own door reaches it, on no phone tuple.
"""
import asyncio
import json
import os
import sqlite3
import time
from datetime import datetime, timedelta

import pytest

from dark_army_daemon import board as board_mod
from dark_army_daemon import goals
from dark_army_daemon.api_server import ApiServer, _Request
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

CHARTER = """# Loop: events

- **Goal:** Keep the analytics list honest.
- **Keeps:** silent_events at most 3
- **Renews:** {renews}
- **Budget:** half
"""


def _day(offset):
    return (datetime.now() + timedelta(days=offset)).date().isoformat()


@pytest.fixture
def env(tmp_path, monkeypatch):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    root = tmp_path / "proj"
    root.mkdir()
    published = []

    async def publish():
        published.append(1)

    monkeypatch.setattr(d, "_publish_board", publish)
    logged = []
    monkeypatch.setattr(d, "_event_log", object(), raising=False)
    monkeypatch.setattr(d, "_log_event",
                        lambda kind, **f: logged.append((kind, f)))

    def goal(charter_text=None, **fields):
        row = {"title": "Loop: events", "kind": "goal", "root": str(root),
               "project": "demo", "column_name": "in_progress"}
        row.update(fields)
        card, detail = store.create(row)
        assert card is not None, detail
        if charter_text is not None:
            path = root / f"c-{card['id'][:6]}.md"
            path.write_text(charter_text)
            store._conn.execute("UPDATE cards SET plan_path = ? WHERE id = ?",
                                (str(path), card["id"]))
            store._conn.commit()
        return store.get(card["id"])

    class Env:
        pass

    e = Env()
    e.d, e.store, e.root, e.goal = d, store, root, goal
    e.published, e.logged = published, logged
    try:
        yield e
    finally:
        store.close()


# --- the column -------------------------------------------------------------


def test_the_column_is_in_the_create_text_and_the_added_columns():
    create = "loop_renewed_until TEXT NOT NULL DEFAULT ''"
    assert create in board_mod._SCHEMA
    assert ("loop_renewed_until", "TEXT NOT NULL DEFAULT ''") in \
        BoardStore._ADDED_COLUMNS["cards"]


def test_an_old_database_reopens_with_the_column_empty(tmp_path):
    path = tmp_path / "old.db"
    store = BoardStore(path)
    store.connect()
    card, _ = store.create({"title": "Loop", "kind": "goal", "root": "/tmp",
                            "project": "demo"})
    store.close()
    conn = sqlite3.connect(path)
    conn.execute("ALTER TABLE cards DROP COLUMN loop_renewed_until")
    conn.commit()
    conn.close()
    reopened = BoardStore(path)
    reopened.connect()
    try:
        assert reopened.get(card["id"])["loop_renewed_until"] == ""
    finally:
        reopened.close()


def test_the_column_is_single_writer_revised_and_never_a_surface_field():
    assert board_mod.SINGLE_WRITER["loop_renewed_until"] == "renew_loop"
    assert "loop_renewed_until" in board_mod.REVISED_COLUMNS
    assert "loop_renewed_until" not in BoardStore._WRITABLE
    assert "loop_renewed_until" not in ApiServer._BOARD_FIELDS
    assert hasattr(BoardStore, "renew_loop")


def test_update_cannot_set_the_renewal(env):
    card = env.goal()
    env.store.update(card["id"], {"loop_renewed_until": _day(30)})
    assert env.store.get(card["id"])["loop_renewed_until"] == ""


# --- the store verb ---------------------------------------------------------


def test_renew_writes_the_day_and_steps_the_revision(env):
    card = env.goal()
    got, detail = env.store.renew_loop(card["id"], _day(7))
    assert got is not None, detail
    assert got["loop_renewed_until"] == _day(7)
    assert got["revision"] == card["revision"] + 1


def test_renew_never_shortens_and_is_idempotent_within_a_day(env):
    card = env.goal()
    env.store.renew_loop(card["id"], _day(7))
    before = env.store.get(card["id"])
    again, detail = env.store.renew_loop(card["id"], _day(7))
    assert again is not None and detail == "already renewed"
    shorter, _ = env.store.renew_loop(card["id"], _day(3))
    assert shorter["loop_renewed_until"] == _day(7)
    assert env.store.get(card["id"])["revision"] == before["revision"]
    longer, _ = env.store.renew_loop(card["id"], _day(9))
    assert longer["loop_renewed_until"] == _day(9)


def test_renew_refuses_a_done_card_a_non_goal_and_a_missing_one(env):
    done = env.goal(column_name="done")
    assert env.store.renew_loop(done["id"], _day(7))[0] is None
    plain, _ = env.store.create({"title": "A card", "root": "/tmp",
                                 "project": "demo"})
    got, detail = env.store.renew_loop(plain["id"], _day(7))
    assert got is None and "moved" in detail
    assert env.store.renew_loop("nope", _day(7))[1] == "no such card"
    assert env.store.get(done["id"])["loop_renewed_until"] == ""
    assert env.store.get(plain["id"])["loop_renewed_until"] == ""


def test_renew_wants_a_real_date(env):
    card = env.goal()
    assert env.store.renew_loop(card["id"], "next week")[0] is None


# --- the daemon verb --------------------------------------------------------


@pytest.mark.asyncio
async def test_the_daemon_verb_renews_a_loop_a_week_from_today(env):
    card = env.goal(CHARTER.format(renews=_day(5)))
    got, detail = await env.d.renew_loop(card["id"])
    assert got is not None, detail
    assert got["loop_renewed_until"] == _day(7)
    assert detail.startswith("Kept going until ")
    assert env.published
    assert [(k, f["detail"]) for k, f in env.logged] == [
        ("loop_renewed", {"status": "running"})]


@pytest.mark.asyncio
async def test_a_second_press_the_same_day_logs_no_second_renewal(env):
    card = env.goal(CHARTER.format(renews=_day(5)))
    await env.d.renew_loop(card["id"])
    published = len(env.published)
    got, detail = await env.d.renew_loop(card["id"])
    assert got is not None and detail.startswith("Kept going until ")
    assert [k for k, _f in env.logged] == ["loop_renewed"]
    assert len(env.published) == published


@pytest.mark.asyncio
async def test_a_lapsed_loop_renews_and_says_it_was_lapsed(env):
    card = env.goal(CHARTER.format(renews=_day(5)))
    env.store._conn.execute("UPDATE cards SET created_at = ? WHERE id = ?",
                            (time.time() - 30 * 86400, card["id"]))
    env.store._conn.commit()
    got, detail = await env.d.renew_loop(card["id"])
    assert got is not None, detail
    assert env.logged[-1][1]["detail"] == {"status": "lapsed"}


@pytest.mark.asyncio
async def test_the_daemon_verb_refuses_in_words(env):
    ordinary = env.goal("- **Goal:** x\n- **Done when:** y\n"
                        f"- **Deadline:** {_day(5)}\n- **Budget:** half\n")
    got, detail = await env.d.renew_loop(ordinary["id"])
    assert got is None and detail == "that card is not a loop"
    plain, _ = env.store.create({"title": "A card", "root": "/tmp",
                                 "project": "demo"})
    assert (await env.d.renew_loop(plain["id"]))[1] == "that card is not a loop"
    done = env.goal(CHARTER.format(renews=_day(5)), column_name="done")
    assert (await env.d.renew_loop(done["id"]))[1] == "that loop is finished"
    unfit = env.goal(CHARTER.format(renews=_day(5)).replace(
        "silent_events at most 3", "silent_events at most many"))
    got, detail = await env.d.renew_loop(unfit["id"])
    assert got is None and detail.startswith(goals.CHARTER_MALFORMED)
    assert (await env.d.renew_loop("nope"))[1] == "no such card"
    assert env.logged == [] and not env.published


@pytest.mark.asyncio
async def test_an_edited_charter_cannot_renew_a_loop(env):
    far = env.goal(CHARTER.format(renews="2030-01-01"))
    assert far["loop_renewed_until"] == ""
    from dark_army_daemon import loops
    charter = goals.read_charter(far["plan_path"], far["root"])
    cap = datetime.fromtimestamp(far["created_at"]).date() + timedelta(days=7)
    assert loops.end_day(far, charter) == cap


# --- the door ---------------------------------------------------------------


def test_the_verb_is_loopback_only_and_on_no_phone_tuple():
    assert "board_loop_renew" in ApiServer.BOARD_ACTIONS
    for tuple_ in (ApiServer.LAN_ACTIONS, ApiServer.REMOTE_ACTIONS,
                   ApiServer._LAN_BOARD):
        assert "board_loop_renew" not in tuple_


async def _post(api, payload, token):
    headers = {"host": "localhost", "content-type": "application/json"}
    if token is not None:
        headers["x-bob-token"] = token
    body = json.dumps(payload).encode()
    lines = ["POST /api/action HTTP/1.1"]
    for key, value in headers.items():
        lines.append(f"{key}: {value}")
    lines.append(f"content-length: {len(body)}")
    raw = ("\r\n".join(lines) + "\r\n\r\n").encode() + body
    reader = asyncio.StreamReader()
    reader.feed_data(raw)
    reader.feed_eof()

    class Writer:
        def __init__(self):
            self.buf = bytearray()

        def write(self, data):
            self.buf.extend(data)

        async def drain(self):
            return None

        def close(self):
            return None

        async def wait_closed(self):
            return None

    writer = Writer()
    await api._handle_client(reader, writer)
    head, _, body = bytes(writer.buf).partition(b"\r\n\r\n")
    return int(head.split()[1]), body


@pytest.mark.asyncio
async def test_only_the_desk_token_renews_over_loopback(env):
    card = env.goal(CHARTER.format(renews=_day(5)))
    api = ApiServer(env.d, port=0)
    api.token = "desk-token"
    api.session_token = "session-token"
    payload = {"action": "board_loop_renew", "card_id": card["id"]}
    status, body = await _post(api, payload, "session-token")
    assert status == 403
    status, _ = await _post(api, payload, None)
    assert status == 403
    assert env.store.get(card["id"])["loop_renewed_until"] == ""
    status, body = await _post(api, payload, "desk-token")
    assert status == 200, body
    answer = json.loads(body)
    assert answer["ok"] is True and answer["card_id"] == card["id"]
    assert env.store.get(card["id"])["loop_renewed_until"] == _day(7)


@pytest.mark.asyncio
async def test_a_refused_renewal_answers_409_in_the_daemons_words(env):
    plain, _ = env.store.create({"title": "A card", "root": "/tmp",
                                 "project": "demo"})
    api = ApiServer(env.d, port=0)
    api.token = "desk-token"
    status, body = await _post(
        api, {"action": "board_loop_renew", "card_id": plain["id"]},
        "desk-token")
    assert status == 409
    answer = json.loads(body)
    assert answer["ok"] is False and answer["detail"] == "that card is not a loop"


@pytest.mark.asyncio
async def test_board_update_cannot_renew_a_loop_through_the_door(env):
    card = env.goal(CHARTER.format(renews=_day(5)))
    api = ApiServer(env.d, port=0)
    api.token = "desk-token"
    await _post(api, {"action": "board_update", "card_id": card["id"],
                      "loop_renewed_until": _day(30)}, "desk-token")
    assert env.store.get(card["id"])["loop_renewed_until"] == ""
