import Foundation

/// The cards the board draws, per row, worked out once per redraw.
///
/// `BoardView` used to ask each row's question — `board.cards(in:)`, the
/// project filter, the search, the column's order — from the empty test, the
/// four headings and the four tile grids: up to twelve full filter-and-sort
/// passes per body. This is the one pass, and it reads nothing but the board
/// and `BoardState`'s filter and query, so it is a plain testable value.
struct BoardVisible: Equatable {
    /// Whether a tray spanning `top` to `bottom` is drawn: it reaches into the
    /// viewport or the screenful on either side of it, so a scroll meets lines
    /// already there.
    static func near(top: CGFloat, bottom: CGFloat,
                     seenTop: CGFloat, seenBottom: CGFloat) -> Bool {
        let margin = max(0, seenBottom - seenTop)
        return bottom >= seenTop - margin && top <= seenBottom + margin
    }

    /// Every row's cards, in the column's order (`cardOrder`), after the
    /// project filter and the search. Folding is not applied here — that is
    /// `BoardState.rowFolded`'s, and a folded row still has its cards.
    var byColumn: [BoardColumn: [BoardCard]] = [:]
    /// Every epic's name by id, read once for the pass.
    var epicTitles: [String: String] = [:]
    /// Whether any row has a card to draw.
    var anyVisible = false
    /// Whether the project filter or the search is narrowing the board —
    /// the one condition under which the store-wide Done count stops being
    /// the number the Done heading should say.
    var narrowed = false

    /// How many cards the whole board shows.
    var total: Int { byColumn.values.reduce(0) { $0 + $1.count } }

    /// One row's cards; empty for a row with none.
    func cards(_ column: BoardColumn) -> [BoardCard] {
        byColumn[column] ?? []
    }

    /// How many tiles a long row draws before it offers the rest.
    static let rowTileCap = 24

    /// The part of a row's cards the board draws, and how many it holds
    /// back. A row past `rowTileCap` draws its first `rowTileCap` — the top
    /// of the column's order, which is the importance order — and says how
    /// many more there are, so a 63-card Prep is not 63 tiles laid out,
    /// measured and re-estimated on every scroll (28 Sep 2026). Done is never
    /// held back: its heading, its archive and its bulk clear already speak
    /// for a bounded preview. A search draws everything — a reveal is a
    /// search, and a match held back is a match that is not there — and so
    /// does a row the person opened in full.
    static func shown(_ cards: [BoardCard], column: BoardColumn,
                      expanded: Bool, searching: Bool) -> (cards: [BoardCard], held: Int) {
        guard column != .done, !expanded, !searching,
              cards.count > rowTileCap else { return (cards, 0) }
        return (Array(cards.prefix(rowTileCap)), cards.count - rowTileCap)
    }

    /// The number a row's heading says, or nil when it cannot yet be known.
    ///
    /// Prep, Backlog and In progress arrive whole on every frame, so their
    /// heading is simply the row's visible cards. Done does not: the frame
    /// carries a bounded preview and the rest is `DoneArchive`'s. With
    /// nothing narrowing the board the heading is the store's own count,
    /// complete before the archive lands. Under a project filter or a search
    /// that count is every project's pile — the heading that read 47 on a
    /// project holding 3 — so it counts the visible Done cards instead, and
    /// only once the archive is in hand: counted off the preview it would
    /// be a smaller wrong number, so until then it says nothing.
    func headingCount(_ column: BoardColumn, storeDone: Int,
                      archiveReady: Bool) -> Int? {
        guard column == .done else { return cards(column).count }
        guard narrowed else { return storeDone }
        return archiveReady ? cards(.done).count : nil
    }

    /// The order in the column is the priority, unless the person sorts the
    /// board another way (`BoardSort`; `memos` holds each column's last
    /// answer). Project still *filters*; it does not regroup.
    @MainActor
    static func compute(board: Board, state: BoardState,
                        waiting: Set<String> = [],
                        memos: [BoardColumn: BoardSort.Memo] = [:]) -> BoardVisible {
        var out = BoardVisible()
        out.epicTitles = Dictionary(board.epics.map { ($0.id, $0.title) },
                                    uniquingKeysWith: { first, _ in first })
        out.narrowed = !state.projectFilter.isEmpty
            || !state.facets.isEmpty || !state.goalFilter.isEmpty
            || !state.query.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        // A card that reached the remote has moved on to Live
        // (`board.live.off_done`): Done's rows leave it out.
        let offDone = Set(board.live.offDone)
        // A queued card is in Queue only, where the daemon publishes it.
        let queueShown = board.queueColumnSupported
        let projects = Dictionary(board.projectNames.enumerated().map { ($1, $0) },
                                  uniquingKeysWith: { first, _ in first })
        for column in BoardColumn.shown(for: board) {
            // A tick never reorders the row. Ticked cards used to lead the
            // selecting row, and every tick moved the card just clicked to
            // the top of Prep — out from under the pointer, off the screen
            // the person was reading (28 Sep 2026). The batch control's
            // count says what is gathered; the tiles stay where they were.
            let held = column == .queue
                ? board.cards.filter { BoardColumn.holding($0, supported: true) == .queue }
                : board.cards(in: column.rawValue)
                    .filter { !queueShown || BoardColumn.holding($0, supported: true) != .queue }
            var cards = held
                .filter { column != .done || !offDone.contains($0.id) }
                .filter { state.showsProject($0.project) }
                .filter { state.keepsFacets($0) }
                .filter { state.matches($0) }
                .sorted { a, b in
                    column == .queue
                        ? queueOrder(a, b, projects: projects)
                        : cardOrder(a, b, column: column)
                }
            if !state.ranksByHand {
                cards = sorted(cards, column: column, state: state,
                               epicTitles: out.epicTitles,
                               memo: memos[column] ?? BoardSort.Memo())
            }
            // What waits for the person stands first; never in Queue, whose
            // places are the daemon's, nor in Done, which stands in
            // the rule's bands (`CardStateRule.doneOrder`), an unacknowledged
            // close still leading inside its band.
            switch column {
            case .queue: out.byColumn[column] = cards
            case .done:
                out.byColumn[column] = CardStateRule.doneOrder(cards) {
                    CardStateRule.read($0, facts: CardStateFacts(), now: 0)
                }.map(\.card)
            default:
                out.byColumn[column] = waiting.isEmpty ? cards
                    : arranged(cards, BoardStageRule.order(cards.map(\.id), waiting: waiting))
            }
            if !cards.isEmpty { out.anyVisible = true }
        }
        return out
    }

    /// The sorts run since a test last set it to nothing.
    @MainActor static var sortsRun = 0

    /// One column, `cards` in the board's own order, sorted the person's
    /// way. The Queue stays grouped by project, its projects where they
    /// were; in Done an unread close still leads.
    @MainActor
    private static func sorted(_ cards: [BoardCard], column: BoardColumn,
                               state: BoardState, epicTitles: [String: String],
                               memo: BoardSort.Memo) -> [BoardCard] {
        let keys = cards.map { card -> BoardSort.Card in
            let title = epicTitles[card.epicId]
            return BoardSort.Card(id: card.id, title: card.title,
                                  epic: title == nil ? "" : card.epicId,
                                  epicTitle: title ?? "", project: card.project,
                                  score: card.priorityValue, addedAt: card.createdAt)
        }
        let ran = memo.sorts
        let out = arranged(cards, memo.order(keys, by: state.sort, turned: state.sortTurned))
        sortsRun += memo.sorts - ran
        switch column {
        case .queue:
            var groups: [String: [BoardCard]] = [:]
            for card in out { groups[card.project, default: []].append(card) }
            return BoardQueueRow.groups(cards).flatMap { groups[$0] ?? [] }
        case .done:
            return out.filter(\.awaitsReview) + out.filter { !$0.awaitsReview }
        default:
            return out
        }
    }

    /// `cards` in the order of `ids`.
    static func arranged(_ cards: [BoardCard], _ ids: [String]) -> [BoardCard] {
        let byId = Dictionary(cards.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        return ids.compactMap { byId[$0] }
    }

    /// Queue's order, top to bottom: by project in the board's order, highest
    /// place first, so the next card is the lowest. Never `cardOrder`, and the
    /// places are the daemon's, never renumbered under a filter.
    static func queueOrder(_ a: BoardCard, _ b: BoardCard,
                           projects: [String: Int]) -> Bool {
        let x = projects[a.project] ?? Int.max
        let y = projects[b.project] ?? Int.max
        if x != y { return x < y }
        if a.project != b.project { return a.project < b.project }
        let p = a.queuePlace ?? Int.max
        let q = b.queuePlace ?? Int.max
        return p != q ? p > q : a.id < b.id
    }

    /// The column's order as one testable term. In `.done` an unacknowledged
    /// agent close leads — a "FINISHED · REVIEW" banner that could scroll
    /// below the fold is a banner that can be missed, which is the failure it
    /// exists to prevent — and that clause stays **first**, above every
    /// number: a high-priority Done card ahead of an unacknowledged agent
    /// close would reintroduce exactly that failure.
    ///
    /// Then the importance number, highest first, which is the store's own
    /// first ordering term restated so the two cannot disagree.
    /// `priorityValue` folds `""` and `"0"` together exactly as SQLite's
    /// `CAST(priority AS INTEGER)` does, so an unscored card sits with the
    /// zeroes at the bottom of its column.
    ///
    /// Then the ordinary terms, byte-identical to what they were: `position`,
    /// then `createdAt` (the tie-break for cards a daemon that predates
    /// `position` still sends at 0), then `id`, because Swift's sort promises
    /// no stability. A drag therefore still decides the order between cards
    /// that share a number, and only between those.
    static func cardOrder(_ a: BoardCard, _ b: BoardCard,
                          column: BoardColumn) -> Bool {
        if column == .done && a.awaitsReview != b.awaitsReview {
            return a.awaitsReview
        }
        if a.priorityValue != b.priorityValue {
            return a.priorityValue > b.priorityValue
        }
        if a.position != b.position { return a.position < b.position }
        if a.createdAt != b.createdAt { return a.createdAt < b.createdAt }
        return a.id < b.id
    }

    /// Where `BoardView` keeps the pass its `body` just made, for the row
    /// functions to read. Those functions' signatures are pinned
    /// (`test_board_rows.py`), so the value cannot ride in as a parameter; a
    /// reference the view holds, written at the top of every `body` and read
    /// by the rows that body builds, carries it instead. Never observed and
    /// never a source of truth: it holds exactly what `compute` returned for
    /// the redraw in progress.
    ///
    /// It also remembers what the pass was made from, so the up-to-nine
    /// callers of one redraw (`body` and each `BoardRowRedraw`) pay for one
    /// filter-and-sort, and a redraw that changed none of the pass's inputs
    /// — a tick, an arm, a hover, a card window opening — pays for none.
    @MainActor
    final class Slot {
        var value = BoardVisible()
        private var inputs: Inputs?
        /// Each column's last sort.
        private let memos = Dictionary(uniqueKeysWithValues: BoardColumn.allCases.map {
            ($0, BoardSort.Memo())
        })
        /// The sorts actually run.
        var sorts: Int { memos.values.reduce(0) { $0 + $1.sorts } }

        /// Whether the drawn order is not the live one (`BoardStageRule.steady`).
        private(set) var heldBack = false
        private var readFrom: (board: Board, rows: [String: FleetRow])?

        /// The cards whose own state waits for the person, and Done's that are
        /// finished with, worked out again only when the board or the fleet
        /// rows changed.
        private func read(_ board: Board, rows: [String: FleetRow], into state: BoardState) {
            if let from = readFrom, from.board == board, from.rows == rows { return }
            readFrom = (board, rows)
            var waiting = Set<String>()
            var finished = Set<String>()
            let chrome = BoardChrome(board)
            for card in board.cards {
                let now = CardStateRule.read(
                    card, facts: BoardTileFacts.stateFacts(
                        card: card, board: board, row: { rows[$0] }, rowsAt: 0),
                    now: 0)
                if now.waitsOnPerson { waiting.insert(card.id) }
                // A card that still offers a button is not finished with.
                if card.column == BoardColumn.done.rawValue,
                   CardMainVerb.of(card, board: chrome) == nil,
                   BoardDoneTail.finishedWith(now.kind, waits: now.waitsOnPerson,
                                              unread: card.awaitsReview) {
                    finished.insert(card.id)
                }
            }
            state.waitingCards = waiting
            state.finishedCards = finished
        }

        /// What `compute` reads, and nothing else.
        struct Inputs: Equatable {
            let board: Board
            let waiting: Set<String>
            let projectFilter: Set<String>
            let facets: BoardFacets.Selection
            let goal: String
            let query: String
            let sort: BoardSort
            let sortTurned: Bool
        }

        /// `compute`'s answer for this board and state, reusing the last one
        /// when its inputs are unchanged. `hold` keeps the order on screen.
        func refresh(board: Board, state: BoardState, rows: [String: FleetRow] = [:],
                     hold: Bool = false) {
            read(board, rows: rows, into: state)
            let waits = state.waitingCards
            let now = Inputs(board: board, waiting: waits, projectFilter: state.projectFilter,
                             facets: state.facets, goal: state.goalFilter,
                             query: state.query, sort: state.sort,
                             sortTurned: state.sortTurned)
            guard now != inputs || (heldBack && !hold) else { return }
            var next = BoardVisible.compute(board: board, state: state, waiting: waits,
                                            memos: memos)
            heldBack = false
            if hold, let was = inputs, was.projectFilter == now.projectFilter,
               was.facets == now.facets, was.goal == now.goal, was.query == now.query,
               was.sort == now.sort, was.sortTurned == now.sortTurned {
                for (column, cards) in next.byColumn where column != .queue {
                    let live = cards.map(\.id)
                    let kept = BoardStageRule.steady(live, held: value.cards(column).map(\.id))
                    if kept != live {
                        next.byColumn[column] = BoardVisible.arranged(cards, kept)
                        heldBack = true
                    }
                }
            }
            inputs = now
            value = next
        }
    }
}

/// How one row stands: what waits for the person, then its epics and the
/// loose cards. The tiles and the arrow keys read the same one.
struct BoardRowPlan {
    var first: [String] = []
    var sections: [BoardEpics.Section] = []

    init(_ cards: [BoardCard], waiting: Set<String>, epicIds: Set<String>, grouped: Bool) {
        first = cards.map(\.id).filter(waiting.contains)
        let rest = cards.filter { !waiting.contains($0.id) }
        sections = grouped
            ? BoardEpics.sections(rest.map {
                BoardEpics.Member(id: $0.id, epic: $0.epicId, rank: BoardEpics.rank($0.epicRank))
            }, known: epicIds)
            : [.loose(rest.map(\.id))]
    }

    /// Whether the loose cards stand under a heading of their own.
    var looseHeaded: Bool { BoardEpics.hasEpics(sections) }

    /// The cards with a tile, top first: a folded group's have none.
    func drawn(column: BoardColumn, folds: Set<String>, searching: Bool) -> [String] {
        func folded(_ key: String) -> Bool {
            BoardEpics.drawnFolded(key, folds: folds, searching: searching)
        }
        var out = first
        for section in sections {
            switch section {
            case .loose(let ids):
                if !looseHeaded || !folded(BoardEpics.looseKey(column.rawValue)) { out += ids }
            case .epic(let id, let ids):
                if !folded(id) { out += ids }
            }
        }
        return out
    }
}
