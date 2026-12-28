import Foundation

// The Scouting page's own words. An idea's size and kind and the counts are
// the iPhone's (`BorrowRules`, compared by `test_mac_history_scouting.py`);
// the ticking rule stays `ScoutingRules`, byte-equal with the phone's.

enum ScoutingWords {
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

    static func value(_ priority: String) -> String {
        switch priority {
        case "high": return "High value"
        case "medium": return "Medium value"
        case "low": return "Low value"
        default: return ""
        }
    }

    /// The tags under an idea, each starting with a capital.
    static func tags(_ idea: ScoutingIdea) -> [String] {
        let kind = self.kind(idea.kind)
        return [value(idea.priority), kind.prefix(1).uppercased() + kind.dropFirst(),
                size(idea.effort)].filter { !$0.isEmpty }
    }

    static func ideas(_ count: Int) -> String { count == 1 ? "1 idea" : "\(count) ideas" }
    static func ticked(_ count: Int) -> String { "\(ideas(count)) ticked" }
    static func create(_ count: Int) -> String {
        count == 1 ? "Create 1 plan" : "Create \(count) plans"
    }
    static func creating(_ count: Int) -> String {
        count == 1 ? "Creating 1 plan" : "Creating \(count) plans"
    }
    static func delete(_ count: Int) -> String { "Delete \(count)" }
    static let tooMany = "Up to \(ScoutingRules.maxPlan) at a time"

    static func onBoard(_ count: Int) -> String {
        count == 1 ? "1 card is on the board" : "\(count) cards are on the board"
    }

    static func deleteTitle(_ count: Int) -> String {
        count == 1 ? "Delete 1 idea?" : "Delete \(count) ideas?"
    }

    static let deleteDetail = "It cannot be taken back."
    static let gone = "Those ideas are no longer on the page. Nothing was sent."
    static let notConfirmed = "Not confirmed yet"

    static func source(_ source: ScoutingSource) -> String {
        [source.host, source.fetched.isEmpty ? "" : "read \(source.fetched)",
         ideas(source.open), source.planned > 0 ? "\(source.planned) planned" : ""]
            .filter { !$0.isEmpty }.joined(separator: " · ")
    }

    /// What ⌘V on the page puts in the field: one web address, and only while
    /// nothing else has the caret.
    static func pasted(_ clipboard: String?, caretElsewhere: Bool) -> String? {
        guard !caretElsewhere, let clipboard else { return nil }
        let link = clipboard.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !link.contains(where: \.isWhitespace),
              ScoutingPane.sourceLink(link) != nil else { return nil }
        return link
    }

    /// The ideas a search keeps: every word in the title or the summary.
    static func matches(_ idea: ScoutingIdea, query: String) -> Bool {
        let text = "\(idea.title) \(idea.summary)"
        return query.split(whereSeparator: \.isWhitespace)
            .allSatisfy { text.localizedCaseInsensitiveContains($0) }
    }

    static func narrowed(_ sources: [ScoutingSource], query: String) -> [ScoutingSource] {
        guard !query.trimmingCharacters(in: .whitespaces).isEmpty else { return sources }
        return sources.compactMap { source in
            var kept = source
            kept.ideas = source.ideas.filter { matches($0, query: query) }
            return kept.ideas.isEmpty ? nil : kept
        }
    }

    /// The pressed ideas a fresh list says are planned. The daemon takes a
    /// planned idea off the list, so one that is gone counts as well.
    static func planned(_ keys: [String], open: [String]) -> Int {
        let open = Set(open)
        return keys.filter { !open.contains($0) }.count
    }
}
