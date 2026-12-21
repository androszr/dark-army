import XCTest
@testable import BobPanel

// The Chief Agent's replies read aloud (21 Dec 2026): the talk key's bubble
// and the chat mic's model over a fake transport, listener, windows and
// speaker. Every call is recorded in order, so "the voice stops before the
// microphone starts" is a fact about the log.

@MainActor
private final class Log {
    var events: [String] = []
}

@MainActor
private final class FakeSpeaker: ReplySpeaking {
    var enabled = false
    var speaking = false
    var surface = ""
    var spoken: [(script: CommChat.SpeechScript, surface: String)] = []
    var stops: [SpokenEnd] = []
    var unspoken: [SpokenEnd] = []
    private var onEnd: ((SpokenEnd) -> Void)?
    let log: Log
    init(log: Log) { self.log = log }

    func speak(_ script: CommChat.SpeechScript, surface: String, onEnd: @escaping (SpokenEnd) -> Void) {
        log.events.append("speak")
        spoken.append((script, surface))
        self.surface = surface
        self.onEnd = onEnd
        speaking = true
    }
    func stop(_ why: SpokenEnd) {
        log.events.append("stop:\(why.rawValue)")
        stops.append(why)
        guard speaking else { return }
        speaking = false
        let end = onEnd
        onEnd = nil
        end?(why)
    }
    func noteUnspoken(_ why: SpokenEnd, surface: String) { unspoken.append(why) }
    /// The utterance ran to its end by itself.
    func finishByItself() {
        speaking = false
        let end = onEnd
        onEnd = nil
        end?(.finished)
    }
}

@MainActor
private final class Transport: TalkTransport {
    var chiefReadings: [TalkMissionReading?] = []
    var pages: [CommChatPage?] = []
    private var readIndex = 0
    private var pageIndex = 0
    func fetchMission() async -> TalkMissionReading? { nil }
    func missionOpen() async -> ActionResult { ActionResult(ok: true, detail: "") }
    func fetchChief() async -> TalkMissionReading? {
        guard !chiefReadings.isEmpty else { return nil }
        defer { readIndex += 1 }
        return chiefReadings[min(readIndex, chiefReadings.count - 1)]
    }
    func chiefOpen() async -> ActionResult { ActionResult(ok: true, detail: "tab") }
    func answerQuestion(_ session: String, questionId: String, index: Int) async -> ActionResult {
        ActionResult(ok: true, detail: "")
    }
    func terminalInput(session: String, text: String) async -> ActionResult {
        ActionResult(ok: true, detail: "")
    }
    func conversationPage(session: String, since: Int, key: String) async -> CommChatPage? {
        if since == 0 { return CommChatPage(json: ["next_seq": 10]) }
        guard !pages.isEmpty else { return CommChatPage(json: ["next_seq": 10]) }
        defer { pageIndex += 1 }
        return pages[min(pageIndex, pages.count - 1)]
    }
}

@MainActor
private final class Listener: TalkListening {
    var transcript = ""
    let log: Log
    init(log: Log) { self.log = log }
    func start(onText: @escaping (String) -> Void, onFailure: @escaping (TalkRefusal) -> Void,
               onCap: @escaping () -> Void) {
        log.events.append("listen")
        if !transcript.isEmpty { onText(transcript) }
    }
    func finish() async -> String { transcript }
    func cancel() {}
}

@MainActor
private final class Windows: TalkWindowsDriving {
    var onDismiss: (() -> Void)?
    var onOpenComm: (() -> Void)?
    var states: [TalkViewState] = []
    func update(_ state: TalkViewState, anchor: CGRect?) { states.append(state) }
    func close() {}
}

@MainActor
final class SpokenRepliesTests: XCTestCase {
    private var log = Log()
    private var transport = Transport()
    private var listener: Listener!
    private var speaker: FakeSpeaker!

    private func make(chief: Bool = true, speak: Bool = true) -> TalkController {
        log = Log()
        transport = Transport()
        listener = Listener(log: log)
        speaker = FakeSpeaker(log: log)
        let controller = TalkController(transport: transport, listener: listener,
                                        windows: Windows(), track: { _, _ in },
                                        sleep: { _ in }, speaker: speaker)
        var settings = DaemonClient.Settings()
        settings.talkToChief = chief
        settings.speakReplies = speak
        controller.apply(settings: settings, anchor: nil)
        return controller
    }

    private func reading(rowState: String = "waiting", questions: [AgentQuestion] = []) -> TalkMissionReading {
        TalkMissionReading(mission: MissionSection(available: true, alive: true, sessionId: "lead-1"),
                           rowState: rowState, rowSeen: true, chiefSession: "chief-1",
                           chiefStatus: "ready", questions: questions)
    }

    private func question() -> AgentQuestion {
        var q = AgentQuestion()
        q.id = "q1"
        q.text = "Which way?"
        q.options = ["Left", "Right"]
        return q
    }

    private func answered(_ text: String) -> CommChatPage {
        CommChatPage(json: ["next_seq": 20, "turns": [
            ["seq": 10, "kind": "user", "ts": 0, "text": "what is going on"],
            ["seq": 11, "kind": "agent", "ts": 0, "text": text]]])
    }

    func testAReadyReplyIsSpokenOnceOnTheBubble() async {
        let controller = make()
        listener.transcript = "what is going on"
        transport.chiefReadings = [reading()]
        transport.pages = [answered("Two cards wait. See `plan.md`.")]
        controller.pressed()
        await controller.release()
        XCTAssertEqual(speaker.spoken.count, 1)
        XCTAssertEqual(speaker.spoken.first?.surface, "bubble")
        XCTAssertEqual(speaker.spoken.first?.script.text, "Two cards wait. See.")
        XCTAssertTrue(controller.state.speaking)
        speaker.finishByItself()
        XCTAssertFalse(controller.state.speaking)
    }

    func testTheSwitchOffSpeaksNothing() async {
        let controller = make(speak: false)
        listener.transcript = "what is going on"
        transport.chiefReadings = [reading()]
        transport.pages = [answered("Two cards wait.")]
        controller.pressed()
        await controller.release()
        XCTAssertTrue(speaker.spoken.isEmpty)
        XCTAssertFalse(controller.state.speaking)
    }

    func testTheLeadTargetSpeaksNothing() async {
        let controller = make(chief: false)
        listener.transcript = "status"
        controller.pressed()
        await controller.release()
        XCTAssertTrue(speaker.spoken.isEmpty)
    }

    func testAnAskingBubbleReadsHisQuestionAndOptions() async {
        let controller = make()
        listener.transcript = "what is going on"
        transport.chiefReadings = [reading(), reading(questions: [question()])]
        transport.pages = [CommChatPage(json: ["next_seq": 20, "turns": [
            ["seq": 10, "kind": "user", "ts": 0, "text": "what is going on"]]])]
        controller.pressed()
        await controller.release()
        XCTAssertEqual(controller.state.phase, .asking)
        XCTAssertEqual(speaker.spoken.count, 1)
        let text = speaker.spoken.first?.script.text ?? ""
        XCTAssertTrue(text.contains("He asks:"), text)
        XCTAssertTrue(text.contains("Option one: Left"), text)
    }

    func testATimeoutNeverSpeaks() async {
        let controller = make()
        listener.transcript = "what is going on"
        transport.chiefReadings = [reading(rowState: "running")]
        transport.pages = [CommChatPage(json: ["next_seq": 20, "turns": [
            ["seq": 10, "kind": "user", "ts": 0, "text": "what is going on"]]])]
        controller.pressed()
        await controller.release()
        XCTAssertTrue(speaker.spoken.isEmpty)
    }

    func testPressingTheKeyWhileSpeakingStopsTheVoiceBeforeListening() async {
        let controller = make()
        listener.transcript = "what is going on"
        transport.chiefReadings = [reading()]
        transport.pages = [answered("All clear.")]
        controller.pressed()
        await controller.release()
        log.events = []
        controller.pressed()
        XCTAssertEqual(log.events, ["stop:barged", "listen"])
        XCTAssertFalse(controller.state.speaking)
    }

    func testDismissingTheBubbleStopsTheVoice() async {
        let controller = make()
        listener.transcript = "what is going on"
        transport.chiefReadings = [reading()]
        transport.pages = [answered("All clear.")]
        controller.pressed()
        await controller.release()
        controller.dismiss()
        XCTAssertEqual(speaker.stops.last, .dismissed)
    }

    func testTheChatMicStopsTheVoiceBeforeListening() {
        log = Log()
        let fakeListener = Listener(log: log)
        let fakeSpeaker = FakeSpeaker(log: log)
        let model = ChiefTalkModel(listener: fakeListener, globalListening: { false }, speaker: fakeSpeaker)
        XCTAssertNil(model.begin(onWords: { _ in }))
        XCTAssertEqual(log.events, ["stop:barged", "listen"])
        model.cancel()
    }
}
