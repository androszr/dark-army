"""A delegate tab is named by its name, never its id.

The person's word (21 Dec 2026): "make sure when you write me you hand to
lead agent - you give me his name - not tab id." Every line the Chief Agent
and Dark Army show names a Lead Agents tab by the face its session wears
(Alpha on the main tab, then Bravo, Charlie, Delta); the id stays only where
a tool addresses the tab, and `dark_army_delegate`'s `tab` takes the name.
"""
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import chief, channel_server
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)

REPO = Path(__file__).resolve().parents[2]
CHIEF = "chief-sid"


def _flat(text: str) -> str:
    return " ".join(text.split())


def _tabs(d, monkeypatch, faces, cats=None, custom=None):
    """Lead Agents' main tab `lead-1` and extra tab `03d198fb` (`lead-2`),
    with the faces their sessions wear."""
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: sid == CHIEF)
    monkeypatch.setattr(d, "mission_snapshot", lambda: {
        "alive": True, "session_id": "lead-1", "main_name": "",
        "tabs": [{"id": "03d198fb", "session_id": "lead-2", "alive": True,
                  "name": (custom or {}).get("03d198fb", "")}]})
    monkeypatch.setattr(d, "_mission_extras", lambda: [])
    d._nicknames_shown = dict(faces)
    cats = cats or {"lead-1": "sleeping", "lead-2": "sleeping"}
    monkeypatch.setattr(d, "_reconciled_categories", lambda: dict(cats))
    monkeypatch.setattr(d, "_prompts_by_session", lambda: {})
    d._agents_snapshot_cache = {"sleeping": [
        {"session_id": sid, "name": "Lead Agents - Ready", "last_text": ""}
        for sid in ("lead-1", "lead-2")]}


def test_the_pool_labels_each_tab_by_its_face(daemon, monkeypatch):
    d, _store = daemon
    _tabs(d, monkeypatch, {"lead-1": "Alpha", "lead-2": "Bravo"})
    pool = d._delegate_pool("mission")
    assert [(p["tab"], p["label"]) for p in pool] == [
        ("main", "Alpha"), ("03d198fb", "Bravo")]
    for p in pool:
        assert "03d198fb" not in p["label"]


def test_without_a_face_the_persons_name_then_the_id(daemon, monkeypatch):
    d, _store = daemon
    _tabs(d, monkeypatch, {}, custom={"03d198fb": "Docs"})
    labels = [p["label"] for p in d._delegate_pool("mission")]
    assert labels == ["main tab", "Docs"]
    _tabs(d, monkeypatch, {})
    assert [p["label"] for p in d._delegate_pool("mission")] == [
        "main tab", "tab 03d198fb"]


@pytest.mark.asyncio
async def test_the_delegate_reply_names_the_lead(daemon, monkeypatch):
    d, _store = daemon
    _tabs(d, monkeypatch, {"lead-1": "Alpha", "lead-2": "Bravo"},
          cats={"lead-1": "running", "lead-2": "sleeping"})
    monkeypatch.setattr(d, "reply_to_session", AsyncMock(return_value=(True, "")))
    ok, detail = await d.chief_delegate(CHIEF, "mission", "look at X")
    assert ok, detail
    # The Leads' states follow (`_with_states`).
    assert detail.startswith("handed to Lead Agents (Bravo). Leads now: ")
    assert d._chief_state()["delegations"]["lead-2"]["label"] == "Bravo"


@pytest.mark.asyncio
async def test_tab_takes_the_name_in_any_case(daemon, monkeypatch):
    d, _store = daemon
    _tabs(d, monkeypatch, {"lead-1": "Alpha", "lead-2": "Bravo"})
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    ok, detail = await d.chief_delegate(CHIEF, "mission", "carry on", tab="bravo")
    assert ok and detail.startswith("handed to Lead Agents (Bravo). ")
    assert reply.await_args.args[0] == "lead-2"
    # The id and `main` still work.
    ok, _ = await d.chief_delegate(CHIEF, "mission", "more", tab="main")
    assert ok and reply.await_args.args[0] == "lead-1"
    d._chief_state()["delegations"].clear()
    ok, _ = await d.chief_delegate(CHIEF, "mission", "more", tab="03d198fb")
    assert ok and reply.await_args.args[0] == "lead-2"
    ok, detail = await d.chief_delegate(CHIEF, "mission", "x", tab="Zulu")
    assert not ok


@pytest.mark.asyncio
async def test_a_busy_named_tab_queues_under_its_name(daemon, monkeypatch):
    d, _store = daemon
    _tabs(d, monkeypatch, {"lead-1": "Alpha", "lead-2": "Bravo"},
          cats={"lead-1": "running", "lead-2": "running"})
    monkeypatch.setattr(d, "_delegate_queued", AsyncMock())
    ok, detail = await d.chief_delegate(CHIEF, "mission", "later", tab="Bravo")
    assert ok and detail.startswith("Lead Agents (Bravo) is busy")
    assert "03d198fb" not in detail
    assert d._chief_state()["queued"]["03d198fb"]


def test_the_briefing_lines_and_asks_name_the_lead():
    assert chief.answer_line("mission", "done", "Charlie").startswith(
        "\u21a9 Lead Agents (Charlie) answered")
    ask = chief.ask_line("mission", f"Done.\n\n{chief.ASK_MARKER} Push it?", "Charlie")
    assert ask.startswith("\u2753 Lead Agents (Charlie) asks")
    assert chief.coordination_line("finished", "T", "Delta").startswith(
        "\u21e2 Lead Agents (Delta)")


def test_an_open_ask_carries_the_name_as_who(daemon, monkeypatch):
    d, _store = daemon
    monkeypatch.setattr(d, "_notify_board", lambda: None)
    state = d._chief_state()
    d._chief_ask_open(state, "lead-2", "mission", "Bravo",
                      f"Done.\n\n{chief.ASK_MARKER} Push it?\n1. Yes\n2. No", 1.0)
    assert state["open_asks"][-1]["who"] == "Lead Agents (Bravo)"


def test_the_tool_and_brief_ask_whether_it_is_a_new_job():
    schema = channel_server.DELEGATE_TOOL["inputSchema"]
    assert schema["required"] == ["target", "message", "cards", "new_job"]
    assert schema["properties"]["new_job"]["type"] == "boolean"
    brief = _flat((REPO / "docs" / "chief-agent-brief.md").read_text())
    assert "`new_job` true on a hand-off to a named Lead" in brief


def test_the_tool_and_briefs_say_name_not_id():
    tool = channel_server.DELEGATE_TOOL
    assert "naming the tab by its name (Alpha, Bravo, Charlie, Delta)" in tool["description"]
    assert "name a tab only by its name, never by an id" in tool["description"]
    assert "its name from a briefing, e.g. 'Bravo'" in _flat(
        tool["inputSchema"]["properties"]["tab"]["description"])
    brief = _flat((REPO / "docs" / "chief-agent-brief.md").read_text())
    assert "**Name a Lead by its name, never by an id.**" in brief
    assert "never \"tab 03d198fb\"" in brief
    assert "set to that tab's name (`Bravo`; its id or `main` work too)" in brief
    doc = _flat((REPO / "docs" / "chief-agent.md").read_text())
    assert "**A tab is named by its name, never its id**" in doc
    assert "`_delegate_name`" in doc and "`_delegate_entry`" in doc
