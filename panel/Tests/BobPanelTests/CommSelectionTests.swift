import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// Selecting across messages in the Mac chat (21 Dec 2026,
/// `plans/2026-12-21-chat-select-across-lines.md`): the range model, the
/// copy format and, in a hosted pane, the gestures that make a range.
@MainActor
final class CommSelectionTests: XCTestCase {
    private func bubble(_ id: Int, _ role: CommChat.Role, _ text: String,
                        ts: Double = 0) -> CommChat.Bubble {
        CommChat.Bubble(id: id, role: role, text: text, ts: ts, lastSeq: id)
    }

    private var chat: [CommChat.Bubble] {
        [bubble(0, .person, "Hello there"),
         bubble(1, .agent, "## Plan\n\n- **one**\n- two"),
         bubble(2, .steps, "ran Read"),
         bubble(3, .agent, "Done."),
         bubble(4, .note, "compacted"),
         bubble(5, .person, "Thanks")]
    }

    private func model() -> (CommTranscriptSelection, () -> [String]) {
        let selection = CommTranscriptSelection()
        var written: [String] = []
        selection.source = { (self.chat, "Chief") }
        selection.write = { written.append($0) }
        return (selection, { written })
    }

    // MARK: - The model

    func testClickThenExtendGivesTheClosedRangeInEitherDirection() {
        let (selection, _) = model()
        selection.click(2)
        selection.extend(to: 5, via: .shift)
        XCTAssertEqual(selection.range, 2...5)
        XCTAssertEqual(selection.via, .shift)
        selection.click(5)
        XCTAssertNil(selection.range)
        selection.extend(to: 1, via: .drag)
        XCTAssertEqual(selection.range, 1...5)
    }

    func testSelectAllCoversTheFirstToTheLastMessage() {
        let (selection, _) = model()
        selection.selectAll()
        XCTAssertEqual(selection.range, 0...5)
        XCTAssertEqual(selection.via, .all)
        XCTAssertTrue(selection.contains(3))
    }

    func testAPlainClickClearsTheRange() {
        let (selection, _) = model()
        selection.selectAll()
        selection.click(1)
        XCTAssertNil(selection.range)
        XCTAssertFalse(selection.contains(1))
    }

    func testTheCopyNamesWhoSaidWhatOldestFirst() {
        let text = CommTranscript.copyText(chat, in: 0...5, name: "Chief")
        XCTAssertEqual(text, "You\n\nHello there\n\nChief\n\nPlan\n\n- one\n- two\n\nDone.\n\nYou\n\nThanks")
    }

    func testAStepsRowAndANoteAreLeftOut() {
        let text = CommTranscript.copyText(chat, in: 0...5, name: "Chief")
        XCTAssertFalse(text.contains("ran Read"))
        XCTAssertFalse(text.contains("compacted"))
    }

    func testTheRangeOnlyCopiesItsOwnMessages() {
        let text = CommTranscript.copyText(chat, in: 1...3, name: "Chief")
        XCTAssertFalse(text.contains("Hello there"))
        XCTAssertFalse(text.contains("Thanks"))
        XCTAssertTrue(text.hasPrefix("Chief"))
    }

    func testAStampedMessageNamesItsTime() {
        let stamped = [bubble(0, .person, "Hi", ts: 1_800_000_000)]
        let text = CommTranscript.copyText(stamped, in: 0...0, name: "Chief")
        XCTAssertEqual(text, "You · \(CommChat.clock(1_800_000_000))\n\nHi")
    }

    func testAFoldedMessageIsCopiedInFull() {
        let long = String(repeating: "A very long line of words. ", count: 40)
        let text = CommTranscript.copyText([bubble(0, .person, long)], in: 0...0, name: "Chief")
        XCTAssertTrue(text.contains(long))
    }

    func testCopyWritesThroughTheSeamAndNothingWithoutARange() {
        let (selection, written) = model()
        selection.copy()
        XCTAssertTrue(written().isEmpty)
        selection.click(0)
        selection.extend(to: 1, via: .shift)
        selection.copy()
        XCTAssertEqual(written().count, 1)
        XCTAssertTrue(written()[0].hasPrefix("You\n\nHello there"))
    }

    // MARK: - A hosted chat

    private let session = "comm-select-chat"
    private var window: NSWindow?

    override func tearDown() async throws {
        ChatProseTextView.pointer = { $0.mouseLocationOutsideOfEventStream }
        window?.contentView = nil
        window?.orderOut(nil)
        window?.close()
        window = nil
        CommChatFeed.shared.forget(session)
        try await super.tearDown()
    }

    private func reply(_ i: Int) -> String {
        """
        ## Step \(i): what changed

        - The first point of \(i).
        - The second point of \(i).
        - The third point of \(i).

        ```
        swift test --filter Select\(i)
        ```
        """
    }

    private func hosted() throws -> [Int: ChatProseTextView] {
        _ = NSApplication.shared
        let client = DaemonClient()
        var snap = Snapshot()
        snap.generatedAt = 1
        var agent = Agent.stub(sessionId: session)
        agent.nickname = session
        agent.canTerminalInput = true
        snap.agents.running = [agent]
        client.apply(snap, normalized: "frame-select", via: "test")
        var turns: [CommChat.Turn] = []
        for i in 0..<4 {
            turns.append(CommChat.Turn(seq: 2 * i, kind: "user", ts: 0, text: "Question \(i)?"))
            turns.append(CommChat.Turn(seq: 2 * i + 1, kind: "agent", ts: 0, text: reply(i)))
        }
        CommChatFeed.shared.adopt(turns: turns, session: session)
        let pane = MissionChatPane(session: session, client: client, status: "ready",
                                   name: "Select", canSend: true, chips: false)
        let host = NSHostingView(rootView: pane)
        let made = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 900, height: 2400),
                            styleMask: [.titled], backing: .buffered, defer: false)
        made.isReleasedWhenClosed = false
        made.contentView = host
        made.orderBack(nil)
        window = made
        XCTAssertTrue(PumpWait.until {
            host.layoutSubtreeIfNeeded()
            return self.views(in: host).count == 8
        }, "the hosted chat never drew its eight messages")
        return views(in: host)
    }

    private func views(in root: NSView) -> [Int: ChatProseTextView] {
        var found: [Int: ChatProseTextView] = [:]
        func walk(_ view: NSView) {
            if let prose = view as? ChatProseTextView { found[prose.messageId] = prose }
            view.subviews.forEach(walk)
        }
        walk(root)
        return found
    }

    func testEveryMessageIsOneTextRunHoldingItsWholeReply() throws {
        let views = try hosted()
        XCTAssertEqual(views.keys.sorted(), Array(0..<8))
        for i in 0..<4 {
            let text = try XCTUnwrap(views[2 * i + 1]).string
            XCTAssertTrue(text.contains("Step \(i): what changed"))
            XCTAssertTrue(text.contains("The first point of \(i)."))
            XCTAssertTrue(text.contains("The third point of \(i)."))
            XCTAssertTrue(text.contains("swift test --filter Select\(i)"))
            XCTAssertTrue(try XCTUnwrap(views[2 * i]).string.contains("Question \(i)?"))
            let frame = try XCTUnwrap(views[2 * i + 1]).frame
            XCTAssertGreaterThan(frame.height, 40, "a reply with a heading and bullets has height")
        }
    }

    func testShiftClickingASecondMessageSelectsBothAndEverythingBetween() throws {
        let views = try hosted()
        let selection = try XCTUnwrap(views[2]?.selection)
        selection.click(2)
        let target = try XCTUnwrap(views[5])
        let event = try XCTUnwrap(NSEvent.mouseEvent(
            with: .leftMouseDown, location: target.convert(NSPoint(x: 5, y: 5), to: nil),
            modifierFlags: .shift, timestamp: 0, windowNumber: window?.windowNumber ?? 0,
            context: nil, eventNumber: 0, clickCount: 1, pressure: 1))
        target.mouseDown(with: event)
        XCTAssertEqual(selection.range, 2...5)
        XCTAssertEqual(selection.via, .shift)
        XCTAssertTrue(selection.contains(3) && selection.contains(4))
    }

    func testDraggingOutOfAMessageIntoALaterOneSelectsWholeMessages() throws {
        let views = try hosted()
        let start = try XCTUnwrap(views[3])
        let later = try XCTUnwrap(views[7])
        let selection = try XCTUnwrap(start.selection)
        selection.click(3)
        let inside = later.convert(NSPoint(x: 10, y: later.bounds.midY), to: nil)
        ChatProseTextView.pointer = { _ in inside }
        start.setSelectedRanges([NSValue(range: NSRange(location: 0, length: 12))],
                                affinity: .downstream, stillSelecting: true)
        XCTAssertEqual(selection.range, 3...7)
        XCTAssertEqual(selection.via, .drag)
        XCTAssertEqual(start.selectedRange().length, 0, "the message keeps no marks of its own")
        // Dragging back into the first message gives the range up.
        let back = start.convert(NSPoint(x: 10, y: start.bounds.midY), to: nil)
        ChatProseTextView.pointer = { _ in back }
        start.setSelectedRanges([NSValue(range: NSRange(location: 0, length: 12))],
                                affinity: .downstream, stillSelecting: true)
        XCTAssertNil(selection.range)
    }

    func testSelectAllThenCopyGivesTheWholeConversationWithBothSpeakers() throws {
        let views = try hosted()
        let view = try XCTUnwrap(views[1])
        let selection = try XCTUnwrap(view.selection)
        var written: [String] = []
        selection.write = { written.append($0) }
        view.selectAll(nil)
        XCTAssertEqual(selection.range, 0...7)
        view.copy(nil)
        let text = try XCTUnwrap(written.first)
        XCTAssertTrue(text.hasPrefix("You\n\nQuestion 0?"))
        XCTAssertTrue(text.contains("Select\n\nStep 0: what changed"))
        XCTAssertTrue(text.contains("Step 3: what changed"))
    }

    // MARK: - Copy beside the board

    /// Marked words beside the board are what ⌘C copies; the board's own
    /// Copy of the card's title is for when nothing is marked.
    func testMarkedWordsAreCopiedBeforeTheBoardsKey() throws {
        let views = try hosted()
        let made = try XCTUnwrap(window)
        let app = AppDelegate(), desk = app.boardState
        app.panel = made
        app.windowNav.go(.board)
        var card = BoardCard()
        card.id = "a"
        card.title = "Made up"
        card.column = BoardColumn.backlog.rawValue
        app.client.snapshot.board.cards = [card]
        desk.query = ""
        desk.projectFilter = []
        desk.pick.choose(card.id)
        XCTAssertNotNil(desk.chosenCard(in: app.client.snapshot.board))

        func key(_ code: UInt16, _ characters: String,
                 _ flags: NSEvent.ModifierFlags) throws -> NSEvent {
            try XCTUnwrap(NSEvent.keyEvent(
                with: .keyDown, location: .zero, modifierFlags: flags, timestamp: 0,
                windowNumber: made.windowNumber, context: nil, characters: characters,
                charactersIgnoringModifiers: characters, isARepeat: false, keyCode: code))
        }
        let copy = try key(8, "c", .command)

        let message = try XCTUnwrap(views[1])
        XCTAssertTrue(made.makeFirstResponder(message))
        let marked = (message.string as NSString).range(of: "first point")
        message.setSelectedRange(marked)
        XCTAssertNil(app.boardAction(copy), "marked words come before the card's title")

        let private1 = NSPasteboard.withUniqueName()
        defer { private1.releaseGlobally() }
        XCTAssertTrue(message.writeSelection(to: private1, types: message.writablePasteboardTypes))
        let field = NSTextView()
        XCTAssertTrue(field.readSelection(from: private1))
        XCTAssertEqual(field.string, "first point")

        // A range of whole messages has no marks of its own.
        message.setSelectedRange(NSRange(location: 0, length: 0))
        let selection = try XCTUnwrap(message.selection)
        selection.click(1)
        selection.extend(to: 3, via: .shift)
        XCTAssertNil(app.boardAction(copy))
        selection.reset()

        message.setSelectedRange(marked)
        let arrow = try key(125, "\u{F701}", [])
        XCTAssertEqual(app.boardAction(arrow), .move(.down))

        message.setSelectedRange(NSRange(location: 0, length: 0))
        XCTAssertEqual(app.boardAction(copy), .copyTitle)
        desk.pick.choose(nil)
        XCTAssertNil(app.boardAction(copy), "nothing to copy: the key is left alone")
        desk.pick.choose(card.id)

        // SwiftUI's own selectable text, found by what it does.
        let prose = NSHostingView(rootView: Text("Selectable words here").textSelection(.enabled))
        prose.frame = NSRect(x: 0, y: 0, width: 300, height: 40)
        made.contentView = prose
        var text: NSView?
        XCTAssertTrue(PumpWait.until {
            prose.layoutSubtreeIfNeeded()
            func find(_ view: NSView) -> NSView? {
                if view !== prose, view.acceptsFirstResponder,
                   view.responds(to: #selector(NSText.copy(_:))) { return view }
                return view.subviews.lazy.compactMap(find).first
            }
            text = find(prose)
            return text != nil
        }, "SwiftUI drew no selectable text view")
        let drawn = try XCTUnwrap(text)
        XCTAssertTrue(made.makeFirstResponder(drawn))
        drawn.selectAll(nil)
        XCTAssertNil(app.boardAction(copy))
    }

    // MARK: - Audit repairs (dispatch 2)

    /// RULE 1: a held range never outlives its conversation.
    func testResetDropsTheRangeAndTheAnchor() {
        let (selection, _) = model()
        selection.click(1)
        selection.extend(to: 4, via: .drag)
        selection.reset()
        XCTAssertNil(selection.range)
        XCTAssertNil(selection.anchor)
        selection.extend(to: 3, via: .shift)
        XCTAssertEqual(selection.range, 3...3, "no stale anchor from the old session")
    }

    private func proseView(_ text: String, in root: NSView, y: CGFloat) -> ChatProseTextView {
        let view = ChatProseTextView(usingTextLayoutManager: false)
        view.frame = NSRect(x: 0, y: y, width: 300, height: 100)
        view.textStorage?.setAttributedString(NSAttributedString(string: text))
        root.addSubview(view)
        return view
    }

    private func plainWindow() -> NSWindow {
        let made = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 400, height: 500),
                            styleMask: [.titled], backing: .buffered, defer: false)
        made.isReleasedWhenClosed = false
        made.contentView = NSView(frame: NSRect(x: 0, y: 0, width: 400, height: 500))
        window = made
        return made
    }

    /// RULE 2: a message split into several runs answers for all of them.
    func testAMessageSplitIntoRunsIsHitOverEveryRun() throws {
        let root = try XCTUnwrap(plainWindow().contentView)
        let selection = CommTranscriptSelection()
        let top = proseView("run one", in: root, y: 300)
        let picture = proseView("run two", in: root, y: 150)
        let next = proseView("next message", in: root, y: 0)
        selection.register(1, top)
        selection.register(1, picture)
        selection.register(2, next)
        XCTAssertEqual(selection.messageId(atWindowPoint: NSPoint(x: 10, y: 350)), 1)
        XCTAssertEqual(selection.messageId(atWindowPoint: NSPoint(x: 10, y: 160)), 1)
        XCTAssertEqual(selection.messageId(atWindowPoint: NSPoint(x: 10, y: 270)), 1, "the gap a picture leaves")
        XCTAssertEqual(selection.messageId(atWindowPoint: NSPoint(x: 10, y: 50)), 2)
    }

    /// RULE 3: a press elsewhere, and a shift-click, leave no stale marks.
    func testAPressOrAShiftClickClearsOtherMessagesOwnSelection() throws {
        let root = try XCTUnwrap(plainWindow().contentView)
        let selection = CommTranscriptSelection()
        let first = proseView("hello world", in: root, y: 300)
        let second = proseView("second words", in: root, y: 150)
        for (id, view) in [(1, first), (2, second)] {
            view.messageId = id
            view.selection = selection
            selection.register(id, view)
        }
        first.setSelectedRange(NSRange(location: 0, length: 5))
        selection.click(2, from: second)
        XCTAssertEqual(first.selectedRange().length, 0)

        first.setSelectedRange(NSRange(location: 0, length: 5))
        selection.click(1, from: first)
        let event = try XCTUnwrap(NSEvent.mouseEvent(
            with: .leftMouseDown, location: second.convert(NSPoint(x: 5, y: 5), to: nil),
            modifierFlags: .shift, timestamp: 0, windowNumber: window?.windowNumber ?? 0,
            context: nil, eventNumber: 0, clickCount: 1, pressure: 1))
        first.setSelectedRange(NSRange(location: 0, length: 5))
        second.mouseDown(with: event)
        XCTAssertEqual(selection.range, 1...2)
        XCTAssertEqual(first.selectedRange().length, 0, "the anchor keeps no marks beside the highlight")
    }
}
