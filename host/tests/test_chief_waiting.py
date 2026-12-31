"""/waiting: the person sees and answers the question queue from the Chief
Agent's chat (`plans/2026-12-22-waiting-command.md`, `docs/chief-agent.md`,
*Typing /waiting*). Dark Army draws the list from the queue, reads the
person's own typed reply from his transcript, and answers through the one
queue writer."""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import (channel_server, chief, chief_confirm, chief_reply,
                              chief_waiting, devices, lead_permission, paths,
                              steering, waiting_numbers)
from dark_army_daemon.api_server import BOT_CHIEF_REFUSAL, ApiServer
from tests.test_chief_agent import _pool, chief_checkout  # noqa: F401
from tests.test_mission_control import (  # noqa: F401 — fixtures
    _close_all, _enrol, _real_spawn, checkout, daemon)

REPO = Path(__file__).resolve().parents[2]
_ids = itertools.count(1)


def _item(ident, question, options=("Ship it", "Hold"), *, lane="blocking",
          source="delegate", sid="l1", who="Lead Agents (tab main)", at=None,
          **extra):
    item = {"id": ident, "session_id": sid, "target": "mission", "who": who,
            "question": question, "about": "About " + question,
            "options": [{"label": o, "detail": ""} for o in options],
            "at": at if at is not None else float(next(_ids)),
            "lane": lane, "source": source, "group": ident,
            "group_label": who, "expires_at": 0.0, "card_id": "",
            "reminded": False}
    item.update(extra)
    return item


class Chat:
    """The Chief Agent's transcript as a temp file, and the channel door."""

    def __init__(self, d, monkeypatch, tmp_path, *items):
        self.d = d
        self.path = tmp_path / "chief.jsonl"
        # A chat that began before every question in it was filed.
        self.path.write_text(json.dumps(
            {"type": "system", "timestamp": "1970-01-01T00:00:00.5Z"}) + "\n")
        _pool(d, monkeypatch, {"main": "l1"}, {"l1": "sleeping"})
        monkeypatch.setattr(d, "_mission_session_ids", lambda: set())
        monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
        monkeypatch.setattr(d, "push_channel_event",
                            AsyncMock(return_value=True))
        monkeypatch.setattr(d, "_chief_waiting_transcript",
                            lambda sid: str(self.path))
        self.who = "bob"

        async def resolve(port):
            return self.who

        monkeypatch.setattr(d, "_board_request_session_fresh", resolve)
        d._channels[7] = {"secret": "s"}
        self.reply = AsyncMock(return_value=(True, ""))
        monkeypatch.setattr(d, "reply_to_session", self.reply)
        self.events: list = []
        monkeypatch.setattr(d, "track_event",
                            lambda n, p=None: self.events.append((n, p)))
        d._board_state = {"cards": []}
        d._chief_state()["open_asks"] = list(items)

    async def call(self, action, **msg):
        return await self.d._handle_chief_waiting_request(
            {"type": "chief_waiting_request", "port": 7, "secret": "s",
             "action": action, **msg})

    def _write(self, obj):
        with self.path.open("a") as fh:
            fh.write(json.dumps(obj) + "\n")

    @staticmethod
    def _stamp(offset=1.0):
        return datetime.fromtimestamp(
            time.time() + offset, timezone.utc).isoformat()

    def says(self, text, *, kind="human", meta=False, uid=None, **extra):
        self._write({"type": "user", "uuid": uid or f"u{next(_ids)}",
                     "timestamp": self._stamp(),
                     "isMeta": meta,
                     "origin": {"kind": kind} if kind else None,
                     "message": {"role": "user", "content": text}, **extra})

    def tool(self, name, **args):
        self._write({"type": "assistant", "uuid": f"a{next(_ids)}",
                     "timestamp": self._stamp(0.0),
                     "message": {"role": "assistant", "content": [
                         {"type": "tool_use", "id": f"t{next(_ids)}",
                          "name": name, "input": args}]}})

    def midturn(self, text, kind="human"):
        self._write({"type": "attachment", "uuid": f"u{next(_ids)}",
                     "timestamp": self._stamp(),
                     "attachment": {"type": "queued_command",
                                    "commandMode": "prompt",
                                    "origin": {"kind": kind},
                                    "prompt": text}})

    def chief_writes(self, text):
        self._write({"type": "assistant", "uuid": f"a{next(_ids)}",
                     "timestamp": self._stamp(0.0),
                     "message": {"role": "assistant", "content": [
                         {"type": "text", "text": text}]}})

    async def listed(self, action="show"):
        """Call `show` / `more` and have the Chief print it word for word."""
        got = await self.call(action)
        assert got["ok"], got
        self.chief_writes(got["detail"])
        return got["detail"]

    def open_ids(self):
        return [a["id"] for a in self.d._chief_state()["open_asks"]]


@pytest.fixture
def chat(daemon, monkeypatch, tmp_path):
    d, _store = daemon
    return lambda *items: Chat(d, monkeypatch, tmp_path, *items)


# --- the list ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_list_is_the_queue_in_its_own_order(chat):
    c = chat(_item("a", "Second lane?", lane="risky", at=1.0),
             _item("b", "Older blocking?", at=2.0),
             _item("c", "Newer blocking?", at=3.0))
    text = await c.listed()
    want = [e["question"] for e in c.d.chief_asks_snapshot()]
    assert want == ["Older blocking?", "Newer blocking?", "Second lane?"]
    assert [text.index(q) for q in want] == sorted(text.index(q) for q in want)
    assert "**1.** Older blocking?" in text
    assert "**RISKY \u00b7 3.** Second lane?" in text
    assert "- **1A** Ship it (recommended)" in text and "- **2B** Hold" in text
    assert "Say it in your own words, or type 1A or 1B." in text
    assert 'Several at once: 1A 2B, or "all as you recommend".' in text


@pytest.mark.asyncio
async def test_twelve_questions_come_in_three_pages_and_keep_their_numbers(chat):
    c = chat(*[_item(f"q{i}", f"Question number {i}?", at=float(i))
               for i in range(1, 13)])
    first = await c.listed()
    assert "**5.**" in first and "**6.**" not in first and "7 more" in first
    c.says("more")
    second = await c.listed("more")
    assert "**6.** Question number 6?" in second and "**10.**" in second
    assert "2 more" in second
    c.says("more")
    third = await c.listed("more")
    assert "**12.** Question number 12?" in third and " more" not in third
    c.says("more")
    assert "no more" in (await c.call("more"))["detail"].lower()


@pytest.mark.asyncio
async def test_nothing_waiting_says_so(chat):
    c = chat()
    assert (await c.call("show"))["detail"] == "No decisions wait for you."


@pytest.mark.asyncio
async def test_a_snoozed_question_is_counted_and_not_listed(chat):
    c = chat(_item("a", "Now?"), _item("b", "Later?"))
    c.d._chief_state()["snoozed"] = {"b": time.time() + 3600}
    text = await c.listed()
    assert "Now?" in text and "Later?" not in text
    assert "1 snoozed" in text


@pytest.mark.asyncio
async def test_a_risky_question_is_marked_with_who_and_what_it_holds_up(chat):
    c = chat(_item("a", "Delete the folder?", lane="risky",
                   card_id="c1", link="https://example.com/x"))
    c.d._board_state = {"cards": [
        {"id": "c1", "title": "Base", "dependents_line": 'Unblocks: "Next"'}]}
    text = await c.listed()
    assert "RISKY" in text and "Lead Agents (tab main)" in text
    assert "\u00b7 Base" in text           # `about` names the item's card
    assert 'Unblocks: "Next"' in text and "https://example.com/x" in text
    assert "(recommended)" in text.split("Ship it")[1].split("\n")[0]


@pytest.mark.asyncio
async def test_a_question_nothing_waits_on_says_who_waits(chat):
    c = chat(_item("a", "Which?"))
    assert "Lead Agents (tab main) waits for this" in await c.listed()


@pytest.mark.asyncio
async def test_a_card_option_is_printed_whole(chat):
    words = "x" * 400
    c = chat(_item("a", "Long?", options=(words, "No")))
    assert words in await c.listed()


@pytest.mark.asyncio
async def test_several_parts_and_no_options_say_how_to_answer(chat):
    parts = [{"question": "Colour?", "header": "Colour",
              "options": [{"label": "Red", "detail": ""},
                          {"label": "Blue", "detail": ""}]},
             {"question": "Size?", "header": "Size",
              "options": [{"label": "Big", "detail": ""},
                          {"label": "Small", "detail": ""}]}]
    c = chat(_item("m", "Colour?", questions=parts, source="chief",
                   sid="bob", options=("Red", "Blue"), at=1.0),
             _item("n", "Name it?", options=(), at=2.0))
    text = await c.listed()
    assert "- **A** Red (recommended)" in text and "- **B** Small" in text
    assert "Say one letter for each part, such as 1AA" in text
    assert ("No choices came with this one. Say 2: and your answer."
            in text)


@pytest.mark.asyncio
async def test_a_line_queued_before_the_list_is_not_a_reply_to_it(chat):
    c = chat(_item("a", "Which?"))
    typed = c._stamp(-60)
    await c.listed()
    c._write({"type": "attachment", "uuid": "old", "timestamp": c._stamp(),
              "attachment": {"type": "queued_command", "timestamp": typed,
                             "commandMode": "prompt",
                             "origin": {"kind": "human"}, "prompt": "1A"}})
    assert not (await c.call("answer"))["ok"]
    assert c.open_ids() == ["a"]


# --- the reply ---------------------------------------------------------------

_LISTED = {1: {"options": [{}, {}]}, 2: {"options": [{}, {}]},
           3: {"options": [{}, {}],
               "questions": [{"options": [{}, {}]}, {"options": [{}, {}, {}]}]},
           4: {"options": []}}


@pytest.mark.parametrize("line,want", [
    ("1A 2B", [(1, 1, ""), (2, 2, "")]),
    ("1\u2013a, 2 b", [(1, 1, ""), (2, 2, "")]),
    ("1-A and 2: B.", [(1, 1, ""), (2, 2, "")]),
    ("  1-2  ", [(1, 2, "")]),
    ("2: ship it, and 1A too", [(2, 0, "ship it"), (1, 1, "")]),
    ("1 A 4: call it Fox", [(1, 1, ""), (4, 0, "call it Fox")]),
    ("1a\n2: hold on", [(1, 1, ""), (2, 0, "hold on")]),
])
def test_a_good_reply_is_read(line, want):
    got = chief_reply.read(line, _LISTED)
    assert not got.asks, got.asks
    assert [(p["number"], p["option"], p["text"]) for p in got.picks] == want


def test_several_parts_take_one_letter_each():
    got = chief_reply.read("3AC", _LISTED)
    assert got.picks[0]["parts"] == [(1, ""), (3, "")]


def test_a_bare_letter_counts_when_one_question_was_listed():
    got = chief_reply.read("b", {1: _LISTED[1]})
    assert got.picks[0]["option"] == 2
    assert chief_reply.read("b", _LISTED).asks
    gone = chief_reply.read("1 yes, go on", {2: _LISTED[2]})
    said = chief_reply.question_for(gone.asks, {2: _LISTED[2]})
    assert "1 is not on the last list" in said and "yes" not in said


@pytest.mark.parametrize("line,named", [
    ("1A but later", "Question 1"), ("1A no", "Question 1"),
    ("wait until Friday", "question 4"),
    ("47 bad", "47 is not on the last list"),
    ("1", "Question 1"), ("A 1", "question"), ("1C", "Question 1"),
    ("9A", "9 is not on the last list"), ("1A 1B", "Question 1"),
    ("3A", "Question 3"), ("5-1", "Question 5"), ("1AB", "Question 1"),
    ("3: my words", "Question 3"), ("1A?", "Question 1"),
    ("2:", "Question 2"), ("all except 5", "question"), ("", None)])
def test_anything_else_answers_nothing_and_shows_an_example(line, named):
    listed = {**_LISTED,
              5: {"options": [{"label": "Keep 30 days"}, {"label": "Drop"}]}}
    got = chief_reply.read(line, listed)
    assert got.picks == []
    said = chief_reply.question_for(got.asks, listed) if got.asks else None
    assert (named is None and said is None) or named in said, said


def test_all_recommended_leaves_risky_and_optionless_ones():
    listed = {1: {"options": [{}], "lane": "blocking"},
              2: {"options": [{}], "lane": "risky"},
              3: {"options": [], "lane": "blocking"},
              4: {"options": [{}], "lane": "blocking", "source": "card"}}
    got = chief_reply.read("All recommended", listed)
    assert [p["number"] for p in got.picks] == [1, 2, 4]
    assert not any(p["stated"] for p in got.picks)
    assert got.asks[0]["numbers"] == [3]


# --- whose line --------------------------------------------------------------


def _person(tmp_path, *objs):
    path = tmp_path / "t.jsonl"
    path.write_text("".join(json.dumps(o) + "\n" for o in objs))
    line = chief_waiting.newest_person_line(path.read_bytes().split(b"\n"))
    return line.text if line else None


def _rec(text, kind="human", meta=False, source=None, **extra):
    return {"type": "user", "uuid": f"u{next(_ids)}", "isMeta": meta,
            "timestamp": "2026-12-22T10:00:00Z",
            "origin": {"kind": kind} if kind else None,
            "promptSource": source,
            "message": {"content": text}, **extra}


@pytest.mark.parametrize("record", [
    _rec("1A", kind="peer", meta=True, source="system"),
    _rec("1A", kind=None, meta=True, source="system"),
    _rec("1A", kind="task-notification", source="system"),
    _rec("1A", kind=None),
    _rec("1A", kind="channel", meta=True),
    _rec("1A", isSidechain=True),
    _rec("BRIEFING from Dark Army — x\n1A"),
    _rec("My answer to your question \"x\": y"),
    _rec("My answers to your 2 questions: y"),
    _rec("Answer to Lead's question \"x\": y"),
    _rec("Dark Army noticed the same failure three times in this turn."),
    _rec(chief.OPENING_PROMPT),
])
def test_a_line_that_is_not_the_persons_is_skipped(tmp_path, record):
    assert _person(tmp_path, _rec("earlier"), record) == "earlier"


def test_a_line_typed_mid_turn_is_the_persons(tmp_path):
    queued = {"type": "attachment", "uuid": "m1",
              "timestamp": "2026-12-22T10:00:01Z",
              "attachment": {"type": "queued_command", "commandMode": "prompt",
                             "origin": {"kind": "human"}, "prompt": "2B"}}
    assert _person(tmp_path, _rec("1A"), queued) == "2B"
    queued["attachment"]["origin"] = {"kind": "peer"}
    assert _person(tmp_path, _rec("1A"), queued) == "1A"


def test_an_unknown_line_counts_as_the_persons_so_it_fails_closed(tmp_path):
    assert _person(tmp_path, _rec("1A"), _rec("continue")) == "continue"


# --- refusals ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_only_the_chief_with_his_channels_secret(chat):
    c = chat(_item("a", "Which?"))
    assert not (await c.call("show", secret="nope"))["ok"]
    c.who = "l1"
    assert not (await c.call("show"))["ok"]


@pytest.mark.asyncio
async def test_a_reply_with_no_list_is_refused(chat):
    c = chat(_item("a", "Which?"))
    c.says("1A")
    got = await c.call("answer")
    assert got["ok"] and "**1.** Which?" in got["detail"]    # the list again
    assert c.open_ids() == ["a"] and c.reply.await_count == 0


@pytest.mark.asyncio
async def test_the_list_is_not_renumbered_until_the_person_types_again(chat):
    c = chat(_item("a", "Which?"))
    await c.listed()
    assert not (await c.call("show"))["ok"]
    assert not (await c.call("more"))["ok"]
    c.says("/waiting")
    assert (await c.call("show"))["ok"]


@pytest.mark.asyncio
async def test_a_line_from_before_the_list_answers_nothing(chat):
    c = chat(_item("a", "Which?"))
    c._write(_rec("1A"))                      # long before the list
    await c.listed()
    got = await c.call("answer")
    assert not got["ok"] and c.open_ids() == ["a"]


@pytest.mark.asyncio
async def test_a_question_the_chief_reworded_cannot_be_answered(chat):
    c = chat(_item("a", "Which folder?"), _item("b", "Keep it?"))
    shown = (await c.call("show"))["detail"]
    c.chief_writes(shown.replace("Which folder?", "Where should it go?"))
    c.says("1A 2A")
    got = await c.call("answer")
    assert got["ok"]
    assert c.open_ids() == ["a"] and _numbers_in(_entry(c)) == [1]
    assert "One press on the Mac or iPhone" in got["detail"]
    assert "Keep it?" in got["detail"]


@pytest.mark.asyncio
async def test_a_question_that_changed_since_the_list_is_not_answered(chat):
    c = chat(_item("a", "Which?"))
    await c.listed()
    c.d._chief_state()["open_asks"][0]["options"][0]["label"] = "Delete all"
    c.says("1A")
    got = await c.call("answer")
    assert "changed" in got["detail"] and c.open_ids() == ["a"]
    assert c.reply.await_count == 0
    assert ("waiting_reply_read",
            {"outcome": "stale", "answered": 0, "gone": 0}) in c.events


# --- delivery ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_1a_2b_answers_each_asker_once_through_the_queue(chat):
    c = chat(_item("a", "Which folder?", options=("Docs", "Tests")),
             _item("b", "Keep this?", options=("Keep", "Hold"),
                   source="chief", sid="bob", who=chief.NAME))
    await c.listed()
    c.says("1A 2B", uid="reply-1")
    got = await c.call("answer")
    assert got["ok"], got
    assert c.open_ids() == []
    assert c.reply.await_count == 2
    sent = {call.args[0]: call.args[1] for call in c.reply.await_args_list}
    assert "Docs" in sent["l1"] and "Hold" in sent["bob"]
    assert "Which folder?" in got["detail"] and "Docs" in got["detail"]
    assert [p["surface"] for n, p in c.events
            if n == "queue_item_answered"] == ["chat", "chat"]
    assert ("waiting_reply_read",
            {"outcome": "answered", "answered": 2, "gone": 0}) in c.events


@pytest.mark.asyncio
async def test_the_same_reply_line_delivers_once(chat):
    c = chat(_item("a", "Which?"), _item("b", "Other?"))
    await c.listed()
    c.says("1A")
    assert (await c.call("answer"))["ok"]
    again = await c.call("answer")
    assert not again["ok"] and "already" in again["detail"]
    assert c.reply.await_count == 1


@pytest.mark.asyncio
async def test_the_chat_is_searched_off_the_loop_and_two_calls_deliver_once(
        chat, monkeypatch):
    c = chat(_item("a", "Which?"), _item("b", "Other?"))
    await c.listed()
    c.says("1A")
    threads: list = []
    real = chief_waiting.said_records

    def spy(*args):
        threads.append(threading.current_thread())
        return real(*args)

    monkeypatch.setattr(chief_waiting, "said_records", spy)
    got = await asyncio.gather(c.call("answer"), c.call("answer"))
    assert sorted(g["ok"] for g in got) == [False, True]
    assert c.reply.await_count == 1
    assert threads and threading.main_thread() not in threads


@pytest.mark.asyncio
async def test_a_card_answer_goes_through_the_cards_answer_box(
        chat, monkeypatch):
    c = chat(_item("k", "Keep it?", source="card", sid="", card_id="c9",
                   who="Card: Alpha"))
    answer = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(c.d, "answer_card_decision", answer)
    await c.listed()
    c.says("1B")
    assert (await c.call("answer"))["ok"]
    assert answer.await_args.args[:2] == ("c9", "Hold")


@pytest.mark.asyncio
async def test_his_several_part_question_takes_all_its_letters(chat):
    parts = [{"question": "Colour?", "header": "Colour",
              "options": [{"label": "Red", "detail": ""},
                          {"label": "Blue", "detail": ""}]},
             {"question": "Size?", "header": "Size",
              "options": [{"label": "Big", "detail": ""},
                          {"label": "Small", "detail": ""}]}]
    c = chat(_item("m", "Colour?", questions=parts, source="chief",
                   sid="bob", options=("Red", "Blue")))
    await c.listed()
    c.says("1AB")
    got = await c.call("answer")
    assert got["ok"], got
    text = c.reply.await_args.args[1]
    assert "Colour: Red" in text and "Size: Small" in text


@pytest.mark.asyncio
async def test_own_words_reach_the_asker(chat):
    c = chat(_item("a", "Name it?", options=()))
    await c.listed()
    c.says("1: call it Fox")
    assert (await c.call("answer"))["ok"]
    assert "call it Fox" in c.reply.await_args.args[1]


@pytest.mark.asyncio
async def test_answered_on_the_phone_in_between_is_reported(chat):
    c = chat(_item("a", "Which?"),
             _item("b", "Other?", source="chief", sid="bob", who=chief.NAME))
    await c.listed()
    await c.d.chief_queue_answer(ask_id="a", option=1, surface="phone")
    c.says("1A 2A")
    got = await c.call("answer")
    assert "already answered elsewhere, nothing was done" in got["detail"]
    assert c.open_ids() == [] and c.reply.await_count == 2
    assert ("waiting_reply_read",
            {"outcome": "partly", "answered": 1, "gone": 1}) in c.events


@pytest.mark.asyncio
async def test_a_refused_route_keeps_the_question(chat):
    c = chat(_item("a", "Which?"))
    c.reply.return_value = (False, "that tab is busy")
    await c.listed()
    c.says("1A")
    got = await c.call("answer")
    assert "that tab is busy" in got["detail"]
    assert "still in your queue" in got["detail"]
    assert c.open_ids() == ["a"]


@pytest.mark.asyncio
async def test_all_recommended_leaves_the_risky_one_waiting_and_says_so(chat):
    c = chat(_item("a", "Which?", at=1.0),
             _item("r", "Delete it?", lane="risky", at=2.0))
    await c.listed()
    c.says("all recommended")
    got = await c.call("answer")
    assert c.open_ids() == ["r"]
    assert "One press on the Mac or iPhone" in got["detail"]
    assert _numbers_in(_entry(c)) == [2]


@pytest.mark.asyncio
async def test_all_recommended_covers_only_what_was_shown(chat):
    c = chat(*[_item(f"q{i}", f"Question number {i}?", at=float(i))
               for i in range(1, 8)])
    await c.listed()
    c.says("all recommended")
    await c.call("answer")
    assert c.open_ids() == ["q6", "q7"]


@pytest.mark.asyncio
async def test_a_bad_reply_answers_nothing_and_shows_an_example(chat):
    c = chat(_item("a", "Which?"))
    await c.listed()
    c.says("1A but later")
    got = await c.call("answer")
    assert got["ok"] and "Question 1" in got["detail"]
    c.says("no idea, really")
    got = await c.call("answer")
    assert "stays open" in got["detail"] and c.open_ids() == ["a"]
    assert [p["outcome"] for n, p in c.events
            if n == "waiting_reply_read"] == ["asked_back", "unreadable"]


@pytest.mark.asyncio
async def test_a_later_wait_takes_back_an_unsent_reply(chat):
    c = chat(_item("a", "Which?"))
    await c.listed()
    c.says("1A")
    c.says("wait")
    await c.call("answer")
    assert c.open_ids() == ["a"]


@pytest.mark.asyncio
async def test_a_briefing_between_list_and_reply_changes_nothing(chat):
    c = chat(_item("a", "Which?"))
    await c.listed()
    c.says("1A")
    c.says("BRIEFING from Dark Army — tell the person what changed")
    assert (await c.call("answer"))["ok"]
    assert c.open_ids() == []


@pytest.mark.asyncio
async def test_showing_the_list_is_counted_without_words(chat):
    c = chat(_item("a", "Which?"))
    await c.listed()
    assert ("waiting_list_shown",
            {"count": 1, "snoozed": 0, "page": "first"}) in c.events
    assert "Which" not in json.dumps(c.events)


# --- what he showed ----------------------------------------------------------


@pytest.mark.asyncio
async def test_only_what_he_wrote_before_the_reply_counts_as_shown(chat):
    c = chat(_item("a", "Which?"))
    shown = (await c.call("show"))["detail"]
    c.says("1A")
    c.chief_writes(shown)
    got = await c.call("answer")
    assert "One press" in got["detail"] and c.open_ids() == ["a"]


@pytest.mark.parametrize("change", [
    lambda t: "**1.** Which?",                          # the question alone
    lambda t: t.replace("Hold", "Delete all"),          # an option reworded
    lambda t: t.replace("**1.**", "**2.**"),            # another number
    lambda t: "\n".join(                                # options swapped
        sorted(t.split("\n"), key=lambda ln: ln.startswith("- **1A**")))])
@pytest.mark.asyncio
async def test_the_number_question_and_options_must_stand_as_drawn(
        chat, change):
    c = chat(_item("a", "Which?"))
    shown = (await c.call("show"))["detail"]
    assert "- **1A** Ship it" in shown and change(shown) != shown
    c.chief_writes(change(shown))
    c.says("1A")
    got = await c.call("answer")
    assert "One press" in got["detail"] and c.open_ids() == ["a"]


@pytest.mark.asyncio
async def test_a_question_moved_to_the_risky_lane_has_changed(chat):
    c = chat(_item("a", "Which?"))
    await c.listed()
    c.d._chief_state()["open_asks"][0]["lane"] = "risky"
    c.says("all recommended")
    got = await c.call("answer")
    assert "changed" in got["detail"] and c.open_ids() == ["a"]


@pytest.mark.asyncio
async def test_a_refused_delivery_is_not_counted_as_stale(chat):
    c = chat(_item("a", "Which?"))
    c.reply.return_value = (False, "that tab is busy")
    await c.listed()
    c.says("1A")
    await c.call("answer")
    assert ("waiting_reply_read",
            {"outcome": "partly", "answered": 0, "gone": 0}) in c.events


# --- a chat that cannot be trusted -------------------------------------------


def _untrusted(c, got):
    assert not got["ok"], got
    assert "Dark Army's queue" in got["detail"]
    assert c.open_ids() == ["a"] and c.reply.await_count == 0


def _waits_for_press(c, got):
    assert got["ok"], got
    assert "One press on the Mac or iPhone" in got["detail"]
    assert c.open_ids() == ["a"] and c.reply.await_count == 0
    assert _numbers_in(_entry(c)) == [1]


async def _listed_one(chat):
    c = chat(_item("a", "Which?"))
    await c.listed()
    return c


@pytest.mark.asyncio
async def test_a_reply_that_sits_before_the_list_is_refused(chat):
    c = chat(_item("a", "Which?"))
    c.says("1A")                      # stamped later, written before the list
    await c.listed()
    assert not (await c.call("answer"))["ok"]
    assert c.open_ids() == ["a"]


@pytest.mark.asyncio
async def test_a_rewritten_chat_is_refused(chat):
    c = chat(_item("a", "Which?"))
    c.says("what is waiting?")
    await c.listed()
    body = c.path.read_text().replace("what is waiting?", "what is waiting!")
    c.path.write_text(body)
    c.says("1A")
    _waits_for_press(c, await c.call("answer"))


@pytest.mark.asyncio
async def test_a_cut_chat_is_refused(chat):
    c = chat(_item("a", "Which?"))
    c.says("what is waiting?")
    await c.listed()
    c.path.write_text("")
    c.says("1A")
    _waits_for_press(c, await c.call("answer"))


@pytest.mark.asyncio
async def test_a_line_stamped_in_the_future_is_refused(chat):
    c = await _listed_one(chat)
    c.says("1A", timestamp=c._stamp(3600))
    _waits_for_press(c, await c.call("answer"))


@pytest.mark.asyncio
async def test_a_chat_that_cannot_be_read_is_refused(chat):
    c = await _listed_one(chat)
    c.path.unlink()
    _untrusted(c, await c.call("answer"))


@pytest.mark.parametrize("refused", [
    "rewritten", "unreadable"])
@pytest.mark.asyncio
async def test_a_refusal_says_reopening_the_tab_is_a_way_out(chat, refused):
    c = chat(_item("a", "Which?"))
    c.says("what is waiting?")
    await c.listed()
    if refused == "rewritten":
        c.path.write_text("")
        c.says("1A")
        _waits_for_press(c, await c.call("answer"))
    else:
        c.path.unlink()
        got = await c.call("answer")
        _untrusted(c, got)
        assert "reopen the Chief Agent's tab" in got["detail"]


@pytest.mark.asyncio
async def test_his_own_commands_and_helpers_do_not_refuse_a_reply(chat):
    c = chat(_item("a", "Which?"))
    c.tool("Bash", command="curl -s http://127.0.0.1:19874/api/x -o /tmp/o; ls")
    c.tool("Agent", prompt="look around")
    await c.listed()
    c.says("1A")
    assert (await c.call("answer"))["ok"]
    assert c.open_ids() == []


# --- a risky decision is not answered by the transcript alone ----------------


def _risky_pair(chat, **risky):
    """An ordinary question (1) and a risky one (2)."""
    risky.setdefault("lane", "risky")
    return chat(_item("a", "Which folder?", at=1.0),
                _item("r", risky.pop("question", "Delete it?"), at=2.0,
                      **risky))


def _left(c, got):
    assert got["ok"], got
    assert "the Mac or iPhone" in got["detail"]
    assert "r" in c.open_ids()


@pytest.mark.parametrize("reply", ["2A", "2: yes, go on", "all recommended"])
@pytest.mark.asyncio
async def test_a_risky_question_is_never_answered_from_the_chat(chat, reply):
    c = _risky_pair(chat)
    await c.listed()
    c.says(reply)
    _left(c, await c.call("answer"))


@pytest.mark.parametrize("reply", ["1A 2A", "1A 2: yes"])
@pytest.mark.asyncio
async def test_the_ordinary_answer_in_a_mixed_reply_still_goes(chat, reply):
    c = _risky_pair(chat)
    await c.listed()
    c.says(reply)
    got = await c.call("answer")
    _left(c, got)
    assert c.open_ids() == ["r"] and c.reply.await_count == 1
    assert ("waiting_reply_read",
            {"outcome": "needs_press", "answered": 1, "gone": 0}) in c.events


def _two_parts(second):
    return [{"question": "Colour?", "header": "Colour",
             "options": [{"label": "Red", "detail": ""},
                         {"label": "Blue", "detail": ""}]},
            {"question": second, "header": "Then",
             "options": [{"label": "Yes", "detail": ""},
                         {"label": "No", "detail": ""}]}]


@pytest.mark.parametrize("reply", ["1AA", "all recommended"])
@pytest.mark.asyncio
async def test_a_risky_later_part_makes_the_whole_question_risky(chat, reply):
    c = chat(_item("r", "Colour?", source="chief", sid="bob",
                   options=("Red", "Blue"),
                   questions=_two_parts("Delete the old folder?")))
    text = await c.listed()
    assert "RISKY" in text and "1AB" not in text
    c.says(reply)
    _left(c, await c.call("answer"))
    assert c.reply.await_count == 0


@pytest.mark.asyncio
async def test_a_card_decision_that_asks_to_delete_is_risky_here(chat):
    c = chat(_item("r", "Delete the old folder?", source="card", sid="",
                   card_id="c9", who="Card: Alpha"))
    text = await c.listed()
    assert "RISKY" in text
    c.says("1A")
    _left(c, await c.call("answer"))


@pytest.mark.asyncio
async def test_a_question_that_turned_risky_after_the_list_is_left(chat):
    c = chat(_item("a", "Which?"))
    await c.listed()
    c.d._chief_state()["open_asks"][0]["lane"] = "risky"
    c.says("1A")
    got = await c.call("answer")
    assert "changed" in got["detail"] and "RISKY" in got["detail"]
    assert c.open_ids() == ["a"] and c.reply.await_count == 0


@pytest.mark.asyncio
async def test_the_mark_is_read_again_as_the_answer_is_applied(chat, monkeypatch):
    # Even where the digest did not catch the change, the writer refuses.
    monkeypatch.setattr(chief_waiting, "digest", lambda item: "same")
    c = chat(_item("r", "Which?"))
    await c.listed()
    c.d._chief_state()["open_asks"][0]["lane"] = "risky"
    c.says("1A")
    _left(c, await c.call("answer"))
    assert c.reply.await_count == 0


def _refile(c, monkeypatch, question, lane="risky"):
    """The Chief files words that are already open."""
    saved, pushed = [], []
    save = c.d._queue_save
    monkeypatch.setattr(c.d, "_queue_save",
                        lambda: (saved.append(1), save()))
    monkeypatch.setattr(c.d, "_notify_board", lambda: pushed.append(1))
    ok, why = c.d.chief_queue_file("bob", question, ["Yes", "No"], lane=lane)
    assert (ok, why) == (False, chief.ALREADY_OPEN_REFUSAL)
    return saved, pushed


@pytest.mark.parametrize("source,sid", [("chief", "bob"), ("delegate", "l1")])
@pytest.mark.parametrize("shown_first", [False, True])
@pytest.mark.asyncio
async def test_a_risky_refiling_marks_the_open_question(
        chat, monkeypatch, source, sid, shown_first):
    c = chat(_item("a", "Go ahead?", source=source, sid=sid))
    if shown_first:
        await c.listed()
    saved, pushed = _refile(c, monkeypatch, "go ahead", lane="Risky")
    assert c.open_ids() == ["a"] and saved and pushed
    assert c.d._chief_state()["open_asks"][0]["lane"] == "risky"
    if not shown_first:
        assert "RISKY" in await c.listed()
    c.says("1A")
    got = await c.call("answer")
    assert c.open_ids() == ["a"] and c.reply.await_count == 0, got


@pytest.mark.asyncio
async def test_an_ordinary_refiling_changes_nothing(chat, monkeypatch):
    c = chat(_item("a", "Go ahead?"))
    saved, pushed = _refile(c, monkeypatch, "Go ahead?", lane="blocking")
    assert c.d._chief_state()["open_asks"][0]["lane"] == "blocking"
    assert not saved and not pushed


@pytest.mark.asyncio
async def test_a_card_title_does_not_switch_off_the_risky_reading(chat):
    c = chat(_item("r", 'Run "drop table users" now?'))
    c.d._board_state = {"cards": [{"id": "c1", "title": "drop table users"}]}
    assert "drop table users" in c.d._board_titles()
    text = await c.listed()
    assert "RISKY" in text
    c.says("1A")
    _left(c, await c.call("answer"))
    ok, why = await c.d.chief_queue_answer(ask_id="r", option=1,
                                           surface="chat")
    assert (ok, why) == (False, chief.CHAT_RISKY_REFUSAL)


# --- a risky mark is never lost while the question is open ---------------------

_WORDS = f"Report.\n\n{chief.ASK_MARKER} Go ahead?\n1. Yes\n2. No"


def _lead_asks(c, words=_WORDS):
    c.d._chief_ask_open(c.d._chief_state(), "l1", "mission", "main", words,
                        time.time())


def _card_board(c, **over):
    card = {"id": "k1", "title": "T", "column_name": "in_progress",
            "decision_question": "Go ahead?", **over}
    c.d._board_state = {"cards": [card]}


def _sweep(c):
    c.d._queue_cards_sweep(c.d._chief_state(), time.time())


def _lanes(c):
    return [a["lane"] for a in c.d._chief_state()["open_asks"]]


async def _refused(c, monkeypatch):
    """Every open copy is listed RISKY and none is answered from the chat."""
    card = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(c.d, "answer_card_decision", card)
    text = await c.listed()
    count = len(c.open_ids())
    assert count and text.count("RISKY") == count, text
    c.says(" ".join(f"{n}: yes" for n in range(1, count + 1)))
    got = await c.call("answer")
    assert len(c.open_ids()) == count, got
    assert c.reply.await_count == 0 and card.await_count == 0


@pytest.mark.asyncio
async def test_a_marked_card_stays_risky_over_a_restart(chat, monkeypatch):
    c = chat()
    _card_board(c)
    _sweep(c)
    _refile(c, monkeypatch, "Go ahead?")
    path = paths.CHIEF_QUEUE_PATH
    await asyncio.gather(*c.d.__dict__.get("_chief_saves", ()))
    marks = chief.load_risky_marks(path)
    assert "card:k1" in marks
    state = c.d._chief_state()
    state["open_asks"], state["risky_marks"] = chief.load_queue(path), marks
    _card_board(c)
    _sweep(c)
    await _refused(c, monkeypatch)


@pytest.mark.asyncio
async def test_a_marked_card_stays_risky_after_a_lead_lets_go(
        chat, monkeypatch):
    c = chat()
    _card_board(c)
    _sweep(c)
    _refile(c, monkeypatch, "Go ahead?")
    state = c.d._chief_state()
    state.setdefault("coordinating", {})["k1"] = {}
    # A routine question is its Lead's for the Lead's clock.
    monkeypatch.setattr(c.d, "_lead_decision_reason", lambda card: "")
    _sweep(c)
    assert c.open_ids() == []
    state["coordinating"].clear()
    _sweep(c)
    assert _lanes(c) == ["risky"]
    await _refused(c, monkeypatch)


@pytest.mark.asyncio
async def test_a_card_copy_of_the_chiefs_risky_question_is_risky(chat,
                                                                 monkeypatch):
    c = chat()
    assert c.d.chief_queue_file("bob", "Go ahead?", ["Yes", "No"],
                                lane="risky")[0]
    _card_board(c)
    _sweep(c)
    await _refused(c, monkeypatch)


@pytest.mark.asyncio
async def test_a_lead_rewording_the_options_leaves_no_answerable_copy(
        chat, monkeypatch):
    c = chat()
    _lead_asks(c)
    _refile(c, monkeypatch, "Go ahead?")
    _lead_asks(c, _WORDS.replace("1. Yes", "1. Yes please"))
    assert _lanes(c) == ["risky", "risky"]
    await _refused(c, monkeypatch)


@pytest.mark.asyncio
async def test_an_identical_reask_keeps_the_mark(chat, monkeypatch):
    c = chat()
    _lead_asks(c)
    _refile(c, monkeypatch, "Go ahead?")
    _lead_asks(c)
    assert _lanes(c) == ["risky"]
    await _refused(c, monkeypatch)


@pytest.mark.parametrize("gone", [
    {"decision_answer": "yes"}, {"column_name": "done"},
    {"decision_question": ""}])
def test_a_cards_mark_goes_once_it_no_longer_asks(chat, monkeypatch, gone):
    c = chat()
    _card_board(c)
    _sweep(c)
    _refile(c, monkeypatch, "Go ahead?")
    state = c.d._chief_state()
    c.d._board_state = {"available": False, "cards": []}
    _sweep(c)
    assert "card:k1" in state["risky_marks"]
    _card_board(c, **gone)
    _sweep(c)
    assert "card:k1" not in state["risky_marks"]


def test_the_marks_are_capped_and_an_open_one_is_never_evicted():
    marks = [f"q:x:{n}" for n in range(chief.MAX_RISKY_MARKS)]
    item = {"card_id": "k1", "source": "card", "lane": "blocking",
            "question": "Go?"}
    marks.insert(0, "card:k1")
    assert chief.hold_risky([item], marks)
    assert item["lane"] == "risky"
    assert len(marks) == chief.MAX_RISKY_MARKS and marks[-1] == "card:k1"


@pytest.mark.asyncio
async def test_a_refiling_risky_only_by_its_words_leaves_the_lane(
        chat, monkeypatch):
    c = chat(_item("a", 'Run "drop table users" now?'))
    c.d._board_state = {"cards": [{"id": "c1", "title": "drop table users"}]}
    saved, _ = _refile(c, monkeypatch, 'Run "drop table users" now?',
                       lane="blocking")
    assert _lanes(c) == ["blocking"] and not saved


@pytest.mark.parametrize("answer", [
    {"option": 1}, {"text": "go on"}, {"group": "G"}])
@pytest.mark.asyncio
async def test_the_queue_itself_refuses_the_chat_a_risky_item(chat, answer):
    c = chat(_item("r", "Delete it?", lane="risky", group="G"),
             _item("s", "Publish it?", lane="risky", group="G"))
    if "group" not in answer:
        answer = dict(answer, ask_id="r")
    ok, why = await c.d.chief_queue_answer(surface="chat", **answer)
    assert not ok and c.open_ids() == ["r", "s"] and c.reply.await_count == 0


@pytest.mark.asyncio
async def test_the_mac_and_the_phone_still_answer_a_risky_item(chat):
    c = chat(_item("r", "Delete it?", lane="risky"),
             _item("s", "Push it?", lane="risky", sid="bob", source="chief"))
    assert (await c.d.chief_queue_answer(ask_id="r", option=1))[0]
    assert (await c.d.chief_queue_answer(
        ask_id="s", option=1, surface="phone"))[0]


@pytest.mark.asyncio
async def test_the_list_never_invites_a_reply_to_a_risky_one(chat):
    c = chat(_item("r", "Delete it?", lane="risky", at=1.0, options=()),
             _item("s", "Push it?", lane="risky", at=2.0),
             _item("t", "Publish it?", lane="risky", at=3.0))
    text = await c.listed()
    assert text.count("RISKY") == 3
    assert "Several at once" not in text and "1A" not in text
    assert "one press on the Mac or iPhone" in text and "2A or 2B" in text


@pytest.mark.parametrize("number", [1, 2])
def test_the_example_reply_names_no_risky_number(number):
    listed = {n: {"options": [{}, {}], "risky": n == number}
              for n in (1, 2, 3)}
    example = chief_waiting.example(listed)
    assert f"{number}A" not in example and f"{number}B" not in example
    assert f"{number}:" not in example
    assert "3" in example
    asked = chief_reply.read("nonsense", listed).asks
    said = chief_reply.question_for(asked, listed)
    assert f"{number}A" not in said and "Type exactly" not in said


# --- the bot never types into his chat ---------------------------------------


def _door(daemon, monkeypatch):
    d, _store = daemon
    monkeypatch.setattr(devices, "is_bot", lambda device: device == "bot")
    monkeypatch.setattr(d, "_chief_session_ids", lambda: {"chief-sid"})
    monkeypatch.setattr(d, "_mission_extras", lambda: [
        {"id": "c", "chief": True, "handle": "h-chief"}])
    monkeypatch.setattr(d, "_pty_handle_for", lambda sid: {
        "chief-sid": "h-chief", "alias": "h-chief", "other": "h-o"}.get(sid))
    d._board_state = {"cards": [{"id": "c1", "session_id": "chief-sid"}]}
    d._permission_requests = {"p1": {"session_id": "chief-sid"}}
    typed: list = []

    async def reached(*args, **kwargs):
        typed.append(args)
        return 200, "application/json", b"{}"

    api = ApiServer(d, port=0)
    for name in ("_reply", "_terminal_input", "_answer_question",
                 "_answer_questions", "_permission", "_low_priority",
                 "_board_action"):
        monkeypatch.setattr(api, name, reached)
    return api, d, typed


_TYPING = [
    ("reply", {"session_id": "chief-sid", "text": "1A"}),
    ("terminal_input", {"session_id": "chief-sid", "text": "1A"}),
    ("terminal_input", {"session_id": "chief-sid", "bytes": "MUEN"}),
    ("terminal_input", {"session_id": "alias", "text": "1A"}),
    ("answer_question", {"session_id": "chief-sid", "question_id": "q",
                         "option_index": "0"}),
    ("answer_questions", {"session_id": "chief-sid", "question_id": "q",
                          "option_indexes": "0"}),
    ("permission_verdict", {"request_id": "p1", "behavior": "allow"}),
    ("wrap_up", {"session_id": "chief-sid"}),
    ("low_priority", {"session_id": "chief-sid"}),
    ("board_message", {"card_id": "c1", "text": "1A"}),
]


@pytest.mark.parametrize("action,payload", _TYPING)
@pytest.mark.asyncio
async def test_the_bot_cannot_type_into_his_chat(
        daemon, monkeypatch, action, payload):
    api, _d, typed = _door(daemon, monkeypatch)
    status, _type, body = await api._lan_run(action, payload, device_id="bot")
    assert status == 403
    assert json.loads(body)["error"] == BOT_CHIEF_REFUSAL
    assert "Chief Agent" in BOT_CHIEF_REFUSAL
    assert typed == []


@pytest.mark.parametrize("device,sid", [("phone", "chief-sid"), ("bot", "other")])
@pytest.mark.asyncio
async def test_a_phone_and_the_bots_other_sessions_still_type(
        daemon, monkeypatch, device, sid):
    api, _d, typed = _door(daemon, monkeypatch)
    status, *_ = await api._lan_run(
        "reply", {"session_id": sid, "text": "hi"}, device_id=device)
    assert status == 200 and len(typed) == 1


@pytest.mark.parametrize("placed_by", ["state", "roster"])
@pytest.mark.parametrize("action,payload", [
    ("reply", {"session_id": "child", "text": "all recommended"}),
    ("answer_question", {"session_id": "child", "question_id": "q",
                         "option_index": "0"}),
    ("board_message", {"card_id": "c2", "text": "1A"}),
])
@pytest.mark.asyncio
async def test_the_bot_cannot_type_through_a_session_under_his_terminal(
        daemon, monkeypatch, action, payload, placed_by):
    """A session he spawned has no terminal name of its own, but the typing
    verbs place it by its process, which is on his terminal."""
    api, d, typed = _door(daemon, monkeypatch)
    pids = {"child": 4242, "other": 4343}
    if placed_by == "state":
        for sid, pid in pids.items():
            d._session_states[sid] = {"pid": pid, "provider": "claude"}
    else:
        monkeypatch.setattr(d, "_roster_pid", pids.get)
    monkeypatch.setattr(d._pty, "owns",
                        {4242: "h-chief", 4343: "h-o"}.get)
    d._board_state["cards"] += [{"id": "c2", "session_id": "child"},
                                {"id": "c3", "session_id": "other"}]
    status, _type, body = await api._lan_run(action, payload, device_id="bot")
    assert status == 403 and typed == []
    assert json.loads(body)["error"] == BOT_CHIEF_REFUSAL
    aside = {**payload, **({"card_id": "c3"} if "card_id" in payload
                           else {"session_id": "other"})}
    status, *_ = await api._lan_run(action, aside, device_id="bot")
    assert status == 200 and len(typed) == 1


def test_the_bots_stream_keys_never_reach_his_terminal(daemon, monkeypatch):
    api, d, _typed = _door(daemon, monkeypatch)
    wrote: list = []
    monkeypatch.setattr(d, "terminal_stream_input",
                        lambda handle, blob: wrote.append(handle) or (True, ""))
    monkeypatch.setattr(api, "_bot_refusal", lambda device, side: "")
    # Neither id is in a ledger here; the pairing check is not under test.
    monkeypatch.setattr(devices, "is_paired", lambda device_id: True)
    assert api._lan_stream_input("bot", "h-chief")(b"1A\r") == (
        False, BOT_CHIEF_REFUSAL)
    assert wrote == []
    assert api._lan_stream_input("bot", "h-o")(b"x")[0]
    assert api._lan_stream_input("phone", "h-chief")(b"x")[0]
    assert wrote == ["h-o", "h-chief"]


# --- the number --------------------------------------------------------------


def test_the_number_names_the_kinds():
    assert chief.waiting_line([]) == "No decisions wait for you."
    assert chief.waiting_line([{}]) == (
        "1 decision waits for you: 1 question. Type /waiting to answer.")
    assert chief.waiting_line(
        [{"ready": "merge"}, {"ready": "design"}, {"ready": "merge"}]) == (
        "3 decisions wait for you: 2 merges, 1 design. "
        "Type /waiting to answer.")
    assert chief.waiting_line([{"ready": "plan"}, {}, {}]) == (
        "3 decisions wait for you: 1 plan, 2 questions. "
        "Type /waiting to answer.")
    # What is open on screen is said beside it, and alone.
    assert chief.waiting_line([], 1) == (
        "1 permission prompt waits for you: answer it on the Mac or phone.")
    assert chief.waiting_line([], 2, 1) == (
        "2 permission prompts and 1 question on screen wait for you: "
        "answer them on the Mac or phone.")
    assert chief.waiting_line([{}], 0, 1) == (
        "1 decision waits for you: 1 question. Type /waiting to answer. "
        "Also 1 question on screen: answer it on the Mac or phone.")


def test_open_asks_counts_what_only_the_person_can_answer(daemon, monkeypatch):
    d, _store = daemon
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    monkeypatch.setattr(d, "_permission_snapshot", lambda: [
        {"session_id": "p1", "request_id": "r1"},
        {"session_id": "lead", "request_id": "r2"}])
    d._agents_snapshot_cache = {"waiting": [
        {"session_id": sid, "waiting_reason": why, **more}
        for sid, why, more in (
            ("p1", "question", {}),            # its prompt is counted already
            ("q1", "question", {}),
            ("q2", "question", {"with_who": "Lead Agents"}),
            ("bob", "question", {}),
            ("t1", "turn", {}))]}
    assert d.open_asks_for_person() == (2, 1, 0)


def test_quoted_title_never_leaves_a_chat_question_called_on_screen(
        daemon, monkeypatch):
    d, _store = daemon
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    monkeypatch.setattr(d, "_permission_snapshot", lambda: [])
    d._agents_snapshot_cache = {"waiting": [
        {"session_id": sid, "waiting_reason": "question", **more}
        for sid, more in (
            ("dialog", {"question": {"text": "Which?"}, "_staff_asks": True}),
            ("textless", {"state": "waiting"}),
            ("chat", {"state": "idle", "_staff_asks": True}))]}
    assert d.open_asks_for_person() == (0, 2, 1)
    assert chief.waiting_line([], *d.open_asks_for_person()) == (
        "2 questions on screen wait for you: answer them on the Mac or phone. "
        "1 question asked in a chat waits for you: answer it there.")
    assert chief.waiting_line([], 0, 0, 1) == (
        "1 question asked in a chat waits for you: answer it there.")


ASKED_CHIEF = "Done. Shall I also rename it, or leave it to you?"


def _staff_tab(d, monkeypatch, *, chief="bob", midturn=False, typed=0.0,
               state="idle"):
    """A staff tab the Chief Agent's line was typed into `typed` seconds ago
    (`None`: it never reached a terminal)."""
    from dark_army_daemon import input_draft, origin

    monkeypatch.setattr(d, "_chief_session_id", lambda: chief)
    d._active_notifications.pop("dl", None)
    d._prompt_submits.pop("dl", None)
    d.__dict__.get("_hand_typed", {}).pop("dl", None)
    d._session_states["dl"] = {
        "state": state, "last_event": time.time(), "prompted": True,
        "subagents": set(), "origin": origin.stamp("mission")}
    record = {"target": "support", "at": time.time(), "seen_working": True,
              "before": "", "submits": 0, "typed": "t1"}
    if midturn:
        record["midturn"] = True
    d._chief_state()["delegations"]["dl"] = record
    if typed is None:
        return
    d.__dict__.setdefault("_typed_delegate", {})["dl"] = {
        "token": "t1", "kind": "handoff", "route": "",
        "text": input_draft.fold("go")}
    d._line_stamp(SimpleNamespace(composed=True, words="go", handle="h",
                                  at=0.0), "dl")
    token, at = d._hand_typed["dl"]
    d._hand_typed["dl"] = (token, at - typed)


async def _prompted(d):
    await d._handle_message({
        "event": "dismiss", "hook": "UserPromptSubmit", "session_id": "dl"})


async def _ends_asking(d):
    await d._route_lifecycle({
        "event": "add", "hook": "Stop", "session_id": "dl",
        "message": "Waiting for input", "asks_person": True,
        "asks_outright": True})


def _waits(d):
    d._session_states["dl"]["last_event_monotonic"] -= 10
    return d._reconciled_categories()["dl"] == "waiting"


@pytest.mark.asyncio
async def test_asked_chief_keeps_the_row_quiet_and_the_report_reaches_him(
        daemon, monkeypatch):
    d, _store = daemon
    _staff_tab(d, monkeypatch)
    await _prompted(d)
    await _ends_asking(d)
    assert not _waits(d)
    d._agents_snapshot_cache = {"sleeping": [
        {"session_id": "dl", "last_text": ASKED_CHIEF}]}
    assert ASKED_CHIEF in " ".join(
        d._chief_answers(d._chief_state(), time.time()))
    # The record is gone; the stamp read before it went still holds, and so
    # does a later check-in that no prompt started.
    assert not _waits(d)
    await _ends_asking(d)
    assert not _waits(d)


@pytest.mark.asyncio
@pytest.mark.parametrize("wait", ["turn", "permission", "question"])
async def test_asked_chief_never_hides_a_wait_for_the_person(
        daemon, monkeypatch, wait):
    d, _store = daemon
    # A turn's ask calls whenever it is not provably his; a prompt on screen
    # calls even when it is.
    tabs = ((
        ("typed since", {}), ("no chief", {"chief": ""}),
        ("his line was queued into the running turn", {"midturn": True}),
        ("typed into a running turn", {"state": "working"}),
        ("his line never reached the terminal", {"typed": None}),
        ("his line never submitted a prompt", {"typed": 600.0}))
        if wait == "turn" else (("on screen", {}),))
    hidden = []
    for how, tab in tabs:
        _staff_tab(d, monkeypatch, **tab)
        await _prompted(d)
        if how == "typed since":
            await _prompted(d)
        if wait == "turn":
            await _ends_asking(d)
        else:
            await d._route_lifecycle({
                "event": "permission" if wait == "permission" else "tool_use",
                "hook": "PreToolUse", "session_id": "dl",
                "tool_name": ("Bash" if wait == "permission"
                              else "AskUserQuestion")})
        if not _waits(d):
            hidden.append(how)
    assert hidden == []
    if wait != "turn":
        return
    # The person writes from the app: a channel push, which no prompt hook
    # reports. It ends the stamp already set and any later proof.
    monkeypatch.setattr(d, "_channel_for_session", lambda sid: {"port": 1})

    async def sent(port, payload):
        return True

    monkeypatch.setattr(d, "_send_to_channel", sent)
    d.typed_reply_enabled = False
    _staff_tab(d, monkeypatch)
    await _prompted(d)
    await _ends_asking(d)
    assert not _waits(d)
    assert (await d.reply_to_session("dl", "Which one did you mean?"))[0]
    assert _waits(d)
    await _ends_asking(d)
    assert _waits(d)


def test_a_staff_tab_calls_only_on_a_real_ask(daemon, monkeypatch):
    d, _store = daemon
    monkeypatch.setattr(d, "_is_staff", lambda sid, msg=None: True)
    parked = {"state": "working", "turn_parked_at": 1.0}
    assert d._staff_asks("dl", {"state": "idle", "turn_asked": True})
    assert d._staff_asks("dl", {**parked, "turn_closing": "ask"})
    for quiet in ({"state": "idle", "turn_closing": "ask"},
                  {**parked, "turn_asked": True},
                  {**parked, "turn_asked": True, "turn_closing": "clear"}):
        assert not d._staff_asks("dl", quiet), quiet


@pytest.mark.asyncio
async def test_a_question_already_open_is_not_filed_twice(daemon, monkeypatch):
    d, _store = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "sleeping"})
    ok, first = d.chief_queue_file("bob", "Which folder?", ["Docs"])
    assert ok, first
    ok, why = d.chief_queue_file("bob", "  which folder ", ["Tests"])
    assert not ok and "already" in why
    assert len(d.chief_queue_awake()) == 1
    ok, _ = d.chief_queue_file("bob", "Which colour?", ["Red"])
    assert ok


@pytest.mark.asyncio
async def test_a_refused_second_filing_does_not_use_up_its_ready_key(
        daemon, monkeypatch):
    d, _store = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "sleeping"})
    d.chief_queue_file("bob", "Look at this?", ["Yes"])
    ok, _ = d.chief_queue_file("bob", "Look at this?", ["Yes"],
                               ready="design", link="https://example.com/d")
    assert not ok
    assert d._chief_state().get("ready_asked") in ([], None)


# --- the tool, the skill, the brief ------------------------------------------


def test_the_tool_has_one_field_and_is_the_chiefs_on_claude_only():
    assert list(channel_server.WAITING_TOOL["inputSchema"]["properties"]) == [
        "action"]
    claude = [t["name"] for t in channel_server.tools_for_host(
        channel_server.HOST_CLAUDE)]
    assert claude[-2:] == ["dark_army_waiting", "dark_army_scout"]
    assert "dark_army_waiting" not in [
        t["name"] for t in channel_server.tools_for_host(
            channel_server.HOST_CODEX)]


def test_the_channel_sends_only_the_action_and_never_says_nothing_was_sent():
    sent: list = []
    server = channel_server.ChannelServer.__new__(channel_server.ChannelServer)
    server.port, server.secret = 1234, "s"
    server.call_daemon = lambda msg, timeout=0.0: (
        sent.append((msg, timeout)) or {"ok": True, "detail": "THE LIST"})
    got = server._call_waiting({"action": "show", "answer": "1A"})
    assert got["content"][0]["text"] == "THE LIST" and not got["isError"]
    msg, timeout = sent[0]
    assert set(msg) == {"type", "port", "secret", "pid", "action"}
    assert timeout == server.CANCEL_CALL_TIMEOUT
    assert server._call_waiting({"action": "1A"})["isError"]
    server.call_daemon = lambda msg, timeout=0.0: None
    lost = server._call_waiting({"action": "answer"})
    text = lost["content"][0]["text"].lower()
    assert lost["isError"] and "/waiting" in text and "nothing was" not in text


def test_the_skill_is_typed_by_the_person_and_prints_word_for_word():
    text = (REPO / ".claude/skills/waiting/SKILL.md").read_text()
    assert text.count("disable-model-invocation: true") == 1
    assert "dark_army_waiting" in text and "exactly" in text


def test_the_brief_says_how_and_never_to_count_himself():
    brief = " ".join(
        (REPO / "docs/chief-agent-brief.md").read_text().split())
    assert "/waiting" in brief and "dark_army_waiting" in brief
    assert "never state a number" in brief.lower()
    assert "never name a code yourself" in brief.lower()


# --- a test limit, answered in the chat --------------------------------------


async def _limit_chat(chat, monkeypatch, tmp_path):
    """Two limit questions, and the person's own door into the chat: the real
    `terminal_input` and its steering lane, the typing alone stubbed."""
    monkeypatch.setattr(paths, "TEST_LIMITS_PATH", tmp_path / "limits.json")
    c = chat()
    for name, stub in (("_pty_handle_for", lambda sid: "h-bob"),
                       ("_pty_exited", lambda handle: False)):
        monkeypatch.setattr(c.d, name, stub)
    c.typed = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(c.d, "_terminal_line_now", c.typed)

    async def cards(*_args, **_kw):
        return [{"id": f"c{n}", "worktree_branch": f"card/{n}",
                 "title": f"Card {n}"} for n in (1, 2)]

    with monkeypatch.context() as m:
        m.setattr(c.d, "_board_call", cards)
        for n in (1, 2):
            c.says(f"Raise the test limit for card {n}.")
            ok, detail = await c.d._limits_file(
                "bob", f"host +3 tests +0.42 s on card/{n} as {'a' * 64} "
                       "because it guards the merge",
                f"Raise the test limit for card {n}")
            assert ok, detail
    return c


async def _sends(c, text, *, door=True, bot=False, record=True):
    mark = steering.from_door() if door else contextlib.nullcontext()
    with steering.calling(steering.Caller("mac", "", bot=bot)), mark:
        await c.d.terminal_input("bob", text)
    if record:
        c.says(text)


def _stages(c):
    return [r["stage"] for r in c.d._limits()]


@pytest.mark.asyncio
async def test_a_persons_own_line_raises_one_limit_once(chat, monkeypatch,
                                                        tmp_path):
    c = await _limit_chat(chat, monkeypatch, tmp_path)
    text = await c.listed()
    assert "Say your choice in your own words, or 1A or 1B." in text
    assert "or 2A or 2B." in text
    assert "Several at once" not in text
    route = c.d._queue_route
    monkeypatch.setattr(c.d, "_queue_route",
                        AsyncMock(return_value=(False, "gone")))
    await _sends(c, "2a")
    assert "not delivered" in (await c.call("answer"))["detail"]
    monkeypatch.setattr(c.d, "_queue_route", route)
    c.says("2a")                       # copied in: that send is spent
    assert "One press" in (await c.call("answer"))["detail"]
    assert _stages(c) == ["asking", "asking"]
    await _sends(c, "2a")
    got = await c.call("answer")
    assert "Yes, raise it" in got["detail"], got
    assert _stages(c) == ["asking", "allowed"]
    c.says("2a")
    await c.call("answer")
    await _sends(c, "1B")
    assert "keep the limit" in (await c.call("answer"))["detail"]
    assert _stages(c) == ["refused", "allowed"] and c.open_ids() == []
    assert [p["outcome"] for n, p in c.events
            if n == "limit_chat_reply_read"] == [
                "counted", "no_door", "counted", "counted"]


@pytest.mark.asyncio
async def test_a_line_that_is_not_the_persons_own_raises_no_limit(
        chat, monkeypatch, tmp_path):
    c = await _limit_chat(chat, monkeypatch, tmp_path)
    ids = c.open_ids()

    async def asked(why):
        got = await c.call("answer")
        if why:
            assert why in got["detail"], got
        assert _stages(c) == ["asking", "asking"], got
        assert c.open_ids() == ids
        c.d.__dict__.pop("_chief_waiting_list")

    async def shown():
        await c.listed()

    await _sends(c, "1A", record=False)          # sent before the list
    await shown()
    c.says("1A")
    await asked("One press")
    for how in ({"door": False}, {"bot": True}):  # Dark Army's own, the bot
        await shown()
        await _sends(c, "1A", **how)
        await asked("One press")
    await shown()                 # sent again (only a reply offers that)
    replied = AsyncMock(return_value=(False, "no"))
    monkeypatch.setattr(c.d, "_reply_to_session_now", replied)
    with steering.from_door():
        await c.d._steer("reply", "bob", {"text": "1A"})
    replied.return_value = (True, "")
    held = c.d._steer_undelivered["bob"][-1]
    assert (await c.d.resend_waiting_message("bob", held.handle))[0]
    c.says("1A")
    await asked("One press")
    await shown()                                 # a later "wait"
    await _sends(c, "1A")
    await _sends(c, "wait", record=False)
    await asked("One press")
    for line in ("all recommended", "both yes"):
        await shown()
        await _sends(c, line)
        await asked("One press")
    await shown()                                 # only in the transcript
    c.says("1A")
    await asked("One press")
    await shown()                 # a button since gone from the row
    c.chief_writes("Pick.\n<!-- bob-actions: 2a | Hold -->")
    await _sends(c, "2A")
    await asked("One press")
    await shown()                                 # a button an agent named
    c.d._agents_snapshot_cache = {"sleeping": [
        {"session_id": "bob", "reply_options": ["1A", "Hold"]}]}
    await _sends(c, "1A")
    await asked("One press")
    for made_up in (SimpleNamespace(counts=True, ask_id=ids[0]),
                    chief_waiting.Heard("h", "bob", time.time(), "d")):
        ok, detail = await c.d.chief_queue_answer(
            ids[0], option=1, surface="chat", heard=made_up)
        assert (ok, detail) == (False, chief.CHAT_RISKY_REFUSAL)
    assert _stages(c) == ["asking", "asking"] and c.open_ids() == ids
    c.d._agents_snapshot_cache = {}
    drawn = await c.call("show")  # sent before the list was on screen
    typed_at = c._stamp(0.0)
    await _sends(c, "1A", record=False)
    c.chief_writes(drawn["detail"])
    c._write({"type": "attachment", "uuid": "mid", "timestamp": c._stamp(),
              "attachment": {"type": "queued_command", "timestamp": typed_at,
                             "commandMode": "prompt",
                             "origin": {"kind": "human"}, "prompt": "1A"}})
    assert "One press" in (await c.call("answer"))["detail"]
    c.says("1A")                  # then only copied into the transcript
    assert "One press" in (await c.call("answer"))["detail"]
    assert _stages(c) == ["asking", "asking"]
    await _sends(c, "1A")         # typed after it was printed
    await c.call("answer")
    assert _stages(c) == ["allowed", "asking"]


# --- a number that lasts -----------------------------------------------------


def _numbered(text):
    """`{question: number}` of the questions a list printed."""
    return {q: int(n) for n, q in re.findall(
        r"^\*\*(?:RISKY \u00b7 )?(\d+)\.\*\* (.*)$", text, re.M)}


async def _again(c, saying="/waiting"):
    c.says(saying)
    return _numbered(await c.listed())


@pytest.mark.asyncio
async def test_a_lasting_number_stays_with_its_question_and_is_not_given_again(
        chat, monkeypatch):
    c = chat(_item("a", "First?"), _item("b", "Second?"),
             _item("c", "Third?"))
    assert _numbered(await c.listed()) == {
        "First?": 1, "Second?": 2, "Third?": 3}
    c.says("1A")
    await c.call("answer")
    c.d._chief_state()["open_asks"].append(_item("d", "Fourth?"))
    kept = {"Second?": 2, "Third?": 3, "Fourth?": 4}
    assert await _again(c) == kept
    await c.d._chief_saves_done()               # a restart reads the file
    c.d.__dict__.pop("_waiting_numbers_rec")
    c.d.__dict__.pop("_chief_waiting_list")
    assert await _again(c) == kept
    c.says("1A")
    got = await c.call("answer")
    assert "1 is not on the last list" in got["detail"]
    assert c.open_ids() == ["b", "c", "d"]
    # A card asking the same words again after its answer is a new question.
    monkeypatch.setattr(c.d, "answer_card_decision",
                        AsyncMock(return_value=(True, "")))
    _card_board(c)
    _sweep(c)
    assert (await _again(c))["Go ahead?"] == 5
    c.says("5: yes")
    await c.call("answer")
    _card_board(c, decision_answer="yes")
    _sweep(c)
    _card_board(c)
    _sweep(c)
    assert (await _again(c))["Go ahead?"] == 6
    # Held by its Lead for a pass, or a board that could not be read.
    monkeypatch.setattr(c.d, "_lead_decision_reason", lambda card: "")
    c.d._chief_state().setdefault("coordinating", {})["k1"] = {}
    _sweep(c)
    assert "Go ahead?" not in await _again(c)
    c.d._chief_state()["coordinating"].clear()
    _sweep(c)
    assert (await _again(c))["Go ahead?"] == 6
    c.d._board_state = {"available": False, "cards": []}
    _sweep(c)
    _card_board(c)
    _sweep(c)
    assert (await _again(c))["Go ahead?"] == 6


def test_a_new_month_counts_from_one_and_skips_a_number_still_open():
    rec = waiting_numbers.clean(None)
    dec, jan = "2026-12", "2027-01"
    assert waiting_numbers.give(rec, ["a", "b"], dec) == {"a": 1, "b": 2}
    waiting_numbers.drop(rec, "a", dec)
    assert waiting_numbers.give(rec, ["c"], dec) == {"c": 3}
    assert waiting_numbers.give(rec, ["d", "b", "e"], jan) == {
        "d": 1, "b": 2, "e": 4}
    waiting_numbers.drop(rec, "b", jan)             # skipped all month
    assert waiting_numbers.give(rec, ["f"], jan) == {"f": 5}
    waiting_numbers.keep(rec, ["f"], jan)
    assert waiting_numbers.give(rec, ["g", "f"], dec) == {"g": 6, "f": 5}
    assert rec["month"] == jan
    assert waiting_numbers.month_of(
        datetime(2027, 1, 1, 0, 30).timestamp()) == jan
    assert waiting_numbers.clean(
        {"month": 7, "last": "x", "skip": "no",
         "open": {"a": 0, "b": 12, "c": True, "d": 10000}}) == {
             "v": 1, "month": "", "last": 0, "skip": [], "open": {"b": 12}}
    assert waiting_numbers.clean([1])["open"] == {}
    twice = waiting_numbers.clean({"month": "zzzz", "open": {"a": 3, "b": 3}})
    assert twice["open"] == {"a": 3} and twice["month"] == ""
    assert waiting_numbers.clean({"month": jan})["month"] == jan


# --- a risky code ------------------------------------------------------------


def _person_door(c, monkeypatch):
    """The person's own door into the chat, the typing alone stubbed."""
    for name, stub in (("_pty_handle_for", lambda sid: "h-bob"),
                       ("_pty_exited", lambda handle: False),
                       ("_delivery_typing_refusal", lambda handle, text: "")):
        monkeypatch.setattr(c.d, name, stub, raising=False)
    monkeypatch.setattr(c.d, "_terminal_line_now",
                        AsyncMock(return_value=(True, "")))


def _risky_events(c):
    return [p["outcome"] for n, p in c.events if n == "risky_chat_reply_read"]


@pytest.mark.asyncio
async def test_a_risky_code_sent_alone_answers_that_question_once(
        chat, monkeypatch):
    c = chat(_item("a", "Delete the folder?", options=("Delete it", "Keep it"),
                   lane="risky", at=1.0),
             _item("k", "Publish the page?", lane="risky", source="card",
                   sid="", card_id="c9", who="Card: Alpha", at=2.0),
             _item("m", "Colour?", source="chief", sid="bob", at=3.0,
                   lane="risky", options=("Red", "Blue"),
                   questions=_two_parts("Delete the old one?")))
    _person_door(c, monkeypatch)
    card = AsyncMock(return_value=(False, "that card is busy"))
    monkeypatch.setattr(c.d, "answer_card_decision", card)
    text = await c.listed()
    assert ("**RISKY \u00b7 1.** Delete the folder?\nSay your choice in your "
            "own words, or 1A or 1B.") in text
    assert "- **1A** Delete it (recommended)" in text
    await _sends(c, "2a")                           # refused by the card
    got = await c.call("answer")
    assert "still in your queue" in got["detail"], got
    c.chief_writes(got["detail"])
    card.return_value = (True, "")
    c.says("2a")                                    # that send is spent
    got = await c.call("answer")
    assert "One press" in got["detail"], got
    c.chief_writes(got["detail"])
    await _sends(c, "2A")
    await c.call("answer")
    assert card.await_args.args[:2] == ("c9", "Ship it")
    await _sends(c, "1a")
    got = await c.call("answer")
    assert "Delete it" in got["detail"] and c.open_ids() == ["m"], got
    assert "Delete it" in c.reply.await_args.args[1]
    c.says("1a")                                    # copied in
    await c.call("answer")
    assert c.reply.await_count == 1
    await _sends(c, "3AB")
    got = await c.call("answer")
    assert c.open_ids() == [], got
    said = c.reply.await_args.args[1]
    assert "Colour: Red" in said and "Then: No" in said
    assert _risky_events(c) == [
        "counted", "no_door", "counted", "counted", "counted"]


@pytest.mark.asyncio
async def test_a_risky_code_nobody_but_the_person_can_send(chat, monkeypatch):
    c = chat(_item("r", "Delete it?", lane="risky", at=1.0),
             _item("s", "Push it?", lane="risky", at=2.0))
    _person_door(c, monkeypatch)

    async def shown():
        await c.listed()

    async def held(why):
        got = await c.call("answer")
        assert why in got["detail"], got
        assert c.open_ids() == ["r", "s"] and c.reply.await_count == 0, got
        c.d.__dict__.pop("_chief_waiting_list")

    await _sends(c, "1A", record=False)             # before the list
    await shown()
    c.says("1A")
    await held("One press")
    await shown()                                   # only in the transcript
    c.says("1A")
    await held("One press")
    for how in ({"door": False}, {"bot": True}):    # Dark Army's own, the bot
        await shown()
        await _sends(c, "1A", **how)
        await held("One press")
    await shown()                                   # sent again
    replied = AsyncMock(return_value=(False, "no"))
    monkeypatch.setattr(c.d, "_reply_to_session_now", replied)
    with steering.from_door():
        await c.d._steer("reply", "bob", {"text": "1A"})
    replied.return_value = (True, "")
    unsent = c.d._steer_undelivered["bob"][-1]
    assert (await c.d.resend_waiting_message("bob", unsent.handle))[0]
    c.says("1A")
    await held("One press")
    await shown()                                   # a later "wait"
    await _sends(c, "1A")
    await _sends(c, "wait", record=False)
    await held("One press")
    for line, why in (("both recommended", "One press"),
                      ("1A but later", "Question 1"),
                      ("1: yes", "One press"), ("a", "Is that for"),
                      ("all recommended", "One press")):
        await shown()
        await _sends(c, line)
        await held(why)
    await shown()                                   # a button he offered
    c.chief_writes("Pick.\n<!-- bob-actions: 1a | Hold -->")
    await _sends(c, "1A")
    await held("One press")
    await shown()                                   # a code of his own
    c.chief_writes("I would type **1A** here.")
    await _sends(c, "1B")           # "1a" was offered above, "1b" never was
    await held("One press")
    await shown()                       # the record changed after the send
    await _sends(c, "1B")
    await c.d._chief_waiting_newest("bob").stood
    c.path.write_text("or 2A or 2C.".join(
        c.path.read_text().rsplit("or 2A or 2B.", 1)))
    await held("One press")

    async def made_up(heard):
        return await c.d.chief_queue_answer(
            "r", option=1, surface="chat", heard=heard)

    # Ordinary words, hashes and versions are no code of his; a code is.
    assert not chief_waiting.named_code(
        1, "there is 1 a day\ncommit 1add\nin 2.1a\nv0.1b\n1 bad", [])
    assert not chief_waiting.named_code(2, "at bbc2c99c", [])
    assert all(chief_waiting.named_code(47, f"type {code}.", []) for code in (
        "47A", "47a", "47-A", "47 A", "47:A", "47: A", "47\u2014A",
        "47\u2011A", "this.47A", "|reply|47A|", "47A|keep", "it<br>47A",
        "Reply**47A**", "47 (A)", "47.A", "\uff14\uff17\uff21", "4\u200b7A"))
    assert all(chief_waiting.named_code(49, code, [], 2)
               for code in ("49 AA", "49 AB", "49: AB"))
    assert not chief_waiting.named_code(
        47, "v2.47a\ncommit 47add\nbbc47c99\n47 a day\n47 bad", [])
    refused = (False, chief.CHAT_RISKY_REFUSAL)
    assert await made_up(SimpleNamespace(counts=True, ask_id="r")) == refused
    assert await made_up(
        chief_waiting.Heard("h", "bob", time.time(), "d")) == refused
    assert c.open_ids() == ["r", "s"] and c.reply.await_count == 0


@pytest.mark.asyncio
async def test_a_question_the_person_could_not_read_as_drawn_is_not_answered(
        chat, monkeypatch, tmp_path):
    def reworded(old, new):
        return lambda text: text.replace(old, new)

    misprints = [
        lambda t: "<!--\n" + t + "\n-->",            # hidden
        lambda t: "Hello.\n<!--\n" + t,              # hidden to the end
        reworded(" waits for", " waits <!-- x --> for"),  # beside a comment
        reworded(" asks \u00b7 ", " asks \u00b7 not "),  # another reason
        reworded(" waits for this", " waits"),        # what it holds up
        lambda t: re.sub(r"(?m)^(.* asks \u00b7 .*)$", r"``` `\1\n```", t)]
    linked = [reworded("example.com", "example.org")]
    alone = [lambda t: "It only tidies up.\n" + t,   # a line of his own
             reworded("\n- **1B", "\nIt only tidies up.\n- **1B"),
             lambda t: "<!-->\nIt only tidies up.\n<!-- -->\n" + t,
             lambda t: "```\n<!--\nIt only tidies up.\n-->\n```\n" + t,
             lambda t: t + "\n<!-->It only tidies up.<!-- -->",
             lambda t: re.sub(r"(?m)^- (\*\*1B.*)$", r"- ~~\1~~", t)]

    async def check(c, changes):
        ids = c.open_ids()
        for change in changes:
            c.says("/waiting")
            drawn = (await c.call("show"))["detail"]
            assert change(drawn) != drawn
            c.chief_writes(change(drawn))
            await _sends(c, "1A")
            got = await c.call("answer")
            assert c.open_ids() == ids, got
            assert "One press" in got["detail"], got
        # As drawn, with a marker of his own after it, it counts; a list he
        # misprinted since the filing would name its codes.
        c.d._chief_state()["open_asks"][0]["at"] = time.time()
        c.says("/waiting")
        c.chief_writes((await c.call("show"))["detail"]
                       + "\n<!-- bob-tldr: pick one -->")
        await _sends(c, "1A")
        got = await c.call("answer")
        assert c.open_ids() == ids[1:], got

    for lane, changes in (("blocking", misprints + linked),
                          ("risky", misprints + linked + alone)):
        c = chat(_item("r", "Clear it?", lane=lane, source="chief", sid="bob",
                       link="https://example.com/x"))
        _person_door(c, monkeypatch)
        c.d.__dict__["_waiting_numbers_rec"] = waiting_numbers.clean(None)
        await check(c, changes)
        c.d.__dict__.pop("_chief_waiting_list")
    c = await _limit_chat(chat, monkeypatch, tmp_path)
    c.d.__dict__["_waiting_numbers_rec"] = waiting_numbers.clean(None)
    await check(c, misprints + alone)


@pytest.mark.asyncio
async def test_a_code_suggested_since_the_question_was_filed_does_not_count(
        chat, monkeypatch):
    c = chat(_item("r", "Delete it?", lane="risky", at=time.time() - 60),
             _item("s", "Push it?", lane="risky", at=time.time() - 60))
    _person_door(c, monkeypatch)
    old = datetime.fromtimestamp(time.time() - 3600, timezone.utc).isoformat()
    c._write({"type": "assistant", "uuid": "old", "timestamp": old,
              "message": {"role": "assistant", "content": [
                  {"type": "text", "text": "Type 2A."}]}})  # before it was filed
    c.chief_writes("When the list comes, type 1A.")
    c.says("/waiting")
    await c.listed()
    c.says("nonsense")
    c.chief_writes((await c.call("answer"))["detail"])  # Dark Army's own codes
    c.says("/waiting")
    await c.listed()                                # a newer list
    await _sends(c, "1A")
    got = await c.call("answer")
    assert _risky_events(c)[-1] == "named", got
    assert "Mac or iPhone" in got["detail"] and c.open_ids() == ["r", "s"]
    c.chief_writes(got["detail"])
    await _sends(c, "2A")           # Dark Army's own earlier texts are no hint
    got = await c.call("answer")
    assert c.open_ids() == ["r"], got
    # A question he files can name another one's code too.
    c.d._chief_state()["open_asks"][:] = [
        _item("t", "Drop it?", lane="risky", at=time.time()),
        _item("u", "Ready? Then type 3A.")]
    waiting_numbers.give(c.d._waiting_numbers(), ["t"],
                         waiting_numbers.month_of(time.time()))
    assert (await _again(c))["Drop it?"] == 3
    await _sends(c, "3A")
    got = await c.call("answer")
    assert _risky_events(c)[-1] == "named", got
    assert c.open_ids() == ["t", "u"]
    # Also once that question is gone; and an option line he quotes is his.
    c.d._chief_state()["open_asks"][1:] = [
        _item("v", "Wipe it?", lane="risky", at=time.time())]
    assert (await _again(c))["Wipe it?"] == 5
    await _sends(c, "3A")
    got = await c.call("answer")
    assert _risky_events(c)[-1] == "named", got
    c.says("/waiting")
    drawn = await c.listed()
    c.chief_writes("I would pick this one:\n" + next(
        line for line in drawn.splitlines() if "**5A**" in line))
    await _sends(c, "5A")
    got = await c.call("answer")
    assert _risky_events(c)[-1] == "named", got
    assert c.open_ids() == ["t", "v"]
    # In a chat begun after the filing nobody can say what he wrote before.
    c.d._chief_state()["open_asks"][0]["at"] = 0.25
    c.d.__dict__["_chief_waiting_words_shown"].clear()
    c.d._chief_state()["open_asks"].pop()
    c.path.write_text(c.path.read_text().splitlines()[0] + "\n")
    c.d.__dict__.pop("_chief_waiting_list")
    await _again(c)
    await _sends(c, "3A")
    got = await c.call("answer")
    assert _risky_events(c)[-1] == "older", got
    assert c.open_ids() == ["t"]


# --- plain words: the morning of 29 December ----------------------------------


_YES_RAISE = "6A Yes, raise it \u2014 Once, for these tests only."
_FIVE_RAISE = "5A Yes, raise it \u2014 Once, for these tests only."


async def _morning(chat, monkeypatch, tmp_path):
    """Questions 3 and 4 are cards' questions with no options, 5 and 6 test
    limits, as listed that morning. `c.again()` puts them all back."""
    c = await _limit_chat(chat, monkeypatch, tmp_path)
    cards = [_item(f"k{n}", f"Release {n} waits: go as your recommendation?",
                   options=(), lane="risky", source="card", sid="",
                   card_id=f"c{n}", who=f"Card: {n}", at=float(n))
             for n in (3, 4)]
    state = c.d._chief_state()
    state["open_asks"][:0] = cards
    waiting_numbers.give(
        c.d._waiting_numbers(),
        ["x", "y", *(a["id"] for a in state["open_asks"])],
        waiting_numbers.month_of(time.time()))
    numbers = json.dumps(c.d._waiting_numbers())
    c.card = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(c.d, "answer_card_decision", c.card)
    asks = json.dumps(state["open_asks"])
    limits = json.dumps(c.d._limits())

    def again():
        state["open_asks"] = json.loads(asks)
        c.d.__dict__["_limit_raises"] = json.loads(limits)
        c.d.__dict__["_waiting_numbers_rec"] = json.loads(numbers)
        state.pop("confirm", None)
        c.d.__dict__.pop("_chief_waiting_list", None)
        c.d.__dict__.pop("_chief_waiting_pending", None)
        c.card.reset_mock()
        c.reply.reset_mock()

    c.again = again
    return c


def _entry(c):
    """The confirming entry, the first of the person's questions, or None."""
    asks = c.d.chief_asks_snapshot()
    return asks[0] if asks and asks[0]["id"].startswith("confirm-") else None


def _numbers_in(entry):
    return [int(n) for n in re.findall(r"(?m)^(\d+)\. Your answer", entry["question"])]


def _answered(c):
    """The numbers answered so far, of 3 to 6."""
    here = set(c.open_ids())
    ids = {3: "k3", 4: "k4"}
    for n, row in zip((5, 6), c.d._limits()):
        ids[n] = row["id"]
    return sorted(n for n, ident in ids.items() if ident not in here)


async def _say(c, text, *, own):
    if own:
        await _sends(c, text)
    else:
        c.says(text)
    got = await c.call("answer")
    assert got["ok"], got
    assert "Type exactly" not in got["detail"]
    return got["detail"]


async def _outcome(c, reply, *, own, then=None, twice=False):
    """`(answered at once, numbers waiting for the press, the reply's text)`
    after one reply to a fresh list."""
    c.again()
    c.says("/waiting")
    await c.listed()
    if twice:                        # sent before a second list was drawn
        typed = c._stamp(0.0)
        if own:
            await _sends(c, reply, record=False)
        c.says("/waiting", timestamp=typed)
        await c.listed()
        c.says(reply, timestamp=typed)
        got = await c.call("answer")
        assert got["ok"], got
        text = got["detail"]
    else:
        text = await _say(c, reply, own=own)
    if then:
        c.chief_writes(text)
        text = await _say(c, then, own=own)
    entry = _entry(c)
    return _answered(c), _numbers_in(entry) if entry else [], text


async def _pressed(c, numbers):
    """The press answers exactly what it lists."""
    ok, why = await c.d.chief_queue_answer(
        ask_id=_entry(c)["id"], option=1, surface="phone")
    assert ok, why
    assert _answered(c) == numbers and _entry(c) is None


@pytest.mark.asyncio
async def test_every_refused_reply_from_the_claude_app_needs_one_press_or_one_question(
        chat, monkeypatch, tmp_path):
    c = await _morning(chat, monkeypatch, tmp_path)

    async def press(reply, numbers, **how):
        done, held, text = await _outcome(c, reply, own=False, **how)
        assert (done, held) == ([], numbers), (reply, text)
        assert "One press on the Mac or iPhone" in text, (reply, text)
        await _pressed(c, numbers)

    async def asks(reply, *words):
        done, held, text = await _outcome(c, reply, own=False)
        assert (done, held) == ([], []), (reply, text)
        assert all(w in text for w in words), (reply, text)

    await press("Answer all per your recommendation", [3, 4, 5, 6])
    await asks("3 is answered on the Mac or phone (RISKY)", "Question 3",
               "what should the answer be")
    await press("6A yes raise it", [6])
    await press("5a yes raise it", [5])
    await press("6A", [6])
    await press("5A", [5], twice=True)
    await press(_YES_RAISE, [6])
    await press(_FIVE_RAISE, [5])
    await press("3A", [3])
    assert c.card.await_args.args[:2] == ("c3", "A")
    await press("4 - go as your reco.", [4])
    assert c.card.await_args.args[:2] == ("c4", "go as your reco.")
    await asks("yes raise it", "question 5", "question 6", "or both")
    await press("both yes", [5, 6])
    await press("all as you recommend", [3, 4, 5, 6])
    await asks("wait for release 2", "question 3", "question 4", "or both")
    await press("wait for release 2", [3, 4], then="both")
    assert c.card.await_args.args[1] == "wait for release 2"


@pytest.mark.asyncio
async def test_the_same_replies_from_dark_armys_own_chat(
        chat, monkeypatch, tmp_path):
    c = await _morning(chat, monkeypatch, tmp_path)

    async def want(reply, done, held=(), **how):
        got_done, got_held, text = await _outcome(c, reply, own=True, **how)
        assert (got_done, got_held) == (list(done), list(held)), (reply, text)

    async def asks(reply, *words):
        done, held, text = await _outcome(c, reply, own=True)
        assert (done, held) == ([], []), (reply, text)
        assert all(w in text for w in words), (reply, text)

    await want("Answer all per your recommendation", (), (3, 4, 5, 6))
    await asks("3 is answered on the Mac or phone (RISKY)", "Question 3",
               "what should the answer be")
    await want("6A yes raise it", (6,))
    await want("5a yes raise it", (5,))
    await want("6A", (6,))
    await want("5A", (5,), twice=True)
    await want(_YES_RAISE, (6,))
    await want(_FIVE_RAISE, (5,))
    await want("3A", (3,))
    assert c.card.await_args.args[:2] == ("c3", "A")
    await want("4 - go as your reco.", (4,))
    assert c.card.await_args.args[:2] == ("c4", "go as your reco.")
    # A yes to the question asked back, after a refusal, raises nothing alone.
    done, _held, text = await _outcome(
        c, "do not raise 5", own=True, then="yes, that is for 5")
    assert done == [], text
    done, _held, text = await _outcome(
        c, "leave 5", own=True, then="for 5, yes")
    assert done == [], text
    done, _held, text = await _outcome(
        c, "hold off on that", own=True, then="5: yes")
    assert done == [], text
    await asks("yes raise it", "question 5", "question 6", "or both")
    await want("both yes", (), (5, 6))
    await want("all as you recommend", (), (3, 4, 5, 6))
    await asks("wait for release 2", "question 3", "question 4", "or both")
    await want("wait for release 2", (), (3, 4), then="both")
    await asks("yes for 5, no for 6", "Question 5")
    await asks("5A, not 6A", "Question 5")
    # A second message takes the first back before anything is done.
    c.again()
    c.says("/waiting")
    await c.listed()
    await _sends(c, "6A")
    await _sends(c, "no don't")
    assert "Question 6" in (await c.call("answer"))["detail"]
    assert _answered(c) == [] and _entry(c) is None

    async def never(reply):
        """Nothing is done at once, however good the proof."""
        done, _held, text = await _outcome(c, reply, own=True)
        assert done == [] and text != "Nothing was answered.", (reply, text)

    await never("5A 6A no wait")
    await never("5A and 6A. No, don't do either")
    await never("5A, 6A, neither")
    await never("5A 6A cancel that")
    await never("5A, 6A. scrap the first")
    await never("5A, 6A, ignore 5")
    await never("5A, 6A but wait on 5")
    await never("6A \u274c")
    await never("6A \U0001f44e")
    await never("6A \u043d\u0435\u0442")
    await never("6A\n\u274c")
    await never("5A, \u274c 6A")
    await never("5A \u2705 6A \u274c")
    await never("5A != 6A")
    await never("5A ~~6A~~")
    await never("6A\ufe0f")
    await never("5A, 6A, pick one")
    await never("5A 6A, just one")
    await never("5 and 6, pick one yes")
    await never("6A\n?")
    await never("?\n6A")
    # Company after an answer changes nothing, and still takes the press.
    await want("6 yes\ngo ahead", (), (6,))
    await want("6A yes raise it", (6,))
    await want("5 and 6 yes", (5, 6))
    await want("5A 6B", (5, 6))
    # Own words too long are refused, never held for a press.
    done, held, text = await _outcome(c, "3: " + "x" * 1001, own=False)
    assert (done, held) == ([], []) and "keep the answer under" in text


_RAISE = [{"label": "Yes, raise it", "detail": "Once, for these tests only."},
          {"label": "No, keep the limit",
           "detail": "The card takes other tests out."}]
_MORNING_LIST = {
    3: {"question": "Release 2: as your recommendation?", "options": [],
        "source": "card", "lane": "risky"},
    4: {"question": "Which first, as you recommend?", "options": [],
        "source": "card", "lane": "risky"},
    5: {"question": "Raise it for card 1?", "options": _RAISE,
        "lane": "risky", "limit": True, "closed": True},
    6: {"question": "Raise it for card 2?", "options": _RAISE,
        "lane": "risky", "limit": True, "closed": True}}


def test_plain_words_are_read_by_fixed_rules():
    def read(line, listed=_MORNING_LIST, pending=None):
        return chief_reply.read(line, listed, pending)

    def picks(line, *want, **how):
        got = read(line, **how)
        assert not got.asks, (line, got.asks)
        assert [(p["number"], p["option"], p["text"])
                for p in got.picks] == list(want), (line, got.picks)

    def refused(line):
        got = read(line)
        assert got.picks == [] and got.asks, (line, got.picks)

    picks("6A yes raise it", (6, 1, ""))
    picks("6 keep the limit", (6, 2, ""))
    picks("5 and 6 yes", (5, 1, ""), (6, 1, ""))
    picks("please go with yes for 6", (6, 1, ""))
    picks("**6**A", (6, 1, ""))
    picks("6\u200bA", (6, 1, ""))
    picks("3: wait for release 2", (3, 0, "wait for release 2"))
    picks("4: use 3 retries, keep 6 days", (4, 0, "use 3 retries, keep 6 days"))
    picks("3 - hold it, 4: ship", (3, 0, "hold it"), (4, 0, "ship"))
    picks("thanks, ok")
    refused("6A no")
    refused("6A but only tomorrow")
    refused("6 don't raise it")
    refused("5A 5B")
    refused("6A?")
    refused("what does 5A mean?")
    refused("is 5A ok")
    refused("would 5A be right")
    refused("all except 5")
    refused("1A 2B")
    refused("2: B")
    refused("1ABBB")
    refused("9A")
    refused("yes")
    refused("a")
    refused("6: maybe later")                  # closed: options only
    refused("3 is answered on the Mac or phone (RISKY)")
    wary = {1: {"options": [{"label": "Hold", "detail": "do not raise it"},
                            {"label": "Raise it", "detail": ""}]}}
    assert chief_reply.read("1 not raise it", wary).picks[0]["option"] == 0
    assert read("6 ok").picks[0]["stated"] is False
    assert read("6 yes raise it").picks[0]["stated"] is True
    assert [p["stated"] for p in read("both yes").picks] == [False, False]
    pending = {"kind": "choice", "numbers": [6], "words": ""}
    got = read("yes", pending=pending)
    assert [(p["number"], p["option"], p["stated"])
            for p in got.picks] == [(6, 1, False)]
    assert read("wait").takeback and not read("wait for release 2").takeback

    ship = {"options": [{"label": "Ship it"}, {"label": "Hold"}],
            "question": "Ship?"}
    free = {"options": [], "question": "Which colour?"}
    many = {**_MORNING_LIST, 1: ship, 2: free}

    def silent(line):
        """No pick at all: the person is asked, or has taken it back."""
        got = read(line, many)
        assert got.picks == [] and (got.asks or got.takeback), (line, got.picks)

    # One question's words never reach another.
    silent("yes for 5, no for 6")
    silent("no for 5, yes for 6")
    silent("yes to 5 and no to 6")
    silent("yes to 6, no to 5")
    silent("no to 6, yes to 5")
    silent("yes for 5, not for 7")
    silent("yes for 5, not for 6")
    silent("raise it for 5 but not for 7")
    silent("raise it for 5 but not for 6")
    silent("5A, not 6A")
    silent("5A and don't do 6A")
    silent("5A instead of 6A")
    silent("5 yes, not 6A")
    silent("5A, but hold off on 6A")
    silent("5A, never 4A")
    silent("5A rather than 6A")
    silent("5A except 6A")
    silent("6A only if 5A")
    silent("5A unless 6A")
    silent("5 yes but 6 no")
    silent("3 not 6A")
    silent("ship it for 1, hold for 2")
    # A bare number inside the words delivers neither half.
    silent("3: change the timeout to 5 seconds")
    picks("3: wait until 5", (3, 0, "wait until 5"))
    silent("6: raise it for 5 days")
    silent("just do it for 2 weeks")
    silent("2: blue, 3 of them")
    silent("2 or 6")
    # A later line takes back or cannot be read.
    silent("6A\nwait")
    silent("6A\nno don't")
    silent("5A\nleave 5 alone")
    silent("6A\nhmm not sure")
    # Company changes nothing; a later answer of its own wins.
    picks("2 blue\nno rush", (2, 0, "blue"), listed=many)
    picks("2 blue\ncheers", (2, 0, "blue"), listed=many)
    picks("6 yes\nthat's it", (6, 1, ""))
    picks("6 yes\nno problem", (6, 1, ""))
    picks("6 yes\ndon't worry", (6, 1, ""))
    only = {6: _MORNING_LIST[6]}
    picks("6 yes\nno, keep the limit", (6, 2, ""), listed=only)
    # `N: words` ends where the next question is named.
    picks("3: use the old one. 6 yes", (3, 0, "use the old one."), (6, 1, ""))
    picks("3: hello, 6 yes", (3, 0, "hello"), (6, 1, ""))
    picks("ok, 2 blue, 6 yes", (2, 0, "blue"), (6, 1, ""), listed=many)
    assert [p["number"] for p in read("2 green, 6 go for it",
                                      many).picks] == [2]
    silent("6 yes, not 5")
    unseen = "2: a\u17b4\u17b5\u180b\u180c\u180d\u180f\U0001d159b"
    assert read(unseen, many).picks[0]["text"] == "ab"
    silent("6 yes and also 5")

    def asked(line, *numbers, listed=many):
        got = read(line, listed)
        assert not got.picks, (line, got.picks)
        assert [a["numbers"] for a in got.asks] == [[n] for n in numbers], line

    # Another number with one of its choices is never sent as words.
    asked("3 blue 6 no", 3, 6)
    asked("6 no 3 blue", 6, 3)
    asked("3 Orion 5 yes", 3, 5)
    asked("5 yes 3 Orion", 5, 3)

    def then(line, reply, listed):
        """The line, the one question asked back, and the reply to it."""
        ask = read(line, listed).asks[0]
        return ask["numbers"], read(reply, listed, {
            "kind": ask["kind"], "numbers": ask["numbers"],
            "words": ask["words"]})

    archive = {1: ship, 2: free}
    numbers, got = then("Archive", "yes", archive)
    assert numbers == [2]
    assert [(p["number"], p["text"]) for p in got.picks] == [(2, "Archive")]
    _numbers, got = then("Archive", "no", archive)
    assert got.picks == got.asks == []
    merge = {5: _MORNING_LIST[6],
             7: {"options": [], "question": "Merge it now?"}}
    numbers, got = then("do not merge 5", "yes", merge)
    assert numbers == [5] and got.picks == []
    assert then("don't merge question 5", "yes", merge)[1].picks == []
    assert then("do not raise 5", "yes, for 5\ncheers",
                _MORNING_LIST)[1].picks == []
    assert then("yes raise it", "yes, both", _MORNING_LIST)[1].picks[0][
        "stated"] is False
    got = then("yes raise it", "no, both\ngo ahead", _MORNING_LIST)[1]
    assert got.picks == got.asks == []
    assert read("do not merge 5\nyes", merge).asks[0]["numbers"] == [5]
    assert read("do not merge 5\nno", merge).asks[0]["kind"] == "which"
    for_2 = then("Archive", "yes it is", archive)[1].picks
    assert then("Archive", "yes, go with it", archive)[1].picks == for_2
    assert [p["number"] for p in for_2] == [2]
    got = then("Archive", "yes\n2 later", archive)[1]
    assert [p["text"] for p in got.picks] == ["later"]
    got = then("Archive", "yes\nbut only tomorrow", archive)[1]
    assert got.picks == [] and got.asks
    three = {1: ship, 2: free, 3: {"options": [{"label": "Orion"}]}}
    def numbers_of(reply):
        return [p["number"] for p in then("Archive", reply, three)[1].picks]

    assert numbers_of("yes\n3 Orion") == [2, 3]
    assert numbers_of("3 Orion\nyes") == [2, 3]
    assert numbers_of("no\n3 Orion") == [3]
    assert then("Archive", "yes\nhold on", {**three, 1: ship})[1].picks == []
    assert then("Archive", "yes\nno wait", three)[1].takeback
    no = then("do not raise 5", "yes, that is for 5", _MORNING_LIST)[1]
    also = then("do not raise 5", "yes, question 5 it is", _MORNING_LIST)[1]
    assert no.picks == also.picks == []
    got = then("don't raise it", "yes, 5 and 6", _MORNING_LIST)[1]
    assert got.picks == [] and got.asks
    assert then("do not raise 5", "actually yes", _MORNING_LIST)[1].doubt
    assert [p["number"] for p in then(
        "do not raise 5", "6 no", _MORNING_LIST)[1].picks] == [6]
    assert read("7 wait 2 a day", {2: _MORNING_LIST[6], 7: free}).picks[0][
        "text"] == "wait 2 a day"
    assert read("do not merge 5 and 7", merge).asks[0]["numbers"] == [5, 7]
    assert read("do not merge the 9", merge).asks[0]["kind"] == "unknown"
    assert read("leave card 9 alone", merge).asks[0]["kind"] == "unknown"
    asked("3 Orion 5 A", 3, 5)
    assert read("do not merge 9", merge).asks[0] == {
        "kind": "unknown", "numbers": [9], "words": ""}
    assert read("5 yes\ndo not merge 5", merge).picks == []
    numbers, got = then("yes raise it", "yes", _MORNING_LIST)
    assert numbers == [5, 6] and got.picks == []
    assert got.asks[0]["numbers"] == [5, 6]
    _numbers, got = then("yes raise it", "no", _MORNING_LIST)
    assert got.picks == got.asks == []
    assert read("2: a\ufe0f\u3164\u2800\u034fb", many).picks[0]["text"] == "ab"
    # A number named with nothing to say about it is asked about.
    assert read("ok 5", many).asks[0]["numbers"] == [5]
    assert read("raise 6", many).asks[0]["numbers"] == [6]
    assert read("skip 5", many).asks[0]["numbers"] == [5]
    skipped = {"kind": "choice", "numbers": [5], "words": "skip 5"}
    assert read("both", many, skipped).picks == []
    picks("5 yes, 6 no", (5, 1, ""), (6, 2, ""))
    # Kept, shown and sent are one text.
    typed = read("2: a \u201cb\u201d \"c\"\x9bd\u200be", many).picks[0]["text"]
    assert typed == "a 'b' 'c' de" or typed == "a 'b' 'c' d e", typed
    assert chief_reply.plain(typed) == typed


def _proof(word=""):
    """`missing_proof` for a line that lacks exactly `word`."""
    now = time.time()
    line = chief_waiting.PersonLine("u1", now, "6A")
    heard = chief_waiting.Heard("h", "bob", now - 1,
                                chief_waiting.words_digest("6A"))
    how = {"offered": frozenset(), "rewritten": word == "rewritten",
           "shown": word != "not_shown", "named": word == "named",
           "older": word == "older"}
    if word == "no_door":
        heard = None
    if word == "old":
        heard.at = now - chief_waiting.HEARD_SECONDS - 5
    return chief_waiting.missing_proof(
        {"stated": word != "unstated"}, line, heard,
        now - 3000, now, **how)


@pytest.mark.asyncio
async def test_a_missing_proof_becomes_a_press_and_never_an_answer(
        chat, monkeypatch, tmp_path):
    assert _proof() == ""
    assert _proof("unstated") == "unstated"
    assert _proof("no_door") == "no_door"
    assert _proof("old") == "old"
    assert _proof("not_shown") == "not_shown"
    assert _proof("named") == "named"
    assert _proof("older") == "older"
    assert _proof("rewritten") == "rewritten"
    c = await _morning(chat, monkeypatch, tmp_path)
    limit = c.d._limits()[0]["id"]
    c.again()
    fix = _item("f1", "The Delivery Agent asks to change a.py: broken.",
                options=("Yes", "No"), lane="risky", source="chief", sid="bob",
                at=time.time())
    c.d._chief_state()["open_asks"].append(fix)
    c.d._factory_state()["fixes"]["f"] = {"ask_id": "f1", "stage": "asking"}
    c.says("/waiting")
    await c.listed()
    heard = chief_waiting.Heard("h", "bob", time.time(), "d")
    for_limit = await c.d.chief_queue_answer(
        limit, option=1, surface="chat", heard=heard)
    changed = chief_waiting.Heard("h", "bob", time.time(), "d")
    changed.allowed[limit] = (2, "", ())
    for_pick = await c.d.chief_queue_answer(
        limit, option=1, surface="chat", heard=changed)
    assert for_limit == for_pick == (False, chief.CHAT_RISKY_REFUSAL)
    await _sends(c, "5A 7A", bot=True)          # the bot leaves no proof
    got = await c.call("answer")
    assert c.reply.await_count == 0 and c.open_ids()[-1] == "f1", got
    assert _stages(c) == ["asking", "asking"]
    assert _numbers_in(_entry(c)) == [5, 7], got
    assert [p["outcome"] for n, p in c.events
            if n == "limit_chat_reply_read"] == ["no_door"]
    assert [p["outcome"] for n, p in c.events
            if n == "risky_chat_reply_read"] == ["no_door"]
    assert ("waiting_reply_read",
            {"outcome": "needs_press", "answered": 0, "gone": 0}) in c.events


@pytest.mark.asyncio
async def test_the_confirming_press(chat, monkeypatch, tmp_path):
    c = await _morning(chat, monkeypatch, tmp_path)

    async def held(reply="both yes"):
        c.again()
        c.says("/waiting")
        await c.listed()
        c.says(reply)
        await c.call("answer")
        return _entry(c)

    async def press(ident, **how):
        how.setdefault("surface", "mac")
        return await c.d.chief_queue_answer(ask_id=ident, **how)

    entry = await held()
    assert entry["who"] == "Dark Army" and entry["source"] == "chief"
    assert entry["lane"] == "blocking" and entry["group_bulk"] is False
    assert entry["question"].startswith("Do what you typed in the chat?\n5. ")
    assert ("Your answer: \u201cYes, raise it \u2014 Once, for these tests "
            "only.\u201d To: Raise the test limit") in entry["question"]
    assert [o["label"] for o in entry["options"]] == [
        "Yes, do this", "No, leave them open"]
    # /waiting never lists it, and says a press waits.
    c.says("/waiting")
    listed = await c.listed()
    assert "Do what you typed" not in listed
    assert listed.splitlines()[-1].startswith("A press waits")
    ident = entry["id"]
    assert not (await press(ident, text="yes"))[0]
    assert not (await press(ident, surface="chat", option=1))[0]
    assert not (await press(ident, option=1, parts=[(1, "")]))[0]
    ok, why = await c.d.chief_queue_answer(group="confirm")
    assert not ok
    ok, why = c.d.chief_queue_snooze(ident, "hour")
    assert not ok and "Yes or No" in why
    assert (await press(ident, option=2)) == (
        True, "left open; the questions still wait")
    assert _entry(c) is None and len(c.open_ids()) == 4
    assert (await c.d.chief_queue_answer(ask_id=ident, option=2))[0]
    dismissed = (await held())["id"]
    assert c.d.chief_ask_dismiss(dismissed)[0] and _entry(c) is None
    assert len(c.open_ids()) == 4 and c.reply.await_count == 0
    # Taken back, or asked about again: it waits for no press.
    assert await held("5A yes raise it")
    c.says("wait")
    await c.call("answer")
    assert _entry(c) is None
    assert await held("both yes")
    c.says("leave 5 alone")
    await c.call("answer")
    assert _entry(c) is None or 5 not in _numbers_in(_entry(c))
    # Company leaves the held answers; one asked back about is named.
    assert await held("both yes")
    c.says("cheers")
    await c.call("answer")
    assert _numbers_in(_entry(c)) == [5, 6]
    c.says("actually no")
    said = (await c.call("answer"))["detail"]
    assert "still waits for 5, 6." in said and _numbers_in(_entry(c)) == [5, 6]
    c.says("6 yes raise it, 5A maybe")
    said = (await c.call("answer"))["detail"]
    assert "No press waits for 5 " in said and _numbers_in(_entry(c)) == [6]
    # A full entry takes no more, and says which.
    c.again()
    nine = [{"ask_id": f"z{n}", "number": n, "digest": "d", "option": 1,
             "parts": [], "text": "", "card": False} for n in range(1, 10)]
    assert c.d._confirm_hold(nine) == {"z9"}
    assert len(c.d._chief_state().pop("confirm")["members"]) == 8
    # A new pick, a question changed or answered elsewhere: a new id.
    old = (await held("5A yes raise it"))["id"]
    c.says("6A yes raise it")
    await c.call("answer")
    both = _entry(c)["id"]
    assert both != old and (await press(old, option=1)) == (
        False, "that question is no longer waiting")
    c.d._chief_state()["open_asks"][-1]["options"][0]["detail"] = "For ever."
    assert _numbers_in(_entry(c)) == [5] and _entry(c)["id"] != both
    assert not (await press(both, option=1))[0]
    await c.d.chief_queue_answer(ask_id=c.open_ids()[-2], option=2)
    assert _entry(c) is None
    # Yes types each once; a repeat types nothing and says the same.
    entry = await held("3A")
    first = await press(entry["id"], option=1, surface="phone")
    again = await press(entry["id"], option=1, surface="phone")
    assert first == again == (True, "answered 1") and c.card.await_count == 1
    entry = await held("3A")                    # a refused member stays
    c.card.return_value = (False, "that card is busy")
    ok, why = await press(entry["id"], option=1)
    assert not ok and why == "that card is busy" and "k3" in c.open_ids()
    assert _entry(c) is None
    settled = [p for n, p in c.events if n == "waiting_confirm_settled"]
    assert [p["outcome"] for p in settled][:2] == ["no", "no"]
    assert "gone" in [p["outcome"] for p in settled]
    assert settled[-1]["outcome"] == "yes" and settled[-1]["refused"] == 1


@pytest.mark.asyncio
async def test_a_confirming_entry_survives_a_restart_and_no_agent_can_reach_it(
        chat, monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "CHIEF_QUEUE_PATH", tmp_path / "queue.json")
    raised = []
    c = chat(_item("r", "Delete it?", lane="risky", source="chief", sid="bob"))
    monkeypatch.setattr(c.d, "_queue_raise", lambda *a: raised.append(a))
    await c.listed()
    c.says("1A")
    await c.call("answer")
    entry = _entry(c)
    assert entry and len(raised) == 1
    c.says("1: keep it")                        # the same question again
    await c.call("answer")
    assert _numbers_in(_entry(c)) == [1] and len(raised) == 1
    await c.d._chief_saves_done()
    c.d.__dict__.pop("_chief")
    assert _entry(c)["id"] and c.d.chief_asks_snapshot()[1]["id"] == "r"
    ident = _entry(c)["id"]
    state = c.d._chief_state()
    assert ident not in [a["id"] for a in state["open_asks"]]
    assert c.d._queue_item(ident) is None
    assert ident not in {a.get("id") for a in c.d.chief_queue_awake()}
    ok, _ = await c.d.chief_queue_answer(ident, option=1, surface="chat")
    assert not ok
    # A card the board has not loaded yet keeps its place on the entry.
    state.pop("cards_baselined", None)
    state["confirm"]["members"].append(
        {"ask_id": "card-1", "number": 2, "digest": "d", "option": 0,
         "parts": [], "text": "yes", "card": True})
    assert c.d.chief_ask_dismiss(_entry(c)["id"])[0]
    assert [m["ask_id"] for m in state["confirm"]["members"]] == ["card-1"]
    # A one-word answer he suggested with its number counts as named.
    suggested = "Just reply 6 yes and it is done."
    assert chief_waiting.named_words("yes", suggested, (), 6)
    assert not chief_waiting.named_words("yes", "yes, it is", (), 6)
    await c.d._chief_saves_done()           # or a late save overwrites it
    (tmp_path / "queue.json").write_text('{"items": [], "confirm": 7}')
    assert chief.load_confirm(tmp_path / "queue.json") is None
    assert chief_confirm.clean({"at": 1, "members": [{"ask_id": 3}]}) is None


@pytest.mark.asyncio
async def test_a_late_or_crossed_reply_still_counts(chat, monkeypatch):
    def fresh(*items):
        for item in items:                      # typed straight into his chat
            item.update(source="chief", sid="bob")
        c = chat(*items)
        for name in ("_chief_waiting_list", "_chief_waiting_pending"):
            c.d.__dict__.pop(name, None)
        c.d._chief_state().pop("confirm", None)
        c.d.__dict__["_waiting_numbers_rec"] = waiting_numbers.clean(None)
        return c

    c = fresh(_item("a", "First?"), _item("b", "Second?"),
             _item("r", "Delete it?", lane="risky"))
    c.d.__dict__.pop("_chief_waiting_read_lines", None)
    with c.path.open("a") as fh:                # a long chat before the list
        fh.writelines(json.dumps(
            {"type": "user", "uuid": f"old{n}", "origin": {"kind": "human"},
             "timestamp": c._stamp(-9000), "message": {"content": "1B"}}) + "\n"
            for n in range(501))
    await c.listed()
    c.says("1A")                                # not read before the next list
    await c.listed()
    c.says("2B")
    got = await c.call("answer")
    assert c.open_ids() == ["r"] and c.reply.await_count == 2, got
    assert len(c.d._chief_waiting_used()) == 2     # none of the old ones
    # A later line that contradicts wins.
    c = fresh(_item("a", "First?"), _item("b", "Second?"))
    await c.listed()
    c.says("1A")
    c.says("1B")
    got = await c.call("answer")
    assert c.open_ids() == ["b"] and "Hold" in c.reply.await_args.args[1], got
    # A restart: the number still names it, and the press does the rest.
    c = fresh(_item("a", "First?"))
    await c.listed()
    c.d.__dict__.pop("_chief_waiting_list")
    c.says("1A")
    got = await c.call("answer")
    assert c.open_ids() == ["a"] and _numbers_in(_entry(c)) == [1], got
    c.d.__dict__.pop("_chief_waiting_list", None)
    c.says("go on then")
    got = await c.call("answer")
    assert got["ok"] and "**1.** First?" in got["detail"], got


HEADED = ("**Is the old file kept?** Yes, it is.\n\n"
          "**Is it slower?** Very unlikely; nothing else runs.\n\n"
          "**What changes for the list?**\n\n- one row\n- one sound")


async def _peer(d):
    await d._handle_message({
        "event": "dismiss", "hook": "UserPromptSubmit", "session_id": "dl",
        "peer_prompt": True})


@pytest.mark.asyncio
async def test_peer_message_keeps_the_leads_later_report_with_the_chief(
        daemon, monkeypatch):
    d, _store = daemon
    _staff_tab(d, monkeypatch)
    state = d._chief_state()
    await _prompted(d)
    await _ends_asking(d)
    d._agents_snapshot_cache = {"sleeping": [
        {"session_id": "dl", "last_text": ASKED_CHIEF}]}
    assert d._chief_answers(state, time.time())
    await _peer(d)
    assert d._chief_follow_up(state, "dl", time.time()) is None
    assert "dl" in state["follow_ups"]
    await d._handle_message({
        "event": "dismiss", "hook": "UserPromptSubmit", "session_id": "dl",
        "machine_prompt": True})
    await _ends_asking(d)
    assert not _waits(d)
    _pool(d, monkeypatch, {"main": "dl"}, {"dl": "sleeping"})
    d._agents_snapshot_cache = {"sleeping": [
        {"session_id": "dl", "last_text": HEADED, "name": "x"}]}
    assert "Is it slower" in " ".join(
        d._chief_asks(state, now=time.time()))


@pytest.mark.asyncio
async def test_peer_message_turn_still_calls_with_its_own_question(
        daemon, monkeypatch):
    d, _store = daemon
    _staff_tab(d, monkeypatch)
    await _prompted(d)
    await _ends_asking(d)
    assert not _waits(d)
    d._agents_snapshot_cache = {"sleeping": [
        {"session_id": "dl", "last_text": ASKED_CHIEF}]}
    d._chief_answers(d._chief_state(), time.time())
    await _peer(d)
    await _ends_asking(d)
    assert _waits(d)


@pytest.mark.asyncio
async def test_peer_message_imitating_the_person_or_the_chief_gains_nothing(
        daemon, monkeypatch):
    d, _store = daemon
    _staff_tab(d, monkeypatch)
    state = d._chief_state()
    monkeypatch.setattr(d, "_lead_of", lambda sid: ("main", "term", None))
    state["work"] = {"main": {"open": True}}
    state["grants"] = {"c": {"state": lead_permission.TAKEN_BACK,
                             "tab": "main", "terminal": "term",
                             "typed": False}}
    # It lands just where the Chief Agent's own typed line would.
    await _peer(d)
    await _ends_asking(d)
    assert _waits(d)
    assert "dl" not in d.__dict__.get("_fast_person", set())
    assert state["work"]["main"]["open"] is False
    assert state["grants"]["c"]["typed"] is False
    # A peer lands ahead of the take-back notice's own prompt: the notice is
    # still Dark Army's line, and the prompt after it is the person's.
    state["handed"]["dl"] = {
        "text": "", "submits": d._prompt_submits["dl"],
        "peers": d._peers("dl")}
    await _peer(d)
    await _prompted(d)
    assert state["grants"]["c"]["typed"] is False
    await _prompted(d)
    assert state["grants"]["c"]["typed"] is True
