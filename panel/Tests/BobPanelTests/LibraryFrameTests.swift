import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The page drawn in a window far off every screen, read as VoiceOver reads it.
@MainActor
final class LibraryFrameTests: XCTestCase {
    private var originalRoot: URL!
    private var tempRoot: URL!

    override func setUp() async throws {
        _ = NSApplication.shared
        originalRoot = PanelPlacement.root
        tempRoot = try LibraryFixtures.folder()
        PanelPlacement.root = tempRoot
    }

    override func tearDown() async throws {
        DemoWindow.stopAccessibility()
        PanelPlacement.root = originalRoot
        try? FileManager.default.removeItem(at: tempRoot)
    }

    private func draw(_ state: LibraryState, _ client: DaemonClient,
                      width: CGFloat = 1_200) -> DemoWindow {
        let window = open(state, client, width: width)
        window.settle(0.6)
        return window
    }

    private func open(_ state: LibraryState, _ client: DaemonClient,
                      width: CGFloat) -> DemoWindow {
        DemoWindow(size: NSSize(width: width, height: 800)) {
            LibraryView(state: state, client: client, scope: [], reads: false)
        }
    }

    private func seeded() async throws -> (LibraryState, DaemonClient) {
        let root = tempRoot.path
        let (index, board) = try LibraryFixtures.mixed(root: root)
        try FileManager.default.createDirectory(atPath: root + "/plans",
                                                withIntermediateDirectories: true)
        for row in index.rows {
            try "# \(row.title)\n\nWhat it does.\n"
                .write(toFile: row.path, atomically: true, encoding: .utf8)
        }
        let client = DaemonClient()
        client.snapshot.board = board
        let state = LibraryState(source: .plans, presses: LibraryFixtures.presses())
        await state.loadPlans { index }
        state.choose(plan: index.rows[3])
        await state.loadPlanDocument()
        return (state, client)
    }

    func testThePlansPageLeadsWithWhatWaitsAndOffersApproval() async throws {
        let (state, client) = try await seeded()
        let window = draw(state, client)
        defer { window.close() }
        let words = window.labels()
        XCTAssertTrue(words.contains("Waiting for your approval"), words)
        XCTAssertTrue(words.contains("Approve the plan"), words)
        XCTAssertTrue(words.contains("Plans to approve"), words)
        let actions = LibraryActions(state: state, client: client)
        XCTAssertEqual(actions.mainPress?.title, "Approve the plan")
        actions.mainPress?.action()
        XCTAssertNil(actions.mainPress, "the held press hides the button")
    }

    func testAMacThatTakesNoApprovalOffersNone() async throws {
        let (state, client) = try await seeded()
        client.snapshot.board.planApprovalSupported = false
        XCTAssertNil(LibraryActions(state: state, client: client).approveVerb)
    }

    func testAnEmptyListAndAFailedReadSayWhatTheyAre() async throws {
        let client = DaemonClient()
        client.snapshot.board = try LibraryFixtures.board([])
        let state = LibraryState(source: .plans, presses: LibraryFixtures.presses())
        await state.loadPlans { try? LibraryFixtures.index([]) }
        var window = draw(state, client)
        XCTAssertTrue(window.labels().contains("No plans yet"), window.labels())
        window.close()
        let failed = LibraryState(source: .plans, presses: LibraryFixtures.presses())
        await failed.loadPlans { nil }
        window = draw(failed, client)
        XCTAssertTrue(window.labels().contains("The plans did not load"), window.labels())
        window.close()
    }

    func testAReportDrawsItsAnswerAndOneFilledFollowUpVerb() async throws {
        let client = DaemonClient()
        client.snapshot.board = try LibraryFixtures.board([])
        let state = LibraryState(source: .reports, presses: LibraryFixtures.presses())
        let index = try LibraryFixtures.reports([
            LibraryFixtures.report("/r", question: "Why is the first load slow?",
                                   verdict: "The cache is cold.")])
        let body = try LibraryFixtures.reportBody("/r", verdict: "The cache is cold.",
                                                  follow: ["Warm the cache", "Measure it"])
        await state.loadReports { index }
        state.choose(report: "/r")
        await state.loadReport { _ in body }
        let window = draw(state, client)
        defer { window.close() }
        let words = window.labels()
        XCTAssertTrue(words.contains("The cache is cold."), words)
        XCTAssertTrue(words.contains("File this follow-up as a Prep card"), words)
        XCTAssertEqual(LibraryActions(state: state, client: client).mainPress?.id,
                       "file:Warm the cache")
    }

    /// Everything named stays inside the page, at 960 points less the sidebar
    /// and with the Chief column open, long titles and 133 plans waiting.
    func testNothingLeavesASmallPage() async throws {
        let cards = (1...133).map {
            LibraryFixtures.card("c\($0)", title: String(repeating: "A long plan title ", count: 6),
                                 project: "pocket-weather", root: "/w",
                                 plan: "/w/plans/\($0).md")
        }
        let client = DaemonClient()
        client.snapshot.board = try LibraryFixtures.board(cards)
        let index = try LibraryFixtures.index([])
        for width in [CGFloat(724), 510] {
            let state = LibraryState(source: .plans, presses: LibraryFixtures.presses())
            await state.loadPlans { index }
            let window = draw(state, client, width: width)
            let words = window.labels()
            XCTAssertTrue(words.contains("Show all 133"), words)
            let page = window.window.frame
            var measured = 0
            for element in window.elements() {
                guard let frame: NSRect = element.accessibilityFrame?(),
                      frame.width > 0 else { continue }
                measured += 1
                XCTAssertGreaterThanOrEqual(frame.minX, page.minX - 1, "\(width)")
                XCTAssertLessThanOrEqual(frame.maxX, page.maxX + 1, "\(width)")
            }
            XCTAssertGreaterThan(measured, 5, "\(width)")
            window.close()
        }
    }

    func testAPageWithNoDataSaysItIsReading() async throws {
        let state = LibraryState(source: .plans, presses: LibraryFixtures.presses())
        let window = draw(state, DaemonClient(), width: 724)
        defer { window.close() }
        // A plain line of text is read as its value, not as a label.
        let values = window.elements().compactMap { element -> String? in
            let value: (() -> Any?)? = element.accessibilityValue
            return (value?() ?? nil) as? String
        }.joined(separator: " | ")
        XCTAssertTrue((window.labels() + values).contains("Reading the plans"),
                      window.labels() + " / " + values)
    }

    func testANarrowPageMovesTheSourcesToTheMenu() async throws {
        let (state, client) = try await seeded()
        var window = draw(state, client, width: 700)
        XCTAssertTrue(state.sourcesInMenu)
        XCTAssertFalse(window.labels().contains("Plans to approve"), window.labels())
        window.close()
        window = draw(state, client, width: 1_200)
        XCTAssertFalse(state.sourcesInMenu)
        window.close()
    }

    private let two = [(root: "/w", name: "pocket-weather"), (root: "/t", name: "trailhead-api")]

    /// One press on Knowledge, wide, or its entry in the toolbar's menu where
    /// the sources stand there, shows the notes.
    func testOnePressOnKnowledgeShowsTheNotes() async throws {
        DemoWindow.startAccessibility()
        for width in [CGFloat(1_200), 724] {
            let client = DaemonClient()
            client.snapshot.enrollment = try LibraryFixtures.enrollment(two)
            let state = LibraryState(source: .plans, presses: LibraryFixtures.presses())
            await state.loadPlans { try? LibraryFixtures.index([]) }
            await state.loadNotes(["/w", "/t"]) {
                LibraryFixtures.notes($0, [("purpose", "Rain before a walk."), ("users", "Walkers.")])
            }
            let window = open(state, client, width: width)
            window.comes { state.sourcesInMenu || window.says("Knowledge") }
            if state.sourcesInMenu {
                state.show(.knowledge)
            } else {
                XCTAssertTrue(window.press({ $0.hasPrefix("Knowledge") }), window.labels())
            }
            window.comes { window.says("What is purpose?") }
            let words = window.labels()
            XCTAssertTrue(words.contains("What is purpose?"), words)
            XCTAssertTrue(words.contains("Confirm"), words)
            XCTAssertEqual(LibraryActions(state: state, client: client).mainPress?.title, "Confirm")
            window.close()
        }
    }

    /// 183 rules and long notes stay inside a small page.
    func testNotesAndRulesStayInsideASmallPage() async throws {
        let client = DaemonClient()
        client.snapshot.enrollment = try LibraryFixtures.enrollment(two)
        for source in [LibrarySource.knowledge, .rules] {
            let state = LibraryState(source: source, presses: LibraryFixtures.presses())
            await state.loadNotes(["/w", "/t"]) {
                LibraryFixtures.notes($0, [("purpose", String(repeating: "A long answer ", count: 60))])
            }
            await state.loadRules("/w") {
                LibraryFixtures.rules($0, words: 24, enforced: 60, judgment: 99, truncated: true)
            }
            let window = draw(state, client, width: 724)
            let page = window.window.frame
            for element in window.elements() {
                guard let frame: NSRect = element.accessibilityFrame?(), frame.width > 0
                else { continue }
                XCTAssertGreaterThanOrEqual(frame.minX, page.minX - 1, source.rawValue)
                XCTAssertLessThanOrEqual(frame.maxX, page.maxX + 1, source.rawValue)
            }
            XCTAssertTrue(window.labels().contains(source == .rules ? "Ask for a check" : "Confirm"),
                          window.labels())
            window.close()
        }
    }
}
