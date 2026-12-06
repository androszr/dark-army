import XCTest
@testable import BobPanel

/// Jump on a terminal Dark Army hosts opens the pane on its live screen;
/// a plain open keeps the remembered tab (`current`, which `DetailMemory`
/// supplies — Details for a session with nothing remembered).
final class JumpLandsOnTerminalTests: XCTestCase {
    func testAJumpToAHostedTerminalLandsOnTheTerminalTab() {
        XCTAssertEqual(AgentDetailPane.landing(hosted: true, terminalAsked: true,
                                               current: .details), .terminal)
    }

    func testAPlainOpenStaysOnDetails() {
        XCTAssertEqual(AgentDetailPane.landing(hosted: true, terminalAsked: false,
                                               current: DetailTab.defaultTab), .details)
    }

    func testARowWithoutAHostedTerminalNeverSwitches() {
        XCTAssertEqual(AgentDetailPane.landing(hosted: false, terminalAsked: true,
                                               current: .details), .details)
    }
}
