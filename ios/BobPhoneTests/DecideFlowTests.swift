import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Quick decisions and one check, drawn in a window: the bar stays while the
/// page scrolls, a press can be taken back, a refusal comes back and a
/// verdict is not drawn before the Mac has it. Sample data only; the client
/// is never started and has no channel to the Mac.
@MainActor
final class DecideFlowTests: XCTestCase {
    private var client: PhoneClient!
    private var spokenBefore: Bool?
    private var windows: [UIWindow] = []
    private var frames: [String: CGRect] = [:]

    override func setUp() async throws {
        spokenBefore = SpokenScreen.set(true)
        client = PhoneClient()
        client.receipts.forget()
        client.standForTests(record: try JSONDecoder().decode(PairingRecord.self, from: Data(
            #"{"token":"t","host":"127.0.0.1","port":1,"deviceId":"d"}"#.utf8)))
        RemoteAuth.shared.reset()
        client.status = .live
        client.clock.lastHeard = Date()
        client.snapshot.generatedAt = Date().timeIntervalSince1970
        client.snapshot.board.available = true
        client.snapshot.board.mergeWritable = true
        client.snapshot.board.dispatchEnabled = true
        client.snapshot.board.manualOutcomeWritable = true
        hold(0.3)
    }

    override func tearDown() async throws {
        for window in windows { close(window) }
        windows = []
        CardPress.presses.undo()
        CardPress.presses = LookPresses.shared
        CardPress.isAway = { $0.knowsItIsAway }
        CardPress.authorise = { await RemoteAuth.shared.authorize() }
        client.receipts.forget()
        client = nil
        RemoteAuth.shared.reset()
        SpokenScreen.set(spokenBefore ?? false)
    }

    private func hold(_ seconds: TimeInterval) {
        CardPress.presses = LookPresses(hold: VerdictHold(seconds: seconds))
    }

    private func wait(_ seconds: TimeInterval = 0.8) {
        RunLoop.current.run(until: Date().addingTimeInterval(seconds))
    }

    private func until(_ met: () -> Bool) {
        for _ in 0..<100 where !met() { wait(0.1) }
    }

    private func mount<V: View>(_ view: V) throws -> UIWindow {
        let probed = NavigationStack { view }
            .environmentObject(PhoneSheetRouter())
            .environment(\.lookProbe) { [weak self] part, frame in self?.frames[part] = frame }
            .preferredColorScheme(.dark)
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 402, height: 874)
        window.windowLevel = .alert + 1
        window.rootViewController = UIHostingController(rootView: probed)
        window.makeKeyAndVisible()
        windows.append(window)
        wait(1.0)
        until { !spoken(window).isEmpty }
        return window
    }

    private func close(_ window: UIWindow) {
        window.isHidden = true
        window.rootViewController = nil
    }

    private func spoken(_ window: UIWindow) -> String {
        var out: [String] = []
        BoardStageScreenTests.elements(window) { object in
            if let label = object.accessibilityLabel, !label.isEmpty { out.append(label) }
        }
        return out.joined(separator: "\n")
    }

    private func activate(_ prefix: String, in window: UIWindow) throws {
        var found: NSObject?
        until {
            BoardStageScreenTests.elements(window) { object in
                if found == nil, object.accessibilityLabel?.hasPrefix(prefix) == true,
                   object.accessibilityTraits.contains(.button) { found = object }
            }
            return found != nil
        }
        let element = try XCTUnwrap(found, "no button \(prefix): \(spoken(window))")
        XCTAssertTrue(element.accessibilityActivate(), prefix)
        wait()
    }

    /// The page's own vertical scroller, taken to its last line.
    private func scrollToEnd(_ window: UIWindow) throws {
        func find(_ view: UIView) -> [UIScrollView] {
            var out = (view as? UIScrollView).map { [$0] } ?? []
            for child in view.subviews { out += find(child) }
            return out
        }
        until {
            find(window).contains {
                $0.contentSize.height > $0.bounds.height + 100
                    && $0.contentSize.width <= $0.bounds.width + 1
            }
        }
        let page = try XCTUnwrap(find(window).first {
            $0.contentSize.height > $0.bounds.height + 100
                && $0.contentSize.width <= $0.bounds.width + 1
        }, "nothing to scroll")
        for _ in 0..<3 {
            let bottom = page.contentSize.height - page.bounds.height
                + page.adjustedContentInset.bottom
            page.setContentOffset(CGPoint(x: 0, y: bottom), animated: false)
            wait(0.4)
        }
        XCTAssertGreaterThan(page.contentOffset.y, 100)
    }

    private func done(_ id: String, summary: String = "Search is faster.") -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.title = "Card \(id)"
        card.project = "inkwell"
        card.column = "done"
        card.worktreeBranch = "card/\(id)"
        card.reviewMergeOffered = true
        card.summary = summary
        return card
    }

    private func check(_ path: String = "/sample/check.md") -> ManualCheckEntry {
        var entry = ManualCheckEntry()
        entry.path = path
        entry.check = "Sign in on a real iPhone"
        entry.project = "inkwell"
        entry.status = "open"
        return entry
    }

    private func document(_ text: String) -> ManualCheckDocument {
        var document = ManualCheckDocument()
        document.available = true
        document.text = text
        return document
    }

    private func reader(_ text: String) -> ManualCheckReaderView {
        let held = document(text)
        return ManualCheckReaderView(client: client, entry: check(),
                                     readText: { _ in held }, onRecorded: {})
    }

    private var presses: [Receipt] { client.receipts.receipts }

    func testTheMainButtonStaysWhileALongReportScrolls() throws {
        let long = (1...80).map { "Sentence \($0) of a long report." }.joined(separator: " ")
        client.snapshot.board.cards = [done("c1", summary: long)]
        let window = try mount(QuickDecisionsView(client: client))
        until { frames["decide-main"] != nil && frames["decide-skip"] != nil }
        let main = try XCTUnwrap(frames["decide-main"])
        let skip = try XCTUnwrap(frames["decide-skip"])
        try scrollToEnd(window)
        XCTAssertEqual(frames["decide-main"], main)
        XCTAssertEqual(frames["decide-skip"], skip)
        XCTAssertTrue(window.bounds.contains(main), "\(main)")
        let end = try XCTUnwrap(frames["decide-end"])
        let bar = try XCTUnwrap(frames["bar"])
        XCTAssertLessThanOrEqual(end.maxY, bar.minY + 0.5, "the last line is under the bar")
    }

    func testPassedAndFailedStayWhileALongCheckScrolls() throws {
        let steps = (1...40).map { "\($0). Open the page and read line number \($0) of it." }
        let window = try mount(reader("## Steps\n" + steps.joined(separator: "\n")))
        until { frames["check-passed"] != nil && frames["check-failed"] != nil }
        let passed = try XCTUnwrap(frames["check-passed"])
        let failed = try XCTUnwrap(frames["check-failed"])
        try scrollToEnd(window)
        XCTAssertEqual(frames["check-passed"], passed)
        XCTAssertEqual(frames["check-failed"], failed)
        XCTAssertTrue(window.bounds.contains(passed), "\(passed)")
        let end = try XCTUnwrap(frames["check-end"])
        let bar = try XCTUnwrap(frames["bar"])
        XCTAssertLessThanOrEqual(end.maxY, bar.minY + 0.5, "the last line is under the bar")
    }

    func testUndoWritesNoReceipt() throws {
        hold(30)
        client.snapshot.board.cards = [done("c1")]
        let window = try mount(QuickDecisionsView(client: client))
        try activate(QuickDecisions.spoken(.reviewMerge), in: window)
        XCTAssertNotNil(CardPress.held(card: "c1"))
        try activate("Undo", in: window)
        XCTAssertNil(CardPress.held(card: "c1"))
        CardPress.presses.flush()
        XCTAssertTrue(presses.isEmpty)
        XCTAssertNotNil(frames["decide-main"])
    }

    func testThePageTakenAwayStillWritesOneForThePressedCard() throws {
        hold(1.5)
        client.snapshot.board.cards = [done("c1"), done("c2")]
        let window = try mount(QuickDecisionsView(client: client))
        try activate(QuickDecisions.spoken(.reviewMerge), in: window)
        close(window)
        client.snapshot.board.cards = [done("c2")]
        until { !presses.isEmpty }
        XCTAssertEqual(presses.map(\.scope), ["c1"])
        XCTAssertEqual(presses.map(\.action), [PhoneActions.boardReviewMerge])
    }

    func testARefusalForThisCardAndActionShowsAndGoesWhenTriedAgain() throws {
        client.snapshot.board.cards = [done("c1")]
        let window = try mount(QuickDecisionsView(client: client))
        try activate(QuickDecisions.spoken(.reviewMerge), in: window)
        until { !presses.isEmpty }
        wait()
        until { spoken(window).contains("You sent 1 to merge.") }
        XCTAssertTrue(spoken(window).contains("You sent 1 to merge."), spoken(window))

        let other = client.receipts.enqueue(
            action: PhoneActions.boardDispatch, scope: "c1", fields: ["card_id": "c1"],
            effect: .none, pairingToken: "t", authorised: false)
        client.receipts.refuse(other.id, detail: "Another press was refused.")
        wait()
        XCTAssertFalse(spoken(window).contains("Another press was refused."))

        let sent = try XCTUnwrap(presses.first { $0.action == PhoneActions.boardReviewMerge })
        client.receipts.refuse(sent.id, detail: "The Mac says no.")
        wait()
        until { spoken(window).contains("The Mac says no.") }
        XCTAssertTrue(spoken(window).contains("The Mac says no."), spoken(window))
        XCTAssertFalse(spoken(window).contains("You sent 1 to merge."))
        XCTAssertTrue(spoken(window).contains("1 card left"), spoken(window))
        XCTAssertFalse(spoken(window).contains("All decided"), spoken(window))

        hold(30)
        try activate("Card c1", in: window)
        until { spoken(window).contains("The Mac says no.") }
        XCTAssertTrue(spoken(window).contains("The Mac says no."), spoken(window))
        try activate("Try again", in: window)
        XCTAssertNotNil(CardPress.held(card: "c1"))
        until { !spoken(window).contains("The Mac says no.") }
        XCTAssertFalse(spoken(window).contains("The Mac says no."), spoken(window))
    }

    func testASkipAfterARefusalStandsWhenAnotherCardIsRefused() throws {
        client.snapshot.board.cards = [done("c1"), done("c2")]
        let window = try mount(QuickDecisionsView(client: client))
        try activate(QuickDecisions.spoken(.reviewMerge), in: window)
        until { presses.contains { $0.scope == "c1" } }
        let first = try XCTUnwrap(presses.first { $0.scope == "c1" })
        client.receipts.refuse(first.id, detail: "The Mac says no to one.")
        wait()
        // Sending c1 turned the page to c2: press it, then go back to c1.
        try activate(QuickDecisions.spoken(.reviewMerge), in: window)
        until { presses.contains { $0.scope == "c2" } }
        wait()
        try activate("Card c1", in: window)
        try activate(QuickDecisions.skipSpoken, in: window)
        try activate("Finish", in: window)
        until { spoken(window).contains("You sent 1 to merge and skipped 1.") }
        XCTAssertTrue(spoken(window).contains("You sent 1 to merge and skipped 1."),
                      spoken(window))
        let second = try XCTUnwrap(presses.first { $0.scope == "c2" })
        client.receipts.refuse(second.id, detail: "The Mac says no to two.")
        wait()
        until { spoken(window).contains("You skipped 1.") }
        XCTAssertTrue(spoken(window).contains("You skipped 1."), spoken(window))
        XCTAssertTrue(spoken(window).contains("1 card left"), spoken(window))
    }

    private func planned(_ id: String) -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.title = "Card \(id)"
        card.project = "inkwell"
        card.column = "backlog"
        card.tool = "claude"
        card.planPath = "plans/sample.md"
        return card
    }

    /// The menu is closed until tapped, so the approve press is driven through
    /// the same hold with Face ID declined.
    func testADeclinedApproveIsRetriedAsAnApprove() throws {
        hold(30)
        client.snapshot.board.planApprovalSupported = true
        client.snapshot.board.cards = [planned("p1")]
        CardPress.isAway = { _ in true }
        var allow = false
        CardPress.authorise = { allow }
        var full = CardFull()
        full.available = true
        full.plan.available = true
        full.plan.path = "plans/sample.md"
        full.plan.digest = "abc"
        full.plan.text = "A sample plan."
        let window = try mount(QuickDecisionsView(client: client, fulls: ["p1": full],
                                                  approving: "p1"))
        until { spoken(window).contains("Not approved") }
        XCTAssertTrue(spoken(window).contains("Not approved"), spoken(window))
        XCTAssertFalse(spoken(window).contains("Not started"), spoken(window))
        allow = true
        try activate("Try again", in: window)
        let held = try XCTUnwrap(CardPress.held(card: "p1"))
        XCTAssertEqual(CardPress.verb(of: held), .approve)
    }

    func testAnUndoFromElsewhereTakesTheCardBack() throws {
        hold(30)
        client.snapshot.board.cards = [done("c1")]
        let window = try mount(QuickDecisionsView(client: client))
        try activate(QuickDecisions.spoken(.reviewMerge), in: window)
        frames["decide-main"] = nil
        // What the card screen's own Undo does.
        CardPress.undo(card: "c1")
        wait()
        until { !spoken(window).contains("Sent to merge") && frames["decide-main"] != nil }
        XCTAssertFalse(spoken(window).contains("Sent to merge"), spoken(window))
        XCTAssertNotNil(frames["decide-main"])
    }

    func testACardThatChangesVerbChangesItsButton() throws {
        client.snapshot.board.cards = [done("c1")]
        let window = try mount(QuickDecisionsView(client: client))
        var stopped = done("c1")
        stopped.reviewMergeOffered = false
        stopped.mergeState = "conflict"
        stopped.mergeOffered = true
        client.snapshot.board.cards = [stopped]
        wait()
        until { spoken(window).contains(QuickDecisions.spoken(.fix)) }
        XCTAssertTrue(spoken(window).contains(QuickDecisions.spoken(.fix)), spoken(window))
        hold(30)
        try activate(QuickDecisions.spoken(.fix), in: window)
        let held = try XCTUnwrap(CardPress.held(card: "c1"))
        XCTAssertEqual(CardPress.verb(of: held), .fix)
    }

    func testAKeptCardWhosePlanWasClearedNeverSkipsThePlanGate() throws {
        hold(30)
        client.snapshot.board.cards = [planned("p1")]
        let window = try mount(QuickDecisionsView(client: client))
        try activate(QuickDecisions.spoken(.start), in: window)
        var cleared = planned("p1")
        cleared.column = "prep"
        cleared.planPath = ""
        client.snapshot.board.cards = [cleared]
        wait()
        try activate("Undo", in: window)
        try activate(QuickDecisions.spoken(.start), in: window)
        CardPress.presses.flush()
        let sent = try XCTUnwrap(presses.first { $0.action == PhoneActions.boardDispatch })
        XCTAssertEqual(sent.fields["card_id"], "p1")
        XCTAssertNil(sent.fields["skip_plan_gate"])
    }

    func testACutCheckThatDidNotLoadSaysSoAndOffersTryAgain() throws {
        var entry = check()
        entry.stepsPreview = "1. " + String(repeating: "A long step. ", count: 40)
        var reads = 0
        let whole = document("## Steps\n1. The whole last step.")
        let window = try mount(ManualCheckReaderView(
            client: client, entry: entry,
            readText: { _ in
                reads += 1
                if reads > 1 { return whole }
                return nil
            }, onRecorded: {}))
        until { spoken(window).contains(ManualCheckPages.cutLine) }
        XCTAssertTrue(spoken(window).contains(ManualCheckPages.cutLine), spoken(window))
        try activate("Try again", in: window)
        until { spoken(window).contains("The whole last step.") }
        XCTAssertTrue(spoken(window).contains("The whole last step."), spoken(window))
        XCTAssertFalse(spoken(window).contains(ManualCheckPages.cutLine), spoken(window))
    }

    func testAVerdictInTheUnsentListIsNamedByItsFolder() {
        let path = "/Users/sample/inkwell/manual-check/2026-12-01-sign-in/check.md"
        let receipt = client.receipts.enqueue(
            action: PhoneActions.boardManualOutcome, scope: path,
            fields: ["path": path, "status": "passed", "note": ""],
            effect: .none, pairingToken: "t", authorised: false)
        XCTAssertEqual(receipt.subject, "2026-12-01-sign-in")
    }

    /// `phone_decisions_closed` hangs on this alone.
    func testThePageWatcherFiresOnAPopAndNotOnACover() throws {
        final class Path: ObservableObject { @Published var steps: [Int] = [] }
        struct Host: View {
            @ObservedObject var path: Path
            let left: () -> Void
            var body: some View {
                NavigationStack(path: $path.steps) {
                    Text("Root").navigationDestination(for: Int.self) { step in
                        if step == 1 {
                            Text("Page").background(PageLeftWatcher(left: left))
                        } else {
                            Text("Over")
                        }
                    }
                }
            }
        }
        let path = Path()
        var left = 0
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 402, height: 874)
        window.windowLevel = .alert + 1
        window.rootViewController = UIHostingController(rootView: Host(path: path) { left += 1 })
        window.makeKeyAndVisible()
        windows.append(window)
        wait()
        path.steps = [1]
        wait(1.5)
        path.steps = [1, 2]
        wait(1.5)
        XCTAssertEqual(left, 0, "covered, not popped")
        path.steps = [1]
        wait(1.5)
        path.steps = []
        wait(1.5)
        until { left >= 1 }
        XCTAssertEqual(left, 1)
    }

    func testAQueuedVerdictIsNotDrawnAsRecorded() throws {
        let window = try mount(reader("## Steps\n1. Look."))
        let receipt = client.receipts.enqueue(
            action: PhoneActions.boardManualOutcome, scope: check().path,
            fields: ["path": check().path, "status": "passed", "note": ""],
            effect: .none, pairingToken: "t", authorised: false)
        wait()
        until { spoken(window).contains("Not recorded yet") }
        XCTAssertTrue(spoken(window).contains("Not recorded yet"), spoken(window))
        XCTAssertFalse(spoken(window).contains("PASSED"), spoken(window))
        client.receipts.accept(receipt.id)
        wait()
        until { spoken(window).contains("PASSED") }
        XCTAssertTrue(spoken(window).contains("PASSED"), spoken(window))
        XCTAssertFalse(spoken(window).contains("Not recorded yet"), spoken(window))
    }

    func testARefusalDrawnHereLeavesTheUnsentList() throws {
        let window = try mount(reader("## Steps\n1. Look."))
        let verdict = client.receipts.enqueue(
            action: PhoneActions.boardManualOutcome, scope: check().path,
            fields: ["path": check().path, "status": "failed", "note": "It stayed dark."],
            effect: .none, pairingToken: "t", authorised: false)
        client.receipts.refuse(verdict.id, detail: "The Mac says no.")
        XCTAssertEqual(presses.first?.state, .stuck)
        wait()
        until { spoken(window).contains("The Mac says no.") && presses.first?.state == .refused }
        XCTAssertTrue(spoken(window).contains("The Mac says no."), spoken(window))
        XCTAssertEqual(presses.first?.state, .refused)
        close(window)

        client.receipts.forget()
        client.snapshot.board.cards = [done("c1"), done("c2")]
        let walk = try mount(QuickDecisionsView(client: client))
        try activate(QuickDecisions.spoken(.reviewMerge), in: walk)
        until { !presses.isEmpty }
        wait()
        let sent = try XCTUnwrap(presses.first)
        client.receipts.refuse(sent.id, detail: "The Mac says no.")
        wait()
        XCTAssertEqual(presses.first?.state, .stuck, "its page is not in front")
        CardPress.presses.undo()
        try activate(QuickDecisions.skipSpoken, in: walk)
        until { spoken(walk).contains("The Mac says no.") && presses.first?.state == .refused }
        XCTAssertTrue(spoken(walk).contains("The Mac says no."), spoken(walk))
        XCTAssertEqual(presses.first?.state, .refused)
    }

    func testAReloadKeepsTheOpenedCheck() throws {
        var reads = 0
        let open = check()
        let list: (String) async -> ManualChecksReport? = { _ in
            reads += 1
            var report = ManualChecksReport()
            report.available = true
            report.checks = reads == 1 ? [open] : []
            return report
        }
        let held = document("## Steps\n1. Look at the lamp.")
        let window = try mount(ManualChecksView(client: client, read: list,
                                                readText: { _ in held }, opened: open))
        until { reads >= 1 }
        let receipt = client.receipts.enqueue(
            action: PhoneActions.boardManualOutcome, scope: open.path,
            fields: ["path": open.path, "status": "passed", "note": ""],
            effect: .none, pairingToken: "t", authorised: false)
        client.receipts.accept(receipt.id)
        until { reads >= 2 }
        wait()
        XCTAssertGreaterThanOrEqual(reads, 2)
        until { spoken(window).contains("Look at the lamp.") }
        XCTAssertTrue(spoken(window).contains("Look at the lamp."), spoken(window))
        XCTAssertTrue(spoken(window).contains("Sign in on a real iPhone"), spoken(window))
    }
}
