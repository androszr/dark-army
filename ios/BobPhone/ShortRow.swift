import Foundation

// A board too big for one check-in (`docs/transport-contract.md`, *A board too
// big for one check-in*). The Mac sends waiting cards as short rows, and where
// even those do not all fit it says how many it kept, per project and stage.
// What a short row is filled from, how many cards are missing and the words
// for it are decided here; the screens only draw them.

/// One page of the sealed `open_cards` read.
struct OpenCardsPage: Decodable {
    var available = false
    var token = ""
    var cards: [BoardCard] = []
    var nextOffset: Int?

    enum CodingKeys: String, CodingKey {
        case available, token, cards
        case nextOffset = "next_offset"
    }

    init(from decoder: Decoder) throws {
        try AreaWireFields.validate(decoder)
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        token = c.value(.token, "")
        cards = c.value(.cards, [])
        nextOffset = c.maybe(.nextOffset)
    }
}

/// How many cards of one stage the Mac holds and this phone does not.
enum CardsMissing: Equatable {
    case none
    case cards(Int)
    /// Some are missing and an older Mac cannot say how many are this
    /// project's.
    case unknown

    var count: Int {
        if case .cards(let count) = self { return count }
        return 0
    }
}

enum ShortRow {
    /// The Mac clips a long text at 400 characters, never to nothing, so the
    /// pair can only be a short row.
    static func isShort(_ card: BoardCard) -> Bool {
        card.promptTruncated && card.prompt.isEmpty
    }

    /// A short row with what the check-in left off it, from the Mac's own full
    /// row. Exactly those fields: everything else in `row` is newer.
    static func completed(_ row: BoardCard, with listed: BoardCard) -> BoardCard {
        guard isShort(row), row.id == listed.id else { return row }
        var out = row
        out.prompt = listed.prompt
        out.summary = listed.summary
        out.summaryTruncated = listed.summaryTruncated
        out.workflow = listed.workflow
        out.agentTrail = listed.agentTrail
        out.crew = listed.crew
        out.dependents = listed.dependents
        out.dependentsLine = listed.dependentsLine
        out.dependencyLine = listed.dependencyLine
        out.blockedBy = listed.blockedBy
        out.issue = listed.issue
        out.runFigures = listed.runFigures
        out.runHealth = listed.runHealth
        out.workRecord = listed.workRecord
        out.accountLine = listed.accountLine
        out.refineSessionId = listed.refineSessionId
        out.runActive = listed.runActive
        out.workActive = listed.workActive
        out.author = listed.author
        out.createdAt = listed.createdAt
        return out
    }

    /// The line that closes a stage with cards missing, "" with none.
    static func line(_ stage: String, _ missing: CardsMissing) -> String {
        switch missing {
        case .none: return ""
        case .unknown: return "Some \(stage) cards are not here yet"
        case .cards(let count):
            return count == 1 ? "1 more \(stage) card is not here yet"
                : "\(count) more \(stage) cards are not here yet"
        }
    }

    /// A stage's number as it is drawn: "12", or "12+" where more are known
    /// to exist and nobody can say how many.
    static func number(_ count: Int, _ missing: CardsMissing) -> String {
        missing == .unknown ? "\(count)+" : "\(count)"
    }
}

extension Board {
    /// The cards of one stored column the Mac holds and this phone does not,
    /// `project` "" for all of them. Queue and In progress always arrive.
    func missing(in column: String, project: String) -> CardsMissing {
        func short(_ count: Int) -> CardsMissing { count > 0 ? .cards(count) : .none }
        let all = (counts[column] ?? 0) - cards(in: column).count
        switch column {
        case "done":
            if project.isEmpty { return short(all) }
            guard !doneScopes.isEmpty else { return all > 0 ? .unknown : .none }
            let held = cards.filter { $0.column == column && $0.project == project }.count
            let there = doneScopes.filter { $0.project == project }
                .reduce(0) { $0 + $1.count }
            return short(min(all, there - held))
        case "prep", "backlog":
            guard cardsWithheld > 0 else { return .none }
            guard !leftOut.token.isEmpty else {
                // An older Mac says only how many are missing in all.
                return project.isEmpty ? short(all) : (all > 0 ? .unknown : .none)
            }
            return short(leftOut.counts.reduce(0) { sum, one in
                guard project.isEmpty || one.key == project else { return sum }
                let here = leftOutHere[one.key]?[column] ?? 0
                return sum + max(0, (one.value[column] ?? 0) - here)
            })
        default:
            return .none
        }
    }

    /// Whether any card of the board has not reached this phone.
    var isMissingCards: Bool {
        ["prep", "backlog", "done"].contains { missing(in: $0, project: "") != .none }
    }

    /// The project of every open card not here yet, once per card, for the
    /// project row's numbers.
    var missingOpenProjects: [String] {
        guard cardsWithheld > 0 else { return [] }
        return leftOut.counts.keys.flatMap { name in
            Array(repeating: name, count: missing(in: "prep", project: name).count
                    + missing(in: "backlog", project: name).count)
        }
    }
}
