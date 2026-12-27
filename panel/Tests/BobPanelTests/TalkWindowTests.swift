import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

// The voice window's two views and its clock, drawn in an off-screen window
// and never put on the screen: no microphone, no daemon, no global key.

@MainActor
final class TalkWindowTests: XCTestCase {
    private var dismissed = 0
    private var opened = 0
    private var started = 0
    private var escape: [Bool] = []

    override func setUp() async throws {
        _ = NSApplication.shared
        dismissed = 0
        opened = 0
        started = 0
        escape = []
    }

    override func tearDown() async throws {
        DemoWindow.stopAccessibility()
        TalkLevel.shared.set(0)
    }

    private let bubbleState = TalkViewState(
        phase: .reply, bubble: TalkRules.Bubble(text: "Two cards are waiting.", truncated: false),
        target: .chief)

    private func wired(_ state: TalkViewState) -> TalkWindowModel {
        let model = TalkWindowModel()
        model.state = state
        model.onDismiss = { [unowned self] in dismissed += 1 }
        model.onOpenComm = { [unowned self] in opened += 1 }
        model.onStart = { [unowned self] in started += 1 }
        return model
    }

    private func window<V: View>(_ view: V) -> DemoWindow {
        let window = DemoWindow(size: NSSize(width: TalkRules.windowWidth, height: 400)) { view }
        window.settle(0.3)
        return window
    }

    private func pill(_ state: TalkViewState) -> (DemoWindow, TalkWindowModel) {
        let model = wired(state)
        return (window(TalkPillView(model: model)), model)
    }

    private func bubble(_ state: TalkViewState) -> (DemoWindow, TalkWindowModel) {
        let model = wired(state)
        return (window(TalkBubbleView(model: model)), model)
    }

    // MARK: the buttons

    func testTheAnswerHasOneButtonThatOpensTheChat() {
        let (window, _) = bubble(bubbleState)
        defer { window.close() }
        XCTAssertTrue(window.words().contains("Open the chat"), window.words())
        XCTAssertFalse(window.words().contains("Answer"))
        _ = window.press { $0.contains("Open the chat") }
        XCTAssertEqual(opened, 1, window.words())
        XCTAssertEqual(dismissed, 0)
    }

    func testAnAskMakesTheOneButtonAnswer() {
        for (target, words) in [(TalkRules.Target.chief, "Answer the Chief Agent"),
                                (.lead, "Answer Lead Agents")] {
            let (window, _) = bubble(TalkViewState(
                phase: .asking,
                bubble: TalkRules.Bubble(text: TalkRules.askingLine(target), truncated: false),
                target: target))
            XCTAssertTrue(window.words().contains(words), window.words())
            XCTAssertFalse(window.words().contains("Open the chat"))
            _ = window.press { $0.contains(words) }
            window.close()
        }
        XCTAssertEqual(opened, 2)
    }

    func testTheCrossDismisses() {
        let (window, _) = bubble(bubbleState)
        defer { window.close() }
        _ = window.press { $0 == "Dismiss" }
        XCTAssertEqual(dismissed, 1, window.words())
    }

    func testARefusalReadsItsReasonAndCarriesStartHim() {
        let (window, _) = pill(TalkViewState(phase: .refused, words: "hello",
                                             message: "The Chief Agent did not open.",
                                             target: .chief, offersStart: true))
        defer { window.close() }
        XCTAssertTrue(window.words().contains("The Chief Agent did not open."), window.words())
        _ = window.press { $0.contains("Start him") }
        XCTAssertEqual(started, 1, window.words())
    }

    func testAPlainRefusalHasNoButton() {
        let (window, _) = pill(TalkViewState(phase: .refused,
                                             message: TalkRules.heldTooLongLine, target: .chief))
        defer { window.close() }
        XCTAssertFalse(window.words().contains("Start him"), window.words())
        XCTAssertFalse(window.words().contains("Open Lead Agents"))
    }

    func testTheLeadsRefusalNamesTheirButton() {
        let (window, _) = pill(TalkViewState(phase: .refused, words: "hello",
                                             message: "Lead Agents did not open.",
                                             target: .lead, offersStart: true))
        defer { window.close() }
        XCTAssertTrue(window.words().contains("Open Lead Agents"), window.words())
    }

    // MARK: Escape and the clock

    private func windows() -> TalkWindows {
        let windows = TalkWindows(onScreen: false, borrowEscape: { [unowned self] in escape.append($0) })
        windows.onDismiss = { [unowned self] in dismissed += 1 }
        return windows
    }

    func testOnlyTheBubbleBorrowsEscape() {
        let windows = windows()
        windows.update(TalkViewState(phase: .refused, words: "w", message: "No.", target: .chief,
                                     offersStart: true), anchor: nil)
        XCTAssertEqual(escape.last, false)
        windows.update(bubbleState, anchor: nil)
        XCTAssertEqual(escape.last, true)
        windows.close()
        XCTAssertEqual(escape.last, false)
    }

    private func refusedState(offersStart: Bool) -> TalkViewState {
        TalkViewState(phase: .refused, words: "w", message: "No.", target: .chief,
                      offersStart: offersStart)
    }

    private func ticks(_ windows: TalkWindows, seconds: TimeInterval) {
        for _ in 0..<Int(seconds / TalkWindows.step) { windows.tick() }
    }

    func testThePointerHoldsARefusalWithAButtonAndTheLimitEndsIt() {
        let windows = windows()
        windows.update(refusedState(offersStart: true), anchor: nil)
        let hold = TalkRules.refusalHoldSeconds(chars: 3)
        windows.model.hovering = true
        ticks(windows, seconds: TalkRules.maxHoverPauseSeconds)
        XCTAssertEqual(dismissed, 0)
        ticks(windows, seconds: hold)
        XCTAssertEqual(dismissed, 1)
        windows.close()
    }

    func testAPlainRefusalRunsOutUnderThePointer() {
        let windows = windows()
        windows.update(refusedState(offersStart: false), anchor: nil)
        windows.model.hovering = true
        ticks(windows, seconds: TalkRules.refusalHoldSeconds(chars: 3))
        XCTAssertEqual(dismissed, 1)
        windows.close()
    }

    func testARetryStopsTheClock() {
        let windows = windows()
        windows.update(refusedState(offersStart: true), anchor: nil)
        windows.update(TalkViewState(phase: .sending, words: "w", target: .chief), anchor: nil)
        XCTAssertNil(windows.clock)
        ticks(windows, seconds: 60)
        XCTAssertEqual(dismissed, 0)
        windows.close()
    }

    // MARK: sizes

    func testNothingIsWiderThanTheWindowAtAnyTextSize() {
        let long = String(repeating: "pocket-weather forecast notifications ", count: 9)
        let answer = TalkRules.bubble(reply: long, maxLines: 4, maxChars: 320)
        for percent in PanelScale.steps.map(\.percent) {
            let states = [
                TalkViewState(phase: .asking, bubble: answer, target: .chief),
                TalkViewState(phase: .reply, bubble: answer, target: .lead),
                TalkViewState(phase: .refused, words: "w",
                              message: TalkRules.startTimeoutLine(.lead),
                              target: .lead, offersStart: true),
                TalkViewState(phase: .listening, words: long, target: .chief),
                TalkViewState(phase: .empty, target: .chief),
            ]
            for state in states {
                let model = wired(state)
                model.textScale = PanelScale.factor(percent)
                let host: NSView = state.phase == .reply || state.phase == .asking
                    ? NSHostingView(rootView: TalkBubbleView(model: model))
                    : NSHostingView(rootView: TalkPillView(model: model))
                host.layoutSubtreeIfNeeded()
                XCTAssertLessThanOrEqual(host.fittingSize.width, TalkRules.windowWidth,
                                         "\(state.phase) at \(percent)")
            }
        }
    }

    // MARK: the bars

    func testTheBarsRestAtSilenceAndMoveWithTheVoice() {
        let rest = TalkLevelBars.heights(level: 0, reduceMotion: false)
        XCTAssertEqual(rest, Array(repeating: TalkLevelBars.least, count: 5))
        let loud = TalkLevelBars.heights(level: 1, reduceMotion: false)
        XCTAssertEqual(loud.max(), TalkLevelBars.most)
        XCTAssertTrue(zip(rest, loud).allSatisfy { $0 < $1 })
        XCTAssertEqual(TalkLevelBars.heights(level: .nan, reduceMotion: false), rest)
    }

    func testTheBarsStandStillWithReduceMotion() {
        let middle = (TalkLevelBars.least + TalkLevelBars.most) / 2
        for level in [0.0, 0.5, 1.0] {
            XCTAssertEqual(TalkLevelBars.heights(level: level, reduceMotion: true),
                           Array(repeating: middle, count: 5))
        }
    }

    func testTheLevelIsClamped() {
        let level = TalkLevel()
        level.set(2)
        XCTAssertEqual(level.value, 1)
        level.set(.nan)
        XCTAssertEqual(level.value, 0)
    }
}
