"""Mission Control's terminals as pages on the phone: rules under swiftc, source pinned.

`ios/BobPhone/MissionPages.swift` holds the Foundation-only rules for the Comm
tab's pager — which pages there are and in what order, where the showing one
stands, what VoiceOver says, when a newly opened terminal becomes the showing
page, and how each page keeps its own unsent message. They are compiled here
and executed case by case; the phone job runs the same table
(`MissionPagesTests.swift`). The source pins hold `CommView.swift` and
`CommChatView.swift` to them.
"""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
RULES = PHONE / "MissionPages.swift"
COMM = PHONE / "CommView.swift"
CHAT = PHONE / "CommChatView.swift"
PROJECT = ROOT / "ios" / "BobPhone.xcodeproj" / "project.pbxproj"
CONTRACT = ROOT / "docs" / "phone-contract.md"

MAIN = r'''
import Foundation

typealias M = MissionPages
typealias P = MissionPages.Parked

let three = ["a", "b"]

switch CommandLine.arguments[1] {
case "ids_main_only":
    precondition(M.ids(extra: []) == [""])
case "ids_main_first_then_mac_order":
    precondition(M.ids(extra: ["a", "b"]) == ["", "a", "b"])
    precondition(M.ids(extra: ["b", "a"]) == ["", "b", "a"])
case "dots_none_with_one_page":
    precondition(M.showsDots(extra: []) == false)
case "dots_with_one_extra":
    precondition(M.showsDots(extra: ["a"]) == true)
case "position_main_of_three":
    precondition(M.position(of: "", extra: three) == M.Position(index: 1, count: 3))
case "position_last_of_three":
    precondition(M.position(of: "b", extra: three) == M.Position(index: 3, count: 3))
case "position_unknown_is_nil":
    precondition(M.position(of: "zz", extra: three) == nil)
case "spoken_with_position":
    precondition(M.spoken(label: "main", position: M.position(of: "", extra: three))
                 == "Mission Control terminal main, 1 of 3")
    precondition(M.spoken(label: "#2", position: M.position(of: "a", extra: three))
                 == "Mission Control terminal #2, 2 of 3")
case "spoken_single_page_drops_position":
    precondition(M.spoken(label: "main", position: M.position(of: "", extra: []))
                 == "Mission Control terminal main")
    precondition(M.spoken(label: "main", position: nil) == "Mission Control terminal main")
case "neighbour_forward_from_main":
    precondition(M.neighbour(of: "", extra: three, forward: true) == "a")
    precondition(M.neighbour(of: "a", extra: three, forward: true) == "b")
    precondition(M.neighbour(of: "b", extra: three, forward: false) == "a")
case "neighbour_ends_stop":
    precondition(M.neighbour(of: "", extra: three, forward: false) == nil)
    precondition(M.neighbour(of: "b", extra: three, forward: true) == nil)
    precondition(M.neighbour(of: "", extra: [], forward: true) == nil)
case "neighbour_unknown_is_nil":
    precondition(M.neighbour(of: "zz", extra: three, forward: true) == nil)
    precondition(M.neighbour(of: "zz", extra: three, forward: false) == nil)
case "arrive_listed_pending_is_promoted":
    let r = M.arrive(kept: "", pending: "c", extra: ["a", "c"])
    precondition(r.shown == "c" && r.pending == "")
case "arrive_unlisted_pending_waits":
    let r = M.arrive(kept: "a", pending: "c", extra: ["a"])
    precondition(r.shown == "a" && r.pending == "c")
case "arrive_empty_pending_keeps":
    let r = M.arrive(kept: "a", pending: "", extra: ["a"])
    precondition(r.shown == "a" && r.pending == "")
case "arrive_vanished_kept_is_the_callers":
    // The vanish rule is MissionTabRules.selection's, applied by the caller:
    // whatever it passes as kept is what shows while nothing is pending.
    let r = M.arrive(kept: "", pending: "", extra: [])
    precondition(r.shown == "" && r.pending == "")
case "swap_parks_the_leaving_page":
    let r = M.swap(current: P(draft: "hello", staged: ["s1/p.jpg"], stagingId: "s1"),
                   parked: [:], leaving: "", arriving: "a", fresh: "f1")
    precondition(r.parked[""] == P(draft: "hello", staged: ["s1/p.jpg"], stagingId: "s1"))
case "swap_restores_the_arriving_page":
    let kept = P(draft: "for b", staged: [], stagingId: "sb")
    let r = M.swap(current: P(draft: "", staged: [], stagingId: "s0"),
                   parked: ["b": kept], leaving: "", arriving: "b", fresh: "f1")
    precondition(r.current == kept)
    precondition(r.parked["b"] == nil)
case "swap_fresh_when_nothing_parked":
    let r = M.swap(current: P(draft: "x", staged: [], stagingId: "s0"),
                   parked: [:], leaving: "", arriving: "a", fresh: "f1")
    precondition(r.current == P(draft: "", staged: [], stagingId: "f1"))
case "swap_hello_never_becomes_another_pages_message":
    let a = M.swap(current: P(draft: "hello", staged: [], stagingId: "s0"),
                   parked: [:], leaving: "", arriving: "a", fresh: "f1")
    precondition(a.current.draft != "hello")
    precondition(a.current.draft == "")
    // And back again: main's words are still there, unsent; #2's box is empty.
    let back = M.swap(current: a.current, parked: a.parked,
                      leaving: "a", arriving: "", fresh: "f2")
    precondition(back.current.draft == "hello")
    precondition(back.current.stagingId == "s0")
    precondition(back.parked["a"] == nil)
case "swap_empty_draft_parks_nothing":
    precondition(!P(draft: "", staged: [], stagingId: "s0").holdsAnything)
    precondition(P(draft: "", staged: ["s0/p.jpg"], stagingId: "s0").holdsAnything)
    let r = M.swap(current: P(draft: "", staged: [], stagingId: "s0"),
                   parked: ["": P(draft: "old", staged: [], stagingId: "s9")],
                   leaving: "", arriving: "a", fresh: "f1")
    precondition(r.parked.isEmpty)
case "swap_same_page_changes_nothing":
    let cur = P(draft: "keep", staged: [], stagingId: "s0")
    let r = M.swap(current: cur, parked: [:], leaving: "a", arriving: "a", fresh: "f1")
    precondition(r.current == cur && r.parked.isEmpty)
case "swap_uploading_empty_page_gets_its_folder_back":
    // A photo still on its way into main's empty message: main parks its
    // folder, and coming back restores it rather than a fresh one.
    let away = M.swap(current: P(draft: "", staged: [], stagingId: "s0"),
                      parked: [:], leaving: "", arriving: "a", fresh: "f1",
                      uploading: true)
    precondition(away.parked[""] == P(draft: "", staged: [], stagingId: "s0"))
    precondition(away.current.stagingId == "f1")
    let back = M.swap(current: away.current, parked: away.parked,
                      leaving: "a", arriving: "", fresh: "f2")
    precondition(back.current.stagingId == "s0")
    // Without the flag an empty page still parks nothing.
    let idle = M.swap(current: P(draft: "", staged: [], stagingId: "s0"),
                      parked: [:], leaving: "", arriving: "a", fresh: "f1",
                      uploading: false)
    precondition(idle.parked.isEmpty)
case "prune_drops_a_closed_tab_never_main":
    let parked = ["": P(draft: "m", staged: [], stagingId: "s0"),
                  "a": P(draft: "x", staged: [], stagingId: "s1"),
                  "b": P(draft: "y", staged: [], stagingId: "s2")]
    let r = M.prune(parked, extra: ["b"])
    precondition(Set(r.keys) == ["", "b"])
    precondition(Set(M.prune(parked, extra: []).keys) == [""])
default:
    fatalError("unknown case")
}
print("ok")
'''

CASES = [
    "ids_main_only",
    "ids_main_first_then_mac_order",
    "dots_none_with_one_page",
    "dots_with_one_extra",
    "position_main_of_three",
    "position_last_of_three",
    "position_unknown_is_nil",
    "spoken_with_position",
    "spoken_single_page_drops_position",
    "neighbour_forward_from_main",
    "neighbour_ends_stop",
    "neighbour_unknown_is_nil",
    "arrive_listed_pending_is_promoted",
    "arrive_unlisted_pending_waits",
    "arrive_empty_pending_keeps",
    "arrive_vanished_kept_is_the_callers",
    "swap_parks_the_leaving_page",
    "swap_restores_the_arriving_page",
    "swap_fresh_when_nothing_parked",
    "swap_hello_never_becomes_another_pages_message",
    "swap_empty_draft_parks_nothing",
    "swap_same_page_changes_nothing",
    "swap_uploading_empty_page_gets_its_folder_back",
    "prune_drops_a_closed_tab_never_main",
]


@pytest.fixture(scope="module")
def rules_binary(tmp_path_factory):
    swift = shutil.which("swiftc")
    if swift is None:
        pytest.skip("Swift toolchain unavailable")
    folder = tmp_path_factory.mktemp("mission-pages")
    (folder / "main.swift").write_text(MAIN)
    binary = folder / "rules"
    subprocess.run([swift, str(RULES), str(folder / "main.swift"), "-o", str(binary)],
                   check=True, capture_output=True, text=True)
    return binary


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


def test_the_rules_file_is_foundation_only():
    text = RULES.read_text()
    assert "import Foundation" in text
    assert "import SwiftUI" not in text and "import UIKit" not in text


def test_both_new_files_are_in_the_project():
    project = PROJECT.read_text()
    lines = project.splitlines()
    for name in ("MissionPages.swift", "MissionPagesTests.swift"):
        build = [l for l in lines if f"{name} in Sources" in l and "isa = PBXBuildFile" in l]
        assert len(build) == 1, name
        assert project.count(f"/* {name} in Sources */") == 2, name
        assert len([l for l in lines if f"/* {name} */" in l]) >= 2, name
    # The test file is the test target's, never the app's.
    tests_phase = [l for l in lines if "isa = PBXSourcesBuildPhase" in l
                   and "MissionPagesTests.swift in Sources" in l]
    assert len(tests_phase) == 1
    assert "MissionPages.swift in Sources" not in tests_phase[0]


def test_the_pager_pages_by_tab_id():
    code = _code(COMM.read_text())
    assert "terminalTabStrip" not in code
    assert code.count(".tabViewStyle(.page(indexDisplayMode: .never))") == 1
    assert code.count("TabView(selection: $terminalTab)") == 1
    assert "ForEach(MissionPages.ids(extra: extraIds), id: \\.self)" in code
    assert "missionPage(id).tag(id)" in code
    assert code.count("selected: selected && id == terminalTab") == 1
    assert "CommChatView(client: client, session: pageSession(id)" in code
    # No custom paging gesture: the pager's own scroll yields to the inner
    # scrollers (the pills, the chat).
    assert ".highPriorityGesture(" not in code
    assert "DragGesture(" not in code


def test_the_pager_keeps_one_typing_field_outside_the_pages():
    code = _code(COMM.read_text())
    assert code.count("CyberTextField(") == 1
    page = _between(code, "private func missionPage(", "private var dock")
    assert "CyberTextField(" not in page and "chipRow" not in page
    assert "stagedStrip" not in page and "refusal" not in page
    body = _between(code, "var body: some View", ".background(Theme.bg)")
    assert body.index("TabView(selection: $terminalTab)") < body.index("dock")


def test_the_header_speaks_steps_and_renames():
    code = _code(COMM.read_text())
    header = _between(code, "private var terminalHeader", "private func tabName(")
    assert "MissionPages.spoken(" in header
    assert ".accessibilityAdjustableAction" in header
    assert "MissionPages.neighbour(" in header
    assert ".accessibilityElement(children: .combine)" in header
    assert ".contextMenu" in header and "PhoneTabRename.renameLabel" in header
    assert "PhoneTabRename.resetLabel" in header
    assert "parityVerbsWritable" in header
    assert "MissionTabRules.addLabel" in header and "addTab()" in header
    assert "MissionPages.showsDots(" in header
    assert ".frame(minWidth: 44, minHeight: 44)" in header
    assert "Button(" not in header.replace("DecryptButton(", "")
    assert ".lineLimit(" not in header


def test_the_page_change_runs_every_side_effect():
    code = _code(COMM.read_text())
    change = _between(code, ".onChange(of: terminalTab)", '.alert("Rename terminal"')
    assert "arm.disarm()" in change
    assert "MissionPages.swap(" in change
    assert "composerFocused = false" in change
    # Dictation writes from a base frozen at its start: it stops before the
    # swap, or the leaving page's words land in the arriving page's message.
    assert "DictationEngine.shared.stop()" in change
    assert change.index("DictationEngine.shared.stop()") < change.index("MissionPages.swap(")
    # Only Comm's own mic: a field elsewhere keeps listening.
    assert 'if DictationEngine.shared.isListening("comm.ask") {' in change
    assert change.index('isListening("comm.ask")') < change.index("DictationEngine.shared.stop()")
    # A page whose photo is still uploading parks its folder even when empty.
    assert "uploading: uploadingOwners.contains(stagingId)" in change
    assert 'note = ""' in change
    assert 'helper = ""' in change
    choose = _between(code, "private func chooseTerminal(", "private func addTab(")
    assert "arm.disarm()" not in choose and "MissionPages.swap(" not in choose


def test_the_tab_list_change_keeps_the_page_and_promotes_a_new_one():
    code = _code(COMM.read_text())
    tabs = _between(code, ".onChange(of: mission.tabs.map(\\.id))", ".onChange(of: terminalTab)")
    assert "MissionTabRules.selection(" in tabs
    assert "MissionPages.arrive(" in tabs
    assert tabs.index("MissionTabRules.selection(") < tabs.index("MissionPages.arrive(")
    assert "MissionPages.prune(" in tabs
    add = _between(code, "private func addTab()", "private func closeTab()")
    assert "pendingTab = result.detail" in add
    assert "terminalTab = result.detail" not in add
    close = _between(code, "private func closeTab()", "private func choose(")
    assert "let id = closingTab" in close
    assert "if terminalTab == id { terminalTab = \"\" }" in close


def test_the_drafts_follow_their_page():
    code = _code(COMM.read_text())
    assert "@State private var parked: [String: MissionPages.Parked] = [:]" in code
    upload = _between(code, "private func upload(", "private func keepPhoto(")
    assert "let owner = stagingId" in upload
    assert "client.upload(stagingId: owner" in upload
    assert "keepPhoto(" in upload and "staged.append(" not in upload
    keep = _between(code, "private func keepPhoto(", "private func controls(")
    assert "stagingId == owner" in keep


def test_the_follow_guard_keeps_a_neighbour_quiet():
    code = _code(CHAT.read_text())
    assert code.count("client.followConversation(") == 1
    guard = _between(code, "private func setFollow(", "private func take()")
    assert "client.conversationWatching == session" in guard
    assert "client.followConversation(on)" in guard
    assert code.count("setFollow(") == 5
    task = _between(code, ".task(id: ", "\n    }\n")
    assert "if selected { setFollow(following) }" in task
    take = _between(code, "private func take()", "\n    }\n")
    assert take.index("client.watchConversation(session)") < take.index("setFollow(following)")
    disappear = _between(code, ".onDisappear {\n", ".onChange(of: selected)")
    assert disappear.index("setFollow(false)") < disappear.index("watchConversation(nil")


def test_the_contract_says_pages():
    text = CONTRACT.read_text()
    assert text.count("Mission Control's terminals are pages") == 1
    assert "long-press a Mission Control tab on the Comm tab" not in text


def test_the_upload_state_belongs_to_its_page():
    code = _code(COMM.read_text())
    assert "@State private var uploadingOwners: Set<String> = []" in code
    assert "private var uploading: Bool { uploadingOwners.contains(stagingId) }" in code
    assert "@State private var uploading =" not in code
    upload = _between(code, "private func upload(", "private func keepPhoto(")
    assert upload.index("let owner = stagingId") < upload.index("uploadingOwners.insert(owner)")
    assert "defer { uploadingOwners.remove(owner) }" in upload
    assert 'note = "' not in upload.split('note = ""', 1)[1]


def test_a_late_refusal_stays_on_its_page():
    code = _code(COMM.read_text())
    say = _between(code, "private func say(", "\n    }\n")
    assert "if page == terminalTab { note = words }" in say
    # Every write's refusal goes through `say`: the only direct writes left
    # clear the note, plus the one inside `say`.
    direct = [l.strip() for l in code.splitlines() if "note = " in l and "var note" not in l]
    assert all(l == 'note = ""' or l == "if page == terminalTab { note = words }"
               for l in direct), direct
    closed = _between(code, "private func closed(", "static let olderMacSentence")
    assert "status(for: id)" in closed
    assert "if id == terminalTab { refusal }" in closed
    page = _between(code, "private func missionPage(", "private var dock")
    assert "closed(id)" in page
