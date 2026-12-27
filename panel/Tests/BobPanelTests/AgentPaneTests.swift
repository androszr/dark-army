import XCTest
@testable import BobPanel

/// The words of an open agent's page.
final class AgentPaneTests: XCTestCase {
    private func agent(_ change: (inout Agent) -> Void = { _ in }) -> Agent {
        var a = Agent.stub(sessionId: "s-1")
        a.nickname = "Cipher"
        a.project = "pocket-weather"
        a.provider = "claude"
        change(&a)
        return a
    }

    func testTheBarNamesTheCardThenTheAgent() {
        let carded = agent { $0.cardTitle = "Pick the forecast" ; $0.ownTerminal = true }
        XCTAssertEqual(AgentPaneBar.title(carded, card: nil), "Pick the forecast")
        XCTAssertEqual(AgentPaneBar.detail(carded, card: nil), "Cipher · pocket-weather")
        XCTAssertEqual(AgentPaneBar.title(agent(), card: nil), "Cipher")
        XCTAssertEqual(AgentPaneBar.detail(agent(), card: nil),
                       "pocket-weather · runs in its own terminal")
    }

    func testTheStateCountsAWaitAndClaimsNoTime() {
        func state(_ category: BobPanel.Category, idle: Double = 0) -> String {
            AgentPaneBar.state(agent { $0.idleSeconds = idle }, category: category,
                               estimate: nil, asOf: 1_000, now: 1_000)
        }
        XCTAssertEqual(state(.waiting, idle: 240), "Waiting for you · 4 min")
        XCTAssertEqual(state(.waiting), "Waiting for you")
        XCTAssertEqual(state(.running, idle: 240), "Working")
        XCTAssertEqual(state(.finished), "Finished")
    }

    /// The jump is absent, not dead, where there is nothing to raise.
    func testTheButtonsAreAbsentWithNothingToOpen() {
        func ids(_ a: Agent, card: Bool = false) -> [String] {
            AgentPaneBar.buttons(a, onShowCard: card ? {} : nil, onJump: {}).map(\.id)
        }
        XCTAssertEqual(ids(agent()), [])
        XCTAssertEqual(ids(agent { $0.canJump = true }, card: true), ["card", "jump"])
        XCTAssertEqual(ids(agent { $0.canJump = true; $0.ownTerminal = true }), [])
    }

    func testRecentStepsAreTheLastFiveNewestFirst() {
        let turns = (0..<9).map {
            CommChat.Turn(seq: $0, kind: $0 == 7 ? "agent" : "tool", ts: Double($0) + 1,
                          text: "", tool: "Bash", brief: "step \($0)")
        }
        let recent = AgentRecent.of(turns)
        XCTAssertEqual(recent.steps.map(\.id), [8, 6, 5, 4, 3])
        XCTAssertEqual(recent.saidAt, 8)
        XCTAssertEqual(AgentRecent.of([]), AgentRecent(read: .read))
    }

    func testAnEndedAgentSaysSo() {
        XCTAssertEqual(AgentSaid.ending(name: "Cipher", category: .running, tabGone: false), "")
        XCTAssertTrue(AgentSaid.ending(name: "Cipher", category: .running, tabGone: true)
            .hasPrefix("The terminal tab closed."))
        XCTAssertTrue(AgentSaid.isEmpty(agent()))
        XCTAssertFalse(AgentSaid.isEmpty(agent { $0.lastReport = "## Work done" }))
    }

    /// Not read yet is never "alone".
    func testAloneIsSaidOnlyOnceRead() {
        XCTAssertEqual(AgentWorksWith.alone(name: "Vex", evidence: nil),
                       "Dark Army is still reading this session.")
        var read = Collaboration()
        read.version = 1
        read.available = true
        XCTAssertEqual(AgentWorksWith.alone(name: "Vex", evidence: read),
                       "Vex has worked alone so far.")
    }
}
