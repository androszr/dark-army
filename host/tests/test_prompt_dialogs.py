"""Synthetic tests for Grok permission dialog choices."""
from pathlib import Path

from dark_army_daemon.prompt_dialogs import grok_choice


def test_allows_once():
    text = """\
Permission required
1. Allow once
2. Always allow
3. Reject once
"""
    assert grok_choice(text, "allow") == "1"


def test_rejects_once():
    text = """\
Permission required
1. Allow once
2. Always allow
3. Reject once
"""
    assert grok_choice(text, "deny") == "3"


def test_renumbered_options_are_matched_by_label():
    text = """\
Permission required
1. Always allow
2. Reject once
3. Allow once
"""
    assert grok_choice(text, "allow") == "3"
    assert grok_choice(text, "deny") == "2"


def test_always_allow_is_refused():
    text = """\
Permission required
1. Always allow: touch /tmp/file
2. Always allow
3. Reject once
"""
    assert grok_choice(text, "allow") is None


def test_missing_dialog_is_refused():
    assert grok_choice("No permission prompt is present.", "allow") is None


def test_duplicate_option_is_refused():
    text = """\
Permission required
1. Allow once
2. Allow once
3. Reject once
"""
    assert grok_choice(text, "allow") is None


def test_reads_the_real_screen_grid_rows():
    """The daemon hands over `vtgrid.Screen.text()`, a list of rows."""
    from dark_army_daemon.vtgrid import Screen

    screen = Screen(80, 24)
    screen.feed(b"Permission required\r\n1. Allow once\r\n"
                b"2. Always allow\r\n3. Reject once\r\n")
    assert grok_choice(screen.text(), "allow") == "1"
    assert grok_choice(screen.text(), "deny") == "3"


# --- Claude Code's pick-one free-text row ------------------------------------

from pathlib import Path

from dark_army_daemon.prompt_dialogs import (  # noqa: E402
    claude_own_words_row, claude_own_words_typed)

FIXTURES = Path(__file__).parent / "fixtures" / "ask_own_words"


def _fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_own_words_row_reads_the_recorded_dialogs():
    assert claude_own_words_row(_fixture("pick_one_focus_first.txt")) is False
    assert claude_own_words_row(_fixture("pick_one_focus_own_words.txt")) is True


def test_own_words_typed_reads_the_row_with_words_in_it():
    typed = _fixture("pick_one_own_words_typed.txt")
    assert claude_own_words_typed(typed, "hello there") is True
    # Words in the row replace its label: the row is no longer "shown".
    assert claude_own_words_row(typed) is None
    assert claude_own_words_typed(
        _fixture("pick_one_focus_own_words.txt"), "hello there") is False


def test_own_words_row_label_variant_and_other_pointer():
    assert claude_own_words_row(["  1. A", "› 2. Type something."]) is True
    assert claude_own_words_row(["  1. A", "  2. type something else"]) is False


def test_own_words_row_two_rows_or_none_is_none():
    assert claude_own_words_row(["❯ 1. Type something", "  2. Type something else"]) is None
    assert claude_own_words_row("Nothing to see here\n1. Allow once") is None
    assert claude_own_words_row([]) is None


def test_own_words_header_line_is_skipped():
    assert claude_own_words_row(["# claude 2.1.352 Type something else",
                                 "  1. A"]) is None


GROK_1_0_116 = """\
  ┃
  ┃  ›  Remove the named scratchpad probe file
  ┃  │ rm /tmp/grok-probe-file
  ┃  e edit pattern
  ┃
  ┃  1 (○) Always allow: rm /tmp/grok-probe-file
  ┃  3 (●) Yes, proceed
  ┃  4 (○) No, reject (type to add feedback)
  ┃  5 (○) Never allow: rm /tmp/grok-probe-file
  ┃    (○) Yes, and don't ask again for anything (always-approve mode)
  ┃
  1/5:select  │  Tab:next option  │  e:edit pattern  │  Ctrl+c:cancel
"""


def test_the_live_1_0_116_dialog_reads_its_once_only_rows():
    """Recorded from a real session on 26 Dec 2026 (path shortened)."""
    assert grok_choice(GROK_1_0_116, "allow") == "3"
    assert grok_choice(GROK_1_0_116, "deny") == "4"


def test_a_command_that_spells_the_allow_row_is_refused():
    spoofed = GROK_1_0_116.replace(
        "  ┃  e edit pattern", "  ┃  5 (○) Yes, proceed\n  ┃  e edit pattern")
    assert grok_choice(spoofed, "allow") is None


def test_words_elsewhere_on_a_changed_layout_never_make_a_choice():
    said = "2. Yes, proceed\n"
    reworded = said + GROK_1_0_116.replace("Yes, proceed", "Yes, make this edit")
    rebarred = "1. Yes, proceed\n" + GROK_1_0_116.replace("\u2503", "\u2502")
    for screen in (reworded, rebarred):
        assert grok_choice(screen, "allow") is None
        assert grok_choice(screen, "deny") is None
