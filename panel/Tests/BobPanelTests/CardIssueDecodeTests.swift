import XCTest
@testable import BobPanel

/// A card's `issue` (`docs/agent-issues.md`): absent where the card has no
/// bug-report row, tolerant where it is partial, and a link only for an
/// `https://` address on a report that is open on GitHub.
final class CardIssueDecodeTests: XCTestCase {

    private func card(_ json: String) throws -> BoardCard {
        try JSONDecoder().decode(BoardCard.self, from: Data(json.utf8))
    }

    func testACardWithoutAnIssueDecodesNil() throws {
        let decoded = try card(#"{"id":"a","title":"kept","column_name":"prep"}"#)
        XCTAssertNil(decoded.issue)
        XCTAssertEqual(decoded.title, "kept")
    }

    func testAPartialIssueDecodesAndNeverDropsTheCard() throws {
        let decoded = try card(
            #"{"id":"a","title":"Bug: x","column_name":"prep","issue":{"state":"held"}}"#)
        XCTAssertEqual(decoded.issue?.state, "held")
        XCTAssertEqual(decoded.issue?.url, "")
        XCTAssertEqual(decoded.issue?.number, 0)
        XCTAssertEqual(decoded.issue?.labels, [])
        XCTAssertTrue(decoded.issue?.canOpen ?? false)
        XCTAssertNil(decoded.issue?.link)
    }

    func testAFullIssueDecodesWithItsLink() throws {
        let decoded = try card("""
        {"id":"a","title":"Bug: x","column_name":"prep","issue":{
          "state":"opened","url":"https://github.com/a/b/issues/7","number":7,
          "labels":["P2: soon","agent-found"],"line":"Opened as GitHub issue #7.",
          "from_card":"k1"}}
        """)
        let issue = try XCTUnwrap(decoded.issue)
        XCTAssertEqual(issue.number, 7)
        XCTAssertEqual(issue.labels, ["P2: soon", "agent-found"])
        XCTAssertEqual(issue.line, "Opened as GitHub issue #7.")
        XCTAssertEqual(issue.fromCard, "k1")
        XCTAssertEqual(issue.link?.absoluteString, "https://github.com/a/b/issues/7")
        XCTAssertFalse(issue.canOpen)
    }

    func testAWrongTypedIssueIsNilNotAThrow() throws {
        let decoded = try card(
            #"{"id":"a","title":"t","column_name":"prep","issue":"junk"}"#)
        XCTAssertNil(decoded.issue)
    }

    func testOnlyAnHttpsAddressOnAnOpenReportIsALink() throws {
        var issue = CardIssue()
        issue.state = "opened"
        issue.url = "http://github.com/a/b/issues/7"
        XCTAssertNil(issue.link)
        issue.url = "javascript:alert(1)"
        XCTAssertNil(issue.link)
        issue.url = "https://github.com/a/b/issues/7"
        issue.state = "duplicate"
        XCTAssertNotNil(issue.link)
        issue.state = "failed"
        XCTAssertNil(issue.link)
        XCTAssertTrue(issue.canOpen)
    }

    func testTheSettingsReadsOnlyTrueAgentIssueRoots() {
        let settings = DaemonClient.Settings(
            ["agent_issues_by_root": ["/a/proj": true, "/c/off": false, "": true]],
            base: DaemonClient.Settings())
        XCTAssertEqual(settings.agentIssueRoots, ["/a/proj"])
        let older = DaemonClient.Settings([:], base: DaemonClient.Settings())
        XCTAssertTrue(older.agentIssueRoots.isEmpty)
    }

    func testTheIssueSwitchIsTwoPicksOnItsOwnAction() {
        let off = SettingsMenuModel.issueRows(root: "/a/p", on: false)
        let on = SettingsMenuModel.issueRows(root: "/a/p", on: true)
        XCTAssertEqual(off.count, 2)
        XCTAssertEqual(on.count, 2)
        XCTAssertEqual(off.first?.title, "Bug reports wait for you to open them on GitHub")
        XCTAssertEqual(on.last?.title,
                       "Agents may open GitHub issues — private repositories only")
    }
}
