import Foundation

// A board too big for one check-in (`docs/transport-contract.md`, *A board too
// big for one check-in*). The Mac sends waiting cards as short rows, and where
// even those do not all fit it says how many it kept, per project and stage.
// What a short row is filled from and the words for a missing card are decided
// here; how many are missing is `Board.missing`; the screens only draw them.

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
        // A row that waits carries its own, newer line.
        if row.dependencyLine.isEmpty { out.dependencyLine = listed.dependencyLine }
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
