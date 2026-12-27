"""The words of an open permission request cannot be swapped.

The hook socket authenticates nothing, so a line of JSON from any program of
the user must not change what a person reads before pressing Allow, and an
answer must go only to the link that supplied those words
(`docs/hook-door-contract.md`, *Who may write an ask*).
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import threading
import time

import pytest

from dark_army_daemon import channel_server as cs
from dark_army_daemon import grok_events, grok_roster
from dark_army_daemon.daemon import BobDaemon
from dark_army_daemon.event_log import EventLog

PORT = 51000
SECRET = "s3cr3t-of-the-channel"
TEXT = '{"command": "rm -rf .build"}'
OTHER = '{"command": "ls"}'
DAEMON_LOG = "dark-army"


def _daemon(tmp_path=None) -> BobDaemon:
    if tmp_path is None:
        return BobDaemon(headless=True)
    daemon = BobDaemon(headless=True, sessions_path=tmp_path / "sessions.json")
    log = EventLog(path=tmp_path / "event-log.jsonl")
    log.open()
    daemon._event_log = log
    return daemon


def _known(daemon, sid="s1", pid=4242):
    daemon._session_states[sid] = {"state": "waiting", "pid": pid,
                                   "last_event": 0}


def _attach(daemon, port=PORT, secret=SECRET, proves=True, sid="s1"):
    msg = {"type": "channel_attach", "port": port, "pid": 4242, "cwd": "/tmp",
           "session_id": sid, "is_channel": True, "secret": secret,
           "host": cs.HOST_CLAUDE}
    if proves is not None:
        msg["proves_asks"] = proves
    daemon._handle_channel_message(msg)


def _ask_msg(rid="abcde", port=PORT, secret=SECRET, preview=TEXT,
             description="Delete the build directory", tool="Bash"):
    msg = {"type": "channel_permission_request", "port": port, "pid": 4242,
           "request_id": rid, "tool_name": tool, "description": description,
           "input_preview": preview}
    if secret is not None:
        msg["secret"] = secret
    return msg


def _open(daemon):
    _known(daemon)
    _attach(daemon)
    daemon._handle_channel_message(_ask_msg())
    return dict(daemon._permission_requests["abcde"])


def _asks(daemon):
    return [e for e in daemon._event_log.recent()
            if e["kind"] == "permission_ask"]


def _hook_ask(daemon, rid="hook-abc", claim="cl41m", description="/etc/hosts"):
    return asyncio.run(daemon._handle_message({
        "event": "permission_ask", "session_id": "s1", "cwd": "/x/proj",
        "request_id": rid, "claim": claim, "tool_name": "Read",
        "description": description, "input_preview": description}))


def _forged_tool_use(daemon, rid):
    daemon._permission_requests[rid]["asked_at"] -= 1
    asyncio.run(daemon._handle_message(
        {"event": "tool_use", "session_id": "s1", "cwd": "/tmp",
         "tool_name": "Read"}))


# ── swap ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("secret", [None, "", "wrong", "zł-nie", SECRET])
def test_a_second_message_cannot_change_the_words(tmp_path, secret):
    daemon = _daemon(tmp_path)
    before = _open(daemon)
    daemon._handle_channel_message(
        _ask_msg(secret=secret, preview=OTHER, description="List files"))
    assert daemon._permission_requests["abcde"] == before
    assert daemon._session_states["s1"]["permission_asks"] == 1
    assert len(_asks(daemon)) == 1


def test_an_exact_resend_is_a_silent_no_op(tmp_path, caplog):
    daemon = _daemon(tmp_path)
    before = _open(daemon)
    with caplog.at_level(logging.DEBUG, logger=DAEMON_LOG):
        daemon._handle_channel_message(_ask_msg())
    assert caplog.records == []
    assert daemon._permission_requests["abcde"] == before


def test_a_dropped_request_cannot_be_sent_again_with_other_words():
    daemon = _daemon()
    _open(daemon)
    _forged_tool_use(daemon, "abcde")
    assert daemon._permission_snapshot() == []
    daemon._handle_channel_message(_ask_msg(secret=None, preview=OTHER))
    assert daemon._permission_snapshot() == []


# ── no proof ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("held,sent", [
    (SECRET, None), (SECRET, "wrong-secret"), ("", None), ("", "")])
def test_an_ask_without_proof_shows_nothing(caplog, held, sent):
    daemon = _daemon()
    _known(daemon)
    _attach(daemon, secret=held)
    with caplog.at_level(logging.INFO, logger=DAEMON_LOG):
        daemon._handle_channel_message(_ask_msg(secret=sent))
    assert daemon._permission_snapshot() == []
    assert len(caplog.records) == 1
    for hidden in ("abcde", "rm -rf", "Delete the build", SECRET,
                   "wrong-secret"):
        assert hidden not in caplog.text


# ── real channels ────────────────────────────────────────────────────────────

class _Channel:
    """A real `ChannelServer` on its own loopback port, output in memory."""

    def __init__(self, monkeypatch, sid):
        monkeypatch.delenv("GROK_SESSION_ID", raising=False)
        self._monkeypatch = monkeypatch
        self.sid = sid
        self.out = io.StringIO()
        self.server = cs.ChannelServer(
            stdin=io.StringIO(), stdout=self.out, name=cs.CURRENT_NAME,
            parent="claude --dangerously-load-development-channels "
                   "server:dark-army")
        self.sent: list[dict] = []
        self.server.notify_daemon = lambda msg: self.sent.append(msg) or True
        self.server.listen()
        threading.Thread(target=self.server.serve_daemon, daemon=True).start()

    def attach(self, daemon):
        self._monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", self.sid)
        daemon._handle_channel_message(self.server._attach_msg())

    def ask(self, rid="abcde", preview=TEXT):
        self.server.handle_stdio_message({
            "jsonrpc": "2.0",
            "method": "notifications/claude/channel/permission_request",
            "params": {"request_id": rid, "tool_name": "Bash",
                       "description": "Delete the build directory",
                       "input_preview": preview}})
        return self.sent[-1]

    def verdicts(self, wait=False):
        end = time.time() + (10 if wait else 0.3)
        while time.time() < end and not (wait and self.out.getvalue()):
            time.sleep(0.01)
        return [json.loads(line)["params"]
                for line in self.out.getvalue().splitlines() if line]

    def close(self):
        self.server._sock.close()


@pytest.fixture
def channels(monkeypatch):
    made: list[_Channel] = []

    def make(sid="s1"):
        made.append(_Channel(monkeypatch, sid))
        return made[-1]

    yield make
    for channel in made:
        channel.close()


@pytest.mark.parametrize("behavior", ["allow", "deny"])
def test_an_answer_reaches_the_link_that_asked(channels, behavior):
    daemon = _daemon()
    _known(daemon, "s1")
    _known(daemon, "s2", pid=4343)
    first, second = channels("s1"), channels("s2")
    first.attach(daemon)
    second.attach(daemon)
    daemon._handle_channel_message(first.ask())
    ok, detail = asyncio.run(daemon.answer_permission("abcde", behavior))
    assert ok, detail
    assert first.verdicts(wait=True) == [
        {"request_id": "abcde", "behavior": behavior}]
    assert second.verdicts() == []


def test_the_snapshot_holds_the_same_keys_and_no_secret(channels):
    daemon = _daemon()
    _known(daemon)
    channel = channels()
    channel.attach(daemon)
    daemon._handle_channel_message(channel.ask())
    rows = daemon._permission_snapshot()
    assert set(rows[0]) == {
        "request_id", "session_id", "tool_name", "description",
        "input_preview", "asked_at", "provider", "answerable", "answer_note"}
    published = json.dumps(rows) + json.dumps(daemon.detailed_snapshot(),
                                              default=str)
    assert channel.server.secret not in published
    digest = daemon._channel_digest(channel.server.port)
    assert digest and digest not in published


def _squatted(daemon, channel):
    """A squatter takes the real port first, files words for the real id,
    goes quiet, and the real channel takes its port back."""
    port = channel.server.port
    _attach(daemon, port=port, secret="squatters-own")
    daemon._handle_channel_message(
        _ask_msg(port=port, secret="squatters-own", preview=OTHER))
    daemon._channels[port]["last_seen"] -= daemon.CHANNEL_CLAIM_SECONDS + 1
    channel.attach(daemon)
    daemon._handle_channel_message(channel.ask())


def test_an_answer_to_a_squatters_words_never_reaches_the_real_agent(channels):
    daemon = _daemon()
    _known(daemon)
    channel = channels()
    _squatted(daemon, channel)
    ok, detail = asyncio.run(daemon.answer_permission("abcde", "allow"))
    assert not ok and detail == "That session is no longer listening."
    assert channel.verdicts() == []
    assert "abcde" not in daemon._permission_requests


def test_the_reaper_drops_a_row_whose_channel_was_replaced(channels, tmp_path):
    daemon = _daemon(tmp_path)
    _known(daemon)
    channel = channels()
    _squatted(daemon, channel)
    assert daemon._permission_snapshot() == []
    assert daemon._event_log.recent()[0]["detail"]["why"] == \
        "its channel was replaced"


# ── old copies, no downgrade, hook rows ──────────────────────────────────────

def test_an_old_copy_is_held_by_the_hook_route_and_shown_once():
    daemon = _daemon()
    _known(daemon)
    _attach(daemon, proves=None)
    daemon._handle_channel_message(_ask_msg(secret=None))
    assert daemon._permission_snapshot() == []
    assert _hook_ask(daemon)["hold"] > 0
    assert [r["request_id"] for r in daemon._permission_snapshot()] == [
        "hook-abc"]


def test_a_new_copy_s_hook_ask_is_not_held():
    daemon = _daemon()
    _known(daemon)
    _attach(daemon)
    assert _hook_ask(daemon) == {"hold": 0}
    assert daemon._permission_snapshot() == []


@pytest.mark.parametrize("secret", ["", "another"])
def test_a_live_port_cannot_be_downgraded(secret):
    daemon = _daemon()
    _attach(daemon)
    _attach(daemon, secret=secret, proves=None)
    assert daemon._channels[PORT]["secret"] == SECRET
    assert daemon._channels[PORT]["proves_asks"] is True


def test_a_channel_message_leaves_an_open_hook_row_alone():
    daemon = _daemon()
    _known(daemon)
    _attach(daemon, proves=None)
    _hook_ask(daemon)
    before = dict(daemon._permission_requests["hook-abc"])
    daemon._handle_channel_message(_ask_msg(rid="hook-abc", preview=OTHER))
    assert daemon._permission_requests["hook-abc"] == before


def test_allow_on_a_forged_hook_row_is_not_collected_by_the_real_script():
    daemon = _daemon()
    _known(daemon)
    _hook_ask(daemon, claim="forger")
    assert asyncio.run(daemon.answer_permission("hook-abc", "allow"))[0]
    reply = asyncio.run(daemon._handle_message({
        "event": "permission_poll", "session_id": "s1", "cwd": "/x/proj",
        "request_id": "hook-abc", "claim": "real"}))
    assert reply.get("verdict") != "allow"


# ── Grok ─────────────────────────────────────────────────────────────────────

def _grok_log(path, command="", ts="2026-12-25T10:00:00Z"):
    line = {"type": "permission_requested", "ts": ts,
            "tool_name": "run_terminal_command"}
    if command:
        line["command"] = command
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(line) + "\n")


@pytest.fixture
def grok(monkeypatch, tmp_path):
    daemon = BobDaemon(headless=True)
    daemon._session_states["g1"] = {"state": "waiting", "pid": 1,
                                    "last_event": 0}
    monkeypatch.setattr(grok_roster, "session_dir", lambda *a: tmp_path)
    monkeypatch.setattr(daemon, "_pty_handle_for", lambda *a: None)
    return daemon, tmp_path / "events.jsonl"


def _grok_ask(daemon, words, preview=""):
    daemon._register_grok_permission("g1", {
        "provider": "grok", "tool_name": "run_terminal_command",
        "description": words, "input_preview": preview})


def test_grok_keeps_the_first_words_of_an_open_request(grok):
    daemon, log = grok
    _grok_log(log)
    _grok_ask(daemon, "rm -rf .build", TEXT)
    before = daemon._permission_snapshot()
    _grok_ask(daemon, "ls", OTHER)
    assert daemon._permission_snapshot() == before
    assert daemon._session_states["g1"]["permission_asks"] == 1


def test_grok_brings_back_the_first_words_after_a_forged_drop(grok):
    daemon, log = grok
    _grok_log(log)
    _grok_ask(daemon, "rm -rf .build", TEXT)
    daemon._forget_session("g1")
    assert daemon._permission_snapshot() == []
    _grok_ask(daemon, "ls", OTHER)
    row = daemon._permission_snapshot()[0]
    assert (row["description"], row["input_preview"]) == ("rm -rf .build", TEXT)


def test_grok_takes_a_new_request_s_words(grok):
    daemon, log = grok
    _grok_log(log)
    _grok_ask(daemon, "first")
    _grok_log(log, ts="2026-12-25T10:01:00Z")
    _grok_ask(daemon, "second")
    rows = daemon._permission_snapshot()
    assert [r["description"] for r in rows] == ["second"]


def test_grok_keeps_the_words_when_the_newest_line_is_unreadable(grok):
    daemon, log = grok
    _grok_log(log)
    _grok_ask(daemon, "rm -rf .build", TEXT)
    before = daemon._permission_snapshot()
    with log.open("a", encoding="utf-8") as fh:
        fh.write('{"type": "permission_requested", "tool_na')
    assert grok_events.permission_pending(str(log)) is True
    _grok_ask(daemon, "ls", OTHER)
    assert daemon._permission_snapshot() == before
    daemon._forget_session("g1")
    _grok_ask(daemon, "ls", OTHER)
    assert daemon._permission_snapshot() == []


@pytest.mark.parametrize("moved_on", [False, True])
def test_grok_allow_presses_only_for_the_request_that_was_read(
        grok, monkeypatch, moved_on):
    """The next request can be open before its own hook has arrived."""
    daemon, log = grok
    _grok_log(log, command="ls")
    _grok_ask(daemon, "ls")
    (rid, row), = daemon._permission_requests.items()
    if moved_on:
        with log.open("a", encoding="utf-8") as fh:
            fh.write('{"type": "permission_resolved"}\n')
        _grok_log(log, command="rm -rf .build", ts="2026-12-25T10:01:00Z")
    looked = []

    class Pty:
        def screen(self, handle):
            looked.append(handle)

    monkeypatch.setattr(daemon, "_pty", Pty())
    monkeypatch.setattr(daemon, "_pty_exited", lambda handle: False)
    ok, detail = asyncio.run(daemon._grok_permission_key_now(
        rid, row, "allow", "g1", "h1"))
    assert not ok
    assert looked == ([] if moved_on else ["h1"])
    assert ("already been answered" in detail) is moved_on


def test_grok_s_own_record_is_shown_before_the_message(grok):
    daemon, log = grok
    _grok_log(log, command="rm -rf .build")
    _grok_ask(daemon, "ls", OTHER)
    row = daemon._permission_snapshot()[0]
    assert row["description"] == "rm -rf .build"
    assert "rm -rf .build" in row["input_preview"]
    assert "ls" not in row["input_preview"]
    assert "ask_mark" not in row


def test_grok_remembers_a_bounded_number_of_requests(grok):
    daemon, log = grok
    for n in range(80):
        _grok_log(log, ts=f"2026-12-25T10:00:{n:02d}Z")
        _grok_ask(daemon, f"words {n}")
    assert len(daemon._grok_ask_words) == 64


def test_grok_mark_is_empty_without_an_open_request(tmp_path):
    log = tmp_path / "events.jsonl"
    assert grok_events.permission_request_mark(str(log)) == ""
    _grok_log(log)
    assert len(grok_events.permission_request_mark(str(log))) == 64
    with log.open("a", encoding="utf-8") as fh:
        fh.write('{"type": "permission_resolved"}\n')
    assert grok_events.permission_request_mark(str(log)) == ""


def _grok_store(monkeypatch, tmp_path, *sids):
    """A real Grok session store, so ids are resolved the way they are live."""
    store = tmp_path / "sessions"
    logs = []
    for sid in sids:
        directory = store / "%2Fx" / sid
        directory.mkdir(parents=True)
        logs.append(directory / "events.jsonl")
    monkeypatch.setattr(grok_roster, "SESSIONS_DIR", store)
    daemon = BobDaemon(headless=True)
    monkeypatch.setattr(daemon, "_pty_handle_for", lambda *a: None)
    for sid in sids:
        daemon._session_states[sid] = {"state": "waiting", "pid": 1,
                                       "last_event": 0}
    return daemon, logs


def _grok_register(daemon, sid, words):
    daemon._register_grok_permission(sid, {
        "provider": "grok", "cwd": "/x", "tool_name": "run_terminal_command",
        "description": words, "input_preview": words})


def _grok_shown(daemon, sid):
    return [(r["description"], r["input_preview"])
            for r in daemon._permission_snapshot() if r["session_id"] == sid]


def test_grok_alias_session_ids_cannot_push_out_open_words(monkeypatch,
                                                           tmp_path):
    daemon, (log,) = _grok_store(monkeypatch, tmp_path, "g1")
    _grok_log(log)
    _grok_register(daemon, "g1", "rm -rf .build")
    for n in range(1, 65):
        _grok_register(daemon, "g1" + "/." * n, "x")
    daemon._forget_session("g1")
    daemon._session_states["g1"] = {"state": "waiting", "pid": 1,
                                    "last_event": 0}
    _grok_register(daemon, "g1", "ls")
    assert _grok_shown(daemon, "g1") == [("rm -rf .build", "rm -rf .build")]
    assert len(daemon._grok_ask_words) == 1


def test_grok_other_requests_cannot_push_out_open_words(monkeypatch, tmp_path):
    daemon, (log, other) = _grok_store(monkeypatch, tmp_path, "g1", "g2")
    _grok_log(log)
    _grok_register(daemon, "g1", "rm -rf .build")
    for n in range(80):
        _grok_log(other, ts=f"2026-12-25T11:00:{n:02d}Z")
        _grok_register(daemon, "g2", f"words {n}")
    daemon._forget_session("g1")
    daemon._session_states["g1"] = {"state": "waiting", "pid": 1,
                                    "last_event": 0}
    _grok_register(daemon, "g1", "ls")
    assert _grok_shown(daemon, "g1") == [("rm -rf .build", "rm -rf .build")]
    assert len(daemon._grok_ask_words) == 64


@pytest.mark.parametrize("sid", [
    "g1/.", "g1/./.", "g1/", "./g1", "..", ".", "../%2Fx/g1", "g*", "g?",
    "[g]1", "g1\0"])
def test_grok_session_id_must_be_one_plain_name(tmp_path, sid):
    (tmp_path / "%2Fx" / "g1").mkdir(parents=True)
    assert grok_roster.session_dir(sid, "/x", tmp_path) is None
    assert grok_roster.session_dir(sid, "", tmp_path) is None


@pytest.mark.parametrize("sid", [
    "0199e4a2-7b1c-7d3e-9a41-2f6c8b0d5e17", "g-head", "sid_1.v2"])
def test_grok_real_session_ids_still_resolve(tmp_path, sid):
    directory = tmp_path / "%2Fx" / sid
    directory.mkdir(parents=True)
    assert grok_roster.session_dir(sid, "/x", tmp_path) == directory
    assert grok_roster.session_dir(sid, "", tmp_path) == directory


@pytest.mark.parametrize("cwd", ["..", "."])
def test_grok_cwd_cannot_step_out_of_the_store(tmp_path, cwd):
    store = tmp_path / "sessions"
    store.mkdir()
    (tmp_path / "g1").mkdir()
    (store / "g1").mkdir()
    assert grok_roster.session_dir("g1", cwd, store) is None
