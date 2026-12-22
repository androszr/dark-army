"""The Mac's right column draws no Needs you list
(`plans/2026-12-21-remove-chief-column-needs-you.md`).

Text pins over the Swift sources, the house pattern for panel wiring the
Swift suite cannot drive: the section stays gone, and the top bar's waiting
tally points at a living target (the ranked inbox's first entry).
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"


def _read(name: str) -> str:
    path = PANEL / name
    assert path.is_file(), f"missing file: {path}"
    return path.read_text(encoding="utf-8")


def _code(text: str) -> str:
    """`text` without its comments, so a pin judges code and not prose."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(line.split("//")[0] for line in text.splitlines())


def test_the_inbox_list_view_is_gone():
    assert not (PANEL / "InboxView.swift").exists()
    for path in sorted(PANEL.glob("*.swift")):
        code = _code(path.read_text(encoding="utf-8"))
        assert "InboxView(" not in code, path.name
        assert "InboxLayout" not in code, path.name


def test_the_column_draws_no_needs_section():
    code = _code(_read("ChiefColumn.swift"))
    for gone in ("needsSection", "needsMaxHeight", "flashSeconds", "listsNeeds",
                 '"NEEDS YOU"', "Nothing needs you", "let needs:"):
        assert gone not in code, gone


def test_nothing_lights_a_removed_section():
    code = _code(_read("PanelView.swift"))
    for gone in ("needsFlash", "openInbox", "needs: {", "inboxFace"):
        assert gone not in code, gone


def test_the_tally_opens_the_top_entry_or_is_not_a_button():
    code = _code(_read("PanelView.swift"))
    assert "onStatus: inbox.isEmpty ? nil :" in code
    assert len(re.findall(r"openTopWaiting\(\)", code)) >= 4  # def + 3 callers
    body = code[code.index("func openTopWaiting()"):]
    body = body[:body.index("\n    }\n")]
    assert "BrandBarRules.tallyTarget(inboxItems)" in body
    assert "open(item: top)" in body
    bar = _code(_read("SettingsSection.swift"))
    assert ".accessibilityHint(BrandBarRules.tallyHint)" in bar
    assert "Opens Inbox" not in bar


def test_the_inbox_model_stays():
    assert "static func oneEntryPerSubject(" in _code(_read("Inbox.swift"))
