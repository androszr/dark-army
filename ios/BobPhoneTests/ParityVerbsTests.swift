import XCTest
@testable import BobPhone

/// The 3 Dec 2026 parity verbs' pure rules (`ParityVerbs.swift`): the
/// ad-hoc terminal, outcome decisions, Move up and Move down, tab renaming,
/// the Comm tab's history, the re-read pace, and the card-weight rule that
/// is byte-equal with the Mac's. `host/tests/test_phone_parity_verbs.py`
/// pins the wiring and runs the same tables under `swiftc`.
final class ParityVerbsTests: XCTestCase {
    func testTerminalIsOfferedOnlyWhenEverythingItNeedsIsThere() {
        let one = [EnrolledProject(root: "/a", label: "a")]
        XCTAssertTrue(PhoneAdhocTerminal.shouldOffer(
            parityWritable: true, dispatchEnabled: true, enrollmentAvailable: true,
            enrolled: one, tools: ["claude"]))
        XCTAssertFalse(PhoneAdhocTerminal.shouldOffer(
            parityWritable: false, dispatchEnabled: true, enrollmentAvailable: true,
            enrolled: one, tools: ["claude"]))
        XCTAssertFalse(PhoneAdhocTerminal.shouldOffer(
            parityWritable: true, dispatchEnabled: false, enrollmentAvailable: true,
            enrolled: one, tools: ["claude"]))
        XCTAssertFalse(PhoneAdhocTerminal.shouldOffer(
            parityWritable: true, dispatchEnabled: true, enrollmentAvailable: false,
            enrolled: one, tools: ["claude"]))
        XCTAssertFalse(PhoneAdhocTerminal.shouldOffer(
            parityWritable: true, dispatchEnabled: true, enrollmentAvailable: true,
            enrolled: [], tools: ["claude"]))
        XCTAssertFalse(PhoneAdhocTerminal.shouldOffer(
            parityWritable: true, dispatchEnabled: true, enrollmentAvailable: true,
            enrolled: one, tools: []))
    }

    func testTerminalDefaultsFollowTheSharedChoiceThenTheFirst() {
        let enrolled = [EnrolledProject(root: "/a", label: "alpha"),
                        EnrolledProject(root: "/b", label: "beta")]
        XCTAssertEqual(PhoneAdhocTerminal.defaultRoot(active: "beta", enrolled: enrolled), "/b")
        XCTAssertEqual(PhoneAdhocTerminal.defaultRoot(active: "", enrolled: enrolled), "/a")
        XCTAssertEqual(PhoneAdhocTerminal.defaultRoot(active: "gone", enrolled: enrolled), "/a")
        XCTAssertEqual(PhoneAdhocTerminal.defaultRoot(active: "", enrolled: []), "")
        XCTAssertEqual(PhoneAdhocTerminal.defaultTool(
            tools: ["claude", "codex"], installed: ["claude": false, "codex": true]), "codex")
        XCTAssertEqual(PhoneAdhocTerminal.defaultTool(tools: [], installed: [:]), "")
        XCTAssertTrue(PhoneAdhocTerminal.canStart(root: "/a", tool: "claude"))
        XCTAssertFalse(PhoneAdhocTerminal.canStart(root: "", tool: "claude"))
        XCTAssertFalse(PhoneAdhocTerminal.canStart(root: "/a", tool: ""))
    }

    func testTheNewAgentIsTheOneThatWasNotThereBefore() {
        let before: Set<String> = ["s1"]
        let now = [(session: "s1", project: "alpha", startedAt: 90.0),
                   (session: "s2", project: "alpha", startedAt: 100.0)]
        XCTAssertEqual(PhoneAdhocTerminal.newSession(before: before, now: now, projectLabel: "alpha", pressedAt: 100), "s2")
        XCTAssertNil(PhoneAdhocTerminal.newSession(before: before, now: [now[0]],
                                                   projectLabel: "alpha", pressedAt: 100))
        // A lone new agent in another project is never guessed at.
        let other = [(session: "s2", project: "x", startedAt: 100.0)]
        XCTAssertNil(PhoneAdhocTerminal.newSession(before: [], now: other, projectLabel: "alpha", pressedAt: 100))
        // One that began long before the press is not this press's.
        let old = [(session: "s3", project: "alpha", startedAt: 10.0)]
        XCTAssertNil(PhoneAdhocTerminal.newSession(before: [], now: old, projectLabel: "alpha", pressedAt: 100))
        XCTAssertNil(PhoneAdhocTerminal.newSession(before: [], now: now, projectLabel: "", pressedAt: 100))
        // Two equally new agents in the project: no guess.
        let twins = [(session: "s4", project: "alpha", startedAt: 100.0),
                     (session: "s5", project: "alpha", startedAt: 101.0)]
        XCTAssertNil(PhoneAdhocTerminal.newSession(before: [], now: twins, projectLabel: "alpha", pressedAt: 100))
        XCTAssertEqual(PhoneAdhocTerminal.promptLine("  one\n two  "), "one two")
    }

    func testAnOutcomeDecisionNeedsANoteAndEchoesTheRevision() {
        XCTAssertFalse(PhoneOutcomeDecision.canDecide(reportAvailable: true, note: "  \n "))
        XCTAssertFalse(PhoneOutcomeDecision.canDecide(reportAvailable: false, note: "ok"))
        XCTAssertTrue(PhoneOutcomeDecision.canDecide(reportAvailable: true, note: " ok "))
        let fields = PhoneOutcomeDecision.fields(cardId: "c1", revision: 4, key: "k", note: " shipped ")
        XCTAssertEqual(fields["card_id"], "c1")
        XCTAssertEqual(fields["expected_outcome_revision"], "4")
        XCTAssertEqual(fields["request_key"], "k")
        XCTAssertEqual(fields["evidence"], "shipped")
    }

    func testMoveUpAndDownTradePlacesWithinTheSamePriority() {
        let column = [(id: "a", priority: "50"), (id: "b", priority: "50"),
                      (id: "c", priority: "50"), (id: "d", priority: "10")]
        XCTAssertNil(PhoneCardReorder.slot(moving: "a", up: true, column: "backlog", in: column))
        XCTAssertEqual(PhoneCardReorder.slot(moving: "b", up: true, column: "backlog", in: column),
                       PhoneCardReorder.Slot(column: "backlog", beforeId: "a"))
        XCTAssertEqual(PhoneCardReorder.slot(moving: "a", up: false, column: "backlog", in: column),
                       PhoneCardReorder.Slot(column: "backlog", beforeId: "c"))
        // The next card is the last of its priority: nothing to pass.
        XCTAssertEqual(PhoneCardReorder.slot(moving: "b", up: false, column: "backlog", in: column),
                       PhoneCardReorder.Slot(column: "backlog", beforeId: ""))
        // Across a priority change, and for the last card, there is nowhere to go.
        XCTAssertNil(PhoneCardReorder.slot(moving: "c", up: false, column: "backlog", in: column))
        XCTAssertNil(PhoneCardReorder.slot(moving: "d", up: true, column: "backlog", in: column))
        XCTAssertNil(PhoneCardReorder.slot(moving: "zz", up: true, column: "backlog", in: column))
        let fields = PhoneCardReorder.fields(cardId: "b", slot: PhoneCardReorder.Slot(column: "backlog", beforeId: "a"))
        XCTAssertEqual(fields, ["card_id": "b", "column_name": "backlog", "before_id": "a"])
    }

    func testATabNameIsOneLineAndCapped() {
        XCTAssertEqual(PhoneTabRename.clean("  hello\nworld \u{7}"), "hello world")
        XCTAssertEqual(PhoneTabRename.clean(String(repeating: "x", count: 40)).count, PhoneTabRename.maxChars)
        XCTAssertEqual(PhoneTabRename.clean("   "), "")
        XCTAssertTrue(PhoneTabRename.changes(current: "a", to: ""))
        XCTAssertFalse(PhoneTabRename.changes(current: "a", to: " a "))
        XCTAssertEqual(PhoneTabRename.fields(tab: "", name: " main2 "), ["tab": "", "name": "main2"])
    }

    func testARereadIsDueOnlyWhileShowingAndInFront() {
        let now = Date()
        let old = now.addingTimeInterval(-31)
        XCTAssertTrue(PhoneLiveRefresh.due(showing: true, active: true, since: old, now: now))
        XCTAssertFalse(PhoneLiveRefresh.due(showing: false, active: true, since: old, now: now))
        XCTAssertFalse(PhoneLiveRefresh.due(showing: true, active: false, since: old, now: now))
        XCTAssertFalse(PhoneLiveRefresh.due(showing: true, active: true, since: now.addingTimeInterval(-5), now: now))
        XCTAssertTrue(PhoneLiveRefresh.awayTerminalAsks(watching: true, listening: true, away: true, foreground: true))
        XCTAssertFalse(PhoneLiveRefresh.awayTerminalAsks(watching: true, listening: true, away: false, foreground: true))
        XCTAssertFalse(PhoneLiveRefresh.awayTerminalAsks(watching: true, listening: false, away: true, foreground: true))
        XCTAssertFalse(PhoneLiveRefresh.awayTerminalAsks(watching: true, listening: true, away: true, foreground: false))
        XCTAssertGreaterThanOrEqual(PhoneLiveRefresh.awayTerminalSeconds, 4)
        let perMinute = 60 / PhoneLiveRefresh.checkInSeconds * Double(PhoneLiveRefresh.checkInFramesWhileFollowing)
            + 60 / PhoneLiveRefresh.awayTerminalSeconds
        XCTAssertLessThan(perMinute, 60)
    }

    func testTheCardOutlinesOneVerbByColumn() {
        typealias W = CardActionWeight
        XCTAssertEqual(W.primary(column: "prep"), .refine)
        XCTAssertEqual(W.primary(column: "prep", kind: "scout"), .start)
        XCTAssertEqual(W.primary(column: "backlog"), .start)
        XCTAssertEqual(W.primary(column: "in_progress"), .done)
        XCTAssertNil(W.primary(column: "done"))
        XCTAssertEqual(W.primary(column: "done", reviewMergeOffered: true), .reviewMerge)
        XCTAssertEqual(W.primary(column: "done", reviewMergeOffered: true, fixOffered: true), .fix)
        XCTAssertNil(W.primary(column: "bogus"))
        XCTAssertFalse(W.isPrimary(.startHere, column: "backlog"))
        // A card waiting on a decision outlines Answer, where it is offered.
        XCTAssertEqual(W.primary(column: "in_progress", answerOffered: true), .answer)
        XCTAssertEqual(W.primary(column: "backlog", answerOffered: true), .answer)
        XCTAssertEqual(W.primary(column: "prep", answerOffered: true), .answer)
        XCTAssertEqual(W.primary(column: "prep", kind: "scout", answerOffered: true), .answer)
        XCTAssertFalse(W.isPrimary(.start, column: "backlog", answerOffered: true))
        XCTAssertNil(W.primary(column: "done", answerOffered: true))
        // Delete still outranks Answer in Prep.
        XCTAssertEqual(W.primary(column: "prep", answerOffered: true, deleteOffered: true), .delete)
        XCTAssertFalse(W.isPrimary(.done, column: "in_progress", answerOffered: true))
        // A Prep card whose refinement found nothing to plan outlines Delete.
        XCTAssertEqual(W.primary(column: "prep", deleteOffered: true), .delete)
        XCTAssertEqual(W.primary(column: "backlog", deleteOffered: true), .start)
        XCTAssertFalse(W.isPrimary(.refine, column: "prep", deleteOffered: true))
    }

    func testDismissFinishedIsOfferedOnlyWhenTheRowSaysSo() throws {
        let plain = try JSONDecoder().decode(
            Agent.self, from: Data(#"{"session_id": "s"}"#.utf8))
        XCTAssertFalse(InboxAgentVerb.offered(for: plain).contains(.dismissFinished))
        let finished = try JSONDecoder().decode(
            Agent.self, from: Data(#"{"session_id": "s", "can_dismiss": true}"#.utf8))
        XCTAssertEqual(InboxAgentVerb.offered(for: finished).last, .dismissFinished)
        let verb = InboxAgentVerb.dismissFinished
        XCTAssertEqual(verb.action, "dismiss_finished")
        XCTAssertEqual(verb.fields(session: "s"), ["session_id": "s"])
        XCTAssertEqual(verb.label, "Dismiss")
        XCTAssertFalse(verb.destructive)
    }
}
