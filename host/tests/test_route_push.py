# host/tests/test_route_push.py
"""A scout report attaching and a merge stopping on a conflict buzz the phone
with one `route` word; a tap opens `bobphone://<route>`. Closed set, no text."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.test_relay_client import brisk_supervisor, connector, mailbox  # noqa: F401 — fixtures
from dark_army_daemon import relay, relay_client, route_push

ROOT = Path(__file__).resolve().parents[2]


def _daemon(**over):
    base = dict(phone_push_enabled=True, remote_access_enabled=True,
                _needs_you_count=lambda: 2,
                _relay_connector=SimpleNamespace(calls=[]))

    async def push_alert(device_id, body):
        base["_relay_connector"].calls.append((device_id, body))
        return True
    base["_relay_connector"].push_alert = push_alert
    base.update(over)
    return SimpleNamespace(**base)


def _run(daemon, route, monkeypatch, devices=("d1",)):
    monkeypatch.setattr(relay, "channel_ids", lambda: list(devices))
    monkeypatch.setattr(relay, "push_token", lambda d: "tok")

    async def go():
        word = route_push.send(daemon, route)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        return word
    return asyncio.run(go())


def test_scouting_body_is_a_closed_set(monkeypatch):
    d = _daemon()
    assert _run(d, "scouting", monkeypatch) == "sent:1"
    (_, body), = d._relay_connector.calls
    assert body == {"title": "Scout report ready", "badge": 2,
                    "kind": "finished", "route": "scouting"}


def test_conflict_routes_to_worktrees(monkeypatch):
    d = _daemon()
    assert _run(d, "worktrees", monkeypatch) == "sent:1"
    assert d._relay_connector.calls[0][1]["route"] == "worktrees"


def test_gates_and_bad_route(monkeypatch):
    assert _run(_daemon(phone_push_enabled=False), "scouting", monkeypatch) == "push_off"
    assert _run(_daemon(remote_access_enabled=False), "scouting", monkeypatch) == "remote_off"
    assert _run(_daemon(_relay_connector=None), "scouting", monkeypatch) == "no_connector"
    assert _run(_daemon(), "../etc", monkeypatch) == "bad_route"
    assert _run(_daemon(), "scouting", monkeypatch, devices=()) == "no_devices"
    # An answer that did not arrive: its own closed set, the card's name and
    # id and no word of the question or the answer.
    daemon = _daemon()
    card = {"id": "c1", "title": "Rework the store", "decision_answer": "no",
            "decision_question": "Keep it?"}
    monkeypatch.setattr(relay, "channel_ids", lambda: ["d1"])
    monkeypatch.setattr(relay, "push_token", lambda d: "tok")

    async def go():
        word = route_push.answer_not_arrived(daemon, card, False)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        return word

    assert asyncio.run(go()) == "sent:1"
    assert daemon._relay_connector.calls == [("d1", {
        "title": "Your answer did not arrive", "badge": 2,
        "kind": "attention", "work": "Rework the store", "card_id": "c1",
        "need": "Open the card to see why, then press Send now"})]
    off = _daemon(phone_push_enabled=False)
    assert route_push.answer_not_arrived(off, card, False) == "push_off"


def test_route_words_are_pinned_across_host_relay_and_phone():
    assert set(route_push.ROUTES) == set(relay_client.PUSH_ROUTES)
    js = (ROOT / "relay" / "api" / "push.js").read_text()
    swift = (ROOT / "ios" / "BobPhone" / "Push.swift").read_text()
    for word in relay_client.PUSH_ROUTES:
        assert f'"{word}"' in js and f'"{word}"' in swift


def test_both_events_call_the_leg():
    src = (ROOT / "host" / "dark_army_daemon" / "daemon_board.py").read_text()
    assert 'route_push.send(self, "scouting")' in src
    assert 'route_push.send(self, "worktrees")' in src
    assert 'route_push.send(self, "needs")' in src


def test_a_waiting_decision_routes_to_needs_with_the_fixed_title(monkeypatch):
    d = _daemon()
    assert _run(d, "needs", monkeypatch) == "sent:1"
    (_, body), = d._relay_connector.calls
    assert body == {"title": "A decision is waiting on you", "badge": 2,
                    "kind": "attention", "route": "needs"}


@pytest.mark.asyncio
async def test_push_alert_joins_only_a_listed_route(connector):  # noqa: F811
    """The wire step: `push_alert` copies `route` only when it is one of
    `PUSH_ROUTES` — a path, a URL or an unknown word is dropped, never sent."""
    conn, _srv, _key, _url = connector
    calls = []

    async def fake_http(method, url, data=None, headers=None):
        calls.append(json.loads(data))
        return 200, b"ok"

    conn._http = fake_http
    relay.note_push_token("dev-1", "ab" * 32, "dev")
    base = {"title": "A scout report is in", "badge": 1, "kind": "finished"}
    for route in ("scouting", "worktrees", "../etc", "https://evil.example", "settings", ""):
        assert await conn.push_alert("dev-1", dict(base, route=route))
    sent = [posted.get("route") for posted in calls]
    assert sent == ["scouting", "worktrees", None, None, None, None]


def test_queued_ending_buzz_is_a_closed_set(monkeypatch):
    d = _daemon(_compose_push_work=lambda pending: "The card")
    monkeypatch.setattr(relay, "channel_ids", lambda: ["d1", "d2"])
    monkeypatch.setattr(relay, "push_token", lambda did: "tok")

    async def go():
        word = route_push.session_answer_not_arrived(d, "sid-1", "d2")
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        return word

    assert asyncio.run(go()) == "sent:1"
    assert d._relay_connector.calls == [("d2", {
        "title": "Your answer did not arrive", "badge": 2,
        "kind": "attention", "session_id": "sid-1", "work": "The card",
        "need": "Open it to see what is waiting"})]
