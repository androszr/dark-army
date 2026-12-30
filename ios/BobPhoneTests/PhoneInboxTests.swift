import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Table-driven projection, count, and sheet-routing fixtures.
@MainActor
final class PhoneInboxTests: XCTestCase {

    private func snapshot(_ json: String) throws -> Snapshot {
        try JSONDecoder().decode(Snapshot.self, from: Data(json.utf8))
    }

    private func keys(_ items: [PhoneInboxItem]) -> [String] {
        items.map(\.target.key)
    }

    private func ranks(_ items: [PhoneInboxItem]) -> [Int] {
        items.map(\.kind.rawValue)
    }

    // MARK: - five wire kinds, three kinds

    func testFiveWireKindsFoldIntoThreeAndEverythingCounts() throws {
        let snap = try snapshot("""
        {
          "agents": {"waiting": [
            {"session_id":"p1","nickname":"Perm","project":"P"},
            {"session_id":"q1","nickname":"Ask","project":"P",
             "questions":[{"text":"ok?"}]},
            {"session_id":"w1","nickname":"Wait","project":"P"}
          ]},
          "permissions": [
            {"request_id":"pr","session_id":"p1","tool_name":"Bash",
             "description":"ls"}
          ],
          "board": {"cards": [
            {"id":"e1","title":"Ended","project":"P","needs_you":true},
            {"id":"m1","title":"Manual","project":"P",
             "manual_check_due":true,"manual_steps":"look"},
            {"id":"r1","title":"Review","project":"P","closed_by":"cipher",
             "close_note":"shipped"},
            {"id":"pl1","title":"Plan","project":"P","column_name":"backlog",
             "plan_path":"plans/x.md"}
          ]},
          "security": {"available": true, "alerts": [
            {"id":"b1","ts":5,"door":"lan","door_word":"Wi-Fi","peer":"10.0.0.9",
             "count":5,"window_seconds":600,"text":"5 refused attempts"}
          ]}
        }
        """)
        let items = snap.decisionItems
        // The closed card, the ready plan and the burst alert are not
        // entries: the Done column, the Board and the access log carry them.
        XCTAssertEqual(items.count, 5)
        XCTAssertEqual(snap.needsYouCount, 5)
        XCTAssertEqual(Set(keys(items)).count, 5)
        XCTAssertEqual(items.map(\.wire), [
            .permission, .question, .endedWork, .manualCheck, .waiting
        ])
        XCTAssertEqual(items.map(\.kind), [.answer, .answer, .look, .look, .stopped])
        XCTAssertEqual(ranks(items), [0, 0, 1, 1, 2])
        XCTAssertEqual(items.map(\.target.key), [
            "s:p1", "s:q1", "c:e1", "c:m1", "s:w1"
        ])
        XCTAssertEqual(PhoneInboxKind.allCases.map(\.word), ["ANSWER", "LOOK AT", "STOPPED"])
        XCTAssertTrue(items.allSatisfy { $0.project == "P" })
    }

    func testOnlyThePermissionAskIsNotDismissable() {
        XCTAssertFalse(PhoneInboxWireKind.permission.dismissable)
        for wire in [PhoneInboxWireKind.question, .endedWork, .manualCheck, .waiting] {
            XCTAssertTrue(wire.dismissable, wire.name)
        }
    }

    func testRepeatedSessionCollapsesToOnePermission() throws {
        let snap = try snapshot("""
        {
          "agents": {
            "running": [{"session_id":"dup","nickname":"Run","project":"P",
                         "questions":[{"text":"q1"},{"text":"q2"}]}],
            "waiting": [{"session_id":"dup","nickname":"Wait","project":"P"}]
          },
          "permissions": [
            {"request_id":"a","session_id":"dup","tool_name":"Read"},
            {"request_id":"b","session_id":"dup","tool_name":"Write"}
          ],
          "notifications": [{"session_id":"dup","message":"n"}]
        }
        """)
        let items = snap.decisionItems
        XCTAssertEqual(items.count, 1)
        XCTAssertEqual(items[0].wire, .permission)
        XCTAssertEqual(items[0].target.key, "s:dup")
        XCTAssertEqual(items[0].category, .running)
        XCTAssertEqual(snap.permissions.count, 2)
        XCTAssertEqual(items[0].agent(in: snap)?.questionList.count, 2)
    }

    /// A card bound to a session is one subject with it (20 Sep 2026): the
    /// permission on `same` outranks `other`'s check, so `c:other` is
    /// dropped; `c:same` shares only the *id* and stays. The desktop's
    /// `Inbox.oneEntryPerSubject` is the same rule.
    func testACardAndItsBoundSessionAreOneSubject() throws {
        let snap = try snapshot("""
        {
          "agents": {"waiting": [
            {"session_id":"same","nickname":"Agent","project":"P"}
          ]},
          "permissions": [
            {"request_id":"pr","session_id":"same","tool_name":"Bash"}
          ],
          "board": {"cards": [
            {"id":"same","title":"Linked","project":"P","manual_check_due":true,
             "manual_steps":"check"},
            {"id":"other","title":"Bound","project":"P","session_id":"same",
             "manual_check_due":true,"manual_steps":"too"}
          ]}
        }
        """)
        let items = snap.decisionItems
        XCTAssertEqual(items.count, 2)
        XCTAssertEqual(snap.needsYouCount, 2)
        XCTAssertEqual(Set(keys(items)), ["s:same", "c:same"])
    }

    /// The screenshot case: one agent finished a card, flagged its check
    /// and stopped — STOPPED and LOOK AT were two entries for one subject.
    /// The card's check wins over the plain wait.
    func testAWaitingSessionAndItsFlaggedCardCountOnce() throws {
        let snap = try snapshot("""
        {
          "agents": {"waiting": [
            {"session_id":"d1","nickname":"Vex","project":"P"}
          ]},
          "board": {"cards": [
            {"id":"usd","title":"USD/PLN tile","project":"P","session_id":"d1",
             "manual_check_due":true,"manual_steps":"1. Run it."}
          ]}
        }
        """)
        XCTAssertEqual(keys(snap.decisionItems), ["c:usd"])
        XCTAssertEqual(snap.needsYouCount, 1)
    }

    func testCardPrecedenceClearsToTheNextReason() throws {
        func cardJSON(needsYou: Bool, manual: Bool, reviewed: String) -> String {
            """
            {"board":{"cards":[{
              "id":"c1","title":"Stack","project":"P",
              "needs_you":\(needsYou),
              "manual_check_due":\(manual),
              "closed_by":"cipher"
              \(reviewed)
            }]}}
            """
        }
        var snap = try snapshot(cardJSON(needsYou: true, manual: true, reviewed: ""))
        XCTAssertEqual(snap.decisionItems.map(\.wire), [.endedWork])
        snap = try snapshot(cardJSON(needsYou: false, manual: true, reviewed: ""))
        XCTAssertEqual(snap.decisionItems.map(\.wire), [.manualCheck])
        // A closed card awaiting review is the Done column's, not an entry.
        snap = try snapshot(cardJSON(needsYou: false, manual: false, reviewed: ""))
        XCTAssertTrue(snap.decisionItems.isEmpty)
        snap = try snapshot(cardJSON(needsYou: false, manual: false,
                                     reviewed: #","reviewed_at": 12"#))
        XCTAssertTrue(snap.decisionItems.isEmpty)
        XCTAssertEqual(snap.needsYouCount, 0)
    }

    func testAStopsMarkAndItsLineComeFromTheMac() throws {
        let said = try snapshot("""
        {"board":{"cards":[{"id":"a","title":"A","needs_you":true,"summary":"s",
          "needs_you_mark":"s1:5","needs_you_line":"The run stopped."}]}}
        """)
        let item = try XCTUnwrap(said.decisionItems.first)
        XCTAssertEqual(item.detail, "The run stopped.")
        let fp = InboxFingerprint.value(wire: .endedWork, card: said.board.cards[0])
        XCTAssertEqual(fp, InboxFingerprint.value(kind: "ended_work", material: "s1:5"))
        // An older Mac says neither: the old detail and the old mark.
        let older = try snapshot("""
        {"board":{"cards":[{"id":"a","title":"A","needs_you":true,"summary":"s"}]}}
        """)
        XCTAssertEqual(older.decisionItems.first?.detail, "s")
        XCTAssertEqual(InboxFingerprint.value(wire: .endedWork, card: older.board.cards[0]),
                       InboxFingerprint.value(kind: "ended_work", material: ""))
    }

    func testPublishedFlagsAreRequiredNotInferred() throws {
        let snap = try snapshot("""
        {"board":{"cards":[
          {"id":"steps","title":"Steps","manual_steps":"do it",
           "manual_check_due":false},
          {"id":"ended","title":"Ended","link_state":"ended","needs_you":false}
        ]}}
        """)
        XCTAssertTrue(snap.decisionItems.isEmpty)
    }

    func testAClosedCardAndAReadyPlanAreNotEntriesWhateverTheirFields() throws {
        let snap = try snapshot("""
        {"board":{"cards":[
          {"id":"author","title":"Author","closed_by":"cipher"},
          {"id":"null","title":"Null","closed_by":"cipher","reviewed_at":null},
          {"id":"pl","title":"Plan","column_name":"backlog","plan_path":"p.md",
           "session_id":"","refine_state":"","queue_reason":"waiting for a slot"},
          {"id":"done","title":"Done","column_name":"done"}
        ]}}
        """)
        XCTAssertTrue(snap.decisionItems.isEmpty)
        XCTAssertEqual(snap.needsYouCount, 0)
        let empty = try snapshot("{}")
        XCTAssertTrue(empty.decisionItems.isEmpty)
        XCTAssertEqual(empty.needsYouCount, 0)
        XCTAssertEqual(empty.needsYou.macLine, "")
        // What only the Mac can show is counted, and named in one line.
        let onMac = try snapshot(
            #"{"needs_you":{"available":true,"count":1,"mac_only":1},"counts":{"attention":0}}"#)
        XCTAssertTrue(onMac.decisionItems.isEmpty)
        XCTAssertEqual(onMac.needsYouCount, 1)
        XCTAssertEqual(onMac.glanceNeedsYou, 1)
        XCTAssertEqual(onMac.needsYou.macLine, "1 more waits on your Mac")
    }

    func testAdmissionUsesSignalsAndKeepsActualCategories() throws {
        let withNote = try snapshot("""
        {
          "agents": {
            "running": [
              {"session_id":"runp","nickname":"RunP"},
              {"session_id":"run","nickname":"Run"}
            ],
            "sleeping": [
              {"session_id":"sleepq","nickname":"SleepQ",
               "questions":[{"text":"huh?"}]},
              {"session_id":"sleep","nickname":"Sleep"}
            ],
            "finished": [{"session_id":"fin","nickname":"Fin"}],
            "abandoned": [{"session_id":"note","nickname":"Note"}]
          },
          "permissions": [
            {"request_id":"pr","session_id":"runp","tool_name":"Bash"}
          ],
          "notifications": [{"session_id":"note","message":"n"}]
        }
        """)
        // The Mac's admission: a prompt admits `runp`; a bare question on a
        // sleeping row admits nothing (it decides the kind, never the
        // entry), and an abandoned row is never listed however its card
        // reads — the desk's `Category.live` excludes it, and an entry the
        // Mac never has is one the phone keeps after the desk moved on.
        XCTAssertEqual(Set(keys(withNote.decisionItems)), ["s:runp"])
        let byKey = Dictionary(uniqueKeysWithValues:
            withNote.decisionItems.map { ($0.target.key, $0) })
        XCTAssertEqual(byKey["s:runp"]?.wire, .permission)
        XCTAssertEqual(byKey["s:runp"]?.category, .running)
        XCTAssertTrue(PhoneInbox.spokenLabel(for: try XCTUnwrap(byKey["s:runp"]))
            .contains("running"))
        XCTAssertFalse(withNote.agents.waiting.contains {
            $0.sessionId == "runp"
        })
    }

    func testAFinishedRowNeedsNobodyWhateverItStillCarries() throws {
        // A tombstone or a quiet-promoted row keeps its last shape — the
        // state it ended in, a question list, sometimes a card the desk
        // already dismissed. None of it is an entry: the Mac lists only
        // live rows, and the phone must not keep an alert the Mac has not.
        let snap = try snapshot("""
        {
          "agents": {
            "waiting": [{"session_id":"live","nickname":"Live"}],
            "finished": [
              {"session_id":"fin","nickname":"Fin","state":"confused",
               "questions":[{"text":"still?"}]},
              {"session_id":"finp","nickname":"FinP"}
            ],
            "abandoned": [{"session_id":"gone","nickname":"Gone"}]
          },
          "permissions": [
            {"request_id":"pr","session_id":"finp","tool_name":"Bash"}
          ],
          "notifications": [
            {"session_id":"fin","message":"n"},
            {"session_id":"gone","message":"n"}
          ]
        }
        """)
        XCTAssertEqual(keys(snap.decisionItems), ["s:live"])
        // The finished row's prompt is not re-listed as an orphan either:
        // the row was seen, it was simply not an entry.
        XCTAssertEqual(snap.needsYouCount, 1)
    }

    func testOrphanPermissionUpgradesAndEmptyIdsCreateNothing() throws {
        let orphan = try snapshot("""
        {"permissions":[
          {"request_id":"pr","session_id":"ghost","tool_name":"Bash",
           "description":"ls"},
          {"request_id":"empty","session_id":"","tool_name":"Read"}
        ],
         "board":{"cards":[{"id":"","title":"Nope","needs_you":true}]}}
        """)
        XCTAssertEqual(orphan.decisionItems.count, 1)
        let item = orphan.decisionItems[0]
        XCTAssertEqual(item.target.key, "s:ghost")
        XCTAssertNil(item.category)
        XCTAssertNil(PhoneInboxRoute.sheet(for: item, snapshot: orphan))
        XCTAssertEqual(PhoneInbox.sentence(for: item),
                       PhoneInbox.orphanUnavailable)

        let upgraded = try snapshot("""
        {
          "agents": {"running": [
            {"session_id":"ghost","nickname":"Back","project":"P"}
          ]},
          "permissions": [
            {"request_id":"pr","session_id":"ghost","tool_name":"Bash"}
          ]
        }
        """)
        XCTAssertEqual(upgraded.decisionItems.count, 1)
        XCTAssertEqual(upgraded.decisionItems[0].target.key, "s:ghost")
        XCTAssertEqual(upgraded.decisionItems[0].category, .running)
        let sheet = PhoneInboxRoute.sheet(for: upgraded.decisionItems[0],
                                          snapshot: upgraded)
        if case .agent(let agent, let category) = sheet?.subject {
            XCTAssertEqual(agent.sessionId, "ghost")
            XCTAssertEqual(category, .running)
        } else {
            XCTFail("expected navigable agent sheet")
        }
    }

    func testProjectGroupsAreDeterministicWithOtherLast() throws {
        let snap = try snapshot("""
        {"board":{"cards":[
          {"id":"z2","title":"Same","project":"Zeta","needs_you":true},
          {"id":"o1","title":"Same","project":"","needs_you":true},
          {"id":"a1","title":"Same","project":"Alpha","needs_you":true},
          {"id":"z1","title":"Same","project":"Zeta","needs_you":true},
          {"id":"a2","title":"Same","project":"Alpha","needs_you":true}
        ]}}
        """)
        let groups = PhoneInbox.groups(snap.decisionItems)
        XCTAssertEqual(groups.map(\.heading), ["Alpha", "Zeta", "Other"])
        XCTAssertEqual(groups[0].items.map(\.target.key), ["c:a1", "c:a2"])
        XCTAssertEqual(groups[1].items.map(\.target.key), ["c:z1", "c:z2"])
        XCTAssertEqual(groups[2].items.map(\.target.key), ["c:o1"])
    }

    func testLiveUpdatesChangeOnlyTheAffectedSubject() throws {
        let due = try snapshot("""
        {"board":{"cards":[
          {"id":"m","title":"M","manual_check_due":true},
          {"id":"e","title":"E","needs_you":true},
          {"id":"r","title":"R","closed_by":"e"},
          {"id":"p","title":"P","column_name":"backlog","plan_path":"x.md"}
        ]}}
        """)
        XCTAssertEqual(Set(keys(due.decisionItems)), ["c:m", "c:e"])
        XCTAssertEqual(due.needsYouCount, 2)

        let next = try snapshot("""
        {"board":{"cards":[
          {"id":"m","title":"M","manual_check_due":false},
          {"id":"e","title":"E","needs_you":false},
          {"id":"r","title":"R","closed_by":"e","reviewed_at":9},
          {"id":"p","title":"P","column_name":"backlog","plan_path":"x.md",
           "session_id":"run"}
        ]}}
        """)
        XCTAssertTrue(next.decisionItems.isEmpty)
        XCTAssertEqual(next.needsYouCount, 0)
    }

    func testTargetsWordsAndBobsLine() throws {
        let snap = try snapshot("""
        {
          "agents": {
            "waiting": [
              {"session_id":"p1","nickname":"Perm"},
              {"session_id":"q1","nickname":"Ask","questions":[{"text":"?"}]},
              {"session_id":"w1","nickname":"Wait","tool_name":"Bash",
               "last_summary":"Pick a name."}
            ]
          },
          "permissions": [
            {"request_id":"pr","session_id":"p1","tool_name":"Bash"}
          ],
          "board": {"cards": [
            {"id":"e","title":"E","needs_you":true},
            {"id":"m","title":"M","manual_check_due":true,"manual_steps":"look",
             "dispatch_error":"refused here","queue_reason":"queued here"}
          ]}
        }
        """)
        let byKey = Dictionary(uniqueKeysWithValues:
            snap.decisionItems.map { ($0.target.key, $0) })
        for key in ["s:p1", "s:q1", "s:w1"] {
            if case .session = byKey[key]?.target {} else { XCTFail(key) }
        }
        for key in ["c:e", "c:m"] {
            if case .card = byKey[key]?.target {} else { XCTFail(key) }
        }
        // Dark Army's own words win, then a queued wait, then nothing at all:
        // the word on the row and the detail beside it already say what
        // this is.
        let manual = try XCTUnwrap(byKey["c:m"])
        XCTAssertEqual(manual.kind.word, "LOOK AT")
        XCTAssertEqual(manual.detail, "look")
        XCTAssertEqual(PhoneInbox.sentence(for: manual, refusal: "refused here",
                                           queueReason: "queued here"),
                       "refused here")
        XCTAssertEqual(PhoneInbox.sentence(for: manual, queueReason: "queued here"),
                       "queued here")
        XCTAssertEqual(PhoneInbox.sentence(for: manual), "")
        // A stopped row's detail is its own one-line summary where it left
        // one, the tool it stopped on otherwise.
        XCTAssertEqual(byKey["s:w1"]?.detail, "Pick a name.")
        XCTAssertEqual(byKey["s:w1"]?.kind.word, "STOPPED")

        let orphan = try snapshot("""
        {"permissions":[
          {"request_id":"pr","session_id":"ghost","tool_name":"Bash"}
        ]}
        """)
        let ghost = try XCTUnwrap(orphan.decisionItems.first)
        let spokenOrphan = PhoneInbox.spokenLabel(for: ghost)
        XCTAssertTrue(spokenOrphan.hasPrefix("ANSWER, ghost"))
        XCTAssertTrue(spokenOrphan.contains(PhoneInbox.orphanUnavailable))
        XCTAssertFalse(spokenOrphan.contains("running"))

        let running = try XCTUnwrap(byKey["s:p1"])
        let spokenRun = PhoneInbox.spokenLabel(for: running)
        XCTAssertTrue(spokenRun.hasPrefix("ANSWER, Perm, waiting"))
        XCTAssertTrue(spokenRun.contains("Bash"))
        let card = try XCTUnwrap(snap.board.cards.first { $0.id == "m" })
        XCTAssertTrue(PhoneInbox.spokenLabel(for: manual, card: card)
            .hasSuffix("refused here"))
    }

    func testSheetRoutePreservesCategoryCardDestinationAndPostsNothing() throws {
        let snap = try snapshot("""
        {
          "agents": {
            "running": [
              {"session_id":"runp","nickname":"RunP","own_terminal":true},
              {"session_id":"host2","nickname":"Host","own_terminal":true}
            ]
          },
          "permissions": [
            {"request_id":"pr","session_id":"runp","tool_name":"Bash"}
          ],
          "board": {"cards": [
            {"id":"m","title":"Manual","manual_check_due":true,
             "session_id":"host2"},
            {"id":"e","title":"Ended","needs_you":true}
          ]}
        }
        """)
        var transport = RecordingTransport()
        let router = PhoneSheetRouter()
        let perm = try XCTUnwrap(snap.decisionItems.first {
            $0.target.key == "s:runp"
        })
        open(perm, snapshot: snap, sheets: router, transport: &transport)
        if case .agent(_, let category) = router.top?.subject {
            XCTAssertEqual(category, .running)
        } else { XCTFail("permission should open the agent sheet") }
        XCTAssertEqual(router.stack.count, 1)

        open(perm, snapshot: snap, sheets: router, transport: &transport)
        XCTAssertEqual(router.stack.count, 1)

        let hosted = try XCTUnwrap(snap.decisionItems.first {
            $0.target.key == "c:m"
        })
        open(hosted, snapshot: snap, sheets: router, transport: &transport)
        if case .agent(let agent, let category) = router.top?.subject {
            XCTAssertEqual(agent.sessionId, "host2")
            XCTAssertEqual(category, .running)
        } else { XCTFail("a card whose agent is live must open the agent sheet") }

        let ended = try XCTUnwrap(snap.decisionItems.first { $0.target.key == "c:e" })
        open(ended, snapshot: snap, sheets: router, transport: &transport)
        if case .card = router.top?.subject {} else { XCTFail("c:e") }
        XCTAssertTrue(transport.actions.isEmpty)

        router.close()
        open(ended, snapshot: snap, sheets: router, transport: &transport)
        XCTAssertEqual(router.stack.count, 1)
        let entry = try XCTUnwrap(router.topState)
        entry.cardDraft(for: "e").draftTitle = "Unsaved"
        open(ended, snapshot: snap, sheets: router, transport: &transport)
        XCTAssertEqual(router.stack.count, 1)
        XCTAssertEqual(router.topState?.cardDraft(for: "e").draftTitle, "Unsaved")
        XCTAssertTrue(transport.actions.isEmpty)
    }

    /// The largest text draws, and the open page stays cheap. A clock around
    /// its list once locked SwiftUI's layout for seconds on every answer from
    /// the Mac, which no count of view bodies sees: the work itself is counted.
    func testMixedListRendersAtAccessibilityXXXL() throws {
        let json = """
        {
          "generated_at": 100, "state_digest": "d1",
          "agents": {"waiting": [
            {"session_id":"p1","nickname":"Perm","project":"P"}
          ]},
          "permissions": [
            {"request_id":"pr","session_id":"p1","tool_name":"Bash"}
          ],
          "board": {"cards": [
            {"id":"m","title":"Manual","project":"P","manual_check_due":true,
             "manual_steps":"a long check that must wrap on a small phone"}
          ]}
        }
        """
        let record = PairingRecord(token: "needs-you-fixture", host: "10.0.0.2",
                                   hosts: ["10.0.0.2"], port: 19875,
                                   deviceId: "dev", relayKey: "", relayURL: "",
                                   sendCtr: 0, recvCtr: 0, homeKey: "",
                                   homeSendCtr: 0, homeRecvCtr: 0)
        let client = PhoneClient()
        XCTAssertEqual(client.applyStateForTests(Data(json.utf8), record: record,
                                                 route: .lan), .applied)
        let automation = SpokenScreen.set(true)
        defer {
            VerdictHold.shared.undo(requestId: "pr")
            client.receipts.forget()
            if let automation { SpokenScreen.set(automation) }
        }
        let router = PhoneSheetRouter()
        let view = NeedsYouView(client: client)
            .environmentObject(router)
            .environment(\.dynamicTypeSize, .accessibility5)
        let host = UIHostingController(rootView: view)
        let scene = try XCTUnwrap(
            UIApplication.shared.connectedScenes
                .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 375, height: 812)
        window.rootViewController = host
        window.makeKeyAndVisible()
        defer { window.isHidden = true }
        host.view.layoutIfNeeded()
        XCTAssertGreaterThan(host.view.bounds.height, 0)
        XCTAssertEqual(client.snapshot.decisionItems.count, 2)
        XCTAssertTrue(router.stack.isEmpty)

        // One answer from the Mac that changes nothing, plain and then with
        // the permission held behind Undo.
        Self.letItGoQuiet()
        try assertCheapAnswer("plain", client: client, record: record, host: host)
        VerdictHold.shared.hold(requestId: "pr", behavior: "allow") {}
        Self.letItGoQuiet()
        try assertCheapAnswer("held behind Undo", client: client,
                              record: record, host: host)
        VerdictHold.shared.undo(requestId: "pr")

        // The notice about a silent Mac comes and goes by itself.
        func notice() -> Bool { Self.shows("Trying", in: window) }
        XCTAssertFalse(notice())
        client.status = .unreachable
        SpokenScreen.wait { notice() }
        XCTAssertTrue(notice(), "the silent notice did not appear")
        client.status = .live
        SpokenScreen.wait { !notice() }
        XCTAssertFalse(notice(), "the silent notice did not leave")
    }

    /// Whether a drawn element says `words`. A list keeps the cell of a row
    /// it removed, hidden, so a hidden view and what it holds do not count.
    private static func shows(_ words: String, in element: Any, depth: Int = 0) -> Bool {
        guard depth < 40, let object = element as? NSObject else { return false }
        let view = object as? UIView
        if let view, view.isHidden || view.alpha == 0 { return false }
        if object.accessibilityLabel?.contains(words) == true { return true }
        if let children = object.accessibilityElements, !children.isEmpty {
            return children.contains { shows(words, in: $0, depth: depth + 1) }
        }
        return view?.subviews.contains { shows(words, in: $0, depth: depth + 1) } ?? false
    }

    /// A first draw goes on working off the main thread, and the counter is
    /// the whole process's: waits for that to end, so an answer is read alone.
    /// Ends well inside the five seconds a verdict is held.
    private static func letItGoQuiet() {
        let deadline = Date().addingTimeInterval(3)
        var before = instructions()
        repeat {
            RunLoop.main.run(until: Date().addingTimeInterval(0.25))
            let after = instructions()
            if after - before < 100_000_000 { return }
            before = after
        } while Date() < deadline
    }

    private static let unchangedAnswer =
        Data(#"{"unchanged": true, "state_digest": "d1", "generated_at": 101}"#.utf8)

    private func assertCheapAnswer(_ name: String, client: PhoneClient,
                                   record: PairingRecord,
                                   host: UIViewController,
                                   line: UInt = #line) throws {
        let body = Self.unchangedAnswer
        // Asked before the first reading: the check behind it runs a long
        // loop once, which is not the answer's work.
        let counts = Self.countsInstructions
        let instructions = Self.instructions()
        let time = Self.threadTime()
        XCTAssertEqual(client.applyStateForTests(body, record: record, route: .lan),
                       .unchanged, line: line)
        host.view.layoutIfNeeded()
        // The redraw an answer asks for can start well after a tenth of a
        // second; half a second holds all of it.
        RunLoop.main.run(until: Date().addingTimeInterval(0.5))
        if counts {
            let million = (Self.instructions() - instructions) / 1_000_000
            print("needs-you \(name): \(million) million instructions")
            XCTAssertLessThan(million, 2_000, "\(name): million instructions", line: line)
        } else {
            // A machine that does not count them: this thread's own time.
            let milliseconds = Self.threadTime() - time
            print("needs-you \(name): \(Int(milliseconds)) ms of the main thread")
            XCTAssertLessThan(milliseconds, 1_500, "\(name): ms", line: line)
        }
    }

    /// The process's retired instructions (`ri_instructions` of
    /// `proc_pid_rusage`, flavor 4), or 0 where they are not counted.
    private static func instructions() -> UInt64 {
        typealias Usage = @convention(c) (Int32, Int32, UnsafeMutableRawPointer) -> Int32
        // RTLD_DEFAULT: the simulator's SDK does not declare the call.
        guard let found = dlsym(UnsafeMutableRawPointer(bitPattern: -2),
                                "proc_pid_rusage") else { return 0 }
        let usage = unsafeBitCast(found, to: Usage.self)
        var words = [UInt64](repeating: 0, count: 64)
        let read = words.withUnsafeMutableBytes { usage(getpid(), 4, $0.baseAddress!) }
        // Two words of uuid, then `ri_instructions` is the thirtieth.
        return read == 0 ? words[31] : 0
    }

    /// Checked over a known loop: a counter that stays at 0 decides nothing.
    private static let countsInstructions: Bool = {
        let before = instructions()
        var sum = 0
        for step in 0..<1_000_000 { sum &+= step }
        return withExtendedLifetime(sum) { instructions() > before }
    }()

    private static func threadTime() -> Double {
        Double(clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID)) / 1_000_000
    }

    // MARK: - routing helper

    private struct RecordingTransport {
        var actions: [(String, [String: String])] = []
        mutating func post(action: String, fields: [String: String] = [:]) {
            actions.append((action, fields))
        }
    }

    private func open(_ item: PhoneInboxItem, snapshot: Snapshot,
                      sheets: PhoneSheetRouter,
                      transport: inout RecordingTransport) {
        PhoneInboxRoute.open(item, snapshot: snapshot, sheets: sheets)
        _ = transport
    }

    // MARK: - dismiss-hide

    func testMatchingAckOmitsTheSubjectAndDropsTheCount() throws {
        let open = try snapshot("""
        {"agents":{"waiting":[
          {"session_id":"q1","nickname":"Ask","project":"P",
           "questions":[{"text":"ok?"}]}
        ]}}
        """)
        XCTAssertEqual(open.decisionItems.count, 1)
        XCTAssertEqual(open.needsYouCount, 1)
        let fp = PhoneInbox.fingerprint(open.decisionItems[0], snapshot: open)
        let hidden = try snapshot("""
        {"agents":{"waiting":[
          {"session_id":"q1","nickname":"Ask","project":"P",
           "questions":[{"text":"ok?"}]}
        ]},
        "inbox":{"available":true,"acks":[
          {"key":"s:q1","kind":"question","fp":"\(fp)"}
        ]}}
        """)
        XCTAssertTrue(hidden.decisionItems.isEmpty)
        XCTAssertEqual(hidden.needsYouCount, 0)
    }

    // MARK: - Mark checked / Mark reviewed from the card screen

    private func board(_ json: String) throws -> Board {
        try JSONDecoder().decode(Board.self, from: Data(json.utf8))
    }

    private func card(_ json: String) throws -> BoardCard {
        try JSONDecoder().decode(BoardCard.self, from: Data(json.utf8))
    }

    /// Seam: `PhoneCardAck`, pure rules over the decoded models. An older
    /// Mac sends neither marker, so neither button is drawn even on a card
    /// that is due; each marker gates its own button alone.
    func testCardAckButtonsAreGatedOnTheirOwnMarkers() throws {
        let due = try card(#"{"id":"m","manual_check_due":true,"manual_steps":"1. look"}"#)
        let closed = try card(#"{"id":"r","column_name":"done","closed_by":"s1","close_note":"tests pass"}"#)
        let older = try board("{}")
        XCTAssertFalse(PhoneCardAck.showsManualClear(card: due, board: older))
        XCTAssertFalse(PhoneCardAck.showsReview(card: closed, board: older))

        let manualOnly = try board(#"{"manual_clear_writable":true}"#)
        XCTAssertTrue(PhoneCardAck.showsManualClear(card: due, board: manualOnly))
        XCTAssertFalse(PhoneCardAck.showsReview(card: closed, board: manualOnly))

        let reviewOnly = try board(#"{"review_writable":true}"#)
        XCTAssertFalse(PhoneCardAck.showsManualClear(card: due, board: reviewOnly))
        XCTAssertTrue(PhoneCardAck.showsReview(card: closed, board: reviewOnly))

        let both = try board(#"{"manual_clear_writable":true,"review_writable":true}"#)
        // Not due, or nothing to read, draws nothing even with the marker.
        let notDue = try card(#"{"id":"m","manual_steps":"1. look"}"#)
        XCTAssertFalse(PhoneCardAck.showsManualClear(card: notDue, board: both))
        let reviewed = try card(#"{"id":"r","column_name":"done","closed_by":"s1","close_note":"x","reviewed_at":1.0}"#)
        XCTAssertFalse(PhoneCardAck.showsReview(card: reviewed, board: both))
        let noNote = try card(#"{"id":"r","column_name":"done","closed_by":"s1"}"#)
        XCTAssertFalse(PhoneCardAck.showsReview(card: noNote, board: both))
    }

    /// Seam: `PhoneCardAck.*Fields` — the echo is the live card's own
    /// text, both halves of the close identity, and the card id.
    func testCardAckPayloadsEchoWhatWasOnScreen() throws {
        let due = try card(#"{"id":"m","manual_check_due":true,"manual_steps":"1. look\n2. press"}"#)
        XCTAssertEqual(PhoneCardAck.manualClearFields(due),
                       ["card_id": "m", "expected_manual_steps": "1. look\n2. press"])
        let closed = try card(#"{"id":"r","column_name":"done","closed_by":"s1","close_note":"tests pass"}"#)
        XCTAssertEqual(PhoneCardAck.reviewFields(closed),
                       ["card_id": "r", "expected_closed_by": "s1",
                        "expected_close_note": "tests pass"])
        XCTAssertEqual(PhoneActions.boardManualClear, "board_manual_clear")
        XCTAssertEqual(PhoneActions.boardReview, "board_review")
    }

    func testMismatchedFingerprintLeavesTheRow() throws {
        let snap = try snapshot("""
        {"agents":{"waiting":[
          {"session_id":"q1","nickname":"Ask","project":"P",
           "questions":[{"text":"ok?"}]}
        ]},
        "inbox":{"available":true,"acks":[
          {"key":"s:q1","kind":"question","fp":"question:deadbeef"}
        ]}}
        """)
        XCTAssertEqual(snap.decisionItems.map(\.wire), [.question])
    }

    func testPermissionStaysWhenAnAckForThatKeyExists() throws {
        let snap = try snapshot("""
        {"agents":{"waiting":[
          {"session_id":"p1","nickname":"Perm","project":"P"}
        ]},
        "permissions":[{"request_id":"r","session_id":"p1","tool_name":"Bash"}],
        "inbox":{"available":true,"acks":[
          {"key":"s:p1","kind":"waiting","fp":"waiting"}
        ]}}
        """)
        XCTAssertEqual(snap.decisionItems.map(\.wire), [.permission])
    }

    func testUnavailableInboxIgnoresAcks() throws {
        let snap = try snapshot("""
        {"agents":{"waiting":[
          {"session_id":"q1","nickname":"Ask","project":"P",
           "questions":[{"text":"ok?"}]}
        ]},
        "inbox":{"available":false,"acks":[
          {"key":"s:q1","kind":"question","fp":"waiting"}
        ]}}
        """)
        XCTAssertEqual(snap.decisionItems.map(\.wire), [.question])
    }

    // MARK: - the permission verdict on the row

    func testOnlyAnAnswerablePermissionOffersAVerdict() throws {
        let snap = try snapshot("""
        {
          "agents": {
            "waiting": [
              {"session_id":"ask","nickname":"Ask"},
              {"session_id":"codex","nickname":"Codex"},
              {"session_id":"quest","nickname":"Quest",
               "questions":[{"text":"which?"}]}
            ]
          },
          "permissions": [
            {"request_id":"pr","session_id":"ask","tool_name":"Bash",
             "description":"ls"},
            {"request_id":"cx","session_id":"codex","tool_name":"Bash",
             "answerable":false,
             "answer_note":"Answer this in its Codex terminal"},
            {"request_id":"orph","session_id":"ghost","tool_name":"Read"}
          ]
        }
        """)
        let byKey = Dictionary(uniqueKeysWithValues:
            snap.decisionItems.map { ($0.target.key, $0) })
        let ask = try XCTUnwrap(byKey["s:ask"])
        XCTAssertEqual(ask.requestId, "pr")
        XCTAssertTrue(PhoneInboxVerdict.offered(ask))
        XCTAssertEqual(PhoneInboxVerdict.note(ask), "")

        let codex = try XCTUnwrap(byKey["s:codex"])
        XCTAssertFalse(PhoneInboxVerdict.offered(codex))
        XCTAssertEqual(PhoneInboxVerdict.note(codex),
                       "Answer this in its Codex terminal")

        let orphan = try XCTUnwrap(byKey["s:ghost"])
        XCTAssertNil(orphan.category)
        XCTAssertEqual(orphan.requestId, "orph")
        XCTAssertTrue(PhoneInboxVerdict.offered(orphan))

        let question = try XCTUnwrap(byKey["s:quest"])
        XCTAssertEqual(question.wire, .question)
        XCTAssertFalse(PhoneInboxVerdict.offered(question))
        XCTAssertEqual(question.requestId, "")
        XCTAssertEqual(PhoneInboxVerdict.note(question), "")
    }

    /// UI audit B2: the press is the verdict, held five seconds behind
    /// Undo; there is no armed second face on the same button.
    func testVerdictWordsPressHoldAndUndoInPairs() {
        XCTAssertEqual(PhoneInboxVerdict.pressLabel("allow"), "Allow")
        XCTAssertEqual(PhoneInboxVerdict.pressLabel("deny"), "Deny")
        XCTAssertEqual(PhoneInboxVerdict.heldLabel("allow"), "Allowing…")
        XCTAssertEqual(PhoneInboxVerdict.heldLabel("deny"), "Denying…")
        XCTAssertEqual(PhoneInboxVerdict.undoLabel, "Undo")
        let spoken = [
            PhoneInboxVerdict.pressSpoken("allow"),
            PhoneInboxVerdict.pressSpoken("deny"),
            PhoneInboxVerdict.heldSpoken("allow"),
            PhoneInboxVerdict.heldSpoken("deny"),
            PhoneInboxVerdict.undoSpoken("allow"),
            PhoneInboxVerdict.undoSpoken("deny"),
        ]
        XCTAssertEqual(Set(spoken).count, 6)
    }

    // MARK: - a project whose automatic starts are paused

    private let tripBoard = """
    {"board": {"merge_trip_resume_writable": true,
      "merge_trips": [{"root":"/p/alpha","project":"alpha",
        "tripped_at":1700000000.9,"bad":3,"window":5,
        "cards":[{"id":"a","title":"One","state":"conflict"}],
        "line":"Automatic starts are paused: 3 of the last 5 merges stopped (One). Press Resume to let them carry on."}]}}
    """

    func testATripIsOneLookAtEntryTargetingTheProject() throws {
        let snap = try snapshot(tripBoard)
        let items = snap.decisionItems
        XCTAssertEqual(items.map(\.wire), [.mergeTrip])
        let item = items[0]
        XCTAssertEqual(item.kind, .look)
        XCTAssertEqual(item.target, .project("/p/alpha"))
        XCTAssertEqual(item.target.key, "p:/p/alpha")
        XCTAssertEqual(item.title, "Automatic starts paused")
        XCTAssertEqual(item.project, "alpha")
        XCTAssertTrue(item.detail.hasPrefix("Automatic starts are paused"))
        XCTAssertEqual(item.since, 1_700_000_000.9, accuracy: 0.001)
        XCTAssertEqual(item.material, "/p/alpha:1700000000")
        XCTAssertEqual(PhoneInboxWireKind.mergeTrip.name, "merge_trip")
        XCTAssertTrue(PhoneInboxWireKind.mergeTrip.dismissable)
    }

    func testAMatchingAckHidesTheTripAndANewStampUnhidesIt() throws {
        let snap = try snapshot(tripBoard)
        let item = try XCTUnwrap(snap.decisionItems.first)
        let fp = InboxFingerprint.value(wire: .mergeTrip, material: item.material)
        let acked = try snapshot("""
        {"inbox": {"available": true, "acks": [
          {"key":"p:/p/alpha","kind":"merge_trip","fp":"\(fp)"}]},
         "board": \(boardJSON(stamp: "1700000000.9"))}
        """)
        XCTAssertTrue(acked.decisionItems.isEmpty)
        let later = try snapshot("""
        {"inbox": {"available": true, "acks": [
          {"key":"p:/p/alpha","kind":"merge_trip","fp":"\(fp)"}]},
         "board": \(boardJSON(stamp: "1700000500.2"))}
        """)
        XCTAssertEqual(later.decisionItems.map(\.wire), [.mergeTrip])
    }

    private func boardJSON(stamp: String) -> String {
        """
        {"merge_trips": [{"root":"/p/alpha","project":"alpha",
          "tripped_at":\(stamp),"line":"paused"}]}
        """
    }

    func testTheRouteHasNoSheetAndOpensWhileTheBoardPublishesTheTrip() throws {
        let snap = try snapshot(tripBoard)
        let item = try XCTUnwrap(snap.decisionItems.first)
        XCTAssertNil(PhoneInboxRoute.sheet(for: item, snapshot: snap))
        XCTAssertTrue(PhoneInboxRoute.opens(item, snapshot: snap))
        let resumed = try snapshot(#"{"board": {"merge_trips": []}}"#)
        XCTAssertFalse(PhoneInboxRoute.opens(item, snapshot: resumed))

        let router = PhoneSheetRouter()
        let choice = PhoneProjectChoice(
            defaults: UserDefaults(suiteName: "merge-trip-route")!)
        PhoneInboxRoute.open(item, snapshot: snap, sheets: router, choice: choice)
        XCTAssertTrue(router.stack.isEmpty)
        XCTAssertEqual(choice.open[.dashboard], "alpha")
        XCTAssertNil(choice.open[.board])
    }

    // MARK: - a card parked on a decision

    private let decisionBoard = """
    {
      "agents": {"waiting": [
        {"session_id":"d1","nickname":"Vex","project":"P"}
      ]},
      "board": {"cards": [
        {"id":"dd1","title":"Rework","project":"P","session_id":"d1",
         "needs_you":true,"decision_question":"Keep it?","decision_due":true}
      ]}
    }
    """

    func testADecisionEntryIsTheCardsOnlyEntryAndOpensTheCardEvenWithALiveAgent() throws {
        let snap = try snapshot(decisionBoard)
        XCTAssertEqual(snap.decisionItems.map(\.target.key), ["c:dd1"])
        let item = try XCTUnwrap(snap.decisionItems.first)
        XCTAssertEqual(item.wire, .decision)
        XCTAssertEqual(item.kind, .answer)
        XCTAssertEqual(item.wire.rawValue, 9)
        XCTAssertEqual(item.detail, "Keep it?")
        if case .card(let card)? = PhoneInboxRoute.sheet(for: item, snapshot: snap)?.subject {
            XCTAssertEqual(card.id, "dd1")
        } else {
            XCTFail("a decision opens the card, not the agent")
        }
    }

    func testAnAnsweredDecisionFallsBackToTheCardsNextRung() throws {
        let snap = try snapshot(decisionBoard.replacingOccurrences(
            of: #""decision_due":true"#, with: #""decision_due":false"#))
        XCTAssertEqual(snap.decisionItems.map(\.wire), [.endedWork])
    }
}
