import XCTest
@testable import BobPanel

@MainActor
final class MicListener: TalkListening {
    var transcript = ""
    var refusal: TalkRefusal?
    var cap: (() -> Void)?
    var cancelled = 0
    func start(onText: @escaping (String) -> Void, onFailure: @escaping (TalkRefusal) -> Void,
               onCap: @escaping () -> Void) {
        cap = onCap
        if let refusal { return onFailure(refusal) }
        if !transcript.isEmpty { onText(transcript) }
    }
    func finish() async -> String { transcript }
    func cancel() { cancelled += 1 }
}

/// The one microphone of every chat (`MessageMicModel`).
@MainActor
final class MessageMicTests: XCTestCase {
    private let listener = MicListener()
    private var draft = "typed"
    private var said: [String] = []
    private var settings = false
    private var sent: [String] = []
    private var outcomes: [String] = []
    private var pickResult = ActionResult(ok: true, detail: "")
    private lazy var mic = MessageMicModel(
        talk: ChiefTalkModel(listener: listener, globalListening: { false }),
        track: { [unowned self] outcome, target in outcomes.append("\(target) \(outcome)") })

    override func tearDown() async throws {
        TalkMic.cancelHold = nil
        TalkMic.chatBusy = false
        try await super.tearDown()
    }

    private func field(_ target: String = "agent", canAsk: Bool = true,
                       questions: [AgentQuestion] = []) -> MicField {
        MicField(who: "Vex", target: target, canAsk: canAsk,
                 draft: { [unowned self] in draft },
                 write: { [unowned self] in draft = $0 },
                 say: { [unowned self] in said.append($0); settings = $1 },
                 decide: { ChiefTalkDecision.after(words: $0, canAsk: canAsk, questions: questions) },
                 pick: { [unowned self] _ in pickResult },
                 submit: { [unowned self] in sent.append(draft); draft = "" })
    }

    private func question() -> AgentQuestion {
        var q = AgentQuestion()
        q.id = "q1"
        q.text = "Next?"
        q.options = ["Go ahead", "Stand by"]
        return q
    }

    func testLettingGoSendsInEveryChat() async {
        listener.transcript = "and the tests"
        for target in ["chief", "lead", "agent"] {
            draft = "typed"
            mic.down(field(target))
            XCTAssertTrue(mic.listening)
            XCTAssertEqual(draft, "typed and the tests")
            await mic.up()?.value
        }
        XCTAssertEqual(sent, Array(repeating: "typed and the tests", count: 3))
        XCTAssertEqual(outcomes, ["chief sent", "lead sent", "agent sent"])
    }

    func testDraggingAwayCancels() async {
        listener.transcript = "never mind"
        mic.down(field())
        mic.drag(79)
        XCTAssertFalse(mic.away)
        mic.drag(81)
        XCTAssertEqual(mic.line, "Let go to cancel")
        XCTAssertNil(mic.up())
        XCTAssertEqual(draft, "typed")
        // Back over the button it sends again.
        mic.down(field())
        mic.drag(120)
        mic.drag(10)
        await mic.up()?.value
        XCTAssertEqual(sent, ["typed never mind"])
        XCTAssertEqual(outcomes, ["agent cancelled", "agent sent"])
    }

    func testEscapeLeavingAndTheTimeLimitPutTheWordsBack() {
        listener.transcript = "half a"
        mic.down(field())
        TalkMic.cancelHold?()
        XCTAssertFalse(mic.listening)
        XCTAssertEqual(draft, "typed")
        XCTAssertNil(TalkMic.cancelHold)
        mic.down(field())
        listener.cap?()
        XCTAssertEqual(draft, "typed")
        XCTAssertEqual(said, [TalkRules.heldTooLongLine])
        XCTAssertFalse(TalkMic.chatBusy)
        XCTAssertTrue(sent.isEmpty)
    }

    func testEachRefusalSaysWhy() {
        for refusal in [TalkRefusal.consent, .noRecognizer, .notOnDevice, .audio] {
            listener.refusal = refusal
            mic.down(field())
            XCTAssertFalse(mic.listening)
            XCTAssertEqual(said.last, refusal == .consent ? MessageMicModel.offLine : refusal.message)
            XCTAssertEqual(settings, refusal == .consent, "settings open for the microphone alone")
            XCTAssertEqual(draft, "typed")
        }
    }

    func testNothingHeardKeepsWhatWasTyped() async {
        mic.down(field())
        await mic.up()?.value
        XCTAssertEqual(draft, "typed")
        XCTAssertEqual(said, [TalkRules.emptyLine])
    }

    func testARefusedPickKeepsTheSpokenWordsAndTheReason() async {
        listener.transcript = "go ahead"
        pickResult = ActionResult(ok: false, detail: "That question is closed.")
        mic.down(field(questions: [question()]))
        await mic.up()?.value
        XCTAssertEqual(draft, "typed go ahead")
        XCTAssertEqual(said, ["That question is closed."])
        XCTAssertEqual(outcomes, ["agent refused"])
        pickResult = ActionResult(ok: true, detail: "")
        draft = "typed"
        mic.down(field(questions: [question()]))
        await mic.up()?.value
        XCTAssertEqual(draft, "typed", "a pick is not a message")
        XCTAssertTrue(sent.isEmpty)
    }

    func testWhatCannotBeSentStaysAndNamesTheAgent() async {
        listener.transcript = "hello"
        mic.down(field(canAsk: false))
        await mic.up()?.value
        XCTAssertEqual(draft, "typed hello")
        XCTAssertEqual(said, [ChiefTalkDecision.notReadyLine("Vex")])
    }

    func testTheKeyboardStartsAndSends() async {
        listener.transcript = "from the keyboard"
        mic.press(field())
        XCTAssertTrue(mic.listening)
        mic.press(field())
        XCTAssertFalse(mic.listening)
        XCTAssertTrue(PumpWait.until { !self.sent.isEmpty })
    }
}
