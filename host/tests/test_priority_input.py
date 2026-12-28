# host/tests/test_priority_input.py
"""The priority box says what is wrong while it is typed, on both surfaces.

`PriorityInput` is the panel's restatement of `board.normalise_priority` —
empty is fine, otherwise ASCII digits from 0 to 100 — so the sentence
beside the box and the daemon's refusal cannot disagree. The phone carries
a byte-equal copy at the foot of `CardDetailView.swift`; the rule itself is
tabled in `panel/Tests/BobPanelTests/PriorityInputTests.swift`.
"""

from __future__ import annotations

import re
from pathlib import Path

from tests import mac_card_window

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel" / "PriorityInput.swift"
PHONE = ROOT / "ios" / "BobPhone" / "CardDetailView.swift"
START = "enum PriorityInput {"


def _block(text: str) -> str:
    assert START in text
    i = text.index(START)
    depth = 0
    for j in range(i, len(text)):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                return text[i:j + 1]
    raise AssertionError("unbalanced")


def test_the_phone_carries_the_panels_rule_byte_for_byte():
    assert _block(PANEL.read_text()) == _block(PHONE.read_text())


def test_both_editors_draw_the_problem_beside_the_box():
    sheet = mac_card_window.VIEW.read_text()
    assert "PriorityInput.problem(editor.draft.priority)" in sheet
    assert "PriorityInput.problem(priority.wrappedValue)" in (
        ROOT / "ios/BobPhone/LookForm.swift").read_text()


def test_the_words_match_the_stores_refusal():
    from dark_army_daemon.board import PRIORITY_REFUSAL, MAX_PRIORITY
    text = PANEL.read_text()
    assert f"static let limit = {MAX_PRIORITY}" in text
    assert PRIORITY_REFUSAL.split("priority must be ", 1)[1] in text


def test_every_editor_box_is_named_for_a_screen_reader():
    """Both editors route every box through a helper that puts the visible
    label and hint on the control itself (`accessibilityLabel(label)`), so
    no box is a bare "text field" to VoiceOver."""
    sheet = (ROOT / "panel/Sources/BobPanel/LookForm.swift").read_text()
    phone = (ROOT / "ios/BobPhone/LookForm.swift").read_text()
    for text, helper in ((sheet, "struct LookField: View {"),
                         (phone, "struct LookField: View {")):
        assert helper in text
        body = text[text.index(helper):]
        body = body[:body.index("\n}\n" if helper.startswith("struct") else "\n    }\n")]
        assert ".accessibilityLabel(label)" in body
        assert ".accessibilityHint(hint)" in body
    # The Mac's four groups are headings for VoiceOver alone, each behind the
    # group's first field. The phone's Edit page is short enough to have none.
    edit = " ".join((ROOT / "panel/Sources/BobPanel/CardEditMode.swift").read_text().split())
    assert re.findall(r'\.spokenHere\("(.+?)", heading: true\)', edit) == [
        "What it is", "What to do", "Where it runs", "How important"]
    assert ('LookField("Title", text: $editor.draft.title, dictates: dictates) '
            '.spokenHere("What it is"') in edit
    assert 'choices: projectChoices) .spokenHere("Where it runs"' in edit
    mark = sheet.split("func spokenHere(", 1)[1].split("\n}\n", 1)[0]
    assert "background(alignment: .topLeading)" in mark and "Text(" not in mark, \
        "nothing on screen changes"
    assert ".accessibilityLabel(words)" in mark and "heading ? .isHeader" in mark
    # The way back out says what it does (main's Discard changes).
    assert '{ cancelEdit() }) .accessibilityHint("Puts back the card\'s own words' in edit
    # The new-card form opens with a heading too.
    form = (ROOT / "panel/Sources/BobPanel/BoardCardSheet.swift").read_text()
    head = form[form.index('Text("New card")'):]
    assert ".accessibilityAddTraits(.isHeader)" in head[:head.index("Spacer(")]
