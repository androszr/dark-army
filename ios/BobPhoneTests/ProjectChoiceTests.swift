import XCTest
@testable import BobPhone

/// The phone's one project choice and the Comm tab's two views: the pure
/// rules `host/tests/test_phone_board_project_filter.py` and
/// `host/tests/test_comm_rules.py` also run under `swiftc`.
final class ProjectChoiceTests: XCTestCase {
    func testAPressIsChooseUnlessTheChosenOneIsPressedAgain() {
        XCTAssertEqual(ProjectChipFacts.press("", active: "jar"), .choose(""))
        XCTAssertEqual(ProjectChipFacts.press("fit-app", active: "jar"), .choose("fit-app"))
        XCTAssertEqual(ProjectChipFacts.press("jar", active: "jar"), .open("jar"))
    }

    func testResolveKeepsOfflineAndForgetsAGoneName() {
        typealias Rules = PhoneProjectChoice.Rules
        XCTAssertEqual(Rules.resolve(selected: "gone", names: [], heard: false), "gone")
        XCTAssertEqual(Rules.resolve(selected: "gone", names: ["a"], heard: true), "")
        XCTAssertEqual(Rules.resolve(selected: "a", names: ["a"], heard: true), "a")
        XCTAssertEqual(Rules.resolve(selected: "", names: ["a"], heard: true), "")
    }

    func testAPressedShowOrHideSettlesWhenTheBoardAgrees() {
        typealias Rules = PhoneProjectChoice.Rules
        XCTAssertFalse(Rules.settled(wantShown: true, listed: false))
        XCTAssertTrue(Rules.settled(wantShown: true, listed: true))
        XCTAssertFalse(Rules.settled(wantShown: false, listed: true))
        XCTAssertTrue(Rules.settled(wantShown: false, listed: false))
    }

    func testTheTerminalShowsOnlyWhileMissionControlCanBeAsked() {
        XCTAssertEqual(CommTabRules.view(status: "ready", chosen: nil), .terminal)
        XCTAssertEqual(CommTabRules.view(status: "thinking", chosen: nil), .terminal)
        XCTAssertEqual(CommTabRules.view(status: "ready", chosen: .column), .column)
        XCTAssertEqual(CommTabRules.view(status: "ready", chosen: .terminal), .terminal)
        for status in ["off", "ended", "starting", "older Mac"] {
            XCTAssertEqual(CommTabRules.view(status: status, chosen: nil), .column, status)
            XCTAssertEqual(CommTabRules.view(status: status, chosen: .terminal), .column, status)
        }
    }

    func testThePhoneAsksForTheTerminalOnlyWhileTheTabShowsIt() {
        XCTAssertTrue(CommTabRules.watches(status: "ready", view: .terminal, selected: true))
        XCTAssertFalse(CommTabRules.watches(status: "ready", view: .terminal, selected: false))
        XCTAssertFalse(CommTabRules.watches(status: "ready", view: .column, selected: true))
        XCTAssertFalse(CommTabRules.watches(status: "off", view: .terminal, selected: true))
    }

    func testALatePanePauseNeverWipesTheSinkAnotherPaneInstalled() {
        var sink = TerminalSinkOwnership()
        let a = UUID(), b = UUID()
        sink.claim(a)
        sink.claim(b)
        XCTAssertFalse(sink.release(a), "A paused late: B's sink survives")
        XCTAssertTrue(sink.holds(b))
        XCTAssertTrue(sink.release(b))
        XCTAssertNil(sink.owner)
        XCTAssertFalse(sink.release(b))
    }

    func testTheTabParsesComm() {
        XCTAssertEqual(PhoneTab(stored: "comm"), .comm)
        XCTAssertEqual(PhoneTab.allCases.count, 5)
        XCTAssertNil(MenuSection(rawValue: "comm"))
    }

    func testOneWatchIsTakenFreeAndGivenBackOnlyIfOurs() {
        typealias R = CommTabRules
        XCTAssertEqual(R.watchStep(wants: true, held: nil, mine: "mc", owned: "", coverUp: false), .take)
        XCTAssertEqual(R.watchStep(wants: true, held: "agent", mine: "mc", owned: "", coverUp: false), .leave)
        XCTAssertEqual(R.watchStep(wants: true, held: nil, mine: "mc", owned: "", coverUp: true), .leave)
        XCTAssertEqual(R.watchStep(wants: false, held: "mc", mine: "mc", owned: "", coverUp: false), .release)
        XCTAssertEqual(R.watchStep(wants: false, held: "agent", mine: "mc", owned: "", coverUp: false), .leave)
    }

    func testThePaneIsMountedOnlyWhileTheTabShowsIt() {
        XCTAssertTrue(CommTabRules.drawsPane(view: .terminal, selected: true, coverUp: false))
        XCTAssertFalse(CommTabRules.drawsPane(view: .terminal, selected: false, coverUp: false))
        XCTAssertFalse(CommTabRules.drawsPane(view: .column, selected: true, coverUp: false))
        // Under an agent's terminal cover the pane unmounts, then mounts fresh.
        XCTAssertFalse(CommTabRules.drawsPane(view: .terminal, selected: true, coverUp: true))
        XCTAssertEqual(CommTabRules.watchStep(wants: false, held: "mc", mine: "mc", owned: "", coverUp: true), .leave)
    }

    @MainActor
    func testARefusalIsDrawnOnlyOnTheSurfaceThatRaisedItAndClearsOnATabChange() {
        let choice = PhoneProjectChoice(defaults: UserDefaults(suiteName: "ProjectChoiceTests")!)
        XCTAssertEqual(choice.refusal(on: "fleet"), "")
        choice.clearRefusal()
        XCTAssertEqual(choice.refusal(on: "board"), "")
    }

    @MainActor
    func testOpenSlotsAreOnePerTab() {
        let choice = PhoneProjectChoice(defaults: UserDefaults(suiteName: "ProjectChoiceTests")!)
        choice.handle(.open("a"), on: .fleet)
        choice.handle(.open("b"), on: .board)
        XCTAssertEqual(choice.binding(for: .fleet).wrappedValue, "a")
        XCTAssertEqual(choice.binding(for: .board).wrappedValue, "b")
        choice.binding(for: .fleet).wrappedValue = nil
        XCTAssertNil(choice.binding(for: .fleet).wrappedValue)
        XCTAssertEqual(choice.binding(for: .board).wrappedValue, "b")
    }
}
