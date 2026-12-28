import Foundation

/// What several cards can do together, and which of them can.
///
/// **Keyed on the column, not on the verb.** Prep plans several cards in one
/// session (`board_refine_batch`); Backlog starts several planned cards in
/// one session, worked one at a time (`board_start_batch`); Done sends each
/// card to Review & merge, whatever its project. Queue and In progress have
/// no step for several.
///
/// Foundation only, so the whole rule is a table in `RowSelectionTests`. The
/// daemon re-checks every term against the store at the moment of the press.
enum RowSelection {
    /// A batch is at least two cards: one card is the row's ordinary verb.
    static let minimum = 2

    /// The one step several cards of a column share.
    enum Step: String {
        case plan, start, merge

        /// "Plan 3 together".
        func words(_ count: Int) -> String {
            switch self {
            case .plan: return "Plan \(count) together"
            case .start: return "Start \(count) together"
            case .merge: return "Merge \(count)"
            }
        }

        /// VoiceOver's explanations: *Select…*, the step itself and a tick box.
        var selectHint: String {
            switch self {
            case .plan: return "Tick several cards and plan them in one session"
            case .start: return "Tick several planned cards and start them in one session"
            case .merge: return "Tick several finished cards and merge them together"
            }
        }

        var hint: String {
            switch self {
            case .plan:
                return "One planning session for every ticked card; each still gets its own plan"
            case .start:
                return "One session for every ticked card, worked one at a time; "
                    + "each still closes as its own card"
            case .merge: return "Every ticked card is reviewed and merged as its own card"
            }
        }

        var tickHint: String { "Ticks this card to \(rawValue) with the others" }

        /// What the held press says while it can be taken back.
        func held(_ count: Int) -> String {
            switch self {
            case .plan: return "Planning \(count) cards"
            case .start: return "Starting \(count) cards"
            case .merge: return "Reviewing and merging \(count) cards"
            }
        }

        var undo: UndoAction {
            switch self {
            case .plan: return .plan
            case .start: return .start
            case .merge: return .merge
            }
        }
    }

    /// Whether this card can take its column's step for several.
    ///
    /// `.prep` is today's Refine button, term for term — the card's own
    /// button delegates here, so the two can never disagree about a card.
    static func tickable(_ column: BoardColumn, card: BoardCard,
                         chrome: BoardChrome) -> Bool {
        switch column {
        case .prep:
            return chrome.dispatchEnabled
                && card.column == BoardColumn.prep.rawValue
                && card.planPath.isEmpty
                && !card.isScout
                && !card.isRefining
                && card.sessionId.isEmpty
                && !card.isDispatching
        case .backlog:
            // Start's own terms plus what a batch needs: a plan (the batch
            // asks no plan-gate confirmation), not a scout, not queued and
            // not already waiting in another batch.
            return chrome.dispatchEnabled
                && card.column == BoardColumn.backlog.rawValue
                && !card.planPath.isEmpty
                && !card.isScout
                && !card.tool.isEmpty
                && card.sessionId.isEmpty
                && !card.isDispatching
                && !card.isRefining
                && card.queueState.isEmpty
                && card.batch == nil
        case .done:
            return chrome.dispatchEnabled && !ReviewMergeAll.ids([card]).isEmpty
        case .queue, .inProgress:
            return false
        }
    }

    static func step(_ column: BoardColumn) -> Step? {
        switch column {
        case .prep: return .plan
        case .backlog: return .start
        case .done: return .merge
        case .queue, .inProgress: return nil
        }
    }

    /// The step these cards share, the ones that can take it, and otherwise
    /// why there is none.
    static func shared(_ cards: [BoardCard], chrome: BoardChrome,
                       supported: Bool) -> (step: Step?, ids: [String], why: String) {
        guard cards.count >= minimum else { return (nil, [], "Choose at least two cards") }
        let none = "These cards have no next step in common"
        let columns = Set(cards.map { BoardColumn.holding($0, supported: supported) })
        guard columns.count == 1, let column = columns.first, let step = step(column)
        else { return (nil, [], none) }
        let fit = cards.filter { tickable(column, card: $0, chrome: chrome) }
        guard fit.count >= minimum else { return (nil, [], none) }
        // One session works in one folder; a merge is each card's own.
        if step != .merge, Set(fit.map(\.root)).count > 1 {
            return (nil, [], "Choose cards of one project")
        }
        return (step, fit.map(\.id), "")
    }

    /// Whether a column offers Select: a step, and at least `minimum` cards
    /// that could take it now.
    static func offersSelect(_ column: BoardColumn, cards: [BoardCard],
                             chrome: BoardChrome) -> Bool {
        cards.filter { tickable(column, card: $0, chrome: chrome) }.count
            >= minimum
    }
}
