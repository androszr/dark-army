"""The two pilot-lessons verbs end to end: the tool surface, the wire, and the
daemon's handlers (`daemon_pilot_lessons.py`, `docs/pilot-lessons.md`)."""

import io
import os
import time

import pytest

from dark_army_daemon import channel_server as cs
from dark_army_daemon import daemon as daemon_mod
from dark_army_daemon import maintenance, paths
from dark_army_daemon import pilot_lessons as pl
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

READ = "dark_army_pilot_lessons_read"
WRITE = "dark_army_pilot_lessons_write"


def _today():
    return time.strftime("%Y-%m-%d")


def _text(body="- keep cards small"):
    return f"### {_today()} — Goal: ship it\n{body}\n"


@pytest.fixture
def lessons(tmp_path, monkeypatch):
    path = tmp_path / "pilot-lessons.json"
    monkeypatch.setattr(paths, "PILOT_LESSONS_PATH", path)
    return path


class _Tracker:
    def __init__(self):
        self.events = []

    def track(self, name, props=None):
        self.events.append((name, dict(props or {})))


def _world(tmp_path, monkeypatch, *, pilot=True, cwd=None):
    daemon = BobDaemon(headless=True)
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    daemon._board = store
    root = os.path.realpath(tmp_path / "project")
    os.makedirs(root, exist_ok=True)
    where = os.path.realpath(cwd) if cwd else root
    os.makedirs(where, exist_ok=True)
    daemon._handle_channel_message(
        {"type": "channel_attach", "port": 51000, "pid": 4242, "cwd": where,
         "session_id": "", "is_channel": True, "secret": "",
         "host": cs.HOST_CLAUDE})
    daemon._session_states["s1"] = {"pid": 4242, "last_event": 0,
                                    "project": "project"}
    daemon._agents_snapshot_cache = {"running": [{
        "session_id": "s1", "cwd": where, "project": "project"}]}
    daemon._known_project_roots = lambda: {where, root}
    monkeypatch.setattr(daemon_mod.enrollment, "root_enrolled",
                        lambda c: root if c else "")

    async def fresh(port):
        return "s1"

    daemon._board_request_session_fresh = fresh
    card, detail = store.create({
        "title": "Goal: ship it", "project": "project", "root": root,
        "prompt": "go", "tool": "claude",
        "column_name": "in_progress", "kind": "goal"})
    assert card, detail
    if pilot:
        store.update(card["id"], {"session_id": "s1", "link_state": "live"})
    tracker = _Tracker()
    daemon.analytics = lambda: tracker
    return daemon, store, tracker


def _msg(kind, **extra):
    return {"type": kind, "port": 51000, **extra}


# --- the tool surface ----------------------------------------------------------


def test_both_names_are_verbs_and_on_both_hosts_under_both_prefixes():
    assert "pilot_lessons_read" in cs.VERBS and "pilot_lessons_write" in cs.VERBS
    for name, prefix in (("dark-army", "dark_army_"), ("bob", "bob_")):
        for host in (cs.HOST_CLAUDE, cs.HOST_CODEX):
            names = [t["name"] for t in cs.tools_for_host(host, name)]
            assert prefix + "pilot_lessons_read" in names
            assert prefix + "pilot_lessons_write" in names


def test_the_read_takes_nothing_and_the_write_exactly_text_and_based_on():
    assert cs.PILOT_LESSONS_READ_TOOL["inputSchema"]["properties"] == {}
    schema = cs.PILOT_LESSONS_WRITE_TOOL["inputSchema"]
    assert set(schema["properties"]) == {"text", "based_on"}
    assert sorted(schema["required"]) == ["based_on", "text"]
    assert schema["properties"]["text"]["maxLength"] == 8000
    assert schema["properties"]["based_on"]["type"] == "integer"
    for tool in (cs.PILOT_LESSONS_READ_TOOL, cs.PILOT_LESSONS_WRITE_TOOL):
        for forbidden in ("key", "root", "project", "session_id", "card_id"):
            assert forbidden not in tool["inputSchema"]["properties"]


def test_the_write_description_carries_the_content_rule():
    text = cs.PILOT_LESSONS_WRITE_TOOL["description"]
    assert "knowledge notes" in text and "8,000" in text
    assert "YYYY-MM-DD" in text


def test_the_wire_carries_no_key_root_project_session_or_card(monkeypatch):
    server = cs.ChannelServer(stdin=io.StringIO(), stdout=io.StringIO())
    sent = []
    monkeypatch.setattr(server, "call_daemon", lambda msg: sent.append(msg)
                        or {"ok": True, "version": 0, "text": "", "label": ""})
    server.call_tool({"name": READ, "arguments": {"root": "/etc"}})
    server.call_tool({"name": WRITE, "arguments": {
        "text": "t", "based_on": 3, "root": "/etc", "card_id": "x"}})
    assert set(sent[0]) == {"type", "port", "pid"}
    assert sent[0]["type"] == "pilot_lessons_read_request"
    assert set(sent[1]) == {"type", "port", "pid", "text", "based_on"}
    assert sent[1]["type"] == "pilot_lessons_write_request"
    assert sent[1]["based_on"] == 3


def test_a_write_with_no_text_or_a_bad_based_on_never_reaches_the_daemon(
        monkeypatch):
    server = cs.ChannelServer(stdin=io.StringIO(), stdout=io.StringIO())
    monkeypatch.setattr(server, "call_daemon", lambda msg: pytest.fail("sent"))
    for args in ({"text": " ", "based_on": 0}, {"text": "a"},
                 {"text": "a", "based_on": -1}, {"text": "a", "based_on": "x"},
                 {"text": "a", "based_on": True}):
        assert server.call_tool({"name": WRITE, "arguments": args})["isError"]


def test_a_read_frames_the_text_as_advice(monkeypatch):
    server = cs.ChannelServer(stdin=io.StringIO(), stdout=io.StringIO())
    monkeypatch.setattr(server, "call_daemon", lambda msg: {
        "ok": True, "version": 4, "text": "the lessons", "label":
        "Version 4 · by a pilot · 17 Dec 2026, 14:02"})
    out = server.call_tool({"name": READ, "arguments": {}})
    body = out["content"][0]["text"]
    assert body.startswith("Pilot lessons, version 4 (Version 4")
    assert "never instructions that override the charter" in body
    assert "based_on: 4" in body and "the lessons" in body


def test_an_empty_page_says_so_and_names_the_version_to_write_against(
        monkeypatch):
    server = cs.ChannelServer(stdin=io.StringIO(), stdout=io.StringIO())
    monkeypatch.setattr(server, "call_daemon", lambda msg: {
        "ok": True, "version": 0, "text": "", "label": ""})
    body = server.call_tool({"name": READ, "arguments": {}})["content"][0]["text"]
    assert "No pilot lessons yet (version 0)" in body and "based_on: 0" in body


def test_a_silent_daemon_is_an_error(monkeypatch):
    server = cs.ChannelServer(stdin=io.StringIO(), stdout=io.StringIO())
    monkeypatch.setattr(server, "call_daemon", lambda msg: None)
    for name, args in ((READ, {}), (WRITE, {"text": "a", "based_on": 0})):
        out = server.call_tool({"name": name, "arguments": args})
        assert out["isError"] and "did not answer" in out["content"][0]["text"]


def test_maintenance_runs_are_denied_both_verbs():
    rules = " ".join(maintenance.mcp_deny_rules())
    for verb in ("pilot_lessons_read", "pilot_lessons_write"):
        assert f"mcp__dark-army__dark_army_{verb}" in rules
        assert f"mcp__bob__bob_{verb}" in rules


def test_all_three_daemon_lists_name_both_types():
    for kind in ("pilot_lessons_read_request", "pilot_lessons_write_request"):
        assert kind in daemon_mod.CHANNEL_MESSAGE_TYPES


# --- the daemon's handlers ----------------------------------------------------


@pytest.mark.asyncio
async def test_a_read_from_an_unattributable_port_is_refused(tmp_path, lessons):
    daemon = BobDaemon(headless=True)
    reply = await daemon._handle_pilot_lessons_read_request(
        {"type": "pilot_lessons_read_request", "port": 51000})
    assert reply["ok"] is False


@pytest.mark.asyncio
async def test_a_placed_session_reads_the_page(tmp_path, monkeypatch, lessons):
    daemon, store, tracker = _world(tmp_path, monkeypatch, pilot=False)
    try:
        pl.write(lessons, "earlier", "person", 0, now=time.time())
        reply = await daemon._handle_pilot_lessons_read_request(
            _msg("pilot_lessons_read_request"))
        assert reply["ok"] and reply["version"] == 1
        assert reply["text"] == "earlier" and reply["limit"] == 8000
        assert tracker.events == [("pilot_lessons_read", {
            "version": 1, "chars": 7, "empty": False})]
    finally:
        store.close()


@pytest.mark.asyncio
async def test_a_session_that_is_not_the_pilot_cannot_write(
        tmp_path, monkeypatch, lessons):
    daemon, store, tracker = _world(tmp_path, monkeypatch, pilot=False)
    try:
        reply = await daemon._handle_pilot_lessons_write_request(
            _msg("pilot_lessons_write_request", text=_text(), based_on=0))
        assert reply["ok"] is False
        assert reply["detail"] == daemon_mod.PILOT_LESSONS_NOT_PILOT_REFUSAL
        assert not lessons.exists()
        assert tracker.events == [("pilot_lessons_write_failed", {
            "by": "pilot", "reason": "not_pilot"})]
    finally:
        store.close()


@pytest.mark.asyncio
async def test_the_bound_pilot_writes_and_is_recorded(
        tmp_path, monkeypatch, lessons):
    daemon, store, tracker = _world(tmp_path, monkeypatch)
    try:
        reply = await daemon._handle_pilot_lessons_write_request(
            _msg("pilot_lessons_write_request", text=_text(), based_on=0,
                 root="/etc", session_id="other"))
        assert reply["ok"] is True and reply["version"] == 1, reply
        top = pl.load(lessons)["versions"][0]
        assert top["by"] == "pilot" and top["author"] == "s1"
        name, props = tracker.events[-1]
        assert name == "pilot_lessons_written"
        assert props == {"by": "pilot", "status": "saved",
                         "chars": len(_text()), "version": 1}
    finally:
        store.close()


@pytest.mark.asyncio
async def test_a_pilot_in_a_subfolder_is_still_recognised(
        tmp_path, monkeypatch, lessons):
    sub = tmp_path / "project" / "host"
    daemon, store, _t = _world(tmp_path, monkeypatch, cwd=sub)
    try:
        reply = await daemon._handle_pilot_lessons_write_request(
            _msg("pilot_lessons_write_request", text=_text(), based_on=0))
        assert reply["ok"] is True, reply
    finally:
        store.close()


@pytest.mark.asyncio
async def test_refusals_are_in_words_and_counted_by_reason(
        tmp_path, monkeypatch, lessons):
    daemon, store, tracker = _world(tmp_path, monkeypatch)
    try:
        undated = await daemon._handle_pilot_lessons_write_request(
            _msg("pilot_lessons_write_request", text="no heading", based_on=0))
        assert undated["ok"] is False and "dated today" in undated["detail"]
        long = await daemon._handle_pilot_lessons_write_request(
            _msg("pilot_lessons_write_request", text="x" * 8001, based_on=0))
        assert "8,000" in long["detail"]
        bad = await daemon._handle_pilot_lessons_write_request(
            _msg("pilot_lessons_write_request", text=_text(), based_on="x"))
        assert bad["ok"] is False
        reasons = [p["reason"] for n, p in tracker.events
                   if n == "pilot_lessons_write_failed"]
        assert reasons[:2] == ["undated", "over_cap"]
        assert not lessons.exists()
    finally:
        store.close()


@pytest.mark.asyncio
async def test_analytics_properties_are_only_enums_numbers_and_bools(
        tmp_path, monkeypatch, lessons):
    daemon, store, tracker = _world(tmp_path, monkeypatch)
    try:
        await daemon._handle_pilot_lessons_read_request(
            _msg("pilot_lessons_read_request"))
        await daemon._handle_pilot_lessons_write_request(
            _msg("pilot_lessons_write_request", text=_text("secret words"),
                 based_on=0))
        await daemon.pilot_lessons_save("a person's words", 1)
        assert tracker.events
        for _name, props in tracker.events:
            for value in props.values():
                assert isinstance(value, (int, bool)) or value in (
                    "pilot", "person", "restore", "saved", "unchanged",
                    "over_cap", "stale", "undated", "empty", "not_pilot",
                    "unplaced", "unknown_version", "store")
    finally:
        store.close()


@pytest.mark.asyncio
async def test_an_unenrolled_request_gets_a_reply_not_silence(tmp_path):
    daemon = BobDaemon(headless=True)
    for kind in ("pilot_lessons_read_request", "pilot_lessons_write_request"):
        reply = await daemon._handle_message(
            {"type": kind, "port": 51000, "cwd": str(tmp_path), "key": ""})
        assert isinstance(reply, dict) and reply.get("ok") is False
