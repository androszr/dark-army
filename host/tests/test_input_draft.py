"""Reading Claude Code's input box off the screen grid, and following the
person's keys (`input_draft.py`). The grids are the ones measured on Claude
Code 2.1.352 (`docs/pty-broker-contract.md`, *A draft keeps apart*)."""

import pytest

from dark_army_daemon import input_draft as draft
from dark_army_daemon.vtgrid import DEFAULT, Screen

DIM = 2
INV = 8
NBSP = "\u00a0"
ROWS = 12


def _run(text, attr=0):
    return [text, DEFAULT, DEFAULT, attr]


def _screen(cols, rows_by_y, cursor):
    screen = Screen(cols, ROWS)
    screen.restore({
        "cols": cols, "rows": ROWS,
        "rows_changed": [[y, runs] for y, runs in rows_by_y.items()],
        "cursor": list(cursor)})
    return screen


def _rule(cols, label=""):
    if not label:
        return [_run("─" * cols)]
    head = "─── " + label + " "
    return [_run(head + "─" * (cols - len(head)))]


def _box(cols, content, cursor_x=2, cursor_row=0, *, marker="❯",
         label="", above=None):
    """A box with the given content rows (each a list of runs, from column
    2), framed by two rules, on rows below `above`."""
    rows = {}
    above = list(above or [])
    for y, runs in enumerate(above):
        rows[y] = runs
    top = len(above)
    rows[top] = _rule(cols, label)
    for i, runs in enumerate(content):
        lead = _run(marker + NBSP) if i == 0 else _run("  ")
        rows[top + 1 + i] = [lead] + runs
    rows[top + 1 + len(content)] = _rule(cols)
    return _screen(cols, rows, (cursor_x, top + 1 + cursor_row))


def test_an_empty_box_is_empty():
    screen = _box(100, [[_run(" ", INV)]])
    assert draft.read(screen).state == draft.EMPTY


def test_a_draft_is_a_draft():
    cols = 100
    screen = _box(cols, [[_run("please look"), _run(" ", INV)]], 13)
    reading = draft.read(screen)
    assert reading.state == draft.DRAFT
    assert "please look" in reading.text


def test_the_caret_moved_into_the_draft():
    cols = 100
    screen = _box(cols, [[_run("ple"), _run("a", INV), _run("se")]], 5)
    assert draft.read(screen).state == draft.DRAFT


def test_a_one_letter_draft_under_the_caret():
    cols = 100
    screen = _box(cols, [[_run("a", INV)]], 2)
    assert draft.read(screen).state == draft.DRAFT


def test_several_lines():
    cols = 100
    screen = _box(cols, [[_run("first")], [_run("second"), _run(" ", INV)]],
                  8, 1)
    reading = draft.read(screen)
    assert reading.state == draft.DRAFT
    assert "first" in reading.text and "second" in reading.text


def test_a_box_taller_than_the_window():
    cols = 100
    rows = {y: [_run("  words of a long draft")] for y in range(5)}
    rows[5] = _rule(cols)
    screen = _screen(cols, rows, (4, 4))
    assert draft.read(screen).state == draft.DRAFT


def test_a_greyed_out_hint_is_not_a_draft():
    cols = 100
    screen = _box(cols, [[_run("P", INV), _run("ress up to edit", DIM),
                          _run(" "), _run("queued", DIM)]], 2)
    assert draft.read(screen).state == draft.EMPTY


def test_mid_turn_the_same_box():
    cols = 100
    screen = _box(cols, [[_run(" ", INV)]])
    screen.lines[1][0] = ("❯", 3, DEFAULT, 0)
    assert draft.read(screen).state == draft.EMPTY


def test_shell_mode_is_always_a_draft():
    cols = 100
    screen = _box(cols, [[_run(" ", INV)]], marker="!")
    assert draft.read(screen).state == draft.DRAFT


def test_history_recall_labels_the_top_rule():
    cols = 46
    screen = _box(cols, [[_run("old words"), _run(" ", INV)]], 11,
                  label="History 104/104")
    assert draft.read(screen).state == draft.DRAFT


def test_a_large_paste_placeholder():
    cols = 100
    screen = _box(cols, [[_run("[Pasted text #1 +30 lines]"),
                          _run(" ", INV)]], 28)
    assert draft.read(screen).state == draft.DRAFT


def test_a_picker_with_no_closing_rule_is_unread():
    cols = 100
    rows = {0: _rule(cols), 1: [_run("Select a model")],
            2: [_run("  1. Opus")]}
    screen = _screen(cols, rows, (2, 2))
    assert draft.read(screen).state == draft.UNREAD


def test_a_cursor_outside_the_box_is_unread():
    cols = 100
    screen = _box(cols, [[_run(" ", INV)]])
    screen._y = 5
    assert draft.read(screen).state == draft.UNREAD


def test_a_ruled_line_in_the_output_above_the_box():
    cols = 100
    above = [_rule(cols), [_run("a table row")], [_run("")]]
    screen = _box(cols, [[_run(" ", INV)]], above=above)
    assert draft.read(screen).state == draft.EMPTY


def test_a_following_row_that_is_not_indented_is_unread():
    cols = 100
    screen = _box(cols, [[_run("first")], [_run("x")]], 7)
    screen.lines[2][0] = ("z", DEFAULT, DEFAULT, 0)
    assert draft.read(screen).state == draft.UNREAD


def test_spaces_alone_are_empty():
    cols = 100
    screen = _box(cols, [[_run("    "), _run(" ", INV)]], 6)
    assert draft.read(screen).state == draft.EMPTY


def test_a_blank_screen_is_unread():
    cols = 100
    assert draft.read(Screen(cols, ROWS)).state == draft.UNREAD


# --- keys ---------------------------------------------------------------


def _keys(*chunks):
    keys, now = None, 1.0
    for chunk in chunks:
        keys = draft.after_keys(keys, chunk, now)
        now += 0.01
    return keys


def test_a_printable_key_opens():
    keys = _keys(b"a")
    assert keys.open and keys.at == 1.0


def test_backspace_keeps_it_open():
    assert _keys(b"ab", b"\x7f").open


def test_enter_closes():
    assert not _keys(b"ab", b"\r").open


def test_enter_inside_a_paste_does_not_close():
    assert _keys(b"\x1b[200~one\rtwo\x1b[201~").open


def test_anything_inside_a_paste_opens():
    assert _keys(b"\x1b[200~\x1b[201~") is not None
    assert _keys(b"\x1b[200~\r\x1b[201~").open


@pytest.mark.parametrize("key", [b"\x15", b"\x03"])
def test_kill_line_and_ctrl_c_close(key):
    assert not _keys(b"ab", key).open


@pytest.mark.parametrize("key", [b"\x1b", b"\x1b[A", b"\x1bOB"])
def test_a_lone_escape_and_arrows_are_keys_but_not_words(key):
    keys = _keys(key)
    assert keys is not None and keys.at == 1.0 and not keys.open


@pytest.mark.parametrize("report", [
    b"\x1b[I", b"\x1b[O", b"\x1b[<0;10;5M", b"\x1b[<0;10;5m",
    b"\x1b[M !!", b"\x1b[12;40R", b"\x1b[?62;22c", b"\x1b[>0;95;0c",
    b"\x1b]11;rgb:0000/0000/0000\x07", b"\x1bP1+r\x1b\\",
])
def test_terminal_reports_change_nothing(report):
    before = _keys(b"a", b"\r")
    after = draft.after_keys(before, report, 9.0)
    assert after.at == before.at and after.open == before.open


def test_a_report_split_from_its_first_byte_is_not_words():
    keys = _keys(b"\x1b", b"[I")
    assert not keys.open


def test_words_typed_after_an_escape_much_later_are_words():
    keys = draft.after_keys(None, b"\x1b", 1.0)
    assert draft.after_keys(keys, b"[x", 9.0).open


# --- comparing ------------------------------------------------------------


def test_same_words_ignores_how_they_wrapped():
    assert draft.same_words("hello  wor\nld", "hello world")
    assert not draft.same_words("hello there", "hello world")
    assert not draft.same_words("", "")


def test_a_tall_box_shows_a_piece_of_the_words():
    own = "one two three four five six seven eight nine ten eleven twelve"
    assert draft.same_words(own[8:], own)
    assert not draft.same_words("three four", own)


@pytest.mark.parametrize("words", [
    "go on to step 3"])
def test_the_suggested_next_prompt_is_not_a_draft(words):
    """Measured on Claude Code 2.1.352 at 100 columns: the suggestion (and a
    fresh session's placeholder) is wholly dim, the cursor at column 2, and
    no cell is inverse."""
    rule = [["─" * 100, 244, DEFAULT, 0]]
    screen = _screen(100, {0: rule,
                           1: [_run("❯" + NBSP), _run(words, DIM)],
                           2: rule}, (2, 1))
    assert draft.read(screen).state == draft.EMPTY


# --- what a typed line's check reads off the box ---------------------------------

_RULE = "\u2500" * 100
_HINT = "  Send or clear your message to answer \u00b7 ctrl+s to stash"


def _grid(rows, cursor):
    screen = Screen(100, 40)
    screen.feed("\x1b[2J\x1b[H" + "\r\n".join(rows)
                + f"\x1b[{cursor[1] + 1};{cursor[0] + 1}H")
    return screen


def test_a_swallowed_enter_shows_as_one_line_break():
    reading = draft.read(_grid(
        [_RULE, "\u276f\u00a0a short line", "", _RULE], (2, 2)))
    assert (reading.state, reading.breaks, reading.partial) == (
        "draft", 1, False)


def test_words_with_no_break_and_a_cursor_at_the_edge():
    assert draft.read(_grid(
        [_RULE, "\u276f\u00a0a short line", _RULE], (14, 1))).breaks == 0
    wrapped = draft.read(_grid(
        [_RULE, "\u276f\u00a0" + "x" * 97, "", _RULE], (2, 2)))
    assert wrapped.breaks is None


def test_words_and_a_paste_placeholder():
    reading = draft.read(_grid(
        [_RULE, "\u276f\u00a0the start of it",
         "  and on [Pasted text #1 +1 line]", _RULE], (34, 2)))
    assert reading.state == "draft"
    assert draft.fold(reading.text).endswith("[Pastedtext#1+1line]")


def test_a_box_whose_top_has_scrolled_off_is_partial():
    screen = Screen(100, 4)
    screen.feed("\x1b[2J\x1b[H  end of the words\r\n" + _RULE + "\x1b[1;19H")
    assert draft.read(screen).partial is True


@pytest.mark.parametrize("dialog", [
    ["Ask \u00b7 Pick", "Which one?", "  1. Alpha", "  2. Beta",
     "  3. Type something else", ""],
], ids=["question"])
def test_a_dialog_above_waiting_words_leaves_the_box_readable(dialog):
    """Measured on Claude Code 2.1.352: the dialog is drawn above the box, the
    words still read, and only the hint says an answer is wanted."""
    rows = dialog + [_HINT, "", _RULE,
                     "\u276f\u00a0waiting words here, not sent yet", _RULE,
                     "  \u23f8 manual mode on"]
    screen = _grid(rows, (34, len(dialog) + 3))
    assert draft.read(screen).text == "waiting words here, not sent yet"
    assert draft.answer_hint(screen) is True


def test_no_hint_over_an_ordinary_box():
    assert draft.answer_hint(_grid(
        ["some reply", "", _RULE, "\u276f\u00a0words", _RULE], (7, 3))) is False
    # An offer's words quoted in a reply, or typed in the box, are no window;
    # nor is an unread screen with no footer.
    quoted = ["Teach auto mode about your environment?",
              "  enter to confirm \u00b7 esc to cancel"]
    above = _grid(quoted + [_RULE, "\u276f\u00a0", _RULE], (2, 3))
    typed = _grid([_RULE, "\u276f\u00a0" + " ".join(quoted), _RULE], (90, 1))
    bare = _grid([_RULE, "Teach auto mode about your environment?"], (2, 1))
    assert draft.window_over_box(above) == ""
    assert draft.window_over_box(typed) == ""
    assert draft.window_over_box(bare) == ""
    # A narrow screen wraps the footer: still the window, still the offer.
    listed = paint(Screen(40, 40), (
        ["\u2594" * 40, "  Select model", "", "  \u276f 1. Default", "",
         "  Press enter to confirm or esc", "  to close"], (2, 3)))
    offered = paint(Screen(33, 40), (
        ["\u2500" * 33, "  Teach auto mode about your",
         "  environment?", "", "  \u276f 1. Yes", "    2. Not now",
         "    3. Don't show again", "",
         "  enter to confirm \u00b7 esc to", "  cancel"], (2, 4)))
    assert draft.window_over_box(listed) == "other"
    assert draft.offer_screen(offered) == 1
    # A box an update redrew under the windows' own rule is still a box.
    redrawn = _grid(["\u2594" * 100, "\u276f\u00a0words", "\u2594" * 100,
                     "  ? for shortcuts"], (7, 1))
    assert draft.read(redrawn).state == draft.UNREAD
    assert draft.window_over_box(redrawn) == ""
    # The transcript's words quoted above a readable box are only words.
    told = _grid([_RULE, "  Showing detailed transcript", _RULE,
                  "\u276f\u00a0", _RULE], (2, 3))
    assert draft.window_over_box(told) == ""
    # A notice on the offer's edge: a window, and nobody presses in it.
    rows, at = offer_two(100)
    edged = paint(Screen(100, 40), ([_edge(100)] + rows[1:], at))
    assert draft.window_over_box(edged) == "other"
    assert draft.offer_screen(edged) == 0
    # The words themselves may quote it.
    assert draft.answer_hint(_grid(
        [_RULE, "\u276f\u00a0" + _HINT.strip(), _RULE], (60, 1))) is False


def test_fold_ignores_space_and_invisible_characters():
    assert draft.fold("a \u200bb\u00a0c\n") == "abc"
    assert draft.fold("e\u0301") == draft.fold("\u00e9")


@pytest.mark.parametrize("above,asking", [
    ("Send or clear your message before you go, the reply said.", False),
    ("  Send or clear your message to an\u2026", True),
    ("  Send or clear your message to answer \u00b7", True),
])
def test_the_hint_is_known_by_its_shape(above, asking):
    screen = _grid([above, "", _RULE, "\u276f\u00a0words", _RULE], (7, 3))
    assert draft.answer_hint(screen) is asking


def test_a_hint_cut_off_at_the_right_edge_counts():
    screen = Screen(34, 10)
    screen.feed("\x1b[2J\x1b[H  Send or clear your message to an\r\n\r\n"
                + "\u2500" * 34 + "\r\n\u276f\u00a0words\r\n"
                + "\u2500" * 34 + "\x1b[4;8H")
    assert draft.answer_hint(screen) is True


@pytest.mark.parametrize("cols,hint,notice", [
    # ctrl+s unbound: the sentence with nothing after it.
    (100, ["  Send or clear your message to answer"],
     ["        ⚠ Claude Sonnet 4.5 was retired on November 30, 2026."]),
    # A notice between the hint and the box: the hint five rows above the rule.
    (32, ["  Send or clear your message to…"],
     ["  ⚠ Claude Sonnet 4.5 was", "  retired on November 30,",
      "  2026. Consider switching to", "  a newer model."]),
    # The matched words themselves cut.
    (28, ["  Send or clear your messag…"],
     ["  ⚠ Claude Sonnet 4.5 was", "  retired on November 30,",
      "  2026. Consider switching", "  to a newer model."]),
])
def test_the_hint_on_the_real_screens(cols, hint, notice):
    """Measured on Claude Code 2.1.352, 27 Dec 2026."""
    rule = "─" * cols
    rows = ["Do you want to proceed?", "  1. Yes", "  3. No",
            *hint, *notice, rule, "❯ waiting words here", rule]
    screen = Screen(cols, 40)
    screen.feed("\r\n".join(rows))
    screen.feed(f"\x1b[{len(rows) - 1};21H")
    assert draft.answer_hint(screen)


_QUOTE = "  Send or clear your message to answer the prompt, it said"


@pytest.mark.parametrize("above,expected", [
    ([_QUOTE, "  1. Yes", "  3. No", "", _HINT], True),
    ([_QUOTE, _HINT], True),
    ([_QUOTE], False),
])
def test_quoted_text_above_the_hint_does_not_hide_it(above, expected):
    rows = [*above, _RULE, "❯ waiting words here", _RULE]
    assert draft.answer_hint(_grid(rows, (20, len(rows) - 2))) is expected


# --- a window of Claude Code's own over the box --------------------------------

_TITLE = "Teach auto mode about your environment?"


def offer_one(cols):
    """The offer's first screen, the box drawn below it: the rows and the
    cursor. Its choices and footer as measured on 2.1.352, 28 Dec 2026."""
    rule = "\u2500" * cols
    title = ([_TITLE] if cols >= 60
             else ["Teach auto mode about your", "environment?"])
    about = (["Auto mode works better when it knows your environment. "
              "Takes about a minute."] if cols >= 90 else
             ["Auto mode works better when it knows",
              "your environment. Takes about a", "minute."])
    head = [rule, *("  " + t for t in title), "",
            *("  " + t for t in about), ""]
    rows = head + ["  \u276f 1. Yes", "    2. Not now",
                   "    3. Don't show again", "",
                   "  enter to confirm \u00b7 esc to cancel", "",
                   rule, "\u276f\u00a0", rule]
    return rows, (2, len(head))


def offer_two(cols):
    """Its second screen, as recorded from the real program."""
    top = ["\u2594" * cols]
    if cols >= 60:
        rows = top + [
            "  " + _TITLE, "",
            "  Claude Code reads this project, your recent Claude sessions,",
            "  and optionally your shell history and other repositories.", "",
            "    How you use Claude here     Mixed",
            "  \u276f Also scan shell history     on",
            "    Also scan your other repos  off", "", "    Continue", "",
            "  \u2191/\u2193 to navigate \u00b7 space to toggle \u00b7 esc to cancel"]
    else:
        rows = top + [
            "  Teach auto mode about your", "  environment?", "",
            "  Claude Code reads this project, your",
            "  recent Claude sessions, and", "  optionally your shell history.", "",
            "    How you use Claude here", "      Mixed",
            "  \u276f Also scan shell history", "      on",
            "    Also scan your other repos", "      off", "",
            "    Continue", "", "  space to toggle \u00b7 esc to cancel"]
    cursor = next(y for y, r in enumerate(rows) if "\u276f" in r)
    return rows, (2, cursor)


def permission_prompt(cols):
    rows = ["\u2500" * cols, " Bash command", " Run shell command",
            "\u254c" * cols, " python3 -c 'print(1)'", "\u254c" * cols,
            " Do you want to proceed?", " \u276f No", "   Yes",
            " tab to amend \u00b7 esc to cancel"]
    return rows, (1, 7)


def model_list(cols):
    rows = ["\u2594" * cols, "  Select model", "",
            "    1. Default (recommended)", "  \u276f 2. Opus", "",
            "  enter to save \u00b7 esc to cancel"]
    return rows, (2, 4)


def close_list(cols):
    rows = ["\u2500" * cols, "  Permissions  Allow  Ask  Deny", "",
            "  \u2315 Search", "",
            "  \u2191\u2193 to navigate \u00b7 enter to select \u00b7 esc to close"]
    return rows, (4, 3)


def _edge(cols, notice="Kept model as Sonnet 4.5"):
    """A window's upper rule with a passing notice written into it."""
    return "\u2594" * (cols - len(notice) - 3) + f" {notice} \u2594"


def noticed_list(cols):
    """A status list opened just after another window closed, cut off by the
    bottom of the terminal: no footer."""
    rows = [_edge(cols), "  Status  Config  Stats", "",
            "  Version: 2.1.352", "  Model: Opus", "  \u2193"]
    return rows, (2, 1)


def transcript(cols):
    """The full transcript: its own line under a plain rule, wrapped on a
    narrow screen; at 60 columns, its `?` list."""
    under = {
        120: ["  Showing detailed transcript \u00b7 ctrl+o to toggle \u00b7 "
              "? for shortcuts      verbose"],
        33: ["  Showing detailed transcr\u2026verbos", "  e"],
        60: ["  q/ctrl+o to exit", "  / to search"],
    }[cols]
    rows = ["  some reply", "\u2500" * cols, *under]
    return rows, (0, len(rows) - 1)


def history_search(cols):
    """Ctrl-R in a small terminal: the footer is cut off."""
    rows = ["\u2500" * cols, "  Search prompts", "",
            "  \u2315 Filter history\u2026", "", "  2m ago  an earlier prompt"]
    return rows, (4, 3)


def paint(screen, drawn):
    """Draw one of the windows above on `screen`."""
    rows, (x, y) = drawn
    screen.feed("\x1b[2J\x1b[H" + "\r\n".join(rows)
                + f"\x1b[{y + 1};{x + 1}H")
    return screen


@pytest.mark.parametrize("window,widths,word", [
    (offer_one, (120, 40), "offer"), (offer_two, (120, 40), "offer"),
    (permission_prompt, (100,), "other"), (close_list, (100,), "other"),
    (noticed_list, (100, 46), "other"), (transcript, (120, 33, 60), "other"),
    (history_search, (100,), "other"),
], ids=["offer", "its second screen", "permission", "esc to close",
        "a notice on its edge", "the transcript", "the history search"])
def test_a_window_over_the_box_is_known(window, widths, word):
    for cols in widths:
        screen = paint(Screen(cols, 40), window(cols))
        assert draft.read(screen).state == draft.UNREAD
        assert draft.window_over_box(screen) == word, cols
