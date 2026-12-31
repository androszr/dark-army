import XCTest
@testable import BobPanel

/// The invented day the answer cards are tested and drawn on
/// (`Fixtures/dashboard-shots.json`), and the small builders beside it.
enum AskFixtures {
    static func file() throws -> [String: Any] {
        let url = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Fixtures/dashboard-shots.json")
        let data = try Data(contentsOf: url)
        return try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
    }

    static func decode<T: Decodable>(_ value: Any, as type: T.Type) throws -> T {
        try JSONDecoder().decode(type, from: JSONSerialization.data(withJSONObject: value))
    }

    /// The fixture's picture, `edit` applied to its dictionary first.
    static func snapshot(_ edit: (inout [String: Any]) -> Void = { _ in }) throws -> Snapshot {
        var picture = try XCTUnwrap(file()["snapshot"] as? [String: Any])
        edit(&picture)
        var snapshot = try decode(picture, as: Snapshot.self)
        snapshot.agentsStamp = snapshot.generatedAt
        return snapshot
    }

    /// Changes one fleet row's dictionary.
    static func editAgent(_ picture: inout [String: Any], _ session: String,
                          _ edit: (inout [String: Any]) -> Void) {
        var agents = picture["agents"] as? [String: Any] ?? [:]
        for (bucket, value) in agents {
            guard var rows = value as? [[String: Any]] else { continue }
            for index in rows.indices where rows[index]["session_id"] as? String == session {
                edit(&rows[index])
            }
            agents[bucket] = rows
        }
        picture["agents"] = agents
    }

    static func item(_ wire: InboxWireKind, _ title: String, session: String = "",
                     card: String = "", detail: String = "", project: String = "p",
                     since: Double = 0) -> InboxItem {
        InboxItem(wire: wire, project: project, title: title, detail: detail,
                  target: session.isEmpty ? .card(card) : .session(session),
                  cardId: card, sessionId: session, since: since)
    }

    static let parkedQuestion = "Which store should we use? Every word of it."

    /// The fixture's picture with one card parked on a question.
    static func parked(question: String = parkedQuestion, choices: Bool = true,
                       risky: Bool = false, session: String = "") throws -> Snapshot {
        var card: [String: Any] = [
            "id": "c-store", "title": "Pick a store", "project": "p",
            "column_name": "in_progress", "session_id": session,
            "decision_question": question]
        if choices {
            card["decision_choices"] = [
                "question": "Which store?", "more": true, "risky": risky,
                "options": [["label": "SQLite", "detail": "d", "answer": "Use SQLite"],
                            ["label": "Files", "detail": "", "answer": "Use files"]]]
        }
        return try snapshot {
            var board = $0["board"] as? [String: Any] ?? [:]
            board["available"] = true
            board["cards"] = [card]
            $0["board"] = board
        }
    }

    static var parkedItem: InboxItem {
        item(.decision, "Pick a store", card: "c-store", project: "p")
    }

    static var question: InboxItem {
        item(.question, "Cipher", session: "cipher-1", project: "pocket-weather", since: 100)
    }

    static var permission: InboxItem {
        var ask = item(.permission, "Ledger", session: "ledger-1", project: "trailhead-api",
                       since: 200)
        ask.requestId = "perm-1"
        return ask
    }

    static var check: InboxItem {
        item(.manualCheck, "Check the new sign-in by hand", card: "c-check",
             detail: "Sign in with a passkey", project: "inkwell", since: 50)
    }
}
