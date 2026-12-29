# host/tests/test_phone_parity_verbs.py
"""The phone-and-Mac parity verbs of 3 Dec 2026 (`plans/2026-12-03-phone-mac-parity-verbs.md`).

`spawn_terminal`, `wrap_up`, `board_reorder`, `board_accept_outcome`,
`board_request_revision` and `mission_tab_rename` are on both phone tuples,
each chosen on its own line, routed by the same helpers the Mac's panel
reaches, accepted at home and away behind the lease, and refused for a phone
that is not paired. The phone sources are pinned as text beside them.

Seams, named per test: the class attributes; `_sealed_run` / `_remote_run`
over a stub daemon; the sealed home door end to end for the unpaired case;
`_pipeline_writable`; the phone and panel sources as text.
"""

from __future__ import annotations

import asyncio
import json
import socket
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import command_receipts, devices, lan_hosts, paths, relay
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.daemon import BobDaemon
from tests.free_ports import free_ports
from tests.pake_pair import pair_typed

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
API = ROOT / "host" / "dark_army_daemon" / "api_server.py"

VERBS = ("spawn_terminal", "wrap_up", "board_reorder",
         "board_accept_outcome", "board_request_revision",
         "mission_tab_rename")
BOARD_VERBS = ("board_reorder", "board_accept_outcome", "board_request_revision")


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


@pytest.fixture(autouse=True)
def _ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "DEVICES_PATH", tmp_path / "devices.json")
    monkeypatch.setattr(paths, "RELAY_PATH", tmp_path / "relay.json")
    monkeypatch.setattr(paths, "STATE_DIR", tmp_path / "state")
    devices.reset()
    relay.reset()
    yield
    devices.reset()
    relay.reset()


class _Daemon(SimpleNamespace):
    """Records each verb's arguments; answers like the real one."""

    def __init__(self):
        super().__init__(calls=[])

    async def open_adhoc_terminal(self, root, tool):
        self.calls.append(("spawn", root, tool))
        return True, "handle-9f3a"

    async def close_session_terminal(self, session_id, **kw):
        self.calls.append(("wrap_up", session_id, kw))
        return True, ""

    async def wrap_up_or_close_session(self, session_id, **kw):
        raise AssertionError("the phone's wrap_up never takes the /clear route")

    async def reorder_card(self, card_id, column, before_id, **kw):
        self.calls.append(("reorder", card_id, column, before_id))
        return {"id": card_id}, ""

    async def decide_card_outcome(self, card_id, revision, key, evidence, *, accept):
        self.calls.append(("decide", card_id, revision, key, evidence, accept))
        return {"revision": (revision or 0) + 1}, ""

    async def rename_mission_tab(self, tab, name):
        self.calls.append(("rename", tab, name))
        return True, ""

    def chief_queue_snooze(self, ask_id="", choice="", surface="mac"):
        self.calls.append(("snooze", ask_id, choice, surface))
        return True, ""


def _server(daemon) -> ApiServer:
    srv = object.__new__(ApiServer)
    srv._daemon = daemon
    srv._receipts = command_receipts.CommandReceipts()
    return srv


def _home(srv, payload, device_id="phone"):
    return asyncio.run(srv._sealed_run(
        "action", payload, device_id, actions=ApiServer.LAN_ACTIONS,
        check_lease=False, record=False))


def _away(srv, payload, device_id="phone"):
    return asyncio.run(srv._remote_run("action", payload, device_id))


def _arm_lease(device_id="phone") -> None:
    relay.create_channel(device_id)
    relay.note_lan_proof(device_id)
    assert relay.lease_valid(device_id)


PAYLOADS = {
    "spawn_terminal": {"action": "spawn_terminal", "root": "/p", "tool": "claude"},
    "wrap_up": {"action": "wrap_up", "session_id": "s1", "by_person": "1"},
    "board_reorder": {"action": "board_reorder", "card_id": "c1",
                      "column_name": "backlog", "before_id": "c0"},
    "board_accept_outcome": {"action": "board_accept_outcome", "card_id": "c1",
                             "expected_outcome_revision": "3",
                             "request_key": "k1", "evidence": "it shipped"},
    "board_request_revision": {"action": "board_request_revision",
                               "card_id": "c1",
                               "expected_outcome_revision": "3",
                               "request_key": "k2", "evidence": "not yet"},
    "mission_tab_rename": {"action": "mission_tab_rename", "tab": "t2",
                           "name": "ops"},
    "autopilot_fix": {"action": "autopilot_fix", "goal": "g1"},
    "chief_queue_snooze": {"action": "chief_queue_snooze", "id": "ab12",
                           "choice": "hour"},
    "board_decision_answer": {"action": "board_decision_answer",
                              "card_id": "c1", "answer": "keep it",
                              "expected_decision_question": "Keep it?"},
}


# --- the two lists ----------------------------------------------------------


def test_each_verb_is_chosen_once_on_both_lists_and_remote_stays_within_lan():
    for verb in VERBS:
        assert ApiServer.LAN_ACTIONS.count(verb) == 1, verb
        assert ApiServer.REMOTE_ACTIONS.count(verb) == 1, verb
    for verb in BOARD_VERBS:
        assert verb in ApiServer._LAN_BOARD, verb
        assert verb in ApiServer.BOARD_ACTIONS, verb
    for verb in ("spawn_terminal", "wrap_up", "mission_tab_rename"):
        assert verb not in ApiServer._LAN_BOARD, verb
        assert verb not in ApiServer.BOARD_ACTIONS, verb


def test_the_lan_block_still_holds_no_parenthesis():
    body = _read(API).split("LAN_ACTIONS = (", 1)[1].split("\n    )\n", 1)[0]
    for verb in VERBS:
        assert f'"{verb}"' in body
    assert "(" not in body


# --- accepted at home and away ----------------------------------------------


@pytest.mark.parametrize("verb", VERBS)
def test_every_verb_is_accepted_at_home_and_routed_to_the_daemon(verb):
    daemon = _Daemon()
    srv = _server(daemon)
    status, _, body = _home(srv, dict(PAYLOADS[verb]))
    assert status == 200, body
    assert len(daemon.calls) == 1


@pytest.mark.parametrize("verb", VERBS)
def test_every_verb_is_accepted_away_inside_a_live_lease(verb):
    daemon = _Daemon()
    srv = _server(daemon)
    _arm_lease()
    status, _, body = _away(srv, dict(PAYLOADS[verb]))
    assert status == 200, body
    assert len(daemon.calls) == 1


def test_the_arguments_reach_the_daemon_as_the_panel_sends_them():
    daemon = _Daemon()
    srv = _server(daemon)
    for verb in VERBS:
        assert _home(srv, dict(PAYLOADS[verb]))[0] == 200
    kinds = {c[0]: c for c in daemon.calls}
    assert kinds["spawn"][1:] == ("/p", "claude")
    assert kinds["wrap_up"][1] == "s1" and kinds["wrap_up"][2] == {"by_person": True}
    assert kinds["reorder"][1:] == ("c1", "backlog", "c0")
    decides = [c for c in daemon.calls if c[0] == "decide"]
    assert [c[-1] for c in decides] == [True, False]
    assert decides[0][2] == 3 and decides[0][3] == "k1" and decides[0][4] == "it shipped"
    assert kinds["rename"][1:] == ("t2", "ops")


def test_the_phones_wrap_up_is_a_persons_close_whatever_the_payload_says():
    """Seam: `_lan_run` hands `wrap_up` to the `close_terminal` handler with
    `by_person` on, with or without the field."""
    daemon = _Daemon()
    srv = _server(daemon)
    assert _home(srv, {"action": "wrap_up", "session_id": "s1"})[0] == 200
    assert daemon.calls == [("wrap_up", "s1", {"by_person": True})]


def test_the_phones_wrap_up_never_types_clear_and_refuses_a_running_session(
        real_daemon, monkeypatch):
    """Seam: the real daemon behind `_sealed_run`. The close is
    `close_session_terminal`, whose stopped gate is on; a refusal comes back
    in words and neither `wrap_up_session` (the `/clear` typer) nor
    `wrap_up_or_close_session` is ever reached."""
    typed, fallback, seen = [], [], []

    async def refuse(session_id, **kw):
        seen.append(kw)
        return False, "that session is still working"

    async def no_clear(session_id):
        typed.append(session_id)
        return True, ""

    async def no_fallback(session_id):
        fallback.append(session_id)
        return True, ""

    monkeypatch.setattr(real_daemon, "close_session_terminal", refuse)
    monkeypatch.setattr(real_daemon, "wrap_up_session", no_clear)
    monkeypatch.setattr(real_daemon, "wrap_up_or_close_session", no_fallback)
    srv = _server(real_daemon)
    status, _, body = _home(srv, {"action": "wrap_up", "session_id": "s1"})
    assert status == 409
    assert json.loads(body)["detail"] == "that session is still working"
    assert typed == [] and fallback == []
    assert seen == [{"by_person": True}], "check_stopped keeps its default: on"


def test_the_real_close_keeps_its_stopped_gate_for_the_phone(real_daemon):
    import inspect
    sig = inspect.signature(BobDaemon.close_session_terminal)
    assert sig.parameters["check_stopped"].default is True


def test_the_terminal_handle_never_crosses_a_sealed_door():
    daemon = _Daemon()
    srv = _server(daemon)
    status, _, body = _home(srv, dict(PAYLOADS["spawn_terminal"]))
    assert status == 200
    assert json.loads(body) == {"ok": True, "detail": "started"}
    assert b"handle-9f3a" not in body


def test_malformed_payloads_are_400_and_reach_nothing():
    daemon = _Daemon()
    srv = _server(daemon)
    for payload in ({"action": "spawn_terminal", "root": 5, "tool": "claude"},
                    {"action": "spawn_terminal", "tool": "claude"},
                    {"action": "wrap_up"},
                    {"action": "wrap_up", "session_id": ["x"]}):
        status, _, _ = _home(srv, payload)
        assert status in (400, 409), payload
    assert daemon.calls == []


# --- refused ----------------------------------------------------------------


def test_the_work_verbs_are_refused_away_once_the_lease_has_lapsed(monkeypatch):
    daemon = _Daemon()
    srv = _server(daemon)
    _arm_lease()
    monkeypatch.setattr(relay, "lease_valid", lambda _device: False)
    for verb in VERBS:
        status, _, body = _away(srv, dict(PAYLOADS[verb]))
        assert status == 403, verb
        assert json.loads(body)["detail"] == relay.LEASE_REFUSAL
    assert daemon.calls == []


def test_a_verb_off_the_away_list_404s_even_inside_a_live_lease(monkeypatch):
    daemon = _Daemon()
    srv = _server(daemon)
    _arm_lease()
    saved = ApiServer.REMOTE_ACTIONS
    monkeypatch.setattr(ApiServer, "REMOTE_ACTIONS",
                        tuple(v for v in saved if v not in VERBS))
    for verb in VERBS:
        assert _away(srv, dict(PAYLOADS[verb]))[0] == 404, verb
    assert daemon.calls == []


BOT_NEVER = ("board_accept_outcome", "board_request_revision", "spawn_terminal",
             "autopilot_fix", "board_decision_answer")


def _bot_with_write_on() -> str:
    relay.create_channel("bot")
    ok, detail = relay.set_bot_access("bot", "write", "1h")
    assert ok, detail
    assert devices.is_bot("bot") and relay.bot_grant_valid("bot", "write")
    return "bot"


@pytest.mark.parametrize("verb", BOT_NEVER)
def test_the_paired_bot_is_refused_the_never_verbs_with_write_on_at_home(verb):
    daemon = _Daemon()
    srv = _server(daemon)
    bot = _bot_with_write_on()
    status, _, body = _home(srv, dict(PAYLOADS[verb]), device_id=bot)
    assert status == 403, body
    assert json.loads(body)["detail"] == api_mod.BOT_NEVER_REFUSAL
    assert daemon.calls == []


@pytest.mark.parametrize("verb", BOT_NEVER)
def test_the_paired_bot_is_refused_the_never_verbs_with_write_on_away(verb):
    daemon = _Daemon()
    srv = _server(daemon)
    bot = _bot_with_write_on()
    status, _, body = _away(srv, dict(PAYLOADS[verb]), device_id=bot)
    assert status == 403, body
    assert json.loads(body)["detail"] == api_mod.BOT_NEVER_REFUSAL
    assert daemon.calls == []


def test_the_refusal_is_the_senders_identity_never_a_payload_name():
    daemon = _Daemon()
    srv = _server(daemon)
    _bot_with_write_on()
    payload = dict(PAYLOADS["spawn_terminal"], device_id="phone", bot="no")
    assert _home(srv, payload, device_id="bot")[0] == 403
    # A phone is untouched, and the bot keeps the verbs it was already given.
    assert _home(srv, dict(PAYLOADS["spawn_terminal"]), device_id="phone")[0] == 200
    assert _home(srv, dict(PAYLOADS["board_reorder"]), device_id="bot")[0] == 200


def test_the_bot_never_list_is_exactly_these_four():
    # Plus the three account dials (13 Dec 2026): which account bills is a
    # person's call (`test_account_dials_door.py`), and the Scouting page's
    # three writes (16 Dec 2026, `test_scouting_api.py`): what to scout and
    # which ideas to plan or drop is a person's decision.
    assert ApiServer.BOT_NEVER_ACTIONS == frozenset(BOT_NEVER) | {
        "set_launch_account_choice", "set_account_thresholds",
        "set_account_handoff", "scouting_add", "scouting_plan",
        "scouting_delete",
        # Magpie on the phone: a link into Magpie's queue and a question
        # that spends Claude usage are a person's calls (`test_magpie_phone.py`).
        "magpie_add", "magpie_ask",
        # The merge-conflict trip's Resume (this card): the andon cord is
        # reset by a person (`test_merge_trip_api.py`).
        "board_merge_trip_resume",
        # Stopping a speed-up is a person's call (`test_speed_up.py`).
        "board_speed_up_stop",
        # A limited session replaced by one on the local model starts a
        # terminal and closes another: a person's call.
        "switch_local",
        # Opening the Chief Agent: the person's delegate, who starts cards
        # and presses Review & merge for them (`docs/chief-agent.md`).
        "chief_open",
        # Opening the Delivery Agent starts a standing session
        # (`docs/delivery-lead.md`).
        "delivery_open",
        # The Scout Agent, who reads on the person's usage
        # (`docs/scout-agent.md`).
        "scout_open",
        # An answer to a queued question is a person's decision
        # (`test_chief_queue.py`).
        "chief_queue_answer", "chief_queue_snooze"}


@pytest.fixture
def real_daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    try:
        yield d
    finally:
        d._board = None


def test_spawn_terminal_keeps_the_daemon_s_launcher_switch(real_daemon):
    """Seam: the real `open_adhoc_terminal` behind `_sealed_run`. The guards
    are the daemon's, so switching Dark Army's launching off refuses the
    phone's press in the Mac's words and starts nothing."""
    real_daemon.board_dispatch_enabled = False
    srv = _server(real_daemon)
    status, _, body = _home(srv, dict(PAYLOADS["spawn_terminal"]))
    assert status == 409
    assert "not allowed to start sessions" in json.loads(body)["detail"]


def test_spawn_terminal_refuses_a_folder_that_is_not_enrolled(real_daemon, monkeypatch):
    from dark_army_daemon import enrollment
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: [])
    monkeypatch.setattr(enrollment, "enrolled_label", lambda root: "")
    srv = _server(real_daemon)
    status, _, body = _home(srv, {"action": "spawn_terminal",
                                  "root": "/tmp", "tool": "claude"})
    assert status == 409
    assert "not one of Dark Army's projects" in json.loads(body)["detail"]


# --- the home door end to end: unpaired ------------------------------------


@pytest.fixture
def _machine(monkeypatch):
    monkeypatch.setattr(lan_hosts, "live_addrs",
                        lambda: {"en0": ["192.168.1.5"]})
    monkeypatch.setattr(lan_hosts, "default_route_addr", lambda: "192.168.1.5")
    monkeypatch.setattr(socket, "gethostname", lambda: "test-mac")


@pytest_asyncio.fixture
async def lan_server(tmp_path, monkeypatch, _machine, real_daemon):
    loop_port, lan_port = free_ports(2)
    monkeypatch.setattr(api_mod, "API_TOKEN_PATH", tmp_path / "api-token")
    monkeypatch.setattr(api_mod, "ensure_state_dir", lambda: tmp_path)
    monkeypatch.setattr(api_mod, "LAN_API_PORT", lan_port)
    srv = ApiServer(real_daemon, port=loop_port)
    real_daemon._api = srv
    await srv.start()
    real_daemon.lan_access_enabled = True
    await srv.start_lan()
    try:
        yield srv, real_daemon, lan_port
    finally:
        await srv.stop()


def _fetch(path, *, port, data=None, headers=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data, headers=headers or {},
        method="POST" if data is not None else "GET")
    try:
        resp = urllib.request.urlopen(req, timeout=30)
        return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


async def _fetch_async(*args, **kwargs):
    return await asyncio.to_thread(_fetch, *args, **kwargs)


async def _home_post(lan_port, key, body, ctr):
    wire = relay.seal_frame(key, relay.DIR_PHONE_TO_MAC, ctr, "action", body,
                            ns=relay.HOME)
    sent = {"X-Bob-Channel": relay.channel_id(key, ns=relay.HOME),
            "Content-Type": "text/plain"}
    status, out = await asyncio.to_thread(
        _fetch, "/api/home", port=lan_port, data=wire.encode(), headers=sent)
    if status != 200:
        return status, out
    frame, err = relay.open_frame(key, relay.DIR_MAC_TO_PHONE, out.decode(),
                                  0, ns=relay.HOME)
    assert err == "", err
    return int(frame["body"]["status"]), frame["body"]["body"]


@pytest.mark.asyncio
@pytest.mark.parametrize("verb", VERBS)
async def test_a_paired_phone_reaches_the_verb_and_an_unpaired_one_is_refused(
        lan_server, monkeypatch, verb):
    """Seam: the sealed home door end to end, all six verbs. Each reaches the
    daemon while paired and is a plain 403 after the phone is unpaired."""
    srv, daemon, lan_port = lan_server
    calls = []

    async def stub(*args, **kwargs):
        calls.append(args)
        return True, ""

    async def stub_card(*args, **kwargs):
        calls.append(args)
        return {"id": "c1", "revision": 1}, ""

    async def stub_decide(*args, **kwargs):
        calls.append(args)
        return {"revision": 4}, ""

    monkeypatch.setattr(daemon, "open_adhoc_terminal", stub)
    monkeypatch.setattr(daemon, "close_session_terminal", stub)
    monkeypatch.setattr(daemon, "rename_mission_tab", stub)
    monkeypatch.setattr(daemon, "reorder_card", stub_card)
    monkeypatch.setattr(daemon, "decide_card_outcome", stub_decide)
    paired = await pair_typed(_fetch_async, lan_port)
    status, body = await _home_post(
        lan_port, paired["key"], dict(PAYLOADS[verb]), 1)
    assert status == 200, body
    assert len(calls) == 1
    daemon.unpair_device(paired["device_id"])
    status, body = await _home_post(
        lan_port, paired["key"], dict(PAYLOADS[verb]), 2)
    assert status == 403, body
    assert json.loads(body)["error"] == "that phone is not paired"
    assert len(calls) == 1


# --- version marker ---------------------------------------------------------


def test_the_marker_is_true_on_the_pipeline_shape(real_daemon):
    assert real_daemon._pipeline_writable()["parity_verbs_writable"] is True
    assert real_daemon._build_board_state()["parity_verbs_writable"] is True


# --- the phone and panel sources -------------------------------------------


def test_actions_swift_names_every_verb_and_drops_the_mac_only_note():
    actions = _read(PHONE / "Actions.swift")
    for name, verb in (("spawnTerminal", "spawn_terminal"), ("wrapUp", "wrap_up"),
                       ("boardReorder", "board_reorder"),
                       ("boardAcceptOutcome", "board_accept_outcome"),
                       ("boardRequestRevision", "board_request_revision"),
                       ("missionTabRename", "mission_tab_rename")):
        assert f'static let {name} = "{verb}"' in actions
    assert "stay Mac-only verbs" not in actions


def test_the_phone_contract_says_the_new_truth():
    doc = _read(ROOT / "docs" / "phone-contract.md")
    assert "stay Mac-only verbs" not in doc
    assert "parity_verbs_writable" in doc
    for verb in VERBS:
        assert verb in doc, verb
    transport = _read(ROOT / "docs" / "transport-contract.md")
    assert "parity_verbs_writable" in transport
    assert "`wrap_up` is not\non the list" not in transport


def test_every_acting_verb_has_its_own_arm_slot_and_is_armed_before_it_fires():
    arm = _read(PHONE / "Arm.swift")
    for slot in ("acceptOutcome", "requestRevision"):
        assert f"case {slot}" in arm
        assert f"case .{slot}: armed = {slot}" in arm
        assert f"{slot} = nil" in arm
    # Starting a terminal and wrapping up are held with Undo or asked once,
    # never armed.
    sheet = _read(PHONE / "NewTerminalSheet.swift")
    assert "LookPresses.shared.press(id: Self.pressId" in sheet
    assert "arm." not in sheet
    assert "case .wrapUp: return PhoneActions.wrapUp" in _read(PHONE / "NeedsYouView.swift")
    assert "AgentPresses.shared.press(verb" in _read(PHONE / "AgentDetailView.swift")
    # Yes accepts in one press; Not quite opens the card's text box, so
    # nothing is sent until words are written and Send is pressed.
    outcome = _read(PHONE / "OutcomeScreens.swift")
    assert "action: PhoneActions.boardAcceptOutcome" in outcome
    assert "notQuite(revision)" in outcome


def test_wrap_up_is_offered_beside_close_terminal_where_the_mac_allows_it():
    needs = _read(PHONE / "NeedsYouView.swift")
    block = needs.split("enum InboxAgentVerb", 1)[1].split("/// Typed destination", 1)[0]
    assert "case close, wrapUp, hide, lowPriority, stop" in block
    assert "if agent.canClose && wrapUpWritable { verbs.append(.wrapUp) }" in block
    assert "case .wrapUp: return PhoneActions.wrapUp" in block
    tools = _read(PHONE / "ListTools.swift")
    assert "wrapUpWritable: client.snapshot.board.parityVerbsWritable" in tools


def test_reorder_and_rename_ride_post_never_the_outbox():
    board = _read(PHONE / "BoardView.swift")
    rest = board.split("private func pressRest", 1)[1].split("\n    }\n", 1)[0]
    reorder = rest.split("case .sooner:", 1)[1].split("case .takeOut:", 1)[0]
    assert "action: PhoneActions.boardReorder" in reorder and "now: true" in reorder
    send = board.split("private func send(", 1)[1].split("\n    }\n", 1)[0]
    assert "? await client.post(" in send
    comm = _read(PHONE / "CommView.swift")
    rename = comm.split("private func renameTab", 1)[1].split("\n    }\n", 1)[0]
    assert "client.post(" in rename and "enqueue" not in rename


def test_card_action_weight_is_byte_equal_on_the_phone_and_the_mac():
    phone = _read(PHONE / "CardActionWeight.swift")
    mac = _read(PANEL / "CardActionWeight.swift")
    assert phone == mac
    bar = _read(PHONE / "CardBarRule.swift")
    assert "CardActionWeight.isPrimary(" in bar
    for case in ("start", "refine", "done", "reviewMerge", "fix"):
        assert f"case .{case}: weight = .{case}" in bar, case
    assert "case .remove: weight = .delete" in bar
    card = _read(PHONE / "CardDetailView.swift")
    assert "i.working = card.beingWorked ?? false" in card
    assert "i.answerOffered = answerOffered" in card
    assert "i.deleteOffered = card.noWorkDue" in card


def test_claude_md_no_longer_says_the_phone_card_screen_ignores_the_weight():
    text = _read(ROOT / "CLAUDE.md")
    assert "the phone's card screen does not read it yet" not in text
    assert "`CardActionWeight`" in text


def test_the_away_terminal_follows_on_its_own_faster_loop_and_reads_nothing_new():
    client = _read(PHONE / "Client.swift")
    assert "private func restartTerminalFollow()" in client
    assert "PhoneLiveRefresh.awayTerminalSeconds" in client
    assert "guard !terminalFetchInFlight else { return }" in client
    rules = _read(PHONE / "ParityVerbs.swift")
    assert "static let awayTerminalSeconds: Double = 4" in rules
    assert "static let listSeconds: Double = 30" in rules
    # No new relay frame kind and no held-open route: the read is the same.
    assert 'kind: "terminal"' in client
    for name in ("PlansView", "ScoutReportsView", "HistoryWeekView"):
        assert ".rereadWhileShowing" in _read(PHONE / f"{name}.swift"), name
    live = _read(PHONE / "LiveReread.swift")
    assert "content.task(id: phase)" in live and "phase == .active" in live


def test_the_away_loop_and_the_check_in_fit_the_relays_frame_budget():
    """Per minute: a check-in every 8 s spending at most four frames (the
    terminal leg is the loop's while it runs) plus one frame per loop ask,
    against `relay.RELAY_MAX_FRAMES_PER_MINUTE`, with room left for writes."""
    import re
    rules = _read(PHONE / "ParityVerbs.swift")

    def num(name):
        return float(re.search(rf"static let {name}(?:: \w+)? = ([0-9.]+)",
                               rules).group(1))
    loop = num("awayTerminalSeconds")
    check_in = num("checkInSeconds")
    frames = num("checkInFramesWhileFollowing")
    per_minute = 60 / check_in * frames + 60 / loop
    assert loop >= 4
    assert per_minute <= relay.RELAY_MAX_FRAMES_PER_MINUTE * 0.8, per_minute
    client = _read(PHONE / "Client.swift")
    assert "if terminalFollowTask == nil { await fetchTerminalBytes() }" in client


def test_a_started_terminal_is_never_replayed_and_wrap_up_is_judged_by_the_row():
    receipts = _read(PHONE / "Receipts.swift")
    assert "[\n        PhoneActions.rebuildApp, PhoneActions.spawnTerminal," in receipts
    assert "PhoneActions.wrapUp, PhoneActions.hideSession:" in receipts


def test_the_new_agent_is_matched_on_project_and_start_never_by_count():
    rules = _read(PHONE / "ParityVerbs.swift")
    fn = rules.split("static func newSession(", 1)[1].split("\n    }\n", 1)[0]
    assert "count == 1" not in fn
    # Two equally new agents in the chosen project are never guessed between.
    assert "fresh.count > 1 ? nil" in fn
    assert "$0.project == projectLabel" in fn and "$0.startedAt >= pressedAt - clockSlack" in fn
    sheet = _read(PHONE / "NewTerminalSheet.swift")
    assert "client.snapshot.agents.all.map" in sheet
    assert "startTask?.cancel()" in sheet and "@State private var startTask" in sheet
    assert sheet.count("guard !Task.isCancelled") >= 4
    assert "your first prompt was not typed" in sheet


def test_a_changed_note_or_verb_gets_a_new_request_key():
    """One decision, one key: a replay is the same decision, another outcome
    or other words are a new one."""
    outcome = _read(PHONE / "OutcomeScreens.swift")
    assert "if keyRevision != revision {" in outcome
    assert "decisionKey = UUID().uuidString\n            keyRevision = revision" in outcome
    card = _read(PHONE / "CardDetailView.swift")
    assert 'let signature = "\\(outcomeRevision)|\\(PhoneOutcomeDecision.note(text))"' in card
    assert "if notQuiteKey.signature != signature {" in card


def test_the_comm_chat_reads_the_conversation_the_mac_serves():
    chat = _read(PHONE / "CommChatView.swift")
    assert "client.catchUpConversation(own)" in chat
    assert "client.askConversationAgain(own)" in chat
    assert "PhoneCommHistory" not in _read(PHONE / "ParityVerbs.swift")
    # Nothing new is exposed by the daemon: the kind already exists.
    assert '"conversation"' in _read(API) or "kind == \"conversation\"" in _read(API)


def test_the_speed_up_stop_is_on_both_phone_tuples_and_the_phones_constant():
    verb = "board_speed_up_stop"
    assert ApiServer.LAN_ACTIONS.count(verb) == 1
    assert ApiServer.REMOTE_ACTIONS.count(verb) == 1
    assert verb in ApiServer._LAN_BOARD
    assert verb in ApiServer.BOT_NEVER_ACTIONS
    assert set(ApiServer.REMOTE_ACTIONS) <= set(ApiServer.LAN_ACTIONS)
    actions = _read(PHONE / "Actions.swift")
    assert f'static let boardSpeedUpStop = "{verb}"' in actions


# --- the answer's Send again -------------------------------------------------


def _answering():
    daemon = _Daemon()

    async def answer_card_decision(card_id, answer, expected, resend=False):
        daemon.calls.append(("answer", card_id, answer, expected, resend))
        return True, "answered"

    daemon.answer_card_decision = answer_card_decision
    return daemon


@pytest.mark.parametrize("mark,resend", [
    ({}, False), ({"resend": "1"}, True), ({"resend": ""}, False),
    ({"resend": "yes"}, False)])
def test_the_answer_verb_carries_resend_at_home_and_away(mark, resend):
    """`plans/2026-12-25-card-answer-reaches-agent.md`: the existing verb,
    with a mark that tells Send again from a late replay of the first press."""
    daemon = _answering()
    srv = _server(daemon)
    payload = dict(PAYLOADS["board_decision_answer"], **mark)
    assert _home(srv, dict(payload))[0] == 200
    _arm_lease()
    assert _away(srv, dict(payload))[0] == 200
    assert [c[-1] for c in daemon.calls] == [resend, resend]


def test_send_again_is_refused_to_the_bot_and_to_the_session_token():
    daemon = _answering()
    srv = _server(daemon)
    bot = _bot_with_write_on()
    payload = dict(PAYLOADS["board_decision_answer"], resend="1")
    assert _home(srv, dict(payload), device_id=bot)[0] == 403
    assert _away(srv, dict(payload), device_id=bot)[0] == 403
    assert daemon.calls == []
    assert "board_decision_answer" not in api_mod.SESSION_ACTIONS
