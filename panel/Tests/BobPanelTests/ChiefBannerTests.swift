import XCTest
@testable import BobPanel

/// The Chief Agent's banner: its mood, its words and when it hides.
final class ChiefBannerTests: XCTestCase {
    func testWaitingIsTheAlertAndOutranksEverything() {
        XCTAssertEqual(ChiefBannerRules.mood(tabAlive: true, waiting: true, running: true,
                                             currentTool: "Bash"), .needsYou)
        XCTAssertEqual(ChiefBannerRules.mood(tabAlive: false, waiting: true, running: false,
                                             currentTool: ""), .needsYou)
    }

    func testRunningSplitsIntoBrowsingAndWorking() {
        XCTAssertEqual(ChiefBannerRules.mood(tabAlive: true, waiting: false, running: true,
                                             currentTool: "WebSearch"), .browsing)
        XCTAssertEqual(ChiefBannerRules.mood(tabAlive: true, waiting: false, running: true,
                                             currentTool: "Read"), .browsing)
        XCTAssertEqual(ChiefBannerRules.mood(tabAlive: true, waiting: false, running: true,
                                             currentTool: "mcp__claude-in-chrome__navigate"),
                       .browsing)
        XCTAssertEqual(ChiefBannerRules.mood(tabAlive: true, waiting: false, running: true,
                                             currentTool: "Edit"), .working)
        XCTAssertEqual(ChiefBannerRules.mood(tabAlive: true, waiting: false, running: true,
                                             currentTool: ""), .working)
    }

    func testAliveAndQuietIsCoffeeAndNoTabIsOffDuty() {
        XCTAssertEqual(ChiefBannerRules.mood(tabAlive: true, waiting: false, running: false,
                                             currentTool: ""), .coffee)
        XCTAssertEqual(ChiefBannerRules.mood(tabAlive: false, waiting: false, running: false,
                                             currentTool: ""), .offDuty)
    }

    func testTheBannerHidesWhileHisConversationShows() {
        XCTAssertTrue(ChiefBannerRules.visible(chiefShown: false))
        XCTAssertFalse(ChiefBannerRules.visible(chiefShown: true))
    }

    func testEveryMoodHasWordsAndAVerb() {
        let moods: [ChiefBannerRules.Mood] = [.needsYou, .browsing, .working, .coffee, .offDuty]
        for mood in moods {
            XCTAssertTrue(ChiefBannerRules.line(mood).hasPrefix("Chief Agent "))
            XCTAssertFalse(ChiefBannerRules.action(mood).isEmpty)
            XCTAssertFalse(ChiefBannerRules.symbol(mood).isEmpty)
        }
        XCTAssertEqual(ChiefBannerRules.action(.needsYou), "answer")
        XCTAssertEqual(ChiefBannerRules.line(.coffee), "Chief Agent is having a coffee")
    }
}
