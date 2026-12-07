"""Acknowledge on the phone's Lock Screen card, banner and tile takes the
agent off the card.

7 Dec 2026: "Proxy has a question" sat on the Lock Screen and pressing
Acknowledge did nothing. The button sends `dismiss` with the session, and
`dismiss` only dropped a notification card — an agent with a question open
has none — so the press answered ok and changed nothing, while the card's
face was composed without reading the person's dismissals at all.
"""
import asyncio
import json

import pytest

from dark_army_daemon import inbox_ack
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.daemon import BobDaemon

SID = "93326341-585d-4f37-a0ca-37edb3bcf688"


def _row(sid, nickname, questions=None):
    row = {"session_id": sid, "nickname": nickname, "idle_seconds": 60.0}
    if questions is not None:
        row["questions"] = questions
    return row


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d._inbox_acks = inbox_ack.InboxAckStore(tmp_path / "inbox-acks.json")
    d._agents_snapshot_cache = {
        "waiting": [_row(SID, "Proxy", [{"id": "t1", "text": "Which tier?"}])]}

    async def wake():
        return None
    d._wake_surfaces = wake
    return d


def test_acknowledge_records_the_question_hide_and_the_face_goes(daemon):
    snap = daemon._agents_snapshot_cache
    assert daemon._activity_subject(snap)["session_id"] == SID
    ok, detail = asyncio.run(daemon.acknowledge_session(SID))
    assert ok, detail
    assert {"key": "s:" + SID, "kind": "question",
            "fp": inbox_ack.fingerprint("question", "t1")} in daemon._inbox_acks.records()
    assert daemon._activity_subject(snap) is None


def test_acknowledge_with_nothing_live_is_the_old_card_drop(daemon):
    daemon._agents_snapshot_cache = {}
    dropped = []

    async def drop(sid):
        dropped.append(sid)
    daemon.dismiss_notification = drop
    ok, _ = asyncio.run(daemon.acknowledge_session(SID))
    assert ok and dropped == [SID]
    assert daemon._inbox_acks.records() == []


def test_acknowledge_never_hides_a_permission_ask(daemon, monkeypatch):
    monkeypatch.setattr(BobDaemon, "_inbox_session_has_permission",
                        lambda self, sid: True)
    ok, _ = asyncio.run(daemon.acknowledge_session(SID))
    assert ok
    assert daemon._inbox_acks.records() == []


def test_acknowledge_refuses_an_empty_session(daemon):
    ok, detail = asyncio.run(daemon.acknowledge_session(""))
    assert not ok and detail


@pytest.mark.asyncio
async def test_the_phone_dismiss_runs_acknowledge_session(daemon):
    srv = ApiServer(daemon, port=0)
    status, _ctype, body = await srv._lan_run("dismiss", {"session_id": SID})
    assert status == 200 and json.loads(body)["ok"] is True
    assert any(r["key"] == "s:" + SID for r in daemon._inbox_acks.records())


@pytest.mark.asyncio
async def test_the_phone_dismiss_refuses_a_non_string_session(daemon):
    srv = ApiServer(daemon, port=0)
    status, _ctype, _body = await srv._lan_run("dismiss", {"session_id": ["x"]})
    assert status == 400
