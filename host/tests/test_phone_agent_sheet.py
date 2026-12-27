"""One agent, one sheet, two buttons (`docs/phone-contract.md`, *One sheet,
two buttons*): the phone's recorded exception to the Mac's `DetailTab`.

Source pins, and the two rules files compiled and run under `swiftc`.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from tests import swift_build
from tests.test_phone_sheet_lead import SHIM

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"


def _read(name: str) -> str:
    return (PHONE / name).read_text(encoding="utf-8")


def _code(text: str) -> str:
    """The source with its comment lines taken out."""
    return "\n".join(line for line in text.splitlines()
                     if not line.lstrip().startswith("//"))


def test_no_phone_source_names_the_macs_detail_tab():
    named = [p.name for p in sorted(PHONE.glob("*.swift"))
             if re.search(r"\bDetailTab\b", _code(p.read_text(encoding="utf-8")))]
    assert named == []


def test_the_stream_is_asked_for_by_one_rule_and_three_readers():
    body = _code(_read("AgentDetailView.swift"))
    assert body.count("AgentScreen.terminalAttached(") == 3
    for reader in ("private func syncWatch()", "private var terminalCover",
                   "private var terminalInputHere"):
        start = body.index(reader)
        assert "AgentScreen.terminalAttached(" in body[start:start + 500], reader
    assert "hostedTab" not in body


def test_exactly_one_message_field_in_the_agents_chat():
    body = _code(_read("ConversationView.swift"))
    assert len(re.findall(r"part: \.composer|MessageField\(", body)) == 1
    assert "asksInField: true" in body
    assert "ChatHeader(" in body
    assert "ConversationClose" not in body


def test_the_answer_box_is_the_sheets_one_part():
    answer = _code(_read("AnswerBox.swift"))
    for gone in ("case whole", "case choices", "composerParts", "confirmSummary"):
        assert gone not in answer, gone
    assert "part: .sheet" in _code(_read("MessageAsk.swift"))


def test_no_arm_slot_is_kept_for_a_verb_that_asks():
    arm = _code(_read("Arm.swift"))
    for slot in ("spawnTerminal", "wrapUp", "deleteAgent"):
        assert not re.search(rf"\b{slot}\b", arm), slot


def test_new_terminal_holds_five_seconds_and_writes_once():
    sheet = _code(_read("NewTerminalSheet.swift"))
    assert "client.post" not in sheet.split("func typePrompt")[0]
    assert sheet.count("action: PhoneActions.spawnTerminal") == 1
    assert "enqueueHeld(action: PhoneActions.spawnTerminal" in sheet
    assert "LookPresses" in sheet and "LookUndoBar" in sheet
    assert "Really start" not in sheet


def test_the_contract_holds_the_exception():
    contract = (ROOT / "docs" / "phone-contract.md").read_text(encoding="utf-8")
    assert "## One sheet, two buttons" in contract
    section = contract.split("## One sheet, two buttons", 1)[1].split("\n## ", 1)[0]
    assert "DetailTab" in section and "AgentScreen" in section


RUNNER = """
import Foundation

var failed = false
func check(_ ok: Bool, _ what: String) {
    if !ok { failed = true; print("FAIL " + what) }
}

check(AgentScreen.buttons == [.conversation, .details], "two buttons")
check(AgentScreen.buttons.map(\\.label) == ["Chat", "Details"], "their words")
for screen in AgentScreen.allCases {
    check(AgentScreen.terminalAttached(hosted: true, screen: screen)
          == (screen == .terminal), "hosted \\(screen.rawValue)")
    check(!AgentScreen.terminalAttached(hosted: false, screen: screen),
          "unhosted \\(screen.rawValue)")
}
check(AgentSheetLead.state(bucket: "waiting", question: true, permission: false) == .question, "question")
check(AgentSheetLead.state(bucket: "running", question: false, permission: true) == .permission, "permission")
check(AgentSheetLead.state(bucket: "waiting", question: false, permission: false) == .waiting, "waiting")
check(AgentSheetLead.state(bucket: "running", question: false, permission: false) == .working, "working")
for rest in ["sleeping", "finished", "abandoned"] {
    check(AgentSheetLead.state(bucket: rest, question: false, permission: false) == .resting, rest)
}
check(AgentSheetLead.stateWords(.permission, time: "2 min", rest: "") == "Asks permission \\u{00B7} 2 min", "permission words")
check(AgentSheetLead.stateWords(.question, time: "", rest: "") == "Asks a question", "undated")
check(AgentSheetLead.stateWords(.working, time: "42 min", rest: "") == "Working \\u{00B7} 42 min", "working words")
check(AgentSheetLead.stateWords(.resting, time: "", rest: "Done") == "Done", "resting words")
check(AgentSheetLead.step(1, of: 3) == "2 of 3", "one at a time")
exit(failed ? 1 : 0)
"""


@pytest.mark.slow
def test_the_sheet_rules_run_under_swiftc(tmp_path: Path):
    shim = tmp_path / "shim.swift"
    shim.write_text(SHIM, encoding="utf-8")
    main = tmp_path / "main.swift"
    main.write_text(RUNNER, encoding="utf-8")
    binary = swift_build.build(
        [PHONE / "AgentScreen.swift", PHONE / "AgentSheetLead.swift",
         PHONE / "PhoneSheet.swift", PHONE / "ConversationModels.swift",
         PHONE / "SentPictures.swift", PHONE / "CommChat.swift",
         PHONE / "WorkInHand.swift", shim],
        name="rules", harness=main.read_text(), missing="skip", into=tmp_path)
    run = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stdout + run.stderr


def test_the_repairs_stay_wired():
    """Each wire a review found missing: nothing here runs, the Swift cases
    in `AgentSheetTests` drive the rules."""
    def read(name):
        return (PHONE / name).read_text(encoding="utf-8")

    detail = read("AgentDetailView.swift")
    assert "ConversationScreen.ended(category: liveCategory, alive: agent.alive)" in detail
    assert "if Self.leaves(action) { hideAccepted = true }" in detail
    arrive = detail.split("private func arrive()", 1)[1].split("\n    }\n", 1)[0]
    assert "client.chatDrafts.adopt(" in arrive
    assert "words: stateLine.words," in detail
    assert "TerminalSwitcher.answer(next" in detail
    assert "if !terminalEnded {" in detail

    views = read("AgentSheetViews.swift")
    assert "if state == .waiting || state == .resting { latest }\n        notifications" in views
    assert ".modifier(SheetEscape(close: chrome?.close))" in views

    new = read("NewTerminalSheet.swift")
    for name in ("tool", "root", "localModel", "prompt"):
        change = new.split(f".onChange(of: {name})", 1)[1].split("}", 1)[0]
        assert "drop()" in change, name
    assert "guard !Task.isCancelled else { return }\n            LookPresses.shared.press" in new
    assert "PhoneAdhocTerminal.halt(" in new
    assert "TerminalSwitcher.open" not in new
    fleet = read("FleetView.swift")
    assert "onDismiss:" in fleet.split("isPresented: $startingTerminal", 1)[1][:80]

    assert "guard offeredDetents.contains(want.presentation)" in read("PhoneSheetHost.swift")
    for name in ("AnswerBox.swift", "ConversationView.swift"):
        assert "client.keepRefusedWords(queued, agent: agent)" in read(name), name
    pane = read("TerminalPane.swift")
    assert ".onChange(of: exited) { _, ended in onEnded(ended) }" in pane
    assert "chatDrafts.restoreOnce(receipt.id" in read("ConversationView.swift")
    press = new.split("private func press()", 1)[1]
    assert press.index("DictationEngine.shared.stop()") \
        < press.index("PhoneAdhocTerminal.promptLine(prompt)")
