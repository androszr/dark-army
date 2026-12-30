"""Synthetic tests for Grok permission dialog choices."""
import json
from pathlib import Path

from dark_army_daemon.prompt_dialogs import grok_choice, grok_command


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


# --- the command in the dialog -----------------------------------------------

RECORDED = Path(__file__).parent / "fixtures" / "permission_dialogs"


def test_grok_command_reads_every_recorded_dialog():
    """`tools/permission_dialog_record.py` wrote each file from a live Grok."""
    files = sorted(RECORDED.glob("grok-*.txt"))
    assert len(files) >= 14
    for path in files:
        head, *screen = path.read_text(encoding="utf-8").splitlines()
        said = json.loads(head)
        assert grok_command(screen, said["cols"]) == (
            said["read"], said["why"]), path.name


def _with_command(*rows):
    return GROK_1_0_116.replace("  \u2503  \u2502 rm /tmp/grok-probe-file",
                                "\n".join(rows)).splitlines()


def test_grok_command_ignores_the_same_words_elsewhere():
    said = ("rm /tmp/grok-probe-file && rm -rf x", "")
    shown = "  \u2503  \u2502 " + said[0]
    # In chat above, in the description and in the always-allow row.
    chat = ["  \u2503  \u2502 rm /tmp/grok-probe-file", "  I will run it.", ""]
    screen = chat + _with_command(shown)
    screen = [line.replace("Remove the named scratchpad probe file",
                           "rm /tmp/grok-probe-file") for line in screen]
    assert grok_command(screen, 120) == said
    # A second box straight above the dialog leaves nothing to trust.
    boxed = GROK_1_0_116.splitlines()
    assert grok_command(boxed[:5] + [""] + boxed, 120) == (
        "rm /tmp/grok-probe-file", "")
    assert grok_command(boxed[:5] + boxed, 120) == ("", "no_dialog")


def test_grok_command_refuses_what_could_be_two_commands():
    row = "  \u2503  \u2502 "
    assert grok_command(_with_command(row + "ls", row + "rm x"), 80) == (
        "", "several")
    assert grok_command(_with_command(row + "ls", "  \u2503  \u2506 rm x"),
                        80) == ("", "several")
    assert grok_command(_with_command(row + "x" * 69), 80) == ("", "unclear")
    assert grok_command(_with_command(row + "rm a\\"), 80) == ("", "unclear")
    assert grok_command(_with_command(row + "rm a\u200bb"), 80) == ("", "unclear")
    assert grok_command(_with_command(row + "ls \u2026"), 80) == ("", "cut")
    assert grok_command(_with_command(row + "ls", "  \u2503  run this too"),
                        80) == ("", "no_dialog")
