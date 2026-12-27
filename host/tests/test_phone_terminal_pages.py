"""The full-screen raw terminal as pages on the phone: rules under swiftc, source pinned.

`ios/BobPhone/TerminalPages.swift` holds the Foundation-only rules for the
band above the raw terminal: where the shown terminal stands among the open
ones, whether the band draws dots or a count, what VoiceOver says, which
terminal a step reaches and where the sheet stack lands when the cover comes
down. They are compiled here and executed case by case; the phone job runs
the same table (`TerminalPagesTests.swift`). The source pins hold
`TerminalsView.swift`, `AgentDetailView.swift`, `TerminalPane.swift` and the
project file to them.
"""
from pathlib import Path
import re
import subprocess

import pytest

from tests import swift_build

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
RULES = PHONE / "TerminalPages.swift"
TERMINALS = PHONE / "TerminalsView.swift"
DETAIL = PHONE / "AgentDetailView.swift"
PANE = PHONE / "TerminalPane.swift"
HOST = PHONE / "PhoneSheetHost.swift"
PROJECT = ROOT / "ios" / "BobPhone.xcodeproj" / "project.pbxproj"

MAIN = r'''
import Foundation

typealias T = TerminalPages

let three = ["a", "b", "c"]
let eight = ["1", "2", "3", "4", "5", "6", "7", "8"]

switch CommandLine.arguments[1] {
case "position_middle_of_three":
    precondition(T.position(of: "b", in: three) == T.Position(index: 2, count: 3))
    precondition(T.position(of: "a", in: three) == T.Position(index: 1, count: 3))
case "position_unlisted_is_nil":
    precondition(T.position(of: "zz", in: three) == nil)
    precondition(T.position(of: "a", in: []) == nil)
case "dots_off_at_zero_and_one":
    precondition(T.showsDots(count: 0) == false)
    precondition(T.showsDots(count: 1) == false)
case "dots_on_from_two_to_the_cap":
    precondition(T.dotCap == 5)
    precondition(T.showsDots(count: 2) == true)
    precondition(T.showsDots(count: 5) == true)
case "dots_off_past_the_cap":
    precondition(T.showsDots(count: 6) == false)
case "count_only_past_the_cap":
    precondition(T.showsCount(count: 5) == false)
    precondition(T.showsCount(count: 6) == true)
    precondition(T.showsCount(count: 1) == false)
case "mark_n_of_m":
    precondition(T.mark(T.position(of: "3", in: eight), count: 8) == "3 of 8")
case "mark_unlisted_is_m_open":
    precondition(T.mark(nil, count: 8) == "8 open")
case "spoken_with_position":
    precondition(T.spoken(title: "fix login", position: T.position(of: "b", in: three))
                 == "terminal fix login, 2 of 3")
case "spoken_one_terminal_drops_position":
    precondition(T.spoken(title: "fix login", position: T.position(of: "a", in: ["a"]))
                 == "terminal fix login")
case "spoken_unlisted_drops_position":
    precondition(T.spoken(title: "fix login", position: nil) == "terminal fix login")
case "neighbour_forward_and_back":
    precondition(T.neighbour(of: "a", in: three, forward: true) == "b")
    precondition(T.neighbour(of: "c", in: three, forward: false) == "b")
case "neighbour_ends_stop_no_wrap":
    precondition(T.neighbour(of: "a", in: three, forward: false) == nil)
    precondition(T.neighbour(of: "c", in: three, forward: true) == nil)
case "neighbour_unlisted_goes_to_first":
    precondition(T.neighbour(of: "zz", in: three, forward: true) == "a")
    precondition(T.neighbour(of: "zz", in: three, forward: false) == nil)
case "neighbour_empty_is_nil":
    precondition(T.neighbour(of: "a", in: [], forward: true) == nil)
    precondition(T.neighbour(of: "a", in: [], forward: false) == nil)
case "cover_same_terminal_is_nil":
    precondition(T.rungAfterCover(seed: "a", shown: "a") == nil)
case "cover_other_terminal_is_its_session":
    precondition(T.rungAfterCover(seed: "a", shown: "b") == "b")
default:
    fatalError("unknown case")
}
print("ok")
'''

CASES = [
    "position_middle_of_three",
    "position_unlisted_is_nil",
    "dots_off_at_zero_and_one",
    "dots_on_from_two_to_the_cap",
    "dots_off_past_the_cap",
    "count_only_past_the_cap",
    "mark_n_of_m",
    "mark_unlisted_is_m_open",
    "spoken_with_position",
    "spoken_one_terminal_drops_position",
    "spoken_unlisted_drops_position",
    "neighbour_forward_and_back",
    "neighbour_ends_stop_no_wrap",
    "neighbour_unlisted_goes_to_first",
    "neighbour_empty_is_nil",
    "cover_same_terminal_is_nil",
    "cover_other_terminal_is_its_session",
]


@pytest.fixture(scope="module")
def rules_binary(tmp_path_factory):
    folder = tmp_path_factory.mktemp("terminal-pages")
    return swift_build.build([RULES], name="rules",
                             harness=MAIN, timeout=240,
                             missing="skip", into=folder)


@pytest.mark.parametrize("case", CASES)
def test_the_rule_table_runs(rules_binary, case):
    out = subprocess.run([str(rules_binary), case], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "ok"


def _code(text):
    """The source without `//` comments, so a comment cannot satisfy a pin."""
    return "\n".join(line.split("//")[0] for line in text.splitlines())


def _between(text, start, end):
    assert start in text, start
    rest = text[text.index(start):]
    assert end in rest, end
    return rest[:rest.index(end)]


def test_the_rules_file_imports_no_view_framework():
    code = _code(RULES.read_text())
    assert "import Foundation" in code
    assert "SwiftUI" not in code and "UIKit" not in code


def test_the_project_lists_both_files_once_per_target():
    project = PROJECT.read_text()
    assert project.count("TerminalPages.swift in Sources") == 2
    assert project.count("TerminalPagesTests.swift in Sources") == 2
    ids = re.findall(r"(\w+) /\* TerminalPagesTests\.swift in Sources \*/,", project)
    assert len(ids) == 1
    apps = re.findall(r"(\w+) /\* TerminalPages\.swift in Sources \*/,", project)
    assert len(apps) == 1 and apps != ids


def test_the_header_replaces_the_strip_and_swipes_on_the_band_only():
    code = _code(TERMINALS.read_text())
    assert "TerminalSwitcherStrip" not in code
    assert "struct TerminalPagesHeader" in code
    assert code.count(".simultaneousGesture(DragGesture(") == 1
    assert code.index(".contentShape(Rectangle())\n        .simultaneousGesture(DragGesture(") > 0
    assert ".highPriorityGesture(" not in code
    assert ".lineLimit(" not in code
    header = code[code.index("struct TerminalPagesHeader"):]
    for needle in ("AgentSheetSwipe.direction(", "TerminalPages.spoken(",
                   ".accessibilityAdjustableAction", "TerminalPages.mark(",
                   "TerminalPages.neighbour(", 'LookRoundButton(symbol: "xmark"',
                   "minHeight: 44"):
        assert needle in header, needle
    assert "Button(" not in header.replace("DecryptButton(", "").replace(
        "LookRoundButton(", "")


def test_the_open_verb_no_longer_asks_for_raw():
    code = _code(TERMINALS.read_text())
    opener = _between(code, "static func open(", "static func colour(")
    assert "terminalRequestRaw" not in opener and "raw:" not in opener
    assert "@discardableResult" in code
    assert "terminalRequestRaw" not in _code(HOST.read_text())
    assert "terminalRequestRaw" not in _code(DETAIL.read_text())


def test_the_detail_view_swaps_in_place_through_one_door():
    code = _code(DETAIL.read_text())
    assert "TerminalSwitcherStrip" not in code
    assert "asyncAfter(deadline: .now() + 0.35)" not in code
    assert "DragGesture(" not in code
    screen = _between(code, "private var terminalScreen", "PhoneTerminalPane(")
    assert "TerminalPagesHeader(" in screen
    assert "PhoneTerminalPane(" in code
    show = _between(code, "private func showTerminal(", "private func openRaw(")
    for needle in ("guard", "!busy", "!deleteQueued", 'note = ""',
                   "decryptFeedback?.cancel()"):
        assert needle in show, needle
    for banned in ("replaceTop", "TerminalSwitcher.open", "dismiss"):
        assert banned not in show, banned
    # Every write of coverSession is the page change or the failed-swap reset.
    writes = [m.start() for m in re.finditer(r"coverSession = ", code)]
    assert len(writes) == 3
    start = code.index(show)
    assert sum(start <= i < start + len(show) for i in writes) == 1


def test_the_arrival_follows_the_shown_agent_and_the_watch():
    code = _code(DETAIL.read_text())
    arrive = _between(code, ".onChange(of: coverSession)", ".onChange(of: client.snapshot.generatedAt)")
    assert "syncWatch()" in arrive
    assert "stripOpen = true" not in arrive
    live = _between(code, "private var liveCategory", "return name.flatMap")
    assert "shownSession" in live and "seed.sessionId" not in live
    assert "client.agent(session: shownSession)" in code


def test_the_cover_swaps_the_rung_only_after_it_is_gone():
    code = _code(DETAIL.read_text())
    cover = _between(code, ".fullScreenCover(isPresented: terminalCover)",
                     ".onChange(of: coverSession)")
    for needle in ("TerminalPages.rungAfterCover(", "sheets.topState?.id == sheetEntry?.id",
                   "replacing: true", "DispatchQueue.main.async", "client.watchTerminal(nil)"):
        assert needle in cover, needle
    assert "replaceTop" not in _between(code, "private func showTerminal(", "private func openRaw(")
    dismiss = _between(code, "private func dismissTerminal()", "private func showTerminal(")
    assert "resignFirstResponder" in dismiss
    # Closing lands where the screen was opened from.
    assert "screen = rawReturn" in dismiss
    assert "rawReturn = screen == .main ? .main : AgentScreen.afterRaw" in code


def test_the_pane_sends_held_keys_home_before_it_re_aims():
    code = _code(PANE.read_text())
    attach = _between(code, "func attach(session: String)", "func setActive(")
    assert "sendHeldKeysOnClose()" in attach
    assert "dropHeldKeys()" not in attach
    assert attach.index("sendHeldKeysOnClose()") < attach.index("self.session = session")


def test_the_keys_re_aim_clears_the_held_line_and_says_a_failure():
    code = _code(PANE.read_text())
    send = _between(code, "private func sendHeldKeysOnClose()", "private func openPolled(")
    assert "awaySending" in send
    assert "heldFor = 0" in send and "heldUntil = nil" in send
    assert 'onPending("")' in send
    assert "result.ok" in send and "heldKeysDroppedNote" in send
    # What cannot go is dropped and said, never silently kept.
    assert "dropHeldKeys()" in send


def test_the_cover_resets_the_shown_session_when_no_swap_is_scheduled():
    code = _code(DETAIL.read_text())
    cover = _between(code, ".fullScreenCover(isPresented: terminalCover)",
                     ".onChange(of: coverSession)")
    assert "} else {" in cover
    tail = cover[cover.index("} else {"):]
    assert "coverSession = nil" in tail and "coverSeed = nil" in tail
