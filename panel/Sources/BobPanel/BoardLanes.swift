import AppKit
import SwiftUI

/// The board's columns, in the order work moves through them; on screen
/// they stand in `BoardColumnsRule.order`.
///
/// **Queue is a view, not a stored column**: it draws the cards whose
/// `queue_state` is queued (`holding`), whatever column the daemon stores
/// them in, and nothing ever sends `queue` as a column name.
///
/// **There was a fourth once before, and it was Ready.** It sat between Backlog
/// and In progress and meant "somebody has decided this should happen" — which
/// is what Backlog already means, so nobody could say which of the two a given
/// card belonged in, and the answer to "what is the difference?" was a
/// paragraph about dispatch mechanics rather than about work. What Ready was
/// actually doing was gating Start: a card had to be moved there first, and
/// that move was the deliberation. The gesture now carries that itself —
/// dragging a card into **In progress** starts the assistant it names — so the
/// column that existed to be a waiting room for a button is gone with the
/// button's ceremony.
///
/// **Prep is not Ready returned.** Ready had no verb of its own and no exit
/// but a hand; Prep has both — Refine dispatches a planning session onto the
/// card, and the plan that session attaches (`dark_army_attach_plan`) is what moves
/// the card out, into Backlog. So each pile answers a different one-line
/// question: Prep is "written down, not yet turned into a plan" (`planPath`
/// empty), Backlog is "planned, waiting to be picked up".
enum BoardColumn: String, CaseIterable, Identifiable {
    case prep, backlog, queue, inProgress = "in_progress", done

    var id: String { rawValue }

    var title: String {
        switch self {
        case .prep: return "Prep"
        case .backlog: return "Backlog"
        case .queue: return "Queue"
        case .inProgress: return "In progress"
        case .done: return "Done"
        }
    }

    /// The one line under an **empty** row's heading (UI audit B6, 6 Dec
    /// 2026): what fills the row, in the words of the button that does it.
    /// An occupied row explains itself and draws no caption. The phone copies
    /// these verbatim except In progress (`test_phone_theme_drift.py`).
    var caption: String {
        switch self {
        case .prep: return "Nothing to refine yet — new cards land here"
        case .backlog: return "Nothing planned yet — a refined card lands here"
        case .queue: return "Nothing is waiting — a card you start when every place is taken waits here"
        case .inProgress: return "Press Start, or drop a card here"
        case .done: return "Nothing finished yet"
        }
    }

    /// Whether landing here must forget the card's session.
    ///
    /// Backlog and Prep are columns a card is *started* from, and
    /// `dispatch.guard` refuses any card that still carries a `session_id`. A
    /// card put back here by a plain `board_update` keeps the id of the run
    /// that already ended and becomes permanently unstartable with nothing on
    /// screen able to undo it.
    /// See `BoardCardView.move(to:)`, which is the single place that acts on it.
    var clearsSessionLink: Bool {
        self == .backlog || self == .prep
    }

    /// The row a card is drawn in: Queue for a queued card where the daemon
    /// publishes the column (`Board.queueColumnSupported`), else its stored
    /// column.
    static func holding(_ card: BoardCard, supported: Bool) -> BoardColumn {
        if supported && card.isQueued && card.column != BoardColumn.done.rawValue {
            return .queue
        }
        return BoardColumn(rawValue: card.column) ?? .backlog
    }

    /// The columns as they stand on screen (`BoardColumnsRule.order`).
    static func displayed(for board: Board) -> [BoardColumn] {
        BoardColumnsRule.order.compactMap(BoardColumn.init(rawValue:))
            .filter { board.queueColumnSupported || $0 != .queue }
    }

    /// The rows a board has: no Queue row from a daemon that publishes no
    /// places, whose queued cards stay in Backlog and Prep.
    static func shown(for board: Board) -> [BoardColumn] {
        board.queueColumnSupported ? allCases : allCases.filter { $0 != .queue }
    }
}

/// What the board's search bar draws right now. Pure so the test target can
/// pin it without a view: the clear chip belongs to the text you typed and
/// to nothing else.
enum BoardSearchBar {
    struct Chrome: Equatable {
        var showClear: Bool
    }

    static func chrome(queryEmpty: Bool) -> Chrome {
        Chrome(showClear: !queryEmpty)
    }

    /// The chip's words. Bright and bordered, because the faint glyph it
    /// replaced was easy to miss.
    static let clearLabel = "× CLEAR"

    /// The cap that keeps the chip against the search box. A `TextField` in
    /// an `HStack` is width-greedy: uncapped, it carries the chip all the way
    /// to the divider and recreates the adjacency this bar exists to remove.
    static let fieldMaxWidth: CGFloat = 420
}
