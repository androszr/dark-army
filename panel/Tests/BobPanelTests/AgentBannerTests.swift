import XCTest
@testable import BobPanel

/// The control room: an agent banner in a chat is read off its ASCII and drawn
/// as a monitor, and banners that arrive together share one row.
final class AgentBannerTests: XCTestCase {
    /// Dark Army's own bug-auditor banner, as `bugauditor.txt` writes it.
    static let auditor = """
    BUG AUDITOR -- bc-bug-auditor  |  Phase 6.7  |  default model  |  DARK ARMY

      .---------------------------------------------------.
      |  [dark army // adversarial]         [_][=][X]      |
      |....................................................|
      |                                                    |
      |  > YOUR TESTS ARE GREEN. SO WHAT._                 |
      |                                                    |
      |  $ ./audit.sh --func --req --ux                    |
      '----------------------------------------------------'
                            |||
                   _________|_|_________
      Agent bc-bug-auditor - Bug scan (Dark Army)
        default model
    """

    /// A project's reviewer banner, which names a cast member, not the type.
    static let reviewer = """
    REVIEWER -- Watch         |  Phase 6.8  |  default model  |  MAGPIE

      .---------------------------------------------------.
      |  [dark army // review]              [_][=][X]      |
      |  > THE TESTS ARE GREEN. THAT IS NOT THE QUESTION._ |
      '----------------------------------------------------'
      Agent Watch - Domain pass (magpie)
    """

    func testABannerIsReadOffItsDrawing() throws {
        let banner = try XCTUnwrap(AgentBanner.parse(Self.auditor))
        XCTAssertEqual(banner.role, "BUG AUDITOR")
        XCTAssertEqual(banner.agent, "bc-bug-auditor")
        XCTAssertEqual(banner.phase, "6.7")
        XCTAssertEqual(banner.window, "dark army // adversarial")
        XCTAssertEqual(banner.tagline, "YOUR TESTS ARE GREEN. SO WHAT.")
        XCTAssertEqual(banner.work, "Bug scan (Dark Army)")
        XCTAssertEqual(banner.text, Self.auditor, "the source is kept byte for byte")
    }

    func testOrdinaryCodeIsNotABanner() {
        XCTAssertNil(AgentBanner.parse("let x = [_][=][X]"))
        XCTAssertNil(AgentBanner.parse(".---\n| a | b |"))
    }

    func testAdjacentBannersShareOneWallAndOtherBlocksStay() {
        let source = "Starting the reviewers.\n\n```\n\(Self.auditor)\n```\n\n```\n\(Self.reviewer)\n```\n\nThen:\n\n```swift\nlet x = 1\n```"
        let pieces = MarkdownPiece.group(Markdown.blocks(source))
        XCTAssertEqual(pieces.count, 4)
        guard case .wall(_, let banners) = pieces[1] else { return XCTFail("expected a wall") }
        XCTAssertEqual(banners.map(\.name), ["bc-bug-auditor", "Watch"])
        guard case .block(let code) = pieces[3], case .code = code.kind else {
            return XCTFail("plain code stays a code block")
        }
        XCTAssertEqual(Set(pieces.map(\.id)).count, pieces.count, "ids stay unique")
    }

    func testLiveMatchesTheHelperTypeExactly() throws {
        let auditor = try XCTUnwrap(AgentBanner.parse(Self.auditor))
        let reviewer = try XCTUnwrap(AgentBanner.parse(Self.reviewer))
        XCTAssertEqual(auditor.live(nil), .unknown)
        XCTAssertEqual(auditor.live(["bc-bug-auditor"]), .running)
        XCTAssertEqual(auditor.live(["bc-verifier"]), .done)
        XCTAssertEqual(reviewer.live(["bc-reviewer"]), .running, "the role names the type")
        XCTAssertEqual(reviewer.live(["bc-security-reviewer"]), .done,
                       "a reviewer banner never lights for the security reviewer")
    }
}
