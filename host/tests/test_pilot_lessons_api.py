"""The person's loopback door onto the pilot lessons: one desk-only read and
two desk-only verbs (`api_server.py`, `docs/pilot-lessons.md`)."""

import json

import pytest

from dark_army_daemon import api_server as api_mod
from dark_army_daemon.api_server import ApiServer, DESK_TOKEN_REFUSAL, _Request


class _Daemon:
    _agents_poller = None

    def __init__(self):
        self.calls = []
        self.answer = (True, "saved", 3)

    async def pilot_lessons_report(self):
        return {"available": True, "version": 2, "text": "t", "limit": 8000,
                "keep": 30, "versions": [], "problem": ""}

    async def pilot_lessons_save(self, text, based_on):
        self.calls.append(("save", text, based_on))
        return self.answer

    async def pilot_lessons_restore(self, version, based_on):
        self.calls.append(("restore", version, based_on))
        return self.answer


def _server(daemon=None):
    server = ApiServer(daemon or _Daemon())
    server.token = "desk-secret"
    server.session_token = "session-secret"
    return server


def _post(payload, token="desk-secret", origin=None):
    headers = {"content-type": "application/json"}
    if token:
        headers["x-bob-token"] = token
    if origin:
        headers["origin"] = origin
    return _Request("POST", "/api/action", {}, headers,
                    json.dumps(payload).encode())


def _get(token=None):
    headers = {"x-bob-token": token} if token else {}
    return _Request("GET", "/api/pilot-lessons", {}, headers, b"")


@pytest.mark.asyncio
async def test_the_desk_token_reads_the_report():
    server = _server()
    assert server._authorised(_get("desk-secret"))
    status, _ctype, body = await server._pilot_lessons_for()
    assert status == 200
    assert {"available", "version", "text", "limit", "keep", "versions",
            "problem"} <= set(json.loads(body))


def test_neither_the_session_token_nor_no_token_may_read():
    server = _server()
    assert not server._authorised(_get("session-secret"))
    assert not server._authorised(_get())


@pytest.mark.asyncio
async def test_save_and_restore_with_the_desk_token():
    daemon = _Daemon()
    server = _server(daemon)
    act = server._pilot_lessons_request(
        _post({"action": "pilot_lessons_save", "text": "hi", "based_on": "2"}))
    assert act[0] == "pilot_lessons_save"
    status, _c, body = await server._pilot_lessons_action(*act)
    assert status == 200 and json.loads(body) == {
        "ok": True, "detail": "saved", "version": 3}
    act = server._pilot_lessons_request(
        _post({"action": "pilot_lessons_restore", "version": "1",
               "based_on": 3}))
    status, _c, _b = await server._pilot_lessons_action(*act)
    assert status == 200
    assert daemon.calls == [("save", "hi", 2), ("restore", 1, 3)]


@pytest.mark.asyncio
async def test_a_refusal_is_a_409_in_the_daemons_words():
    daemon = _Daemon()
    daemon.answer = (False, "The lessons are 8001 characters", 2)
    server = _server(daemon)
    act = server._pilot_lessons_request(
        _post({"action": "pilot_lessons_save", "text": "x", "based_on": 2}))
    status, _c, body = await server._pilot_lessons_action(*act)
    assert status == 409 and "8001" in json.loads(body)["detail"]


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [
    {"action": "pilot_lessons_save", "text": "x"},
    {"action": "pilot_lessons_save", "based_on": 1},
    {"action": "pilot_lessons_save", "text": "x", "based_on": "nope"},
    {"action": "pilot_lessons_restore", "based_on": 1},
    {"action": "pilot_lessons_restore", "version": "z", "based_on": 1}])
async def test_a_missing_or_non_integer_field_is_a_400(payload):
    daemon = _Daemon()
    server = _server(daemon)
    act = server._pilot_lessons_request(_post(payload))
    status, _c, body = await server._pilot_lessons_action(*act)
    assert status == 400 and daemon.calls == []


def test_the_session_token_a_foreign_origin_and_no_token_are_turned_away():
    server = _server()
    payload = {"action": "pilot_lessons_save", "text": "x", "based_on": 0}
    request = _post(payload, "session-secret")
    assert server._pilot_lessons_request(request) is None
    status, _c, body = server._route(request)
    assert status == 403 and json.loads(body)["detail"] == DESK_TOKEN_REFUSAL
    assert server._pilot_lessons_request(
        _post(payload, "desk-secret", "http://evil.example")) is None
    assert server._pilot_lessons_request(_post(payload, None)) is None


def test_the_names_stay_off_every_other_door():
    for name in ("pilot_lessons_save", "pilot_lessons_restore"):
        assert name in ApiServer.PILOT_LESSONS_ACTIONS
        assert name not in ApiServer.LAN_ACTIONS
        assert name not in ApiServer.REMOTE_ACTIONS
        assert name not in api_mod.SESSION_ACTIONS
    assert "/api/pilot-lessons" not in api_mod.SESSION_READS


def test_no_lessons_text_rides_the_state_snapshot():
    assert "pilot_lessons" not in json.dumps(_server().state())
