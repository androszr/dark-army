"""`card_line_notes`: the pure rules for notes left on a card's changed lines
(`docs/card-worktrees.md`, *Notes on changed lines*)."""
import pytest

from dark_army_daemon import card_line_notes as cln

TIP = "abcdef1234567890"


def _note(**kw):
    note = {"path": "host/x.py", "side": "new", "line": 42, "text": "rename"}
    note.update(kw)
    return note


def test_clean_keeps_order_and_collapses_whitespace():
    kept, why = cln.clean([_note(text="  rename \n this\t "),
                           _note(path="b.py", line=3, text="second")], TIP)
    assert why == ""
    assert [n["path"] for n in kept] == ["host/x.py", "b.py"]
    assert kept[0]["text"] == "rename this"
    assert kept[0]["tip"] == TIP


def test_a_note_keeps_its_own_valid_tip():
    kept, _ = cln.clean([_note(tip="1234567")], TIP)
    assert kept[0]["tip"] == "1234567"
    kept, _ = cln.clean([_note(tip="zz")], TIP)
    assert kept[0]["tip"] == TIP


@pytest.mark.parametrize("notes, refusal", [
    ([], cln.EMPTY_REFUSAL),
    ("nope", cln.EMPTY_REFUSAL),
    (None, cln.EMPTY_REFUSAL),
    ([_note()] * 21, cln.TOO_MANY_REFUSAL),
])
def test_clean_refuses_a_bad_list(notes, refusal):
    assert cln.clean(notes, TIP) == ([], refusal)


@pytest.mark.parametrize("bad", [
    _note(path="/etc/passwd"),
    _note(path="../x.py"),
    _note(path="a/../x.py"),
    _note(path="a\x00b"),
    _note(path=""),
    _note(path="x" * 301),
    _note(side="both"),
    _note(line=0),
    _note(line=-1),
    _note(line=True),
    _note(line="4"),
    _note(line=1_000_001),
    _note(text="   "),
    _note(text="x" * 501),
    _note(text="a\x07b"),
    _note(text=5),
    "not a dict",
])
def test_clean_refuses_a_bad_note(bad):
    assert cln.clean([bad], TIP) == ([], cln.BAD_NOTE_REFUSAL)


@pytest.mark.parametrize("tip", ["", "abc", "ABCDEFG!", None, "g" * 10, "a" * 41])
def test_clean_refuses_a_bad_tip(tip):
    assert cln.clean([_note()], tip) == ([], cln.BAD_NOTE_REFUSAL)


def test_a_note_of_exactly_the_limits_is_kept():
    kept, why = cln.clean([_note(text="x" * 500, path="p" * 300,
                                 line=1_000_000)], TIP)
    assert why == "" and len(kept) == 1


def test_compose_line_is_one_line_naming_each_location_and_note():
    kept, _ = cln.clean([
        _note(text="rename"),
        _note(path="panel/Y.swift", side="old", line=10, text="why")], TIP)
    line = cln.compose_line(kept)
    assert all(ord(c) >= 32 for c in line)
    assert line.startswith("Review notes")
    assert "host/x.py:42 — rename" in line
    assert "panel/Y.swift (removed line 10) — why" in line
    assert line.count(TIP[:8]) == 1


def test_compose_line_names_each_commit_when_tips_differ():
    kept, _ = cln.clean([_note(tip="1111111"), _note(line=2, tip="2222222")],
                        TIP)
    line = cln.compose_line(kept)
    assert "(at 1111111)" in line and "(at 2222222)" in line
    assert "(commit" not in line


def test_prompt_block_is_empty_for_none_and_lists_each_note():
    assert cln.prompt_block([]) == ""
    kept, _ = cln.clean([_note(), _note(line=7, text="two")], TIP)
    block = cln.prompt_block(kept)
    assert block.startswith("\n\nReview notes on this card's changes")
    assert block.count("\n- ") == 2
    assert "host/x.py:7 — two" in block
    assert TIP[:8] in block


def test_the_thread_sentences_count_in_the_right_number():
    assert "1 review note is waiting" in cln.queued_thread_note(1)
    assert "3 review notes are waiting" in cln.queued_thread_note(3)
    assert cln.delivered_thread_note(1).startswith("1 waiting review note ")
    assert cln.delivered_thread_note(2).startswith("2 waiting review notes ")


def test_the_module_has_no_route_to_a_terminal():
    import inspect
    src = inspect.getsource(cln)
    for word in ("send_text", "_steer(", "session_io", "import daemon"):
        assert word not in src
