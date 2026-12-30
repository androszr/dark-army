import AppKit
import SwiftUI

/// What the pointer is over during a drag. One slot, four kinds — so a
/// hover cannot be a column move and a dependency mark at once. Innermost
/// wins at drop time via `BoardState.takeDrop`, not via a platform promise.
/// `card` is the blocked-by gesture. `heading` is the row's pinned heading:
/// it resolves to the same move `column` does, but it is **its own value**,
/// because the heading and the row's tiles are two views writing one shared
/// slot, and `noteHover`'s ownership test (a leave clears the slot only
/// while it still holds the leaver's value) cannot tell a late leave from
/// one apart from an enter on the other when both write the same value —
/// dragging from the heading down into the row fired tiles-enter then
/// heading-leave, and the leave wiped the tint the tiles had just set.
enum BoardDropTarget: Equatable {
    case column(BoardColumn)
    case heading(BoardColumn)
    case gap(BoardColumn, beforeId: String)
    case card(String)

    /// The row a target sits in, whichever of its views the pointer is
    /// over — what both the heading and the tiles read to draw the row's
    /// tint, so hovering either lights the whole row as one target.
    var row: BoardColumn? {
        switch self {
        case .column(let column), .heading(let column):
            return column
        case .gap, .card:
            return nil
        }
    }
}

/// What a release does where the Queue column is concerned: the drop table as
/// one pure function. `column` is the row under the release
/// (`BoardColumn.holding` of the card under it, for a drop on a card).
enum BoardQueueDrop {
    enum Action: Equatable {
        /// Not this table's: the board's ordinary drop.
        case asToday
        /// Nothing happens.
        case nothing
        /// Trade places with the queued card it was released on.
        case move(onto: String)
        /// Out of the queue (`board_unqueue`); never a reorder, which would
        /// leave the card queued and look like a press that did nothing.
        case unqueue
        /// As a drop on In progress: the Start questions, then a start.
        case join
        case refuse(String)
    }

    static let refusal = "Only a card from Backlog or Prep can join the queue."

    /// `refusingRank` is why a trade is turned down while the board is
    /// sorted another way; nil trades.
    static func action(card: BoardCard, onto target: BoardCard?, column: BoardColumn,
                       supported: Bool, refusingRank: String? = nil) -> Action {
        guard supported else { return .asToday }
        if BoardColumn.holding(card, supported: true) == .queue {
            switch column {
            case .queue:
                guard let target, target.id != card.id,
                      BoardColumn.holding(target, supported: true) == .queue,
                      target.project == card.project, target.isScout == card.isScout,
                      target.queueReady != false, card.queueReady != false
                else { return .nothing }
                if let refusingRank { return .refuse(refusingRank) }
                return .move(onto: target.id)
            case .backlog: return .unqueue
            default: return .asToday
            }
        }
        guard column == .queue else { return .asToday }
        switch BoardColumn(rawValue: card.column) {
        case .backlog, .prep: return .join
        default: return .refuse(refusal)
        }
    }
}

/// A drop into In progress held back by the plan gate, waiting on the
/// confirmation dialog. An arm slot is the wrong shape for a drag — the
/// gesture is already released when the question arises, and `armed`'s whole
/// design is a first press aiming a second — so the move is *held* instead:
/// nothing was sent, the card visibly stays put (the daemon moves columns and
/// has not been asked), and confirm replays it through the same
/// drop-resolution code with the skip flag set.
struct PendingMove: Equatable {
    let cardId: String
    let column: String
    /// nil for a plain column drop; a gap drop carries its slot ("" appends).
    let beforeId: String?
    /// Whether confirming starts an assistant (launcher on) or merely moves
    /// the card (launcher off, which the dialog's button label says).
    let dispatches: Bool
    /// Which of the plan gate's two rungs raised this. `false` — the default,
    /// and every held-before-sending route — is "no plan at all"; `true` is
    /// "the approved plan has been edited since", which the dialog has to say
    /// in its own words, because confirming "Start without a plan" on a card
    /// that has one would be a button lying about what pressing it agrees to.
    var planChanged: Bool = false
    /// Whether confirming should spawn Dark Army's own terminal. Carried
    /// through the plan-gate dialog so START HERE does not fall back to
    /// the editor on the replay. Default false — every drop and ordinary
    /// Start leave the preference in charge.
    var ownTerminal: Bool = false
}


/// One row's view of the drag hover: the shared slot's value when it
/// concerns this row, else nil. `BoardRowRedraw` observes it, so a hover
/// step re-runs the row it lands in and no other (14 Nov 2026).
@MainActor final class BoardRowDrag: ObservableObject {
    @Published fileprivate(set) var target: BoardDropTarget?
}

/// The drag hover slot and its drop-time latch, moved off `BoardState` so a
/// hover step publishes nothing on the object every tile observes. Nothing
/// observes this object directly: `dropTarget` fans out to the per-row
/// `BoardRowDrag`s, writing one only when its value differs.
@MainActor final class BoardDragState: ObservableObject {
    /// The destination the pointer is currently over during a drag, so it can
    /// say so before the release rather than after. View state and nothing
    /// else — a drop is resolved against the snapshot, never against this.
    var dropTarget: BoardDropTarget? { didSet { fanOut() } }
    /// Kept when `isTargeted(false)` clears the highlight before the drop
    /// lands. Not published: it is a drop-time latch, not a draw.
    var lastDropTarget: BoardDropTarget?
    var dropHandled = false
    /// The card picked up, noted as its drag begins. For the words a column
    /// shows alone: a drop is resolved by its own payload.
    private(set) var carried: String?

    /// `id`, noted as the card in the hand: what `.draggable` is given.
    func carry(_ id: String) -> String {
        carried = id
        return id
    }
    /// The row a `.card` target was tagged with; fan-out bookkeeping only.
    private var dropTargetRow: BoardColumn?
    private let rows: [BoardColumn: BoardRowDrag]

    init() {
        var made: [BoardColumn: BoardRowDrag] = [:]
        for column in BoardColumn.allCases { made[column] = BoardRowDrag() }
        rows = made
    }

    func row(_ column: BoardColumn) -> BoardRowDrag { rows[column]! }

    private func concerns(_ column: BoardColumn) -> Bool {
        switch dropTarget {
        case .none: return false
        case .column(let c), .heading(let c), .gap(let c, _): return c == column
        case .card: return dropTargetRow == nil || dropTargetRow == column
        }
    }

    private func fanOut() {
        for column in BoardColumn.allCases {
            let next = concerns(column) ? dropTarget : nil
            let slot = row(column)
            // An equal @Published write still publishes.
            if slot.target != next { slot.target = next }
        }
    }

    func noteHover(_ target: BoardDropTarget, row: BoardColumn? = nil, hovering: Bool) {
        if case .card = target { dropTargetRow = row }
        if hovering {
            // A column stays targeted while the pointer is over a card or a
            // gap inside it, and that re-enter must not demote the inner
            // destination — otherwise a drop on a card becomes a column move.
            // Demote only while the *inner highlight is still up*. Once
            // `dropTarget` is nil the inner view has been left, and a column
            // enter is a real retarget (header / empty In progress), not a
            // leftover. Reading the latch here would freeze the last card
            // forever and turn "drop here to start" into a wait-on mark.
            // The heading is not in this test: it is the row's own sibling
            // view, pinned above the tiles and overlapping none of them, so
            // an enter there is always a retarget — and its own slot value
            // (`BoardDropTarget.heading`) is what keeps a late leave from it
            // out of the tiles' tint.
            if case .column = target {
                switch dropTarget {
                case .card, .gap: return
                default: break
                }
                // A leftover column enter after the drop was already consumed
                // must not start a second session. A new drag begins on a
                // card or a gap, not on the empty column.
                if dropHandled && lastDropTarget == nil { return }
            } else if lastDropTarget == nil {
                dropHandled = false
            }
            dropTarget = target
            lastDropTarget = target
        } else if dropTarget == target {
            // Highlight only. The latch has to survive until takeDrop —
            // SwiftUI clears hover before the drop lands, and nested
            // destinations are not inner-wins.
            dropTarget = nil
        }
    }

    func takeDrop(fallback: BoardDropTarget) -> BoardDropTarget? {
        if dropHandled { return nil }
        dropHandled = true
        let target = lastDropTarget ?? dropTarget ?? fallback
        lastDropTarget = nil
        dropTarget = nil
        return target
    }
}
