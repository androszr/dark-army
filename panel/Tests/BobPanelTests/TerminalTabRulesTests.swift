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

    func testAnotherCardAndNone() {
        XCTAssertEqual(words(ask(agent(canClose: true), card("prep")))?.detail,
                       "The session ends. Its card stays where it is. This cannot be undone.")
        XCTAssertEqual(words(ask(agent(canClose: true), nil))?.detail,
                       "The session ends. This cannot be undone.")
    }

    func testAnEndedSessionWithNoCardIsNotAskedAbout() {
        func ask(_ agent: Agent, _ card: BoardCard?) -> TerminalCloseRule.Ask {
            TerminalCloseRule.ask(agent: agent, card: card, permissionOpen: false, name: "Vex",
                                  ended: true)
        }
        XCTAssertEqual(ask(agent(canClose: true), nil), .now)
        XCTAssertNotNil(words(ask(agent(canClose: true), card("in_progress"))),
                        "a card may move with it, so it is asked")
        XCTAssertNotNil(words(ask(agent(canStop: true), nil)), "a working one is never closed so")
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
