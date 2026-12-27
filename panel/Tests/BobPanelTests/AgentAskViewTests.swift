import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The question on an agent's page: its parts, its one send and what it
/// offers where Dark Army cannot type.
@MainActor
final class AgentAskViewTests: XCTestCase {
    private func question(_ text: String, _ options: [String],
                          multi: Bool = false) -> AgentQuestion {
        var q = AgentQuestion()
        q.text = text
        q.options = options
        q.id = "q-1"
        q.multiSelect = multi
        return q
    }

    private func picture(_ change: (inout Agent) -> Void) -> Snapshot {
        var agent = Agent.stub(sessionId: "s-1")
        agent.nickname = "Cipher"
        change(&agent)
        var other = Agent.stub(sessionId: "s-2")
        other.nickname = "Vex"
        other.canType = true
        other.questions = [question("Another?", ["A", "B"])]
        var snap = Snapshot()
        snap.agents.waiting = [other, agent]
        return snap
    }

    func testStepsNeedAPickAndSendOneGroupPerPart() {
        let parts = [question("One?", ["A", "B"]), question("Two?", ["C", "D", "E"], multi: true)]
        var steps = AskSteps()
        steps.next(parts)
        XCTAssertEqual(steps.at, 0, "nothing picked goes nowhere")
        steps.press(0, in: parts)
        steps.press(1, in: parts)
        steps.next(parts)
        steps.press(2, in: parts)
        steps.press(0, in: parts)
        steps.press(9, in: parts)
        XCTAssertFalse(steps.reviewing(parts))
        steps.next(parts)
        XCTAssertTrue(steps.reviewing(parts), "several parts are read back before Send")
        XCTAssertEqual(steps.answer(parts), [[1], [0, 2]])
        steps.back()
        steps.press(0, in: parts)
        steps.press(2, in: parts)
        XCTAssertNil(steps.answer(parts), "an emptied part sends nothing")
        // One part that takes several answers is sent from its own page.
        XCTAssertFalse(AskSteps.reviews([parts[1]]))
    }

    /// The view is handed this session's question and no other's.
    func testTheQuestionIsTheOpenAgentsOwn() throws {
        let snap = picture {
            $0.canType = true
            $0.questions = [question("Which way?", ["Left", "Right"])]
        }
        let ask = try XCTUnwrap(AskModel.ask(session: "s-1", in: snap))
        XCTAssertEqual(ask.session, "s-1")
        XCTAssertEqual(ask.question, "Which way?")
    }

    func testPartsAreAnsweredWhereDarkArmyTypesAndReadWhereItDoesNot() throws {
        for types in [true, false] {
            let snap = picture {
                $0.canType = types
                $0.questions = [question("One?", ["A", "B"]), question("Two?", ["C", "D"])]
            }
            let agent = try XCTUnwrap(snap.agents.row(session: "s-1")?.0)
            let ask = try XCTUnwrap(AskModel.ask(session: "s-1", in: snap))
            XCTAssertEqual(AgentAskView.parts(of: agent, ask: ask).count, 2)
            XCTAssertEqual(ask.shape == .openAgent(parts: 2), types)
        }
    }

    /// The question of a page just opened: one number and Return hold exactly
    /// one answer, for this agent.
    func testANumberAndReturnHoldOneAnswer() throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let snap = picture {
            $0.canType = true
            $0.questions = [question("Which way?", ["Left", "Right"])]
        }
        let ask = try XCTUnwrap(AskModel.ask(session: "s-1", in: snap))
        var sent = 0
        let presses = AskPresses(seconds: 30, send: { _ in
            sent += 1
            return ActionResult(ok: true, detail: "")
        }, snapshot: { snap }, track: { _, _ in }, countUndo: { _ in })
        var holding = false
        let window = DemoWindow(size: NSSize(width: 500, height: 500)) {
            AgentAskView(ask: ask, from: .agent, keyboard: true, wantsKeys: true,
                         onHold: { holding = $0 }, presses: presses)
        }
        defer { window.window.close() }
        XCTAssertTrue(PumpWait.until { holding }, "the question takes the keyboard")
        window.settle(0.6)
        for (characters, code) in [("2", UInt16(19)), ("\r", 36), ("\r", 36)] {
            let event = try XCTUnwrap(NSEvent.keyEvent(
                with: .keyDown, location: .zero, modifierFlags: [],
                timestamp: ProcessInfo.processInfo.systemUptime,
                windowNumber: window.window.windowNumber, context: nil,
                characters: characters, charactersIgnoringModifiers: characters,
                isARepeat: false, keyCode: code))
            window.window.sendEvent(event)
            window.settle(0.1)
        }
        XCTAssertEqual(presses.held.map(\.words), ["You answered: Right"])
        XCTAssertEqual(sent, 0)
    }

    /// The reply stands where nothing else takes the words, and never under a
    /// question that is typed at or a permission.
    func testTheReplyField() throws {
        func reply(channel: Bool = true, types: Bool = true, asks: Bool = true,
                   prompted: Bool = false, _ category: BobPanel.Category = .waiting) throws -> Bool {
            let snap = picture {
                $0.channel = channel
                $0.canType = types
                if asks { $0.questions = [question("Which way?", ["Left", "Right"])] }
            }
            let prompt = prompted ? try JSONDecoder().decode(PermissionPrompt.self, from: Data(
                #"{"request_id":"r","session_id":"s-1","tool_name":"Bash"}"#.utf8)) : nil
            return AgentSummary<EmptyView>.showsReply(
                agent: try XCTUnwrap(snap.agents.row(session: "s-1")?.0), category: category,
                prompt: prompt, ask: AskModel.ask(session: "s-1", in: snap))
        }
        XCTAssertFalse(try reply())
        XCTAssertTrue(try reply(types: false), "the channel is the only way to answer")
        XCTAssertFalse(try reply(channel: false, types: false))
        XCTAssertTrue(try reply(asks: false))
        XCTAssertTrue(try reply(asks: false, .sleeping))
        XCTAssertFalse(try reply(asks: false, .running))
        XCTAssertFalse(try reply(asks: false, prompted: true))
    }
}
