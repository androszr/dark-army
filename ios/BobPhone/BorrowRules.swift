import Foundation

// *Ideas to borrow*: an idea's size and kind in words, and the words of the
// bar that plans them (`docs/scouting.md`). Foundation only; the ticking rule
// stays `ScoutingRules`, byte-equal with the Mac's.

enum BorrowRules {
    static func size(_ effort: String) -> String {
        switch effort {
        case "S": return "Small"
        case "M": return "Medium"
        case "L": return "Large"
        default: return ""
        }
    }

    static func kind(_ kind: String) -> String {
        switch kind {
        case "direction": return "new direction"
        case "feature": return "new feature"
        case "polish": return "polish"
        default: return ""
        }
    }

    /// "Small, new feature"; an unknown word is left out.
    static func sizeAndKind(effort: String, kind: String) -> String {
        [size(effort), self.kind(kind)].filter { !$0.isEmpty }.joined(separator: ", ")
    }

    static func articleLine(open: Int, planned: Int) -> String {
        "\(open) new, \(planned) planned"
    }

    static func chosen(_ count: Int) -> String { "\(count) chosen" }

    static func plan(_ count: Int) -> String {
        switch count {
        case ...1: return "Plan it"
        case 2: return "Plan both"
        default: return "Plan all \(count)"
        }
    }

    static func tooMany(max: Int) -> String { "Plan at most \(max) at a time" }

    static func onBoard(_ count: Int) -> String {
        count == 1 ? "1 card is on the board" : "\(count) cards are on the board"
    }

    static func deleteTitle(_ count: Int) -> String {
        count == 1 ? "Delete 1 idea?" : "Delete \(count) ideas?"
    }

    /// How many of the pressed ideas a good reload no longer offers: the Mac
    /// takes a planned idea off its list. An older Mac left it there, `planned`.
    static func confirmed(keys: [String], states: [String: String]) -> Int {
        keys.filter { (states[$0] ?? "planned") == "planned" }.count
    }
}
