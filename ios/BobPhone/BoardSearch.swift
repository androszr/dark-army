import Foundation

/// The phone Board tab's grep rule.
///
/// Mirrors the Mac's `BoardState.matches` — trim, empty matches everything,
/// then `localizedStandardContains` — but scans **project** in place of the
/// Mac's prompt: the phone snapshot's prompt is clamped, and the person
/// asked to find a card by the project it sits in. A query that starts with
/// `#` finds a card by the prefix of its id (`#4c7814`), the Mac's
/// `#card <hex>` in one token. Foundation only, so `swiftc` can run this file alone from
/// the host suite.
enum BoardSearch {
    static let placeholder = "grep title, summary, project…"

    static func needle(_ query: String) -> String {
        query.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    static func isSearching(_ query: String) -> Bool {
        !needle(query).isEmpty
    }

    /// `#<hex>` or `#card <hex>`: the id prefix to look for, or nil when the
    /// query is not an id query at all. The rest must be hex; anything else
    /// (`#nope`, `#123 foo`) is an ordinary words query.
    static func idPrefix(_ query: String) -> String? {
        let n = needle(query)
        guard n.hasPrefix("#") else { return nil }
        var rest = String(n.dropFirst()).trimmingCharacters(in: .whitespaces)
        if rest.lowercased().hasPrefix("card ") {
            rest = String(rest.dropFirst(5)).trimmingCharacters(in: .whitespaces)
        } else if rest.lowercased() == "card" {
            rest = ""
        }
        guard rest.allSatisfy({ $0.isHexDigit }) else { return nil }
        return rest
    }

    /// An id match wins; where none (or the rest is not hex) the query falls
    /// back to the normal words match, so `#123` still finds a title that
    /// says "#123".
    static func matches(query: String, title: String, summary: String,
                        project: String, id: String = "") -> Bool {
        let n = needle(query)
        guard !n.isEmpty else { return true }
        if let prefix = idPrefix(query) {
            if prefix.isEmpty || id.lowercased().hasPrefix(prefix.lowercased()) {
                return true
            }
        }
        return title.localizedStandardContains(n)
            || summary.localizedStandardContains(n)
            || project.localizedStandardContains(n)
    }

    static func noMatchLine(query: String) -> String {
        if idPrefix(query) != nil {
            return "No card’s id starts with “\(needle(query))”, and no title, summary or project holds it."
        }
        return "“\(needle(query))” is not in a title, a summary or a project."
    }
}
