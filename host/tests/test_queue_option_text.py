"""Every answer option in the question queue keeps all its words, and "risky"
means the question asks to spend, delete or publish
(`plans/2026-12-22-queue-options-full-text.md`)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import channel_server, chief, paths
from tests.test_chief_queue import (  # noqa: F401 — fixtures
    _as_bob, _asked)
from tests.test_mission_control import checkout, daemon  # noqa: F401

KEEP = ("the fix lands a little later, with no extra card to review, and the "
        "briefing change stays first in the queue as it is today")
SPLIT = ("the spend fix becomes its own card and goes first in the queue; the "
         "wake-up counting follows it, so nothing waits on the other")
QUESTION = ('The spend fix can go ahead of "Fewer, shorter briefings" if the '
            "card is split. Should I split it?")
BLOCK = (f"Done.\n\n{chief.ASK_MARKER} {QUESTION}\n"
         f"1. Keep it as one card (recommended): {KEEP}\n"
         f"2. Split it: {SPLIT}\n")


# --- the picture's question, end to end --------------------------------------


@pytest.mark.asyncio
async def test_the_picture_block_keeps_both_options_to_the_last_word(
        daemon, monkeypatch):
    d, _store = daemon
    await _asked(d, monkeypatch, l1=BLOCK)
    ask = next(w for w in d.chief_asks_snapshot()
               if w["question"] == QUESTION)
    assert ask["options"] == [
        {"label": "Keep it as one card (recommended)", "detail": KEEP},
        {"label": "Split it", "detail": SPLIT}]
    assert "\u2026" not in json.dumps(ask["options"], ensure_ascii=False)
    assert ask["lane"] == "blocking"

    await d._chief_saves_done()
    on_disk = json.loads(paths.CHIEF_QUEUE_PATH.read_text())["items"]
    reloaded = [chief._clean_queue_item(i) for i in on_disk]
    assert ask["options"] in [i["options"] for i in reloaded]

    sent: list = []

    async def send(bob, sid, target, text, label, **kw):
        sent.append(text)
        return True, ""

    monkeypatch.setattr(d, "_delegate_free", lambda entry, **kw: True)
    monkeypatch.setattr(d, "_delegate_send", send)
    ok, detail = await d.chief_queue_answer(ask_id=ask["id"], option=2)
    assert ok, detail
    assert f"Split it \u2014 {SPLIT}" in sent[0]


# --- the split ----------------------------------------------------------------


@pytest.mark.parametrize("text, name, rest", [
    ("Docs \u2014 the docs folder", "Docs", "the docs folder"),
    ("Docs \u2013 the docs folder", "Docs", "the docs folder"),
    ("Docs - the docs folder", "Docs", "the docs folder"),
    ("Split it: the spend fix", "Split it", "the spend fix"),
    ("Wait: start at 10:30 - not before", "Wait", "start at 10:30 - not before"),
    ("Start at 10:30", "Start at 10:30", ""),
    ("Open https://example.com/a", "Open https://example.com/a", ""),
    ('Run "a: b" \u2014 the check', 'Run "a: b"', "the check"),
    ('Keep "an open: quote', 'Keep "an open: quote', ""),
    ("Keep `a: b`", "Keep `a: b`", ""),
    ("Recommended: keep it", "Recommended: keep it", ""),
    ("Stand by: wait for Monday", "Stand by: wait for Monday", ""),
    ("Stand by for now \u2014 until Monday",
     "Stand by for now \u2014 until Monday", ""),
    ("n" * 81 + ": why", "n" * 81 + ": why", ""),
    ("Plain words", "Plain words", ""),
])
def test_split_table(text, name, rest):
    assert chief.split_option(text) == (name, rest)


def test_a_given_explanation_is_never_split_again():
    assert chief.clean_option("Note: call me", "first") == (
        "Note: call me", "first")


def test_an_option_at_the_bound_is_whole_and_one_over_is_said():
    at = "x " * 199 + "yz"
    assert len(at) == chief.OPTION_CHARS
    assert chief.clean_option(at, "") == (at, "")
    label, detail = chief.clean_option(at + "w", "")
    assert detail == ""
    assert label.endswith(chief.OPTION_CUT)
    assert len(label) <= chief.OPTION_CHARS
    assert chief.clean_option(label, detail) == (label, detail)


@pytest.mark.parametrize("label, detail", [
    ("Split it", "word " * 200),
    ("Split it: " + "word " * 200, ""),
    ("a: " + "b " * 300, "c"),
    ("n " * 300, "d " * 300),
])
def test_cleaning_twice_changes_nothing(label, detail):
    once = chief.clean_option(label, detail)
    assert len(once[0]) + len(once[1]) <= chief.OPTION_CHARS
    assert chief.clean_option(*once) == once


# --- the Chief Agent's own filing --------------------------------------------


def _server(sent):
    server = channel_server.ChannelServer.__new__(channel_server.ChannelServer)
    server.port, server.secret = 1234, "s"
    server.call_daemon = lambda msg: sent.append(msg) or {"ok": True}
    server._tool_result = lambda text, is_error=False: {"text": text,
                                                        "err": is_error}
    return server


def test_the_channel_states_the_same_bound():
    assert channel_server.QUEUE_OPTION_CHARS == chief.OPTION_CHARS
    props = channel_server.QUEUE_ASK_TOOL["inputSchema"]["properties"]
    single = props["options"]["items"]["properties"]
    part = (props["questions"]["items"]["properties"]["options"]["items"]
            ["properties"])
    for schema in (single, part):
        assert schema["label"]["maxLength"] == chief.OPTION_CHARS
        assert schema["detail"]["maxLength"] == chief.OPTION_CHARS


@pytest.mark.asyncio
async def test_filing_over_the_bound_is_refused_by_number(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    sent: list = []
    _server(sent)._call_queue_ask({"question": "Which?", "options": [
        {"label": "A"}, {"label": "B", "detail": "z" * 900}]})
    options = sent[0]["options"]
    assert len(options[1]["detail"]) == chief.OPTION_CHARS + 1
    ok, why = d.chief_queue_file("bob", "Which?", options)
    assert not ok
    assert why == ("option 2 is too long: keep each option, its explanation "
                   "included, to 400 characters")
    ok, why = d.chief_queue_file("bob", "", None, questions=[
        {"question": "One?", "header": "One", "options": [
            {"label": "y" * 401}, {"label": "no"}]}])
    assert not ok and why.startswith("option 1 is too long")
    assert not d.chief_asks_snapshot()
    ok, ident = d.chief_queue_file("bob", "Which?", [
        {"label": "y" * 200, "detail": "z" * 200}])
    assert ok, ident


@pytest.mark.parametrize("over", [
    "word  " * 200,                     # runs of spaces inside the bound
    " \n\t " * 100 + "z" * 401,         # white space ahead of the words
    "z" * 400 + " tail",                # a space exactly at the bound
])
@pytest.mark.parametrize("field", ["label", "detail"])
def test_an_over_long_option_with_white_space_is_never_cut_silently(
        daemon, monkeypatch, field, over):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    sent: list = []
    _server(sent)._call_queue_ask({"question": "Which?", "options": [
        {"label": "A", field: over}]})
    ok, why = d.chief_queue_file("bob", "Which?", sent[0]["options"])
    assert not ok and why.startswith("option 1 is too long"), why


def test_every_option_row_in_the_dialog_wraps_without_a_line_cap():
    table = (Path(__file__).resolve().parents[2] / "panel" / "Sources"
             / "BobPanel" / "ProcessTable.swift").read_text()
    start = table.index("struct MultiQuestionAnswer: View {")
    view = table[start:table.index("struct EstimateRing", start)]
    assert "private func optionContent(" in view
    assert ".lineLimit(" not in view


# --- the answers ---------------------------------------------------------------


def test_four_full_parts_fit_one_reply_with_every_explanation():
    parts = []
    for n in range(chief.MAX_PARTS):
        name, why = "n" * 80, str(n) * (chief.OPTION_CHARS - 80)
        parts.append({"question": "q" * 100, "header": "",
                      "options": [{"label": name, "detail": why}]})
    answer = chief.multi_answer_text(parts, [(1, "")] * chief.MAX_PARTS)
    reply = chief.multi_reply_text(len(parts), answer)
    assert len(reply) == 1898
    from dark_army_daemon.daemon import BobDaemon
    assert len(reply) <= BobDaemon.MAX_REPLY_CHARS
    for part in parts:
        assert part["options"][0]["detail"] in reply


def test_the_note_to_the_chief_carries_the_whole_option():
    answer = "n" * 80 + " \u2014 " + "d" * 320
    line = chief.queue_answer_line("Lead Agents (Alpha)", "q?", answer)
    assert answer in line


# --- risky -----------------------------------------------------------------------


TITLES = ("Fewer, shorter briefings", "Delete the old relay folder")


@pytest.mark.parametrize("question, lane", [
    (QUESTION, "blocking"),
    ('Start "Delete the old relay folder" now?', "blocking"),
    ('Start "Delete the old rel\u2026" now?', "blocking"),
    ("The delete button is too small. Make it bigger?", "blocking"),
    ("Push this to main?", "risky"),
    ("Delete the old folder?", "risky"),
    ("Spend $20 on the bigger model?", "risky"),
    ("Merge the spend fix and push it to main?", "risky"),
    ('Delete "Fewer, shorter briefings"?', "risky"),
    ('Run "git push --force"?', "risky"),
    ("Go ahead with the release?", "risky"),
    ("Run the deploy script?", "risky"),
    ("Raise the spend limit?", "risky"),
    ("Should the agent delete test data?", "risky"),
    ("Does that delete card 3?", "risky"),
    ("Let's delete card 3", "risky"),
    ("Should the old branch be deleted?", "risky"),
    ("Should it be permanently removed?", "risky"),
])
def test_risky_table(question, lane):
    for source in ("delegate", "chief"):
        assert chief.lane_for(source, question, "", TITLES) == lane, question


def test_a_given_risky_lane_and_a_card_decision_keep_their_lane():
    assert chief.lane_for("chief", "Pick one?", "risky") == "risky"
    assert chief.lane_for("card", "Delete it?") == "blocking"


@pytest.mark.asyncio
async def test_the_daemon_reads_the_board_titles(daemon, monkeypatch):
    d, _store = daemon
    _as_bob(d, monkeypatch)
    d._board_state = {"cards": [{"id": "c1", "title":
                                 "Delete the old relay folder",
                                 "column_name": "backlog"}]}
    ok, _ = d.chief_queue_file(
        "bob", 'Start "Delete the old relay folder" now?')
    assert ok
    assert d.chief_asks_snapshot()[0]["lane"] == "blocking"


@pytest.mark.asyncio
async def test_a_leads_question_quoting_a_title_is_queued_beside_card_names(
        daemon, monkeypatch):
    """The lane reads the board's titles while the same item's card codes
    become names: two readings of the board, one item."""
    d, _store = daemon
    board = {"cards": [{"id": "3751d995" + "a" * 24, "title":
                        "Delete the old relay folder",
                        "column_name": "backlog"}]}
    # `_asked` starts from an empty board: this one stands on every pass.
    ready = d._chief_pass

    async def on_the_board(now):
        d._board_state = board
        return await ready(now)

    monkeypatch.setattr(d, "_chief_pass", on_the_board)
    await _asked(d, monkeypatch, l1=(
        f'Done.\n\n{chief.ASK_MARKER} Start "Delete the old relay folder" '
        "now?\n1. Yes: card 3751d995 goes first\n2. No: it waits\n"))
    ask = next(w for w in d.chief_asks_snapshot() if "relay" in w["question"])
    assert ask["lane"] == "blocking"
    assert ask["options"][0]["label"] == "Yes"
    assert '"Delete the old relay folder" goes first' in (
        ask["options"][0]["detail"])
