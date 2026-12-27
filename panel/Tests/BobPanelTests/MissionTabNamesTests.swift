import XCTest
@testable import BobPanel

/// Named Comm tabs: the name Dark Army keeps rides the snapshot and wins
/// over the numbered label (the byte-pinned rule the phone draws with too);
/// an empty or default name goes back to `main` / `#2`; an older Mac's
/// section without names decodes as unnamed.
final class MissionTabNamesTests: XCTestCase {
    private let tabs = [MissionTab(id: "t1", sessionId: "s1", alive: true, name: "review"),
                        MissionTab(id: "t2", sessionId: "s2", alive: true)]

    func testNamesWinAndUnnamedTabsKeepTheNumberedLabels() {
        XCTAssertEqual(MissionTabRules.label("", tabs: tabs), "main")
        XCTAssertEqual(MissionTabRules.label("", tabs: tabs, mainName: "chief"), "chief")
        XCTAssertEqual(MissionTabRules.label("t1", tabs: tabs), "review")
        XCTAssertEqual(MissionTabRules.label("t2", tabs: tabs), "#3")
        XCTAssertEqual(MissionTabRules.defaultLabel("t1", tabs: tabs), "#2")
    }

    /// An unnamed tab says what its session is on, from the session's own
    /// title; a person's name still wins, and a placeholder title keeps the
    /// numbered label.
    func testUnnamedTabsTakeTheirSessionsTopic() {
        let titles = MissionTabRules.titles(mainSession: "m", tabs: tabs) { id in
            ["m": "[Lead]: Button padding fix", "s1": "[Lead]: Audit",
             "s2": "Lead Agents - Ready"][id]
        }
        XCTAssertEqual(titles, ["": "[Lead]: Button padding fix", "t1": "[Lead]: Audit",
                                "t2": "Lead Agents - Ready"])
        XCTAssertEqual(MissionTabRules.label("", tabs: tabs, titles: titles),
                       "Button padding fix")
        XCTAssertEqual(MissionTabRules.label("", tabs: tabs, mainName: "chief",
                                             titles: titles), "chief")
        XCTAssertEqual(MissionTabRules.label("t1", tabs: tabs, titles: titles), "review")
        XCTAssertEqual(MissionTabRules.label("t2", tabs: tabs, titles: titles), "#3")
        let plain = [MissionTab(id: "t3", sessionId: "s3", alive: true)]
        XCTAssertEqual(MissionTabRules.label("t3", tabs: plain,
                                             titles: ["t3": "Dashboard plan"]),
                       "Dashboard plan")
        XCTAssertEqual(MissionTabRules.topic("[MC] Lead Agents"), "")
    }

    func testTheSnapshotCarriesTheNames() throws {
        let section = try JSONDecoder().decode(MissionSection.self, from: Data(#"""
            {"available": true, "main_name": "chief",
             "tabs": [{"id": "t1", "session_id": "s1", "alive": true, "name": "review"},
                      {"id": "t2", "session_id": "s2", "alive": true}]}
            """#.utf8))
        XCTAssertEqual(section.mainName, "chief")
        XCTAssertEqual(section.tabs.map(\.name), ["review", ""])
        XCTAssertTrue(MissionTabNames.isNamed("", mission: section))
        XCTAssertTrue(MissionTabNames.isNamed("t1", mission: section))
        XCTAssertFalse(MissionTabNames.isNamed("t2", mission: section))
        let older = try JSONDecoder().decode(MissionSection.self,
                                             from: Data(#"{"available": true}"#.utf8))
        XCTAssertEqual(older.mainName, "")
    }

    func testWhatIsSent() {
        XCTAssertEqual(MissionTabNames.toSend("  ops  ", id: "t2", tabs: tabs), "ops")
        XCTAssertEqual(MissionTabNames.toSend("#3", id: "t2", tabs: tabs), "")
        XCTAssertEqual(MissionTabNames.toSend("main", id: "", tabs: tabs), "")
        XCTAssertEqual(MissionTabNames.toSend("   ", id: "t1", tabs: tabs), "")
        XCTAssertEqual(MissionTabNames.cleaned("a\nb"), "a b")
        XCTAssertEqual(MissionTabNames.cleaned(String(repeating: "x", count: 40)).count,
                       MissionTabNames.maxLength)
    }

    func testTopicKeepsTheLeadName() {
        XCTAssertEqual(MissionTabRules.topic("LA Alpha: x"), "LA Alpha: x")
        XCTAssertEqual(MissionTabRules.topic("LA Alpha"), "LA Alpha")
        XCTAssertEqual(MissionTabRules.topic("  LA Bravo  "), "LA Bravo")
        XCTAssertEqual(MissionTabRules.topic("[Lead]: x"), "x")
        XCTAssertEqual(MissionTabRules.topic("Lead Agents - Ready"), "")
        XCTAssertEqual(MissionTabRules.label("", tabs: [], titles: ["": "LA Alpha: fix the map"]),
                       "LA Alpha: fix the map")
    }

    func testLocalNamesFromTheFirstBuildRoundTripAndClear() throws {
        let dir = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString)
        let saved = PanelPlacement.root
        PanelPlacement.root = dir
        defer { PanelPlacement.root = saved; try? FileManager.default.removeItem(at: dir) }
        XCTAssertNil(PanelPlacement.missionTabNames())
        PanelPlacement.saveBoardColumnFlips(["done"])
        PanelPlacement.saveMissionTabNames(["main": "chief"])
        XCTAssertEqual(PanelPlacement.missionTabNames(), ["main": "chief"])
        PanelPlacement.saveMissionTabNames([:])
        XCTAssertNil(PanelPlacement.missionTabNames())
        XCTAssertEqual(PanelPlacement.boardColumnFlips(), ["done"])
    }
}
