import SwiftUI
import XCTest
@testable import BobPanel

/// The holding step, on short waits and a sender that only writes down.
@MainActor
final class AskPressesTests: XCTestCase {
    private final class Desk {
        var picture = Snapshot()
        var sent: [AskWire] = []
        var result = ActionResult(ok: true, detail: "")
        var tracked: [[String: Any]] = []
        var undone: [UndoAction] = []
        var now = 1_000.0
        var returned: [String] = []
    }

    private var desk = Desk()

    private func presses(seconds: Double = 0.3) throws -> AskPresses {
        desk = Desk()
        desk.picture = try AskFixtures.snapshot()
        let desk = desk
        return AskPresses(
            seconds: seconds,
            send: { wire in
                desk.sent.append(wire)
                return desk.result
            },
            snapshot: { desk.picture }, now: { desk.now },
            track: { _, props in desk.tracked.append(props) },
            countUndo: { desk.undone.append($0) },
            giveBack: { desk.returned.append("\($0): \($1)") })
    }

    private var question: Ask {
        AskModel.asks([AskFixtures.question], in: desk.picture)[0]
    }

    private var permission: Ask {
        AskModel.asks([AskFixtures.permission], in: desk.picture)[0]
    }

    private func pass(_ seconds: Double) async throws {
        try await Task.sleep(for: .seconds(seconds))
    }

    func testOnePressSendsOnceAfterTheWait() async throws {
        let presses = try presses()
        let ask = question
        presses.answer(ask, option: 0, from: .band, byKey: true)
        XCTAssertEqual(presses.held.map(\.words), ["You answered: Open-Meteo"])
        XCTAssertEqual(desk.sent, [])
        presses.answer(ask, option: 1, from: .band, byKey: true)
        XCTAssertEqual(presses.held.map(\.words), ["You answered: Open-Meteo"],
                       "a second press does nothing")
        try await pass(0.6)
        XCTAssertEqual(desk.sent, [.option(session: "cipher-1", questionId: "q-forecast",
                                           index: 0)])
        XCTAssertEqual(presses.state(ask.id), .sending)
        XCTAssertEqual(desk.tracked.first?["outcome"] as? String, "sent")
        XCTAssertEqual(desk.tracked.first?["via"] as? String, "key")
        XCTAssertEqual(desk.tracked.first?["where"] as? String, "band")
    }

    func testUndoTakesItBack() async throws {
        let presses = try presses()
        presses.answer(question, option: 0, from: .band, byKey: false)
        presses.undo()
        try await pass(0.6)
        XCTAssertEqual(desk.sent, [])
        XCTAssertEqual(desk.undone, [.answer])
        XCTAssertEqual(presses.state(question.id), .open)
    }

    func testAParkedDecisionSendsItsWordsWithItsQuestion() async throws {
        let presses = try presses(seconds: 30)
        func parked() -> Ask {
            AskModel.asks([AskFixtures.parkedItem], in: desk.picture)[0]
        }
        desk.picture = try AskFixtures.parked()
        presses.answer(parked(), option: 1, from: .band, byKey: false)
        presses.flush()
        try await pass(0.2)
        XCTAssertEqual(desk.sent, [.decision(card: "c-store",
                                             question: AskFixtures.parkedQuestion,
                                             text: "Use files")])
        XCTAssertEqual(desk.sent.map(\.verb), ["board_decision_answer"])
        XCTAssertEqual(desk.tracked.first?["kind"] as? String, "decision")

        let changed = try self.presses(seconds: 30)
        desk.picture = try AskFixtures.parked()
        let asked = parked()
        changed.answer(asked, option: 0, from: .band, byKey: false)
        desk.picture = try AskFixtures.parked(question: "Something newer?")
        changed.flush()
        try await pass(0.2)
        XCTAssertEqual(desk.sent, [], "a changed question sends nothing")
        XCTAssertEqual(changed.state(asked.id), .refused(AskRules.answeredAlready))

        let risky = try self.presses(seconds: 30)
        desk.picture = try AskFixtures.parked(risky: true)
        risky.answer(parked(), words: "Neither, wait", from: .band)
        try await pass(0.2)
        XCTAssertEqual(desk.sent.count, 1, "asked already, so it goes with no wait")
    }

    func testEachAskWaitsOnItsOwn() async throws {
        let presses = try presses()
        var queued = ChiefAsk(id: "a1", who: "Vex", question: "Ship it?")
        queued.options = [.init(label: "Yes")]
        desk.picture.mission.chiefAsks = [queued]
        presses.answer(question, option: 0, from: .band, byKey: false)
        presses.permit(permission, allow: true, from: .band, byKey: false)
        presses.answer(AskModel.ask(queue: queued), option: 0, from: .queue, byKey: false)
        XCTAssertEqual(presses.held.count, 3)
        let looks = LookPresses(seconds: 5, count: { _ in })
        looks.press(id: "other", words: "Merged", counts: .merge) {}
        XCTAssertEqual(presses.held.count, 3, "another press flushes none of them")
        AskPresses.undoNewest(asks: presses, looks: looks)
        XCTAssertNil(looks.current, "the newest of both is taken back first")
        AskPresses.undoNewest(asks: presses, looks: looks)
        XCTAssertEqual(presses.held.count, 2)
        try await pass(0.6)
        XCTAssertEqual(Set(desk.sent.map(\.verb)), ["answer_question", "permission_verdict"])
    }

    // MARK: - the Chief Agent's column

    private func suggestion(_ id: String, lane: String = "next") -> ChiefAsk {
        ChiefAsk(id: id, who: "Vex", question: "Do \(id)?", options: [.init(label: "Yes")],
                 lane: lane, group: "vex", groupBulk: lane == "next")
    }

    func testOnePressForSeveralSendsOnceForExactlyThem() async throws {
        let presses = try presses()
        let two = [suggestion("a"), suggestion("b")]
        desk.picture.mission.chiefAsks = two
        presses.answerAll(two, group: "vex", from: .queue)
        XCTAssertEqual(presses.held.count, 1)
        try await pass(0.6)
        XCTAssertEqual(desk.sent, [.queueGroup(group: "vex")])
    }

    func testAGroupThatChangedWhileItWaitedSendsNothing() async throws {
        var asleep = suggestion("b")
        asleep.snoozedUntil = 5_000
        for after in [[suggestion("a"), suggestion("b"), suggestion("c")],
                      [suggestion("a")], [suggestion("a"), asleep], []] {
            let presses = try presses()
            let two = [suggestion("a"), suggestion("b")]
            desk.picture.mission.chiefAsks = two
            presses.answerAll(two, group: "vex", from: .queue)
            desk.picture.mission.chiefAsks = after
            try await pass(0.6)
            XCTAssertEqual(desk.sent, [])
            let left = try XCTUnwrap(presses.pressed(group: "vex"))
            XCTAssertEqual(presses.state(of: left), .refused(ChiefQueueRules.listChanged))
            presses.prune()
            XCTAssertEqual(presses.kept(besides: [], inQueue: true).map(\.id), [left.id])
            XCTAssertEqual(presses.kept(besides: []), [], "the Dashboard does not repeat it")
        }
    }

    func testPartsTakeChoicesAndTypedLines() async throws {
        let presses = try presses()
        var ask = ChiefAsk(id: "p", who: "Vex", question: "Two things")
        let part = ChiefAskPart(question: "Which?", header: "One", options: [.init(label: "Yes")])
        ask.questions = [part, part]
        desk.picture.mission.chiefAsks = [ask]
        presses.answer(AskModel.ask(queue: ask), parts: [.init(option: 1), .init()], from: .queue)
        XCTAssertEqual(presses.held.count, 0, "a part without an answer")
        let picks: [ChiefQueueRules.PartPick] = [.init(option: 1), .init(text: "mine")]
        presses.answer(AskModel.ask(queue: ask), parts: picks, from: .queue)
        try await pass(0.6)
        XCTAssertEqual(desk.sent, [.queueParts(id: "p", picks: picks)])
    }

    func testARiskyAnswerThatLapsedMeanwhileSendsNothing() async throws {
        let presses = try presses()
        let ask = AskModel.ask(queue: suggestion("r", lane: "risky"))
        presses.answer(ask, option: 0, from: .queue, byKey: false)
        XCTAssertEqual(presses.held.count, 0)
        try await pass(0.2)
        XCTAssertEqual(desk.sent, [])
        XCTAssertEqual(presses.state(of: ask), .refused(AskRules.answeredAlready))
    }

    private func nextQuestion() throws -> Ask {
        desk.picture = try AskFixtures.snapshot {
            AskFixtures.editAgent(&$0, "cipher-1") { row in
                var next = row["question"] as? [String: Any] ?? [:]
                next["id"] = "q-next"
                row["question"] = next
            }
        }
        return question
    }

    func testAlreadyAnsweredNeverStandsUnderTheNextQuestion() async throws {
        let presses = try presses()
        let ask = question
        presses.answer(ask, option: 0, from: .band, byKey: false)
        _ = try nextQuestion()
        try await pass(0.6)
        XCTAssertEqual(desk.sent, [])
        let next = try nextQuestion()
        presses.prune()
        XCTAssertEqual(presses.state(of: next), .open)
    }

    func testAReplacedQuestionIsSaidBesideTheNewOne() async throws {
        let presses = try presses()
        presses.answer(question, option: 0, from: .band, byKey: false)
        let next = try nextQuestion()
        try await pass(0.6)
        presses.prune()
        XCTAssertEqual(presses.note(for: next), AskPresses.movedOn)
        XCTAssertEqual(presses.state(of: next), .open, "the new question is not answered")
        presses.putAway(next.id)
        XCTAssertNil(presses.note(for: next))
    }

    func testTheNoteGoesWhenTheNewQuestionIsAnsweredOrLeaves() async throws {
        let presses = try presses()
        presses.answer(question, option: 0, from: .band, byKey: false)
        let next = try nextQuestion()
        try await pass(0.6)
        presses.prune()
        presses.answer(next, option: 1, from: .band, byKey: false)
        XCTAssertNil(presses.note(for: next))
        XCTAssertEqual(presses.held.map(\.words), ["You answered: WeatherKit"])

        let other = try self.presses(seconds: 0.1)
        other.answer(question, option: 0, from: .band, byKey: false)
        _ = try nextQuestion()
        try await pass(0.4)
        other.prune()
        desk.picture = try AskFixtures.snapshot {
            AskFixtures.editAgent(&$0, "cipher-1") { $0["question"] = nil }
        }
        other.prune()
        XCTAssertEqual(other.kept(besides: []), [], "no ghost of the old question returns")
    }

    func testAWaitOnTheQuestionBeforeNeverBlocksTheNextOne() async throws {
        let presses = try presses(seconds: 30)
        presses.answer(question, option: 0, from: .band, byKey: false)
        let next = try nextQuestion()
        presses.answer(next, option: 1, from: .band, byKey: false)
        XCTAssertEqual(presses.held.map(\.words), ["You answered: WeatherKit"])
    }

    func testCommandZLeavesAHeldAnswerAloneWhileTyping() throws {
        let presses = try presses(seconds: 30)
        presses.answer(question, option: 0, from: .band, byKey: false)
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let looks = LookPresses()
        let window = DemoWindow(size: NSSize(width: 300, height: 100)) {
            VStack {
                LookUndoChord(asks: presses, looks: looks)
                TextField("words", text: .constant("abc"))
            }
        }
        defer { window.window.close() }
        window.settle(0.3)
        func commandZ() throws {
            let event = try XCTUnwrap(NSEvent.keyEvent(
                with: .keyDown, location: .zero, modifierFlags: .command,
                timestamp: ProcessInfo.processInfo.systemUptime,
                windowNumber: window.window.windowNumber, context: nil,
                characters: "z", charactersIgnoringModifiers: "z",
                isARepeat: false, keyCode: 6))
            _ = window.window.performKeyEquivalent(with: event)
            window.settle(0.1)
        }
        func field(_ view: NSView) -> NSTextField? {
            (view as? NSTextField) ?? view.subviews.lazy.compactMap(field).first
        }
        window.window.makeFirstResponder(try XCTUnwrap(field(window.host)))
        XCTAssertTrue(window.window.firstResponder is NSText)
        try commandZ()
        XCTAssertEqual(presses.held.count, 1)
        window.window.makeFirstResponder(nil)
        try commandZ()
        XCTAssertEqual(presses.held.count, 0)
    }

    func testAChangedOrMissingQuestionSendsNothingAndSaysSo() async throws {
        let presses = try presses()
        let ask = question
        presses.answer(ask, option: 0, from: .band, byKey: false)
        desk.picture = try AskFixtures.snapshot {
            AskFixtures.editAgent(&$0, "cipher-1") { $0["question"] = nil }
        }
        try await pass(0.6)
        XCTAssertEqual(desk.sent, [])
        XCTAssertEqual(presses.state(ask.id), .refused(AskRules.answeredAlready))
        XCTAssertEqual(desk.tracked.first?["outcome"] as? String, "gone")
        XCTAssertFalse(presses.canRetry(ask.id))
        presses.prune()
        XCTAssertEqual(presses.state(ask.id), .refused(AskRules.answeredAlready))
        presses.putAway(ask.id)
        XCTAssertEqual(presses.state(ask.id), .open)
    }

    func testAQueueItemNearItsEndGoesAtOnce() async throws {
        let presses = try presses()
        var queued = ChiefAsk(id: "a1", who: "Vex", question: "Ship it?")
        queued.options = [.init(label: "Yes")]
        queued.expiresAt = desk.now + 4
        desk.picture.mission.chiefAsks = [queued]
        presses.answer(AskModel.ask(queue: queued), option: 0, from: .queue, byKey: false)
        XCTAssertEqual(presses.held.count, 0)
        try await pass(0.1)
        XCTAssertEqual(desk.sent, [.queue(id: "a1", option: 1, text: "")])
    }

    func testADirectAnswerDropsTheHeldOne() async throws {
        let presses = try presses()
        presses.answer(question, option: 0, from: .band, byKey: false)
        presses.drop(session: "cipher-1")
        try await pass(0.6)
        XCTAssertEqual(desk.sent, [])
        XCTAssertEqual(desk.undone, [], "nobody pressed Undo")
    }

    func testFlushSendsEachOnceAndHoldsAQuit() async throws {
        let presses = try presses(seconds: 30)
        let before = LastSends.count
        presses.answer(question, option: 0, from: .band, byKey: false)
        presses.permit(permission, allow: false, from: .band, byKey: false)
        presses.flush()
        XCTAssertEqual(LastSends.count, before + 2)
        presses.flush()
        try await pass(0.2)
        XCTAssertEqual(desk.sent.count, 2)
        XCTAssertEqual(LastSends.count, before)
    }

    func testARefusalIsKeptRetriedAndPutAway() async throws {
        let presses = try presses()
        desk.result = ActionResult(ok: false, detail: "")
        desk.result.refusalCode = "busy"
        let ask = question
        presses.answer(ask, option: 0, from: .band, byKey: false)
        try await pass(0.6)
        XCTAssertEqual(presses.state(ask.id), .refused(AskPresses.noReason))
        XCTAssertTrue(presses.canRetry(ask.id))
        desk.result = ActionResult(ok: false, detail: "The terminal is busy.")
        presses.retry(ask.id)
        XCTAssertEqual(presses.held.count, 1)
        try await pass(0.6)
        XCTAssertEqual(presses.state(ask.id), .refused("The terminal is busy."))
        XCTAssertFalse(presses.canRetry(ask.id), "a lost or unnamed refusal is never resent")
        presses.putAway(ask.id)
        XCTAssertEqual(presses.state(ask.id), .open)
        XCTAssertEqual(desk.sent.count, 2)
    }

    /// Refused before or after its question left, or never sent at all: the
    /// words go to the agent's chat once and the card says so.
    func testTypedWordsOutliveTheirQuestion() async throws {
        let left = try AskFixtures.snapshot {
            AskFixtures.editAgent(&$0, "cipher-1") { $0["questions"] = []; $0["question"] = [:] }
        }
        let presses = try presses(seconds: 0.05)
        let ask = question
        XCTAssertNil(AskModel.current(ask.id, in: left))
        desk.result = ActionResult(ok: false, detail: "Not now.")
        presses.answer(ask, words: "Use the cheap one", from: .goal)
        try await pass(0.3)
        XCTAssertEqual(presses.state(ask.id), .refused("Not now."))
        XCTAssertEqual(desk.returned, [], "the question still stands with its field")
        desk.picture = left
        presses.prune()
        presses.prune()
        XCTAssertEqual(desk.returned, ["cipher-1: Use the cheap one"])
        XCTAssertEqual(presses.state(ask.id), .refused("Not now. " + AskPresses.wordsMoved))
        XCTAssertEqual(presses.kept(besides: []).map(\.id), [ask.id])
        presses.putAway(ask.id)
        XCTAssertEqual(presses.state(ask.id), .open)

        // Gone before it was sent, and the agent with it.
        desk.picture = try AskFixtures.snapshot()
        presses.answer(ask, words: "Second try", from: .goal)
        desk.picture = Snapshot()
        try await pass(0.3)
        XCTAssertEqual(desk.returned.count, 1)
        XCTAssertEqual(presses.state(ask.id), .refused(
            AskRules.answeredAlready + " " + AskPresses.wordsKept("Second try")))
    }

    func testAQuestionWithoutAProofIsNeverHeld() throws {
        let presses = try presses()
        var ask = question
        ask.proof = ""
        presses.answer(ask, option: 0, from: .band, byKey: false)
        XCTAssertEqual(presses.held.count, 0)
    }
}
