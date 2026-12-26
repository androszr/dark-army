import XCTest
@testable import BobPanel

// The Chief Agent as the talk target (21 Dec 2026): the global hold over a
// fake transport and listener, and the chat mic's model over a fake listener.

@MainActor
private final class ChiefTransport: TalkTransport {
    var calls: [String] = []
    var chiefReadings: [TalkMissionReading?] = []
    var typed: [(session: String, text: String)] = []
    var answers: [(session: String, id: String, index: Int)] = []
    var ownWords: [(session: String, id: String, text: String)] = []
    var pages: [CommChatPage?] = []
    private var readIndex = 0
    private var pageIndex = 0

    func fetchMission() async -> TalkMissionReading? { calls.append("fetchMission"); return nil }
    func missionOpen() async -> ActionResult { calls.append("missionOpen"); return ActionResult(ok: true, detail: "") }
    func fetchChief() async -> TalkMissionReading? {
        calls.append("fetchChief")
        guard !chiefReadings.isEmpty else { return nil }
        defer { readIndex += 1 }
        return chiefReadings[min(readIndex, chiefReadings.count - 1)]
    }
    func chiefOpen() async -> ActionResult { calls.append("chiefOpen"); return ActionResult(ok: true, detail: "tab") }
    func answerQuestion(_ session: String, questionId: String, index: Int) async -> ActionResult {
        calls.append("answerQuestion")
        answers.append((session, questionId, index))
        return ActionResult(ok: true, detail: "")
    }
    func answerQuestionInOwnWords(_ session: String, questionId: String, text: String) async -> ActionResult {
        calls.append("answerQuestionInOwnWords")
        ownWords.append((session, questionId, text))
        return ActionResult(ok: true, detail: "")
    }
    func terminalInput(session: String, text: String) async -> ActionResult {
        calls.append("terminalInput")
        typed.append((session, text))
        return ActionResult(ok: true, detail: "")
    }
    func conversationPage(session: String, since: Int, key: String) async -> CommChatPage? {
        if since == 0 { return CommChatPage(json: ["next_seq": 10]) }
        guard !pages.isEmpty else { return CommChatPage(json: ["next_seq": 10]) }
        defer { pageIndex += 1 }
        return pages[min(pageIndex, pages.count - 1)]
    }
}

@MainActor
private final class ChiefListener: TalkListening {
    var transcript = ""
    var started = 0
    func start(onText: @escaping (String) -> Void, onFailure: @escaping (TalkRefusal) -> Void,
               onCap: @escaping () -> Void) {
        started += 1
        if !transcript.isEmpty { onText(transcript) }
    }
    func finish() async -> String { transcript }
    func cancel() {}
}

@MainActor
private final class ChiefWindows: TalkWindowsDriving {
    var onDismiss: (() -> Void)?
    var onOpenComm: (() -> Void)?
    var onStart: (() -> Void)?
    var states: [TalkViewState] = []
    func update(_ state: TalkViewState, anchor: CGRect?) { states.append(state) }
    func close() {}
}

@MainActor
final class ChiefTalkTests: XCTestCase {
    private var transport = ChiefTransport()
    private var listener = ChiefListener()
    private var tracked: [(String, [String: Any])] = []

    private func make(chief: Bool = true) -> TalkController {
        transport = ChiefTransport()
        listener = ChiefListener()
        tracked = []
        let controller = TalkController(transport: transport, listener: listener,
                                        windows: ChiefWindows(),
                                        track: { [unowned self] e, p in tracked.append((e, p)) },
                                        sleep: { _ in })
        var settings = DaemonClient.Settings()
        settings.talkToChief = chief
        controller.apply(settings: settings, anchor: nil)
        return controller
    }

    private func reading(ready: Bool, questions: [AgentQuestion] = []) -> TalkMissionReading {
        TalkMissionReading(mission: MissionSection(available: true, alive: true, sessionId: "lead-1"),
                           rowState: "waiting", rowSeen: ready,
                           chiefSession: ready ? "chief-1" : "",
                           chiefStatus: ready ? "ready" : "off", questions: questions)
    }

    private func question(_ options: [String], multi: Bool = false) -> AgentQuestion {
        var q = AgentQuestion()
        q.id = "q1"
        q.text = "Next?"
        q.options = options
        q.multiSelect = multi
        return q
    }

    private func page(_ turns: [[String: Any]]) -> CommChatPage {
        CommChatPage(json: ["next_seq": 20, "turns": turns])
    }

    func testHeldLineToAReadyChiefIsOneTerminalInput() async {
        let controller = make()
        listener.transcript = "what is going on"
        transport.chiefReadings = [reading(ready: true)]
        transport.pages = [page([["seq": 10, "kind": "user", "ts": 0, "text": "what is going on"],
                                 ["seq": 11, "kind": "agent", "ts": 0, "text": "Two cards wait."]])]
        controller.pressed()
        await controller.release()
        XCTAssertEqual(transport.typed.count, 1)
        XCTAssertEqual(transport.typed.first?.session, "chief-1")
        XCTAssertTrue(transport.answers.isEmpty)
        XCTAssertFalse(transport.calls.contains("fetchMission"))
        XCTAssertEqual(controller.state.phase, .reply)
        XCTAssertEqual(tracked.first { $0.0 == "talk_used" }?.1["target"] as? String, "chief")
    }

    func testAClosedChiefIsOpenedOnceThenTheLineIsSent() async {
        let controller = make()
        listener.transcript = "status"
        transport.chiefReadings = [reading(ready: false), reading(ready: true)]
        transport.pages = [page([["seq": 10, "kind": "user", "ts": 0, "text": "status"],
                                 ["seq": 11, "kind": "agent", "ts": 0, "text": "Fine."]])]
        controller.pressed()
        await controller.release()
        XCTAssertEqual(transport.calls.filter { $0 == "chiefOpen" }.count, 1)
        XCTAssertEqual(transport.typed.count, 1)
        XCTAssertFalse(transport.calls.contains("missionOpen"))
    }

    func testAMatchingLineOnAnOpenQuestionPicksTheOptionAndTypesNothing() async {
        let controller = make()
        listener.transcript = "stand by"
        transport.chiefReadings = [reading(ready: true,
                                           questions: [question(["Go ahead", "Stand by for now"])])]
        controller.pressed()
        await controller.release()
        XCTAssertEqual(transport.answers.count, 1)
        XCTAssertEqual(transport.answers.first?.index, 1)
        XCTAssertEqual(transport.answers.first?.id, "q1")
        XCTAssertTrue(transport.typed.isEmpty)
        XCTAssertEqual(tracked.first { $0.0 == "talk_used" }?.1["outcome"] as? String, "picked")
    }

    func testAnUnmatchedLineOnAnOpenQuestionAnswersInOwnWordsAndTypesNothing() async {
        let controller = make()
        listener.transcript = "something else entirely"
        transport.chiefReadings = [reading(ready: true, questions: [question(["Go ahead", "Stand by"])])]
        controller.pressed()
        await controller.release()
        XCTAssertEqual(transport.ownWords.count, 1)
        XCTAssertEqual(transport.ownWords.first?.text, "something else entirely")
        XCTAssertEqual(transport.ownWords.first?.id, "q1")
        XCTAssertTrue(transport.typed.isEmpty)
        XCTAssertTrue(transport.answers.isEmpty)
        XCTAssertEqual(tracked.first { $0.0 == "talk_used" }?.1["outcome"] as? String, "other")
    }

    func testAnUnpickableAskIsRefusedAndNothingIsWritten() async {
        let controller = make()
        listener.transcript = "something else entirely"
        transport.chiefReadings = [reading(ready: true, questions: [question(["Go ahead", "Stand by"], multi: true)])]
        controller.pressed()
        await controller.release()
        XCTAssertTrue(transport.typed.isEmpty)
        XCTAssertTrue(transport.answers.isEmpty)
        XCTAssertTrue(transport.ownWords.isEmpty)
        XCTAssertEqual(controller.state.phase, .refused)
        XCTAssertEqual(controller.state.message, TalkRules.askingLine(.chief))
    }

    func testTheLeadTargetStillReadsLeadAgents() async {
        let controller = make(chief: false)
        listener.transcript = "status"
        controller.pressed()
        await controller.release()
        XCTAssertTrue(transport.calls.contains("fetchMission"))
        XCTAssertFalse(transport.calls.contains("fetchChief"))
    }

    func testTheDecisionNeverTypesWhileAQuestionIsOpen() {
        let open = [question(["One", "Two"])]
        XCTAssertEqual(ChiefTalkDecision.after(words: "two", canAsk: true, questions: open), .pick(1))
        XCTAssertEqual(ChiefTalkDecision.after(words: "banana", canAsk: true, questions: open), .other)
        XCTAssertEqual(ChiefTalkDecision.after(words: "banana", canAsk: true, questions: [question([])]), .keep)
        XCTAssertEqual(ChiefTalkDecision.after(words: "hello", canAsk: true, questions: []), .send)
        XCTAssertEqual(ChiefTalkDecision.after(words: "hello", canAsk: false, questions: []), .keep)
        XCTAssertEqual(ChiefTalkDecision.after(words: "  ", canAsk: true, questions: []), .empty)
        XCTAssertEqual(ChiefTalkDecision.after(words: "one", canAsk: true,
                                               questions: [question(["One", "Two"], multi: true)]), .keep)
    }

    func testOwnWordsQuestionIsOnlyAOnePickOneAskWithOptions() {
        XCTAssertNotNil(ChiefTalkPick.ownWordsQuestion([question(["One", "Two"])]))
        XCTAssertNil(ChiefTalkPick.ownWordsQuestion([question(["One", "Two"], multi: true)]))
        XCTAssertNil(ChiefTalkPick.ownWordsQuestion([question(["One"]), question(["Two"])]))
        XCTAssertNil(ChiefTalkPick.ownWordsQuestion([]))
    }

    func testTheChatMicRefusesWhileTheGlobalHoldListens() {
        let model = ChiefTalkModel(listener: ChiefListener(), globalListening: { true })
        XCTAssertNotNil(model.begin(onWords: { _ in }))
        XCTAssertFalse(model.listening)
        XCTAssertFalse(TalkMic.chatBusy)
    }

    func testTheChatMicReturnsTheWordsAndClearsTheMic() async {
        let fake = ChiefListener()
        fake.transcript = "hello chief"
        var live = ""
        let model = ChiefTalkModel(listener: fake, globalListening: { false })
        XCTAssertNil(model.begin(onWords: { live = $0 }))
        XCTAssertTrue(TalkMic.chatBusy)
        XCTAssertEqual(live, "hello chief")
        let heard = await model.finish()
        XCTAssertEqual(heard, "hello chief")
        XCTAssertFalse(TalkMic.chatBusy)
    }

    func testSpokenPickRules() {
        let options = ["Go ahead", "Stand by for now", "Cancel it"]
        XCTAssertEqual(CommChat.spokenPick(words: "Go ahead!", options: options), 0)
        XCTAssertEqual(CommChat.spokenPick(words: "please cancel it", options: options), 2)
        XCTAssertEqual(CommChat.spokenPick(words: "option 2", options: options), 1)
        XCTAssertEqual(CommChat.spokenPick(words: "third", options: options), 2)
        XCTAssertNil(CommChat.spokenPick(words: "9", options: options))
        XCTAssertNil(CommChat.spokenPick(words: "now", options: options))
        XCTAssertEqual(CommChat.spokenPick(words: "stand by", options: options), 1)
        XCTAssertNil(CommChat.spokenPick(words: "go ahead and cancel it", options: options))
        XCTAssertNil(CommChat.spokenPick(words: "don't cancel it", options: options))
        XCTAssertNil(CommChat.spokenPick(words: "I didn't say cancel it", options: options))
        XCTAssertNil(CommChat.spokenPick(words: "it doesn't matter, stand by", options: options))
        XCTAssertNil(CommChat.spokenPick(words: "I don't want to stand by", options: options))
    }

    func testTheSpokenWordsAreAppendedToTheTypedDraft() {
        XCTAssertEqual(ChiefTalkButton.joined("fix the", "login bug"), "fix the login bug")
        XCTAssertEqual(ChiefTalkButton.joined("", " hello "), "hello")
        XCTAssertEqual(ChiefTalkButton.joined("typed", ""), "typed")
    }

    func testDockRules() {
        XCTAssertTrue(CommChat.askDockShows(hasAsk: true, clearedAt: nil, now: 100))
        XCTAssertTrue(CommChat.askDockShows(hasAsk: false, clearedAt: 100, now: 101))
        XCTAssertFalse(CommChat.askDockShows(hasAsk: false, clearedAt: 100, now: 102))
        XCTAssertFalse(CommChat.askDockShows(hasAsk: false, clearedAt: nil, now: 100))
        XCTAssertEqual(CommChat.askDockHeight(measured: 80, held: 120, cap: 200), 120)
        XCTAssertEqual(CommChat.askDockHeight(measured: 400, held: 120, cap: 200), 200)
    }

    func testTargetWords() {
        XCTAssertEqual(TalkRules.heading(.lead), "Lead Agents")
        XCTAssertEqual(TalkRules.heading(.chief), "Chief Agent")
        XCTAssertEqual(TalkRules.openLabel(.chief), "Open the chat")
        XCTAssertEqual(TalkRules.openLabel(.lead), TalkRules.openComm)
        XCTAssertEqual(TalkRules.askingLine(.lead), TalkRules.askingLine)
    }
}
