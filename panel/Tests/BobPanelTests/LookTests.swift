import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The new look's rules, colours, keys, held presses and window, as the
/// person meets them on the New look page.
final class LookTests: XCTestCase {

    // MARK: - solid or glass

    func testEveryReasonToBeSolidMakesItSolid() {
        for bits in 0..<32 {
            let glass = bits & 1 == 0
            let transparency = bits & 2 != 0
            let contrast = bits & 4 != 0
            let classic = bits & 8 != 0
            let forced = bits & 16 != 0
            XCTAssertEqual(
                LookRules.solid(systemHasGlass: glass, reduceTransparency: transparency,
                                moreContrast: contrast, classic: classic, forced: forced),
                !glass || transparency || contrast || classic || forced, "\(bits)")
        }
    }

    // MARK: - colours and type

    private func hex(_ color: Color) -> UInt32 {
        let c = NSColor(color).usingColorSpace(.sRGB)!
        return (UInt32((c.redComponent * 255).rounded()) << 16)
            | (UInt32((c.greenComponent * 255).rounded()) << 8)
            | UInt32((c.blueComponent * 255).rounded())
    }

    func testEveryColourHasItsFourSets() {
        XCTAssertEqual(Look.swatches.count, 27)
        for (name, colour) in Look.swatches {
            for (scheme, more, value) in [
                (ColorScheme.dark, false, colour.dark), (.light, false, colour.light),
                (.dark, true, colour.darkContrast), (.light, true, colour.lightContrast),
            ] {
                let drawn = colour.color(scheme, moreContrast: more)
                XCTAssertEqual(hex(drawn), value.hex, name)
                XCTAssertEqual(Double(NSColor(drawn).usingColorSpace(.sRGB)!.alphaComponent),
                               Double(value.percent) / 100, accuracy: 0.01, name)
            }
        }
    }

    func testNoTypeIsSmallerThanElevenPoints() {
        XCTAssertEqual(LookType.allCases.map(\.size), [22, 17, 15, 13, 12, 11])
    }

    // MARK: - the question card's keys

    func testADigitMarksOnlyAnOptionThatExists() {
        XCTAssertEqual(LookDesk.mark("1", count: 3), 0)
        XCTAssertEqual(LookDesk.mark("3", count: 3), 2)
        XCTAssertNil(LookDesk.mark("4", count: 3))
        XCTAssertNil(LookDesk.mark("0", count: 3))
        XCTAssertNil(LookDesk.mark("a", count: 3))
        XCTAssertNil(LookDesk.mark("1", count: 0))
        XCTAssertEqual(LookDesk.mark("9", count: 12), 8)
    }

    func testReturnSendsTheMarkThenTheRecommendationThenNothing() {
        XCTAssertEqual(LookDesk.toSend(marked: 1, recommended: 0), 1)
        XCTAssertEqual(LookDesk.toSend(marked: nil, recommended: 0), 0)
        XCTAssertNil(LookDesk.toSend(marked: nil, recommended: nil))
    }

    func testCommandZIsTheFieldsWhileSomebodyTypes() {
        XCTAssertTrue(LookDesk.undoTakesCommandZ(typing: false))
        XCTAssertFalse(LookDesk.undoTakesCommandZ(typing: true))
    }

    func testDeleteTakesTheLastTokenOnlyFromAnEmptyField() {
        XCTAssertEqual(LookDesk.tokensAfterDelete(text: "", tokens: ["a", "b"]), ["a"])
        XCTAssertNil(LookDesk.tokensAfterDelete(text: "x", tokens: ["a"]))
        XCTAssertNil(LookDesk.tokensAfterDelete(text: "", tokens: [String]()))
    }

    func testAlwaysDarkWinsOverALightMac() {
        XCTAssertTrue(LookDesk.opensDark(alwaysDark: true, systemDark: false))
        XCTAssertTrue(LookDesk.opensDark(alwaysDark: true, systemDark: true))
        XCTAssertTrue(LookDesk.opensDark(alwaysDark: false, systemDark: true))
        XCTAssertFalse(LookDesk.opensDark(alwaysDark: false, systemDark: false))
    }

    func testTheCountedWordsReadAsThePhonesDo() {
        XCTAssertEqual(LookWords.needYou(3), "3 need you")
        XCTAssertEqual(LookWords.needYou(1), "1 needs you")
        XCTAssertEqual(LookWords.needYou(0), "All clear")
        XCTAssertEqual(LookWords.undoLeft(5), "5 seconds to undo")
        XCTAssertEqual(LookWords.undoLeft(1), "1 second to undo")
    }

    func testThePillIsCoralOnlyWhileSomebodyWaits() {
        XCTAssertEqual(LookPill(kind: .needsYou(3)) {}.tint, .needsYou)
        XCTAssertEqual(LookPill(kind: .needsYou(0)) {}.tint, .clear)
        XCTAssertEqual(LookPill(kind: .needsYou(0)) {}.words, "All clear")
        XCTAssertEqual(LookPill(kind: .notAnswering("As of 12 min ago")) {}.tint, .clear)
        XCTAssertEqual(LookPill(kind: .clear) {}.tint, .clear)
    }

    func testOnlyTheFirstRecommendedOptionIsFilled() {
        let options = [LookOption(id: "a", label: "A", detail: "", recommended: false),
                       LookOption(id: "b", label: "B", detail: "", recommended: true),
                       LookOption(id: "c", label: "C", detail: "", recommended: true)]
        XCTAssertEqual(options.map { LookOptionButton.look(of: $0, in: options, chosen: nil) },
                       [.plain, .filled, .plain])
        XCTAssertEqual(options.map { LookOptionButton.look(of: $0, in: options, chosen: "a") },
                       [.chosen, .steppedBack, .steppedBack])
    }

    /// Typed at the card as a person would: 2 marks, Return sends the mark.
    @MainActor
    func testTwoThenReturnSendsTheSecondAnswer() throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        final class Picked { var ids: [String] = [] }
        let picked = Picked()
        let window = DemoWindow(size: NSSize(width: 560, height: 520)) {
            LookQuestionCard(face: "cipher", who: "Cipher asks", place: "pocket-weather",
                             question: "Which first?", options: NewLookState.answers,
                             focusOnAppear: true, pick: { picked.ids.append($0.id) })
        }
        defer { window.close() }
        try holdsKeys(window.window)
        func type(_ characters: String, code: UInt16) {
            guard let event = NSEvent.keyEvent(
                with: .keyDown, location: .zero, modifierFlags: [],
                timestamp: ProcessInfo.processInfo.systemUptime,
                windowNumber: window.window.windowNumber, context: nil,
                characters: characters, charactersIgnoringModifiers: characters,
                isARepeat: false, keyCode: code) else { return XCTFail("no event") }
            window.window.sendEvent(event)
            window.settle(0.2)
        }
        type("2", code: 19)
        XCTAssertEqual(picked.ids, [], "a digit marks, it does not send")
        type("\r", code: 36)
        PumpWait.until { !picked.ids.isEmpty }
        XCTAssertEqual(picked.ids, ["weatherkit"])
    }

    /// The dark value this machine draws: Increase Contrast has its own set.
    @MainActor
    private func drawn(_ colour: LookColor) -> LookRGBA {
        NSWorkspace.shared.accessibilityDisplayShouldIncreaseContrast
            ? colour.darkContrast : colour.dark
    }

    /// Waits until something in `window` holds the keyboard.
    @MainActor
    private func holdsKeys(_ window: NSWindow) throws {
        XCTAssertTrue(PumpWait.until {
            window.firstResponder != nil && window.firstResponder !== window
        }, "nothing in the window took the keyboard")
        PumpWait.turn(0.2)
    }

    /// The pop-up question, once it is open and holds the keyboard.
    @MainActor
    private func popup(of window: DemoWindow) throws -> NSWindow {
        PumpWait.until { window.window.childWindows?.isEmpty == false }
        let popup = try XCTUnwrap(window.window.childWindows?.first,
                                  "the question opens as a pop-up on its button")
        try holdsKeys(popup)
        window.settle(0.4)
        return popup
    }

    @MainActor
    private func key(_ characters: String, code: UInt16, command: Bool = false,
                     in window: NSWindow) -> NSEvent {
        NSEvent.keyEvent(
            with: .keyDown, location: .zero, modifierFlags: command ? [.command] : [],
            timestamp: ProcessInfo.processInfo.systemUptime,
            windowNumber: window.windowNumber, context: nil, characters: characters,
            charactersIgnoringModifiers: characters, isARepeat: false, keyCode: code)!
    }

    /// The sample answer, then ⌘Z: the question comes back.
    @MainActor
    func testCommandZTakesTheAnswerBack() {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let state = NewLookState()
        state.part = .question
        let window = DemoWindow(size: NSSize(width: 900, height: 700)) {
            NewLookView(state: state, setAlwaysDark: { _ in })
        }
        defer { window.close() }
        state.choose(NewLookState.answers[0])
        XCTAssertNotNil(state.presses.current)
        // The toast takes the key once it is drawn, well inside its five seconds.
        XCTAssertTrue(PumpWait.until(timeout: 4) {
            window.window.performKeyEquivalent(
                with: key("z", code: 6, command: true, in: window.window))
        })
        XCTAssertNil(state.presses.current)
        XCTAssertNil(state.chosen)
    }

    /// Return in the pop-up question does the act once; the question closes.
    @MainActor
    func testReturnInThePopUpActs() throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let state = NewLookState()
        state.part = .undo
        let window = DemoWindow(size: NSSize(width: 900, height: 700)) {
            NewLookView(state: state, setAlwaysDark: { _ in })
        }
        defer { window.close() }
        window.settle(0.4)
        state.askToClear()
        let popup = try self.popup(of: window)
        popup.sendEvent(key("\r", code: 36, in: popup))
        PumpWait.until { state.cleared }
        XCTAssertTrue(state.cleared)
        XCTAssertNil(state.question)
    }

    /// Two quick Returns reach the pop-up before it has gone: one act only.
    @MainActor
    func testTwoQuickReturnsActOnce() throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        final class Acts { var count = 0 }
        let acts = Acts()
        let state = NewLookState()
        state.part = .undo
        let window = DemoWindow(size: NSSize(width: 900, height: 700)) {
            NewLookView(state: state, setAlwaysDark: { _ in })
        }
        defer { window.close() }
        window.settle(0.4)
        state.question = LookAsk(id: "twice", title: "Clear?", detail: "For good.",
                                 act: "Clear", keep: "Keep") { acts.count += 1 }
        let popup = try self.popup(of: window)
        // The panel's key monitor hands it its keys, so Return answers here
        // and never jumps to the selected agent.
        XCTAssertTrue(popup.canBecomeKey)
        XCTAssertTrue(KeyRouter.popupKeepsKeys(popup, main: window.window))
        popup.sendEvent(key("\r", code: 36, in: popup))
        popup.sendEvent(key("\r", code: 36, in: popup))
        window.settle(0.6)
        XCTAssertEqual(acts.count, 1)
        // Asked again, it answers again.
        state.question = LookAsk(id: "twice", title: "Clear?", detail: "For good.",
                                 act: "Clear", keep: "Keep") { acts.count += 1 }
        let again = try self.popup(of: window)
        again.sendEvent(key("\r", code: 36, in: again))
        PumpWait.until { acts.count == 2 }
        XCTAssertEqual(acts.count, 2)
    }

    /// The pop-up holds the keyboard without ringing its own buttons; Esc keeps.
    @MainActor
    func testThePopUpRingsNoButtonAndEscapeKeeps() throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let state = NewLookState()
        state.part = .undo
        state.options.solidBars = true
        let window = DemoWindow(size: NSSize(width: 900, height: 700)) {
            NewLookView(state: state, setAlwaysDark: { _ in })
        }
        defer { window.close() }
        window.settle(0.4)
        state.askToClear()
        let popup = try self.popup(of: window)
        // The ring is the focus colour, part see-through, over the bar: count
        // that blend. A solid accent button is not it.
        let ring = drawn(Look.focus), under = drawn(Look.bar).hex
        let blend = [16, 8, 0].reduce(UInt32(0)) { out, shift in
            let top = Double((ring.hex >> shift) & 0xFF)
            let bottom = Double((under >> shift) & 0xFF)
            let share = Double(ring.percent) / 100
            return out | UInt32((top * share + bottom * (1 - share)).rounded()) << shift
        }
        if let ringed = try DemoWindow.pixels(of: blend, in: popup) {
            XCTAssertLessThan(ringed, 1500)
        }
        popup.sendEvent(key("\u{1b}", code: 53, in: popup))
        PumpWait.until { state.question == nil }
        XCTAssertNil(state.question)
        // Kept: a Return while the pop-up fades must not act after all.
        popup.sendEvent(key("\r", code: 36, in: popup))
        window.settle(0.3)
        XCTAssertFalse(state.cleared)
    }

    func testEveryProviderGetsItsOwnRingLetter() {
        XCTAssertEqual(LookDesk.ringLetter(provider: "claude", name: "Claude"), "C")
        XCTAssertEqual(LookDesk.ringLetter(provider: "claude", name: "Work"), "W")
        XCTAssertEqual(LookDesk.ringLetter(provider: "codex", name: "Codex"), "X")
        XCTAssertEqual(LookDesk.ringLetter(provider: "grok", name: "Grok"), "G")
    }

    func testOneMoreLimitIsSingular() {
        XCTAssertEqual(LookWords.moreLimits(1), "1 more limit")
        XCTAssertEqual(LookWords.moreLimits(3), "3 more limits")
    }

    @MainActor
    func testTurningAlwaysDarkOffFollowsTheMac() {
        let state = NewLookState(dark: true, alwaysDark: true)
        state.systemDark = { false }
        state.switchAlwaysDark(false)
        XCTAssertFalse(state.dark)
        state.switchAlwaysDark(true)
        XCTAssertTrue(state.dark)
        state.systemDark = { true }
        state.switchAlwaysDark(false)
        XCTAssertTrue(state.dark)
    }

    /// Off screen the caret holds still and lit, so a picture always shows it.
    @MainActor
    func testTheStillCaretIsLit() throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let window = DemoWindow(size: NSSize(width: 300, height: 100)) {
            LookLoading("Loading the conversation")
                .environment(\.lookOnScreen, false)
                .environment(\.colorScheme, .dark)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Look.canvas)
        }
        defer { window.close() }
        // The blink's off half, were it blinking.
        window.settle(0.9)
        guard let lit = try DemoWindow.pixels(of: drawn(Look.accent).hex, in: window.window)
        else { throw XCTSkip("The window server gave no image of the test's window") }
        XCTAssertGreaterThan(lit, 40)
    }

    // MARK: - the held press

    @MainActor private final class Sent {
        var words: [String] = []
        var counted: [UndoAction] = []
    }

    @MainActor private func presses(_ sent: Sent, seconds: Double = 0.05) -> LookPresses {
        LookPresses(seconds: seconds) { sent.counted.append($0) }
    }

    @MainActor private func wait(_ seconds: Double) async {
        try? await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
    }

    @MainActor func testAPressIsSentWhenTheWaitEnds() async {
        let sent = Sent()
        let held = presses(sent)
        held.press(id: "answer-1", words: "You chose: A", counts: .answer) { sent.words.append("a") }
        XCTAssertEqual(sent.words, [])
        XCTAssertEqual(held.current?.words, "You chose: A")
        await wait(0.3)
        XCTAssertEqual(sent.words, ["a"])
        XCTAssertNil(held.current)
        XCTAssertEqual(sent.counted, [])
    }

    @MainActor func testUndoDropsThePressAndIsCounted() async {
        let sent = Sent()
        let held = presses(sent)
        held.press(id: "answer-1", words: "w", counts: .answer) { sent.words.append("a") }
        held.undo()
        XCTAssertNil(held.current)
        await wait(0.3)
        XCTAssertEqual(sent.words, [])
        XCTAssertEqual(sent.counted, [.answer])
        held.undo()
        XCTAssertEqual(sent.counted, [.answer], "nothing held, nothing counted")
    }

    @MainActor func testAPressWithNoActionCountsNothing() {
        let sent = Sent()
        let held = presses(sent, seconds: 5)
        held.press(id: "sample", words: "w", counts: nil) {}
        held.undo()
        XCTAssertEqual(sent.counted, [])
    }

    @MainActor func testAnotherPressSendsTheFirstOnce() async {
        let sent = Sent()
        let held = presses(sent)
        held.press(id: "one", words: "1", counts: nil) { sent.words.append("one") }
        held.press(id: "two", words: "2", counts: nil) { sent.words.append("two") }
        XCTAssertEqual(sent.words, ["one"])
        await wait(0.3)
        XCTAssertEqual(sent.words, ["one", "two"])
    }

    @MainActor func testTheSameIdAgainDropsTheFirstUnsent() async {
        let sent = Sent()
        let held = presses(sent)
        held.press(id: "answer-1", words: "A", counts: .answer) { sent.words.append("A") }
        held.press(id: "answer-1", words: "B", counts: .answer) { sent.words.append("B") }
        XCTAssertEqual(held.current?.words, "B")
        await wait(0.3)
        XCTAssertEqual(sent.words, ["B"])
        XCTAssertEqual(sent.counted, [], "a change of mind is not an Undo press")
    }

    @MainActor func testAPressAboutToExpireGoesAtOnce() {
        let sent = Sent()
        let held = presses(sent, seconds: 5)
        held.press(id: "x", words: "x", counts: nil, expiresIn: 9) { sent.words.append("x") }
        XCTAssertEqual(sent.words, ["x"])
        XCTAssertNil(held.current)
    }

    @MainActor func testFlushSendsOnce() async {
        let sent = Sent()
        let held = presses(sent)
        held.press(id: "x", words: "x", counts: nil) { sent.words.append("x") }
        held.flush()
        held.flush()
        await wait(0.3)
        XCTAssertEqual(sent.words, ["x"])
    }

    @MainActor func testUndoWaitsFiveSecondsByDefault() {
        XCTAssertEqual(LookPresses().seconds, 5)
    }

    // MARK: - the window

    @MainActor
    func testTheWindowOwnsItselfAndItsPopupsAndNothingElse() {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let controller = NewLookWindowController(client: DaemonClient())
        XCTAssertFalse(controller.owns(nil))
        controller.present()
        defer { controller.forceClose() }
        let window = controller.window!
        XCTAssertEqual(window.title, "New look")
        XCTAssertGreaterThanOrEqual(window.contentMinSize.width, 1)
        XCTAssertTrue(controller.owns(window))
        let child = NSWindow(contentRect: NSRect(x: -30_000, y: -30_000, width: 10, height: 10),
                             styleMask: [.borderless], backing: .buffered, defer: false)
        child.isReleasedWhenClosed = false
        window.addChildWindow(child, ordered: .above)
        XCTAssertTrue(controller.owns(child), "Esc in the pop-up question must not hide the panel")
        window.removeChildWindow(child)
        child.close()
        let stranger = NSWindow(contentRect: .zero, styleMask: [.borderless],
                                backing: .buffered, defer: false)
        stranger.isReleasedWhenClosed = false
        XCTAssertFalse(controller.owns(stranger))
        stranger.close()
    }
}
