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
/// updates and wakes, and the draft's writes to disk. Counts, never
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
        // Tear the hosted pane down, so nothing of one test (a send's
        // late `sentAt` reset, a refused send's words put back) lands in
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

    /// A window whose key state the test sets: a test process is often
    /// never the active app, so a real window cannot be made key on demand.
    private final class KeyWindow: NSWindow {
        var key = true
        override var isKeyWindow: Bool { key }
    }

    private func hostedChat(bubbles: Int = 60, window made: NSWindow? = nil)
        -> (DaemonClient, NSHostingView<MissionChatPane>) {
        _ = NSApplication.shared
        let client = DaemonClient()
        feed(client, otherIdle: 0)
        CommChatFeed.shared.adopt(turns: turns(bubbles), session: session)
        let pane = MissionChatPane(session: session, client: client, status: "ready",
                                   name: "Redraw", canSend: true, chips: false)
        let host = NSHostingView(rootView: pane)
        let window = made ?? NSWindow(contentRect: NSRect(x: 0, y: 0, width: 900, height: 700),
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

    /// Everything the tests count, as one value to hold still. `wakes` is
    /// left out where the caret breathes (a key window's overlay ticks).
    private func counters(wakes: Bool = true) -> [Int] {
        #if DEBUG
        return [MissionChatPane.bodyEvaluations, Markdown.parses, Markdown.inlines,
                CyberTextFieldMac.updates, wakes ? CyberFieldOverlay.wakes : 0,
                CommDrafts.writes]
        #else
        return []
        #endif
    }

    /// Wait until the counters (and the field's words) have held still.
    private func settle(_ host: NSView, _ f: CyberFieldNSView? = nil,
                        wakes: Bool = true,
                        _ what: String = "the chat never held still") {
        XCTAssertTrue(PumpWait.quiet(host: host) {
            [self.counters(wakes: wakes), [f?.textView.string.count ?? 0]]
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
        CyberFieldOverlay.wakes = 0
        CommDrafts.writes = 0
        #endif
    }

    private func reading(_ name: String) -> String {
        #if DEBUG
        let line = "\(name): body=\(MissionChatPane.bodyEvaluations) parses=\(Markdown.parses) "
            + "inlines=\(Markdown.inlines) updates=\(CyberTextFieldMac.updates) "
            + "wakes=\(CyberFieldOverlay.wakes) writes=\(CommDrafts.writes)"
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
        // Hosting's own tail (a late pane body, a late field update, the
        // overlay's wake) must land before counting starts.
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
        XCTAssertEqual(CyberFieldOverlay.wakes, 0, line)
        #endif
    }

    /// The question queue is one of the chat's own facts (a card's buttons):
    /// a change redraws the pane once, the same queue again redraws nothing.
    func testAQueueChangeRedrawsTheChatOnce() throws {
        let (client, host) = hostedChat(bubbles: 4)
        settle(host, nil, "the chat never held still after hosting")
        let ask = try JSONDecoder().decode(ChiefAsk.self, from: Data(
            #"{"id": "a", "question": "Which?", "options": [{"label": "One"}]}"#.utf8))
        func push() {
            frames += 1
            var snap = Snapshot()
            snap.generatedAt = Double(frames)
            snap.agents.running = [agent(session), agent(other)]
            snap.mission.chiefAsks = [ask]
            client.apply(snap, normalized: "frame-\(frames)-asks", via: "test")
        }
        zero()
        push()
        settle(host, nil, "the chat never held still after the queue moved")
        #if DEBUG
        XCTAssertEqual(MissionChatPane.bodyEvaluations, 1, reading("queue"))
        #endif
        zero()
        push()
        settle(host, nil, "the chat never held still after the same queue")
        #if DEBUG
        XCTAssertEqual(MissionChatPane.bodyEvaluations, 0, reading("same queue"))
        #endif
    }

    // MARK: - The window giving up and taking key

    /// The caret breathes again when the panel takes key back: the field
    /// keeps the first responder across another window taking key, so no
    /// focus change and no SwiftUI update would wake it — the window's own
    /// key change must.
    func testTheCaretBreathesAgainWhenTheWindowTakesKeyBack() throws {
        let keyed = KeyWindow(contentRect: NSRect(x: 0, y: 0, width: 900, height: 700),
                              styleMask: [.titled], backing: .buffered, defer: false)
        let (_, host) = hostedChat(bubbles: 4, window: keyed)
        let f = try XCTUnwrap(field(in: host))
        XCTAssertTrue(keyed.makeFirstResponder(f.textView))
        f.overlay.wake()
        XCTAssertTrue(PumpWait.until { f.hasCaret }, "the caret never appeared")
        settle(host, f, wakes: false)
        XCTAssertTrue(f.hasCaret)
        #if DEBUG
        // Under Reduce Motion the caret holds still and runs no clock
        // (`CyberFieldOverlay.wake`); GitHub's hosted runner has it on.
        let breathes = !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        XCTAssertEqual(f.overlay.ticking, breathes, "the caret breathes in the key window unless Reduce Motion is on")
        #endif
        // Another window takes key (Cmd-Tab, the card window, Settings).
        keyed.key = false
        NotificationCenter.default.post(name: NSWindow.didResignKeyNotification, object: keyed)
        XCTAssertTrue(PumpWait.until { !f.hasCaret }, "the caret never went")
        settle(host, f, wakes: false)
        XCTAssertFalse(f.hasCaret)
        #if DEBUG
        XCTAssertFalse(f.overlay.ticking, "no caret, no clock, in a window without key")
        #endif
        // And gives it back: the field never lost the first responder.
        zero()
        keyed.key = true
        NotificationCenter.default.post(name: NSWindow.didBecomeKeyNotification, object: keyed)
        XCTAssertTrue(PumpWait.until { f.hasCaret }, "the caret never came back")
        settle(host, f, wakes: false)
        XCTAssertTrue(f.hasCaret, "the field kept the first responder")
        let line = reading("key back")
        #if DEBUG
        XCTAssertGreaterThan(CyberFieldOverlay.wakes, 0, line)
        XCTAssertEqual(f.overlay.ticking, breathes, "the caret breathes again unless Reduce Motion is on")
        XCTAssertEqual(MissionChatPane.bodyEvaluations, 0, line)
        XCTAssertEqual(CyberTextFieldMac.updates, 0, "no SwiftUI update was needed: \(line)")
        #endif
        XCTAssertEqual(f.placeholder.frame.minX, f.cell.width + 4,
                       "the placeholder moved aside for the caret again")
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
        // Let the send's own work — a refused send's words put back —
        // finish inside this test, not the next one: take the hosted pane
        // down (the edge sweep's late `sentAt` reset then lands on a view
        // that no longer exists) and wait for the refusal's words.
        window?.contentView = nil
        XCTAssertTrue(PumpWait.until(timeout: CyberField.enterTime + 0.4) {
            CommDrafts.text(session) == "kept words"
        }, "the refused send's words never came back")
    }
}
