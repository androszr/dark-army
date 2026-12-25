"""Who asked decides how Lead Agents builds, and Lead Agents presses Start.

The person's word (21 Dec 2026, corrected the same day):

1. A build the Chief Agent hands down goes through a card: Lead Agents
   plans it, starts the card so it runs as its own card session, and
   follows it through. What the person types straight into a Lead Agents
   tab ("build all directly from here") may be built in that tab.
2. Lead Agents presses Start itself, on the person's behalf, under every
   guard, and says "I'll start it and follow it through"; it never tells
   the person Start is theirs to press. A tab the person types into has a
   Start of its own (`daemon_handoff_verbs.DIRECT_ACTIONS`).
"""
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import channel_server, daemon_handoff_verbs as hv, mission
from dark_army_daemon import lead_permission
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)

REPO = Path(__file__).resolve().parents[2]


def _read(rel: str) -> str:
    return (REPO / rel).read_text()


def _flat(text: str) -> str:
    return " ".join(text.split())


WRONG = ("That one press is yours", "You press Start on each one")


def test_lead_brief_splits_the_route_by_who_asked():
    brief = _flat(_read("docs/mission-control-brief.md"))
    assert "Who asked decides the route" in brief
    assert "**The person, typing into this tab** — their own words are their word." in brief
    assert '"Build all directly from here"' in brief
    assert "an explicit instruction to build outranks the card route" in brief
    assert "then make the change here" in brief
    assert ("a build always goes through a card: you plan and coordinate, a "
            "card session builds.") in brief
    assert "you never edit product code in your own tab on his hand-off" in brief
    assert "its own card session in its own worktree" in brief
    assert "`dispatch.guard` under `_dispatch_lock`" in brief


def test_lead_brief_presses_start_itself():
    brief = _flat(_read("docs/mission-control-brief.md"))
    assert "you press Start yourself, on the person's behalf" in brief
    assert '"I\'ll start it and follow it through"' in brief
    assert "never** tell the person that Start is theirs to press" in brief
    assert "the card waits in the queue" in brief
    assert ("works both on the Chief Agent's hand-off and when the person "
            "typed the request into this tab") in brief
    # The ask is left for a person who wants to press it themselves.
    assert "only for when the person says they want to press Start themselves" in brief
    for wrong in WRONG:
        assert wrong not in brief


def test_lead_opening_line_and_description():
    assert "make the change" in mission.OPENING_PROMPT
    assert "start the card yourself" in mission.OPENING_PROMPT
    assert "build what the Chief Agent hands you only through a card" in mission.OPENING_PROMPT
    assert "edits files" in mission.AGENT_DESCRIPTION
    assert "starts cards itself" in mission.AGENT_DESCRIPTION
    assert mission.OPENING_PROMPT in mission.OPENING_PROMPTS
    assert mission.LEGACY_OPENING_PROMPT in mission.OPENING_PROMPTS


def test_chief_brief_hands_builds_down_and_never_says_start_is_theirs():
    brief = _flat(_read("docs/chief-agent-brief.md"))
    assert "**A build you hand down always goes through a card**" in brief
    assert "presses Start itself on the person's behalf" in brief
    assert "that tab may build it right there" in brief
    assert '"Lead Agents will start it and follow it through"' in brief
    for wrong in WRONG:
        assert wrong not in brief


def test_chief_contract_states_both_rules():
    doc = _read("docs/chief-agent.md")
    section = doc[doc.index("## What a hand-off may do"):doc.index("## The briefing")]
    flat = _flat(section)
    assert "hands down goes through a card**" in flat
    assert "**What the person types straight into a Lead Agents tab is theirs**" in flat
    assert "`daemon_handoff_verbs.DIRECT_ACTIONS`" in flat
    assert "`dispatch.guard` under `_dispatch_lock`" in flat


def test_claude_md_keeps_build_it_now_and_names_the_direct_start():
    flat = _flat(_read("CLAUDE.md"))
    assert "never edits product code in its own tab" not in flat
    assert "build it now** outranks the default" in flat
    assert ("`dark_army_handoff_action` (its Start also on the person's word "
            "typed into a Lead tab)") in flat


def test_tool_texts_send_a_start_to_the_handoff_action():
    handoff = channel_server.HANDOFF_TOOL["description"]
    assert "press Start yourself on the person's behalf" in handoff
    assert "the card waits in the queue" in handoff
    ask = channel_server.START_ASK_TOOL["description"]
    assert "Use it only when the person says they want to press Start themselves" in ask


def test_buildidea_skill_says_lead_agents_presses_start():
    skill = _flat(_read(".claude/skills/buildidea/SKILL.md"))
    assert "Lead Agents presses Start itself, on the person's behalf" in skill


def test_the_fast_track_is_the_one_exception_in_both_briefs():
    lead = _flat(_read("docs/mission-control-brief.md"))
    assert "**Fast track** (`docs/fast-track.md`), which Dark Army itself lands" in lead
    assert "Never commit on main by hand." in lead
    chief = _flat(_read("docs/chief-agent-brief.md"))
    assert "fast track, which Dark Army itself lands" in chief
    contract = _flat(_read("docs/chief-agent.md"))
    assert "fast track**, which Dark Army itself lands" in contract


# --- the direct Start --------------------------------------------------


def _lead_tab(d, monkeypatch, tabs=()):
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
    monkeypatch.setattr(d, "mission_snapshot", lambda: {
        "session_id": "lead-main", "alive": True, "tabs": list(tabs)})
    monkeypatch.setattr(d, "_board", object())
    monkeypatch.setattr(d, "_board_call", AsyncMock(return_value={
        "id": "c1", "title": "T", "column_name": "backlog"}))
    monkeypatch.setattr(d, "track_event", lambda e, p=None, **kw: None)
    monkeypatch.setattr(d, "_log_event", lambda kind, **kw: None)
    start = AsyncMock(return_value=(True, "starting"))
    monkeypatch.setattr(d, "dispatch_card", start)
    return start


@pytest.mark.asyncio
async def test_a_direct_lead_tab_may_press_start(daemon, monkeypatch):
    d, _store = daemon
    start = _lead_tab(d, monkeypatch)
    assert not d._carries_chief_handoff("lead-main")
    ok, _detail, _ = await d.handoff_action("lead-main", "start", {"card_id": "c1"})
    assert ok
    start.assert_awaited_with("c1")
    ok, _detail, _ = await d.handoff_action(
        "lead-main", "start_new_tab", {"card_id": "c1"})
    assert ok
    start.assert_awaited_with("c1", own_terminal=True)
    # No hand-off, so no coordination is recorded.
    assert not d._chief_state()["coordinating"]


@pytest.mark.asyncio
async def test_a_direct_lead_tab_gets_only_start(daemon, monkeypatch):
    d, _store = daemon
    _lead_tab(d, monkeypatch)
    for action in hv.ACTIONS:
        if action in hv.DIRECT_ACTIONS:
            continue
        ok, detail, _ = await d.handoff_action("lead-main", action, {"card_id": "c1"})
        words = (lead_permission.refusal("not_handed", "T", "c1")
                 if action in hv.CARD_ACTIONS
                 else lead_permission.NO_LIVE_HANDOFF_WORDS)
        assert not ok and detail == words


@pytest.mark.asyncio
async def test_the_direct_start_refuses_bob_support_and_strangers(daemon, monkeypatch):
    d, _store = daemon
    start = _lead_tab(d, monkeypatch, tabs=[
        {"session_id": "support-1", "support": True}])
    for sid in ("bob", "support-1", "someone-else", ""):
        ok, detail, _ = await d.handoff_action(sid, "start", {"card_id": "c1"})
        assert not ok and detail == hv.HANDOFF_REFUSAL
    assert start.await_count == 0


@pytest.mark.asyncio
async def test_a_refused_direct_start_is_the_answer(daemon, monkeypatch):
    d, _store = daemon
    start = _lead_tab(d, monkeypatch)
    start.return_value = (False, "the parallel limit is reached; queued")
    ok, detail, _ = await d.handoff_action("lead-main", "start", {"card_id": "c1"})
    assert not ok and "parallel limit" in detail
