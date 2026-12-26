import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The mounted row: the × of a tab asks about that session and no other, a
/// second × moves the question, a refusal is said under a scrolled row, and
/// tabs out of view are counted. Off screen, no daemon, a time limit on every
/// wait.
@MainActor
final class TerminalTabRowTests: XCTestCase {
    private var window: DemoWindow!
    private let desk = TerminalTabDesk()
    private var acted: [String] = []

    override func setUp() async throws {
        _ = NSApplication.shared
        acted = []
    }

    override func tearDown() async throws {
        window?.close()
        window = nil
        DemoWindow.stopAccessibility()
    }

    private func item(_ id: String, closable: Bool = true) -> TerminalTabItem {
        TerminalTabItem(id: id, slug: "vex", face: .working, mark: .working,
                        label: "Tab \(id)", who: "Agent \(id)", spoken: "Tab \(id), working",
                        closable: closable,
                        menu: TerminalTabMenu.items(hasCard: false, renamed: false))
    }

    private func facts(_ id: String) -> TerminalCloseFacts {
        var agent = Agent.stub(sessionId: id)
        agent.canClose = true
        return TerminalCloseFacts(agent: agent, card: nil, permissionOpen: false,
                                  name: "Agent \(id)")
    }

    private func mount(_ items: [TerminalTabItem], width: CGFloat = 900,
                       refusal: TerminalTabRefusal? = nil, selected: String? = "a") {
        let desk = desk
        window = DemoWindow(size: NSSize(width: width, height: 120)) {
            VStack(spacing: 0) {
                TerminalTabRow(items: items, selected: selected, desk: desk,
                               daemonRefusal: refusal,
                               onAction: { [unowned self] id, action in
                                   if action == .close {
                                       desk.press(id, byKey: false, facts: self.facts(id))
                                   }
                               },
                               onConfirm: { [unowned self] in self.confirm($0) })
                Spacer(minLength: 0)
            }
        }
        window.settle(0.5)
    }

    /// The × of the nth tab (from 0): 12 leading, 196 wide, 3 apart, a 20
    /// point × ending 8 from the right, in a 36 point row.
    private func pressCross(_ n: Int) {
        let x = 12 + CGFloat(n) * 199 + 196 - 8 - 10
        window.click(atTopLeft: NSPoint(x: x, y: 20))
        window.settle(0.3)
    }

    private func confirm(_ question: TerminalTabQuestion) {
        desk.confirm(question, name: "?", read: { self.facts(question.tabId) }) { agent, _ in
            self.acted.append(agent.sessionId)
        }
    }

    /// The pop-up's own window, once it holds the keyboard.
    private func popup() throws -> NSWindow {
        PumpWait.until { !(window.window.childWindows ?? []).isEmpty }
        window.settle(0.8)
        let popup = try XCTUnwrap(window.window.childWindows?.last, "the question is a pop-up")
        XCTAssertTrue(PumpWait.until {
            popup.firstResponder != nil && popup.firstResponder !== popup
        }, "the pop-up never took the keyboard")
        return popup
    }

    private func key(_ characters: String, code: UInt16, in popup: NSWindow) throws {
        popup.sendEvent(try XCTUnwrap(NSEvent.keyEvent(
            with: .keyDown, location: .zero, modifierFlags: [],
            timestamp: ProcessInfo.processInfo.systemUptime,
            windowNumber: popup.windowNumber, context: nil, characters: characters,
            charactersIgnoringModifiers: characters, isARepeat: false, keyCode: code)))
        window.settle(0.6)
    }

    /// The answer, by Return in the real pop-up.
    private func answer() throws {
        try key("\r", code: 36, in: popup())
    }

    func testTheCrossOfTheThirdTabAsksAboutTheThirdSessionAndClosesOnlyIt() throws {
        mount([item("a"), item("b"), item("c")])
        pressCross(2)
        XCTAssertEqual(desk.question?.tabId, "c")
        XCTAssertEqual(desk.question?.words.title, "Close Agent c's terminal?")
        XCTAssertEqual(acted, [], "a press on the cross only asks")
        try answer()
        XCTAssertEqual(acted, ["c"])
        XCTAssertNil(desk.question)
    }

    func testAnotherCrossThenReturnClosesTheSecondOneOnly() throws {
        mount([item("a"), item("b"), item("c")])
        pressCross(0)
        XCTAssertEqual(desk.question?.tabId, "a")
        pressCross(1)
        XCTAssertEqual(desk.question?.tabId, "b")
        try answer()
        XCTAssertEqual(acted, ["b"])
    }

    func testATabThatLeavesTakesItsQuestion() {
        mount([item("a"), item("b")])
        desk.press("b", byKey: false, facts: facts("b"))
        window.settle(0.2)
        window.close()
        mount([item("a")])
        XCTAssertNil(desk.question)
    }

    func testEscapeInThePopUpKeepsTheSession() throws {
        mount([item("a"), item("b")])
        pressCross(1)
        window.settle(0.6)
        let popup = try XCTUnwrap(window.window.childWindows?.first, "the question is a pop-up")
        let escape = try XCTUnwrap(NSEvent.keyEvent(
            with: .keyDown, location: .zero, modifierFlags: [], timestamp: 0,
            windowNumber: popup.windowNumber, context: nil, characters: "\u{1b}",
            charactersIgnoringModifiers: "\u{1b}", isARepeat: false, keyCode: 53))
        popup.sendEvent(escape)
        window.settle(0.6)
        XCTAssertNil(desk.question)
        XCTAssertEqual(acted, [])
    }

    func testAClickOutsideClearsTheQuestion() throws {
        mount([item("a"), item("b")])
        pressCross(1)
        // What AppKit does to a transient pop-up on a click elsewhere; an
        // off-screen test application never receives the click itself.
        try popup().performClose(nil)
        XCTAssertTrue(PumpWait.until { desk.question == nil })
        XCTAssertEqual(acted, [])
    }

    func testATabThatEndsUnderItsQuestionSaysNothingWasSent() {
        final class Live: ObservableObject {
            @Published var items: [TerminalTabItem] = []
        }
        struct Row: View {
            @ObservedObject var live: Live
            let desk: TerminalTabDesk
            var body: some View {
                VStack(spacing: 0) {
                    TerminalTabRow(items: live.items, selected: "a", desk: desk)
                    Spacer(minLength: 0)
                }
            }
        }
        let live = Live()
        live.items = [item("a"), item("b")]
        let desk = desk
        window = DemoWindow(size: NSSize(width: 900, height: 120)) {
            Row(live: live, desk: desk)
        }
        window.settle(0.5)
        desk.press("b", byKey: false, facts: facts("b"))
        window.settle(0.3)
        live.items = [item("a")]
        window.settle(0.6)
        XCTAssertNil(desk.question)
        XCTAssertTrue(said().contains(TerminalCloseRule.gone(name: "Agent b")), said())
        desk.forgetRefusal("a")
        window.settle(0.3)
        XCTAssertFalse(said().contains("Nothing was sent"), "cleared at the next press")
    }

    func testATabAlreadyClosingIsNotAskedAgain() {
        var closing = facts("a")
        closing.busy = true
        desk.press("a", byKey: true, facts: closing)
        XCTAssertNil(desk.question)
    }

    func testAPickFromMoreScrollsToTheTab() {
        let ids = ["a", "b", "c", "d", "e"]
        mount(ids.map { item($0) }, width: 500)
        XCTAssertTrue(window.labels().contains("more terminals"))
        desk.reveal("e")
        window.settle(0.8)
        XCTAssertFalse(window.labels().contains("more terminals"), window.labels())
    }

    func testARowMountedScrolledCountsFromWhereItStands() {
        let ids = ["a", "b", "c", "d", "e"]
        mount(ids.map { item($0) }, width: 500, selected: "e")
        window.settle(0.8)
        XCTAssertFalse(window.labels().contains("more terminals"), window.labels())
    }

    /// A line of text answers its words as the value, not the label.
    private func said() -> String {
        window.elements().compactMap { element -> String? in
            let value: (() -> Any?)? = element.accessibilityValue
            return (value?() ?? nil) as? String
        }.joined(separator: " | ")
    }

    func testMainAndTheChiefHaveNoCross() {
        mount([item("a", closable: false), item("b", closable: false)])
        pressCross(0)
        pressCross(1)
        XCTAssertNil(desk.question)
    }

    func testARefusalIsSaidUnderAScrolledRow() {
        let ids = ["a", "b", "c", "d", "e", "f", "g"]
        mount(ids.map { item($0) }, width: 500,
              refusal: TerminalTabRefusal(id: "g", words: "Agent g: a merge is running",
                                          retry: true),
              selected: "g")
        XCTAssertTrue(said().contains("Agent g: a merge is running"), said())
    }

    func testTabsOutOfViewStandBehindMore() {
        let ids = ["a", "b", "c", "d", "e"]
        mount(ids.map { item($0) }, width: 700, selected: nil)
        let labels = window.labels()
        XCTAssertTrue(labels.contains("more terminals"), labels)
        window.close()
        mount([item("a"), item("b")], width: 900)
        XCTAssertFalse(window.labels().contains("more terminals"))
    }
}
