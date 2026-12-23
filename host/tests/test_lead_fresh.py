"""The pure rules of a Lead's fresh start and close (`lead_fresh.py`)."""

from __future__ import annotations

import pytest

from dark_army_daemon import chief, lead_fresh as lf


@pytest.mark.parametrize("why", ["person", "question", "card", "watch",
                                 "restart", "moving"])
def test_every_reason_blocks_a_fresh_start(why):
    assert lf.block({why: True}) == why


def test_nothing_held_does_not_block_a_fresh_start():
    assert lf.block({}) == ""
    assert lf.block({"cards": True, "permission": 3, "timer": True,
                     "line": True}) == ""          # cards survive a clear


@pytest.mark.parametrize("why", list(lf.REST_ORDER))
def test_every_row_keeps_a_lead_open(why):
    assert lf.rest_block({why: True}) == why


def test_nothing_held_lets_a_lead_close():
    assert lf.rest_block({}) == ""


def test_a_standing_reason_wins_over_a_passing_one():
    assert lf.block({"watch": True, "person": True}) == "person"
    assert lf.block({"restart": True, "card": True}) == "card"
    assert set(lf.STANDING).isdisjoint(lf.PASSING)


@pytest.mark.parametrize("data", [
    "\x1b[I", "\x1b[O",                              # focus reports
    "\x1b[<0;12;5M", "\x1b[<0;12;5m", "\x1b[M !!",   # mouse
    "\x1b[12;40R", "\x1b[?62;22c",                   # cursor, attributes
    "\x1b]11;rgb:0000/0000/0000\x07", "\x1bP1$r0m\x1b\\",
    "\x1b[A", "\x1bOB", "\x15", "\x03", "", "\x1b",
])
def test_terminal_replies_are_not_typing(data):
    assert not lf.is_person_typing(data)
    assert not lf.is_person_typing(data.encode())


@pytest.mark.parametrize("data", [
    "a", "hello", "\r", "\n", "\x1b[Ax", "\x1b[200~pasted\x1b[201~",
    "\x1b[I\r", " ",
])
def test_a_letter_and_enter_are_typing(data):
    assert lf.is_person_typing(data)


def test_the_handover_keeps_to_its_length_with_many_cards_and_a_long_note():
    cards = [(f"A card with a rather long title number {i}" * 3,
              f"{i:08d}", "In progress") for i in range(24)]
    text = lf.handover_text(cards, "waiting " * 600)
    assert len(text) <= lf.HANDOVER_CHARS
    assert text.startswith(lf.HANDOVER_HEAD) and "and 12 more on the board" in text
    assert "Reply Ready and end your turn" in text and "\n" not in text


def test_the_handover_carries_the_report_without_cards():
    text = lf.handover_text([], "Shipped X.\nNothing open.")
    assert "Shipped X. Nothing open." in text and "\n" not in text


def test_nothing_to_say_is_no_handover():
    assert lf.handover_text([], "  ") == ""


@pytest.mark.parametrize("raw", [None, 3, "x", [], {"main": "junk"},
                                 {1: {}}, {"": {}}])
def test_damaged_leads_read_as_empty(raw):
    assert lf.clean_leads(raw) == {}


def test_a_damaged_lead_field_takes_its_default():
    got = lf.clean_leads({"main": {"typed_at": "soon", "handed_at": 5,
                                   "note": 7, "future": 1}})["main"]
    assert got["typed_at"] == 0.0 and got["handed_at"] == 5.0
    assert got["note"] == "" and "future" not in got


@pytest.mark.parametrize("raw", [None, 3, [], {"Nobody": "x"}, {"Bravo": 4}])
def test_damaged_rested_reads_as_empty(raw):
    assert lf.clean_rested(raw) == {}


def test_leads_and_rested_round_trip_through_the_lines_file(tmp_path):
    path = tmp_path / "lines.json"
    chief.save_lines(path, {"leads": {"main": lf.new_record("h")},
                            "rested": {"Bravo": "done"},
                            "queued": {"main": [{"text": "a", "new_job": True}]}})
    got = chief.load_lines(path)
    assert got["leads"]["main"]["terminal"] == "h"
    assert got["rested"] == {"Bravo": "done"}
    assert got["queued"]["main"][0]["new_job"] is True


def test_an_older_file_reads_with_nothing_of_the_new(tmp_path):
    path = tmp_path / "lines.json"
    path.write_text('{"v": 1, "queued": {"main": [{"text": "a"}]}}')
    got = chief.load_lines(path)
    assert got["leads"] == {} and got["rested"] == {}
    assert got["queued"]["main"][0]["new_job"] is False


def test_the_body_of_a_hand_off_loses_the_standing_words():
    text = chief.delegation_text("mission", "fix the sidebar")
    assert chief.delegation_body(text) == "fix the sidebar"
    text = chief.replacing_text("mission", "undo it")
    assert chief.delegation_body(text) == "undo it"


def test_a_held_line_names_the_wait():
    assert chief.held_short("fresh") != chief.held_short("turn")
    assert chief.held_short("note") != chief.held_short("turn")
