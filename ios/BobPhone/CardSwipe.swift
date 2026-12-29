import Foundation

/// The Board tab's sideways swipe: the next step a card offers, and the
/// arithmetic of a row that slides two ways. Every rule here is the card
/// screen's own (`PhoneCardDetailView`), moved or read, never copied:
/// `canStart` is the card screen's Start gate, read by both surfaces, and
/// `primary` is the two arms of `CardSections.nextAction` this view can reach,
/// pinned equal to it and to the Mac's `CardActionWeight.primary`
/// (`host/tests/test_phone_card_swipe.py`). What each stage offers on each
/// side is `BoardStageRule`; its verb words are `CardVerbWords`.
///
/// Foundation only, so `swiftc` can run it from the host suite.
/// Contract: `docs/phone-contract.md`, *The Board shows one stage at a time*.
enum PhoneCardSwipe {
    /// The card screen's Start gate, moved verbatim so the screen and the
    /// swipe read one rule. `isBusy` is inlined: a Start or a Refine already
    /// dispatching or live.
    static func canStart(card: BoardCard, dispatchEnabled: Bool) -> Bool {
        dispatchEnabled
            && (card.column == "prep" || card.column == "backlog")
            && !card.tool.isEmpty
            && card.queueState != "queued"
            && card.sessionId.isEmpty
            && card.linkState != "dispatching"
            && card.linkState != "live"
            && card.refineState != "dispatching"
            && card.refineState != "live"
            // A card waiting its turn in a batch, or dragged out of the
            // line, is started by the batch or by Leave batch on the Mac,
            // not by this button. The Mac refuses a press made off a stale
            // picture with its batch-waiting refusal, which arrives on the
            // receipt and is drawn as any other refusal.
            && !card.holdsBatchMark
    }

    /// The one verb the first button offers.
    enum Primary: Equatable {
        case refine
        case start
        /// A Done card's Review & merge (`board_review_merge`).
        case reviewMerge
        /// A Done card whose merge stopped on a conflict or failed checks,
        /// with no Fix helper at work: Fix (`board_merge_fix`) is the next
        /// step, ahead of Review & merge.
        case fix
        /// A waiting Done card the Mac offers Do next on (`board_queue_move`,
        /// `before_id` `"first"`).
        case mergeNext
        /// A Done card whose branch is already merged, with neither verb
        /// above left: the left side offers Clear.
        case finish
    }

    static let fixShort = "Fix"
    static let fixSpoken = "Fix the merge"

    /// Whether a Done card offers Review & merge is `CardMerge.reviewMergeOffered`
    /// (the Mac's own fact; a manual check still open does not hide it).
    static let reviewMergeLabel = "Review & merge"
    static let reviewMergeShort = "Review & merge"
    static let reviewMergeSpoken = "Review and merge"

    /// Clear on a Done card: the branch is merged, so nothing is left to do
    /// with the card but close its terminal and take it off the board.
    static func finishOffered(column: String, mergeState: String) -> Bool {
        column == "done" && mergeState == "merged"
    }

    /// Prep: Refine when the card may be refined, else Start when it may be
    /// started; Backlog: Start when it may be started; Done: Fix, else Review &
    /// merge where the Mac offers it, else Do next, else Clear on a merged
    /// card; nil elsewhere.
    static func primary(column: String, canRefine: Bool, canStart: Bool,
                        reviewMerge: Bool = false, fix: Bool = false,
                        finish: Bool = false, mergeNext: Bool = false) -> Primary? {
        switch column {
        case "done":
            if fix { return .fix }
            if reviewMerge { return .reviewMerge }
            if mergeNext { return .mergeNext }
            return finish ? .finish : nil
        case "prep":
            if canRefine { return .refine }
            return canStart ? .start : nil
        case "backlog":
            return canStart ? .start : nil
        default:
            return nil
        }
    }

    /// Mark as done, the one write the card screen and the Board send:
    /// where the run is over and still bound the terminal is closed first
    /// (`close_terminal` with `by_person`), else it is the plain move.
    static func doneWrite(card: BoardCard, closes: Bool)
        -> (action: String, fields: [String: String]) {
        if closes && card.linkState == "live" && !card.sessionId.isEmpty {
            return (PhoneActions.closeTerminal,
                    ["session_id": card.sessionId, "by_person": "1"])
        }
        return (PhoneActions.boardUpdate, ["card_id": card.id, "column_name": "done"])
    }

    // MARK: - Words

    static let startLabel = "Start"

    /// The armed face of a verb: the same word as a question.
    static func armedLabel(_ label: String) -> String { label + "?" }

    // MARK: - The slide

    /// The side a row is open on: `next` is uncovered by a swipe to the
    /// right and stands at the leading edge, `rest` by a swipe to the left.
    enum Side: Equatable { case next, rest }

    /// How far a drag travels before it counts as a drag, so a tap never
    /// registers as one.
    static let minimumDrag: CGFloat = 20
    /// How far past rest a drag must travel to open or close the row.
    static let revealTravel: CGFloat = 56
    /// The width of one button under a card.
    static let buttonWidth: CGFloat = 92
    /// A flick this fast (points a second) opens or shuts the row whatever
    /// its travel, the way the system's own swipe rows answer a quick swipe.
    static let flickSpeed: CGFloat = 300

    /// A drag that moves more sideways than up or down is a swipe; the rest
    /// belongs to the scroll view.
    static func dominantHorizontal(dx: CGFloat, dy: CGFloat) -> Bool {
        abs(dx) > abs(dy)
    }

    /// Where the card sits during a drag: its rest place plus the finger's
    /// travel, never past a side's buttons. A side with nothing in it has
    /// width 0, so the card does not move that way.
    static func offset(forTranslation translation: CGFloat, open: Side?,
                       next: CGFloat, rest: CGFloat) -> CGFloat {
        let at: CGFloat = open == .next ? next : open == .rest ? -rest : 0
        return min(next, max(-rest, at + translation))
    }

    /// The side open when the finger lifts. It only opens or shuts: a full
    /// swipe fires nothing, and one drag never jumps from one side to the
    /// other.
    static func openAfter(translation: CGFloat, velocity: CGFloat = 0,
                          open: Side?) -> Side? {
        let flickRight = velocity >= flickSpeed && translation > 0
        let flickLeft = velocity <= -flickSpeed && translation < 0
        let right = flickRight || (!flickLeft && translation >= revealTravel)
        let left = flickLeft || (!flickRight && translation <= -revealTravel)
        switch open {
        case nil: return right ? .next : left ? .rest : nil
        case .next: return left ? nil : .next
        case .rest: return right ? nil : .rest
        }
    }
}
