import class SwiftTerm.TerminalView
import SwiftUI
import XCTest
@testable import BobPanel

/// The band in an off-screen window, on the invented day, with a sender that
/// only writes down and a client that is never started.
@MainActor
final class AskBandTests: XCTestCase {
    private final class Desk {
        var sent: [AskWire] = []
        var opened: [String] = []
        var picture = Snapshot()
        /// A send that takes a moment and is refused.
        var refuses = false
        var everywhere = 0
    }

    private var desk = Desk()

    private func presses() -> AskPresses {
        let desk = desk
        return AskPresses(
            seconds: 30, send: {
                desk.sent.append($0)
                guard desk.refuses else { return ActionResult(ok: true, detail: "") }
                try? await Task.sleep(for: .milliseconds(400))
                return ActionResult(ok: false, detail: "The terminal is busy.")
            },
            snapshot: { desk.picture }, track: { _, _ in }, countUndo: { _ in })
    }

    private final class Model: ObservableObject {
        @Published var items: [InboxItem] = []
        @Published var picture = Snapshot()
        @Published var headOnly = false
        @Published var elsewhere = 0
        @Published var link: WindowLink = .live
    }

    private struct Page: View {
        @ObservedObject var model: Model
        let state: AskBandState
        let presses: AskPresses
        var everywhere: () -> Void = {}
        var body: some View {
            ScrollView {
                AskBand(items: model.items, elsewhere: model.elsewhere,
                        project: ProjectScopePicker(selected: ["a"], names: ["a", "b"],
                                                    allNames: ["a", "b"]) { _ in },
                        snapshot: model.picture, link: model.link, working: 4,
                        nextFinish: 720, headOnly: model.headOnly, state: state,
                        presses: presses, onOpen: { _ in }, onBoard: {}, onNext: {},
                        onAll: {}, onEverywhere: everywhere)
                    .padding(DashboardDense.pagePad)
            }
            .background(Look.canvas)
        }
    }

    private struct Stage {
        let window: DemoWindow
        let model: Model
        let state: AskBandState
        let presses: AskPresses
    }

    private func stage(_ items: [InboxItem], size: NSSize = NSSize(width: 1000, height: 700),
                       elsewhere: Int = 0) throws -> Stage {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        desk = Desk()
        desk.picture = try AskFixtures.snapshot()
        let model = Model()
        model.items = items
        model.picture = desk.picture
        model.elsewhere = elsewhere
        let state = AskBandState()
        let held = presses()
        let desk = desk
        let window = DemoWindow(size: size) {
            Page(model: model, state: state, presses: held,
                 everywhere: { desk.everywhere += 1 })
        }
        window.settle(0.3)
        return Stage(window: window, model: model, state: state, presses: held)
    }

    private func key(_ characters: String, code: UInt16, repeating: Bool = false,
                     in stage: Stage) {
        guard let event = NSEvent.keyEvent(
            with: .keyDown, location: .zero, modifierFlags: [],
            timestamp: ProcessInfo.processInfo.systemUptime,
            windowNumber: stage.window.window.windowNumber, context: nil,
            characters: characters, charactersIgnoringModifiers: characters,
            isARepeat: repeating, keyCode: code) else { return XCTFail("no event") }
        stage.window.window.sendEvent(event)
        stage.window.settle(0.1)
    }

    private func ret(_ stage: Stage, repeating: Bool = false) {
        key("\r", code: 36, repeating: repeating, in: stage)
    }

    private func escape(_ stage: Stage) { key("\u{1B}", code: 53, in: stage) }

    private func keyboardTaken(_ stage: Stage) {
        PumpWait.until { stage.state.holding }
    }

    func testReturnAtLaunchHoldsTheRecommendedAnswerOnce() throws {
        let stage = try stage([AskFixtures.question, AskFixtures.permission,
                               AskFixtures.check])
        defer { stage.window.window.close() }
        keyboardTaken(stage)
        XCTAssertTrue(stage.state.holding, "the question takes the keyboard")
        stage.window.settle(0.5)
        ret(stage, repeating: true)
        XCTAssertEqual(stage.presses.held.count, 0, "a held-down Return does nothing")
        ret(stage)
        XCTAssertEqual(stage.presses.held.map(\.words), ["You answered: Open-Meteo"])
        stage.window.settle(0.3)
        XCTAssertTrue(stage.state.holding, "the held card keeps the keyboard")
        ret(stage)
        escape(stage)
        escape(stage)
        ret(stage)
        XCTAssertEqual(stage.presses.held.count, 1)
        XCTAssertEqual(desk.sent, [])
    }

    /// A key already going down when the card appeared decides nothing.
    func testNoKeyActsInTheFirstMomentOnScreen() throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        desk = Desk()
        desk.picture = try AskFixtures.snapshot()
        let held = presses()
        let ask = AskModel.asks([AskFixtures.question], in: desk.picture)[0]
        let state = AskBandState()
        let window = DemoWindow(size: NSSize(width: 500, height: 500)) {
            AskCard(ask: ask, from: .band, wantsKeys: true, guardSeconds: 30,
                    onHold: { state.hold(AskBandState.Target(ask), $0) }, presses: held)
        }
        defer { window.window.close() }
        window.settle(0.3)
        let stage = Stage(window: window, model: Model(), state: state, presses: held)
        keyboardTaken(stage)
        XCTAssertTrue(state.holding)
        ret(stage)
        key("1", code: 18, in: stage)
        XCTAssertEqual(held.held.count, 0)
    }

    func testAPermissionAloneTakesNoKeyUntilItIsGiven() throws {
        let stage = try stage([AskFixtures.permission])
        defer { stage.window.window.close() }
        stage.window.settle(0.7)
        XCTAssertFalse(stage.state.holding)
        ret(stage)
        escape(stage)
        XCTAssertEqual(stage.presses.held.count, 0)
        XCTAssertTrue(stage.state.next(), "⌘J gives it the keyboard")
        keyboardTaken(stage)
        stage.window.settle(0.6)
        ret(stage)
        XCTAssertEqual(stage.presses.held.map(\.words), ["You allowed: run a command"])
    }

    func testALaterQuestionTakesNoKeyboard() throws {
        let stage = try stage([AskFixtures.permission])
        defer { stage.window.window.close() }
        stage.model.items = [AskFixtures.permission, AskFixtures.question]
        stage.window.settle(0.7)
        XCTAssertFalse(stage.state.holding)
        ret(stage)
        XCTAssertEqual(stage.presses.held.count, 0)
    }

    private func newQuestion(_ id: String) throws -> Snapshot {
        try AskFixtures.snapshot {
            AskFixtures.editAgent(&$0, "cipher-1") { row in
                var question = row["question"] as? [String: Any] ?? [:]
                question["id"] = id
                row["question"] = question
            }
        }
    }

    func testAQuestionArrivingAfterAnEmptyFirstPictureTakesNoKeyboard() throws {
        let stage = try stage([])
        defer { stage.window.window.close() }
        stage.model.items = [AskFixtures.question]
        stage.window.settle(0.8)
        XCTAssertFalse(stage.state.holding)
        ret(stage)
        XCTAssertEqual(stage.presses.held.count, 0)
    }

    func testAPageOpenedWithTheMapExpandedNeverTakesTheKeyboard() throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        desk = Desk()
        desk.picture = try AskFixtures.snapshot()
        let model = Model()
        model.items = [AskFixtures.permission]
        model.picture = desk.picture
        model.headOnly = true
        let state = AskBandState()
        let held = presses()
        let window = DemoWindow(size: NSSize(width: 1000, height: 700)) {
            Page(model: model, state: state, presses: held)
        }
        defer { window.window.close() }
        window.settle(0.3)
        model.headOnly = false
        window.settle(0.3)
        model.items = [AskFixtures.permission, AskFixtures.question]
        window.settle(0.8)
        XCTAssertFalse(state.holding)
        ret(Stage(window: window, model: model, state: state, presses: held))
        XCTAssertEqual(held.held.count, 0)
    }

    func testAQuestionReplacedInPlaceInheritsNoKeyboardOrMark() throws {
        let stage = try stage([AskFixtures.question])
        defer { stage.window.window.close() }
        keyboardTaken(stage)
        stage.window.settle(0.6)
        key("2", code: 19, in: stage)
        desk.picture = try newQuestion("q-next")
        stage.model.picture = desk.picture
        stage.window.settle(0.8)
        XCTAssertFalse(stage.state.holding)
        ret(stage)
        XCTAssertEqual(stage.presses.held.count, 0)
        XCTAssertEqual(desk.sent, [])
    }

    func testACardWithSomethingToSayIsNeverCut() throws {
        let picture = try AskFixtures.snapshot()
        let items = [AskFixtures.question, AskFixtures.permission, AskFixtures.check]
            + (0..<3).map {
                AskFixtures.item(.decision, "Pick \($0)", card: "c-pick-\($0)", since: 500)
            }
        let asks = AskModel.asks(items, in: picture)
        let last = try XCTUnwrap(asks.last)
        let shown = AskBandRules.shown(asks) { $0.id == last.id }
        XCTAssertEqual(shown.map(\.id), asks.prefix(3).map(\.id) + [last.id])
        XCTAssertEqual(AskBandRules.shown(asks) { _ in false }.count, 4)
    }

    func testNextStopsAfterTheLastCard() throws {
        let asks = AskModel.asks([AskFixtures.question, AskFixtures.permission],
                                 in: try AskFixtures.snapshot())
        let state = AskBandState()
        state.targets = asks.map(AskBandState.Target.init)
        state.hold(state.targets[1], true)
        XCTAssertFalse(state.next(), "⌘J goes on to the rest of what waits")
    }

    func testAnAnsweredCardIsNotWhereNextGoes() throws {
        let stage = try stage([AskFixtures.question, AskFixtures.permission])
        defer { stage.window.window.close() }
        keyboardTaken(stage)
        // A click: the card gives no keyboard to the wait.
        stage.window.window.makeFirstResponder(nil)
        stage.window.settle(0.2)
        let ask = AskModel.asks([AskFixtures.question], in: desk.picture)[0]
        stage.presses.answer(ask, option: 0, from: .band, byKey: false)
        stage.window.settle(0.3)
        XCTAssertTrue(stage.state.next())
        keyboardTaken(stage)
        stage.window.settle(0.6)
        ret(stage)
        XCTAssertEqual(stage.presses.held.map(\.words).last, "You allowed: run a command")
    }

    func testLettingTheFirstResponderGoLetsTheCardGo() throws {
        let stage = try stage([AskFixtures.question])
        defer { stage.window.window.close() }
        keyboardTaken(stage)
        XCTAssertTrue(AskBandState.keyboardHeld, "what the window reads on hide")
        stage.window.window.makeFirstResponder(nil)
        stage.window.settle(0.3)
        XCTAssertFalse(stage.state.holding)
        XCTAssertFalse(AskBandState.keyboardHeld)
    }

    func testEscapeLetsGoAndReturnThenDoesNothing() throws {
        let stage = try stage([AskFixtures.question])
        defer { stage.window.window.close() }
        keyboardTaken(stage)
        stage.window.settle(0.6)
        escape(stage)
        stage.window.settle(0.2)
        XCTAssertFalse(stage.state.holding)
        ret(stage)
        XCTAssertEqual(stage.presses.held.count, 0)
    }

    func testAClickOnACardThatTakesNoKeysGivesItNone() throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        desk = Desk()
        desk.picture = try AskFixtures.snapshot()
        let held = presses()
        let ask = AskModel.asks([AskFixtures.question], in: desk.picture)[0]
        let state = AskBandState()
        let size = NSSize(width: 500, height: 500)
        let window = DemoWindow(size: size) {
            AskCard(ask: ask, from: .list, keyboard: false, guardSeconds: 0,
                    onHold: { state.hold(AskBandState.Target(ask), $0) }, presses: held)
        }
        defer { window.window.close() }
        window.settle(0.3)
        // The card's own margin, clear of every button.
        for type in [NSEvent.EventType.leftMouseDown, .leftMouseUp] {
            let event = try XCTUnwrap(NSEvent.mouseEvent(
                with: type, location: NSPoint(x: 5, y: size.height - 30), modifierFlags: [],
                timestamp: ProcessInfo.processInfo.systemUptime,
                windowNumber: window.window.windowNumber, context: nil,
                eventNumber: 0, clickCount: 1, pressure: 1))
            window.window.sendEvent(event)
        }
        window.settle(0.3)
        XCTAssertFalse(state.holding)
        ret(Stage(window: window, model: Model(), state: state, presses: held))
        XCTAssertEqual(held.held.count, 0)
    }

    func testTheHeadCountsWhatNeedsYouCounts() throws {
        let picture = try AskFixtures.snapshot()
        let rows = picture.agents.waiting.map { SectionRow(agent: $0, category: .waiting) }
        let needs = NeedsYou.build(rows: rows, prompts: picture.permissions,
                                   cards: picture.board.cards, fleet: picture.agents)
        XCTAssertGreaterThan(needs.count, 0)
        XCTAssertEqual(AskModel.asks(needs.items, in: picture).count, needs.count)
        XCTAssertEqual(AskBandRules.headline(count: needs.count, silent: false),
                       AskRules.headline(count: needs.count, offline: false))
    }

    func testNothingIsCalledQuietBeforeThePictureOrWhileSilent() {
        func page(_ loading: Bool, _ silent: Bool) -> AskBandRules.Page {
            AskBandRules.page(loading: loading, silent: silent, count: 0, cards: 0,
                              elsewhere: 0)
        }
        XCTAssertEqual(page(true, false), .loading)
        XCTAssertEqual(page(false, true), .waiting)
        XCTAssertEqual(page(false, false), .quiet)
    }

    /// Where the elements saying `words` stand, in screen points.
    private func frames(_ words: String, in window: DemoWindow) -> [NSRect] {
        let enhanced = NSAccessibility.Attribute(rawValue: "AXEnhancedUserInterface")
        NSApp.accessibilitySetValue(true, forAttribute: enhanced)
        addTeardownBlock { @MainActor in
            NSApp.accessibilitySetValue(false, forAttribute: enhanced)
        }
        PumpWait.turn(0.5)
        var queue: [AnyObject] = [window.host]
        var found: [NSRect] = []
        var seen = 0
        while !queue.isEmpty, seen < 20_000 {
            let element = queue.removeFirst()
            seen += 1
            // Read as objects: a menu button answers with attributed text,
            // which is not the `String` the accessor's type promises.
            let said = ["accessibilityLabel", "accessibilityTitle"]
                .compactMap { name -> String? in
                    let selector = NSSelectorFromString(name)
                    guard let object = element as? NSObject, object.responds(to: selector)
                    else { return nil }
                    let value = object.perform(selector)?.takeUnretainedValue()
                    return (value as? NSAttributedString)?.string ?? value as? String
                }
                .joined(separator: " ")
            if said.contains(words),
               let frame = (element as? NSAccessibilityElementProtocol)?.accessibilityFrame() {
                found.append(frame)
            }
            queue += (element.accessibilityChildren?() ?? nil ?? []).map { $0 as AnyObject }
        }
        return found
    }

    /// A real click in the middle of the first element saying `words`.
    private func click(_ words: String, in window: DemoWindow) throws {
        let frame = try XCTUnwrap(frames(words, in: window).first, "nothing says \(words)")
        let point = window.window.convertPoint(
            fromScreen: NSPoint(x: frame.midX, y: frame.midY))
        for type in [NSEvent.EventType.leftMouseDown, .leftMouseUp] {
            let event = try XCTUnwrap(NSEvent.mouseEvent(
                with: type, location: point, modifierFlags: [],
                timestamp: ProcessInfo.processInfo.systemUptime,
                windowNumber: window.window.windowNumber, context: nil,
                eventNumber: 0, clickCount: 1, pressure: 1))
            window.window.sendEvent(event)
        }
        window.settle(0.3)
    }

    func testMoreElsewhereIsSaidAndGoesBackToAll() throws {
        let stage = try stage([], elsewhere: 2)
        defer { stage.window.window.close() }
        XCTAssertFalse(frames("Project", in: stage.window).isEmpty, "the switch is spoken")
        try click("Show all projects, 2 more waiting", in: stage.window)
        XCTAssertEqual(desk.everywhere, 1)
    }

    func testAClickOnAnAnswerOfACardThatTakesNoKeysGivesItNone() throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        desk = Desk()
        desk.picture = try AskFixtures.snapshot()
        let held = presses()
        let ask = AskModel.asks([AskFixtures.question], in: desk.picture)[0]
        let state = AskBandState()
        let window = DemoWindow(size: NSSize(width: 500, height: 500)) {
            AskCard(ask: ask, from: .list, keyboard: false, guardSeconds: 0,
                    onHold: { state.hold(AskBandState.Target(ask), $0) }, presses: held)
        }
        defer { window.window.close() }
        window.settle(0.3)
        try click("WeatherKit", in: window)
        XCTAssertEqual(held.held.map(\.words), ["You answered: WeatherKit"])
        XCTAssertFalse(state.holding)
        ret(Stage(window: window, model: Model(), state: state, presses: held))
        XCTAssertEqual(held.held.count, 1)
    }

    func testAGoneGhostIsNotWhereNextGoes() throws {
        let stage = try stage([AskFixtures.question, AskFixtures.permission])
        defer { stage.window.window.close() }
        keyboardTaken(stage)
        stage.window.window.makeFirstResponder(nil)
        stage.window.settle(0.2)
        let permission = AskModel.asks([AskFixtures.permission], in: desk.picture)[0]
        stage.presses.permit(permission, allow: true, from: .band, byKey: false)
        desk.picture = try AskFixtures.snapshot { $0["permissions"] = [[String: Any]]() }
        stage.presses.flush()
        stage.model.picture = desk.picture
        stage.model.items = [AskFixtures.question]
        stage.window.settle(0.4)
        XCTAssertEqual(stage.presses.state(of: permission),
                       .refused(AskRules.answeredAlready))
        XCTAssertTrue(stage.state.next())
        keyboardTaken(stage)
        XCTAssertTrue(stage.state.holding)
        XCTAssertFalse(stage.state.next(), "⌘J is not swallowed by the ghost")
    }

    /// Two permissions of one session share their entry's id: the one that is
    /// gone keeps its words and offers no Allow beside the one that waits.
    func testAGonePermissionOffersNoAllowInTheList() throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        desk = Desk()
        desk.picture = try AskFixtures.snapshot()
        let held = presses()
        let gone = AskModel.asks([AskFixtures.permission], in: desk.picture)[0]
        held.permit(gone, allow: true, from: .list, byKey: false)
        desk.picture = try AskFixtures.snapshot { picture in
            var prompts = picture["permissions"] as? [[String: Any]] ?? []
            prompts[0]["request_id"] = "r-next"
            picture["permissions"] = prompts
        }
        held.flush()
        XCTAssertEqual(held.state(of: gone), .refused(AskRules.answeredAlready))
        let picture = desk.picture
        XCTAssertEqual(AskModel.asks([AskFixtures.permission], in: picture)[0].id,
                       .permission(request: "r-next"))
        let window = DemoWindow(size: NSSize(width: NeedsYouList.width, height: 462)) {
            NeedsYouList(needs: NeedsYou(items: [AskFixtures.permission]),
                         agents: picture.agents, open: { _ in }, close: {},
                         snapshot: picture, presses: held)
        }
        defer { window.window.close() }
        window.settle(0.3)
        XCTAssertFalse(frames("Put away", in: window).isEmpty, "the gone one is drawn")
        XCTAssertEqual(frames("Allow", in: window).count, 1)
    }

    /// The entry of a session whose ask went is another one: its Dismiss does
    /// not stand on the card that only says what happened.
    func testACardThatHasLeftOffersNoDismiss() throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        desk = Desk()
        desk.picture = try AskFixtures.snapshot()
        let ask = AskModel.asks([AskFixtures.permission], in: desk.picture)[0]
        for live in [true, false] {
            let held = presses()
            let window = DemoWindow(size: NSSize(width: 500, height: 400)) {
                AskCard(ask: ask, from: .band, live: live,
                        dismiss: AnyView(NeedsDismissButton(title: "Ledger") {}),
                        presses: held)
            }
            defer { window.window.close() }
            window.settle(0.3)
            XCTAssertEqual(frames("Dismiss", in: window).isEmpty, !live, "live \(live)")
        }
    }

    func testTheOpenLeadIsDrawnHoweverManyOthersSpeak() throws {
        let picture = try AskFixtures.snapshot()
        let items = [AskFixtures.question]
            + (0..<5).map {
                AskFixtures.item(.decision, "Pick \($0)", card: "c-pick-\($0)", since: 500)
            }
        let asks = AskModel.asks(items, in: picture)
        let shown = AskBandRules.shown(asks) { $0.id != asks[0].id }
        XCTAssertEqual(shown.map(\.id), asks.map(\.id))
    }

    private func reopen(_ stage: Stage) {
        stage.state.putAway()
        stage.window.window.makeFirstResponder(nil)
        stage.window.settle(0.3)
        stage.state.comeBack()
    }

    func testAReopenedWindowOffersTheKeyboardAgainBehindItsGuard() throws {
        let stage = try stage([AskFixtures.question])
        defer { stage.window.window.close() }
        keyboardTaken(stage)
        stage.window.settle(0.6)
        reopen(stage)
        keyboardTaken(stage)
        XCTAssertTrue(stage.state.holding, "the question takes the keyboard again")
        // A slow machine can get here after the guard has passed.
        let early = Date().timeIntervalSince(stage.state.reopenedAt) < 0.4
        ret(stage)
        if early {
            XCTAssertEqual(stage.presses.held.count, 0, "a stray Return at reopen")
        }
        stage.window.settle(0.6)
        ret(stage)
        XCTAssertEqual(stage.presses.held.map(\.words), ["You answered: Open-Meteo"])
    }

    func testAReopenedWindowNeverGivesAPermissionTheKeyboard() throws {
        let stage = try stage([AskFixtures.permission])
        defer { stage.window.window.close() }
        stage.window.settle(0.6)
        reopen(stage)
        stage.window.settle(0.8)
        XCTAssertFalse(stage.state.holding)
    }

    /// The Lead Agents' terminal stands beside the Dashboard, and its view is
    /// no `NSText`.
    func testACaretInAFieldOrATerminalIsSomeoneTyping() {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let window = NSWindow(contentRect: NSRect(x: -20_000, y: -20_000, width: 400, height: 300),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        defer { window.close() }
        let content = NSView(frame: NSRect(x: 0, y: 0, width: 400, height: 300))
        let terminal = TerminalView(frame: content.bounds)
        let words = NSTextView(frame: NSRect(x: 0, y: 0, width: 100, height: 20))
        content.addSubview(terminal)
        content.addSubview(words)
        window.contentView = content
        XCTAssertFalse(AskBandRules.someoneTypes(in: nil))
        XCTAssertFalse(AskBandRules.someoneTypes(in: window))
        XCTAssertTrue(window.makeFirstResponder(terminal))
        XCTAssertTrue(AskBandRules.someoneTypes(in: window))
        XCTAssertTrue(window.makeFirstResponder(words))
        XCTAssertTrue(AskBandRules.someoneTypes(in: window))
    }

    func testAWindowOnlyCoveredIsOfferedNothingAgain() throws {
        let stage = try stage([AskFixtures.question])
        defer { stage.window.window.close() }
        keyboardTaken(stage)
        // Covered: the responder is let go, and nothing was put away.
        stage.window.window.makeFirstResponder(nil)
        stage.state.comeBack()
        stage.window.settle(0.8)
        XCTAssertFalse(stage.state.holding)
    }

    func testARefusalAfterTheKeyedAnswerLeavesNoStaleHold() throws {
        let stage = try stage([AskFixtures.question])
        defer { stage.window.window.close() }
        keyboardTaken(stage)
        stage.window.settle(0.6)
        desk.refuses = true
        ret(stage)
        XCTAssertEqual(stage.presses.held.count, 1)
        stage.presses.flush()
        stage.window.settle(1.0)
        let ask = AskModel.asks([AskFixtures.question], in: desk.picture)[0]
        XCTAssertEqual(stage.presses.state(of: ask), .refused("The terminal is busy."))
        XCTAssertFalse(stage.state.holding)
    }

    func testTheExpandedMapKeepsTheHeadLineAlone() throws {
        let stage = try stage([AskFixtures.question])
        defer { stage.window.window.close() }
        keyboardTaken(stage)
        stage.model.headOnly = true
        stage.window.settle(0.7)
        XCTAssertEqual(stage.state.targets, [])
        XCTAssertFalse(stage.state.holding)
        ret(stage)
        XCTAssertEqual(stage.presses.held.count, 0)
    }

    func testTheOldestAnswerableAskLeadsAndTheOrderHolds() throws {
        let picture = try AskFixtures.snapshot()
        let items = [AskFixtures.check, AskFixtures.permission, AskFixtures.question]
        let asks = AskModel.asks(items, in: picture)
        let wires = Dictionary(uniqueKeysWithValues: items.map { ($0.id, $0.wire) })
        let arranged = AskBandRules.arranged(asks) { wires[$0.itemID] ?? .waiting }
        XCTAssertEqual(arranged.first?.itemID, AskFixtures.question.id)
        let order = [asks[1].id, asks[0].id]
        XCTAssertEqual(AskBandRules.frozen(asks, order: order).map(\.id),
                       [asks[1].id, asks[0].id, asks[2].id])
    }

    func testTheWords() throws {
        XCTAssertEqual(AskBandRules.headline(count: 3, silent: false), "3 things need you")
        XCTAssertEqual(AskBandRules.headline(count: 0, silent: true),
                       "Dark Army is not answering")
        XCTAssertEqual(AskBandRules.quietLine(working: 4, nextFinish: 720),
                       "Nothing needs you · 4 agents working, "
                       + "the next one finishes in about 12 min")
        XCTAssertEqual(AskBandRules.quietLine(working: 4, nextFinish: 0),
                       "Nothing needs you · 4 agents working")
        XCTAssertEqual(AskBandRules.nextFinish(try AskFixtures.snapshot().board.cards), 720)
        XCTAssertEqual(AskBandRules.headline(count: 0, silent: false, elsewhere: 2),
                       "Nothing needs you here")
        XCTAssertEqual(AskBandRules.headline(count: 0, silent: true, elsewhere: 2),
                       "Dark Army is not answering")
        XCTAssertEqual(AskBandRules.elsewhereTitle(count: 0, elsewhere: 1),
                       "1 waiting in another project")
        XCTAssertEqual(AskBandRules.elsewhereTitle(count: 0, elsewhere: 2),
                       "2 waiting in other projects")
        XCTAssertEqual(AskBandRules.elsewhereTitle(count: 1, elsewhere: 2), "+2 elsewhere")
        // "cards" is a project only the cards know: listed nowhere in the menu.
        func picker(_ selected: Set<String>,
                    all: [String] = ["a", "b", "cards"]) -> ProjectScopePicker {
            ProjectScopePicker(selected: selected, names: ["a", "b"], allNames: all) { _ in }
        }
        func rows(_ selected: Set<String>) -> [String] {
            picker(selected).rows.map { $0.ticked ? "[\($0.title)]" : $0.title }
        }
        XCTAssertEqual(rows(["a"]), ["All projects", "[a]", "b"])
        XCTAssertEqual(picker(["a"], all: ["a"]).label, "a")
        XCTAssertEqual(picker(["a"], all: ["a"]).rows.map(\.ticked), [false, true, false])
        XCTAssertEqual(rows(["a", "b"]), ["All projects", "[a]", "[b]"])
        XCTAssertEqual(picker(["a", "b"]).label, "2 projects")
        XCTAssertEqual(rows(["a", "b", "cards"]), ["[All projects]", "[a]", "[b]", "[cards]"])
        XCTAssertEqual(picker(["a", "b", "cards"]).label, "All projects")
        XCTAssertEqual(rows(["gone"]), ["All projects", "a", "b", "[gone]"])
        // "Other" is a pile of its own, never All: its row picks "", All picks nil.
        XCTAssertEqual(rows([""]), ["All projects", "a", "b", "[Other]"])
        XCTAssertEqual(picker([""]).label, "Other")
        XCTAssertEqual(picker([""]).rows.map(\.name), [nil, "a", "b", ""])
    }

    func testACardWithoutTheKeyboardIgnoresKeys() throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        desk = Desk()
        desk.picture = try AskFixtures.snapshot()
        let held = presses()
        let ask = AskModel.asks([AskFixtures.question], in: desk.picture)[0]
        let window = DemoWindow(size: NSSize(width: 500, height: 500)) {
            AskCard(ask: ask, from: .list, keyboard: false, guardSeconds: 0, presses: held)
        }
        defer { window.window.close() }
        window.settle(0.3)
        let stage = Stage(window: window, model: Model(), state: AskBandState(),
                          presses: held)
        key("1", code: 18, in: stage)
        ret(stage)
        XCTAssertEqual(held.held.count, 0)
    }

    /// Nothing of the band stands outside the pane, at every size the window
    /// takes and with long names.
    func testTheCardsStayInsideThePane() throws {
        let long = try XCTUnwrap(AskFixtures.file()["long_name"] as? String)
        let scales = PanelScale.steps.map { PanelScale.factor($0.percent) }
        for width in [720.0, 860.0, 1200.0].flatMap({ window in scales.map { window / $0 } }) {
            let picture = try AskFixtures.snapshot {
                AskFixtures.editAgent(&$0, "cipher-1") { $0["project"] = long }
            }
            let band = AskBand(
                items: [AskFixtures.question, AskFixtures.permission, AskFixtures.check],
                elsewhere: 2,
                project: ProjectScopePicker(selected: [long], names: [long],
                                            allNames: [long]) { _ in },
                snapshot: picture, state: AskBandState(), presses: presses(),
                onOpen: { _ in }, onBoard: {}, onNext: {}, onAll: {}, onEverywhere: {})
            let host = NSHostingController(rootView: band)
            let size = host.sizeThatFits(in: CGSize(width: width, height: 4000))
            XCTAssertLessThanOrEqual(size.width, width + 1, "at \(width)")
        }
    }
}
