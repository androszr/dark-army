import XCTest
@testable import BobPanel

/// The Autopilot page's reads and presses, with an injected send and made-up
/// goals.
@MainActor
final class AutopilotPageTests: XCTestCase {
    private typealias F = AutopilotFixtures
    private var sent: [String] = []

    private func send(_ name: String, ok: Bool = true, _ detail: String = "")
        -> @MainActor () async -> ActionResult {
        { self.sent.append(name); return ActionResult(ok: ok, detail: detail) }
    }

    private func goal(_ column: String) throws -> BoardCard {
        try LibraryFixtures.decode(["id": "g1", "kind": "goal", "column_name": column])
    }

    // MARK: a question

    func testAGoalsQuestionIsAnsweredOnThePageOnceAndLeavesTheCount() async throws {
        let snapshot = try F.snapshot()
        let page = try F.state(try F.page())
        var needs = NeedsYou(items: [F.asking, AskFixtures.check])
        func actions() -> AutopilotActions {
            AutopilotActions(page: page, client: F.client(snapshot), needs: needs.items)
        }
        XCTAssertEqual(actions().groups.first?.group, .needsYou)
        XCTAssertEqual(actions().groups.first?.goals.map(\.id), ["g1"])
        let ask = try XCTUnwrap(AskModel.asks(actions().entries, in: snapshot).first)
        XCTAssertTrue(ask.answerableHere)

        var wires: [AskWire] = []
        var tracked: [String] = []
        let presses = AskPresses(seconds: 0, send: { wire in
            wires.append(wire)
            return ActionResult(ok: true, detail: "")
        }, snapshot: { snapshot }, track: { _, row in
            tracked.append(row["where"] as? String ?? "")
        }, countUndo: { _ in })
        presses.answer(ask, option: 0, from: .goal, byKey: false)
        presses.answer(ask, option: 1, from: .goal, byKey: false)
        await LibraryFixtures.drain()
        XCTAssertEqual(wires, [.option(session: "cipher-1", questionId: "q-forecast", index: 0)])
        XCTAssertEqual(tracked, ["goal"])

        let before = needs.count
        needs = NeedsYou(items: [AskFixtures.check])
        XCTAssertEqual(needs.count, before - 1)
        XCTAssertEqual(actions().entries, [])
        XCTAssertEqual(actions().groups.first?.group, .running)
    }

    /// ⌘↩ leaves a question to its own keys and presses the first need else.
    func testTheFilledButtonIsTheFirstNeedsUnlessThatIsAQuestion() throws {
        let page = try F.state(try F.page(needs: [F.need("conflict", "s2", "A merge conflict")]))
        let client = F.client(try F.snapshot())
        XCTAssertNil(AutopilotActions(page: page, client: client, needs: [F.asking]).mainPress)
        XCTAssertEqual(AutopilotActions(page: page, client: client).mainPress?.id, "fix")
        page.lessonsShown = true
        XCTAssertNil(AutopilotActions(page: page, client: client).mainPress)
    }

    // MARK: reads

    func testTheListAndTheGoalFailEachAlone() throws {
        let page = AutopilotPageState(presses: LibraryFixtures.presses())
        page.apply(list: nil)
        XCTAssertEqual(page.goalsRead.state, .failed(reason: FetchedRule.noAnswer))
        page.retryList()
        XCTAssertEqual(page.goalsRead.state, .loading, "Try again shows loading at once")
        page.apply(list: try F.list())
        page.apply(page: nil, for: "g1")
        XCTAssertEqual(page.goalRead.state, .failed(reason: FetchedRule.noAnswer))
        XCTAssertEqual(page.visibleGoals.count, 4, "the list stays")

        page.apply(page: try F.page(), for: "g1")
        var gone = AutopilotPage(); gone.reason = "The board is busy."
        page.apply(page: gone, for: "g1")
        XCTAssertEqual(page.detail.cards.count, 5, "an earlier copy stays")
        XCTAssertEqual(page.goalRead.reason, "The board is busy.")
        page.apply(list: nil)
        XCTAssertTrue(page.freshness.failed)
        XCTAssertEqual(page.goals.count, 4)
    }

    func testAReplyForAGoalThePersonLeftIsDropped() throws {
        let page = try F.state(try F.page())
        page.choose(goal: "g2")
        XCTAssertEqual(page.goalRead.state, .loading)
        page.apply(page: try F.page(), for: "g1")
        XCTAssertEqual(page.goalRead.state, .loading)
    }

    func testTheChosenGoalStaysChosenWhenTheGroupsChange() throws {
        let page = try F.state(try F.page())
        page.choose(goal: "g2")
        var list = try F.list()
        list.goals[1].state = "finished"
        page.apply(list: list)
        XCTAssertEqual(page.selected, "g2")
        // A goal opened from its card stands until the list has answered.
        let fresh = AutopilotPageState(presses: LibraryFixtures.presses())
        fresh.choose(goal: "g3")
        fresh.setScope(["trailhead-api"])
        XCTAssertEqual(fresh.selected, "g3")
    }

    func testTheArrowsWalkTheDrawnOrderAndEndAtTheLessons() throws {
        let page = try F.state(try F.page())
        let actions = AutopilotActions(page: page, client: F.client(try F.snapshot()), needs: [])
        for expected in ["g2", "g3", "g4"] {
            actions.walk(step: 1)
            XCTAssertEqual(page.selected, expected)
        }
        actions.walk(step: 1)
        XCTAssertTrue(page.lessonsShown)
        actions.walk(step: -1)
        XCTAssertFalse(page.lessonsShown)
        XCTAssertEqual(page.selected, "g4")
        page.search.text = "zebra"
        XCTAssertTrue(actions.groups.isEmpty)
    }

    // MARK: presses

    func testUndoOfAPauseSendsNothing() async throws {
        let page = try F.state(try F.page())
        let card = try goal("in_progress")
        page.hold(.pause, goal: "g1", card: { card }, send: send("pause"))
        XCTAssertEqual(page.presses.current?.id, "card:g1:pause")
        page.presses.undo()
        await LibraryFixtures.drain()
        XCTAssertEqual(sent, [])
        page.hold(.pause, goal: "g1", card: { card }, send: send("pause"))
        page.presses.flush()
        await LibraryFixtures.drain()
        XCTAssertEqual(sent, ["pause"])
        XCTAssertEqual(page.said["card:g1:pause"], AutopilotPageState.paused)
    }

    func testAPausedGoalGoesOnAndOneNeverStartedStarts() throws {
        let page = try F.state(try F.page())
        var snapshot = try F.snapshot()
        snapshot.board.dispatchEnabled = true
        let at = try XCTUnwrap(snapshot.board.cards.firstIndex { $0.id == "g3" })
        snapshot.board.cards[at].tool = "claude"
        let client = F.client(snapshot)
        let actions = AutopilotActions(page: page, client: client)
        XCTAssertNotNil(actions.moveVerb(.pause, goal: "g1"))
        XCTAssertNil(actions.moveVerb(.start, goal: "g1"))
        XCTAssertEqual(actions.moveVerb(.start, goal: "g3")?.title, "Go on")
        XCTAssertNil(actions.startVerb("g3"), "a paused goal's need offers it")
        XCTAssertNil(actions.moveVerb(.pause, goal: "g3"))
        page.goals[2].state = "idle"
        XCTAssertEqual(actions.startVerb("g3")?.title, "Start")
        client.snapshot.board.dispatchEnabled = false
        XCTAssertNil(actions.startVerb("g3"), "only where the board starts a card")
        page.goals[2].state = "lapsed"
        XCTAssertNil(actions.moveVerb(.start, goal: "g3"), "renewed, not started")
    }

    func testAGoalThatEndedOrMovedIsNotSent() async throws {
        let page = try F.state(try F.page())
        for (now, words) in [(nil, AutopilotPageState.finished),
                             (try goal("done"), AutopilotPageState.finished),
                             (try goal("in_progress"), AutopilotPageState.changed)] as [(BoardCard?, String)] {
            page.hold(.start, goal: "g1", card: { now }, send: send("start"))
            page.presses.flush()
            await LibraryFixtures.drain()
            XCTAssertEqual(page.refusals["card:g1:start"], words)
        }
        XCTAssertEqual(sent, [])
    }

    func testFixAsksOnceSaysOpeningAndKeepsARefusal() async throws {
        let page = try F.state(try F.page())
        let id = AutopilotPageState.fixID("g1")
        page.askFix(goal: "g1", project: "trailhead-api", send: send("fix", ok: false, "Not now."))
        XCTAssertEqual(page.ask?.title, "Open an agent in trailhead-api?")
        XCTAssertEqual(sent, [])
        page.ask?.perform()
        XCTAssertTrue(page.busy(id))
        XCTAssertNil(page.said[id], "nothing is said before the answer")
        await LibraryFixtures.drain()
        XCTAssertEqual(page.refusals[id], "Not now.")
        page.apply(page: try F.page(), for: "g1")
        XCTAssertEqual(page.refusals[id], "Not now.", "it stays until the next press")
        page.askFix(goal: "g1", project: "", send: send("fix"))
        page.ask?.perform()
        await LibraryFixtures.drain()
        XCTAssertNil(page.refusals[id])
        XCTAssertEqual(page.said[id], AutopilotPageState.starting)
        XCTAssertEqual(sent, ["fix", "fix"])
    }

    // MARK: the lessons

    private func lessons() throws -> PilotLessonsState {
        let state = PilotLessonsState(presses: LibraryFixtures.presses())
        state.take(try F.lessons())
        return state
    }

    func testAStaleSaveKeepsTheText() async throws {
        let state = try lessons()
        state.draft = "My new lesson"
        let newer = try F.lessons(13, "Somebody else's words")
        state.save({ text, based in
            XCTAssertEqual(text, "My new lesson")
            XCTAssertEqual(based, 12)
            return PilotLessonsResult(ok: false, detail: "The lessons changed since.")
        }, fetch: { newer })
        await LibraryFixtures.drain()
        XCTAssertEqual(state.draft, "My new lesson")
        XCTAssertEqual(state.report?.version, 13)
        XCTAssertEqual(state.refusals[PilotLessonsState.saveID], "The lessons changed since.")
    }

    /// The newer text would become the base of an edit made on the older one.
    func testAReadThatLandsOnAnEditChangesNothing() throws {
        let state = try lessons()
        state.draft = "Half a sentence"
        state.take(try F.lessons(13, "Newer"))
        XCTAssertEqual(state.report?.version, 12)
        XCTAssertEqual(state.draft, "Half a sentence")
    }

    func testRestoreIsHeldAndOffWhileAnEditIsUnsaved() async throws {
        let state = try lessons()
        let old = try XCTUnwrap(state.report?.versions.last)
        let after = try F.lessons(13, old.text)
        let restore = {
            state.restore(old, send: { version, based in
                self.sent.append("\(version) on \(based)")
                return PilotLessonsResult(ok: true)
            }, fetch: { after })
        }
        restore()
        XCTAssertEqual(state.presses.current?.id, "lessons:restore:11")
        state.presses.undo()
        restore()
        state.draft += " more"
        state.presses.flush()
        await LibraryFixtures.drain()
        XCTAssertEqual(state.refusals["lessons:restore:11"], PilotLessonsState.edited)
        restore()
        XCTAssertNil(state.presses.current)
        XCTAssertEqual(sent, [])
        state.draft = try XCTUnwrap(state.report).text
        restore()
        state.presses.flush()
        await LibraryFixtures.drain()
        XCTAssertEqual(sent, ["11 on 12"])
        XCTAssertEqual(state.draft, old.text)
    }

    // MARK: a goal's card

    func testAGoalsCardAnswersItsStepsAndNotItself() throws {
        let snapshot = try F.snapshot()
        XCTAssertEqual(GoalMissionBand.asks(goal: "g1", in: snapshot).map(\.session), ["cipher-1"])
        XCTAssertEqual(GoalMissionBand.asks(goal: "g3", in: snapshot), [])
    }
}
