import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Pictures of History, Magpie and the usage sheet's report rows, beside their
/// drawings (`tools/phone_look_pictures.py --test HistoryMagpiePicturesTests`),
/// skipped unless `DARK_ARMY_LOOK_OUT` is set. Made-up data handed to the
/// views; the client runs no poll and nothing is paired, so nothing leaves the
/// simulator.
@MainActor
final class HistoryMagpiePicturesTests: XCTestCase {

    private enum Page {
        case history, historyOlder, day, magpie, usage
    }

    private struct Shot {
        let name: String
        var page = Page.history
        var range = "7d"
        var counted = false
        var empty = false
        var weekOnly = false
        var failed = false
        var held = false
        var draft = ""
        var away = false
        var magpieOff = false
        var noRecent = false
        var asks = ""
        var note = ""
        var paste = false
        /// How far down the page is drawn, for a part below the fold.
        var scroll: CGFloat = 0
        /// Drawn scrolled to the end, where the newest answer is.
        var toEnd = false
        var showAll = false
    }

    private static let all: [Shot] = [
        Shot(name: "history-week"),
        Shot(name: "history-week-only", weekOnly: true),
        Shot(name: "history-empty", empty: true),
        Shot(name: "history-month", range: "30d"),
        Shot(name: "history-quarter", range: "90d"),
        Shot(name: "history-day", page: .day),
        Shot(name: "history-counted", counted: true, scroll: 820),
        Shot(name: "history-failed", failed: true),
        Shot(name: "history-held-failed", held: true),
        Shot(name: "history-older-mac", page: .historyOlder),
        Shot(name: "magpie", page: .magpie, paste: true, showAll: true),
        Shot(name: "magpie-link", page: .magpie, draft: "https://example.com/widgets"),
        Shot(name: "magpie-nearly-link", page: .magpie, draft: "example.com/widgets"),
        Shot(name: "magpie-away", page: .magpie, away: true),
        Shot(name: "magpie-empty", page: .magpie, noRecent: true),
        Shot(name: "magpie-question", page: .magpie,
             draft: "what did we decide about the widget colours", asks: "running"),
        Shot(name: "magpie-answer", page: .magpie, asks: "done", toEnd: true),
        Shot(name: "magpie-refused", page: .magpie, draft: "what is the plan",
             note: "Magpie is still answering the last question."),
        Shot(name: "magpie-off", page: .magpie, magpieOff: true),
        Shot(name: "usage-rows", page: .usage),
    ]

    /// Drawn again in the solid, contrast and largest-text runs.
    private static let repeated = ["history-week", "history-month", "magpie", "magpie-answer"]

    func testRenderHistoryAndMagpie() async throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to draw History and Magpie.")
        }
        let variant = env["DARK_ARMY_LOOK_VARIANT"] ?? "glass"
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        UIView.setAnimationsEnabled(false)
        defer { UIView.setAnimationsEnabled(true) }

        let shots = variant == "glass"
            ? Self.all : Self.all.filter { Self.repeated.contains($0.name) }
        for light in [false, true] {
            for shot in shots {
                let file = "\(shot.name)--\(light ? "light" : "dark")--\(variant).png"
                try await render(shot, light: light, solid: variant == "solid",
                                 contrast: variant == "contrast",
                                 to: out.appendingPathComponent(file))
            }
        }
    }

    // MARK: - the made-up week

    private func decode<T: Decodable>(_ type: T.Type, _ raw: String) throws -> T {
        try JSONDecoder().decode(type, from: Data(raw.utf8))
    }

    private static let titles = [
        "Widget colours", "Faster search", "A calmer sign-in page", "Export to a file",
        "Offline maps", "Read the report once", "Tidy the settings page",
    ]

    private func week(empty: Bool) throws -> HistoryWeekReport {
        if empty {
            return try decode(HistoryWeekReport.self, #"{"available": true, "cards": []}"#)
        }
        let calendar = Calendar.current
        let today = calendar.startOfDay(for: Date())
        var cards: [String] = []
        let perDay = [2, 3, 2, 7, 4, 3, 2]
        var n = 0
        for (offset, count) in perDay.enumerated() {
            let day = calendar.date(byAdding: .day, value: offset - 6, to: today)!
            let at = day.addingTimeInterval(60).timeIntervalSince1970
            // One day with no price, and one card that has left the board.
            let priced = offset != 2
            for i in 0..<count {
                let cost = Double(1 + (i % 3)) * 0.75 + (count == 7 ? 0.5 : 0)
                let money = priced
                    ? #""known": true, "token_cost_usd": \#(cost), "claude_token_cost_usd": \#(cost)"#
                    : #""known": false"#
                let id = n == 8 ? "left-the-board" : "h\(n)"
                cards.append(#"""
                {"card_id": "\#(id)", "sessions": [{"provider": "claude", "session_id": "s\#(n)",
                  "bound_at": \#(at), "phase": "implementation", \#(money)}]}
                """#)
                n += 1
            }
        }
        return try decode(HistoryWeekReport.self,
                          #"{"available": true, "cards": [\#(cards.joined(separator: ","))]}"#)
    }

    private func figures(_ range: String) throws -> Insights.Report {
        let days = (1...12).map {
            #"{"day": "2026-12-\#($0 + 9)", "label": "Dec \#($0 + 9)", "finished": 3, "review_hours": \#(4 + ($0 * 7) % 9), "work_hours": \#(1 + $0 % 3)}"#
        }.joined(separator: ",")
        return try decode(Insights.Report.self, #"""
        {"available": true, "range": "\#(range)",
         "headline": "Agents finish a card in 16 min. Then it waits 10 h for you.",
         "sub": "All projects · 40 cards finished their run",
         "figures": [
           {"key": "wait", "tone": "amber", "label": "Waiting for your answer", "value_text": "18 min", "detail": "the middle card", "spoken": "Waiting for your answer: 18 min."},
           {"key": "merged", "tone": "green", "label": "Merged first time", "value_text": "34 of 38", "change_text": "4 better than before", "spoken": "Merged first time: 34 of 38."},
           {"key": "work", "tone": "blue", "label": "Agent work per card", "value_text": "16 min", "spoken": "Agent work per card: 16 min."}],
         "chart": {"caption": "Hours per card, day by day", "source": "From the Mac's run records.",
                   "max_hours": 20, "ticks": [0, 10, 20],
                   "end_labels": {"review_text": "10 h", "work_text": "16 min"},
                   "days": [\#(days)], "markers": []},
         "findings": [{"kind": "unmerged", "tone": "amber", "title": "6 finished cards are not merged",
                       "detail": "They are waiting on Review & merge.", "count": 6,
                       "verb": "open_board", "verb_label": "Open the board"}],
         "breakdown": {"lead": "Where a card's time goes", "segments": [
           {"key": "queue", "label": "Queued", "minutes": 4, "text": "4 min"},
           {"key": "answer", "label": "Waiting for your answer", "minutes": 18, "text": "18 min"}]},
         "footnote": "A card counts on the day its first run started."}
        """#)
    }

    private func snapshot(_ shot: Shot) throws -> Snapshot {
        var s = try DemoShotsTests.mainFrame()
        var board = s.board
        board.historyWeekSupported = shot.page != .historyOlder
        board.historyInsightsSupported = !shot.weekOnly && shot.page != .historyOlder
        board.lifecycleSupported = true
        board.agentReportSupported = true
        let cards = (0..<22).map {
            #"{"id": "h\#($0)", "title": "\#(Self.titles[$0 % Self.titles.count])", "project": "pocket-weather", "column_name": "done"}"#
        }.joined(separator: ",")
        board.cards += try decode([BoardCard].self, "[\(cards)]")
        s.board = board
        let iso = ISO8601DateFormatter()
        let now = iso.string(from: Date())
        let sends = shot.noRecent ? "" : #"""
        {"id": "m0", "send_id": "m0", "url": "https://example.net/later", "state": "waiting", "at": "\#(now)"},
        {"id": "m1", "send_id": "m1", "url": "https://example.com/widgets", "state": "running", "at": "\#(now)"},
        {"id": "m2", "send_id": "m2", "url": "https://example.com/colour", "title": "Colour on small screens", "state": "filed", "at": "\#(now)"},
        {"id": "m3", "send_id": "m3", "url": "https://example.org/paywall", "state": "failed", "detail": "The page asked for a sign-in", "at": "\#(now)"},
        {"id": "m4", "send_id": "m4", "url": "https://example.org/long-read", "state": "queued", "at": "\#(now)"}
        """#
        let ask: String
        switch shot.asks {
        case "running":
            ask = #"{"id": "q2", "question": "What did we decide about the widget colours?", "state": "running", "at": "\#(now)"}"#
        case "done":
            // Newest first, as the Mac sends them.
            ask = #"""
            {"id": "q2", "question": "What did we decide about the widget colours?", "state": "answered", "at": "\#(now)",
             "answer_markdown": "Keep the two colours, and say the state in words beside them.",
             "sources": [{"n": 1, "title": "Colour on small screens"}, {"n": 2, "title": "Notes from the review"}],
             "not_covered": ["the Lock Screen"]},
            {"id": "q1", "question": "Which maps work offline?", "state": "answered", "at": "\#(now)",
             "answer_markdown": "The saved ones only.", "sources": [], "not_covered": []}
            """#
        default:
            ask = ""
        }
        s.magpie = try decode(MagpieSection.self, #"""
        {"supported": true, "enabled": \#(!shot.magpieOff), "installed": true,
         "sends": [\#(sends)], "asks": [\#(ask)], "running": \#(shot.asks == "running")}
        """#)
        return s
    }

    private func preview(_ shot: Shot) throws -> HistoryPreview {
        var preview = HistoryPreview()
        preview.range = shot.range
        preview.counted = shot.counted
        let report = try week(empty: shot.empty)
        let answer = try figures(shot.range)
        if shot.failed {
            preview.week = Fetched(state: .failed(reason: FetchedRule.noAnswer))
            preview.figures = Fetched(state: .failed(reason: FetchedRule.noAnswer))
        } else if shot.held {
            preview.week = Fetched(state: .shown(report, old: Date().addingTimeInterval(-3600)),
                                   reason: FetchedRule.noAnswer)
            preview.figures = Fetched(state: .shown(answer, old: nil))
        } else {
            preview.week = Fetched(state: .shown(report, old: nil))
            preview.figures = Fetched(state: .shown(answer, old: nil))
        }
        return preview
    }

    // MARK: - one picture

    private func scrollView(in view: UIView) -> UIScrollView? {
        if let page = view as? UIScrollView { return page }
        return view.subviews.lazy.compactMap { self.scrollView(in: $0) }.first
    }

    /// The sheet as a sheet, over the canvas.
    private struct OnSheet<Content: View>: View {
        @State private var shown = false
        @ViewBuilder let content: () -> Content
        var body: some View {
            Rectangle().fill(Look.canvas)
                .ignoresSafeArea()
                .sheet(isPresented: $shown) { content() }
                .onAppear { shown = true }
        }
    }

    private struct Stage: View {
        let shot: Shot
        let client: PhoneClient
        let preview: HistoryPreview

        var body: some View {
            NavigationStack {
                switch shot.page {
                case .history:
                    HistoryWeekView(client: client, preview: preview)
                case .day:
                    HistoryWeekView(client: client, preview: preview)
                case .historyOlder:
                    FetchedNotYet(title: "History's figures", page: "History", client: client)
                case .magpie:
                    MagpieScreen(client: client, preview: MagpiePreview(
                        draft: shot.draft, pasteboardHasLink: shot.paste, note: shot.note,
                        showAll: shot.showAll, answered: !shot.away))
                case .usage:
                    OnSheet { UsageSheet(client: client) }
                }
            }
        }
    }

    private func render(_ shot: Shot, light: Bool, solid: Bool, contrast: Bool,
                        to url: URL) async throws {
        let client = PhoneClient()
        client.receipts.forget()
        defer { client.receipts.forget() }
        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        client.magpieStore = MagpieRecentStore(directory: folder)
        client.snapshot = try snapshot(shot)
        client.status = shot.away ? .unreachable : .live
        client.clock.lastHeard = Date().addingTimeInterval(shot.away ? -720 : 0)
        client.via = shot.away ? .relay : .lan

        // Away, a link pressed on the phone waits there.
        if shot.away {
            _ = client.receipts.open(
                action: PhoneActions.magpieAdd, scope: "magpie:away",
                fields: ["url": "https://example.com/from-the-train", "send_id": "away"],
                effect: .magpieSent(sendId: "away"), pairingToken: "sample")
        }

        var handed = try preview(shot)
        if shot.page == .day {
            let calendar = Calendar.current
            let busiest = calendar.date(byAdding: .day, value: -3,
                                        to: calendar.startOfDay(for: Date()))!
            let parts = calendar.dateComponents([.year, .month, .day], from: busiest)
            handed.day = String(format: "%04d-%02d-%02d",
                                parts.year!, parts.month!, parts.day!)
        }

        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = light ? .light : .dark
        LookVariant.dress(window)
        window.rootViewController = UIHostingController(rootView: AnyView(
            Stage(shot: shot, client: client, preview: handed)
            .environmentObject(PhoneSheetRouter())
            .environmentObject(PhoneProjectChoice(
                defaults: UserDefaults(suiteName: "history-magpie-pictures")!))
            .environment(\.lookOptions, LookOptions(solidBars: solid, moreContrast: contrast))
            .environment(\.signalGlassAllowed, !solid)))
        window.makeKeyAndVisible()
        defer {
            window.rootViewController?.dismiss(animated: false)
            window.rootViewController = UIViewController()
            window.isHidden = true
            window.windowScene = nil
        }
        try await Task.sleep(nanoseconds: 2_500_000_000)
        if shot.scroll > 0, let page = scrollView(in: window) {
            page.setContentOffset(CGPoint(x: 0, y: shot.scroll), animated: false)
            try await Task.sleep(nanoseconds: 500_000_000)
        }
        if shot.toEnd, let page = scrollView(in: window) {
            let end = page.contentSize.height + page.adjustedContentInset.bottom
                - page.bounds.height
            page.setContentOffset(CGPoint(x: 0, y: max(end, -page.adjustedContentInset.top)),
                                  animated: false)
            try await Task.sleep(nanoseconds: 500_000_000)
        }
        let renderer = UIGraphicsImageRenderer(bounds: window.bounds)
        let image = renderer.image { _ in
            window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        try XCTUnwrap(image.pngData()).write(to: url)
    }
}
