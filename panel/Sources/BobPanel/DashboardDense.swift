import Foundation

/// The dense dashboard's own rules: the sizes its fold is budgeted on, the
/// five cells of the strip and the three lists beside the Map. Foundation
/// only, nothing drawn (`DashboardStack`, `DashboardView`), table-tested in
/// `DashboardDenseTests`. Every figure is one the daemon or an existing rule
/// already worked out.
enum DashboardDense {
    // MARK: - the fold (1440×900, the Chief's column at its default)

    static let stripHeight: CGFloat = 56
    static let mapMinWidth: CGFloat = 400
    static let stackWidth: CGFloat = 408
    /// The least the machine and using-this-Mac boxes are drawn at.
    static let boxMinWidth: CGFloat = 240
    /// The square a row's icon button is drawn in.
    static let verbBox: CGFloat = 24
    /// The least a strip cell is drawn at before the strip takes two lines.
    static let cellMinWidth: CGFloat = 150
    static let rowGap: CGFloat = 12
    static let pagePad: CGFloat = 16
    /// What the fold gives the band: its head line and a question with three
    /// answers. A budget, never a frame.
    static let bandHeight: CGFloat = 360
    /// A budget the tests check, never a frame on the Map or the stack.
    static let mainRowHeight: CGFloat = 576
    static let bottomRowHeight: CGFloat = 236
    static let foldBudget: CGFloat = 868

    // MARK: - the bottom row

    /// The least width of the machine box in two thirds: sixty
    /// blocks a pointer can tell apart.
    static let machineMinWidth: CGFloat = 480

    /// The least the bottom row is set out side by side at: both the machine
    /// box's two thirds and the one third left hold their own least width.
    static var thirdsMinWidth: CGFloat {
        max((3 * machineMinWidth + rowGap) / 2, 3 * boxMinWidth + 2 * rowGap)
    }

    /// The bottom row in three equal parts: the machine box takes two of
    /// them and the gap between them, using this Mac the third.
    static func thirds(_ width: CGFloat) -> (machine: CGFloat, third: CGFloat) {
        let third = (width - 2 * rowGap) / 3
        return (2 * third + rowGap, third)
    }

    // MARK: - the strip

    struct Cell: Equatable {
        enum Kind: String { case needs, working, review, spend, machine }
        let kind: Kind
        let label: String
        let value: String
        /// A fixed short form, at most 24 characters.
        let subtitle: String
        let tone: DashboardRules.IconTone
        /// "all projects" on a cell with no project dimension while the rail
        /// narrows the page.
        var tag: String? = nil
        /// The spend cell's days, oldest first.
        var bars: [Double] = []
    }

    static func cells(waiting: Int, elsewhere: Int, anyWaiting: Bool, sessions: Int,
                      helpers: Int, review: Int, spend: DashboardRules.Spend,
                      gauges: [DashboardRules.Gauge], narrowed: Bool) -> [Cell] {
        let tag: String? = narrowed ? "all projects" : nil
        func gauge(_ label: String) -> String {
            gauges.first { $0.label == label }?.value ?? "—"
        }
        let cpuHot = gauges.first { $0.label == "cpu" }?.hot ?? false
        // The figure is the whole count, the one the toolbar says; the line
        // says how much of it is outside the projects shown.
        let needs = elsewhere > 0 ? "\(elsewhere) elsewhere"
            : waiting > 0 ? "› Next" : "nothing waiting"
        // The figure is one day's (or the live sessions'), never the
        // sparkline's total. While today's records are unread, or nothing is
        // composed yet, the tile says so instead.
        let spendLine = spend.line == "still counting" ? spend.line
            : spend.empty ? "not measured yet" : spend.live ? "live only"
            : spend.bars.count > 1 ? "today · \(spend.bars.count)d" : "today"
        // Two large counts take the shorter noun: the cell is narrower beside
        // the sidebar than it was beside the old rail.
        let noun = sessions > 9 && helpers > 9 ? "run" : "session"
        let working = "\(sessions) \(noun)\(sessions == 1 ? "" : "s") · "
            + "\(helpers) helper\(helpers == 1 ? "" : "s")"
        return [
            // Amber while anything waits anywhere: a scope never makes a
            // waiting person look calm.
            Cell(kind: .needs, label: "NEEDS YOU", value: "\(waiting + elsewhere)",
                 subtitle: needs,
                 tone: DashboardRules.tone(warn: anyWaiting, empty: !anyWaiting)),
            Cell(kind: .working, label: "WORKING", value: "\(sessions + helpers)",
                 subtitle: working,
                 tone: DashboardRules.tone(warn: false, empty: sessions + helpers == 0)),
            Cell(kind: .review, label: "TO REVIEW", value: "\(review)",
                 subtitle: review > 0 ? "› Review & merge" : "nothing to review",
                 tone: DashboardRules.tone(warn: review > 0, empty: review == 0)),
            Cell(kind: .spend, label: "SPEND", value: spend.value, subtitle: spendLine,
                 tone: DashboardRules.tone(warn: false, empty: spend.empty),
                 tag: tag, bars: spend.bars),
            Cell(kind: .machine, label: "MACHINE", value: gauge("cpu"),
                 subtitle: "ram \(gauge("ram")) · gpu \(gauge("gpu"))",
                 tone: DashboardRules.tone(warn: cpuHot, empty: gauges.isEmpty),
                 tag: tag),
        ]
    }

    // MARK: - cards (already scoped by the caller)

    /// The finished cards offered Review & merge, in the board's order.
    static func reviewQueue(_ cards: [BoardCard]) -> [BoardCard] {
        cards.filter(offersMerge)
    }

    /// Review & merge as the board offers it, a card in line included: only
    /// Merge all leaves those out (`ReviewMergeAll.ids`).
    static func offersMerge(_ card: BoardCard) -> Bool {
        CardMerge.reviewMergeOffered(column: card.column, branch: card.worktreeBranch,
                                     running: card.reviewMergeRunning,
                                     daemonOffers: card.reviewMergeOffered)
    }

    static func underWay(_ cards: [BoardCard]) -> [BoardCard] {
        // A queued card waits for Dark Army: the Queue column draws it.
        cards.filter { $0.column == "in_progress" && !$0.isQueued }
    }

    struct Progress: Equatable {
        /// The daemon's estimate; nil draws an empty track.
        var fraction: Double?
        var words: String
        /// The card's assistant has gone.
        var gone: Bool
    }

    static func progress(_ card: BoardCard) -> Progress {
        let minutes = card.runFigures?.activeSeconds.map { RunFigures.duration($0) }
        return Progress(fraction: card.runEstimate.map(RunEstimate.fraction),
                        words: RunEstimate.line(card.runEstimate) ?? minutes ?? "",
                        gone: card.needsYou)
    }

    /// Finished cards awaiting review, newest first, then planned Backlog
    /// cards nobody has started, in board order. Nothing on the wire dates a
    /// plan landing.
    static func landed(_ cards: [BoardCard], cap: Int = 4) -> [BoardCard] {
        let finished = reviewQueue(cards).sorted { ($0.doneAt ?? 0) > ($1.doneAt ?? 0) }
        let planned = cards.filter {
            $0.column == "backlog" && !$0.planPath.isEmpty && $0.sessionId.isEmpty
                && !$0.isDispatching && !$0.isQueued && !$0.isBatchWaiting && !$0.noWorkDue
        }
        return Array((finished + planned).prefix(max(0, cap)))
    }

    /// The one verb a card's row outlines, the board's own rule.
    /// Start only where the board's tile offers it.
    static func verb(for card: BoardCard,
                     dispatchEnabled: Bool = true) -> CardActionWeight.Verb? {
        let verb = CardActionWeight.primary(
            column: card.column, kind: card.kind,
            reviewMergeOffered: offersMerge(card),
            answerOffered: card.decisionDue,
            working: card.beingWorked ?? false)
        if verb == .start || verb == .startHere, !canStart(card, dispatchEnabled: dispatchEnabled) {
            return nil
        }
        return verb
    }

    /// `BoardCardView.canStart`'s terms, and never a card with nothing to build.
    static func canStart(_ card: BoardCard, dispatchEnabled: Bool) -> Bool {
        dispatchEnabled && card.column != "done" && !card.tool.isEmpty && card.runLinkFree
            && !card.isDispatching && !card.isRefining && !card.holdsBatchMark && !card.noWorkDue
    }

    /// The most rows a strip cell's ▾ list draws before "more on the board".
    static let listCap = 8
}

/// What a card verb pressed away from the board does: it opens the card
/// window, and arms the board's own slot where the board would.
enum CardVerbRoute {
    /// Done reaches a live session and types `/clear`, so it confirms. Codex
    /// cards keep the plain press.
    static func doneClears(_ card: BoardCard) -> Bool {
        card.tool != "codex" && (card.isDispatching
            || (card.linkState == "live" && !card.sessionId.isEmpty))
    }

    static func arms(_ verb: CardActionWeight.Verb, card: BoardCard) -> Bool {
        switch verb {
        case .reviewMerge: return true
        case .done: return doneClears(card)
        default: return false
        }
    }
}
