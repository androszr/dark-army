import Foundation

/// The grep rule of the lists that are not the Board: Fleet, Needs you,
/// Terminals, Worktrees and Review runs.
///
/// The Board's own rule is `BoardSearch`; this is its sibling for rows that
/// show a handful of words. A row matches when **any** of the words it shows
/// contains the trimmed query, `localizedStandardContains` (case- and
/// diacritic-insensitive), and an empty query matches every row. A pure
/// function over strings, so a screen passes what the row draws — name,
/// project, card title, branch, state word — and nothing is re-derived.
/// Foundation only.
enum ListSearch {
    static let placeholder = "grep name, project, state…"

    static func needle(_ query: String) -> String {
        query.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    static func isSearching(_ query: String) -> Bool {
        !needle(query).isEmpty
    }

    static func matches(query: String, fields: [String]) -> Bool {
        let n = needle(query)
        guard !n.isEmpty else { return true }
        return fields.contains { $0.localizedStandardContains(n) }
    }

    /// Keeps the rows a query matches, in their order.
    static func filter<Row>(_ rows: [Row], query: String,
                            fields: (Row) -> [String]) -> [Row] {
        guard isSearching(query) else { return rows }
        return rows.filter { matches(query: query, fields: fields($0)) }
    }

    static func noMatchLine(query: String) -> String {
        "“\(needle(query))” matches nothing in this list."
    }
}
