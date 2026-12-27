import AppKit
import CryptoKit
import SwiftUI

/// A saved card in its own window: the top row, the refusal under it and the
/// page shown (`docs/panel-window-contract.md`, *The card window*). One page
/// each stands in `CardSummaryTab`, `CardWorkTab`, `CardPlanTab` and
/// `CardEditMode`; the messages beside them in `CardConversation`.
struct CardWindowView: View {
    /// Not observed: every `client` read below is a call, never a drawn
    /// property. The board comes through `boardFeed`, the rest through `feed`.
    let client: DaemonClient
    let card: BoardCard
    /// Not observed: `feed.card` and `feed.facts` say when to draw again.
    let boardFeed: BoardFeed
    @StateObject var feed: CardSheetFeed
    @ObservedObject var state: BoardState
    @ObservedObject var model: CardWindowModel
    /// A keystroke in the form publishes this object, not the board's state.
    @ObservedObject var editor: CardEditorState
    @ObservedObject var presses: LookPresses
    let transport: (@MainActor (CardSend) async -> ActionResult)?

    init(client: DaemonClient, state: BoardState, card: BoardCard, model: CardWindowModel,
         feed: CardSheetFeed? = nil, presses: LookPresses? = nil,
         transport: (@MainActor (CardSend) async -> ActionResult)? = nil) {
        self.client = client
        self.card = card
        self.transport = transport
        boardFeed = client.boardFeed
        _feed = StateObject(wrappedValue: feed ?? CardSheetFeed(client: client, cardId: card.id))
        _state = ObservedObject(wrappedValue: state)
        _model = ObservedObject(wrappedValue: model)
        _editor = ObservedObject(wrappedValue: model.editor)
        _presses = ObservedObject(wrappedValue: presses ?? .shared)
    }

    /// Which referenced document is open in the reader, and what it said.
    @State var openedPath: String?

    @State var openedText = ""

    /// The attached plan's text, loaded once per `planPath` (`.task(id:)`)
    /// rather than read on every body evaluation — the sheet redraws per
    /// snapshot and a 64 KB read per frame on the main actor is the habit
    /// this codebase keeps removing. nil while there is nothing to show;
    /// `planMissing` distinguishes "no plan" from "the card names one and it
    /// is not there", which must be words on screen, never a blank pane.
    @State var planText: String?

    /// Whether the plan's technical half is unfolded. View state only —
    /// reset in `loadPlan()` so every open and every card swap in the
    /// reused window starts at the plain half.
    @State var planDetailOpen = false

    @State var planMissing = false

    /// A scout's report, read once per path like `planText`, through the
    /// same containment and bounded read. `reportMissing` is the card
    /// naming a report that is not there — words on screen, never a blank.
    @State var reportText: String?

    @State var reportMissing = false

    /// The check file a card was flagged with, read once per path like
    /// `reportText`; `manualCheckMissing` is the card naming a file that is
    /// not there. `manualNote` is the Passed / Failed note being typed.
    @State var manualCheckText: String?

    @State var manualCheckMissing = false

    /// The daemon's words for a check file it would not serve (moved,
    /// edited out of shape, outside the project's folder). With it, Mark
    /// checked comes back so the badge always has a way off.
    @State var manualCheckReason = ""

    /// The read itself failed (no answer, a refusal before the token
    /// loaded, a reply that would not decode) — not the daemon refusing the
    /// file, so Passed / Failed stay and the line says the read failed.
    @State var manualCheckFetchFailed = false

    @State var decisionSending = false

    /// SHA-256 of the plan text drawn above, computed once beside the read.
    /// It is what an Approve press echoes to the daemon, so the approval is
    /// of the wording actually on screen — the panel never approves a file it
    /// has not itself read.
    @State var planDigest = ""

    @State var sending = false

    @State var sendNote = ""

    @State var thread: [CardMessage] = []

    @State var runReport: SessionRecordReport?

    @State var runFetchFailed = false

    /// What Dark Army observed the last run do. Normally arrives with the card
    /// fetch the sheet already makes; the client route is the fallback for a
    /// reply that carried none.
    @State var workRecord: WorkRecord?

    /// The card's timeline, fetched once per open and per stage change off
    /// the same single-card read the work record rides (`loadTimeline`).
    /// Nil until it lands and nil from an older daemon, which is what draws
    /// the TIMELINE row absent.
    @State var timeline: CardTimelineReport?

    /// The questions the card's plan recorded, off the same single-card read
    /// (no second request), with the card it was read for so a swap to another
    /// card never draws the last one's. Nil until it lands and from an older
    /// daemon, which draws the DECISIONS section absent.
    @State var decisionsRead: (cardId: String, rows: [CardDecision])?

    /// What the agent checked itself, off the same single-card read as the
    /// timeline (no second request); nil until it lands, and from an older
    /// daemon.
    @State var evidence: CardEvidence?

    /// The file whose changes are open, by its index in the record's own
    /// list — an index, never a path, which is the whole containment story.
    @State var openFile: Int?

    @State var fileDiff: WorkRecordDiff?

    /// The CHANGES section's page: the card's branch against the main line,
    /// fetched when the section opens (never on a poll), and the one file
    /// whose changes are open, by its index in that page's own list.
    /// `changesFailed` is the read itself failing, not the daemon saying no.
    @State var changes: CardChangesReport?

    @State var changesFailed = false

    @State var changeFile: Int?

    @State var changeDiff: CardChangeDiff?

    /// `changeDiff`'s lines, numbered once per fetch (`DiffNotes.lines`).
    @State var changeLines: [DiffNotes.Line] = []

    @State var lineNotesSending = false

    @State var lineNotesRefusal = ""

    /// What the daemon said to the last Open as GitHub issue press, in words.
    @State var issueNote = ""

    /// How wide the window is, before the panel's own scale.
    @State var windowWidth = CardWindowMetrics.defaultWidth

    @State var messagesWidth = CardMessagesRule.stored(
        UserDefaults.standard.object(forKey: CardMessagesRule.widthKey))

    /// Where the reader of the messages is, and what holds them there.
    @State var reader = CommReader()

    @State var keeper = CommPlaceKeeper()

    /// Where the window's own three buttons end; 0 where none are drawn.
    @Environment(\.cardLightsRight) private var lightsRight

    @FocusState var answerFocused: Bool

    var board: Board { boardFeed.board }

    /// The card as the snapshot has it now, which is not the draft.
    var live: BoardCard? {
        board.cards.first { $0.id == card.id } ?? card
    }

    /// The one sender of a card's verbs, on the board as it stands now.
    var actions: BoardCardActions {
        BoardCardActions(state: state, client: client, presses: presses, inWindow: true,
                          transport: transport)
    }

    // MARK: - Layout

    var body: some View {
        VStack(spacing: 0) {
            topRow
            underRow
            HStack(spacing: 0) {
                page
                if messagesVisible, messagesBeside { messagesColumn }
            }
            .overlay(alignment: .trailing) {
                if messagesVisible, !messagesBeside { messagesFloat }
            }
        }
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { windowWidth = $0 }
        .onChange(of: messagesVisible, initial: true) { _, on in
            if on { model.messagesSeenShown = true }
            noteMessagesSeen()
        }
        .onReceive(reader.$atBottom) { bottom in
            if bottom { DispatchQueue.main.async { noteMessagesSeen() } }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
        .background { CardWindowKeys(model: model).frame(width: 0, height: 0) }
        // Keyed on what each page can go stale by, never on the picture.
        .task(id: live?.planPath ?? "") { loadPlan() }
        .task(id: live?.reportPath ?? "") { loadReport() }
        .task(id: live?.manualCheckPath ?? "") { await loadManualCheck() }
        .task(id: threadFetchKey) { await loadThread() }
        .task(id: live?.sessionId ?? "") { await loadRunRecord() }
        .task(id: workRecordFetchKey) { await loadWorkRecord() }
        .task(id: changesFetchKey) { await loadChanges() }
        .task(id: timelineFetchKey) { await loadTimeline() }
        .onAppear { model.onKey = { key in self.press(key) } }
        .onChange(of: model.focusQuestion) { answerFocused = true }
    }

    @ViewBuilder
    private var page: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                switch model.page {
                case .tab(.summary): summaryPage
                case .tab(.work): sections(.work)
                case .tab(.plan): sections(.plan)
                case .edit: editPage
                }
            }
            .padding(20)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        // A new page starts at its top, not at the last one's offset.
        .id(pageKey)
        .modifier(CardStale(client: client))
    }

    private var pageKey: String {
        switch model.page {
        case .tab(let tab): return tab.rawValue
        case .edit: return "edit"
        }
    }

    // MARK: - The top row

    var topRow: some View {
        ViewThatFits(in: .horizontal) {
            row(narrow: false)
            row(narrow: true)
        }
    }

    private func row(narrow: Bool) -> some View {
        LookToolbar(title: live?.title ?? "", detail: placeLine, centre: AnyView(centre)) {
            if model.page != .edit { barGroup }
            slotView(narrow: narrow)
            more
        }
        .padding(.leading, lightsRight)
        .background(WindowDragArea())
    }

    private var placeLine: String {
        guard let live else { return "" }
        return [live.project, columnLabel(live.column)].filter { !$0.isEmpty }
            .joined(separator: " \u{00B7} ")
    }

    @ViewBuilder
    private var centre: some View {
        if model.page == .edit {
            LookTag(words: "Editing the card", symbol: "pencil")
        } else {
            LookSegments(items: CardSections.tabs(for: stage).map {
                (id: $0.rawValue, title: CardSections.tabText($0, facts: tabFacts))
            }, choice: Binding(
                get: { shownTab?.rawValue ?? "" },
                set: { raw in
                    if let tab = CardSections.Tab(rawValue: raw) { model.page = .tab(tab) }
                }))
        }
    }

    private var barGroup: some View {
        LookBarGroup((actions.jumpRow(live ?? card) == nil ? [] : [
            LookBarButton(id: "jump", symbol: "terminal", label: "Jump to terminal") {
                jumpToTerminal()
            },
        ]) + [
            LookBarButton(id: "messages", symbol: "bubble.left.and.bubble.right",
                          label: messagesVisible ? "Hide the messages" : "Show the messages",
                          isOn: messagesVisible, fresh: messagesFresh) {
                toggleMessages()
            },
        ])
    }

    func jumpToTerminal() {
        guard let live else { return }
        actions.jump(live)
    }

    /// The list of the tile, for this card.
    private var more: some View {
        Menu {
            BoardCardMenuItems(card: live ?? card, actions: listActions, via: .menu)
        } label: {
            Image(systemName: "ellipsis")
                .lookFont(.strong, .regular)
                .foregroundStyle(Look.text)
                .frame(width: Look.Size.group, height: Look.Size.group)
                .contentShape(Circle())
        }
        .menuStyle(.button)
        .buttonStyle(.plain)
        .menuIndicator(.hidden)
        .lookGlass(in: Circle())
        .fixedSize()
        .clickable()
        .accessibilityLabel("More card actions")
        .modifier(CardAskPopover(question: slotAsks ? nil : ownAsk, actions: actions))
    }

    private var listActions: BoardCardActions {
        var out = actions
        out.leavesOut = model.page == .edit ? ["open", "edit"] : ["open"]
        // Approve stands in the row, so the card's own verb leads the list.
        out.leadsWithMain = !slotAsks || slot.verb == .approve
        return out
    }

    // MARK: - The slot

    /// This card's question, when this window asked it.
    private var ownAsk: BoardCardAsk? {
        state.windowAsk?.cardId == card.id ? state.windowAsk : nil
    }

    /// Whether the question belongs to the verb in the row; else it hangs
    /// from the list it was pressed in.
    private var slotAsks: Bool {
        guard let verb = slot.verb else { return false }
        guard let ask = ownAsk else { return true }
        return ask.verb == verb || (verb == .start
            && (ask.verb == .startUnplanned || ask.verb == .startChanged))
    }

    var reading: CardStateReading {
        guard let live else {
            return CardStateRule.read(card, facts: CardStateFacts(), now: 0)
        }
        let facts = BoardTileFacts.stateFacts(card: live, board: board,
                                              row: { boardFeed.rows[$0] },
                                              rowsAt: boardFeed.rowsTime)
        return CardStateRule.read(live, facts: facts, now: boardFeed.frameTime)
    }

    /// The verb of a press this card is holding.
    var heldVerb: CardVerb? {
        guard let press = presses.current else { return nil }
        let prefix = BoardCardActions.pressID(card.id, "")
        guard press.id.hasPrefix(prefix) else { return nil }
        let name = String(press.id.dropFirst(prefix.count))
        return name == "check" ? .markChecked : CardVerb(rawValue: name)
    }

    /// Whether the plan drawn on the Plan page waits for an approval.
    var approvalOpen: Bool {
        guard let live else { return false }
        return !planDigest.isEmpty && live.planApproved != planDigest
    }

    /// The page is asking something, so it holds the filled button.
    var pageAsks: Bool {
        guard let live, model.page == .tab(.summary) else { return false }
        return live.decisionDue || live.manualCheckDue || state.reopenAsk == live.id
    }

    var slot: CardToolbarRule.Slot {
        guard let live else { return .words("") }
        var facts = CardToolbarRule.Facts()
        facts.page = model.page
        facts.held = heldVerb
        facts.approvalOpen = approvalOpen
        facts.verb = CardMainVerb.of(live, board: boardFeed.chrome).map(CardMainVerb.word)
        if state.starting.contains(live.id) {
            facts.sent = .start
        } else if state.refining.contains(live.id) {
            facts.sent = .refine
        } else if let press = state.verbPressed[live.id] {
            facts.sent = press.verb ?? facts.verb
        }
        facts.queued = live.isQueued
        facts.reviewPlace = live.reviewMergePlace
        facts.reviewProgress = live.reviewMergeEstimate.map(RunEstimate.fraction)
        facts.reviewLate = live.reviewMergeEstimate?.over ?? false
        return CardToolbarRule.slot(facts, reading: reading)
    }

    @ViewBuilder
    private func slotView(narrow: Bool) -> some View {
        let slot = self.slot
        switch slot {
        case .edit:
            editSlot
        case .held(let verb):
            verbButton(verb, filled: false)
                .disabled(true)
                .opacity(0.45)
        case .verb(let verb):
            verbButton(verb, filled: CardToolbarRule.filled(slot, pageAsks: pageAsks))
                .modifier(CardAskPopover(question: slotAsks ? ownAsk : nil, actions: actions))
        case .line(let words):
            HStack(spacing: 8) {
                slotWords(words)
                LookVerbButton(verb: LookVerb(id: "takeOut", title: "Take out of line",
                                              role: .quiet) {
                    if let live { actions.takeOut(live, via: .cardWindow) }
                })
            }
            .fixedSize()
        case .progress(let words, let short, let fraction, let late):
            HStack(spacing: 7) {
                if let fraction { SlotRing(fraction: fraction, late: late) }
                slotWords(narrow ? short : words, late ? Look.warning : Look.muted)
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(words)
        case .finished(let words):
            HStack(spacing: 5) {
                Image(systemName: "checkmark.circle.fill")
                    .foregroundStyle(Look.accent)
                    .accessibilityHidden(true)
                slotWords(words)
            }
            .lookFont(.body)
        case .words(let words):
            slotWords(words)
        }
    }

    private func slotWords(_ words: String, _ ink: LookColor = Look.muted) -> some View {
        Text(words)
            .lookFont(.body)
            .monospacedDigit()
            .foregroundStyle(ink)
            .lineLimit(1)
            .fixedSize()
    }

    private func verbButton(_ verb: CardVerb, filled: Bool) -> some View {
        LookVerbButton(verb: LookVerb(
            id: BoardCardActions.pressID(card.id, verb.rawValue),
            title: CardVerbWords.title(verb), symbol: CardVerbWords.symbol(verb),
            role: filled ? .main : .outlined,
            action: { pressSlot(verb) }))
            .fixedSize()
            .clickable()
            .reportsKeyboardFocus()
            .help(CardVerbWords.title(verb) + " (\u{2318}\u{23CE})")
    }

    /// The row's button and Command-Return alike.
    func pressSlot(_ verb: CardVerb) {
        guard let live else { return }
        if verb == .approve {
            actions.approve(live, digest: planDigest)
        } else {
            actions.press(verb, live, via: .cardWindow)
        }
    }

    // MARK: - Keys

    /// One of the window's own keys; false hands it on.
    func press(_ key: CardToolbarRule.Key) -> Bool {
        // A question over the window has the keys.
        if key != .escape, ownAsk != nil || model.ask != nil { return false }
        switch key {
        case .main:
            guard let verb = slot.verb else { return false }
            PanelUsage.shared.shortcutUsed("card_main_verb")
            pressSlot(verb)
        case .edit:
            guard model.page != .edit else { return true }
            PanelUsage.shared.shortcutUsed("card_edit")
            model.page = .edit
        case .save:
            guard model.page == .edit else { return true }
            guard model.saveHoldReason == nil else { return true }
            PanelUsage.shared.shortcutUsed("card_save")
            save()
        case .jump:
            guard let live, actions.jumpRow(live) != nil else { return false }
            jumpToTerminal()
        case .remove:
            guard let live else { return false }
            actions.press(.remove, live, via: .cardWindow)
        case .escape:
            if let ask = ownAsk {
                actions.cancelAsk(ask)
            } else if model.ask != nil {
                model.ask = nil
            } else if model.messagesOver, messagesVisible, !messagesBeside {
                model.messagesOver = false
            } else if model.page == .edit {
                cancelEdit()
            } else {
                state.closeCard(card.id)
            }
        }
        return true
    }

    // MARK: - Under the row

    /// The daemon's words for the last refusal, or the card's own error.
    var refusal: String {
        guard let live else { return "" }
        let note = state.refusals[live.id] ?? ""
        return note.isEmpty ? live.dispatchError : note
    }

    /// The preparation line, the refusal and a stale save's way on: outside
    /// the scroll, so none is ever scrolled away.
    @ViewBuilder
    private var underRow: some View {
        if let live {
            VStack(alignment: .leading, spacing: 6) {
                if let prep = live.worktreePrepare, !prep.line.isEmpty,
                   !prep.failed || !refusal.isEmpty {
                    PrepareStepLine(prep: prep, client: client, font: LookType.detail.font())
                }
                if !refusal.isEmpty, model.changedAt == nil {
                    LookRefused(words: refusal, retry: retry(live), dismiss: dismiss(live))
                }
                if let at = model.changedAt { changedRow(at) }
            }
            .padding(.horizontal, 12)
            .padding(.bottom, refusal.isEmpty && model.changedAt == nil ? 0 : 8)
        }
    }

    private func retry(_ live: BoardCard) -> (() -> Void)? {
        if state.retryOffers[live.id] != nil { return { actions.retry(live) } }
        guard let prep = live.worktreePrepare, prep.failed, prep.retry else { return nil }
        // Try again is Start: the Mac goes on at the step that failed.
        return { actions.perform(.retryPreparation, live, via: .cardWindow) }
    }

    private func dismiss(_ live: BoardCard) -> (() -> Void)? {
        if !(state.refusals[live.id] ?? "").isEmpty { return { actions.putAway(live.id) } }
        // The card's own error is the board's; the list's Clear the error
        // takes it off.
        return nil
    }

    // MARK: - Sections

    var shownTab: CardSections.Tab? {
        if case .tab(let tab) = model.page { return tab }
        return nil
    }

    /// Where this card is in its life, read off the snapshot's copy.
    var stage: CardSections.Stage {
        guard let live else { return .backlog }
        return CardSections.stage(column: live.column,
                                  linkState: live.linkState,
                                  manualCheckDue: live.manualCheckDue,
                                  // A session that went quiet mid-turn is
                                  // still being worked, not ended.
                                  runActive: live.runActive || live.beingWorked == true)
    }

    /// What a heading or a tab may say, all of it already on the card.
    var tabFacts: CardSections.Facts {
        var f = CardSections.Facts()
        guard let live else { return f }
        if let head = live.workRecord {
            f.files = head.files
            f.filesTotal = head.filesTotal
            f.filesAvailable = head.filesAvailable
            f.hasReport = head.report
        }
        f.planAttached = !live.planPath.isEmpty
        f.planApproved = !live.planApproved.isEmpty
        f.planMissing = planMissing
        f.reportAttached = !live.reportPath.isEmpty
        f.isScout = live.isScout
        f.attachments = live.attachments.count
        f.documents = documentPaths.count
        f.manualNote = live.needsManualCheck
        f.dependencies = live.dependencies.count
        f.notes = model.lineNotes.count
        if let report = timeline, live.createdAt > 0 {
            f.age = CardTimeline.elapsed(report.generatedAt - live.createdAt)
        }
        return f
    }

    /// Whether a section has anything to draw on this card.
    func hasContent(_ s: CardSections.Section) -> Bool {
        guard let live else { return false }
        switch s {
        case .status: return true
        case .manualCheck: return live.needsManualCheck
        case .decision: return !live.decisionQuestion.isEmpty
        case .closeSignature: return live.isAgentClosed
        case .objective: return true
        case .collaboration: return feed.hasCollaboration
        case .plan: return !live.planPath.isEmpty
        case .report: return live.isScout
        case .workRecord: return live.workRecord != nil
        case .changes: return showsChanges(live)
        case .run: return !live.sessionId.isEmpty
        case .instructions: return !live.prompt.isEmpty
        case .crew: return !live.agentTrail.isEmpty || !live.area.isEmpty || !live.workflow.isEmpty
        case .session:
            return !live.sessionId.isEmpty
                || (live.refineState == "live" && !live.refineSessionId.isEmpty)
                || (live.isAgentAuthored && agent(for: live.author) != nil)
        case .queue: return live.isQueued
        // Something to show, or somewhere to add one: a finished card with
        // no links offers nothing, since nothing waits on a Done card.
        case .dependencies:
            return !live.dependencies.isEmpty || !live.dependents.isEmpty
                || live.column != "done"
        case .timeline: return timeline != nil
        case .decisions: return !decisionRows.isEmpty
        case .documents: return !documentPaths.isEmpty
        case .attachments: return !live.attachments.isEmpty
        // The row, the list, the Messages page and the form have these.
        case .verbs, .otherVerbs, .danger, .thread, .editor, .more: return false
        }
    }

    /// Sections whose body already draws its own heading.
    private static let selfTitled: Set<CardSections.Section> = [
        .crew, .run, .changes, .workRecord, .queue, .dependencies, .manualCheck,
        .decision,
    ]

    /// One tab's sections, in the stage's order, each under its heading.
    @ViewBuilder
    func sections(_ tab: CardSections.Tab,
                  without: Set<CardSections.Section> = []) -> some View {
        let list = CardSections.sections(in: tab, stage: stage)
            .filter { !without.contains($0) && hasContent($0) }
        if list.isEmpty {
            LookEmptyPage(symbol: tab == .plan ? "doc.text" : "hammer",
                          title: tab == .plan ? "No plan yet" : "No work yet",
                          detail: tab == .plan
                            ? "The plan stands here once the card is planned."
                            : "What the agent does stands here once the card starts.")
        }
        ForEach(list, id: \.self) { s in
            VStack(alignment: .leading, spacing: 8) {
                if !Self.selfTitled.contains(s) {
                    CardSectionTitle(CardSections.rowText(s, facts: tabFacts))
                }
                section(s)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder
    private func section(_ s: CardSections.Section) -> some View {
        switch s {
        case .status: statusSection
        case .manualCheck: manualCheckSection
        case .decision: decisionSection
        case .closeSignature: closeSignature
        case .objective:
            if let live {
                OutcomeEditor(client: client, state: state, model: model, card: live,
                              part: .reading)
            }
        case .plan: planSection
        case .report: reportSection
        case .workRecord: workRecordSection
        case .changes: changesSection
        case .run: runSection
        case .instructions: instructions
        case .crew: crewSection
        case .session: sessionSection
        case .queue: queueSection
        case .dependencies: dependenciesSection
        case .timeline: timelineSection
        case .decisions: decisionsSection
        case .documents: documents
        case .attachments: existingAttachments
        case .collaboration: collaboration
        case .verbs, .otherVerbs, .danger, .thread, .editor, .more: EmptyView()
        }
    }

    /// The card's full instructions once its own read lands (the snapshot's
    /// are clipped).
    @ViewBuilder
    private var instructions: some View {
        if let live {
            let opened = model.openedDraft(for: live)
            Text(opened.prompt + (opened.promptTruncated ? "\u{2026}" : ""))
                .font(Theme.prose(13))
                .foregroundStyle(Theme.text)
                .lineSpacing(3)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(12)
                .background(RoundedRectangle(cornerRadius: 8).fill(Theme.card))
            PageCopyRow(text: opened.prompt, root: live.root,
                        place: .instructions, client: client)
        }
    }

    /// Who the card expects and who was seen working on it.
    @ViewBuilder
    private var crewSection: some View {
        if let live {
            CardSectionTitle("CREW", tint: Theme.dim)
            CrewBand(workflow: live.workflow, trail: live.agentTrail, live: [],
                     crew: live.crew, lead: live.area, promised: live.leadFace,
                     style: .grid)
        }
    }

    @ViewBuilder
    private var collaboration: some View {
        CollaborationView(client: client, focus: .card(card.id),
            initiallyExpanded: true,
            onSession: { provider, sid, helper in
                NotificationCenter.default.post(name: .panelShowSession,
                    object: sid, userInfo: ["helper": helper, "provider": provider])
                state.closeCard(card.id)
            },
            onCard: showCollaborationCard)
    }

    /// The saved-card map uses the main panel's complete reveal path, including
    /// closing an agent detail that would otherwise cover the board.
    func showCollaborationCard(_ target: BoardCard) {
        let current = board.cards.filter { $0.id == target.id && $0.root == target.root }
        guard current.count == 1 else { return }
        NotificationCenter.default.post(name: .panelShowCard, object: current[0])
        state.closeCard(card.id)
    }

    func agent(for sessionId: String) -> (Agent, String)? {
        feed.row(session: sessionId)
    }
}

/// The ring of how far a run probably is; amber once it is late.
private struct SlotRing: View {
    let fraction: Double
    let late: Bool

    var body: some View {
        ZStack {
            Circle().stroke(Look.track, lineWidth: 2.5)
            Circle()
                .trim(from: 0, to: max(0.02, min(1, fraction)))
                .stroke(late ? Look.warning : Look.accent,
                        style: StrokeStyle(lineWidth: 2.5, lineCap: .round))
                .rotationEffect(.degrees(-90))
        }
        .frame(width: 14, height: 14)
        .accessibilityHidden(true)
    }
}

/// The page dims while the picture is old; a leaf, so the window's own view
/// never observes the client.
struct CardStale: ViewModifier {
    @ObservedObject var client: DaemonClient

    func body(content: Content) -> some View {
        content.stalePicture(client.link)
    }
}
