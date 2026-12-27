# host/tests/test_setting_asks.py
"""Lead Agents proposing a Settings change, and opening a Settings row.

A proposal **changes nothing**: it is one line on Needs you, and the person's
press on Apply, in the panel, sends the row's own toggle. What is tested here
is that the closed list of six holds (the kill switch is refused in words),
that one switch has at most one proposal, that Dismiss and Apply end it, that
the Settings list Lead Agents reads is the panel's, that opening a row
happens only when the person is looking, and that nothing reaches a phone.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import channel_server as cs
from dark_army_daemon import daemon_handoff_verbs as hv
from dark_army_daemon import inbox_ack, setting_asks
from dark_army_daemon.api_server import ApiServer, DESK_TOKEN_REFUSAL, _Request
from dark_army_daemon.daemon import BobDaemon
from dark_army_menubar.app import BobCompanionApp

ROOT = Path(__file__).resolve().parents[2]
MISSION = "mission-session"


def _daemon(monkeypatch, caller=MISSION, focused=(MISSION,)):
    daemon = BobDaemon(headless=True)
    monkeypatch.setattr(daemon, "mission_snapshot",
                        lambda: {"session_id": MISSION})

    async def fresh(port):
        return caller

    monkeypatch.setattr(daemon, "_board_request_session_fresh", fresh)
    monkeypatch.setattr(daemon, "_panel_focused_sessions",
                        lambda: set(focused))
    events = []
    monkeypatch.setattr(daemon, "track_event",
                        lambda event, props=None, **kw: events.append(
                            (event, dict(props or {}))) or True)
    daemon._events = events
    return daemon


def _propose(daemon, setting, on, port=51000):
    return daemon._handle_setting_propose_request(
        {"type": "setting_propose_request", "port": port,
         "setting": setting, "on": on})


def _open(daemon, row, port=51000):
    return daemon._handle_setting_open_request(
        {"type": "setting_open_request", "port": port, "row": row})


def _entries(**on):
    """A small published Settings list: the six rows plus two the person keeps."""
    rows = [{"id": p.row_id, "title": p.phrase.capitalize(),
             "crumb": "Settings › Somewhere", "section": "general",
             "kind": "toggle", "on": on.get(p.id, False)}
            for p in setting_asks.PROPOSABLE]
    rows.append({"id": "toggle:kill_all", "title": "Kill switch",
                 "crumb": "Footer", "section": "footer", "kind": "toggle"})
    return rows


def _snapshot(daemon):
    return daemon.setting_asks_snapshot()


# -- the person's point of view ------------------------------------------------


@pytest.mark.asyncio
async def test_compact_cards_one_proposal_under_needs_you(monkeypatch):
    daemon = _daemon(monkeypatch)
    reply = await _propose(daemon, "board_compact", True)
    assert reply["ok"] is True
    state = ApiServer(daemon).state()
    proposals = state["setting_asks"]["proposals"]
    assert len(proposals) == 1
    one = proposals[0]
    assert one["sentence"] == "Turn showing the board as lines on?"
    assert one["row_id"] == "toggle:set_board_compact"
    assert one["action"] == "set_board_compact"
    first_id = one["id"]
    again = await _propose(daemon, "board_compact", True)
    assert again["ok"] is True
    proposals = _snapshot(daemon)["proposals"]
    assert len(proposals) == 1 and proposals[0]["id"] != first_id
    made = [p for e, p in daemon._events if e == "setting_proposal_made"]
    assert [m["status"] for m in made] == ["proposed", "replaced"]


@pytest.mark.asyncio
@pytest.mark.parametrize("asked", ["kill_switch", "kill_all"])
async def test_kill_switch_is_refused_in_words(monkeypatch, asked):
    daemon = _daemon(monkeypatch)
    reply = await _propose(daemon, asked, False)
    assert reply["ok"] is False
    assert "kill switch" in reply["detail"]
    assert "is not a setting Lead Agents may propose" in reply["detail"]
    assert _snapshot(daemon)["proposals"] == []
    assert daemon._events == [("setting_proposal_made", {
        "setting": "outside", "status": "refused",
        "reason": "outside_list"})]


@pytest.mark.asyncio
async def test_every_hands_only_and_phone_action_is_refused(monkeypatch):
    daemon = _daemon(monkeypatch)
    names = (set(setting_asks.HANDS_ONLY) | set(ApiServer.LAN_ACTIONS)
             | set(ApiServer.REMOTE_ACTIONS))
    assert names
    for name in sorted(names):
        reply = await _propose(daemon, name, True)
        assert reply["ok"] is False, name
    assert _snapshot(daemon)["proposals"] == []


def test_the_list_is_disjoint_from_every_other_door():
    actions = {p.action for p in setting_asks.PROPOSABLE}
    assert len(setting_asks.PROPOSABLE) == 6
    assert actions.isdisjoint(setting_asks.HANDS_ONLY)
    assert actions.isdisjoint(ApiServer.LAN_ACTIONS)
    assert actions.isdisjoint(ApiServer.REMOTE_ACTIONS)
    assert actions.isdisjoint(ApiServer.BOT_NEVER_ACTIONS)
    for action in actions:
        assert action in BobCompanionApp.PANEL_ACTIONS


@pytest.mark.asyncio
async def test_another_session_and_a_bad_value_are_refused(monkeypatch):
    daemon = _daemon(monkeypatch, caller="some-worker")
    reply = await _propose(daemon, "board_compact", True)
    assert reply["ok"] is False and "Lead Agents" in reply["detail"]
    assert daemon._events[-1][1]["reason"] == "not_mission"
    daemon = _daemon(monkeypatch)
    for bad in ("yes", 1, None):
        reply = await _propose(daemon, "board_compact", bad)
        assert reply["ok"] is False, bad
    assert daemon._events[-1][1]["reason"] == "bad_value"
    assert _snapshot(daemon)["proposals"] == []


@pytest.mark.asyncio
async def test_already_set_is_refused_only_once_a_list_is_held(monkeypatch):
    daemon = _daemon(monkeypatch)
    ok = await _propose(daemon, "board_compact", True)
    assert ok["ok"] is True, "no list yet is not a refusal"
    await daemon.drop_setting_proposal("board_compact", "dismissed")
    await daemon.note_settings_inventory(_entries(board_compact=True), "d1")
    reply = await _propose(daemon, "board_compact", True)
    assert reply["ok"] is False and "already on" in reply["detail"]
    assert daemon._events[-1][1]["reason"] == "already_set"
    off = await _propose(daemon, "board_compact", False)
    assert off["ok"] is True


@pytest.mark.asyncio
async def test_an_expired_proposal_is_not_published_and_closes_expired(
        monkeypatch):
    daemon = _daemon(monkeypatch)
    await _propose(daemon, "board_compact", True)
    daemon._setting_proposals["board_compact"]["asked_at"] = (
        time.time() - setting_asks.PROPOSAL_TTL_SECONDS - 5)
    assert _snapshot(daemon)["proposals"] == []
    assert daemon._inbox_live("g:board_compact") is None
    await _propose(daemon, "cyber_cursor", True)
    closed = [p for e, p in daemon._events if e == "setting_proposal_closed"]
    assert closed == [{"setting": "board_compact", "outcome": "expired",
                       "duration_seconds": 3600}]


@pytest.mark.asyncio
async def test_dismiss_drops_the_proposal_and_a_stale_fp_is_refused(
        monkeypatch):
    daemon = _daemon(monkeypatch)
    daemon._inbox_acks = inbox_ack.InboxAckStore()
    await _propose(daemon, "board_compact", True)
    key = "g:board_compact"
    assert key in daemon._inbox_live_keys()
    kind, fp = daemon._inbox_live(key)
    assert kind == "setting_proposed"
    proposal_id = _snapshot(daemon)["proposals"][0]["id"]
    assert fp == inbox_ack.fingerprint("setting_proposed", proposal_id)
    ok, detail = await daemon.ack_inbox(key, kind, "setting_proposed:stale")
    assert ok is False and detail == inbox_ack.INBOX_ACK_STALE_REFUSAL
    ok, _ = await daemon.ack_inbox(key, kind, fp)
    assert ok is True
    assert _snapshot(daemon)["proposals"] == []
    closed = [p for e, p in daemon._events if e == "setting_proposal_closed"]
    assert closed[-1]["outcome"] == "dismissed"
    assert closed[-1]["setting"] == "board_compact"


@pytest.mark.asyncio
async def test_apply_drops_on_the_right_id_and_a_wrong_id_drops_nothing(
        monkeypatch):
    daemon = _daemon(monkeypatch)
    await _propose(daemon, "board_compact", True)
    proposal_id = _snapshot(daemon)["proposals"][0]["id"]
    ok, _ = await daemon.apply_setting_proposal("board_compact", "wrong")
    assert ok is False and len(_snapshot(daemon)["proposals"]) == 1
    ok, _ = await daemon.apply_setting_proposal("board_compact", proposal_id)
    assert ok is True and _snapshot(daemon)["proposals"] == []
    closed = [p for e, p in daemon._events if e == "setting_proposal_closed"]
    assert closed[-1]["outcome"] == "applied"


@pytest.mark.asyncio
async def test_a_list_showing_the_value_already_set_drops_it_as_matched(
        monkeypatch):
    daemon = _daemon(monkeypatch)
    await _propose(daemon, "board_compact", True)
    await daemon.note_settings_inventory(_entries(board_compact=False), "d1")
    assert len(_snapshot(daemon)["proposals"]) == 1
    await daemon.note_settings_inventory(_entries(board_compact=True), "d2")
    assert _snapshot(daemon)["proposals"] == []
    closed = [p for e, p in daemon._events if e == "setting_proposal_closed"]
    assert closed[-1]["outcome"] == "matched"


# -- the list Lead Agents reads ----------------------------------------------


def test_clean_inventory_drops_clamps_and_caps():
    raw = [{"id": "a", "title": "A", "crumb": "c", "section": "general",
            "kind": "toggle", "on": True},
           {"id": "b", "title": "B", "crumb": "c", "section": "general",
            "kind": "spaceship"},
           {"id": "c", "title": "C", "crumb": "c", "section": "nowhere",
            "kind": "toggle"},
           {"id": "x" * 500, "title": "T" * 500, "crumb": "k" * 500,
            "section": "footer", "kind": "pick", "on": "yes"},
           "not a dict", {"id": "", "title": "T", "section": "general",
                          "kind": "toggle"}]
    clean = setting_asks.clean_inventory(raw)
    assert [e["id"][:1] for e in clean] == ["a", "x"]
    assert clean[0]["on"] is True
    assert len(clean[1]["id"]) == setting_asks.MAX_ID_CHARS
    assert len(clean[1]["title"]) == setting_asks.MAX_TITLE_CHARS
    assert len(clean[1]["crumb"]) == setting_asks.MAX_CRUMB_CHARS
    assert "on" not in clean[1]
    many = [{"id": f"r{i}", "title": "t", "section": "general",
             "kind": "toggle"} for i in range(900)]
    assert len(setting_asks.clean_inventory(many)) == 400
    assert setting_asks.clean_inventory("nope") == []


@pytest.mark.asyncio
async def test_the_list_is_404_before_an_inventory_and_marks_the_six(
        monkeypatch):
    daemon = _daemon(monkeypatch)
    server = ApiServer(daemon)
    request = _Request("GET", "/api/settings-list", {}, {}, b"")
    status, ctype, body = server._route(request)
    assert status == 404 and ctype.startswith("text/plain")
    await daemon.note_settings_inventory(
        setting_asks.clean_inventory(_entries()), "d1")
    status, ctype, body = server._route(request)
    text = body.decode()
    assert status == 200 and ctype == "text/plain; charset=utf-8"
    assert "may propose" in text.splitlines()[0]
    compact = next(l for l in text.splitlines() if "set_board_compact" in l)
    assert "[may propose: board_compact]" in compact and "— off" in compact
    kill = next(l for l in text.splitlines() if "kill_all" in l)
    assert "may propose" not in kill


# -- opening a row ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_open_is_refused_for_a_stranger_no_list_and_an_unknown_row(
        monkeypatch):
    stranger = _daemon(monkeypatch, caller="some-worker")
    assert (await _open(stranger, "toggle:set_board_compact"))["ok"] is False
    daemon = _daemon(monkeypatch)
    reply = await _open(daemon, "toggle:set_board_compact")
    assert reply["ok"] is False
    assert daemon._events[-1] == ("settings_row_opened", {
        "outcome": "no_list", "section": "unknown"})
    await daemon.note_settings_inventory(_entries(), "d1")
    reply = await _open(daemon, "toggle:nothing")
    assert reply["ok"] is False
    assert daemon._events[-1][1]["outcome"] == "unknown_row"
    assert not getattr(daemon, "_settings_open", None)


@pytest.mark.asyncio
async def test_open_when_not_looking_says_where_and_opens_nothing(monkeypatch):
    daemon = _daemon(monkeypatch, focused=())
    await daemon.note_settings_inventory(_entries(), "d1")
    reply = await _open(daemon, "toggle:set_notification_sound")
    assert reply["ok"] is True and reply["opened"] is False
    assert "Settings › Somewhere" in reply["detail"]
    assert not getattr(daemon, "_settings_open", None)
    assert _snapshot(daemon)["open"] == {}
    assert daemon._events[-1][1]["outcome"] == "not_showing"


@pytest.mark.asyncio
async def test_open_when_looking_steps_the_serial_once_per_two_seconds(
        monkeypatch):
    daemon = _daemon(monkeypatch)
    await daemon.note_settings_inventory(_entries(), "d1")
    reply = await _open(daemon, "toggle:set_notification_sound")
    assert reply["ok"] is True and reply["opened"] is True
    opened = _snapshot(daemon)["open"]
    first = opened["serial"]
    assert opened["row_id"] == "toggle:set_notification_sound"
    await _open(daemon, "toggle:set_notification_sound")
    assert _snapshot(daemon)["open"]["serial"] == first
    daemon._settings_open = dict(daemon._settings_open,
                                 at=time.time() - 5)
    await _open(daemon, "toggle:set_cyber_cursor")
    assert _snapshot(daemon)["open"]["serial"] == first + 1
    assert daemon._events[-1][1]["outcome"] == "opened"


@pytest.mark.asyncio
async def test_a_different_row_inside_two_seconds_replaces_the_request(
        monkeypatch):
    daemon = _daemon(monkeypatch)
    await daemon.note_settings_inventory(_entries(), "d1")
    await _open(daemon, "toggle:set_notification_sound")
    first = _snapshot(daemon)["open"]["serial"]
    reply = await _open(daemon, "toggle:set_cyber_cursor")
    assert reply["opened"] is True
    opened = _snapshot(daemon)["open"]
    assert opened["row_id"] == "toggle:set_cyber_cursor"
    assert opened["serial"] == first + 1
    await _open(daemon, "toggle:set_cyber_cursor")
    assert _snapshot(daemon)["open"]["serial"] == first + 1


@pytest.mark.asyncio
async def test_the_serial_after_a_daemon_restart_exceeds_the_one_before(
        monkeypatch):
    before = _daemon(monkeypatch)
    await before.note_settings_inventory(_entries(), "d1")
    await _open(before, "toggle:set_cyber_cursor")
    old = _snapshot(before)["open"]["serial"]
    time.sleep(0.01)
    after = _daemon(monkeypatch)
    await after.note_settings_inventory(_entries(), "d1")
    await _open(after, "toggle:set_cyber_cursor")
    assert _snapshot(after)["open"]["serial"] > old


# -- doors -----------------------------------------------------------------------


def _post(action, token=None, origin=None, **fields):
    headers = {"content-type": "application/json"}
    if token:
        headers["x-bob-token"] = token
    if origin:
        headers["origin"] = origin
    return _Request("POST", "/api/action", {}, headers,
                    json.dumps({"action": action, **fields}).encode())


def _server(daemon):
    server = ApiServer(daemon)
    server.token = "desk-secret"
    server.session_token = "session-secret"
    return server


def test_the_section_and_the_verbs_stay_off_every_phone_door(monkeypatch):
    daemon = _daemon(monkeypatch)
    state = ApiServer(daemon).state()
    assert "setting_asks" in state
    assert "setting_asks" not in api_mod.phone_picture(state)
    for action in ApiServer.SETTING_ACTIONS:
        assert action not in ApiServer.LAN_ACTIONS
        assert action not in ApiServer.REMOTE_ACTIONS
        assert action not in api_mod.SESSION_ACTIONS
    assert "/api/settings-list" not in api_mod.SESSION_READS


def test_a_request_without_the_desk_token_gets_403(monkeypatch):
    server = _server(_daemon(monkeypatch))
    for token in (None, "session-secret"):
        request = _post("settings_inventory", token, entries=[], digest="x")
        assert server._setting_request(request) is None
        status, _ctype, body = server._route(request)
        assert status == 403
        if token:
            assert json.loads(body)["detail"] == DESK_TOKEN_REFUSAL
    assert server._setting_request(
        _post("settings_inventory", "desk-secret", "http://evil.example")) is None
    assert server._setting_request(
        _post("settings_inventory", "desk-secret")) is not None


@pytest.mark.asyncio
async def test_the_inventory_post_and_apply_post_reach_the_daemon(monkeypatch):
    daemon = _daemon(monkeypatch)
    server = _server(daemon)
    await _propose(daemon, "board_compact", True)
    proposal_id = _snapshot(daemon)["proposals"][0]["id"]
    action, payload = server._setting_request(_post(
        "settings_inventory", "desk-secret",
        entries=_entries(board_compact=False), digest="abc"))
    status, _c, _b = await server._setting_action(action, payload)
    assert status == 200
    assert _snapshot(daemon)["inventory_digest"] == "abc"
    action, payload = server._setting_request(_post(
        "setting_proposal_apply", "desk-secret",
        setting="board_compact", proposal_id="nope"))
    status, _c, body = await server._setting_action(action, payload)
    assert status == 409
    action, payload = server._setting_request(_post(
        "setting_proposal_apply", "desk-secret",
        setting="board_compact", proposal_id=proposal_id))
    status, _c, body = await server._setting_action(action, payload)
    assert status == 200 and json.loads(body)["ok"] is True
    assert _snapshot(daemon)["proposals"] == []


# -- the channel -----------------------------------------------------------------


def test_the_claude_list_carries_the_two_verbs_and_codex_has_neither():
    # The exhaustive order is `test_channel.py`'s; here the pair sits
    # together (the pilot lessons' two verbs follow it).
    claude = [t["name"] for t in cs.tools_for_host(cs.HOST_CLAUDE)]
    at = claude.index("dark_army_propose_setting")
    assert claude[at:at + 2] == ["dark_army_propose_setting",
                                 "dark_army_open_setting"]
    codex = [t["name"] for t in cs.tools_for_host(cs.HOST_CODEX)]
    assert not any("setting" in name for name in codex)
    schema = next(t for t in cs.tools_for_host(cs.HOST_CLAUDE)
                  if t["name"].endswith("propose_setting"))["inputSchema"]
    assert "enum" not in schema["properties"]["setting"]
    assert schema["required"] == ["setting", "on"]


def _channel(reply):
    server = cs.ChannelServer.__new__(cs.ChannelServer)
    server.port = 51000
    seen = []

    def call_daemon(message):
        seen.append(message)
        return reply

    server.call_daemon = call_daemon
    server._seen = seen
    return server


def test_a_refusal_passes_through_verbatim_with_is_error():
    detail = setting_asks.OUTSIDE_LIST_REFUSAL.format(asked="kill_switch")
    server = _channel({"ok": False, "detail": detail})
    result = server._call_propose_setting({"setting": "kill_switch",
                                           "on": False})
    assert result["isError"] is True
    assert result["content"][0]["text"] == detail
    assert server._seen[0]["type"] == "setting_propose_request"


def test_the_channel_refuses_an_empty_setting_and_a_non_bool_locally():
    server = _channel({"ok": True})
    assert server._call_propose_setting({"setting": "", "on": True})["isError"]
    assert server._call_propose_setting(
        {"setting": "board_compact", "on": "yes"})["isError"]
    assert server._call_open_setting({"row": ""})["isError"]
    assert server._seen == []


# -- the Swift twin --------------------------------------------------------------


def test_the_swift_twin_pins_the_list_byte_for_byte():
    text = (ROOT / "panel" / "Sources" / "BobPanel"
            / "SettingProposalRules.swift").read_text()
    pairs = re.findall(r'Entry\(id: "(\w+)", action: "(\w+)"\)', text)
    assert pairs == [(p.id, p.action) for p in setting_asks.PROPOSABLE]
    sentence = setting_asks.sentence(setting_asks.PROPOSABLE[0], True)
    assert sentence == "Turn showing the board as lines on?"


def test_nothing_in_the_ios_tree_knows_the_verbs():
    names = ("setting_asks", "setting_proposed", "propose_setting")
    for path in (ROOT / "ios").rglob("*.swift"):
        body = path.read_text(errors="ignore")
        assert not any(name in body for name in names), path


def test_comm_states_mission_control_while_it_draws_as_a_chat():
    """`comm_chat` is on by default, and `open_setting` asks
    `_panel_focused_sessions()`, which only the `panel_terminal` heartbeat
    feeds. The chat branch must beat too, or every default Mac answers
    `not_showing` and no row ever opens."""
    rail = (ROOT / "panel/Sources/BobPanel/CommRail.swift").read_text()
    chat = rail[rail.index("if showsChat {\n                        MissionChatPane"):]
    chat = chat[:chat.index("} else {")]
    assert "MissionFocusHeartbeat(session: activeSession" in chat
    beat = (ROOT / "panel/Sources/BobPanel/MissionFocusHeartbeat.swift").read_text()
    assert "TellsTerminalBeat(session: session, kind: .chat" in beat
    voice = (ROOT / "panel/Sources/BobPanel/TerminalBeat.swift").read_text()
    assert 'Panel.send(action: "panel_terminal", value: $0)' in voice


def test_the_brief_keeps_the_settings_section_whole():
    """The Settings section is its own heading and does not split the
    instruction list: the push/commit rules stay under *How you act*."""
    brief = (ROOT / "docs/mission-control-brief.md").read_text()
    act = brief.index("## How you act on an instruction")
    settings = brief.index(
        "## Settings: press on a hand-off, propose otherwise")
    never = brief.index("- **Never** push, tag, install or release")
    assert act < never < settings


@pytest.mark.asyncio
async def test_the_chiefs_rebuild_switch_cannot_be_proposed(monkeypatch):
    daemon = _daemon(monkeypatch)
    assert "set_chief_rebuilds" in setting_asks.HANDS_ONLY
    assert "set_chief_rebuilds" not in ApiServer.LAN_ACTIONS
    reply = await _propose(daemon, "set_chief_rebuilds", False)
    assert reply["ok"] is False
    assert _snapshot(daemon)["proposals"] == []


@pytest.mark.asyncio
async def test_the_fast_track_switch_cannot_be_proposed(monkeypatch):
    daemon = _daemon(monkeypatch)
    assert "set_fast_track" in setting_asks.HANDS_ONLY
    assert "set_fast_track" not in ApiServer.LAN_ACTIONS
    reply = await _propose(daemon, "set_fast_track", True)
    assert reply["ok"] is False
    assert _snapshot(daemon)["proposals"] == []


# -- a change the person asked for is pressed, in every text that says so --------


def _flat(text):
    return " ".join(text.split())


def _between(path, start, end):
    """One part of a document, from `start` to the next `end`."""
    body = (ROOT / path).read_text()
    at = body.find(start)
    if at < 0:
        return ""
    stop = body.find(end, at + len(start))
    return _flat(body[at:stop if stop >= 0 else len(body)])


def _chief_brief():
    return _between("docs/chief-agent-brief.md", "- **Settings**", "\n- **")


def _lead_brief():
    return _between("docs/mission-control-brief.md", "## Settings", "\n## ")


def _chief_doc():
    return _between("docs/chief-agent.md",
                    "*A setting the person asked for*", "\n\n")


def _handoff_description():
    tool = cs.HANDOFF_TOOL
    return _flat(tool["name"] + " " + tool["description"])


#: name -> (the text, the tool it names, the words that say the person asked)
RULE_TEXTS = {
    "chief_brief": (_chief_brief, ("dark_army_delegate",
                                   "/api/settings-list"),
                    ("asks for a setting", "words quoted")),
    "lead_brief": (_lead_brief, ("dark_army_handoff_action",),
                   ("quotes the person asking",)),
    "list_rule": (lambda: setting_asks.LIST_RULE,
                  ("dark_army_handoff_action",),
                  ("quotes the person asking",)),
    "refusal": (lambda: setting_asks.OUTSIDE_LIST_REFUSAL,
                ("dark_army_handoff_action",),
                ("Chief Agent hand-off", "quotes the person asking")),
    "propose_tool": (lambda: _flat(cs.PROPOSE_SETTING_TOOL["description"]),
                     ("dark_army_handoff_action",),
                     ("the person asked for",)),
    "handoff_tool": (_handoff_description, ("dark_army_handoff_action",),
                     ("quotes the person asking",)),
    "chief_doc": (_chief_doc, ("dark_army_delegate",
                               "dark_army_handoff_action"),
                  ("person asked", "quot")),
}


@pytest.mark.parametrize("name", list(RULE_TEXTS))
def test_a_setting_asked_for_is_pressed_on_a_hand_off(name):
    read, tools, asked = RULE_TEXTS[name]
    text = read()
    for wanted in tools + asked:
        assert wanted in text, (name, wanted)


def test_no_text_still_says_every_other_setting_is_only_the_persons():
    old = ("everything else is the person's to change",
           "can never change one yourself", "propose, never set",
           "Security and Devices pages")
    texts = {name: entry[0]() for name, entry in RULE_TEXTS.items()}
    for path in ("docs/chief-agent-brief.md", "docs/mission-control-brief.md",
                 "docs/chief-agent.md", "docs/channel-tools.md",
                 "host/dark_army_daemon/daemon_handoff_verbs.py"):
        texts[path] = _flat((ROOT / path).read_text())
    for name, text in texts.items():
        for sentence in old:
            assert sentence not in text, (name, sentence)


def test_every_guarded_page_is_named_where_the_rule_is_read():
    texts = (_lead_brief(), _handoff_description(),
             _flat((ROOT / "docs/chief-agent.md").read_text()))
    assert hv.GUARDED_SETTING_SECTIONS
    for text in texts:
        for page in hv.GUARDED_SETTING_SECTIONS:
            assert page.capitalize() in text, page


@pytest.mark.asyncio
async def test_the_chief_agents_own_tab_may_propose_and_open(monkeypatch):
    """His tab is one of Lead Agents' tabs, so the brief may send him to
    propose or open a row himself."""
    tabs = {"session_id": MISSION,
            "tabs": [{"session_id": "chief-tab", "chief": True}]}
    for caller, answered in (("chief-tab", True), ("stranger", False)):
        daemon = _daemon(monkeypatch, caller=caller, focused=(caller,))
        monkeypatch.setattr(daemon, "mission_snapshot", lambda: tabs)
        await daemon.note_settings_inventory(_entries(), "d1")
        proposed = await _propose(daemon, "board_compact", True)
        opened = await _open(daemon, "toggle:set_cyber_cursor")
        assert proposed["ok"] is answered, caller
        assert opened["ok"] is answered, caller
