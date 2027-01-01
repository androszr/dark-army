import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// Typing and scrolling in the chat must not redraw the chat
/// (`plans/2026-12-06-comm-chat-typing-scroll-lag.md`).
///
/// The pane is hosted the way `BoardScrollRedrawTests` hosts the board — a
/// real window, a seeded client fed through `apply`, the stream's own route —
/// over a journal handed straight to the feed (`CommChatFeed.adopt`, which
/// also keeps the feed from reading the Mac). Then the counters the plan
/// names are read: the pane's body, the renderer's parses, the field's
/// updates, and the draft's writes to disk. Counts, never
/// durations: a hosted test under fleet load is slow but still counts true.
@MainActor
final class CommChatRedrawTests: XCTestCase {
    private let session = "comm-redraw-chat"
    private let other = "comm-redraw-other"
    private var suite = ""
    private var window: NSWindow?

    override func setUp() async throws {
        try await super.setUp()
        suite = "comm-redraw-\(UUID().uuidString)"
        CommDrafts.defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        CommDrafts.reset()
    }

    override func tearDown() async throws {
        // Tear the hosted pane down, so nothing of one test (a refused
        // send's words put back) lands in
        // the next test's counters.
        window?.contentView = nil
        window?.orderOut(nil)
        window?.close()
        window = nil
        CommChatFeed.shared.forget(session)
        CommDrafts.defaults.removePersistentDomain(forName: suite)
        CommDrafts.defaults = .standard
        CommDrafts.reset()
        try await super.tearDown()
    }

    // MARK: - The harness

    /// An agent's answer in real markdown, about 900 characters: a heading,
    /// three bullets, a fenced block and a bold run.
    private func answer(_ i: Int) -> String {
        """
        ## Step \(i): what changed and why

        The **memo** keeps each parsed message, so a row scrolled back into view \
        is drawn from what was already read rather than parsed again (answer \(i)).

        - The first point names the file that moved and the reason it moved.
        - The second point says what a person sees, which is nothing new at all.
        - The third point says how the test counts it, in plain words, number \(i).

        ```
        swift test --filter CommChatRedrawTests   # \(i)
        cd host && .venv/bin/pytest -q tests/test_comm_chat.py
        ```

        A closing paragraph long enough to wrap across the column a couple of \
        times, so the row has a real height and the conversation a real length \
        to scroll through, which is the whole point of hosting sixty of them.
        """
    }

    private func turns(_ count: Int) -> [CommChat.Turn] {
        var out: [CommChat.Turn] = []
        var seq = 0
        for i in 0..<count {
            out.append(CommChat.Turn(seq: seq, kind: "user", ts: Double(seq),
                                     text: "Question number \(i)?"))
            seq += 1
            out.append(CommChat.Turn(seq: seq, kind: "agent", ts: Double(seq), text: answer(i)))
            seq += 1
        }
        return out
    }

    private func agent(_ id: String, idle: Double = 0) -> Agent {
        var a = Agent.stub(sessionId: id)
        a.nickname = id
        a.idleSeconds = idle
        a.canTerminalInput = true
        return a
    }

    private var frames = 0

    /// One frame through `apply`: the chat's session working, the other
    /// session idle for `otherIdle` seconds.
    private func feed(_ client: DaemonClient, otherIdle: Double) {
        frames += 1
        var snap = Snapshot()
        snap.generatedAt = Double(frames)
        snap.agents.running = [agent(session), agent(other, idle: otherIdle)]
        client.apply(snap, normalized: "frame-\(frames)-\(otherIdle)", via: "test")
    }

    private func hostedChat(bubbles: Int = 60)
        -> (DaemonClient, NSHostingView<MissionChatPane>) {
        _ = NSApplication.shared
        let client = DaemonClient()
        feed(client, otherIdle: 0)
        CommChatFeed.shared.adopt(turns: turns(bubbles), session: session)
        let pane = MissionChatPane(session: session, client: client, status: "ready",
                                   name: "Redraw", canSend: true, chips: false)
        let host = NSHostingView(rootView: pane)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 900, height: 700),
                              styleMask: [.titled], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.makeKeyAndOrderFront(nil)
        self.window = window
        // Wait for the pane to be drawn: the field exists and the
        // conversation has its length (a long one is tall), then for both to
        // hold still.
        let tall: CGFloat = bubbles >= 20 ? 2000 : 0
        XCTAssertTrue(PumpWait.until {
            host.layoutSubtreeIfNeeded()
            return self.field(in: host) != nil
                && (self.scroller(in: host)?.documentView?.frame.height ?? 0) > tall
        }, "the hosted chat never drew its field and conversation")
        XCTAssertTrue(PumpWait.quiet(host: host, hold: 0.05) {
            [self.field(in: host) == nil ? 0 : 1,
             Int(self.scroller(in: host)?.documentView?.frame.height ?? 0)]
        }, "the hosted chat never held still")
        return (client, host)
    }

    /// Everything the tests count, as one value to hold still.
    private func counters() -> [Int] {
        #if DEBUG
        return [MissionChatPane.bodyEvaluations, Markdown.parses, Markdown.inlines,
                CyberTextFieldMac.updates, CommDrafts.writes]
        #else
        return []
        #endif
    }

    /// Wait until the counters (and the field's words) have held still.
    private func settle(_ host: NSView, _ f: CyberFieldNSView? = nil,
                        _ what: String = "the chat never held still") {
        XCTAssertTrue(PumpWait.quiet(host: host) {
            [self.counters(), [f?.textView.string.count ?? 0]]
        }, what)
    }

    private func field(in view: NSView) -> CyberFieldNSView? {
        if let f = view as? CyberFieldNSView { return f }
        for sub in view.subviews { if let f = field(in: sub) { return f } }
        return nil
    }

    /// The conversation: the tallest document in the window.
    private func scroller(in view: NSView) -> NSScrollView? {
        func all(_ v: NSView) -> [NSScrollView] {
            ((v as? NSScrollView).map { [$0] } ?? []) + v.subviews.flatMap(all)
        }
        return all(view).max {
            ($0.documentView?.frame.height ?? 0) < ($1.documentView?.frame.height ?? 0)
        }
    }

    private func zero() {
        #if DEBUG
        MissionChatPane.bodyEvaluations = 0
        Markdown.parses = 0
        Markdown.inlines = 0
        CyberTextFieldMac.updates = 0
        CommDrafts.writes = 0
        #endif
    }

    private func reading(_ name: String) -> String {
        #if DEBUG
        let line = "\(name): body=\(MissionChatPane.bodyEvaluations) parses=\(Markdown.parses) "
            + "inlines=\(Markdown.inlines) updates=\(CyberTextFieldMac.updates) "
            + "writes=\(CommDrafts.writes)"
        print("COMM-REDRAW \(line)")
        return line
        #else
        return name
        #endif
    }

    // MARK: - Typing

    /// Sixty quick keystrokes redraw the composer alone: the conversation
    /// re-runs no body and re-reads no message, and the draft reaches the
    /// disk at most once per pause; a pause the machine makes counts.
    func testSixtyKeystrokesRedrawOnlyTheComposer() throws {
        let (_, host) = hostedChat()
        let f = try XCTUnwrap(field(in: host))
        XCTAssertTrue(window!.makeFirstResponder(f.textView))
        settle(host, f)
        zero()
        // A pause the machine itself makes (a stall of about `persistDelay`
        // between two keystrokes) lets the debounce fire mid-typing: one
        // write per pause is the intended behaviour, so count those gaps.
        var longGaps = 0
        var previous: Date?
        for i in 0..<60 {
            let now = Date()
            if let before = previous,
               now.timeIntervalSince(before) >= CommDrafts.persistDelay - 0.05 {
                longGaps += 1
            }
            previous = now
            f.textView.insertText(i % 6 == 5 ? " " : "x",
                                  replacementRange: f.textView.selectedRange())
            PumpWait.turn(0.002)
        }
        // The draft's one write waits out `persistDelay`: wait for the write
        // the at-most-one assertion below is bounding.
        XCTAssertTrue(PumpWait.until(timeout: CommDrafts.persistDelay + 2) {
            CommDrafts.writes >= 1
        }, "the draft never reached the disk")
        settle(host, f)
        let line = reading("typing")
        print("COMM-REDRAW typing longGaps=\(longGaps)")
        XCTAssertEqual(f.textView.string.count, 60, "every keystroke landed")
        #if DEBUG
        XCTAssertEqual(MissionChatPane.bodyEvaluations, 0, line)
        XCTAssertEqual(Markdown.parses, 0, line)
        XCTAssertEqual(Markdown.inlines, 0, line)
        XCTAssertLessThanOrEqual(CommDrafts.writes, 1 + longGaps, line + " longGaps=\(longGaps)")
        XCTAssertLessThanOrEqual(CyberTextFieldMac.updates, 62, line)
        #endif
    }

    // MARK: - Scrolling

    /// Scrolling a long conversation up and back down re-reads no message
    /// and re-runs no body.
    func testScrollingReparsesNothing() throws {
        let (_, host) = hostedChat()
        let scroller = try XCTUnwrap(scroller(in: host))
        let clip = scroller.contentView
        let reach = (scroller.documentView?.frame.height ?? 0) - clip.bounds.height
        XCTAssertGreaterThan(reach, 2000, "the conversation must be long enough to scroll")
        // From wherever the chat opened, 4000 pt towards the far end in
        // 40 pt steps, then all the way back.
        let start = clip.bounds.origin.y
        let target = start > reach / 2 ? max(0, start - 4000) : min(reach, start + 4000)
        XCTAssertGreaterThan(abs(target - start), 2000, "the scroll must travel")
        // Hosting's own tail (a late pane body, a late field update) must land before counting starts.
        settle(host, nil, "the chat never held still after hosting")
        zero()
        var travelled: CGFloat = 0
        for end in [target, start] {
            var y = clip.bounds.origin.y
            while abs(end - y) > 0.5 {
                y = end > y ? min(end, y + 40) : max(end, y - 40)
                clip.scroll(to: NSPoint(x: 0, y: y))
                scroller.reflectScrolledClipView(clip)
                host.layoutSubtreeIfNeeded()
                window!.displayIfNeeded()
                travelled += 40
            }
        }
        print("COMM-REDRAW scroll start=\(start) target=\(target) reach=\(reach) travelled=\(travelled)")
        settle(host, nil, "the chat never held still after scrolling")
        let line = reading("scrolling")
        #if DEBUG
        XCTAssertEqual(Markdown.parses, 0, line)
        XCTAssertEqual(Markdown.inlines, 0, line)
        XCTAssertEqual(MissionChatPane.bodyEvaluations, 0, line)
        #endif
    }

    // MARK: - Frames about other agents

    /// Twenty once-a-second frames that change only another session redraw
    /// nothing of the chat and leave the field untouched.
    func testAgentsOnlyFramesRedrawNoChat() throws {
        let (client, host) = hostedChat()
        // Hosting's own tail must land before counting starts.
        settle(host, nil, "the chat never held still after hosting")
        zero()
        for tick in 1...20 {
            feed(client, otherIdle: Double(tick))
            XCTAssertEqual(client.snapshot.generatedAt, Double(frames), "the frame landed")
            PumpWait.turn(0.01)
        }
        settle(host, nil, "the chat never held still after the frames")
        XCTAssertEqual(client.snapshot.agents.row(session: other)?.0.idleSeconds, 20,
                       "the frames landed")
        let line = reading("frames")
        #if DEBUG
        XCTAssertEqual(MissionChatPane.bodyEvaluations, 0, line)
        XCTAssertEqual(CyberTextFieldMac.updates, 0, line)
        #endif
    }

    /// The question queue is one of the chat's own facts (a card's buttons):
    /// a change redraws the pane once, the same queue again redraws nothing.
    func testAQueueChangeRedrawsTheChatOnce() throws {
        let (client, host) = hostedChat(bubbles: 4)
        settle(host, nil, "the chat never held still after hosting")
        let ask = try JSONDecoder().decode(ChiefAsk.self, from: Data(
            #"{"id": "a", "question": "Which?", "options": [{"label": "One"}]}"#.utf8))
        // The same frame also says which card started the row.
        let card = try JSONDecoder().decode(BoardCard.self, from: Data(
            #"{"id": "c1", "title": "Fix the chat", "summary": "It says nothing."}"#.utf8))
        func push() {
            frames += 1
            var snap = Snapshot()
            snap.generatedAt = Double(frames)
            var mine = agent(session)
            mine.originBy = "card-start"
            mine.originCard = card.id
            snap.agents.running = [mine, agent(other)]
            snap.board.cards = [card]
            snap.mission.chiefAsks = [ask]
            client.apply(snap, normalized: "frame-\(frames)-asks", via: "test")
        }
        zero()
        push()
        settle(host, nil, "the chat never held still after the queue moved")
        XCTAssertEqual(CommRowFeed.shared.box(session).facts.request?.title, "Fix the chat")
        #if DEBUG
        XCTAssertEqual(MissionChatPane.bodyEvaluations, 1, reading("queue"))
        #endif
        zero()
        push()
        settle(host, nil, "the chat never held still after the same queue")
        #if DEBUG
        XCTAssertEqual(MissionChatPane.bodyEvaluations, 0, reading("same queue"))
        #endif
        try assertOnlyWhatChangedIsDrawnAndRead(client, host)
    }

    /// The pane may run for any fact; a message is drawn again only when
    /// something it shows changed, and a new step reads only what was said
    /// since the person's last words.
    private func assertOnlyWhatChangedIsDrawnAndRead(
        _ client: DaemonClient, _ host: NSHostingView<MissionChatPane>) throws {
        #if DEBUG
        var list = turns(4)
        list[3].text += "\n\nSee 3c4112cd."
        list[3].names = [CommChat.NameRef(code: "3c4112cd", id: "c2", name: "Lark")]
        var title = "Old heron"
        var question = 0
        func push() throws {
            question += 1
            let ask = try JSONDecoder().decode(ChiefAsk.self, from: Data(
                #"{"id": "q\#(question)", "question": "Which \#(question)?", "options": []}"#.utf8))
            let card = try JSONDecoder().decode(BoardCard.self, from: Data(
                #"{"id": "c2", "title": "\#(title)"}"#.utf8))
            frames += 1
            var snap = Snapshot()
            snap.generatedAt = Double(frames)
            snap.agents.running = [agent(session), agent(other)]
            snap.board.cards = [card]
            snap.mission.chiefAsks = [ask]
            client.apply(snap, normalized: "frame-\(frames)-facts", via: "test")
        }
        func drawn(_ what: String, _ rows: Int, _ change: () throws -> Void) throws {
            settle(host, nil, "the chat never held still before \(what)")
            MissionChatPane.rowsDrawn = 0
            CommChat.turnsRead = 0
            try change()
            settle(host, nil, "the chat never held still after \(what)")
            XCTAssertEqual(MissionChatPane.rowsDrawn, rows, what)
        }
        try push()
        CommChatFeed.shared.adopt(turns: list, session: session)
        try drawn("another fact of the chat", 0) { try push() }
        try drawn("a tool step", 0) {
            list.append(CommChat.Turn(seq: 8, kind: "tool", ts: 8, text: "", tool: "Read"))
            CommChatFeed.shared.adopt(turns: list, session: session)
        }
        // The person's last words are turn 6: it and the two after it.
        XCTAssertEqual(CommChat.turnsRead, 3, "a tool step read the whole conversation")
        try drawn("a changed message", 1) {
            list[5].text += "\n\nAnd one more line."
            CommChatFeed.shared.adopt(turns: list, session: session)
        }
        try drawn("a renamed card", 1) {
            title = "New heron"
            try push()
        }
        XCTAssertTrue(words(in: host).contains { $0.contains("New heron") },
                      "the renamed card's new name is not shown")
        #endif
    }

    private func words(in view: NSView) -> [String] {
        ((view as? NSTextView).map { [$0.string] } ?? []) + view.subviews.flatMap(words(in:))
    }

    // MARK: - The draft on disk

    /// A draft left for a moment is on disk; a sent one is gone from it.
    func testADraftLandsAfterAPauseAndLeavesOnSend() throws {
        let (_, host) = hostedChat(bubbles: 4)
        let f = try XCTUnwrap(field(in: host))
        XCTAssertTrue(window!.makeFirstResponder(f.textView))
        settle(host, f)
        let written = CommDrafts.writes
        for word in ["kept", " ", "words"] {
            f.textView.insertText(word, replacementRange: f.textView.selectedRange())
            PumpWait.turn(0.02)
        }
        // Past `CommDrafts.persistDelay` (0.5 s): wait for the write itself,
        // not a padded guess at it.
        XCTAssertTrue(PumpWait.until(timeout: CommDrafts.persistDelay + 2) {
            CommDrafts.writes > written
        }, "the paused draft never reached the disk")
        CommDrafts.reset()  // a relaunch reads the defaults again
        XCTAssertEqual(CommDrafts.text(session), "kept words", "a paused draft is on disk")
        // Send: Return on the field, the composer's own route.
        f.textView.onSubmit()
        CommDrafts.reset()
        XCTAssertEqual(CommDrafts.text(session), "", "a sent draft is gone from disk")
        // Let the send's own work finish inside this test, not the next one:
        // take the hosted pane down and wait for the refused words, which
        // stand above the field as not sent.
        window?.contentView = nil
        XCTAssertTrue(PumpWait.until(timeout: 3) {
            ChatUnsent.shared.chats.values.joined()
                .contains { $0.text == "kept words" && $0.state == .unsent }
        }, "the refused send's words never came back")
    }
}
