import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The column's words can be selected and its web links open
/// (`plans/2026-12-22-queue-shares-one-scroll.md`, steps 7 to 9), and neither
/// ever answers a question. Hosted views, synthetic mouse events; no test
/// opens a browser.
@MainActor
final class ColumnTextTests: XCTestCase {
    private var windows: [NSWindow] = []
    private var opened: [URL] = []
    private var answers: [Int] = []
    private let keptOpen = ChatProseTextView.open
    private let keptWait = ChatProseTextView.clickWait

    override func setUp() async throws {
        try await super.setUp()
        _ = NSApplication.shared
        ChatProseTextView.open = { [unowned self] url in self.opened.append(url) }
        ChatProseTextView.clickWait = { 0.05 }
        ChatProseTextView.showsContextMenu = false
    }

    override func tearDown() async throws {
        for window in windows {
            window.contentView = nil
            window.orderOut(nil)
            window.close()
        }
        windows = []
        ChatProseTextView.open = keptOpen
        ChatProseTextView.clickWait = keptWait
        ChatProseTextView.showsContextMenu = true
        ColumnPress.drop()
        try await super.tearDown()
    }

    // MARK: - Addresses

    private func links(_ text: String) -> [String] {
        WebAddresses.find(in: text).map { link in
            (text as NSString).substring(with: link.range) + " => " + link.url.absoluteString
        }
    }

    func testAnAddressWithoutASchemeLinksExactlyAndOpensAsHttps() {
        XCTAssertEqual(
            links("See claude.ai/artifact/M8d9HM5jnuCDQH5TCb4smm (bob account)"),
            ["claude.ai/artifact/M8d9HM5jnuCDQH5TCb4smm => "
             + "https://claude.ai/artifact/M8d9HM5jnuCDQH5TCb4smm"])
        XCTAssertEqual(links("Go to github.com."), ["github.com => https://github.com"])
        XCTAssertEqual(links("Go to www.example.co.uk now"),
                       ["www.example.co.uk => https://www.example.co.uk"])
    }

    func testAnAddressWithASchemeKeepsIt() {
        XCTAssertEqual(links("a https://example.com/x b"),
                       ["https://example.com/x => https://example.com/x"])
        XCTAssertEqual(links("a http://localhost:8080/y b"),
                       ["http://localhost:8080/y => http://localhost:8080/y"])
    }

    func testFilesEmailsAndOtherSchemesNeverLink() {
        for text in ["README.md", "plans/x.md", "run build.sh", "Dark Army.app/Contents",
                     "a@b.com", "file:///etc/passwd", "x-apple.systempreferences:",
                     "javascript:alert(1)", "plans/github.com/notes", "example.unknowntld"] {
            XCTAssertEqual(links(text), [], text)
        }
    }

    private func linked(_ source: String, plain: Bool) -> [String] {
        var out: [String] = []
        for case .text(let text, _) in ChatProse.segments(source, base: 13, plain: plain) {
            text.enumerateAttribute(.link, in: NSRange(location: 0, length: text.length)) { value, range, _ in
                guard let url = value as? URL else { return }
                out.append((text.string as NSString).substring(with: range) + " => "
                           + url.absoluteString)
            }
        }
        return out
    }

    func testTheChatLinksTheSameAddressButNeverInACodeSpan() {
        let want = ["claude.ai/artifact/abc => https://claude.ai/artifact/abc"]
        XCTAssertEqual(linked("Look at claude.ai/artifact/abc today", plain: false), want)
        XCTAssertEqual(linked("Look at claude.ai/artifact/abc today, please", plain: true), want)
        XCTAssertEqual(linked("Look at `claude.ai/artifact/abc` here", plain: false), [])
    }

    // MARK: - A press is not a selection

    func testOnlyAPlainLeftClickIsAPress() {
        func plain(clicks: Int = 1, mods: NSEvent.ModifierFlags = [], dragged: Bool = false,
                   had: Bool = false, has: Bool = false, link: Bool = false) -> Bool {
            ChatProseTextView.isPlainPress(clickCount: clicks, modifiers: mods, dragged: dragged,
                                           hadSelection: had, hasSelection: has, onLink: link)
        }
        XCTAssertTrue(plain())
        XCTAssertTrue(plain(mods: .capsLock))
        XCTAssertFalse(plain(clicks: 2))
        XCTAssertFalse(plain(clicks: 3))
        XCTAssertFalse(plain(mods: .shift))
        XCTAssertFalse(plain(mods: .command))
        XCTAssertFalse(plain(mods: .control))
        XCTAssertFalse(plain(mods: .option))
        XCTAssertFalse(plain(dragged: true))
        XCTAssertFalse(plain(had: true))
        XCTAssertFalse(plain(has: true))
        XCTAssertFalse(plain(link: true))
    }

    // MARK: - The letters

    func testTheProseFaceIsProportionalAndTheDefaultMonospaced() throws {
        for (face, fixed) in [(ColumnText.Face.mono, true), (.prose, false)] {
            let host = mount(ColumnText(text: "iiii wwww", size: 12, color: .white, face: face),
                             height: 60)
            let view = try text("iiii wwww", in: host)
            let font = try XCTUnwrap(view.textStorage?.attribute(
                .font, at: 0, effectiveRange: nil) as? NSFont)
            XCTAssertEqual(font.isFixedPitch, fixed, "\(face)")
        }
        let plain = mount(ColumnText(text: "as before", size: 12, color: .white), height: 60)
        let font = try XCTUnwrap(try text("as before", in: plain).textStorage?.attribute(
            .font, at: 0, effectiveRange: nil) as? NSFont)
        XCTAssertTrue(font.isFixedPitch)
    }

    // MARK: - Hosted

    private func mount<V: View>(_ view: V, width: CGFloat = 400,
                                height: CGFloat = 700) -> NSHostingView<V> {
        let host = NSHostingView(rootView: view)
        host.sizingOptions = []
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: height),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.setContentSize(NSSize(width: width, height: height))
        window.orderFront(nil)
        windows.append(window)
        settle(host)
        return host
    }

    private func settle(_ host: NSView) {
        for _ in 0..<8 {
            host.layoutSubtreeIfNeeded()
            PumpWait.turn(0.02)
        }
        host.layoutSubtreeIfNeeded()
    }

    private func wait() { PumpWait.turn(0.2) }

    /// A wait no slow runner can outlast: a test about a press that is still
    /// waiting ends the wait itself, never by the clock.
    private func holdPresses() { ChatProseTextView.clickWait = { 600 } }

    /// What the timer does when the wait is over.
    private func endTheWait() {
        ColumnPress.settle([])
        PumpWait.turn(0.05)
    }

    private func texts(in view: NSView) -> [ChatProseTextView] {
        var out: [ChatProseTextView] = []
        if let hit = view as? ChatProseTextView { out.append(hit) }
        for sub in view.subviews { out += texts(in: sub) }
        return out
    }

    private func text(_ string: String, in host: NSView,
                      file: StaticString = #filePath, line: UInt = #line) throws -> ChatProseTextView {
        try XCTUnwrap(texts(in: host).first { $0.string == string }, string,
                      file: file, line: line)
    }

    private func event(_ type: NSEvent.EventType, _ view: NSView, _ point: NSPoint,
                       clicks: Int, mods: NSEvent.ModifierFlags) -> NSEvent {
        NSEvent.mouseEvent(with: type, location: view.convert(point, to: nil),
                           modifierFlags: mods, timestamp: ProcessInfo.processInfo.systemUptime,
                           windowNumber: view.window?.windowNumber ?? 0, context: nil,
                           eventNumber: 0, clickCount: clicks, pressure: 1)!
    }

    /// One press on a text view. The release (and a drag) is queued first:
    /// `mouseDown` tracks the pointer until it sees it.
    private func press(_ view: ChatProseTextView, at point: NSPoint = NSPoint(x: 3, y: 6),
                       dragTo: NSPoint? = nil, clicks: Int = 1,
                       mods: NSEvent.ModifierFlags = []) {
        let end = dragTo ?? point
        if let dragTo {
            NSApp.postEvent(event(.leftMouseDragged, view, dragTo, clicks: clicks, mods: mods),
                            atStart: false)
        }
        NSApp.postEvent(event(.leftMouseUp, view, end, clicks: clicks, mods: mods), atStart: false)
        view.mouseDown(with: event(.leftMouseDown, view, point, clicks: clicks, mods: mods))
        // A press the view did not track leaves its release behind.
        while NSApp.nextEvent(matching: [.leftMouseUp, .leftMouseDragged], until: Date(),
                              inMode: .default, dequeue: true) != nil {}
    }

    /// A question over answers that are sent at once, as its card draws them
    /// in the Chief Agent's column.
    private func rows(_ ask: ChiefAsk, pick: ((Int) -> Void)? = nil) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            ColumnText(text: ask.question, size: 12, color: Theme.text)
            ForEach(Array(ask.options.enumerated()), id: \.offset) { index, option in
                LookOptionButton(option: LookOption(id: "\(index)", label: option.label,
                                                    detail: option.detail, recommended: index == 0),
                                 look: index == 0 ? .filled : .plain, number: index + 1,
                                 subject: ask.id) { [unowned self] in
                    if let pick { pick(index + 1) } else { self.answers.append(index + 1) }
                }
            }
        }
        .padding(12)
        .environment(\.lookWordsSelect, true)
    }

    private let label = "Merge it and see claude.ai/artifact/abc"

    private func optionView() throws -> (NSView, ChatProseTextView) {
        let ask = ChiefAsk(id: "a1", who: "Lead", question: "Which one?",
                           options: [ChiefAsk.Option(label: label, detail: "Runs the gates"),
                                     ChiefAsk.Option(label: "No")])
        let host = mount(rows(ask))
        return (host, try text(label, in: host))
    }

    func testAPlainClickOnAnAnswerPicksItOnce() throws {
        let (_, view) = try optionView()
        press(view)
        wait()
        XCTAssertEqual(answers, [1])
        wait()
        XCTAssertEqual(answers, [1])
    }

    func testSelectingNeverAnswers() throws {
        let (host, view) = try optionView()
        press(view, dragTo: NSPoint(x: 90, y: 6))
        wait()
        XCTAssertGreaterThan(view.selectedRange().length, 0, "the drag selected nothing")
        let board = NSPasteboard(name: .init("ColumnTextTests-\(UUID().uuidString)"))
        defer { board.releaseGlobally() }
        let types = view.writablePasteboardTypes
        board.declareTypes(types, owner: nil)
        XCTAssertTrue(view.writeSelection(to: board, types: types))
        XCTAssertFalse((board.string(forType: .string) ?? "").isEmpty)
        // A click that clears the selection.
        press(view)
        wait()
        XCTAssertEqual(view.selectedRange().length, 0)
        XCTAssertEqual(answers, [])
        let question = try text("Which one?", in: host)
        press(question)
        wait()
        XCTAssertEqual(answers, [])
    }

    func testDoubleTripleShiftAndRightClicksNeverAnswer() throws {
        let (_, view) = try optionView()
        holdPresses()
        press(view)
        XCTAssertTrue(ColumnPress.view === view)
        press(view, clicks: 2)
        endTheWait()
        XCTAssertEqual(answers, [], "a double click")
        ChatProseTextView.clickWait = { 0.05 }
        press(view, clicks: 3)
        wait()
        view.setSelectedRange(NSRange(location: 0, length: 0))
        press(view, mods: .shift)
        wait()
        view.setSelectedRange(NSRange(location: 0, length: 0))
        press(view, mods: .control)
        view.rightMouseDown(with: event(.rightMouseDown, view, NSPoint(x: 3, y: 6),
                                        clicks: 1, mods: []))
        wait()
        XCTAssertEqual(answers, [])
    }

    func testAClickOnALinkOpensItAndAnswersNothing() throws {
        let (_, view) = try optionView()
        let layout = try XCTUnwrap(view.layoutManager)
        let container = try XCTUnwrap(view.textContainer)
        let range = (view.string as NSString).range(of: "claude.ai/artifact/abc")
        let glyphs = layout.glyphRange(forCharacterRange: NSRange(location: range.location + 2,
                                                                  length: 1),
                                       actualCharacterRange: nil)
        let rect = layout.boundingRect(forGlyphRange: glyphs, in: container)
        press(view, at: NSPoint(x: rect.midX, y: rect.midY))
        wait()
        XCTAssertEqual(opened.map(\.absoluteString), ["https://claude.ai/artifact/abc"])
        XCTAssertEqual(answers, [])
    }

    func testARemovedViewFiresNothing() throws {
        let (host, view) = try optionView()
        press(view)
        host.window?.contentView = nil
        wait()
        XCTAssertEqual(answers, [])
    }

    func testAPartOptionIsPickedOnlyByAPlainClick() throws {
        var picked = 0
        let row = ChiefOptionRow(option: ChiefAsk.Option(label: "First choice"),
                                 recommended: true, prominent: false, selected: false,
                                 pick: { picked += 1 })
        let host = mount(row, height: 100)
        let view = try text("First choice", in: host)
        press(view, dragTo: NSPoint(x: 60, y: 6))
        wait()
        XCTAssertEqual(picked, 0)
        view.setSelectedRange(NSRange(location: 0, length: 0))
        press(view)
        wait()
        XCTAssertEqual(picked, 1)
    }

    func testALongOptionIsDrawnWholeInANarrowColumn() throws {
        let why = String(repeating: "the spend fix goes first in the queue ", count: 8)
            + "to the last word"
        let name = "Keep it as one card (recommended)"
        let row = ChiefOptionRow(option: ChiefAsk.Option(label: name, detail: why),
                                 recommended: true, prominent: true, selected: nil,
                                 pick: {})
        let host = mount(row.frame(width: 360), width: 360, height: 700)
        let drawn = try text(why, in: host)
        let layout = try XCTUnwrap(drawn.layoutManager)
        let container = try XCTUnwrap(drawn.textContainer)
        layout.ensureLayout(for: container)
        let needed = layout.usedRect(for: container).height
        XCTAssertGreaterThan(needed, 3 * 13)        // it wraps, several lines
        XCTAssertGreaterThanOrEqual(drawn.frame.height, needed - 1)
        XCTAssertEqual(NSMaxRange(layout.glyphRange(for: container)),
                       layout.numberOfGlyphs)
        // The tag says it once: the words beside it do not.
        XCTAssertEqual(try text("Keep it as one card", in: host).string,
                       "Keep it as one card")
    }

    // MARK: - One press at a time

    /// A real click through the window: the text view tracks the queued
    /// release itself; a SwiftUI button takes the two sends.
    private func click(_ host: NSView, at point: NSPoint, onWords: Bool = false) {
        guard let window = host.window else { return XCTFail("no window") }
        func make(_ type: NSEvent.EventType) -> NSEvent {
            NSEvent.mouseEvent(with: type, location: point, modifierFlags: [],
                               timestamp: ProcessInfo.processInfo.systemUptime,
                               windowNumber: window.windowNumber, context: nil,
                               eventNumber: 0, clickCount: 1, pressure: 1)!
        }
        if onWords {
            NSApp.postEvent(make(.leftMouseUp), atStart: false)
            window.sendEvent(make(.leftMouseDown))
        } else {
            window.sendEvent(make(.leftMouseDown))
            window.sendEvent(make(.leftMouseUp))
        }
        PumpWait.turn(0.05)
        while NSApp.nextEvent(matching: [.leftMouseUp], until: Date(), inMode: .default,
                              dequeue: true) != nil {}
    }

    private func clickWords(_ words: String, in host: NSView) throws {
        let view = try text(words, in: host)
        click(host, at: view.convert(NSPoint(x: 3, y: 6), to: nil), onWords: true)
    }

    /// The empty space of an answer's row, right of its words.
    private func clickGround(_ words: String, in host: NSView) throws {
        let view = try text(words, in: host)
        let row = view.convert(view.bounds, to: nil)
        click(host, at: NSPoint(x: host.bounds.width - 40, y: row.midY))
    }

    func testSendTakesAPickStillWaiting() throws {
        holdPresses()
        let json = """
            {"header": "One", "question": "Which part?",
             "options": [{"label": "First"}, {"label": "Second"}]}
            """
        let part = try JSONDecoder().decode(ChiefAskPart.self, from: Data(json.utf8))
        let ask = ChiefAsk(id: "p1", who: "Lead", question: "Which part?", questions: [part])
        var picture = Snapshot()
        picture.mission.chiefAsks = [ask]
        var sent: [AskWire] = []
        let presses = AskPresses(
            seconds: 60,
            send: { sent.append($0); return ActionResult(ok: true, detail: "") },
            snapshot: { picture }, track: { _, _ in }, countUndo: { _ in })
        let list = ChiefQueueList(
            asks: [ask], snoozeChoices: [], onSnooze: { _, _ in "" }, onDismiss: { _ in "" },
            onChat: { _ in }, presses: presses)
        let host = mount(list)
        try clickGround("First", in: host)
        settle(host)
        try clickWords("Second", in: host)
        // Send sits under the part's Other field.
        func fields(_ v: NSView) -> [NSTextField] {
            ((v as? NSTextField).map { [$0] } ?? []) + v.subviews.flatMap(fields)
        }
        let field = try XCTUnwrap(fields(host).last)
        let box = field.convert(field.bounds, to: nil)
        click(host, at: NSPoint(x: box.minX + 20, y: box.minY - 16))
        endTheWait()
        presses.flush()
        PumpWait.turn(0.1)
        XCTAssertEqual(sent, [.queueParts(id: "p1", picks: [.init(option: 2)])])
    }

    func testAClickOnAnotherRowDropsTheWaitingAnswer() throws {
        holdPresses()
        let (host, _) = try optionView()
        try clickWords(label, in: host)
        try clickGround("No", in: host)
        endTheWait()
        XCTAssertEqual(answers, [2])
    }

    func testTheSecondAnswerClickedIsTheOneSent() throws {
        holdPresses()
        let (host, _) = try optionView()
        try clickWords(label, in: host)
        try clickWords("No", in: host)
        endTheWait()
        XCTAssertEqual(answers, [2])
    }

    func testAnotherQuestionsActionSendsTheWaitingAnswer() throws {
        holdPresses()
        var sent: [String] = []
        let asks = [
            ChiefAsk(id: "a1", who: "One", question: "First?",
                     options: [ChiefAsk.Option(label: "Alpha"), ChiefAsk.Option(label: "Beta")]),
            ChiefAsk(id: "a2", who: "Two", question: "Second?",
                     options: [ChiefAsk.Option(label: "Gamma"), ChiefAsk.Option(label: "Delta")]),
        ]
        let list = VStack {
            ForEach(asks) { ask in self.rows(ask) { sent.append("\(ask.id):\($0)") } }
        }
        let host = mount(list)
        // The other question's row.
        try clickWords("Alpha", in: host)
        try clickGround("Delta", in: host)
        endTheWait()
        XCTAssertEqual(sent.sorted(), ["a1:1", "a2:2"])
        // A drag across the other question's answer selects, and sends the first.
        sent = []
        try clickWords("Beta", in: host)
        press(try text("Gamma", in: host), dragTo: NSPoint(x: 30, y: 6))
        endTheWait()
        XCTAssertEqual(sent, ["a1:2"])
    }

    func testAPlainPressKeepsAFieldsCaret() throws {
        let (host, _) = try optionView()
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 200, height: 22))
        field.stringValue = "typed words"
        host.addSubview(field)
        let window = try XCTUnwrap(host.window)
        XCTAssertTrue(window.makeFirstResponder(field))
        field.currentEditor()?.selectedRange = NSRange(location: 5, length: 0)
        try clickWords(label, in: host)
        XCTAssertEqual(field.currentEditor()?.selectedRange, NSRange(location: 5, length: 0))
    }

    func testAPlainPressLeavesTheCaretWhereItWas() throws {
        let (host, view) = try optionView()
        let composer = NSTextView(frame: NSRect(x: 0, y: 0, width: 200, height: 20))
        host.addSubview(composer)
        let window = try XCTUnwrap(host.window)
        XCTAssertTrue(window.makeFirstResponder(composer))
        try clickWords(label, in: host)
        XCTAssertTrue(window.firstResponder === composer, "the composer lost the caret")
        wait()
        XCTAssertEqual(answers, [1])
        XCTAssertEqual(view.selectedRange().length, 0)
    }

    func testAQuestionAndItsAnswersAreSelectableWords() throws {
        let (host, _) = try optionView()
        for words in ["Which one?", label, "Runs the gates", "No"] {
            XCTAssertTrue(try text(words, in: host).isSelectable, words)
        }
    }
}
