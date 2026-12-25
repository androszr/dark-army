# host/tests/test_phone_buttons_without_opening.py
"""Buttons without opening the app, pinned at every end.

`docs/phone-contract.md`, *Buttons without opening the app*. The live card
may carry one more key, the open permission ask's `request_id`: the Mac
composes it (`live_activity.ACTION_KEYS`), the connector joins it in shape,
`relay/api/push.js` writes it into the content state, and the phone's shared
state decodes it. An old relay ignores the key (so the card still updates,
with no Allow / Deny). Every write intent demands the device unlock and
makes exactly one verb the banner already makes.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import pytest

from dark_army_daemon import devices, live_activity, paths, relay, relay_client
from dark_army_daemon.relay_client import ACTIVITY_ACTION_KEYS

ROOT = Path(__file__).resolve().parents[2]
IOS = ROOT / "ios"
PUSH_JS = ROOT / "relay" / "api" / "push.js"
INTENTS = IOS / "Shared" / "WriteIntents.swift"


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    from dark_army_daemon.daemon import BobDaemon
    monkeypatch.setattr(BobDaemon, "_schedule_agents_push", lambda self: None)
    monkeypatch.setattr(paths, "RELAY_PATH", tmp_path / "relay.json")
    monkeypatch.setattr(paths, "DEVICES_PATH", tmp_path / "devices.json")
    monkeypatch.setattr(paths, "STATE_DIR", tmp_path / "state")
    relay.reset()
    devices.reset()
    yield
    relay.reset()
    devices.reset()


def _row(sid, nickname="Vex"):
    return {"session_id": sid, "nickname": nickname, "idle_seconds": 5.0}


# --- the Mac composes the id ----------------------------------------------------


def test_the_action_keys_are_one_tuple_at_the_mac_and_the_connector():
    assert live_activity.ACTION_KEYS == ("request_id",) == ACTIVITY_ACTION_KEYS
    # Not a face or fleet key: the shape-1 and shape-2 closed sets are untouched.
    assert "request_id" not in live_activity.STATE_KEYS


def test_an_answerable_permission_subject_carries_the_asks_id():
    snap = {"running": [_row("s1")]}
    prompts = {"s1": {"request_id": "req-1", "answerable": True}}
    subject = live_activity.subject(snap, prompts)
    assert subject["request_id"] == "req-1"
    state = live_activity.content_state(subject, "work", 1_000.0)
    assert state["request_id"] == "req-1"
    fleet = live_activity.fleet_state({"attention": 1}, {}, state)
    assert fleet["request_id"] == "req-1"


def test_an_unanswerable_or_idless_prompt_carries_no_id():
    snap = {"running": [_row("s1")]}
    for prompt in ({"request_id": "req-1", "answerable": False},
                   {"request_id": ""}, {"request_id": "a b"}):
        subject = live_activity.subject(snap, {"s1": prompt})
        assert subject["kind"] == "permission"
        assert "request_id" not in subject
        assert "request_id" not in live_activity.content_state(subject, "", 1.0)


def test_no_other_kind_carries_an_id():
    snap = {"waiting": [_row("s1")]}
    subject = live_activity.subject(snap, {})
    assert subject["kind"] == "attention"
    state = live_activity.content_state(
        {**subject, "request_id": "req-1"}, "", 1.0)
    assert "request_id" not in state
    assert tuple(state) == live_activity.FACE_KEYS


def test_a_new_ask_on_the_same_agent_is_a_different_card():
    a = {"kind": "permission", "request_id": "r1", "session_id": "s1", "since": 1}
    b = {**a, "request_id": "r2"}
    assert not live_activity.same(a, b)
    assert not live_activity.figures_only_change(a, b)
    assert live_activity.same(a, dict(a))


# --- the connector joins it in shape --------------------------------------------


def _connector(tmp_path):
    from dark_army_daemon.api_server import ApiServer
    from dark_army_daemon.daemon import BobDaemon
    data = relay.load()
    data["url"] = "http://127.0.0.1:1"
    assert relay.save(data)
    assert relay.create_channel("dev-1")
    daemon = BobDaemon()
    srv = ApiServer(daemon, port=0)
    daemon._api = srv
    conn = relay_client.RelayConnector(srv)
    calls = []

    async def fake_http(method, url, data=None, headers=None):
        calls.append(json.loads(data))
        return 200, b"ok"

    conn._http = fake_http
    return conn, calls


def _body(**over):
    base = {"event": "update", "nickname": "Vex", "slug": "vex",
            "kind": "permission", "work": "w", "since": 1_700_000_000,
            "session_id": "s-1", "request_id": "req-1"}
    base.update(over)
    return base


def test_the_connector_sends_the_id_only_on_a_permission_card(tmp_path):
    conn, calls = _connector(tmp_path)
    relay.note_activity_token("dev-1", "ab" * 32, "dev", 2)
    asyncio.run(conn.push_activity("dev-1", _body()))
    assert calls[-1]["request_id"] == "req-1"
    asyncio.run(conn.push_activity("dev-1", _body(kind="attention")))
    assert "request_id" not in calls[-1]
    asyncio.run(conn.push_activity("dev-1", _body(request_id="a b")))
    assert "request_id" not in calls[-1]
    asyncio.run(conn.push_activity("dev-1", _body(request_id="")))
    assert "request_id" not in calls[-1]


# --- the relay writes it, and an old relay drops it -----------------------------


def test_push_js_writes_the_id_in_shape_on_a_permission_card_only():
    text = PUSH_JS.read_text()
    block = text.split('if (runId) payload.aps["content-state"].run_id = runId;')[1]
    block = block.split("for (const key of FLEET_INT_KEYS)")[0]
    assert 'kind === "permission"' in block
    assert "ID_SHAPE.test(requestId)" in block
    assert 'content-state"].request_id = requestId' in block
    # Never a refusal: an out-of-shape id is dropped, not a `bad activity`.
    assert "bad activity" not in block
    for key in ACTIVITY_ACTION_KEYS:
        assert f"body.{key}" in block


def test_the_relay_builds_its_state_from_known_keys_so_an_old_one_ignores_the_id():
    """An old mailbox must not refuse a card for a key it never heard of:
    its validation names the keys it knows and nothing iterates the body."""
    text = PUSH_JS.read_text()
    live = text.split("if (body.event !== undefined) {")[1].split("leg = \"liveactivity\";")[0]
    assert "Object.keys(body)" not in live and "for (const key in body)" not in live
    assert "Object.entries(body)" not in live


# --- the phone ------------------------------------------------------------------


def test_the_phones_state_decodes_the_same_key():
    swift = (IOS / "Shared" / "NeedsYouActivity.swift").read_text()
    assert 'case requestId = "request_id"' in swift
    # Seventeen since the ask's `tool_class` joined (UI audit B3); twenty
    # since the question queue's three closed fields (`queue_*`).
    assert "twenty keys" in swift
    assert "request_id" in "".join(ACTIVITY_ACTION_KEYS)


def _intents():
    text = INTENTS.read_text()
    # (struct name, body) for every intent.
    found = re.finditer(
        r"struct (\w+): (LiveActivityIntent|AppIntent) \{(.*?)\n\}\n", text, re.S)
    return [(m.group(1), m.group(2), m.group(3)) for m in found]


def test_every_write_intent_requires_authentication_and_makes_one_write():
    intents = _intents()
    writers = [i for i in intents if "IntentWrite.send(" in i[2]]
    assert {name for name, _, _ in writers} == {
        "AllowAskIntent", "DenyAskIntent", "AcknowledgeAgentIntent"}
    for name, kind, body in writers:
        assert kind == "LiveActivityIntent", name  # runs in the app, where the pairing is
        assert "static var authenticationPolicy: IntentAuthenticationPolicy { .requiresAuthentication }" in body, name
        assert body.count("IntentWrite.send(") == 1, name
        assert "isDiscoverable: Bool { false }" in body, name


def test_there_is_no_opening_intent_and_no_other_app_intent():
    """The controls open a URL (`OpenURLIntent`), so the route holds in
    whichever process runs the control; no other App Intent exists."""
    assert {name for name, _, _ in _intents()} == {
        "AllowAskIntent", "DenyAskIntent", "AcknowledgeAgentIntent"}
    # The one other file: Siri's two phrases (`docs/phone-contract.md`,
    # *Siri asks Dark Army*), in the app target and nowhere else.
    voice = IOS / "BobPhone" / "VoiceIntents.swift"
    assert set(re.findall(r"struct (\w+)\s*:\s*AppIntent\b", voice.read_text())) == {
        "WhatNeedsMeIntent", "AskMissionControlIntent"}
    assert "LiveActivityIntent" not in voice.read_text().replace("`", "").replace("///", "")
    for path in IOS.glob("**/*.swift"):
        if path in (INTENTS, voice):
            continue
        text = path.read_text()
        assert not re.search(r":\s*(LiveActivityIntent|AppIntent)\b", text), path.name


def test_a_locked_phone_writes_nothing_and_only_a_landed_write_settles_the_tile():
    app = (IOS / "BobPhone" / "IntentWrite.swift").read_text()
    send = app.split("static func send(")[1].split("static func press")[0]
    assert "isProtectedDataAvailable" in app
    assert "if mayWrite(protectedDataAvailable: protectedDataAvailable())" in send
    assert send.index("mayWrite(") < send.index("LockScreenActions.perform(")
    assert "sent = landed(result)" in send
    assert "if sent { settleTile(" in send


def test_the_verbs_are_the_banners_verbs():
    shared = INTENTS.read_text()
    actions = (IOS / "BobPhone" / "Actions.swift").read_text()
    verdict = re.search(r'static let permissionVerdictVerb = "(\w+)"', shared).group(1)
    dismiss = re.search(r'static let dismissVerb = "(\w+)"', shared).group(1)
    assert f'static let permissionVerdict = "{verdict}"' in actions
    assert f'static let dismiss = "{dismiss}"' in actions
    from dark_army_daemon import api_server
    assert verdict in api_server.ApiServer.LAN_ACTIONS and dismiss in api_server.ApiServer.LAN_ACTIONS
    assert verdict in api_server.ApiServer.REMOTE_ACTIONS and dismiss in api_server.ApiServer.REMOTE_ACTIONS


def test_the_write_runs_in_the_app_and_the_widget_holds_no_pairing():
    app = (IOS / "BobPhone" / "IntentWrite.swift").read_text()
    assert "LockScreenActions.perform(press)" in app
    stand_in = (IOS / "BobPhoneWidget" / "IntentWriteStandIn.swift").read_text()
    for word in ("Keychain", "SecItem", "URLSession", "PairingStore", "PhoneClient"):
        assert word not in stand_in.replace("`", ""), word
    # Compiled into the app and the widget, never a Keychain group.
    for ent in IOS.glob("**/*.entitlements"):
        assert "keychain-access-groups" not in ent.read_text(), ent.name


def test_the_controls_open_the_app_and_offer_no_write():
    text = (IOS / "BobPhoneWidget" / "NeedsYouControls.swift").read_text()
    assert text.count("@available(iOS 18.0, *)") >= 2
    assert "OpenURLIntent(FleetLinks.needsYouURL)" in text
    assert "OpenURLIntent(FleetLinks.newCardURL)" in text
    for intent in ("AllowAskIntent", "DenyAskIntent", "AcknowledgeAgentIntent"):
        assert intent not in text
    shared = (IOS / "Shared" / "FleetSummary.swift").read_text()
    assert 'URL(string: "bobphone://compose")' in shared
    router = (IOS / "BobPhone" / "Router.swift").read_text()
    assert 'url.host == "compose"' in router
