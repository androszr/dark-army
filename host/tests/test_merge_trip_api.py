"""The Resume verb on its doors and the snapshot keys it rides on
(`board_merge_trip_resume`, `docs/card-worktrees.md`, *Merges that keep
stopping pause a project's automatic starts*)."""

import asyncio
import json

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import merge_trip
from dark_army_daemon.api_server import ApiServer, _Request
from dark_army_daemon.daemon import BobDaemon

VERB = "board_merge_trip_resume"


class _Stub:
    def __init__(self):
        self.roots = []

    async def resume_merge_trip(self, root):
        self.roots.append(root)
        if root == "/paused":
            return True, "Automatic starts in this project will carry on."
        return False, merge_trip.RESUME_NOT_TRIPPED_REFUSAL


def _server(daemon, token="desk"):
    srv = object.__new__(ApiServer)
    srv._daemon = daemon
    srv.token = token
    srv._host, srv._port = "127.0.0.1", 0
    return srv


def _request(payload, token="desk"):
    headers = {"content-type": "application/json", "host": "localhost"}
    if token:
        headers["x-bob-token"] = token
    return _Request("POST", "/api/action", {}, headers,
                    json.dumps(payload).encode())


def test_the_verb_sits_on_every_table_once():
    assert ApiServer.BOARD_ACTIONS.count(VERB) == 1
    assert ApiServer.LAN_ACTIONS.count(VERB) == 1
    assert ApiServer.REMOTE_ACTIONS.count(VERB) == 1
    assert VERB in ApiServer._LAN_BOARD
    assert VERB in ApiServer.BOT_NEVER_ACTIONS
    assert set(ApiServer.REMOTE_ACTIONS) <= set(ApiServer.LAN_ACTIONS)


def test_loopback_needs_the_desk_token():
    srv = _server(_Stub())
    assert srv._board_request(_request({"action": VERB, "root": "/p"},
                                       token=None)) is None
    assert srv._board_request(_request({"action": VERB, "root": "/p"},
                                       token="wrong")) is None
    assert srv._board_request(_request({"action": VERB, "root": "/p"})) == (
        VERB, {"action": VERB, "root": "/p"})


def test_no_root_is_400_and_reaches_nothing():
    stub = _Stub()
    status, _, body = asyncio.run(_server(stub)._board_action(VERB, {}))
    assert status == 400 and stub.roots == []
    assert json.loads(body)["error"] == "no root"
    status, _, _ = asyncio.run(
        _server(stub)._board_action(VERB, {"root": "   "}))
    assert status == 400 and stub.roots == []


def test_a_paused_root_answers_200_and_a_refusal_409_in_words():
    stub = _Stub()
    srv = _server(stub)
    status, _, body = asyncio.run(
        srv._board_action(VERB, {"root": "/paused"}))
    assert status == 200 and json.loads(body)["ok"] is True
    status, _, body = asyncio.run(
        srv._board_action(VERB, {"root": "/elsewhere"}))
    assert status == 409
    got = json.loads(body)
    assert got["ok"] is False
    assert got["detail"] == merge_trip.RESUME_NOT_TRIPPED_REFUSAL


def test_the_sealed_doors_reach_it_with_the_root_intact():
    stub = _Stub()
    status, _, body = asyncio.run(
        _server(stub)._lan_run(VERB, {"root": "/paused"}))
    assert status == 200 and stub.roots == ["/paused"]


def test_the_paired_bot_is_refused_with_a_write_grant(monkeypatch):
    from dark_army_daemon import devices
    stub = _Stub()
    monkeypatch.setattr(devices, "is_bot", lambda device_id: True)
    status, _, body = asyncio.run(_server(stub)._lan_run(
        VERB, {"root": "/paused"}, device_id="bot"))
    assert status == 403
    assert json.loads(body)["detail"] == api_mod.BOT_NEVER_REFUSAL
    assert stub.roots == []


def test_the_snapshot_carries_the_list_and_the_marker(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    state = d._build_board_state_unmemoised()
    assert state["merge_trips"] == []
    assert state["merge_trip_resume_writable"] is True
    assert d._pipeline_writable()["merge_trip_resume_writable"] is True
