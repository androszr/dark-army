import Foundation

// A review run's Needs you rules — the entry a run waiting on picks makes,
// the fingerprint material its Dismiss is checked against, and which fleet
// rows the run's entry already covers. Foundation only, and **byte-pinned to
// the panel** from the marker line down (`panel/Sources/BobPanel/ReviewRules.swift`,
// `host/tests/test_review_rules.py`): edit both copies together, never one.
enum ReviewRules {
    /// The Needs you entry for a run: `(key, detail)`, or nil unless the run
    /// is waiting on picks. The key is `r:<run id>`, the detail the scope
    /// line plus the finding count. Both clients read this and derive
    /// nothing else.
    static func picksEntry(runId: String, state: String, scopeLine: String,
                           findingCount: Int) -> (key: String, detail: String)? {
        guard state == "picks", !runId.isEmpty else { return nil }
        let n = findingCount == 1 ? "1 finding" : "\(findingCount) findings"
        let head = scopeLine.isEmpty ? "" : "\(scopeLine) — "
        return (key: "r:" + runId, detail: head + n + " — pick the fixes")
    }

    /// What Dismiss's fingerprint is made of: the run id and the whole second
    /// its findings landed, spelled as the daemon spells it
    /// (`inbox_ack.review_picks_material`).
    static func fingerprintMaterial(runId: String, findingsAt: Double) -> String {
        "\(runId):\(Int(findingsAt))"
    }

    /// Whether a fleet row is a review run's terminal, so a plain wait on it
    /// is not listed a second time under Needs you: the run's own entry
    /// carries the decision. A permission or a question on it still lists.
    static func isReviewRow(sessionId: String, runSessions: [String]) -> Bool {
        !sessionId.isEmpty && runSessions.contains(sessionId)
    }

    /// The run states whose terminal's plain wait the run's entry covers: the
    /// decision it waits on (`picks`) and the finished report (`done`). While
    /// it is `fixing` a wait is real news and is listed.
    static let coveredStates: Set<String> = ["picks", "done"]
}
