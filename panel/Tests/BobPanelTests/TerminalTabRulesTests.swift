import XCTest
@testable import BobPanel

/// The terminal tabs' rules: waiting first, the one close question and its
/// cases, the menu and the names a person gives a tab. Sizes and words are
/// literals here on purpose.
final class TerminalTabRulesTests: XCTestCase {
    private func entry(_ id: String, _ bucket: String, started: Double,
                       reason: String = "") -> TerminalTabs.Entry {
        TerminalTabs.Entry(sessionId: id, project: "magpie", cardTitle: "",
                           nickname: id, bucket: bucket, startedAt: started,
                           waitingReason: reason)
    }

    private func agent(canClose: Bool = false, canStop: Bool = false) -> Agent {
        var agent = Agent.stub(sessionId: "s")
        agent.canClose = canClose
        agent.canStop = canStop
        return agent
    }

    private func card(_ column: String, kind: String = "") -> BoardCard {
        var card = BoardCard()
        card.sessionId = "s"
        card.column = column
        card.kind = kind
        return card
    }

    private func words(_ ask: TerminalCloseRule.Ask) -> TerminalCloseRule.Words? {
        switch ask {
        case .close(let words), .stop(let words): return words
        case .refuse, .now: return nil
        }
    }

    // MARK: order

    func testWaitingComeFirstAndEachGroupKeepsItsOrder() {
        let entries = [entry("a", "running", started: 1), entry("b", "waiting", started: 2),
                       entry("c", "sleeping", started: 3),
                       entry("d", "waiting", started: 4, reason: "failure")]
        XCTAssertEqual(TerminalsScope.ordered(entries).map(\.sessionId), ["b", "d", "a", "c"])
    }

    func testTheShownTerminalSurvivesAReorder() {
        let before = [entry("a", "running", started: 1), entry("b", "sleeping", started: 2)]
        let shown = TerminalsScope.session(selected: nil, in: before)
        XCTAssertEqual(shown, "a")
        let after = [entry("a", "running", started: 1), entry("b", "waiting", started: 2)]
        XCTAssertEqual(TerminalsScope.session(selected: shown, in: after), "a")
        XCTAssertEqual(TerminalsScope.session(selected: "a", in: after), "a")
        XCTAssertEqual(TerminalsScope.session(selected: nil, in: after), "b")
    }

    func testTheNeighbourAfterACloseIsRightThenLeft() {
        XCTAssertEqual(TerminalTabOrder.neighbor(of: "b", old: ["a", "b", "c"], new: ["a", "c"]), "c")
        XCTAssertEqual(TerminalTabOrder.neighbor(of: "c", old: ["a", "b", "c"], new: ["a", "b"]), "b")
        XCTAssertNil(TerminalTabOrder.neighbor(of: "a", old: ["a"], new: []))
    }

    // MARK: the close question

    private func ask(_ agent: Agent, _ card: BoardCard?, permission: Bool = false)
        -> TerminalCloseRule.Ask {
        TerminalCloseRule.ask(agent: agent, card: card, permissionOpen: permission, name: "Vex")
    }

    func testAClosableAgentWithARunningCard() {
        let ask = ask(agent(canClose: true), card("in_progress"))
        XCTAssertEqual(ask, .close(.init(
            title: "Close Vex's terminal?",
            detail: "The session ends. Its card is finished with it, or goes back to Backlog "
                + "if nothing was built. This cannot be undone.",
            verb: "Close terminal")))
    }

    func testAGoalCardStaysInProgress() {
        XCTAssertEqual(words(ask(agent(canClose: true), card("in_progress", kind: "goal")))?.detail,
                       "The session ends. The goal stays in In progress. This cannot be undone.")
    }

    /// A card put back by hand is still its session's: the close finishes it.
    func testAnotherCardAndNone() {
        func said(_ card: BoardCard?) -> String? {
            words(ask(agent(canClose: true), card))?.detail
        }
        XCTAssertEqual(said(card("backlog")),
                       "The session ends. Its card moves to Done with it. This cannot be undone.")
        var planned = card("prep")
        planned.sessionId = ""
        var asking = card("backlog")
        asking.decisionDue = true
        for card in [card("done"), planned, asking] {
            XCTAssertEqual(said(card),
                           "The session ends. Its card stays where it is. This cannot be undone.")
        }
        XCTAssertEqual(said(nil), "The session ends. This cannot be undone.")
    }

    /// One press where no card moves; a question naming the card where one does.
    func testAnEndedSessionIsAskedAboutOnlyWhereItsCardWouldMove() {
        func ask(_ agent: Agent, _ card: BoardCard?) -> TerminalCloseRule.Ask {
            TerminalCloseRule.ask(agent: agent, card: card, permissionOpen: false, name: "Vex",
                                  ended: true)
        }
        var planned = card("prep")
        planned.sessionId = ""
        for card in [nil, card("done"), planned, card("in_progress", kind: "goal")] {
            XCTAssertEqual(ask(agent(canClose: true), card), .now)
        }
        XCTAssertEqual(words(ask(agent(canClose: true), card("in_progress")))?.detail,
                       "The session ends. Its card is finished with it, or goes back to Backlog "
                       + "if nothing was built. This cannot be undone.")
        XCTAssertEqual(words(ask(agent(canClose: true), card("backlog", kind: "goal")))?.detail,
                       "The session ends. Its card moves to Done with it. This cannot be undone.")
        XCTAssertNotNil(words(ask(agent(canStop: true), nil)), "a working one is never closed so")
    }

    /// A session that worked several cards: the open one is what a close moves.
    func testTheOpenCardIsReadBeforeAFinishedOne() {
        var board = Board()
        board.cards = [card("done"), card("in_progress")]
        XCTAssertEqual(TerminalCloseRule.card(for: "s", on: board)?.column, "in_progress")
        board.cards = [card("done")]
        XCTAssertEqual(TerminalCloseRule.card(for: "s", on: board)?.column, "done")
        XCTAssertNil(TerminalCloseRule.card(for: "", on: board))
    }

    /// The agent's page and a window of its own: an ended session whose card
    /// is In progress is asked about, and nothing is sent by that press.
    @MainActor
    func testTheCloserAsksWhereTheCardWouldMove() {
        let client = DaemonClient()
        var snap = Snapshot()
        snap.generatedAt = 1
        snap.agents.waiting = [agent(canClose: true)]
        snap.board.cards = [card("in_progress")]
        client.apply(snap, normalized: "one", via: "test")
        let desk = TerminalTabDesk()
        desk.note("s", ended: true)
        let actions = RowActions()
        let closer = TerminalCloser(session: "s", client: client, desk: desk, actions: actions)
        closer.press(byKey: false)
        XCTAssertEqual(desk.question?.tabId, "s")
        XCTAssertNotNil(closer.question.wrappedValue)
        XCTAssertFalse(actions.isWrappingUp(snap.agents.waiting[0]))
        // Another agent's page never shows it.
        XCTAssertNil(TerminalCloser(session: "t", client: client, desk: desk, actions: actions)
            .question.wrappedValue)
    }

    @MainActor
    func testTheDeskClosesAnEndedOneAtOnce() {
        let desk = TerminalTabDesk()
        var closed: [String] = []
        var facts = TerminalCloseFacts(agent: agent(canClose: true), card: nil,
                                       permissionOpen: false, name: "Vex")
        desk.press("s", byKey: false, facts: facts) { closed.append($0.sessionId) }
        XCTAssertEqual(closed, [])
        XCTAssertNotNil(desk.question)
        desk.note("s", ended: true)
        facts.ended = desk.ended.contains("s")
        desk.press("s", byKey: false, facts: facts) { closed.append($0.sessionId) }
        XCTAssertEqual(closed, ["s"])
        XCTAssertNil(desk.question)
        // Live again: it is asked about again.
        desk.note("s", ended: false)
        XCTAssertFalse(desk.ended.contains("s"))
    }

    func testAWorkingAgentIsOfferedStop() {
        XCTAssertEqual(ask(agent(canStop: true), card("in_progress")), .stop(.init(
            title: "Vex is still working",
            detail: "Stopping ends the session where it is. Its card stays where it is and can "
                + "be started again.",
            verb: "Stop Vex")))
    }

    func testAnOpenPermissionIsSaid() {
        XCTAssertEqual(words(ask(agent(canStop: true), nil, permission: true))?.title,
                       "Vex is waiting for your answer")
    }

    func testNeitherCloseNorStopRefusesInTodaysWords() {
        XCTAssertEqual(ask(agent(), nil), .refuse(
            "Dark Army cannot close this session's terminal \u{2014} it was not started by Dark Army."))
    }

    func testTheSecondReadingChangesWithTheAgent() {
        let first = ask(agent(canClose: true), nil)
        XCTAssertNotEqual(ask(agent(canStop: true), nil), first)
        XCTAssertNotEqual(ask(agent(canStop: true), nil, permission: true),
                          ask(agent(canStop: true), nil))
        XCTAssertEqual(TerminalCloseRule.gone(name: "Vex"),
                       "Vex's session has already ended. Nothing was sent.")
    }

    // MARK: the menu

    func testTheMenuWithAndWithoutACardRenamedOrNot() {
        XCTAssertEqual(TerminalTabMenu.items(hasCard: true, renamed: true).map(\.title),
                       ["Open agent", "Open card", "Rename\u{2026}", "Reset name", "",
                        "Move to a new window", "", "Close terminal\u{2026}"])
        XCTAssertEqual(TerminalTabMenu.items(hasCard: false, renamed: false).map(\.title),
                       ["Open agent", "Rename\u{2026}", "", "Move to a new window", "",
                        "Close terminal\u{2026}"])
    }

    func testTheLeadMenu() {
        XCTAssertEqual(TerminalTabMenu.leadItems(renamed: false, closable: true).map(\.title),
                       ["Rename\u{2026}", "", "Chat", "Terminal", "", "Close terminal\u{2026}"])
        XCTAssertEqual(TerminalTabMenu.leadItems(renamed: true, closable: false).map(\.title),
                       ["Rename\u{2026}", "Reset name", "", "Chat", "Terminal"])
    }

    // MARK: names

    func testNamesAreCleaned() {
        XCTAssertEqual(TerminalTabNames.cleaned("  one\ntwo  "), "one two")
        XCTAssertEqual(TerminalTabNames.cleaned("   "), "")
        XCTAssertEqual(TerminalTabNames.cleaned(String(repeating: "x", count: 41)).count, 40)
    }

    func testAWrongStoredShapeReadsAsEmpty() {
        XCTAssertEqual(TerminalTabNames.decode(["a": "one", "b": 2]), ["a": "one"])
        XCTAssertEqual(TerminalTabNames.decode("nonsense"), [:])
        XCTAssertEqual(TerminalTabNames.decode(nil), [:])
    }

    func testASaveDropsGoneIdsExceptWhileThePictureIsOld() {
        let names = ["a": "one", "gone": "two"]
        XCTAssertEqual(TerminalTabNames.pruned(names, listed: ["a"], pictureLive: true), ["a": "one"])
        XCTAssertEqual(TerminalTabNames.pruned(names, listed: ["a"], pictureLive: false), names)
    }

    func testTheNamesAreKeptBesideEveryOtherKey() throws {
        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let before = PanelPlacement.root
        PanelPlacement.root = folder
        defer { PanelPlacement.root = before; try? FileManager.default.removeItem(at: folder) }
        PanelPlacement.saveMissionTabNames(["main": "chief"])
        PanelPlacement.saveTerminalTabNames(["s1": "Magpie"])
        XCTAssertEqual(PanelPlacement.terminalTabNames(), ["s1": "Magpie"])
        XCTAssertEqual(PanelPlacement.missionTabNames(), ["main": "chief"])
        PanelPlacement.saveTerminalTabNames([:])
        XCTAssertEqual(PanelPlacement.terminalTabNames(), [:])
        XCTAssertEqual(PanelPlacement.missionTabNames(), ["main": "chief"])
    }

    func testTheTabWearsTheNameElseNicknameAndTitle() {
        XCTAssertEqual(TerminalTabWords.label(custom: "Mine", nickname: "Vex", title: "Retry"), "Mine")
        XCTAssertEqual(TerminalTabWords.label(custom: "", nickname: "Vex", title: "Retry"),
                       "Vex \u{00B7} Retry")
        XCTAssertEqual(TerminalTabWords.label(custom: "", nickname: "Vex", title: "Vex"), "Vex")
        XCTAssertEqual(TerminalTabWords.who(custom: "", nickname: "", title: "session"), "session")
    }

    // MARK: overflow

    func testTabsOutOfViewOnTheRightAreCounted() {
        // 196 wide, 3 apart: three fit in 600, the fourth and later do not.
        XCTAssertEqual(TerminalTabOverflow.hidden(count: 5, viewport: 600, offset: 0), [3, 4])
        XCTAssertEqual(TerminalTabOverflow.hidden(count: 5, viewport: 600, offset: 398), [])
        XCTAssertEqual(TerminalTabOverflow.hidden(count: 2, viewport: 600, offset: 0), [])
    }

    func testAFieldLeftAsItWasKeepsNoName() {
        XCTAssertEqual(TerminalTabNames.chosen("Vex", default: "Vex"), "")
        XCTAssertEqual(TerminalTabNames.chosen("  Vex ", default: "Vex"), "")
        let long = String(repeating: "a", count: 60)
        XCTAssertEqual(TerminalTabNames.chosen(String(long.prefix(40)), default: long), "")
        XCTAssertEqual(TerminalTabNames.chosen("Releases", default: "Vex"), "Releases")
        XCTAssertEqual(TerminalTabNames.chosen("", default: "Vex"), "")
    }
}
