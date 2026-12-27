import XCTest
@testable import BobPhone

/// The rules of an ask drawn where it is read (`AskRules.swift`).
@MainActor
final class AskRulesTests: XCTestCase {

    private func question(_ json: String) throws -> AgentQuestion {
        try JSONDecoder().decode(AgentQuestion.self, from: Data(json.utf8))
    }

    func testTheHeadlineCountsWhatWaits() {
        XCTAssertEqual(AskRules.headline(count: 0, offline: false), "Nothing needs you")
        XCTAssertEqual(AskRules.headline(count: 1, offline: false), "One thing needs you")
        XCTAssertEqual(AskRules.headline(count: 3, offline: false), "3 things need you")
        XCTAssertEqual(AskRules.headline(count: 3, offline: true), "Your Mac is not answering")
    }

    func testARecommendedAnswerSaysSoOnce() throws {
        let asked = try question("""
        {"id":"q","text":"Which?","options":["Open-Meteo (Recommended)","WeatherKit"]}
        """)
        let options = AskRules.options(asked)
        XCTAssertEqual(options.map(\.label), ["Open-Meteo", "WeatherKit"])
        XCTAssertEqual(options.map(\.recommended), [true, false])
        XCTAssertEqual(options[0].detail, "Recommended.")
        XCTAssertEqual(options[1].detail, "")
    }

    func testAPermissionSaysWhatItWantsToDo() {
        let words = AskRules.permission(tool: "Bash", detail: "rm -rf build…", preview: "rm -rf build…")
        XCTAssertEqual(words.question, "Run this command?")
        XCTAssertEqual(words.block, "rm -rf build…")
        XCTAssertEqual(words.preview, "")
        XCTAssertEqual(words.cut, AskRules.cutLine)
    }

    func testTheWaysIntoQuickDecisions() {
        XCTAssertEqual(AskRules.decideTitle(done: 1, planned: 4), "Decide on 1 finished card")
        XCTAssertEqual(AskRules.decideTitle(done: 0, planned: 2), "Decide on 2 planned cards")
        XCTAssertEqual(AskRules.decideTitle(done: 0, planned: 0), "")
    }

    func testTheMacRowSaysWhatIsWrong() {
        XCTAssertNil(DashboardRules.mac(online: nil, cpu: nil, ram: nil, battery: nil, source: ""))
        XCTAssertEqual(DashboardRules.mac(online: true, cpu: 23, ram: 40, battery: 80, source: "ac")?.title,
                       "Mac is fine")
        XCTAssertEqual(DashboardRules.mac(online: true, cpu: 23, ram: 40, battery: 80, source: "ac")?.detail,
                       "Plugged in · 23% busy")
        XCTAssertEqual(DashboardRules.mac(online: true, cpu: 85, ram: 40, battery: nil, source: "")?.title,
                       "Mac is busy")
        XCTAssertEqual(DashboardRules.mac(online: true, cpu: 1, ram: 90, battery: nil, source: "")?.title,
                       "Mac is busy")
        XCTAssertEqual(DashboardRules.mac(online: true, cpu: 1, ram: 1, battery: 18, source: "battery")?.title,
                       "Mac is on battery, 18%")
        XCTAssertEqual(DashboardRules.mac(online: false, cpu: 99, ram: 1, battery: 5, source: "battery")?.title,
                       "Mac has no internet")
    }

    func testASilentMacIsNeverAllClear() {
        let silent = AskRules.emptyPage(offline: true, working: 2)
        XCTAssertEqual(silent.title, "Your Mac is not answering")
        XCTAssertNotEqual(AskRules.emptyPage(offline: false, working: 2).title, silent.title)
    }

    func testASlowAnswerIsSaidAsSlow() {
        XCTAssertEqual(AskRules.headline(count: 3, offline: true, slow: true),
                       "Your Mac is slow to answer")
        XCTAssertEqual(AskRules.emptyPage(offline: true, working: 0, slow: true).title,
                       "Your Mac is slow to answer")
        XCTAssertEqual(AskRules.headline(count: 1, offline: false, slow: true),
                       "One thing needs you")
    }

    func testOnlyAPermissionOrOnePickIsAnsweredOnAHeldCard() {
        XCTAssertTrue(AskRules.answersHere(.pickOne))
        XCTAssertTrue(AskRules.answersHere(.permission))
        XCTAssertFalse(AskRules.answersHere(.openAgent(parts: 2)))
        XCTAssertFalse(AskRules.answersHere(.readOnly(note: "n")))
        XCTAssertFalse(AskRules.answersHere(.row))
    }
}
