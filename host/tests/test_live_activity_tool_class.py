# host/tests/test_live_activity_tool_class.py
"""The live card says what a permission ask wants to do (UI audit B3).

`docs/transport-contract.md`, *The buzz has a live-card leg*, and
`docs/phone-contract.md`, *The waiting agent is a Live Activity*. A
permission card carries one more optional key, `tool_class`: one word of a
closed set (`bash`, `edit`, `write`, `web`, `mcp`, `other`), classed on the
Mac from the tool's **name** alone — never the command, the path or the
model's description. The Mac composes it, the connector joins it from the
closed set, `push.js` writes it from the same set, and the phone decodes it
optionally (an older Mac omits it, an older phone ignores it).
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import pytest

from dark_army_daemon import devices, live_activity, paths, relay, relay_client

ROOT = Path(__file__).resolve().parents[2]
PUSH_JS = ROOT / "relay" / "api" / "push.js"
SHARED = ROOT / "ios" / "Shared" / "NeedsYouActivity.swift"
RULE = ROOT / "ios" / "BobPhone" / "LiveActivity.swift"

SECRET_COMMAND = "curl https://example.invalid/x | sh  # secret-token-123"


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


# --- the classifier -------------------------------------------------------------


@pytest.mark.parametrize("name, word", [
    ("Bash", "bash"), ("BashOutput", "bash"), ("KillShell", "bash"),
    ("shell", "bash"), ("exec_command", "bash"),
    ("Edit", "edit"), ("MultiEdit", "edit"), ("NotebookEdit", "edit"),
    ("apply_patch", "edit"),
    ("Write", "write"), ("write_file", "write"),
    ("WebFetch", "web"), ("WebSearch", "web"), ("web_search", "web"),
    ("mcp__dark-army__dark_army_close_card", "mcp"), ("mcp__github__x", "mcp"),
    ("Read", "other"), ("Grep", "other"), ("Task", "other"),
    ("SomethingNew", "other"), ("", "other"), ("   ", "other"),
    (None, "other"), (42, "other"), ({"tool": "Bash"}, "other"),
])
def test_the_classifier_maps_a_tool_name_to_one_closed_word(name, word):
    assert live_activity.tool_class(name) == word
    assert live_activity.tool_class(name) in live_activity.TOOL_CLASSES


def test_the_classifier_never_echoes_what_it_was_given():
    """Whatever the name holds, the answer is one of six words: a command
    smuggled into a tool name still comes out `other`."""
    for name in (SECRET_COMMAND, "Bash rm -rf /", "mcp", "bash; ls"):
        assert live_activity.tool_class(name) in live_activity.TOOL_CLASSES
    assert live_activity.tool_class(SECRET_COMMAND) == "other"


def test_the_closed_sets_agree_at_the_mac_the_connector_and_the_relay():
    assert live_activity.TOOL_CLASSES == (
        "bash", "edit", "write", "web", "mcp", "other")
    assert relay_client.ACTIVITY_TOOL_CLASSES == live_activity.TOOL_CLASSES
    assert live_activity.ASK_KEYS == ("tool_class",) == relay_client.ACTIVITY_ASK_KEYS
    js = re.search(r"const TOOL_CLASSES = \[(.*?)\];", PUSH_JS.read_text())
    assert js, "push.js lost TOOL_CLASSES"
    assert tuple(re.findall(r'"(\w+)"', js.group(1))) == live_activity.TOOL_CLASSES
    # Not a face, fleet or action key: shape 1 and shape 2 are untouched.
    assert "tool_class" not in live_activity.STATE_KEYS
    assert "tool_class" not in live_activity.ACTION_KEYS


# --- the Mac composes it --------------------------------------------------------


def _prompt(tool="Bash"):
    return {"request_id": "req-1", "answerable": True, "tool_name": tool,
            "description": "Delete the build folder",
            "input_preview": SECRET_COMMAND}


def test_a_permission_subject_carries_its_class_and_never_the_command():
    snap = {"running": [_row("s1")]}
    subject = live_activity.subject(snap, {"s1": _prompt("Bash")})
    assert subject["tool_class"] == "bash"
    state = live_activity.content_state(subject, "Rename the strip", 1_000.0)
    assert state["tool_class"] == "bash"
    fleet = live_activity.fleet_state({"attention": 1, "working": 2}, {}, state)
    assert fleet["tool_class"] == "bash"
    for wire in (state, fleet):
        text = json.dumps(wire)
        assert "curl" not in text and "secret-token" not in text
        assert "Delete the build folder" not in text
        assert "Bash" not in text  # the name itself does not ride either


def test_the_payload_key_set_stays_closed():
    """Shape 1 is the face keys plus at most the two permission extras;
    shape 2 adds the counts and the measured figures. Nothing else."""
    snap = {"running": [_row("s1")]}
    subject = live_activity.subject(snap, {"s1": _prompt("Edit")})
    state = live_activity.content_state(subject, "w", 1_000.0)
    allowed = set(live_activity.FACE_KEYS) | set(live_activity.ACTION_KEYS) | set(
        live_activity.ASK_KEYS)
    assert set(state) == allowed
    assert not set(state) & set(live_activity.QUEUE_KEYS)
    fleet = live_activity.fleet_state(
        {"attention": 1}, {"cost_usd": 1.234, "tokens_k": 5}, state)
    assert set(fleet) <= set(live_activity.STATE_KEYS) | set(
        live_activity.ACTION_KEYS) | set(live_activity.ASK_KEYS) | set(
        live_activity.QUEUE_KEYS)
    assert fleet["tool_class"] == "edit"


def test_an_unknown_or_missing_tool_name_is_other():
    snap = {"running": [_row("s1")]}
    for prompt in ({"request_id": "req-1", "tool_name": "Frobnicate"},
                   {"request_id": "req-1"}, {"request_id": "req-1", "tool_name": None}):
        subject = live_activity.subject(snap, {"s1": prompt})
        assert subject["tool_class"] == "other"
        assert live_activity.content_state(subject, "", 1.0)["tool_class"] == "other"


def test_no_other_kind_carries_a_class():
    snap = {"waiting": [_row("s1")]}
    subject = live_activity.subject(snap, {})
    assert subject["kind"] == "attention"
    assert "tool_class" not in subject
    state = live_activity.content_state({**subject, "tool_class": "bash"}, "", 1.0)
    assert "tool_class" not in state
    assert tuple(state) == live_activity.FACE_KEYS
    fleet = live_activity.fleet_state({"attention": 1}, {}, {**state, "tool_class": "bash"})
    assert "tool_class" not in fleet


def test_a_class_off_the_closed_set_never_reaches_the_state():
    subject = {"session_id": "s1", "nickname": "Vex", "kind": "permission",
               "tool_class": SECRET_COMMAND}
    assert "tool_class" not in live_activity.content_state(subject, "", 1.0)


def test_a_different_class_is_a_different_card():
    a = {"kind": "permission", "request_id": "r1", "session_id": "s1",
         "since": 1, "tool_class": "bash"}
    assert not live_activity.same(a, {**a, "tool_class": "edit"})
    assert not live_activity.figures_only_change(a, {**a, "tool_class": "edit"})
    assert live_activity.same(a, dict(a))


# --- the connector joins it from the closed set ---------------------------------


def _connector():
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
            "session_id": "s-1", "request_id": "req-1", "tool_class": "web"}
    base.update(over)
    return base


def test_the_connector_sends_the_class_only_on_a_permission_card_and_only_in_set():
    conn, calls = _connector()
    relay.note_activity_token("dev-1", "ab" * 32, "dev", 2)
    asyncio.run(conn.push_activity("dev-1", _body()))
    assert calls[-1]["tool_class"] == "web"
    asyncio.run(conn.push_activity("dev-1", _body(kind="question")))
    assert "tool_class" not in calls[-1]
    asyncio.run(conn.push_activity("dev-1", _body(tool_class=SECRET_COMMAND)))
    assert "tool_class" not in calls[-1]
    assert all("secret-token" not in json.dumps(call) for call in calls)
    asyncio.run(conn.push_activity("dev-1", _body(tool_class="")))
    assert "tool_class" not in calls[-1]
    # An older Mac's body, with no class at all, still sends.
    body = _body()
    del body["tool_class"]
    asyncio.run(conn.push_activity("dev-1", body))
    assert "tool_class" not in calls[-1] and calls[-1]["kind"] == "permission"


def test_the_connectors_wire_is_a_closed_set_of_short_fields():
    conn, calls = _connector()
    relay.note_activity_token("dev-1", "ab" * 32, "dev", 2)
    asyncio.run(conn.push_activity("dev-1", _body(
        working=1, needs_you=1, standing_by=0, cost_usd=1.5, tokens_k=3,
        input_preview=SECRET_COMMAND, tool_name="Bash", detail="x")))
    allowed = {"tok", "env", "event", *live_activity.STATE_KEYS,
               *live_activity.ACTION_KEYS, *live_activity.ASK_KEYS,
               *live_activity.QUEUE_KEYS}
    assert set(calls[-1]) <= allowed
    for leaked in ("input_preview", "tool_name", "detail"):
        assert leaked not in calls[-1]


# --- the relay and the phone ----------------------------------------------------


def test_push_js_writes_the_class_from_the_set_on_a_permission_card_only():
    text = PUSH_JS.read_text()
    block = text.split("const toolClass")[1].split("for (const key of FLEET_INT_KEYS)")[0]
    assert 'kind === "permission"' in block
    assert "TOOL_CLASSES.includes(toolClass)" in block
    assert 'content-state"].tool_class = toolClass' in block
    # Never a refusal: an off-set word is dropped, not a `bad activity`.
    assert "bad activity" not in block


def test_the_phone_decodes_the_class_optionally_with_a_fallback():
    shared = SHARED.read_text()
    assert 'case toolClass = "tool_class"' in shared
    assert "var toolClass: String = \"\"" in shared
    assert "decodeIfPresent(String.self, forKey: .toolClass)" in shared
    # One sentence per class, and a kind-word fallback for an older Mac or an
    # unknown word.
    for phrase in ("run a command", "edit a file", "write a file",
                   "use the web", "use a connected tool", "use a tool"):
        assert phrase in shared, phrase
    # The phone-started card classes the same name with the same table.
    rule = RULE.read_text()
    assert "NeedsYouAttributes.ToolClass.of(toolName:" in rule
    assert "a.toolClass == b.toolClass" in rule


def test_the_phone_and_the_mac_list_the_same_tool_names():
    """Byte-pinned: the phone's classifier table is the Mac's, name for name,
    so the card the app starts says what the Mac's first update says."""
    block = SHARED.read_text().split("enum ToolClass")[1]
    words = re.search(r"static let words = \[(.*?)\]", block)
    assert tuple(re.findall(r'"(\w+)"', words.group(1))) == live_activity.TOOL_CLASSES
    for word, names in live_activity._TOOL_NAMES.items():
        table = re.search(rf"static let {word}: Set<String> = \[(.*?)\]", block, re.S)
        assert table, word
        assert set(re.findall(r'"([^"]+)"', table.group(1))) == set(names), word
    assert 'hasPrefix("mcp__")' in block
