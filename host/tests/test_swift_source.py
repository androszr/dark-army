"""The shared Swift-reading helpers behind the phone-copy byte pins
(`tests/swift_source.py`). A helper that quietly answered too much or too
little would let every pin built on it pass on nothing, so each is held here
to what it must refuse as well as what it must find.
"""
from __future__ import annotations

import pytest

from tests.swift_source import block, code, read, squashed

SOURCE = """\
import Foundation

enum Fold {
    static func outer(_ n: Int) -> Int {
        if n > 0 { return n }  // returns early
        return 0
    }
}

enum Empty {}
"""


def test_block_balances_nested_braces():
    found = block(SOURCE, "enum Fold {")
    assert found.startswith("enum Fold {")
    assert found.endswith("}\n}")
    assert "enum Empty" not in found


@pytest.mark.parametrize("text, start, words", [
    (SOURCE, "enum Missing {", "missing block"),
    (SOURCE, "enum Empty {}", "empty block"),
    ("enum Open { if x {", "enum Open {", "unbalanced block"),
], ids=["missing", "empty", "unbalanced"])
def test_block_refuses_what_it_cannot_find_whole(text, start, words):
    with pytest.raises(AssertionError, match=words):
        block(text, start)


def test_code_strips_both_comment_kinds():
    text = "let a = 1 // trailing\n/* one\n two */let b = 2\n"
    stripped = code(text)
    assert "trailing" not in stripped
    assert "one" not in stripped and "two" not in stripped
    assert "let a = 1" in stripped and "let b = 2" in stripped


def test_squashed_equates_comments_and_whitespace_only():
    one = "enum A {\n    static let x = 1 // why\n}\n"
    two = "enum A { /* note */\n  static   let x = 1\n}"
    assert squashed(one) == squashed(two)


def test_squashed_separates_a_one_literal_change():
    # Anti-vacuous: a pin built on `squashed` must still see a real edit.
    one = "enum A { static let x = 1 }"
    two = "enum A { static let x = 2 }"
    assert squashed(one) != squashed(two)


def test_read_refuses_a_missing_or_empty_file(tmp_path):
    with pytest.raises(AssertionError, match="missing file"):
        read(tmp_path / "Nope.swift")
    empty = tmp_path / "Empty.swift"
    empty.write_text("  \n")
    with pytest.raises(AssertionError, match="empty file"):
        read(empty)
    whole = tmp_path / "Whole.swift"
    whole.write_text(SOURCE)
    assert read(whole) == SOURCE
