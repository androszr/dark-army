import Foundation

/// The one list of what a card can do, in one order, for the right-click and
/// the three dots in every row (`docs/panel-window-contract.md`, *Card verbs
/// and one confirmation rule*). Pure: it names acts and decides nothing about
/// how one is sent, which is `BoardCardActions`'. `key` is `BoardKeys`'.
enum BoardCardMenu {
    enum Act: Equatable {
        case open
        case verb(CardVerb)
        case edit
        case jump
        case showWaitedOn
        case assistant(String)
        case startWhenPlanned(Bool)
        case seeRules
        case stage(BoardColumn)
        case nudge(up: Bool)
        case queue(BoardQueueMove)
        case unqueue
        case leaveBatch
        case leaveReviewLine
        case clearError
        case retryPreparation
        case reopen
        case epicMove(epicId: String, before: String)
        case newEpic
        case copyTitle
        /// Tick it, and show its column's tick boxes.
        case select
    }

    struct Entry: Identifiable, Equatable {
        var id: String
        var title: String
        var symbol: String? = nil
        var danger = false
        var ticked = false
        var children: [Entry] = []
        var key: String? = nil
        var act: Act? = nil
    }

    /// One card of a column as Move up and Move down read it.
    struct Place: Equatable {
        var id: String
        var priority: String
    }

    /// What the list needs beyond the card itself.
    struct Facts: Equatable {
        var chrome = BoardChrome(Board())
        /// The card's project's epics other than its own.
        var epics: [BoardEpic] = []
        /// Epics are drawn on the board; hidden, the list offers none.
        var showsEpics = true
        /// The card's own epic in its order.
        var epicOrder: [String] = []
        /// The card's project's line (`BoardQueueRow.line`).
        var queueLine: [BoardQueueLine.Member] = []
        /// The cards the person sees in the card's column, top first.
        var column: [Place] = []
        var canJump = false
        /// The list of the card's own window.
        var inWindow = false
        /// The verb a press is holding for this card: not offered again.
        var held: CardVerb? = nil
        /// A press sent that the board does not show yet.
        var starting = false
        var verbPressed = false
        var refiningPressed = false

        /// The verbs a press already has in hand.
        var taken: Set<CardVerb> {
            var out: Set<CardVerb> = []
            if let held { out.insert(held) }
            if starting { out.formUnion([.start, .startHere, .refine]) }
            if verbPressed { out.formUnion([.done, .reviewMerge, .merge, .fix, .reviewRun]) }
            if refiningPressed { out.insert(.refine) }
            return out
        }
    }

    /// The slot a Move up or down sends, as `before_id`; nil where there is
    /// nowhere to go. A card only trades places with a neighbour of the
    /// **same importance** (`PhoneCardReorder.slot`'s rule): the daemon
    /// orders a column by importance first.
    static func slot(moving id: String, up: Bool, in column: [Place]) -> String? {
        guard let at = column.firstIndex(where: { $0.id == id }) else { return nil }
        let priority = column[at].priority
        if up {
            guard at > 0, column[at - 1].priority == priority else { return nil }
            return column[at - 1].id
        }
        guard at + 1 < column.count, column[at + 1].priority == priority else { return nil }
        // Down: drop before the card after the next, or append at the end.
        if at + 2 < column.count, column[at + 2].priority == priority {
            return column[at + 2].id
        }
        return ""
    }

    /// The list as a right-click and the three dots draw it: the card's main
    /// verb stands second, after Open.
    static func rightClick(card: BoardCard, facts: Facts,
                           main: CardActionWeight.Verb?) -> [Entry] {
        var out = entries(card: card, facts: facts, main: main)
        // Remove already stands last; a second copy of it would be two of one.
        if let at = out.firstIndex(where: { $0.id == "copyTitle" }) {
            out.insert(item("select", "Select", "checkmark.circle", .select), at: at)
        }
        guard let main, main != .delete else { return out }
        let verb = CardMainVerb.word(main)
        if !facts.taken.contains(verb) { out.insert(entry(verb), at: 1) }
        return out
    }

    /// The list without the main verb.
    static func entries(card: BoardCard, facts: Facts) -> [Entry] {
        entries(card: card, facts: facts,
                main: CardMainVerb.of(card, board: facts.chrome))
    }

    private static func entry(_ verb: CardVerb) -> Entry {
        Entry(id: "verb:\(verb.rawValue)", title: CardVerbWords.title(verb),
              symbol: CardVerbWords.symbol(verb), act: .verb(verb))
    }

    private static func item(_ id: String, _ title: String, _ symbol: String?,
                             _ act: Act) -> Entry {
        Entry(id: id, title: title, symbol: symbol, act: act)
    }

    private static func entries(card: BoardCard, facts: Facts,
                                main: CardActionWeight.Verb?) -> [Entry] {
        let offers = CardOffers(card: card, board: facts.chrome)
        let column = BoardColumn(rawValue: card.column) ?? .backlog
        let mainVerb = main.map(CardMainVerb.word)
        var out = [item("open", "Open", "rectangle.on.rectangle", .open)]

        // The other verbs, each only where it can act.
        var verbs: [CardVerb] = []
        if card.decisionDue && column != .done { verbs.append(.answer) }
        if offers.refine { verbs.append(.refine) }
        if offers.start { verbs.append(.start) }
        if offers.startHere { verbs.append(.startHere) }
        if offers.done { verbs.append(.done) }
        if facts.inWindow ? offers.reviewMergeInWindow : offers.reviewMerge { verbs.append(.reviewMerge) }
        if offers.merge { verbs.append(.merge) }
        if offers.fix { verbs.append(.fix) }
        if offers.reviewRun { verbs.append(.reviewRun) }
        if offers.reviewed { verbs.append(.markRead) }
        if offers.promote { verbs.append(.promote) }
        for verb in verbs where verb != mainVerb && !facts.taken.contains(verb) {
            out.append(entry(verb))
        }
        out.append(item("edit", "Edit", "pencil", .edit))
        if card.holdsBatchMark {
            out.append(item("leaveBatch", "Leave batch", "minus.circle", .leaveBatch))
        }
        if card.reviewMergePlace > 0 {
            out.append(item("leaveReviewLine", "Take out of the review line",
                            "minus.circle", .leaveReviewLine))
        }
        if !card.dispatchError.isEmpty {
            out.append(item("clearError", "Clear the error", "eraser", .clearError))
            if let prep = card.worktreePrepare, prep.failed, prep.retry,
               !facts.taken.contains(.start) {
                out.append(item("retryPreparation", "Try the folder again",
                                "arrow.clockwise", .retryPreparation))
            }
        }
        if column == .done {
            out.append(item("reopen", "Reopen\u{2026}", "arrow.uturn.backward", .reopen))
        }
        if column == .inProgress {
            out.append(item("back", "Back to Backlog", "arrow.uturn.backward",
                            .stage(.backlog)))
        }
        if facts.canJump {
            out.append(item("jump", "Jump to terminal", "arrow.up.forward", .jump))
        }
        if !card.dependencies.isEmpty {
            out.append(item("waitsOn", "Show what it waits on", "link", .showWaitedOn))
        }
        out += assistant(card: card, chrome: facts.chrome)
        if offers.refine {
            var tick = item("startWhenPlanned", "Start when planned", nil,
                            .startWhenPlanned(!card.startWhenPlanned))
            tick.ticked = card.startWhenPlanned
            out.append(tick)
            if card.readiness?.rules?.hasLine == true {
                out.append(item("seeRules", "See the rules", "list.bullet", .seeRules))
            }
        }
        out += moves(card: card, facts: facts, column: column, main: mainVerb)
        out += epic(card: card, facts: facts, column: column)
        if card.isQueued {
            for move in [BoardQueueMove.sooner, .later, .next]
            where move.beforeId(card.id, in: facts.queueLine) != nil {
                out.append(item("queue:\(move.rawValue)",
                                move == .next ? "Next in line" : move.label,
                                move == .later ? "arrow.up" : "arrow.down",
                                .queue(move)))
            }
            out.append(item("unqueue", "Take out of the queue", "minus.circle", .unqueue))
        }
        out.append(item("copyTitle", "Copy title", "doc.on.doc", .copyTitle))
        var remove = entry(.remove)
        remove.danger = true
        out.append(remove)
        return out
    }

    private static func assistant(card: BoardCard, chrome: BoardChrome) -> [Entry] {
        // Once a session is bound the field is a record of what ran.
        guard card.sessionId.isEmpty, !card.isDispatching else { return [] }
        let offered = ProviderChoice.offered(tools: chrome.tools,
                                             localModels: chrome.localModels,
                                             model: card.model)
        let shown = ProviderChoice.shown(tool: card.tool, model: card.model)
        guard !ProviderChoice.wordChipOnly(tools: offered, selected: shown) else { return [] }
        var parent = Entry(id: "assistant", title: "Assistant", symbol: "person.crop.circle")
        parent.children = offered.map { tool in
            var child = item("assistant:\(tool)", ProviderSwitch.name(for: tool), nil,
                             .assistant(tool))
            child.ticked = tool == shown
            return child
        }
        return parent.children.isEmpty ? [] : [parent]
    }

    /// A card on its way somewhere takes no other move.
    static func held(_ card: BoardCard) -> Bool {
        card.isDispatching || card.isRefining || card.isPreparingFolder
            || card.isQueued || card.mergeState == "merging"
    }

    private static func moves(card: BoardCard, facts: Facts, column: BoardColumn,
                              main: CardVerb?) -> [Entry] {
        guard !held(card), column != .done else { return [] }
        var children: [Entry] = []
        let hasRun = !card.sessionId.isEmpty
        let starts = facts.chrome.dispatchEnabled && !hasRun
        if column == .prep || column == .backlog {
            if !facts.taken.contains(.start),
               !(facts.chrome.dispatchEnabled && !hasRun && card.tool.isEmpty) {
                children.append(item("stage:in_progress",
                                     starts ? "In progress, starts it" : "In progress",
                                     "play", .stage(.inProgress)))
            }
        }
        if column == .backlog || column == .inProgress {
            children.append(item("stage:prep", "Prep", "lightbulb", .stage(.prep)))
        }
        if column == .prep {
            children.append(item("stage:backlog", "Backlog", "tray", .stage(.backlog)))
        }
        if (column == .prep || column == .backlog) && !facts.taken.contains(.done) {
            children.append(item("stage:done", "Done", "checkmark", .stage(.done)))
        }
        if slot(moving: card.id, up: true, in: facts.column) != nil {
            children.append(item("up", "Move up", "arrow.up", .nudge(up: true)))
        }
        if slot(moving: card.id, up: false, in: facts.column) != nil {
            children.append(item("down", "Move down", "arrow.down", .nudge(up: false)))
        }
        guard !children.isEmpty else { return [] }
        return [Entry(id: "moveTo", title: "Move to", symbol: "arrow.right",
                      children: children)]
    }

    /// The verbs that place a card in an epic, in Prep and Backlog only. Each
    /// is a person's placement: the daemon pins the card.
    private static func epic(card: BoardCard, facts: Facts,
                             column: BoardColumn) -> [Entry] {
        guard facts.showsEpics, BoardEpics.groups(column.rawValue) else { return [] }
        var children: [Entry] = []
        if !facts.epics.isEmpty {
            var into = Entry(id: "epicInto", title: "Move to epic")
            into.children = facts.epics.map { epic in
                item("epic:\(epic.id)", epic.title.isEmpty ? "Epic" : epic.title, nil,
                     .epicMove(epicId: epic.id, before: ""))
            }
            children.append(into)
        }
        children.append(item("epicNew", "New epic from this card", "plus", .newEpic))
        if !card.epicId.isEmpty {
            children.append(item("epicOut", "Take out of epic", "minus.circle",
                                 .epicMove(epicId: "", before: "")))
            let order = facts.epicOrder
            if let at = order.firstIndex(of: card.id) {
                if at > 0 {
                    children.append(item("epicEarlier", "Move earlier in epic", "arrow.up",
                                         .epicMove(epicId: card.epicId, before: order[at - 1])))
                }
                if at < order.count - 1 {
                    // Inserted before the card two places on, or last.
                    children.append(item("epicLater", "Move later in epic", "arrow.down",
                                         .epicMove(epicId: card.epicId,
                                                   before: at + 2 < order.count ? order[at + 2] : "")))
                }
            }
        }
        return [Entry(id: "epicMenu", title: "Epic", symbol: "square.stack",
                      children: children)]
    }
}

/// The keys beside the list's entries.
extension BoardKeys {
    /// The stages in the order a card goes through them.
    static func stage(after column: BoardColumn, forward: Bool,
                      shown: [BoardColumn]) -> BoardColumn? {
        let order = [BoardColumn.prep, .backlog, .queue, .inProgress, .done]
            .filter(shown.contains)
        guard let at = order.firstIndex(of: column) else { return nil }
        let next = forward ? at + 1 : at - 1
        return order.indices.contains(next) ? order[next] : nil
    }

    /// The card's list with each entry's key beside it. `main` is the card's
    /// button and `column` where the card stands.
    static func keyed(_ entries: [BoardCardMenu.Entry], main: CardVerb?, column: BoardColumn,
                      shown: [BoardColumn]) -> [BoardCardMenu.Entry] {
        let after = stage(after: column, forward: true, shown: shown)
        let before = stage(after: column, forward: false, shown: shown)
        func key(_ act: BoardCardMenu.Act?) -> String? {
            switch act {
            case .open: return glyph(.open)
            case .jump: return glyph(.jump)
            case .copyTitle: return glyph(.copyTitle)
            case .verb(.remove): return glyph(.remove)
            case .verb(let verb) where verb == main: return glyph(.press)
            case .stage(let to) where to == after: return glyph(.stage(forward: true))
            case .stage(let to) where to == before: return glyph(.stage(forward: false))
            case .nudge(let up): return glyph(.order(up: up))
            // The lowest card is next: up the column is later.
            case .queue(.later): return glyph(.order(up: true))
            case .queue(.sooner): return glyph(.order(up: false))
            default: return nil
            }
        }
        return entries.map { entry in
            var entry = entry
            entry.key = key(entry.act)
            entry.children = keyed(entry.children, main: main, column: column, shown: shown)
            return entry
        }
    }
}
