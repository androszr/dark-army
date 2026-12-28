"""The chat cards' one reader (`chat_cards.py`) and the page that serves it.

Every fixture is composed by the host's own functions (`chief.render`,
`chief.delegation_text`, `chief.coordination_text`, `speed_up`'s lines), so a
reworded opener fails here instead of quietly losing its card.
"""

import asyncio
import json
import re
import time
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import (chat_cards, chief, conversation,
                              lead_permission, mission, speed_up)
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

HOST = Path(__file__).resolve().parents[1]

ASK = (
    "## Work done\n\n**Asked:** Build the chat cards.\n\n"
    "**Changed:**\n- the cards, committed as a12a456f on main, not pushed\n\n"
    "**Verified:**\n- the suite passed\n\n"
    f"{chief.ASK_MARKER} What next?\n"
    "1. Finish off (recommended) \u2014 nothing more\n"
    "2. Push this \u2014 push main\n")
LONG_ANSWER = (
    "The new run is **better**.\n\n- **How it watched.** It opened all frames.\n"
    "- **Checking.** " + "word " * 400)


def shape(kind, text, truncated=False, context=None):
    return chat_cards.shape_of(kind, text, truncated, context)


def briefing(*lines):
    return chief.render(list(lines))


def every_line():
    """One line per composer the briefing takes."""
    record = {"project": "dark-army", "runs": 3}
    return [
        chief.answer_line("mission", "Still running.", "Charlie"),
        chief.ask_line("mission", ASK, "Alpha"),
        chief.queue_answer_line("Lead Agents (Alpha)", "What next?", "Push"),
        chief.queue_remind_line([{"who": "Lead Agents (Alpha)", "question": "q"}]),
        chief.snooze_line("Lead Agents (Alpha)", "q", 1_000_000.0),
        chief.balance_line("mission", "Bravo", "Alpha", "Build the thing"),
        chief.held_back_line("mission", "Bravo", "gone", ["one", "two"]),
        chief.idle_lead_line([("t", "Bravo", 12)],
                             [("c1", "A card", "dark-army")], 1),
        chief.held_slot_line([("k", "x", 11)],
                             {"k": {"title": "A card", "project": "dark-army",
                                    "card_id": "c1", "who": "Cipher"}}),
        chief.coordination_line("question", "A card", "Bravo"),
        f"{chief.LET_GO_MARK} " + lead_permission.let_go_words(
            "Lead Agents (Delta)", [{"id": "c1" * 16, "title": "A card"}],
            [("Alpha", 9)]),
        speed_up.chief_start_line(record, 1),
        speed_up.chief_end_line(record, "stopped"),
    ] + chief.diff(
        {"c1": ("prep", "", "", "Old card", "p", "", "", "", True),
         "c2": ("in_progress", "", "", "Run", "p", "", "", "", False),
         "c3": ("in_progress", "", "", "Gone", "p", "", "", "", False),
         "c4": ("backlog", "", "", "Start", "p", "", "", "", False),
         "c5": ("done", "", "", "Merge", "p", "", "", "", False),
         "c6": ("done", "", "", "Review", "p", "", "", "", False),
         "c7": ("done", "", "", "Stop", "p", "waiting", "", "", False),
         "c8": ("done", "", "", "Ok", "p", "", "", "", False),
         "c9": ("done", "", "", "Blocked", "p", "", "", "", False),
         "c10": ("done", "", "", "Moved", "p", "", "", "", False)},
        {"c0": ("prep", "", "", "New", "p", "", "", "", True),
         "c1": ("prep", "", "", "Old card", "p", "", "", "", False),
         "c2": ("done", "", "worrying", "Run", "p", "", "", "", False),
         "c4": ("in_progress", "", "", "Start", "p", "", "", "", False),
         "c5": ("done", "", "", "Merge", "p", "", "merged", "", False),
         "c6": ("done", "", "", "Review", "p", "reviewing", "", "", False),
         "c7": ("done", "", "", "Stop", "p", "approved", "conflict", "stop",
                False),
         "c8": ("done", "", "", "Ok", "p", "waiting", "", "", False),
         "c9": ("done", "", "", "Blocked", "p", "", "blocked", "", False),
         "c10": ("backlog", "", "", "Moved", "p", "", "", "", False)},
        {}, {"s1": ("Cipher", "dark-army", "which runs?")})[0]


# --- briefing ----------------------------------------------------------------


def test_a_briefing_from_the_composer_is_a_briefing():
    got = shape("user", briefing("\u25b8 Started: A (p)", "\u2713 Done: B (p)"))
    assert got["kind"] == "briefing"
    # What landed is composed ahead of progress.
    assert [r["mark"] for r in got["rows"]] == ["\u2713", "\u25b8"]
    assert got["rows"][1]["text"] == "Started: A (p)"
    assert not got["rows"][0]["needs"]
    assert got["more"] == 0


def test_the_number_of_decisions_adds_no_change_to_the_fold():
    lines = ["\u25b8 Started: A (p)", "\u2713 Done: B (p)"]
    with_line = chief.render(lines, waiting=chief.waiting_line([{}]))
    assert shape("user", with_line) == shape("user", briefing(*lines))


def test_the_counted_tail_is_carried_as_more():
    text = briefing(*[f"\uff0b New card in Prep: c{i}" for i in range(40)])
    got = shape("user", text)
    assert got["more"] + len(got["rows"]) == 40


def test_every_composer_line_has_a_known_mark():
    lines = every_line()
    for line in lines:
        got = shape("user", briefing(line))
        assert got is not None, line
        row = got["rows"][0]
        assert row["mark"] in chat_cards.MARKS, line
        assert row["text"] and not row["text"].startswith(row["mark"]), line
    assert {r for r in chat_cards.MARKS} >= {
        shape("user", briefing(line))["rows"][0]["mark"] for line in lines}


def test_an_unknown_mark_is_a_plain_row():
    got = shape("user", briefing("\u2603 Snow fell"))
    row = got["rows"][0]
    assert row["mark"] == "" and row["text"] == "\u2603 Snow fell"
    assert row["needs"] is False


@pytest.mark.parametrize("mark", sorted(chat_cards.MARKS))
def test_needs_follows_the_rank_marks(mark):
    got = shape("user", briefing(f"{mark} something happened"))
    assert got["rows"][0]["needs"] is (mark in chief._RANK_MARKS)


def test_the_let_go_line_is_a_quiet_update():
    line = f"{chief.LET_GO_MARK} Lead Agents (Delta) was full"
    row = shape("user", briefing(line))["rows"][0]
    assert row["mark"] == chief.LET_GO_MARK and row["needs"] is False


def test_a_counted_question_keeps_its_asker_and_options():
    line = chief.ask_line("mission", ASK, "Alpha")
    one = shape("user", briefing(line))["rows"][0]
    two = shape("user", briefing(line, line))["rows"][0]
    assert two["text"].endswith("(2 times)")
    for key in ("who", "lead", "ask", "options", "about"):
        assert two[key] == one[key], key


def test_a_counted_answer_keeps_its_quote():
    line = chief.answer_line("mission", "Still running.", "Charlie")
    row = shape("user", briefing(line, line))["rows"][0]
    assert row["quote"] == shape("user", briefing(line))["rows"][0]["quote"]
    assert row["quote"] and "times" not in row["quote"]


def test_a_counted_hand_on_line_keeps_its_card():
    context = chat_cards.Context(cards=[
        {"id": "c1", "title": "Build the thing", "project": "p"}])
    line = "\u21e2 Handed on to Lead Agents: Build the thing"
    row = shape("user", briefing(line, line), context=context)["rows"][0]
    assert row["card_id"] == "c1" and row["text"].endswith("(2 times)")


def test_the_person_answered_line_is_an_update():
    line = chief.queue_answer_line("Lead Agents (Alpha)", "q", "a")
    row = shape("user", briefing(line))["rows"][0]
    assert row["needs"] is False and row["quote"] == ""


def test_a_question_row_is_read():
    row = shape("user", briefing(chief.ask_line("mission", ASK, "Alpha")))["rows"][0]
    assert row["who"] == "Lead Agents (Alpha)" and row["lead"] == "Alpha"
    assert row["about"] == "Build the chat cards."
    assert row["ask"] == "What next?"


def test_a_briefing_row_that_stops_short_says_its_options_were_cut():
    long = (f"{chief.ASK_MARKER} Which one?\n1. Keep: " + "word " * 100
            + "\n2. Split: " + "word " * 100)
    row = shape("user", briefing(chief.ask_line("mission", long, "Alpha")))["rows"][0]
    assert row["options"] and row["options_cut"] is True
    short = shape("user", briefing(chief.ask_line("mission", ASK, "Alpha")))["rows"][0]
    assert "options_cut" not in short


def test_an_answer_row_finds_the_full_message():
    line = chief.answer_line("mission", LONG_ANSWER, "Charlie")
    context = chat_cards.Context(
        leads={"Lead Agents (Charlie)": lambda: ("claude", "/x")},
        reply=lambda provider, path, quote: LONG_ANSWER)
    row = shape("user", briefing(line), context=context)["rows"][0]
    assert row["lead"] == "Charlie" and row["quote"].startswith("The new run is")
    assert row["full"] == LONG_ANSWER
    assert "**better**" in row["full"]


def test_the_full_message_is_capped_and_absent_when_not_found():
    line = chief.answer_line("mission", "Short answer.", "Charlie")
    context = chat_cards.Context(
        leads={"Lead Agents (Charlie)": lambda: ("claude", "/x")},
        reply=lambda provider, path, quote: "Short answer. " + "y" * 9000)
    full = shape("user", briefing(line), context=context)["rows"][0]["full"]
    assert len(full) == chat_cards.FULL_CHARS
    missing = chat_cards.Context(reply=lambda *a: "never asked")
    assert shape("user", briefing(line), context=missing)["rows"][0]["full"] == ""


def _cards(*cards):
    return chat_cards.Context(cards=[
        {"id": cid, "title": title, "project": project}
        for cid, title, project in cards])


@pytest.mark.parametrize("cards, expected", [
    ((("abc", "Chat cards", "dark-army"),), "abc"),
    ((("abc", "Chat cards", "dark-army"), ("def", "Chat cards", "dark-army")), ""),
    ((("abc", "Another", "dark-army"),), ""),
    ((("abc", "Chat cards", "other"),), ""),
])
def test_card_id_needs_exactly_one_card(cards, expected):
    text = briefing("\u25b8 Started: Chat cards (dark-army)")
    row = shape("user", text, context=_cards(*cards))["rows"][0]
    assert row["card_id"] == expected
    assert row["card_title"] == ("Chat cards" if expected else "")


def test_a_clipped_card_title_still_matches():
    title = "A very long card title " * 5
    line = f"\u2713 Done: {chief._one_line(title, 70)} (p)"
    row = shape("user", briefing(line), context=_cards(("z", title, "p")))["rows"][0]
    assert row["card_id"] == "z"


# --- hand-off and milestone ----------------------------------------------------


def test_a_hand_off_lists_its_tasks():
    message = ("Build directly. Fix these: 1) first thing. 2) second thing, "
               "3) third thing.\n\nAdd tests for each.")
    got = shape("user", chief.delegation_text("mission", message))
    assert got["kind"] == "handoff"
    assert got["title"] == "Build directly."
    assert [t[:5] for t in got["tasks"]] == ["first", "secon", "third"]
    assert got["rules"].startswith("When you are done")
    assert "When you are done" not in got["body"]
    assert "the Chief Agent" not in got["body"]


def test_a_hand_off_with_no_numbering_has_a_body_alone():
    got = shape("user", chief.delegation_text("support", "Look at v1.2 please"))
    assert got["tasks"] == [] and got["body"] == "Look at v1.2 please"
    many = " ".join(f"{i}. step {i}." for i in range(1, 30))
    assert len(shape("user", chief.delegation_text("mission", many))["tasks"]) == 12


def test_a_hand_off_title_is_clipped():
    got = shape("user", chief.delegation_text("mission", "x" * 400))
    assert len(got["title"]) <= 120


@pytest.mark.parametrize("kind", chief.COORDINATION_KINDS)
def test_each_milestone_is_read(kind):
    text = chief.coordination_text(kind, "The card", "abcd1234", ask="Which one?",
                                   brief="build it")
    got = shape("user", text)
    assert got["kind"] == "milestone"
    assert (got["step"], got["title"], got["card_id"]) == (kind, "The card",
                                                          "abcd1234")
    assert got["ask"] == ("Which one?" if "{ask}" in chief._COORDINATION_WHAT[kind]
                          else "")


# --- question and report ---------------------------------------------------------


def test_a_closing_question_is_a_question():
    got = shape("agent", ASK)
    assert got["kind"] == "question"
    assert got["question"] == "What next?"
    assert got["options"][0] == {"label": "Finish off (recommended)",
                                 "detail": "nothing more"}
    assert got["above"].startswith("## Work done")
    assert chief.ASK_MARKER not in got["above"]
    assert got["about"] == "Build the chat cards."


def test_a_truncated_turn_has_no_question_and_no_report():
    assert shape("agent", ASK, truncated=True) is None


def test_a_report_names_its_commits_verdicts_and_checks():
    text = (
        "## Work done\n\n**Asked:** Merge.\n\n**Changed:**\n"
        "- **\"Station lamps\"** (model-trains) merged as ca484d7c. SHIP\n"
        "- 2dc0b2b and the scouting commits (cfca748, 04f3fe6) stay on main "
        "without a push.\n- committed as deadbee1\n\n**Verified:**\n"
        "- swift test passed\n\n**Unchecked:**\nNothing - every check above ran.\n"
        "VERDICT: STOP\n")
    got = shape("agent", text)
    assert got["kind"] == "report"
    by = {c["hash"]: c for c in got["commits"]}
    # A SHIP beside a hash is an ordinary word: only a VERDICT line counts.
    assert by["ca484d7c"] == {"hash": "ca484d7c", "state": "merged",
                              "title": "Station lamps", "verdict": ""}
    # Three commits and a comma: only the part that says it is claimed.
    assert by["2dc0b2b"]["state"] == by["cfca748"]["state"] == ""
    assert by["04f3fe6"]["state"] == "local"
    assert by["deadbee1"]["state"] == ""
    assert got["verdicts"] == ["STOP"]
    assert got["checks"] == ["swift test passed"]


@pytest.mark.parametrize("line, state", [
    ("pushed as a1b2c3d4", "pushed"),
    ("a1b2c3d4 is on main, not pushed", "local"),
    ("a1b2c3d4 will be merged tomorrow", ""),
    ("a1b2c3d4 is not merged yet", ""),
    ("a1b2c3d4 was committed", ""),
    ("merged as a1b2c3d4", "merged"),
    ("committed and pushed a1b2c3d4 to origin/main", "pushed"),
    ("a1b2c3d4 hasn't been pushed", ""),
    ("a1b2c3d4 isn't merged", ""),
    ("a1b2c3d4 is neither pushed nor merged", ""),
    ("waiting on you to get it merged, commit a1b2c3d4", ""),
    ("I reverted commit a1b2c3d4 which was merged by mistake", ""),
])
def test_a_commit_state_is_never_invented(line, state):
    got = shape("agent", line)
    assert got["commits"][0]["state"] == state


@pytest.mark.parametrize("line", [
    "I fixed the merged fold row in commit a1b2c3d4",
    "Committed a1b2c3d4 to settle a naming conflict",
    "Committed a1b2c3d4 so the STOP button works",
    "Do not STOP the server, committed as a1b2c3d4",
    "I did not SHIP it, committed as a1b2c3d4",
])
def test_ordinary_words_are_no_verdict(line):
    got = shape("agent", line)
    assert got["verdicts"] == []
    assert got["commits"][0]["verdict"] == ""


def test_verdicts_come_from_their_fixed_forms():
    got = shape("agent", "\u26d4 Merge stopped on a failed check: A (p)\n"
                         "**VERDICT: SHIP** a1b2c3d4 committed")
    assert got["verdicts"] == ["SHIP", "failed check"]
    assert got["commits"][0]["verdict"] == "SHIP"


def test_the_verified_checks_end_at_the_list():
    got = shape("agent", "## Work done\n\n**Verified:**\n- one passed\n\n"
                         "- two passed\n\nSome closing prose follows.\n\n"
                         "VERDICT: SHIP\n")
    assert got["checks"] == ["one passed", "two passed"]
    got = shape("agent", "## Work done\n\n**Verified:**\n- one passed\n"
                         "VERDICT: SHIP\n")
    assert got["checks"] == ["one passed"]


@pytest.mark.parametrize("marker", [
    f"**{chief.ASK_MARKER}** What next?",
    f"**{chief.ASK_MARKER} What next?**",
])
def test_a_bold_marker_leaves_no_stars(marker):
    words = f"Done.\n\n{marker}\n1. **Push** - push main\n2. Stop\n"
    line = chief.ask_line("mission", words, "Alpha")
    row = shape("user", briefing(line))["rows"][0]
    assert row["ask"] == "What next?"
    assert row["ask"] == chief.parse_ask(words)["question"].strip("*_ ")
    assert row["lead"] == "Alpha"
    assert row["options"] == [{"label": "Push", "detail": "push main"},
                              {"label": "Stop", "detail": ""}]


def test_a_briefing_question_is_split_from_its_options():
    row = shape("user", briefing(chief.ask_line("mission", ASK, "Alpha")))["rows"][0]
    assert row["ask"] == "What next?"
    assert [o["label"] for o in row["options"]] == [
        "Finish off (recommended)", "Push this"]
    assert row["options"][0]["detail"] == "nothing more"
    bare = chief.ask_line("mission", f"x\n\n{chief.ASK_MARKER} Is 1.5 ok?", "A")
    row = shape("user", briefing(bare))["rows"][0]
    assert row["ask"] == "Is 1.5 ok?" and row["options"] == []


@pytest.mark.parametrize("line, states", [
    ("1a2b3c4d is pushed, 5e6f7a8b is local only.", ["pushed", "local"]),
    ("1a2b3c4d is pushed and 5e6f7a8b is local only.", ["", ""]),
    ("1a2b3c4d and 5e6f7a8b are merged.", ["merged", "merged"]),
    ("1a2b3c4d is pushed, 5e6f7a8b is the old commit.", ["pushed", ""]),
])
def test_each_commit_has_its_own_state(line, states):
    assert [c["state"] for c in shape("agent", line)["commits"]] == states


@pytest.mark.parametrize("question, ask", [
    ("**Push it now?**", "Push it now?"),
    ("**Now** or later?", "Now or later?"),
    ("_forget_session: keep it?", "_forget_session: keep it?"),
])
def test_a_question_below_its_marker_keeps_its_words(question, ask):
    words = f"Done.\n\n{chief.ASK_MARKER}\n{question}\n1. Yes\n2. No\n"
    line = chief.ask_line("mission", words, "Alpha")
    assert shape("user", briefing(line))["rows"][0]["ask"] == ask


def test_many_unclosed_comments_are_read_at_once():
    text = "<!-- " * 40_000
    started = time.perf_counter()
    assert conversation._strip_comments(text) == text
    assert conversation._strip_comments(text + "-->").strip() == ""
    assert conversation._strip_comments("a <!-- b --> c <!-- d") == "a   c <!-- d"
    assert time.perf_counter() - started < 1.0


def test_a_quote_cut_inside_a_comment_must_be_the_whole_message(tmp_path):
    reader = conversation.ConversationReader()
    lead = _journal(tmp_path, [("agent", "Done. <!-- bob-tldr: pick one -->"),
                               ("agent", "Done. Then much more was said.")], "cut")
    assert reader.reply_containing(
        "claude", lead, "Done. <!-- bob\u2026") == "Done."


def test_a_hash_without_a_verb_is_not_a_report():
    assert shape("agent", "See a1b2c3d4 for the history of 1234567 and defaced") is None


# --- nothing is invented ---------------------------------------------------------


@pytest.mark.parametrize("kind, text", [
    ("user", "BRIEFING: my own notes"),
    ("user", "please read the BRIEFING from Dark Army above"),
    ("user", chief.delegation_text("mission", "x").replace("From", "Via", 1)),
    ("user", chief.coordination_text("question", "T", "a").replace(
        "coordinate", "watch", 1)),
    ("user", "hello"),
    ("agent", "Plain words with nothing in them."),
    ("agent", f"I will ask later: {chief.ASK_MARKER} is the marker.\n\nDone."),
    ("agent", "\x00\ud800 garbage"),
    ("tool", ASK),
    ("note", ASK),
    ("user", ASK),
])
def test_everything_else_has_no_shape(kind, text):
    assert shape(kind, text) is None


def test_nothing_raises():
    for text in (None, 12, "BRIEFING from Dark Army \u2014", "From ", "\u2753"):
        shape("user", text)
        shape("agent", text)
    assert shape("user", briefing("\u25b8 Started: x"),
                 context=chat_cards.Context(cards=[None, {}],
                                            leads={"a": None})) is not None


# --- the page --------------------------------------------------------------------


def _journal(tmp_path, turns, name="s"):
    path = tmp_path / f"{name}.jsonl"
    rows = []
    for i, (kind, text) in enumerate(turns):
        stamp = f"2026-12-22T09:00:{i % 60:02d}Z"
        if kind == "user":
            rows.append({"type": "user", "timestamp": stamp,
                         "message": {"role": "user", "content": text}})
        else:
            rows.append({"type": "assistant", "timestamp": stamp,
                         "message": {"role": "assistant", "model": "claude-x",
                                     "id": f"m{i}",
                                     "content": [{"type": "text", "text": text}]}})
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return str(path)


def test_a_page_without_shapes_is_what_it_was(tmp_path):
    path = _journal(tmp_path, [("user", "hello"), ("agent", "hi there")])
    reader = conversation.ConversationReader()
    plain = reader.page("claude", path, 0, "")
    same = reader.page("claude", path, 0, "", shape=None)
    none = reader.page("claude", path, 0, "", shape=chat_cards.shape_of)
    for page in (plain, same, none):
        page.pop("generated_at")
    assert json.dumps(plain) == json.dumps(same) == json.dumps(none)


def test_a_page_carries_shapes_within_the_byte_bound(tmp_path):
    turns = [("user", chief.delegation_text("mission", "1. a. 2. " + "b " * 5000))
             for _ in range(30)]
    path = _journal(tmp_path, turns)
    reader = conversation.ConversationReader()
    page = reader.page("claude", path, 0, "", shape=chat_cards.shape_of)
    assert page["turns"][0]["shape"]["kind"] == "handoff"
    assert len(json.dumps(page)) <= conversation.PAGE_BYTES
    assert page["more"]


@pytest.mark.parametrize("glyph", ["\u0142", "\U0001f600"])
def test_one_oversized_turn_stays_within_the_page(tmp_path, glyph):
    words = briefing(*[chief.answer_line("mission", f"answer {i}", "A")
                       for i in range(30)])
    path = _journal(tmp_path, [("user", words), ("agent", "after")])
    context = chat_cards.Context(
        leads={"Lead Agents (A)": lambda: ("claude", "/x")},
        reply=lambda *a: glyph * chat_cards.FULL_CHARS)
    import functools
    reader = conversation.ConversationReader()
    page = reader.page("claude", path, 0, "",
                       shape=functools.partial(chat_cards.shape_of, context=context))
    assert len(json.dumps(page)) <= conversation.PAGE_BYTES
    rows = page["turns"][0]["shape"]["rows"]
    assert rows and all(r["full"] == "" for r in rows)


def test_a_shape_too_large_even_bare_is_dropped(tmp_path):
    path = _journal(tmp_path, [("user", "hello")])
    reader = conversation.ConversationReader()
    huge = {"kind": "briefing", "rows": [{"full": "", "text": "x" * 300_000}]}
    page = reader.page("claude", path, 0, "", shape=lambda *a: dict(huge))
    assert "shape" not in page["turns"][0]
    assert len(json.dumps(page)) <= conversation.PAGE_BYTES


def test_a_long_quote_with_its_head_cut_is_found(tmp_path):
    words = "start " + "lamp " * 80 + "the end"
    lead = _journal(tmp_path, [("agent", words)], "long")
    reader = conversation.ConversationReader()
    assert reader.reply_containing("claude", lead, "\u2026 " + words[30:]) == words
    assert reader.reply_containing(
        "claude", lead, "\u2026 " + words[30:-20] + "\u2026") == words


def test_a_shape_names_no_path_or_session(tmp_path):
    path = _journal(tmp_path, [("agent", ASK)])
    reader = conversation.ConversationReader()
    page = reader.page("claude", path, 0, "", shape=chat_cards.shape_of)
    wire = json.dumps(page["turns"][0]["shape"])
    assert path not in wire and str(tmp_path) not in wire
    assert "session" not in wire


def test_a_helper_journal_gets_no_shape(tmp_path):
    path = _journal(tmp_path, [("agent", ASK)])
    reader = conversation.ConversationReader()
    page = reader.page("claude", path, 0, "", sidechain=True,
                       shape=chat_cards.shape_of)
    assert all("shape" not in t for t in page["turns"])


def test_a_reply_is_found_newest_first_without_a_deadlock(tmp_path):
    lead = _journal(tmp_path, [("agent", "old answer about lamps"),
                               ("agent", "**new** answer about lamps\n\n- one")],
                    "lead")
    reader = conversation.ConversationReader()
    newest = "**new** answer about lamps\n\n- one"
    for quote in ("**new** answer about lamps - one", "**new** answer\u2026"):
        assert reader.reply_containing("claude", lead, quote) == newest, quote
    # A word the newer message merely holds is not that message.
    for quote in ("answer about lamps", "one", "answer\u2026", "\u2026 lamps",
                  "\u2026 about lamps\u2026", "\u2026 about lamps - one"):
        assert reader.reply_containing("claude", lead, quote) == "", quote
    assert reader.reply_containing("claude", lead, "nothing like it") == ""
    assert reader.reply_containing("claude", lead, "") == ""
    assert reader.reply_containing("claude", str(tmp_path / "gone"), "a") == ""
    quote = chief.answer_line("mission", "**new** answer about lamps - one", "A")
    bob = _journal(tmp_path, [("user", briefing(quote))], "bob")
    context = chat_cards.Context(
        leads={"Lead Agents (A)": lambda: ("claude", lead)},
        reply=reader.reply_containing)
    import functools
    page = reader.page("claude", bob, 0, "",
                       shape=functools.partial(chat_cards.shape_of, context=context))
    assert page["turns"][0]["shape"]["rows"][0]["full"].startswith("**new**")


# --- the three accounts ------------------------------------------------------------

ACCOUNT_FOLDERS = ("default", "second", "third")


def _account_daemon(monkeypatch, tmp_path, folder):
    """A daemon whose Lead tab's journal sits under `folder`'s projects,
    with no hook path stored, so `_claude_transcript` has to search."""
    from dark_army_daemon import session_stats
    home = tmp_path / folder
    configs = {name: home / name for name in ACCOUNT_FOLDERS}
    project = configs[folder] / "projects" / "p"
    project.mkdir(parents=True)
    sid = "lead-session"
    _journal(project, [("agent", ASK)], sid)
    bob_line = chief.ask_line("mission", ASK, "Alpha")
    _journal(project, [("user", briefing(bob_line)),
                       ("user", chief.delegation_text("mission", "1. a. 2. b."))],
             "chief-session")
    search = session_stats.resolve_transcript
    default = configs["default"] / "projects"
    monkeypatch.setattr(session_stats, "resolve_transcript",
                        lambda s, extra_dirs=(): search(s, default, extra_dirs))
    monkeypatch.setattr(session_stats, "_TRANSCRIPT_PATHS",
                        type(session_stats._TRANSCRIPT_PATHS)())
    monkeypatch.setattr(session_stats, "_TRANSCRIPT_MISSES",
                        type(session_stats._TRANSCRIPT_MISSES)())
    daemon = BobDaemon()
    daemon.launch_accounts = [
        {"name": n, "config_dir": str(configs[n])} for n in ACCOUNT_FOLDERS[1:]]
    daemon._inbox_session_entry = lambda session_id: (
        {"session_id": session_id, "provider": "claude", "cwd": ""}, "idle")
    daemon._delegate_pool = lambda target: (
        [{"tab": "main", "session_id": sid, "label": "Alpha"}]
        if target == "mission" else [])
    return daemon, sid


@pytest.mark.parametrize("folder", ACCOUNT_FOLDERS[:2])
def test_account_pages_are_equal_from_any_config_folder(monkeypatch, tmp_path, folder):
    daemon, sid = _account_daemon(monkeypatch, tmp_path, folder)

    async def read():
        return (await daemon.conversation_page(sid),
                await daemon.conversation_page("chief-session"))

    lead, bob = asyncio.run(read())
    assert lead["turns"][0]["shape"]["kind"] == "question"
    # The name the queue gives this tab: the card answers this Lead alone.
    assert lead["turns"][0]["shape"]["who"] == "Lead Agents (Alpha)"
    assert lead["turns"][0]["shape"]["options"][0]["label"].startswith("Finish off")
    assert bob["turns"][0]["shape"]["rows"][0]["who"] == "Lead Agents (Alpha)"
    assert bob["turns"][1]["shape"]["kind"] == "handoff"
    got = [(t["kind"], t["text"], t.get("shape")) for t in
           lead["turns"] + bob["turns"]]
    expected = [("agent", conversation.ConversationReader().page(
        "claude", daemon._claude_transcript(sid), 0, "")["turns"][0]["text"],
        chat_cards.shape_of("agent", ASK, False,
                            chat_cards.Context(who="Lead Agents (Alpha)")))]
    assert got[:1] == expected


# --- answering from the chat goes through the queue ------------------------------


def _queue_daemon():
    daemon = BobDaemon()
    sid = "lead-1"
    state = daemon._chief_state()
    state["open_asks"] = []
    typed = []
    daemon._delegate_pool = lambda target: (
        [{"tab": "main", "session_id": sid, "label": "Alpha"}]
        if target == "mission" else [])
    daemon._delegate_free = lambda entry, addressed=False: True

    async def send(bob, session, target, text, label, **kw):
        typed.append((session, text))
        return True, "sent"

    daemon._delegate_send = send
    daemon._chief_session_id = lambda: ""
    daemon._queue_save = lambda: None
    daemon._notify_board = lambda: None
    return daemon, state, sid, typed


@pytest.mark.parametrize("folder", ACCOUNT_FOLDERS[:2])
def test_account_answer_reaches_the_lead_in_equal_words(monkeypatch, tmp_path, folder):
    daemon, sid_ = _account_daemon(monkeypatch, tmp_path, folder)
    daemon2, state, sid, typed = _queue_daemon()
    daemon._chief_state = daemon2._chief_state
    path = daemon._claude_transcript(sid_)
    words = conversation.ConversationReader().page(
        "claude", path, 0, "")["turns"][0]["text"]
    daemon2._chief_ask_open(state, sid, "mission", "Alpha", words, 1.0)
    (ask,) = state["open_asks"]
    ok, detail = asyncio.run(daemon2.chief_queue_answer(ask["id"], option=2))
    assert ok, detail
    assert typed == [(sid, chief.queue_answer_text(
        "mission", "What next?", "Push this \u2014 push main"))]


def test_answer_from_a_card_leaves_the_queue():
    daemon, state, sid, typed = _queue_daemon()
    daemon._chief_ask_open(state, sid, "mission", "Alpha", ASK, 1.0)
    (ask,) = state["open_asks"]
    # What the chat card matches is what the queue holds.
    card = chat_cards.shape_of("agent", ASK, False, None)
    assert card["question"] == ask["question"]
    ok, detail = asyncio.run(daemon.chief_queue_answer(ask["id"], option=1))
    assert ok, detail
    assert typed and typed[0][0] == sid
    assert "Finish off (recommended)" in typed[0][1]
    assert state["open_asks"] == []
    assert asyncio.run(daemon.chief_queue_answer(ask["id"], option=1)) == (
        False, "that question is no longer waiting")


# --- source pins ----------------------------------------------------------------


def test_the_reader_names_no_account_and_no_persona():
    source = (HOST / "dark_army_daemon" / "chat_cards.py").read_text()
    assert not re.search(r"CLAUDE_CONFIG_DIR|config_dir|launch_accounts|\.claude",
                         source)
    assert not re.search(rf"\b{chief.PERSONA}\b", source)


def test_the_openings_are_the_composers_own():
    source = (HOST / "dark_army_daemon" / "chat_cards.py").read_text()
    assert "chief.BRIEFING_HEAD" in source
    assert "chief._DELEGATION_HEAD_RE" in source
    assert "chief.ask_block" in source
    assert mission is not None


# --- card names (`plans/2026-12-22-queue-names-cards.md`) ---------------------

NAMED_ASK = (f"Done.\n\n{chief.ASK_MARKER} Ship 3751d995 now?\n"
             "1. Ship 3751d995 (recommended) \u2014 3751d995 goes\n2. Hold\n")


def _names(code):
    return {"3751d995": "Queue names"}.get(code)


def test_a_chats_question_and_row_wear_the_cards_name():
    context = chat_cards.Context(names=_names)
    got = shape("agent", NAMED_ASK, context=context)
    assert got["question"] == 'Ship "Queue names" now?'
    assert got["options"][0] == {"label": 'Ship "Queue names" (recommended)',
                                 "detail": '"Queue names" goes'}
    text = briefing(chief.ask_line("mission", NAMED_ASK, "Alpha"))
    row = shape("user", text, context=context)["rows"][0]
    assert row["ask"] == 'Ship "Queue names" now?'
    assert row["options"][0]["label"] == 'Ship "Queue names" (recommended)'
    # The message's own words are untouched.
    assert "3751d995" in row["text"]
    assert shape("agent", NAMED_ASK)["question"] == "Ship 3751d995 now?"


def test_the_daemons_chat_context_carries_the_card_names(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d._board_state = {"cards": [{"id": "3751d995" + "a" * 24,
                                 "title": "Queue names"}]}
    context = d._chat_card_context()
    assert context.names("3751d995") == "Queue names"
    assert context.names("9999abcd") is None


@pytest.mark.asyncio
async def test_a_chat_read_resolves_its_own_codes_then_publishes_once(
        tmp_path, monkeypatch):
    """A card off the board: the chat's first words are already the name, for
    an app reads a turn once and keeps them."""
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    try:
        made, detail = store.create({"title": "Queue names", "root": "/tmp/p",
                                     "project": "p"})
        assert made, detail
        ident = "3751d995" + "a" * 24
        store._conn.execute("UPDATE cards SET id = ? WHERE id = ?",
                            (ident, made["id"]))
        store._conn.commit()
        d = BobDaemon(sessions_path=tmp_path / "sessions.json")
        d._board, d._board_state = store, {"cards": []}
        publish = AsyncMock()
        monkeypatch.setattr(d, "_publish_board", publish)
        monkeypatch.setattr(d, "conversation_source",
                            lambda sid: ("claude", "journal", sid))
        monkeypatch.setattr(
            d._conversations, "page",
            lambda *a, shape=None, **k: {"shape": shape("agent", NAMED_ASK)})
        for _ in range(2):
            got = await d.conversation_page("s1")
            assert got["shape"]["question"] == 'Ship "Queue names" now?'
        publish.assert_awaited_once()
    finally:
        store.close()


# --- card codes are buttons, never commits -------------------------------------

_FIRST = "cd7253d9" + "1" * 24
_SECOND = "ccc37480" + "2" * 24
_BOARD = {"cd7253d9": {"id": _FIRST, "title": "Chat holds still"},
          "ccc37480": {"id": _SECOND, "title": "Phrase list"}}


def _with_cards():
    return chat_cards.Context(cards_of=_BOARD.get)


def test_the_reported_briefing_gives_two_card_buttons_and_no_commit():
    answer = chief.answer_line(
        "mission", "Still waiting (cd7253d9) behind ccc37480.", "Charlie")
    row = shape("user", briefing(answer), context=_with_cards())["rows"][0]
    assert [c["title"] for c in row["cards"]] == [
        "Chat holds still", "Phrase list"]
    assert row["commits"] == []
    assert row["card_id"] == "" and row["card_title"] == ""


def test_a_real_commit_is_still_a_commit_beside_a_card():
    got = shape("agent", "## Work done\n\ncd7253d9 is merged as a12a456f",
                context=_with_cards())
    assert [c["hash"] for c in got["commits"]] == ["a12a456f"]
    assert [c["id"] for c in got["cards"]] == [_FIRST]


def test_a_shape_without_a_card_lookup_is_as_before():
    got = shape("agent", "## Work done\n\nmerged as cd7253d9")
    assert got["commits"][0]["hash"] == "cd7253d9"
    assert "cards" not in got


# --- the work mark ----------------------------------------------------------

MARK = "<!-- dark-army:work -->"


def _work(text, on=True):
    return shape("agent", text, False, chat_cards.Context(work=on))


@pytest.mark.parametrize("words", [MARK, f"Here it is.\n{MARK}",
                                   f"Here.\n  {MARK}  \nI would start Echo."])
def test_the_mark_alone_on_its_line_is_work(words):
    got = _work(words)
    assert got["kind"] == "work"
    assert MARK not in got["above"]


def test_the_mark_keeps_the_words_around_it():
    assert _work(f"One.\n{MARK}\nTwo.")["above"] == "One.\nTwo."


@pytest.mark.parametrize("words", [
    f"Say `{MARK}` on a line.", f"The mark is {MARK} here.",
    f"```\n{MARK}\n```", f"~~~\n{MARK}\n~~~", "<!-- dark-army:work",
    "Nothing here."])
def test_a_quoted_fenced_or_cut_mark_is_no_work(words):
    got = _work(words)
    assert got is None or got["kind"] != "work"


def test_only_his_and_the_leads_chats_raise_the_card():
    assert _work(MARK, on=False) is None
    assert shape("agent", MARK) is None
    assert shape("user", MARK, False, chat_cards.Context(work=True)) is None
    assert shape("agent", MARK, True, chat_cards.Context(work=True)) is None


def test_a_question_comes_before_work_and_work_before_a_report():
    asked = f"{MARK}\n\n{chief.ASK_MARKER} Go?\n1. Yes\n2. No\n"
    assert _work(asked)["kind"] == "question"
    report = f"## Work done\n\nmerged as a12a456f\n{MARK}"
    assert _work(report)["kind"] == "work"
