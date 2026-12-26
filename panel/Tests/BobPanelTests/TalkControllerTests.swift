import XCTest
@testable import BobPanel

// The success-criterion seam: the whole hold → words → Lead Agents →
// bubble flow through a fake transport, a fake listener and a recording
// `track`, with no microphone, no window and no daemon.

@MainActor
private final class FakeTransport: TalkTransport {
    var calls: [String] = []
    var readings: [TalkMissionReading?] = []
    var openResult = ActionResult(ok: true, detail: "started")
    var inputResult = ActionResult(ok: true, detail: "")
    var baselineNext = 10
    var total = 0
    var pages: [CommChatPage?] = []
    var typed: [(session: String, text: String)] = []
    private var readIndex = 0
    private var pageIndex = 0

    func fetchMission() async -> TalkMissionReading? {
        calls.append("fetchMission")
        guard !readings.isEmpty else { return nil }
        defer { readIndex += 1 }
        return readings[min(readIndex, readings.count - 1)]
    }

    func missionOpen() async -> ActionResult {
        calls.append("missionOpen")
        return openResult
    }

    func fetchChief() async -> TalkMissionReading? { nil }
    func chiefOpen() async -> ActionResult { ActionResult(ok: true, detail: "") }
    func answerQuestion(_ session: String, questionId: String, index: Int) async -> ActionResult {
        ActionResult(ok: true, detail: "")
    }

    func terminalInput(session: String, text: String) async -> ActionResult {
        calls.append("terminalInput")
        typed.append((session, text))
        return inputResult
    }

    func conversationPage(session: String, since: Int, key: String) async -> CommChatPage? {
        calls.append("conversationPage(\(since))")
        if since == 0 { return CommChatPage(json: ["next_seq": baselineNext, "total": total]) }
        guard !pages.isEmpty else { return CommChatPage(json: ["next_seq": baselineNext]) }
        defer { pageIndex += 1 }
        return pages[min(pageIndex, pages.count - 1)]
    }
}

@MainActor
private final class FakeListener: TalkListening {
    var transcript = ""
    var started = 0
    var cancelled = 0
    var capFired: (() -> Void)?
    func start(onText: @escaping (String) -> Void,
               onFailure: @escaping (TalkRefusal) -> Void,
               onCap: @escaping () -> Void) {
        started += 1
        capFired = onCap
        if !transcript.isEmpty { onText(transcript) }
    }
    func finish() async -> String { transcript }
    func cancel() { cancelled += 1 }
}

@MainActor
private final class FakeWindows: TalkWindowsDriving {
    var onDismiss: (() -> Void)?
    var onOpenComm: (() -> Void)?
    var onStart: (() -> Void)?
    var states: [TalkViewState] = []
    var closed = 0
    func update(_ state: TalkViewState, anchor: CGRect?) { states.append(state) }
    func close() { closed += 1 }
}

@MainActor
final class TalkControllerTests: XCTestCase {
    private var transport = FakeTransport()
    private var listener = FakeListener()
    private var windows = FakeWindows()
    private var tracked: [(String, [String: Any])] = []

    private func make(sleep: @escaping (TimeInterval) async -> Void = { _ in }) -> TalkController {
        transport = FakeTransport()
        listener = FakeListener()
        windows = FakeWindows()
        tracked = []
        return TalkController(transport: transport, listener: listener, windows: windows,
                              track: { [unowned self] event, props in tracked.append((event, props)) },
                              sleep: sleep)
    }

    private func reading(_ status: String, bucket: String = "sleeping") -> TalkMissionReading {
        switch status {
        case "off":
            return TalkMissionReading(mission: MissionSection(available: true), rowState: "", rowSeen: false)
        case "starting":
            return TalkMissionReading(mission: MissionSection(available: true, alive: true),
                                      rowState: "", rowSeen: false)
        default:
            return TalkMissionReading(
                mission: MissionSection(available: true, alive: true, sessionId: "mc-1"),
                rowState: bucket, rowSeen: true)
        }
    }

    private func page(_ turns: [[String: Any]]) -> CommChatPage {
        CommChatPage(json: ["next_seq": 20, "turns": turns])
    }

    private func user(_ seq: Int, _ text: String) -> [String: Any] {
        ["seq": seq, "kind": "user", "ts": 0, "text": text]
    }

    private func agent(_ seq: Int, _ text: String) -> [String: Any] {
        ["seq": seq, "kind": "agent", "ts": 0, "text": text]
    }

    private func outcome() -> (String, Bool)? {
        guard let hit = tracked.first(where: { $0.0 == "talk_used" }) else { return nil }
        return (hit.1["outcome"] as? String ?? "", hit.1["opened"] as? Bool ?? false)
    }

    func testReleaseWhileOffOpensOnceSendsAndShowsReply() async {
        let controller = make()
        listener.transcript = "What needs me right now?"
        transport.readings = [reading("off"), reading("starting"), reading("starting"), reading("ready")]
        transport.pages = [page([user(10, "What needs me right now?"),
                                 agent(11, "Two cards are waiting on you: the login fix and the relay plan.")])]

        controller.pressed()
        XCTAssertEqual(controller.state.phase, .listening)
        await controller.release()

        XCTAssertEqual(transport.calls.filter { $0 == "missionOpen" }.count, 1)
        XCTAssertEqual(transport.calls.filter { $0 == "fetchMission" }.count >= 4, true)
        XCTAssertEqual(transport.typed.count, 1)
        XCTAssertEqual(transport.typed.first?.session, "mc-1")
        XCTAssertEqual(transport.typed.first?.text, "What needs me right now?")
        XCTAssertEqual(controller.state.phase, .reply)
        // After the open, the pill left "starting" once the line was typed.
        XCTAssertTrue(windows.states.contains { $0.phase == .waiting })
        XCTAssertTrue(controller.state.bubble?.text.hasPrefix("Two cards are waiting") == true)
        XCTAssertEqual(tracked.filter { $0.0 == "talk_used" }.count, 1)
        XCTAssertEqual(outcome()?.0, "sent")
        XCTAssertEqual(outcome()?.1, true)
        // The words never ride the event.
        XCTAssertFalse(tracked.contains { "\($0.1)".contains("What needs me") })
    }

    func testReleaseWhileReadySendsWithoutOpening() async {
        let controller = make()
        listener.transcript = "status please"
        transport.readings = [reading("ready")]
        transport.pages = [page([user(10, "status please"), agent(11, "All quiet.")])]
        controller.pressed()
        await controller.release()
        XCTAssertFalse(transport.calls.contains("missionOpen"))
        XCTAssertEqual(transport.typed.count, 1)
        XCTAssertEqual(controller.state.phase, .reply)
        XCTAssertEqual(outcome()?.0, "sent")
        XCTAssertEqual(outcome()?.1, false)
    }

    /// A journal longer than one page: the wait starts at its end, not where
    /// the first page stopped, so an old reply is never taken for the new one.
    func testALongJournalIsReadFromItsEnd() async {
        let controller = make()
        listener.transcript = "status please"
        transport.baselineNext = 150
        transport.total = 400
        transport.readings = [reading("ready")]
        transport.pages = [page([user(400, "status please"), agent(401, "All quiet.")])]
        controller.pressed()
        await controller.release()
        XCTAssertTrue(transport.calls.contains("conversationPage(400)"))
        XCTAssertFalse(transport.calls.contains("conversationPage(150)"))
        XCTAssertEqual(controller.state.phase, .reply)
    }

    func testEmptyHoldSendsNothing() async {
        let controller = make()
        listener.transcript = ""
        transport.readings = [reading("ready")]
        controller.pressed()
        await controller.release()
        XCTAssertTrue(transport.calls.isEmpty)
        XCTAssertEqual(controller.state.phase, .empty)
        XCTAssertEqual(outcome()?.0, "empty")
        XCTAssertEqual(outcome()?.1, false)
    }

    func testOpenRefusalIsShownAndCounted() async {
        let controller = make()
        listener.transcript = "open it"
        transport.readings = [reading("off")]
        transport.openResult = ActionResult(ok: false, detail: "Starting sessions from the board is off.")
        controller.pressed()
        await controller.release()
        XCTAssertEqual(transport.calls.filter { $0 == "missionOpen" }.count, 1)
        XCTAssertTrue(transport.typed.isEmpty)
        XCTAssertEqual(controller.state.phase, .refused)
        XCTAssertEqual(controller.state.message, "Starting sessions from the board is off.")
        XCTAssertEqual(outcome()?.0, "refused")
        XCTAssertEqual(outcome()?.1, true)
    }

    func testPromptRefusalIsShownVerbatim() async {
        let controller = make()
        listener.transcript = "hello"
        transport.readings = [reading("ready")]
        let words = "Lead Agents is waiting on a permission prompt; answer it first."
        transport.inputResult = ActionResult(ok: false, detail: words)
        controller.pressed()
        await controller.release()
        XCTAssertEqual(controller.state.phase, .refused)
        XCTAssertEqual(controller.state.message, words)
        XCTAssertEqual(outcome()?.0, "refused")
    }

    func testWaitingBucketShowsAsking() async {
        let controller = make()
        listener.transcript = "delete the old branches"
        transport.readings = [reading("ready"), reading("ready", bucket: "waiting")]
        transport.pages = [page([user(10, "delete the old branches")])]
        controller.pressed()
        await controller.release()
        XCTAssertEqual(controller.state.phase, .asking)
        XCTAssertEqual(controller.state.bubble?.text, TalkRules.askingLine)
        XCTAssertEqual(outcome()?.0, "sent")
    }

    func testStartTimeoutRefusesWithoutASecondOpen() async {
        let controller = make()
        listener.transcript = "wake up"
        transport.readings = [reading("off"), reading("starting")]
        controller.pressed()
        await controller.release()
        XCTAssertEqual(transport.calls.filter { $0 == "missionOpen" }.count, 1)
        XCTAssertEqual(controller.state.phase, .refused)
        XCTAssertEqual(controller.state.message, TalkRules.startTimeoutLine)
        XCTAssertTrue(transport.typed.isEmpty)
    }

    func testReplyTimeoutSaysStillWorking() async {
        let controller = make()
        listener.transcript = "think hard"
        transport.readings = [reading("ready", bucket: "running")]
        transport.pages = [page([user(10, "think hard")])]
        controller.pressed()
        await controller.release()
        XCTAssertEqual(controller.state.phase, .reply)
        XCTAssertEqual(controller.state.bubble?.text, TalkRules.stillWorkingLine)
    }

    func testTheListeningCapRefusesAndSendsNothing() async {
        let controller = make()
        listener.transcript = "a lost key-up keeps this going"
        transport.readings = [reading("off")]
        controller.pressed()
        listener.capFired?()
        XCTAssertEqual(controller.state.phase, .refused)
        XCTAssertEqual(controller.state.message, TalkRules.heldTooLongLine)
        XCTAssertTrue(transport.calls.isEmpty)
        XCTAssertGreaterThan(listener.cancelled, 0)
        XCTAssertEqual(outcome()?.0, "refused")
        XCTAssertEqual(outcome()?.1, false)
        // The key coming up afterwards starts nothing.
        await controller.release()
        XCTAssertTrue(transport.calls.isEmpty)
        XCTAssertEqual(tracked.filter { $0.0 == "talk_used" }.count, 1)
    }

    // MARK: what is offered again

    private func refused(_ controller: TalkController, _ readings: [TalkMissionReading?],
                         open: ActionResult = ActionResult(ok: true, detail: "started"),
                         input: ActionResult = ActionResult(ok: true, detail: "")) async {
        listener.transcript = "ship the fix"
        transport.readings = readings
        transport.openResult = open
        transport.inputResult = input
        controller.pressed()
        await controller.release()
        XCTAssertEqual(controller.state.phase, .refused)
    }

    private let no = ActionResult(ok: false, detail: "Starting sessions from the board is off.")

    func testARefusedOpeningIsOfferedAgain() async {
        let controller = make()
        await refused(controller, [reading("off")], open: no)
        XCTAssertTrue(controller.state.offersStart)
        XCTAssertEqual(controller.state.words, "ship the fix")
    }

    func testAnOpeningThatRanOutOfTimeIsOfferedAgain() async {
        let controller = make()
        await refused(controller, [reading("off"), reading("starting")])
        XCTAssertTrue(controller.state.offersStart)
        XCTAssertEqual(controller.state.words, "ship the fix")
    }

    func testARefusedSendIsNotOfferedAgain() async {
        let controller = make()
        await refused(controller, [reading("ready")], input: no)
        XCTAssertFalse(controller.state.offersStart)
    }

    func testAMacThatCannotStartHimOffersNothing() async {
        let controller = make()
        await refused(controller, [TalkMissionReading(mission: MissionSection(available: false),
                                                      rowState: "", rowSeen: false)])
        XCTAssertFalse(controller.state.offersStart)
    }

    func testAHoldTooLongOrAnUnheardOneOffersNothing() async {
        let controller = make()
        listener.transcript = "too long"
        controller.pressed()
        listener.capFired?()
        XCTAssertEqual(controller.state.phase, .refused)
        XCTAssertFalse(controller.state.offersStart)
        XCTAssertNil(controller.startAgain())
    }

    func testStartHimOpensOnceAndSendsTheSameWordsOnce() async {
        let controller = make()
        await refused(controller, [reading("off")], open: no)
        transport.calls = []
        transport.openResult = ActionResult(ok: true, detail: "started")
        transport.readings = [reading("off"), reading("off"), reading("ready")]
        transport.pages = [page([user(10, "ship the fix"), agent(11, "Done.")])]

        let first = controller.startAgain()
        let second = controller.startAgain()
        XCTAssertNotNil(first)
        XCTAssertNil(second)
        await first?.value

        XCTAssertEqual(transport.calls.filter { $0 == "missionOpen" }.count, 1)
        XCTAssertEqual(transport.typed.map(\.text), ["ship the fix"])
        XCTAssertEqual(controller.state.phase, .reply)
        // Counted as one more hold.
        let used = tracked.filter { $0.0 == "talk_used" }
        XCTAssertEqual(used.map { $0.1["outcome"] as? String }, ["refused", "sent"])
        XCTAssertEqual(used.last?.1["opened"] as? Bool, true)
        XCTAssertNil(controller.startAgain())
    }

    func testASecondRefusalOffersItAgain() async {
        let controller = make()
        await refused(controller, [reading("off")], open: no)
        await controller.startAgain()?.value
        XCTAssertEqual(controller.state.phase, .refused)
        XCTAssertTrue(controller.state.offersStart)
        XCTAssertEqual(controller.state.words, "ship the fix")
        XCTAssertTrue(transport.typed.isEmpty)
    }

    func testANewHoldEndsTheRetry() async {
        let controller = make()
        await refused(controller, [reading("off")], open: no)
        transport.openResult = ActionResult(ok: true, detail: "started")
        transport.readings = [reading("ready")]
        let run = controller.startAgain()
        controller.pressed()
        await run?.value
        XCTAssertEqual(controller.state.phase, .listening)
        XCTAssertTrue(transport.typed.isEmpty)
    }

    func testDismissEndsTheRetry() async {
        let controller = make()
        await refused(controller, [reading("off")], open: no)
        transport.readings = [reading("ready")]
        let run = controller.startAgain()
        controller.closeWindows()
        await run?.value
        XCTAssertEqual(controller.state.phase, .idle)
        XCTAssertTrue(transport.typed.isEmpty)
    }

    func testAPressWhileListeningIsIgnored() {
        let controller = make()
        listener.transcript = "partial"
        controller.pressed()
        controller.pressed()
        controller.pressed()
        XCTAssertEqual(listener.started, 1)
    }

    func testCloseWindowsStopsPolling() async {
        var box: TalkController?
        var callsAtClose = -1
        var sleeps = 0
        let controller = make(sleep: { _ in
            sleeps += 1
            if sleeps == 3 {
                callsAtClose = self.transport.calls.count
                box?.closeWindows()
            }
        })
        box = controller
        listener.transcript = "wake up"
        transport.readings = [reading("off"), reading("starting")]
        controller.pressed()
        await controller.release()
        XCTAssertGreaterThan(callsAtClose, 0)
        XCTAssertEqual(transport.calls.count, callsAtClose)
        XCTAssertEqual(controller.state.phase, .idle)
        XCTAssertGreaterThan(windows.closed, 0)
        XCTAssertGreaterThan(listener.cancelled, 0)
    }
}
