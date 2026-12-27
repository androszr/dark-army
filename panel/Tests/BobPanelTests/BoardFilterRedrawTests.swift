import AppKit
import SwiftUI
import Vision
import XCTest
@testable import BobPanel

/// The real board, in a real window, hosted the way `PanelView.widePane`
/// hosts it (`.equatable()`): ticking a project must change what the row
/// headings say without a fold press. Reported 23 Sep 2026 — the numbers
/// moved only when a heading was pressed, because a fold is what rebuilt
/// the rows.
final class BoardFilterRedrawTests: XCTestCase {
    override func setUpWithError() throws {
        try PanelTestTier.skipIfFast()
    }

    private struct Host: View {
        let client: DaemonClient
        @ObservedObject var state: BoardState
        var body: some View {
            BoardView(client: client, state: state).equatable()
        }
    }

    @MainActor
    func testTickingAProjectRedrawsTheHeadings() throws {
        _ = NSApplication.shared
        let client = DaemonClient()
        var board = Board()
        board.available = true
        board.counts = ["prep": 5, "backlog": 1]
        board.cards = (0..<6).map { i in
            var card = BoardCard()
            card.id = String(format: "%032x", i + 1)
            card.title = "Card \(i)"
            card.column = i < 5 ? "prep" : "backlog"
            card.project = i < 4 ? "alpha" : "beta"
            return card
        }
        client.snapshot.board = board
        client.snapshot.generatedAt = 1   // a picture has arrived
        client.context.settings.boardCompact = true   // lines: every heading on one page
        let state = BoardState()
        state.projectFilter = []
        state.query = ""
        state.columnFlips = ["prep", "backlog", "queue", "in_progress"]   // every row folded
        let host = NSHostingView(rootView: PanelView(client: client, keys: KeyRouter(),
                                                     focus: FocusRouter(), board: state,
                                                     nav: boardNav()))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1400, height: 800),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        defer { window.close() }
        window.orderFront(nil)
        func settle() {
            XCTAssertTrue(PumpWait.quiet(host: host) { Int(host.fittingSize.height) },
                          "the window never held still")
        }
        func lines(scale: Int = 3) -> [String] {
            let rep = host.bitmapImageRepForCachingDisplay(in: host.bounds)!
            host.cacheDisplay(in: host.bounds, to: rep)
            let request = VNRecognizeTextRequest()
            request.recognitionLevel = .accurate
            request.usesLanguageCorrection = false
            // Read at three times the size: the 12pt heading digit is
            // what OCR drops first at 1x.
            let src = rep.cgImage!
            let ctx = CGContext(data: nil, width: src.width * scale, height: src.height * scale,
                                bitsPerComponent: 8, bytesPerRow: 0,
                                space: CGColorSpaceCreateDeviceRGB(),
                                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
            ctx.interpolationQuality = .high
            ctx.draw(src, in: CGRect(x: 0, y: 0, width: src.width * scale, height: src.height * scale))
            try? VNImageRequestHandler(cgImage: ctx.makeImage()!).perform([request])
            return (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
        }
        /// What the window shows, read back off its pixels: the heading
        /// line `[ PREP ] 5` as recognised text.
        func heading(_ title: String, scale: Int = 3) -> String? {
            let lines = lines(scale: scale)
            // OCR splits `[ PREP ] 5` unpredictably and reads 0 as Ø.
            let text = lines.joined(separator: " ").replacingOccurrences(of: "Ø", with: "0")
            let pattern = title + #"[\s\]]*(\d+)"#
            guard let match = text.range(of: pattern, options: [.regularExpression, .caseInsensitive])
            else { return nil }
            let digits = text[match].filter(\.isNumber)
            return "\(title), \(digits) cards, folded"
        }
        /// At least nine looks (three at each scale) for the window to say `expected`: a loaded
        /// machine (a parallel run) draws late, and a stale heading never
        /// gets there at all. Each look is an OCR pass that draws the view, so the
        /// poll leaves the run loop 0.3 s between looks to finish the redraw
        /// (a 0.05 s gap never let the third heading land).
        func heading(_ title: String, becomes expected: String) -> String? {
            var last: String?
            PumpWait.looks(minimum: 9) { n in
                // OCR drops the small count badge at one scale and finds it
                // at another, on a cold run: vary the scale per look.
                last = heading(title, scale: [3, 4, 2][n % 3])
                return last == expected
            }
            return last
        }
        settle()
        try PanelTestTier.skipIfOCRReadsNothing(lines().joined(separator: " "))
        XCTAssertTrue(BoardColumn.allCases.allSatisfy { state.rowFolded($0) })
        XCTAssertEqual(heading("Prep", becomes: "Prep, 5 cards, folded"), "Prep, 5 cards, folded")
        state.toggleProjectFilter("beta")
        settle()
        XCTAssertEqual(heading("Prep", becomes: "Prep, 1 cards, folded"), "Prep, 1 cards, folded")
        state.toggleProjectFilter("beta")
        state.toggleProjectFilter("alpha")
        settle()
        XCTAssertEqual(heading("Prep", becomes: "Prep, 4 cards, folded"), "Prep, 4 cards, folded")
        state.clearProjectFilter()
    }

    /// The Done heading's Clear control is row chrome too: arming it must
    /// draw the first confirmation without a fold press.
    @MainActor
    func testArmingClearDoneDrawsTheConfirmation() throws {
        _ = NSApplication.shared
        let client = DaemonClient()
        var board = Board()
        board.available = true
        board.counts = ["done": 2]
        board.doneClearToken = String(repeating: "a", count: 64)
        board.cards = (0..<2).map { i in
            var card = BoardCard()
            card.id = String(format: "%032x", i + 1)
            card.title = "Finished \(i)"
            card.column = "done"
            card.project = "alpha"
            return card
        }
        client.snapshot.board = board
        client.snapshot.generatedAt = 1   // a picture has arrived
        client.context.settings.boardCompact = true   // lines: every heading on one page
        let state = BoardState()
        state.projectFilter = []
        state.query = ""
        state.columnFlips = ["prep", "backlog", "in_progress", "done"]   // Done open
        let host = NSHostingView(rootView: PanelView(client: client, keys: KeyRouter(),
                                                     focus: FocusRouter(), board: state,
                                                     nav: boardNav()))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1400, height: 800),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        defer { window.close() }
        window.orderFront(nil)
        func settle() {
            XCTAssertTrue(PumpWait.quiet(host: host) { Int(host.fittingSize.height) },
                          "the window never held still")
        }
        func screen() -> String {
            let rep = host.bitmapImageRepForCachingDisplay(in: host.bounds)!
            host.cacheDisplay(in: host.bounds, to: rep)
            let request = VNRecognizeTextRequest()
            request.recognitionLevel = .accurate
            request.usesLanguageCorrection = false
            try? VNImageRequestHandler(cgImage: rep.cgImage!).perform([request])
            return (request.results ?? [])
                .compactMap { $0.topCandidates(1).first?.string }.joined(separator: " ")
        }
        func screen(showing words: String) -> String {
            var text = ""
            PumpWait.looks(minimum: 3) { _ in
                text = screen()
                return text.contains(words)
            }
            return text
        }
        settle()
        // UI audit B6: at rest the row draws no Clear control — the first
        // press is the heading's `⋯` ▸ Clear done…, which arms the gate.
        let atRest = screen()
        try PanelTestTier.skipIfOCRReadsNothing(atRest)
        XCTAssertFalse(atRest.contains("Confirm clear all"))
        state.armClearDone(scope: BulkClearDoneScope(board: board))
        settle()
        let armed = screen(showing: "Confirm clear all")
        XCTAssertTrue(armed.contains("Confirm clear all"), armed)
        XCTAssertTrue(armed.contains("Keep done items"), armed)
    }
}
