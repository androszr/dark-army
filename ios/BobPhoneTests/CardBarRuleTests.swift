import XCTest
@testable import BobPhone

/// The bar's face over its inputs, and the press that is held with Undo.
final class CardBarRuleTests: XCTestCase {
    func testEveryCombinationOfTheSwitchesHasWords() {
        let kinds = CardStateKind.allCases
        for bits in 0..<(1 << 11) {
            var i = CardBarInputs()
            i.held = bits & 1 != 0
            i.refused = bits & 2 != 0
            i.removing = bits & 4 != 0
            i.onPlanTab = bits & 8 != 0
            i.approvalOpen = bits & 16 != 0
            i.onWorkTab = bits & 32 != 0
            i.canMessage = bits & 64 != 0
            i.parkedAnswer = bits & 128 != 0
            i.checkOutcome = bits & 256 != 0
            i.doneOffered = bits & 512 != 0
            i.deleteOffered = bits & 1024 != 0
            i.kind = kinds[bits % kinds.count]
            let face = CardBarRule.face(i)
            XCTAssertFalse(face.words.isEmpty, "\(bits)")
            XCTAssertLessThanOrEqual(face.filled, 1)
        }
    }

    func testTheEditPageOffersNoVerb() {
        var i = CardBarInputs()
        i.onEditPage = true
        i.nextAction = .start
        XCTAssertEqual(CardBarRule.face(i), .waiting(words: "Editing", takeOut: false))
    }

    func testOnlyRemoveAndTheSkippedPlanAsk() {
        XCTAssertEqual(CardVerbWords.confirm(.remove), .ask)
        XCTAssertEqual(CardVerbWords.confirm(.startUnplanned), .ask)
        XCTAssertEqual(CardVerbWords.confirm(.done, working: nil, sessionLive: true), .ask)
        XCTAssertEqual(CardVerbWords.confirm(.done, working: false, sessionLive: true), .undo)
        for verb in CardVerb.allCases where CardVerbWords.confirm(verb) == .undo {
            XCTAssertFalse(CardVerbWords.held(verb).isEmpty, verb.rawValue)
        }
    }

    // MARK: - the held press

    @MainActor
    private func stub(away: Bool, pass: Bool) -> LookPresses {
        let presses = LookPresses()
        CardPress.presses = presses
        CardPress.isAway = { _ in away }
        CardPress.authorise = { pass }
        return presses
    }

    @MainActor
    private func restore() {
        CardPress.presses = LookPresses.shared
        CardPress.isAway = { $0.knowsItIsAway }
        CardPress.authorise = { await RemoteAuth.shared.authorize() }
    }

    @MainActor
    func testAHeldPressSendsOnlyWhenFlushedAndUndoSendsNothing() async {
        let presses = stub(away: false, pass: false)
        defer { restore() }
        var sent = 0
        let client = PhoneClient()
        await CardPress.hold(.start, card: "c1", title: "Fix it", client: client) { sent += 1 }
        XCTAssertEqual(CardPress.held(card: "c1")?.words, "Starting: Fix it")
        XCTAssertNil(CardPress.held(card: "c2"))
        CardPress.undo(card: "c1")
        presses.flush()
        XCTAssertEqual(sent, 0)
        await CardPress.hold(.merge, card: "c1", title: "", client: client) { sent += 1 }
        XCTAssertEqual(CardPress.held(card: "c1").flatMap(CardPress.verb), .merge)
        presses.flush()
        XCTAssertEqual(sent, 1)
        XCTAssertNil(CardPress.held(card: "c1"))
    }

    @MainActor
    func testADeclinedFaceIDHoldsNothing() async {
        let presses = stub(away: true, pass: false)
        defer { restore() }
        var sent = 0
        let held = await CardPress.hold(.start, card: "c1", title: "", client: PhoneClient()) {
            sent += 1
        }
        XCTAssertFalse(held)
        presses.flush()
        XCTAssertEqual(sent, 0)
    }

    // MARK: - the held answer

    @MainActor
    func testAHeldAnswerIsDroppedWhenTheQuestionChanged() throws {
        let client = PhoneClient()
        func agent(question id: String) throws -> Agent {
            try JSONDecoder().decode(Agent.self, from: Data(
                #"{"session_id":"s1","question":{"id":"\#(id)","text":"Which?","options":["A","B"]}}"#.utf8))
        }
        let held = try agent(question: "q1").question
        client.snapshot.agents.running = [try agent(question: "q2")]
        let moved = AnswerBox.pick(index: 0, question: held, session: "s1", client: client)
        XCTAssertFalse(moved.ok)
        XCTAssertEqual(moved.detail, "This was already answered.")
        // The same question still open reaches the queue, which refuses only
        // because nothing is paired here.
        client.snapshot.agents.running = [try agent(question: "q1")]
        let same = AnswerBox.pick(index: 0, question: held, session: "s1", client: client)
        XCTAssertEqual(same.detail, "no longer paired")
    }

    /// An answer held later on the Dashboard or in Needs you wins, so two
    /// answers to one question never leave.
    @MainActor
    func testAHeldAnswerGivesWayToALaterOne() throws {
        let client = PhoneClient()
        let agent = try JSONDecoder().decode(Agent.self, from: Data(
            #"{"session_id":"s9","question":{"id":"q1","text":"Which?","options":["A","B"]}}"#.utf8))
        client.snapshot.agents.running = [agent]
        VerdictHold.answers.hold(
            requestId: PressID.answer(session: "s9", question: "q1"), behavior: "1") {}
        let dropped = AnswerBox.pick(index: 0, question: agent.question, session: "s9",
                                     client: client)
        XCTAssertTrue(dropped.ok)
        XCTAssertEqual(dropped.detail, "")
        VerdictHold.answers.drop(prefix: PressID.answerPrefix(session: "s9"))
        let sent = AnswerBox.pick(index: 0, question: agent.question, session: "s9",
                                  client: client)
        XCTAssertEqual(sent.detail, "no longer paired")
    }

    // MARK: - what an approval, an answer and a save are tied to

    func testAPlanThatDiffersFromTheReadOffersNoApproval() {
        let text = "# A plan\n\nFirst step.\n"
        XCTAssertTrue(PlanShown.matches(body: "First step.\n", planText: text))
        XCTAssertFalse(PlanShown.matches(body: "An older step.\n", planText: text))
        XCTAssertFalse(PlanShown.matches(body: "", planText: ""))
        XCTAssertEqual(PlanShown.stripTitle("No title\n"), "No title\n")
    }

    func testTypedWordsBelongToOneQuestion() {
        let first = CardAnswerSubject.key(decision: nil, id: "q1", text: "Which?")
        XCTAssertNotEqual(first, CardAnswerSubject.key(decision: nil, id: "q2", text: "Which?"))
        XCTAssertNotEqual(CardAnswerSubject.key(decision: "Keep it?", id: "", text: ""),
                          CardAnswerSubject.key(decision: "Drop it?", id: "", text: ""))
        XCTAssertEqual(CardAnswerSubject.key(decision: nil, id: "", text: ""), "")
    }

    func testAPartNeverChangedHereStartsOnTheMacsWords() {
        let base = ["title": "Old", "summary": "Old words"]
        let mine = ["title": "Mine", "summary": "Old words"]
        XCTAssertEqual(CardSaveDefaults.macPicked(base: base, mine: mine), ["summary"])
    }

    func testAReasonUnderItsOwnHeadingIsReadAndIsNoStep() {
        let check = "## Steps\n1. Look.\n\n## Why not automated\n\nfeel: a person judges it.\n"
        XCTAssertEqual(CardCheckRule.reason(check), "Why not automated: feel: a person judges it.")
        XCTAssertEqual(CardCheckRule.steps("1. Look.\n\n## Why not automated\nfeel.").map(\.text),
                       ["Look."])
    }

    func testACardWaitingToBeMergedOffersNoMerge() {
        var card = BoardCard()
        card.column = "done"
        card.mergeState = "queued"
        card.reviewMergeOffered = true
        let reading = CardStateRule.read(card, facts: CardStateFacts(), now: 0)
        XCTAssertEqual(reading.kind, .merging)
        XCTAssertEqual(reading.headline, "Waiting to be merged")
        var i = CardBarInputs()
        i.kind = reading.kind
        i.headline = reading.headline
        i.column = "done"
        i.nextAction = .reviewMerge
        XCTAssertEqual(CardBarRule.face(i),
                       .waiting(words: "Waiting to be merged", takeOut: false))
    }

    @MainActor
    func testOnlyThisCardsHeldPressIsFlushedOrDropped() async {
        let presses = stub(away: false, pass: false)
        defer { restore() }
        var sent = 0
        await CardPress.hold(.approve, card: "c1", title: "", client: PhoneClient()) { sent += 1 }
        CardPress.flush(card: "c2")
        CardPress.undo(card: "c2")
        XCTAssertEqual(sent, 0)
        CardPress.flush(card: "c1")
        XCTAssertEqual(sent, 1)
        XCTAssertNil(CardPress.held(card: "c1"))
        _ = presses
    }
}
