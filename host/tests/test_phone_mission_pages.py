"""Lead Agents' terminals as pages on the phone: rules under swiftc, source pinned.

`ios/BobPhone/MissionPages.swift` holds the Foundation-only rules for the Comm
tab's pager — which pages there are and in what order, where the showing one
stands, what VoiceOver says, when a newly opened terminal becomes the showing
page, and how each page keeps its own unsent message. They are compiled here
and executed case by case; the phone job runs the same table
(`MissionPagesTests.swift`). The source pins hold `CommView.swift` and
`CommChatView.swift` to them.
"""
from pathlib import Path
import subprocess

import pytest

from tests import swift_build

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
RULES = PHONE / "MissionPages.swift"
DRAFTS = PHONE / "ChatDrafts.swift"
COMM = PHONE / "CommView.swift"
CHAT = PHONE / "CommChatView.swift"
CONTRACT = ROOT / "docs" / "phone-contract.md"

MAIN = r'''
import Foundation

typealias M = MissionPages
typealias D = ChatDrafts

let three = ["a", "b"]

@MainActor func store() -> D {
    D(directory: FileManager.default.temporaryDirectory
        .appendingPathComponent(UUID().uuidString))
}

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
                 == "Lead Agents terminal main, 1 of 3")
    precondition(M.spoken(label: "#2", position: M.position(of: "a", extra: three))
                 == "Lead Agents terminal #2, 2 of 3")
case "spoken_single_page_drops_position":
    precondition(M.spoken(label: "main", position: M.position(of: "", extra: []))
                 == "Lead Agents terminal main")
    precondition(M.spoken(label: "main", position: nil) == "Lead Agents terminal main")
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
    let r = D.arrive(kept: "", pending: "c", extra: ["a", "c"])
    precondition(r.shown == "c" && r.pending == "")
case "arrive_unlisted_pending_waits":
    let r = D.arrive(kept: "a", pending: "c", extra: ["a"])
    precondition(r.shown == "a" && r.pending == "c")
case "arrive_empty_pending_keeps":
    let r = D.arrive(kept: "a", pending: "", extra: ["a"])
    precondition(r.shown == "a" && r.pending == "")
case "arrive_vanished_kept_is_the_callers":
    // The vanish rule is MissionTabRules.selection's, applied by the caller:
    // whatever it passes as kept is what shows while nothing is pending.
    let r = D.arrive(kept: "", pending: "", extra: [])
    precondition(r.shown == "" && r.pending == "")
case "hello_never_becomes_another_pages_message":
    MainActor.assumeIsolated {
        let d = store()
        d.setText("hello", for: D.leadKey(""))
        precondition(d.text(D.leadKey("a")) == "" && d.text(D.chiefKey) == "")
        precondition(d.text(D.leadKey("")) == "hello")
    }
case "each_page_keeps_its_own_words_and_folder":
    MainActor.assumeIsolated {
        let d = store()
        let main = d.stagingId(for: D.leadKey(""))
        precondition(main == d.stagingId(for: D.leadKey("")))
        precondition(main != d.stagingId(for: D.leadKey("a")))
        d.setText("for b", for: D.leadKey("b"))
        precondition(d.text(D.leadKey("b")) == "for b")
    }
case "a_picture_lands_on_the_page_it_was_picked_for":
    MainActor.assumeIsolated {
        let d = store()
        let folder = d.stagingId(for: D.leadKey(""))
        let picture = D.Picture(data: Data([1]), name: "p.jpg")
        d.add(picture, to: D.leadKey(""))
        precondition(d.draft(D.leadKey("")).uploading)
        d.setText("x", for: D.leadKey("a"))
        d.finished(picture.id, on: D.leadKey(""), path: "s1/p.jpg")
        precondition(d.draft(D.leadKey("")).paths == ["s1/p.jpg"])
        precondition(d.draft(D.leadKey("a")).paths.isEmpty)
        precondition(d.stagingId(for: D.leadKey("")) == folder)
    }
case "sent_clears_only_its_page":
    MainActor.assumeIsolated {
        let d = store()
        d.setText("m", for: D.leadKey(""))
        d.setText("x", for: D.leadKey("a"))
        let folder = d.stagingId(for: D.leadKey("a"))
        d.clear(D.leadKey("a"))
        precondition(!d.draft(D.leadKey("a")).holdsAnything)
        precondition(d.stagingId(for: D.leadKey("a")) != folder)
        precondition(d.text(D.leadKey("")) == "m")
    }
case "prune_drops_a_closed_tab_never_main":
    MainActor.assumeIsolated {
        let d = store()
        d.setText("m", for: D.leadKey(""))
        d.setText("c", for: D.chiefKey)
        d.setText("x", for: D.leadKey("a"))
        d.setText("y", for: D.leadKey("b"))
        // A stale picture drops nothing.
        d.prune(keeping: [D.leadKey("b")], fresh: false)
        precondition(d.text(D.leadKey("a")) == "x")
        d.prune(keeping: [D.leadKey("b")], fresh: true)
        precondition(d.text(D.leadKey("a")) == "" && d.text(D.leadKey("b")) == "y")
        d.prune(keeping: [], fresh: true)
        precondition(d.text(D.leadKey("")) == "m" && d.text(D.chiefKey) == "c")
    }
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
    "hello_never_becomes_another_pages_message",
    "each_page_keeps_its_own_words_and_folder",
    "a_picture_lands_on_the_page_it_was_picked_for",
    "sent_clears_only_its_page",
    "prune_drops_a_closed_tab_never_main",
]


@pytest.fixture(scope="module")
def rules_binary(tmp_path_factory):
    folder = tmp_path_factory.mktemp("mission-pages")
    return swift_build.build([RULES, DRAFTS], name="rules",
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


def test_the_pager_pages_by_tab_id():
    code = _code(COMM.read_text())
    assert "terminalTabStrip" not in code
    assert code.count(".tabViewStyle(.page(indexDisplayMode: .never))") == 1
    assert code.count("TabView(selection: $terminalTab)") == 1
    # Comm pages main and its extras; the Chief Agent tab his one page.
    assert "ForEach(pageIds, id: \\.self)" in code
    assert "guard pinned else { return MissionPages.ids(extra: extraIds) }" in code
    assert "missionPage(id).tag(id)" in code
    # The showing page's alone, and never one hidden under the Chief's queue.
    assert code.count("selected: chatShown && id == terminalTab") == 1
    assert "private var chatShown: Bool { selected && (!chief || pane == .chat) }" in code
    assert "CommChatView(client: client, session: pageSession(id)" in code
    # No custom paging gesture: the pager's own scroll yields to the inner
    # scrollers (the pills, the chat).
    assert ".highPriorityGesture(" not in code
    assert "DragGesture(" not in code


def test_the_pager_keeps_one_typing_field_outside_the_pages():
    code = _code(COMM.read_text())
    assert code.count("MessageField(") == 1
    assert _code((PHONE / "MessageField.swift").read_text()).count("CyberTextField(") == 1
    page = _between(code, "private func missionPage(", "private var dock")
    assert "MessageField(" not in page and "refusal" not in page
    body = _between(code, "private var chatPage", ".background(ChatInk.bg)")
    assert body.index("TabView(selection: $terminalTab)") < body.index("dock")


def test_the_header_speaks_steps_and_renames():
    code = _code(COMM.read_text())
    header = _between(code, "private var leadBar", "private func chooseTerminal(")
    bars = _code((PHONE / "LookBars.swift").read_text())
    assert "MissionPages.spoken(" in header
    # The bar's face carries VoiceOver's up and down.
    assert ".accessibilityAdjustableAction" in bars and "adjust: { forward in" in header
    assert "MissionPages.neighbour(" in header
    assert ".accessibilityElement(children: .combine)" in bars
    assert ".contextMenu" in header and "PhoneTabRename.renameLabel" in header
    assert "PhoneTabRename.resetLabel" in header
    assert "parityVerbsWritable" in header
    # Another lead is opened from the picker the name opens.
    assert "LeadPicker(" in code and "open: { addTab() }" in code
    assert '"Open another lead"' in (PHONE / "ChatHeader.swift").read_text()
    assert "MissionPages.showsDots(" in header
    assert ".frame(minWidth: 44, minHeight: 44)" in header
    assert "Button(" not in header.replace("DecryptButton(", "").replace("LookBarButton(", "")
    assert ".lineLimit(" not in header


def test_the_page_change_runs_every_side_effect():
    code = _code(COMM.read_text())
    change = _between(code, ".onChange(of: terminalTab)", '.alert("Rename terminal"')
    assert "arm.disarm()" in change
    # Each page's draft is its own (`ChatDrafts`): nothing is moved.
    assert "drafts." not in change
    assert "fullHeight = false" in change
    assert "composerFocused = false" in change
    # Dictation writes from a base frozen at its start: it stops, or the
    # leaving page's words land in the arriving page's message.
    assert "DictationEngine.shared.stop(" in change
    # Only Comm's own mic: a field elsewhere keeps listening.
    assert 'if DictationEngine.shared.isListening("comm.ask") {' in change
    assert change.index('isListening("comm.ask")') < change.index("DictationEngine.shared.stop(")
    assert 'note = ""' in change
    assert 'helper = ""' in change
    choose = _between(code, "private func chooseTerminal(", "private func addTab(")
    assert "arm.disarm()" not in choose


def test_the_tab_list_change_keeps_the_page_and_promotes_a_new_one():
    code = _code(COMM.read_text())
    tabs = _between(code, ".onChange(of: mission.tabs.map(\\.id))", ".onChange(of: terminalTab)")
    assert "MissionTabRules.selection(" in tabs
    assert "ChatDrafts.arrive(" in tabs
    assert tabs.index("MissionTabRules.selection(") < tabs.index("ChatDrafts.arrive(")
    assert "drafts.prune(" in tabs
    assert "fresh: client.status == .live" in tabs
    add = _between(code, "private func addTab()", "private func closeTab()")
    assert "pendingTab = result.detail" in add
    assert "terminalTab = result.detail" not in add
    close = _between(code, "private func closeTab()", "private func choose(")
    assert "let id = closingTab" in close
    assert "if terminalTab == id { terminalTab = \"\" }" in close


def test_the_drafts_follow_their_page():
    code = _code(COMM.read_text())
    assert "chief ? ChatDrafts.chiefKey : ChatDrafts.leadKey(terminalTab)" in code
    upload = _between(code, "private func upload(", "struct HelperConversationPane")
    assert "let folder = drafts.stagingId(for: key)" in upload
    assert "client.upload(stagingId: folder" in upload
    # The picture lands on the page it was picked for, whatever shows now.
    assert "drafts.finished(id, on: key" in upload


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
    assert text.count("Lead Agents' terminals are pages") == 1
    assert "long-press a Lead Agents tab on the Comm tab" not in text


def test_the_upload_state_belongs_to_its_page():
    drafts = _code((PHONE / "ChatDrafts.swift").read_text())
    assert "var uploading: Bool { pictures.contains" in drafts
    code = _code(COMM.read_text())
    assert "@State private var uploading" not in code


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


def test_phone_closes_an_extra_terminal_from_its_name():
    """6 Dec 2026: press and hold the terminal's name offers Close terminal
    on an extra terminal (never main), through one confirmation."""
    code = _code(COMM.read_text())
    verbs = _between(code, "private var moreVerbs", "private func askClose(")
    assert "if !terminalTab.isEmpty {" in verbs
    assert "DecryptButton(MissionTabRules.closeVerb, role: .destructive) { askClose() }" in verbs
    ask = _between(code, "private func askClose()", "private func askEnd()")
    assert "title: MissionTabRules.closeQuestion" in ask
    assert "perform: { closeTab() }" in ask
    bar = _between(code, "private var leadBar", "private var moreVerbs")
    assert ".contextMenu { moreVerbs }" in bar and ".accessibilityActions" in bar
