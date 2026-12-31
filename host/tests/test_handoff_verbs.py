"""Lead Agents' presses on a Chief Agent hand-off
(`daemon_handoff_verbs.py`, `docs/chief-agent.md`)."""

from __future__ import annotations

import json
import time
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, MagicMock

import pytest

from dark_army_daemon import (card_change_request as ccr, channel_server,
                              daemon_handoff_verbs as hv, deploys, dispatch,
                              goals, lead_permission, lead_route, review_run)
from dark_army_daemon.daemon import (TERMINAL_PROMPT_REFUSAL,
                                     TERMINAL_QUESTION_REFUSAL)
from dark_army_daemon.daemon_review import (REVIEW_IDENTITY_REFUSAL,
                                            REVIEW_NOT_BOUND_REFUSAL)
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)
from tests.test_change_request import _capture, _done, project  # noqa: F401
from tests.test_lead_words import Words
from tests.test_review_run_api import FakePty, FakeTerm

REPO = Path(__file__).resolve().parents[2]


def _lead_on_handoff(d, monkeypatch, card=None):
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
    monkeypatch.setattr(d, "mission_snapshot", lambda: {
        "session_id": "lead-main", "alive": True, "tabs": []})
    monkeypatch.setattr(d, "_board", object())
    monkeypatch.setattr(d, "_board_call", AsyncMock(return_value=card or {
        "id": "c1", "title": "T", "column_name": "backlog",
        "session_id": "s-card", "link_state": "live",
        "decision_question": "Which one?"}))
    events: list = []
    monkeypatch.setattr(d, "track_event",
                        lambda e, p=None, **kw: events.append((e, p)))
    diary: list = []
    monkeypatch.setattr(d, "_log_event",
                        lambda kind, **kw: diary.append((kind, kw)))
    d._chief_state()["delegations"]["lead-main"] = {"target": "mission"}
    return events, diary


@pytest.mark.asyncio
async def test_every_action_refuses_without_a_live_hand_off(daemon, monkeypatch):
    d, _store = daemon
    events, _ = _lead_on_handoff(d, monkeypatch)
    start = AsyncMock(return_value=(True, "starting"))
    monkeypatch.setattr(d, "dispatch_card", start)
    for sid in ("lead-tab-without-handoff", "bob", "someone-else", ""):
        for action in hv.ACTIONS:
            ok, detail, _ = await d.handoff_action(sid, action, {"card_id": "c1"})
            # The Chief Agent's one card action asks for the person's word.
            assert not ok and detail == (
                hv.WORD_REFUSAL if (sid, action) == ("bob", "message")
                else hv.HANDOFF_REFUSAL)
    assert start.await_count == 0
    assert events == []
    # An action nobody listed is refused too.
    ok, detail, _ = await d.handoff_action("lead-main", "merge_by_hand", {})
    assert not ok and detail == hv.UNKNOWN_ACTION_REFUSAL


@pytest.mark.asyncio
async def test_card_actions_are_the_persons_own_verbs(daemon, monkeypatch):
    d, _store = daemon
    events, diary = _lead_on_handoff(d, monkeypatch)
    verbs = {
        "dispatch_card": AsyncMock(return_value=(True, "starting")),
        "refine_card": AsyncMock(return_value=(True, "refining")),
        "update_card": AsyncMock(return_value=({"id": "c1"}, "saved")),
        "delete_card": AsyncMock(return_value=(True, "deleted")),
        "run_card_review": AsyncMock(return_value=(True, "review started")),
        "message_card": AsyncMock(return_value=(True, "typed")),
        "answer_card_decision": AsyncMock(return_value=(True, "answered")),
        "close_session_terminal": AsyncMock(return_value=(True, "closed")),
        "ask_start": AsyncMock(return_value=({"id": "c1"}, "asked")),
    }
    for name, mock in verbs.items():
        monkeypatch.setattr(d, name, mock)
    # Whose question it is has its own tests (`test_lead_route_persons.py`).
    monkeypatch.setattr(d, "_lead_may_deliver", lambda act, card=None: "")
    base = {"card_id": "c1"}
    assert (await d.handoff_action("lead-main", "start", base))[0]
    verbs["dispatch_card"].assert_awaited_with("c1")
    assert (await d.handoff_action("lead-main", "start_new_tab", base))[0]
    verbs["dispatch_card"].assert_awaited_with("c1", own_terminal=True)
    assert (await d.handoff_action("lead-main", "refine", base))[0]
    assert (await d.handoff_action("lead-main", "edit",
                                   {**base, "title": "New", "notes": "Do it"}))[0]
    verbs["update_card"].assert_awaited_with("c1", {"title": "New", "prompt": "Do it"})
    assert (await d.handoff_action("lead-main", "priority", {**base, "priority": 80}))[0]
    verbs["update_card"].assert_awaited_with("c1", {"priority": "80"})
    ok, detail, _ = await d.handoff_action("lead-main", "priority",
                                           {**base, "priority": 101})
    assert not ok
    assert (await d.handoff_action("lead-main", "remove", base))[0]
    assert (await d.handoff_action("lead-main", "review_only", base))[0]
    assert (await d.handoff_action("lead-main", "message", {**base, "text": "hi"}))[0]
    verbs["message_card"].assert_awaited_with("c1", "hi", lead=ANY)
    assert (await d.handoff_action("lead-main", "answer", {**base, "text": "A"}))[0]
    verbs["answer_card_decision"].assert_awaited_with(
        "c1", "A", "Which one?", lead=ANY)
    assert (await d.handoff_action("lead-main", "close", base))[0]
    verbs["close_session_terminal"].assert_awaited_with("s-card", by_person=True)
    assert (await d.handoff_action("lead-main", "request_start", base))[0]
    verbs["ask_start"].assert_awaited_with("lead-main", "c1")
    assert all(e == "handoff_action_used" for e, _ in events)
    assert events[0][1] == {"action": "start", "outcome": "done",
                            "via": "turn"}
    assert all(set(p) == {"action", "outcome", "via"} for _, p in events)
    assert diary[0][0] == "handoff_action"


@pytest.mark.asyncio
async def test_remove_touches_only_prep_and_backlog(daemon, monkeypatch):
    d, _store = daemon
    _lead_on_handoff(d, monkeypatch, card={
        "id": "c1", "title": "T", "column_name": "in_progress"})
    delete = AsyncMock(return_value=(True, "deleted"))
    monkeypatch.setattr(d, "delete_card", delete)
    ok, detail, _ = await d.handoff_action("lead-main", "remove", {"card_id": "c1"})
    assert not ok and detail == hv.REMOVE_COLUMN_REFUSAL
    assert delete.await_count == 0


@pytest.mark.asyncio
async def test_a_guard_refusal_comes_back_in_its_own_words(daemon, monkeypatch):
    d, _store = daemon
    events, _ = _lead_on_handoff(d, monkeypatch)
    monkeypatch.setattr(d, "dispatch_card", AsyncMock(
        return_value=(False, "the parallel limit is reached")))
    ok, detail, _ = await d.handoff_action("lead-main", "start", {"card_id": "c1"})
    assert not ok and detail == "the parallel limit is reached"
    assert events[-1][1] == {"action": "start", "outcome": "refused",
                             "via": "turn"}


@pytest.mark.asyncio
async def test_deploys_need_the_persons_word(daemon, monkeypatch):
    d, _store = daemon
    _lead_on_handoff(d, monkeypatch)
    deploy = AsyncMock(return_value=(True, "deploy started"))
    monkeypatch.setattr(d, "start_deploy", deploy)
    rebuild = MagicMock(return_value=(True, "rebuilding"))
    monkeypatch.setattr(d, "request_rebuild", rebuild)
    for action in ("deploy", "rebuild"):
        ok, detail, _ = await d.handoff_action("lead-main", action, {"root": "/r"})
        assert not ok and detail == (hv.REBUILD_WORD_REFUSAL
                                     if action == "rebuild"
                                     else hv.WORD_REFUSAL)
    assert deploy.await_count == 0 and rebuild.call_count == 0
    word = {"root": "/c/recap", "persons_word": "push and ship it to TestFlight"}
    assert (await d.handoff_action("lead-main", "deploy", word))[0]
    # The Lead that pressed is recorded on the run.
    deploy.assert_awaited_once_with("/c/recap", pressed={
        "tab": "main", "terminal": ANY, "label": ANY})
    assert (await d.handoff_action("lead-main", "rebuild", word))[0]
    rebuild.assert_called_once_with()


@pytest.mark.asyncio
async def test_enrol_and_unenrol_use_the_modules_checks(daemon, monkeypatch):
    d, _store = daemon
    _lead_on_handoff(d, monkeypatch)
    calls: list = []
    monkeypatch.setattr(hv.enrollment, "enroll",
                        lambda root: (calls.append(("in", root)), (True, "enrolled"))[1])
    monkeypatch.setattr(hv.enrollment, "unenroll",
                        lambda root: (calls.append(("out", root)), (False, "not enrolled"))[1])
    monkeypatch.setattr(d, "set_board_project_shown", AsyncMock(return_value=(True, "")))
    monkeypatch.setattr(d, "_publish_board", AsyncMock())
    assert (await d.handoff_action("lead-main", "enroll", {"root": "/c/new"}))[0]
    ok, detail, _ = await d.handoff_action("lead-main", "unenroll", {"root": "/c/x"})
    assert not ok and detail == "not enrolled"
    assert calls == [("in", "/c/new"), ("out", "/c/x")]
    ok, detail, _ = await d.handoff_action("lead-main", "enroll", {})
    assert not ok and detail == hv.NO_ROOT_REFUSAL


@pytest.mark.asyncio
async def test_a_setting_press_is_published_for_the_panel(daemon, monkeypatch):
    d, _store = daemon
    _lead_on_handoff(d, monkeypatch)
    monkeypatch.setattr(d, "_wake_surfaces", AsyncMock())
    monkeypatch.setattr(d, "_setting_inventory_entries", lambda: [
        {"id": "toggle:set_board_compact", "title": "Show the board as lines",
         "crumb": "Board", "section": "board", "kind": "toggle"},
        {"id": "custom:killSwitch", "title": "Kill switch", "crumb": "",
         "section": "footer", "kind": "custom"},
        {"id": "submenu:x", "title": "More", "crumb": "", "section": "board",
         "kind": "submenu"}])
    ok, _, _ = await d.handoff_action("lead-main", "setting",
                                      {"row": "toggle:set_board_compact", "on": False})
    assert ok
    press = d.setting_asks_snapshot()["press"]
    assert press["row_id"] == "toggle:set_board_compact" and press["wanted"] == "off"
    first = press["serial"]
    ok, detail, _ = await d.handoff_action("lead-main", "setting",
                                           {"row": "custom:killSwitch"})
    assert not ok and detail == hv.WORD_REFUSAL
    ok, _, _ = await d.handoff_action("lead-main", "setting",
                                      {"row": "custom:killSwitch",
                                       "persons_word": "stop everything"})
    assert ok and d.setting_asks_snapshot()["press"]["serial"] > first
    ok, detail, _ = await d.handoff_action("lead-main", "setting", {"row": "submenu:x"})
    assert not ok and detail == hv.SETTING_KIND_REFUSAL
    ok, detail, _ = await d.handoff_action("lead-main", "setting", {"row": "nope"})
    assert not ok


@pytest.mark.asyncio
async def test_a_choice_row_is_pressed_with_no_on(daemon, monkeypatch):
    d, _store = daemon
    _lead_on_handoff(d, monkeypatch)
    monkeypatch.setattr(d, "_wake_surfaces", AsyncMock())
    monkeypatch.setattr(d, "_setting_inventory_entries", lambda: [
        {"id": "pick:set_board_parallel:2", "title": "2",
         "crumb": "Board › Agents per project", "section": "board",
         "kind": "pick"}])
    ok, _, _ = await d.handoff_action("lead-main", "setting", {
        "row": "pick:set_board_parallel:2",
        "persons_word": "set agents per project to 2"})
    assert ok
    press = d.setting_asks_snapshot()["press"]
    assert press["row_id"] == "pick:set_board_parallel:2"
    assert press["wanted"] == ""


def test_the_tool_is_on_the_channel_and_names_its_limits():
    names = [t["name"] for t in channel_server.tools_for_host(channel_server.HOST_CLAUDE)]
    assert "dark_army_handoff_action" in names
    words = channel_server.HANDOFF_TOOL["description"]
    assert "Lead Agents" in words and "hand-off" in words
    assert "permission prompt" in words and "pty broker" in words
    assert tuple(channel_server.HANDOFF_ACTIONS) == hv.ACTIONS
    catalogue = (REPO / "analytics" / "events.md").read_text()
    assert "`handoff_action_used`" in catalogue
    for action in hv.ACTIONS:
        assert f"`{action}`" in catalogue
    props = channel_server.HANDOFF_TOOL["inputSchema"]["properties"]
    assert "unqueue" in props["action"]["enum"]
    assert "unqueue" in channel_server.HANDOFF_TOOL["description"]
    assert "unqueue" in hv.UNCOORDINATED_ACTIONS
    assert "unqueue" not in hv.DIRECT_ACTIONS
    schema = channel_server.HANDOFF_TOOL["inputSchema"]["properties"]
    assert schema["standing_decision"]["type"] == "boolean"
    assert "standing_decision" in words and "run_id" in schema
    # The description is long enough to be clipped, so run_id says it too.
    said = schema["run_id"]["description"]
    assert "deploy_stop" in said and "deploy_note" in said
    assert "no quoted word" in said and "Lead that pressed" in said


def _real_handoff(d, monkeypatch):
    """A Lead tab on a hand-off with the real store (no `_board_call` stub)."""
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
    monkeypatch.setattr(d, "mission_snapshot", lambda: {
        "session_id": "lead-main", "alive": True, "tabs": []})
    events: list = []
    monkeypatch.setattr(d, "track_event",
                        lambda e, p=None, **kw: events.append((e, p)))
    d._chief_state()["delegations"]["lead-main"] = {"target": "mission"}
    return events


def _queued(store):
    card, detail = store.create({"title": "Q", "project": "bob", "prompt": "go",
                                 "tool": "claude", "column_name": "backlog"})
    assert card is not None, detail
    store.update(card["id"], {"queue_state": "queued", "queued_at": 1.0})
    return card["id"]


@pytest.mark.asyncio
async def test_unqueue_takes_a_queued_card_out_through_the_buttons_verb(
        daemon, monkeypatch):
    d, store = daemon
    events = _real_handoff(d, monkeypatch)
    cid = _queued(store)
    real = d.unqueue_card
    spy = AsyncMock(side_effect=real)
    monkeypatch.setattr(d, "unqueue_card", spy)
    ok, detail, _ = await d.handoff_action("lead-main", "unqueue", {"card_id": cid})
    assert ok, detail
    spy.assert_awaited_with(cid)
    card = store.get(cid)
    assert card["queue_state"] == "" and card["queued_at"] is None
    assert card["column_name"] == "backlog"
    assert events[-1] == ("handoff_action_used",
                          {"action": "unqueue", "outcome": "done",
                           "via": "turn"})
    assert cid not in d._chief_state().get("coordinating", {})


@pytest.mark.asyncio
async def test_unqueue_refuses_a_card_that_is_not_queued(daemon, monkeypatch):
    d, _store = daemon
    events, _ = _lead_on_handoff(d, monkeypatch, card={
        "id": "c1", "title": "T", "column_name": "done", "queue_state": ""})
    unqueue = AsyncMock(return_value=(True, "ok"))
    monkeypatch.setattr(d, "unqueue_card", unqueue)
    monkeypatch.setattr(d, "_card_press_waiting",
                        {"c1": {"verb": "review_merge"}}, raising=False)
    ok, detail, _ = await d.handoff_action("lead-main", "unqueue", {"card_id": "c1"})
    assert not ok and detail == hv.UNQUEUE_NOT_QUEUED_REFUSAL
    assert unqueue.await_count == 0
    assert events[-1] == ("handoff_action_used",
                          {"action": "unqueue", "outcome": "refused",
                           "via": "turn"})


@pytest.mark.asyncio
async def test_unqueue_refuses_without_a_live_hand_off(daemon, monkeypatch):
    d, store = daemon
    _real_handoff(d, monkeypatch)
    cid = _queued(store)
    unqueue = AsyncMock(return_value=(True, "ok"))
    monkeypatch.setattr(d, "unqueue_card", unqueue)
    for sid in ("lead-tab-without-handoff", "bob"):
        ok, detail, _ = await d.handoff_action(sid, "unqueue", {"card_id": cid})
        assert not ok and detail == hv.HANDOFF_REFUSAL
    d._chief_state()["delegations"].pop("lead-main")
    ok, detail, _ = await d.handoff_action("lead-main", "unqueue", {"card_id": cid})
    assert not ok and "you do not hold" in detail
    assert unqueue.await_count == 0
    assert store.get(cid)["queue_state"] == "queued"


@pytest.mark.asyncio
async def test_unqueue_refuses_an_unknown_card(daemon, monkeypatch):
    d, _store = daemon
    _lead_on_handoff(d, monkeypatch)
    monkeypatch.setattr(d, "_board_call", AsyncMock(return_value=None))
    ok, detail, _ = await d.handoff_action("lead-main", "unqueue", {"card_id": "zz"})
    assert not ok and detail == hv.NO_CARD_REFUSAL


@pytest.mark.asyncio
async def test_the_diary_line_says_whether_a_start_was_a_hand_off(daemon, monkeypatch):
    d, _store = daemon
    _events, diary = _lead_on_handoff(d, monkeypatch)
    monkeypatch.setattr(d, "dispatch_card", AsyncMock(return_value=(True, "starting")))
    assert (await d.handoff_action("lead-main", "start", {"card_id": "c1"}))[0]
    assert diary[-1][0] == "handoff_action"
    assert diary[-1][1]["detail"]["handoff"] is True
    # The person typed to this Lead directly: no hand-off behind the start.
    monkeypatch.setattr(d, "_carries_chief_handoff", lambda sid: False)
    monkeypatch.setattr(d, "_lead_may",
                        lambda sid, card: (False, "not_handed"))
    monkeypatch.setattr(d, "_may_start_directly", lambda sid: True)
    assert (await d.handoff_action("lead-main", "start", {"card_id": "c2"}))[0]
    assert diary[-1][1]["detail"]["handoff"] is False


#: Every delegated verb that presses one of the person's buttons, by its door.
PROVED = ("chief_start", "chief_delegate", "chief_review", "chief_done",
          "handoff_action", "speed_up", "chief_cancel",
          "chief_waits")


@pytest.mark.asyncio
@pytest.mark.parametrize("verb", PROVED)
async def test_a_port_without_its_channels_secret_presses_nothing(
        daemon, monkeypatch, verb):
    d, _store = daemon
    _lead_on_handoff(d, monkeypatch)
    monkeypatch.setattr(d, "_board_request_session_fresh",
                        AsyncMock(return_value="lead-main"))
    d._channels[7] = {"secret": "right"}
    reached = AsyncMock(return_value=(None, "reached", ""))
    pair = AsyncMock(return_value=(None, "reached"))
    monkeypatch.setattr(d, "handoff_action", reached)
    for name in ("chief_start_card", "chief_delegate", "chief_review_merge",
                 "chief_done_card", "speed_up_start", "chief_cancel_card",
                 "chief_change_waits"):
        monkeypatch.setattr(d, name, pair)
    handle = getattr(d, f"_handle_{verb}_request")
    msg = {"port": 7, "action": "start"}
    for wrong in ({}, {"secret": ""}, {"secret": "wr\u00f3ng"}):
        reply = await handle({**msg, **wrong})
        assert not reply["ok"] and "could not tell" in reply["detail"]
    d._channels[7] = {}                          # a channel that gave none
    assert "could not tell" in (await handle({**msg, "secret": ""}))["detail"]
    assert not reached.await_count and not pair.await_count
    d._channels[7] = {"secret": "right"}
    assert (await handle({**msg, "secret": "right"}))["detail"] == "reached"


def test_the_channel_sends_its_secret_with_every_proved_verb():
    source = (REPO / "host/dark_army_daemon/channel_server.py").read_text()
    for verb in PROVED:
        call = source.split(f'"type": "{verb}_request"', 1)[1].split("})", 1)[0]
        assert '"secret": self.secret' in call, verb


@pytest.mark.asyncio
async def test_the_desk_key_is_never_pressed_and_advanced_needs_the_word(
        daemon, monkeypatch):
    d, _store = daemon
    _lead_on_handoff(d, monkeypatch)
    monkeypatch.setattr(d, "_wake_surfaces", AsyncMock())
    monkeypatch.setattr(d, "_setting_inventory_entries", lambda: [
        {"id": "custom:copyDeskToken", "kind": "custom", "section": "advanced",
         "title": "Copy desk key"},
        {"id": "send:rebuild", "kind": "send", "section": "advanced",
         "title": "Rebuild"}])
    ok, detail, _ = await d.handoff_action("lead-main", "setting", {
        "row": "custom:copyDeskToken", "persons_word": "copy it"})
    assert not ok and detail == hv.PERSON_ONLY_REFUSAL
    ok, detail, _ = await d.handoff_action("lead-main", "setting",
                                           {"row": "send:rebuild"})
    assert not ok and detail == hv.WORD_REFUSAL
    assert not d.handoff_press_snapshot()
    assert (await d.handoff_action("lead-main", "setting", {
        "row": "send:rebuild", "persons_word": "rebuild"}))[0]


# --- clearing finished cards for one project -------------------------------


def _clearing(d, monkeypatch, root, members=2, token="a" * 64):
    from dark_army_daemon import dispatch, enrollment
    events, diary = _lead_on_handoff(d, monkeypatch)
    norm = dispatch.normalise_root(str(Path(str(root)) / "proj"))
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: {norm})
    reading = {"root": norm, "project": "proj", "count": members,
               "token": token, "live": 1, "retired": 0}
    monkeypatch.setattr(d, "_done_project_reading",
                        AsyncMock(return_value=reading), raising=False)
    clear = AsyncMock(return_value=(True, members, "deleted"))
    monkeypatch.setattr(d, "clear_done_cards", clear)
    hide = AsyncMock(return_value=(True, "Hid 1 from Live for proj."))
    monkeypatch.setattr(d, "clear_live", hide)
    return norm, clear, hide, events


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["delete_done", "hide_live"])
async def test_clearing_needs_a_hand_off_the_word_and_a_root(
        daemon, monkeypatch, tmp_path, action):
    d, _store = daemon
    norm, clear, hide, _ = _clearing(d, monkeypatch, tmp_path)
    full = {"root": norm, "persons_word": "clear it for dark army",
            "expected_count": 2, "expected_token": "a" * 64}
    ok, detail, _ = await d.handoff_action("lead-tab-no-handoff", action, full)
    assert not ok and detail == hv.HANDOFF_REFUSAL
    ok, detail, _ = await d.handoff_action(
        "lead-main", action, {**full, "persons_word": ""})
    assert not ok and detail == hv.WORD_REFUSAL
    ok, detail, _ = await d.handoff_action(
        "lead-main", action, {**full, "root": " "})
    assert not ok and detail == hv.NO_ROOT_REFUSAL
    assert clear.await_count == 0 and hide.await_count == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["expected_count", "expected_token"])
async def test_delete_done_without_a_count_is_told_the_true_one(
        daemon, monkeypatch, tmp_path, missing):
    d, _store = daemon
    norm, clear, _hide, _ = _clearing(d, monkeypatch, tmp_path, members=7,
                                      token="b" * 64)
    args = {"root": norm, "persons_word": "clear done for proj",
            "expected_count": 7, "expected_token": "b" * 64}
    del args[missing]
    ok, detail, title = await d.handoff_action("lead-main", "delete_done", args)
    assert not ok and title == "proj"
    assert "7" in detail and "b" * 64 in detail and "proj" in detail
    assert clear.await_count == 0


@pytest.mark.asyncio
async def test_delete_done_with_a_stale_count_is_refused(
        daemon, monkeypatch, tmp_path):
    d, _store = daemon
    norm, clear, _hide, _ = _clearing(d, monkeypatch, tmp_path)
    ok, detail, _ = await d.handoff_action("lead-main", "delete_done", {
        "root": norm, "persons_word": "clear it",
        "expected_count": 9, "expected_token": "a" * 64})
    assert not ok and "a" * 64 in detail
    assert clear.await_count == 0


@pytest.mark.asyncio
async def test_clearing_reaches_the_verb_with_a_root_every_time(
        daemon, monkeypatch, tmp_path):
    d, _store = daemon
    norm, clear, hide, events = _clearing(d, monkeypatch, tmp_path)
    ok, _, title = await d.handoff_action("lead-main", "delete_done", {
        "root": norm, "persons_word": "clear done for proj",
        "expected_count": 2, "expected_token": "a" * 64})
    assert ok and title == "proj"
    clear.assert_awaited_once_with(2, "a" * 64, root=norm)
    ok, _, _ = await d.handoff_action("lead-main", "hide_live", {
        "root": norm, "persons_word": "clear Live for proj"})
    assert ok
    hide.assert_awaited_once_with(root=norm)
    assert [p["action"] for _, p in events] == ["delete_done", "hide_live"]


@pytest.mark.asyncio
async def test_clearing_a_folder_that_is_not_a_project_is_refused(
        daemon, monkeypatch, tmp_path):
    d, _store = daemon
    _norm, clear, hide, _ = _clearing(d, monkeypatch, tmp_path)
    for action in ("delete_done", "hide_live"):
        ok, _detail, _ = await d.handoff_action("lead-main", action, {
            "root": str(tmp_path / "elsewhere"), "persons_word": "do it",
            "expected_count": 2, "expected_token": "a" * 64})
        assert not ok
    assert clear.await_count == 0 and hide.await_count == 0


def test_the_new_arguments_survive_the_channel(monkeypatch):
    sent = {}
    server = object.__new__(channel_server.ChannelServer)
    server.port, server.secret = 1, "s"
    monkeypatch.setattr(server, "call_daemon",
                        lambda msg: sent.update(msg) or {"ok": True},
                        raising=False)
    server._call_handoff_action({
        "action": "delete_done", "root": "/r", "persons_word": "w",
        "expected_count": 3, "expected_token": "c" * 64})
    assert sent["args"]["expected_count"] == 3
    assert sent["args"]["expected_token"] == "c" * 64
    assert hv.needs_word("delete_done") and hv.needs_word("hide_live")


@pytest.mark.asyncio
@pytest.mark.parametrize("row,refusal", [
    ("toggle:set_chief_rebuilds", hv.CHIEF_REBUILDS_REFUSAL),
    ("toggle:set_fast_track", hv.FAST_TRACK_REFUSAL),
    ("toggle:set_factory_fixes", hv.FACTORY_FIXES_REFUSAL),
    ("toggle:set_deploy_repairs", hv.DEPLOY_REPAIRS_REFUSAL),
])
async def test_these_switches_are_the_persons_alone(daemon, monkeypatch, row,
                                                    refusal):
    d, _store = daemon
    _lead_on_handoff(d, monkeypatch)
    monkeypatch.setattr(d, "_setting_inventory_entries", lambda: [{
        "id": row, "section": "board", "title": "Switch", "kind": "toggle",
        "crumb": ""}])
    for word in ("", "turn it on"):
        ok, detail, _ = await d.handoff_action("lead-main", "setting", {
            "row": row, "persons_word": word, "on": True})
        assert not ok and detail == refusal


@pytest.mark.asyncio
@pytest.mark.parametrize("row", sorted(hv.WORD_ROWS))
async def test_the_footers_rows_need_the_persons_word(daemon, monkeypatch,
                                                      row):
    d, _store = daemon
    _lead_on_handoff(d, monkeypatch)
    monkeypatch.setattr(d, "_setting_inventory_entries", lambda: [{
        "id": row, "section": "footer", "title": "Restart", "kind": "send",
        "crumb": ""}])
    ok, detail, _ = await d.handoff_action("lead-main", "setting", {"row": row})
    assert not ok and detail == hv.WORD_REFUSAL


# --- a question handed over by the route (`docs/chief-agent.md`) ------------


def _routed_lead(d, monkeypatch, card=None):
    events, diary = _lead_on_handoff(d, monkeypatch, card=card)
    monkeypatch.setattr(d, "mission_snapshot", lambda: {
        "session_id": "lead-main", "alive": True, "tabs": []})
    d._chief_state()["delegations"]["lead-main"] = {
        "target": "mission", "route": "c1", "kind": "milestone", "card": "c1"}
    return events, diary


@pytest.mark.asyncio
async def test_a_route_hand_over_admits_only_pick_answer_and_message(
        daemon, monkeypatch):
    d, _store = daemon
    _routed_lead(d, monkeypatch)
    answer = AsyncMock(return_value=(True, "answered"))
    message = AsyncMock(return_value=(True, "sent"))
    monkeypatch.setattr(d, "answer_card_decision", answer)
    monkeypatch.setattr(d, "message_card", message)
    monkeypatch.setattr(d, "_board_state", {"cards": []}, raising=False)
    monkeypatch.setattr(d, "_lead_may_deliver", lambda act, card=None: "")
    monkeypatch.setattr(d, "_handoff_pick",
                        AsyncMock(return_value=(True, "")))
    for action, args in (("pick", {"card_id": "c1", "picks": [1]}),
                         ("answer", {"card_id": "c1", "text": "red"}),
                         ("message", {"card_id": "c1", "text": "go on"})):
        ok, detail, _ = await d.handoff_action("lead-main", action, args)
        assert ok, detail
    for action in hv.ACTIONS:
        if action in ("pick", "answer", "message"):
            continue
        ok, detail, _ = await d.handoff_action(
            "lead-main", action, {"card_id": "c1", "persons_word": "do it"})
        assert not ok and detail == hv.ROUTE_ONLY_REFUSAL, action


@pytest.mark.asyncio
async def test_a_route_hand_over_is_refused_on_another_card(daemon, monkeypatch):
    d, _store = daemon
    _routed_lead(d, monkeypatch)
    for action in ("pick", "answer", "message"):
        ok, detail, _ = await d.handoff_action(
            "lead-main", action, {"card_id": "other", "text": "x"})
        assert not ok and detail == hv.ROUTE_ONLY_REFUSAL
    assert not d._carries_chief_handoff("lead-main")
    card, _ = await d.chief_done_card("lead-main", "c1", "done")
    assert card is None


@pytest.mark.asyncio
async def test_a_route_to_the_coordinator_keeps_its_rights(daemon, monkeypatch):
    d, _store = daemon
    _routed_lead(d, monkeypatch)
    monkeypatch.setattr(d, "_coordinates_card", lambda sid, cid: True)
    assert d._handoff_scope("lead-main") == "all"
    assert d._carries_chief_handoff("lead-main")
    d._chief_state()["delegations"]["lead-main"].pop("route")
    monkeypatch.setattr(d, "_coordinates_card", lambda sid, cid: False)
    assert d._handoff_scope("lead-main") == "all"
    d._chief_state()["delegations"].pop("lead-main")
    assert d._handoff_scope("lead-main") == ""


@pytest.mark.asyncio
async def test_a_leads_attach_of_a_big_plan_carries_the_split_orders(
        daemon, monkeypatch, tmp_path):
    d, _store = daemon
    root = tmp_path / "sized"
    root.mkdir()
    plan = root / "p.md"
    plan.write_text("## How I'll build it\n\n"
                    + "".join(f"{n}. Thing.\n" for n in range(1, 10)))
    card = {"id": "c1", "root": str(root), "plan_path": str(plan.resolve())}
    monkeypatch.setattr(d, "_board_call",
                        AsyncMock(return_value=(card, "attached")))
    monkeypatch.setattr(d, "_seed_from_plan", AsyncMock(return_value=card))
    monkeypatch.setattr(d, "_publish_board", AsyncMock())
    monkeypatch.setattr(d, "_log_card_event", MagicMock())
    ok, detail = await d._handoff_attach(
        card, {"path": str(plan)}, report=False, still=lambda: "")
    assert ok and detail.startswith("plan attached. This plan is too big")


# ── the goal's own card limit (`goal_limit`) ───────────────────────────

WORD = "increase the cards count"


def _charter_text(extra=""):
    day = (date.today() + timedelta(days=9)).isoformat()
    return ("- **Goal:** x\n- **Done when:** y\n"
            f"- **Deadline:** {day}\n- **Budget:** half\n{extra}")


def _a_goal(store, tmp_path, charter=None, **fields):
    root = tmp_path / "goalproj"
    root.mkdir(exist_ok=True)
    row = {"title": "Goal: Towns", "kind": "goal", "root": str(root),
           "project": "towns", "column_name": "in_progress", "tool": "claude"}
    row.update(fields)
    card, detail = store.create(row)
    assert card is not None, detail
    path = root / f"charter-{card['id'][:8]}.md"
    path.write_text(_charter_text() if charter is None else charter)
    with store._lock:
        store._conn.execute(
            "UPDATE cards SET plan_path = ?, session_id = ?, link_state = ?"
            " WHERE id = ?", (str(path), "s-pilot", "live", card["id"]))
        store._conn.commit()
    return store.get(card["id"])


async def _limit(d, card_id, limit=60, sid="lead-main", **args):
    args = {"card_id": card_id, "card_limit": limit, "persons_word": WORD,
            **args}
    return await d.handoff_action(sid, "goal_limit", args)


@pytest.mark.asyncio
async def test_card_limit_is_set_on_the_persons_word(daemon, monkeypatch,
                                                     tmp_path):
    d, store = daemon
    events = _real_handoff(d, monkeypatch)
    goal = _a_goal(store, tmp_path)
    publish = AsyncMock()
    monkeypatch.setattr(d, "_publish_board", publish)
    ok, detail, title = await _limit(d, goal["id"])
    assert ok, detail
    assert detail == "this goal may now file 60 cards; it has 0"
    assert title == "Goal: Towns"
    after = store.get(goal["id"])
    assert after["goal_card_limit"] == "60"
    for key in ("session_id", "link_state", "column_name", "plan_path",
                "queue_state"):
        assert after[key] == goal[key]
    assert publish.await_count == 1
    assert events[-1] == ("handoff_action_used", {
        "action": "goal_limit", "outcome": "done", "via": "turn"})
    assert goal["id"] not in d._chief_state().get("coordinating", {})


def test_card_limit_is_no_direct_route_or_coordinating_action():
    assert hv.needs_word("goal_limit")
    assert "goal_limit" in hv.UNCOORDINATED_ACTIONS
    assert "goal_limit" not in hv.DIRECT_ACTIONS
    assert "goal_limit" not in hv.ROUTE_ACTIONS


@pytest.mark.asyncio
@pytest.mark.parametrize("args", [
    {"persons_word": ""},
    {"persons_word": "", "standing_decision": True}])
async def test_card_limit_needs_the_persons_word(daemon, monkeypatch, tmp_path,
                                                 args):
    d, store = daemon
    _real_handoff(d, monkeypatch)
    goal = _a_goal(store, tmp_path)
    ok, detail, _ = await _limit(d, goal["id"], **args)
    assert not ok and detail == hv.WORD_REFUSAL
    assert store.get(goal["id"])["goal_card_limit"] == ""


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [39, 101, 0, "60", 60.0, True, None])
async def test_card_limit_refuses_a_bad_number(daemon, monkeypatch, tmp_path,
                                               bad):
    d, store = daemon
    _real_handoff(d, monkeypatch)
    goal = _a_goal(store, tmp_path)
    ok, detail, _ = await _limit(d, goal["id"], limit=bad)
    assert not ok and detail == hv.LIMIT_NUMBER_REFUSAL
    assert store.get(goal["id"])["goal_card_limit"] == ""


@pytest.mark.asyncio
@pytest.mark.parametrize("fields, charter, refusal", [
    ({"kind": ""}, None, "LIMIT_NOT_GOAL_REFUSAL"),
    ({"column_name": "done"}, None, "LIMIT_FINISHED_REFUSAL"),
    ({}, "- **Goal:** x\n", "LIMIT_CHARTER_REFUSAL"),
    ({}, "- **Goal:** x\n- **Keeps:** silent_events at most 3\n"
         "- **Renews:** 2099-01-01\n- **Budget:** half\n",
     "LIMIT_LOOP_REFUSAL")])
async def test_card_limit_refuses_the_wrong_card(daemon, monkeypatch, tmp_path,
                                                 fields, charter, refusal):
    d, store = daemon
    _real_handoff(d, monkeypatch)
    goal = _a_goal(store, tmp_path, charter=charter, **fields)
    ok, detail, _ = await _limit(d, goal["id"])
    assert not ok and detail == getattr(hv, refusal)
    assert store.get(goal["id"])["goal_card_limit"] == ""


@pytest.mark.asyncio
async def test_card_limit_refuses_a_goal_not_handed(daemon, monkeypatch,
                                                    tmp_path):
    d, store = daemon
    events = _real_handoff(d, monkeypatch)
    goal = _a_goal(store, tmp_path)
    d._chief_state()["delegations"]["lead-main"] = {
        "target": "mission", "cards": []}
    ok, _detail, _ = await _limit(d, goal["id"])
    assert not ok
    assert events[-1][1]["outcome"] == "not_held"
    assert store.get(goal["id"])["goal_card_limit"] == ""


@pytest.mark.asyncio
async def test_card_limit_refuses_the_goals_own_pilot(daemon, monkeypatch,
                                                      tmp_path):
    d, store = daemon
    _real_handoff(d, monkeypatch)
    goal = _a_goal(store, tmp_path)
    ok, detail, _ = await _limit(d, goal["id"], sid="s-pilot")
    assert not ok and detail == hv.HANDOFF_REFUSAL
    assert store.get(goal["id"])["goal_card_limit"] == ""


@pytest.mark.asyncio
async def test_card_limit_permission_taken_back_during_the_read(
        daemon, monkeypatch, tmp_path):
    d, store = daemon
    _real_handoff(d, monkeypatch)
    goal = _a_goal(store, tmp_path)
    real = goals.read_charter

    def read(path, root=""):
        d._chief_state()["delegations"]["lead-main"]["taken"] = [goal["id"]]
        return real(path, root)

    monkeypatch.setattr(goals, "read_charter", read)
    ok, _detail, _ = await _limit(d, goal["id"])
    assert not ok
    assert store.get(goal["id"])["goal_card_limit"] == ""


def test_card_limit_tool_schema_matches_the_constants():
    prop = channel_server.HANDOFF_TOOL["inputSchema"]["properties"]
    assert prop["card_limit"]["minimum"] == goals.MAX_GOAL_CARDS
    assert prop["card_limit"]["maximum"] == goals.GOAL_CARDS_CEILING
    assert "goal_limit" in channel_server.HANDOFF_TOOL["description"]
    assert "goal_limit" in prop["action"]["enum"]


def test_card_limit_survives_the_channel(monkeypatch):
    sent = {}
    server = object.__new__(channel_server.ChannelServer)
    server.port, server.secret = 1, "s"
    monkeypatch.setattr(server, "call_daemon",
                        lambda msg: sent.update(msg) or {"ok": True},
                        raising=False)
    server._call_handoff_action({
        "action": "goal_limit", "card_id": "c1", "card_limit": 60,
        "persons_word": "w"})
    assert sent["args"]["card_limit"] == 60


@pytest.mark.asyncio
async def test_card_limit_of_one_goal_leaves_the_other_at_forty(
        daemon, monkeypatch, tmp_path):
    d, store = daemon
    _real_handoff(d, monkeypatch)
    monkeypatch.setattr(d, "_publish_board", AsyncMock())
    first = _a_goal(store, tmp_path)
    second = _a_goal(store, tmp_path)
    for goal in (first, second):
        for n in range(41):
            store.create({"title": f"old {goal['id']} {n}",
                          "goal_id": goal["id"], "root": goal["root"]})
    ok, detail, _ = await _limit(d, first["id"])
    assert ok, detail

    def allows(goal):
        row = store.get(goal["id"])
        kids = goals.goal_children(row["id"], store.cards())
        return d._goal_allows(row, len(kids), 10.0, time.time() + 3600,
                              time.time())

    assert allows(first) is True
    assert allows(second) is False


# -- order_merges: the person's order for the merge line --

def _waiting(d, store, *titles, root="/r"):
    ids = []
    for n, title in enumerate(titles):
        card, detail = store.create({
            "title": title, "project": "bob", "prompt": "go", "root": root,
            "tool": "claude", "column_name": "done"})
        assert card is not None, detail
        ids.append(card["id"])
        d._card_press_waiting = {
            **d._card_press_waiting,
            card["id"]: {"verb": "review_merge", "why": "queued",
                         "root": root, "since": 1.0e10 + n + len(
                             d._card_press_waiting)}}
    return ids


async def _order(d, ids, sid="lead-main"):
    return await d.handoff_action(sid, "order_merges", {"card_ids": ids})


@pytest.mark.asyncio
async def test_order_merges_needs_a_live_hand_off(daemon, monkeypatch):
    d, store = daemon
    _real_handoff(d, monkeypatch)
    ids = _waiting(d, store, "A", "B")
    for sid in ("lead-tab-without-handoff", "bob", ""):
        ok, detail, _ = await _order(d, ids[::-1], sid)
        assert not ok and detail == hv.HANDOFF_REFUSAL
    assert d._review_merge_line() == ids


@pytest.mark.asyncio
async def test_order_merges_sets_the_line_and_an_empty_list_goes_back(
        daemon, monkeypatch):
    d, store = daemon
    events = _real_handoff(d, monkeypatch)
    a, b, c = _waiting(d, store, "A", "B", "C")
    ok, detail, _ = await _order(d, [c, a, b])
    assert ok, detail
    assert d._review_merge_line() == [c, a, b]
    assert "1. C; 2. A; 3. B" in detail
    assert ("merge_line_ordered", {"cards": 3, "cleared": False,
                                   "held": 0, "reasons": 0}) in events
    assert ("handoff_action_used", {"action": "order_merges",
                                    "outcome": "done", "via": "live"}) in events
    ok, detail, _ = await _order(d, [])
    assert ok and d._review_merge_line() == [a, b, c]
    assert ("merge_line_ordered", {"cards": 0, "cleared": True,
                                   "held": 0, "reasons": 0}) in events


@pytest.mark.asyncio
async def test_order_merges_refuses_a_card_not_waiting(daemon, monkeypatch, tmp_path):
    (tmp_path / "plans").mkdir(exist_ok=True)
    d, store = daemon
    _real_handoff(d, monkeypatch)
    a, b = _waiting(d, store, "A", "B")
    for bad in ([b, "nope"], [b, a, "nope"]):
        ok, detail, _ = await _order(d, bad)
        assert not ok and "not waiting" in detail
    # A Prep, merged or stopped card takes no place either.
    prep = _finished(store, tmp_path, column_name="prep")
    merged = _finished(store, tmp_path)
    store.record_merge(merged, "merged", "Merged.")
    stopped = _finished(store, tmp_path)
    store.record_merge(stopped, "conflict", "It clashes.")
    refused = [await _order(d, [b, prep]), await _order(d, [b, merged]),
               await _order(d, [b, stopped])]
    assert all(not ok and "not waiting" in detail
               for ok, detail, _ in refused)
    d._consults[a] = {"purpose": "review_merge"}
    d._card_press_waiting = {k: v for k, v in d._card_press_waiting.items()
                             if k != a}
    ok, detail, _ = await _order(d, [b, a])
    assert not ok and "being reviewed" in detail and "A" in detail
    d._consults.pop(a)
    d._review_merge_pending = {a: {"since": 1.0}}
    ok, detail, _ = await _order(d, [b, a])
    assert not ok and "landing" in detail
    assert d._merge_hand_order == {}


@pytest.mark.asyncio
async def test_order_merges_refuses_a_repeated_id_and_a_missing_list(
        daemon, monkeypatch):
    d, store = daemon
    _real_handoff(d, monkeypatch)
    a, b = _waiting(d, store, "A", "B")
    ok, detail, _ = await _order(d, [b, b])
    assert not ok and "twice" in detail
    for bad in (None, "x", [1]):
        ok, detail, _ = await _order(d, bad)
        assert not ok and "card_ids" in detail
    assert d._merge_hand_order == {}


@pytest.mark.asyncio
async def test_order_merges_refuses_cards_of_two_projects(daemon, monkeypatch):
    d, store = daemon
    _real_handoff(d, monkeypatch)
    a = _waiting(d, store, "A")[0]
    b = _waiting(d, store, "B", root="/s")[0]
    ok, detail, _ = await _order(d, [b, a])
    assert not ok and "two projects" in detail
    assert d._merge_hand_order == {}


@pytest.mark.asyncio
async def test_order_merges_says_who_stays_behind(daemon, monkeypatch):
    d, store = daemon
    _real_handoff(d, monkeypatch)
    a, b = _waiting(d, store, "A", "B")
    store.update(b, {"blocked_by": a}, bump=False)
    ok, detail, _ = await _order(d, [b, a])
    assert ok, detail
    assert d._review_merge_line() == [a, b]
    assert "B stays behind A" in detail


@pytest.mark.asyncio
async def test_order_merges_refuses_a_card_that_left_while_it_was_checked(
        daemon, monkeypatch):
    d, store = daemon
    _real_handoff(d, monkeypatch)
    a, b = _waiting(d, store, "A", "B")
    real = d._board_call

    async def leaves(verb, *args, **kw):
        if verb == "get" and args == (a,):
            d._drop_card_press_waiting(b)  # B starts while A is read
        return await real(verb, *args, **kw)

    monkeypatch.setattr(d, "_board_call", leaves)
    ok, detail, _ = await _order(d, [b, a])
    assert not ok and "left the merge line" in detail
    assert d._merge_hand_order == {}


@pytest.mark.asyncio
async def test_order_merges_places_a_finished_card_nobody_pressed(
        daemon, monkeypatch, tmp_path):
    (tmp_path / "plans").mkdir(exist_ok=True)
    d, store = daemon
    events = _real_handoff(d, monkeypatch)
    root = str(tmp_path.resolve())
    monkeypatch.setattr(d, "_merge_offer", lambda card: True)
    a, b, c = (_finished(store, tmp_path) for _ in range(3))
    ok, detail, _ = await d.handoff_action("lead-main", "order_merges", {
        "card_ids": [a, b], "reasons": ["waits for the restart"]})
    assert ok, detail
    assert d._merge_hand_order == {root: (a, b)}
    assert d._merge_hold_reasons == {a: "waits for the restart"}
    assert d._card_press_waiting == {} and "1. " in detail
    assert ("merge_line_ordered", {"cards": 2, "cleared": False,
                                   "held": 2, "reasons": 1}) in events
    # A second Lead names its own card: the first one's places stay.
    ok, detail, _ = await _order(d, [c])
    assert ok, detail
    assert d._merge_hand_order == {root: (c, a, b)}
    assert d._merge_hold_reasons == {a: "waits for the restart"}
    # Named again without a reason, the old one goes.
    await _order(d, [a])
    assert d._merge_hold_reasons == {}
    # A card only being reviewed keeps its place, and one placed while the
    # tidy was reading is left alone.
    real = d._board_call

    async def placed_meanwhile(verb, *args):
        out = await real(verb, *args)
        d._merge_hand_order = {root: (*d._merge_hand_order[root], "new")}
        return out

    d._consults[a] = {"purpose": "review"}
    monkeypatch.setattr(d, "_board_call", placed_meanwhile)
    await d._merge_order_tidy()
    assert d._merge_hand_order == {root: (a, c, b, "new")}
    monkeypatch.setattr(d, "_board_call", real)
    d._consults.pop(a)
    await _order(d, [])
    assert d._merge_hand_order == {} and d._merge_hold_reasons == {}
    props = channel_server.HANDOFF_TOOL["inputSchema"]["properties"]
    assert "order_merges" in props["action"]["enum"]
    assert props["card_ids"]["maxItems"] == 50
    assert props["card_ids"]["items"]["maxLength"] == 64
    assert props["reasons"]["maxItems"] == 50
    assert props["reasons"]["items"]["maxLength"] == 80
    assert "order_merges" in channel_server.HANDOFF_TOOL["description"]
    # A long or wrong line never drops the list: the daemon clips or refuses.
    sent: dict = {}
    server = object.__new__(channel_server.ChannelServer)
    server.port, server.secret = 1, "s"
    monkeypatch.setattr(server, "call_daemon",
                        lambda msg: sent.update(msg) or {"ok": True},
                        raising=False)
    server._call_handoff_action({"action": "order_merges", "card_ids": [a],
                                 "reasons": ["y" * 900, 4]})
    assert sent["args"]["reasons"] == ["y" * 500, 4]


@pytest.mark.asyncio
async def test_do_next_on_a_held_card_tells_its_lead_once(
        daemon, monkeypatch, tmp_path):
    (tmp_path / "plans").mkdir(exist_ok=True)
    d, store = daemon
    _real_handoff(d, monkeypatch)
    root = str(tmp_path.resolve())
    monkeypatch.setattr(d, "_merge_offer", lambda card: True)
    a, b = (_finished(store, tmp_path) for _ in range(2))
    ok, detail = await d.set_merge_order([a, b], ["", "waits for the restart"])
    assert ok, detail
    leads: dict = {}
    monkeypatch.setattr(d, "_compose_card_leads", lambda: dict(leads))
    monkeypatch.setattr(d, "_chief_session_id", lambda: "")
    ok, detail = await d.move_queued_card(b, "first")
    assert not ok, detail  # nobody to tell
    assert d._merge_hand_order == {root: (a, b)}
    leads.update({a: "Delta", b: "Delta"})
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    state = d._chief_state()
    state["coordinating"] = {b: {"tab": "main", "at": time.time(),
                                 "column": "done", "d_sig": "",
                                 "stop_sig": "", "merge_sig": ""}}
    # Never the paired bot's, a card with a hand check open, or a goal's.
    ok, detail = await d.move_queued_card(b, "first", by="bot")
    assert not ok and "only the person" in detail
    store.update(b, {}, bump=False)
    open_check = {**store.get(b), "manual_steps": "1. look"}
    real = d._board_call

    async def with_check(verb, *args):
        return open_check if verb == "get" else await real(verb, *args)

    monkeypatch.setattr(d, "_board_call", with_check)
    ok, detail = await d.move_queued_card(b, "first")
    assert not ok and "hand check" in detail
    monkeypatch.setattr(d, "_board_call", real)
    # A goal that will not press again holds its card back no longer.
    with monkeypatch.context() as m:
        m.setattr(goals, "goal_merges_on", lambda goal: True)
        m.setattr(goals, "auto_merge_ready", lambda card: True)
        m.setattr(d, "_goal_merge_left_to_person",
                  lambda card: card["id"] == a)
        assert d._merge_goal_runs({"id": b, "goal_id": "g"})
        assert not d._merge_goal_runs({"id": a, "goal_id": "g"})
    monkeypatch.setattr(d, "_merge_goal_runs", lambda card: True)
    ok, detail = await d.move_queued_card(b, "first")
    assert not ok and "goal" in detail
    monkeypatch.setattr(d, "_merge_goal_runs", lambda card: False)
    assert d._merge_hand_order == {root: (a, b)}
    ok, detail = await d.move_queued_card(b, "first")
    assert ok, detail
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [
        {"tab": "main", "session_id": "lead-main", "label": "Delta"}])
    monkeypatch.setattr(d, "_delegate_tab_handle", lambda tab: "")
    typed: list = []
    monkeypatch.setattr(d, "_delegate_queue",
                        lambda *a, **kw: (typed.append(a[3]), (True, ""))[1])
    rec = state["coordinating"][b]

    def pass_with(**change):
        d._board_state = {"cards": [{**store.get(b), **change}]}
        d._coordination_pass(state, {}, time.time(), "bob")
        return [t for t in typed if "wants this card next" in t]

    # An open check holds it back; it is told once the check is settled.
    assert not pass_with(manual_steps="1. look") and rec["merge_first"]
    pass_with()
    told = pass_with()
    assert len(told) == 1 and "waits for the restart" in told[0]
    # A STOP, a stopped merge, a press or leaving Done drops the wish.
    def dropped(**change):
        rec["merge_first"] = "1"
        return len(pass_with(**change)) == 1 and not rec["merge_first"]

    assert dropped(review_verdict="stop")
    assert dropped(merge_state="conflict")
    assert dropped(review_merge_running=True)
    assert dropped(column_name="in_progress")


# --- the Chief Agent's message -------------------------------------------------


@pytest.fixture
def chief_words(daemon, monkeypatch):
    d, _ = daemon
    return Words(d, monkeypatch)


async def _chief(w, action="message", **args):
    args.setdefault("card_id", "c1")
    ok, detail, _ = await w.d.handoff_action("bob", action, args)
    return ok, detail


@pytest.mark.asyncio
async def test_chief_message_is_delivered_with_the_persons_words(chief_words):
    w = chief_words
    ok, detail = await _chief(w, text="Wait longer.",
                              persons_word="give it two hours")
    assert ok, detail
    assert w.typed[0].endswith(
        "A note from the Chief Agent, not an answer. Anything you have asked "
        "the person is still unanswered. Wait longer. The person said: "
        "\u201cgive it two hours\u201d")
    assert w.d._session_states["s-card"]["turn_by"] == "lead"


@pytest.mark.asyncio
async def test_chief_message_needs_the_persons_word(chief_words):
    ok, detail = await _chief(chief_words, text="Wait longer.")
    assert not ok and detail == hv.WORD_REFUSAL
    assert not chief_words.typed


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["start", "answer", "pick", "close",
                                    "review_only"])
async def test_chief_message_is_his_only_card_action(chief_words, action):
    ok, detail = await _chief(chief_words, action, persons_word="yes",
                              text="x", picks=[1])
    assert not ok and detail == hv.HANDOFF_REFUSAL


@pytest.mark.asyncio
async def test_chief_message_to_the_review(chief_words):
    w = chief_words
    w.d._board_state["cards"][0].update(column_name="done",
                                        link_state="ended")
    w.d._consults["c1"] = {"session_id": "s-rev", "purpose": "review"}
    w.d._session_states["s-rev"] = {"state": "working", "open_ask": False,
                                    "turn_no": 1, "last_event": 0.0}
    ok, detail = await _chief(w, text="Wait longer.", target="review",
                              persons_word="give it two hours")
    assert ok, detail
    assert w.pids == [5151] and "from the Chief Agent" in w.typed[0]


@pytest.mark.asyncio
async def test_chief_message_makes_nobody_a_coordinator(chief_words):
    w = chief_words
    ok, detail = await _chief(w, text="x", persons_word="two hours")
    assert ok, detail
    assert "c1" not in w.d._chief_state().get("coordinating", {})


@pytest.mark.asyncio
async def test_chief_message_never_answers_a_question(chief_words):
    w = chief_words
    w.stopped("Which colour? Say one.")
    w.state["open_ask"] = True
    ok, detail = await _chief(w, text="x", persons_word="the blue one",
                              question="Which colour?")
    assert not ok and detail == hv.CHIEF_NOTE_ONLY_REFUSAL
    assert not w.typed and w.state["open_ask"] is True


@pytest.mark.asyncio
async def test_chief_message_stops_with_the_dispatch_switch(chief_words):
    w = chief_words
    w.d.board_dispatch_enabled = False
    ok, detail = await _chief(w, text="x", persons_word="two hours")
    assert not ok and detail == lead_permission.SWITCHED_OFF_WORDS
    assert not w.typed


def test_chief_message_target_is_on_the_schema_and_forwarded(monkeypatch):
    schema = channel_server.HANDOFF_TOOL["inputSchema"]["properties"]
    assert schema["target"]["enum"] == list(lead_route.TARGETS)
    seen: list = []
    server = channel_server.ChannelServer.__new__(channel_server.ChannelServer)
    server.port, server.secret = 1, "s"
    monkeypatch.setattr(server, "call_daemon",
                        lambda msg: seen.append(msg) or {"ok": True},
                        raising=False)
    server._call_handoff_action({"action": "message", "card_id": "c1",
                                 "target": "review"})
    assert seen[0]["args"]["target"] == "review"


# --- a goal's pilot that finished with nothing open ----------------------------


from tests.test_lead_words import _CLOSINGS  # noqa: E402

_PILOT_WORDS = _CLOSINGS["real"][0]["text"]


def _pilot_stops(w, closing):
    w.d._board_state["cards"][0]["kind"] = "goal"
    w.stopped()
    w.says(closing)
    w.d._lead_note_stop("s-card")


@pytest.mark.asyncio
@pytest.mark.parametrize("sender", ["bob", "lead-main"])
async def test_goal_pilot_is_reached(chief_words, sender):
    w = chief_words
    _pilot_stops(w, _PILOT_WORDS)
    ok, detail, _ = await w.d.handoff_action(sender, "message", {
        "card_id": "c1", "text": "Put the new look first.",
        "persons_word": "new look first"})
    assert ok, detail
    assert "Put the new look first." in w.typed[0]
    assert w.d._session_states["s-card"]["turn_by"] == "lead"


@pytest.mark.asyncio
@pytest.mark.parametrize("sender", ["bob", "lead-main"])
async def test_goal_pilot_with_a_question_is_left_alone(chief_words, sender):
    w = chief_words
    for row in _CLOSINGS["merging"]:
        _pilot_stops(w, row["text"])
        ok, detail, _ = await w.d.handoff_action(sender, "message", {
            "card_id": "c1", "text": "Put the new look first.",
            "persons_word": "new look first"})
        assert not ok and "It matched:" in detail, row["text"]
    assert not w.typed


# --- reopen a finished card with the person's words ---------------------------

ASKED = "PLANTEDSENTENCE: make the empty state one line.\n"


def _finished(store, root, **columns):
    """A finished card on an unmerged branch, its dead run still linked."""
    card = _done(store, root)
    fields = {"worktree_branch": "card/x", "session_id": "s-old",
              "link_state": "ended", **columns}
    with store._lock, store._conn:
        store._conn.execute(
            f"UPDATE cards SET {', '.join(k + '=?' for k in fields)} "
            "WHERE id=?", (*fields.values(), card["id"]))
    return card["id"]


async def _reopen(d, cid, **args):
    args = {"card_id": cid, "persons_word": "reopen it", "change": ASKED,
            **args}
    return await d.handoff_action("lead-main", "reopen", args)


@pytest.mark.slow
@pytest.mark.asyncio
async def test_reopen_moves_a_finished_card_to_backlog_with_the_words(
        daemon, project, monkeypatch):
    d, store = daemon
    events = _real_handoff(d, monkeypatch)
    diary: list = []
    monkeypatch.setattr(d, "_log_event",
                        lambda kind, **kw: diary.append((kind, kw)))
    seen = _capture(d, monkeypatch, project)
    cid = _finished(store, project)
    words = (ASKED * 100)[:ccr.MAX_CHARS - 1] + "Z"
    # A press that only waits in the Review & merge line holds nothing.
    monkeypatch.setattr(d, "_card_press_waiting",
                        {cid: {"verb": "review_merge"}}, raising=False)
    ok, detail, _ = await _reopen(d, cid, change=words)
    assert ok, detail
    assert "Backlog" in detail and "start" in detail
    card = store.get(cid)
    assert card["column_name"] == "backlog"
    assert card["change_request"] == words and len(words) == 3900
    assert card["session_id"] == "" and card["link_state"] == ""
    assert card["worktree_branch"] == "card/x"
    assert store.messages(cid)[-1]["text"] == (
        "Reopened by Lead Agents on the person's word: reopen it")
    assert seen["spawned"] == 0
    assert "PLANTEDSENTENCE" not in json.dumps([diary, events], default=str)
    assert diary[-1][1]["detail"]["persons_word"] == "reopen it"
    # The next press is Start, and it carries the words.
    ok, detail, _ = await d.handoff_action("lead-main", "start",
                                           {"card_id": cid})
    assert ok, detail
    assert words in seen["argv"][-1][-1]
    # The words cross the channel uncut.
    sent = {}
    server = object.__new__(channel_server.ChannelServer)
    server.port, server.secret = 1, "s"
    monkeypatch.setattr(server, "call_daemon",
                        lambda msg: sent.update(msg) or {"ok": True},
                        raising=False)
    server._call_handoff_action({"action": "reopen", "card_id": "c1",
                                 "persons_word": "w", "change": words})
    assert sent["args"]["change"] == words
    prop = channel_server.HANDOFF_TOOL["inputSchema"]["properties"]["change"]
    assert prop["maxLength"] == ccr.MAX_CHARS
    assert hv.needs_word("reopen")
    assert "reopen" not in hv.DIRECT_ACTIONS + hv.UNCOORDINATED_ACTIONS


@pytest.mark.asyncio
@pytest.mark.parametrize("case,args,columns,refusal", [
    ("no_word", {"persons_word": ""}, {}, "WORD_REFUSAL"),
    ("empty", {"change": " \n "}, {}, "REOPEN_EMPTY_REFUSAL"),
    ("backlog", {}, {"column_name": "backlog"}, "REOPEN_NOT_DONE_REFUSAL"),
    ("merged", {}, {"merge_state": "merged"}, "REOPEN_MERGED_REFUSAL"),
    ("merging", {}, {}, "REOPEN_MERGING_REFUSAL"),
    # A Fix helper on a stopped merge: just started, or seen at work.
    ("fix_started", {}, {}, "REOPEN_MERGING_REFUSAL"),
    ("fix_at_work", {}, {"merge_state": "conflict"}, "REOPEN_MERGING_REFUSAL"),
    ("reviewing", {}, {}, "REOPEN_MERGING_REFUSAL"),
])
async def test_reopen_is_refused(daemon, project, monkeypatch, case, args,
                                 columns, refusal):
    d, store = daemon
    _real_handoff(d, monkeypatch)
    cid = _finished(store, project, **columns)
    held = {
        "merging": ("_merging", {cid: {"root": str(project)}}),
        "fix_started": ("_merge_helpers",
                        {cid: {"kind": "fix", "since": time.time()}}),
        "fix_at_work": ("_merge_fixer", lambda card_id, path: (True, "s-fix")),
        "reviewing": ("_consults", {cid: {"purpose": "review_merge"}}),
    }.get(case)
    if held:
        monkeypatch.setattr(d, *held, raising=False)
    before = store.get(cid)
    ok, detail, _ = await _reopen(d, cid, **args)
    assert not ok and detail == getattr(hv, refusal)
    assert store.get(cid) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["taken_back", "merge_began"])
async def test_reopen_is_judged_again_at_the_write(daemon, project,
                                                   monkeypatch, change):
    d, store = daemon
    _real_handoff(d, monkeypatch)
    cid = _finished(store, project)

    def meanwhile(card):
        """Runs inside `reset_card`, between its read and its write."""
        if change == "taken_back":
            d._chief_state()["delegations"].clear()
        else:
            d._merging = {cid: {"root": str(project)}}
        return False

    monkeypatch.setattr(d, "_batch_owned_by", meanwhile)
    before = store.get(cid)
    ok, detail, _ = await _reopen(d, cid)
    assert not ok
    assert ("you do not hold" in detail if change == "taken_back"
            else detail == hv.REOPEN_MERGING_REFUSAL)
    assert store.get(cid) == before


# --- a running Deploy: stop, note, answer (`docs/deploy.md`) ----------------

LEAD_TERMINAL = "h-lead"
RUN = "aaaa1111"


def _deploy_run(d, monkeypatch, tmp_path, *, ci="", **fields):
    events, _ = _lead_on_handoff(d, monkeypatch)
    d._pty = FakePty()
    d._mission = {"handle": LEAD_TERMINAL, "session_id": "lead-main"}
    root = dispatch.normalise_root(str(tmp_path))
    rec = review_run.new_record(
        run_id=RUN, root=root, project="p", tool="claude", scope="remote",
        scope_line="x", upstream="origin/main", steps=[], now=1.0)
    rec.update(mode=deploys.MODE, state="fixing", handle="h-d",
               session_id="s-dep", release_version="0.2.0")
    if ci:
        rec["ledger"] = [{"id": "push", "status": "done", "words": "pushed"},
                         {"id": "ci", "status": "started", "words": ci}]
    rec.update(fields)
    d._review_runs.append(rec)
    term = FakeTerm("h-d", review_run.pty_name(RUN), root)
    term.session_id = "s-dep"
    d._pty.terms["h-d"] = term
    return events, {"root": root, "run_id": RUN}


@pytest.mark.asyncio
async def test_a_lead_stops_a_deploy_run(daemon, monkeypatch, tmp_path):
    d, _store = daemon
    events, args = _deploy_run(d, monkeypatch, tmp_path)
    monkeypatch.setattr(d, "analytics", lambda: SimpleNamespace(
        track=lambda e, p=None, **kw: events.append((e, p))))
    monkeypatch.setattr(d, "_deploy_reading_sync", lambda root: {"changed": 3})
    stop = AsyncMock(return_value=(True, "stopped"))
    monkeypatch.setattr(d, "stop_session_recorded", stop)
    rec = d._review_find(RUN)

    async def press(**over):
        return await d.handoff_action("lead-main", "deploy_stop",
                                      {**args, **over})

    for wrong in ("", "bbbb2222"):
        ok, detail, _ = await press(run_id=wrong)
        assert not ok and RUN in detail and "0.2.0" in detail
    term = d._pty.terms["h-d"]
    name, term.name = term.name, "somebody else"
    assert (await press())[1] == REVIEW_IDENTITY_REFUSAL
    term.name, term.session_id, rec["session_id"] = name, "", ""
    assert (await press())[1] == REVIEW_NOT_BOUND_REFUSAL
    assert stop.await_count == 0 and not d._review_find(RUN)["stopped_by"]
    term.session_id = rec["session_id"] = "s-dep"
    stop.return_value = (False, "that is not the harness")
    ok, detail, _ = await press()
    assert not ok and detail == "that is not the harness"
    assert not d._review_find(RUN)["stopped_by"]
    stop.return_value = (True, "stopped")
    # No quoted word: a live hand-off is enough.
    ok, detail, _ = await press()
    assert ok, detail
    stop.assert_awaited_with("s-dep")
    label = d._lead_of("lead-main")[2]
    assert d._review_find(RUN)["stopped_by"] == label
    assert "3 files" in detail and "not known" in detail
    assert events[-1][1]["action"] == "deploy_stop"
    # The terminal ends: the row says who stopped it, and keeps saying it.
    term.exited = True
    d._observe_review_runs({"h-d": (True, "s-dep")})
    done = d._review_find(RUN)
    assert done["state"] == "exited" and done["error"] == f"stopped by {label}"
    assert d._deploy_run_age(done, done["finished_at"] + 3600.0) == (False, True)
    # A restart that finds the terminal gone says the same, and counts it.
    done.update(state="fixing", error="", asked_at=1.0)
    d._pty = FakePty()
    d._adopt_review_terminals()
    done = d._review_find(RUN)
    assert done["state"] == "exited" and done["error"] == f"stopped by {label}"
    assert events[-1] == ("deploy_question_ended", ANY)
    assert events[-1][1]["outcome"] == "stopped"


@pytest.mark.asyncio
async def test_a_lead_writes_a_note_to_a_deploy_run(daemon, monkeypatch,
                                                    tmp_path):
    d, _store = daemon
    _events, args = _deploy_run(d, monkeypatch, tmp_path)
    real = d._terminal_line_input
    typed: list = []

    async def line(handle, text, session_id="", **kw):
        typed.append((handle, text, session_id, kw))
        return True, ""

    monkeypatch.setattr(d, "_terminal_line_input", line)

    async def note(text):
        return await d.handoff_action("lead-main", "deploy_note",
                                      {**args, "text": text})

    ok, detail, _ = await note("  ")
    assert not ok and not typed
    ok, detail, _ = await note("From Dark Army, the answer:\nRepair and push")
    assert ok, detail
    label = d._lead_of("lead-main")[2]
    assert typed == [("h-d", f"From Dark Army, a note from {label}, not an "
                      "answer; it allows no change, commit or push: From "
                      "Dark Army, the answer: Repair and push", "s-dep",
                      {"from_phone": True})]
    monkeypatch.setattr(d, "_terminal_line_input", real)
    monkeypatch.setattr(d, "_question_open", lambda sid: True)
    assert (await note("hi"))[:2] == (False, TERMINAL_QUESTION_REFUSAL)
    monkeypatch.setattr(d, "_prompts_by_session", lambda: {"s-dep": {}})
    assert (await note("hi"))[:2] == (False, TERMINAL_PROMPT_REFUSAL)
    assert d._pty.written == []


@pytest.mark.asyncio
async def test_only_the_lead_that_pressed_answers(daemon, monkeypatch,
                                                  tmp_path):
    d, _store = daemon
    _events, args = _deploy_run(
        d, monkeypatch, tmp_path, ci="waiting for an answer: the timing test",
        pressed_by="lead", pressed_tab="main", pressed_terminal=LEAD_TERMINAL)
    d._agents_snapshot_cache = {"waiting": [{"session_id": "s-dep"}]}
    live = {"s-dep": "waiting"}
    monkeypatch.setattr(d, "_reconciled_categories", lambda: dict(live))
    typed: list = []

    async def line(handle, text, session_id="", **kw):
        typed.append(text)
        return True, ""

    monkeypatch.setattr(d, "_terminal_line_input", line)
    rec = d._review_find(RUN)

    async def answer(choice=deploys.CI_YES):
        return await d.handoff_action("lead-main", "deploy_answer",
                                      {**args, "text": choice})

    assert not (await answer("yes"))[0]
    for key, value in (("pressed_tab", "tab-2"), ("pressed_by", "person"),
                       ("pressed_terminal", "h-old"), ("pressed_terminal", ""),
                       ("ledger", [])):
        kept = rec[key]
        rec[key] = value
        assert not (await answer())[0], key
        rec[key] = kept
    # Answered already: its row no longer waits.
    d._agents_snapshot_cache = {"running": [{"session_id": "s-dep"}]}
    assert not (await answer())[0]
    d._agents_snapshot_cache = {"waiting": [{"session_id": "s-dep"}]}
    # The frame is stale: the live state already runs or thinks.
    live["s-dep"] = "running"
    assert not (await answer())[0]
    live["s-dep"] = "sleeping"
    assert not (await answer())[0]
    live["s-dep"] = "waiting"
    # The person's line is entered and its prompt hook has not fired yet.
    d._typed_unconfirmed["s-dep"] = ("Leave it red", 0.0, True, False)
    assert not (await answer())[0]
    del d._typed_unconfirmed["s-dep"]
    assert typed == []
    ok, detail, _ = await answer(deploys.CI_NO)
    assert ok, detail
    label = d._lead_of("lead-main")[2]
    assert typed == [f"From Dark Army, the answer from {label}, who pressed "
                     "this Deploy: Leave it red"]
