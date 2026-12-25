import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Pictures of the Library, a project's page, the goals and the ideas to
/// borrow beside their drawings (`tools/phone_look_pictures.py --test
/// LibraryPicturesTests`), skipped unless `DARK_ARMY_LOOK_OUT` is set. Every
/// page is handed invented data built on the demo day, and the client is
/// never paired, so nothing leaves the simulator.
@MainActor
final class LibraryPicturesTests: XCTestCase {

    private static let weather = "/Users/you/Code/pocket-weather"

    private func decode<T: Decodable>(_ type: T.Type, _ raw: Any) throws -> T {
        try JSONDecoder().decode(T.self, from: JSONSerialization.data(withJSONObject: raw))
    }

    private func client(_ change: (inout Snapshot) -> Void = { _ in }) throws -> PhoneClient {
        let client = PhoneClient()
        var snapshot = try DemoShotsTests.mainFrame()
        snapshot.board.plansSupported = true
        snapshot.board.scoutReportsSupported = true
        snapshot.board.knowledgeSupported = true
        snapshot.board.scoutingSupported = true
        snapshot.board.autopilotSupported = true
        snapshot.board.projectGitSupported = true
        snapshot.board.outcomesSupported = true
        snapshot.board.planApprovalSupported = true
        snapshot.board.promoteSupported = true
        for at in snapshot.board.cards.indices {
            switch snapshot.board.cards[at].id {
            case "demo-card-03", "demo-card-05":
                snapshot.board.cards[at].planPath = "/sample/\(snapshot.board.cards[at].id).md"
            case "demo-card-09":
                snapshot.board.cards[at].kind = "scout"
                snapshot.board.cards[at].reportPath = "/sample/report.md"
                snapshot.board.cards[at].outcomeStatus = "accepted"
            default: break
            }
        }
        // The two goals the pictures name, as cards, so their bars and faces
        // draw; and a Mac that offers to rebuild itself.
        for (id, column) in [("demo-goal", "in_progress"), ("demo-goal-2", "backlog")] {
            snapshot.board.cards.append(try decode(BoardCard.self, [
                "id": id, "kind": "goal", "column_name": column,
                "title": "Make the forecast work offline", "project": "pocket-weather",
                "link_state": column == "in_progress" ? "live" : ""]))
        }
        snapshot.rebuild = try decode(RebuildSection.self, ["available": true])
        change(&snapshot)
        client.snapshot = snapshot
        client.status = .live
        client.clock.lastHeard = Date()
        return client
    }

    private func day(_ back: Int) -> String {
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_US_POSIX")
        format.dateFormat = "yyyy-MM-dd"
        return format.string(from: Date().addingTimeInterval(Double(-back) * 86_400))
    }

    private func plans() throws -> PlanIndex {
        let rows: [(String, String, String, String, Int)] = [
            ("Show tomorrow's rain first", "pocket-weather", "demo-card-03", "backlog", 0),
            ("Keep the last pages for offline reading", "inkwell", "demo-card-05", "backlog", 1),
            ("Save a trail to walk later", "trailhead-api", "demo-card-07", "in_progress", 2),
            ("A calmer first screen", "pocket-weather", "demo-card-09", "done", 9),
            ("Name the cities the way people say them", "pocket-weather", "", "", 12),
        ]
        return try decode(PlanIndex.self, [
            "supported": true, "available": true,
            "rows": rows.map { title, project, card, column, back in
                ["title": title, "project": project, "card_id": card,
                 "card_column": column, "day": day(back), "path": "/sample/\(title).md"]
            }])
    }

    private func reports() throws -> ScoutReportIndex {
        try decode(ScoutReportIndex.self, [
            "supported": true, "available": true, "rows": [
                ["path": "/sample/report.md", "project": "pocket-weather", "day": day(0),
                 "question": "Can the forecast work with no signal?",
                 "verdict": "Yes, with the last day kept on the phone.",
                 "recommendation": "build", "card_id": "demo-card-09"],
                ["path": "/sample/unclear.md", "project": "inkwell", "day": day(3),
                 "question": "Should notes sync between two phones?",
                 "verdict": "", "recommendation": "needs-decision"],
            ]])
    }

    private func report(_ unclear: Bool = false) throws -> ScoutReportBody {
        let verdict = unclear ? "" : "Yes, with the last day kept on the phone."
        return try decode(ScoutReportBody.self, [
            "available": true, "path": "/sample/report.md", "project": "pocket-weather",
            "has_header": true,
            "header": [
                "question": "Can the forecast work with no signal?",
                "verdict": verdict,
                "recommendation": unclear ? "needs-decision" : "build",
                "confidence": "Medium",
                "follow_ups": ["Keep the last forecast on the phone"],
            ],
            "body": "## What was found\n\nThe forecast is small enough to keep. "
                + "A day of it opens with no signal and says how old it is.\n\n"
                + "## Evidence\n\nTried on two sample days."])
    }

    private func plan() throws -> PlanBody {
        try decode(PlanBody.self, [
            "available": true, "path": "/sample/plan.md", "project": "pocket-weather",
            "title": "Show tomorrow's rain first", "status": "draft", "day": day(0),
            "body": "## What this gives you\n\nTomorrow's rain is the first thing you see.\n\n"
                + "## What you will see\n\n1. One sentence about rain.\n2. The hours below it."])
    }

    private func ideas() throws -> ScoutingList {
        let idea = { (key: String, title: String, effort: String, kind: String,
                      state: String) -> [String: Any] in
            ["key": key, "title": title, "effort": effort, "kind": kind, "state": state,
             "summary": "A small change that says more with less.",
             "card_id": state == "planned" ? "demo-card-03" : "",
             "card_line": state == "planned" ? "On the board" : ""]
        }
        return try decode(ScoutingList.self, [
            "available": true,
            "sources": [["id": "s1", "title": "Weather apps that stay calm",
                         "url": "https://example.com/calm", "host": "example.com",
                         "open": 2, "planned": 1, "ideas": [
                            idea("s1:1", "Say the one thing that changed", "S", "feature", "open"),
                            idea("s1:2", "Hide what has not moved", "M", "polish", "open"),
                            idea("s1:3", "Open on tomorrow at night", "S", "feature", "planned"),
                         ]]],
            "pending": [["card_id": "demo-card-01", "title": "Notes on trail maps",
                         "line": "still being read"]]])
    }

    private func gitPage() throws -> ProjectGitPage {
        try decode(ProjectGitPage.self, [
            "available": true, "project": "pocket-weather", "branch": "main",
            "upstream": "origin/main", "ahead": 1, "files_total": 3,
            "files": [
                ["index": 0, "path": "app/Forecast.swift", "word": "modified",
                 "added": 24, "removed": 6],
                ["index": 1, "path": "app/Rain.swift", "word": "new", "x": "?", "y": "?"],
                ["index": 2, "path": "README.md", "word": "modified", "added": 2],
            ],
            "commits": [["sha": "a1b2c3d", "subject": "Draw the hours",
                         "at": Date().timeIntervalSince1970 - 3600, "author": "you",
                         "pushed": true]]])
    }

    private func gitDiff() throws -> ProjectGitDiff {
        try decode(ProjectGitDiff.self, [
            "available": true, "path": "app/Forecast.swift",
            "text": "@@ -1,3 +1,4 @@\n import SwiftUI\n-let hours = 12\n+let hours = 24\n+let rain = true"])
    }

    private func notes() throws -> KnowledgeReport {
        try decode(KnowledgeReport.self, [
            "supported": true, "available": true, "root": Self.weather, "entries": [
                ["key": "units", "question": "Which units does the app show?",
                 "answer": "Whatever the phone is set to.", "last_confirmed": 1_700_000_000],
                ["key": "maps", "question": "Where do the maps come from?",
                 "answer": "A sample source, read once an hour.", "stale": "1"],
            ]])
    }

    private func goals() throws -> AutopilotList {
        try decode(AutopilotList.self, [
            "supported": true, "available": true, "goals": [
                ["id": "demo-goal", "title": "Make the forecast work offline",
                 "project": "pocket-weather", "state": "running", "done": 2, "total": 5,
                 "state_words": "Running"],
                ["id": "demo-goal-2", "title": "Tidy the notes app", "project": "inkwell",
                 "state": "paused", "done": 1, "total": 4, "state_words": "Paused"],
            ]])
    }

    private func goalPage(_ state: String) throws -> AutopilotPage {
        let step = { (number: Int, title: String, chip: String, words: String)
            -> [String: Any] in
            ["number": number, "title": title, "chip": chip, "chip_words": words,
             "card_id": "demo-card-0\(number + 2)"]
        }
        return try decode(AutopilotPage.self, [
            "supported": true, "available": true, "detail": [
                "header": ["id": "demo-goal", "title": "Make the forecast work offline",
                           "project": "pocket-weather", "state": state,
                           "state_words": state == "running" ? "Running" : "Paused",
                           "done": 2, "total": 5, "days_words": "Day 2 of 7",
                           "budget_words": "1 of 5 hours used"],
                "needs_you": state == "running"
                    ? [["kind": "review", "words": "A finished step waits for you",
                        "card_id": "demo-card-03", "verb": "review"]] : [],
                "cards": [step(1, "Keep the last day", "merged", "Done"),
                          step(2, "Say how old it is", "merged", "Done"),
                          step(3, "Draw it with no signal", "building", "Being built"),
                          step(4, "Refresh when signal returns", "queued", "Next"),
                          step(5, "Say so in the settings", "planned", "Planned")],
                "trouble": [], "charter": ["outcomes": [["words": "Opens with no signal"]],
                                           "next": []]]])
    }

    private func shown<T: Equatable>(_ value: T) -> Fetched<T> {
        Fetched(state: .shown(value, old: nil))
    }

    private func wrap<V: View>(_ view: V) -> AnyView {
        AnyView(NavigationStack { view }
            .environmentObject(PhoneSheetRouter())
            .environmentObject(PhoneProjectChoice(
                defaults: UserDefaults(suiteName: "library-pictures")!)))
    }

    private func shots() throws -> [(name: String, held: String, view: AnyView)] {
        let client = try client()
        let index = try plans()
        let reportIndex = try reports()
        let list = try ideas()
        let git = try gitPage()
        let row = try XCTUnwrap(reportIndex.rows.first)
        let unclear = try XCTUnwrap(reportIndex.rows.last)
        let planRow = try XCTUnwrap(index.rows.first)
        let trip = try decode(MergeTrip.self, [
            "root": Self.weather, "project": "pocket-weather", "bad": 2, "window": 5,
            "tripped_at": Date().timeIntervalSince1970 - 900,
            "line": "Two of the last five merges failed their checks."])
        let paused = try self.client { snapshot in
            snapshot.board.mergeTrips = [trip]
        }
        let facts: [ProjectRow: ProjectFact] = [
            .changes: .count(3), .plans: .count(4), .notes: .count(2), .results: .count(11)]
        let article = { (selection: Set<String>, planned: Int) -> AnyView in
            let model = BorrowModel(list: list)
            model.planned = planned
            return self.wrap(BorrowArticleView(client: client, model: model, sourceId: "s1",
                                               selection: selection))
        }
        let library = { (part: LibraryView.Part, plans: Fetched<PlanIndex>) -> AnyView in
            self.wrap(LibraryView(client: client, part: part, plans: plans,
                                  reports: self.shown(reportIndex)))
        }
        let goalList = try goals()
        let goalRow = try XCTUnwrap(goalList.goals.first)
        let pausedRow = try XCTUnwrap(goalList.goals.last)
        let scoutCard = "demo-card-09"
        return [
            ("library-plans", "", library(.plans, shown(index))),
            ("library-reports", "", library(.reports, shown(index))),
            ("library-notes", "", library(.notes, shown(index))),
            ("library-empty", "", library(.plans, Fetched(state: .empty))),
            ("library-failed", "", library(.plans, Fetched(
                state: .failed(reason: FetchedRule.noAnswer)))),
            ("library-old", "", library(.plans, Fetched(
                state: .shown(index, old: Date().addingTimeInterval(-600)),
                reason: FetchedRule.noAnswer))),
            ("plan", "", wrap(PlanReaderView(client: client, row: planRow, body: try plan()))),
            ("report", "", wrap(ScoutReportReaderView(client: client, row: row,
                                                      report: try report()))),
            ("report-unclear", "", wrap(ScoutReportReaderView(client: client, row: unclear,
                                                              report: try report(true)))),
            ("report-undo", CardPress.id(.promote, card: scoutCard),
             wrap(ScoutReportReaderView(client: client, row: row, report: try report()))),
            ("articles", "", wrap(ScoutingScreen(client: client, list: list))),
            ("ideas", "", article([], 0)),
            ("ideas-chosen", "", article(["s1:1", "s1:2"], 0)),
            ("ideas-result", "", article([], 2)),
            ("project", "", wrap(ProjectScreen(client: client, name: "pocket-weather",
                                               facts: facts))),
            ("project-paused", "", wrap(ProjectScreen(client: paused, name: "pocket-weather",
                                                      facts: facts))),
            ("changes", "", wrap(ProjectGitView(client: client, root: Self.weather,
                                                name: "pocket-weather", page: git))),
            ("change", "", wrap(ProjectChangeView(client: client, root: Self.weather,
                                                  file: git.files.first,
                                                  diff: try gitDiff()))),
            ("notes", "", wrap(KnowledgeView(client: client, root: Self.weather,
                                             name: "pocket-weather", report: try notes()))),
            ("results", "", wrap(PhoneResultsPage(
                client: client, root: Self.weather, name: "pocket-weather",
                facts: .init(accepted: 9, submitted: 11, reworked: 2)))),
            ("results-none", "", wrap(PhoneResultsPage(
                client: client, root: Self.weather, name: "pocket-weather",
                facts: .init(accepted: 0, submitted: 225, reworked: 5)))),
            ("goals", "", wrap(AutopilotView(
                client: client, list: goalList,
                pages: ["demo-goal": try goalPage("running")]))),
            ("goal", "", wrap(AutopilotGoalView(
                client: client, goalId: "demo-goal", row: goalRow,
                page: try goalPage("running"), handed: true))),
            ("goal-paused", "", wrap(AutopilotGoalView(
                client: client, goalId: "demo-goal-2", row: pausedRow,
                page: try goalPage("paused"), handed: true))),
            ("goal-failed", "", wrap(AutopilotGoalView(
                client: client, goalId: "demo-goal", row: goalRow))),
            ("not-yet", "", wrap(FetchedNotYet(title: "Goals", page: "Goals",
                                             client: client))),
        ]
    }

    /// The pages also drawn solid, at high contrast and at the largest text.
    private static let variantShots: Set<String> = [
        "library-plans", "report", "ideas-chosen", "project", "goal"]

    func testRenderTheLibraryPictures() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to render the Library's pictures.")
        }
        let variant = env["DARK_ARMY_LOOK_VARIANT"] ?? "glass"
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        UIView.setAnimationsEnabled(false)
        defer { UIView.setAnimationsEnabled(true) }

        for light in [false, true] {
            let scheme: UIUserInterfaceStyle = light ? .light : .dark
            for shot in try shots() {
                if variant != "glass" && !Self.variantShots.contains(shot.name) { continue }
                if !shot.held.isEmpty {
                    LookPresses.shared.press(id: shot.held,
                                             words: CardVerbWords.held(.promote), send: {})
                }
                defer { if !shot.held.isEmpty { LookPresses.shared.undo() } }
                let name = "\(shot.name)--\(light ? "light" : "dark")--\(variant).png"
                try render(shot.view, variant: variant, scheme: scheme,
                           to: out.appendingPathComponent(name))
            }
        }
    }

    /// The view in a window of its own, laid out and drawn. The variants are
    /// set on the window, so no simulator setting is changed.
    private func render(_ view: AnyView, variant: String, scheme: UIUserInterfaceStyle,
                        to url: URL) throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let before = scene.windows.first(where: \.isKeyWindow)
        let window = UIWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = scheme
        if variant == "text" {
            window.traitOverrides.preferredContentSizeCategory = .accessibilityExtraExtraExtraLarge
        }
        if variant == "contrast" { window.traitOverrides.accessibilityContrast = .high }
        let solid = variant == "solid"
        let sized = variant == "text"
            ? AnyView(view.environment(\.dynamicTypeSize, .accessibility5)) : view
        window.rootViewController = UIHostingController(rootView: AnyView(
            sized.environment(\.lookOptions, LookOptions(solidBars: solid))
                .environment(\.signalGlassAllowed, !solid)))
        window.makeKeyAndVisible()
        // Emptied and the key window handed back, so the tests after this
        // one find the app as it was.
        defer {
            (window.rootViewController as? UIHostingController<AnyView>)?.rootView
                = AnyView(EmptyView())
            wait(0.2)
            window.isHidden = true
            window.rootViewController = nil
            before?.makeKey()
            wait(0.1)
        }
        wait(DecryptMotion.screenDuration + DecryptMotion.finalHold + 0.8)
        let format = UIGraphicsImageRendererFormat()
        format.scale = window.screen.scale
        format.preferredRange = .standard
        let image = UIGraphicsImageRenderer(bounds: window.bounds, format: format).image { _ in
            _ = window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        try XCTUnwrap(image.pngData()).write(to: url)
    }

    private func wait(_ seconds: TimeInterval) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }
}
