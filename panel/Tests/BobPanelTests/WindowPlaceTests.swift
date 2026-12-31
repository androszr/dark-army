import XCTest
@testable import BobPanel

final class WindowPlaceTests: XCTestCase {
    func testTheEightViewsHaveTheNumbersOneToEight() {
        XCTAssertEqual(WindowPlace.views.compactMap(\.number), Array(1...8))
        XCTAssertTrue(WindowPlace.agents.allSatisfy { $0.number == nil })
        XCTAssertEqual(WindowPlace.views.map(\.title),
                       ["Dashboard", "Board", "Terminals", "Library",
                        "Autopilot", "History", "Agents", "Testing Machines"])
        XCTAssertEqual(WindowPlace.sidebarTop.map(\.title),
                       ["Dashboard", "Board", "Agents", "Terminals", "Library"])
    }

    func testBackAndForwardWalkTheTrailAndSkipAgentsThatLeft() {
        var trail = WindowTrail()
        let dashboard = WindowSpot(.dashboard)
        let gone = WindowSpot(.board, agent: "gone")
        let history = WindowSpot(.history)
        trail.visit(from: dashboard, to: gone)
        trail.visit(from: gone, to: history)
        XCTAssertEqual(trail.back(from: history, live: { _ in false }), dashboard)
        XCTAssertEqual(trail.forward(from: dashboard, live: { _ in false }), history)
        XCTAssertNil(trail.forward(from: history, live: { _ in true }))
    }

    func testGoingWhereYouAreLeavesNoStep() {
        var trail = WindowTrail()
        trail.visit(from: WindowSpot(.board), to: WindowSpot(.board))
        XCTAssertTrue(trail.backStack.isEmpty)
    }

    func testTheTrailKeepsFiftySteps() {
        var trail = WindowTrail()
        for n in 0..<80 {
            trail.visit(from: WindowSpot(.board, agent: "\(n)"),
                        to: WindowSpot(.board, agent: "\(n + 1)"))
        }
        XCTAssertEqual(trail.backStack.count, WindowTrail.cap)
    }

    func testTheWindowOpensOnWhatNeedsYou() {
        let last = WindowSpot(.history)
        XCTAssertEqual(WindowOpening.place(atLaunch: true, needs: 0, last: last).place, .dashboard)
        XCTAssertEqual(WindowOpening.place(atLaunch: false, needs: 2, last: last).place, .dashboard)
        XCTAssertEqual(WindowOpening.place(atLaunch: false, needs: 0, last: last), last)
    }

    func testTheFloorAndTheLimits() {
        XCTAssertEqual(PanelPlacement.minWidth, 960)
        XCTAssertEqual(PanelPlacement.minHeight, 600)
        XCTAssertEqual(WindowLayout.bands(width: 960),
                       WindowLayout.Bands(overlayColumn: true, foldSidebar: true))
        XCTAssertEqual(WindowLayout.bands(width: 1_099),
                       WindowLayout.Bands(overlayColumn: true, foldSidebar: false))
        XCTAssertEqual(WindowLayout.bands(width: 1_100),
                       WindowLayout.Bands(overlayColumn: false, foldSidebar: false))
        XCTAssertEqual(WindowLayout.foldedSidebar(trafficLightsRight: 72, scale: 1), 80)
        XCTAssertEqual(WindowLayout.foldedSidebar(trafficLightsRight: 72, scale: 1.75), 46)
        XCTAssertEqual(WindowLayout.clampSidebar(100), 200)
        XCTAssertEqual(WindowLayout.clampSidebar(900), 320)
    }

    /// The layout's two bands at each width the plan names.
    func testTheBandsAtEveryNamedWidth() {
        let rows: [(width: CGFloat, overlay: Bool, fold: Bool)] = [
            (1_440, false, false), (1_100, false, false), (1_099, true, false),
            (1_000, true, false), (999, true, true), (960, true, true), (800, true, true),
        ]
        for row in rows {
            XCTAssertEqual(WindowLayout.bands(width: row.width),
                           WindowLayout.Bands(overlayColumn: row.overlay, foldSidebar: row.fold),
                           "\(row.width)")
        }
    }

    /// A 1,440 window at each panel size: the frame lays out in the window's
    /// width divided by the text size.
    func testTheBandsAtEveryPanelSize() {
        let rows: [(percent: Int, overlay: Bool, fold: Bool)] = [
            (100, false, false), (125, false, false), (150, true, true), (175, true, true),
        ]
        XCTAssertEqual(rows.map(\.percent), PanelScale.steps.map(\.percent))
        for row in rows {
            let width = 1_440 / PanelScale.factor(row.percent)
            XCTAssertEqual(WindowLayout.bands(width: width),
                           WindowLayout.Bands(overlayColumn: row.overlay, foldSidebar: row.fold),
                           "\(row.percent)")
        }
    }

    /// The window's old flags, each read off the one spot (plan step 2).
    func testEveryPlaceSaysWhatTheOldFlagsSaid() {
        struct Row {
            let place: WindowPlace
            var dashboard = false
            var page: PanelView.Tab?
            var terminals = false
            var mission = false
        }
        let rows = [
            Row(place: .dashboard, dashboard: true),
            Row(place: .board),
            Row(place: .terminals, terminals: true),
            Row(place: .library, page: .reports),
            Row(place: .autopilot, page: .autopilot),
            Row(place: .history, page: .history),
            Row(place: .sessions),
            Row(place: .testMachines),
            Row(place: .costs),
            Row(place: .chief, terminals: true, mission: true),
            Row(place: .delivery, terminals: true, mission: true),
            Row(place: .leads, terminals: true, mission: true),
            Row(place: .support, terminals: true, mission: true),
            Row(place: .scout, terminals: true, mission: true),
        ]
        XCTAssertEqual(Set(rows.map(\.place)), Set(WindowPlace.allCases))
        for row in rows {
            let name = row.place.rawValue
            XCTAssertEqual(row.place == .dashboard, row.dashboard, name)
            XCTAssertEqual(RailLayout.page(for: row.place), row.page, name)
            XCTAssertEqual(row.place.isTerminalPlace, row.terminals, name)
            XCTAssertEqual(WindowPlace.agents.contains(row.place), row.mission, name)
            // `selected` is the spot's own agent: it opens a detail on the
            // Board and over Agents and Testing Machines; no other page and no terminal
            // place draws one.
            let opened = RailLayout.pane(for: WindowSpot(row.place, agent: "s1"))
            if [.board, .dashboard, .sessions, .testMachines, .costs].contains(row.place) {
                XCTAssertEqual(opened, .detail("s1"), name)
            } else {
                XCTAssertNotEqual(opened, .detail("s1"), name)
            }
        }
    }
}

/// The toolbar's detail line under the title.
@MainActor
final class WindowDetailTests: XCTestCase {
    private func line(_ shown: Set<String>, _ link: WindowLink = .live) -> String {
        WindowToolbar.detail(shown: shown, order: ["dark-army", "magpie", "recap"], link: link,
                             locale: Locale(identifier: "en_GB"),
                             zone: TimeZone(identifier: "UTC")!)
    }

    func testItNamesWhatIsShown() {
        XCTAssertEqual(line([]), "All projects · live")
        XCTAssertEqual(line(["magpie"]), "magpie")
        XCTAssertEqual(line(["magpie", "dark-army"]), "dark-army and magpie")
        XCTAssertEqual(line(["magpie", "dark-army", "recap"]), "3 projects")
    }

    func testASilentPictureSaysWhenItWasTaken() {
        let since = WindowLink.silent(since: Date(timeIntervalSince1970: 14 * 3_600 + 2 * 60))
        XCTAssertEqual(line([], since), "All projects · as of 14:02")
        XCTAssertEqual(line(["magpie", "dark-army"], since), "dark-army and magpie · as of 14:02")
    }
}
