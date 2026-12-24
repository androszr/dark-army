import XCTest
@testable import BobPanel

/// Dismiss on the Mac's Needs you: hidden at once, taken back with Undo,
/// restored with Dark Army's words when refused, never a permission ask.
@MainActor
final class NeedsYouDismissTests: XCTestCase {
    private final class Sent {
        var calls: [[String]] = []
        var verbs: [SessionVerb] = []
        var refusal: String?
    }

    private func model(_ sent: Sent, presses: LookPresses? = nil,
                       now: Double = 100) -> NeedsYouDismiss {
        NeedsYouDismiss(
            presses: presses ?? LookPresses(seconds: 60) { _ in },
            send: { key, kind, fp in
                sent.calls.append([key, kind, fp])
                if let words = sent.refusal { return ActionResult(ok: false, detail: words) }
                return ActionResult(ok: true, detail: "")
            },
            counted: { sent.verbs.append($0) },
            now: { now })
    }

    private func card(_ json: String) throws -> BoardCard {
        try JSONDecoder().decode(BoardCard.self, from: Data(json.utf8))
    }

    private func items(_ cards: [BoardCard], acks: [InboxAckRecord] = [],
                       rows: [SectionRow] = [],
                       prompts: [PermissionPrompt] = []) -> [InboxItem] {
        Inbox.items(rows: rows, prompts: prompts, cards: cards, acks: acks)
    }

    private func ended(_ id: String, mark: String = "s1:5") throws -> BoardCard {
        try card(#"{"id":"\#(id)","title":"\#(id)","needs_you":true,"needs_you_mark":"\#(mark)"}"#)
    }

    private func settled() async {
        let done = expectation(description: "sent")
        LastSends.settle { done.fulfill() }
        await fulfillment(of: [done], timeout: 2)
    }

    func testAPressHidesTheEntryAtOnceAndSendsAfterTheWait() async throws {
        let sent = Sent()
        let presses = LookPresses(seconds: 60) { _ in }
        let dismiss = model(sent, presses: presses)
        let cards = [try ended("a")]
        let item = try XCTUnwrap(items(cards).first)
        XCTAssertEqual(item.fp, InboxFingerprint.value(kind: "ended_work", material: "s1:5"))
        dismiss.dismiss(item)
        XCTAssertTrue(items(cards, acks: dismiss.held).isEmpty)
        XCTAssertTrue(sent.calls.isEmpty)
        presses.flush()
        await settled()
        XCTAssertEqual(sent.calls, [["c:a", "ended_work", item.fp]])
        XCTAssertEqual(sent.verbs, [.inboxDismiss])
        // The daemon publishing it takes the held copy away.
        dismiss.settle(published: [InboxAckRecord(key: "c:a", kind: "ended_work", fp: item.fp)])
        XCTAssertTrue(dismiss.held.isEmpty)
    }

    func testUndoRestoresAndSendsNothing() async throws {
        let sent = Sent()
        let presses = LookPresses(seconds: 60) { _ in }
        let dismiss = model(sent, presses: presses)
        let cards = [try ended("a")]
        dismiss.dismiss(try XCTUnwrap(items(cards).first))
        presses.undo()
        XCTAssertTrue(dismiss.held.isEmpty)
        XCTAssertEqual(items(cards, acks: dismiss.held).count, 1)
        presses.flush()
        await settled()
        XCTAssertTrue(sent.calls.isEmpty)
        XCTAssertTrue(sent.verbs.isEmpty)
    }

    func testASecondPressSendsTheFirstAndKeepsItHidden() async throws {
        let sent = Sent()
        let presses = LookPresses(seconds: 60) { _ in }
        let dismiss = model(sent, presses: presses)
        let cards = [try ended("a"), try ended("b", mark: "s2:6")]
        let listed = items(cards)
        dismiss.dismiss(listed[0])
        dismiss.dismiss(listed[1])
        await settled()
        XCTAssertEqual(sent.calls.map { $0[0] }, ["c:a"])
        XCTAssertEqual(dismiss.held.map(\.key), ["c:a", "c:b"])
        presses.undo()
    }

    func testARefusalRestoresTheRowAndShowsTheWords() async throws {
        let sent = Sent()
        sent.refusal = "that item has changed or is already gone"
        let presses = LookPresses(seconds: 60) { _ in }
        let dismiss = model(sent, presses: presses)
        let cards = [try ended("a")]
        let item = try XCTUnwrap(items(cards).first)
        dismiss.dismiss(item)
        presses.flush()
        await settled()
        XCTAssertTrue(dismiss.held.isEmpty)
        let controls = try XCTUnwrap(dismiss.controls(available: true))
        XCTAssertEqual(controls.refusal(for: item), sent.refusal)
        XCTAssertTrue(sent.verbs.isEmpty)
    }

    /// The words were about one stop: a later one under the same id is clean.
    func testARefusalIsNotDrawnOnALaterEntryWithTheSameId() async throws {
        let sent = Sent()
        sent.refusal = "that item has changed or is already gone"
        let presses = LookPresses(seconds: 60) { _ in }
        let dismiss = model(sent, presses: presses)
        let item = try XCTUnwrap(items([try ended("a")]).first)
        dismiss.dismiss(item)
        presses.flush()
        await settled()
        let later = try XCTUnwrap(items([try ended("a", mark: "s1:9")]).first)
        XCTAssertEqual(later.id, item.id)
        let controls = try XCTUnwrap(dismiss.controls(available: true))
        XCTAssertNil(controls.refusal(for: later))
    }

    /// A `waiting` mark repeats, so matching it is not enough: the refusal
    /// goes on the first frame that no longer lists the entry.
    func testARefusalLeavesWithItsEntrySoALaterWaitIsClean() async throws {
        let sent = Sent()
        sent.refusal = "that item is not waiting on you"
        let presses = LookPresses(seconds: 60) { _ in }
        let dismiss = model(sent, presses: presses)
        let agent = try JSONDecoder().decode(
            Agent.self, from: Data(#"{"session_id":"w1","nickname":"Vex"}"#.utf8))
        let waiting = [SectionRow(agent: agent, category: .waiting)]
        let item = try XCTUnwrap(items([], rows: waiting).first)
        dismiss.dismiss(item)
        presses.flush()
        await settled()
        // Still listed: the hold is over and the words stay with the row.
        dismiss.keepRefusals(listed: items([], acks: dismiss.held, rows: waiting))
        var controls = try XCTUnwrap(dismiss.controls(available: true))
        XCTAssertEqual(controls.refusal(for: item), sent.refusal)
        // The agent moves on, then waits again under the same mark.
        dismiss.keepRefusals(listed: items([]))
        let later = try XCTUnwrap(items([], rows: waiting).first)
        XCTAssertEqual(later.fp, item.fp)
        controls = try XCTUnwrap(dismiss.controls(available: true))
        XCTAssertNil(controls.refusal(for: later))
    }

    /// A `waiting` mark is one constant and a new prompt drops the daemon's
    /// hide, maybe before any frame lists it: the held copy is temporary.
    func testAnAcceptedPressNeverListedDoesNotHideALaterWait() async throws {
        let sent = Sent()
        let presses = LookPresses(seconds: 60) { _ in }
        let dismiss = model(sent, presses: presses, now: 100)
        let agent = try JSONDecoder().decode(
            Agent.self, from: Data(#"{"session_id":"w1","nickname":"Vex"}"#.utf8))
        let waiting = [SectionRow(agent: agent, category: .waiting)]
        let item = try XCTUnwrap(items([], rows: waiting).first)
        XCTAssertEqual(item.wire, .waiting)
        dismiss.dismiss(item)
        presses.flush()
        await settled()
        // A frame composed before the reply may not carry the hide yet.
        dismiss.settle(published: [], at: 99)
        XCTAssertTrue(items([], acks: dismiss.held, rows: waiting).isEmpty)
        dismiss.settle(published: [], at: 101)
        XCTAssertTrue(dismiss.held.isEmpty)
        XCTAssertEqual(items([], acks: dismiss.held, rows: waiting).map(\.wire), [.waiting])
    }

    func testAPermissionIsNeverDismissedAloneOrInDismissAll() async throws {
        let sent = Sent()
        let dismiss = model(sent)
        let permission = InboxItem(wire: .permission, project: "p", title: "Vex",
                                   detail: "", target: .session("s"), cardId: "")
        dismiss.dismiss(permission)
        XCTAssertTrue(dismiss.held.isEmpty)
        let listed = [permission] + items([try ended("a")])
        dismiss.dismissAll(listed)
        XCTAssertEqual(dismiss.armedCount(listed), 1)
        dismiss.dismissAll(listed)
        await settled()
        XCTAssertEqual(sent.calls.map { $0[0] }, ["c:a"])
    }

    func testDismissAllAsksFirstThenSendsOnePerEntry() async throws {
        let sent = Sent()
        let dismiss = model(sent)
        let listed = items([try ended("a"), try ended("b", mark: "s2:6")])
        XCTAssertNil(dismiss.armedCount(listed))
        dismiss.dismissAll(listed)
        XCTAssertEqual(dismiss.armedCount(listed), 2)
        XCTAssertTrue(sent.calls.isEmpty)
        dismiss.dismissAll(listed)
        XCTAssertEqual(dismiss.held.count, 2)
        await settled()
        XCTAssertEqual(sent.calls.map { $0[0] }, ["c:a", "c:b"])
        XCTAssertEqual(sent.verbs, [.inboxDismissAll])
    }

    func testAChangedListOrAClosedListDisarms() throws {
        let sent = Sent()
        let dismiss = model(sent)
        let one = items([try ended("a")])
        let two = items([try ended("a"), try ended("b", mark: "s2:6")])
        dismiss.dismissAll(one)
        XCTAssertNil(dismiss.armedCount(two))
        dismiss.listChanged(two)
        XCTAssertNil(dismiss.armedCount(one))
        dismiss.dismissAll(one)
        dismiss.disarm()
        XCTAssertNil(dismiss.armedCount(one))
        XCTAssertTrue(sent.calls.isEmpty)
    }

    /// The same entry with a new mark is something nobody has read yet.
    func testANewMarkUnderTheSameIdDisarms() throws {
        let sent = Sent()
        let dismiss = model(sent)
        let before = items([try ended("a")])
        let after = items([try ended("a", mark: "s1:9")])
        XCTAssertEqual(before.map(\.id), after.map(\.id))
        dismiss.dismissAll(before)
        XCTAssertNil(dismiss.armedCount(after))
        dismiss.dismissAll(after)
        XCTAssertEqual(dismiss.armedCount(after), 1)
        dismiss.listChanged(before)
        XCTAssertNil(dismiss.armedCount(after))
        XCTAssertTrue(dismiss.held.isEmpty)
        XCTAssertTrue(sent.calls.isEmpty)
    }

    func testAnOlderMacOffersNeitherControl() {
        let dismiss = model(Sent())
        XCTAssertNil(dismiss.controls(available: false))
        XCTAssertNotNil(dismiss.controls(available: true))
    }

    func testTheDaemonsLineIsTheDetailAndTheOldRuleWithoutIt() throws {
        let said = try card(#"{"id":"a","needs_you":true,"summary":"s","needs_you_line":"The run stopped."}"#)
        XCTAssertEqual(items([said])[0].detail, "The run stopped.")
        let older = try card(#"{"id":"a","needs_you":true,"summary":"s"}"#)
        XCTAssertEqual(items([older])[0].detail, "s")
        XCTAssertEqual(older.needsYouMark, "")
        XCTAssertEqual(items([older])[0].fp,
                       InboxFingerprint.value(kind: "ended_work", material: ""))
    }
}
