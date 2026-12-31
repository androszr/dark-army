"""The phone's one message field (`plans/2026-12-22-phone-redesign-7-chief-leads-message-field.md`).

`MessageFieldRules`, `FieldLines`, `ChatJump` and `ChatOutgoing` are
Foundation only: compiled here with the two shared rule files and run case by
case. The source pins hold the chat to them: the refused microphone is said,
Open Settings is for the permission reason alone, no notice clears the draft,
and a message is queued, never posted and forgotten.
"""
from pathlib import Path
import subprocess

import pytest

from dark_army_daemon import conversation
from tests import swift_build

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
RULES = ("CommRules.swift", "CommChat.swift", "MessageFieldRules.swift",
         "FieldLines.swift", "ChatJump.swift", "ChatOutgoing.swift",
         "ChatPageRules.swift", "PillRule.swift", "ChatDrafts.swift",
         "ChiefPaneRules.swift")

MAIN = r'''
import Foundation

typealias R = MessageFieldRules
typealias O = ChatOutgoing

func turn(_ seq: Int, _ text: String, _ ts: Double) -> CommChat.Turn {
    CommChat.Turn(seq: seq, kind: "user", ts: ts, text: text)
}
func record(_ id: String, _ state: String, _ text: String = "hello",
            error: String = "", at: Double = 1000) -> O.Record {
    O.Record(id: id, text: text, state: state, lastError: error, createdAt: at)
}
func lines(_ n: Int) -> [FieldLines.Line] {
    (0..<n).map { FieldLines.Line(top: Double($0) * 22, height: 22) }
}

switch CommandLine.arguments[1] {
case "button":
    precondition(R.button(hasWords: true, hasPicture: false, status: "thinking", listening: false) == .send)
    precondition(R.button(hasWords: false, hasPicture: true, status: "ready", listening: false) == .send)
    precondition(R.button(hasWords: false, hasPicture: false, status: "thinking", listening: false) == .stop)
    precondition(R.button(hasWords: false, hasPicture: false, status: "ready", listening: false) == .talk)
    precondition(R.button(hasWords: true, hasPicture: false, status: "ready", listening: true) == .stopDictating)
    precondition(R.button(hasWords: false, hasPicture: false, status: "off", listening: false) == .send)
    precondition(!R.canSend(hasWords: true, hasPicture: false, status: "starting", length: 3, uploading: false))
    precondition(!R.canSend(hasWords: true, hasPicture: false, status: "ready", length: 2001, uploading: false))
    precondition(!R.canSend(hasWords: true, hasPicture: false, status: "ready", length: 3, uploading: true))
    precondition(R.canSend(hasWords: true, hasPicture: false, status: "thinking", length: 3, uploading: false))
    precondition(R.blockedReason(length: 3, uploading: false) == nil)
    precondition(R.blockedReason(length: 2001, uploading: false) == CommRules.overCapLine(length: 2001))
case "placeholder":
    precondition(R.placeholder(name: "Chief Agent", chief: true, status: "ready", questionOpen: false, macSilent: false) == "Message or hold to talk")
    precondition(R.placeholder(name: "Alpha", chief: false, status: "ready", questionOpen: false, macSilent: false) == "Message Alpha")
    precondition(R.placeholder(name: "Alpha", chief: false, status: "ready", questionOpen: true, macSilent: false) == CommChat.ownWordsPlaceholder)
    precondition(R.placeholder(name: "Alpha", chief: true, status: "ready", questionOpen: true, macSilent: true) == "Will send when your Mac is back")
case "menu":
    let chief = R.menu(chief: true, draftEmpty: true)
    precondition(chief[1] == .phrase(label: "/waiting", line: "/waiting", fills: false))
    precondition(chief.contains { if case .phrase(let l, _, true) = $0 { return l == "Fix it\u{2026}" }; return false })
    precondition(!R.menu(chief: true, draftEmpty: false).contains { if case .phrase(_, _, true) = $0 { return true }; return false })
    precondition(chief.contains(.addPhoto) && chief.contains(.takePicture) && chief.contains(.newCard) && chief.last == .clearChat)
    let lead = R.menu(chief: false, draftEmpty: true)
    precondition(lead.first == .phrase(label: "Needs me", line: "What needs me right now?", fills: false))
    precondition(R.isPhrase("Proceed with your recommendation."))
    precondition(!R.isPhrase("Proceed with your recommendation, but slowly."))
case "lines":
    func n(_ available: Double, focused: Bool = true, draft: Bool = true, ax: Bool = false,
           full: Bool = false, lineHeight: Double = 22, extra: Double = 0) -> Int {
        R.lines(focused: focused, hasDraft: draft, accessibility: ax, full: full,
                available: available, lineHeight: lineHeight, extra: extra)
    }
    precondition(n(347) == 8)
    precondition(n(316) == 8)
    precondition(n(270) == 4)
    precondition(n(347, focused: false) == 3)
    precondition(n(347, focused: false, draft: false) == 1)
    precondition(n(347, ax: true, lineHeight: 53) == 4)
    precondition(n(100, ax: true, lineHeight: 53) == 2)
    precondition(n(347, full: true) == 15)
    precondition(n(347, extra: 100) == 4)
case "count":
    precondition(R.count(length: 30, lines: 3, shown: 8) == "")
    precondition(R.count(length: 500, lines: 12, shown: 8) == "500")
    precondition(R.count(length: 1600, lines: 3, shown: 8) == "1,600 / 2,000")
case "shape":
    // The answer never depends on the shape already shown.
    for length in 1...120 {
        let oneRow = (length + 25) / 26
        let a = FieldLines.controlsUnder(linesAtOneRowWidth: oneRow, accessibility: false)
        precondition(a == FieldLines.controlsUnder(linesAtOneRowWidth: oneRow, accessibility: false))
        precondition(a == (oneRow > 1))
    }
    precondition(FieldLines.controlsUnder(linesAtOneRowWidth: 1, accessibility: true))
case "caret":
    let many = lines(20)
    // Typing at the end.
    var w = FieldLines.window(lines: many, limit: 8, caret: 19, offset: 0)
    precondition(w.first == 12 && w.offset == 264 && w.height == 176)
    // A caret already inside moves nothing.
    w = FieldLines.window(lines: many, limit: 8, caret: 15, offset: 264)
    precondition(w.first == 12)
    // Up past the top: by the lines needed and no more.
    w = FieldLines.window(lines: many, limit: 8, caret: 11, offset: 264)
    precondition(w.first == 11)
    w = FieldLines.window(lines: many, limit: 8, caret: 0, offset: 264)
    precondition(w.first == 0 && w.offset == 0)
    // Deleting back to one line leaves no empty rows.
    w = FieldLines.window(lines: lines(1), limit: 8, caret: 0, offset: 264)
    precondition(w.offset == 0 && w.height == 22)
    // A tall emoji line keeps a whole line at the top.
    var tall = lines(10)
    tall[9].height = 30
    w = FieldLines.window(lines: tall, limit: 4, caret: 9, offset: 0)
    precondition(w.offset == tall[6].top && w.offset + w.height == tall[9].top + 30)
    // Every height and caret: a whole line at the top, the caret inside.
    for limit in 1...20 {
        for caret in 0..<20 {
            for offset in [0.0, 11, 130, 264, 900] {
                let got = FieldLines.window(lines: many, limit: limit, caret: caret, offset: offset)
                precondition(got.offset == many[got.first].top)
                precondition(many[caret].top >= got.offset)
                precondition(many[caret].top + 22 <= got.offset + got.height)
            }
        }
    }
    precondition(FieldLines.settled(lines: many, limit: 8, offset: 34).offset == 44)
case "jump":
    precondition(ChatJump.glideSeconds == 0.25)
    precondition(ChatJump.start(offset: 0, end: 10_000, viewport: 600, reduced: false) == 9550)
    precondition(ChatJump.start(offset: 9800, end: 10_000, viewport: 600, reduced: false) == 9800)
    precondition(ChatJump.start(offset: 0, end: 10_000, viewport: 600, reduced: true) == 10_000)
    precondition(ChatJump.position(elapsed: 0, from: 100, end: 500) == 100)
    precondition(ChatJump.position(elapsed: 0.25, from: 100, end: 500) == 500)
    precondition(ChatJump.position(elapsed: 0.1, from: 100, end: 500) > 300)
    precondition(ChatJump.distance(offset: 0, end: 1800, viewport: 600) == "near")
    precondition(ChatJump.distance(offset: 0, end: 1801, viewport: 600) == "far")
case "outgoing":
    let none: [CommChat.Turn] = []
    func one(_ r: O.Record, turns: [CommChat.Turn] = [], silent: Bool = false, now: Double = 1001) -> [O.Bubble] {
        O.bubbles(records: [r], turns: turns, macSilent: silent, now: now)
    }
    precondition(one(record("a", "queued")).first?.shape == .sending)
    precondition(one(record("a", "sending"), silent: true).first?.shape == .waitsForMac)
    precondition(one(record("a", "sent"), silent: true).first?.shape == .waitsForMac)
    precondition(one(record("a", "accepted")).first?.shape == .sent)
    precondition(one(record("a", "done"), now: 1000 + 181).first?.shape == .unseen)
    precondition(one(record("a", "done"), now: 1000 + 3601).isEmpty)
    precondition(one(record("a", "done"), turns: [turn(1, "hello", 1002)]).isEmpty)
    precondition(one(record("a", "stuck", error: "no"), turns: none).first?.shape == .notSent(reason: "no"))
    precondition(one(record("a", "refused", error: "no"), now: 9_000_000).first?.text == "hello")
    // Two equal messages need two turns.
    let two = O.bubbles(records: [record("a", "done"), record("b", "done", at: 1001)],
                        turns: [turn(1, "hello", 1002)], macSilent: false, now: 1003)
    precondition(two.map(\.id) == ["b"])
    precondition(O.returnedReason("your Mac was away.", pictures: 2)
                 == "Not sent \u{2014} your Mac was away. Your words and both pictures are back in the field.")
    // A message takes up to eight.
    precondition(O.returnedReason("no", pictures: 3).hasSuffix("all 3 pictures are back in the field."))
case "header":
    typealias P = ChatPageRules
    precondition(P.stateWords(status: "ready", waiting: false, silent: "", working: nil) == "Ready")
    precondition(P.stateWords(status: "thinking", waiting: false, silent: "", working: 72) == "Working \u{00B7} 1:12")
    precondition(P.stateWords(status: "thinking", waiting: true, silent: "", working: 72) == "Waiting for you")
    precondition(P.stateWords(status: "off", waiting: false, silent: "", working: nil) == "Off")
    precondition(P.stateWords(status: "starting", waiting: false, silent: "", working: nil) == "Starting")
    precondition(P.stateWords(status: "ready", waiting: false, silent: "Last heard 12 min ago", working: nil)
                 == "Last heard 12 min ago")
    precondition(P.clock(3723) == "1:02:03")
    precondition(P.working(72, helpers: 2) == "Working \u{00B7} 1:12 \u{00B7} 2 helpers")
    precondition(P.working(nil, helpers: 0) == "Working")
case "empty":
    typealias P = ChatPageRules
    precondition(P.greeting(hour: 6) == "Good morning")
    precondition(P.greeting(hour: 13) == "Good afternoon")
    precondition(P.greeting(hour: 2) == "Good evening")
    precondition(P.emptyLine(questions: 2, needs: 5) == "2 questions wait for you.")
    precondition(P.emptyLine(questions: 0, needs: 1) == "1 thing needs you.")
    precondition(P.emptyLine(questions: 0, needs: 0) == "Nothing waits for you.")
    precondition(P.otherNeeds(2) == "2 other things need you")
case "ask":
    typealias P = ChatPageRules
    func a(_ permission: Bool, _ n: Int, _ multi: Bool = false, _ options: Int = 2,
           _ id: String = "q", _ dismissed: String = "") -> P.Ask {
        P.ask(permission: permission, questions: n, multiSelect: multi, options: options,
              id: id, dismissed: dismissed)
    }
    precondition(a(true, 1) == .permission)
    precondition(a(false, 0) == .none)
    precondition(a(false, 1) == .single)
    precondition(a(false, 2) == .several)
    precondition(a(false, 1, true) == .several)
    // Nothing to press: the field stays, and typing answers it.
    precondition(a(false, 1, false, 0) == .none)
    precondition(a(false, 1, false, 2, "q", "q") == .none)
    precondition(a(false, 1, false, 2, "r", "q") == .single)
case "merge":
    typealias P = ChatPageRules
    precondition(P.mergeCard(named: ["a"], offered: ["a", "b"]) == "a")
    precondition(P.mergeCard(named: ["a", "a"], offered: ["a"]) == "a")
    precondition(P.mergeCard(named: ["a", "b"], offered: ["a", "b"]) == nil)
    precondition(P.mergeCard(named: ["a"], offered: []) == nil)
    precondition(P.mergeCard(named: [], offered: ["a"]) == nil)
case "label":
    precondition(PillRule.chief(.needsYou(1), questions: 3).state == .needsYou(3))
    precondition(PillRule.chief(.needsYou(1), questions: 0).state == .needsYou(1))
    precondition(PillRule.chief(.notAnswering(asOf: 5), questions: 3).state == .notAnswering(asOf: 5))
    precondition(PillRule.chief(.away, questions: 2).questions)
    precondition(!PillRule.chief(.unpaired, questions: 2).questions)
    precondition(ChatPageRules.shortJump("\u{2193} Newest") == "\u{2193}")
    precondition(ChatPageRules.shortJump("\u{2193} 12 new") == "\u{2193} 12")
    // The Queue | Chat switch: what is drawn, what is said, when it calls.
    typealias Q = ChiefPaneRules
    precondition(Q.queueName == "Queue" && Q.chatName == "Chat")
    for (awake, snoozed, known, drawn, spoken, calls) in [
        (3, 0, true, "Queue \u{00B7} 3", "Queue, 3 questions wait", true),
        (1, 0, true, "Queue \u{00B7} 1", "Queue, 1 question waits", true),
        (0, 0, true, "Queue \u{00B7} 0", "Queue, no question waits", false),
        (2, 1, true, "Queue \u{00B7} 2 \u{00B7} 1 snoozed", "Queue, 2 questions wait, 1 snoozed", true),
        (0, 1, true, "Queue \u{00B7} 0 \u{00B7} 1 snoozed", "Queue, no question waits, 1 snoozed", false),
        (3, 1, false, "Queue", "Queue", false),
    ] {
        let badge = Q.queue(awake: awake, snoozed: snoozed, known: known)
        precondition(Q.words(badge) == drawn && badge.spoken == spoken && badge.calls == calls)
        // Only the awake number takes the coral.
        precondition(badge.count == (known ? String(awake) : ""))
    }
    precondition(ChatPageRules.showsSwitch(fullHeight: false, typing: false, largestText: true))
    precondition(ChatPageRules.showsSwitch(fullHeight: false, typing: true, largestText: false))
    precondition(!ChatPageRules.showsSwitch(fullHeight: false, typing: true, largestText: true))
    precondition(!ChatPageRules.showsSwitch(fullHeight: true, typing: false, largestText: false))
    precondition(ChatPageRules.hisLine(permission: true, questions: 1)
        == "The Chief Agent needs your permission")
    precondition(ChatPageRules.hisLine(permission: false, questions: 2)
        == "The Chief Agent asks you something")
    precondition(ChatPageRules.hisLine(permission: false, questions: 0) == "")
case "failure":
    typealias P = ChatPageRules
    // A chat nothing was written in yet is new, not failed.
    precondition(P.loadFailure(reason: P.notWrittenYet, settled: true, unreachable: false) == nil)
    precondition(P.loadFailure(reason: "gone", settled: true, unreachable: false) == "gone")
    precondition(P.loadFailure(reason: "", settled: false, unreachable: true) == "Can't reach the Mac")
    precondition(P.loadFailure(reason: "", settled: true, unreachable: true) == nil)
    precondition(P.loadFailure(reason: "", settled: false, unreachable: false) == nil)
case "landing":
    let longer = [turn(1, "no, not that one", 1002)]
    let same = [turn(1, "no", 1002)]
    func shown(_ state: String, _ turns: [CommChat.Turn], lost: Bool = false) -> Int {
        var r = record("a", state, "no")
        r.replyLost = lost
        return O.bubbles(records: [r], turns: turns, macSilent: false, now: 1003).count
    }
    // A Mac refusal is never read as landed.
    precondition(shown("refused", longer) == 1 && shown("stuck", same) == 1)
    // With no answer, only the same words are proof.
    precondition(shown("sent", longer) == 1 && shown("sent", same) == 0)
    precondition(shown("stuck", longer, lost: true) == 1 && shown("stuck", same, lost: true) == 0)
    precondition(shown("accepted", longer) == 0)
    // A taken message whose words landed in another order is the same one.
    let long = "please look at the whole of the release notes, which I pressed"
    let damaged = [turn(1, "please look at the whole of the release noteshich I pressed, w", 1002)]
    let sent = [record("a", "done", long), record("b", "done", long, at: 1001)]
    precondition(O.bubbles(records: sent, turns: damaged, macSilent: false, now: 1003).map(\.id) == ["b"])
    precondition(O.bubbles(records: [record("a", "sent", long)], turns: damaged,
                           macSilent: false, now: 1003).count == 1)
case "session":
    typealias P = ChatPageRules
    precondition(P.activeSession(chief: true, chiefTab: nil, extra: nil, main: "lead") == "")
    precondition(P.activeSession(chief: true, chiefTab: "c", extra: nil, main: "lead") == "c")
    precondition(P.activeSession(chief: false, chiefTab: "c", extra: "x", main: "lead") == "x")
    precondition(P.activeSession(chief: false, chiefTab: nil, extra: nil, main: "lead") == "lead")
case "talk":
    typealias P = ChatPageRules
    precondition(P.talkArrival(over: .none) == .listen)
    precondition(P.talkArrival(over: .single) == .bringFieldBack)
    for ask in [P.Ask.several, .permission] {
        guard case .refuse(let why) = P.talkArrival(over: ask) else { fatalError("listened") }
        precondition(why.hasPrefix("Not listening"))
    }
case "hold":
    precondition(R.holdsToTalk(talks: true, focused: false, empty: true, pressing: false))
    // The first words arrive under the finger: the gesture stays.
    precondition(R.holdsToTalk(talks: true, focused: false, empty: false, pressing: true))
    precondition(!R.holdsToTalk(talks: true, focused: false, empty: false, pressing: false))
    precondition(!R.holdsToTalk(talks: true, focused: true, empty: true, pressing: false))
    precondition(!R.holdsToTalk(talks: false, focused: false, empty: true, pressing: false))
case "drafts":
    MainActor.assumeIsolated {
        let folder = URL(fileURLWithPath: NSTemporaryDirectory())
            .appendingPathComponent(UUID().uuidString, isDirectory: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let day = 86_400.0
        let d = ChatDrafts(directory: folder)
        d.now = { 1000 }
        d.open(pairingToken: "t", now: 1000)
        d.setText("words", for: "chief")
        d.add(ChatDrafts.Picture(path: "s/a.jpg", name: "a.jpg"), to: "chief")
        d.add(ChatDrafts.Picture(data: Data([1]), name: "b.jpg", failed: true), to: "chief")
        // Only what went is removed; the picture that did not go stays.
        d.sent("chief", text: "words", paths: d.draft("chief").paths)
        precondition(d.text("chief") == "")
        precondition(d.draft("chief").pictures.map(\.name) == ["b.jpg"])
        // Typed on to the line during Face ID: the sent line cannot go twice.
        d.setText("ship it and more", for: "lead:")
        d.sent("lead:", text: "ship it", paths: [])
        precondition(d.text("lead:") == "and more")
        precondition(ChatDrafts.remaining(now: "nothing else", sent: "no") == "nothing else")
        precondition(ChatDrafts.remaining(now: "say no", sent: "no") == "say no")
        // Untouched and written again, a draft still ages out.
        d.flushNow()
        d.now = { 1000 + 6 * day }
        d.flushNow()
        let soon = ChatDrafts(directory: folder)
        soon.open(pairingToken: "t", now: 1000 + 6 * day)
        precondition(soon.text("lead:") == "and more")
        soon.now = { 1000 + 6 * day }
        soon.flushNow()
        let late = ChatDrafts(directory: folder)
        late.open(pairingToken: "t", now: 1000 + 8 * day)
        precondition(late.text("lead:") == "")
    }
default:
    fatalError("unknown case")
}
print("ok")
'''

CASES = ["button", "placeholder", "menu", "lines", "count", "shape", "caret", "jump", "outgoing",
         "header", "empty", "ask", "merge", "label", "failure",
         "landing", "session", "hold", "drafts", "talk"]


@pytest.fixture(scope="module")
def rules_binary(tmp_path_factory):
    folder = tmp_path_factory.mktemp("message-field")
    return swift_build.build([PHONE / name for name in RULES], name="rules",
                             harness=MAIN, missing="skip", into=folder)


@pytest.mark.parametrize("case", CASES)
def test_the_rules(rules_binary, case):
    out = subprocess.run([str(rules_binary), case], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


@pytest.mark.parametrize("name", ["MessageFieldRules.swift", "FieldLines.swift",
                                  "ChatJump.swift", "ChatOutgoing.swift",
                                  "ChatPageRules.swift"])
def test_the_rule_files_are_foundation_only(name):
    # The switch's words travel with the page's rules.
    files = {"ChatPageRules.swift": (name, "ChiefPaneRules.swift")}.get(name, (name,))
    imports = [line for file in files for line in (PHONE / file).read_text().splitlines()
               if line.startswith("import ")]
    assert imports == ["import Foundation"] * len(files)


def test_the_chat_says_why_the_microphone_did_not_start():
    field = (PHONE / "MessageField.swift").read_text()
    panel = (PHONE / "TalkPanel.swift").read_text()
    assert "noteField" in field
    assert "MicNotice(" in field
    # Open Settings is for the permission reason only.
    assert panel.count('"Open Settings"') == 1
    assert "if kind == .consent" in panel
    # No notice touches what was typed.
    notice = panel[panel.index("struct MicNotice"):]
    assert "drafts." not in notice and "setText" not in notice


def test_the_chat_queues_its_message_and_keeps_one_record():
    comm = (PHONE / "CommView.swift").read_text()
    assert "client.enqueue(action: PhoneActions.terminalInput" in comm
    for gone in ("@State private var draft", "@State private var staged",
                 "@State private var echoes", "@State private var parked", "sendChain",
                 "chiefPane"):
        assert gone not in comm


def test_no_menu_offers_to_hide_the_keyboard():
    for name in ("MessageField.swift", "MessageFieldRules.swift"):
        assert "Hide keyboard" not in (PHONE / name).read_text()


def test_there_is_one_switch_and_one_way_to_the_queue():
    comm = (PHONE / "CommView.swift").read_text()
    bar = (PHONE / "PhoneTopBar.swift").read_text()
    assert comm.count("LookSegments(") == 1
    # The link is read once, by the tab that owns both sides.
    assert "router.takeQueue()" in comm and "takeQueue" not in bar
    # Needs you is the bar's one push.
    assert bar.count("navigationDestination(") == 1
    pages = (PHONE / "ChiefAgent.swift").read_text() + (PHONE / "NewLookView.swift").read_text()
    assert '"Questions"' not in pages
    assert "ChiefQueueDesk()" in comm


def test_every_held_answer_asks_first_then_sends_with_no_task():
    ask = (PHONE / "MessageAsk.swift").read_text()
    press = ask[ask.index("enum ChatHeldPress"):ask.index("struct MessageAsk")]
    assert press.index("authorize()") < press.index("guard still()") < press.index(".press(id:")
    for name in ("MessageAsk.swift", "ChiefAgent.swift", "ChatCardPhoneView.swift"):
        text = (PHONE / name).read_text()
        for block in text.split("send: {")[1:]:
            assert "Task" not in block[:block.index("})") + 2], name
    assert "AnswerBox.sendHeld(" in (PHONE / "AskPress.swift").read_text()


def test_the_single_question_is_held_where_needs_you_holds_it():
    ask = (PHONE / "MessageAsk.swift").read_text()
    single = ask[ask.index("struct MessageAsk"):]
    assert "answerId" not in ask
    assert "LookPresses" not in single and "HeldPress" not in single
    assert "AnswerBox.sendHeld(" not in ask
    for wired in ("AskPress.shared", "PressID.answer(session: session",
                  "press.answers.behavior(for: id)",
                  "press.undoAnswer(session: session",
                  "AskPress.shared.answer(session: session",
                  "press.answerNote("):
        assert wired in single, wired
    press = (PHONE / "AskPress.swift").read_text()
    core = press.split("func answer(session: String", 1)[1].split("\n    }\n", 1)[0]
    assert "PressID.answer(session: session" in core
    assert core.index("passes(client)") < core.index("stillAsks(") < core.index(
        "answers.hold(")
    # Both entries of the one screen-side press reach that one hold.
    # The one question, and a walked dialog's whole set.
    assert press.count("answers.hold(") == 2
    assert "await answer(session: item.sessionId, under: item.id" in press


def test_a_new_chat_is_told_by_the_macs_own_sentence():
    rules = (PHONE / "ChatPageRules.swift").read_text()
    assert f'static let notWrittenYet = "{conversation.NO_TRANSCRIPT_REASON}"' in rules


def test_a_pick_waits_while_answer_all_is_held():
    single = (PHONE / "ChiefAgent.swift").read_text().split(
        "private func singleBody(", 1)[1].split("if open {", 1)[0]
    assert "ChiefQueueSend.heldGroupId(group.key)" in single


def test_one_card_merge_is_held_under_one_id():
    ask = (PHONE / "MessageAsk.swift").read_text()
    assert "CardPress.id(.reviewMerge, card: card)" in ask
    assert "board:merge:" not in ask


def test_one_question_is_read_taken_the_same_way_from_both_places():
    queue = (PHONE / "ChiefQueueSend.swift").read_text()
    assert "static func inPlay(id itemId: String" in queue
    for name in ("ChiefAgent.swift", "ChatCardPhoneView.swift"):
        assert "ChiefQueueSend.inPlay(id:" in (PHONE / name).read_text(), name


def test_the_plus_and_the_round_button_are_finger_sized():
    field = (PHONE / "MessageField.swift").read_text()
    for name in ("plusSide", "roundSide"):
        side = float(field.split(f"static let {name}: CGFloat = ", 1)[1].split("\n")[0])
        assert side >= 44, name
    # One set of views in both shapes, so the text view is never rebuilt.
    assert field.count("FieldShape(under: under) {") == 1


def test_the_strip_and_the_escape_gesture_close_the_keyboard():
    header = (PHONE / "ChatHeader.swift").read_text()
    strip = header[header.index("struct FocusStrip"):header.index("struct LeadPicker")]
    assert "chrome.closeSignal += 1" in strip
    assert '.accessibilityLabel("Close keyboard")' in strip
    assert '.accessibilityAction(named: "Close keyboard")' in strip
    comm = (PHONE / "CommView.swift").read_text()
    assert ".onChange(of: chrome.closeSignal) { _, _ in composerFocused = false }" in comm
    assert "accessibilityPerformEscape" in (PHONE / "CyberComposer.swift").read_text()


def test_silence_send_and_the_jump_are_wired_as_the_criteria_say():
    comm = (PHONE / "CommView.swift").read_text()
    assert "knowsItIsAway" not in comm.split("private func outgoing(", 1)[1].split(
        "private func rescueReason(", 1)[0]
    assert comm.count("macSilent: client.macIsSilent") == 2
    send = comm.split("private func send(_ pressed: String? = nil) {", 1)[1].split(
        "\n    }\n", 1)[0]
    assert send.index("guard refusal.isEmpty") < send.index("composerFocused = false")
    chat = (PHONE / "CommChatView.swift").read_text()
    own = chat.split(".onChange(of: echoes.count + outgoing.count)", 1)[1].split(
        ".onChange(of: running)", 1)[0]
    assert "keeper.jumpToEnd(reduced: reduceMotion)" in own
    assert "!asksInField && client.snapshot.permissions" in chat
    field = (PHONE / "MessageField.swift").read_text()
    assert ".simultaneousGesture(DragGesture" not in field
    assert "static let largeSide: CGFloat = 52" in field


def test_a_typed_message_the_mac_refused_is_never_aged_out():
    receipts = (PHONE / "Receipts.swift").read_text()
    rule = receipts.split("var holdsUnsentWords: Bool {", 1)[1].split("\n    }\n", 1)[0]
    assert 'fields["text"] != nil' in rule and 'fields["other_text"] != nil' in rule
    assert receipts.count("$0.holdsUnsentWords") == 3


def test_the_pull_edge_takes_no_height_from_a_button():
    """The strip that pulls to full height is the padding above the shell's
    contents and nothing more, laid over the shell after that padding."""
    field = (PHONE / "MessageField.swift").read_text()
    assert "static let pullEdge: CGFloat = shellOuter + shellInset" in field
    shell = field.split("private var shell: some View {", 1)[1].split(
        "private var pull: some Gesture {", 1)[0]
    assert shell.index(".padding(Self.shellInset)") < shell.index(
        ".padding(.vertical, Self.shellOuter)") < shell.index(".overlay(alignment: .top)")
    assert shell.count(".overlay(") == 1
    assert ".frame(height: Self.pullEdge)" in shell


def test_the_microphone_leaves_with_the_field():
    field = (PHONE / "MessageField.swift").read_text()
    gone = field.split(".onDisappear {", 1)[1].split("\n        }\n", 1)[0]
    assert "voice.stop(.system)" in gone and "presence.here = false" in gone
    assert "if !presence.here, voice.isListening(dictationSlot)" in field
    assert "if !presence.here || Task.isCancelled," in field
    comm = (PHONE / "CommView.swift").read_text()
    armed = comm.split("private func armTalkIfAsked() {", 1)[1].split("\n    }\n", 1)[0]
    assert armed.index("talkArrival(over: ask)") < armed.index("DictationEngine.shared.start(")


def test_a_picture_is_tied_to_its_page_and_never_dropped_silently():
    field = (PHONE / "MessageField.swift").read_text()
    picked = field.split(".onChange(of: picked)", 1)[1].split(".photosPicker(", 1)[0]
    assert picked.index("let page = key") < picked.index("await load(items, on: page)")
    load = field.split("private func load(", 1)[1].split("\n    }\n", 1)[0]
    assert "cameraNote = MessageFieldRules.unreadableLine" in load
    assert "take(" in load and "on: page" in load
    # Not said as a refused microphone, and no Open Settings under it.
    assert "kind: cameraNote == MicNotice.cameraLine ? .consent : nil" in field
    comm = (PHONE / "CommView.swift").read_text()
    attach = comm.split("private func attach(", 1)[1].split("\n    }\n", 1)[0]
    assert "on key: String" in attach and "draftKey" not in attach


def test_the_chat_keeps_what_the_rules_say():
    comm = (PHONE / "CommView.swift").read_text()
    assert "drafts.sent(key, text: draft.text, paths: photos)" in comm
    assert "ChatPageRules.activeSession(" in comm
    assert 'fresh: client.status == .live && mission.available)' in comm
    assert "replyLost: receipt.attempts > 0" in comm
    questions = (PHONE / "ChiefAgent.swift").read_text()
    assert "client.snapshot.mission.chiefAsks.contains { $0.id == id }" in questions
    card = (PHONE / "ChatCardPhoneView.swift").read_text()
    assert 'groupKey: records.groups[entry.id] ?? ""' in card


def test_a_hold_measures_the_finger_on_the_screen():
    # A field that grows under the finger must not read as sliding away.
    field = (PHONE / "MessageField.swift").read_text()
    talk = [line for line in field.splitlines() if "DragGesture(minimumDistance: 0" in line]
    assert len(talk) == 2
    assert all("coordinateSpace: .global" in line for line in talk)


def test_a_talk_link_over_a_question_listens_or_says_why():
    comm = (PHONE / "CommView.swift").read_text()
    armed = comm.split("private func armTalkIfAsked() {", 1)[1].split("\n    }\n", 1)[0]
    over = armed.index("ChatPageRules.talkArrival(over: ask)")
    assert over < armed.index("DictationEngine.shared.start(")
    assert "case .bringFieldBack: dismissedAsk =" in armed
    assert "say(why, for: terminalTab)" in armed
    # The first page landing must not wipe the reason.
    assert 'if !(pinned && old.isEmpty) {\n                note = ""' in comm


def test_the_not_listening_line_leaves_with_the_ask():
    comm = (PHONE / "CommView.swift").read_text()
    changed = comm.split(".onChange(of: ask) {", 1)[1].split(".lookAsk(", 1)[0]
    gone = changed.split("guard kind != .none else {", 1)[1].split("return", 1)[0]
    assert "note.hasPrefix(ChatPageRules.notListening)" in gone and 'note = ""' in gone


def test_a_chat_card_ticks_only_a_confirmed_answer():
    card = (PHONE / "ChatCardPhoneView.swift").read_text()
    sent = card.split("case .sending(let pick), .sent(let pick):", 1)[1].split("case .refused", 1)[0]
    assert "ChiefQueueSend.heldAnswerWords(pick.label, state: queueState(entry))" in sent
    assert "u{2713}" not in sent
    rule = (PHONE / "ChiefQueueSend.swift").read_text().split(
        "static func heldAnswerWords(", 1)[1].split("\n    }\n", 1)[0]
    assert rule.index("case .sending(let word, _) = state") < rule.index("u{2713}")


def test_the_answers_come_back_after_say_something_else():
    field = (PHONE / "MessageField.swift").read_text()
    blur = field.split(".onChange(of: focused)", 1)[1].split(".onChange(of: picked)", 1)[0]
    for held in ("!picking", "!shooting", "holdsAnything", "isListening(dictationSlot)",
                 "leftEmpty()"):
        assert held in blur, held
    comm = (PHONE / "CommView.swift").read_text()
    left = comm.split("leftEmpty: {", 1)[1].split("})", 1)[0]
    assert "queueMark(for: activeSessionId) == nil" in left and 'dismissedAsk = ""' in left
    page = comm.split(".onChange(of: terminalTab)", 1)[1].split(".alert(", 1)[0]
    assert 'dismissedAsk = ""' in page.split("if !(pinned && old.isEmpty) {", 1)[1].split("}", 1)[0]


def test_the_words_are_on_disk_before_the_record_goes_and_after_a_send():
    comm = (PHONE / "CommView.swift").read_text()
    edit = comm.split("private func editMessage(", 1)[1].split("\n    }\n", 1)[0]
    assert (edit.index("drafts.restore(") < edit.index("drafts.flushNow()")
            < edit.index("client.discardPress(id)"))
    drafts = (PHONE / "ChatDrafts.swift").read_text()
    sent = drafts.split("func sent(_ key: String", 1)[1].split("\n    }\n", 1)[0]
    assert "defer { flushNow() }" in sent


def test_ending_lead_agents_arms_again_at_the_press():
    comm = (PHONE / "CommView.swift").read_text()
    ask = comm.split("private func askEnd() {", 1)[1].split("\n    }\n", 1)[0]
    assert "perform: { arm.arm(.missionEnd); end() }" in ask


def _code(name):
    return "\n".join(line.split("//", 1)[0]
                     for line in (PHONE / name).read_text().splitlines())


def test_nothing_shares_the_words_row():
    """The strip's chevron is the field's way down: no hide button inside it."""
    assert "hidesKeyboard" not in _code("MessageField.swift")
    assert "KeyboardHideButton" not in _code("MessageField.swift")
    strip = (PHONE / "ChatHeader.swift").read_text().split("struct FocusStrip", 1)[1]
    assert "chrome.closeSignal += 1" in strip


def test_a_silent_mac_is_said_once_and_no_name_breaks():
    header = _code("ChatHeader.swift")
    assert "ChatPageRules.lastHeard(" in header.split("func silentWords(", 1)[1]
    top = _code("PhoneTopBar.swift")
    chief = top.split("private var chiefBar", 1)[1].split("private func spoken(", 1)[0]
    assert "chiefKind(picked.state" in chief
    assert '.notAnswering("Not answering")' in top.split("func chiefKind(", 1)[1]
    bar = _code("LookBars.swift").split("struct LookTopBar", 1)[1]
    assert "ViewThatFits(in: .horizontal)" in bar
    assert ".fixedSize(horizontal: oneLine, vertical: false)" in bar


def test_a_lead_is_named_and_the_chief_is_not_a_lead():
    comm = _code("CommView.swift")
    assert "name: chief ? who : leadName," in comm
    lead = comm.split("private var leadBar", 1)[1].split("LookTopFace(", 1)[0]
    assert "mission.alive || !extraIds.isEmpty" in lead
    assert "mission.tabs" not in lead


def test_send_answers_stands_in_the_bottom_bar():
    chief = _code("ChiefAgent.swift")
    body = chief.split("private func partsBody(", 1)[1].split("private func partOptions(", 1)[0]
    assert "sendAnswersLabel" not in body and "LookOptionButton(" in body
    assert "Theme." not in body
    bar = chief.split("private func answersBar(", 1)[1].split("private func sendAnswers(", 1)[0]
    assert bar.index("answer is missing") < bar.index("sendAnswersLabel")
    assert "ChiefQueuePane.canSend(" in bar
    assert "answersBar(ask.item" in chief.split(".safeAreaInset(edge: .bottom", 1)[1][:200]


def test_the_largest_text_is_drawn_whole():
    chat = _code("CommChatView.swift")
    assert "@ScaledMetric(relativeTo: .body) private var replyBase" in chat
    assert "base: asksInField ? replyBase : 15" in chat
    field = _code("MessageField.swift")
    # The plus, the round button and the full-height button: each drawn to
    # its target, never to the text size.
    assert field.count("glyph(") == 4
    plain = _code("CyberComposer.swift").split("func fittingHeight(", 1)[1]
    assert "placeholder.sizeThatFits(" in plain.split("\n    }\n", 1)[0]
    panel = _code("TalkPanel.swift").split("struct MicNotice", 1)[0]
    scroll = panel.split("ScrollView {", 1)[1].split(".scrollBounceBehavior", 1)[0]
    assert "Let go to send" not in scroll
    assert "Let go to send" in panel.split("private var foot", 1)[1]


def test_the_starting_ring_and_portrait_are_one_shape():
    intro = _code("ChiefAgent.swift").split("struct ChiefAgentIntro", 1)[1].split(
        "struct ChiefQueueSide", 1)[0]
    assert "LookFace(slug: \"chief\"" in intro
    assert "ChiefAgentFace(" not in intro and "Circle()" not in intro


def test_the_chat_follows_light_and_dark():
    """`Theme` is the old dark set: on a light phone its pale words lay
    invisible on the look's light glass, and its ground stayed dark."""
    import re
    old = re.compile(r"\bTheme\.(bg|text|dim|faint|subtle|accent)\b")
    for name in ("MessageField.swift", "ChatCardPhoneView.swift", "WorkInHandCard.swift"):
        assert not old.findall(_code(name)), name
    chief = _code("ChiefAgent.swift").split("struct ChiefQueueView", 1)[1]
    assert not old.findall(chief)
    comm = _code("CommView.swift").split("struct HelperConversationPane: View", 1)[0]
    assert not old.findall(comm)
    assert "textColor: Look.text.uiColor" in _code("MessageField.swift")
    # The shared chat follows the page around it, the agent sheet's too.
    assert ".colorScheme, .dark" not in _code("CommChatView.swift") + _code("CommView.swift")


def test_refused_words_are_never_out_of_reach():
    comm = _code("CommView.swift")
    assert "ChatPageRules.showsMessage(" in comm
    assert "holdsWords: receipt.holdsUnsentWords" in comm
    assert "notePages(served)" in comm
    retry = comm.split("func retryMessage", 1)[1].split("func editMessage", 1)[0]
    assert 'receipt.fields["session_id"] != session' in retry
    assert "client.resendElsewhere(id" in retry
    client = (PHONE / "Client.swift").read_text()
    resend = client.split("func resendElsewhere(", 1)[1].split("private var resending", 1)[0]
    assert resend.index("await enqueue(") < resend.index("discardPress(id)")
    ledger = _code("Receipts.swift")
    assert "Self.listRows(in: receipts" in ledger
    # The label counts the last ten minutes alone; the sheet's heading counts
    # the rows it draws, which hold older refused words too.
    label, sheet = _code("PhoneTopBar.swift").split("struct UnsentSheet", 1)
    assert "client.receipts.queueRows" not in label
    assert "receipts: client.receipts.queueRows" in sheet


def test_say_something_else_gives_the_field_the_caret():
    comm = _code("CommView.swift")
    assert "dismissedAsk = id" in comm.split("dismiss: { id in", 1)[1][:200]
    assert "composerFocused = true" in comm.split("dismiss: { id in", 1)[1][:500]


def test_the_answers_bar_is_bounded_and_holds_its_own_undo():
    chief = _code("ChiefAgent.swift")
    assert ".truncationMode(.tail)" in chief.split("func answersBar", 1)[1]
    assert "LookBarShell { undoBar(held) }" in chief
    assert "if item.questions.isEmpty { undoBar(held) }" in chief
    assert "pickFirst: true" in chief


def test_the_camera_is_wanted_before_ios_answers():
    field = _code("MessageField.swift")
    body = field.split("private func openCamera", 1)[1]
    assert body.index("askingCamera = true") < body.index("await CameraAsk")
    assert "!askingCamera" in field
