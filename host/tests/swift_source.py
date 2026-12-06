"""Reading Swift source in the byte-pin tests: one copy of the helpers the
phone-copy pins share (`test_the_phone_copy_is_written_exactly_as_the_panels`
in `test_board_rows.py`, `test_card_merge_rule.py`, `test_card_sections.py`,
`test_card_timeline.py`, `test_composer_phase.py` and `test_detail_tabs.py`).

Not a test module: no `test_` prefix, so pytest never collects it. Its own
tests are `test_swift_source.py`.
"""
from __future__ import annotations

import re
from pathlib import Path


def read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    text = path.read_text()
    assert text.strip(), f"empty file: {path}"
    return text


def block(text: str, start: str) -> str:
    """The braces-balanced block that opens at the first `start`."""
    assert start in text, f"missing block: {start!r}"
    i = text.index(start)
    depth = 0
    for j in range(i, len(text)):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                found = text[i : j + 1]
                assert len(found) > len(start), f"empty block: {start!r}"
                return found
    raise AssertionError(f"unbalanced block at {start!r}")


def code(text: str) -> str:
    """`text` with its comments removed, so a pin judges code and not prose."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(line.split("//")[0] for line in text.splitlines())


def squashed(text: str) -> str:
    return " ".join(code(text).split())
