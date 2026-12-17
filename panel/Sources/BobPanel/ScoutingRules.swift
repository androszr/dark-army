import Foundation

/// The Scouting page's ticking rule: which ideas carry a tick, how a tick
/// toggles, what the two armed buttons say and how a selection is sent.
/// Foundation only, and copied **byte-equal** from `enum ScoutingRules {`
/// down into `ios/BobPhone/ScoutingRules.swift`
/// (`test_scouting_rules.py`), so the Mac and the phone cannot disagree about
/// a tick, a count or a button's words. A selection is a set of idea keys
/// (`<folder>/<id>`); the daemon re-checks every key at the press
/// (`docs/scouting.md`).
enum ScoutingRules {
    /// The most ideas one Create plans press takes (`board.MAX_BATCH_CARDS`).
    static let maxPlan = 8

    /// Only an open idea carries a tick; a planned one carries its card.
    static func selectable(state: String) -> Bool {
        state == "open"
    }

    /// The selection with `key` ticked, or unticked when it was.
    static func toggled(_ selection: Set<String>, _ key: String) -> Set<String> {
        var out = selection
        if out.contains(key) {
            out.remove(key)
        } else {
            out.insert(key)
        }
        return out
    }

    /// The selection without any key that is no longer open on the page.
    static func pruned(_ selection: Set<String>, open: Set<String>) -> Set<String> {
        selection.intersection(open)
    }

    /// Create plans takes one to `maxPlan` ideas.
    static func createEnabled(count: Int) -> Bool {
        count >= 1 && count <= maxPlan
    }

    /// The button's words: the count while unarmed, a question once armed.
    static func createTitle(count: Int, armed: Bool) -> String {
        if armed {
            return "Confirm: plan \(count) \(count == 1 ? "idea" : "ideas")"
        }
        return "Create plans (\(count))"
    }

    static func deleteTitle(count: Int, armed: Bool) -> String {
        if armed {
            return "Confirm: delete \(count) \(count == 1 ? "idea" : "ideas")"
        }
        return "Delete (\(count))"
    }

    /// The priority badge's word, words first.
    static func priorityWord(_ priority: String) -> String {
        switch priority {
        case "high": return "HIGH"
        case "medium": return "MEDIUM"
        case "low": return "LOW"
        default: return "UNRANKED"
        }
    }

    /// The kind badge's word: how big a step the idea is. A kind this build
    /// does not know, or none (a list written before kinds), draws nothing.
    static func kindWord(_ kind: String) -> String {
        switch kind {
        case "direction": return "DIRECTION"
        case "feature": return "FEATURE"
        case "polish": return "POLISH"
        default: return ""
        }
    }

    /// The comma-joined keys the daemon takes, in the page's own order.
    static func joined(_ selection: Set<String>, order: [String]) -> String {
        order.filter { selection.contains($0) }.joined(separator: ",")
    }
}
