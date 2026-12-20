"""A `tools/call` request type this build does not route is answered with a
refusal, never with silence (`BobDaemon._route_control`).

20 Dec 2026: a card's side folder at a951331 installed over main's eac73fe;
every open session still offered `dark_army_done_card`, the daemon put back
did not know `chief_done_request`, sent it down the hook path, answered
nothing, and the tool could only say "Dark Army did not answer"."""

from __future__ import annotations

import pytest

from dark_army_daemon.daemon import UNKNOWN_REQUEST_REFUSAL
from tests.test_mission_control import checkout, daemon  # noqa: F401 — fixtures


@pytest.mark.asyncio
async def test_an_unknown_request_type_is_refused_with_a_reply(daemon):
    d, _store = daemon
    reply = await d._route_control({"type": "some_future_verb_request",
                                    "port": 1, "pid": 1})
    assert reply == {"ok": False, "detail": UNKNOWN_REQUEST_REFUSAL}


@pytest.mark.asyncio
async def test_a_message_without_a_request_type_still_takes_the_hook_path(
        daemon, monkeypatch):
    d, _store = daemon
    seen = []

    async def lifecycle(msg):
        seen.append(msg)
        return None

    monkeypatch.setattr(d, "_route_lifecycle", lifecycle)
    msg = {"event": "something_new", "session_id": "s"}
    assert await d._route_control(msg) is None
    assert seen == [msg]
