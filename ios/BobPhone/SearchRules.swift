import Foundation

/// The one search over cards, agents, plans and reports
/// (`docs/phone-contract.md`, *Search*): the groups, the four chips, the
/// order, the cap and the marked words. It adds no matching rule of its own:
/// `BoardSearch`, `ListSearch`, `PlanSearch` and `ScoutReportSearch` decide.
/// Foundation only. Nothing here is stored or sent anywhere.
enum SearchRules {
    /// Rows a group shows before "Show all N".
    static let cap = 8
    static let weekSeconds: Double = 7 * 86400

    /// Calls of `search` and titles asked whether they hold the words, for
    /// the tests: an empty field searches nothing, and a sort asks each row once.
    nonisolated(unsafe) static private(set) var searches = 0
    nonisolated(unsafe) static private(set) var titlesAsked = 0

    enum Chip: String, CaseIterable {
        case everything, waiting, mine, week

        var title: String {
            switch self {
            case .everything: return "Everything"
            case .waiting: return "Waiting for me"
            case .mine: return "Mine"
            case .week: return "This week"
            }
        }
    }

    struct Card: Equatable {
        var id: String
        var title: String
        var summary: String
        var project: String
        var source: String
        var column: String
        var createdAt: Double
        /// `BoardFacets.needsYou` of the card.
        var needsYou: Bool
    }

    struct Agent: Equatable {
        var id: String
        var title: String
        /// The line under the name.
        var line: String
        /// Everything the Agents list's own search looks at.
        var fields: [String]
        var waiting: Bool
        var working: Bool
        var startedAt: Double
        /// The linked card's id, `""` for none.
        var cardId: String
    }

    enum DocKind: Equatable { case plan, report }

    struct Doc: Equatable {
        var kind: DocKind
        var path: String
        var title: String
        var cardId: String
        var writtenAt: Double
        /// A report-text hit's line, `""` otherwise.
        var snippet: String
        /// The list's identity: one file can be in both indexes.
        var key: String { "\(kind)/\(path)" }
    }

    struct Results: Equatable {
        var cards: [Card] = []
        var agents: [Agent] = []
        var docs: [Doc] = []
        var isEmpty: Bool { cards.isEmpty && agents.isEmpty && docs.isEmpty }
    }

    static func search(query: String, chip: Chip, cards: [Card], agents: [Agent],
                       plans: [PlanRow], reports: [ScoutReportRow],
                       hits: ScoutReportIndex, now: Double) -> Results {
        searches += 1
        guard ListSearch.isSearching(query) else { return Results() }
        let byId = Dictionary(cards.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
        let floor = now - weekSeconds

        func linked(_ id: String, _ keep: (Card) -> Bool) -> Bool {
            byId[id].map(keep) ?? false
        }

        let foundCards = cards.filter { card in
            guard BoardSearch.matches(query: query, title: card.title, summary: card.summary,
                                      project: card.project, id: card.id) else { return false }
            switch chip {
            case .everything: return true
            case .waiting: return card.needsYou
            case .mine: return card.source == "owner"
            case .week: return card.createdAt >= floor
            }
        }
        let foundAgents = agents.filter { agent in
            guard ListSearch.matches(query: query, fields: agent.fields) else { return false }
            switch chip {
            case .everything: return true
            case .waiting: return agent.waiting
            case .mine: return linked(agent.cardId) { $0.source == "owner" }
            case .week: return agent.working || agent.waiting || agent.startedAt >= floor
            }
        }
        var docs = plans.filter { PlanSearch.matches(query: query, row: $0) }.map {
            Doc(kind: .plan, path: $0.path, title: $0.displayTitle, cardId: $0.cardId,
                writtenAt: $0.writtenAt, snippet: "")
        }
        let merged = ScoutReportSearch.merge(
            query: query, rows: reports,
            hits: ScoutReportSearch.hitRows(query: query, hits: hits))
        docs += merged.map {
            Doc(kind: .report, path: $0.path, title: $0.displayTitle, cardId: $0.cardId,
                writtenAt: $0.writtenAt, snippet: $0.snippet)
        }
        docs = docs.filter { doc in
            switch chip {
            case .everything: return true
            case .waiting: return linked(doc.cardId) { $0.needsYou }
            case .mine: return linked(doc.cardId) { $0.source == "owner" }
            case .week: return doc.writtenAt >= floor
            }
        }
        return Results(
            cards: ordered(foundCards, query: query, title: \.title, when: \.createdAt),
            agents: ordered(foundAgents, query: query, title: \.title, when: \.startedAt),
            docs: ordered(docs, query: query, title: \.title, when: \.writtenAt))
    }

    /// Title matches first, then the rest, newest first in each, then the
    /// given order. Each row is asked once, before the sort: asked inside the
    /// comparator, a thousand results took about forty thousand questions.
    private static func ordered<Row>(_ rows: [Row], query: String, title: (Row) -> String,
                                     when: (Row) -> Double) -> [Row] {
        rows.enumerated().map { offset, row in
            titlesAsked += 1
            return (offset: offset, row: row, when: when(row),
                    titled: ListSearch.matches(query: query, fields: [title(row)]))
        }
        .sorted { lhs, rhs in
            if lhs.titled != rhs.titled { return lhs.titled }
            if lhs.when != rhs.when { return lhs.when > rhs.when }
            return lhs.offset < rhs.offset
        }
        .map(\.row)
    }

    /// The column a result names, in the Board's own words: a queued card
    /// stands under Queue where the Mac draws that column (`Board.rows`),
    /// whatever its stored column says.
    static func column(stored: String, queued: Bool, queueColumn: Bool) -> String {
        queueColumn && queued && stored != "done" ? "queue" : stored
    }

    static func columnWord(_ column: String) -> String {
        switch column {
        case "prep": return "Prep"
        case "backlog", "ready": return "Backlog"
        case "queue": return "Queue"
        case "in_progress": return "In progress"
        case "done": return "Done"
        default: return column
        }
    }

    static func shown(count: Int, expanded: Bool) -> (rows: Int, more: Int) {
        if expanded || count <= cap { return (max(0, count), 0) }
        return (cap, count - cap)
    }

    /// Where the typed words stand in `text`, by the lists' own rule (case
    /// and accents ignored).
    static func ranges(query: String, in text: String) -> [Range<String.Index>] {
        let needle = ListSearch.needle(query)
        guard !needle.isEmpty else { return [] }
        var found: [Range<String.Index>] = []
        var from = text.startIndex
        while from < text.endIndex,
              let next = text.range(of: needle,
                                    options: [.caseInsensitive, .diacriticInsensitive],
                                    range: from..<text.endIndex, locale: .current),
              !next.isEmpty {
            found.append(next)
            from = next.upperBound
        }
        return found
    }
}
