# host/tests/test_refusals.py
"""The kind of a refusal (`refusals.code_for`), where it is stamped and what
counts it (`docs/transport-contract.md`, *A refusal names its kind*).

Every needle in `refusals._TABLE` is pinned to the constant it stands for, so
a reworded refusal fails here instead of silently reading `other`.
"""

from __future__ import annotations

import json

import pytest

from dark_army_daemon import (api_server, board, daemon, daemon_board,
                              dispatch, inbox_ack, refusals, relay,
                              session_io, steering)
from dark_army_daemon.api_server import ApiServer

# (constant's text, expected code)
_CONSTANTS = [
    (dispatch.FOLDER_OCCUPIED_REFUSAL, "busy"),
    (board.CARD_CHANGED_REFUSAL, "stale"),
    (board.DECISION_CHANGED_REFUSAL, "stale"),
    (board.MANUAL_CHECK_CHANGED_REFUSAL, "stale"),
    (board.REVIEW_CHANGED_REFUSAL, "stale"),
    (daemon_board.BATCH_NOT_BACKLOG_REFUSAL, "stale"),
    (board.MANUAL_OUTCOME_RECORDED_REFUSAL, "already"),
    (daemon_board.MISSION_TAB_UNKNOWN_REFUSAL, "already"),
    (daemon.LOW_PRIORITY_ALREADY_REFUSAL, "already"),
    (inbox_ack.INBOX_ACK_STALE_REFUSAL, "already"),
    (inbox_ack.INBOX_ACK_MISSING_REFUSAL, "already"),
    (dispatch.COOLDOWN_REFUSAL, "busy"),
    (dispatch.MACHINE_BUSY_REFUSAL, "busy"),
    (dispatch.PROJECT_BUSY_REFUSAL, "busy"),
    (dispatch.WORKTREE_PREPARING_REFUSAL, "busy"),
    (daemon.TERMINAL_BUSY_REFUSAL, "busy"),
    (session_io.PTY_BUSY_REFUSAL, "busy"),
    (daemon.SCRATCH_BUSY_REFUSAL, "busy"),
    (daemon.PLAN_GATE_REFUSAL, "plan_gate"),
    (daemon.PLAN_CHANGED_REFUSAL, "plan_gate"),
    (dispatch.DECISION_PENDING_REFUSAL, "waiting_on_you"),
    (daemon.PROMPT_BLOCKED_REFUSAL, "waiting_on_you"),
    (daemon.TERMINAL_QUESTION_REFUSAL, "waiting_on_you"),
    (daemon.TERMINAL_DRAFT_REFUSAL, "waiting_on_you"),
    (session_io.PTY_DRAFT_REFUSAL, "waiting_on_you"),
    (dispatch.NO_TOOL_REFUSAL, "setup"),
    (dispatch.NOT_INSTALLED_REFUSAL.format(tool="claude"), "setup"),
    (dispatch.LAUNCHER_REFUSAL, "setup"),
    (daemon.ENROLLMENT_REFUSAL, "setup"),
    (daemon_board.MISSION_NOT_RUNNING_REFUSAL, "setup"),
    (daemon._NO_WINDOW_PREFIX + "type into it", "setup"),
    (board.LIVE_RUN_DELETE_REFUSAL, "not_allowed"),
    (relay.LEASE_REFUSAL, "not_allowed"),
    (api_server.BOT_NEVER_REFUSAL, "not_allowed"),
    (daemon.CODEX_IDENTITY_REFUSAL, "not_allowed"),
    (daemon.TERMINAL_NOT_OWNED_REFUSAL, "not_allowed"),
    (daemon.TERMINAL_EMPTY_REFUSAL, "invalid"),
    (daemon.TERMINAL_TOO_LONG_REFUSAL, "invalid"),
    (board.PRIORITY_REFUSAL, "invalid"),
    (board.KIND_REFUSAL, "invalid"),
    ("Done changed while you were confirming; nothing was cleared", "stale"),
    ("only a card in Prep, Backlog or In progress can be started", "stale"),
    ("only a card in Prep can be refined", "stale"),
    ("this card is already being worked on", "already"),
    ("this card is being refined — wait for the planner", "busy"),
    ("no such card", "gone"),
    ("no such epic", "gone"),
    (steering.STEER_CANCEL_TYPING, "gone"),
    (steering.STEER_GONE, "gone"),
    (steering.STEER_CANCEL_UNRECORDED, "other"),
    (steering.STEER_CANCEL_RESTARTING, "other"),
    (steering.STEER_RESEND_MOVED, "other"),
    (steering.STEER_CANCELLED, "other"),
]


@pytest.mark.parametrize("text,code", _CONSTANTS)
def test_every_constant_sorts_to_its_kind(text, code):
    assert refusals.code_for(text) == code
    # A card title inside the sentence still matches (substring rule).
    assert refusals.code_for("«Fix the thing» — " + text.upper()) == code


def test_every_needle_stands_for_a_real_sentence():
    """Each needle is a lowercase substring of at least one pinned sentence,
    so a reworded constant cannot leave a dead needle behind."""
    sentences = [text.lower() for text, _ in _CONSTANTS]
    for needle, _code in refusals._TABLE:
        assert needle == needle.lower(), needle
        assert any(needle in s for s in sentences), needle


def test_the_table_only_names_known_codes_and_never_shadows():
    for needle, code in refusals._TABLE:
        assert code in refusals.CODES
        assert code != "other"
    for i, (needle, code) in enumerate(refusals._TABLE):
        for later, later_code in refusals._TABLE[i + 1:]:
            if later_code != code:
                assert needle not in later, (needle, later)


def test_codes_are_the_closed_set():
    assert refusals.CODES == ("stale", "already", "gone", "busy", "plan_gate",
                              "waiting_on_you", "setup", "not_allowed",
                              "invalid", "other")


def test_empty_and_unmatched_read_other():
    assert refusals.code_for("") == "other"
    assert refusals.code_for(None) == "other"
    assert refusals.code_for("something nobody wrote a needle for") == "other"


def test_the_module_imports_nothing_from_the_daemon():
    src = open(refusals.__file__).read()
    for line in src.splitlines():
        assert not line.strip().startswith(("from .", "import dark_army")), line


# --- the stamp ----------------------------------------------------------------


def _body(**kw):
    return json.dumps(kw).encode()


def test_stamp_only_on_a_json_object_409_with_words():
    stamp = ApiServer._with_refusal_code
    out = stamp(409, "application/json",
                _body(ok=False, detail=dispatch.MACHINE_BUSY_REFUSAL))
    assert json.loads(out)["refusal_code"] == "busy"
    # `error` stands in for an absent `detail`.
    out = stamp(409, "application/json", _body(error="no such card"))
    assert json.loads(out)["refusal_code"] == "gone"
    # Unmatched words read other.
    out = stamp(409, "application/json", _body(detail="a new sentence"))
    assert json.loads(out)["refusal_code"] == "other"


def test_stamp_leaves_everything_else_byte_identical():
    stamp = ApiServer._with_refusal_code
    ok = _body(ok=True, detail="")
    assert stamp(200, "application/json", ok) is ok
    bad = _body(detail="x")
    assert stamp(400, "application/json", bad) is bad
    assert stamp(409, "text/plain", b"plain words") == b"plain words"
    assert stamp(409, "application/json", b"not json") == b"not json"
    assert stamp(409, "application/json", b"[1, 2]") == b"[1, 2]"
    empty = _body(ok=False, detail="")
    assert stamp(409, "application/json", empty) is empty
    mine = _body(detail="x", refusal_code="stale")
    assert stamp(409, "application/json", mine) is mine


class _FakeDaemon:
    def __init__(self):
        self.events = []
        self.card = None
        self.detail = ""

    async def update_card(self, card_id, fields, allow_unplanned=False):
        return self.card, self.detail

    async def card_stated_fields(self, card_id):
        return {"revision": 3, "title": "theirs"}

    def track_event(self, name, props, source=""):
        self.events.append((name, props, source))

    def record_remote_action(self, *_a, **_kw):
        pass


@pytest.mark.asyncio
async def test_a_stale_save_carries_stale_and_current():
    d = _FakeDaemon()
    d.card, d.detail = None, board.CARD_CHANGED_REFUSAL
    srv = ApiServer(d, port=0)
    status, _c, body = await srv._board_action(
        "board_update", {"card_id": "c1", "title": "mine",
                         "expected_revision": "0"})
    assert status == 409
    answer = json.loads(body)
    assert answer["refusal_code"] == "stale"
    assert answer["current"]["revision"] == 3


def _sealed_server(monkeypatch, daemon_, status, detail):
    srv = ApiServer(daemon_, port=0)
    runs = {"n": 0}

    async def fake_lan_run(action, payload, device_id=""):
        runs["n"] += 1
        return status, "application/json", json.dumps(
            {"ok": status == 200, "detail": detail}).encode()

    monkeypatch.setattr(srv, "_lan_run", fake_lan_run)
    return srv, runs


@pytest.mark.asyncio
async def test_stamp_sealed_busy_start_and_phone_action_sent(monkeypatch):
    d = _FakeDaemon()
    srv, _ = _sealed_server(monkeypatch, d, 409, dispatch.MACHINE_BUSY_REFUSAL)
    status, _c, body = await srv._sealed_run(
        "action", {"action": "board_dispatch", "command_token": "abcd1234"},
        "dev", actions=("board_dispatch",), check_lease=False, record=False)
    assert status == 409
    assert json.loads(body)["refusal_code"] in refusals.CODES
    assert json.loads(body)["refusal_code"] == "busy"
    sent = [e for e in d.events if e[0] == "phone_action_sent"]
    assert sent and sent[0][1]["refusal_code"] == "busy"
    assert sent[0][1]["status"] == 409


@pytest.mark.asyncio
async def test_replay_carries_the_stamp(monkeypatch):
    d = _FakeDaemon()
    srv, runs = _sealed_server(monkeypatch, d, 409,
                               board.CARD_CHANGED_REFUSAL)
    payload = {"action": "board_update", "command_token": "abcd1234"}
    first = await srv._sealed_run("action", dict(payload), "dev",
                                  actions=("board_update",),
                                  check_lease=False, record=False)
    second = await srv._sealed_run("action", dict(payload), "dev",
                                   actions=("board_update",),
                                   check_lease=False, record=False)
    assert runs["n"] == 1
    assert first == second
    assert json.loads(second[2])["refusal_code"] == "stale"


@pytest.mark.asyncio
async def test_a_200_press_tracks_no_refusal(monkeypatch):
    d = _FakeDaemon()
    srv, _ = _sealed_server(monkeypatch, d, 200, "")
    status, _c, body = await srv._sealed_run(
        "action", {"action": "board_dispatch"}, "dev",
        actions=("board_dispatch",), check_lease=False, record=False)
    assert status == 200
    assert "refusal_code" not in json.loads(body)
    sent = [e for e in d.events if e[0] == "phone_action_sent"]
    assert "refusal_code" not in sent[0][1]
