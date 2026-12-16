import XCTest
@testable import BobPanel

/// The Scouting page's ticking rule (`ScoutingRules.swift`, byte-pinned with
/// the phone's copy by `test_scouting_rules.py`).
final class ScoutingRulesTests: XCTestCase {
    func testOnlyAnOpenIdeaCarriesATick() {
        XCTAssertTrue(ScoutingRules.selectable(state: "open"))
        XCTAssertFalse(ScoutingRules.selectable(state: "planned"))
        XCTAssertFalse(ScoutingRules.selectable(state: ""))
    }

    func testToggleAddsThenRemoves() {
        let one = ScoutingRules.toggled([], "f/a")
        XCTAssertEqual(one, ["f/a"])
        XCTAssertEqual(ScoutingRules.toggled(one, "f/b"), ["f/a", "f/b"])
        XCTAssertEqual(ScoutingRules.toggled(one, "f/a"), [])
    }

    func testPruneKeepsOnlyWhatIsStillOpen() {
        XCTAssertEqual(ScoutingRules.pruned(["f/a", "f/b"], open: ["f/b", "f/c"]), ["f/b"])
        XCTAssertEqual(ScoutingRules.pruned([], open: ["f/a"]), [])
    }

    func testCreateTakesOneToEight() {
        XCTAssertEqual(ScoutingRules.maxPlan, 8)
        XCTAssertFalse(ScoutingRules.createEnabled(count: 0))
        XCTAssertTrue(ScoutingRules.createEnabled(count: 1))
        XCTAssertTrue(ScoutingRules.createEnabled(count: 8))
        XCTAssertFalse(ScoutingRules.createEnabled(count: 9))
    }

    func testTheButtonsSayTheCountThenAskToConfirm() {
        XCTAssertEqual(ScoutingRules.createTitle(count: 2, armed: false), "Create plans (2)")
        XCTAssertEqual(ScoutingRules.createTitle(count: 2, armed: true), "Confirm: plan 2 ideas")
        XCTAssertEqual(ScoutingRules.createTitle(count: 1, armed: true), "Confirm: plan 1 idea")
        XCTAssertEqual(ScoutingRules.deleteTitle(count: 3, armed: false), "Delete (3)")
        XCTAssertEqual(ScoutingRules.deleteTitle(count: 3, armed: true), "Confirm: delete 3 ideas")
        XCTAssertEqual(ScoutingRules.deleteTitle(count: 1, armed: true), "Confirm: delete 1 idea")
    }

    func testPriorityWordsAreWords() {
        XCTAssertEqual(ScoutingRules.priorityWord("high"), "HIGH")
        XCTAssertEqual(ScoutingRules.priorityWord("medium"), "MEDIUM")
        XCTAssertEqual(ScoutingRules.priorityWord("low"), "LOW")
        XCTAssertEqual(ScoutingRules.priorityWord("?"), "UNRANKED")
    }

    func testTheSelectionIsSentInThePagesOrder() {
        let order = ["f/a", "f/b", "f/c"]
        XCTAssertEqual(ScoutingRules.joined(["f/c", "f/a"], order: order), "f/a,f/c")
        XCTAssertEqual(ScoutingRules.joined(["f/z"], order: order), "")
        XCTAssertEqual(ScoutingRules.joined([], order: order), "")
    }
}
