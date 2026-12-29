"""The Scouting page's add line takes a second link while the first is still
being added (`docs/scouting.md`, *The pages*).

The daemon's add makes a card and starts it, worktree included, which takes
seconds. The add line used to hold itself for that time (Enter did nothing)
and the first reply then emptied the field, wiping a second link pasted in
the meantime. Both clients now empty the field as a link is sent, never hold
the add line on an add in flight and give a refused link back only to an
empty field.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAC = ROOT / "panel/Sources/BobPanel/ScoutingPane.swift"
PHONE = ROOT / "ios/BobPhone/ScoutingScreen.swift"


def _add_body(text: str) -> str:
    start = text.index("private func add()")
    end = text.index("\n    }\n", start)
    return text[start:end]


def _before_await(body: str) -> str:
    return body[: body.index("await ")]


def test_mac_add_empties_the_field_before_the_reply():
    body = _add_body(MAC.read_text())
    head = _before_await(body)
    assert 'page.link = ""' in head
    after = body[body.index("await "):]
    assert 'page.link = ""' not in after
    assert "page.link.isEmpty { page.link = url }" in after


def test_mac_add_line_is_not_held_by_a_write_in_flight():
    text = MAC.read_text()
    m = re.search(r"private var addDisabled: Bool \{(.*?)\}", text, re.S)
    assert m and "working" not in m.group(1)
    assert "page.working" not in _add_body(text)


def test_phone_add_empties_the_field_before_the_reply():
    body = _add_body(PHONE.read_text())
    head = _before_await(body)
    assert 'link = ""' in head
    assert "working" not in body
    assert "task?.cancel()" not in body
    after = body[body.index("await "):]
    assert 'link = ""' not in after
    assert "link.isEmpty { link = url }" in after


def test_phone_add_button_is_not_held_by_a_write_in_flight():
    text = PHONE.read_text()
    bar = text[text.index('LookWriteBar(prompt: "Paste an article link"'):]
    bar = bar[:bar.index("private func add()")]
    assert ".disabled(" not in bar and "sending" not in bar


def test_mac_pages_start_folded_and_open_on_a_click():
    text = MAC.read_text()
    body = text[text.index("private func sourceView"):
                text.index("private func heading(")]
    assert "page.openSources.contains(source.id)" in body
    assert "if isOpen {" in body and "ForEach(source.ideas)" in body
    assert ".onAppear {\n            page.openSources = []\n" in text
    state = (ROOT / "panel/Sources/BobPanel/ScoutingPageState.swift").read_text()
    assert "@Published var openSources: Set<String> = []" in state


def test_phone_pages_start_folded_and_open_on_a_tap():
    text = PHONE.read_text()
    # An article is its own page, and its ideas start folded.
    assert "ForEach(list.sources)" in text
    assert "@State private var expanded: Set<String> = []" in text
    assert "let open = expanded.contains(idea.key)" in text
    assert "if open { rest(idea) }" in text
