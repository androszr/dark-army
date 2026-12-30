import XCTest
import UIKit
import SwiftTerm
@testable import BobPhone

/// The live terminal screen's plumbing: `TerminalFrameCodec`,
/// `TerminalStreamHead.parse` and `TerminalBytesFrame`.
///
/// `host/tests/test_phone_terminal_stream_drift.py` compares this block with
/// the panel's byte for byte, which catches a *divergence* and not a *fault*:
/// both copies can be wrong together. The length is assembled by hand,
/// big-endian, byte by byte, and the parser slices the buffer by
/// `startIndex` offsets after `removeSubrange` — an off-by-one or an
/// endianness flip desynchronises the stream for ever, and a wrong `end`
/// feeds header bytes into the emulator.
///
/// Seam: `Data` literals. No socket and no HTTP client.
@MainActor
final class TerminalFramingTests: XCTestCase {

    // MARK: - encode

    func testEncodePutsTheKindFirstAndTheLengthBigEndian() {
        let payload = Data(repeating: 0x41, count: 0x0102_0304)
        let frame = TerminalFrameCodec.encode(kind: UInt8(ascii: "D"),
                                              payload: payload)
        XCTAssertEqual(frame.count, TerminalFrameCodec.headSize + payload.count)
        XCTAssertEqual(frame[0], UInt8(ascii: "D"))
        // Big-endian, most significant byte first. A flip fails right here.
        XCTAssertEqual(Array(frame[1...4]), [0x01, 0x02, 0x03, 0x04])
    }

    func testEncodeOfAnEmptyPayloadIsJustTheHead() {
        let frame = TerminalFrameCodec.encode(kind: UInt8(ascii: "X"),
                                              payload: Data())
        XCTAssertEqual(frame.count, TerminalFrameCodec.headSize)
        XCTAssertEqual(Array(frame), [UInt8(ascii: "X"), 0, 0, 0, 0])
    }

    // MARK: - the parser

    func testOneWholeFrameComesBackOut() throws {
        var parser = TerminalFrameCodec.Parser()
        let payload = Data("hello, friend".utf8)
        let frames = try parser.feed(
            TerminalFrameCodec.encode(kind: UInt8(ascii: "D"), payload: payload))
        XCTAssertEqual(frames.count, 1)
        XCTAssertEqual(frames.first?.kind, UInt8(ascii: "D"))
        XCTAssertEqual(frames.first?.payload, payload)
    }

    func testTwoFramesInOneArrivalComeBackInOrder() throws {
        var parser = TerminalFrameCodec.Parser()
        var wire = TerminalFrameCodec.encode(kind: UInt8(ascii: "D"),
                                             payload: Data("one".utf8))
        wire.append(TerminalFrameCodec.encode(kind: UInt8(ascii: "X"),
                                              payload: Data("two".utf8)))
        let frames = try parser.feed(wire)
        XCTAssertEqual(frames.count, 2)
        XCTAssertEqual(frames[0].kind, UInt8(ascii: "D"))
        XCTAssertEqual(frames[0].payload, Data("one".utf8))
        XCTAssertEqual(frames[1].kind, UInt8(ascii: "X"))
        XCTAssertEqual(frames[1].payload, Data("two".utf8))
    }

    func testAZeroLengthPayloadRoundTrips() throws {
        // An `X` exit frame carries none.
        var parser = TerminalFrameCodec.Parser()
        let frames = try parser.feed(
            TerminalFrameCodec.encode(kind: UInt8(ascii: "X"), payload: Data()))
        XCTAssertEqual(frames.count, 1)
        XCTAssertEqual(frames.first?.payload, Data())
    }

    func testAFrameSplitAcrossThreeArrivalsIsReassembled() throws {
        var parser = TerminalFrameCodec.Parser()
        let payload = Data("a screen's worth of bytes".utf8)
        let wire = TerminalFrameCodec.encode(kind: UInt8(ascii: "D"),
                                             payload: payload)
        let head = wire.prefix(TerminalFrameCodec.headSize)
        let middle = wire.dropFirst(TerminalFrameCodec.headSize).prefix(4)
        let rest = wire.dropFirst(TerminalFrameCodec.headSize + 4)

        XCTAssertEqual(try parser.feed(Data(head)).count, 0)
        XCTAssertEqual(try parser.feed(Data(middle)).count, 0)

        // The tail of this frame plus a whole second one: if `removeSubrange`
        // left the buffer misaligned, the second frame never appears.
        var tail = Data(rest)
        tail.append(TerminalFrameCodec.encode(kind: UInt8(ascii: "E"),
                                              payload: Data("refused".utf8)))
        let frames = try parser.feed(tail)
        XCTAssertEqual(frames.count, 2)
        XCTAssertEqual(frames[0].kind, UInt8(ascii: "D"))
        XCTAssertEqual(frames[0].payload, payload)
        XCTAssertEqual(frames[1].kind, UInt8(ascii: "E"))
        XCTAssertEqual(frames[1].payload, Data("refused".utf8))
    }

    func testAFrameAboveTheCeilingThrows() {
        var parser = TerminalFrameCodec.Parser()
        let declared = UInt32(TerminalFrameCodec.maxFrame + 1).bigEndian
        var head = Data([UInt8(ascii: "D")])
        withUnsafeBytes(of: declared) { head.append(contentsOf: $0) }
        XCTAssertThrowsError(try parser.feed(head)) { error in
            guard case TerminalFrameCodec.StreamError.frameTooLarge = error else {
                return XCTFail("expected frameTooLarge, got \(error)")
            }
        }
    }

    func testAFrameExactlyAtTheCeilingDoesNotThrow() {
        var parser = TerminalFrameCodec.Parser()
        let declared = UInt32(TerminalFrameCodec.maxFrame).bigEndian
        var head = Data([UInt8(ascii: "D")])
        withUnsafeBytes(of: declared) { head.append(contentsOf: $0) }
        // The payload has not arrived, so nothing comes out — but nothing
        // throws either, which is the boundary being asserted.
        XCTAssertEqual(try? parser.feed(head).count, 0)
    }

    // MARK: - the hand-parsed HTTP head

    private func head(_ text: String) -> Data { Data(text.utf8) }

    func testTheHeadIsNilUntilTheBlankLineArrives() {
        let partial = head("HTTP/1.1 200 OK\r\nContent-Length: 12\r\n")
        XCTAssertNil(TerminalStreamHead.parse(partial))
    }

    func testAWholeHeadReportsStatusTypeLengthAndWhereTheBodyBegins() throws {
        let text = "HTTP/1.1 200 OK\r\n"
            + "Content-Type: application/octet-stream\r\n"
            + "Content-Length: 12\r\n\r\n"
        let body = Data("hello friend".utf8)
        var buffer = head(text)
        buffer.append(body)

        let parsed = try XCTUnwrap(TerminalStreamHead.parse(buffer))
        XCTAssertEqual(parsed.status, 200)
        XCTAssertEqual(parsed.contentType, "application/octet-stream")
        XCTAssertEqual(parsed.contentLength, 12)
        XCTAssertEqual(parsed.end, text.utf8.count)
        // The off-by-one that would feed header bytes to the emulator.
        XCTAssertEqual(Data(buffer[parsed.end...]), body)
    }

    func testHeaderNamesMatchCaseInsensitively() throws {
        let buffer = head("HTTP/1.1 200 OK\r\nCONTENT-LENGTH: 7\r\n"
                          + "CONTENT-TYPE: text/plain\r\n\r\n")
        let parsed = try XCTUnwrap(TerminalStreamHead.parse(buffer))
        XCTAssertEqual(parsed.contentLength, 7)
        XCTAssertEqual(parsed.contentType, "text/plain")
    }

    func testAMalformedStatusLineReportsZero() throws {
        let parsed = try XCTUnwrap(
            TerminalStreamHead.parse(head("garbage\r\n\r\n")))
        XCTAssertEqual(parsed.status, 0)
    }

    func testANonTwoHundredHeadStillParses() throws {
        let parsed = try XCTUnwrap(
            TerminalStreamHead.parse(head("HTTP/1.1 403 Forbidden\r\n\r\n")))
        XCTAssertEqual(parsed.status, 403)
        XCTAssertEqual(parsed.contentLength, 0)
    }

    func testOnlyARefusalWithTheGoodbyeSaysThePairingIsOver() {
        let key = Data(repeating: 7, count: 32)
        let sealed = { (frame: String, data: String) in
            RelayTransport.sealBlob(key: key, direction: .macToPhone, frameId: frame,
                                    data: Data(data.utf8))!.base64EncodedString()
        }
        let proof = sealed(PairingGoodbye.name, #"{"v": 1, "kind": "goodbye"}"#)
        let inner = RelayTransport.seal(key: key, direction: .macToPhone, ctr: 1, kind: "err",
                                        body: ["re": "f", "status": 403, "error": "no"],
                                        ns: .home)!
        var goodbyes = 0
        var words: [String] = []
        let answered = { (status: String, type: String, body: String) in
            let stream = SealedTerminalStream(host: "10.0.0.2", port: 1, channelId: "c",
                                              key: key, openingWire: "w", frameId: "f")
            stream.onGoodbye = { _ in goodbyes += 1 }
            stream.onRefused = { _, detail, _ in words.append(detail) }
            stream.receivedForTests(Data(
                ("HTTP/1.1 \(status)\r\nContent-Type: \(type)\r\n"
                 + "Content-Length: \(body.utf8.count)\r\n\r\n\(body)").utf8))
        }
        answered("403 Forbidden", "application/json", #"{"goodbye": "\#(proof)"}"#)
        answered("403 Forbidden", "application/json", #"{"error": "call this number"}"#)
        answered("200 OK", "text/plain", inner)
        XCTAssertEqual(goodbyes, 1)
        // A stranger's own words are never drawn; the Mac's sealed ones are.
        XCTAssertEqual(words.dropFirst(), [DoorRefusal.words, "no"])
    }

    // MARK: - the away phone's poll frame

    private func bytesFrame(_ json: String) throws -> TerminalBytesFrame {
        try JSONDecoder().decode(TerminalBytesFrame.self, from: Data(json.utf8))
    }

    func testAnEmptyBodyKeepsThePaintMeSentinel() throws {
        // `bytesRead` defaults **-1**: flipped to 0 the away phone silently
        // stops repainting.
        let frame = try bytesFrame("{}")
        XCTAssertEqual(frame.bytesRead, -1)
        XCTAssertFalse(frame.painted)
        XCTAssertFalse(frame.dataMore)
        XCTAssertFalse(frame.available)
        XCTAssertEqual(frame.bytes, Data())
    }

    func testBase64DataBecomesBytes() throws {
        let frame = try bytesFrame(#"{"data": "aGk="}"#)
        XCTAssertEqual(frame.bytes, Data("hi".utf8))
    }

    func testSomethingThatIsNotBase64IsNoBytesRatherThanACrash() throws {
        let frame = try bytesFrame(#"{"data": "not base64!"}"#)
        XCTAssertEqual(frame.bytes, Data())
    }

    func testTheSnakeCaseKeysDecode() throws {
        let frame = try bytesFrame(
            #"{"bytes_read": 42, "data_more": true, "ring_overflowed": true}"#)
        XCTAssertEqual(frame.bytesRead, 42)
        XCTAssertTrue(frame.dataMore)
        XCTAssertTrue(frame.ringOverflowed)
    }
}

/// The line above the live terminal (`TerminalStrip`, `AgentDetailView.swift`):
/// drawn only where something is blocking the agent.
final class TerminalStripTests: XCTestCase {

    func testNothingBlockingDrawsNoLine() {
        XCTAssertFalse(TerminalStrip.needsPress(prompts: 0, questions: 0))
    }

    func testAnAskDrawsTheLine() {
        XCTAssertTrue(TerminalStrip.needsPress(prompts: 1, questions: 0))
        XCTAssertTrue(TerminalStrip.needsPress(prompts: 0, questions: 2))
    }
}

/// Keys typed away: only a committing key sends at once, the preview reads
/// like the prompt line, and the budget holds a batch the Mac would refuse.
final class AwayKeysTests: XCTestCase {
    func testOnlyCommittingKeysSendAtOnce() {
        XCTAssertTrue(AwayKeys.flushesAtOnce([UInt8(0x0D)]))          // Enter
        XCTAssertTrue(AwayKeys.flushesAtOnce(Array("ls\r".utf8)))
        XCTAssertTrue(AwayKeys.flushesAtOnce([UInt8(0x03)]))          // Ctrl-C
        XCTAssertTrue(AwayKeys.flushesAtOnce([UInt8(0x04)]))          // Ctrl-D
        XCTAssertTrue(AwayKeys.flushesAtOnce([UInt8(0x1B)]))          // Escape
        XCTAssertFalse(AwayKeys.flushesAtOnce([UInt8(0x7F)]))         // Backspace
        XCTAssertFalse(AwayKeys.flushesAtOnce([UInt8(0x09)]))         // Tab
        XCTAssertFalse(AwayKeys.flushesAtOnce(Array("\u{1B}[A".utf8))) // Up
        XCTAssertFalse(AwayKeys.flushesAtOnce(Array("hello".utf8)))
    }

    func testThePreviewAppliesBackspaceAndSkipsSequences() {
        let typed = Data("helo".utf8) + Data([0x7F]) + Data("lo \u{1B}[Dż".utf8)
        XCTAssertEqual(AwayKeys.preview(typed), "hello ż")
        XCTAssertEqual(AwayKeys.preview(Data([0x7F, 0x7F])), "")
        XCTAssertEqual(AwayKeys.preview(Data("abcdef".utf8), limit: 3), "def")
    }

    func testTheBudgetHoldsTheEleventhSendAndRefills() {
        var budget = AwayKeys.Budget()
        let start = Date()
        for _ in 0..<AwayKeys.perMinute {
            XCTAssertEqual(budget.wait(start), 0)
            budget.take(start)
        }
        let wait = budget.wait(start)
        XCTAssertGreaterThan(wait, 0)
        XCTAssertLessThanOrEqual(wait, 60.0 / Double(AwayKeys.perMinute) + 0.01)
        XCTAssertEqual(budget.wait(start.addingTimeInterval(wait + 0.01)), 0)
        budget.drain(start.addingTimeInterval(wait + 0.01))
        XCTAssertGreaterThan(budget.wait(start.addingTimeInterval(wait + 0.02)), 0)
    }
}

/// The terminal header's Hide keyboard (`KeyboardHideButton.hide`). SwiftTerm's
/// `TerminalView` answers false from `canPerformAction` to every selector but
/// its edit menu's, so a nil-targeted `sendAction(resignFirstResponder)` alone
/// walked past it and the keyboard never went down (4 Dec 2026). The stand-in
/// refuses actions the same way.
@MainActor
final class KeyboardHideTests: XCTestCase {
    private final class RefusingResponder: UIView {
        override var canBecomeFirstResponder: Bool { true }
        override func canPerformAction(_ action: Selector, withSender sender: Any?) -> Bool { false }
    }

    func testHideResignsAResponderThatRefusesEveryAction() throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.makeKeyAndVisible()
        defer { window.isHidden = true }
        let terminal = RefusingResponder(frame: CGRect(x: 0, y: 0, width: 100, height: 100))
        window.addSubview(terminal)
        XCTAssertTrue(terminal.becomeFirstResponder())
        KeyboardHideButton.hide()
        XCTAssertFalse(terminal.isFirstResponder)
    }
}

/// The finger scroll on the alternate screen (`TerminalSwipeScroll`).
final class TerminalSwipeScrollTests: XCTestCase {
    func testOnlyAVerticalPanOnATrackingAlternateScreenIsOurs() {
        XCTAssertTrue(TerminalSwipeScroll.applies(alternate: true, tracking: true, dx: 1, dy: 5))
        XCTAssertFalse(TerminalSwipeScroll.applies(alternate: false, tracking: true, dx: 1, dy: 5))
        XCTAssertFalse(TerminalSwipeScroll.applies(alternate: true, tracking: false, dx: 1, dy: 5))
        XCTAssertFalse(TerminalSwipeScroll.applies(alternate: true, tracking: true, dx: 5, dy: 1))
    }

    func testFingerDownIsWheelUpAndTheRemainderCarries() {
        let (up, carry) = TerminalSwipeScroll.notches(travel: 50, step: 20)
        XCTAssertEqual(up, -2)
        XCTAssertEqual(carry, 10, accuracy: 0.001)
        XCTAssertEqual(TerminalSwipeScroll.button(up), 4)
        let (down, _) = TerminalSwipeScroll.notches(travel: -45, step: 20)
        XCTAssertEqual(down, 2)
        XCTAssertEqual(TerminalSwipeScroll.button(down), 5)
        XCTAssertEqual(TerminalSwipeScroll.notches(travel: 5, step: 20).0, 0)
    }

    func testAFlickIsCappedAndDropsItsExcess() {
        let (notches, carry) = TerminalSwipeScroll.notches(travel: 1000, step: 20)
        XCTAssertEqual(notches, -TerminalSwipeScroll.maxNotchesPerMove)
        XCTAssertEqual(carry, 0)
    }
}

/// The finger scroll end to end on a real SwiftTerm view: the screen Claude
/// Code leaves (alternate screen, SGR mouse tracking, as the Mac's paint
/// replays it) makes the pan ours, and a notch reaches the view's `send` as
/// an SGR wheel report.
@MainActor
final class TerminalSwipeScrollWireTests: XCTestCase {
    private final class Capture: NSObject, TerminalViewDelegate {
        var sent = Data()
        func send(source: TerminalView, data: ArraySlice<UInt8>) { sent.append(contentsOf: data) }
        func sizeChanged(source: TerminalView, newCols: Int, newRows: Int) {}
        func setTerminalTitle(source: TerminalView, title: String) {}
        func hostCurrentDirectoryUpdate(source: TerminalView, directory: String?) {}
        func scrolled(source: TerminalView, position: Double) {}
        func requestOpenLink(source: TerminalView, link: String, params: [String: String]) {}
        func bell(source: TerminalView) {}
        func clipboardCopy(source: TerminalView, content: Data) {}
        func iTermContent(source: TerminalView, content: ArraySlice<UInt8>) {}
        func rangeChanged(source: TerminalView, startY: Int, endY: Int) {}
    }

    func testClaudeCodesScreenTakesTheSwipeAndSendsWheelReports() {
        let view = TerminalView(frame: CGRect(x: 0, y: 0, width: 400, height: 600))
        let capture = Capture()
        view.terminalDelegate = capture
        let terminal = view.getTerminal()
        XCTAssertFalse(TerminalSwipeScroll.applies(
            alternate: terminal.isCurrentBufferAlternate,
            tracking: terminal.mouseMode != .off, dx: 0, dy: 10))
        view.feed(text: "\u{1b}[?1049h\u{1b}[?1000h\u{1b}[?1002h\u{1b}[?1003h\u{1b}[?1006h")
        XCTAssertTrue(TerminalSwipeScroll.applies(
            alternate: terminal.isCurrentBufferAlternate,
            tracking: terminal.mouseMode != .off, dx: 0, dy: 10))
        TerminalSwipeScroll.send(-2, to: terminal, col: 4, row: 9)
        TerminalSwipeScroll.send(1, to: terminal, col: 4, row: 9)
        XCTAssertEqual(String(decoding: capture.sent, as: UTF8.self),
                       "\u{1b}[<64;5;10M\u{1b}[<64;5;10M\u{1b}[<65;5;10M")
    }
}

/// The Comm tab's terminal keeps the keyboard down until a tap
/// (`PhoneTerminalPane.keyboardOnOpen`); the full-screen covers still raise
/// it by themselves once the cover has settled.
@MainActor
final class TerminalKeyboardOnOpenTests: XCTestCase {
    private func claimed(keyboardOnOpen: Bool) async throws -> Bool {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.makeKeyAndVisible()
        defer { window.isHidden = true }
        let view = TerminalView(frame: CGRect(x: 0, y: 0, width: 300, height: 300))
        window.addSubview(view)
        let coordinator = PhoneTerminalHost.Coordinator(
            client: PhoneClient(), onSize: { _, _ in }, onTitle: { _ in },
            onNote: { _ in }, onExit: {}, onLink: { _ in }, onSpoken: { _ in })
        coordinator.view = view
        coordinator.keyboardOnOpen = keyboardOnOpen
        coordinator.claimKeyboard()
        try await Task.sleep(nanoseconds: UInt64((PhoneTerminalHost.Coordinator.keyboardDelay + 0.3) * 1_000_000_000))
        for _ in 0..<200 where keyboardOnOpen && !view.isFirstResponder {
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        let up = view.isFirstResponder
        view.resignFirstResponder()
        return up
    }

    func testTheCommTabLeavesTheKeyboardDown() async throws {
        let up = try await claimed(keyboardOnOpen: false)
        XCTAssertFalse(up)
    }

    func testACoverStillRaisesItByItself() async throws {
        let up = try await claimed(keyboardOnOpen: true)
        XCTAssertTrue(up)
    }
}

/// Away, the terminal pane's coordinator: it says `live` only about a frame
/// that has arrived. A never-started client, and its two sinks called by hand.
@MainActor
final class AwayTerminalStateTests: XCTestCase {
    private var client: PhoneClient!
    private var coordinator: PhoneTerminalHost.Coordinator!
    private var view: TerminalView!
    private var links: [Bool] = []
    private var states: [AwayTerminalFeed.State?] = []

    private func open(session: String = "s") async throws {
        client = PhoneClient()
        links = []
        states = []
        view = TerminalView(frame: CGRect(x: 0, y: 0, width: 400, height: 400))
        coordinator = PhoneTerminalHost.Coordinator(
            client: client, onSize: { _, _ in }, onTitle: { _ in }, onNote: { _ in },
            onExit: {}, onLink: { [unowned self] in links.append($0) }, onSpoken: { _ in })
        coordinator.onFeed = { [unowned self] in states.append($0) }
        coordinator.view = view
        coordinator.away = true
        coordinator.attach(session: session)
        try await turn()
    }

    private func turn() async throws { try await Task.sleep(nanoseconds: 200_000_000) }

    private func frame(_ text: String, painted: Bool = true) -> TerminalBytesFrame {
        var frame = TerminalBytesFrame()
        frame.available = true
        frame.painted = painted
        frame.data = Data(text.utf8).base64EncodedString()
        return frame
    }

    private var rows: String {
        let terminal = view.getTerminal()
        return (0..<terminal.rows).compactMap {
            terminal.getLine(row: $0)?.translateToString(trimRight: true)
        }.joined(separator: "\n")
    }

    override func tearDown() async throws { coordinator?.shutdown() }

    func testNothingSaysLiveBeforeAFrame() async throws {
        try await open()
        XCTAssertFalse(links.contains(true))
        XCTAssertEqual(states.last, .connecting)
        client.onTerminalBytes?(frame("hello"))
        XCTAssertEqual(links.last, true)
        XCTAssertEqual(states.last, .live)
    }

    func testARefusedFrameIsLostWithItsReason() async throws {
        try await open()
        var refused = TerminalBytesFrame()
        refused.reason = "not hosted here"
        client.onTerminalBytes?(refused)
        XCTAssertEqual(states.last, .lost(reason: "not hosted here"))
        XCTAssertFalse(links.contains(true))
        refused.reason = ""
        client.onTerminalBytes?(refused)
        XCTAssertEqual(states.last,
                       .lost(reason: PhoneTerminalHost.Coordinator.notHostedNote))
    }

    func testTwoFailuresOnceLiveAreLost() async throws {
        try await open()
        client.onTerminalBytes?(frame("hello"))
        client.onTerminalTrouble?("one")
        XCTAssertEqual(states.last, .live)
        client.onTerminalTrouble?("two")
        XCTAssertEqual(states.last, .lost(reason: "two"))
        XCTAssertEqual(links.last, false)
        XCTAssertTrue(rows.contains("hello"), "words already drawn stay")
    }

    func testAskAgainKeepsTheText() async throws {
        try await open()
        client.onTerminalBytes?(frame("hello"))
        client.onTerminalTrouble?("one")
        client.onTerminalTrouble?("two")
        coordinator.askAgain()
        try await turn()
        XCTAssertEqual(states.last, .connecting)
        XCTAssertTrue(rows.contains("hello"), "Try again never blanks the words")
        client.onTerminalBytes?(frame("world"))
        XCTAssertEqual(states.last, .live)
        XCTAssertTrue(rows.contains("world"))
    }

    func testAFrameOfAnOlderGenerationChangesNothing() async throws {
        try await open()
        let old = client.onTerminalBytes
        let oldTrouble = client.onTerminalTrouble
        coordinator.attach(session: "other")
        try await turn()
        let count = states.count
        old?(frame("stale"))
        oldTrouble?("stale")
        XCTAssertEqual(states.count, count)
        XCTAssertFalse(rows.contains("stale"))
    }
}
