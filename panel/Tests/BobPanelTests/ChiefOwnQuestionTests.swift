import XCTest
@testable import BobPanel

/// The Chief tab shows the question the banner alerts on: his own waiting
/// row, which the delegates' queue never carries.
final class ChiefOwnQuestionTests: XCTestCase {
    func testTextPrefersTheDialogThenTheNoteThenTheSummaryThenTheTail() {
        XCTAssertEqual(ChiefOwnQuestionRules.text(question: "Push?", askNote: "n",
                                                  summary: "s", lastText: "t"), "Push?")
        XCTAssertEqual(ChiefOwnQuestionRules.text(question: " ", askNote: "Allow Bash?",
                                                  summary: "s", lastText: "t"), "Allow Bash?")
        XCTAssertEqual(ChiefOwnQuestionRules.text(question: "", askNote: "",
                                                  summary: "Pick one", lastText: "t"), "Pick one")
        XCTAssertEqual(ChiefOwnQuestionRules.text(question: "", askNote: "",
                                                  summary: "", lastText: "Which one?"), "Which one?")
        XCTAssertEqual(ChiefOwnQuestionRules.text(question: "", askNote: "",
                                                  summary: "", lastText: ""),
                       ChiefOwnQuestionRules.fallback)
    }

    func testALongTailKeepsItsEnd() {
        let long = String(repeating: "a", count: 500) + "Which one?"
        let shown = ChiefOwnQuestionRules.text(question: "", askNote: "", summary: "",
                                               lastText: long)
        XCTAssertTrue(shown.hasSuffix("Which one?"))
        XCTAssertEqual(shown.count, ChiefOwnQuestionRules.maxTail + 1)
    }

    func testNoChiefTabMeansNoRow() {
        XCTAssertNil(ChiefOwnQuestionRules.row(waiting: [], chiefIds: []))
        XCTAssertNil(ChiefOwnQuestionRules.row(waiting: [], chiefIds: ["abc"]))
    }
}
