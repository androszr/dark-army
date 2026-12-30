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

    func testStepsNeedAPickAndSendOneGroupPerPart() throws {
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

        // The marks outlive the Send (Undo, a refusal) until it is taken.
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let snap = picture {
            $0.canType = true
            $0.questions = parts
        }
        let ask = try XCTUnwrap(AskModel.ask(session: "s-1", in: snap))
        let marks = AskSteps(at: 2, picks: [0: [1], 1: [0]])
        AskStepsKept.byProof[ask.proof] = marks
        let presses = AskPresses(seconds: 30,
                                 send: { _ in ActionResult(ok: true, detail: "") },
                                 snapshot: { snap }, track: { _, _ in }, countUndo: { _ in })
        let window = DemoWindow(size: NSSize(width: 500, height: 500)) {
            AgentAskView(ask: ask, from: .agent, parts: parts, keyboard: false,
                         presses: presses)
        }
        defer { window.window.close(); DemoWindow.stopAccessibility() }
        var send: AnyObject?
        XCTAssertTrue(window.comes {
            send = window.elements().first { ($0.accessibilityLabel?() ?? nil) == "Send" }
            return send != nil
        }, "no Send on the read-back")
        _ = send?.accessibilityPerformPress?()
        XCTAssertEqual(presses.held.count, 1)
        XCTAssertEqual(AskStepsKept.byProof[ask.proof], marks, "cleared while only held")
        presses.flush()
        XCTAssertTrue(PumpWait.until { AskStepsKept.byProof[ask.proof] == nil })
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
        DemoWindow.stayAwake()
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
        // The question takes no key in its first half second on screen.
        PumpWait.turn(0.51)
        for (characters, code) in [("2", UInt16(19)), ("\r", 36), ("\r", 36)] {
            let event = try XCTUnwrap(NSEvent.keyEvent(
                with: .keyDown, location: .zero, modifierFlags: [],
                timestamp: ProcessInfo.processInfo.systemUptime,
                windowNumber: window.window.windowNumber, context: nil,
                characters: characters, charactersIgnoringModifiers: characters,
                isARepeat: false, keyCode: code))
            window.window.sendEvent(event)
            PumpWait.turn(0.02)
            window.host.layoutSubtreeIfNeeded()
        }
        PumpWait.quiet(host: window.host) { presses.held.map(\.words) }
        XCTAssertEqual(presses.held.map(\.words), ["You answered: Right"])
        XCTAssertEqual(sent, 0)
    }
}
