import Foundation
import XCTest
@testable import BobPanel

/// Made-up data for the Library's tests: three projects, a few cards, a few
/// plans and reports. No client is ever started.
@MainActor
enum LibraryFixtures {
    static func decode<T: Decodable>(_ value: Any, as type: T.Type = T.self) throws -> T {
        try JSONDecoder().decode(T.self, from: JSONSerialization.data(withJSONObject: value))
    }

    static func card(_ id: String, title: String, project: String, root: String,
                     plan: String, column: String = "backlog",
                     extra: [String: Any] = [:]) -> [String: Any] {
        var out: [String: Any] = ["id": id, "title": title, "project": project,
                                  "root": root, "plan_path": plan, "column_name": column]
        out.merge(extra) { _, new in new }
        return out
    }

    static func board(_ cards: [[String: Any]], approves: Bool = true) throws -> Board {
        try decode(["available": true, "plan_approval_supported": approves, "cards": cards])
    }

    static func row(_ path: String, title: String, project: String, day: String,
                    card: String = "", root: String = "/w") -> [String: Any] {
        ["path": path, "root": root, "project": project, "title": title, "day": day,
         "name": (path as NSString).lastPathComponent, "card_id": card]
    }

    static func index(_ rows: [[String: Any]], truncated: Bool = false,
                      omitted: Int = 0) throws -> PlanIndex {
        try decode(["supported": true, "available": true, "rows": rows,
                    "truncated": truncated, "omitted": omitted])
    }

    static func report(_ path: String, question: String, verdict: String,
                       recommendation: String = "", project: String = "trailhead-api",
                       day: String = "2026-12-20", card: String = "",
                       at: Double = 1) -> [String: Any] {
        ["path": path, "project": project, "root": "/w", "question": question,
         "title": question, "verdict": verdict, "recommendation": recommendation,
         "day": day, "card_id": card, "written_at": at]
    }

    static func reports(_ rows: [[String: Any]]) throws -> ScoutReportIndex {
        try decode(["supported": true, "available": true, "rows": rows])
    }

    static func reportBody(_ path: String, verdict: String, follow: [String],
                           body: String = "## What was found\n\nThe cache is cold.\n")
        throws -> ScoutReportBody {
        try decode(["available": true, "path": path, "root": "/w",
                    "project": "trailhead-api", "title": "Why is the first load slow?",
                    "header": ["question": "Why is the first load slow?",
                               "verdict": verdict, "confidence": "high",
                               "follow_ups": follow],
                    "body": body, "has_header": true])
    }

    /// Three waiting plans among others, newer ones included.
    static func mixed(root: String = "/w") throws -> (PlanIndex, Board) {
        let cards = [
            card("c1", title: "Old waiting", project: "magpie", root: root,
                 plan: root + "/plans/2026-11-01-old.md"),
            card("c2", title: "Waiting two", project: "trailhead-api", root: root,
                 plan: root + "/plans/2026-12-02-two.md"),
            card("c3", title: "Already approved", project: "trailhead-api", root: root,
                 plan: root + "/plans/2026-12-24-done.md",
                 extra: ["plan_approved": "abc"]),
        ]
        let rows = [
            row(root + "/plans/2026-12-24-done.md", title: "Already approved",
                project: "trailhead-api", day: "2026-12-24", card: "c3", root: root),
            row(root + "/plans/2026-12-23-new.md", title: "Newest of all",
                project: "pocket-weather", day: "2026-12-23", root: root),
            row(root + "/plans/2026-12-02-two.md", title: "Waiting two",
                project: "trailhead-api", day: "2026-12-02", card: "c2", root: root),
            row(root + "/plans/2026-11-01-old.md", title: "Old waiting",
                project: "magpie", day: "2026-11-01", card: "c1", root: root),
        ]
        return (try index(rows), try board(cards))
    }

    /// A temp folder standing in for the panel's saved state and a project.
    static func folder() throws -> URL {
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent("library-tests-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url.resolvingSymlinksInPath()
    }

    /// One project's notes: key and answer; the first is confirmed.
    static func notes(_ root: String, _ rows: [(String, String)]) -> KnowledgeReport? {
        let entries: [[String: Any]] = rows.enumerated().map { index, row in
            ["key": row.0, "question": "What is \(row.0)?", "answer": row.1,
             "source": index == 0 ? "person" : "agent",
             "last_confirmed": index == 0 ? 1_764_770_000 : 0]
        }
        return try? decode(["supported": true, "available": true, "root": root,
                            "entries": entries])
    }

    static func rules(_ root: String, words: Int, enforced: Int = 0, judgment: Int = 0,
                      truncated: Bool = false) -> HardRulesReport? {
        func rows(_ kind: String, _ count: Int, _ how: String) -> [[String: Any]] {
            (0..<count).map {
                ["text": "Never do \(kind) thing number \($0 + 1).", "kind": kind, "how": how,
                 "source": "CLAUDE.md:\($0 + 1)", "line": $0 + 1]
            }
        }
        return try? decode(["available": true, "root": root, "truncated": truncated,
                            "line": "\(words) rules are only asked for",
                            "rules": rows("prose", words, "Only asked for")
                                + rows("deny", enforced, "Blocked by a deny rule")
                                + rows("judgment", judgment, "Nothing a machine can check")])
    }

    static func enrollment(_ projects: [(root: String, name: String)],
                           words: Int = 3) throws -> Enrollment {
        try decode([
            "available": true,
            "enrolled": projects.map { ["root": $0.root, "label": $0.name] },
            "readiness": ["available": true, "roots": projects.map {
                ["root": $0.root, "rules": ["total": words + 12, "enforced": 12,
                                            "prose_only": words,
                                            "line": "\(words) rules are only asked for · 12 enforced"]]
            }],
        ])
    }

    static func magpie(_ sends: [[String: Any]], enabled: Bool = true,
                       installed: Bool = true) throws -> MagpieSection {
        try decode(["supported": true, "enabled": enabled, "installed": installed,
                    "sends": sends])
    }

    static func presses() -> LookPresses { LookPresses(seconds: 60, count: { _ in }) }

    /// Wait for the sends `LastSends` started.
    static func drain() async {
        for _ in 0..<200 where LastSends.count > 0 {
            try? await Task.sleep(nanoseconds: 5_000_000)
        }
    }
}
