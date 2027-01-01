# host/tests/test_comm_chat.py
"""Lead Agents drawn as a chat (5 Dec 2026).

`CommChat.swift` is one Foundation-only file, byte-equal on the Mac and the
phone, run here under `swiftc` (`test_comm_rules.py`'s idiom). The Mac's
switch is the `cyber_cursor` shape: a panel-only preference, on by default,
on the panel channel and on no phone door. The phone always draws the chat
and never mounts the emulator on Comm.
"""

import json
import subprocess
from pathlib import Path

import pytest

from dark_army_daemon import conversation
from dark_army_daemon.api_server import ApiServer
from dark_army_menubar.app import BobCompanionApp
from dark_army_daemon.daemon import PHONE_PREFERENCES
from dark_army_menubar.preferences import DEFAULTS
from tests import swift_build

from tests import mac_card_window

REPO = Path(__file__).resolve().parents[2]
PANEL = REPO / "panel" / "Sources" / "BobPanel"
PHONE = REPO / "ios" / "BobPhone"
PROJECT = REPO / "ios" / "BobPhone.xcodeproj" / "project.pbxproj"


def test_the_mac_and_the_phone_share_one_file():
    panel = (PANEL / "CommChat.swift").read_text()
    phone = (PHONE / "CommChat.swift").read_text()
    assert panel == phone, (
        "ios/BobPhone/CommChat.swift has drifted from the panel's copy — "
        "mirror the edit onto the other side; never re-baseline one side.")
    assert "import Foundation" in panel
    assert "SwiftUI" not in panel and "AppKit" not in panel and "UIKit" not in panel


def test_the_phone_project_compiles_the_new_files():
    project = PROJECT.read_text()
    for name in ("CommChat.swift", "CommChatView.swift", "ChatCardPhoneView.swift"):
        assert project.count(name) >= 4, name
        assert f"{name} in Sources" in project, name


# --- the switch ------------------------------------------------------------------


def test_the_switch_is_on_by_default_and_panel_only():
    assert DEFAULTS["comm_chat"] is True
    source = (REPO / "host" / "dark_army_menubar" / "app.py").read_text()
    assert 'prefs.get("comm_chat", True)' in source
    assert "set_comm_chat" in BobCompanionApp.PANEL_ACTIONS
    assert "set_comm_chat" not in ApiServer.LAN_ACTIONS
    assert "set_comm_chat" not in ApiServer.REMOTE_ACTIONS
    assert "set_comm_chat" not in ApiServer.BOARD_ACTIONS
    assert "comm_chat" not in PHONE_PREFERENCES


def test_the_panel_reads_the_key_and_draws_the_row():
    settings = (PANEL / "Settings.swift").read_text()
    assert 'raw["comm_chat"] as? Bool' in settings
    assert "var commChat = true" in settings
    menu = (PANEL / "SettingsMenuModel.swift").read_text()
    assert '"set_comm_chat"' in menu, "listed among the toggle actions"
    assert "CommChat.preferenceAction" in menu
    shared = (PANEL / "CommChat.swift").read_text()
    assert 'static let preferenceAction = "set_comm_chat"' in shared
    assert 'static let preferenceKey = "comm_chat"' in shared


def test_the_mac_column_draws_the_chat_or_the_terminal():
    rail = (PANEL / "CommRail.swift").read_text()
    assert "MissionChatPane(session: activeSession" in rail
    assert "TerminalPane(agent: missionAgent" in rail
    assert "CommChat.showsChat(preference: client.context.settings.commChat, phone: false" in rail
    pane = (PANEL / "MissionChatPane.swift").read_text()
    # Read the journal, write through the text route — nothing new on a door.
    assert "/api/conversation?session=" in pane
    assert "client.terminalInput(session: sid, text: record.text)" in pane
    assert "ProgressView" not in pane


def test_the_phone_draws_only_the_chat():
    comm = (PHONE / "CommView.swift").read_text()
    assert "CommChatView(client: client, session: pageSession(id)" in comm
    assert "PhoneTerminalPane" not in comm
    assert "watchTerminal" not in comm
    chat = (PHONE / "CommChatView.swift").read_text()
    assert "client.watchConversation(session)" in chat
    assert "client.followConversationOnce()" in chat
    assert "AnswerBox(agent: agent, stopped: stopped, client: client, part: .sheet)" in chat
    assert "ProgressView" not in chat
    assert ".lineLimit(" not in chat
    # Replies are prose (system sans 15, 4 pt between lines), never mono;
    # code blocks inside still draw mono (`MarkdownText`'s own rule).
    # The Chief's and a lead's chat draw them at body size.
    assert "MarkdownText(source: bubble.text, base: asksInField ? replyBase : 15).equatable()" in chat
    assert ".lineSpacing(4)" in chat
    assert "mono: true" not in chat.split("private func agentText", 1)[1].split("private func echoView", 1)[0]


# --- the rules, run ----------------------------------------------------------------


HARNESS = r'''
var out: [String: Any] = [:]
let turns = [
    CommChat.Turn(seq: 0, kind: "user", ts: 100, text: "  what is up  "),
    CommChat.Turn(seq: 1, kind: "tool", ts: 101, text: "", tool: "Bash", brief: "curl"),
    CommChat.Turn(seq: 2, kind: "result", ts: 101, text: "{}"),
    CommChat.Turn(seq: 3, kind: "tool", ts: 102, text: "", tool: "Grep"),
    CommChat.Turn(seq: 4, kind: "tool", ts: 103, text: "", tool: "Bash"),
    CommChat.Turn(seq: 5, kind: "agent", ts: 104, text: "Three agents are working."),
    CommChat.Turn(seq: 6, kind: "agent", ts: 105, text: "   "),
    CommChat.Turn(seq: 7, kind: "note", ts: 106, text: "context compacted"),
    CommChat.Turn(seq: 8, kind: "tool", ts: 107, text: "", tool: "Read"),
]
let bubbles = CommChat.bubbles(turns)
out["roles"] = bubbles.map { "\($0.role)" }
out["ids"] = bubbles.map { $0.id }
out["texts"] = bubbles.map { $0.text }
out["tools"] = bubbles.map { $0.tools }
out["chatRoles"] = CommChat.chatBubbles(turns).map { "\($0.role)" }
out["lines"] = [CommChat.stepsLine(["Read"]),
                CommChat.stepsLine(["Bash", "Grep", "Bash"]),
                CommChat.stepsLine(["A", "B", "C", "D", "E"])]
out["edge"] = [CommChat.edgeOpacity(elapsed: -1), CommChat.edgeOpacity(elapsed: 0),
               CommChat.edgeOpacity(elapsed: 1.9), CommChat.edgeOpacity(elapsed: 2.25),
               CommChat.edgeOpacity(elapsed: 2.5), CommChat.edgeOpacity(elapsed: 100)]
out["fade"] = [CommChat.fadeIn, CommChat.edgeHold, CommChat.edgeFade, CommChat.edgeWidth]
let edgeRows = [CommChat.Bubble(id: 2, role: .agent, text: "a", ts: 0, lastSeq: 2),
                CommChat.Bubble(id: 9, role: .agent, text: "b", ts: 0, lastSeq: 9),
                CommChat.Bubble(id: 10, role: .person, text: "c", ts: 0, lastSeq: 10)]
out["edged"] = [CommChat.edged(edgeRows, baseline: 5) ?? -1,
                CommChat.edged(edgeRows, baseline: 9) ?? -1,
                CommChat.edged(edgeRows, baseline: -1) ?? -1,
                CommChat.edged([], baseline: 0) ?? -1]
out["link"] = [CommChat.linkLostLine(lastGood: 0), CommChat.missesBeforeLost,
               CommChat.linkBackHold] as [Any]
let agentLate = CommChat.Bubble(id: 9, role: .agent, text: "x", ts: 0, lastSeq: 9)
let agentOld = CommChat.Bubble(id: 3, role: .agent, text: "x", ts: 0, lastSeq: 3)
let personLate = CommChat.Bubble(id: 9, role: .person, text: "x", ts: 0, lastSeq: 9)
out["animates"] = [CommChat.animates(agentLate, baseline: 5),
                   CommChat.animates(agentOld, baseline: 5),
                   CommChat.animates(personLate, baseline: 5),
                   CommChat.animates(agentLate, baseline: -1)]
let echo = CommChat.Echo(id: "a", text: "what   is up", sentAt: 90)
let stale = CommChat.Echo(id: "b", text: "never", sentAt: 0.5)
let refused = CommChat.Echo(id: "c", text: "nope", sentAt: 0.5, refusal: "Lead Agents is off")
let early = CommChat.Echo(id: "d", text: "what is up", sentAt: 1000)
out["landed"] = [CommChat.landed(echo, turns: turns), CommChat.landed(early, turns: turns)]
out["pending"] = CommChat.pending([echo, stale, refused, early], turns: turns, now: 1000).map { $0.id }
out["pause"] = [CommChat.followPause(running: true, waiting: 0),
                CommChat.followPause(running: false, waiting: 1),
                CommChat.followPause(running: false, waiting: 0),
                CommChat.followPause(running: false, waiting: 0, sinceActive: 29),
                CommChat.followPause(running: false, waiting: 0, sinceActive: 31),
                CommChat.followPause(running: true, waiting: 0, sinceActive: 5000)]
out["chat"] = [CommChat.showsChat(preference: true, phone: false),
               CommChat.showsChat(preference: false, phone: false),
               CommChat.showsChat(preference: true, phone: false, flipped: true),
               CommChat.showsChat(preference: false, phone: false, flipped: true),
               CommChat.showsChat(preference: false, phone: true, flipped: true)]
out["headline"] = ["ready", "thinking", "off", "ended", "starting", "older Mac"].map {
    CommChat.headline(status: $0) }
out["age"] = [CommChat.age(0, now: 100), CommChat.age(70, now: 100), CommChat.age(100, now: 400),
              CommChat.age(100, now: 100 + 7200), CommChat.age(100, now: 100 + 3 * 86_400)]
let explore = CommChat.Helper(id: "a1b2c3d4e5f6a7b8", kind: "Explore",
                              work: "  Find the   chat view  ", model: "haiku")
let bare = CommChat.Helper(id: "ff", kind: "", work: "", depth: 2, card: "Comm helpers")
let wordy = CommChat.Helper(id: "x", kind: "bc-verifier",
                            work: String(repeating: "check ", count: 30))
out["helperLines"] = [CommChat.helperLine(explore), CommChat.helperLine(bare)]
out["helperLong"] = CommChat.helperLine(wordy)
out["helperFacts"] = [CommChat.helperFacts(explore), CommChat.helperFacts(bare)]
out["firstShown"] = [CommChat.firstShown(count: 100, shown: 30),
                     CommChat.firstShown(count: 10, shown: 30),
                     CommChat.firstShown(count: 100, shown: 0),
                     CommChat.firstShown(count: 0, shown: 30)]
// The window held under a reader scrolled up (22 Dec 2026): ids 0..<40.
let long = (0..<40).map { CommChat.Bubble(id: $0 * 2, role: .agent, text: "x", ts: 0,
                                          lastSeq: $0 * 2) }
out["held"] = [CommChat.firstShown(bubbles: long, shown: 30, heldFrom: nil),
               CommChat.firstShown(bubbles: long, shown: 30, heldFrom: 8),
               // 9 is gone (folding merged it): the next one still there.
               CommChat.firstShown(bubbles: long, shown: 30, heldFrom: 9),
               CommChat.firstShown(bubbles: long, shown: 30, heldFrom: 500),
               CommChat.firstShown(bubbles: [], shown: 30, heldFrom: 4)]
out["arrivals"] = [CommChat.arrivals(long, after: 74), CommChat.arrivals(long, after: 78),
                   CommChat.arrivals(long, after: -1)]
out["newest"] = [[0, 0], [1, 0], [2, 0], [2, 1], [0, 1]].map { pair -> [String] in
    [CommChat.newestLabel(unseen: pair[0], needsOK: pair[1] == 1),
     CommChat.newestKind(unseen: pair[0], needsOK: pair[1] == 1),
     CommChat.newestSpoken(unseen: pair[0], needsOK: pair[1] == 1)]
}
let rest = CommChat.BottomSpot(height: 1000, gap: 14, frame: 600)
func step(_ old: CommChat.BottomSpot, _ height: Double, _ gap: Double, _ frame: Double,
          _ following: Bool) -> String {
    let new = CommChat.BottomSpot(height: height, gap: gap, frame: frame)
    return "\(CommChat.bottomStep(old: old, new: new, following: following))"
}
let up = CommChat.BottomSpot(height: 1000, gap: 120, frame: 600)
let bounced = CommChat.BottomSpot(height: 1000, gap: -60, frame: 600)
out["bottomStep"] = [
    // Not following: the end came to them, or it did not.
    step(up, 890, 10, 600, false),
    step(up, 1000, 20, 700, false),
    step(up, 920, 40, 600, false),
    step(up, 960, 80, 600, false),
    step(up, 1100, 220, 600, false),
    // A rubber band's bounce while a reply grows is not the reader leaving.
    step(bounced, 1010, 10, 600, true),
    step(rest, 1080, 134, 600, true),
]
out["reachedEnd"] = [
    // Arriving.
    CommChat.reachedEnd(false, gap: 10, from: 80, resized: false),
    // A small move up is not an arrival.
    CommChat.reachedEnd(false, gap: 20, from: 5, resized: false),
    // A rubber band's bounce is not a move up.
    CommChat.reachedEnd(false, gap: -60, from: 0, resized: false),
    // A move past the slack leaves the end.
    CommChat.reachedEnd(true, gap: 41, from: 10, resized: false),
    // A new size keeps what was true, and makes nothing true.
    CommChat.reachedEnd(true, gap: 30, from: 10, resized: true),
    CommChat.reachedEnd(false, gap: 30, from: 80, resized: true),
]
out["restsAtEnd"] = [
    CommChat.restsAtEnd(gap: 40, reachedEnd: false),
    CommChat.restsAtEnd(gap: 41, reachedEnd: false),
    CommChat.restsAtEnd(gap: 120, reachedEnd: true),
]
out["earlier"] = [CommChat.earlierLabel(hidden: 0), CommChat.earlierLabel(hidden: 1),
                  CommChat.earlierLabel(hidden: 12), CommChat.earlierLabel(hidden: 500)]
// person, steps, agent, note, steps: a window opening on the agent bubble
// (index 2, after hidden steps) still names the speaker.
out["opensWindow"] = [CommChat.opensRun(bubbles, at: 2, firstShown: 2),
                      CommChat.opensRun(bubbles, at: 2, firstShown: 0),
                      CommChat.opensRun(bubbles, at: 0, firstShown: 0),
                      CommChat.opensRun(bubbles, at: 4, firstShown: 4)]
// days, clocks and copies (13 Dec 2026)
var utc = Calendar(identifier: .gregorian)
utc.timeZone = TimeZone(identifier: "UTC")!
let now = 1797163200.0   // Sun 13 Dec 2026 12:00 UTC
func b(_ id: Int, _ role: CommChat.Role, _ ts: Double, _ text: String = "x") -> CommChat.Bubble {
    CommChat.Bubble(id: id, role: role, text: text, ts: ts, lastSeq: id)
}
out["dayLabels"] = [CommChat.dayLabel(now - 60, now: now, calendar: utc),
                    CommChat.dayLabel(1797116400, now: now, calendar: utc),
                    CommChat.dayLabel(1796979600, now: now, calendar: utc)]
let days = [b(0, .person, 1796979600), b(1, .agent, 1796979700), b(2, .note, 0),
            b(3, .agent, 1797116400), b(4, .person, 1797116500), b(5, .agent, 1797163100)]
out["startsDay"] = (0..<6).map { CommChat.startsDay(days, at: $0, calendar: utc) }
out["startsDayOut"] = [CommChat.startsDay(days, at: 9, calendar: utc),
                       CommChat.startsDay(days, at: -1, calendar: utc)]
out["clock"] = [CommChat.clock(1797116400, calendar: utc), CommChat.clock(0, calendar: utc)]
let run = [b(0, .person, 1, "hi"), b(1, .agent, 2, "one"), b(2, .agent, 3, "two"),
           b(3, .person, 4, "ok"), b(4, .agent, 5, "three")]
out["endsRun"] = (0..<5).map { CommChat.endsRun(run, at: $0) }
out["runMarkdown"] = [CommChat.runMarkdown(run, endingAt: 2), CommChat.runMarkdown(run, endingAt: 4),
                      CommChat.runMarkdown(run, endingAt: 0)]
out["plain"] = CommChat.plainText("# Title\n\n**bold** and `code` with [a link](http://x.y)\n> quoted\n```swift\nlet a = 1\n```")
out["holds"] = [CommChat.timeHold, CommChat.copiedHold]
out["draws"] = [CommChat.drawsBubble(kind: "user", text: " hi "),
                CommChat.drawsBubble(kind: "agent", text: "  \n"),
                CommChat.drawsBubble(kind: "note", text: "compacted"),
                CommChat.drawsBubble(kind: "tool", text: "x"),
                CommChat.drawsBubble(kind: "result", text: "x")]
out["drawsAgrees"] = CommChat.chatBubbles(turns).isEmpty
    == !turns.contains { CommChat.drawsBubble(kind: $0.kind, text: $0.text) }
// where the chat stands (19 Dec 2026)
out["phase"] = [
    CommChat.phase(status: "thinking", running: true, waiting: false),
    CommChat.phase(status: "ready", running: true, waiting: true),
    CommChat.phase(status: "ready", running: false, waiting: false),
    CommChat.phase(status: "ready", running: true, waiting: false),
    CommChat.phase(status: "ended", running: false, waiting: true),
    CommChat.phase(status: "off", running: false, waiting: false),
    CommChat.phase(status: "older Mac", running: false, waiting: false),
    CommChat.phase(status: "starting", running: false, waiting: false),
].map { $0.rawValue }
out["phaseWords"] = [CommChat.Phase.starting, .working, .needsYou, .yourTurn, .ended].map {
    CommChat.phaseWord($0) }
out["phaseHints"] = [CommChat.Phase.working, .needsYou, .yourTurn, .ended].map {
    CommChat.phaseHint($0, name: "Ada") }
let live = CommChat.liveStep(turns)
out["live"] = [live.line, live.count, live.since] as [Any]
let fresh = CommChat.liveStep(turns + [CommChat.Turn(seq: 9, kind: "user", ts: 200, text: "next")])
out["liveFresh"] = [fresh.line, fresh.count, fresh.since] as [Any]
out["stepWords"] = [CommChat.stepWords(tool: "Read", brief: "  a.swift \n"),
                    CommChat.stepWords(tool: "", brief: ""),
                    CommChat.stepWords(tool: "Bash", brief: String(repeating: "x", count: 100)),
                    CommChat.stepWords(tool: "Edit", brief: "/Users/sam/app/host/a.py"),
                    CommChat.stepWords(tool: "Grep", brief: "/tmp/a or b"),
                    CommChat.stepWords(tool: "mcp__x__y", brief: "")]
// a just-started card: 34 steps and nobody has spoken
let startedSteps = (1...34).map { CommChat.Turn(seq: $0, kind: "tool", ts: 1000 + Double($0), text: "",
                                        tool: "Bash", brief: "List project files") }
let busyStep = CommChat.liveStep(startedSteps)
out["busyStep"] = [busyStep.line, busyStep.count, busyStep.since] as [Any]
let asked = CommChat.cardRequest(title: "Fix the chat", summary: "It says\n  nothing.",
                                 cardKind: "scout", originBy: "card-start", refining: false)!
let longRequest = CommChat.cardRequest(title: "T", summary: String(repeating: "word ", count: 60),
                                cardKind: "", originBy: "card-start", refining: false)!
func quiet(_ running: Bool, _ asking: Bool, _ steps: Int, _ carded: Bool) -> String {
    CommChat.quietTitle(name: "Vex \u{00B7} claude", running: running, asking: asking,
                        steps: steps, carded: carded)
}
out["justStarted"] = [
    "\(CommChat.chatBubbles(startedSteps).count)",
    asked.heading, asked.title, asked.words, "\(asked.slashOpened)",
    quiet(true, false, busyStep.count, true),
    quiet(true, false, busyStep.count, false),
    quiet(true, true, busyStep.count, true),
    quiet(false, false, busyStep.count, false),
    quiet(false, false, 0, true),
    quiet(false, false, 0, false),
    CommChat.cardRequest(title: "Same", summary: "Same", cardKind: "", originBy: "",
                         refining: false)!.words,
    "\(longRequest.words.count <= 240) \(longRequest.words.hasSuffix("word\u{2026}"))",
    "\(CommChat.cardRequest(title: " ", summary: "s", cardKind: "", originBy: "", refining: false) == nil)",
    CommChat.cardRequest(title: "T", summary: "", cardKind: "scout",
                         originBy: "card-review-merge", refining: false)!.heading,
    CommChat.cardRequest(title: "T", summary: "", cardKind: "", originBy: "",
                         refining: true)!.heading,
    CommChat.cardRequest(title: "T", summary: "", cardKind: "", originBy: "",
                         refining: false)!.heading,
    CommChat.noTranscriptYet,
]
out["duration"] = [CommChat.duration(9.7), CommChat.duration(185), CommChat.duration(3720), CommChat.duration(-3)]
let exchange = [
    CommChat.Turn(seq: 0, kind: "agent", ts: 50, text: "hello before anyone spoke"),
    CommChat.Turn(seq: 1, kind: "user", ts: 1797116400, text: "first"),
    CommChat.Turn(seq: 2, kind: "tool", ts: 1797116410, text: "", tool: "Read"),
    CommChat.Turn(seq: 3, kind: "agent", ts: 1797116430, text: "one"),
    CommChat.Turn(seq: 4, kind: "tool", ts: 1797116500, text: "", tool: "Bash"),
    CommChat.Turn(seq: 5, kind: "agent", ts: 1797116585, text: "two"),
    CommChat.Turn(seq: 6, kind: "user", ts: 1797116600, text: "second"),
    CommChat.Turn(seq: 7, kind: "agent", ts: 1797116609, text: "short"),
    CommChat.Turn(seq: 8, kind: "user", ts: 1797116700, text: "third"),
    CommChat.Turn(seq: 9, kind: "tool", ts: 1797116710, text: "", tool: "Grep"),
]
let sentFiles = CommChat.chatBubbles([
    CommChat.Turn(seq: 0, kind: "agent", ts: 1, text: "two screens", files: ["/a.png", "/b.png"]),
    CommChat.Turn(seq: 1, kind: "tool", ts: 1, text: "", tool: "SendUserFile"),
])
out["sentFiles"] = sentFiles.map { $0.files }
let done = CommChat.receipts(exchange, running: false, calendar: utc)
out["receipts"] = done.keys.sorted().map { "\($0)=\(done[$0]!)" }
let busy = CommChat.receipts(exchange + [CommChat.Turn(seq: 10, kind: "agent", ts: 1797116720, text: "three")],
                             running: true, calendar: utc)
out["receiptsBusy"] = busy.keys.sorted().map { "\($0)" }
// A message that arrived changed: a stand-in with the exact shape of the 22
// December pair (words not kept, the repository being public), as typed and
// as recorded, the ends of two tabbed pieces moved to the end.
let typed = [
    "Dyd svidz kok fjdgf, lsu qkhe'wj vb ytbqzwn peru\nWwyrnuh mwi lgf\n•\tMmrkh ekm ",
    "rhusoxq aubgt: nig ryuvb cz zrco. Qozn j gteztjk; U csfbeeotx R. Zt socc ",
    "ydqoyj nxw.\n•\tCragb npgb: bxl ddms lo pktvu, cxh ciugysh lm fguqs vhfea. Xzj ",
    "ehtpa tvpqxygy xv pb mcdrih co gfkn bknj, tgz Q gwui uy dbhlsi jehg bfo. B ",
    "kexockxgb Lvaut.\n•\tTrdd zaeesbg rbzhf ito: vrtvy sxg uhawuaq, zlg wkh ",
    "ycywtq. U rokmwvtox tmhnkzy hn fnmwff kcz DvwqNuuifd carsuj, eb yud bgy ",
    "nhgnm miqayp lcvi phfkbi otk.\n\nf xaxqe mju xhjpd rgu wpfmy. ehzy zynccf thav ",
    "cj rix - xo j gwu csct o ewls. suc bkklfa mrfd axzzf bnrm f urxqe guv vquk. ",
    "vevi vbilm utf fph wn axbocaqy tcoy pmpq.\n\nbxyb ap quog wssybijl cwp cumix ",
    "wlqt mfg chpnfq",
].joined()
let damaged = [
    "Dyd svidz kok fjdgf, lsu qkhe'wj vb ytbqzwn peru\nWwyrnuh mwi lgf\n•    Mmrkh ",
    "ekm rhusoxq aubgt: nig ryuvb cz zrco. Qozn j gteztjk; U csfbeeotx R. Zt socc ",
    "ydqoyj nxw.\n•    Cragb npgb: bxl ddms lo pktvu, cxh ciugysh lm fguqs vhfea. ",
    "Xzj ehtpa tvpqxygy xv pb mco gfkn bknj, tgz Q gwui uy dbhlsi jehg bfo. B ",
    "kexockxgb Lvaut.\n•    Trdd zaeesbg rbzhf ito: vrtvy sxg uhawuaq, zlg wkh ",
    "ycywtq. U rokmwvtox tmhnkzy hn fnmwff kcz DvwqNuuifd carsuj, eb yud bgy ",
    "nhgnm miqayp lcvi phfkbi otk.\n\nf xaxqe mju xhjpd rgu wpfmy. ehzy ccf thav cj ",
    "rix - xo j gwu csct o ewls. suc bkklfa mrfd axzzf bnrm f urxqe guv vquk. ",
    "vevi vbilm utf fph wn axbocaqy tcoy pmpq.\n\nbxyb ap quog wssybijl cwp cumix ",
    "wlqt mfg chpnfqzyndrih c",
].joined()
func said(_ seq: Int, _ text: String) -> CommChat.Turn {
    CommChat.Turn(seq: seq, kind: "user", ts: 101, text: text)
}
let mine = CommChat.Echo(id: "m", text: typed, sentAt: 100, taken: true)
let late = CommChat.settled([mine], turns: [said(3, damaged)], now: 900)
var untaken = mine
untaken.taken = false
out["changed"] = [
    CommChat.normalised(damaged) != CommChat.normalised(typed),
    late.first?.changedSeq == 3, late.first?.arrived == damaged,
    CommChat.pending([mine], turns: [said(3, damaged)], now: 102).isEmpty,
    CommChat.changed(late, turns: [said(3, damaged)]).map(\.seq) == [3],
    CommChat.changed(CommChat.settled([untaken], turns: [said(3, damaged)], now: 102),
                     turns: [said(3, damaged)]).isEmpty,
]
let exact = CommChat.settled([mine], turns: [said(1, damaged), said(2, typed)], now: 102)
let near = (typed.first == "Q" ? "Z" : "Q") + typed.dropFirst()
let pairOf = CommChat.settled([mine, CommChat.Echo(id: "n", text: near, sentAt: 100, taken: true)],
                              turns: [said(1, typed), said(2, near)], now: 102)
let tiny = CommChat.Echo(id: "t", text: "no", sentAt: 100, taken: true)
out["clean"] = [
    exact.first?.turn == 2 && exact.first?.changedSeq == nil,
    pairOf.map(\.turn) == [1, 2] && pairOf.allSatisfy { $0.changedSeq == nil },
    CommChat.pending([tiny], turns: [said(1, "on")], now: 102).map(\.id) == ["t"],
]
let again = CommChat.resendLine(typed, limit: 2000)
out["resent"] = [
    again.hasSuffix(typed) && again != typed,
    CommChat.resendLine(typed, limit: typed.unicodeScalars.count + 10) == typed,
    CommChat.settled(late, turns: [said(3, damaged), said(5, again)], now: 901).isEmpty,
    CommChat.settled(late, turns: [said(3, damaged)], now: 9000).count == 1,
]
// A resend not yet recorded holds the button; refused, it frees it.
var waits = CommChat.Echo(id: "w", text: again, sentAt: 200, taken: true)
var told = [Bool]()
for refusal in ["", "no"] {
    waits.refusal = refusal
    told += CommChat.changed(late + [waits], turns: [said(3, damaged)]).map(\.resending)
}
told += CommChat.changed(late, turns: [said(3, damaged)]).map(\.resending)
// A turn longer than an echo's lifetime: still held, no longer drawn, and
// given up after an hour. Led once, however often it is sent again.
waits.refusal = ""
for now in [800.0, 200 + CommChat.resendHold + 1] {
    let kept = CommChat.settled(late + [waits], turns: [said(3, damaged)], now: now)
    told += CommChat.changed(kept, turns: [said(3, damaged)]).map(\.resending)
}
told.append(CommChat.pending(late + [waits], turns: [said(3, damaged)], now: 800).isEmpty)
told.append(CommChat.resendLine(again, limit: 2000) == again)
out["resending"] = told
let marks = CommChat.wordMarks(typed: "one two three four", arrived: "one three four two")
out["marks"] = [marks.typed.filter(\.moved).map(\.word), marks.arrived.filter(\.moved).map(\.word)]
// the first window: about the last hour, between 10 and 30 rows
func at(_ times: [Double]) -> [CommChat.Bubble] {
    times.enumerated().map {
        CommChat.Bubble(id: $0.offset, role: .agent, text: "x", ts: $0.element, lastSeq: $0.offset)
    }
}
let steps80 = (0..<80).map { 100_000 + Double($0) * 20 }
out["firstWindow"] = [
    CommChat.firstWindow(at(steps80)),                                        // a busy hour
    CommChat.firstWindow(at((0..<40).map { 100_000 + Double($0) * 900 })),    // a quiet one
    CommChat.firstWindow(at((0..<20).map { 1000 + Double($0) }
                            + [90_000])),                                     // after a night
    CommChat.firstWindow(at((0..<20).map { 1000 + Double($0) }
                            + (0..<18).map { 90_000 + Double($0) * 100 })),   // 18 within the hour
    CommChat.firstWindow(at((0..<20).map { 1000 + Double($0) }
                            + [90_000 - 3600] + (0..<14).map { _ in 90_000 })),  // exactly an hour
    CommChat.firstWindow(at(Array(repeating: 0, count: 80))),                 // no times
    CommChat.firstWindow(at([0, 0, 1000] + Array(repeating: 0, count: 8)
                            + [90_000] + Array(repeating: 0, count: 4))),     // no time ends nothing
    CommChat.firstWindow(at([1, 2, 3])),                                      // fewer than 10
    CommChat.firstWindow([]),
]
func folds(_ loaded: Bool, _ wentAway: Bool, _ atBottom: Bool, _ gap: Double, _ busy: Bool) -> Bool {
    CommChat.foldsBack(loaded: loaded, wentAway: wentAway, atBottom: atBottom, gap: gap, busy: busy)
}
out["foldsBack"] = [folds(true, true, true, 0, false), folds(true, true, true, 1, false),
                    folds(false, true, true, 0, false), folds(true, false, true, 0, false),
                    folds(true, true, false, 0, false), folds(true, true, true, 1.5, false),
                    folds(true, true, true, 0, true)]
// reading only what is new: every step must equal the full build
let lark = CommChat.NameRef(code: "3c4112cd", id: "c1", name: "Lark")
let wren = CommChat.NameRef(code: "4d5223de", id: "c2", name: "Wren")
func turn(_ seq: Int, _ kind: String, _ text: String, names: [CommChat.NameRef] = []) -> CommChat.Turn {
    CommChat.Turn(seq: seq, kind: kind, ts: 1797116400 + Double(seq * 7), text: text,
                  tool: kind == "tool" ? "Bash" : "", brief: kind == "tool" ? "Run \(seq)" : "",
                  names: names)
}
let talk = [
    turn(0, "agent", "before anyone spoke", names: [wren]), turn(1, "user", "first"),
    turn(2, "tool", ""), turn(3, "result", "{}"), turn(4, "agent", "one", names: [lark]),
    turn(5, "note", "context compacted"), turn(6, "tool", "", names: [wren]),
    turn(7, "user", "second"), turn(8, "tool", ""), turn(9, "agent", "two"),
    turn(10, "user", "  "), turn(11, "tool", ""), turn(12, "user", "third", names: [lark]),
    turn(13, "note", "context compacted"), turn(14, "tool", ""), turn(15, "agent", "three"),
]
var grownLast = talk
grownLast[grownLast.count - 1] = turn(15, "agent", "three, and more of it", names: [wren])
var rewritten = grownLast
rewritten[1] = turn(1, "user", "first, said otherwise")
let reset = [turn(0, "user", "a new journal"), turn(1, "agent", "hello", names: [lark])]
let jumbled = [talk[1], talk[4], talk[2]] + [turn(20, "user", "late"), turn(19, "agent", "early")]
var journeys: [[CommChat.Turn]] = (0...talk.count).map { Array(talk.prefix($0)) }
journeys += [grownLast, rewritten, reset, talk, jumbled, jumbled + [turn(21, "agent", "after")], talk]
var carried: CommChat.Built? = nil
var same = [Bool]()
for (n, turns) in journeys.enumerated() {
    let running = n % 3 == 0
    let next = CommChat.grown(carried, to: turns, running: running, calendar: utc)
    same.append(next.bubbles == CommChat.chatBubbles(turns)
        && next.names == CommChat.allNames(turns)
        && next.receipts == CommChat.receipts(turns, running: running, calendar: utc)
        && next.step == CommChat.liveStep(turns))
    carried = next
}
out["grown"] = same
// the same turns, the run ending and then another calendar
var far = utc
far.timeZone = TimeZone(identifier: "Asia/Tokyo")!
let while_ = CommChat.grown(nil, to: talk, running: true, calendar: utc)
let ended = CommChat.grown(while_, to: talk, running: false, calendar: utc)
let elsewhere = CommChat.grown(ended, to: talk, running: false, calendar: far)
out["grownAgain"] = [ended.receipts == CommChat.receipts(talk, running: false, calendar: utc),
                     ended.receipts.count > while_.receipts.count,
                     elsewhere.receipts == CommChat.receipts(talk, running: false, calendar: far),
                     elsewhere.receipts != ended.receipts]
print(String(data: try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys]),
             encoding: .utf8)!)
'''


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("comm-chat")
    source = tmp / "main.swift"
    source.write_text((PANEL / "CommChat.swift").read_text() + "\n" + HARNESS)
    exe = tmp / "probe"
    swift_build.build([], name=exe.name, harness=source.read_text(encoding="utf-8"),
                      harness_name=source.name, timeout=180, missing="skip",
                      into=exe.parent)
    out = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_turns_become_bubbles(ran):
    # Results dropped, empty words dropped, tool runs folded and a person's
    # or the agent's words end a run.
    assert ran["roles"] == ["person", "steps", "agent", "note", "steps"]
    assert ran["ids"] == [0, 1, 5, 7, 8]
    assert ran["texts"][0] == "what is up"
    assert ran["tools"][1] == ["Bash", "Grep", "Bash"]
    assert ran["tools"][4] == ["Read"]


def test_the_chat_draws_words_alone(ran):
    # The pills of tool steps are left out of the chat; the terminal has them.
    assert ran["chatRoles"] == ["person", "agent", "note"]
    for name, view in (("panel", PANEL / "MissionChatPane.swift"),
                       ("phone", PHONE / "CommChatView.swift")):
        text = view.read_text()
        # Both chats grow their bubbles through the one shared door.
        assert "CommChat.grown(" in text, name
        assert "CommChat.bubbles(" not in text, name
        assert "stepsView" not in text, name
    # A just-started card: steps alone draw no bubble, and the chat still
    # says what was asked and what is happening.
    assert ran["justStarted"] == [
        "0", "This card asks for a scouting report", "Fix the chat", "It says nothing.", "true",
        "Vex is working", "Vex is working", "Vex is waiting for you",
        "Vex has not written yet", "Vex has not written yet", "Nothing said here yet",
        "", "true true", "true",
        "Checking what this card built", "This card asks for a plan", "From the card",
        conversation.NO_TRANSCRIPT_REASON]


def test_a_run_reads_as_one_line(ran):
    assert ran["lines"] == ["⚙ 1 step · Read",
                            "⚙ 3 steps · Bash, Grep",
                            "⚙ 5 steps · A, B, C +2"]


def test_a_reply_arrives_whole_with_a_short_fade_and_a_fading_edge(ran):
    # 13 Dec 2026: the up-to-2.4 s typed reveal is gone.
    assert ran["fade"] == [0.15, 2.0, 0.5, 2.0]
    assert ran["edge"] == [1.0, 1.0, 1.0, 0.5, 0.0, 0.0]
    # The newest agent reply that arrived while open wears the edge.
    assert ran["edged"] == [9, -1, -1, -1]
    source = (PANEL / "CommChat.swift").read_text()
    for gone in ("revealDuration", "static func frame(", "glyphTick", "maxReveal"):
        assert gone not in source, gone


def test_the_connection_words_and_the_burst(ran):
    assert ran["link"] == ["Dark Army is not answering", 2, 1.0]


def test_only_answers_that_arrive_while_open_fade_in(ran):
    assert ran["animates"] == [True, False, False, False]


def test_a_sent_message_waits_until_the_journal_has_it(ran):
    # Whitespace-normalised match after the press; a turn older than the
    # press less the slack does not count.
    assert ran["landed"] == [True, False]
    # The landed one goes, the aged one goes, the refused one stays, the one
    # sent after the journal's turn still waits.
    assert ran["pending"] == ["c", "d"]
    # Words that arrived in another order are recorded and marked, after the
    # echo's own lifetime too; two messages alike are never crossed.
    assert ran["changed"] == [True] * 6
    assert ran["clean"] == [True] * 3
    assert ran["resent"] == [True] * 4
    assert ran["resending"] == [True, False, False, True, False, True, True]
    assert ran["marks"] == [["two"], ["two"]]


def test_the_pace_and_the_words(ran):
    # Idle is 4 s, except for 30 s after a send or a tab's focus.
    assert ran["pause"] == [1.0, 1.0, 4.0, 1.0, 4.0, 1.0]
    assert ran["chat"] == [True, False, False, True, True]
    assert ran["headline"] == ["online", "thinking", "offline", "ended", "starting", "older Mac"]
    assert ran["age"] == ["", "now", "5m", "2h", "3d"]


def test_the_chat_says_where_it_stands(ran):
    # One phase, the same words on both clients: a wait outranks work, a
    # gone session is ended whatever else is true.
    assert ran["phase"] == ["working", "needsYou", "yourTurn", "working",
                            "ended", "ended", "ended", "starting"]
    assert ran["phaseWords"] == ["STARTING", "WORKING", "NEEDS YOU", "YOUR TURN", "ENDED"]
    assert ran["phaseHints"] == ["Working — a message now waits in line",
                                 "Answer above, or type to Ada",
                                 "Your turn — message Ada", ""]


def test_the_working_line_names_the_step_under_way(ran):
    # The tool calls after the person's last words: the newest named, all counted.
    assert ran["live"] == ["Reading", 4, 100]
    assert ran["liveFresh"] == ["", 0, 200]
    assert ran["stepWords"][0] == "Reading · a.swift"
    assert ran["stepWords"][1] == "tool"
    assert len(ran["stepWords"][2]) == 64 and ran["stepWords"][2].endswith("…")
    assert ran["stepWords"][2].startswith("Command · x")
    assert ran["stepWords"][3:] == ["Editing · a.py", "Searching · /tmp/a or b", "mcp__x__y"]
    # Nobody has spoken: the clock counts from the first step, not from the
    # moment the chat was opened.
    assert ran["busyStep"] == ["Command · List project files", 34, 1001]
    assert ran["duration"] == ["9s", "3m 05s", "1h 02m", "0s"]


def test_each_finished_exchange_ends_on_a_receipt(ran):
    # Under the exchange's last reply: its end, how long and how many steps.
    # Words before anyone spoke and an exchange with no reply have none.
    assert ran["receipts"] == ["5=✓ Finished 23:03 · 3m 05s · 2 steps",
                               "7=✓ Finished 23:03 · 9s"]
    # The newest exchange has none while the agent still runs.
    assert ran["receiptsBusy"] == ["5", "7"]


def test_both_chats_draw_the_state_the_step_and_the_receipts():
    mac = ((PANEL / "MissionChatPane.swift").read_text()
           + (PANEL / "ChatRow.swift").read_text())
    phone = (PHONE / "CommChatView.swift").read_text()
    header = (PHONE / "CommView.swift").read_text()
    rules = (PANEL / "CommChat.swift").read_text()
    grown = rules[rules.index("static func grown("):]
    assert "chatBubbles(" in grown and "liveStep(" in grown and "receipts(" in grown
    for name, text in (("mac", mac), ("phone", phone)):
        assert "CommChat.grown(" in text, name
        assert "receipts" in text, name
    assert "ChatStatusLine(" in mac
    assert "CommChat.phase(" in mac and "CommChat.phase(" in header
    # The phone's bar says the state in words (`ChatPageRules.stateWords`).
    assert "ChatPageRules.stateWords(" in (PHONE / "ChatHeader.swift").read_text()
    assert "ChatPageRules.stateWords(" in header
    # The phone's field names whom it speaks to (`MessageFieldRules`).
    assert "MessageFieldRules.placeholder(" in (PHONE / "MessageField.swift").read_text()


def test_a_helper_reads_as_its_own_line(ran):
    assert ran["helperLines"] == ["Explore · Find the chat view", "helper"]
    long = ran["helperLong"]
    assert long.startswith("bc-verifier · check check")
    assert long.endswith("…")
    assert len(long) <= len("bc-verifier · ") + 64


def test_a_helper_opens_onto_its_facts(ran):
    explore, bare = ran["helperFacts"]
    assert explore == [["Role", "Explore"], ["Task", "Find the chat view"],
                       ["Model", "haiku"], ["State", "working"],
                       ["Started by", "this session"], ["Id", "a1b2c3d4e5f6"]]
    assert bare == [["Role", "helper"], ["State", "working"],
                    ["Started by", "another helper"], ["Card", "Comm helpers"],
                    ["Id", "ff"]]


def test_both_chats_draw_a_line_per_live_helper():
    mac = (PANEL / "MissionChatPane.swift").read_text()
    assert "row?.0.subagentRows" in mac and "CommHelperRow(helper: helper" in mac
    support = (PANEL / "CommComposerSupport.swift").read_text()
    assert "CommChat.helperFacts(helper)" in support
    # The glyph-rain box beside the working and helper lines is gone (7 Dec 2026).
    assert "CommWorkingRow.rain(" not in support
    phone = (PHONE / "CommChatView.swift").read_text()
    assert "row?.0.subagentRows" in phone and "ChatHelperLine(helper: helper" in phone
    assert "CommChat.helperFacts(helper)" in phone


def test_a_long_chat_draws_only_its_newest_bubbles(ran):
    assert ran["firstShown"] == [70, 0, 99, 0]
    assert ran["earlier"] == ["", "Load more", "Load more", "Load more"]
    # At the window's top an agent or steps bubble carries the name; a
    # person's bubble never does.
    assert ran["opensWindow"] == [True, False, False, True]
    # Held while the reader is scrolled up.
    assert ran["held"] == [10, 4, 5, 10, 0]
    assert ran["arrivals"] == [2, 0, 40]
    # The chat opens on about the last hour, never under 10 rows nor over 30.
    assert ran["firstWindow"] == [30, 10, 10, 18, 15, 30, 13, 10, 10]
    # A loaded page folds back only for a reader who left and is at rest at the end.
    assert ran["foldsBack"] == [True, True, False, False, False, False, False]
    # Reading only what is new gives what reading it all gives, at every step.
    assert ran["grown"] == [True] * 24
    assert ran["grownAgain"] == [True] * 4


def test_the_end_coming_to_a_reader_releases_them(ran):
    released, held = "reader(atBottom: true)", "stay"
    assert ran["bottomStep"] == [released, released, released, held, held,
                                 "follow", "reader(atBottom: false)"]


def test_a_readers_own_move_is_what_reaches_the_end(ran):
    assert ran["reachedEnd"] == [True, False, True, False, True, False]


def test_a_chat_at_rest_counts_at_the_end_by_where_it_rests(ran):
    assert ran["restsAtEnd"] == [True, False, True]


def test_the_button_says_what_waits_below(ran):
    assert ran["newest"] == [
        ["↓ Newest", "plain", "Go to the newest messages"],
        ["↓ 1 new", "new", "1 new message, go to it"],
        ["↓ 2 new", "new", "2 new messages, go to them"],
        ["↓ Needs your OK", "needs_ok", "Needs your OK, go to it"],
        ["↓ Needs your OK", "needs_ok", "Needs your OK, go to it"],
    ]


def test_both_chats_window_and_open_on_the_newest():
    mac = (PANEL / "MissionChatPane.swift").read_text()
    phone = (PHONE / "CommChatView.swift").read_text()
    for source in (mac, phone):
        assert "CommChat.firstShown(bubbles:" in source
        assert "CommChat.earlierLabel(hidden:" in source
        assert "CommChat.firstWindow(" in source
        assert "shown = nil" in source
        assert "firstShown: start" in source
        # Drawing every bubble is what made a long chat slow.
        assert "ForEach(Array(bubbles.enumerated())" not in source
    # The Mac draws nothing until the first read lands, then jumps; a held
    # conversation is drawn at once, no veil (13 Dec 2026).
    assert "if log.loaded {" in mac
    assert "CommChatVeil" not in mac and "decrypting the conversation" not in mac
    assert "MessageFieldDesk.showing(loaded: log.loaded" in mac
    assert ".onChange(of: log.loaded)" in mac
    # The phone jumps, unanimated, while it is still catching up.
    assert "if old == nil || (baseline < 0 && atBottom) {" in phone
    assert ".onChange(of: baseline)" in phone


def test_days_divide_the_chat_and_a_run_copies_whole(ran):
    assert ran["dayLabels"] == ["Today", "Yesterday", "Fri 11 Dec"]
    # Bubble 2 has no time; bubble 3 is the next day, 4 and 5 follow.
    assert ran["startsDay"] == [False, False, False, True, False, True]
    assert ran["startsDayOut"] == [False, False]
    assert ran["clock"] == ["23:00", ""]
    assert ran["endsRun"] == [False, False, True, False, True]
    assert ran["runMarkdown"] == ["one\n\ntwo", "three", ""]
    assert ran["plain"] == "Title\n\nbold and code with a link\nquoted\nlet a = 1"
    assert ran["holds"] == [3.0, 1.0]
    # The phone's dock asks "is there a bubble" on every keystroke: the
    # cheap answer agrees with building them (F4, 13 Dec 2026).
    assert ran["draws"] == [True, False, True, False, False]
    assert ran["drawsAgrees"] is True


def test_both_chats_draw_day_dividers_copy_and_load_earlier_on_a_press():
    mac = (PANEL / "MissionChatPane.swift").read_text()
    phone = (PHONE / "CommChatView.swift").read_text()
    reading = (PANEL / "CommReading.swift").read_text()
    for source in (mac, phone):
        assert "CommChat.startsDay(" in source and "CommChat.dayLabel(" in source
        assert "CommChat.runMarkdown(" in source
    # The Mac marks the run's last bubble; the phone copies the whole run from
    # whichever bubble is pressed (`ChatReading.wholeRuns`).
    assert "CommChat.endsRun(" in mac
    for source in (reading, phone):
        assert "CommChat.plainText(" in source
        assert "CommClipboard.copy(" in source
    rows = (PANEL / "ChatRow.swift").read_text()
    assert "CommCopyRow(" in rows and "CommDayDivider(" in mac
    # Older messages come from a press alone, never by scrolling to them.
    assert "CommLoadsAtTop" not in mac + reading and "ChatLoadsAtTop" not in phone
    assert "onCopyCode" in rows and "comm_copy_pressed" in mac + rows + reading
    assert "CommPhoneDayDivider(" in phone and "CommChat.clock(" in phone
    assert ".contextMenu" in phone and "ShareLink" in phone
    # The phone's copies are counted nowhere: no sealed-door action carries them.
    assert "comm_copy_pressed" not in phone


def test_the_chat_stack_is_eager_so_a_typed_reply_never_blanks_it():
    """6 Dec 2026: a lazy stack kept the first height of a reply that types
    itself out; held at the bottom, the scroll landed past the content and
    the chat went dark. The messages stack is `CommChatStack`: a plain
    `VStack` on macOS 15 and later, lazy only before 15, where the foot
    row's appearing is the only at-bottom signal."""
    src = (Path(__file__).resolve().parents[2] / "panel" / "Sources"
           / "BobPanel" / "MissionChatPane.swift").read_text()
    body = src.split("private func messages(", 1)[1].split("// MARK:", 1)[0]
    assert "LazyVStack" not in body
    assert "CommChatStack {" in body
    stack = src.split("private struct CommChatStack", 1)[1].split("// MARK:", 1)[0]
    eager, _, older = stack.partition("} else {")
    assert "if !ChatStackKind.lazy {" in eager
    kind = src.split("enum ChatStackKind", 1)[1].split("private struct CommChatStack", 1)[0]
    assert "if #available(macOS 15, *) { return false }" in kind
    assert "VStack(alignment: .leading, spacing: 10) { content }" in eager
    assert "LazyVStack" not in eager
    assert "LazyVStack" in older


def test_the_phone_chat_stack_is_eager_so_the_chat_never_goes_dark():
    """22 Dec 2026: a lazy column guesses the heights of rows it has not
    built and can leave the scroll with no message on screen. The phone's
    page is `ChatStack`: a plain `VStack` on iOS 18 and later, lazy only
    before it, as the Mac's `CommChatStack`."""
    src = (PHONE / "CommChatView.swift").read_text()
    page = src.split("private var page: some View", 1)[1].split("private func scrollDown", 1)[0]
    assert "ChatStack {" in page
    assert "LazyVStack" not in page
    stack = src.split("struct ChatStack<", 1)[1].split("enum ChatStackRule", 1)[0]
    eager, _, older = stack.partition("} else {")
    assert "if #available(iOS 18, *) {" in eager
    assert "VStack(alignment: .leading, spacing: 12) { content }" in eager
    assert "LazyVStack" not in eager
    assert "LazyVStack(alignment: .leading, spacing: 12) { content }" in older


# --- the phone keeps its line breaks (13 Dec 2026) ----------------------------------


def test_the_phone_sends_a_message_with_its_line_breaks_as_the_mac_does():
    comm = (PHONE / "CommView.swift").read_text()
    send = comm.split("private func send(_ pressed", 1)[1].split("private func ", 1)[0]
    assert "CommRules.message(from: pressed ?? draft.text)" in send
    mac = (PANEL / "MissionChatPane.swift").read_text()
    assert "CommRules.message(from: expanded)" in mac
    # The count the cap is judged on is the message's, not the collapsed line's.
    assert "CommRules.length(of: draft.text)" in send


def test_the_sealed_door_hands_a_multiline_message_to_the_terminal_untouched():
    """Phone door -> `BobDaemon.terminal_input` with the text exactly as the
    phone sent it, `from_phone` set by the door; the daemon then fences the
    breaks as one bracketed paste for both doors
    (`test_terminal_stream.py::test_a_message_with_line_breaks_goes_as_one_bracketed_paste`)."""
    import asyncio

    seen = []

    class Daemon:
        async def terminal_input(self, session_id, text, **kwargs):
            seen.append((session_id, text, kwargs.get("from_phone")))
            return True, ""

    srv = object.__new__(ApiServer)
    srv._daemon = Daemon()
    status, _ctype, _body = asyncio.run(srv._lan_run(
        "terminal_input", {"session_id": "s1", "text": "first\n\nsecond line"}, ""))
    assert status == 200
    assert seen == [("s1", "first\n\nsecond line", True)]


def test_the_phone_draws_the_welcome_only_once_caught_up():
    chat = (PHONE / "CommChatView.swift").read_text()
    # An agent's sheet: a failure says why first, then the empty page only
    # once caught up.
    assert "else if let reason = failure { loadingRow(reason) }" in chat
    assert "else if settled { empty } else { waitingRow }" in chat
    assert "if !asksInField, settled, bubbles.isEmpty, nothingSent {" in chat
    # The Chief's and a lead's chat: quiet shapes until caught up, never the
    # empty page.
    assert "else if !settled { loadingShapes }" in chat
    assert "loading the conversation…" in chat


def test_the_phone_chat_knows_whose_chat_it_draws():
    """An agent's sheet hosts this chat under the agent's name (20 Dec 2026)."""
    chat = (PHONE / "CommChatView.swift").read_text()
    for needle in ("var name: String = CommChat.title",
                   "ChatAgentHeader(name: name)",
                   '"\\(name): \\(CommChat.named(bubble.text', "isMission"):
        assert needle in chat, needle


def test_the_mac_strip_names_the_mac_not_answering():
    pane = (PANEL / "MissionChatPane.swift").read_text()
    assert "CommLinkStrip(down: log.linkDown" in pane
    assert "comm_link_lost_shown" in pane
    assert "linkDown: log.linkDown" in pane, "the field says it too"


def test_the_mac_composer_keeps_up_with_the_terminal():
    """13 Dec 2026: Escape reaches the field before the panel's key monitor
    backs out, and `/` `@` completion reads the loopback route. The caret is
    asked for, never assumed; clearing the chat asks first."""
    field = (PANEL / "MessageField.swift").read_text()
    pane = (PANEL / "MissionChatPane.swift").read_text()
    assert "DispatchQueue.main.async { focused = true }" not in field
    assert "CommFocusGesture.mayAutoFocus()" in field
    assert "CommFocusRules.escape(" in field and "engagement.engaged" in field
    assert ".keyboardShortcut(.escape" not in field, "the monitor consumes Escape first"
    assert "CommRecall.step(" in field
    assert 'PanelAnalytics.track("comm_completion_used"' in field
    ask = pane[pane.index("private func askToClear()"):]
    ask = ask[:ask.index("\n    }\n")]
    assert "title: CommRules.clearQuestion" in ask
    # VoiceOver reads each message's day and time: the screen's is the pointer's.
    assert "? ChatSpokenTime.words(bubble.ts) : \"\"" in pane
    assert "echoView($0).spokenHere(ChatSpokenTime.words($0.sentAt))" in pane
    when = (PANEL / "CommReading.swift").read_text().split("enum ChatSpokenTime {", 1)[1]
    assert "f.dateStyle = .medium\n        f.timeStyle = .short" in when
    # A reply never goes under an open permission (`MessageRoute.replyReaches`).
    assert "permission: !permissions.isEmpty,\n                    ownWords:" in pane
    assert "perform: { press(CommRules.clearLine) }" in ask
    assert pane.count("CommRules.clearLine") == 1, "nothing clears without asking"
    monitor = (PANEL / "KeyMonitor.swift").read_text()
    assert monitor.index("as? CyberNSTextView") < monitor.index("self.backOut()")
    complete = (PANEL / "CommCompletion.swift").read_text()
    assert "/api/comm/complete?session=" in complete
    assert "cwd=" not in complete and "path=" not in complete, "the daemon names the folder"


def test_the_phone_folds_its_chips_into_a_menu_and_confirms_clear():
    view = (PHONE / "CommView.swift").read_text()
    rules = (PHONE / "MessageFieldRules.swift").read_text()
    assert "chipRow" not in view and "moreMenu" not in view
    assert "CommRules.menuLines(mission: true)" in rules
    assert "CommRules.chiefChips" in rules
    assert "clearChat: { confirmClear = true }" in view
    assert ".confirmationDialog(CommRules.clearQuestion" in view


def test_the_caret_is_asked_for_and_escape_stops_only_for_a_person_in_the_field():
    """13 Dec 2026 repair: opening a running agent's chat and pressing Escape
    to leave cancelled its turn, because the composer took the caret on every
    mount and Escape in a focused empty composer is Stop. The caret now needs
    a gesture, the key panel and no other field holding a caret; Stop needs a
    person who has typed or clicked in this mount."""
    focus = (PANEL / "CommFocus.swift").read_text()
    assert "panelIsKey" in focus and 'panelIdentifier = "bob-panel"' in focus
    assert "otherFieldHasCaret" in focus
    main = (PANEL / "main.swift").read_text()
    assert 'NSUserInterfaceItemIdentifier("bob-panel")' in main
    field = (PANEL / "MessageField.swift").read_text()
    assert "onEngage: { [engagement] in engagement.engaged = true }" in field
    cyber = (PANEL / "CyberComposer.swift").read_text()
    assert "override func mouseDown(with event: NSEvent)" in cyber
    # The gestures that ask for a chat's caret.
    assert "CommFocusGesture.arm()" in (PANEL / "PanelView.swift").read_text()
    assert (PANEL / "CommRail.swift").read_text().count("CommFocusGesture.arm()") >= 3
    assert "CommFocusGesture.arm()" in (PANEL / "AgentDetailPane.swift").read_text()


def test_both_chats_hold_the_small_fixes_of_the_repair_pass():
    pane = ((PANEL / "MissionChatPane.swift").read_text()
            + (PANEL / "ChatRow.swift").read_text())
    reading = (PANEL / "CommReading.swift").read_text()
    # W7: an exit from one row of a run never clears the row just entered.
    assert "hover.set(end, row: bubble.id, inside: inside)" in pane
    assert "else if row == rowId {" in reading
    # W8: the outage is counted where it begins, once, not per strip mount.
    assert pane.count('"comm_link_lost_shown"') == 1
    assert pane.index('"comm_link_lost_shown"') < pane.index("struct CommLinkStrip")
    phone = (PHONE / "CommChatView.swift").read_text()
    # W1: a send during a burst restarts the window.
    assert ".task(id: burstToken)" in phone and "burstToken += 1" in phone
    assert phone.count("burst = true") == 1, "only startBurst sets it"
    # W2: a first read that never lands says why, with Try again that asks
    # again every time it is pressed.
    assert "client.status == .unreachable" in phone and "ReadTrouble.notYet" in phone
    assert "Can't reach the Mac" not in phone
    assert 'DecryptButton("Try again") { tryAgain() }' in phone
    assert "loadTry += 1" in phone and r'.task(id: "\(session)|\(settled)|\(loadTry)")' in phone
    assert "client.askConversationAgain(own)" in phone
    assert "Not up to date. " in phone
    assert "unreachable: client.status == .unreachable" in phone.split(
        "private var staleReason", 1)[1][:400]
    # W3: nothing loads a page by itself, so none can load twice.
    assert "loadingEarlier" not in phone
    # W4: Copy on any bubble of a run copies the whole run.
    assert "Self.wholeRuns(bubbles(session, cached))" in phone
    assert "let markdown = facts.run" in phone
    # F4: the dock never builds bubbles per keystroke.
    view = (PHONE / "CommView.swift").read_text()
    assert "chatBubbles" not in view
    # F2 / F3: a new word shows no old rows; no word clears Escape's hold.
    completion = (PANEL / "CommCompletion.swift").read_text()
    update = completion[completion.index("func update(text:"):completion.index("func move(")]
    assert update.index("if next == nil { dismissed = nil }") < update.index("guard next?.key != trigger?.key")
    assert update.index("selected = 0") < update.index("guard let next, next.key != dismissed")


def test_an_agent_turn_keeps_the_files_it_sent(ran):
    assert ran["sentFiles"] == [["/a.png", "/b.png"]]


def test_the_mac_chat_selects_a_message_as_one_run_and_messages_as_a_range():
    """21 Dec 2026: SwiftUI's `.textSelection` never crosses from one `Text`
    into the next, so a reply is one `NSTextView` (`ChatProse.swift`) and
    several messages are a range of whole messages (`CommSelection.swift`)."""
    pane = (PANEL / "MissionChatPane.swift").read_text()
    body = (PANEL / "ChatRow.swift").read_text()
    pane += body
    assert "MarkdownText(source: bubble.text" not in pane
    assert ".textSelection(.enabled)" not in body
    assert pane.count("ChatProseView(") >= 2
    assert "CommRangeMark(" in pane and "CommTranscriptSelection()" in pane
    prose = (PANEL / "ChatProse.swift").read_text()
    for needle in ("isEditable = false", "isSelectable = true",
                   "usingTextLayoutManager: false", "func sizeThatFits("):
        assert needle in prose
    assert "DispatchQueue.global" not in prose
    selection = (PANEL / "CommSelection.swift").read_text()
    assert 'track("comm_selection_copied"' in selection
    assert "CommChat.plainText(" in selection


def test_mac_documents_select_as_one_run():
    """The long-document readers draw through `DocumentProseView`, the chat's
    one selectable run (`plans/2026-12-21-doc-readers-select-across.md`); a
    card's short messages stay on `MarkdownText`."""
    sheet = mac_card_window.VIEW.read_text()
    assert sheet.count("DocumentProseView(") == 1  # inside `LookProse`
    assert sheet.count("LookProse(") == 6
    assert sheet.count("MarkdownText(") == 1
    checks = (PANEL / "ManualChecksView.swift").read_text()
    assert checks.count("LookProse(") == 1 and "MarkdownText(" not in checks
    for name in ("ScoutReportsPane.swift",):
        source = (PANEL / name).read_text()
        assert source.count("DocumentProseView(") == 1, name
        assert "MarkdownText(" not in source, name
    prose = (PANEL / "DocumentProse.swift").read_text()
    assert "ChatProseView(" in prose
    assert 'track("document_text_copied"' in prose


def test_the_selection_range_never_outlives_its_session():
    """A pane outlives a session change (`AgentDetailPane`, `PanelView` mount
    it without `.id(session)`), so the change drops the range and rebinds
    the source to the new conversation."""
    pane = (PANEL / "MissionChatPane.swift").read_text()
    change = pane.split("onChange(of: session)", 1)[1].split("}", 1)[0]
    assert "selection.reset()" in change and "bindSelection()" in change
    assert "selection.source = { [session, name]" in pane.split("func bindSelection", 1)[1]
