"""Card codes become card names on the way to the screen
(`dark_army_daemon/chat_names.py`): the rule, its refusals, and the short-id
lookup that says when two cards share a code."""

from __future__ import annotations

import pytest

from dark_army_daemon import chat_names
from dark_army_daemon.board import BoardStore

ID = "3751d995" + "a" * 24
TITLE = "A card agent's question goes to its Lead first"
OTHER_ID = "45dd2ac1" + "b" * 24
OTHER = "Count every agent's wake-ups"
TRICKY_ID = "c0ffee11" + "c" * 24
TRICKY = "Follow up on 45dd2ac1"
NAMES = {
    ID: TITLE, "3751d995": TITLE, OTHER_ID: OTHER, "45dd2ac1": OTHER,
    TRICKY_ID: TRICKY, "c0ffee11": TRICKY, "12345678": "Digits only",
    "deadbeef": "Letters only",
}


def names(text):
    return chat_names.card_names(text, NAMES.get)


def test_the_screenshot_question():
    got = names("The start queue is full at eight, so 3751d995 can't get in. "
                "What should we do?")
    assert got == (f'The start queue is full at eight, so "{TITLE}" can\'t '
                   "get in. What should we do?")


@pytest.mark.parametrize("code", ["3751d995", ID])
def test_eight_and_thirty_two_characters(code):
    assert names(f"Start {code} now.") == f'Start "{TITLE}" now.'


@pytest.mark.parametrize("text", [
    "Start 9999abcd now.",                       # unknown
    "Start 3751d995a now.",                      # nine characters
    "Start 3751d99 now.",                        # seven
    "Start x3751d995 now.",                      # inside a longer word
    "Start 3751d995_x now.",
    "Branch 3751d995-queue-names.",
    "See commit 3751d995 for it.",
    "It was merged as `3751d995`.",
    "Open https://example.test/3751d995 now.",
    "Open cards/3751d995 now.",
    "The file 3751d995.md is there.",
    "Wait 12345678 ticks.",                      # digits only
    "The deadbeef marker.",                      # letters only
])
def test_left_alone(text):
    assert names(text) == text


def test_the_word_card_lets_digits_or_letters_through():
    assert names("card 12345678 waits") == 'card "Digits only" waits'
    assert names("Card deadbeef waits") == 'Card "Letters only" waits'


def test_a_code_two_cards_share_is_left_alone():
    assert chat_names.card_names("Start 3751d995.", lambda c: None) == \
        "Start 3751d995."


@pytest.mark.parametrize("text,want", [
    (f'"{TITLE}" (3751d995) waits', f'"{TITLE}" waits'),
    (f"**{TITLE}** (card 3751d995) waits", f"**{TITLE}** waits"),
    (f"{TITLE.upper()} 3751d995.", f"{TITLE.upper()}."),
    (f'card 3751d995 "{TITLE}" waits', f'"{TITLE}" waits'),
    (f"3751d995 ({TITLE}) waits", f"({TITLE}) waits"),
    (f"\u201c{TITLE}\u201d [`3751d995`] waits",
     f"\u201c{TITLE}\u201d waits"),
])
def test_a_title_beside_the_code_leaves_only_the_title(text, want):
    assert names(text) == want


def test_backticks_around_only_the_code_go_with_it():
    assert names("Start `3751d995` now") == f'Start "{TITLE}" now'
    assert names("Run `start 3751d995` now") == f'Run `start "{TITLE}"` now'


def test_two_cards_in_one_sentence():
    assert names("3751d995 waits on 45dd2ac1.") == \
        f'"{TITLE}" waits on "{OTHER}".'


def test_a_swapped_title_is_not_searched_again():
    assert names("Start c0ffee11 now") == f'Start "{TRICKY}" now'


def test_a_title_is_drawn_as_one_plain_line():
    got = chat_names.card_names("card 3751d995", lambda c: "a\nb\x07\u2028c")
    assert got == 'card "a b c"'


def test_codes_in_names_every_candidate_in_order():
    assert chat_names.codes_in(
        "45dd2ac1 then `3751d995`, commit c0ffee11", "", None) == [
            "45dd2ac1", "3751d995"]


def test_garbage_never_raises():
    for junk in (None, "", 7, object()):
        assert chat_names.card_names(junk, NAMES.get) == str(junk or "")


def test_the_store_lookup_says_when_two_cards_share_a_code(tmp_path):
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    try:
        def card(title, ident):
            made, detail = store.create({"title": title, "root": "/tmp/p",
                                         "project": "p"})
            assert made, detail
            store._conn.execute("UPDATE cards SET id = ? WHERE id = ?",
                                (ident, made["id"]))
            store._conn.commit()

        card("One", ID)
        card("Two", "abcd1234" + "1" * 24)
        card("Three", "abcd1234" + "2" * 24)
        got = store.cards_by_codes(
            ["3751d995", ID, "abcd1234", "abcd1234" + "2" * 24, "9999abcd",
             "not a code%"])
        assert got["3751d995"]["title"] == "One"
        assert got[ID]["id"] == ID
        assert got["abcd1234"] is None
        assert got["abcd1234" + "2" * 24]["title"] == "Three"
        assert "9999abcd" not in got and "not a code%" not in got
        assert store.cards_by_codes([]) == {}
    finally:
        store.close()


@pytest.mark.parametrize("text,want", [
    ('"Queue names" (**3751d995**) waits', '"Queue names" waits'),
    ("Queue names (**card 3751d995**) waits", "Queue names waits"),
    ('card **3751d995** "Queue names" waits', '"Queue names" waits'),
    ('"Queue names" **(3751d995)** waits', '"Queue names" waits'),
])
def test_bold_beside_the_title_goes_with_the_code(text, want):
    lookup = {"3751d995": "Queue names"}.get
    assert chat_names.card_names(text, lookup) == want
    # A chat's briefing row drops the stars first; both surfaces must agree.
    row = chat_names.card_names(text.replace("**", ""), lookup)
    assert row == want.replace("**", "")


def test_bold_stays_round_a_name_put_in():
    lookup = {"3751d995": "Queue names", "12345678": "Digits"}.get
    assert chat_names.card_names("Ship **3751d995**", lookup) == \
        'Ship **"Queue names"**'
    assert chat_names.card_names("card **12345678**", lookup) == \
        'card **"Digits"**'
