# host/tests/test_scouting_api.py
"""The Scouting page on every door: loopback `GET /api/scouting` and the three
writes, the sealed `scouting` read, the action tuples, and the whole flow."""
import asyncio
import json
import os
import shutil
from pathlib import Path

import pytest

from dark_army_daemon import daemon_board, dispatch, paths
from dark_army_daemon.api_server import ApiServer, BOT_NEVER_REFUSAL
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

FIXTURES = Path(__file__).parent / "fixtures" / "scouting"
FOLDER = "2026-12-16-scouting-example"
KEYS = [FOLDER + "/" + i for i in ("replay-log", "cost-badge", "quiet-hours")]
WRITES = ("scouting_add", "scouting_plan", "scouting_delete")


class _Writer:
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


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root = str((tmp_path / "proj").resolve()) if (tmp_path / "proj").exists() \
        else None
    (tmp_path / "proj").mkdir()
    root = str((tmp_path / "proj").resolve())
    monkeypatch.setattr(paths, "SCOUTING_STATE_PATH", tmp_path / "s.json")
    d = BobDaemon(headless=True)
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    d.board_dispatch_enabled = True
    monkeypatch.setattr(daemon_board, "_find_own_checkout", lambda: root)
    monkeypatch.setattr(d, "_known_project_roots", lambda: {root})
    monkeypatch.setattr(dispatch, "resolve_executable",
                        lambda tool: "/bin/" + tool)
    spawns = []

    async def accept(r, argv, name, **_kw):
        spawns.append(argv)
        return True, "bob", None

    monkeypatch.setattr(dispatch, "spawn_local", accept)
    api = ApiServer(d, port=0)
    api.token = "desk-token"
    api.session_token = "session-token"
    yield api, d, store, root, spawns
    store.close()


def _write_source(root):
    base = Path(root) / "scout" / FOLDER
    base.mkdir(parents=True, exist_ok=True)
    shutil.copy(FIXTURES / "good/findings.json", base / "findings.json")
    shutil.copy(FIXTURES / "good/report.md", base / "report.md")


def _headers(token="desk-token", host="localhost", **extra):
    headers = {}
    if host is not None:
        headers["host"] = host
    if token is not None:
        headers["x-bob-token"] = token
    headers.update(extra)
    return headers


async def _call(api, method, target, headers, body=None):
    raw = json.dumps(body).encode() if body is not None else b""
    lines = [f"{method} {target} HTTP/1.1"]
    headers = dict(headers)
    if body is not None:
        headers["content-type"] = "application/json"
        headers["content-length"] = str(len(raw))
    for key, value in headers.items():
        lines.append(f"{key}: {value}")
    reader = asyncio.StreamReader()
    reader.feed_data(("\r\n".join(lines) + "\r\n\r\n").encode() + raw)
    reader.feed_eof()
    writer = _Writer()
    await api._handle_client(reader, writer)
    head, _, out = bytes(writer.buf).partition(b"\r\n\r\n")
    return int(head.split()[1]), out


async def _post(api, body, **kw):
    return await _call(api, "POST", "/api/action", _headers(**kw), body)


# --- the read ------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_needs_a_token_and_takes_either(setup):
    api, _d, _s, root, _ = setup
    _write_source(root)
    status, _ = await _call(api, "GET", "/api/scouting", _headers(token=None))
    assert status == 403
    status, _ = await _call(api, "GET", "/api/scouting",
                            _headers(Authorization="Bearer desk-token",
                                     token=None))
    assert status == 403
    for token in ("desk-token", "session-token"):
        status, body = await _call(api, "GET", "/api/scouting",
                                   _headers(token=token))
        assert status == 200
        page = json.loads(body)
        assert page["available"] and page["sources"][0]["id"] == FOLDER


@pytest.mark.asyncio
async def test_the_reply_carries_no_path_or_token(setup):
    api, _d, _s, root, _ = setup
    _write_source(root)
    _, body = await _call(api, "GET", "/api/scouting", _headers())
    text = body.decode()
    assert root not in text and "desk-token" not in text
    assert "report.md" not in text and "report_path" not in text


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["home", "away"])
async def test_the_sealed_scouting_kind_is_a_read_on_both_doors(setup, door):
    api, _d, _s, root, _ = setup
    _write_source(root)
    actions = api.LAN_ACTIONS if door == "home" else api.REMOTE_ACTIONS
    status, _c, body = await api._sealed_run(
        "scouting", {}, "device", actions=actions,
        check_lease=door == "away", record=False)
    assert status == 200, body
    assert json.loads(body)["sources"][0]["id"] == FOLDER


def test_the_home_door_admits_the_kind():
    import inspect
    assert '"scouting"' in inspect.getsource(ApiServer._lan_home)
    from dark_army_daemon import api_server, phone_analytics
    assert "/api/scouting" in api_server.SESSION_READS
    assert "scouting" in phone_analytics.REQUEST_KINDS
    assert "scouting" not in ApiServer.LAN_ACTIONS


def test_the_marker_rides_the_pipeline_writable(setup):
    _api, d, *_ = setup
    assert d._pipeline_writable()["scouting_supported"] is True


# --- the writes ----------------------------------------------------------

@pytest.mark.asyncio
async def test_writes_need_the_desk_token_origin_and_host(setup):
    api, _d, store, root, spawns = setup
    _write_source(root)
    body = {"action": "scouting_delete", "keys": KEYS[0]}
    status, _ = await _post(api, body, token=None,
                            Authorization="Bearer desk-token")
    assert status == 403
    status, _ = await _post(api, body, Origin="https://evil.example")
    assert status == 403
    status, _ = await _post(api, body, token="session-token")
    assert status == 403
    status, _ = await _post(api, body, host="evil.example")
    assert status == 403
    assert json.loads(paths.SCOUTING_STATE_PATH.read_text()) if \
        paths.SCOUTING_STATE_PATH.exists() else True


@pytest.mark.asyncio
async def test_writes_answer_200_400_and_409(setup):
    api, _d, store, root, spawns = setup
    _write_source(root)
    status, out = await _post(api, {"action": "scouting_add",
                                    "url": "https://example.com/a"})
    assert status == 200 and json.loads(out)["started"] is True
    assert len(spawns) == 1
    status, out = await _post(api, {"action": "scouting_add",
                                    "url": "ftp://example.com"})
    assert status == 400 and json.loads(out)["detail"]
    status, out = await _post(api, {"action": "scouting_add", "url": 5})
    assert status == 400
    status, out = await _post(api, {"action": "scouting_delete", "keys": ""})
    assert status == 400
    status, out = await _post(api, {"action": "scouting_delete",
                                    "keys": FOLDER + "/nope"})
    assert status == 409
    status, out = await _post(api, {"action": "scouting_delete",
                                    "keys": KEYS[2]})
    assert status == 200 and json.loads(out) == {"ok": True, "deleted": 1}
    status, out = await _post(api, {"action": "scouting_plan",
                                    "keys": KEYS[2]})
    assert status == 409
    for text in (out.decode(),):
        assert root not in text and "desk-token" not in text


@pytest.mark.asyncio
async def test_the_phone_route_runs_the_same_verbs_as_the_phone(setup):
    api, _d, store, root, spawns = setup
    _write_source(root)
    status, _c, out = await api._lan_run(
        "scouting_delete", {"keys": KEYS[1]}, device_id="")
    assert status == 200 and json.loads(out)["deleted"] == 1
    status, _c, out = await api._lan_run("scouting_delete", {"keys": 7})
    assert status == 400
    status, _c, out = await api._lan_run(
        "scouting_add", {"url": "https://example.com/p"})
    assert status == 200 and json.loads(out)["started"]


# --- the tuples ----------------------------------------------------------

def test_every_write_is_on_both_tuples_and_never_the_bot():
    for action in WRITES:
        assert action in ApiServer.LAN_ACTIONS
        assert action in ApiServer.REMOTE_ACTIONS
        assert action in ApiServer.BOT_NEVER_ACTIONS
    assert set(ApiServer.REMOTE_ACTIONS) <= set(ApiServer.LAN_ACTIONS)


#: What each write composes: a verb is never offered on a door that lacks one
#: of the verbs it runs through.
COMPONENTS = {
    "scouting_add": ("board_create", "board_dispatch"),
    "scouting_plan": ("board_create", "board_refine", "board_refine_batch"),
    "scouting_delete": (),
}


@pytest.mark.parametrize("tuple_name", ["LAN_ACTIONS", "REMOTE_ACTIONS"])
def test_each_write_needs_its_component_verbs_on_the_same_tuple(tuple_name):
    doors = getattr(ApiServer, tuple_name)
    for action, parts in COMPONENTS.items():
        assert action in doors
        for part in parts:
            assert part in doors, (tuple_name, action, part)


@pytest.mark.asyncio
async def test_the_paired_bot_is_refused(setup, monkeypatch):
    api, *_ = setup
    from dark_army_daemon import devices
    monkeypatch.setattr(devices, "is_bot", lambda device_id: True)
    for action in WRITES:
        status, _c, out = await api._lan_run(action, {"url": "https://x.example",
                                                      "keys": KEYS[0]},
                                             device_id="bot")
        assert status == 403 and json.loads(out)["detail"] == BOT_NEVER_REFUSAL


# --- the success criterion -------------------------------------------------

@pytest.mark.asyncio
async def test_add_then_plan_two_lands_two_cards_in_backlog(setup, tmp_path):
    api, d, store, root, spawns = setup
    status, out = await _post(api, {"action": "scouting_add",
                                    "url": "https://example.com/article"})
    assert status == 200 and json.loads(out)["started"]
    status, body = await _call(api, "GET", "/api/scouting", _headers())
    pending = json.loads(body)["pending"]
    assert len(pending) == 1 and pending[0]["line"] == "being read"
    # the scouting run writes its folder and its card finishes
    _write_source(root)
    page_card = store.cards()[0]
    with store._lock:
        store._conn.execute(
            "UPDATE cards SET column_name = 'done', link_state = '',"
            " refine_state = '' WHERE id = ?", (page_card["id"],))
        store._conn.commit()
    status, body = await _call(api, "GET", "/api/scouting", _headers())
    page = json.loads(body)
    assert [i["state"] for i in page["sources"][0]["ideas"]] == ["open"] * 3
    spawns.clear()
    status, out = await _post(api, {"action": "scouting_plan",
                                    "keys": ",".join(KEYS[:2])})
    reply = json.loads(out)
    assert status == 200 and reply["created"] == 2, reply
    assert reply["refine_ok"], reply["detail"]
    assert len(spawns) == 1
    for card_id in reply["card_ids"]:
        plan = tmp_path / ("plan-%s.md" % card_id)
        plan.write_text("# a plan\n")
        card, detail = store.attach_plan(card_id, str(plan), "sess")
        assert card is not None, detail
    cards = [store.get(c) for c in reply["card_ids"]]
    assert all(c["column_name"] == "backlog" and c["plan_path"]
               for c in cards)
    status, body = await _call(api, "GET", "/api/scouting", _headers())
    ideas = json.loads(body)["sources"][0]["ideas"]
    planned = [i for i in ideas if i["state"] == "planned"]
    assert [i["card_id"] for i in planned] == reply["card_ids"]
    assert all("Backlog" in i["card_line"] for i in planned)
