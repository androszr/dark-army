import AppKit
import Foundation

/// Which verbs a card can act on now, each gate written once: the tile's one
/// button, the right-click list and the drops all read these. The daemon
/// re-checks every one of them as the press arrives.
struct CardOffers: Equatable {
    var start = false
    var startHere = false
    var refine = false
    var done = false
    var reviewMerge = false
    /// The same without asking who has the card in line: the card's own
    /// window keeps the verb in its list.
    var reviewMergeInWindow = false
    var mergeNext = false
    var merge = false
    var fix = false
    var reviewRun = false
    var reviewed = false
    var promote = false

    init(card: BoardCard, board: BoardChrome) {
        let column = BoardColumn(rawValue: card.column) ?? .backlog
        let done = column == .done
        // Queued, starting, the folder being prepared, planning or merging:
        // the card is already on its way.
        let onItsWay = card.isQueued || card.isDispatching || card.isPreparingFolder
            || card.isRefining || (done && (card.mergeState == "merging"
                                            || card.mergeState == "queued"))
        let merging = card.mergeFixRunning || card.reviewRunning || card.reviewMergeRunning
        start = !onItsWay && board.dispatchEnabled && !done && !card.tool.isEmpty
            && card.runLinkFree && !card.holdsBatchMark
        startHere = start && !board.ownTerminalEnabled
        refine = !onItsWay && RowSelection.tickable(.prep, card: card, chrome: board)
        self.done = column == .inProgress && !onItsWay
        mergeNext = done && CardStateRule.offersMergeNext(card)
        reviewMergeInWindow = !onItsWay && !merging && board.dispatchEnabled
            && CardMerge.reviewMergeOffered(column: card.column, branch: card.worktreeBranch,
                                            running: card.reviewMergeRunning,
                                            daemonOffers: card.reviewMergeOffered)
        reviewMerge = reviewMergeInWindow && CardStateRule.offersReviewMerge(card)
        merge = !onItsWay && !merging
            && CardMerge.offered(column: card.column, branch: card.worktreeBranch,
                                 mergeState: card.mergeState,
                                 manualDue: card.needsManualCheck,
                                 daemonOffers: card.mergeOffered)
        fix = !onItsWay && board.dispatchEnabled && !card.tool.isEmpty
            && CardMerge.fixOffered(mergeState: card.mergeState,
                                    daemonOffers: card.mergeOffered,
                                    fixRunning: card.mergeFixRunning)
        reviewRun = !onItsWay && !merging
            && CardMerge.reviewOffered(column: card.column, branch: card.worktreeBranch,
                                       reviewRunning: card.reviewRunning,
                                       manualDue: card.needsManualCheck,
                                       daemonOffers: card.mergeOffered)
        reviewed = done && card.awaitsReview && !card.goalMerging
        promote = done && card.isScout && !card.reportPath.isEmpty
    }
}

/// A card's one button: its next step, or nothing while that step cannot be
/// pressed.
enum CardMainVerb {
    static func of(_ card: BoardCard, board: BoardChrome) -> CardActionWeight.Verb? {
        let offers = CardOffers(card: card, board: board)
        // Not known to have stopped counts as worked on.
        guard let verb = CardActionWeight.primary(
            column: card.column, kind: card.kind,
            reviewMergeOffered: CardStateRule.offersReviewMerge(card)
                && CardMerge.reviewMergeOffered(
                    column: card.column, branch: card.worktreeBranch,
                    running: card.reviewMergeRunning,
                    daemonOffers: card.reviewMergeOffered),
            fixOffered: offers.fix, answerOffered: card.decisionDue,
            deleteOffered: card.noWorkDue, working: card.beingWorked != false,
            mergeNextOffered: CardStateRule.offersMergeNext(card))
        else { return nil }
        switch verb {
        case .answer, .delete: return verb
        case .start, .startHere: return offers.start ? verb : nil
        case .refine: return offers.refine ? verb : nil
        case .done: return offers.done ? verb : nil
        case .reviewMerge: return offers.reviewMerge ? verb : nil
        case .fix: return offers.fix ? verb : nil
        case .mergeNext: return offers.mergeNext ? verb : nil
        }
    }

    /// The words the button wears are the phone's (`CardVerbWords`).
    static func word(_ verb: CardActionWeight.Verb) -> CardVerb {
        switch verb {
        case .refine: return .refine
        case .start: return .start
        case .startHere: return .startHere
        case .done: return .done
        case .reviewMerge: return .reviewMerge
        case .fix: return .fix
        case .mergeNext: return .mergeNext
        case .answer: return .answer
        case .delete: return .remove
        }
    }
}

/// One write about a card, as a value: what a test reads instead of a daemon.
enum CardSend: Equatable {
    case dispatch(String, skipPlanGate: Bool, ownTerminal: Bool)
    case refine(String)
    case update(String, fields: [String: String], skipPlanGate: Bool)
    case reset(String, fields: [String: String])
    case reorder(String, column: String, beforeId: String, skipPlanGate: Bool)
    case delete(String)
    /// `tip` is the branch the person read, empty where none was read.
    case merge(String, tip: String = "")
    case fix(String)
    case reviewMerge(String)
    case reviewRun(String)
    case reviewed(String)
    /// A choice of a card's parked question, with the question it answers.
    case answer(String, words: String, question: String)
    case promote(String)
    case unqueue(String)
    case queueMove(String, beforeId: String)
    case startWhenPlanned(String, on: Bool)
    case approve(String, planPath: String, digest: String)
    case check(path: String, status: String, note: String)
    case checked(String)
}

/// The one question a card is asking before a press that cannot be taken
/// back (`BoardState.cardAsk`). The newest replaces it.
struct BoardCardAsk: Equatable {
    var cardId: String
    var verb: CardVerb
    var via = CardVia.tile
    var planChanged = false
    /// Where a drop was headed, when the question came from one.
    var move: PendingMove? = nil
    var ownTerminal = false
    var seq = 0

    var title: String {
        switch verb {
        case .startUnplanned: return "Start without a plan?"
        case .startChanged: return "Start with a changed plan?"
        case .done: return "Mark as done while it is working?"
        case .merge: return "Merge without a review?"
        case .remove: return "Remove this card?"
        default: return CardVerbWords.title(verb) + "?"
        }
    }

    var detail: String {
        let moves = move.map { !$0.dispatches } ?? false
        switch verb {
        case .startUnplanned:
            return "No interview, no written plan, no acceptance checklist \u{2014} "
                + (moves ? "the card moves with nothing behind it."
                         : "the assistant starts from the card text alone.")
        case .startChanged:
            return "The plan file has been edited since somebody approved it, "
                + "so what runs is not the wording that was read."
        case .done:
            return "Its session is still at work. Marking it done clears that session."
        case .merge:
            return "Nobody has reviewed this work. It goes onto the main line as it is."
        case .remove:
            return "The card and its instructions go; outcome evidence and "
                + "measurements remain in history."
        default: return ""
        }
    }

    var act: String {
        let moves = move.map { !$0.dispatches } ?? false
        switch verb {
        case .startUnplanned: return moves ? "Move without a plan" : "Start without a plan"
        case .startChanged: return moves ? "Move with the changed plan"
                                         : "Start the changed plan"
        case .done: return "Mark as done"
        case .merge: return "Merge"
        case .remove: return "Remove"
        default: return CardVerbWords.title(verb)
        }
    }
}

/// The one place a board card's verb is sent from. Tile, list, drop and card
/// window come through here, so one verb has one held press
/// (`card:<card id>:<verb>`), one question and one refusal.
@MainActor
struct BoardCardActions {
    let state: BoardState
    let client: DaemonClient
    var presses: LookPresses = .shared
    /// The card's own window: its question is asked there, and a press on it
    /// never opens the card again.
    var inWindow = false
    /// Entries of the list this place does not offer, by id.
    var leavesOut: Set<String> = []
    /// Whether the list opens with the card's own verb. Not where that verb
    /// stands beside it already.
    var leadsWithMain = true
    /// The tip of the branch whose changes are on show, so a merge is refused
    /// once the branch has moved under them.
    var readTip = ""
    /// Stands in for the daemon in a test; nil sends for real.
    var transport: (@MainActor (CardSend) async -> ActionResult)? = nil

    static func pressID(_ cardId: String, _ verb: String) -> String {
        "card:\(cardId):\(verb)"
    }

    /// The verbs this file can send; the phone's others never reach the Mac.
    static let sendable: Set<CardVerb> = [
        .start, .startHere, .refine, .done, .reviewMerge, .merge, .fix, .markRead,
        .promote, .answer, .reviewRun, .takeOut, .moveUp, .moveDown,
        .startUnplanned, .startChanged, .remove, .mergeNext]

    private var board: Board { client.snapshot.board }

    private func current(_ id: String) -> BoardCard? {
        board.cards.first { $0.id == id }
    }

    private var from: CardVia { inWindow ? .cardWindow : .tile }

    // MARK: - A press

    /// `CardVerbWords.confirm` says whether the press is held with Undo,
    /// asked about first or sent at once.
    func press(_ verb: CardVerb, _ card: BoardCard, via: CardVia) {
        guard Self.sendable.contains(verb) else { return }
        state.disarm()
        if verb == .answer {
            // Sends nothing: the window shows the question and asks for the
            // keyboard.
            if !inWindow { state.openEditor(card, client: client) }
            state.cardModel(card.id)?.page = .tab(.summary)
            state.cardModel(card.id)?.focusQuestion += 1
            return
        }
        if (verb == .start || verb == .startHere) && card.planPath.isEmpty && !card.isScout {
            ask(.startUnplanned, card.id, via: via, ownTerminal: verb == .startHere)
            return
        }
        // Review & merge is the usual way; a merge nobody reviewed asks.
        if verb == .merge && card.reviewVerdict.isEmpty {
            ask(verb, card.id, via: via)
            return
        }
        switch CardVerbWords.confirm(verb, working: card.beingWorked,
                                     sessionLive: CardVerbRoute.doneClears(card)) {
        case .ask:
            ask(verb, card.id, via: via)
        case .now:
            clearRefusal(card.id, verb)
            let id = card.id
            if verb == .reviewRun { dropHeld(id) }
            LastSends.run { await fire(verb, id, via: via) }
        case .undo where verb == .done:
            heldDone(card, beforeId: nil, via: via)
        case .undo:
            let id = card.id
            // Pressing Plan it over a held Start must not send the Start.
            if Self.nextSteps.contains(verb) { dropHeld(id) }
            hold(id, verb.rawValue, verb: verb, words: CardVerbWords.held(verb),
                 counts: Self.undoAction(verb)) {
                await fire(verb, id, via: via)
            }
        }
    }

    private static func undoAction(_ verb: CardVerb) -> UndoAction {
        switch verb {
        case .start, .startHere: return .start
        case .refine: return .plan
        case .done: return .done
        case .merge, .reviewMerge, .fix: return .merge
        case .mergeNext: return .move
        default: return .other
        }
    }

    /// A choice pressed on the card window: held with Undo, then sent with
    /// the question it was drawn under, so a changed question refuses it.
    func answer(_ card: BoardCard, words: String) {
        let id = card.id
        let question = card.decisionQuestion
        hold(id, CardVerb.answer.rawValue, verb: .answer,
             words: CardVerbWords.held(.answer), counts: .answer) {
            let result = await send(.answer(id, words: words, question: question))
            noteAnswer(id, result)
            await refresh()
        }
    }

    /// What became of an answer, a choice or typed words: one that landed
    /// takes an earlier answer's refusal away, another verb's stays.
    func noteAnswer(_ id: String, _ result: ActionResult) {
        if !result.ok {
            state.refuse(id, result.detail, press: .answer)
        } else if state.refusedVerbs[id] == nil || state.refusedVerbs[id] == .answer {
            putAway(id)
        }
    }

    /// A choice still held for this card is dropped unsent and uncounted.
    func dropHeldAnswer(_ cardId: String) {
        if presses.current?.id == Self.pressID(cardId, CardVerb.answer.rawValue) {
            presses.discard()
        }
    }

    /// The held press carries the id and the client, never the card.
    private func hold(_ cardId: String, _ name: String, verb: CardVerb, words: String,
                      counts: UndoAction, send: @escaping @MainActor () async -> Void) {
        clearRefusal(cardId, verb)
        presses.press(id: Self.pressID(cardId, name), words: words, counts: counts) {
            LastSends.run { await send() }
        }
    }

    /// The verbs that say where a card goes next: only the last one pressed
    /// is meant.
    private static let nextSteps: Set<CardVerb> = [
        .start, .startHere, .refine, .done, .reviewMerge, .merge, .fix]

    /// This card's held next step or move is dropped unsent and uncounted, so
    /// the person's last press wins. Only for a press that is going out: a
    /// question drops nothing until it is answered.
    private func dropHeld(_ cardId: String) {
        guard let held = presses.current?.id else { return }
        let names = Self.nextSteps.map(\.rawValue) + ["move"]
        if names.contains(where: { Self.pressID(cardId, $0) == held }) {
            presses.discard()
        }
    }

    /// The card a held press was for, or nil where it left the column it was
    /// pressed in while the wait ran: nothing is sent then.
    private func unmoved(_ id: String, from column: String) -> BoardCard? {
        guard let card = current(id), card.column == column else {
            Trace.log("card \(id) is gone or has moved; the held press is not sent")
            return nil
        }
        return card
    }

    /// Done waits with Undo, then reads the card again: a session that has
    /// started working since asks first.
    private func heldDone(_ card: BoardCard, beforeId: String?, via: CardVia) {
        let id = card.id
        let column = card.column
        dropHeld(id)
        hold(id, CardVerb.done.rawValue, verb: .done, words: CardVerbWords.held(.done),
             counts: .done) {
            guard let card = unmoved(id, from: column) else { return }
            if CardVerbWords.confirm(.done, working: card.beingWorked,
                                     sessionLive: CardVerbRoute.doneClears(card)) == .ask {
                ask(.done, id, via: via,
                    move: beforeId.map {
                        PendingMove(cardId: id, column: BoardColumn.done.rawValue,
                                    beforeId: $0, dispatches: false)
                    })
                return
            }
            await moveSend(card, to: .done, beforeId: beforeId, via: via)
        }
    }

    /// The plan on screen approved, held under the one id every surface that
    /// approves uses. The wording is what the person read at the press.
    func approve(_ card: BoardCard, digest: String) {
        guard !digest.isEmpty else { return }
        state.disarm()
        let id = card.id
        let path = card.planPath
        hold(id, CardVerb.approve.rawValue, verb: .approve,
             words: CardVerbWords.held(.approve), counts: .other) {
            count(.approve, card, via: from)
            await plainSend(id, .approve(id, planPath: path, digest: digest),
                            verb: .approve, daemon: "plan_approve")
        }
    }

    /// The person's own check: Passed or Failed of its file, or Mark as
    /// checked where the card has none. One id, so the last press is meant.
    func check(_ verb: CardVerb, _ card: BoardCard, note: String = "",
               sent: @escaping @MainActor (ActionResult) -> Void = { _ in }) {
        state.disarm()
        let id = card.id
        let write: CardSend
        let event: CardVerbEvent
        switch verb {
        case .passed:
            write = .check(path: card.manualCheckPath, status: "passed", note: note)
            event = .manualPassed
        case .failed:
            write = .check(path: card.manualCheckPath, status: "failed", note: note)
            event = .manualFailed
        case .markChecked:
            write = .checked(id)
            event = .manualClear
        default: return
        }
        hold(id, "check", verb: verb, words: CardVerbWords.held(verb), counts: .other) {
            count(event, card, via: .cardWindow)
            let result = await send(write)
            if !result.ok {
                state.noteRefusal(id, verb: "board_manual", result: result, press: verb)
            }
            await refresh()
            sent(result)
        }
    }

    /// Sends one verb now, against the card as it stands.
    private func fire(_ verb: CardVerb, _ id: String, via: CardVia) async {
        guard let card = current(id) else {
            Trace.log("card \(id) is gone; \(verb.rawValue) not sent")
            return
        }
        switch verb {
        case .start, .startHere:
            count(verb == .startHere ? .startHere : .start, card, via: via)
            await start(card, ownTerminal: verb == .startHere)
        case .startUnplanned, .startChanged:
            count(.startUnplanned, card, via: via)
            await start(card, skipPlanGate: true)
        case .refine:
            count(.refine, card, via: via)
            state.refining.insert(id)
            let result = await send(.refine(id))
            if !result.ok {
                state.refining.remove(id)
                state.noteRefusal(id, verb: "board_refine", result: result, press: .refine)
            }
            await refresh()
        case .done:
            await moveSend(card, to: .done, via: via)
        case .reviewMerge:
            count(.reviewMerge, card, via: via)
            await verbSend(card, .reviewMerge(id), verb: verb, daemon: "board_review_merge")
        case .merge:
            count(.merge, card, via: via)
            await verbSend(card, .merge(id, tip: readTip), verb: verb, daemon: "board_merge")
        case .fix:
            count(.fix, card, via: via)
            await verbSend(card, .fix(id), verb: verb, daemon: "board_merge_fix")
        case .mergeNext:
            count(.mergeNext, card, via: via)
            await plainSend(id, .queueMove(id, beforeId: "first"), verb: verb,
                            daemon: "board_queue_move")
        case .reviewRun:
            count(.reviewRun, card, via: via)
            await verbSend(card, .reviewRun(id), verb: verb, daemon: "board_review_run")
        case .markRead:
            count(.reviewed, card, via: via)
            await plainSend(id, .reviewed(id), verb: verb, daemon: "board_review")
        case .promote:
            count(.promote, card, via: via)
            await plainSend(id, .promote(id), verb: verb, daemon: "board_promote")
        case .takeOut:
            count(.unqueue, card, via: via)
            await plainSend(id, .unqueue(id), verb: verb, daemon: "board_unqueue")
        case .moveUp, .moveDown:
            await nudge(card, up: verb == .moveUp, via: via)
        case .remove:
            count(.delete, card, via: via)
            state.deleting.insert(id)
            let result = await send(.delete(id))
            if !result.ok {
                // The card is staying, so the fade goes with it.
                state.deleting.remove(id)
                state.noteRefusal(id, verb: "board_delete", result: result, press: .remove)
            } else if inWindow {
                state.closeCard(id, gone: true)
            }
            await refresh()
        default:
            break
        }
    }

    // MARK: - The question

    private func ask(_ verb: CardVerb, _ cardId: String, via: CardVia,
                     planChanged: Bool = false, move: PendingMove? = nil,
                     ownTerminal: Bool = false) {
        state.askCard(BoardCardAsk(cardId: cardId, verb: verb, via: via,
                                   planChanged: planChanged, move: move,
                                   ownTerminal: ownTerminal),
                      // A window closed meanwhile draws nothing: the board asks.
                      inWindow: inWindow && state.isOpen(cardId))
    }

    /// The question's own answer. Once per question, whatever called it.
    func confirm(_ question: BoardCardAsk) {
        guard state.answer(question) else { return }
        let id = question.cardId
        dropHeld(id)
        clearRefusal(id, question.verb)
        LastSends.run { await answered(question, id) }
    }

    func cancelAsk(_ question: BoardCardAsk) {
        state.dropAsk(question)
    }

    /// The question as the shared pop-up draws it.
    func lookAsk(_ question: BoardCardAsk) -> LookAsk {
        LookAsk(id: Self.pressID(question.cardId, question.verb.rawValue),
                title: question.title, detail: question.detail,
                act: question.act, keep: "Cancel",
                perform: { confirm(question) })
    }

    private func answered(_ question: BoardCardAsk, _ id: String) async {
        guard let card = current(id) else {
            Trace.log("card \(id) is gone; \(question.verb.rawValue) not sent")
            return
        }
        let move = question.move
        switch question.verb {
        case .startUnplanned, .startChanged:
            if let move, !move.dispatches {
                await moveSend(card, to: BoardColumn(rawValue: move.column) ?? .inProgress,
                               beforeId: move.beforeId, via: question.via,
                               skipPlanGate: true)
            } else {
                count(.startUnplanned, card, via: question.via)
                await start(card, skipPlanGate: true, ownTerminal: question.ownTerminal,
                            place: move?.beforeId)
            }
        case .done:
            await moveSend(card, to: .done, beforeId: move?.beforeId, via: question.via)
        default:
            await fire(question.verb, id, via: question.via)
        }
    }

    // MARK: - Moves and starts

    /// A card moved to another stage, from the list or a drop. `beforeId` is
    /// a drop's slot ("" appends); nil lets the column place it.
    func move(_ card: BoardCard, to column: BoardColumn, beforeId: String? = nil,
              via: CardVia) {
        state.disarm()
        let id = card.id
        switch column {
        case .inProgress:
            intoInProgress(card, beforeId: beforeId, via: via)
        case .done:
            if CardVerbWords.confirm(.done, working: card.beingWorked,
                                     sessionLive: CardVerbRoute.doneClears(card)) == .ask {
                ask(.done, id, via: via,
                    move: PendingMove(cardId: id, column: column.rawValue,
                                      beforeId: beforeId, dispatches: false))
                return
            }
            heldDone(card, beforeId: beforeId, via: via)
        case .prep, .backlog:
            let from = card.column
            let session = card.sessionId
            let onItsWay = (card.isDispatching, card.isRefining, card.isQueued)
            dropHeld(id)
            hold(id, "move", verb: .moveUp, words: "Moving to \(column.title)",
                 counts: .move) {
                guard let card = unmoved(id, from: from) else { return }
                // A run gained since the press is not unlinked unasked.
                if (!card.sessionId.isEmpty && card.sessionId != session)
                    || (card.isDispatching && !onItsWay.0)
                    || (card.isRefining && !onItsWay.1)
                    || (card.isQueued && !onItsWay.2) {
                    Trace.log("card \(id) started a run; move not sent")
                    return
                }
                await moveSend(card, to: column, beforeId: beforeId, via: via)
            }
        case .queue:
            break
        }
    }

    /// In progress starts the assistant the card names, and asks first where
    /// there is no plan; a card with a run behind it, or a board that may not
    /// start sessions, only moves.
    private func intoInProgress(_ card: BoardCard, beforeId: String?, via: CardVia) {
        let id = card.id
        let moveNow = {
            dropHeld(id)
            LastSends.run { await moveSend(card, to: .inProgress, beforeId: beforeId, via: via) }
        }
        if !card.sessionId.isEmpty || card.isDispatching {
            moveNow()
            return
        }
        if card.isRefining {
            state.refuse(id, "this card is being refined \u{2014} wait for the planner")
            return
        }
        if board.dispatchEnabled && card.tool.isEmpty {
            state.refuse(id, "Choose an assistant on the card first \u{2014} "
                             + "dropping it here starts one.")
            return
        }
        if card.planPath.isEmpty && !card.isScout {
            ask(.startUnplanned, id, via: via,
                move: PendingMove(cardId: id, column: BoardColumn.inProgress.rawValue,
                                  beforeId: beforeId, dispatches: board.dispatchEnabled))
            return
        }
        if !board.dispatchEnabled {
            moveNow()
            return
        }
        dropHeld(id)
        heldStart(card, place: beforeId, via: via)
    }

    /// A drop that starts is held like the Start button.
    func heldStart(_ card: BoardCard, place: String? = nil, via: CardVia) {
        let id = card.id
        hold(id, CardVerb.start.rawValue, verb: .start, words: CardVerbWords.held(.start),
             counts: .start) {
            guard let card = current(id) else {
                Trace.log("card \(id) is gone; start not sent")
                return
            }
            count(.start, card, via: via)
            await start(card, place: place)
        }
    }

    private func start(_ card: BoardCard, skipPlanGate: Bool = false,
                       ownTerminal: Bool = false, place: String? = nil) async {
        let id = card.id
        var stub: (@MainActor () async -> ActionResult)? = nil
        if transport != nil {
            stub = { @MainActor in
                await send(.dispatch(id, skipPlanGate: skipPlanGate,
                                     ownTerminal: ownTerminal))
            }
        }
        let result = await state.dispatchStart(
            id, client: client, skipPlanGate: skipPlanGate, ownTerminal: ownTerminal,
            send: stub)
        if !result.ok {
            if result.isPlanConfirmable && !skipPlanGate {
                // The daemon gated what `planPath` alone could not see (the
                // plan file is gone, or was edited since approval).
                ask(result.isPlanChangedRefusal ? .startChanged : .startUnplanned,
                    id, via: from, planChanged: result.isPlanChangedRefusal,
                    move: place.map {
                        PendingMove(cardId: id, column: BoardColumn.inProgress.rawValue,
                                    beforeId: $0, dispatches: true)
                    },
                    ownTerminal: ownTerminal)
            } else {
                state.noteRefusal(id, verb: "board_dispatch", result: result,
                                  press: ownTerminal ? .startHere : .start)
            }
            await refresh()
            return
        }
        // A card that joined the queue has no slot in In progress to take.
        if let place, current(id)?.isQueued != true {
            let placed = await send(.reorder(id, column: BoardColumn.inProgress.rawValue,
                                             beforeId: place, skipPlanGate: skipPlanGate))
            if !placed.ok { state.refuse(id, placed.detail) }
            await refresh()
        }
    }

    /// A drop that only changes the order inside a row: sent at once.
    func reorder(_ card: BoardCard, column: BoardColumn, beforeId: String) {
        LastSends.run {
            let result = await send(.reorder(card.id, column: column.rawValue,
                                             beforeId: beforeId, skipPlanGate: false))
            record(card.id, result)
            await refresh()
        }
    }

    /// Every route back into Prep or Backlog clears the card's link
    /// (`BoardState.moveCard` states the rule); a drop with a slot goes as
    /// `board_reorder`, where the daemon does the unlink.
    private func moveSend(_ card: BoardCard, to column: BoardColumn,
                          beforeId: String? = nil, via: CardVia,
                          skipPlanGate: Bool = false) async {
        switch column {
        case .prep: count(.movePrep, card, via: via)
        case .backlog: count(.moveBacklog, card, via: via)
        case .inProgress: count(.moveInProgress, card, via: via)
        case .done: count(.done, card, via: via, working: card.beingWorked)
        case .queue: return
        }
        clearRefusal(card.id, column == .done ? .done : .moveUp)
        let press = state.markVerb(card, verb: column == .done ? .done : nil)
        let fields = ["column_name": column.rawValue]
        let write: CardSend
        if let beforeId {
            write = .reorder(card.id, column: column.rawValue, beforeId: beforeId,
                             skipPlanGate: skipPlanGate)
        } else if column.clearsSessionLink {
            write = .reset(card.id, fields: fields)
        } else {
            write = .update(card.id, fields: fields, skipPlanGate: skipPlanGate)
        }
        let result = await send(write)
        if !result.ok {
            state.releaseVerb(card.id, press)
            if result.isPlanConfirmable && column == .inProgress && !skipPlanGate {
                ask(result.isPlanChangedRefusal ? .startChanged : .startUnplanned,
                    card.id, via: via, planChanged: result.isPlanChangedRefusal,
                    move: PendingMove(cardId: card.id, column: column.rawValue,
                                      beforeId: beforeId, dispatches: false))
            } else {
                state.noteRefusal(card.id, verb: "board_update", result: result,
                                  press: column == .done ? .done : .moveUp)
                // Try again presses a verb; a move is pressed again by hand.
                if column != .done { state.retryOffers[card.id] = nil }
            }
        }
        await refresh()
    }

    /// Move up and Move down, within one importance.
    private func nudge(_ card: BoardCard, up: Bool, via: CardVia) async {
        guard let before = BoardCardMenu.slot(moving: card.id, up: up,
                                              in: columnPlaces(card)) else { return }
        count(up ? .moveUp : .moveDown, card, via: via)
        let result = await send(.reorder(card.id, column: card.column,
                                         beforeId: before, skipPlanGate: false))
        record(card.id, result, press: up ? .moveUp : .moveDown)
        await refresh()
    }

    /// The cards drawn in this card's own section of its column (an epic, or
    /// the loose cards), top first: a move past a card drawn elsewhere would
    /// change nothing on screen.
    private func columnPlaces(_ card: BoardCard) -> [BoardCardMenu.Place] {
        // A queued card is left out of its own answer below, so sorting the
        // column for it would buy nothing.
        // Under another order there is no place to move by hand either.
        if card.isQueued { return [] }
        if !state.ranksByHand { return [] }
        let column = BoardColumn(rawValue: card.column) ?? .backlog
        let known = BoardEpics.groups(card.column) ? state.epicIds(of: board) : []
        func epic(_ c: BoardCard) -> String { known.contains(c.epicId) ? c.epicId : "" }
        func band(_ c: BoardCard) -> DoneBand {
            CardStateRule.band(c, CardStateRule.read(c, facts: CardStateFacts(), now: 0))
        }
        let waits = state.waitingCards
        let done = state.finishedCards
        // Done's end stands by the day each card finished.
        if done.contains(card.id) { return [] }
        return board.cards(in: card.column)
            // Those that wait stand above the rest, in a half of their own;
            // in Done each band is one.
            .filter { column == .done ? band($0) == band(card)
                : waits.contains($0.id) == waits.contains(card.id) }
            .filter { !done.contains($0.id) }
            .filter { !$0.isQueued && state.showsProject($0.project)
                && state.keepsFacets($0) && state.matches($0) }
            .filter { epic($0) == epic(card) }
            .sorted { BoardVisible.cardOrder($0, $1, column: column) }
            .map { BoardCardMenu.Place(id: $0.id, priority: $0.priority) }
    }

    // MARK: - The list

    /// The list's facts, read at the moment it opens.
    func facts(_ card: BoardCard) -> BoardCardMenu.Facts {
        var out = BoardCardMenu.Facts()
        out.chrome = BoardChrome(board)
        out.showsEpics = state.showsEpics
        out.epics = !state.showsEpics ? [] : board.epics.filter {
            $0.id != card.epicId && ($0.root == card.root || $0.project == card.project)
        }
        if state.showsEpics && !card.epicId.isEmpty {
            // By the epic's rank, unranked last, then as the board holds them.
            out.epicOrder = board.cards.enumerated()
                .filter { $0.element.epicId == card.epicId }
                .sorted { a, b in
                    let ra = BoardEpics.rank(a.element.epicRank)
                    let rb = BoardEpics.rank(b.element.epicRank)
                    let ka = ra == 0 ? Int.max : ra
                    let kb = rb == 0 ? Int.max : rb
                    return ka != kb ? ka < kb : a.offset < b.offset
                }
                .map { $0.element.id }
        }
        if card.isQueued { out.queueLine = BoardQueueRow.line(card.project, in: board) }
        out.column = columnPlaces(card)
        out.canJump = jumpRow(card) != nil
        out.starting = state.starting.contains(card.id)
        out.verbPressed = state.verbPressed[card.id] != nil
        out.refiningPressed = state.refining.contains(card.id)
        out.inWindow = inWindow
        if let press = presses.current,
           press.id.hasPrefix(Self.pressID(card.id, "")) {
            out.held = CardVerb(rawValue: String(press.id.dropFirst(
                Self.pressID(card.id, "").count)))
        }
        return out
    }

    /// The right-click list of a card, as it stands now.
    func menu(_ card: BoardCard) -> [BoardCardMenu.Entry] {
        let card = current(card.id) ?? card
        let facts = facts(card)
        let main = CardMainVerb.of(card, board: facts.chrome)
        let entries = leadsWithMain
            ? BoardCardMenu.rightClick(card: card, facts: facts, main: main)
            : BoardCardMenu.entries(card: card, facts: facts)
        let shown = entries.filter { !leavesOut.contains($0.id) }
        // The board's keys do nothing in a card's own window.
        if inWindow { return shown }
        return BoardKeys.keyed(
            shown,
            main: main.map(CardMainVerb.word),
            column: BoardColumn.holding(card, supported: board.queueColumnSupported),
            shown: BoardColumn.shown(for: board))
    }

    /// One entry of the list, pressed.
    func perform(_ act: BoardCardMenu.Act, _ card: BoardCard, via: CardVia) {
        guard let card = current(card.id) else { return }
        let id = card.id
        switch act {
        case .open:
            state.disarm()
            state.pick.choose(id)
            state.openEditor(card, client: client)
        case .select:
            state.disarm()
            state.pickOne(card)
        case .verb(let verb):
            press(verb, card, via: via)
        case .edit:
            state.disarm()
            if inWindow {
                state.cardModel(id)?.page = .edit
            } else {
                state.openEditor(card, client: client, page: .edit)
            }
        case .jump:
            jump(card)
        case .showWaitedOn:
            state.disarm()
            state.requestFilter(card.dependencies.map(\.id))
        case .assistant(let picked):
            pick(picked, card)
        case .startWhenPlanned(let on):
            state.disarm()
            count(.startWhenPlanned, card, via: via)
            clearRefusal(id, .refine)
            LastSends.run { await plainSend(id, .startWhenPlanned(id, on: on),
                                            verb: .refine,
                                            daemon: "board_start_when_planned") }
        case .seeRules:
            requestHardRules(root: card.root, via: "goal_card")
        case .stage(let column):
            move(card, to: column, via: via)
        case .nudge(let up):
            state.disarm()
            LastSends.run { await nudge(card, up: up, via: via) }
        case .queue(let direction):
            queue(card, direction, via: via)
        case .unqueue, .leaveReviewLine:
            takeOut(card, via: via)
        case .leaveBatch:
            count(.leaveBatch, card, via: via)
            reset(id)
        case .clearError:
            count(.reset, card, via: via)
            reset(id)
        case .retryPreparation:
            // Start again: the Mac goes on at the step that failed.
            let own = card.worktreePrepare?.ownTerminal ?? false
            clearRefusal(id, .start)
            press(own ? .startHere : .start, card, via: via)
        case .reopen:
            // Opens the card window on the question; the order matters, as
            // `openEditor` disarms.
            if inWindow {
                state.cardModel(id)?.page = .tab(.summary)
            } else {
                state.openEditor(card, client: client)
            }
            state.askReopen(card)
        case .epicMove(let epicId, let before):
            state.moveCardToEpic(id, epicId: epicId, before: before, client: client)
        case .newEpic:
            state.createEpic(from: card, client: client)
        case .copyTitle:
            count(.copyTitle, card, via: via)
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(card.title, forType: .string)
        }
    }

    /// One move in the queue, from a button, the list or a drag.
    func queue(_ card: BoardCard, _ move: BoardQueueMove, via: CardVia) {
        let line = BoardQueueRow.line(card.project, in: board)
        guard let before = move.beforeId(card.id, in: line) else { return }
        queueSend(card, before: before, verb: move.verb, via: via)
    }

    func queueSend(_ card: BoardCard, before: String, verb: CardVerbEvent, via: CardVia) {
        state.disarm()
        count(verb, card, via: via, column: BoardColumn.queue.rawValue)
        LastSends.run {
            record(card.id, await send(.queueMove(card.id, beforeId: before)))
            await refresh()
        }
    }

    func takeOut(_ card: BoardCard, via: CardVia) {
        state.disarm()
        count(.unqueue, card, via: via,
              column: card.isQueued ? BoardColumn.queue.rawValue : card.column)
        LastSends.run {
            record(card.id, await send(.unqueue(card.id)))
            await refresh()
        }
    }

    private func reset(_ id: String) {
        state.disarm()
        LastSends.run {
            record(id, await send(.reset(id, fields: [:])))
            await refresh()
        }
    }

    /// A press on the assistant: `ProviderChoice.write` turns it into the
    /// card's (tool, model) pair; Local is Claude on a local model.
    private func pick(_ picked: String, _ card: BoardCard) {
        guard let write = ProviderChoice.write(picked: picked, tool: card.tool,
                                               model: card.model,
                                               localModels: board.localModels)
        else { return }
        state.disarm()
        var fields: [String: String] = [:]
        // `tool` alone for an ordinary pick: the store clears a now-wrong
        // model itself. Local, or Claude from Local, names the model too.
        let tool: String? = write.tool != card.tool ? write.tool : nil
        if let tool { fields["tool"] = tool }
        if tool == nil || !write.model.isEmpty { fields["model"] = write.model }
        let id = card.id
        LastSends.run {
            record(id, await send(.update(id, fields: fields, skipPlanGate: false)))
            await refresh()
        }
    }

    /// The session a card's jump reaches (`CardSessionDoors.candidates`).
    func jumpRow(_ card: BoardCard) -> Agent? {
        let agents = client.snapshot.agents
        return CardSessionDoors.candidates(card)
            .compactMap { agents.row(session: $0)?.0 }
            .first(where: \.isJumpable)
    }

    /// What the card's window offers: its agent's chat and terminal.
    func sessionDoors(_ card: BoardCard) -> CardSessionDoors {
        let agents = client.snapshot.agents
        return CardSessionDoors.read(card, known: client.snapshot.generatedAt != 0) {
            agents.row(session: $0)?.0
        }
    }

    /// The agent's Chat in the main window, whatever terminal it runs in.
    func openChat(_ card: BoardCard) {
        let doors = sessionDoors(card)
        guard doors.standing == .open else { return }
        state.disarm()
        putAway(card.id)
        NotificationCenter.default.post(name: .panelShowSession, object: doors.session,
                                        userInfo: CardSessionDoors.userInfo(.chat))
    }

    /// `raw` is the card window's Terminal: the agent's Terminal tab, whichever
    /// it was left on.
    func jump(_ card: BoardCard, raw: Bool = false) {
        guard let row = jumpRow(card) else { return }
        state.disarm()
        putAway(card.id)
        if row.ownTerminal {
            // The agent's full pane, which is the live terminal.
            NotificationCenter.default.post(
                name: .panelShowSession, object: row.sessionId,
                userInfo: raw ? CardSessionDoors.userInfo(.terminal)
                    : ["terminal": true, "front": true])
            return
        }
        Task { @MainActor in
            let result = await client.act("reveal_session", session: row.sessionId)
            if result.ok {
                NotificationCenter.default.post(name: .panelDidJump, object: nil)
            } else {
                state.refuse(card.id, result.detail)
            }
        }
    }

    // MARK: - Refusals

    /// Try again under a refusal: counted, then the verb is pressed again, held
    /// or asked about as its first press was. The Mac re-runs every guard.
    func retry(_ card: BoardCard) {
        guard let offer = state.retryOffers[card.id] else { return }
        PanelUsage.shared.retryPressed(kind: offer.verb, refusal: offer.code)
        let verb = state.refusedVerbs[card.id]
            ?? (offer.verb == "board_refine" ? .refine : .start)
        clearRefusal(card.id, verb)
        if let card = current(card.id) { press(verb, card, via: from) }
    }

    /// The card's refusal put away by hand.
    func putAway(_ cardId: String) {
        state.refusals[cardId] = ""
        state.refusedVerbs[cardId] = nil
        state.retryOffers[cardId] = nil
    }

    /// A press of the refused verb (or a refusal that named none) clears it;
    /// another verb's press leaves it standing.
    private func clearRefusal(_ cardId: String, _ verb: CardVerb) {
        // A card that is tried again keeps no old word in the merge's result.
        state.mergeRun?.notes[cardId] = nil
        if let refused = state.refusedVerbs[cardId], refused != verb { return }
        putAway(cardId)
    }

    private func record(_ id: String, _ result: ActionResult, press: CardVerb? = nil) {
        if !result.ok {
            state.refuse(id, result.detail, press: press)
        } else if state.refusedVerbs[id] == press {
            // The same press went through this time.
            putAway(id)
        }
    }

    private func verbSend(_ card: BoardCard, _ write: CardSend, verb: CardVerb,
                          daemon: String) async {
        let press = state.markVerb(card, verb: verb)
        let result = await send(write)
        if !result.ok {
            state.releaseVerb(card.id, press)
            state.noteRefusal(card.id, verb: daemon, result: result, press: verb)
        }
        await refresh()
    }

    private func plainSend(_ id: String, _ write: CardSend, verb: CardVerb,
                           daemon: String) async {
        let result = await send(write)
        if !result.ok { state.noteRefusal(id, verb: daemon, result: result, press: verb) }
        await refresh()
    }

    // MARK: - The wire

    private func count(_ verb: CardVerbEvent, _ card: BoardCard, via: CardVia,
                       working: Bool? = nil, column: String? = nil) {
        PanelUsage.shared.cardVerb(verb, via: via, column: column ?? card.column,
                                   source: card.source, working: working)
    }

    private func refresh() async {
        if transport == nil { await client.refresh() }
    }

    private func send(_ write: CardSend) async -> ActionResult {
        if let transport { return await transport(write) }
        switch write {
        case .answer(let id, let words, let question):
            return await client.answerDecision(cardId: id, answer: words,
                                               expectedQuestion: question)
        case .dispatch(let id, let skip, let own):
            return await client.boardDispatch(id, skipPlanGate: skip, ownTerminal: own)
        case .refine(let id): return await client.boardRefine(id)
        case .update(let id, let fields, let skip):
            return await client.boardUpdate(id, fields: fields, skipPlanGate: skip)
        case .reset(let id, let fields):
            return await client.boardReset(id, fields: fields)
        case .reorder(let id, let column, let beforeId, let skip):
            return await client.boardReorder(id, column: column, beforeId: beforeId,
                                             skipPlanGate: skip)
        case .delete(let id): return await client.boardDelete(id)
        case .merge(let id, let tip): return await client.boardMerge(id, expectedTip: tip)
        case .fix(let id): return await client.boardMergeFix(id)
        case .reviewMerge(let id): return await client.boardReviewMerge(id)
        case .reviewRun(let id): return await client.boardReviewRun(id)
        case .reviewed(let id): return await client.boardReview(id)
        case .promote(let id): return await client.boardPromote(id)
        case .unqueue(let id): return await client.boardUnqueue(id)
        case .queueMove(let id, let beforeId):
            return await client.boardQueueMove(id, beforeId: beforeId)
        case .startWhenPlanned(let id, let on):
            return await client.boardStartWhenPlanned(id, on: on)
        case .approve(let id, let path, let digest):
            return await client.approvePlan(cardId: id, planPath: path, digest: digest)
        case .check(let path, let status, let note):
            return await client.boardManualOutcome(path: path, status: status, note: note)
        case .checked(let id): return await client.boardManualClear(id)
        }
    }
}
