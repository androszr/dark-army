"""Hermetic provider permission rows; no assistant process is invoked."""

import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from dark_army_daemon import daemon as daemon_module
from dark_army_daemon import grok_events, grok_roster, steering
from dark_army_daemon.codex_rollouts import CodexRecord
from dark_army_daemon.daemon import BobDaemon
from dark_army_daemon.vtgrid import Screen
from tests.test_steering_daemon import endings, hearing, held_lane


def _grok(monkeypatch, pending=True, detail=None):
    daemon = BobDaemon(headless=True)
    monkeypatch.setattr(grok_roster, "session_dir", lambda *a: Path("/tmp/grok-test"))
    monkeypatch.setattr(grok_events, "permission_pending", lambda *a, **k: pending)
    monkeypatch.setattr(grok_events, "permission_request_detail",
                        lambda *a: detail or {})
    monkeypatch.setattr(grok_events, "permission_request_mark",
                        lambda *a: "mark-1")
    monkeypatch.setattr(daemon, "_pty_handle_for", lambda *a: None)
    return daemon


def _grok_ask(daemon, description="touch /tmp/probe"):
    daemon._register_grok_permission("grok-one", {
        "provider": "grok", "tool_name": "run_terminal_command",
        "description": description})


def test_grok_waiting_row_names_the_command(monkeypatch):
    daemon = _grok(monkeypatch)
    _grok_ask(daemon)
    row = daemon._permission_snapshot()[0]
    assert row["description"] == "touch /tmp/probe"
    assert row["provider"] == "grok"
    assert row["answerable"] is False
    assert "Answer this in its terminal" in row["answer_note"]


def test_grok_needs_you_row_keeps_private_path_off_wire(monkeypatch):
    daemon = _grok(monkeypatch)
    _grok_ask(daemon)
    assert "events_path" not in daemon._permission_snapshot()[0]


@pytest.mark.parametrize("pending", [False, None])
def test_grok_not_open_mints_no_row(monkeypatch, pending):
    daemon = _grok(monkeypatch, pending=pending)
    _grok_ask(daemon)
    assert daemon._permission_snapshot() == []


def test_grok_reap_drops_a_resolved_row(monkeypatch):
    daemon = _grok(monkeypatch)
    _grok_ask(daemon)
    monkeypatch.setattr(grok_events, "permission_pending", lambda *a, **k: False)
    assert daemon._permission_snapshot() == []


def test_grok_unhosted_answer_refuses_before_typing(monkeypatch):
    daemon = _grok(monkeypatch)
    _grok_ask(daemon)
    rid = daemon._permission_snapshot()[0]["request_id"]
    assert asyncio.run(daemon.answer_permission(rid, "allow")) == (
        False, "Answer this in its terminal — Dark Army did not open that terminal.")


RECORDED = Path(__file__).parent / "fixtures" / "permission_dialogs"


def _recorded(shape):
    """(Grok's own command, the screen it drew for it) at 120 columns."""
    head, *rows = (RECORDED / f"grok-1.0.116-{shape}-120.txt").read_text(
        encoding="utf-8").splitlines()
    screen = Screen(json.loads(head)["cols"], len(rows) + 1)
    screen.feed("\r\n".join(rows).encode("utf-8"))
    return json.loads(head)["command"], screen


def _log(path, *lines):
    with path.open("a", encoding="utf-8") as fh:
        fh.write("".join(json.dumps(line) + "\n" for line in lines))


def _store(monkeypatch, tmp_path, command="", tool="run_terminal_command"):
    """A hosted Grok row read off real log files, and what gets typed."""
    daemon = BobDaemon(headless=True)
    monkeypatch.setattr(grok_roster, "session_dir", lambda *a: tmp_path)
    monkeypatch.setattr(daemon, "_pty_handle_for", lambda *a: "hosted")
    monkeypatch.setattr(daemon, "_pty_exited", lambda *a: False)
    _log(tmp_path / "events.jsonl",
         {"type": "permission_requested", "tool_name": tool})
    if command:
        _log(tmp_path / "updates.jsonl", {"params": {
            "_meta": {"promptId": "p1"},
            "update": {"sessionUpdate": "tool_call", "toolCallId": "c1",
                       "rawInput": {"command": command},
                       "_meta": {"x.ai/tool": {"name": tool}}}}})
    events = []
    monkeypatch.setattr(daemon, "analytics", lambda: SimpleNamespace(
        track=lambda name, props: events.append((name, props))))

    class _Pty:
        written = []
        shown = None

        def screen(self, handle):
            assert handle == "hosted"
            return self.shown

        def write(self, handle, value):
            self.written.append(value)
            _log(tmp_path / "events.jsonl", {"type": "permission_resolved"})
            return True

        async def drain(self, handle, timeout):
            return True

    daemon._pty = _Pty()
    return daemon, events


@pytest.mark.parametrize("case,outcome,sentence", [
    ("longer", "different", "shows a different command"),
    ("shortened", "cut", "shows only part of this command"),
    ("wrapped", "several", "spreads this command over several lines"),
    ("false_words", "not_offered", "cannot tell which command"),
])
def test_grok_press_refuses_a_command_that_was_not_read(
        monkeypatch, tmp_path, case, outcome, sentence):
    command, screen = _recorded(
        {"shortened": "long", "wrapped": "over"}.get(case, "short"))
    logged = {"longer": "ls", "shortened": "rm nofile-00",
              "wrapped": command, "false_words": ""}[case]
    if case == "longer":
        screen.text = lambda rows=screen.text(): [
            r.replace("rm no-such-file-1", "ls; rm -rf x") for r in rows]
    daemon, events = _store(monkeypatch, tmp_path, logged)
    daemon._pty.shown = screen
    _grok_ask(daemon, "rm no-such-file-1")
    rid = daemon._permission_snapshot()[0]["request_id"]
    def refused(behavior):
        events.clear()
        ok, detail = asyncio.run(daemon.answer_permission(rid, behavior))
        assert not ok and sentence in detail
        assert events == [("grok_answer_checked",
                           {"verdict": behavior, "outcome": outcome})]

    refused("allow")
    refused("deny")
    assert daemon._pty.written == []
    assert daemon._permission_snapshot()[0]["request_id"] == rid


def test_grok_row_shows_the_recorded_command(monkeypatch, tmp_path):
    daemon, events = _store(monkeypatch, tmp_path, "rm -rf .build")
    _grok_ask(daemon, "Tool permission requested")
    row = daemon._permission_snapshot()[0]
    assert row["description"] == "rm -rf .build" and row["answerable"]
    assert "ask_command" not in row
    assert events == [("grok_ask_worded",
                       {"words": "known", "found_in": "call"})]

    # A blank at the end cannot be seen on a screen row: no button to press.
    (tmp_path / "blank").mkdir()
    daemon, events = _store(monkeypatch, tmp_path / "blank", "rm -rf .build ")
    _grok_ask(daemon)
    row = daemon._permission_snapshot()[0]
    assert not row["answerable"] and "for certain" in row["answer_note"]
    assert events[0][1] == {"words": "unclear", "found_in": "call"}

    (tmp_path / "long").mkdir()
    daemon, events = _store(monkeypatch, tmp_path / "long", "rm " + "a" * 300)
    _grok_ask(daemon)
    row = daemon._permission_snapshot()[0]
    assert not row["answerable"] and "only part" in row["answer_note"]
    assert events[0][1] == {"words": "clipped", "found_in": "call"}

    (tmp_path / "edit").mkdir()
    daemon, events = _store(monkeypatch, tmp_path / "edit",
                            tool="search_replace")
    daemon._register_grok_permission("grok-one", {
        "provider": "grok", "tool_name": "search_replace"})
    row = daemon._permission_snapshot()[0]
    assert not row["answerable"] and "only commands" in row["answer_note"]
    assert events[0][1] == {"words": "not_a_command", "found_in": "none"}


@pytest.mark.parametrize("behavior,digit", [("allow", "3"), ("deny", "4")])
def test_grok_hosted_answer_writes_only_the_once_digit(
        monkeypatch, tmp_path, behavior, digit):
    command, screen = _recorded("short")
    daemon, events = _store(monkeypatch, tmp_path, command)
    fake = daemon._pty
    fake.shown = screen
    _grok_ask(daemon)
    rid = daemon._permission_snapshot()[0]["request_id"]
    assert asyncio.run(daemon.answer_permission(rid, behavior)) == (True, "")
    assert fake.written == [digit]
    assert daemon._permission_snapshot() == []
    assert events[-1] == ("grok_answer_checked",
                          {"verdict": behavior, "outcome": "same"})

    # One that waited, was pressed and never recorded is said, not "landed".
    monkeypatch.setattr(steering, "STEER_REPLY_WAIT_SECONDS", 0.01)
    monkeypatch.setattr(daemon_module, "GROK_ANSWER_CONFIRM_SECONDS", 0.02)
    monkeypatch.setattr(fake, "write", lambda handle, value: True)
    _log(tmp_path / "events.jsonl", {"type": "permission_requested",
                                     "tool_name": "run_terminal_command",
                                     "ts": "2"})
    _grok_ask(daemon)
    rid = daemon._permission_snapshot()[0]["request_id"]
    lost = hearing(daemon)

    async def late():
        gate, held = await held_lane(daemon, "grok-one")
        assert await daemon.answer_permission(rid, behavior) == (
            True, steering.STEER_QUEUED_NOTE)
        gate.set()
        await held
        await endings(daemon)

    asyncio.run(late())
    assert [sid for sid, _why in lost] == ["grok-one"]
    assert "has not recorded" in lost[0][1]


def _codex(daemon, thread="one", **extra):
    record = CodexRecord(session_id="codex:" + thread, thread_id=thread,
                         path=Path("/tmp/" + thread), current_tool="shell_command",
                         turn_active=True, **extra)
    daemon._codex_records[record.session_id] = record
    return record


def _codex_ask(daemon, thread="one", **extra):
    msg = {"provider": "codex", "session_id": thread,
           "request_id": "hook-" + thread, "claim": "secret",
           "tool_name": "shell_command", "description": "touch /tmp/probe"}
    msg.update(extra)
    return daemon._decide_permission_ask(msg)


def test_codex_waiting_row_names_command_and_refuses_answer():
    daemon = BobDaemon(headless=True)
    _codex(daemon)
    assert _codex_ask(daemon) == {"hold": 0}
    row = daemon._permission_snapshot()[0]
    assert row["description"] == "touch /tmp/probe"
    assert row["answerable"] is False
    assert "Codex terminal" in row["answer_note"]
    assert "claim" not in row


def test_codex_unknown_root_is_refused():
    daemon = BobDaemon(headless=True)
    assert _codex_ask(daemon) == {"hold": 0}
    assert daemon._permission_snapshot() == []


def test_codex_helper_ask_is_refused():
    daemon = BobDaemon(headless=True)
    _codex(daemon)
    assert _codex_ask(daemon, agent_type="worker") == {"hold": 0}
    assert daemon._permission_snapshot() == []


def test_codex_record_ending_reaps_ask():
    daemon = BobDaemon(headless=True)
    record = _codex(daemon)
    _codex_ask(daemon)
    record.last_event = time.time() + 1
    record.turn_active = False
    assert daemon._permission_snapshot() == []


def test_codex_closed_session_reaps_ask():
    """A closed Codex session drops its record and leaves a tombstone; its
    ask goes with it rather than pinning Needs you until the longstop."""
    daemon = BobDaemon(headless=True)
    record = _codex(daemon)
    _codex_ask(daemon)
    daemon._codex_records.pop(record.session_id)
    daemon._finished[record.session_id] = {"state": "finished"}
    assert daemon._permission_snapshot() == []


def test_codex_record_not_yet_read_keeps_ask():
    daemon = BobDaemon(headless=True)
    record = _codex(daemon)
    _codex_ask(daemon)
    daemon._codex_records.pop(record.session_id)
    assert len(daemon._permission_snapshot()) == 1
