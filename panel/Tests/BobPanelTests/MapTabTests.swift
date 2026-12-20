import XCTest
@testable import BobPanel

/// The Map is the rail's third tab: drawn on the strip beside Inbox and
/// Agents, walked by ⌃Tab straight after Agents, and sharing the Agents
/// tab's selection, detail pane and project facts.
final class MapTabTests: XCTestCase {
    func testMapIsTheThirdPrimaryTab() {
        XCTAssertEqual(PanelView.Tab.primary, [.inbox, .agents, .map, .chief])
        XCTAssertFalse(PanelView.Tab.tucked.contains(.map))
        let all = PanelView.Tab.allCases
        XCTAssertEqual(all.firstIndex(of: .map), all.firstIndex(of: .agents).map { $0 + 1 })
    }

    func testOnlyAgentsAndMapShowTheFleet() {
        XCTAssertEqual(PanelView.Tab.allCases.filter(\.showsFleet), [.agents, .map])
    }

    func testASelectedPortraitOpensTheDetailOnTheMap() {
        XCTAssertEqual(RailLayout.leftPane(tab: .map, selected: "s"), .detail("s"))
        XCTAssertEqual(RailLayout.leftPane(tab: .map, selected: nil), .board)
        XCTAssertEqual(RailLayout.leftPane(tab: .map, selected: "s", terminals: true), .terminals)
    }

    func testProjectFactsShowOnTheMap() {
        XCTAssertTrue(projectFactsVisible(tab: .map, resolvedTab: .project("p")))
        XCTAssertFalse(projectFactsVisible(tab: .map, resolvedTab: nil))
    }
}
