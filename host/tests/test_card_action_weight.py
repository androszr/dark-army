# host/tests/test_card_action_weight.py
"""One outlined verb per board card, chosen by its column — source pins.

`plans/2026-09-20-one-primary-button-per-card.md`. The rule itself is tabled
in `panel/Tests/BobPanelTests/CardActionWeightTests.swift`; what this file
pins is what those tests cannot see: that the rule is Foundation-only, that
its table answers as the plan states when *run* under `swiftc`, that every
static has a Swift test naming it, and that the panel's card face carries
exactly one place a red outline can be drawn — the `weighted` helper every
one of the four verbs goes through.

The phone half is pinned in `test_phone_parity_verbs.py` (the two copies of
the rule are byte-equal) and `test_card_sections.py`.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from tests import swift_build

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
RULE = PANEL / "CardActionWeight.swift"
CARD_VIEW = PANEL / "BoardCardView.swift"
SWIFT_TESTS = ROOT / "panel" / "Tests" / "BobPanelTests" / "CardActionWeightTests.swift"

ENUM = "enum CardActionWeight {"
HELPER = "private func weighted<Content: View>("

#: Every static the rule declares.
STATICS = (
    # Fix (30 Nov 2026) leads a Done card whose merge stands stopped; Answer
    # (13 Dec 2026) leads an In progress card waiting on a decision.
    # Delete (16 Dec 2026) leads a Prep card whose refinement found nothing to plan.
    "enum Verb: String { case refine, start, startHere, done, reviewMerge, fix, answer, delete }",
    'static func primary(column: String, kind: String = "", reviewMergeOffered: Bool = false, fixOffered: Bool = false, answerOffered: Bool = false, deleteOffered: Bool = false, working: Bool = false) -> Verb?',
    'static func isPrimary(_ verb: Verb, column: String, kind: String = "", reviewMergeOffered: Bool = false, fixOffered: Bool = false, answerOffered: Bool = false, deleteOffered: Bool = false, working: Bool = false) -> Bool',
    "static func icon(_ verb: Verb) -> String",
    "static func turnOver(beingWorked: Bool?) -> Bool",
    "static func closeArms(linkState: String) -> Bool",
)

#: The table, as the plan states it: column → the verb outlined there.
#: A `column:kind` token is a kind-aware probe (`prep:scout`).
TABLE = (
    ("prep", "refine"),
    ("backlog", "start"),
    ("in_progress", "done"),
    ("done", "none"),
    ("", "none"),
    ("bogus", "none"),
    ("prep:scout", "start"),
    ("backlog:scout", "start"),
    ("in_progress:scout", "done"),
    ("done:scout", "none"),
    # `answer:<column>` probes with the Answer offered.
    ("answer:in_progress", "answer"),
    ("answer:prep", "answer"),
    ("answer:backlog", "answer"),
    ("answer:prep:scout", "answer"),
    ("answer:backlog:scout", "answer"),
    ("answer:done", "none"),
    # `delete:<column>` probes with Delete offered (the daemon's `no_work_due`):
    # only Prep honours it, and it outranks a scout's Start there.
    ("delete:prep", "delete"),
    ("delete:backlog", "start"),
    ("delete:in_progress", "done"),
    ("delete:done", "none"),
    # `working:<column>` probes a card somebody is still working on: only In
    # progress hears it, and Done stops being offered as the primary.
    ("working:prep", "refine"),
    ("working:backlog", "start"),
    ("working:in_progress", "none"),
    ("working:done", "none"),
    ("working-answer:in_progress", "answer"),
    ("working:prep:scout", "start"),
    ("working-delete:prep", "delete"),
    ("working-delete:in_progress", "none"),
)

COLUMNS = ("prep", "backlog", "in_progress", "done")


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    text = path.read_text()
    assert text.strip(), f"empty file: {path}"
    return text


def _block(text: str, start: str) -> str:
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
                block = text[i : j + 1]
                assert len(block) > len(start), f"empty block: {start!r}"
                return block
    raise AssertionError(f"unbalanced block at {start!r}")


def _code(text: str) -> str:
    """`text` with its comments removed, so a pin judges code and not prose."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(line.split("//")[0] for line in text.splitlines())


def _squashed(text: str) -> str:
    return " ".join(_code(text).split())


# --- the rule is pure and tabled -------------------------------------------


def test_the_rule_is_pure_and_names_its_statics():
    """Foundation only and no `BoardColumn`: the phone compiles the same
    block with no such type in reach."""
    src = _read(RULE)
    block = _squashed(_block(src, ENUM))
    for needle in STATICS:
        assert needle in block, needle
    assert "import SwiftUI" not in _code(src)
    assert "BoardColumn" not in _code(src)
    assert "ProgressView" not in src


@pytest.mark.slow
def test_the_table_by_running_the_rule(tmp_path):
    """The golden is produced by *running* the rule, never by reading it:
    `primary` over the four columns and two strangers, and `.startHere`
    never primary anywhere."""
    block = _block(_read(RULE), ENUM)
    harness = (
        "import Foundation\n" + block + "\n"
        "for c in CommandLine.arguments.dropFirst() {\n"
        "    if c.hasPrefix(\"working\") {\n"
        "        let parts = c.split(separator: \":\").map(String.init)\n"
        "        print(CardActionWeight.primary(column: parts[1], kind: parts.count > 2 ? parts[2] : \"\", answerOffered: parts[0] == \"working-answer\", deleteOffered: parts[0] == \"working-delete\", working: true)?.rawValue ?? \"none\")\n"
        "    } else if c.hasPrefix(\"delete:\") {\n"
        "        print(CardActionWeight.primary(column: String(c.dropFirst(7)), deleteOffered: true)?.rawValue ?? \"none\")\n"
        "    } else if c.hasPrefix(\"answer:\") {\n"
        "        let rest = c.dropFirst(7).split(separator: \":\", maxSplits: 1)\n"
        "        print(CardActionWeight.primary(column: String(rest[0]), kind: rest.count > 1 ? String(rest[1]) : \"\", answerOffered: true)?.rawValue ?? \"none\")\n"
        "    } else if c.hasPrefix(\"here:\") {\n"
        "        print(CardActionWeight.isPrimary(.startHere, column: String(c.dropFirst(5))))\n"
        "    } else if c.contains(\":\") {\n"
        "        let parts = c.split(separator: \":\", maxSplits: 1)\n"
        "        print(CardActionWeight.primary(column: String(parts[0]), kind: String(parts[1]))?.rawValue ?? \"none\")\n"
        "    } else {\n"
        "        print(CardActionWeight.primary(column: c)?.rawValue ?? \"none\")\n"
        "    }\n"
        "}\n")
    path = tmp_path / "WeightProbe.swift"
    executable = tmp_path / "WeightProbe"
    path.write_text(harness)
    swift_build.build([], name=executable.name, harness=path.read_text(encoding="utf-8"),
                      harness_name=path.name, timeout=120, missing="skip",
                      into=executable.parent)
    ran = subprocess.run([str(executable), *(c for c, _ in TABLE)],
                         capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.split("\n")[:-1] == [v for _, v in TABLE]
    ran = subprocess.run([str(executable), *(f"here:{c}" for c in COLUMNS)],
                         capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.split() == ["false"] * len(COLUMNS)


@pytest.mark.slow
def test_done_after_a_turn_by_running_the_rule(tmp_path):
    """A missing field (an older Mac) never offers Done & close on the phone
    or a header Done on the Mac; only a live link arms the close."""
    harness = (
        "import Foundation\n" + _block(_read(RULE), ENUM) + "\n"
        "let readings: [Bool?] = [nil, true, false]\n"
        "for r in readings { print(CardActionWeight.turnOver(beingWorked: r)) }\n"
        "for l in [\"live\", \"ended\", \"\"] { print(CardActionWeight.closeArms(linkState: l)) }\n")
    executable = tmp_path / "TurnProbe"
    swift_build.build([], name=executable.name, harness=harness,
                      harness_name="TurnProbe.swift", timeout=120,
                      missing="skip", into=executable.parent)
    ran = subprocess.run([str(executable)], capture_output=True, text=True,
                         timeout=10)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.split() == ["false", "false", "true",
                                  "true", "false", "false"]


def test_both_leads_read_the_one_done_rule():
    sheet = _code(_read(PANEL / "BoardCardSheet.swift"))
    leads = _block(sheet, "private func doneLeads(_ live: BoardCard) -> Bool {")
    assert "CardActionWeight.turnOver(beingWorked: live.beingWorked)" in leads
    phone = _code(_read(ROOT / "ios" / "BobPhone" / "CardDetailView.swift"))
    shows = _block(phone, "var showsDoneClose: Bool {")
    assert "CardActionWeight.turnOver(beingWorked: card.beingWorked)" in shows
    # The phone asks only where a session is still at work; every other
    # close is held with Undo.
    rule = _read(ROOT / "ios" / "BobPhone" / "CardBarRule.swift")
    assert "case .done: return sessionLive && working != false ? .ask : .undo" in rule
    press = _block(phone, "func press(_ verb: CardVerb")
    assert "CardVerbWords.confirm(verb, working: live.beingWorked" in press


def test_the_swift_tests_table_it():
    tests = _read(SWIFT_TESTS)
    for column in COLUMNS:
        assert f'CardActionWeight.primary(column: "{column}")' in tests, column
    assert ".startHere" in tests
    assert "CardActionWeight.isPrimary(" in tests
    assert tests.count("func test") >= 6
    assert 'kind: "scout"' in tests


# --- the panel face has one outline site ------------------------------------


def test_the_panel_face_has_one_outline_site():
    """Every verb the card offers goes through `weighted`, which holds the
    one weight `AlarmOutline` on the face; a second weight site would be a
    second rule. The only other outlines are the inline confirmation pair's
    Cancel and confirm (UI audit B2), which weigh no verb by column."""
    code = _code(_read(CARD_VIEW))
    assert code.count(".buttonStyle(AlarmOutline") == 3
    # Answer is drawn on every face that can lead with it: Prep, Backlog, In progress.
    assert code.count("if card.decisionDue { answerButton }") == 3
    helper = _block(code, HELPER)
    assert helper.count(".buttonStyle(AlarmOutline") == 1
    confirm = _block(code, "private func confirmBar(_ ask: ConfirmAsk) -> some View {")
    assert confirm.count(".buttonStyle(AlarmOutline") == 2
    assert 'Button("Cancel") { state.disarm() }' in confirm
    assert ".buttonStyle(.plain)" in helper
    assert ("CardActionWeight.isPrimary(verb, column: card.column, kind: card.kind, "
            "reviewMergeOffered: reviewMergeShown, fixOffered: fixOffered, "
            "answerOffered: card.decisionDue, deleteOffered: card.noWorkDue, "
            "working: card.beingWorked ?? false)") in " ".join(helper.split())
    # Each branch carries its own tracking area; the call sites add none.
    assert helper.count(".clickable(enabled)") == 2
    # F6: sentence-case verbs; HERE became the `Start ▾` split's menu item.
    assert 'Button("Start") { pressStart(ownTerminal: false) }' in code
    split = _block(code, "private var startHereButton: some View {")
    assert "Menu {" in split and '"Start in a new tab"' in split
    assert '"HERE"' not in code and '"START"' not in code
    assert '"[ ] auto"' not in code and 'Toggle("Start when planned"' in code
    for name, call in (
        ("startButton", "weighted(.start,"),
        ("startHereButton", "weighted(.startHere,"),
        ("refineButton", "weighted(.refine,"),
        ("doneButton", "weighted(.done,"),
        ("reviewMergeButton", "weighted(.reviewMerge,"),
        ("answerButton", "weighted(.answer)"),
        ("noWorkDeleteButton", "weighted(.delete)"),
    ):
        block = _block(code, f"private var {name}: some View {{")
        assert call in block, name
        assert "AlarmOutline" not in block, name
        # The `Start ▾` menu is a borderless menu, which carries its own
        # hand (`test_panel_cursor.py`); every button leaves it to `weighted`.
        if name != "startHereButton":
            assert ".clickable(" not in block, name
    for word in ('small("Back")', 'small("Reopen")', 'small("Details")'):
        assert word in code, word
    delete = _block(code, "private var deleteButton: some View {")
    assert ".buttonStyle(.plain)" in delete
    # The destructive verb wears `danger`, never raw red (UI audit F1).
    assert "Theme.danger" in delete
    # Review & merge is the Done column's primary where the card offers it.
    assert "reviewMergeOffered: reviewMergeShown" in code
    # `small` disarms before it acts, so no arm-then-confirm verb is built on it.
    assert 'small("Done")' not in code
    assert 'small("Start")' not in code
    # B2: Delete always arms, and the inline pair names it; no "Really …?".
    assert "Really delete?" not in code and "Really start?" not in code
    assert 'ConfirmAsk(question: "Delete card?", verb: "Delete", danger: true)' in " ".join(code.split())
