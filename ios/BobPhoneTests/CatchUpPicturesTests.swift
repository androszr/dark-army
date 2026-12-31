import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Pictures of Catch up, a past question and both reports beside their
/// drawings (`tools/phone_look_pictures.py --test CatchUpPicturesTests`),
/// skipped unless `DARK_ARMY_LOOK_OUT` is set. The client is never started
/// and nothing is paired; every name and line is invented.
@MainActor
final class CatchUpPicturesTests: XCTestCase {

    private enum Kind {
        case page, decision, agents, timing, filter, done, empty, failed, away, loading
        case gone, reportFailed, timingProject, timingEmpty
    }

    private static let shots: [(String, Kind)] = [
        ("catch-up", .page), ("decision", .decision), ("report-agents", .agents),
        ("report-timing", .timing), ("catch-up-filter", .filter), ("catch-up-done", .done),
        ("catch-up-empty", .empty), ("catch-up-failed", .failed), ("catch-up-away", .away),
        ("catch-up-loading", .loading), ("decision-gone", .gone),
        ("report-failed", .reportFailed), ("report-timing-project", .timingProject),
        ("report-timing-empty", .timingEmpty),
    ]
    private static let repeated: Set<String> = [
        "catch-up", "decision", "report-agents", "report-timing",
    ]

    func testRenderCatchUp() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to draw Catch up.")
        }
        let variant = env["DARK_ARMY_LOOK_VARIANT"] ?? "glass"
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        UIView.setAnimationsEnabled(false)
        defer { UIView.setAnimationsEnabled(true) }

        for light in [false, true] {
            for (name, kind) in Self.shots
            where variant == "glass" || Self.repeated.contains(name) {
                let file = "\(name)--\(light ? "light" : "dark")--\(variant).png"
                try render(kind, light: light, solid: variant == "solid",
                           to: out.appendingPathComponent(file))
            }
        }
    }

    // MARK: - the invented Mac

    /// Yesterday's midnight is the night's anchor: hours count from today's.
    private static var midnight: Double {
        Calendar.current.startOfDay(for: Date()).timeIntervalSince1970
    }

    private static func hour(_ h: Double) -> Double { midnight + h * 3600 }

    private static func decode<T: Decodable>(_ object: Any, as type: T.Type = T.self) throws -> T {
        try JSONDecoder().decode(T.self, from: JSONSerialization.data(withJSONObject: object))
    }

    private static func frame(all: Bool) throws -> Snapshot {
        let now = Date().timeIntervalSince1970
        return try decode([
            "generated_at": now,
            "agents": ["waiting": [
                ["session_id": "s-mira", "nickname": "Mira", "project": "inkwell",
                 "channel": true, "can_type": true],
                ["session_id": "s-vex", "nickname": "Vex", "project": "trailhead-api",
                 "channel": true],
            ]],
            "board": [
                "available": true,
                "agent_report_supported": true,
                "lifecycle_supported": true,
                "lifecycle_all_supported": all,
                "projects": [["name": "inkwell", "root": "/sample/ink"],
                             ["name": "pocket-weather", "root": "/sample/weather"],
                             ["name": "trailhead-api", "root": "/sample/trail"]],
                "cards": [[
                    "id": "c-icon", "title": "App icon", "session_id": "s-mira",
                    "column_name": "done", "project": "inkwell", "merge_state": "merged",
                ]],
            ],
        ])
    }

    private static func diary() throws -> [LogEntry] {
        func line(_ id: String, _ kind: String, _ h: Double, _ text: String, _ project: String,
                  _ session: String = "", _ card: String = "") -> [String: Any] {
            ["id": id, "ts": hour(h), "kind": kind, "text": text, "project": project,
             "session_id": session, "card_id": card]
        }
        return try decode([
            line("l6", "session_end", 3.4, "Alpha finished drawing the offline picture",
                 "pocket-weather", "s-alpha"),
            line("l5", "card_done", 2.1, "App icon is done", "inkwell", "s-mira", "c-icon"),
            line("l4", "session_error", 0.4, "Hex stopped with an error", "trailhead-api"),
            line("l3", "card_dispatched", -0.6, "Trail search started", "trailhead-api"),
            line("l2", "session_start", -1.2, "Alpha started", "pocket-weather"),
            line("l1", "card_plan_attached", -3.5, "A plan arrived for Tide tables",
                 "pocket-weather"),
        ])
    }

    private static func record(_ id: String, _ kind: String, _ h: Double, _ cursor: Int,
                               _ question: String, _ status: String, _ outcome: String,
                               project: String, session: String,
                               card: String = "") -> [String: Any] {
        ["id": id, "kind": kind, "opened_at": hour(h), "updated_at": hour(h) + 300,
         "cursor": cursor, "question_text": question, "status": status, "outcome": outcome,
         "project": project, "root": "/sample/\(project)", "session_id": session,
         "card_id": card,
         "questions": [["text": question, "options": ["Forest", "Ink blue", "Sand"]]]]
    }

    private static func items() -> [[String: Any]] {
        [
            record("d-open", "question", 4, 9, "Which forecast source should the app use?",
                   "open", "", project: "trailhead-api", session: "s-vex"),
            record("d-answered", "question", -0.9, 7, "Which colour should the icon be?",
                   "delivered_unconfirmed", "Answer choices sent: [[0]]", project: "inkwell",
                   session: "s-mira"),
            record("d-allowed", "permission", -2.6, 5, "Run the tests", "delivered_unconfirmed",
                   "allow", project: "trailhead-api", session: "s-hex"),
        ]
    }

    private static func page(_ items: [[String: Any]]) throws -> CatchUpPage {
        try decode(["available": true, "items": items, "upper_cursor": 9])
    }

    private static func agentReport() throws -> AgentReport {
        func row(_ name: String, _ runs: Int, _ cost: Double?, _ minutes: Int) -> [String: Any] {
            var row: [String: Any] = ["name": name, "dispatches": runs,
                                      "duration_ms": minutes * 60_000, "cache_hit_ratio": 0.82]
            if let cost { row["cost_usd"] = cost }
            return row
        }
        return try decode([
            "available": true, "supported": true, "outcomes_available": true,
            "summary": ["accepted_outcomes": 14, "submitted_cards": 16, "rework_rate": 0.12],
            "agents": [row("bc-implementer", 14, 21.4, 310), row("bc-verifier", 16, 8.2, 120),
                       row("bc-planner", 12, 5.6, 80), row("bc-bug-auditor", 9, 3.1, 44),
                       row("scout", 4, nil, 25)],
        ])
    }

    private static func timing(empty: Bool) throws -> LifecycleReport {
        func summary(_ seconds: Double, _ p50: Double, _ worst: Double) -> [String: Any] {
            ["observed_seconds": seconds, "n": 12, "N": 14, "p50": p50, "max": worst]
        }
        let now = Date().timeIntervalSince1970
        var object: [String: Any] = [
            "available": true, "supported": true, "measurements_available": true,
            "from": now - 30 * 86400, "to": now,
        ]
        if !empty {
            object["summaries"] = [
                "queue": summary(2400, 120, 900),
                "execution": summary(21_600, 1500, 7200),
                "review": summary(64_800, 3600, 50_000),
                "rework": summary(3600, 600, 1800),
            ]
            object["cards"] = [
                ["card_id": "c-icon", "title": "App icon", "period_observed": 7200],
                ["card_id": "c-trail", "title": "Trail search", "period_observed": 3400],
            ]
        }
        return try decode(object)
    }

    // MARK: - one picture

    private func render(_ kind: Kind, light: Bool, solid: Bool, to url: URL) throws {
        let client = PhoneClient()
        client.snapshot = try Self.frame(all: kind != .timingProject)
        client.status = kind == .away ? .unreachable : .live
        client.clock.lastHeard = Date()
        defer {
            LookPresses.shared.undo()
            client.notificationLog.forget()
        }
        if kind == .away {
            client.notificationLog.absorb([
                NotificationLogEntry(id: "n1", title: "Mira asks about the icon colour",
                                     subtitle: "inkwell", seenAt: Date().timeIntervalSince1970 - 600),
                NotificationLogEntry(id: "n2", title: "Trail search is done",
                                     subtitle: "trailhead-api", seenAt: Date().timeIntervalSince1970 - 4000),
            ], token: "sample")
        }

        let suite = "catch-up-pictures-\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let marks = CatchUpMarks(defaults: defaults, generation: "sample")
        marks.write(cursor: kind == .done ? 9 : 4,
                    at: kind == .done ? Date().timeIntervalSince1970 + 3600 : Self.hour(-1.34))

        let router = PhoneSheetRouter()
        let content = try screen(kind, client: client, marks: marks)
            .environmentObject(router)
            .environment(\.lookOptions, LookOptions(solidBars: solid))
            .environment(\.signalGlassAllowed, !solid)
        let window = try show(content, scheme: light ? .light : .dark)
        defer { close(window) }
        wait(DecryptMotion.screenDuration + DecryptMotion.finalHold + 1.5)
        try XCTUnwrap(picture(window).pngData()).write(to: url)
    }

    private func screen(_ kind: Kind, client: PhoneClient,
                        marks: CatchUpMarks) throws -> AnyView {
        let lines = try Self.diary()
        let full = try Self.page(Self.items())
        let none = try Self.page([])
        switch kind {
        case .page, .filter, .done, .empty, .failed, .away, .loading:
            var reads = CatchUpReads(diary: { lines }, page: { _ in full })
            if kind == .empty { reads = CatchUpReads(diary: { [] }, page: { _ in none }) }
            if kind == .failed || kind == .away {
                reads = CatchUpReads(diary: { nil }, page: { _ in nil })
            }
            if kind == .loading {
                reads = CatchUpReads(diary: { nil }, page: { _ in
                    try? await Task.sleep(nanoseconds: 60_000_000_000)
                    return nil
                })
            }
            let filter = kind == .filter ? CatchUpFilter(projectKey: "inkwell") : CatchUpFilter()
            return AnyView(NavigationStack {
                CatchUpView(client: client, reads: reads, marks: marks, filter: filter)
                    .toolbar(.hidden, for: .navigationBar)
            })
        case .decision, .gone:
            var item = DecisionItem()
            if kind == .decision { item = full.items[1] }
            return AnyView(Color.clear
                .background(Look.canvas)
                .sheet(isPresented: .constant(true)) {
                    DecisionDetailView(item: item, client: client)
                        .environment(\.phoneSheetChrome, PhoneSheetChrome(
                            back: {}, close: {}, labels: nil, move: { _ in }))
                        .environmentObject(PhoneSheetRouter())
                        .presentationDetents([.medium, .large])
                        .presentationDragIndicator(.visible)
                        .presentationBackground(Look.canvas)
                })
        case .agents, .reportFailed:
            let report = kind == .agents ? try Self.agentReport() : nil
            return AnyView(NavigationStack {
                PhoneAgentReport(client: client, read: { _ in report })
            })
        case .timing, .timingProject, .timingEmpty:
            let report = try Self.timing(empty: kind == .timingEmpty)
            return AnyView(NavigationStack {
                PhoneLifecycleReport(client: client, read: { _ in report })
            })
        }
    }

    // MARK: - the window

    private func show(_ view: some View, scheme: UIUserInterfaceStyle) throws -> UIWindow {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        window.frame = CGRect(x: 0, y: 0, width: 402, height: 874)
        window.overrideUserInterfaceStyle = scheme
        LookVariant.dress(window)
        window.rootViewController = UIHostingController(rootView: AnyView(view))
        window.makeKeyAndVisible()
        return window
    }

    private func close(_ window: UIWindow) {
        (window.rootViewController as? UIHostingController<AnyView>)?.rootView = AnyView(EmptyView())
        wait(0.5)
        window.rootViewController?.dismiss(animated: false)
        window.isHidden = true
        window.rootViewController = nil
        wait(0.3)
    }

    private func wait(_ seconds: TimeInterval) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }

    private func picture(_ window: UIWindow) -> UIImage {
        let format = UIGraphicsImageRendererFormat()
        format.scale = window.screen.scale
        format.preferredRange = .standard
        return UIGraphicsImageRenderer(bounds: window.bounds, format: format).image { _ in
            _ = window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
    }
}
