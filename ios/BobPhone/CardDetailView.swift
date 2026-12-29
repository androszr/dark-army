import SwiftUI

/// Where a plan's plain half ends. The `/buildidea` template writes one H2 between
/// the person's zone (header list, what / how / how-you-know) and the
/// implementer's zone; the card window and the phone fold everything from
/// that line down behind a chevron. A plan with no such heading — one written
/// before the template carried it — is shown whole. Lossless: `summary +
/// detail == source` whenever `detail` is non-nil. Byte-identical on the
/// Mac (`panel/Sources/BobPanel/PlanDiagram.swift`), pinned by
/// `host/tests/test_phone_plan_fold.py`.
enum PlanSplit {
    static let marker = "## Technical detail"
    static func split(_ source: String) -> (summary: String, detail: String?) {
        let lines = source.split(separator: "\n", omittingEmptySubsequences: false)
        guard let at = lines.firstIndex(where: {
            $0.trimmingCharacters(in: .whitespaces) == marker
        }) else { return (source, nil) }
        let summary = lines[..<at].joined(separator: "\n") + "\n"
        let detail = lines[at...].joined(separator: "\n")
        return (summary, detail)
    }
}

/// `PlanSplit.split`, run once per plan text: a card screen redraws on every
/// keystroke and every poll, and the plan it shows has not changed. One
/// entry, keyed on the whole source, so a changed plan always re-folds.
@MainActor
enum PlanSplitMemo {
    private static var source: String?
    private static var folded: (summary: String, detail: String?) = ("", nil)
    private(set) static var folds = 0

    static func split(_ text: String) -> (summary: String, detail: String?) {
        if let held = source, held == text { return folded }
        folded = PlanSplit.split(text)
        source = text
        folds += 1
        return folded
    }
}

/// Card screen: the state first, the one bar always.
///
/// Asks the Mac for this one card in full the moment it opens (`fetchCard`),
/// because the live frame deliberately carries only a *preview* of a card's
/// instructions — a phone living off that frame could start work it could not
/// read. The full text, the plan document the card points at, the editors and
/// the plan approval all hang off that one read; Save is held, saying why,
/// until it lands, so a correction can never overwrite good instructions with
/// a shortened copy of themselves.
///
/// The sentence it opens on comes from `CardStateRule`, the bar's face from
/// `CardBarRule`, the tabs and pages from `PhoneCardLayout`
/// (`docs/phone-contract.md`, *A card shows its state first*). The Details
/// page is `CardDetailsPage.swift`, the Edit page `CardEditPage.swift`.
///
/// `@MainActor`, and the reason is the press: every method here starts a
/// `Task` for `send`, and a `Task` made inside a method that is not isolated
/// runs off the main actor — so the `pressed` write landed on a background
/// thread and no redraw followed until the next unrelated one (a return to the
/// app, on 21 Sep 2026).
@MainActor
struct PhoneCardDetailView: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @StateObject var retained: PhoneCardDraftState

    init(seed: BoardCard, client: PhoneClient, retained: PhoneCardDraftState? = nil,
         page: PhoneCardLayout.Page = .card, tab: PhoneCardLayout.Tab = .summary,
         opened: CardWriteKind? = nil, asking: AnotherPass.Draft? = nil) {
        self.seed = seed
        self.client = client
        _retained = StateObject(wrappedValue: retained ?? PhoneCardDraftState())
        // The change box already open, for the card pictures, which always
        // hand their own state in.
        if let asking {
            retained?.changeColumn = "backlog"
            retained?.changeDraft = asking
        }
        _page = State(initialValue: page)
        _tab = State(initialValue: tab)
        _opened = State(initialValue: opened)
    }

    let seed: BoardCard
    @ObservedObject var client: PhoneClient
    @Environment(\.dismiss) var dismiss
    @Environment(\.phoneSheetChrome) var chrome
    @Environment(\.dynamicTypeSize) var dynamicTypeSize
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @ObservedObject var presses = LookPresses.shared

    var note: String {
        get { retained.note }
        nonmutating set { retained.note = newValue }
    }
    /// The card id whose GOAL THREAD block was last counted, so the event
    /// fires once per card open and not on every redraw.
    @State var threadCountedFor = ""
    /// Which control made the press in play. The queue's mark says *a* press
    /// for this card is queued, on its way or landed; this says which wears it.
    @State var pressed: Pressed?
    /// The receipt whose refusal this screen last acted on, so one refusal is
    /// read once and not on every redraw.
    @State private var readNote = ""
    /// The verb, kind and receipt of the refusal in the bar.
    @State var refusalAction = ""
    @State var refusalIsPlanGate = false
    @State var refusalIsPlanChanged = false
    @State private var refusalWasMove = false
    @State private var refusalOwnTerminal = false
    /// A Retry the Mac's refusal makes sense of (`RefusalRecovery.move ==
    /// .offerRetry`).
    @State var retryOffer: QueueNote?
    /// A confirmed Remove is in the queue. The screen stays while the press is
    /// in play, so a refusal from the Mac's re-check has a screen to land on,
    /// and pops once the board stops listing the card.
    @State var deleteQueued = false
    @State var page: PhoneCardLayout.Page
    @State var tab: PhoneCardLayout.Tab
    /// The text box the person opened in the bar.
    @State var opened: CardWriteKind?
    /// The one question before a press that cannot be taken back.
    @State var ask: LookAsk?
    /// The parked question's whole text, folded until pressed.
    @State private var readAll = false
    @State var ticked: Set<Int> = []
    @State var decisionsOpen = false
    @State var instructionsOpen = false
    /// The outcome's revision the person was looking at when they pressed
    /// Not quite.
    @State var outcomeRevision = 0
    @State private var notQuiteKey = (signature: "", key: "")

    /// The card as this phone holds it, or nil until the read lands, and on an
    /// older Mac for ever — which is what holds Save and hides Approve.
    var cardFull: CardFull? {
        get { retained.cardFull }
        nonmutating set { retained.cardFull = newValue }
    }
    var draftTitle: String {
        get { retained.draftTitle }
        nonmutating set { retained.draftTitle = newValue }
    }
    var draftSummary: String {
        get { retained.draftSummary }
        nonmutating set { retained.draftSummary = newValue }
    }
    var draftPrompt: String {
        get { retained.draftPrompt }
        nonmutating set { retained.draftPrompt = newValue }
    }
    var draftArea: String {
        get { retained.draftArea }
        nonmutating set { retained.draftArea = newValue }
    }
    /// The importance number, as typed: `""` is "no opinion", `"0"` is the
    /// lowest score. A string, because the Mac's `_board_fields` turns a JSON
    /// `0` into `""`.
    var draftPriority: String {
        get { retained.draftPriority }
        nonmutating set { retained.draftPriority = newValue }
    }
    var draftFor: String {
        get { retained.draftFor }
        nonmutating set { retained.draftFor = newValue }
    }
    var draftTouched: Bool {
        get { retained.draftTouched }
        nonmutating set {
            // The first keystroke pins the revision the text was typed
            // against; a restored draft arrives with it already pinned
            // (`PhonePlace.CardDraft.baseRevision`). Untouched, nothing is.
            if newValue, !retained.draftTouched, retained.editRevision == nil {
                retained.editRevision = seedRevision
                retained.editBase = seededStated
            }
            if !newValue { retained.editRevision = nil }
            if !newValue { retained.editBase = nil }
            retained.draftTouched = newValue
        }
    }
    var editing: Bool {
        get { retained.editing }
        nonmutating set { retained.editing = newValue }
    }
    /// The Mac's own copy, reported inside a `CARD_CHANGED_REFUSAL`.
    var conflict: CardStated? {
        get { retained.conflict }
        nonmutating set { retained.conflict = newValue }
    }
    var cachedPlanText: String? {
        get { retained.cachedPlanText }
        nonmutating set { retained.cachedPlanText = newValue }
    }
    var planDetailOpen: Bool {
        get { retained.planDetailOpen }
        nonmutating set { retained.planDetailOpen = newValue }
    }
    var messageText: String {
        get { retained.messageText }
        nonmutating set { retained.messageText = newValue }
    }
    /// Whether a message has been written into the queue from this screen;
    /// what is drawn is `sendLine`, read off the receipt.
    var sendNote: String {
        get { retained.sendNote }
        nonmutating set { retained.sendNote = newValue }
    }

    /// The message box's confirmation, read off the message's own receipt each
    /// draw — the queue's line while it is queued or going out, "Sent." once it
    /// landed — and nothing while the Mac's words about it are the note.
    var sendLine: String {
        guard !sendNote.isEmpty else { return "" }
        switch client.queuedState(action: PhoneActions.boardMessage,
                                  for: card.id) {
        case .queued: return ReceiptLedger.queuedLine
        case .sending: return ReceiptLedger.sendingLine
        case .sent: return ReceiptLedger.unansweredLine
        case .accepted: return ReceiptLedger.sentLine
        case .stuck, .refused: return ""
        case .done, nil: return "Sent."
        }
    }
    /// The tick as this phone has just set it, until the Mac's own board says
    /// the same thing.
    @State var pendingStartWhenPlanned: Bool?
    /// The note typed under Failed on a card flagged with a check file.
    @State var manualNote = ""
    /// The answer being typed to the question parked on this card.
    @State var decisionDraft = ""
    @State var notQuiteDraft = ""
    @State var ownWords = ""
    /// The CHANGES page (`card_changes`), fetched when Work opens and held for
    /// this screen's life. View state only.
    @State var changes: CardChangesReport?
    @State var changesFailed = false
    @State var openChangeFile: Int?
    @State var changeDiff: CardChangeDiff?

    /// The *What should change?* box, held on the rung with the other typed
    /// words (`PhoneCardDraftState`).
    private var changeColumn: String? {
        get { retained.changeColumn }
        nonmutating set { retained.changeColumn = newValue }
    }
    private var changeDraft: AnotherPass.Draft? {
        get { retained.changeDraft }
        nonmutating set { retained.changeDraft = newValue }
    }
    private var changeDoneAt: Double? {
        get { retained.changeDoneAt }
        nonmutating set { retained.changeDoneAt = newValue }
    }
    @FocusState private var changeFocused: Bool
    /// Set by the press that opens the box and spent by its first
    /// appearance: a remount (another tab, a return) raises no keyboard.
    @State private var focusChangeOnArrival = false
    /// Stepped by each press that asks for the box; the page scrolls on it.
    @State private var changeAsks = 0

    /// The controls on this screen that wear the queue's mark themselves.
    enum Pressed {
        case move, reorder, save, approve, message, startWhenPlanned,
             dependencies, delete, anotherPass, other
    }

    var board: Board { client.snapshot.board }

    /// This card as the phone itself holds it.
    var cached: CachedCard? { client.cardCache.card(seed.id) }

    var card: BoardCard {
        let row = client.boardCard(id: seed.id) ?? seed
        guard let listed = cardFull?.listed else { return row }
        return ShortRow.completed(row, with: listed)
    }

    /// Whether `card` is the live frame's copy rather than the `seed`
    /// fallback. The presses that echo what the Mac is showing draw only off a
    /// live card.
    var cardIsLive: Bool {
        client.boardCard(id: seed.id) != nil
    }

    var startWhenPlannedShown: Bool {
        pendingStartWhenPlanned ?? card.startWhenPlanned
    }

    var isBusy: Bool {
        card.linkState == "dispatching" || card.linkState == "live"
            || card.refineState == "dispatching" || card.refineState == "live"
    }

    /// The word the pressed control wears — QUEUED, SENDING…, SENT.
    var mark: String { client.queueMark(for: card.id) ?? "SENDING…" }

    /// The same word as a screen reader says it.
    var spokenMark: String { Receipt.spoken(mark: mark) }

    /// A confirmed Remove for this card, from the instant it goes out until
    /// the board stops listing the card.
    var settlingHere: Bool {
        client.cardLeaving(card.id)
    }

    /// Every acting control dims while the card is on its way out, and with
    /// **nothing else**: a press is queued, not awaited.
    var sending: Bool { settlingHere }

    /// The one seam every press that is not held goes through.
    ///
    /// Two routes. A press whose *reply body* this screen reads — the guarded
    /// Save (`expected_revision`, whose 409 carries the Mac's copy) — stays on
    /// the synchronous `post`. Every other verb is written into the queue and
    /// comes back at once. `synchronous` takes the first route for a press that
    /// must never be banked: Move up / Move down.
    func send(_ action: String, _ fields: [String: String],
              as slot: Pressed,
              refreshAfter: Bool = true,
              synchronous: Bool = false) async -> PhoneActionResult {
        // A question raised over the card as it was must not fire after a write.
        ask = nil
        pressed = slot
        let scope = card.id
        if synchronous || fields["expected_revision"] != nil {
            defer { pressed = nil }
            return await client.post(action: action, fields: fields,
                                     scope: scope, refreshAfter: refreshAfter)
        }
        let result = await client.enqueue(action: action, fields: fields,
                                          scope: scope)
        if !result.ok || client.queueMark(for: scope) == nil { pressed = nil }
        return result
    }

    /// The Board tab's swipe reads this same rule, so it lives in
    /// `PhoneCardSwipe.canStart` (`CardSwipe.swift`).
    var canStart: Bool {
        PhoneCardSwipe.canStart(card: card, dispatchEnabled: board.dispatchEnabled)
    }

    /// Start in a new tab: Dark Army's own terminal for a card that has none.
    /// Absent when Start already does that, or against a Mac that ignores it.
    var canSpawnHere: Bool {
        canStart
            && board.ownTerminalSpawnSupported
            && !board.ownTerminalEnabled
    }

    var canRefine: Bool {
        PhoneRowSelection.tickable("prep", card: card,
                                   dispatchEnabled: board.dispatchEnabled)
    }

    /// Same as the Mac's `doneClears`: a live arrival in Done disposes the
    /// bound tab. Codex never — Dark Army cannot type there.
    var doneClears: Bool {
        guard card.tool != "codex" else { return false }
        return card.linkState == "dispatching"
            || (card.linkState == "live" && !card.sessionId.isEmpty)
    }

    var startsUnplanned: Bool { card.planPath.isEmpty && !card.isScout }

    /// The plan was approved and its words have changed since: what the Mac's
    /// plan gate refuses.
    var planChangedSinceApproval: Bool {
        guard let plan, plan.available, !plan.digest.isEmpty,
              !card.planApproved.isEmpty else { return false }
        return card.planApproved != plan.digest
    }

    /// Whether the assistant is still the person's to choose.
    var canRetool: Bool {
        card.sessionId.isEmpty
            && card.linkState != "dispatching"
            && card.column != "done"
    }

    // MARK: - What the card is doing

    /// The session this card is about: its own, or the planning one.
    var sessionId: String {
        !card.sessionId.isEmpty ? card.sessionId
            : (card.isRefining ? card.refineSessionId : "")
    }

    var sessionRow: (agent: Agent, bucket: String)? {
        client.fleetRow(session: sessionId).map { (agent: $0.0, bucket: $0.1) }
    }

    /// The stages running under this card's session right now.
    var liveStageNames: Set<String> {
        guard let row = sessionRow else { return [] }
        return Set(row.agent.subagentRows.map(\.label).filter { !$0.isEmpty })
    }

    /// The person this card is about: the bound agent, else the area's usual
    /// lead, else nobody — never a hashed stranger.
    var face: (slug: String, state: LookFace.State)? {
        if let row = sessionRow {
            let state: LookFace.State = row.bucket == "waiting" ? .needsYou
                : (row.bucket == "running" ? .working : .quiet)
            return (Cast.character(for: row.agent), state)
        }
        let lead = card.leadFace.isEmpty ? Areas.anchor(card.area) : card.leadFace
        guard !lead.isEmpty else { return nil }
        return (lead, .quiet)
    }

    var agentName: String {
        guard let row = sessionRow else { return "" }
        return row.agent.nickname
    }

    var stateFacts: CardStateFacts {
        var facts = client.cardStateFacts(for: card)
        // The bar asks for an answer, so the first sentence says so too.
        if sessionQuestion != nil { facts.bucket = "waiting" }
        return facts
    }

    var reading: CardStateReading {
        CardStateRule.read(card, facts: stateFacts,
                           now: client.snapshot.generatedAt)
    }

    /// Where this card is in its life, off the snapshot's copy.
    var stage: CardSections.Stage {
        CardSections.stage(column: card.column, linkState: card.linkState,
                           manualCheckDue: card.manualCheckDue,
                           runActive: card.runActive || card.beingWorked == true)
    }

    // MARK: - What the card offers

    var showsMerge: Bool {
        cardIsLive && board.mergeWritable
            && card.mergeState != "queued"
            && CardMerge.offered(column: card.column, branch: card.worktreeBranch,
                                 mergeState: card.mergeState,
                                 manualDue: !card.manualSteps.isEmpty,
                                 daemonOffers: card.mergeOffered)
    }

    var showsMergeFix: Bool {
        cardIsLive && board.mergeWritable
            && CardMerge.fixOffered(mergeState: card.mergeState,
                                    daemonOffers: card.mergeOffered,
                                    fixRunning: card.mergeFixRunning)
    }

    var showsReviewRun: Bool {
        cardIsLive && board.reviewRunWritable
            && CardMerge.reviewOffered(column: card.column,
                                       branch: card.worktreeBranch,
                                       reviewRunning: card.reviewRunning,
                                       manualDue: !card.manualSteps.isEmpty,
                                       daemonOffers: card.mergeOffered)
    }

    /// Review & merge: the Mac's own `review_merge_offered` on a live Done
    /// card — also while a manual check is still open — and `merge_writable`.
    var showsReviewMerge: Bool {
        cardIsLive && board.mergeWritable
            && card.mergeState != "queued"
            && CardMerge.reviewMergeOffered(
                column: card.column, branch: card.worktreeBranch,
                running: card.reviewMergeRunning || card.reviewRunning,
                daemonOffers: card.reviewMergeOffered)
    }

    /// The Mac's on-open read says it will not serve this card's check file
    /// any more, so Passed / Failed would be refused: Mark checked comes back.
    var manualCheckRefused: Bool {
        fetched != nil && cardFull?.manualCheck?.available == false
    }

    var manualCheckRefusal: String {
        let reason = cardFull?.manualCheck?.reason ?? ""
        return reason.isEmpty ? "the check file cannot be read"
                              : "the check file cannot be read — \(reason)"
    }

    var offersManualClear: Bool {
        PhoneCardAck.showsManualClear(card: card, board: board)
            || (manualCheckRefused
                && PhoneCardAck.showsManualClearOverRefusedFile(card: card, board: board))
    }

    var offersManualOutcome: Bool {
        cardIsLive && !card.manualCheckPath.isEmpty && !manualCheckRefused
            && PhoneCardAck.showsManualOutcome(card: card, board: board)
    }

    var offersMarkRead: Bool {
        cardIsLive && PhoneCardAck.showsReview(card: card, board: board)
    }

    var canPromote: Bool {
        cardIsLive && board.promoteSupported && card.isScout
            && !card.reportPath.isEmpty && card.column == "done"
    }

    /// Whether a waiting decision's Answer is on this screen.
    var answerOffered: Bool {
        cardIsLive && PhoneCardAck.showsDecisionAnswer(card: card, board: board)
    }

    /// The parked question is the one being answered: a session's own
    /// question or a permission comes first, on the page, the bar and the
    /// text box alike.
    var answersParked: Bool { answerOffered && sessionQuestion == nil }

    /// Whether this card's assistant can be typed at from here. Every term is
    /// the Mac's own answer, re-checked at the press; the last is the version
    /// marker.
    var canMessageSession: Bool {
        guard board.cardMessageWritable, card.linkState == "live",
              !card.sessionId.isEmpty,
              let (row, _) = client.fleetRow(session: card.sessionId)
        else { return false }
        return row.canMessage
    }

    /// A run that has ended on a card still In progress, or whose assistant
    /// the Mac says has stopped (`being_worked` false; an older Mac says
    /// nothing, which offers nothing). Not while a run is dispatching or
    /// refining.
    var showsDoneClose: Bool {
        cardIsLive
            && card.column == "in_progress"
            && (stage == .ended
                || (stage == .running
                    && CardActionWeight.turnOver(beingWorked: card.beingWorked)))
            && card.linkState != "dispatching"
            && card.refineState != "dispatching"
            && card.refineState != "live"
    }

    /// What this screen can reach from where it is; the rule turns it into
    /// the one verb the card leads with.
    var reach: CardSections.Reach {
        CardSections.Reach(
            canRefine: canRefine && !card.noWorkDue,
            canStart: canStart && !card.noWorkDue,
            canReply: canMessageSession,
            canMarkChecked: cardIsLive
                && offersManualClear
                && card.manualCheckDue,
            canMarkDone: card.column == "in_progress" && !isBusy,
            canReview: offersMarkRead,
            canReviewMerge: showsReviewMerge,
            canMerge: showsMerge,
            canFix: showsMergeFix,
            canAnswer: answerOffered)
    }

    var nextAction: CardSections.NextAction {
        CardSections.nextAction(stage: stage, reach: reach)
    }

    /// The session's open question, where the card is not finished.
    var sessionQuestion: (agent: Agent, shape: CardBarQuestion)? {
        guard card.column != "done", let row = sessionRow else { return nil }
        let agent = row.agent
        if client.snapshot.permissions.contains(where: { $0.sessionId == sessionId }) {
            return (agent, .openAgent)
        }
        let options = agent.question.options
        guard !options.isEmpty else { return nil }
        if agent.canType && agent.questionList.count <= 1 && !agent.question.multiSelect
            && options.count <= 4 {
            return (agent, .pickOne(options.count))
        }
        return (agent, .openAgent)
    }

    var approvalOpen: Bool {
        guard board.planApprovalSupported, let plan, plan.available,
              !plan.digest.isEmpty else { return false }
        return PlanApprovalStatus.decide(approved: card.planApproved, digest: plan.digest,
                                         approvedAt: card.planApprovedAt).offersButton
    }

    /// An answer is scoped to the session, not the card, so its mark and the
    /// Mac's refusal are read from there.
    var answerMark: String? {
        AnswerBox.isAnswer(client.queuedReceipt(for: sessionId)?.action)
            ? client.queueMark(for: sessionId) : nil
    }

    var answerNote: QueueNote? {
        let found = client.queueNote(for: sessionId)
        return AnswerBox.isAnswer(found?.action) ? found : nil
    }

    /// Which question typed words are for.
    var answerSubject: String {
        let question = sessionQuestion?.agent.question
        return CardAnswerSubject.key(decision: answersParked ? card.decisionQuestion : nil,
                                     id: question?.id ?? "", text: question?.text ?? "")
    }

    // MARK: - The bar

    var barInputs: CardBarInputs {
        let now = reading
        var i = CardBarInputs()
        i.opened = opened
        i.held = CardPress.held(card: card.id) != nil
        i.refused = !note.isEmpty
        i.mark = client.queueMark(for: card.id).map { Receipt.spoken(mark: $0) } ?? ""
        if i.mark.isEmpty, let answer = answerMark { i.mark = Receipt.spoken(mark: answer) }
        i.removing = settlingHere
        i.onEditPage = page == .edit
        i.onPlanTab = page == .card && tab == .plan
        i.onWorkTab = page == .card && tab == .work
        i.approvalOpen = approvalOpen
        i.canMessage = canMessageSession
        i.question = sessionQuestion?.shape ?? .none
        i.parkedAnswer = answersParked
        i.parkedChoices = answersParked && card.decisionChoices != nil
        i.checkOutcome = offersManualOutcome && card.manualCheckDue
        i.markChecked = cardIsLive && offersManualClear && card.manualCheckDue
        i.doneOffered = showsDoneClose
        i.deleteOffered = card.noWorkDue
        // Clearing a place in line is the one verb every Mac takes.
        i.canTakeOut = card.queueState == "queued"
        i.kind = now.kind
        i.headline = now.headline
        i.short = now.short
        i.nextAction = nextAction
        i.column = card.column
        i.cardKind = card.kind
        i.reviewMergeOffered = showsReviewMerge
        i.fixOffered = showsMergeFix
        i.answerOffered = answerOffered
        i.working = card.beingWorked ?? false
        return i
    }

    var barFace: CardBarFace {
        let inputs = barInputs
        let face = CardBarRule.face(inputs)
        // A finished scout with a report makes a card from here, never over
        // a press on its way or a card on its way out.
        if case .waiting = face, canPromote, page != .edit,
           inputs.mark.isEmpty, !inputs.removing {
            return .verb(.promote, filled: false)
        }
        return face
    }

    var barState: LookBarState {
        // None on the Edit page: a verb there would act without the words
        // typed above it.
        let menu = page == .edit ? [] : menuVerbs(from: "menu", besides: barFace)
        switch barFace {
        case .write(let kind):
            return .write(writeBar(kind, cancel: { opened = nil }))
        case .holding:
            guard let press = CardPress.held(card: card.id) else {
                return .waiting(words: reading.short, more: menu)
            }
            let verb = CardPress.verb(of: press)
            return .holding(words: verb.map(CardVerbWords.held) ?? press.words,
                            since: press.since) {
                PhoneAnalytics.shared.undoPressed(verb)
                CardPress.undo(card: card.id)
            }
        case .refused:
            return refusedState(menu)
        case .waiting(let words, let takeOut):
            let verb = takeOut
                ? barVerb(.takeOut, filled: false, from: "bar") : nil
            return .waiting(words: words, detail: waitingDetail, verb: verb, more: menu)
        case .approve:
            return .verbs(main: LookVerb(id: "approve", title: CardVerbWords.title(.approve),
                                         symbol: CardVerbWords.symbol(.approve), role: .main) {
                              press(.approve, from: "bar")
                          },
                          second: LookVerb(id: "change", title: "Change\u{2026}", symbol: nil,
                                           role: .plain) { page = .edit },
                          more: menu)
        case .message:
            return .write(writeBar(.message, cancel: nil))
        case .answers:
            if let question = sessionQuestion?.agent.question {
                return .answers(answerOptions(question), chosen: nil, pick: { option in
                    pickAnswer(option, question: question)
                }, writeOwn: { opened = .answer })
            }
            // The press answers the question these buttons were drawn from.
            let drawn = card
            guard answersParked, let choices = drawn.decisionChoices else {
                return .waiting(words: reading.short, more: menu)
            }
            return .answers(choiceOptions(choices), chosen: nil, pick: { option in
                pickChoice(option, of: drawn)
            }, writeOwn: { opened = .answer })
        case .openAgent:
            return .verbs(main: LookVerb(id: "answer", title: CardVerbWords.title(.answer),
                                         symbol: nil, role: .main) { openAgent() },
                          more: menu)
        case .parked:
            return .write(writeBar(.answer, cancel: nil))
        case .check(let outcome):
            if outcome {
                return .verbs(main: barVerb(.passed, filled: true, from: "bar"),
                              second: barVerb(.failed, filled: false, from: "bar"),
                              more: menu)
            }
            return .verbs(main: barVerb(.markChecked, filled: true, from: "bar"), more: menu)
        case .verb(let verb, let filled):
            var title = CardVerbWords.title(verb)
            if verb == .merge && card.mergeState != "" && card.mergeState != "merged" {
                title = "Merge again"
            }
            var button = barVerb(verb, filled: filled, from: "bar")
            button.title = title
            return .verbs(main: button, more: menu)
        }
    }

    /// What stands under a waiting bar: the estimate, the Mac's words.
    private var waitingDetail: String {
        let now = reading
        if !now.timeLeft.isEmpty { return now.timeLeft }
        return now.kind == .inLine ? card.queueReason : ""
    }

    func barVerb(_ verb: CardVerb, filled: Bool, from: String) -> LookVerb {
        LookVerb(id: verb.rawValue, title: CardVerbWords.title(verb),
                 symbol: CardVerbWords.symbol(verb),
                 role: verb == .remove ? .destructive : (filled ? .main : .plain)) {
            press(verb, from: from)
        }
    }

    private func refusedState(_ menu: [LookVerb]) -> LookBarState {
        let start = refusalAction == PhoneActions.boardDispatch
            || refusalAction == PhoneActions.boardUpdate && refusalIsPlanGate
        var way: LookVerb?
        if refusalIsPlanGate {
            way = canRefine
                ? barVerb(.refine, filled: true, from: "refused")
                : barVerb(.startUnplanned, filled: false, from: "refused")
        } else if refusalIsPlanChanged {
            way = LookVerb(id: "read", title: "Read the plan", symbol: "doc.text",
                           role: .main) {
                clearRefusal()
                page = .card
                tab = .plan
            }
        } else if let offer = retryOffer {
            way = LookVerb(id: "retry", title: "Try again", symbol: "arrow.clockwise",
                           role: .main) { retry(offer) }
        }
        return .refused(words: start ? "Not started" : "Not done", retry: way,
                        detail: note,
                        verb: LookVerb(id: "dismiss", title: "Close", role: .plain) {
                            clearRefusal()
                        },
                        more: menu)
    }

    func clearRefusal() {
        note = ""
        retryOffer = nil
        refusalAction = ""
        refusalIsPlanGate = false
        refusalIsPlanChanged = false
        refusalWasMove = false
        refusalOwnTerminal = false
    }

    private func answerOptions(_ question: AgentQuestion) -> [LookOption] {
        question.options.enumerated().map { index, label in
            LookOption(id: String(index), label: label,
                       detail: question.detail(at: index),
                       recommended: label.localizedCaseInsensitiveContains("recommended"))
        }
    }

    private func choiceOptions(_ choices: DecisionChoices) -> [LookOption] {
        choices.options.enumerated().map { index, choice in
            // Said in words, not only by the fill and the first place.
            let why = index > 0 ? choice.detail
                : choice.detail.isEmpty ? "Recommended."
                : "Recommended. " + choice.detail
            return LookOption(id: String(index), label: choice.label,
                              detail: why, recommended: index == 0)
        }
    }

    /// One press on a parked question's choice: the typed answer's own path,
    /// asked about first where the question is risky.
    private func pickChoice(_ option: LookOption, of drawn: BoardCard) {
        guard let choices = drawn.decisionChoices, let index = Int(option.id),
              choices.options.indices.contains(index) else { return }
        let words = choices.options[index].answer
        let fields = PhoneCardAck.decisionAnswerFields(drawn, answer: words)
        let client = client, id = drawn.id, state = reading.kind
        let act = {
            PhoneAnalytics.shared.cardVerbPressed(.answer, from: "bar", state: state)
            hold(.answer) {
                client.enqueueHeld(action: PhoneActions.boardDecisionAnswer,
                                   fields: fields, scope: id)
            }
        }
        guard choices.risky else { return act() }
        ask = LookAsk(id: "risky-answer", title: "Send this answer?", detail: words,
                      act: "Send", keep: "Not yet", perform: act)
    }

    private func pickAnswer(_ option: LookOption, question: AgentQuestion) {
        guard let index = Int(option.id) else { return }
        PhoneAnalytics.shared.cardVerbPressed(.answer, from: "bar", state: reading.kind)
        let client = client, session = sessionId
        hold(.answer, answering: session) {
            AnswerBox.pick(index: index, question: question,
                           session: session, client: client)
        }
    }

    func openAgent() {
        guard let row = sessionRow, let category = Category(rawValue: row.bucket) else { return }
        sheets.show(.agent(row.agent, category))
    }

    /// One text box, four uses, each with its own draft.
    private func writeBar(_ kind: CardWriteKind, cancel: (() -> Void)?) -> LookWriteBar {
        switch kind {
        case .message:
            let name = agentName.isEmpty ? "the agent" : agentName
            return LookWriteBar(prompt: "Message \(name)", text: $retained.messageText,
                                mic: "card-message-\(card.id)", cancel: cancel) {
                Task { await sendMessage() }
            }
        case .answer:
            return LookWriteBar(prompt: CardBarFace.parked.words,
                                text: answersParked ? $decisionDraft : $ownWords,
                                mic: "card-answer-\(card.id)", cancel: cancel) {
                sendWrittenAnswer()
            }
        case .failed:
            return LookWriteBar(prompt: CardBarFace.write(.failed).words, text: $manualNote,
                                mic: "card-failed-\(card.id)", cancel: cancel) {
                sendFailed()
            }
        case .notQuite:
            return LookWriteBar(prompt: CardBarFace.write(.notQuite).words,
                                text: $notQuiteDraft,
                                mic: "card-outcome-\(card.id)", cancel: cancel) {
                Task { await sendNotQuite() }
            }
        }
    }

    private func sendWrittenAnswer() {
        PhoneAnalytics.shared.cardVerbPressed(.answer, from: "bar", state: reading.kind)
        let client = client, id = card.id
        if answersParked {
            // The echo is the question on the live card at this tap.
            let fields = PhoneCardAck.decisionAnswerFields(
                card, answer: String(decisionDraft.prefix(1000)))
            opened = nil
            let draft = $decisionDraft, sent = decisionDraft
            hold(.answer) {
                let result = client.enqueueHeld(action: PhoneActions.boardDecisionAnswer,
                                                fields: fields, scope: id)
                // Written down: the box does not offer the same words again.
                if result.ok && draft.wrappedValue == sent { draft.wrappedValue = "" }
                return result
            }
        } else if let question = sessionQuestion?.agent.question {
            let text = ownWords, session = sessionId, held = retained
            opened = nil
            Task {
                let refused = await AnswerBox.answerInOwnWords(
                    text: text, question: question, session: session, client: client)
                if refused.isEmpty { ownWords = "" } else { held.note = refused }
            }
        }
    }

    private func sendFailed() {
        press(.failed, from: "bar", written: true)
    }

    private func sendNotQuite() async {
        let text = notQuiteDraft
        // The same words at the same revision are one decision, so a replay
        // keeps its key; other words are a new one.
        let signature = "\(outcomeRevision)|\(PhoneOutcomeDecision.note(text))"
        if notQuiteKey.signature != signature {
            notQuiteKey = (signature, UUID().uuidString)
        }
        let result = await client.post(
            action: PhoneActions.boardRequestRevision,
            fields: PhoneOutcomeDecision.fields(
                cardId: card.id, revision: outcomeRevision,
                key: notQuiteKey.key, note: text),
            scope: card.id)
        if result.ok {
            notQuiteDraft = ""
            opened = nil
        } else {
            note = result.detail
            opened = nil
        }
    }

    // MARK: - The presses

    /// Hold a verb for five seconds, Face ID first where the phone is away.
    /// `answering` is the session whose question this press answers.
    private func hold(_ verb: CardVerb, answering: String? = nil,
                      send: @escaping @MainActor () -> PhoneActionResult) {
        let id = card.id, title = card.title, client = client, held = retained
        Task {
            let ok = await CardPress.hold(verb, card: id, title: title, client: client) {
                let result = send()
                if !result.ok { held.note = result.detail }
            }
            if !ok {
                held.note = ReceiptLedger.faceNeededLine
            } else if let answering {
                // The later press wins (`AnswerBox.queue`'s rule).
                VerdictHold.answers.drop(prefix: PressID.answerPrefix(session: answering))
            }
        }
    }

    /// The one press every verb goes through, from the bar, the menu or a
    /// refusal. Fields and echoes are read off the live card at the tap, and
    /// a held press carries only them and the client.
    func press(_ verb: CardVerb, from: String, written: Bool = false) {
        // A card on its way out takes no more presses.
        guard !sending else { return }
        var verb = verb
        if verb == .failed && !written {
            opened = .failed
            return
        }
        if (verb == .start || verb == .startHere) && (startsUnplanned || refusalIsPlanGate) {
            if verb == .start { verb = .startUnplanned }
        } else if verb == .start && planChangedSinceApproval {
            verb = .startChanged
        }
        PhoneAnalytics.shared.cardVerbPressed(verb, from: from, state: reading.kind)
        // What a way out of a refusal must repeat, read before it is cleared.
        let afterMove = refusalWasMove
        let ownTerminal = refusalOwnTerminal
        if ownTerminal && verb == .start { verb = .startHere }
        clearRefusal()
        let live = card
        let sessionLive = doneClears
            || (showsDoneClose && live.linkState == "live" && !live.sessionId.isEmpty)
        var how = CardVerbWords.confirm(verb, working: live.beingWorked,
                                        sessionLive: sessionLive)
        // A new tab without a plan, or with a changed one, asks as Start does.
        let skip = startsUnplanned || verb == .startUnplanned
        if verb == .startHere && (skip || planChangedSinceApproval) { how = .ask }
        switch how {
        case .ask: ask = question(for: verb, afterMove: afterMove, ownTerminal: ownTerminal)
        case .now: sendNow(verb)
        case .undo: holdVerb(verb)
        }
    }

    /// `afterMove` is a refused column move: its way past the plan gate is the
    /// same move again, not a dispatch.
    private func question(for verb: CardVerb, afterMove: Bool = false,
                          ownTerminal: Bool = false) -> LookAsk {
        let id = card.id
        switch verb {
        case .remove:
            return LookAsk(id: id, title: "Remove this card?", detail: "It leaves the board.",
                           act: "Remove card", keep: "Keep it") { performRemove() }
        case .done:
            return LookAsk(id: id, title: "Mark this card done?",
                           detail: "Its agent may still be at work, and its terminal closes.",
                           act: "Mark as done", keep: "Keep it open") { performDone() }
        case .startChanged:
            return LookAsk(id: id, title: "Start with the changed plan?",
                           detail: "The plan was edited after you approved it.",
                           act: "Start", keep: "Not yet") {
                performStart(ownTerminal: ownTerminal, afterMove: afterMove)
            }
        case .startHere:
            return LookAsk(id: id, title: "Start in a new tab without the approved plan?",
                           detail: "The agent starts on the card as it is.",
                           act: "Start", keep: "Not yet") { performStart(ownTerminal: true) }
        default:
            return LookAsk(id: id, title: "Start without a plan?",
                           detail: "The agent starts on the card as it is.",
                           act: "Start unplanned", keep: "Not yet") {
                performStart(ownTerminal: ownTerminal, afterMove: afterMove)
            }
        }
    }

    private func performStart(ownTerminal: Bool, afterMove: Bool = false) {
        // A press still held goes first: the Start is made after it.
        CardPress.flush(card: card.id)
        Task {
            if afterMove {
                await updateInProgress(skipPlanGate: true)
            } else {
                await dispatchStart(skipPlanGate: true, ownTerminal: ownTerminal)
            }
        }
    }

    private func performRemove() {
        CardPress.undo(card: card.id)
        Task {
            let result = await send(PhoneActions.boardDelete,
                                    ["card_id": card.id], as: .delete)
            apply(result, pop: true)
        }
    }

    /// Done closes the terminal first where the run is over and still bound
    /// (`close_terminal` with `by_person`), else it is the plain move.
    private func doneWrite() -> (action: String, fields: [String: String]) {
        PhoneCardSwipe.doneWrite(card: card, closes: showsDoneClose)
    }

    private func performDone() {
        CardPress.undo(card: card.id)
        let write = doneWrite()
        Task {
            let result = await send(write.action, write.fields, as: .move)
            apply(result)
        }
    }

    private func holdVerb(_ verb: CardVerb) {
        let client = client, id = card.id, live = card
        let action: String
        var fields = ["card_id": id]
        switch verb {
        case .start: action = PhoneActions.boardDispatch
        case .startHere:
            action = PhoneActions.boardDispatch
            fields["own_terminal"] = "true"
        case .refine: action = PhoneActions.boardRefine
        case .approve:
            guard let plan else { return }
            action = PhoneActions.boardApprovePlan
            fields["plan_path"] = plan.path
            fields["plan_digest"] = plan.digest
        case .done:
            let write = doneWrite()
            action = write.action
            fields = write.fields
        case .reviewMerge: action = PhoneActions.boardReviewMerge
        case .merge:
            action = PhoneActions.boardMerge
            fields = PhoneCardAck.mergeFields(live, tip: changes?.branchTip ?? "")
        case .fix: action = PhoneActions.boardMergeFix
        case .passed, .failed:
            action = PhoneActions.boardManualOutcome
            fields = PhoneCardAck.manualOutcomeFields(
                live, status: verb == .passed ? "passed" : "failed",
                note: verb == .passed ? "" : String(manualNote.prefix(ManualCheckRules.noteLimit)))
            opened = nil
        case .markChecked:
            action = PhoneActions.boardManualClear
            fields = PhoneCardAck.manualClearFields(live)
        case .markRead:
            action = PhoneActions.boardReview
            fields = PhoneCardAck.reviewFields(live)
        case .promote: action = PhoneActions.boardPromote
        case .approveStart, .answer, .reviewRun, .takeOut, .moveUp, .moveDown,
             .startUnplanned, .startChanged, .remove, .pause, .mergeNext:
            return
        }
        let typed = $manualNote, sent = manualNote
        hold(verb) {
            let result = client.enqueueHeld(action: action, fields: fields, scope: id)
            if result.ok && verb == .failed && typed.wrappedValue == sent {
                typed.wrappedValue = ""
            }
            return result
        }
    }

    private func sendNow(_ verb: CardVerb) {
        switch verb {
        case .reviewRun: pressReviewRun()
        case .takeOut: pressLeaveLine()
        case .moveUp: if let slot = reorderSlot(up: true) { reorder(to: slot) }
        case .moveDown: if let slot = reorderSlot(up: false) { reorder(to: slot) }
        default: break
        }
    }

    private func pressLeaveLine() {
        Task {
            let result = await send(PhoneActions.boardUnqueue,
                                    ["card_id": card.id], as: .other)
            apply(result)
        }
    }

    private func pressReviewRun() {
        Task {
            let result = await send(PhoneActions.boardReviewRun,
                                    ["card_id": card.id], as: .other)
            apply(result)
        }
    }

    func reorderSlot(up: Bool) -> PhoneCardReorder.Slot? {
        let column = board.reorderNeighbours(of: card)
            .map { (id: $0.id, priority: $0.priority) }
        return PhoneCardReorder.slot(moving: card.id, up: up,
                                     column: card.column, in: column)
    }

    /// Sent at once and never banked: replayed later it would land against an
    /// order that has changed.
    private func reorder(to slot: PhoneCardReorder.Slot) {
        Task {
            let result = await send(PhoneActions.boardReorder,
                                    PhoneCardReorder.fields(cardId: card.id, slot: slot),
                                    as: .reorder, synchronous: true)
            apply(result)
        }
    }

    /// One field, no `expected_revision`: a one-field toggle is not a form
    /// save.
    private func setStartWhenPlanned() {
        let live = card
        let wanted = !startWhenPlannedShown
        pendingStartWhenPlanned = wanted
        Task {
            let result = await send(
                PhoneActions.boardUpdate,
                ["card_id": live.id,
                 "start_when_planned": wanted ? "1" : ""],
                as: .startWhenPlanned,
                refreshAfter: false)
            if !result.ok { pendingStartWhenPlanned = nil }
            apply(result)
        }
    }

    /// Everything the card offers that is not the bar's verb, one list for the
    /// bar and the top bar, Remove last.
    func menuVerbs(from: String, besides face: CardBarFace) -> [LookVerb] {
        if settlingHere { return [] }
        var shown: CardVerb?
        if case .verb(let verb, _) = face { shown = verb }
        var list: [LookVerb] = []
        func add(_ verb: CardVerb) {
            guard verb != shown else { return }
            list.append(LookVerb(id: verb.rawValue, title: CardVerbWords.title(verb),
                                 symbol: CardVerbWords.symbol(verb),
                                 role: verb == .remove ? .destructive : .plain) {
                press(verb, from: from)
            })
        }
        func plain(_ id: String, _ title: String, _ symbol: String,
                   _ action: @escaping () -> Void) {
            list.append(LookVerb(id: id, title: title, symbol: symbol, role: .plain,
                                 action: action))
        }
        if canStart && !card.noWorkDue { add(.start) }
        if canRefine && !card.noWorkDue { add(.refine) }
        if showsReviewMerge { add(.reviewMerge) }
        if showsMergeFix { add(.fix) }
        if showsMerge { add(.merge) }
        if showsReviewRun { add(.reviewRun) }
        // The bar offers these only while the check is due.
        if offersManualOutcome && !card.manualCheckDue {
            add(.passed)
            add(.failed)
        }
        if offersMarkRead { add(.markRead) }
        if canPromote { add(.promote) }
        if canReopen {
            plain("reopen", "Reopen", "arrow.uturn.backward") {
                askChange(to: "backlog", from: "menu")
            }
        }
        if canSpawnHere && !card.noWorkDue { add(.startHere) }
        if canRefine && board.startWhenPlannedSupported {
            plain("startWhenPlanned", "Start when planned",
                  startWhenPlannedShown ? "checkmark.square.fill" : "square") {
                setStartWhenPlanned()
            }
        }
        plain("edit", "Edit", "pencil") { page = .edit }
        if board.parityVerbsWritable {
            if reorderSlot(up: true) != nil { add(.moveUp) }
            if reorderSlot(up: false) != nil { add(.moveDown) }
        }
        if let (agent, category) = client.snapshot.agents.hostedAgent(for: card) {
            plain("terminal", "Open terminal", "terminal") {
                sheets.show(.agent(agent, category))
            }
        }
        for (column, title) in [("prep", "Move to Prep"), ("backlog", "Move to Backlog"),
                                ("in_progress", "Move to In progress"),
                                ("done", "Move to Done")]
        where column != card.column && !(column == "done" && shown == .done) {
            plain("column-" + column, title, "arrow.right") { move(to: column) }
        }
        if card.reviewMergePlace > 0 { add(.takeOut) }
        if !card.noWorkDue || shown != .remove { add(.remove) }
        return list
    }

    // MARK: - Another pass

    /// A finished card, against a Mac that keeps the words.
    private var canReopen: Bool {
        card.column == "done" && board.changeRequestSupported
    }

    private func askChange(to column: String, from origin: String? = nil) {
        // Counted where the box opens on a finished card: the page's button or
        // a menu row. Edit passes none and counts nothing.
        if let origin, changeColumn == nil, card.column == "done" {
            PhoneAnalytics.shared.reopenBoxOpened(from: origin, state: reading.kind)
        }
        ask = nil
        clearRefusal()
        settleChange()
        changeDoneAt = card.column == "done" ? card.doneAt : nil
        // A cancelled box keeps what was typed, until the card's words move.
        changeDraft = AnotherPass.Draft(
            text: AnotherPass.prefill(draft: changeDraft,
                                      stored: card.changeRequest),
            over: card.changeRequest)
        focusChangeOnArrival = changeColumn == nil
        changeColumn = column
        changeFocused = true
        changeAsks += 1
    }

    /// The box's text. A closing field may write once more; with the box
    /// closed that must not bring a dropped draft back.
    private var changeText: Binding<String> {
        Binding(
            get: { changeDraft?.text ?? "" },
            set: { text in
                guard changeColumn != nil else { return }
                changeDraft = AnotherPass.Draft(
                    text: text,
                    over: changeDraft?.over ?? card.changeRequest)
            })
    }

    /// *What should change?* while a reopen or an edit is open.
    @ViewBuilder
    private var changeRequestBox: some View {
        if changeColumn != nil {
            VStack(alignment: .leading, spacing: 8) {
                LookField(AnotherPass.title, text: changeText,
                          hint: AnotherPass.example,
                          // Fewer at the largest sizes, where eight lines
                          // would stand taller than the screen.
                          lines: dynamicTypeSize.isAccessibilitySize ? 2...3 : 4...8)
                    .focused($changeFocused)
                // The field's hint alone at the largest sizes: these lines were
                // nearly half the box, which stood taller than a small screen.
                if !dynamicTypeSize.isAccessibilitySize {
                    prose(AnotherPass.example, ink: Look.muted)
                }
                if let excess = AnotherPass.tooLong(changeText.wrappedValue) {
                    prose(excess, ink: Look.warning)
                }
                HStack(spacing: 10) {
                    LookVerbButton(verb: LookVerb(
                        id: "changeCancel", title: "Cancel", role: .plain) {
                            changeColumn = nil
                        }, size: .small)
                    LookVerbButton(verb: LookVerb(
                        id: "changeSend",
                        title: pressed == .anotherPass ? mark
                            : AnotherPass.button(text: changeText.wrappedValue,
                                                 column: card.column),
                        role: .plain,
                        spoken: pressed == .anotherPass ? spokenMark : nil) {
                            sendChange()
                        }, size: .small)
                        .disabled(sending
                            || AnotherPass.over(changeText.wrappedValue))
                }
            }
            .onAppear {
                guard focusChangeOnArrival else { return }
                focusChangeOnArrival = false
                changeFocused = true
            }
            .lookProbe("changeBox")
            .id(Self.changeBoxID)
        }
    }

    private static let changeBoxID = "changeRequestBox"

    /// The words already waiting for the next Start.
    @ViewBuilder
    private var waitingWords: some View {
        if changeColumn == nil && card.column != "done"
            && !card.changeRequest.isEmpty && board.changeRequestSupported {
            heading(AnotherPass.waitingHeading)
            prose(card.changeRequest)
            HStack(spacing: 10) {
                LookVerbButton(verb: LookVerb(
                    id: "changeEdit", title: "Edit", role: .plain) {
                        askChange(to: card.column)
                    }, size: .small)
                    .disabled(sending)
                LookVerbButton(verb: LookVerb(
                    id: "changeRemove",
                    title: pressed == .anotherPass ? mark : "Remove",
                    role: .plain,
                    spoken: pressed == .anotherPass ? spokenMark : nil) {
                        changeDraft = nil
                        sendChange(removing: true)
                    }, size: .small)
                    .disabled(sending)
            }
        }
    }

    /// Only a live card can say the box has been overtaken; a seed may be
    /// older than the words.
    private func settleChange() {
        guard cardIsLive else { return }
        retained.settleChange(column: card.column, stored: card.changeRequest,
                              doneAt: card.doneAt)
    }

    /// From Done the words ride the move in one `board_reset`; out of Done
    /// they are a `board_update`, and nothing when they did not change.
    private func sendChange(removing: Bool = false) {
        let live = card
        let done = live.column == "done"
        // Out of Done the box's column is the card's own (Edit); if the card
        // has since finished, the words reopen it, never put it back there.
        let reopenTo = changeColumn == "prep" ? "prep" : "backlog"
        let target = done ? reopenTo : live.column
        let text = removing ? "" : changeText.wrappedValue
        var fields = done
            ? AnotherPass.moveFields(to: target, text: text,
                                     stored: live.changeRequest)
            : AnotherPass.fields(text: text, stored: live.changeRequest)
        if fields.isEmpty {
            changeColumn = nil
            changeDraft = nil
            return
        }
        fields["card_id"] = live.id
        changeFocused = false
        // An edit box whose card finished under it is a Reopen once sent.
        if done { changeDoneAt = live.doneAt }
        // The move drops a press still held, made for the old column.
        if done { CardPress.undo(card: live.id) }
        Task {
            let result = await send(done ? PhoneActions.boardReset
                                         : PhoneActions.boardUpdate,
                                    fields, as: .anotherPass)
            apply(result)
        }
    }

    /// A column move that is not the bar's verb.
    func move(to column: String) {
        let live = card
        if live.queueState == "queued" {
            note = live.queueReason.isEmpty ? "queued" : live.queueReason
            return
        }
        if column == live.column { return }
        if board.changeRequestSupported
            && AnotherPass.asks(from: live.column, to: column) {
            askChange(to: column, from: "menu")
            return
        }
        // A move drops the press still held, which was made for the old column;
        // a move that asks first drops it only once it is confirmed.
        if column == "prep" || column == "backlog" {
            CardPress.undo(card: card.id)
            Task {
                let result = await send(PhoneActions.boardReset,
                                        ["card_id": live.id,
                                         "column_name": column],
                                        as: .move)
                apply(result)
            }
            return
        }
        if column == "done" {
            if doneClears {
                ask = question(for: .done)
            } else {
                performDone()
            }
            return
        }
        let hasSession = !live.sessionId.isEmpty || !live.linkState.isEmpty
        if live.tool.isEmpty && board.dispatchEnabled && !hasSession {
            note = "Choose an assistant on the card first — dropping it here starts one."
            return
        }
        if hasSession || !board.dispatchEnabled {
            // The menu never carries the flag — only the question after.
            CardPress.undo(card: card.id)
            Task { await updateInProgress(skipPlanGate: false) }
            return
        }
        if live.planPath.isEmpty && !live.isScout {
            ask = question(for: .startUnplanned)
            return
        }
        press(.start, from: "menu")
    }

    private func dispatchStart(skipPlanGate: Bool, ownTerminal: Bool = false) async {
        var fields = ["card_id": card.id]
        if skipPlanGate { fields["skip_plan_gate"] = "true" }
        if ownTerminal { fields["own_terminal"] = "true" }
        let result = await send(PhoneActions.boardDispatch, fields, as: .move)
        apply(result)
    }

    private func updateInProgress(skipPlanGate: Bool) async {
        var fields = ["card_id": card.id, "column_name": "in_progress"]
        if skipPlanGate { fields["skip_plan_gate"] = "true" }
        let result = await send(PhoneActions.boardUpdate, fields, as: .move)
        apply(result)
    }

    /// The Retry on the preparation step: Start again, which resumes at the
    /// step that failed.
    func retryPreparation(ownTerminal: Bool) {
        PhoneAnalytics.shared.retryPressed()
        Task {
            var fields = ["card_id": card.id]
            if ownTerminal { fields["own_terminal"] = "true" }
            let result = await send(PhoneActions.boardDispatch, fields, as: .move)
            apply(result)
        }
    }

    /// The Mac's own words about this card's last queued press, once per
    /// receipt. They stand in the bar until the next press or Close.
    private func answerRefused(_ queued: QueueNote?) {
        guard let queued else { return }
        note = queued.text
        client.readQueueNote(for: sessionId)
    }

    private func noteArrived(_ queued: QueueNote?) {
        guard let queued, queued.id != readNote else { return }
        readNote = queued.id
        pendingStartWhenPlanned = nil
        note = queued.text
        retryOffer = Self.offersRetry(queued) ? queued : nil
        refusalAction = queued.action
        client.readQueueNote(for: card.id)
        let result = PhoneActionResult(ok: false, detail: queued.text)
        refusalIsPlanGate = result.isPlanGateRefusal
        refusalIsPlanChanged = result.isPlanChangedRefusal
        refusalWasMove = queued.action == PhoneActions.boardUpdate
        refusalOwnTerminal = queued.action == PhoneActions.boardDispatch
            && client.receipts.receipts.first { $0.id == queued.id }?
                .fields["own_terminal"] != nil
    }

    // MARK: - Retry under a refusal

    /// The card verb an armed action re-asks through, or nil where this screen
    /// has none (so no Retry is drawn for a verb that would otherwise send by
    /// itself).
    private static func retryVerb(for action: String) -> CardVerb? {
        switch action {
        case PhoneActions.boardDispatch: return .start
        case PhoneActions.boardRefine: return .refine
        case PhoneActions.boardDelete: return .remove
        case PhoneActions.boardMerge: return .merge
        case PhoneActions.boardMergeFix: return .fix
        case PhoneActions.boardReviewMerge: return .reviewMerge
        default: return nil
        }
    }

    private static func offersRetry(_ queued: QueueNote) -> Bool {
        guard RefusalRecovery.move(verb: queued.action, refusal: queued.refusal,
                                   attempt: 0) == .offerRetry else { return false }
        if RefusalRecovery.armedVerbs.contains(queued.action) {
            return retryVerb(for: queued.action) != nil
        }
        return true
    }

    private func retry(_ offer: QueueNote) {
        PhoneAnalytics.shared.retryPressed(refusal: RefusalRecovery.code(offer.refusal))
        if RefusalRecovery.armedVerbs.contains(offer.action) {
            // The same Undo or question as the first press; the Mac re-runs
            // every guard. Never a send by itself. `press` clears the refusal
            // after reading from it that the Start was for a new tab.
            if let verb = Self.retryVerb(for: offer.action) { press(verb, from: "refused") }
        } else {
            clearRefusal()
            Task { await client.retryReceipt(offer.id) }
        }
    }

    // MARK: - The card in full, and the plan it points at

    var fullPrompt: String {
        if let text = fetched?.prompt, !text.isEmpty { return text }
        if let text = cached?.prompt, !text.isEmpty { return text }
        return card.prompt
    }

    var fullSummary: String {
        if let text = fetched?.summary, !text.isEmpty { return text }
        if let text = cached?.summary, !text.isEmpty { return text }
        return card.summary
    }

    /// Whether the whole of the instructions are on screen. What holds Save.
    var haveFullText: Bool {
        if fetched != nil { return true }
        guard let held = cached else { return false }
        return held.revision == card.revision
    }

    /// The revision a Save is guarded against — **the revision of the text
    /// actually on screen**, which is not always the frame's: the drafts are
    /// seeded from the phone's own copy before `fetchCard` returns, and
    /// guarding those with a newer frame number would silently overwrite
    /// words the person never saw. Typed text keeps the number it was typed
    /// against (`editRevision`).
    var shownRevision: Int {
        if draftTouched, let base = retained.editRevision { return base }
        return seedRevision
    }

    /// The revision of the copy the editors were seeded from.
    var seedRevision: Int {
        if let row = fetched { return row.revision }
        return cached?.revision ?? card.revision
    }

    /// The fields of the copy the editors were seeded from.
    var seededStated: [String: String] {
        let row = cardFull?.card
        return ["title": row?.title ?? card.title,
                "summary": row?.summary ?? fullSummary,
                "prompt": row?.prompt ?? fullPrompt,
                "priority": row?.priority ?? card.priority,
                "area": row?.area ?? card.area]
    }

    /// The fetched card, but only while it is still *this* card.
    var fetched: BoardCard? {
        guard let full = cardFull, let row = full.card, row.id == card.id
        else { return nil }
        return row
    }

    /// The plan as the Mac just sent it, else the phone's own copy: the whole
    /// offline story.
    var plan: CardPlan? {
        if fetched != nil, let live = cardFull?.plan { return live }
        guard let held = cached, !held.planPath.isEmpty else { return nil }
        var offline = CardPlan()
        offline.path = held.planPath
        if held.planAvailable, let text = cachedPlanText, !text.isEmpty {
            offline.available = true
            offline.text = text
            offline.digest = held.planDigest
        } else {
            offline.available = false
            offline.reason = held.planReason.isEmpty
                ? "the plan is not on this phone yet" : held.planReason
        }
        return offline
    }

    /// Ask the Mac for this card in full, then seed the editors from it —
    /// **once**, and only while the person has not typed.
    func loadFull(force: Bool = false) async {
        let id = card.id
        if draftFor != id {
            draftFor = id
            draftTouched = false
            conflict = nil
            // One read per card, on the task rather than in the body.
            cachedPlanText = client.cardCache.planText(id)
            planDetailOpen = false
            draftTitle = card.title
            draftSummary = fullSummary
            draftPrompt = fullPrompt
            draftPriority = card.priority
            draftArea = card.area
            retained.resetChoices()
            // A different card: drop the read that belonged to the last one.
            cardFull = nil
        }
        if cardFull != nil && !force { return }
        let answer = await client.fetchCard(id, thread: card.kind == "goal")
        guard card.id == id else { return }
        // A forced re-read that fails keeps the read already held.
        if answer != nil || !force { cardFull = answer }
        if cachedPlanText == nil { cachedPlanText = client.cardCache.planText(id) }
        guard let row = answer?.card, row.id == id, !draftTouched else { return }
        draftTitle = row.title
        draftSummary = row.summary
        draftPrompt = row.prompt
        draftPriority = row.priority
        draftArea = row.area
    }

    /// Say something to the assistant already working this card. One line: the
    /// Mac refuses a line break, so breaks become spaces. A message is sent at
    /// once, as in every chat.
    func sendMessage() async {
        let text = messageText
            .components(separatedBy: .newlines).joined(separator: " ")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        sendNote = ""
        let result = await send(PhoneActions.boardMessage,
                                ["card_id": card.id, "text": text],
                                as: .message)
        apply(result)
        if result.ok {
            messageText = ""
            sendNote = "queued"
        }
    }

    func apply(_ result: PhoneActionResult, pop: Bool = false) {
        retryOffer = nil
        if result.ok {
            clearRefusal()
            // Written down is not landed: the screen leaves when the card
            // does (`leaveDeletedCard`).
            if pop { deleteQueued = true }
        } else if result.refusalCode == "already" {
            clearRefusal()
        } else if !result.detail.isEmpty {
            note = result.detail
        }
    }

    /// A queued Remove's exit.
    private func leaveDeletedCard() {
        guard deleteQueued else { return }
        if !cardIsLive { dismiss(); return }
        if client.queueMark(for: card.id) == nil {
            if client.queueNote(for: card.id) == nil {
                dismiss()
            } else {
                deleteQueued = false
            }
        }
    }

    // MARK: - The page

    private var topBar: some View {
        var buttons: [LookBarButton] = []
        let lead: LookTopLead
        if page != .card {
            lead = .back { page = .card }
        } else if let chrome, let back = chrome.back {
            lead = .back(back)
            buttons.append(LookBarButton(id: "close", symbol: "xmark", label: "Close",
                                         action: chrome.close))
        } else if let chrome {
            lead = .close(chrome.close)
        } else {
            lead = .back { dismiss() }
        }
        if page == .edit {
            buttons.insert(LookBarButton(id: "save", symbol: "checkmark", label: "Save this card") {
                if let conflict { saveChosen(conflict) } else { Task { await saveCard() } }
            }, at: 0)
        }
        return LookTopBar(lead: lead, title: pageTitle,
                          buttons: buttons,
                          menu: page == .card ? menuVerbs(from: "menu", besides: barFace) : [])
            .simultaneousGesture(DragGesture(minimumDistance: 24, coordinateSpace: .local)
                .onEnded { value in
                    if let direction = AgentSheetSwipe.direction(dx: value.translation.width,
                                                                 dy: value.translation.height) {
                        chrome?.move(direction)
                    }
                })
            .accessibilityActions {
                if let labels = chrome?.labels {
                    DecryptButton(labels.next) { chrome?.move(.next) }
                    DecryptButton(labels.previous) { chrome?.move(.previous) }
                }
            }
    }

    private var pageTitle: String? {
        switch page {
        case .card: return nil
        case .details: return "Details"
        case .edit: return "Edit"
        case .report: return "Report"
        }
    }

    /// The page's own scroll, rebuilt by a new page or tab.
    private var pageScroll: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                if client.refreshing {
                    AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                     spoken: "Checking with the Mac")
                        .id("refresh")
                }
                waits
                changeRequestBox
                switch page {
                case .card: cardPage
                case .details: detailsPage
                case .edit: editPage
                case .report: reportPage
                }
                if let notice = client.boardNotices[card.id], !notice.isEmpty {
                    Text(notice)
                        .lookFont(.detail)
                        .foregroundStyle(Look.warning)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(.horizontal, Look.Size.edge)
            .padding(.vertical, Look.Size.gap)
            .frame(maxWidth: .infinity, alignment: .leading)
            .lookProbe("page")
        }
        // A new page or tab starts at its top.
        .id("\(page)-\(tab.rawValue)")
    }

    var body: some View {
        ScrollViewReader { proxy in
            pageScroll
                // The box stands at the top of the page, so opened from a
                // scrolled one it would appear off screen, on the first press
                // and on a press with the box already open. It is not laid out
                // until the next turn of the main loop. A rebuild of the scroll
                // view is no press and changes nothing here.
                .onChange(of: changeAsks) { _, _ in
                    DispatchQueue.main.async {
                        changeFocused = true
                        Motion.animate(.default, reduced: reduceMotion) {
                            proxy.scrollTo(Self.changeBoxID, anchor: .top)
                        }
                    }
                }
        }
        .scrollDismissesKeyboard(.interactively)
        .refreshable {
            PhoneAnalytics.shared.pulled()
            await client.refreshNow()
            await loadFull(force: true)
        }
        .tint(Theme.phosphor)
        .background(Look.canvas)
        .lookBars(top: { topBar }, bottom: {
            LookActionBar(state: barState)
        })
        .lookAsk($ask)
        .toolbar(.hidden, for: .navigationBar)
        .decryptSurface("CardDetailView")
        .onAppear { noteArrived(client.queueNote(for: card.id)) }
        .onAppear { settleChange() }
        .onChange(of: card.doneAt) { _, _ in settleChange() }
        .onChange(of: client.queueMark(for: card.id)) { _, mark in
            if mark == nil && pressed != .save { pressed = nil }
            if mark == nil { leaveDeletedCard() }
        }
        .onChange(of: cardIsLive) { _, _ in leaveDeletedCard() }
        // The reopen landed: the card is out of Done, so the box's work is
        // over. Until then the words stay typed, a refusal included.
        .onChange(of: card.column) { old, new in
            if old == "done" && new != "done" && changeColumn != nil {
                changeColumn = nil
                changeDraft = nil
            }
        }
        // An edit or a removal landed.
        .onChange(of: card.changeRequest) { _, stored in
            guard changeColumn != nil else { return }
            changeDraft = AnotherPass.settled(
                draft: changeDraft, stored: stored,
                done: card.column == "done")
            if changeDraft == nil { changeColumn = nil }
        }
        .onChange(of: client.queueNote(for: card.id)) { _, queued in
            noteArrived(queued)
        }
        .onChange(of: answerNote, initial: true) { _, queued in
            answerRefused(queued)
        }
        // Words typed for one question are never sent to another.
        .onChange(of: answerSubject) { _, _ in
            ownWords = ""
            if opened == .answer { opened = nil }
        }
        // A permission or a pop-up coming and going leaves the parked
        // answer's words where they are.
        .onChange(of: card.decisionQuestion) { _, _ in
            decisionDraft = ""
            readAll = false
        }
        .onChange(of: card.startWhenPlanned) { _, landed in
            if pendingStartWhenPlanned == landed { pendingStartWhenPlanned = nil }
        }
        // A different card behind the same view identity keeps none of the
        // last one's presses, pages or text.
        .onChange(of: seed.id) { _, _ in
            pendingStartWhenPlanned = nil
            decisionDraft = ""
            changes = nil
            changesFailed = false
            openChangeFile = nil
            changeDiff = nil
            changeColumn = nil
            changeDraft = nil
            returnToSummary()
        }
        // A card that moves stage while its screen is up starts back at the
        // state.
        .onChange(of: stage) { _, _ in returnToSummary() }
        .task(id: seed.id) { await loadFull() }
        // A short row is completed from the full card, so an edit made
        // elsewhere asks for that card again.
        .onChange(of: client.boardCard(id: seed.id)?.revision) { old, new in
            guard old != nil, new != nil, cardFull?.listed != nil else { return }
            Task { await loadFull(force: true) }
        }
        // A goal's thread stays current while its card is open.
        .onChange(of: card.threadCount) { _, _ in
            if card.kind == "goal" { Task { await loadFull(force: true) } }
        }
        // The branch against the main line, read when Work opens and again
        // only when a merge or a review moves the card.
        .task(id: changesFetchKey) { await loadChanges() }
    }

    private func returnToSummary() {
        page = .card
        tab = .summary
        opened = nil
        ask = nil
        ticked = []
    }

    /// The waits this card is in, drawn by the chatter view above the page.
    @ViewBuilder
    private var waits: some View {
        if pressed == .delete || settlingHere {
            AgentChatterView(.line, wait: .deleting, seed: card.id,
                             spoken: "Deleting this card")
                .id(card.id)
        } else if card.linkState == "dispatching" {
            AgentChatterView(.caret, wait: .starting, seed: card.id,
                             spoken: "Starting this card")
                .id(card.id)
        } else if card.isRefining {
            AgentChatterView(.caret, wait: .refining, seed: card.id,
                             spoken: "Refining this card")
                .id(card.id)
        }
    }

    @ViewBuilder
    private var cardPage: some View {
        let now = reading
        let face = face
        CardIdentityRow(title: card.title,
                        project: card.project,
                        face: face?.slug, faceState: face?.state ?? .quiet,
                        symbol: card.isScout ? "binoculars.fill" : "square.stack.fill")
        // On Summary the state stands above the tabs.
        if tab != .summary { tabs(now) }
        switch tab {
        case .summary: summaryTab(now)
        case .work: workTab
        case .plan: planTab
        }
    }

    @ViewBuilder
    private func tabs(_ now: CardStateReading) -> some View {
        if PhoneCardLayout.showsTabs(now.kind, tab: tab) {
            LookSegments(items: PhoneCardLayout.Tab.allCases.map { (id: $0.rawValue,
                                                                  title: $0.rawValue) },
                         choice: Binding(get: { tab.rawValue },
                                         set: { tab = PhoneCardLayout.Tab(rawValue: $0) ?? .summary }))
        }
    }

    private func heading(_ words: String) -> some View {
        Text(words)
            .lookFont(.detail, .semibold)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
    }

    func prose(_ words: String, ink: LookColor = Look.text) -> some View {
        Text(words)
            .lookFont(.body)
            .foregroundStyle(ink)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    func document(_ source: String) -> some View { LookProse(source) }

    // MARK: - Summary

    @ViewBuilder
    private func summaryTab(_ now: CardStateReading) -> some View {
        CardStatePanel(now) { track }
        // Where to say what should change, on the page and not only behind
        // the three dots. Plain: the bar keeps the one filled verb.
        if PhoneCardLayout.asksForChange(
            column: card.column, supported: board.changeRequestSupported,
            kind: now.kind, open: changeColumn != nil) {
            LookVerbButton(verb: LookVerb(
                id: "askChange", title: "Ask for a change",
                symbol: "arrow.uturn.backward", role: .plain) {
                    askChange(to: "backlog", from: "page")
                }, size: .small)
                .disabled(sending)
                .lookProbe("askChange")
        }
        tabs(now)
        // The goal card's checks, above its Start: a warning that never gates.
        if nextAction == .start, let readiness = card.readiness {
            CardReadinessList(readiness: readiness)
        }
        if let question = sessionQuestion?.agent.question, !question.text.isEmpty {
            questionText(question.text)
        } else if card.decisionDue && !card.decisionQuestion.isEmpty {
            parkedQuestion
        } else if !card.decisionQuestion.isEmpty && !card.decisionAnswer.isEmpty {
            prose("You answered: \(card.decisionAnswer)", ink: Look.muted)
        }
        // Outside the chain above, so an open session question does not hide it.
        undeliveredBlock
        waitingWords
        checkBlock
        closeBlock
        reportBlock
        if !fullSummary.isEmpty {
            heading("What it does")
            prose(fullSummary)
        }
        if board.outcomesSupported {
            PhoneOutcomeCard(client: client, card: card,
                             filled: barFace.filled == 0) { revision in
                outcomeRevision = revision
                opened = .notQuite
            }
            .id(card.id)
        }
        rows(now)
    }

    /// The Mac's words that the recorded answer did not arrive, and the press
    /// that sends it again. The button is drawn off a live card only, since it
    /// echoes what the Mac is showing.
    @ViewBuilder
    private var undeliveredBlock: some View {
        if !card.decisionUndelivered.isEmpty {
            prose(card.decisionUndelivered, ink: Look.warning)
            if cardIsLive && PhoneCardAck.showsDecisionResend(card: card, board: board) {
                let out = client.queuedAction(for: card.id) == PhoneActions.boardDecisionAnswer
                DecryptButton { pressDecisionResend() } label: {
                    Text(out ? mark : "Send again")
                }
                    .buttonStyle(.look(.plain, .small))
                    .disabled(sending || out)
                    .accessibilityLabel(out ? spokenMark : "Send again")
            }
        }
    }

    private func pressDecisionResend() {
        Task {
            let result = await send(PhoneActions.boardDecisionAnswer,
                                    PhoneCardAck.decisionResendFields(card), as: .other)
            apply(result)
        }
    }

    private func questionText(_ words: String) -> some View {
        Text(words)
            .lookFont(.lead)
            .foregroundStyle(Look.text)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
            .lookProbe("question")
    }

    /// The parked question: the Mac's short one over its choices, with the
    /// whole text folded away; a long one with none is read as prose.
    @ViewBuilder
    private var parkedQuestion: some View {
        if let choices = card.decisionChoices {
            questionText(choices.question)
            if choices.more && choices.risky {
                // What would be lost is never left folded away.
                prose(card.decisionQuestion)
            } else if choices.more {
                DecryptButton { readAll.toggle() } label: {
                    Label("Read all of it",
                          systemImage: readAll ? "chevron.down" : "chevron.right")
                }
                .buttonStyle(.look(.plain, .small))
                .accessibilityValue(readAll ? "open" : "closed")
                if readAll { prose(card.decisionQuestion) }
            }
        } else if card.decisionQuestion.count > 200 {
            prose(card.decisionQuestion)
        } else {
            questionText(card.decisionQuestion)
        }
    }

    /// The journey's dots, or a goal card's mission map in their place.
    @ViewBuilder
    private var track: some View {
        if card.kind == "goal" {
            GoalPageBody(client: client, goalId: card.id, open: { id in
                guard let step = client.snapshot.board.cards.first(where: { $0.id == id })
                else { return false }
                sheets.show(.card(step))
                return true
            })
        } else if card.column == "done" && !card.worktreeBranch.isEmpty {
            let dots = CardJourneyTrack.mergeDots(card, isLive: stateFacts.isLive)
            CardJourneyTrack(dots: dots, spoken: CardJourneyTrack.spokenWords(dots))
        } else {
            let steps = CardJourney.steps(card: card, report: cardFull?.timeline)
            CardJourneyTrack(dots: CardJourneyTrack.dots(steps),
                             spoken: CardJourney.spoken(steps))
        }
    }

    /// A check's steps as rows to tick: the check file's where the Mac sent
    /// it, else the card's own.
    @ViewBuilder
    private var checkBlock: some View {
        if !card.manualSteps.isEmpty {
            let file = fetched == nil ? nil : cardFull?.manualCheck
            let text = file?.available == true ? (file?.text ?? "") : card.manualSteps
            heading(card.manualCheckDue ? "Your check" : "Manual check")
            CardCheckSteps(steps: CardCheckRule.steps(text), ticked: $ticked)
            let reason = CardCheckRule.reason(text)
            if !reason.isEmpty { prose(reason, ink: Look.muted) }
            if manualCheckRefused {
                prose(manualCheckRefusal, ink: Look.warning)
            } else if !card.manualCheckPath.isEmpty {
                if file == nil {
                    prose(fetched == nil ? "the check is on the Mac — fetching"
                                         : "this Mac does not send the check yet",
                          ink: Look.muted)
                }
                Text(card.manualCheckPath)
                    .font(Theme.mono(12))
                    .foregroundStyle(Look.subtle)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// The agent's close note, its run path and what it checked itself.
    @ViewBuilder
    private var closeBlock: some View {
        if card.column == "done" && !card.closeNote.isEmpty {
            heading(card.awaitsReview ? "What changed for you" : "Last words")
            document(PhoneCardText.separated(card.closeNote))
            if !card.closedByName.isEmpty {
                prose("closed by \(card.closedByName)", ink: Look.muted)
            }
            if let line = cardFull?.timeline?.runPath?.line, !line.isEmpty {
                prose(line, ink: Look.muted)
            }
            if let evidence = cardFull?.evidence, evidence.available, fetched != nil {
                heading("Checked by the assistant")
                document(evidence.text)
            }
        }
    }

    /// A scout's answer and why, and the way to the whole report.
    @ViewBuilder
    private var reportBlock: some View {
        if card.isScout {
            if card.reportPath.isEmpty {
                prose(card.column == "in_progress"
                      ? "Scouting — the report lands here when the investigation finishes."
                      : "No report yet — the scout writes one when it is started.",
                      ink: Look.muted)
            } else {
                if let verdict = ScoutVerdictLine.text(
                    verdict: card.reportVerdict,
                    recommendation: card.reportRecommendation) {
                    heading("The answer")
                    prose(verdict)
                        .accessibilityLabel(ScoutVerdictLine.spoken(
                            verdict: card.reportVerdict,
                            recommendation: card.reportRecommendation))
                }
                LookRow(symbol: "doc.text", title: "Read the report", detail: "") {
                    page = .report
                }
            }
        }
    }

    /// A scout's report as a document.
    @ViewBuilder
    var reportPage: some View {
        if let report = cardFull?.report, fetched != nil {
            if report.available {
                document(report.text)
            } else {
                prose(report.reason.isEmpty ? "that report could not be read" : report.reason,
                      ink: Look.muted)
            }
        } else {
            prose(fetched == nil ? "the report is on the Mac — fetching"
                                 : "this Mac does not send the report yet", ink: Look.muted)
        }
        Text(card.reportPath)
            .font(Theme.mono(12))
            .foregroundStyle(Look.subtle)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
    }

    /// Who builds it, the live helper, the risk, Details; and the rows that
    /// open Work and Plan where the card asks something of the person.
    @ViewBuilder
    private func rows(_ now: CardStateReading) -> some View {
        VStack(spacing: 0) {
            if PhoneCardLayout.asksPerson(now.kind) {
                LookRow(symbol: "clock.arrow.circlepath", title: "What changed", detail: "") {
                    tab = .work
                }
                LookRow(symbol: "doc.text", title: "The plan", detail: "") { tab = .plan }
            }
            if !card.tool.isEmpty {
                let who = PhoneProviderMark.label(for: card.tool)
                    + (card.effort.isEmpty ? "" : ", \(card.effort) effort")
                LookRow(symbol: "cpu", title: who,
                        detail: canRetool ? "Change who builds it" : "",
                        opens: canRetool ? { page = .edit } : nil)
            }
            let helpers = sessionRow?.agent.subagentRows.count ?? 0
            if helpers > 0 {
                LookRow(symbol: "person.2.fill",
                        title: helpers == 1 ? "1 helper" : "\(helpers) helpers",
                        detail: "") { page = .details }
            }
            if let risk = Self.riskWords(card.changeRisk) {
                LookRow(symbol: "shield.lefthalf.filled", title: risk, detail: "")
            }
            LookRow(symbol: "list.bullet.rectangle", title: "Details", detail: "") {
                page = .details
            }
        }
        terminalLink
    }

    /// The live screen is the agent: offered where Dark Army hosts the
    /// card's session.
    @ViewBuilder
    private var terminalLink: some View {
        if let (agent, category) = client.snapshot.agents.hostedAgent(for: card) {
            DecryptButton("Open terminal") { sheets.show(.agent(agent, category)) }
                .buttonStyle(.look(.plain, .small))
                .accessibilityLabel("Open this session's terminal")
        }
    }

    static func riskWords(_ risk: String) -> String? {
        switch risk {
        case "docs": return "Documentation only"
        case "ordinary": return "Ordinary change"
        case "sensitive": return "Sensitive change"
        default: return nil
        }
    }

    // MARK: - Work

    /// One request per open of the tab and per moment the page can go stale.
    private var changesFetchKey: String {
        guard page == .card, tab == .work, cardIsLive,
              board.cardChangesSupported, !card.worktreeBranch.isEmpty,
              stage == .done || stage == .ended else { return "closed" }
        return "\(card.id)-\(card.mergeState)-\(card.reviewVerdict)-\(card.reviewRunning)"
    }

    private func loadChanges() async {
        guard changesFetchKey != "closed" else { return }
        let wanted = card.id
        let fetched = await client.fetchCardChanges(wanted)
        guard wanted == card.id else { return }
        if let fetched {
            changes = fetched
            changesFailed = false
        } else {
            changesFailed = changes == nil
        }
        openChangeFile = nil
        changeDiff = nil
    }

    private func openChange(_ index: Int) {
        guard let tip = changes?.branchTip, !tip.isEmpty else { return }
        if openChangeFile == index {
            openChangeFile = nil
            changeDiff = nil
            return
        }
        openChangeFile = index
        changeDiff = nil
        let wanted = card.id
        Task {
            let fetched = await client.fetchCardChangeDiff(wanted, file: index,
                                                           tip: tip)
            guard wanted == card.id, openChangeFile == index else { return }
            changeDiff = fetched ?? CardChangeDiff.unreadable
        }
    }

    /// One list of files (the branch's page where it can be read, the run's
    /// own record otherwise), what happened, then the conversation.
    @ViewBuilder
    private var workTab: some View {
        terminalLink
        if card.workRecord == nil && changesFetchKey == "closed" && changes == nil
            && goalPosts.isEmpty && cardFull?.timeline == nil {
            prose("Nothing to show yet.", ink: Look.muted)
        }
        let branchRead = changes?.available == true
        if card.workRecord != nil {
            PhoneWorkRecordSection(client: client, card: card, showsFiles: !branchRead)
                .id(card.id)
        }
        if changesFetchKey != "closed" || changes != nil { changesSection }
        timelineSection
        conversation
    }

    /// The branch against the main line. Every sentence is the Mac's.
    @ViewBuilder
    private var changesSection: some View {
        if let report = changes {
            if !report.available {
                prose(report.reason, ink: Look.warning)
            } else {
                heading("Files")
                if report.review.current {
                    ForEach(Array(report.review.rubricLines.enumerated()), id: \.offset) { pair in
                        prose(pair.element, ink: Look.muted)
                    }
                }
                let largest = report.files.map { $0.added + $0.removed }.max() ?? 0
                VStack(spacing: 0) {
                    ForEach(Array(report.files.enumerated()), id: \.offset) { pair in
                        changeFileRow(pair.offset, pair.element, largest: largest)
                    }
                }
                if report.filesTruncated {
                    prose("· \(report.filesTotal) files changed, not all listed",
                          ink: Look.muted)
                }
                prose("\(report.ahead) ahead of \(report.trunk), \(report.behind) behind",
                      ink: Look.muted)
                ForEach(report.commits) { commit in
                    prose("\(commit.sha8)  \(commit.subject)", ink: Look.muted)
                }
                if report.commitsTruncated {
                    prose("· more commits than are listed", ink: Look.muted)
                }
                if !report.mergeOffered, !report.mergeRefusal.isEmpty {
                    prose(report.mergeRefusal, ink: Look.muted)
                }
            }
        } else if changesFailed {
            prose("Dark Army could not be reached for this branch's changes.", ink: Look.muted)
        } else {
            prose("Reading the branch…", ink: Look.muted)
        }
    }

    @ViewBuilder
    private func changeFileRow(_ index: Int, _ file: CardChangeFile, largest: Int) -> some View {
        let counts = file.binary ? "binary" : "+\(file.added) \u{2212}\(file.removed)"
        DecryptButton(action: { openChange(index) }) {
            CardFileRow(path: file.path, counts: counts,
                        share: largest > 0
                            ? Double(file.added + file.removed) / Double(largest) : 0)
        }
        .buttonStyle(.plain)
        if openChangeFile == index {
            if let diff = changeDiff {
                if diff.available {
                    CardDiffText(text: diff.text)
                    if diff.truncated {
                        prose("· only the start of this file's changes", ink: Look.muted)
                    }
                } else {
                    prose(diff.reason, ink: Look.warning)
                }
            } else {
                prose("Reading that file…", ink: Look.muted)
            }
        }
    }

    /// The moments in the card's life as the Mac composed them, off the one
    /// `card` read this screen already makes. Each row is one spoken string.
    @ViewBuilder
    private var timelineSection: some View {
        if board.cardTimelineSupported, let report = cardFull?.timeline {
            heading("What happened")
            if !report.available {
                prose(report.reason.isEmpty ? "the timeline could not be read"
                                            : report.reason, ink: Look.warning)
            } else {
                let rows = CardTimeline.rows(report)
                if rows.isEmpty { prose("nothing recorded yet", ink: Look.muted) }
                ForEach(rows) { row in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(row.label)
                            .lookFont(.body, row.durable ? .semibold : .regular)
                            .foregroundStyle(Look.text)
                        Text([row.when, row.gap.map { "after " + $0 } ?? ""]
                            .filter { !$0.isEmpty }.joined(separator: " · "))
                            .lookFont(.fine)
                            .foregroundStyle(Look.muted)
                        if !row.note.isEmpty {
                            Text(row.note)
                                .lookFont(.fine)
                                .foregroundStyle(Look.muted)
                        }
                    }
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityElement(children: .combine)
                    .accessibilityLabel(timelineSpoken(row))
                }
                if report.truncated { prose("older moments not listed", ink: Look.muted) }
                if !report.recentOnlyNote.isEmpty {
                    prose(report.recentOnlyNote, ink: Look.muted)
                }
                if let line = CardTimeline.openLine(report, now: report.generatedAt) {
                    prose(line)
                }
            }
        }
    }

    private func timelineSpoken(_ row: CardTimeline.Row) -> String {
        var parts = [row.label]
        if !row.note.isEmpty { parts.append(row.note) }
        parts.append(row.when)
        if let gap = row.gap, !gap.isEmpty { parts.append("after " + gap) }
        return parts.joined(separator: ", ")
    }

    /// A goal card's posts, newest fifty or fewer as the Mac sent them.
    private var goalPosts: [GoalThreadPost] {
        card.kind == "goal" ? (cardFull?.thread?.posts ?? []) : []
    }

    /// Goal posts as today, else the one line saying where a message went.
    @ViewBuilder
    private var conversation: some View {
        if !goalPosts.isEmpty {
            goalThreadBlock
        }
        if !sendLine.isEmpty { prose(sendLine, ink: Look.muted) }
    }

    /// The goal's shared conversation, read-only.
    @ViewBuilder
    private var goalThreadBlock: some View {
        VStack(alignment: .leading, spacing: 10) {
            heading("Goal thread")
            prose("The goal's cards talking to each other. Read-only here.", ink: Look.muted)
            ForEach(goalPosts) { post in
                if GoalThreadRule.isPost(via: post.via, kind: post.kind) {
                    goalPostRow(post)
                } else {
                    prose(post.text, ink: Look.muted)
                }
            }
            if let thread = cardFull?.thread, thread.more {
                prose("Showing the latest \(goalPosts.count) of \(thread.total) "
                      + "posts — the rest are on the Mac.", ink: Look.muted)
            }
        }
        .task(id: card.id) {
            guard threadCountedFor != card.id else { return }
            threadCountedFor = card.id
            PhoneAnalytics.shared.goalThreadViewed(
                posts: goalPosts.count, more: cardFull?.thread?.more ?? false)
        }
    }

    @ViewBuilder
    private func goalPostRow(_ post: GoalThreadPost) -> some View {
        let isPerson = GoalThreadRule.isPerson(author: post.author)
        let name = GoalThreadRule.name(author: post.author,
                                       authorName: post.authorName)
        LookCard {
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .center, spacing: 6) {
                    if !isPerson {
                        LookFace(slug: Cast.character(forNickname: name), state: .quiet,
                                 size: 24)
                    }
                    Text(name)
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(Look.text)
                    Text(GoalThreadRule.verb)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                    Spacer(minLength: 8)
                    if post.createdAt > 0 {
                        Text(Date(timeIntervalSince1970: post.createdAt),
                             format: .dateTime.month(.abbreviated).day().hour().minute())
                            .lookFont(.fine)
                            .foregroundStyle(Look.subtle)
                    }
                }
                document(post.text)
                if !post.delivery.isEmpty { prose(post.delivery, ink: Look.muted) }
            }
        }
    }

    // MARK: - Plan

    /// The decisions the plan recorded for the card on screen.
    private var decisionRows: [CardDecision] {
        guard let full = cardFull, full.card?.id == card.id else { return [] }
        return full.decisions ?? []
    }

    /// The approval's sentence above the text, the plan in reading type, then
    /// the decisions and the instructions folded. Approve is in the bar.
    @ViewBuilder
    private var planTab: some View {
        if !card.planPath.isEmpty, let plan {
            if plan.available {
                if board.planApprovalSupported && !plan.digest.isEmpty {
                    let status = PlanApprovalStatus.decide(approved: card.planApproved,
                                                           digest: plan.digest,
                                                           approvedAt: card.planApprovedAt)
                    Text(status.sentence)
                        .lookFont(.strong)
                        .foregroundStyle(status.ink)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityHint(status.hint)
                }
                CardPlanBody(source: plan.text, detailOpen: $retained.planDetailOpen)
            } else {
                prose(plan.reason.isEmpty ? "that plan could not be read" : plan.reason,
                      ink: Look.muted)
                Text(card.planPath)
                    .font(Theme.mono(12))
                    .foregroundStyle(Look.subtle)
                    .textSelection(.enabled)
            }
        } else if card.planPath.isEmpty {
            prose("No plan yet.", ink: Look.muted)
        } else {
            prose("Reading the plan…", ink: Look.muted)
        }
        if !decisionRows.isEmpty {
            fold("Decisions", open: $decisionsOpen) { decisionsSection }
        }
        if !fullPrompt.isEmpty {
            // Prepare writes the instructions as Markdown.
            fold("Instructions", open: $instructionsOpen) { document(fullPrompt) }
        }
    }

    private func fold<Content: View>(_ title: String, open: Binding<Bool>,
                                     @ViewBuilder _ content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            DecryptButton { open.wrappedValue.toggle() } label: {
                HStack(spacing: 8) {
                    Image(systemName: "chevron.right")
                        .rotationEffect(.degrees(open.wrappedValue ? 90 : 0))
                        .accessibilityHidden(true)
                    Text(title)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 0)
                }
                .lookFont(.strong)
                .foregroundStyle(Look.accent)
                .frame(minHeight: Look.Size.target)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityValue(open.wrappedValue ? "shown" : "hidden")
            if open.wrappedValue { content() }
        }
    }

    /// The questions asked when the plan was written. Read-only.
    @ViewBuilder
    private var decisionsSection: some View {
        ForEach(decisionRows) { row in
            VStack(alignment: .leading, spacing: 2) {
                Text(row.question)
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
                Text("Chose \(row.chosen.isEmpty ? "—" : row.chosen)"
                     + (row.others.isEmpty ? "" : "  ·  not " + row.others.joined(separator: ", ")))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                Text(row.byLine + (row.reopened ? " · Reopened" : ""))
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                if !row.why.isEmpty {
                    Text(row.why)
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
        }
    }
}

/// The card detail's per-stage rule. **Byte-identical to
/// `panel/Sources/BobPanel/CardSections.swift`** from the line below, pinned
/// by `host/tests/test_card_sections.py`: edit the panel's copy and paste.
enum CardSections {
    /// Every section a card screen may draw. The raw value is the fold row's
    /// label, so the two surfaces cannot word one differently.
    enum Section: String, CaseIterable {
        case status = "STATUS"
        case manualCheck = "MANUAL CHECK"
        case closeSignature = "CLOSED BY"
        case objective = "OBJECTIVE"
        case verbs = "ACTIONS"
        case plan = "PLAN"
        case workRecord = "WHAT CHANGED"
        case run = "WHAT RAN"
        case editor = "EDIT CARD"
        case instructions = "INSTRUCTIONS"
        case crew = "CREW"
        case session = "SESSION"
        case thread = "MESSAGES"
        case queue = "QUEUED"
        case timeline = "TIMELINE"
        case documents = "DOCUMENTS"
        case attachments = "ATTACHMENTS"
        case danger = "DELETE"
        /// The three added by `plans/2026-09-20-simplify-card-details.md`,
        /// after Delete so the earlier labels keep their lines: the
        /// evidence fold that used to sit outside the rule, the verbs that
        /// are not the one next action, and the one row everything folded
        /// sits behind.
        case collaboration = "COLLABORATION"
        case otherVerbs = "OTHER ACTIONS"
        case more = "MORE"
        /// A scout's written report — the deliverable of a scout card, so
        /// it is a section of its own rather than a path under DOCUMENTS
        /// (added 21 Sep 2026, after MORE so the earlier labels keep their
        /// lines). Drawn on every scout: the report once it is attached,
        /// and a line saying the scout is still out until then.
        case report = "REPORT"
        /// The cards this one waits on, whether each is done, and the cards
        /// it unblocks (added 24 Sep 2026, after REPORT so the earlier labels
        /// keep their lines). Pinned beside QUEUED, because a card held by a
        /// dependency says so in the queued line and the reason sits here.
        case dependencies = "WAITS ON"
        /// A finished card's branch against the main line: its commits,
        /// the files it changed and each one's changes (added 3 Oct 2026,
        /// after WAITS ON so the earlier labels keep their lines). Fetched
        /// on the row's open, never on a poll.
        case changes = "CHANGES"
        /// The one-way question a session parked on this card, with the
        /// answer box (added 6 Dec 2026, after CHANGES so the earlier
        /// labels keep their lines). Pinned and first after STATUS, and
        /// it draws nothing on a card with no question.
        case decision = "DECISION"
        /// The questions asked when the plan was written, each with the
        /// option chosen, who chose it, when and why (added 20 Dec 2026,
        /// after DECISION so the earlier labels keep their lines). Lives in
        /// the Plan tab; draws nothing on a card whose plan recorded none.
        case decisions = "DECISIONS"
    }

    /// Where the card is in its life. Four columns, with In progress split
    /// three ways by what the daemon says about the bound session.
    enum Stage: String, CaseIterable {
        case prep, backlog, running, manualCheck, ended, done
    }

    /// The one sentence drawn at the top of a card waiting on a check.
    static let statusLine = "Finished — waiting on your check"

    /// `manualCheckDue` is the daemon's `manual_check_due` — steps present
    /// *and* the assistant no longer typing — and it wins over `linkState`,
    /// because a check somebody has to do is the reason the card is open.
    /// `runActive` is the daemon's `run_active`, the pipeline band's own
    /// RUN/ENDED split: a `live` card whose session Dark Army can no longer hear
    /// never reaches `link_state == "ended"`, and drawing it as running
    /// while the band draws it ENDED is the two-surfaces-disagree bug. So
    /// a bound card (`linkState` non-empty) that is not running is `.ended`
    /// here too; a card with no link at all is `.running` by column and
    /// says so in `stateWords(for:linked:)`. An unknown column is Backlog,
    /// the panel's own `BoardColumn` fallback.
    static func stage(column: String, linkState: String,
                      manualCheckDue: Bool, runActive: Bool) -> Stage {
        switch column {
        case "prep": return .prep
        case "backlog": return .backlog
        case "done": return .done
        case "in_progress":
            if manualCheckDue { return .manualCheck }
            if linkState == "ended" { return .ended }
            if !linkState.isEmpty && !runActive { return .ended }
            return .running
        default: return .backlog
        }
    }

    /// Drawn open wherever they appear, with no chevron: a chevron is a
    /// promise that something is behind it, and these are never hidden.
    /// WAITS ON is pinned beside QUEUED and, like it, draws nothing on a
    /// card with nothing to say.
    /// DECISION is the fifth, and draws nothing on a card without a question.
    static let pinned: Set<Section> = [.status, .decision, .verbs, .queue, .dependencies]

    /// The full order per stage: the pinned five and the stage's lead
    /// first, then MORE, then everything MORE hides, Delete always last.
    /// QUEUED is in every order because a queued card does not move — a
    /// Prep card pressed Start waits in Prep — and it draws nothing unless
    /// the card is queued. WAITS ON follows QUEUED in every order for the
    /// same reason. `.more` appears exactly once in every order and
    /// everything after it is behind that one row until it is pressed.
    static func order(for stage: Stage) -> [Section] {
        switch stage {
        case .prep:
            return [.status, .decision, .verbs, .queue, .dependencies, .more, .report, .editor, .objective,
                    .decisions, .instructions, .crew, .otherVerbs, .collaboration, .timeline,
                    .attachments, .documents, .thread, .danger]
        case .backlog:
            return [.status, .decision, .verbs, .queue, .dependencies, .more, .plan, .decisions, .report, .editor,
                    .objective, .instructions, .crew, .otherVerbs, .collaboration,
                    .timeline, .documents, .attachments, .thread, .danger]
        case .running:
            return [.status, .decision, .verbs, .queue, .dependencies, .more, .report, .session, .thread,
                    .manualCheck, .workRecord, .plan, .decisions, .instructions, .editor,
                    .crew, .run, .otherVerbs, .objective, .collaboration,
                    .timeline, .attachments, .documents, .danger]
        case .manualCheck:
            return [.status, .decision, .manualCheck, .verbs, .queue, .dependencies, .more, .workRecord,
                    .report, .run, .plan, .decisions, .instructions, .editor, .crew, .session,
                    .thread, .otherVerbs, .objective, .collaboration, .timeline,
                    .attachments, .documents, .danger]
        case .ended:
            return [.status, .decision, .report, .verbs, .queue, .dependencies, .more, .workRecord,
                    .changes, .run,
                    .manualCheck, .closeSignature, .plan, .decisions, .instructions, .editor,
                    .session, .thread, .crew, .otherVerbs, .objective,
                    .collaboration, .timeline, .attachments,
                    .documents, .danger]
        case .done:
            return [.status, .decision, .manualCheck, .closeSignature, .report, .verbs, .queue, .dependencies, .more,
                    .objective, .workRecord, .changes, .run, .plan, .decisions, .instructions, .crew,
                    .session, .thread, .editor, .otherVerbs, .collaboration,
                    .timeline, .attachments, .documents, .danger]
        }
    }

    /// Open by default at this stage; the pinned four are implied. Three
    /// exceptions to "everything behind MORE", and only three: a card with
    /// a check open — waiting on it, or Done with it still open — opens with
    /// the check's steps, because the steps are the next action; a finished card opens with its close note, because
    /// Reviewed is a judgment about that note; and a scout that has come
    /// back — its run ended or the card Done — opens with its report,
    /// because the report is what the card was for. REPORT leads only on a
    /// scout: on a build card the section has no content and draws nothing.
    /// `.more` is never here.
    static func leads(for stage: Stage) -> Set<Section> {
        switch stage {
        case .prep: return []
        case .backlog: return []
        case .running: return []
        case .manualCheck: return [.manualCheck]
        case .ended: return [.report]
        case .done: return [.manualCheck, .closeSignature, .report]
        }
    }

    static func isOpen(_ s: Section, stage: Stage, opened: Set<Section>) -> Bool {
        pinned.contains(s) || leads(for: stage).contains(s) || opened.contains(s)
    }

    /// The sections MORE hides at this stage, in the order's own order: the
    /// order minus the pinned, the leads and the MORE row itself.
    static func hidden(for stage: Stage) -> [Section] {
        order(for: stage).filter { $0 != .more && !isOpen($0, stage: stage, opened: []) }
    }

    /// Whether a section is on screen at all — as a body or as a row. The
    /// MORE row and everything the rule opens always are; the rest only once
    /// MORE has been pressed. MORE's own open state rides `opened` like any
    /// other section's, so a screen needs no second slot for it and the
    /// card-swap and stage-change resets already cover it.
    static func shown(_ s: Section, stage: Stage, opened: Set<Section>) -> Bool {
        s == .more || isOpen(s, stage: stage, opened: []) || opened.contains(.more)
    }

    /// One sentence saying where the card stands, always present on the
    /// card screen, in words a person can read without knowing a column
    /// name. The manual-check stage keeps the sentence the screens already
    /// draw, so `statusLine` stays the one wording of it. `linked` is
    /// whether a session is bound at all (`link_state` non-empty): an In
    /// progress card nobody is working — moved there with the launcher
    /// off, or sent Back and dropped in again — is `.running` by column,
    /// and saying an assistant is working on it would be a lie.
    static func stateWords(for stage: Stage, linked: Bool,
                           working: Bool = true) -> String {
        switch stage {
        case .prep: return "Not planned yet"
        case .backlog: return "Planned — ready to start"
        case .running:
            if !linked { return "In progress — nobody working on it yet" }
            return working ? "An assistant is working on it"
                           : "The assistant has stopped — not marked done yet"
        case .manualCheck: return statusLine
        case .ended: return "The run ended — not marked done yet"
        case .done: return "Done"
        }
    }

    /// The bound reading, for a caller with no link to speak of.
    static func stateWords(for stage: Stage) -> String {
        stateWords(for: stage, linked: true)
    }

    /// What the screen drawing the card can actually do from where it is —
    /// filled by each surface from the gates it already computes (Dark Army's
    /// launcher on, a session it can type at, the daemon honouring the
    /// verb), all `false` by default so an older Mac offers nothing it
    /// cannot do. Never the tool.
    struct Reach: Equatable {
        var canRefine = false
        var canStart = false
        var canReply = false
        var canMarkChecked = false
        var canMarkDone = false
        var canReview = false
        /// A Done card's Review & merge, where the screen offers it
        /// (`CardMerge.reviewMergeOffered` and the screen's own gates).
        var canReviewMerge = false
        /// A Done card's plain MERGE (`CardMerge.offered`), which leads only
        /// where Review & merge is not offered — a stored one-way SHIP.
        var canMerge = false
        /// A Done card whose merge stopped, with no Fix helper at work
        /// (`CardMerge.fixOffered`): Fix is the next step.
        var canFix = false
        /// A card waiting on the person's decision, where the screen offers
        /// its Answer. Declared last so every memberwise call stays valid.
        var canAnswer = false
    }

    /// The one verb a card leads with. The raw value is the button's label
    /// where the surface draws a plain one; `none` draws no band at all.
    enum NextAction: String {
        case refine = "Refine"
        case start = "Start"
        case answer = "Answer"
        case reply = "Send a message"
        case markChecked = "Mark checked"
        case done = "Done"
        case review = "Reviewed"
        case reviewMerge = "Review & merge"
        case merge = "Merge"
        case fix = "Fix"
        case none = ""
    }

    /// The one next action from the stage and what the screen can reach: a
    /// Prep card leads with Refine (Start where Refine is not offered), a
    /// planned card with Start, a card being worked with the message box, a
    /// card waiting on a check with Mark checked (the message box where that
    /// verb is not honoured), an ended run with Done, a finished card with
    /// Fix where its merge stopped, else Review & merge where offered, else
    /// Merge where only it is offered (a one-way SHIP is the person's), else
    /// Reviewed — `CardActionWeight.primary`'s Done order, so the window
    /// never leads with Reviewed on a branch still waiting to be merged.
    /// Every other verb sits under OTHER ACTIONS. A card waiting on the
    /// person's decision leads with Answer in every stage but Done, drawn like the message box in the
    /// body (its DECISION section), never in the header or the bar.
    static func nextAction(stage: Stage, reach: Reach) -> NextAction {
        switch stage {
        case .prep:
            if reach.canAnswer { return .answer }
            if reach.canRefine { return .refine }
            return reach.canStart ? .start : .none
        case .backlog:
            if reach.canAnswer { return .answer }
            return reach.canStart ? .start : .none
        case .running:
            if reach.canAnswer { return .answer }
            return reach.canReply ? .reply : .none
        case .manualCheck:
            if reach.canAnswer { return .answer }
            if reach.canMarkChecked { return .markChecked }
            return reach.canReply ? .reply : .none
        case .ended:
            if reach.canAnswer { return .answer }
            return reach.canMarkDone ? .done : .none
        case .done:
            if reach.canFix { return .fix }
            if reach.canReviewMerge { return .reviewMerge }
            if reach.canMerge { return .merge }
            return reach.canReview ? .review : .none
        }
    }

    /// What the closed row may say about its contents, all of it already on
    /// the card. Every member defaults, so a surface fills what it knows.
    struct Facts: Equatable {
        var files = 0
        var filesTotal = 0
        var filesAvailable = true
        var hasReport = false
        var planAttached = false
        var planApproved = false
        var planMissing = false
        /// `true` once `report_path` is set on a scout; the REPORT row reads
        /// `attached`, and `still out` on a scout that has not come back.
        var reportAttached = false
        var isScout = false
        var messages = 0
        var attachments = 0
        var documents = 0
        var manualNote = false
        var crewStages = 0
        /// How many cards this one waits on, for `WAITS ON · 2`.
        var dependencies = 0
        /// How long the card has existed, already formatted (`"3d 4h"`), so
        /// the closed TIMELINE row reads `TIMELINE · 3d 4h`. `""` unknown.
        var age = ""
        /// How many sections the MORE row hides on this card, so the closed
        /// row reads `MORE · 9`. 0 draws the bare label.
        var hidden = 0
    }

    /// The closed-row tail, `""` where nothing cheap is known. The row draws
    /// `label` and then `" · " + summary` only when this is non-empty.
    static func summary(_ s: Section, facts: Facts) -> String {
        switch s {
        case .workRecord:
            if !facts.filesAvailable { return "folder unreadable" }
            return facts.filesTotal == 1 ? "1 file" : "\(facts.filesTotal) files"
        case .plan:
            if facts.planMissing { return "missing" }
            if facts.planApproved { return "approved" }
            return facts.planAttached ? "attached" : ""
        case .report:
            if facts.reportAttached { return "attached" }
            return facts.isScout ? "still out" : ""
        case .thread: return facts.messages > 0 ? "\(facts.messages)" : ""
        case .attachments: return facts.attachments > 0 ? "\(facts.attachments)" : ""
        case .documents: return facts.documents > 0 ? "\(facts.documents)" : ""
        case .crew: return facts.crewStages > 0 ? "\(facts.crewStages)" : ""
        case .dependencies:
            return facts.dependencies > 0 ? "\(facts.dependencies)" : ""
        case .manualCheck: return facts.manualNote ? "note" : ""
        case .timeline: return facts.age
        case .more: return facts.hidden > 0 ? "\(facts.hidden)" : ""
        default: return ""
        }
    }

    /// The whole closed-row text, in one place so both surfaces draw it the
    /// same: `"WHAT CHANGED · 4 files"`, or the bare label.
    static func rowText(_ s: Section, facts: Facts) -> String {
        let tail = summary(s, facts: facts)
        return tail.isEmpty ? s.rawValue : s.rawValue + " · " + tail
    }

    // MARK: Tabs

    /// The card screen's tabs (6 Dec 2026), which replace the MORE row and
    /// its chevrons on both screens. The bar is fixed at the top of the
    /// screen, never in the scroll; Summary opens with the card's name and
    /// the raised panel of `summaryHead`, and every section lives in exactly
    /// one tab, in the stage's own `order`. The raw value is the tab's label.
    /// `pinned`, `leads`, `isOpen`, `shown` and `hidden` stay tabled for the
    /// stage's emphasis; the screens draw through the tabs.
    enum Tab: String, CaseIterable {
        case summary = "Summary"
        case work = "Work"
        case plan = "Plan"
        case messages = "Messages"
        case edit = "Edit"
    }

    /// The raised panel at the top of Summary, under the card's name: where
    /// the card stands, the box of the one next action, and the queued line.
    static let summaryHead: [Section] = [.status, .verbs, .queue]

    /// The one tab a section lives in; nil for MORE, which the tabs replace.
    static func tab(for s: Section) -> Tab? {
        switch s {
        case .more: return nil
        case .status, .decision, .verbs, .queue, .manualCheck, .closeSignature, .report,
             .objective, .dependencies, .otherVerbs:
            return .summary
        case .workRecord, .changes, .run, .session, .collaboration, .timeline:
            return .work
        case .plan, .decisions, .instructions, .crew, .documents, .attachments: return .plan
        case .thread: return .messages
        case .editor, .danger: return .edit
        }
    }

    /// The tab bar's order at this stage: Summary first always, then what
    /// the stage is about — the plan before a run, the work during and after.
    /// Five tabs, no more: the timeline is part of Work, the edit form and
    /// Delete share Edit.
    static func tabs(for stage: Stage) -> [Tab] {
        switch stage {
        case .prep, .backlog:
            return [.summary, .plan, .messages, .work, .edit]
        case .running:
            return [.summary, .work, .messages, .plan, .edit]
        case .manualCheck, .ended, .done:
            return [.summary, .work, .plan, .messages, .edit]
        }
    }

    /// One tab's sections under its head, in the stage's order: Summary's
    /// `summaryHead` is drawn in its own panel above them, never twice.
    static func sections(in tab: Tab, stage: Stage) -> [Section] {
        order(for: stage).filter { self.tab(for: $0) == tab && !summaryHead.contains($0) }
    }

    /// The tab on screen: the one picked while it still has something to
    /// show, else the first tab in the stage's order that does. nil only
    /// when no tab has anything.
    static func shownTab(picked: Tab?, stage: Stage, available: Set<Tab>) -> Tab? {
        if let picked, available.contains(picked) { return picked }
        return tabs(for: stage).first { available.contains($0) }
    }

    /// The tab's label with a count where the card already knows one:
    /// `"Messages · 3"`, `"Work · 4"`, or the bare label.
    static func tabText(_ t: Tab, facts: Facts) -> String {
        var tail = ""
        switch t {
        case .messages: tail = facts.messages > 0 ? "\(facts.messages)" : ""
        case .work: tail = facts.filesTotal > 0 ? "\(facts.filesTotal)" : ""
        case .plan: tail = facts.planMissing ? "missing" : (facts.planApproved ? "approved" : "")
        default: tail = ""
        }
        return tail.isEmpty ? t.rawValue : t.rawValue + " · " + tail
    }
}

/// The card timeline's shared rule. **Byte-identical to
/// `panel/Sources/BobPanel/CardTimeline.swift`** from the line below, pinned
/// by `host/tests/test_card_timeline.py`: edit the panel's copy and paste.
enum CardTimeline {
    /// The words for a moment the daemon did not witness, and for the gap
    /// after it. The daemon's own constant, mirrored.
    static let notObserved = "not observed"
    /// The daemon's `RECENT_ONLY_NOTE`, mirrored for a client that wants to
    /// recognise it; drawn from the report verbatim, never from here.
    static let recentOnlyNote = "Permission asks older than a day are not kept."

    /// One drawn row. `when` is the moment as a short local date-time or
    /// `notObserved`; `gap` is the elapsed figure since the previous row,
    /// the daemon's gap words, or nil on the first row. Words only.
    struct Row: Identifiable, Equatable {
        let id: Int
        let label: String
        let note: String
        let when: String
        let gap: String?
        let durable: Bool
    }

    /// `"12s"`, `"5m"`, `"2h 10m"`, `"3d 4h"`; `""` for nil or a negative.
    /// Matches the daemon's `elapsed_text` exactly.
    static func elapsed(_ seconds: Double?) -> String {
        guard let seconds, seconds.isFinite, seconds >= 0 else { return "" }
        let total = Int(seconds)
        if total < 60 { return "\(total)s" }
        var minutes = total / 60
        if minutes < 60 { return "\(minutes)m" }
        var hours = minutes / 60
        minutes -= hours * 60
        if hours < 24 {
            return minutes > 0 ? "\(hours)h \(minutes)m" : "\(hours)h"
        }
        let days = hours / 24
        hours -= days * 24
        return hours > 0 ? "\(days)d \(hours)h" : "\(days)d"
    }

    /// A moment as a short local date-time, or `notObserved`.
    static func when(_ at: Double?) -> String {
        guard let at, at > 0 else { return notObserved }
        return whenFormatter.string(from: Date(timeIntervalSince1970: at))
    }

    /// One formatter for every row: building one per step per body was the
    /// card window's per-frame cost.
    private static let whenFormatter: DateFormatter = {
        let formatter = DateFormatter()
        // Follows the system's zone and locale as they change; a plain
        // formatter is fixed at first use.
        formatter.timeZone = .autoupdatingCurrent
        formatter.locale = .autoupdatingCurrent
        formatter.setLocalizedDateFormatFromTemplate("d MMM HH:mm")
        return formatter
    }()

    /// The report's steps as rows, in the daemon's order: the first row
    /// has no gap; a row whose `since_previous_seconds` is present draws
    /// its elapsed figure; otherwise the daemon's gap words, or nil where
    /// it named none.
    static func rows(_ report: CardTimelineReport) -> [Row] {
        var out: [Row] = []
        for (index, step) in report.steps.enumerated() {
            var gap: String? = nil
            if index > 0 {
                if let since = step.sincePreviousSeconds {
                    gap = elapsed(since)
                } else if !step.gap.isEmpty {
                    gap = step.gap
                }
            }
            out.append(Row(id: index,
                           label: step.label.isEmpty ? step.kind : step.label,
                           note: step.note,
                           when: step.observed ? when(step.at) : notObserved,
                           gap: gap,
                           durable: step.durable))
        }
        return out
    }

    /// `"Waiting for your review · 2d 4h"`, or the label with `notObserved`
    /// where the entry moment was never seen; nil where nothing is waiting.
    /// `now` is the report's own clock, so nothing here ticks.
    static func openLine(_ report: CardTimelineReport, now: Double) -> String? {
        guard let open = report.open, !open.label.isEmpty else { return nil }
        guard let since = open.since else {
            return open.label + " · " + notObserved
        }
        return open.label + " · " + elapsed(now - since)
    }
}

/// What the priority box may hold, judged as it is typed rather than at
/// Save: the store's `normalise_priority` rule — empty is "no opinion",
/// otherwise ASCII digits from 0 to 100 — restated so the sentence beside
/// the box and the daemon's refusal can never disagree. Copied byte-equal
/// into `ios/BobPhone/CardDetailView.swift` and pinned by
/// `host/tests/test_priority_input.py`.
enum PriorityInput {
    static let limit = 100
    static let words = "a whole number from 0 to 100, or empty"

    /// `nil` where the text is fine; otherwise one short sentence.
    static func problem(_ text: String) -> String? {
        let trimmed = text.trimmingCharacters(in: .whitespaces)
        if trimmed.isEmpty { return nil }
        guard trimmed.allSatisfy({ $0.isASCII && $0.isNumber }),
              let number = Int(trimmed) else { return words }
        return number > limit ? words : nil
    }
}

/// A running Review & merge: the ring of how far the review probably is
/// (`review_merge_estimate`) beside `CardMerge`'s words — `Reviewing… · ~6
/// min left`, or `Queued · 2nd in line` while it waits. The Mac's
/// `ReviewMergeRunning`, on the phone. The caller's font and colour reach
/// the words.
struct PhoneReviewMergeRunning: View {
    let card: BoardCard
    var ring: CGFloat = 12

    var body: some View {
        let estimate = card.reviewMergePlace > 0 ? nil : card.reviewMergeEstimate
        HStack(spacing: 6) {
            if let estimate {
                EstimateRing(fraction: RunEstimate.fraction(estimate),
                             over: estimate.over, size: ring)
            }
            Text(CardMerge.reviewMergeRunningLabel(place: card.reviewMergePlace,
                                                   timeLeft: estimate.map(RunEstimate.timeLeft)))
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(estimate.map { "Review and merge, " + RunEstimate.spoken($0) }
                            ?? CardMerge.reviewMergeRunningLabel(place: card.reviewMergePlace))
    }
}

/// A goal's thread: which rows are posts and what a post calls its writer.
/// **Byte-identical to `panel/Sources/BobPanel/GoalThreadRule.swift`** from
/// the line below, pinned by `host/tests/test_goal_thread_phone.py`: edit the
/// panel's copy and paste.
enum GoalThreadRule {
    static let via = "goal_thread"
    static let verb = "posted"

    static func isPost(via: String, kind: String) -> Bool {
        via == Self.via && kind != "note"
    }

    static func isPerson(author: String) -> Bool {
        author == "user"
    }

    static func name(author: String, authorName: String) -> String {
        if isPerson(author: author) { return "You" }
        return authorName.isEmpty ? author : authorName
    }
}
