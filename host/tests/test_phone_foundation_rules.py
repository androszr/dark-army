"""The phone's pure rule files use Foundation alone: one table, a new rule
file adds one row.

Each of these files is a rule a test can run under `swiftc` without a
simulator, and the client's views draw from it. A SwiftUI or UIKit import
would tie the rule to a screen. `AgentSheetLead.swift` also never names a
`PresentationDetent`: the sheet's heights stay the view's business.
`test_phone_prepare_parity.py` keeps its own, stricter check of its file.
"""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"

BANNED = ("import SwiftUI", "import UIKit")

# file -> what it must never contain beyond `BANNED`
RULE_FILES = {
    "AskRules.swift": (),
    "CardSheetSwipe.swift": (),
    "AgentSheetSwipe.swift": (),
    "MissionPages.swift": (),
    "LookRules.swift": (),
    "AgentSheetLead.swift": ("PresentationDetent",),
}


def _problems(text: str, extra=()) -> list[str]:
    problems = []
    if "import Foundation" not in text:
        problems.append("no `import Foundation`")
    problems += [f"names `{word}`" for word in (*BANNED, *extra) if word in text]
    return problems


@pytest.mark.parametrize("name", sorted(RULE_FILES))
def test_each_rule_file_uses_foundation_alone(name):
    path = PHONE / name
    assert path.is_file(), f"missing file: {path}"
    assert _problems(path.read_text(encoding="utf-8"), RULE_FILES[name]) == []


def test_a_swiftui_import_fails_the_rule():
    # Anti-vacuous: a doctored copy of a real rule file must be refused.
    text = (PHONE / "MissionPages.swift").read_text(encoding="utf-8")
    assert _problems(text) == []
    doctored = text.replace("import Foundation", "import Foundation\nimport SwiftUI", 1)
    assert _problems(doctored) == ["names `import SwiftUI`"]
    lead = (PHONE / "AgentSheetLead.swift").read_text(encoding="utf-8")
    assert _problems(lead + "\nlet d: PresentationDetent = .large\n",
                     RULE_FILES["AgentSheetLead.swift"]) == [
        "names `PresentationDetent`"]
