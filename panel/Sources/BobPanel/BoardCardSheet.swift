import AppKit
import CryptoKit
import SwiftUI
import UniformTypeIdentifiers

/// The whole of one card, on one screen: everything it holds, everything you can
/// change about it, the plan it points at, and the session doing it.
///
/// **One surface for reading and for editing**, not two. The card in the column
/// is a summary by construction — a title, a sentence and four clipped lines of
/// prompt — and before this the only thing that showed more was an editor that
/// replaced the card *in place* inside its column, in a 260pt-wide strip, with
/// the instructions in a 90pt text box. So the answer to "what does this card
/// actually say?" was to squint at a form. A sheet is the shape the platform
/// already uses for "this one thing, in full", and it has room for the three
/// things a card could never show: the prompt whole, the document the prompt
/// points at, and the assistant that is working on it.
///
/// **It is a window, not a sheet** (30 Aug 2026). The type and file keep the
/// old name — see the note on the frame below — but the presentation is
/// `CardWindowController`'s single reused `NSWindow`, which is what lets a
/// half-typed card be minimised to the Dock and left there while Dark Army is used
/// for something else.
///
/// The composer is the same view with `card == nil`. Two code paths for
/// "describe a piece of work" is how the two drift.
struct BoardCardSheet: View {
    /// Not observed: the sheet redrew on every 2–4 s frame while it watched
    /// the whole client. It reads the board through `boardFeed` and the few
    /// other client fields through `feed` (`CardSheetFeed`); every `client`
    /// read below is a call, never a drawn property.
    let client: DaemonClient
    @ObservedObject var boardFeed: BoardFeed
    @ObservedObject var feed: CardSheetFeed
    @ObservedObject var state: BoardState
    /// The draft, staged files and staging count (`CardEditorState`): a
    /// keystroke publishes this object, not `BoardState`.
    @ObservedObject var editor: CardEditorState
    /// `nil` in composer mode — `isComposer` says so explicitly rather than
    /// being inferred, because a card can also legitimately be `nil` for a
    /// moment when the snapshot that would carry it has not arrived.
    let card: BoardCard?
    let isComposer: Bool

    init(client: DaemonClient, state: BoardState, card: BoardCard?, isComposer: Bool,
         feed: CardSheetFeed) {
        self.client = client
        _boardFeed = ObservedObject(wrappedValue: client.boardFeed)
        _feed = ObservedObject(wrappedValue: feed)
        _state = ObservedObject(wrappedValue: state)
        _editor = ObservedObject(wrappedValue: state.editor)
        self.card = card
        self.isComposer = isComposer
    }

    /// Which referenced document is open in the reader, and what it said.
    @State private var openedPath: String?
    @State private var openedText = ""
    /// The attached plan's text, loaded once per `planPath` (`.task(id:)`)
    /// rather than read on every body evaluation — the sheet redraws per
    /// snapshot and a 64 KB read per frame on the main actor is the habit
    /// this codebase keeps removing. nil while there is nothing to show;
    /// `planMissing` distinguishes "no plan" from "the card names one and it
    /// is not there", which must be words on screen, never a blank pane.
    @State private var planText: String?
    /// Whether the plan's technical half is unfolded. View state only —
    /// reset in `loadPlan()` so every open and every card swap in the
    /// reused window starts at the plain half.
    @State private var planDetailOpen = false
    /// The tab the person picked on *this* card. Screen state and nothing
    /// more — `CardSections.shownTab` falls back to the stage's first tab
    /// with something in it — cleared on a card swap and on a stage change
    /// so every open starts back at the rule. Never banked, never sent.
    @State private var pickedTab: CardSections.Tab?
    @State private var planMissing = false
    /// A scout's report, read once per path like `planText`, through the
    /// same containment and bounded read. `reportMissing` is the card
    /// naming a report that is not there — words on screen, never a blank.
    @State private var reportText: String?
    @State private var reportMissing = false
    /// The check file a card was flagged with, read once per path like
    /// `reportText`; `manualCheckMissing` is the card naming a file that is
    /// not there. `manualNote` is the Passed / Failed note being typed.
    @State private var manualCheckText: String?
    @State private var manualCheckMissing = false
    /// The daemon's words for a check file it would not serve (moved,
    /// edited out of shape, outside the project's folder). With it, Mark
    /// checked comes back so the badge always has a way off.
    @State private var manualCheckReason = ""
    /// The read itself failed (no answer, a refusal before the token
    /// loaded, a reply that would not decode) — not the daemon refusing the
    /// file, so Passed / Failed stay and the line says the read failed.
    @State private var manualCheckFetchFailed = false
    @State private var manualNote = ""
    @State private var manualRecording = false
    /// The answer being typed to the question a session parked on this card,
    /// and whether the press is in flight. The refusal (a changed or already
    /// answered question) is drawn verbatim from `state.refusals`.
    @State private var decisionDraft = ""
    @State private var decisionSending = false
    /// The question asked before a risky choice of that question is sent.
    @State private var decisionAsk: LookAsk?
    /// SHA-256 of the plan text drawn above, computed once beside the read.
    /// It is what an Approve press echoes to the daemon, so the approval is
    /// of the wording actually on screen — the panel never approves a file it
    /// has not itself read.
    @State private var planDigest = ""
    @State private var approving = false
    /// The message being typed at the session doing this card.
    @State private var message = ""
    @State private var sending = false
    @State private var sendNote = ""
    /// Whether the Send-a-message field is disclosed. The button *is* the
    /// deliberate gesture, which is why there is no arm-then-confirm here:
    /// arm-then-confirm in this app guards acts that destroy something —
    /// Stop, Retire, `/clear`, Delete, Clear Done — and a message is not one.
    @State private var messageOpen = false
    @State private var thread: [CardMessage] = []
    @State private var runReport: SessionRecordReport?
    @State private var runFetchFailed = false
    /// What Dark Army observed the last run do. Normally arrives with the card
    /// fetch the sheet already makes; the client route is the fallback for a
    /// reply that carried none.
    @State private var workRecord: WorkRecord?
    /// The card's timeline, fetched once per open and per stage change off
    /// the same single-card read the work record rides (`loadTimeline`).
    /// Nil until it lands and nil from an older daemon, which is what draws
    /// the TIMELINE row absent.
    @State private var timeline: CardTimelineReport?
    /// The questions the card's plan recorded, off the same single-card read
    /// (no second request), with the card it was read for so a swap to another
    /// card never draws the last one's. Nil until it lands and from an older
    /// daemon, which draws the DECISIONS section absent.
    @State private var decisionsRead: (cardId: String, rows: [CardDecision])?
    /// What the agent checked itself, off the same single-card read as the
    /// timeline (no second request); nil until it lands, and from an older
    /// daemon.
    @State private var evidence: CardEvidence?
    /// The file whose changes are open, by its index in the record's own
    /// list — an index, never a path, which is the whole containment story.
    @State private var openFile: Int?
    @State private var fileDiff: WorkRecordDiff?
    /// The CHANGES section's page: the card's branch against the main line,
    /// fetched when the section opens (never on a poll), and the one file
    /// whose changes are open, by its index in that page's own list.
    /// `changesFailed` is the read itself failing, not the daemon saying no.
    @State private var changes: CardChangesReport?
    @State private var changesFailed = false
    @State private var changeFile: Int?
    @State private var changeDiff: CardChangeDiff?
    /// `changeDiff`'s lines, numbered once per fetch (`DiffNotes.lines`).
    @State private var changeLines: [DiffNotes.Line] = []
    /// Notes left on changed lines, held across opening and closing files
    /// until the window shows another card or a send lands
    /// (`docs/card-worktrees.md`, *Notes on changed lines*).
    @State private var lineNotes: [DiffNotes.Note] = []
    @State private var lineNotesSending = false
    @State private var lineNotesRefusal = ""
    /// The revision the store reported inside a `CARD_CHANGED_REFUSAL`, or
    /// nil. While it is set the sheet offers **Save anyway** at exactly that
    /// number and nothing else; cleared by a successful save or by Leave it.
    @State private var cardChangedAt: Int?
    @State private var deleteArmed = false
    /// The bug report's Open as GitHub issue, armed and not yet confirmed
    /// (`docs/agent-issues.md`). Belongs to the card it was armed on.
    @State private var issueArmed = false
    /// What the daemon said to the last Open as GitHub issue press, in words.
    @State private var issueNote = ""
    /// The window's width, read off the layout, for the properties sidebar.
    @State private var windowWidth: CGFloat = 0
    @State private var preparing = false
    @State private var prepareNote = ""
    /// The root Prepare last suggested, or `""` for "no question on screen".
    /// View state and nothing more: it is on no card, no store column, no
    /// snapshot and in no banked draft, so a resumed composer never carries a
    /// stale opinion. Cleared the moment the question is answered — by
    /// accepting it, by keeping the current folder, or by the person picking
    /// for themselves.
    @State private var suggestedRoot = ""
    /// The root the picker held before Prepare's suggestion was applied,
    /// so the line under it can offer one way back. View state only, like
    /// `suggestedRoot`: on no card and in no banked draft.
    @State private var revertRoot = ""
    @State private var attachNote = ""
    @State private var revealReason: ComposerPhase.Reveal = .resumed
    @FocusState private var ideaFocused: Bool
    @FocusState private var titleFocused: Bool
    @FocusState private var summaryFocused: Bool
    @FocusState private var promptFocused: Bool
    @FocusState private var workflowFocused: Bool
    @FocusState private var messageFocused: Bool

    private var board: Board { boardFeed.board }

    /// The saved-card map uses the main panel's complete reveal path, including
    /// closing an agent detail that would otherwise cover the board.
    func showCollaborationCard(_ target: BoardCard) {
        let current = board.cards.filter { $0.id == target.id && $0.root == target.root }
        guard current.count == 1 else { return }
        NotificationCenter.default.post(name: .panelShowCard, object: current[0])
        state.closeEditor()
    }

    /// The card as the *snapshot* currently has it, which is not the draft: the
    /// draft is what somebody is typing and this is what the daemon holds. The
    /// session state, the link and the dispatch error are all read from here.
    private var live: BoardCard? {
        guard let card else { return nil }
        return board.cards.first { $0.id == card.id } ?? card
    }

    var body: some View {
        VStack(spacing: 0) {
            header
            // Refusals and an armed verb's confirmation pair sit under the
            // header, outside the scroll, so neither is ever scrolled away
            // (UI audit B1, B2).
            headerBanners
            if let live, let readiness = live.readiness, !isComposer {
                readinessBlock(readiness)
            }
            Divider()
            // A saved card's tab bar is fixed here, over the scroll, so it
            // never moves while the tab under it scrolls.
            if !isComposer, live != nil {
                tabBar
            }
            HStack(alignment: .top, spacing: 0) {
            ScrollView {
                // The composer keeps its one unfolded form and reads no
                // rule. A saved card draws the picked tab's sections in the
                // stage's order — Summary opening with the card's name and
                // its status panel (`CardSections.summaryHead`) — no chevrons.
                if isComposer {
                    VStack(alignment: .leading, spacing: 16) {
                        fields
                    }
                    .padding(20)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .dropDestination(for: URL.self) { urls, _ in
                        guard isComposer, !state.composerSaving else { return false }
                        attach(urls: urls)
                        return true
                    }
                } else if live != nil {
                    tabBody
                }
            }
            // A new tab starts at its top, not at the last tab's offset.
            .id(shownTab)
            // At 900pt and wider a saved card keeps its properties in a
            // 260pt sidebar beside the sections (UI audit B1).
            if !isComposer, windowWidth >= CardWindowMetrics.sidebarFrom, let live {
                GlassReader { on in if !on { Divider() } }
                propertiesSidebar(live)
                    .frame(width: CardWindowMetrics.sidebarWidth)
            }
            }
            GlassReader { on in if !on { Divider() } }
            footer
                .floatingGlassBar()
        }
        .background(GeometryReader { geo in
            Color.clear
                .onAppear { windowWidth = geo.size.width }
                .onChange(of: geo.size.width) { _, width in windowWidth = width }
        })
        // The type name is a leftover: this view lives in its own ordinary
        // window now (`CardWindow.swift`), not in a panel-attached sheet. A
        // rename would touch every call site and test for zero behaviour, so
        // this note stands in for one. The floor is the window's own
        // `contentMinSize` (`CardWindow.swift`), never a frame here: that
        // floor is capped to the screen at a large panel scale, and a
        // 620pt view minimum inside a shorter window overflowed it and
        // clipped the header's verb and the footer's buttons at both ends.
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
        .preferredColorScheme(.dark)
        // Keyed on the path, not the card: an attach landing while this sheet
        // is open changes `planPath` and must reload the pane.
        .task(id: live?.planPath ?? "") { loadPlan() }
        // Keyed on the report path for the same reason: the scout's attach
        // lands while the sheet is open, and the REPORT section must fill.
        .task(id: live?.reportPath ?? "") { loadReport() }
        .task(id: live?.manualCheckPath ?? "") { await loadManualCheck() }
        .task(id: threadFetchKey) { await loadThread() }
        .task(id: live?.sessionId ?? "") { await loadRunRecord() }
        .task(id: workRecordFetchKey) { await loadWorkRecord() }
        // Keyed on the card, whether CHANGES is open, and the moments its
        // page can go stale (a merge landing, a verdict arriving): fetched
        // when the section opens and nowhere else.
        .task(id: changesFetchKey) { await loadChanges() }
        // Keyed on the card and its stage — never the snapshot's `revision`,
        // or every Save would refetch. One structured task, so a swap or a
        // column move cancels the request still in flight for the last card.
        .task(id: timelineFetchKey) { await loadTimeline() }
        // The card window is *reused*: `CardWindowController` follows the one
        // `BoardState.editing` slot and swaps this view's card rather than
        // opening a second window, so `@State` survives the swap. Left alone,
        // a half-typed message for card A stays in an open box on card B and
        // one click types it into B's terminal. Cleared here for the same
        // reason `threadFetchKey` exists.
        .onChange(of: live?.id ?? "") {
            messageOpen = false
            message = ""
            sendNote = ""
            pickedTab = nil
            // An armed Delete belongs to the card it was armed on; left up,
            // its bar (which names no card) would delete the next one.
            deleteArmed = false
            issueArmed = false
            issueNote = ""
            // Notes belong to the card they were written on.
            lineNotes = []
            lineNotesRefusal = ""
            changeLines = []
        }
        // A verb pressed on the dashboard asks its own question, never a
        // Delete armed here earlier.
        .onChange(of: state.dashboardAsks) {
            deleteArmed = false
        }
        // A card that moves to another column while its window is up starts
        // back at the rule for where it is now.
        .onChange(of: stage) {
            pickedTab = nil
        }
        // `message` is shared between the two acts that occupy this corner —
        // typing at the session working the card, and asking a helper — and
        // `messagesTerminal` can flip under the person's hand: the session
        // ends, or a question opens on its input line. Text typed for the
        // terminal must not survive that flip into the Ask field, where the
        // next press would start a helper session with it. Same reasoning as
        // the card swap above, one rung in.
        .onChange(of: messagesTerminal) {
            messageOpen = false
            message = ""
            sendNote = ""
        }
        .onAppear {
            // New card opens with no first responder. Holding right Command
            // then hits MacWhisper's noActiveTextFieldFound and types nowhere.
            let s = feed.dictation
            DictationFocus.logGate(
                whisper: s.macwhisperInstalled,
                trusted: s.accessibilityTrusted,
                label: s.shortcutLabel)
            guard isComposer else { return }
            summaryFocused = true
            DispatchQueue.main.async {
                summaryFocused = true
                DictationFocus.promote(reason: "new-card")
            }
        }
    }

    // MARK: - Header

    /// The card's own title in the header (prose title role), its column as
    /// a chip, the stage's one primary verb pinned on the trailing side as
    /// `.primary`, and the destructive and rare verbs behind `⋯` (UI audit B1).
    private var header: some View {
        HStack(alignment: .center, spacing: 8) {
            if isComposer {
                Text("New card")
                    .font(Theme.Text.title.prose(.semibold))
                    .foregroundStyle(Theme.text)
            } else if let live {
                // The card's name is the first line of the scroll and the
                // window's title; the header is the chips and the verbs, so
                // nothing here is ever squeezed into a column of letters.
                Text(columnLabel(live.column))
                    .font(Theme.Text.meta.prose(.semibold))
                    .foregroundStyle(Theme.phosphor)
                    .padding(.horizontal, 9)
                    .padding(.vertical, 3)
                    .background(Capsule().fill(Theme.raised))
                    .overlay(Capsule().strokeBorder(Theme.control, lineWidth: 1))
                    .fixedSize()
                if live.isScout {
                    Text("Scout")
                        .font(Theme.Text.meta.prose(.medium))
                        .foregroundStyle(Theme.muted)
                        .padding(.horizontal, 9)
                        .padding(.vertical, 3)
                        .overlay(Capsule().strokeBorder(Theme.hair, lineWidth: 1))
                        .fixedSize()
                        .accessibilityLabel("scout card")
                }
                if live.isAgentAuthored {
                    let name = live.authorName.isEmpty ? live.author : live.authorName
                    HStack(spacing: 6) {
                        AvatarView(character: Cast.character(forAuthor: live.author,
                                                             name: name),
                                   state: .sleep, size: 20)
                        Text("written by \(name)")
                            .font(Theme.Text.meta.prose())
                            .foregroundStyle(Theme.muted)
                            .lineLimit(1)
                            .truncationMode(.tail)
                    }
                }
                // Who added it, in words (`BoardFacets.addedLine`); nothing
                // from an older Mac that sends no source.
                if !BoardFacets.addedLine(live.source).isEmpty {
                    Text(BoardFacets.addedLine(live.source))
                        .font(Theme.Text.meta.prose())
                        .foregroundStyle(Theme.muted)
                        .lineLimit(1)
                        .truncationMode(.tail)
                }
            } else {
                Text("Card")
                    .font(Theme.Text.title.prose(.semibold))
                    .foregroundStyle(Theme.text)
            }
            Spacer(minLength: 8)
            if let live, !isComposer {
                CardSessionButtons(row: BoardCardActions(state: state, client: client)
                    .sessionRow(live)) { openSession(live, $0) }
                    .fixedSize()
                headerVerb(live)
                    .fixedSize()
                headerMore(live)
            }
        }
        .padding(.horizontal, 20)
        .padding(.vertical, 10)
    }

    /// The stage's one next action (`CardSections.nextAction`) as the
    /// window's `.primary` button. Send a message is the band's box, not a
    /// button, so it stays in the body; every other next action is drawn
    /// here and nowhere else on the screen.
    @ViewBuilder
    private func headerVerb(_ live: BoardCard) -> some View {
        if live.noWorkDue {
            // A refinement found nothing to plan: Delete is the window's one
            // outlined verb (`CardActionWeight`'s `deleteOffered`), and
            // `reach` offers no Refine or Start beside it. It arms; the pair
            // under the header confirms, and the daemon closes the planning
            // terminal with the card.
            Button("Delete") {
                state.disarm()
                deleteArmed = true
            }
            .buttonStyle(AlarmOutline(variant: .primary))
            .clickable()
        } else {
            nextActionVerb(live)
        }
        if doneLeads(live) {
            // The turn is over and the card is not closed: Done leads; the
            // message box stays below.
            doneButton(live, primary: true)
        }
        if donePinned(live) {
            doneButton(live)
        }
    }

    /// Done pressed on the dashboard is drawn beside the next action, not
    /// behind MORE.
    private func donePinned(_ live: BoardCard) -> Bool {
        state.donePinned == live.id && reach.canMarkDone && nextAction != .done
            && !doneLeads(live)
    }

    /// Done is the header's lead on a card still `.running` whose assistant
    /// has stopped (`being_worked` false, never merely absent) and that
    /// waits on no Answer.
    private func doneLeads(_ live: BoardCard) -> Bool {
        stage == .running && CardActionWeight.turnOver(beingWorked: live.beingWorked)
            && reach.canMarkDone
            && !reach.canAnswer
    }

    @ViewBuilder
    private func nextActionVerb(_ live: BoardCard) -> some View {
        switch nextAction {
        case .refine:
            refineButton(live, primary: true)
        case .start:
            startButton(live, ownTerminal: false, primary: true)
        case .markChecked:
            Button("Mark checked") { clearManual(live.id) }
                .buttonStyle(AlarmOutline(variant: .primary))
                .accessibilityHint("Clears the badge. The card does not move.")
                .clickable()
        case .done:
            doneButton(live, primary: true)
        case .review:
            Button("Reviewed") { review(live) }
                .buttonStyle(AlarmOutline(variant: .primary))
                .clickable()
        case .reviewMerge:
            // Arms; the pair under the header confirms (UI audit B2).
            Button(CardMerge.reviewMergeLabel(running: false, armed: false)) {
                state.armReviewMerge(live.id)
            }
            .buttonStyle(AlarmOutline(variant: .primary))
            .disabled(state.verbPressed[live.id] != nil)
            .clickable(state.verbPressed[live.id] == nil)
        case .merge:
            // Arms; the pair under the header confirms (UI audit B2).
            Button(CardMerge.mergeLabel(mergeState: live.mergeState, armed: false)) {
                state.armMerge(live.id)
            }
            .buttonStyle(AlarmOutline(variant: .primary))
            .disabled(state.verbPressed[live.id] != nil)
            .clickable(state.verbPressed[live.id] == nil)
        case .fix:
            Button(CardMerge.fixLabel(armed: false)) { state.armFix(live.id) }
                .buttonStyle(AlarmOutline(variant: .primary))
                .disabled(state.verbPressed[live.id] != nil)
                .clickable(state.verbPressed[live.id] == nil)
        case .reply, .answer, .none:
            EmptyView()
        }
    }

    /// `⋯`: the rare and destructive verbs, out of the way of the one
    /// primary. Delete arms; the inline pair under the header confirms.
    private func headerMore(_ live: BoardCard) -> some View {
        Menu {
            if reach.canStart && !board.ownTerminalEnabled {
                Button("Start in a new tab") { pressStart(live, ownTerminal: true) }
            }
            if canPromote(live) {
                Button("Promote to a build card") { promote(live) }
            }
            ForEach(columnMoves(live), id: \.title) { verb in
                Button(verb.title) { verb.act() }
            }
            Divider()
            Button("Delete card…", role: .destructive) {
                state.disarm()
                deleteArmed = true
            }
        } label: {
            Image(systemName: "ellipsis")
                .font(.system(size: 13, weight: .semibold))
                .frame(width: 28, height: 28)
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .clickable()
        .accessibilityHint("Start in a new tab, Promote, Back, Reopen, Leave batch, Delete")
        .accessibilityLabel("More card actions")
    }

    private struct MenuVerb {
        let title: String
        let act: () -> Void
    }

    /// The column moves the tile's own verb row carried — Back, Reopen,
    /// Leave batch — before a click went straight to this window (13 Dec
    /// 2026): the same presses, under the same conditions, so none is lost.
    private func columnMoves(_ live: BoardCard) -> [MenuVerb] {
        var out: [MenuVerb] = []
        let backlog = { [state, client] in
            state.disarm()
            PanelUsage.shared.cardVerb(.moveBacklog, via: .menu, column: live.column, source: live.source)
            state.moveCard(live, to: .backlog, client: client)
        }
        if live.column == BoardColumn.inProgress.rawValue {
            out.append(MenuVerb(title: "Back to Backlog", act: backlog))
        }
        if live.column == BoardColumn.done.rawValue {
            // Asks what should change before it moves anything.
            out.append(MenuVerb(title: "Reopen") { [state] in
                state.askReopen(live)
            })
        }
        if live.holdsBatchMark {
            out.append(MenuVerb(title: "Leave batch") { leaveBatch(live) })
        }
        return out
    }

    /// The tile's Leave batch: `board_reset` clears the batch mark, the one
    /// way a card left mid-batch gets a Start of its own.
    private func leaveBatch(_ live: BoardCard) {
        PanelUsage.shared.cardVerb(.leaveBatch, via: .menu, column: live.column, source: live.source)
        state.disarm()
        Task { @MainActor in
            let result = await client.boardReset(live.id)
            state.refusals[live.id] = result.ok ? "" : result.detail
            await client.refresh()
        }
    }

    /// The seven readiness checks of a goal card waiting to start, right
    /// under the header where START is: the daemon's line, then each check
    /// as a mark, its label, its state in words, its detail and its fix. A
    /// warning that never gates; not a `CardSections` section.
    private func readinessBlock(_ readiness: ProjectReadiness) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(readiness.line)
                .font(Theme.Text.meta.prose(.semibold))
                .foregroundStyle(readiness.warn ? Theme.amber : Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
            ForEach(readiness.items) { item in
                VStack(alignment: .leading, spacing: 1) {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text(item.passes ? "✓" : "✗")
                            .foregroundStyle(item.passes ? Theme.phosphor : Theme.amber)
                        Text("\(item.label) · \(item.stateWord)")
                            .foregroundStyle(Theme.text)
                    }
                    if !item.detail.isEmpty {
                        Text(item.detail)
                            .foregroundStyle(Theme.muted)
                            .padding(.leading, 18)
                    }
                    if !item.passes, !item.fix.isEmpty {
                        Text(item.fix)
                            .foregroundStyle(Theme.muted)
                            .padding(.leading, 18)
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityElement(children: .combine)
            }
            // The hard rules' line and the press that opens the list, the
            // same count the Settings row and the tile show.
            if let rules = readiness.rules, rules.hasLine {
                hardRulesLine(rules) {
                    requestHardRules(root: readiness.root, via: "card_window")
                }
            }
        }
        .font(Theme.Text.meta.prose())
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 20)
        .padding(.vertical, 6)
    }

    /// The daemon's hard-rules line with **See the rules** beside it: amber
    /// when a checkable rule is only asked for (the words say so, so colour is
    /// never alone). A warning, never a gate.
    private func hardRulesLine(_ rules: HardRulesSummary,
                               open: @escaping () -> Void) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(rules.line)
                .foregroundStyle(rules.proseOnly > 0 ? Theme.amber : Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
            Button("See the rules") { open() }
                .buttonStyle(.plain)
                .foregroundStyle(Theme.phosphor)
                .clickable()
        }
        .font(Theme.Text.micro.prose())
    }

    /// The window's banners, under the header: an armed irreversible verb's
    /// inline `[Cancel] [Verb]` pair, then the last refusal in amber.
    @ViewBuilder
    private var headerBanners: some View {
        if let ask = pendingConfirm {
            HStack(spacing: 10) {
                Text(ask.question)
                    .font(Theme.Text.body.prose(.medium))
                    .foregroundStyle(Theme.attention)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer()
                Button("Cancel") {
                    deleteArmed = false
                    state.disarm()
                }
                .buttonStyle(AlarmOutline(variant: .quiet))
                .keyboardShortcut(.cancelAction)
                .clickable()
                Button(ask.verb) {
                    deleteArmed = false
                    state.disarm()
                    ask.act()
                }
                .buttonStyle(AlarmOutline(variant: ask.danger ? .danger : .primary))
                .clickable()
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 8)
            .background(Theme.attention.opacity(0.10))
        }
        if let prep = live?.worktreePrepare, !prep.line.isEmpty,
           !prep.failed || refusalNote != nil {
            // Which preparation step the card is on, or where it stopped —
            // the daemon's own line, verbatim, dim, above the reason; a
            // running setup step adds its running time (`PrepareClock`).
            PrepareStepLine(prep: prep, client: client,
                            font: Theme.Text.meta.prose())
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 20)
                .padding(.vertical, 4)
        }
        if let note = refusalNote {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Image(systemName: "exclamationmark.triangle.fill")
                    .foregroundStyle(Theme.attention)
                    .accessibilityHidden(true)
                Text(note)
                    .font(Theme.Text.meta.prose())
                    .foregroundStyle(Theme.attention)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
                Spacer(minLength: 0)
                if let live, state.retryOffers[live.id] != nil {
                    // A refusal that says "this changed" or "busy right now":
                    // Start's Retry arms Start's own confirmation.
                    Button("Retry") { state.retry(live, client: client) }
                        .buttonStyle(.link)
                        .clickable()
                        .reportsKeyboardFocus()
                }
                if let live, let prep = live.worktreePrepare, prep.failed,
                   prep.retry {
                    // Retry is Start: the same verb and the same gates; the
                    // daemon resumes at the step that failed.
                    Button("Retry") {
                        PanelUsage.shared.cardVerb(.start, via: .cardWindow, column: live.column, source: live.source)
                        state.startCard(live, client: client,
                                        ownTerminal: prep.ownTerminal)
                    }
                    .buttonStyle(.link)
                    .clickable()
                    .reportsKeyboardFocus()
                }
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 8)
            .background(Theme.attention.opacity(0.12))
        }
        if let live {
            anotherPass(live)
        }
    }

    /// The question a Reopen asks, or the words already waiting for the next
    /// Start with their Edit and Remove.
    @ViewBuilder
    private func anotherPass(_ live: BoardCard) -> some View {
        if state.reopenAsk == live.id {
            ChangeRequestBox(card: live, state: state, client: client,
                             dictation: feed.dictation.available)
                .id(live.id)
        } else if !live.changeRequest.isEmpty,
                  live.column != BoardColumn.done.rawValue {
            VStack(alignment: .leading, spacing: 4) {
                Text(AnotherPass.waitingHeading)
                    .font(Theme.Text.meta.prose(.semibold))
                    .foregroundStyle(Theme.muted)
                WaitingWords(words: live.changeRequest)
                HStack(spacing: 12) {
                    Button("Edit") { state.askReopen(live) }
                        .buttonStyle(.link)
                        .clickable()
                        .reportsKeyboardFocus()
                    Button("Remove") {
                        state.reopenDrafts[live.id] = nil
                        state.sendChangeRequest(live, text: "", client: client)
                    }
                    .buttonStyle(.link)
                    .clickable()
                    .reportsKeyboardFocus()
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 20)
            .padding(.vertical, 8)
        }
    }

    /// The last refusal this card (or the composer) drew, else the card's
    /// dispatch error — the daemon's words, verbatim.
    private var refusalNote: String? {
        if isComposer,
           let note = state.refusals[BoardState.newCard], !note.isEmpty {
            return note
        } else if let live, let note = state.refusals[live.id], !note.isEmpty {
            return note
        } else if let live, !live.dispatchError.isEmpty {
            return live.dispatchError
        }
        return nil
    }

    private struct ConfirmAsk {
        let question: String
        let verb: String
        let danger: Bool
        let act: () -> Void
    }

    /// The one armed irreversible verb this window confirms (UI audit B2):
    /// Delete, Done that clears a session, Start unplanned, Merge, Fix,
    /// Review & merge. The arm slots are `BoardState`'s, shared with the tile,
    /// except Delete's, which is this window's own (`dangerZone`'s reason).
    private var pendingConfirm: ConfirmAsk? {
        guard let live, !isComposer else { return nil }
        if deleteArmed {
            return ConfirmAsk(question: "Delete card? The card and instructions go; "
                                + "outcome evidence and measurements remain in history.",
                              verb: "Delete", danger: true) { deleteCard() }
        }
        if state.doneArmed == live.id {
            return ConfirmAsk(question: "Done, and clear its session?",
                              verb: "Done & clear", danger: true) {
                PanelUsage.shared.cardVerb(.done, via: .cardWindow, column: live.column, source: live.source,
                                           working: live.beingWorked)
                state.moveCard(live, to: .done, client: client)
            }
        }
        if state.armed == live.id || state.armedHere == live.id {
            let here = state.armedHere == live.id
            return ConfirmAsk(question: here ? "Start in a new tab without a plan?"
                                             : "Start without a plan?",
                              verb: "Start unplanned", danger: false) {
                PanelUsage.shared.cardVerb(.startUnplanned, via: .cardWindow, column: live.column, source: live.source)
                state.startCard(live, client: client, skipPlanGate: true,
                                ownTerminal: here)
            }
        }
        if state.mergeArmed == live.id {
            return ConfirmAsk(question: CardMerge.mergeLabel(mergeState: "", armed: true),
                              verb: "Merge", danger: false) { merge(live) }
        }
        if state.fixArmed == live.id {
            return ConfirmAsk(question: CardMerge.fixLabel(armed: true),
                              verb: "Fix", danger: false) { fixMerge(live) }
        }
        if state.reviewMergeArmed == live.id {
            return ConfirmAsk(question: CardMerge.reviewMergeLabel(running: false, armed: true),
                              verb: "Review & merge", danger: false) { reviewAndMerge(live) }
        }
        return nil
    }

    /// The properties sidebar (UI audit B1), at `CardWindowMetrics.sidebarFrom`
    /// and wider: what the card is, at a glance, read off the snapshot.
    private func propertiesSidebar(_ live: BoardCard) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                Text("Properties")
                    .font(Theme.Text.meta.prose(.semibold))
                    .foregroundStyle(Theme.muted)
                property("Column", columnLabel(live.column))
                property("Assistant", live.tool.isEmpty ? "None chosen" : live.tool)
                property("Model", live.model.isEmpty ? "Default" : live.model)
                property("Priority", live.priority.isEmpty ? "None" : live.priority)
                property("Area", live.area.isEmpty ? "None" : live.area)
                property("Waits on", live.dependencies.isEmpty ? "Nothing"
                         : live.dependencies.map { $0.title.isEmpty ? $0.id : $0.title }
                            .joined(separator: ", "))
                property("Cost and time", RunFigures.line(live.runFigures) ?? "Not run yet")
            }
            .padding(16)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .glassInsetPane(fallback: Theme.card)
    }

    private func property(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            GlassReader { on in
                Text(label)
                    .font(Theme.Text.micro.prose(.medium))
                    .foregroundStyle(on ? Theme.muted : Theme.subtle)
            }
            Text(value)
                .font(Theme.Text.meta.prose())
                .foregroundStyle(Theme.text)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
        }
    }

    private func columnLabel(_ raw: String) -> String {
        (BoardColumn(rawValue: raw) ?? .backlog).title
    }

    // MARK: - Which sections lead, and which fold

    /// Where this card is in its life, read off the snapshot's copy. The
    /// composer never asks; a card with no live copy yet reads as Backlog.
    private var stage: CardSections.Stage {
        guard let live else { return .backlog }
        return CardSections.stage(column: live.column,
                                  linkState: live.linkState,
                                  manualCheckDue: live.manualCheckDue,
                                  // A session that went quiet mid-turn is
                                  // still being worked, not ended.
                                  runActive: live.runActive || live.beingWorked == true)
    }

    /// The paths the prompt and summary point at, as `documents` resolves
    /// them — computed once here so the fold row's count and the section's
    /// presence read the same list.
    private var documentPaths: [String] {
        BoardDocuments.references(in: editor.draft.prompt + "\n" + editor.draft.summary
                                    + "\n" + (live?.reportPath ?? ""),
                                  root: editor.draft.root)
    }

    /// What a closed row may say, all of it already on the card or already
    /// fetched by this view for the section behind the row.
    private var foldFacts: CardSections.Facts {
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
        f.messages = max(thread.count, live.threadCount)
        f.attachments = live.attachments.count
        f.documents = documentPaths.count
        f.manualNote = live.needsManualCheck
        f.crewStages = live.workflow.count
        f.dependencies = live.dependencies.count
        if let report = timeline, live.createdAt > 0 {
            f.age = CardTimeline.elapsed(report.generatedAt - live.createdAt)
        }
        f.hidden = CardSections.hidden(for: stage).filter { hasContent($0) }.count
        return f
    }

    /// Whether a section has anything to draw on this card — each existing
    /// section var's own presence gate, restated here so a fold row is never
    /// a chevron that opens nothing. The Mac's instructions and crew live
    /// inside `fields`, so those two sections have no body of their own.
    private func hasContent(_ s: CardSections.Section) -> Bool {
        guard let live else { return false }
        switch s {
        case .status: return true
        case .manualCheck: return live.needsManualCheck
        // Draws nothing on a card with no question parked on it.
        case .decision: return !live.decisionQuestion.isEmpty
        case .closeSignature: return live.isAgentClosed
        case .objective: return true
        // The header carries every next action but the message box.
        case .verbs: return nextAction == .reply
        case .otherVerbs:
            return canRefine(live) || (reach.canStart && nextAction != .start)
                || (reach.canMarkDone && nextAction != .done && !doneLeads(live))
                || mergeControls(live)
        case .collaboration: return feed.hasCollaboration
        case .more: return CardSections.hidden(for: stage).contains { hasContent($0) }
        case .plan: return !live.planPath.isEmpty
        case .report: return live.isScout
        case .workRecord: return live.workRecord != nil
        case .changes: return showsChanges(live)
        case .run: return !live.sessionId.isEmpty
        case .editor: return true
        // Instructions read on the Plan tab; editing them is the Edit tab's
        // form. The crew lives inside that form.
        case .instructions: return !editor.draft.prompt.isEmpty
        case .crew: return false
        case .session:
            return !live.sessionId.isEmpty
                || (live.refineState == "live" && !live.refineSessionId.isEmpty)
                || (live.isAgentAuthored && agent(for: live.author) != nil)
        case .thread: return true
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
        // Delete is in the header's ⋯ menu and confirmed under the header.
        case .danger: return false
        }
    }

    // MARK: - Tabs

    /// The tabs with something to show on this card, from each section's
    /// own presence gate — a tab is never a press that opens nothing.
    private var availableTabs: Set<CardSections.Tab> {
        // Summary always has the card's name.
        Set(CardSections.Tab.allCases.filter { tab in
            tab == .summary
                || CardSections.sections(in: tab, stage: stage).contains { hasContent($0) }
        })
    }

    /// The tab on screen: the pick while it has content, else the stage's
    /// first tab that does.
    private var shownTab: CardSections.Tab? {
        CardSections.shownTab(picked: pickedTab, stage: stage, available: availableTabs)
    }

    /// Sections whose body already draws its own heading, so the tab does
    /// not draw a second one over it.
    private static let selfTitled: Set<CardSections.Section> = [
        .crew, .run, .changes, .workRecord, .queue, .dependencies, .manualCheck,
        .decision,
    ]

    /// Where the card stands and its one next action, in a raised panel at
    /// the top of Summary, under the card's name.
    @ViewBuilder
    private var statusPanel: some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(CardSections.summaryHead, id: \.self) { s in
                if hasContent(s) {
                    section(s)
                }
            }
            if let live, let issue = live.issue {
                issueBlock(live, issue)
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(Theme.card))
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Theme.hair, lineWidth: 1))
    }

    /// Where an agent-filed bug report stands on GitHub: the daemon's own
    /// sentence verbatim, a link once it is open, and **Open as GitHub issue**
    /// (armed, then confirmed) while it still waits or failed. Absent for a
    /// card with no report; nothing here is derived from the card's state.
    @ViewBuilder
    private func issueBlock(_ live: BoardCard, _ issue: CardIssue) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            if !issue.line.isEmpty {
                Text(issue.line)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let url = issue.link {
                Link(issue.number > 0 ? "GitHub issue #\(issue.number)" : "GitHub issue",
                     destination: url)
                    .font(Theme.mono(11))
                    .clickable()
            }
            if issue.canOpen {
                if issueArmed {
                    Text("Publish this report on GitHub?")
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.attention)
                    HStack(spacing: 10) {
                        Button("Publish") {
                            issueArmed = false
                            Task { @MainActor in
                                let result = await client.openIssue(cardId: live.id)
                                issueNote = result.ok ? "" : result.detail
                                await client.refresh()
                            }
                        }
                        .buttonStyle(.plain)
                        .foregroundStyle(Theme.attention)
                        .clickable()
                        Button("Cancel") { issueArmed = false }
                            .buttonStyle(.plain)
                            .foregroundStyle(Theme.faint)
                            .clickable()
                    }
                    .font(Theme.mono(11))
                } else {
                    Button("Open as GitHub issue") { issueArmed = true }
                        .buttonStyle(.plain)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.phosphor)
                        .clickable()
                }
            }
            if !issueNote.isEmpty {
                Text(issueNote)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// The tab bar, fixed over the scroll under the header.
    private var tabBar: some View {
        let tabs = CardSections.tabs(for: stage).filter { availableTabs.contains($0) }
        let current = shownTab
        return ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 2) {
                ForEach(tabs, id: \.self) { tab in
                    CardTabButton(label: CardSections.tabText(tab, facts: foldFacts),
                                  selected: tab == current) {
                        pickedTab = tab
                    }
                }
            }
            .padding(.horizontal, 14)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.bg)
        .overlay(alignment: .bottom) {
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
    }

    /// The tab's sections, in the stage's order, each under its heading
    /// where its body draws none and the tab holds more than one.
    @ViewBuilder
    private var tabBody: some View {
        if let tab = shownTab {
            let list = CardSections.sections(in: tab, stage: stage).filter { hasContent($0) }
            VStack(alignment: .leading, spacing: 22) {
                if tab == .summary {
                    VStack(alignment: .leading, spacing: 14) {
                        identityLine
                        statusPanel
                    }
                }
                ForEach(list, id: \.self) { s in
                    VStack(alignment: .leading, spacing: 8) {
                        if list.count > 1 || tab == .summary, !Self.selfTitled.contains(s) {
                            CardSectionTitle(CardSections.rowText(s, facts: foldFacts))
                        }
                        section(s)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            .padding(20)
            .frame(maxWidth: .infinity, alignment: .leading)
            .id(tab)
        }
    }

    /// One section's body. Every var keeps its own `if` gate, so a body that
    /// finds nothing to draw still draws nothing.
    @ViewBuilder
    private func section(_ s: CardSections.Section) -> some View {
        switch s {
        case .status: statusSection
        case .manualCheck: manualCheckSection
        case .decision: decisionSection
        case .closeSignature: closeSignature
        case .objective:
            if let live {
                OutcomeEditor(client: client, state: state, card: live)
                    .id(live.id)
            }
        case .verbs: verbsSection
        case .otherVerbs: otherVerbsSection
        case .plan: planSection
        case .report: reportSection
        case .workRecord: workRecordSection
        case .changes: changesSection
        case .run: runSection
        case .editor: fields
        case .instructions:
            // The draft's copy: the full instructions once the card's own
            // read lands (the snapshot's is clipped), and any unsaved edit.
            if let live {
                Text(editor.draft.prompt + (editor.draft.promptTruncated ? "…" : ""))
                    .font(Theme.prose(13))
                    .foregroundStyle(Theme.text)
                    .lineSpacing(3)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(12)
                    .background(RoundedRectangle(cornerRadius: 8).fill(Theme.card))
                PageCopyRow(text: editor.draft.prompt, root: live.root,
                            place: .instructions, client: client)
            }
        case .crew: EmptyView()
        case .session: sessionSection
        case .thread: threadSection
        case .queue: queueSection
        case .dependencies: dependenciesSection
        case .timeline: timelineSection
        case .decisions: decisionsSection
        case .documents: documents
        case .attachments: existingAttachments
        case .danger: dangerZone
        case .collaboration:
            if let saved = live {
                CollaborationView(client: client, focus: .card(saved.id),
                    initiallyExpanded: true,
                    onSession: { provider, sid, helper in
                        NotificationCenter.default.post(name: .panelShowSession,
                            object: sid, userInfo: ["helper": helper, "provider": provider])
                        state.closeEditor()
                    },
                    onCard: showCollaborationCard)
            }
        case .more: EmptyView()
        }
    }

    // MARK: - Timeline

    /// Reopen is offered on a card still waiting to be built: Prep or
    /// Backlog, and not queued. The daemon re-checks at the write.
    private var canReopen: Bool {
        guard let live else { return false }
        return (live.column == "prep" || live.column == "backlog") && !live.isQueued
    }

    private func reopenDecision(_ row: CardDecision) {
        guard let live else { return }
        let id = live.id
        Task { @MainActor in
            let result = await client.boardDecisionReopen(cardId: id, decisionId: row.id)
            // The daemon's words, inline, as the manual-check press does.
            if !result.ok { state.refusals[id] = result.detail }
            await client.refresh()
            await loadTimeline()
        }
    }

    /// The decisions read for the card on screen, `[]` for any other card.
    private var decisionRows: [CardDecision] {
        guard let live, let read = decisionsRead, read.cardId == live.id else { return [] }
        return read.rows
    }

    /// What was asked when the plan was written and what was chosen: one
    /// block per record, drawn verbatim from the daemon's copy. A record of
    /// choices, so no checkbox and no verb.
    @ViewBuilder
    private var decisionsSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(decisionRows) { row in
                VStack(alignment: .leading, spacing: 2) {
                    Text(row.question)
                        .font(Theme.mono(11, weight: .medium))
                        .foregroundStyle(Theme.phosphor)
                        .fixedSize(horizontal: false, vertical: true)
                    (Text("Chose ").foregroundColor(Theme.dim)
                        + Text(row.chosen.isEmpty ? "—" : row.chosen)
                            .fontWeight(.semibold).foregroundColor(Theme.phosphor)
                        + Text(row.others.isEmpty ? "" : "  ·  not " + row.others.joined(separator: ", "))
                            .foregroundColor(Theme.dim))
                        .font(Theme.mono(11))
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(spacing: 8) {
                        Text(row.byLine + (row.reopened ? " · Reopened" : ""))
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.dim)
                        // A dim word, never the card's one outlined verb.
                        if canReopen, !row.reopened {
                            Button("Reopen") { reopenDecision(row) }
                                .buttonStyle(.plain)
                                .clickable()
                                .font(Theme.mono(10))
                                .foregroundStyle(Theme.muted)
                                .accessibilityHint("Sends the card back to Prep to ask this question again")
                        }
                    }
                    if !row.why.isEmpty {
                        Text(row.why)
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .accessibilityElement(children: .combine)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .textSelection(.enabled)
    }

    /// The moments in the card's life, in the daemon's order, three columns:
    /// when / what (and its note) / the time since the previous row. Words
    /// only — a moment the daemon never saw reads "not observed" in the
    /// time column and the gap after it says so too. Beneath a hairline,
    /// one line saying where the card is now, formatted once against the
    /// report's own clock so nothing here ticks.
    @ViewBuilder
    private var timelineSection: some View {
        if let report = timeline {
            VStack(alignment: .leading, spacing: 6) {
                if !report.available {
                    Text(report.reason.isEmpty ? "the timeline could not be read"
                                               : report.reason)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.amber)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    let rows = CardTimeline.rows(report)
                    if rows.isEmpty {
                        Text("nothing recorded yet")
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.dim)
                    }
                    Grid(alignment: .leading, horizontalSpacing: 12, verticalSpacing: 3) {
                        ForEach(rows) { row in
                            GridRow {
                                Text(row.when)
                                    .font(Theme.mono(11))
                                    .foregroundStyle(row.when == CardTimeline.notObserved
                                                     ? Theme.dim : Theme.phosphor)
                                    .gridColumnAlignment(.leading)
                                VStack(alignment: .leading, spacing: 1) {
                                    Text(row.label)
                                        .font(Theme.mono(11, weight: row.durable ? .medium : .regular))
                                        .foregroundStyle(Theme.phosphor)
                                    if !row.note.isEmpty {
                                        Text(row.note)
                                            .font(Theme.mono(10))
                                            .foregroundStyle(Theme.dim)
                                    }
                                }
                                .fixedSize(horizontal: false, vertical: true)
                                Text(row.gap ?? "")
                                    .font(Theme.mono(11))
                                    .foregroundStyle(Theme.dim)
                                    .gridColumnAlignment(.trailing)
                            }
                            .accessibilityElement(children: .ignore)
                            .accessibilityLabel(timelineSpoken(row))
                        }
                    }
                    if report.truncated {
                        Text("older moments not listed")
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.dim)
                    }
                    if !report.recentOnlyNote.isEmpty {
                        Text(report.recentOnlyNote)
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if let line = CardTimeline.openLine(report, now: report.generatedAt) {
                        Rectangle().fill(Theme.hair).frame(height: 1)
                            .padding(.vertical, 2)
                        Text(line)
                            .font(Theme.mono(11, weight: .medium))
                            .foregroundStyle(Theme.phosphor)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func timelineSpoken(_ row: CardTimeline.Row) -> String {
        var parts = [row.label]
        if !row.note.isEmpty { parts.append(row.note) }
        parts.append(row.when)
        if let gap = row.gap, !gap.isEmpty { parts.append("after " + gap) }
        return parts.joined(separator: ", ")
    }

    private func loadTimeline() async {
        guard !isComposer, let live else {
            timeline = nil; evidence = nil; decisionsRead = nil; return
        }
        let id = live.id
        // Held answer first (`CardFetchHold`); a failed read keeps it.
        timeline = client.cardHold.timeline.value(for: id)
        guard let report = await client.boardCardReport(id) else { return }
        if !Task.isCancelled {
            evidence = report.evidence
            decisionsRead = report.decisions.map { (cardId: id, rows: $0) }
        }
        guard let fresh = report.timeline else { return }
        client.cardHold.timeline.store(fresh, for: id)
        if !Task.isCancelled { timeline = fresh }
    }

    /// The card's own name and sentence, above every section on a saved
    /// card: with the editor folded, nothing else says which card this is.
    @ViewBuilder
    private var identityLine: some View {
        if let live {
            VStack(alignment: .leading, spacing: 4) {
                Text(live.title.isEmpty ? "untitled" : live.title)
                    .font(Theme.prose(20, weight: .semibold))
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
                if !live.summary.isEmpty {
                    Text(live.summary)
                        .font(Theme.prose(14))
                        .foregroundStyle(Theme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                }
                // When it was added, so an old card reads as old.
                if !BoardFacets.addedWhen(live.createdAt).isEmpty {
                    Text(BoardFacets.addedWhen(live.createdAt))
                        .font(Theme.Text.meta.prose())
                        .foregroundStyle(Theme.muted)
                        .textSelection(.enabled)
                }
                // The assistant row is part of the lead on a saved card,
                // and it is the *tile's* row: it reads the live card and
                // writes at once through `setTool` (`boardUpdate`), never
                // the footer's Save — START and Refine below act on
                // `live.tool`, and a draft-only pick left a card with no
                // assistant showing the switcher and no START until Save.
                // Same opening line as the composer's block in `fields`
                // (search `field("Assistant"` there): two pins read the
                // two blocks by that line. Change both together.
                if canRetool(live) || !live.tool.isEmpty {
                    field("Assistant", "Who takes it when it starts.") {
                        if canRetool(live) {
                            let offered = ProviderChoice.offered(
                                tools: board.tools, localModels: board.localModels,
                                model: live.model)
                            let shown = ProviderChoice.shown(tool: live.tool,
                                                             model: live.model)
                            if ProviderChoice.wordChipOnly(tools: offered,
                                                           selected: shown) {
                                toolRecordChip(live)
                            } else {
                                ProviderSwitch(tools: offered, installed: board.installed,
                                               selected: shown,
                                               interactive: true,
                                               showsNobody: true,
                                               pick: { pickAssistant(live, $0) })
                            }
                        } else if let mark = ProviderSwitch.recordMark(selected: live.tool) {
                            // A record of what ran, not a setting — the
                            // tile's inert mark.
                            ProviderSwitch(tools: [mark],
                                           selected: mark,
                                           interactive: false,
                                           showsNobody: false)
                        } else {
                            toolRecordChip(live)
                        }
                    }
                    .padding(.top, 4)
                    // Local chosen: which model Ollama runs, written at
                    // once like the row above it.
                    if canRetool(live),
                       ProviderChoice.shown(tool: live.tool, model: live.model)
                        == ProviderChoice.local {
                        localModelField(selection: Binding(
                            get: { live.model },
                            set: { setTool(live, "claude", model: $0) }))
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    /// `BoardCardView.canRetool`: the assistant is still the person's to
    /// choose until a session is bound or being bound.
    private func canRetool(_ live: BoardCard) -> Bool {
        live.sessionId.isEmpty && !live.isDispatching
    }

    /// The inert word for the assistant where the marks cannot show the
    /// truth — nothing on offer, or a name no longer offered — and for a
    /// bound card whose assistant has no mark.
    private func toolRecordChip(_ live: BoardCard) -> some View {
        Text(live.tool.isEmpty ? ProviderChoice.nobody : live.tool)
            .font(Theme.mono(10))
            .foregroundStyle(Theme.faint)
            .padding(.horizontal, 4)
            .padding(.vertical, 2)
            .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
            .accessibilityLabel(ProviderChoice.groupLabel)
            .accessibilityValue(ProviderChoice.value(
                selected: live.tool,
                name: ProviderMark.displayName))
    }

    /// The tile's `setTool`, on the live card: `tool` alone — the store
    /// clears a now-wrong model itself — **guarded at the draft's own
    /// revision**, through the one client seam that parses the reply's
    /// `revision` (`outcomeWrite`; `post()` does not). Then the footer's
    /// draft is brought up to date from **the reply**, because Save sends
    /// `draft.tool` at `draft.revision` and this write moved both; without
    /// that a Save after a pick is refused as somebody else's change.
    ///
    /// Never the snapshot's `now.revision`: that is the card's *latest*
    /// number, whatever the phone wrote since the window opened, and
    /// adopting it would carry the open-time title past the daemon's
    /// `CARD_CHANGED_REFUSAL` on the next Save. A pick judged against a
    /// moved card is refused the same way a Save is — `cardChangedAt`
    /// arms **Save anyway**, the draft is left alone — and only a landed
    /// pick clears that arm.
    /// A press on the row, turned into the card's (tool, model) pair by
    /// `ProviderChoice.write`: Local is Claude on a local model.
    private func pickAssistant(_ live: BoardCard, _ picked: String) {
        guard let write = ProviderChoice.write(picked: picked, tool: live.tool,
                                               model: live.model,
                                               localModels: board.localModels)
        else { return }
        setTool(live, write.tool, model: write.model)
    }

    private func setTool(_ live: BoardCard, _ tool: String, model: String = "") {
        let retooled = tool != live.tool
        if !retooled && model == live.model { return }
        // `tool` alone for an ordinary pick — the store clears the model on
        // a retool. A local choice, or Claude from Local, names the model.
        if ProviderChoice.isLocalModel(model) {
            PanelAnalytics.track("local_model_chosen",
                                 ["surface": "card", "backend": "ollama"])
        }
        var sent: [String: String] = [:]
        if retooled { sent["tool"] = tool }
        if !retooled || !model.isEmpty { sent["model"] = model }
        state.disarm()
        Task { @MainActor in
            var result = await client.outcomeWrite(
                action: "board_update", cardId: live.id,
                fields: sent.merging(
                    ["expected_revision": String(editor.draft.revision)]) { a, _ in a })
            // A different field changed on the Mac: merge and resend once.
            if let second = await state.mergedResend(
                cardId: live.id, sent: sent, first: result, client: client) {
                result = second
            }
            await client.refresh()
            // The refusal lands only while this window still shows the
            // card: a Save that closed the editor mid-flight has nothing
            // left to answer it with.
            guard state.editing == live.id else { return }
            state.refusals[live.id] = result.ok ? "" : result.detail
            if result.isCardChangedRefusal {
                cardChangedAt = result.currentRevision
                return
            }
            guard result.ok else { return }
            editor.draft.tool = tool
            editor.draft.model = model
            editor.draft.effort = ""
            if !editor.seeded.isEmpty {
                editor.seeded["tool"] = tool
                editor.seeded["model"] = model
                editor.seeded["effort"] = ""
            }
            if let revision = result.cardRevision {
                editor.draft.revision = revision
            }
            cardChangedAt = nil
        }
    }

    /// One line about where the card stands, always present: the rule's
    /// sentence for the stage — the shared check line on a card waiting on
    /// one — then the session's own state while it runs. The dispatch
    /// refusal stays in the footer, where it already is.
    @ViewBuilder
    private var statusSection: some View {
        if let live {
            Text(stage == .manualCheck ? CardSections.statusLine
                                       : CardSections.stateWords(
                                            for: stage, linked: !live.linkState.isEmpty,
                                            working: live.beingWorked != false))
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(stage == .manualCheck ? Theme.amber : Theme.phosphor)
                .fixedSize(horizontal: false, vertical: true)
            if live.noWorkDue {
                // The planner's own reason, under the state; Delete leads.
                Text("Nothing to do — \(live.noWorkNote)")
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // The daemon's words about the card's folder, and about the goal
            // it belongs to. The tile says one state, so these are read here.
            if !live.worktreeNote.isEmpty {
                Text(live.worktreeNote)
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !live.goalLine.isEmpty {
                Text(live.goalLine)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(Theme.accent)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !live.goalMark.isEmpty {
                Text(live.goalMark)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(live.goalMarkTone == "warn" ? Theme.amber
                                     : live.goalMarkTone == "quiet" ? Theme.muted
                                     : Theme.accent)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // In Done but not done: the root cause, first thing under the
            // state, so the journey's NOT DONE stop is never the only word.
            notDoneCallout(live)
            if stage == .running, let (row, bucket) = agent(for: live.sessionId) {
                HStack(spacing: 5) {
                    StateMarkView(mark: AgentStateMark(bucket: bucket), size: 12)
                    Text((row.nickname.isEmpty
                          ? String(row.sessionId.prefix(8)) : row.nickname)
                         + " — " + bucketLabel(row, bucket))
                        .font(.system(size: 12))
                        .foregroundStyle(AgentStateMark(bucket: bucket)
                            .map(StateMarkView.colour) ?? Theme.muted)
                }
            }
            // The tile's refining line, from the one rule on the model: the card
            // stays in Prep for the whole refinement and "Not planned yet" above
            // says nothing about it. Snapshot only — the window has no
            // optimistic press to draw. The caret is the tile's; `.id` pins the
            // wait to the card (`test_agent_chatter.py`).
            if !live.refiningLine.isEmpty {
                HStack(spacing: 5) {
                    AgentChatterView(.caret, wait: .refining, seed: live.id,
                                     spoken: "Refining this card")
                        .id(live.id)
                    Text(live.refiningLine)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            // Which card of a refinement batch this is — the tile's own
            // `batchPlanningLine`, gated on refining in Prep by the rule itself.
            // Never beside `batchLine`: the daemon's `batch` mark is absent on a
            // refining card. The unplanned note is `dispatchError`, drawn once in
            // the footer, where it already is.
            if !live.batchPlanningLine.isEmpty {
                Text(live.batchPlanningLine)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(live.batchPlanningLine)
            }
            // What the last MERGE press came to and the review's verdict —
            // the daemon's words, verbatim, as the card face draws them.
            // Where the work lives: its branch, or on main (kept or gone).
            if live.column == BoardColumn.done.rawValue, let line = CardMerge.branchLine(
                branch: CardMerge.workBranch(live.worktreeBranch, kind: live.kind), mergeState: live.mergeState) {
                Text(line)
                    .font(.system(size: 12, design: .monospaced))
                    .foregroundStyle(live.mergeState == "merged" ? Theme.phosphor : Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
            if live.mergeFixRunning {
                Text("Fixing… — the card's assistant is settling the merge")
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.phosphor)
            }
            if !live.mergeLine.isEmpty {
                Text(live.mergeLine)
                    .font(.system(size: 12))
                    .foregroundStyle(CardMerge.stopStates
                        .contains(live.mergeState) ? Theme.amber : Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if live.reviewMergePlace > 0 {
                // Waiting its turn for Review & merge: the same unarmed,
                // clear-never-set verb as a Backlog card's queue.
                Button("Take out of the line") { unqueue(live.id) }
                    .controlSize(.small)
                    .clickable()
            }
            if let verdict = CardMerge.verdictLine(
                verdict: live.reviewVerdict, running: live.reviewRunning,
                current: changes?.review.current ?? true) {
                Text(verdict)
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // The journey and each other run's own rail (Prep, Review &
            // merge, Deploy), the opened tile's drawing, timed off the
            // timeline this window already read; its open line is drawn
            // in the TIMELINE section, so the rail reads nothing itself.
            if live.isGoal {
                // A goal card draws its mission map instead: the route,
                // what runs now, what was done and what is ahead.
                GoalMissionBand(client: client, card: live)
            } else {
                CardJourneyRail(client: client, card: live, held: timeline, fetches: false)
                    .glassPlate()
            }
            // The card face's cost-and-time line, under the status here:
            // `RunFigures.line`, absent where the card has never run.
            // The SCOUT tag is the header's chip.
            if let figures = RunFigures.line(live.runFigures) {
                Text(figures)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(figures)
            }
            // And the tile's run-health line, for every stage where the
            // card carries a reading — the same `RunHealthLine.text`, the
            // same figures, amber on the daemon's `attention` bit.
            if let health = live.runHealth {
                Text(RunHealthLine.text(health))
                    .font(Theme.mono(11))
                    .foregroundStyle(health.attention ? Theme.amber : Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(RunHealthLine.spoken(health))
            }
            // How much the change can hurt — the same `ChangeRiskLabel.text`
            // as the tile, word first, amber on sensitive; absent when none.
            if let risk = ChangeRiskLabel.text(live.changeRisk) {
                Text(risk)
                    .font(Theme.mono(11))
                    .foregroundStyle(ChangeRiskLabel.warns(live.changeRisk) ? Theme.amber : Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(ChangeRiskLabel.spoken(live.changeRisk) ?? risk)
            }
            // Which Claude account ran it, verbatim; absent on a Main run.
            if !live.accountLine.isEmpty {
                Text(live.accountLine)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // The local model's own line, verbatim; absent on every other card.
            if !live.localLine.isEmpty {
                Text(live.localLine)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// Why a Done card is not done (`CardMerge.notDoneReasons`): an amber
    /// box, one block per cause — what is wrong, why, and what to press.
    @ViewBuilder
    private func notDoneCallout(_ live: BoardCard) -> some View {
        let reasons = CardMerge.notDoneReasons(
            column: live.column, branch: CardMerge.workBranch(live.worktreeBranch, kind: live.kind),
            mergeState: live.mergeState, manualDue: live.manualCheckDue,
            fixRunning: live.mergeFixRunning,
            reviewMergeRunning: live.reviewMergeRunning,
            reviewMergePlace: live.reviewMergePlace,
            reviewRunning: live.reviewRunning, verdict: live.reviewVerdict,
            mergeIsYours: mergeOffered(live) && !reviewMergeOffered(live),
            limitsStop: live.limitsStop)
        if !reasons.isEmpty {
            VStack(alignment: .leading, spacing: 10) {
                Text("NOT DONE YET — WHY")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.amber)
                ForEach(reasons, id: \.headline) { reason in
                    VStack(alignment: .leading, spacing: 3) {
                        Text(reason.headline)
                            .font(.system(size: 14, weight: .semibold))
                            .foregroundStyle(Theme.text)
                        Text(reason.detail)
                            .font(.system(size: 12))
                            .foregroundStyle(Theme.muted)
                        Text("→ " + reason.next)
                            .font(.system(size: 12, weight: .medium))
                            .foregroundStyle(Theme.phosphor)
                    }
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
                    .accessibilityElement(children: .combine)
                }
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 8).fill(Theme.amber.opacity(0.08)))
            .overlay(RoundedRectangle(cornerRadius: 8)
                .strokeBorder(Theme.amber.opacity(0.6), lineWidth: 1))
            .padding(.vertical, 4)
        }
    }

    // MARK: - The one next action

    /// What this window can reach from where it is, filled from the gates
    /// the sheet already computes; the rule turns it into the one verb the
    /// card leads with. `canStart` is `BoardCardView.canStart`'s terms.
    private var reach: CardSections.Reach {
        guard let live else { return CardSections.Reach() }
        return CardSections.Reach(
            canRefine: canRefine(live) && !live.noWorkDue,
            canStart: board.dispatchEnabled
                && !live.noWorkDue
                && live.column != BoardColumn.done.rawValue
                && !live.tool.isEmpty
                && live.runLinkFree
                && !live.isDispatching
                && !live.isRefining,
            canReply: messagesTerminal,
            // A card flagged with a check file is settled by Passed / Failed
            // in its manual-check section, never by Mark checked.
            canMarkChecked: live.needsManualCheck
                && (live.manualCheckPath.isEmpty || manualCheckMissing),
            canMarkDone: live.column == BoardColumn.inProgress.rawValue,
            canReview: live.awaitsReview,
            canReviewMerge: reviewMergeOffered(live),
            canMerge: mergeOffered(live),
            canFix: CardMerge.fixOffered(mergeState: live.mergeState,
                                         daemonOffers: live.mergeOffered,
                                         fixRunning: live.mergeFixRunning),
            // Delete leads a no-work card (`CardActionWeight`: Delete > Answer),
            // so Answer stays in DECISION as `.quiet`, never a second outline.
            canAnswer: live.decisionDue && !live.noWorkDue)
    }

    /// The one call into the rule; every guard below reads this.
    private var nextAction: CardSections.NextAction {
        CardSections.nextAction(stage: stage, reach: reach)
    }

    /// `BoardCardView.startsUnplanned`: `planPath` alone, no file stat —
    /// the daemon's gate and `startCard`'s fallback cover a plan file gone.
    /// A scout has no plan to skip, so it is never "unplanned".
    private var startsUnplanned: Bool {
        guard let live else { return true }
        return live.planPath.isEmpty && !live.isScout
    }

    /// `BoardCardView.doneClears`: Done reaches a live session and types
    /// `/clear` into it, so it arms; Codex never arms — Dark Army cannot type there.
    private var doneClears: Bool {
        live.map(CardVerbRoute.doneClears) ?? false
    }

    /// The band: one verb, the same buttons the board tile draws, pressing
    /// `BoardState`'s one copy of each. Every verb drawn here is *not* drawn
    /// again in its own section (`nextAction != .x` guards there), so none
    /// appears twice and none is lost.
    @ViewBuilder
    private var verbsSection: some View {
        if live != nil {
            switch nextAction {
            case .reply:
                messageBox
                if !sendNote.isEmpty {
                    Text(sendNote)
                        .font(Theme.Text.meta.prose())
                        .foregroundStyle(Theme.muted)
                }
            case .answer:
                // Drawn in DECISION (`decisionSection`), at the top of the body.
                EmptyView()
            case .refine, .start, .markChecked, .done, .review, .reviewMerge, .merge, .fix, .none:
                // Pinned in the header (`headerVerb`).
                EmptyView()
            }
        }
    }

    /// The tile's Start and its confirmation rule (UI audit B2): a planned
    /// card starts at once; an unplanned one arms, and the pair under the
    /// header confirms with the skip flag. The arm slot is `BoardState`'s so
    /// the tile and this window share one.
    /// `.primary` only where Start is the window's next action (`headerVerb`);
    /// under OTHER ACTIONS it draws `.quiet`, so one outline stays on the screen.
    private func startButton(_ live: BoardCard, ownTerminal: Bool, primary: Bool = false) -> some View {
        let starting = state.starting.contains(live.id) || live.isQueued
            || live.isPreparingFolder
        return Button("Start") { pressStart(live, ownTerminal: ownTerminal) }
            .buttonStyle(AlarmOutline(variant: primary ? .primary : .quiet))
            .disabled(starting)
            .clickable(!starting)
    }

    /// Refine, `.primary` only where it is the window's next action
    /// (`headerVerb`); under OTHER ACTIONS, where a waiting decision leads
    /// with Answer, it draws `.quiet`.
    private func refineButton(_ live: BoardCard, primary: Bool = false) -> some View {
        Button("Refine") {
            state.disarm()
            PanelUsage.shared.cardVerb(.refine, via: .cardWindow, column: live.column, source: live.source)
            state.refineCard(live, client: client)
        }
        .buttonStyle(AlarmOutline(variant: primary ? .primary : .quiet))
        .disabled(state.refining.contains(live.id))
        .clickable(!state.refining.contains(live.id))
    }

    private func pressStart(_ live: BoardCard, ownTerminal: Bool) {
        if startsUnplanned {
            if ownTerminal { state.armHere(live.id) } else { state.arm(live.id) }
            return
        }
        state.disarm()
        PanelUsage.shared.cardVerb(ownTerminal ? .startHere : .start,
                                   via: ownTerminal ? .menu : .cardWindow,
                                   column: live.column, source: live.source)
        state.startCard(live, client: client, ownTerminal: ownTerminal)
    }

    // MARK: - The fields

    private var phaseTwoVisible: Bool { !isComposer || state.composerExpanded }

    private var fields: some View {
        VStack(alignment: .leading, spacing: 12) {
            // Composer-only, and first: the one box you can fill instead of
            // the four below it. Deliberately not on an existing card — this
            // is scratch for writing a card, not a field a card carries.
            if isComposer {
                field("Your idea",
                      "Type the whole thought here and press Prepare — Dark Army "
                      + "drafts the title, the plain words, the instructions "
                      + "and the specialists below, all still yours to "
                      + "correct. Or press fill in myself below.",
                      accessory: {
                    if feed.dictation.available {
                        DictateButton(focus: { ideaFocused = true })
                    }
                }) {
                    TextEditor(text: $editor.draft.idea)
                        .focused($ideaFocused)
                        .font(.system(size: 12))
                        .frame(height: 72)
                        .scrollContentBackground(.hidden)
                        .padding(4)
                        .overlay(Rectangle()
                            .strokeBorder(Theme.control, lineWidth: 1))
                }
            }
            // Directly under the box it reads, so the fields it writes sit
            // below the press. The phone's composer already does this; the
            // button used to live under Assistant / Project, which hid the
            // flow the idea field's own hint describes.
            if isComposer {
                VStack(alignment: .leading, spacing: 3) {
                    prepareRow
                    if !prepareNote.isEmpty {
                        Text(prepareNote)
                            .font(.system(size: 10))
                            .foregroundStyle(Theme.attention)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !preparing,
                       let missing = PrepareGate.missing(
                            summaryEmpty: prepareInputEmpty,
                            toolEmpty: editor.draft.tool.isEmpty,
                            rootEmpty: editor.draft.root.isEmpty) {
                        Text(missing)
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.faint)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !phaseTwoVisible {
                        Button(ComposerPhase.fillMyselfLabel) {
                            revealReason = .manual
                            state.revealPhaseTwo()
                        }
                        .buttonStyle(.plain)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                        .clickable()
                    }
                }
            }
            if isComposer {
                composerAttachments
            }
            // Composer only: a saved card draws this same block in its
            // lead (`identityLine`, search `field("Assistant"` there), so
            // the editor under MORE does not draw the row twice. Two call
            // sites on purpose, not one helper: two pins read them by
            // their opening line. Change both together.
            if isComposer {
            field("Assistant", "Who takes it when it starts.") {
                // The same mark row the card face draws, so the choice
                // looks identical in both places — plus the labelled route
                // back to unassigned, which lives here and only here: it
                // costs the model choice too, so it is a deliberate act
                // rather than something a stray click on a card can do.
                //
                // Never a menu: where the row cannot tell the truth — nothing
                // offered, or a card naming an assistant no longer offered —
                // an inert word chip says so and answers no press.
                if ProviderChoice.wordChipOnly(tools: composerOffered,
                                               selected: composerShown) {
                    Text(editor.draft.tool.isEmpty ? ProviderChoice.nobody
                                                  : editor.draft.tool)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                        .padding(.horizontal, 4)
                        .padding(.vertical, 2)
                        .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
                        .accessibilityLabel(ProviderChoice.groupLabel)
                        .accessibilityValue(ProviderChoice.value(
                            selected: editor.draft.tool,
                            name: ProviderMark.displayName))
                } else {
                    ProviderSwitch(tools: composerOffered, installed: board.installed,
                                   selected: composerShown,
                                   interactive: true,
                                   showsNobody: true,
                                   pick: { picked in
                                       if let write = ProviderChoice.write(
                                           picked: picked, tool: editor.draft.tool,
                                           model: editor.draft.model,
                                           localModels: board.localModels) {
                                           editor.draft.tool = write.tool
                                           editor.draft.model = write.model
                                           if ProviderChoice.isLocalModel(write.model) {
                                               PanelAnalytics.track("local_model_chosen",
                                                                    ["surface": "card",
                                                                     "backend": "ollama"])
                                           }
                                       }
                                   })
                }
            }
            if composerShown == ProviderChoice.local {
                localModelField(selection: Binding(
                    get: { editor.draft.model },
                    set: { picked in
                        if picked != editor.draft.model {
                            PanelAnalytics.track("local_model_chosen",
                                                 ["surface": "card",
                                                  "backend": "ollama"])
                        }
                        editor.draft.model = picked
                    }))
            }
            field("Kind", "Build writes code; Scout investigates and writes a report.") {
                kindControl
            }
            }
            if phaseTwoVisible {
                if isComposer {
                    composerPhaseTwo
                } else {
                    savedCardEditor
                }
            }
        }
        // The view-side half of the store's clear-on-retool: switching
        // assistant re-narrows the menu and puts the choice back to
        // Default, so a model from the wrong provider can never be left
        // behind on a draft. The store does the same on its own, which is
        // why this is a mirror rather than the rule.
        .onChange(of: editor.draft.tool) {
            // A Local pick names Claude and a local model together; a model
            // the new assistant does offer is the pick's own, never stale.
            if !Board.modelOptions(models: board.models, tool: editor.draft.tool)
                .contains(editor.draft.model) {
                editor.draft.model = ""
            }
            editor.draft.effort = ""
        }
        // And the effort's own mirror of the store's clear: a model whose
        // list no longer offers the chosen level puts it back to Default.
        // The store judges the (tool, model, effort) triple itself.
        .onChange(of: editor.draft.model) {
            if !editor.draft.effort.isEmpty,
               !Board.effortOptions(efforts: board.efforts,
                                    tool: editor.draft.tool,
                                    model: editor.draft.model)
                    .contains(editor.draft.effort) {
                editor.draft.effort = ""
            }
        }
        // Every route that opens or replaces the composer bumps the
        // generation, and this view keeps its identity (and its `@State`)
        // across a + NEW CARD or a resumed draft while the card window is
        // already up. The slots are per press, so a new draft must never
        // inherit the last one's "Dark Army picked" line: the same seam the
        // in-flight guard keys on resets them.
        .onChange(of: state.prepareGeneration) {
            suggestedRoot = ""
            revertRoot = ""
            revealReason = .resumed
        }
    }

    /// The composer's second phase, in the order Prepare fills it: the
    /// project first (Prepare needs one), then what the card says, then
    /// the objective and the faces. Unchanged in substance from before the
    /// saved-card editor was regrouped; only lifted into a var of its own.
    @ViewBuilder
    private var composerPhaseTwo: some View {
        if let words = ComposerPhase.caption(for: revealReason) {
            Text(words)
                .font(Theme.mono(10))
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
        }
        projectField
        titleField
        summaryField
        modelField
        effortField
        areaPicker
        dependencyPicker
        priorityField
        instructionsField
        // The objective, typed before the card exists. Composer only:
        // a saved card edits these in `OutcomeEditor` under the
        // revision guard, and a second box here would be a second
        // writer. Prepare fills an *empty* box and never a typed one
        // — the one place a suggestion is not allowed to win.
        field("Who benefits",
              "Who this work is for. Dark Army suggests one on "
              + "Prepare; a box you have filled keeps your words.") {
            WrappingField("", text: $editor.draft.outcome.beneficiary, lines: 1...4)
                .font(Theme.Text.body.prose())
        }
        field("Intended benefit",
              "What good it should do for them, in a sentence or "
              + "three. Handed to the assistant under the instructions.") {
            WrappingField("", text: $editor.draft.outcome.intendedBenefit, lines: 2...8)
                .font(Theme.Text.body.prose())
        }
        field("Success criterion",
              "One observable sentence a person could check. The plan "
              + "answers it, the checker reports against it, and only "
              + "you accept the outcome.") {
            WrappingField("", text: $editor.draft.outcome.successCriterion, lines: 2...8)
                .font(Theme.Text.body.prose())
        }
        composerSpecialists
        specialistObservation
    }

    /// EDIT CARD on a saved card: the same fields, in four named groups a
    /// person can scan — what it is, where it runs, how important, what to
    /// do — each under a heading a screen reader announces as one, with
    /// every box labelled for VoiceOver by the words beside it
    /// (`field(_:_:)` does that for every field on both editors). The
    /// footer's Save is far below on a long card, so the group ends with
    /// its own line saying whether anything is unsaved, and one button
    /// that puts the card's own words back.
    @ViewBuilder
    private var savedCardEditor: some View {
        editorGroup("What it is") {
            titleField
            summaryField
            if live?.column == BoardColumn.prep.rawValue {
                field("Kind", "Build writes code; Scout investigates and writes a report.") {
                    kindControl
                }
            }
        }
        editorGroup("Where it runs") {
            projectField
            modelField
            effortField
            areaPicker
        }
        editorGroup("How important") {
            priorityField
        }
        editorGroup("What to do") {
            instructionsField
            field("Expected specialists",
                  "One per line, in the order this card can still run them. "
                  + "This declares the plan; it does not claim anybody ran.",
                  accessory: {
                if feed.dictation.available {
                    DictateButton(focus: { workflowFocused = true })
                }
            }) {
                TextEditor(text: $editor.draft.workflow)
                    .focused($workflowFocused)
                    .font(.system(size: 12, design: .monospaced))
                    .frame(minHeight: 52)
                    .scrollContentBackground(.hidden)
                    .padding(4)
                    .overlay(Rectangle()
                        .strokeBorder(Theme.control, lineWidth: 1))
            }
        }
        specialistObservation
        unsavedEditsRow
    }

    /// A titled group of fields: a heading VoiceOver reads as a heading,
    /// a hairline, the fields, and a little air after. The group is one
    /// accessibility container so a screen reader can skip it whole.
    private func editorGroup<Content: View>(_ title: String,
                                            @ViewBuilder _ content: () -> Content)
        -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(title.uppercased())
                .font(Theme.mono(10, weight: .semibold))
                .foregroundStyle(Theme.dim)
                .tracking(0.8)
                .accessibilityAddTraits(.isHeader)
            Rectangle().fill(Theme.hair).frame(height: 1)
            content()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .contain)
        .accessibilityLabel(title)
    }

    /// Which of the editable fields differ from the card as Dark Army holds it.
    /// `BoardDraft(card)` is the one place a card becomes a draft, so the
    /// comparison is against exactly what the editor was opened with.
    private var editedFields: [String] {
        guard let live else { return [] }
        let opened = state.openedDraft(for: live)
        let d = editor.draft
        var out: [String] = []
        if d.title != opened.title { out.append("title") }
        if d.summary != opened.summary { out.append("plain words") }
        if d.root != opened.root { out.append("project") }
        if d.tool != opened.tool { out.append("assistant") }
        if d.kind != opened.kind { out.append("kind") }
        if d.model != opened.model { out.append("model") }
        if d.effort != opened.effort { out.append("effort") }
        if d.area != opened.area { out.append("area") }
        if d.priority != opened.priority { out.append("priority") }
        if d.prompt != opened.prompt { out.append("instructions") }
        if d.workflow != opened.workflow { out.append("specialists") }
        return out
    }

    /// One line under the editor saying what is unsaved, and the way back.
    /// Drawn only once something differs: a quiet editor says nothing.
    @ViewBuilder
    private var unsavedEditsRow: some View {
        let edited = editedFields
        if !edited.isEmpty {
            HStack(spacing: 10) {
                Text("Unsaved: " + edited.joined(separator: ", ")
                     + " — press Save below to keep them.")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
                Button("Discard changes") { discardEdits() }
                    .controlSize(.small)
                    .clickable()
                    .accessibilityHint("Puts back the card's own words in every box")
            }
            .accessibilityElement(children: .contain)
        }
    }

    /// The card's own values back into every editable box. The objective
    /// and the revisions are left alone: they are the `OutcomeEditor`'s and
    /// the guard's, not this section's.
    private func discardEdits() {
        guard let live else { return }
        let opened = state.openedDraft(for: live)
        editor.draft.title = opened.title
        editor.draft.summary = opened.summary
        editor.draft.project = opened.project
        editor.draft.root = opened.root
        editor.draft.tool = opened.tool
        editor.draft.model = opened.model
        editor.draft.effort = opened.effort
        editor.draft.area = opened.area
        editor.draft.priority = opened.priority
        editor.draft.prompt = opened.prompt
        editor.draft.workflow = opened.workflow
    }

    private var projectField: some View {
        field("Project", "Only folders Dark Army has an open window for.") {
            Picker("", selection: projectBinding) {
                // The dispatch guard refuses any other root, so offering
                // one here would be a card that cannot be started and
                // does not say why until it is dropped into In progress.
                Text("—").tag("")
                ForEach(board.projects) { project in
                    Text(project.name).tag(project.root)
                }
            }
            .clickable()
            .labelsHidden()
            .font(.system(size: 12))
            // Gated on the revert slot, not on `offer`: while the
            // line is up `suggestedRoot` *is* the picker's root, so
            // the offer guard would read the live state as nothing.
            if !revertRoot.isEmpty { suggestionRow() }
        }
    }

    private var titleField: some View {
        field("Title", "One line naming the work.", accessory: {
            if feed.dictation.available {
                DictateButton(focus: { titleFocused = true })
            }
        }) {
            TextField("", text: $editor.draft.title, axis: .vertical)
                .wrappingBox(lines: 1...3)
                .font(.system(size: 13))
                .focused($titleFocused)
        }
    }

    /// Deliberately above the instructions, and deliberately the wider
    /// box of the two on first read: this is the half of the card that
    /// gets shown in the column, on the board, to whoever walks past.
    private var summaryField: some View {
        field("In plain words",
              "What this is for, so somebody who will never read the "
              + "instructions can tell what the board is saying."
              + (feed.dictation.available
                 ? " Hold, speak, release — the words land in this box." : ""),
              accessory: {
            if feed.dictation.available {
                DictateButton(focus: { summaryFocused = true })
            }
        }) {
            TextEditor(text: $editor.draft.summary)
                // Not editable while this is a preview. The board's live
                // payload carries only the first part of a long description,
                // and typing into that and saving would replace the whole of
                // somebody's paragraph with its opening — no warning, no
                // undo. Disabled rather than hidden, so the text that *is*
                // here can still be read while the rest arrives.
                .disabled(editor.draft.summaryTruncated)
                .opacity(editor.draft.summaryTruncated ? 0.55 : 1)
                .focused($summaryFocused)
                .font(.system(size: 12))
                .frame(height: 56)
                .scrollContentBackground(.hidden)
                .padding(4)
                .overlay(Rectangle()
                    .strokeBorder(Theme.hair, lineWidth: 1))
        }
    }

    /// The draft's row: the daemon's tools with Local beside Claude, and the
    /// tile the draft's (tool, model) pair shows as chosen.
    private var composerOffered: [String] {
        ProviderChoice.offered(tools: board.tools, localModels: board.localModels,
                               model: editor.draft.model)
    }

    private var composerShown: String {
        ProviderChoice.shown(tool: editor.draft.tool, model: editor.draft.model)
    }

    /// The draft's model choices with the local ones left to Local's own row.
    private var shownModelOptions: [String] {
        ProviderChoice.models(shown: composerShown,
                              options: Board.modelOptions(models: board.models,
                                                          tool: editor.draft.tool))
    }

    /// Which local model runs a card on Local — the models Ollama listed on
    /// this Mac, with no Default (a local card always names one) — and the
    /// daemon's caveat under it.
    @ViewBuilder
    private func localModelField(selection: Binding<String>) -> some View {
        let listed = board.localModels
        let choices = listed.contains(selection.wrappedValue)
            || selection.wrappedValue.isEmpty
            ? listed : [selection.wrappedValue] + listed
        field("Local model", "Which model Ollama runs on this Mac.") {
            Picker("", selection: selection) {
                ForEach(choices, id: \.self) { model in
                    Text(Board.modelLabel(model)).tag(model)
                }
            }
            .clickable()
            .labelsHidden()
            .font(.system(size: 12))
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        if !board.localNote.isEmpty {
            Text(board.localNote)
                .font(Theme.Text.micro.prose())
                .foregroundStyle(Theme.subtle)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// A **full-width row of its own**, directly under the assistant it
    /// belongs to, rather than a third column beside it. A pinned model
    /// id is long (`claude-sonnet-5[1m]`), and a third of the sheet's
    /// width truncated exactly the part that distinguishes one entry
    /// from the next — which is the whole choice.
    ///
    /// Absent, not empty, when there is nothing to choose from: an
    /// older daemon sends no catalogue, no assistant is chosen yet, or
    /// the assistant has no models Dark Army ships. A picker whose only row
    /// is "Default" is a promise with nothing behind it.
    @ViewBuilder
    private var modelField: some View {
        // Under Local the model is chosen right under the assistant row
        // (`localModelField`); here the list holds every other model.
        if composerShown != ProviderChoice.local,
           !shownModelOptions.isEmpty {
            field("Model",
                  "Which model the assistant runs on. An alias like "
                  + "\"opus\" always means the newest of that family; a "
                  + "full name pins one exactly. Default lets the "
                  + "assistant decide.") {
                Picker("", selection: $editor.draft.model) {
                    Text("Default").tag("")
                    ForEach(shownModelOptions, id: \.self) { model in
                        Text(Board.modelLabel(model)).tag(model)
                    }
                }
                .clickable()
                .labelsHidden()
                .font(.system(size: 12))
                .frame(maxWidth: .infinity, alignment: .leading)
                // Counted anonymously when a person picks a local choice;
                // opening a card that already names one (the draft equals
                // what the window was opened with) counts nothing.
                .onChange(of: editor.draft.model) { _, picked in
                    let opened = live.map { state.openedDraft(for: $0).model } ?? ""
                    if board.isLocal(picked), picked != opened {
                        PanelAnalytics.track("local_model_chosen",
                                             ["surface": "card",
                                              "backend": "ollama"])
                    }
                    if board.isRouter(picked), picked != opened {
                        PanelAnalytics.track("local_model_chosen",
                                             ["surface": "card",
                                              "backend": "router"])
                    }
                }
            }
            // The one honest warning, in the daemon's words, under a picker
            // holding a local choice: free and private, but much weaker and
            // slower. Amber-free on purpose — a caveat, not an error.
            if board.isLocal(editor.draft.model), !board.localNote.isEmpty {
                Text(board.localNote)
                    .font(Theme.Text.micro.prose())
                    .foregroundStyle(Theme.subtle)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if board.isRouter(editor.draft.model), !board.routerNote.isEmpty {
                Text(board.routerNote)
                    .font(Theme.Text.micro.prose())
                    .foregroundStyle(Theme.subtle)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// The reasoning effort, directly under the model it depends on. Absent,
    /// not empty, on the same terms as `modelField`: an older daemon sends no
    /// catalogue, no assistant is chosen, or the assistant has no levels. Only
    /// the levels the chosen assistant **and model** accept are offered, so
    /// the choice cannot name one the store would refuse.
    @ViewBuilder
    private var effortField: some View {
        let levels = Board.effortOptions(efforts: board.efforts,
                                         tool: editor.draft.tool,
                                         model: editor.draft.model)
        if !levels.isEmpty {
            field("Effort",
                  "How hard the model thinks on each answer: lower is "
                  + "quicker and cheaper, higher is slower and more "
                  + "thorough. Default lets the assistant decide.") {
                Picker("", selection: $editor.draft.effort) {
                    Text("Default").tag("")
                    ForEach(levels, id: \.self) { level in
                        Text(level).tag(level)
                    }
                }
                .clickable()
                .labelsHidden()
                .font(.system(size: 12))
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    /// The importance number. **Absent, never inert**, against a
    /// daemon that does not know the column: it would drop the field
    /// and then 400 an update whose only named field was dropped.
    ///
    /// A plain number box rather than a stepper or bands: the scale is
    /// the helper's, a person correcting a 60 to a 75 is typing two
    /// characters, bands would quantise the helper's own answers, and
    /// a stepper needs thirty presses. A number outside 0–100 is said
    /// beside the box the moment it is typed, in the store's own words,
    /// rather than found out at Save.
    /// Drawn on the composer too: there it rides `boardCreate`'s
    /// named `priority` argument (sent only when typed), on the
    /// editor it rides `board_update`'s field dict.
    private var priorityField: some View {
        field("Priority",
              "How important this work is, 0–100. Dark Army suggests one "
              + "when the card is written; empty means no opinion, "
              + "and sorts with the zeroes at the bottom of the "
              + "column. The number decides the order, so dragging "
              + "only rearranges cards that share one.") {
            HStack(spacing: 8) {
                TextField("0–100", text: $editor.draft.priority)
                    .textFieldStyle(.roundedBorder)
                    .font(Theme.mono(12))
                    .frame(width: 90, alignment: .leading)
                if let problem = PriorityInput.problem(editor.draft.priority) {
                    Text(problem)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.amber)
                        .accessibilityLabel("Priority problem: " + problem)
                }
            }
        }
    }

    private var instructionsField: some View {
        field("Instructions",
              editor.draft.promptTruncated
              ? "Loading the full text — Save is held until it arrives."
              : "Handed to the assistant verbatim, as one argument. No "
              + "shell sees it.",
              accessory: {
            if feed.dictation.available {
                DictateButton(focus: { promptFocused = true })
            }
        }) {
            TextEditor(text: $editor.draft.prompt)
                // Not editable while this is a preview. The board's live
                // payload carries only the first part of a long prompt, and
                // typing into that and saving would replace the whole of
                // somebody's instructions with its opening — no warning, no
                // undo. Disabled rather than hidden, so the text that *is*
                // here can still be read while the rest arrives.
                .disabled(editor.draft.promptTruncated)
                .opacity(editor.draft.promptTruncated ? 0.55 : 1)
                .focused($promptFocused)
                .font(.system(size: 12, design: .monospaced))
                .frame(minHeight: 150)
                .scrollContentBackground(.hidden)
                .padding(4)
                .overlay(Rectangle()
                    .strokeBorder(Theme.hair, lineWidth: 1))
        }
    }

    /// Area is card metadata and stays editable independently of the stages.
    @ViewBuilder private var areaPicker: some View {
        Text("Area").font(Theme.mono(11, weight: .semibold))
        AreaGrid(selected: $editor.draft.area)
    }

    /// The waits-on box, composer only and only once the draft names a
    /// project (the choices are that project's unfinished cards). The saved
    /// card's WAITS ON section draws the same `DependencyEditor`. Prepare
    /// fills it only while empty; Create sends it.
    @ViewBuilder private var dependencyPicker: some View {
        if isComposer, !editor.draft.root.isEmpty {
            Text("Waits on").font(Theme.mono(11, weight: .semibold))
            DependencyEditor(selected: $editor.draft.blockedBy,
                             root: editor.draft.root, cards: board.cards)
        }
    }

    /// Composer only: on a real card the declared stages already have
    /// `specialistObservation` and `CrewBand` speaking for them, and a face
    /// there would read as a stage that ran. Nothing at all is drawn while no
    /// stage parses — the grid's own rule — so an unprepared composer never
    /// shows a lone caption over nothing.
    @ViewBuilder
    private var composerSpecialists: some View {
        if !Specialists.parse(editor.draft.workflow).isEmpty {
            VStack(alignment: .leading, spacing: 3) {
                Text("Expected specialists")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                SpecialistGrid(stages: Specialists.parse(editor.draft.workflow))
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder
    private var specialistObservation: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text("Observed by Dark Army")
                .font(Theme.mono(11, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
            if isComposer {
                Text("Observed specialists appear only after the card starts.")
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.subtle)
            } else {
                let observed = live?.agentTrail ?? []
                let expected = live?.workflow ?? []
                if !observed.isEmpty || !(live?.area ?? "").isEmpty {
                    // The crew with names and room to breathe: face, the part
                    // of the job, who took it and whether it is finished,
                    // running or expected. Same view as the card face, one
                    // style along.
                    CardSectionTitle("CREW", tint: Theme.dim)
                    CrewBand(workflow: expected,
                             trail: observed,
                             live: [],
                             crew: live?.crew ?? [:],
                             lead: live?.area ?? "",
                             promised: live?.leadFace ?? "",
                             style: .grid)
                } else if expected.isEmpty {
                    Text("No specialists were declared or observed.")
                        .font(.system(size: 10))
                        .foregroundStyle(Theme.subtle)
                } else {
                    Text("None observed yet. Dark Army adds one only when it runs.")
                        .font(.system(size: 10))
                        .foregroundStyle(Theme.subtle)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func field<Content: View>(_ label: String, _ hint: String,
                                      @ViewBuilder _ content: () -> Content)
        -> some View {
        field(label, hint, accessory: { EmptyView() }) {
            content()
        }
    }

    private func field<Content: View, Accessory: View>(
        _ label: String, _ hint: String,
        @ViewBuilder accessory: () -> Accessory,
        @ViewBuilder _ content: () -> Content
    ) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 8) {
                Text(label).font(Theme.prose(13, weight: .semibold))
                    .foregroundStyle(Theme.text)
                Spacer(minLength: 0)
                accessory()
            }
            // The words beside the box are its name and its help for a
            // screen reader too: a bare `TextField("")` under a `Text`
            // label reads as "text field", which is every box on the
            // card sounding the same.
            content()
                .accessibilityLabel(label)
                .accessibilityHint(hint)
            Text(hint)
                .font(Theme.prose(11))
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityHidden(true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private var prepareRow: some View {
        HStack(spacing: 8) {
            Button("Prepare") { prepare() }
                .buttonStyle(AlarmOutline(color: Theme.phosphor, size: 10))
                .disabled(preparing || !canPrepare || state.composerSaving)
                // The exact negation of the line above: `.disabled` stops
                // SwiftUI hit-testing but not the cursor overlay's tracking
                // area, so the hand has to be gated by hand.
                .clickable(!preparing && canPrepare && !state.composerSaving)
            if preparing {
                Text("Dark Army is writing…")
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.muted)
            }
        }
    }

    /// There has to be something to prepare *from* — either box will do —
    /// and somewhere to prepare it for.
    private var canPrepare: Bool {
        !prepareInputEmpty
            && !editor.draft.tool.isEmpty
            && !editor.draft.root.isEmpty
    }

    private var prepareInputEmpty: Bool {
        editor.draft.idea
            .trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        && editor.draft.summary
            .trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    @ViewBuilder
    private var composerAttachments: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Attachments")
                .font(Theme.mono(11, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
            ForEach(editor.stagedAttachments, id: \.self) { rel in
                HStack(spacing: 8) {
                    Text(CardAttachments.display(rel))
                        .font(.system(size: 11, design: .monospaced))
                        .lineLimit(1)
                    Button {
                        state.unstageAttachment(rel)
                    } label: {
                        Text("×")
                            .font(.system(size: 12, weight: .semibold))
                    }
                    .buttonStyle(.plain)
                    .disabled(state.composerSaving)
                    .clickable(!state.composerSaving)
                    .accessibilityLabel("Remove \(CardAttachments.display(rel))")
                    Spacer()
                }
            }
            Button("Attach…") { pickAttachments() }
                .buttonStyle(AlarmOutline(color: Theme.phosphor, size: 10))
                .disabled(state.composerSaving)
                .clickable(!state.composerSaving)
            Text("Drop files here, or press Attach. Dark Army keeps its own copies.")
                .font(Theme.mono(10))
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
            if !attachNote.isEmpty {
                Text(attachNote)
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private var existingAttachments: some View {
        let rels = live?.attachments ?? []
        if !rels.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text("Attachments")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                ForEach(rels, id: \.self) { rel in
                    if let path = CardAttachments.resolve(rel) {
                        HStack(spacing: 8) {
                            Text(CardAttachments.display(rel))
                                .font(.system(size: 11, design: .monospaced))
                                .lineLimit(1)
                            Button("Open") { revealInEditor(path) }
                                .buttonStyle(.borderless)
                                .controlSize(.small)
                                .font(.system(size: 10))
                                .clickable()
                            Spacer()
                        }
                        // Dragged onto a terminal or the chat, the row is
                        // the file, as from Finder.
                        .onDrag { PanelFileDrag.provider(for: path) }
                    } else {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Dark Army could not find this file.")
                                .font(.system(size: 11))
                                .foregroundStyle(Theme.attention)
                            Text(rel)
                                .font(.system(size: 10, design: .monospaced))
                                .foregroundStyle(Theme.muted)
                                .textSelection(.enabled)
                        }
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func attach(urls: [URL]) {
        guard !state.composerSaving else { return }
        attachNote = ""
        let id = state.stagingId
        guard !id.isEmpty else { return }
        state.beginStaging(for: id)
        Task { @MainActor in
            defer { state.endStaging(for: id) }
            let (staged, refused) = await CardAttachments.stage(urls: urls,
                                                                into: id)
            // Still the composer *this* drop opened: every composer shares
            // `newCard`, so a close/reopen (or a second New card) while this
            // was in flight must not list the previous composer's paths.
            //
            // On mismatch do not discard the folder. A successful create
            // keeps it then clears stagingId, so a late discard would
            // delete copies already listed on the new card (drop-then-save,
            // or a second Attach still copying). Close-without-save already
            // discarded the folder; leftover files this call wrote after
            // that are what keepIfOwned removes, one path at a time.
            let owned = isComposer
                && state.editing == BoardState.newCard
                && state.stagingId == id
            let accepted = CardAttachments.keepIfOwned(staged, owned: owned)
            for rel in accepted where !editor.stagedAttachments.contains(rel) {
                editor.stagedAttachments.append(rel)
            }
            if owned, !refused.isEmpty {
                attachNote = refused.joined(separator: "\n")
            }
        }
    }

    private func pickAttachments() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = true
        panel.canChooseDirectories = false
        panel.canChooseFiles = true
        panel.allowedContentTypes = CardAttachments.contentTypes
        guard panel.runModal() == .OK else { return }
        attach(urls: panel.urls)
    }

    private func prepare() {
        guard !preparing, canPrepare, !state.composerSaving else { return }
        PanelUsage.shared.composerPrepared()
        preparing = true
        prepareNote = ""
        suggestedRoot = ""
        revertRoot = ""
        let draft = editor.draft
        let generation = state.prepareGeneration
        Task { @MainActor in
            // A drop that has not finished writing must not be omitted
            // from the list Prepare sends — join, then snapshot.
            await state.waitForStaging()
            guard isComposer,
                  state.editing == BoardState.newCard,
                  state.prepareGeneration == generation else {
                preparing = false
                return
            }
            let attached = editor.stagedAttachments.joined(separator: "\n")
            let idea = draft.idea.trimmingCharacters(
                in: .whitespacesAndNewlines)
            let typedSummary = draft.summary.trimmingCharacters(
                in: .whitespacesAndNewlines)
            // The older-daemon degrade: a daemon that does not know `idea`
            // reads the description, so send the idea under that name too
            // when nothing was typed there. A newer daemon prefers `idea`
            // and ignores the duplicate.
            let result = await client.prepareCard(
                title: draft.title,
                summary: typedSummary.isEmpty ? idea : draft.summary,
                tool: draft.tool, project: draft.project, root: draft.root,
                attachments: attached,
                idea: idea)
            preparing = false
            // Still the composer *this* press opened: every composer shares
            // `newCard`, so a close/reopen (or a second New card) while this
            // was in flight must not drop generated text into the next draft.
            guard isComposer,
                  state.editing == BoardState.newCard,
                  state.prepareGeneration == generation else { return }
            revealReason = result.ok ? .prepared : .manual
            state.revealPhaseTwo()
            if result.ok {
                editor.draft.prompt = result.prompt
                editor.draft.workflow = result.workflow
                // Non-empty only. An older daemon answers without these two,
                // which arrives here as empty, and blanking a typed title on
                // the strength of a key that was never sent is the one way
                // this could lose somebody's words.
                if !result.title.isEmpty { editor.draft.title = result.title }
                if !result.summary.isEmpty {
                    editor.draft.summary = result.summary
                }
                // The objective is a suggestion, not a rewrite: each line
                // lands only in an *empty* box. Title and summary are
                // overwritten because in idea mode they are what the helper
                // was asked to write; these three are the person's own
                // whenever they were typed; a box holding only whitespace
                // counts as empty.
                if !result.beneficiary.isEmpty,
                   editor.draft.outcome.beneficiary.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    editor.draft.outcome.beneficiary = result.beneficiary
                }
                if !result.intendedBenefit.isEmpty,
                   editor.draft.outcome.intendedBenefit.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    editor.draft.outcome.intendedBenefit = result.intendedBenefit
                }
                if !result.successCriterion.isEmpty,
                   editor.draft.outcome.successCriterion.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    editor.draft.outcome.successCriterion = result.successCriterion
                }
                // Dark Army's pick wins unless the person says otherwise: apply
                // it through the picker's own path and remember the project
                // the picker held as the one way back. `selectProject`, not
                // the binding — its setter clears both slots. With `decide`
                // nil (same project, unlisted, no opinion) neither slot is
                // written and the picker keeps the person's choice.
                if let offered = AreaSuggestion.decide(offer: result.suggestedArea, current: editor.draft.area) {
                    editor.draft.area = offered
                }
                let boxBeforePrepare = editor.draft.blockedBy
                // The waits-on box, `AreaSuggestion`'s rule: only an empty
                // box, only ids this project still lists. Before the project
                // move below, which clears the box with the rest of the
                // old project's choices.
                if let offered = DependencySuggestion.decide(
                    offer: result.suggestedDependencies,
                    current: editor.draft.blockedBy,
                    listed: DependencyEditor.listedIds(
                        root: editor.draft.root, in: board.cards)) {
                    editor.draft.blockedBy = offered
                }
                if DependencySuggestion.allowsProjectMove(boxBeforePrepare: boxBeforePrepare),
                   let d = ProjectSuggestion.decide(
                    root: result.suggestedRoot, current: editor.draft.root,
                    projects: board.projects) {
                    selectProject(d.apply.root)
                    suggestedRoot = d.apply.root
                    revertRoot = d.revertTo?.root ?? ""
                }
            } else {
                prepareNote = result.detail
            }
        }
    }

    // MARK: - Who said this was finished

    /// The assistant's own claim that the work is done, and the sentence it made
    /// it with.
    ///
    /// The sheet is where somebody goes to decide whether to press **Reopen**,
    /// and this note is the whole input to that decision — a card that reads
    /// "closed by a3f1c2d4" in the column and nothing more gives them nothing
    /// to weigh. Drawn only on a card an assistant closed; one a human dragged
    /// across shows nothing here, which is the difference worth seeing.
    ///
    /// Untrusted text, written by an agent through a socket that authenticates
    /// nothing: a plain `Text`, no link handling and no markdown, exactly the
    /// treatment the prompt preview already gets.
    @ViewBuilder
    private var closeSignature: some View {
        if let live, live.isAgentClosed {
            VStack(alignment: .leading, spacing: 3) {
                let name = live.closedByName.isEmpty ? live.closedBy : live.closedByName
                HStack(spacing: 6) {
                    AvatarView(character: Cast.character(forNickname: name),
                               state: .sleep, size: 20)
                    Text("Closed by \(name)")
                        .font(.system(size: 11, weight: .semibold))
                }
                Text(live.closeNote)
                    .font(.system(size: 12))
                    .fixedSize(horizontal: false, vertical: true)
                // The run's own path, composed by the daemon from closed
                // words (`card_run_steps.run_path`): verbatim, plain text.
                if let line = timeline?.runPath?.line, !line.isEmpty {
                    Text(line)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if let evidence, evidence.available {
                    CardEvidenceView(evidence: evidence)
                }
                Text("The assistant that did this card said so itself. Dark Army "
                     + "checked nothing — Reopen sends it back and throws the "
                     + "claim away.")
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.subtle)
                    .fixedSize(horizontal: false, vertical: true)
                if live.awaitsReview, nextAction != .review {
                    // Reading and acting on a close are one surface, like
                    // Delete and Done: the same Reviewed press the card face
                    // offers, unarmed for the same reason — nothing is
                    // destroyed, the name and the note above stay drawn.
                    // On a Done card the band draws it instead, so this is
                    // the ended-stage copy under MORE.
                    Button("Reviewed") { review(live) }
                        .buttonStyle(.link)
                        .font(.system(size: 11))
                        .clickable()
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    /// Durable record of the bound session, fetched once per open. Absence
    /// is words, never a blank pane or a zero standing in for unknown.
    @ViewBuilder
    private var runSection: some View {
        if let live, !live.sessionId.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                CardSectionTitle("WHAT RAN", tint: Theme.phosphor)
                if let line = SessionRecordFormat.absenceLine(
                    report: runReport, fetchFailed: runFetchFailed) {
                    // Still loading: the sentence wears `LoadingLine`'s
                    // caret (Q9); every other absence is a plain fact.
                    if runReport == nil && !runFetchFailed {
                        LoadingLine(text: line, font: .system(size: 12), color: Theme.muted)
                    } else {
                        Text(line)
                            .font(.system(size: 12))
                            .foregroundStyle(Theme.muted)
                    }
                } else if let rec = runReport?.session {
                    runRecordRows(rec, live: runReport?.live == true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder
    private func runRecordRows(_ rec: SessionRecord, live: Bool) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            if live {
                Text("Still working — figures so far.")
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.muted)
            }
            runDetail("Duration", SessionRecordFormat.durationText(
                firstSeen: rec.firstSeen, endedAt: rec.endedAt,
                lastSeen: rec.lastSeen))
            runDetail("Steps", rec.turns > 0 ? "\(rec.turns)" : "—")
            runDetail("Cost", SessionRecordFormat.costText(
                usd: rec.costUsd, source: rec.costSource))
            runDetail("Tokens", rec.tokens.map(Format.count) ?? "—")
            if let model = runModelLine(rec) {
                runDetail("Model", model)
            }
            if rec.subagents > 0 {
                runDetail("Helpers", "\(rec.subagents)")
            }
            if !SessionRecordFormat.toolsLine(rec.tools).isEmpty {
                Text(SessionRecordFormat.toolsLine(rec.tools))
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !rec.attribution.isEmpty {
                Text(rec.attribution.joined(separator: " · "))
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !rec.title.isEmpty {
                Text(rec.title)
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func runModelLine(_ rec: SessionRecord) -> String? {
        let bits = [rec.provider,
                    rec.primaryModel.isEmpty ? "" : Format.model(rec.primaryModel)]
            .filter { !$0.isEmpty }
        return bits.isEmpty ? nil : bits.joined(separator: " · ")
    }

    private func runDetail(_ label: String, _ value: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(label)
                .font(.system(size: 11))
                .foregroundStyle(Theme.subtle)
                .frame(width: 72, alignment: .leading)
            Text(value)
                .font(.system(size: 12))
        }
    }

    /// Acknowledge the close from inside the sheet. Refusals land in the
    /// card's own refusal line, where the board draws them once the sheet is
    /// dismissed — the same channel every other card verb uses.
    private func review(_ live: BoardCard) {
        // No verb un-reviews a card: held 5 seconds with Undo, the same held
        // press the board's tile makes.
        BoardCardActions(state: state, client: client)
            .press(.markRead, live, via: .cardWindow)
    }

    // MARK: - The attached plan

    /// The plan a refinement attached, as a first-class section: the diagram
    /// (stages as tiles, files as a list) above the rendered document.
    ///
    /// Everything here reuses the documents reader's machinery wholesale —
    /// `BoardDocuments.resolve` for the containment test (the path is
    /// untrusted card state and must lie inside the card's own root),
    /// `BoardDocuments.read` for the bounded read, `MarkdownText` for the
    /// rendering — because a second copy of "read a file a card points at
    /// safely" is how the two drift. A plan that is not where the card says
    /// it is renders as one line saying so plus the path, never a blank pane:
    /// the daemon's plan gate treats that card as unplanned again, and this
    /// line is where a person learns why.
    /// The verbs that are not the one next action, behind MORE: Refine and
    /// Start where Answer leads (a parked card waiting on a decision), Start
    /// where Refine leads (a Prep card), and "start the work by itself the moment
    /// the plan lands" — the same immediate, unguarded toggle the card face
    /// draws (`BoardCardView.startWhenPlannedTick`) and the same two gates
    /// read off `live`: it appears exactly where a Refine could still
    /// happen, and only where the daemon knows the column at all — absent
    /// rather than present and refused.
    @ViewBuilder
    private var otherVerbsSection: some View {
        if let live, canRefine(live), !live.noWorkDue, nextAction != .refine {
            refineButton(live)
        }
        if let live, reach.canStart, nextAction != .start {
            startButton(live, ownTerminal: false)
        }
        if let live, reach.canMarkDone, nextAction != .done, !donePinned(live),
           !doneLeads(live) {
            doneButton(live)
        }
        if let live, mergeControls(live) {
            mergeVerbs(live)
        }
        if let live, canRefine(live) {
            VStack(alignment: .leading, spacing: 6) {
                Toggle("Start when planned", isOn: Binding(
                    get: { live.startWhenPlanned },
                    set: { setStartWhenPlanned(live, on: $0) }))
                    .toggleStyle(.checkbox)
                    .font(Theme.Text.meta.prose())
                    .clickable()
                Text("Dark Army takes the ordinary Start route, once, as soon as "
                     + "this card's plan is attached.")
                    .font(Theme.Text.micro.prose())
                    .foregroundStyle(Theme.subtle)
                if let rules = feed.rules(for: live.root) {
                    hardRulesLine(rules) {
                        requestHardRules(root: live.root, via: "start_when_planned")
                    }
                }
            }
        }
        if let live, canPartner(live) {
            VStack(alignment: .leading, spacing: 6) {
                Toggle("Run with a partner", isOn: Binding(
                    get: { live.withPartner },
                    set: { setWithPartner(live, on: $0) }))
                    .toggleStyle(.checkbox)
                    .font(Theme.Text.meta.prose())
                    .disabled(live.tool != "claude")
                    .clickable(live.tool == "claude")
                Text(live.tool == "claude"
                     ? "The lead may hand fix-and-check loops to your cheap helper, within a budget."
                     : "A partner runs on Claude cards only.")
                    .font(Theme.Text.micro.prose())
                    .foregroundStyle(Theme.subtle)
            }
        }
        // A goal's steps may run on the local model: every step card its
        // pilot files takes this choice (`docs/local-model.md`). Drawn on a
        // goal card only, and only where the daemon lists a local choice (or
        // one is already set, so it can be cleared).
        if let live, live.kind == "goal",
           !board.localModels.isEmpty || !live.stepModel.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 8) {
                    Text("Steps run on")
                        .font(Theme.Text.meta.prose())
                    Picker("", selection: Binding(
                        get: { live.stepModel },
                        set: { setStepModel(live, to: $0) })) {
                        Text("Claude").tag("")
                        ForEach(Array(Set(board.localModels + (live.stepModel.isEmpty
                                                              ? [] : [live.stepModel]))).sorted(),
                                id: \.self) { model in
                            Text(Board.modelLabel(model)).tag(model)
                        }
                    }
                    .labelsHidden()
                    .clickable()
                }
                if !live.stepModel.isEmpty, !board.localNote.isEmpty {
                    Text(board.localNote)
                        .font(Theme.Text.micro.prose())
                        .foregroundStyle(Theme.subtle)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    /// The partner switch shows on a build card that has not started: kind
    /// `""`, in Prep or Backlog, with no session yet.
    private func canPartner(_ live: BoardCard) -> Bool {
        board.partnerSupported
            && live.kind.isEmpty
            && (live.column == BoardColumn.prep.rawValue
                || live.column == BoardColumn.backlog.rawValue)
            && live.sessionId.isEmpty
            && !live.isDispatching
    }

    /// Done, on the card screen. `doneClears` arms (the press also types
    /// `/clear` into a live session); otherwise one press moves the card.
    /// It leads only on an ended run (`CardSections.nextAction`); while the
    /// run is still working it sits under the other actions, so a card a
    /// person judges finished can be closed from its own screen without
    /// waiting for the session to stop.
    private func doneButton(_ live: BoardCard, primary: Bool = false) -> some View {
        let held = state.verbPressed[live.id] != nil
        return Button("Done") {
            if doneClears {
                state.armDone(live.id)
            } else {
                BoardCardActions(state: state, client: client)
                    .press(.done, live, via: .cardWindow)
            }
        }
        .buttonStyle(AlarmOutline(variant: primary ? .primary : .quiet))
        .disabled(held)
        .clickable(!held)
    }

    /// `BoardCardView.canRefine`'s terms, against the sheet's own live copy.
    private func canRefine(_ live: BoardCard) -> Bool {
        board.dispatchEnabled
            && live.column == BoardColumn.prep.rawValue
            && live.planPath.isEmpty
            && !live.isScout
            && !live.isRefining
            && live.sessionId.isEmpty
            && !live.isDispatching
    }

    private func canPromote(_ live: BoardCard) -> Bool {
        live.isScout && !live.reportPath.isEmpty
            && live.column == BoardColumn.done.rawValue
    }

    private func promote(_ live: BoardCard) {
        PanelUsage.shared.cardVerb(.promote, via: .menu, column: live.column, source: live.source)
        state.disarm()
        state.refusals[live.id] = ""
        Task { @MainActor in
            let result = await client.boardPromote(live.id)
            if !result.ok { state.refusals[live.id] = result.detail }
            await client.refresh()
        }
    }

    // MARK: - Review and merge

    /// Whether this window draws any of the three merge controls on the
    /// card (`CardMerge`, the rule the tile and the phone read too). The
    /// daemon decides the rest at the press.
    /// The verb the header leads with (`nextAction`) is not counted: it is
    /// drawn there and nowhere else.
    private func mergeControls(_ live: BoardCard) -> Bool {
        (reviewMergeOffered(live) && nextAction != .reviewMerge)
            || live.reviewMergeRunning
            || (mergeOffered(live) && nextAction != .merge)
            || (CardMerge.fixOffered(mergeState: live.mergeState,
                                     daemonOffers: live.mergeOffered,
                                     fixRunning: live.mergeFixRunning)
                && nextAction != .fix)
            || CardMerge.reviewOffered(column: live.column, branch: live.worktreeBranch,
                                       reviewRunning: live.reviewRunning,
                                       manualDue: live.needsManualCheck,
                                       daemonOffers: live.mergeOffered)
    }

    /// Review & merge: offered on a Done card with a branch, also while its
    /// hand-check is still open (the daemon's `review_merge_offered`).
    private func reviewMergeOffered(_ live: BoardCard) -> Bool {
        CardMerge.reviewMergeOffered(column: live.column, branch: live.worktreeBranch,
                                     running: live.reviewMergeRunning,
                                     daemonOffers: live.reviewMergeOffered)
    }

    /// MERGE is offered where the rule says so, which includes the daemon's
    /// own fact on the card (`merge_offered`: a Failed hand-check shows
    /// nowhere else).
    private func mergeOffered(_ live: BoardCard) -> Bool {
        CardMerge.offered(column: live.column, branch: live.worktreeBranch,
                          mergeState: live.mergeState,
                          manualDue: live.needsManualCheck,
                          daemonOffers: live.mergeOffered)
    }

    /// The three buttons. MERGE and Fix arm and then confirm, each in its
    /// own `BoardState` slot; Run review is one press. Refusals land in the
    /// card's refusal line, which the footer draws.
    @ViewBuilder
    private func mergeVerbs(_ live: BoardCard) -> some View {
        HStack(spacing: 10) {
            // The header's lead (`headerVerb`) is drawn there alone.
            if reviewMergeOffered(live), nextAction != .reviewMerge {
                let armed = state.reviewMergeArmed == live.id
                // Arms; the pair under the header confirms (UI audit B2).
                Button(CardMerge.reviewMergeLabel(running: false, armed: false)) {
                    state.armReviewMerge(live.id)
                }
                .buttonStyle(.plain)
                .controlSize(.small)
                // Fix leads while a merge stands stopped (`CardActionWeight`).
                .foregroundStyle(armed ? Theme.attention
                    : (CardMerge.fixOffered(mergeState: live.mergeState,
                                            daemonOffers: live.mergeOffered,
                                            fixRunning: live.mergeFixRunning)
                       ? Theme.faint : Theme.phosphor))
                .clickable()
            } else if live.reviewMergeRunning {
                ReviewMergeRunning(card: live, ring: 12)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
            }
            if mergeOffered(live), nextAction != .merge {
                let armed = state.mergeArmed == live.id
                Button(CardMerge.mergeLabel(mergeState: live.mergeState, armed: false)) {
                    state.armMerge(live.id)
                }
                .buttonStyle(.plain)
                .controlSize(.small)
                .foregroundStyle(armed ? Theme.attention : Theme.faint)
                .clickable()
            } else if live.mergeState == "merging" {
                Text(CardMerge.mergeLabel(mergeState: "merging", armed: false))
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
            }
            if CardMerge.fixOffered(mergeState: live.mergeState,
                                    daemonOffers: live.mergeOffered,
                                    fixRunning: live.mergeFixRunning),
               nextAction != .fix {
                let armed = state.fixArmed == live.id
                Button(CardMerge.fixLabel(armed: false)) {
                    state.armFix(live.id)
                }
                .buttonStyle(.plain)
                .controlSize(.small)
                .foregroundStyle(armed ? Theme.attention : Theme.phosphor)
                .clickable()
            }
            if CardMerge.reviewOffered(column: live.column, branch: live.worktreeBranch,
                                       reviewRunning: live.reviewRunning,
                                       manualDue: live.needsManualCheck,
                                       daemonOffers: live.mergeOffered) {
                Button("Run review") {
                    state.disarm()
                    runReview(live)
                }
                .buttonStyle(.plain)
                .controlSize(.small)
                .foregroundStyle(Theme.faint)
                .clickable()
            }
        }
        .font(Theme.mono(11))
        // Confirmed and not yet picked up (`BoardState.verbPressed`).
        .disabled(state.verbPressed[live.id] != nil)
        .opacity(state.verbPressed[live.id] != nil ? 0.45 : 1)
    }

    private func merge(_ live: BoardCard) {
        PanelUsage.shared.cardVerb(.merge, via: .cardWindow, column: live.column, source: live.source)
        let tip = changes?.branchTip ?? ""
        state.sendVerb(live, client: client, { [client] in
            await client.boardMerge(live.id, expectedTip: tip)
        }, after: { await loadChanges() })
    }

    private func fixMerge(_ live: BoardCard) {
        PanelUsage.shared.cardVerb(.fix, via: .cardWindow, column: live.column, source: live.source)
        state.sendVerb(live, client: client) { [client] in
            await client.boardMergeFix(live.id)
        }
    }

    private func reviewAndMerge(_ live: BoardCard) {
        PanelUsage.shared.cardVerb(.reviewMerge, via: .cardWindow, column: live.column, source: live.source)
        state.sendVerb(live, client: client, { [client] in
            await client.boardReviewMerge(live.id)
        }, after: { await loadChanges() })
    }

    private func runReview(_ live: BoardCard) {
        PanelUsage.shared.cardVerb(.reviewRun, via: .cardWindow, column: live.column, source: live.source)
        state.sendVerb(live, client: client) { [client] in
            await client.boardReviewRun(live.id)
        }
    }

    /// CHANGES is drawn on a Done or ended card that remembers a branch.
    private func showsChanges(_ live: BoardCard) -> Bool {
        !live.worktreeBranch.isEmpty && (stage == .done || stage == .ended)
    }

    private var changesOpen: Bool {
        shownTab == .work
    }

    /// One request per open and per moment the page can go stale — never
    /// per frame, and never while the section is closed.
    private var changesFetchKey: String {
        guard changesOpen, let live else { return "closed" }
        return "\(live.id)-\(live.mergeState)-\(live.reviewVerdict)-\(live.reviewRunning)-\(live.reviewMergeRunning)"
    }

    private func loadChanges() async {
        guard changesOpen, !isComposer, let live, showsChanges(live) else {
            changes = nil
            changesFailed = false
            changeFile = nil
            changeDiff = nil
            changeLines = []
            return
        }
        if let report = await client.cardChanges(live.id) {
            changes = report
            changesFailed = false
        } else {
            changesFailed = changes == nil
        }
        changeFile = nil
        changeDiff = nil
        changeLines = []
    }

    private func openChange(_ index: Int) {
        guard let live, let tip = changes?.branchTip, !tip.isEmpty else { return }
        if changeFile == index {
            changeFile = nil
            changeDiff = nil
            changeLines = []
            return
        }
        changeFile = index
        changeDiff = nil
        changeLines = []
        if let report = changes, index >= 0, index < report.files.count {
            PanelAnalytics.track("card_change_opened", [
                "is_test": report.files[index].isTest,
                "position": min(index, 200),
                "tests": min(report.files.filter { $0.isTest }.count, 200)])
        }
        Task {
            let fetched = await client.cardChangeDiff(live.id, file: index, tip: tip)
            guard changeFile == index else { return }
            let diff = fetched ?? CardChangeDiff.unreadable
            changeLines = diff.available ? DiffNotes.lines(diff.text) : []
            changeDiff = diff
        }
    }

    /// The branch against the main line: commits, then files with their
    /// added and removed lines, a file's changes on a tap, the review's
    /// verdict and the three buttons. Every sentence is the daemon's or the
    /// rule's; this view composes none.
    @ViewBuilder
    private var changesSection: some View {
        if let live, showsChanges(live) {
            VStack(alignment: .leading, spacing: 6) {
                CardSectionTitle("CHANGES", tint: Theme.phosphor)
                if let report = changes {
                    changesBody(report)
                } else if changesFailed {
                    Text("Dark Army could not read this branch's changes.")
                        .font(.system(size: 12))
                        .foregroundStyle(Theme.attention)
                } else {
                    LoadingLine(text: "Reading the branch…",
                                font: .system(size: 12), color: Theme.muted)
                }
                if mergeControls(live) {
                    mergeVerbs(live)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder
    private func changesBody(_ report: CardChangesReport) -> some View {
        if !report.available {
            Text(report.reason)
                .font(.system(size: 12))
                .foregroundStyle(Theme.attention)
                .fixedSize(horizontal: false, vertical: true)
        } else {
            // The review's pull-request rubric, the daemon's words verbatim,
            // only while the verdict is for the branch as it stands.
            if report.review.current {
                ForEach(Array(report.review.rubricLines.enumerated()), id: \.offset) { pair in
                    Text(pair.element)
                        .font(.system(size: 12))
                        .foregroundStyle(Theme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                }
            }
            Text("\(report.ahead) ahead of \(report.trunk), \(report.behind) behind")
                .font(.system(size: 12))
                .foregroundStyle(Theme.muted)
            ForEach(report.commits) { commit in
                HStack(spacing: 8) {
                    Text(commit.sha8)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.muted)
                    Text(commit.subject)
                        .font(.system(size: 12))
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            if report.commitsTruncated {
                Text("· more commits than are listed")
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.subtle)
            }
            changeGroups(report)
            if report.filesTruncated {
                Text("· \(report.filesTotal) files changed, not all listed")
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.subtle)
            }
            lineNotesBar
            if !report.mergeOffered, !report.mergeRefusal.isEmpty {
                Text(report.mergeRefusal)
                    .font(.system(size: 11))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// Tests first under their own heading, everything else under a second;
    /// no tests says so once. Every row keeps its listing index.
    @ViewBuilder
    private func changeGroups(_ report: CardChangesReport) -> some View {
        let groups = CardChangeGroups.split(report.files)
        if !groups.tests.isEmpty {
            Text(CardChangeGroups.testsTitle(groups.tests.count))
                .font(Theme.mono(10))
                .foregroundStyle(Theme.muted)
            ForEach(groups.tests, id: \.index) { row in
                changeFileRow(row.index, row.file)
            }
            if !groups.rest.isEmpty {
                Text(CardChangeGroups.restTitle(groups.rest.count))
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.muted)
            }
        } else if !report.files.isEmpty {
            Text(CardChangeGroups.noTestsLine)
                .font(Theme.mono(10))
                .foregroundStyle(Theme.muted)
        }
        ForEach(groups.rest, id: \.index) { row in
            changeFileRow(row.index, row.file)
        }
    }

    @ViewBuilder
    private func changeFileRow(_ index: Int, _ file: CardChangeFile) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 8) {
                Text(file.path)
                    .font(Theme.mono(11))
                    .frame(maxWidth: .infinity, alignment: .leading)
                Text(file.binary ? "binary" : "+\(file.added) \u{2212}\(file.removed)")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.muted)
            }
            .contentShape(Rectangle())
            .onTapGesture { openChange(index) }
            .clickable()
            if changeFile == index {
                if let diff = changeDiff {
                    if diff.available {
                        ChangeDiffNotesView(
                            path: file.path, tip: changes?.branchTip ?? "",
                            lines: changeLines, notes: $lineNotes)
                        if diff.truncated {
                            Text("· cut short")
                                .font(.system(size: 10))
                                .foregroundStyle(Theme.subtle)
                        }
                    } else {
                        Text(diff.reason)
                            .font(.system(size: 11))
                            .foregroundStyle(Theme.attention)
                    }
                } else {
                    LoadingLine(text: "Reading that file…",
                                font: .system(size: 11), color: Theme.muted)
                }
            }
        }
    }

    /// The held notes' one button, under the file list, and the daemon's own
    /// words when it refuses. A success clears the notes and re-reads the
    /// thread, where the daemon says whether they were typed or are waiting.
    @ViewBuilder
    private var lineNotesBar: some View {
        if !lineNotes.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                Button(DiffNotes.buttonTitle(count: lineNotes.count)) { sendLineNotes() }
                    .buttonStyle(.plain)
                    .font(Theme.mono(11))
                    .foregroundStyle(lineNotesSending ? Theme.faint : Theme.phosphorBright)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .overlay(Rectangle().strokeBorder(Theme.phosphor, lineWidth: 1))
                    .disabled(lineNotesSending)
                    .clickable(!lineNotesSending)
                if !lineNotesRefusal.isEmpty {
                    Text(lineNotesRefusal)
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.attention)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    private func sendLineNotes() {
        guard let live, !lineNotes.isEmpty, !lineNotesSending else { return }
        let sentId = live.id
        let sent = lineNotes
        lineNotesSending = true
        lineNotesRefusal = ""
        Task { @MainActor in
            let result = await client.boardLineNotes(cardId: sentId, notes: sent)
            lineNotesSending = false
            // The window is reused: a swap already cleared the notes, and the
            // outcome belongs to the card it was sent for.
            guard state.editing == sentId else { return }
            if result.ok {
                lineNotes.removeAll { held in sent.contains(held) }
                await loadThread()
            } else {
                lineNotesRefusal = result.detail
            }
        }
    }

    /// Two-state segmented text control: Build (`""`) / Scout (`"scout"`).
    @ViewBuilder
    private var kindControl: some View {
        HStack(spacing: 0) {
            kindChip("Build", selected: editor.draft.kind != "scout") {
                editor.draft.kind = ""
            }
            kindChip("Scout", selected: editor.draft.kind == "scout") {
                editor.draft.kind = "scout"
            }
        }
        .font(Theme.mono(10))
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Kind")
    }

    private func kindChip(_ title: String, selected: Bool,
                          _ action: @escaping () -> Void) -> some View {
        Button(title, action: action)
            .buttonStyle(.plain)
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .foregroundStyle(selected ? Theme.phosphorBright : Theme.faint)
            .overlay(Rectangle().strokeBorder(
                selected ? Theme.phosphor : Theme.hair, lineWidth: 1))
            .accessibilityAddTraits(selected ? .isSelected : [])
            .clickable()
    }

    private func setStepModel(_ live: BoardCard, to model: String) {
        state.refusals[live.id] = ""
        if board.isLocal(model) {
            PanelAnalytics.track("local_model_chosen",
                                 ["surface": "goal_steps", "backend": "ollama"])
        }
        Task { @MainActor in
            let result = await client.boardStepModel(live.id, model: model)
            if !result.ok { state.refusals[live.id] = result.detail }
            await client.refresh()
        }
    }

    private func setWithPartner(_ live: BoardCard, on: Bool) {
        state.refusals[live.id] = ""
        Task { @MainActor in
            let result = await client.boardWithPartner(live.id, on: on)
            if !result.ok { state.refusals[live.id] = result.detail }
            await client.refresh()
        }
    }

    private func setStartWhenPlanned(_ live: BoardCard, on: Bool) {
        PanelUsage.shared.cardVerb(.startWhenPlanned, via: .cardWindow, column: live.column, source: live.source)
        state.refusals[live.id] = ""
        Task { @MainActor in
            let result = await client.boardStartWhenPlanned(live.id, on: on)
            if !result.ok { state.refusals[live.id] = result.detail }
            await client.refresh()
        }
    }

    @ViewBuilder
    private var planSection: some View {
        if let live, !live.planPath.isEmpty {
            VStack(alignment: .leading, spacing: 10) {
                CardSectionTitle("Plan")
                if let planText {
                    let split = PlanSplit.split(planText)
                    PlanDiagram(source: planText)
                    // The header lines only: a page cited deep in the plan
                    // adds no row.
                    PageCopyRow(text: PageCopyRules.headerLines(planText),
                                root: live.root, place: .plan, client: client)
                    // The plan flows in the tab's own scroll: no inner
                    // ScrollView, no fixed height, no box.
                    VStack(alignment: .leading, spacing: 10) {
                        DocumentProseView(source: split.summary, base: 13, reader: .plan)
                            .equatable()
                            .frame(maxWidth: .infinity, alignment: .leading)
                        if let detail = split.detail {
                            Button(action: { planDetailOpen.toggle() }) {
                                HStack(spacing: 6) {
                                    Image(systemName: "chevron.down")
                                        .font(.system(size: 8, weight: .semibold))
                                        .rotationEffect(.degrees(planDetailOpen ? 0 : -90))
                                        .foregroundStyle(Theme.faint)
                                    CardSectionTitle("TECHNICAL DETAIL", tint: Theme.phosphor)
                                    Spacer()
                                }
                            }
                            .buttonStyle(.plain)
                            .clickable()
                            .accessibilityLabel("Technical detail")
                            .accessibilityValue(planDetailOpen ? "shown" : "hidden")
                            if planDetailOpen {
                                DocumentProseView(source: detail, base: 13, reader: .plan)
                                    .equatable()
                                    .frame(maxWidth: .infinity, alignment: .leading)
                            }
                        }
                    }
                    HStack(spacing: 10) {
                        Button("Open in editor") { revealInEditor(live.planPath) }
                            .buttonStyle(.borderless)
                            .controlSize(.small)
                            .font(.system(size: 10))
                            .clickable()
                        approveControl(live)
                    }
                } else if planMissing {
                    Text("The plan file is not where the card says it is.")
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.attention)
                    Text(live.planPath)
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundStyle(Theme.muted)
                        .textSelection(.enabled)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    /// The scout's report, `planSection`'s twin and the reason a scout card
    /// exists: the rendered document, its path, Open in editor, and — on a
    /// Done scout — Promote, the one verb a report asks for. Before the
    /// scout has come back the section says so in a sentence, so the wait
    /// between Start and the attach reads as expected rather than as a miss
    /// (the 21 Sep 2026 "Before open report" complaint). Reads through
    /// `BoardDocuments.resolve` / `read` exactly as the plan does: one rule
    /// for "read a file a card points at safely".
    @ViewBuilder
    private var reportSection: some View {
        if let live, live.isScout {
            VStack(alignment: .leading, spacing: 6) {
                Text("Report")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                // The verdict the daemon stored at the attach, in full,
                // above the report — drawn even where the file has moved,
                // because the stored line is the point. `ScoutVerdictLine`
                // is the wording the tile and the phone share.
                if !live.reportPath.isEmpty,
                   let verdict = ScoutVerdictLine.text(
                       verdict: live.reportVerdict,
                       recommendation: live.reportRecommendation) {
                    Text(verdict)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.phosphor)
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                        .accessibilityLabel(ScoutVerdictLine.spoken(
                            verdict: live.reportVerdict,
                            recommendation: live.reportRecommendation))
                }
                if live.reportPath.isEmpty {
                    Text(live.column == BoardColumn.inProgress.rawValue
                         ? "Scouting — the report lands here when the investigation finishes."
                         : "No report yet — the scout writes one when it is started.")
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.muted)
                } else if let reportText {
                    ScrollView {
                        DocumentProseView(source: reportText, base: 11, reader: .cardReport)
                            .equatable()
                            .padding(8)
                    }
                    .frame(height: 240)
                    .overlay(Rectangle()
                        .strokeBorder(Theme.hair, lineWidth: 1))
                    HStack(spacing: 10) {
                        Button("Open in editor") { revealInEditor(live.reportPath) }
                            .buttonStyle(.borderless)
                            .controlSize(.small)
                            .font(.system(size: 10))
                            .clickable()
                        if canPromote(live) {
                            Button("Promote to a build card") { promote(live) }
                                .buttonStyle(.borderless)
                                .controlSize(.small)
                                .font(.system(size: 10))
                                .clickable()
                                .accessibilityLabel("Promote this report to a build card")
                        }
                        Text(BoardDocuments.display(live.reportPath, root: live.root))
                            .font(.system(size: 10, design: .monospaced))
                            .foregroundStyle(Theme.muted)
                            .textSelection(.enabled)
                    }
                } else if reportMissing {
                    Text("The report file is not where the card says it is.")
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.attention)
                    Text(live.reportPath)
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundStyle(Theme.muted)
                        .textSelection(.enabled)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    /// Through the daemon (`GET /api/manual-checks?path=`), never a file
    /// read on the main thread: the daemon's read is non-blocking and
    /// refuses a FIFO or a link, and it applies the same place and shape
    /// rule the press does, so "cannot be read" here is exactly "Passed /
    /// Failed would be refused".
    private func loadManualCheck() async {
        manualCheckText = nil
        manualCheckMissing = false
        manualCheckReason = ""
        manualCheckFetchFailed = false
        guard let live, !live.manualCheckPath.isEmpty else { return }
        let path = live.manualCheckPath
        let document = await client.manualCheckText(path: path)
        guard self.live?.manualCheckPath == path else { return }
        guard let document else {
            manualCheckFetchFailed = true
            return
        }
        if document.available {
            manualCheckText = document.text
        } else {
            manualCheckMissing = true
            manualCheckReason = document.reason
        }
    }

    private func loadReport() {
        reportText = nil
        reportMissing = false
        guard let live, !live.reportPath.isEmpty else { return }
        guard let resolved = BoardDocuments.resolve(live.reportPath,
                                                    root: live.root),
              let text = BoardDocuments.read(resolved) else {
            reportMissing = true
            return
        }
        reportText = text
    }

    private func loadPlan() {
        planDetailOpen = false
        planText = nil
        planMissing = false
        guard let live, !live.planPath.isEmpty else { return }
        guard let resolved = BoardDocuments.resolve(live.planPath,
                                                    root: live.root),
              let text = BoardDocuments.read(resolved) else {
            planMissing = true
            return
        }
        planText = text
        planDigest = Self.digest(text)
    }

    /// The approval control: absent on a daemon that does not take one (a
    /// version marker, never an inert button), and drawn as a statement
    /// rather than a button once this exact wording is the approved one.
    ///
    /// Approval is of a *version*, so it reads against the digest of the text
    /// on screen rather than against a flag — a plan edited after approval
    /// goes back to offering the button, which is the same fact the daemon's
    /// gate is about to state on the next Start.
    @ViewBuilder
    private func approveControl(_ live: BoardCard) -> some View {
        if !planDigest.isEmpty {
            if live.planApproved == planDigest {
                Text("approved")
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.phosphor)
            } else {
                Button(approving ? "Approving…" : "Approve this plan") {
                    approvePlan(live)
                }
                .buttonStyle(.borderless)
                .controlSize(.small)
                .font(.system(size: 10))
                .disabled(approving)
                .clickable()
            }
        }
    }

    private func approvePlan(_ live: BoardCard) {
        guard !approving, !planDigest.isEmpty else { return }
        approving = true
        state.refusals[live.id] = ""
        let digest = planDigest
        Task { @MainActor in
            let result = await client.approvePlan(
                cardId: live.id, planPath: live.planPath, digest: digest)
            approving = false
            if !result.ok { state.refusals[live.id] = result.detail }
            await client.refresh()
        }
    }

    /// SHA-256 of a plan's text as the daemon hashes it: the UTF-8 bytes,
    /// lowercase hex. `CryptoKit` rather than a hand-rolled digest — the two
    /// sides must agree exactly or every approval is refused.
    nonisolated static func digest(_ text: String) -> String {
        SHA256.hash(data: Data(text.utf8))
            .map { String(format: "%02x", $0) }.joined()
    }

    // MARK: - The documents a card points at

    /// **Following the plan the card names.** Nearly every card an agent writes
    /// says "implement the accepted plan at plans/…", and until now that string
    /// was a dead end: the path was on the card, the file was on the disk, and
    /// there was no way from one to the other short of retyping it into an
    /// editor. `BoardDocuments` finds the paths, checks they exist inside the
    /// card's own project, and this shows them.
    ///
    /// The panel reads the file **itself** rather than asking the daemon for it,
    /// and that is not a shortcut: the panel is an ordinary process running as
    /// the user, with exactly the user's own access to their own files. Adding
    /// an API route would mean a loopback endpoint that serves arbitrary file
    /// contents, which is a strictly larger thing than a window reading a file
    /// the person looking at it can already open in any editor.
    @ViewBuilder
    private var documents: some View {
        let paths = BoardDocuments.references(in: editor.draft.prompt + "\n"
                                              + editor.draft.summary,
                                              root: editor.draft.root)
        if !paths.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text("Referenced files")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                ForEach(paths, id: \.self) { path in
                    HStack(spacing: 8) {
                        Button {
                            openDocument(path)
                        } label: {
                            Text(BoardDocuments.display(path,
                                                        root: editor.draft.root))
                                .font(.system(size: 11, design: .monospaced))
                        }
                        .buttonStyle(.link)
                        .clickable()
                        Button("Open in editor") { revealInEditor(path) }
                            .buttonStyle(.borderless)
                            .controlSize(.small)
                            .font(.system(size: 10))
                            .clickable()
                        Spacer()
                    }
                    // Dragged onto a terminal or the chat, the row is the
                    // file, as from Finder.
                    .onDrag { PanelFileDrag.provider(for: path) }
                }
                if let openedPath {
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            Text(BoardDocuments.display(openedPath,
                                                        root: editor.draft.root))
                                .font(.system(size: 10, weight: .medium))
                                .foregroundStyle(Theme.muted)
                            Spacer()
                            Button("Close") { self.openedPath = nil }
                                .buttonStyle(.borderless)
                                .controlSize(.small)
                                .font(.system(size: 10))
                                .clickable()
                        }
                        ScrollView {
                            // A plan is written to be read, and everything else
                            // a card points at is source. See `Markdown.swift`.
                            if BoardDocuments.isMarkdown(openedPath) {
                                DocumentProseView(source: openedText, base: 11, reader: .cardReference)
                                    .equatable()
                                    .padding(8)
                            } else {
                                Text(openedText)
                                    .font(.system(size: 11, design: .monospaced))
                                    .textSelection(.enabled)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    .padding(8)
                            }
                        }
                        .frame(height: 240)
                        .overlay(Rectangle()
                            .strokeBorder(Theme.hair, lineWidth: 1))
                    }
                }
            }
        }
    }

    private func openDocument(_ path: String) {
        openedPath = path
        openedText = BoardDocuments.read(path)
            ?? "Dark Army could not read this file."
    }

    /// Hand the file to VS Code if it is installed, and to whatever the system
    /// would use otherwise. Not routed through the daemon: this is a
    /// document with no session in it.
    ///
    /// It posts `.panelDidJump` on success, because this press *is* the user
    /// sending their attention to the editor, and a panel left standing in
    /// front of the file it just opened is covering the answer. Success-gated
    /// for the sheet's own Jump's reason: a yield with no editor coming
    /// forward leaves neither window, which reads as a dropped press.
    private func revealInEditor(_ path: String) {
        let url = URL(fileURLWithPath: path)
        let code = URL(fileURLWithPath: "/Applications/Visual Studio Code.app")
        if FileManager.default.fileExists(atPath: code.path) {
            NSWorkspace.shared.open([url], withApplicationAt: code,
                                    configuration: NSWorkspace.OpenConfiguration()) { _, error in
                guard error == nil else { return }
                // The completion handler arrives on an arbitrary queue; cross
                // to the main thread explicitly rather than leaning on the
                // observer's own `queue: .main`.
                DispatchQueue.main.async {
                    NotificationCenter.default.post(name: .panelDidJump, object: nil)
                }
            }
        } else if NSWorkspace.shared.open(url) {
            NotificationCenter.default.post(name: .panelDidJump, object: nil)
        }
    }

    // MARK: - The session doing this card

    /// The assistant, if one is bound — identity and Jump only. Asking a
    /// question about the card is the thread below, not a one-way send at
    /// the session.
    /// The subject ladder, matching the card face's one-chip rule: the session
    /// doing the work first, the one refining it second, and the one that
    /// filed the card only while neither of the others exists. The author
    /// variant is drawn only when the author still resolves in the fleet, so
    /// every old card whose author is long gone adds no noise.
    @ViewBuilder
    private var sessionSection: some View {
        if let live, !live.sessionId.isEmpty {
            sessionDetails(for: live.sessionId,
                           heading: "The assistant on this card")
        } else if let live, live.refineState == "live",
                  !live.refineSessionId.isEmpty {
            sessionDetails(for: live.refineSessionId,
                           heading: "The session refining this card")
        } else if let live, live.isAgentAuthored,
                  agent(for: live.author) != nil {
            sessionDetails(for: live.author,
                           heading: "The session that added this card")
        }
    }

    @ViewBuilder
    private func sessionDetails(for sessionId: String, heading: String) -> some View {
        let found = agent(for: sessionId)
        VStack(alignment: .leading, spacing: 8) {
            Text(heading)
                .font(Theme.mono(11, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
            HStack(spacing: 8) {
                if let (row, bucket) = found {
                    Text(row.nickname.isEmpty
                         ? String(row.sessionId.prefix(8)) : row.nickname)
                        .font(.system(size: 12, weight: .medium))
                    StateMarkView(mark: AgentStateMark(bucket: bucket), size: 11)
                    Text(bucketLabel(row, bucket))
                        .font(.system(size: 11))
                        .foregroundStyle(AgentStateMark(bucket: bucket)
                            .map(StateMarkView.colour) ?? Theme.muted)
                    Spacer()
                    if row.isJumpable {
                        Button("Jump to it") { jump(row) }
                            .controlSize(.small)
                            .clickable()
                    }
                } else {
                    Text("session \(String(sessionId.prefix(8))) — "
                         + "the fleet no longer lists it")
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.muted)
                    Spacer()
                }
            }
        }
    }

    /// One request per open and per stage change, not per frame: a card
    /// that moved has a new moment to list.
    private var timelineFetchKey: String {
        "\(live?.id ?? "")-\(stage)-\(live?.runStepCount ?? 0)"
    }

    private var threadFetchKey: String {
        "\(live?.id ?? "")-\(live?.threadCount ?? 0)"
    }

    /// Re-fetched when the record changes, not on every frame: the headline
    /// on the snapshot carries the stamp of when Dark Army wrote it down, so the
    /// key moves exactly once per finished run.
    private var workRecordFetchKey: String {
        "\(live?.id ?? "")-\(live?.workRecord?.at ?? 0)"
    }

    private func loadWorkRecord() async {
        workRecord = nil
        openFile = nil
        fileDiff = nil
        guard !isComposer, let live else { return }
        // Absent on the card means there is nothing to fetch. Fetching anyway
        // would turn "no record" into a request per open for every card that
        // has never been run.
        guard live.workRecord != nil else { return }
        let id = live.id
        // Held answer first (`CardFetchHold`); a failed read keeps it. It is
        // keyed on the card *and* the run's stamp: a new run is a new record,
        // and the last run's is never drawn under this one's headline.
        let held = CardFetchHold.workRecordKey(id: id, at: live.workRecord?.at)
        workRecord = client.cardHold.workRecord.value(for: held)
        if let full = await client.boardCard(id)?.workRecordFull {
            client.cardHold.workRecord.store(full, for: held)
            if !Task.isCancelled { workRecord = full }
            return
        }
        // An older per-card reply carried no record; the dedicated route is
        // the fallback rather than a second normal path.
        if let fresh = await client.workRecordReport(id)?.record {
            client.cardHold.workRecord.store(fresh, for: held)
            if !Task.isCancelled { workRecord = fresh }
        }
    }

    private func openDiff(_ index: Int) {
        guard let live else { return }
        if openFile == index {
            openFile = nil
            fileDiff = nil
            return
        }
        openFile = index
        fileDiff = nil
        Task {
            let fetched = await client.workRecordDiff(live.id, file: index)
            guard openFile == index else { return }
            fileDiff = fetched
        }
    }

    /// What Dark Army observed the run do, under WHAT RAN.
    ///
    /// Every sentence here is the daemon's, drawn verbatim: the caption, the
    /// verdict line and the reason a file list is missing. This view composes
    /// no wording of its own about what happened — that rule is what keeps
    /// the Mac and the phone saying the same thing about the same record.
    @ViewBuilder
    private var workRecordSection: some View {
        if let live, live.workRecord != nil {
            VStack(alignment: .leading, spacing: 10) {
                CardSectionTitle("WHAT CHANGED", tint: Theme.phosphor)
                Text("Dark Army watched this run and wrote this down; nothing here is the assistant's own claim. The files are what changed in this project since the work started, which can include another agent working in the same folder.")
                    .font(Theme.Text.micro.prose())
                    .foregroundStyle(Theme.subtle)
                    .fixedSize(horizontal: false, vertical: true)
                if let record = workRecord {
                    workRecordBody(record)
                } else {
                    LoadingLine(text: "Dark Army is fetching what it wrote down…",
                                font: .system(size: 12), color: Theme.muted)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder
    private func workRecordBody(_ record: WorkRecord) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            if !verdictWords(record.verdict).isEmpty {
                Text(verdictWords(record.verdict))
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !record.report.isEmpty {
                // The report is somebody else's words: rendered through the
                // existing markdown copy with its link-stripping rule intact,
                // never parsed and never used to decide anything. Each
                // labelled line (**Asked:**, **Changed:** …) is its own block.
                VStack(alignment: .leading, spacing: 6) {
                    workRecordLabel("Report")
                    DocumentProseView(source: CardText.separated(record.report), base: 13,
                                      reader: .cardWork)
                        .equatable()
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            Text(WorkRecordFormat.summary(record))
                .font(Theme.Text.body.prose())
                .foregroundStyle(record.filesAvailable
                                 ? Theme.muted : Theme.attention)
                .fixedSize(horizontal: false, vertical: true)
            // What the shunt helper did — the daemon's own sentence
            // (`shuntWords`), drawn only where something was delegated.
            if record.shuntDelegations > 0 && !record.shuntWords.isEmpty {
                Text(record.shuntWords)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // What the partner did, apart from the helper's line: the
            // daemon's sentence, drawn only where a hand-off ran.
            if record.partnerHandoffs > 0 && !record.partnerWords.isEmpty {
                Text(record.partnerWords)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // Which procedure rules the run kept: the daemon's sentence,
            // one quiet line, absent for a run that was not checked.
            if !record.procedureWords.isEmpty {
                Text(record.procedureWords)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !record.files.isEmpty {
                VStack(alignment: .leading, spacing: 0) {
                    workRecordLabel("Files changed")
                        .padding(.bottom, 6)
                    ForEach(Array(record.files.enumerated()), id: \.offset) { pair in
                        if pair.offset > 0 {
                            Rectangle().fill(Theme.hair).frame(height: 1)
                        }
                        workRecordFileRow(pair.offset, pair.element)
                            .padding(.vertical, 5)
                    }
                }
            }
        }
    }

    private func workRecordLabel(_ text: String) -> some View {
        Text(text)
            .font(Theme.Text.meta.prose(.semibold))
            .foregroundStyle(Theme.dim)
    }

    @ViewBuilder
    private func workRecordFileRow(_ index: Int, _ file: WorkRecordFile) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                // The whole path, wrapped rather than clipped; the counts
                // keep one right-aligned column.
                Text(file.path)
                    .font(Theme.mono(11))
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Text(WorkRecordFormat.counts(file))
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.muted)
                    .lineLimit(1)
                    .fixedSize()
                    .frame(minWidth: 72, alignment: .trailing)
            }
            .contentShape(Rectangle())
            .onTapGesture { openDiff(index) }
            .clickable()
            if openFile == index {
                if let diff = fileDiff {
                    if diff.available {
                        // A diff is not markdown. Plain monospaced text, and
                        // its own horizontal scroll so a long line never makes
                        // the sheet scroll sideways.
                        ScrollView(.horizontal) {
                            Text(diff.text)
                                .font(Theme.mono(10))
                                .textSelection(.enabled)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .frame(maxHeight: 320)
                        if diff.truncated {
                            Text("· cut short")
                                .font(.system(size: 10))
                                .foregroundStyle(Theme.subtle)
                        }
                    } else {
                        Text(diff.reason)
                            .font(.system(size: 11))
                            .foregroundStyle(Theme.attention)
                    }
                } else {
                    LoadingLine(text: "Reading that file…",
                                font: .system(size: 11), color: Theme.muted)
                }
            }
        }
    }

    /// The daemon's own sentence for a verdict. Kept here rather than fetched
    /// so an older daemon's record still reads as words; a verdict this build
    /// does not know draws **nothing** rather than an invented line.
    private func verdictWords(_ verdict: String) -> String {
        switch verdict {
        case "closed": return "The assistant said it had finished this card."
        case "manual": return "The assistant left a check for somebody to do by hand."
        case "quiet": return "The run ended without the assistant saying anything."
        default: return ""
        }
    }

    /// Direct when the bound row is a live claude channel; otherwise a helper.
    private var asksViaConsultant: Bool {
        guard let live, live.linkState == "live", !live.sessionId.isEmpty,
              let (row, _) = agent(for: live.sessionId), row.channel,
              row.provider.isEmpty || row.provider == "claude"
        else { return true }
        return false
    }

    private var askLabel: String {
        asksViaConsultant ? "Ask — starts a helper session" : "Ask"
    }

    /// Whether this corner of the sheet is the *message* box rather than the
    /// *ask* box: an assistant is working this card right now, and the daemon
    /// says it could type at it on this card's behalf.
    ///
    /// Every term is the daemon's own answer, re-checked at the press. The
    /// last is the version marker, so against an older daemon the button is
    /// absent rather than drawn and refused.
    private var messagesTerminal: Bool {
        guard let live, live.linkState == "live", !live.sessionId.isEmpty,
              let (row, _) = agent(for: live.sessionId), row.canMessage
        else { return false }
        return true
    }

    @ViewBuilder
    private var threadSection: some View {
        if live != nil {
            VStack(alignment: .leading, spacing: 8) {
                // The heading names what this row draws: the thread alone
                // while the band above owns the message box on a running
                // card, the box's own sentence where it is drawn here.
                Text(messagesTerminal
                     ? (nextAction == .reply
                        ? "Messages"
                        : "Send a message to the session working this card")
                     : "Ask about this card")
                    .font(Theme.Text.body.prose(.semibold))
                    .foregroundStyle(Theme.phosphor)
                ForEach(thread) { msg in
                    threadRow(msg)
                }
                if !sendNote.isEmpty, nextAction != .reply {
                    Text(sendNote)
                        .font(.system(size: 10))
                        .foregroundStyle(Theme.muted)
                }
                if messagesTerminal {
                    // The band draws the box while the card is being
                    // worked; here it stays for a stage the band leads
                    // with something else.
                    if nextAction != .reply {
                        messageBox
                    }
                } else if asksViaConsultant && !board.dispatchEnabled {
                    Text("Dark Army may not start sessions, so there is no way "
                         + "to ask this card right now.")
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.muted)
                } else {
                    HStack(spacing: 8) {
                        TextField("Ask a question about this card",
                                  text: $message, axis: .vertical)
                            .wrappingBox(lines: 1...5)
                            .font(.system(size: 12))
                            .focused($messageFocused)
                            .onSubmit { ask() }
                        if feed.dictation.available {
                            DictateButton(focus: { messageFocused = true })
                        }
                        Button(askLabel) { ask() }
                            .clickable()
                            .controlSize(.small)
                            .disabled(sending || message.trimmingCharacters(
                                in: .whitespacesAndNewlines).isEmpty)
                    }
                    // The third of the three strings that have to move
                    // together — heading, button, caption. Two different acts
                    // share this corner of the sheet, so each says which one
                    // it is doing rather than leaving it to be inferred.
                    Text(asksViaConsultant
                         ? "Answered by a helper session, not by whoever is "
                           + "working this card."
                         : "Sent down this session's own channel, for it to "
                           + "read between turns.")
                        .font(.system(size: 10))
                        .foregroundStyle(Theme.muted)
                }
            }
        }
    }

    /// The message box: a disclosure button, then a single-line field with
    /// Send and Cancel. Single-line on purpose — the daemon refuses a message
    /// containing a line break, because `sendText` ends in a newline and the
    /// tail of a two-line message would be typed at a prompt that had already
    /// moved on.
    @ViewBuilder
    private var messageBox: some View {
        if messageOpen {
            HStack(spacing: 8) {
                TextField("Say something to this assistant",
                          text: $message, axis: .vertical)
                    .wrappingBox(lines: 1...5)
                    .font(.system(size: 12))
                    .focused($messageFocused)
                    .onSubmit { sendToTerminal() }
                    // Asked for here rather than in the disclosure button's
                    // action: at the moment of the press the field does not
                    // exist yet, so AppKit drops the focus request and the box
                    // opens with no first responder.
                    .onAppear { messageFocused = true }
                if feed.dictation.available {
                    DictateButton(focus: { messageFocused = true })
                }
                Button("Send") { sendToTerminal() }
                    .clickable()
                    .controlSize(.small)
                    .disabled(sending || message.trimmingCharacters(
                        in: .whitespacesAndNewlines).isEmpty)
                Button("Cancel") {
                    message = ""
                    sendNote = ""
                    messageOpen = false
                }
                .clickable()
                .controlSize(.small)
            }
            Text("Typed straight onto that terminal's input line — the same "
                 + "as typing it there yourself.")
                .font(.system(size: 10))
                .foregroundStyle(Theme.muted)
        } else {
            Button("Send a message") {
                sendNote = ""
                messageOpen = true
            }
            .clickable()
            .controlSize(.small)
            Text("Typed straight onto that terminal's input line — the same "
                 + "as typing it there yourself.")
                .font(.system(size: 10))
                .foregroundStyle(Theme.muted)
        }
    }

    /// One message as a quiet card: a header (who, which kind, when), then
    /// the words. A reply's `Key: value` lines read as label and value and
    /// the rest through the shared `MarkdownText`; a question is the
    /// person's own words, drawn plain.
    @ViewBuilder
    private func threadRow(_ msg: CardMessage) -> some View {
        // A goal's thread (`daemon_goal_thread.py`): a post draws its writer's
        // face and the daemon's own words about who it woke. A held wake's
        // note (`kind == "note"`) takes the muted branch below, and an older
        // panel draws every one of these as that plain muted text.
        if GoalThreadRule.isPost(via: msg.via, kind: msg.kind) {
            goalPostRow(msg)
        } else if msg.kind == "question" || msg.kind == "answer" {
            let asked = msg.kind == "question"
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(asked ? "You"
                         : (msg.authorName.isEmpty ? msg.author : msg.authorName))
                        .font(Theme.Text.meta.prose(.semibold))
                        .foregroundStyle(asked ? Theme.text : Theme.phosphor)
                    Text(asked ? "asked" : "replied")
                        .font(Theme.Text.meta.prose())
                        .foregroundStyle(Theme.muted)
                    Spacer(minLength: 8)
                    if msg.createdAt > 0 {
                        Text(Date(timeIntervalSince1970: msg.createdAt),
                             format: .dateTime.month(.abbreviated).day().hour().minute())
                            .font(Theme.Text.micro.prose())
                            .foregroundStyle(Theme.subtle)
                    }
                }
                if asked {
                    Text(msg.text)
                        .font(Theme.Text.body.prose())
                        .foregroundStyle(Theme.text)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    messageBody(msg.text)
                }
                // Which of the two acts this was. An older daemon writes
                // no `terminal` via and falls straight past this.
                if asked, msg.via == "terminal" {
                    Text("typed into the session's terminal")
                        .font(Theme.Text.micro.prose())
                        .foregroundStyle(Theme.muted)
                }
                if !asked, msg.via == "consultant" {
                    Text(consultantCaption)
                        .font(Theme.Text.micro.prose())
                        .foregroundStyle(Theme.muted)
                }
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 8)
                .fill(asked ? Theme.hair.opacity(0.5) : Theme.card))
            .overlay(alignment: .leading) {
                Rectangle().fill(asked ? Theme.subtle : Theme.phosphor)
                    .frame(width: 2)
            }
        } else {
            Text(msg.text)
                .font(Theme.Text.meta.prose())
                .foregroundStyle(Theme.muted)
        }
    }

    /// One post on a goal card's thread: the writer's face and name, "posted",
    /// the time, the words, and the daemon's `delivery` line verbatim under
    /// them (who it woke, who it only told).
    @ViewBuilder
    private func goalPostRow(_ msg: CardMessage) -> some View {
        let isPerson = GoalThreadRule.isPerson(author: msg.author)
        let name = GoalThreadRule.name(author: msg.author,
                                       authorName: msg.authorName)
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .center, spacing: 6) {
                if !isPerson {
                    AvatarView(character: Cast.character(forNickname: name),
                               state: .sleep, size: 20)
                }
                Text(name)
                    .font(Theme.Text.meta.prose(.semibold))
                    .foregroundStyle(isPerson ? Theme.text : Theme.phosphor)
                Text(GoalThreadRule.verb)
                    .font(Theme.Text.meta.prose())
                    .foregroundStyle(Theme.muted)
                Spacer(minLength: 8)
                if msg.createdAt > 0 {
                    Text(Date(timeIntervalSince1970: msg.createdAt),
                         format: .dateTime.month(.abbreviated).day().hour().minute())
                        .font(Theme.Text.micro.prose())
                        .foregroundStyle(Theme.subtle)
                }
            }
            messageBody(msg.text)
            if !msg.delivery.isEmpty {
                Text(msg.delivery)
                    .font(Theme.Text.micro.prose())
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 8).fill(Theme.card))
        .overlay(alignment: .leading) {
            Rectangle().fill(isPerson ? Theme.subtle : Theme.phosphor)
                .frame(width: 2)
        }
    }

    @ViewBuilder
    private func messageBody(_ text: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(Array(CardText.parts(text).enumerated()), id: \.offset) { item in
                switch item.element {
                case .fields(let fields):
                    VStack(alignment: .leading, spacing: 4) {
                        ForEach(Array(fields.enumerated()), id: \.offset) { f in
                            HStack(alignment: .firstTextBaseline, spacing: 10) {
                                Text(f.element.label)
                                    .font(Theme.Text.meta.prose(.semibold))
                                    .foregroundStyle(Theme.dim)
                                    .frame(width: 76, alignment: .leading)
                                Text(Markdown.inline(f.element.value))
                                    .font(Theme.Text.body.prose())
                                    .foregroundStyle(Theme.text)
                                    .textSelection(.enabled)
                                    .fixedSize(horizontal: false, vertical: true)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                            }
                        }
                    }
                case .markdown(let md):
                    MarkdownText(source: md, base: 13)
                        .equatable()
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
    }

    private var consultantCaption: String {
        let hadSession = !(live?.sessionId ?? "").isEmpty
        return hadSession
            ? "answered by a new session — not the one that did the work"
            : "answered by a helper session"
    }

    private func bucketLabel(_ row: Agent, _ bucket: String) -> String {
        switch bucket {
        case "running", "waiting", "sleeping":
            return AgentStateMark(bucket: bucket)?.word ?? "idle"
        default: return row.alive == true ? "quiet" : "finished"
        }
    }

    private func agent(for sessionId: String) -> (Agent, String)? {
        feed.row(session: sessionId)
    }

    /// The header's Chat and Terminal.
    private func openSession(_ live: BoardCard, _ kind: CardSessionLinks.Link.Kind) {
        let actions = BoardCardActions(state: state, client: client)
        guard let row = kind == .chat ? actions.sessionRow(live) : actions.jumpRow(live)
        else { return }
        if kind == .terminal {
            PanelUsage.shared.sessionVerb(.jump)
            guard row.ownTerminal else { jump(row); return }
        }
        NotificationCenter.default.post(name: .panelShowSession, object: row.sessionId,
                                        userInfo: CardSessionLinks.userInfo(kind))
        CardSessionButtons.frontMainWindow()
    }

    private func jump(_ row: Agent) {
        sendNote = ""
        if row.ownTerminal {
            NotificationCenter.default.post(
                name: .panelShowSession, object: row.sessionId,
                userInfo: ["terminal": true])
            return
        }
        Task { @MainActor in
            let result = await client.act("reveal_session", session: row.sessionId)
            if result.ok {
                NotificationCenter.default.post(name: .panelDidJump, object: nil)
            } else {
                // Same surface Send already uses. Parking a 409 on the card
                // behind this sheet is a mute press — the sheet is what the
                // person is looking at.
                sendNote = result.detail.isEmpty
                    ? "No terminal to jump to."
                    : result.detail
            }
        }
    }

    private func ask() {
        let text = message.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let live, !text.isEmpty else { return }
        sending = true
        sendNote = ""
        PanelUsage.shared.cardVerb(.ask, via: .cardWindow, column: live.column, source: live.source)
        Task { @MainActor in
            let result = await client.boardAsk(cardId: live.id, text: text)
            sending = false
            if result.ok {
                message = ""
                sendNote = asksViaConsultant
                    ? "Asked — a helper session is starting."
                    : "Asked."
            } else {
                sendNote = result.detail
            }
        }
    }

    /// `ask()`'s shape exactly, and a different verb. On a refusal the typed
    /// text is left alone — every one of the daemon's seven refusals is
    /// something the person can fix by editing what they wrote or by waiting,
    /// and clearing the field would make them type it again.
    private func sendToTerminal() {
        let text = message.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let live, !text.isEmpty else { return }
        let sentId = live.id
        sending = true
        sendNote = ""
        PanelUsage.shared.cardVerb(.message, via: .cardWindow, column: live.column, source: live.source)
        Task { @MainActor in
            let result = await client.boardMessage(cardId: sentId, text: text)
            sending = false
            // The window is reused, so the person may have swapped to another
            // card while this was on the wire — and the swap already cleared
            // the box (`.onChange(of: live?.id)`). Writing the outcome now
            // would draw "Sent." on card B for a message typed into card A's
            // terminal. `sending` is released above the guard: it gates card
            // B's Send button too, and this send really has finished.
            //
            // Asked of `state.editing` rather than of `live`: `state` is the
            // one shared reference this window follows, while `card` — and so
            // `live` — is a `let` on a struct the swap replaces, so the `self`
            // this closure captured would still name card A for ever.
            guard state.editing == sentId else { return }
            if result.ok {
                message = ""
                messageOpen = false
                sendNote = "Sent."
                await loadThread()
            } else {
                sendNote = result.detail
            }
        }
    }

    private func loadThread() async {
        guard let live, !isComposer else { return }
        let id = live.id
        // Held thread for this card first, so a swap never shows the last
        // card's messages and a reopen never flashes empty.
        thread = client.cardHold.thread.value(for: id) ?? []
        if let full = await client.boardCard(id) {
            client.cardHold.thread.store(full.messages, for: id)
            if !Task.isCancelled { thread = full.messages }
        }
    }

    private func loadRunRecord() async {
        runReport = nil
        runFetchFailed = false
        guard !isComposer, let sid = live?.sessionId, !sid.isEmpty else { return }
        // Held answer first (`CardFetchHold`); a failed read keeps it and
        // says nothing was lost.
        let held = client.cardHold.runRecord.value(for: sid)
        runReport = held
        if let report = await client.sessionRecord(sid) {
            client.cardHold.runRecord.store(report, for: sid)
            if !Task.isCancelled { runReport = report }
        } else if held == nil {
            runFetchFailed = true
        }
    }

    // MARK: - The queue

    /// Where this card sits in its project's pipeline, and the one way out.
    ///
    /// Unarmed, unlike Delete and Stop and Wrap up: taking a card out of the
    /// queue destroys nothing and the undo is pressing Start again. An arm on
    /// a reversible verb teaches people to press twice, which is what makes
    /// the arms on the irreversible ones stop working.
    ///
    /// What the card is waiting for is Dark Army's own sentence, through
    /// `BoardCard.queuedLine(autostart:)` — the one wording, shared with the
    /// tile, so the window and the board cannot say different things.
    @ViewBuilder
    private var queueSection: some View {
        if let live, live.isQueued {
            VStack(alignment: .leading, spacing: 6) {
                Divider()
                CardSectionTitle("QUEUED", tint: Theme.muted)
                HStack(spacing: 10) {
                    Text(live.queuedLine(autostart: board.autostartEnabled))
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 8)
                    Button("Take out of the queue") { unqueue(live.id) }
                        .controlSize(.small)
                        .clickable()
                }
            }
        }
    }

    /// The cards this one waits on, one row each — the title, the daemon's
    /// met bit as a word, and ✕ to stop waiting on it — then the daemon's
    /// Unblocks line verbatim, then **Add…**: this project's other cards
    /// that are not Done and not already listed. Every change writes the
    /// whole list through `setDependencies`; the daemon refuses a loop, a
    /// self-wait and another project in words, drawn on the refusal line.
    @ViewBuilder
    private var dependenciesSection: some View {
        if let live {
            VStack(alignment: .leading, spacing: 6) {
                Divider()
                CardSectionTitle(CardSections.Section.dependencies.rawValue, tint: Theme.muted)
                DependencyEditor(
                    selected: Binding(
                        get: { live.linkedIds.joined(separator: "\n") },
                        set: { setDependencies(live, BoardCard.stages($0)) }),
                    root: live.root, cards: board.cards, selfId: live.id,
                    resolved: live.dependencies,
                    canAdd: live.column != "done",
                    onOpen: { id in
                        guard let card = board.cards.first(where: { $0.id == id })
                        else { return }
                        state.openEditor(card, client: client)
                    },
                    canOpen: editedFields.isEmpty)
                if !live.dependentsLine.isEmpty {
                    Text(live.dependentsLine)
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if live.dependencies.isEmpty, live.dependents.isEmpty,
                   live.column == "done" || dependencyChoices(live).isEmpty {
                    Text("Waits on nothing.")
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.muted)
                }
            }
        }
    }

    /// What **Add…** offers: this project's other cards, none in Done, none
    /// already listed, and nothing once the list holds the store's eight.
    private func dependencyChoices(_ live: BoardCard) -> [BoardCard] {
        BoardCard.dependencyChoices(for: live, in: board.cards)
    }

    /// Write this card's whole dependency list — `setTool`'s route exactly:
    /// `board_update` through `outcomeWrite`, guarded at the draft's own
    /// revision, the draft then brought up to date from the reply so the
    /// next Save is not refused as somebody else's change. The ids ride as
    /// one newline-joined string, the store's own shape.
    private func setDependencies(_ live: BoardCard, _ ids: [String]) {
        state.disarm()
        Task { @MainActor in
            // `blocked_by` is not among the Mac's stated fields, so a
            // refusal here can never merge (the editor was seeded with no
            // copy of it). No `mergedResend` either: it would only count a
            // `collided` merge that was never possible.
            let result = await client.outcomeWrite(
                action: "board_update", cardId: live.id,
                fields: ["blocked_by": ids.joined(separator: "\n"),
                         "expected_revision": String(editor.draft.revision)])
            await client.refresh()
            guard state.editing == live.id else { return }
            state.refusals[live.id] = result.ok ? "" : result.detail
            if result.isCardChangedRefusal {
                cardChangedAt = result.currentRevision
                return
            }
            guard result.ok else { return }
            if let revision = result.cardRevision {
                editor.draft.revision = revision
            }
            cardChangedAt = nil
        }
    }

    private func unqueue(_ id: String) {
        PanelUsage.shared.cardVerb(.unqueue, via: .cardWindow, column: live?.column, source: live?.source ?? "")
        Task { @MainActor in
            let result = await client.boardUnqueue(id)
            if !result.ok { state.refusals[id] = result.detail }
            await client.refresh()
        }
    }

    /// The hand-check the session that did the work handed back, and the one
    /// press that ends it.
    ///
    /// Unarmed, `queueSection`'s reason: the person pressing this has just
    /// done the chore, and an arm on a verb that follows a chore teaches
    /// people to press twice — which is what makes the arms on Delete and Stop
    /// stop working. It does destroy a note, and the undo is that the session
    /// can say it again.
    ///
    /// Above the danger zone rather than below it: this is the reason the
    /// sheet was opened on a flagged card, and Delete stays last on every
    /// surface that offers it.
    /// The unconditional flag deliberately, never the card's `manualCheckDue`:
    /// the card and the rail hide the line while the assistant is working,
    /// but a person who opened the detail may read and clear a stale note at
    /// any time. The undo is the same one the button already has — the
    /// session can say it again.
    @ViewBuilder
    private var manualCheckSection: some View {
        if let live, live.needsManualCheck {
            VStack(alignment: .leading, spacing: 6) {
                Divider()
                CardSectionTitle("MANUAL CHECK NEEDED", tint: Theme.amber)
                // As written, verbatim and unparsed. The steps are somebody's
                // sentences about their own work — numbering them again here,
                // or reflowing them into a list, would be this view inventing
                // structure it cannot know is there.
                Text(live.manualSteps)
                    .font(.system(size: 11))
                    .foregroundStyle(Theme.muted)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                if !live.manualCheckPath.isEmpty && !manualCheckMissing {
                    manualCheckFile(live)
                } else {
                    if !live.manualCheckPath.isEmpty {
                        // The file the card names cannot be served any
                        // more, so Passed / Failed would be refused: say
                        // why, and offer Mark checked instead.
                        Text(manualCheckReason.isEmpty
                             ? "The check file cannot be read."
                             : "The check file cannot be read — \(manualCheckReason).")
                            .font(.system(size: 11))
                            .foregroundStyle(Theme.attention)
                            .textSelection(.enabled)
                    }
                    manualClearRow(live)
                }
            }
        }
    }

    /// The one-way question a session parked on this card, at the top of the
    /// card: the question as written (selectable, unparsed), a multi-line
    /// field and **Answer** — one press, disabled while the field is empty.
    /// Once answered the section reads "You answered: …" dimmed, with no
    /// field. The press carries the question it drew, so an answer to a
    /// question that has since changed is refused rather than misapplied.
    /// Answering starts nothing: the person still presses Start. An answer the
    /// daemon says did not arrive carries its sentence and a quiet Send again.
    @ViewBuilder
    private var decisionSection: some View {
        if let live, !live.decisionQuestion.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Divider()
                CardSectionTitle(live.decisionDue ? "DECISION NEEDED" : "DECISION",
                                 tint: live.decisionDue ? Theme.amber : Theme.dim)
                if live.decisionDue, let choices = live.decisionChoices {
                    decisionWords(choices.question)
                    if choices.more && choices.risky {
                        // What would be lost is never left folded away.
                        decisionWords(live.decisionQuestion)
                    } else if choices.more {
                        DisclosureGroup("Read all of it") {
                            decisionWords(live.decisionQuestion)
                        }
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.dim)
                    }
                    decisionButtons(choices, of: live)
                } else {
                    decisionWords(live.decisionQuestion)
                }
                if live.decisionDue {
                    TextEditor(text: $decisionDraft)
                        .font(.system(size: 12))
                        .frame(height: 56)
                        .scrollContentBackground(.hidden)
                        .padding(4)
                        .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
                        .accessibilityLabel("Your answer")
                    HStack(spacing: 10) {
                        Button("Answer") { answerDecision(live) }
                            .buttonStyle(AlarmOutline(variant: nextAction == .answer ? .primary : .quiet))
                            .controlSize(.small)
                            .disabled(decisionSending
                                      || decisionDraft.trimmingCharacters(
                                          in: .whitespacesAndNewlines).isEmpty)
                            .clickable()
                        Text("Starts nothing — press Start when you are ready.")
                            .font(.system(size: 10))
                            .foregroundStyle(Theme.muted)
                        Spacer()
                    }
                } else if !live.decisionAnswer.isEmpty {
                    Text("You answered: \(live.decisionAnswer)")
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.dim)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                    if !live.decisionUndelivered.isEmpty {
                        Text(live.decisionUndelivered)
                            .font(.system(size: 11))
                            .foregroundStyle(Theme.amber)
                            .textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true)
                        Button("Send again") { resendDecision(live) }
                            .buttonStyle(AlarmOutline(variant: .quiet))
                            .controlSize(.small)
                            .disabled(decisionSending)
                            .clickable()
                    }
                }
            }
            .lookAsk($decisionAsk)
        }
    }

    private func decisionWords(_ words: String) -> some View {
        Text(words)
            .font(.system(size: 12))
            .foregroundStyle(Theme.text)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// One button for each choice, the recommended one first. The press
    /// answers the question these buttons were drawn under.
    private func decisionButtons(_ choices: DecisionChoices,
                                 of drawn: BoardCard) -> some View {
        let options = choices.options.enumerated().map { index, choice in
            LookOption(id: String(index), label: choice.label,
                       detail: choice.detail, recommended: index == 0)
        }
        return VStack(spacing: 6) {
            ForEach(Array(options.enumerated()), id: \.element.id) { index, option in
                LookOptionButton(option: option,
                                 look: LookOptionButton.look(of: option, in: options,
                                                             chosen: nil),
                                 number: index + 1, keyed: false) {
                    choose(choices.options[index].answer, of: drawn,
                           risky: choices.risky)
                }
            }
        }
    }

    private func choose(_ words: String, of drawn: BoardCard, risky: Bool) {
        let actions = BoardCardActions(state: state, client: client)
        let act = { actions.answer(drawn, words: words) }
        guard risky else { return act() }
        decisionAsk = LookAsk(id: "risky-answer", title: "Send this answer?",
                              detail: words, act: "Send", keep: "Not yet",
                              perform: act)
    }

    private func resendDecision(_ live: BoardCard) {
        let id = live.id
        let question = live.decisionQuestion
        let answer = live.decisionAnswer
        decisionSending = true
        state.refusals[id] = ""
        Task { @MainActor in
            let result = await client.resendDecision(
                cardId: id, answer: answer, expectedQuestion: question)
            decisionSending = false
            if !result.ok { state.refusals[id] = result.detail }
            await client.refresh()
        }
    }

    private func answerDecision(_ live: BoardCard) {
        let id = live.id
        let question = live.decisionQuestion
        let answer = decisionDraft
        // The typed words win over a choice still waiting out its Undo.
        BoardCardActions(state: state, client: client).dropHeldAnswer(id)
        decisionSending = true
        Task { @MainActor in
            let result = await client.answerDecision(
                cardId: id, answer: answer, expectedQuestion: question)
            decisionSending = false
            if result.ok {
                decisionDraft = ""
                state.refusals[id] = ""
            } else {
                state.refusals[id] = result.detail
            }
            await client.refresh()
        }
    }

    @ViewBuilder
    private func manualClearRow(_ live: BoardCard) -> some View {
        if nextAction != .markChecked {
                    // The band draws the press on the manual-check stage;
                    // this copy is for a stale note read at any other stage.
                    HStack(spacing: 10) {
                        Button("Mark checked") { clearManual(live.id) }
                            .controlSize(.small)
                            .clickable()
                        Text("Clears the badge. The card does not move.")
                            .font(.system(size: 10))
                            .foregroundStyle(Theme.muted)
                        Spacer()
                    }
        }
    }

    /// The check file under the card's manual-check section: the document
    /// (`reportSection`'s frame), Open in editor, Open in Checks, and
    /// unarmed **Passed** / **Failed** with a one-line note. The daemon
    /// writes the outcome into the file and clears this card's steps.
    @ViewBuilder
    private func manualCheckFile(_ live: BoardCard) -> some View {
        if let manualCheckText {
            ScrollView {
                DocumentProseView(source: manualCheckText, base: 11, reader: .cardCheck)
                    .equatable()
                    .padding(8)
            }
            .frame(height: 200)
            .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
        } else if manualCheckFetchFailed {
            Text(ManualCheckRules.fetchFailedLine)
                .font(.system(size: 11))
                .foregroundStyle(Theme.attention)
        }
        HStack(spacing: 10) {
            ManualCheckButton(action: { revealInEditor(live.manualCheckPath) }) {
                Text("Open in editor").font(.system(size: 10))
            }
            ManualCheckButton(action: {
                state.onOpenManualCheck?(live.manualCheckPath)
            }) {
                Text("Open in Checks").font(.system(size: 10))
            }
            Text(BoardDocuments.display(live.manualCheckPath, root: live.root))
                .font(.system(size: 10, design: .monospaced))
                .foregroundStyle(Theme.muted)
                .textSelection(.enabled)
        }
        HStack(spacing: 10) {
            TextField("note (optional)", text: $manualNote, axis: .vertical)
                .wrappingBox(lines: 1...4)
                .controlSize(.small)
                .font(.system(size: 11))
            ManualCheckButton(action: { recordManual(live, status: "passed") }) {
                Text("Passed")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
            }
            .disabled(manualRecording || manualCheckLoading)
            ManualCheckButton(action: { recordManual(live, status: "failed") }) {
                Text("Failed")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(Theme.alarm)
            }
            .disabled(manualRecording || manualCheckLoading)
        }
    }

    /// The check file is still on its way: an outcome must not be recorded
    /// against steps the person has not been shown yet.
    private var manualCheckLoading: Bool {
        manualCheckText == nil && !manualCheckFetchFailed
    }

    private func recordManual(_ live: BoardCard, status: String) {
        let path = live.manualCheckPath
        let note = ManualCheckRules.clampedNote(manualNote)
        manualRecording = true
        PanelUsage.shared.cardVerb(status == "passed" ? .manualPassed : .manualFailed,
                                   via: .cardWindow, column: live.column,
                                   source: live.source)
        Task { @MainActor in
            let result = await client.boardManualOutcome(
                path: path, status: status, note: note)
            manualRecording = false
            if result.ok {
                manualNote = ""
            } else {
                state.refusals[live.id] = result.detail
            }
            await client.refresh()
            await loadManualCheck()
        }
    }

    private func clearManual(_ id: String) {
        PanelUsage.shared.cardVerb(.manualClear, via: .cardWindow, column: live?.column, source: live?.source ?? "")
        Task { @MainActor in
            let result = await client.boardManualClear(id)
            if !result.ok { state.refusals[id] = result.detail }
            await client.refresh()
        }
    }

    // MARK: - Deleting

    /// Delete lives in the header's `⋯` menu and is confirmed by the inline
    /// pair under the header (`pendingConfirm`). The arm is per-view state
    /// here rather than `BoardState.deleteArmed` on purpose: this window is
    /// in front, the card behind it cannot be pressed while it is up, and
    /// sharing the slot would leave the board's own Delete armed after the
    /// window closed. The section draws nothing (`hasContent(.danger)`).
    private var dangerZone: some View {
        EmptyView()
    }

    private func deleteCard() {
        guard let card else { return }
        let id = card.id
        PanelUsage.shared.cardVerb(.delete, via: .cardWindow, column: card.column, source: card.source)
        state.closeEditor()
        // The sheet is gone before the answer arrives, so the card behind it is
        // the only thing left to say the delete is in flight — same fade and
        // spinner the board's own Delete raises.
        state.deleting.insert(id)
        state.refusals[id] = ""
        Task { @MainActor in
            let result = await client.boardDelete(id)
            if !result.ok {
                state.deleting.remove(id)
                state.refusals[id] = result.detail
            }
            await client.refresh()
        }
    }

    // MARK: - Footer

    private var footer: some View {
        HStack(spacing: 10) {
            // The refusal itself is the amber banner under the header
            // (`headerBanners`); the one press out of a refused Save stays here.
            cardChangedRow
            Spacer()
            // Two pieces of news, both of which can be true at once, so they
            // take opposite ends rather than one branch. The orange text on
            // the leading edge is the daemon's report about the *last* press;
            // this is a local statement about *this* one — a refused create
            // leaves the composer open with the refusal drawn, and clearing
            // the title then holds the button again. `layoutPriority` makes
            // the two-line refusal give way first: this line is short and
            // names the control six points to its right.
            if let reason = saveHoldReason {
                Text(reason)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                    .lineLimit(1)
                    .layoutPriority(1)
            }
            Button("Close") { state.closeEditor() }
                .keyboardShortcut(.cancelAction)
                .disabled(state.composerSaving)
            // The composer's second exit: the same create, with the
            // daemon's Refine on the end of it. Absent rather than inert
            // when Dark Army may not start sessions — `BoardCardView.canRefine`'s
            // first term. One click and no arm, `refineButton`'s argument
            // restated: the session it opens is an interview, not a
            // destruction. Held by exactly the conditions that hold Add to
            // Prep; Enter stays on that button.
            if isComposer, board.dispatchEnabled {
                // A scout has no plan to refine, so neither the tick nor
                // Add & Refine — Start is its Prep verb.
                if editor.draft.kind != "scout" {
                    // A draft tick rather than an immediate write — the card does
                    // not exist yet, so it rides the create.
                    Toggle("Start when planned", isOn: $editor.draft.startWhenPlanned)
                        .toggleStyle(.checkbox)
                        .font(Theme.Text.meta.prose())
                        .clickable()
                    if let rules = feed.rules(for: editor.draft.root) {
                        hardRulesLine(rules) {
                            requestHardRules(root: editor.draft.root, via: "composer")
                        }
                    }
                    Button("Add & Refine") { saveAndRefine() }
                        .buttonStyle(GlassOutlineButtonStyle(outline: AlarmOutline(color: Theme.phosphor)))
                        .disabled(saveHeld)
                        .clickable(!saveHeld)
                }
            }
            Button(isComposer ? "Add to Prep" : "Save") { save() }
                .buttonStyle(GlassOutlineButtonStyle(prominent: true,
                                                     outline: AlarmOutline(color: Theme.phosphor)))
                .keyboardShortcut(.defaultAction)
                .disabled(saveHeld)
                // One condition, two consumers: the gate and the hand cannot
                // drift apart. `.disabled` does not stop the cursor overlay's
                // tracking area, so the hand needs its own say.
                .clickable(!saveHeld)
        }
        .padding(.horizontal, 20)
        .padding(.vertical, 12)
    }

    /// Held while the prompt on screen is still only the preview, while
    /// Prepare is in flight, while a dropped file is still copying, or
    /// while a composer create is on the wire. `preparing` is its own
    /// term on `BoardState.saveHeld`, because a finished prepare must
    /// not unhold a truncated prompt.
    private var saveHeld: Bool {
        state.saveHeld(preparing: preparing)
    }

    /// The same computation, in words for the person looking at the held
    /// button. `nil` when nothing holds it.
    private var saveHoldReason: String? { state.saveHoldReason(preparing: preparing) }

    /// Prepare's pick, already applied, with one way back: plain faint text
    /// and a single button naming the project the picker held, not orange,
    /// because nothing has gone wrong. Both projects are re-resolved against
    /// the snapshot at draw time, so a window closed between the press and
    /// now draws no button rather than a bad one.
    @ViewBuilder
    private func suggestionRow() -> some View {
        if let picked = board.projects.first(where: { $0.root == suggestedRoot }),
           let previous = board.projects.first(where: { $0.root == revertRoot }) {
            HStack(spacing: 8) {
                Text("Dark Army picked \(picked.name.isEmpty ? picked.root : picked.name)")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                Button("Use \(previous.name.isEmpty ? previous.root : previous.name) instead") {
                    // Through the binding, so `draft.project` and `draft.root`
                    // stay in step exactly as the picker keeps them — and its
                    // setter clears both slots, which takes the line down.
                    projectBinding.wrappedValue = previous.root
                }
                .font(Theme.mono(10))
                .clickable(true)
            }
        }
    }

    /// The picker chooses a *root*, and the name rides along with it: the two
    /// have to agree, and a project typed by hand is exactly the thing that gets
    /// refused at dispatch.
    private var projectBinding: Binding<String> {
        Binding(
            get: { editor.draft.root },
            set: { root in
                selectProject(root)
                // Choosing for yourself answers the question too.
                suggestedRoot = ""
                revertRoot = ""
            })
    }

    /// The write half of `projectBinding`, on its own so Prepare can apply
    /// its pick without going through the setter that clears the slots:
    /// `draft.root` plus the `draft.project` lookup, nothing else.
    private func selectProject(_ root: String) {
        // The composer's faces were computed against the project the picker
        // held when Prepare ran, so a move makes them another project's staff
        // — the Mac drops them at the write anyway, and faces that will not
        // survive the save must not sit on screen looking like a promise.
        // Composer only: a saved card's box is typed by a person and the
        // daemon refuses it in words, which is a correction, not a loss.
        if isComposer, !editor.draft.root.isEmpty, root != editor.draft.root {
            editor.draft.workflow = ""
            editor.draft.blockedBy = ""
        }
        editor.draft.root = root
        editor.draft.project = board.projects
            .first(where: { $0.root == root })?.name ?? ""
    }

    /// Save a card that already exists.
    ///
    /// `expected_revision` is the change number of the copy this sheet
    /// loaded, so a card somebody changed underneath — from the phone, or
    /// from another window — is **refused in the daemon's words** rather
    /// than overwritten. The Mac gets the guard for the same reason the
    /// phone does: a Mac that silently overwrote a phone's edit would make
    /// the phone's guard theatre.
    ///
    /// `expecting` is the **Save anyway** press: the same fields again at
    /// the revision the refusal reported.
    private func save(expecting: Int? = nil) {
        if isComposer {
            saveComposer()
            return
        }
        let draft = editor.draft
        let existing = card
        guard !state.outcomeSaving else { return }
        state.outcomeSaving = true
        Task { @MainActor in
            defer { state.outcomeSaving = false }
            guard let existing else { return }
            var fields = [
                "title": draft.title, "summary": draft.summary,
                "prompt": draft.prompt, "project": draft.project,
                "root": draft.root, "tool": draft.tool,
                "model": draft.model,
                "effort": draft.effort,
                // Always a string, never a number: `_board_fields` does
                // `str(payload.get(key) or "")`, so a JSON `0` would store
                // `""` — unscored rather than the lowest score.
                "priority": draft.priority,
                "workflow": draft.workflow,
            ]
            // The objective rides only where the person saw it: the
            // "Benefit and success" fold is closed by default on every
            // stage but Done, and `OutcomeEditor` — the one thing that
            // fetches the objective and marks the draft loaded — mounts
            // only once that fold is opened. A Save that waited on that
            // load could never be satisfied without opening the fold, and
            // sending the draft's empty defaults would wipe the objective.
            // The daemon judges the objective only when its fields are
            // named, so a save of the card's own fields leaves it alone.
            fields["area"] = draft.area
            fields["kind"] = draft.kind
            fields.merge(draft.objectiveFields()) { _, new in new }
            fields["expected_revision"] = String(expecting ?? draft.revision)
            var result = await client.outcomeWrite(action: "board_update", cardId: existing.id, fields: fields)
            // Not on **Save anyway**: that press is the person's own answer
            // to a refusal already shown.
            if expecting == nil,
               let second = await state.mergedResend(
                cardId: existing.id, sent: fields, first: result, client: client) {
                result = second
            }
            if state.editing == existing.id {
                if result.isCardChangedRefusal {
                    // Every typed field is kept. The daemon's own words go
                    // on the card, and `cardChangedAt` arms the one press
                    // out of it.
                    state.refusals[existing.id] = result.detail
                    cardChangedAt = result.currentRevision
                } else if result.ok, let revision = result.revision {
                    editor.draft.outcomeRevision = revision
                    if let card = result.cardRevision { editor.draft.revision = card }
                    cardChangedAt = nil
                    state.closeEditor()
                } else {
                    state.refusals[existing.id] = result.detail
                }
            }
            await client.refresh()
        }
    }

    /// The one press out of a refused Save, drawn only where the daemon
    /// actually raised that refusal. It re-sends the same fields at the
    /// revision the refusal reported — deliberately not an automatic
    /// retry, and deliberately not a silent overwrite.
    @ViewBuilder
    private var cardChangedRow: some View {
        if let at = cardChangedAt {
            HStack(spacing: 10) {
                Button("Save anyway") { save(expecting: at) }
                    .controlSize(.small)
                    .clickable()
                Button("Leave it") { cardChangedAt = nil }
                    .buttonStyle(.borderless)
                    .controlSize(.small)
                    .clickable()
            }
        }
    }

    /// Composer create keeps the sheet open until the daemon answers.
    /// `keepStagedAttachments` used to run *before* `boardCreate`, so a
    /// refusal had already closed the form and skipped discard — copies
    /// sat unreferenced, and the sentence landed on `__new__` which no
    /// card draws. Join in-flight copies first so the list we send is
    /// the list on screen.
    /// `refine` rides the create as the envelope flag; the refusal, if any,
    /// arrives on the new card's `dispatch_error` in the next frame.
    private func saveAndRefine() {
        state.disarm()
        saveComposer(refine: true)
    }

    private func saveComposer(refine: Bool = false) {
        guard !state.composerSaving else { return }
        state.composerSaving = true
        state.refusals[BoardState.newCard] = ""
        let draft = editor.draft
        let generation = state.prepareGeneration
        let id = state.stagingId
        Task { @MainActor in
            await state.waitForStaging()
            guard isComposer,
                  state.editing == BoardState.newCard,
                  state.prepareGeneration == generation,
                  state.stagingId == id else {
                state.composerSaving = false
                return
            }
            let attached = editor.stagedAttachments.joined(separator: "\n")
            // Always Prep — a newly written card is an idea, not a plan.
            // In progress is a dispatch, and a dispatch is a gesture
            // somebody makes on the board, not a dropdown in a form —
            // see `BoardView.drop(_:into:)`.
            let result = await client.boardCreate(
                title: draft.title, summary: draft.summary,
                prompt: draft.prompt, project: draft.project,
                root: draft.root, tool: draft.tool,
                column: BoardColumn.prep.rawValue,
                workflow: draft.workflow,
                attachments: attached,
                model: draft.model,
                effort: draft.effort,
                createToken: id,
                refine: refine,
                beneficiary: draft.outcome.beneficiary,
                intendedBenefit: draft.outcome.intendedBenefit,
                successCriterion: draft.outcome.successCriterion,
                priority: draft.priority,
                area: draft.area,
                kind: draft.kind,
                blockedBy: draft.blockedBy,
                startWhenPlanned: draft.startWhenPlanned)
            let stillComposer = state.editing == BoardState.newCard
                && state.prepareGeneration == generation
            // Success keeps the folder even if the sheet moved: the
            // card owns it. Leaving composerSaving true, or discarding
            // after a keep-skip, is the worse pair of failures.
            state.finishComposerCreate(ok: result.ok, detail: result.detail,
                                       stillComposer: stillComposer)
            await client.refresh()
        }
    }
}

// MARK: - The fold row

/// The card window's one section-title style (UI audit B1): prose, sentence
/// case, at the body role. The words are the shared rule's (`CardSections`,
/// whose labels stay caps for the phone's section headers); only the part
/// before a ` · ` is re-cased here, so a count, a word or a path after it is
/// drawn as the card wrote it.
struct CardSectionTitle: View {
    let text: String
    var tint: Color = Theme.phosphor

    init(_ text: String, tint: Color = Theme.phosphor) {
        self.text = text
        self.tint = tint
    }

    static func sentence(_ text: String) -> String {
        let parts = text.components(separatedBy: " · ")
        guard let head = parts.first, !head.isEmpty else { return text }
        let lowered = head.lowercased()
        let cased = lowered.prefix(1).uppercased() + lowered.dropFirst()
        return ([cased] + parts.dropFirst()).joined(separator: " · ")
    }

    var body: some View {
        Text(Self.sentence(text))
            .font(Theme.Text.body.prose(.semibold))
            .foregroundStyle(tint)
    }
}

/// One tab of the card window: the label (`CardSections.tabText`), a
/// phosphor underline under the one on screen. Spoken as a selected or
/// unselected tab.
private struct CardTabButton: View {
    let label: String
    let selected: Bool
    let pick: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: pick) {
            Text(label)
                .font(Theme.Text.body.prose(selected ? .semibold : .medium))
                .foregroundStyle(selected ? Theme.text : (hovering ? Theme.text : Theme.muted))
                .padding(.horizontal, 12)
                .padding(.vertical, 10)
                .overlay(alignment: .bottom) {
                    Rectangle()
                        .fill(selected ? Theme.phosphor : Color.clear)
                        .frame(height: 2)
                }
                .contentShape(Rectangle())
                .fixedSize()
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .clickable()
        .accessibilityLabel(label)
        .accessibilityAddTraits(selected ? [.isButton, .isSelected] : .isButton)
    }
}

// MARK: - Finding the documents a card points at

/// Pulling file paths out of prose, and reading them back safely.
///
/// Separate from the view because the interesting part is not the drawing: it is
/// **which strings count as a path and which files may be read**. A card's
/// instructions can have been written by an agent through the channel, so the
/// text here is untrusted, and a naive "open whatever looks like a path" would
/// be a window that reads any file on the machine on somebody else's say-so.
///
/// Two rules do the work. A candidate must contain a separator and end in a
/// short extension — that is what a document reference looks like and it turns
/// away ordinary prose. And the resolved file must lie **inside the card's own
/// project root**, standardized first, so neither an absolute path nor a walk of
/// `../` escapes it. A card with no root offers no documents at all, which is
/// the right answer: there is nothing to be inside of.
enum BoardDocuments {
    /// The cap exists because this is drawn in a fixed-height reader inside a
    /// sheet. A plan is a few dozen kilobytes; anything past this is not a
    /// document somebody meant to point at.
    static let maxBytes = 512 * 1024

    private static let pattern = try? NSRegularExpression(
        pattern: #"[A-Za-z0-9._~-]*(?:/[A-Za-z0-9._-]+)+\.[A-Za-z]{1,6}"#)

    /// Every distinct file the text names that really exists inside `root`, in
    /// the order they first appear — which is the order somebody wrote them, and
    /// therefore the order they meant them to be read.
    static func references(in text: String, root: String) -> [String] {
        guard !root.isEmpty, let pattern, !text.isEmpty else { return [] }
        let ns = text as NSString
        var out: [String] = []
        var seen = Set<String>()
        for match in pattern.matches(in: text, range: NSRange(location: 0,
                                                              length: ns.length)) {
            let raw = ns.substring(with: match.range)
            guard let resolved = resolve(raw, root: root), !seen.contains(resolved)
            else { continue }
            seen.insert(resolved)
            out.append(resolved)
            if out.count >= 8 { break }
        }
        return out
    }

    /// A candidate as an absolute path, or nil if it is not a readable file
    /// inside `root`. The containment test is on the standardized strings with a
    /// trailing separator, so `/tmp/bob-evil` is not inside `/tmp/bob`.
    static func resolve(_ candidate: String, root: String) -> String? {
        // Symlinks are resolved on **both** sides, and both halves matter.
        // `standardizedFileURL` is purely lexical — it removes `..` and `.` and
        // knows nothing about the file system — so a symlink written inside the
        // project root walks straight out of it while still passing a prefix
        // test. Resolving only the candidate would then break the honest case
        // instead: `/tmp` is itself a symlink to `/private/tmp` on macOS, so a
        // project under it would have every one of its own files judged
        // outside. Resolve both, compare the results.
        let base = URL(fileURLWithPath: root)
            .standardizedFileURL.resolvingSymlinksInPath()
        let raw = candidate.hasPrefix("/")
            ? URL(fileURLWithPath: candidate)
            : base.appendingPathComponent(candidate)
        let url = raw.standardizedFileURL.resolvingSymlinksInPath()
        let prefix = base.path.hasSuffix("/") ? base.path : base.path + "/"
        guard url.path.hasPrefix(prefix) else { return nil }
        var isDirectory: ObjCBool = false
        guard FileManager.default.fileExists(atPath: url.path,
                                             isDirectory: &isDirectory),
              !isDirectory.boolValue else { return nil }
        return url.path
    }

    /// Whether to draw this as a document or as its own bytes. Extension only,
    /// and only the two Markdown ones: source drawn as Markdown is mangled
    /// (`# comment` becomes a headline), so the test has to be one that never
    /// says yes by accident — sniffing the content for `#` would.
    static func isMarkdown(_ path: String) -> Bool {
        let ext = (path as NSString).pathExtension.lowercased()
        return ext == "md" || ext == "markdown"
    }

    /// The file's text, or nil. Never throws into a view: an unreadable file is
    /// a line saying so, not a blank pane.
    static func read(_ path: String) -> String? {
        guard let size = try? FileManager.default
            .attributesOfItem(atPath: path)[.size] as? Int else { return nil }
        // The cap is applied **before** the read, not after. This ran
        // `String(contentsOfFile:)` on the whole file first and trimmed the
        // result, so `maxBytes` bounded what was displayed and nothing at all
        // about what was loaded — and this is called straight from a button on
        // the main actor, so a card naming a large text file (a log, a long
        // plan) froze the window for as long as it took to read and decode it.
        // The size is already in hand a line above; using it costs nothing.
        if size > maxBytes {
            guard let handle = FileHandle(forReadingAtPath: path) else { return nil }
            defer { try? handle.close() }
            guard let head = try? handle.read(upToCount: maxBytes),
                  // A prefix can cut a multi-byte character in half, which
                  // fails strict UTF-8 decoding — so drop trailing bytes until
                  // it decodes rather than reporting an unreadable file.
                  let text = Self.decode(head)
            else { return nil }
            return text + "\n\n… (truncated — open it in an editor for the rest)"
        }
        return try? String(contentsOfFile: path, encoding: .utf8)
    }

    /// UTF-8 from a byte range that may end mid-character. Backs off at most
    /// three bytes, which is the most a truncated scalar can leave dangling.
    private static func decode(_ data: Data) -> String? {
        for drop in 0...3 where data.count >= drop {
            if let text = String(data: data.dropLast(drop), encoding: .utf8) {
                return text
            }
        }
        return nil
    }

    /// What to call it on screen: relative to the project, since that is how the
    /// card wrote it and how anybody working in the repo says it.
    static func display(_ path: String, root: String) -> String {
        let prefix = root.hasSuffix("/") ? root : root + "/"
        return path.hasPrefix(prefix) ? String(path.dropFirst(prefix.count)) : path
    }
}

/// File-local copy of the grid `composerSpecialists` draws. Concurrent work
/// removed the shared type from `Specialists.swift`; this file still needs it.
private struct SpecialistGrid: View {
    let stages: [String]

    private var unique: [String] {
        var seen = Set<String>()
        return stages.filter { seen.insert($0.lowercased()).inserted }
    }

    var body: some View {
        if !unique.isEmpty {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 132), spacing: 8)],
                      alignment: .leading, spacing: 8) {
                ForEach(unique, id: \.self) { stage in
                    tile(stage)
                }
            }
        }
    }

    @ViewBuilder
    private func tile(_ stage: String) -> some View {
        let role = Specialists.role(for: stage)
        let face = Specialists.face(for: stage)
        HStack(alignment: .top, spacing: 6) {
            if face.isEmpty {
                StageMark(name: stage, active: false)
            } else {
                PixelMark(character: face, state: .sleep, size: 22)
            }
            VStack(alignment: .leading, spacing: 1) {
                Text(stage)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.phosphor)
                    .fixedSize(horizontal: false, vertical: true)
                if let role {
                    Text(role)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(stage + (role.map { ", \($0)" } ?? ""))
    }
}

/// The words waiting for the next Start, in the banner outside the scroll:
/// five lines at most, the rest scrolled, so long words never push the
/// window's content and footer away.
struct WaitingWords: View {
    let words: String
    static let lines = 5

    var body: some View {
        Text(words)
            .font(Theme.Text.meta.prose())
            .lineLimit(Self.lines)
            .frame(maxWidth: .infinity, alignment: .leading)
            .hidden()
            .overlay {
                ScrollView {
                    Text(words)
                        .font(Theme.Text.meta.prose())
                        .foregroundStyle(Theme.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
    }
}

/// *What should change?* — one optional box under the card window's header.
/// The typed text is this view's own, mirrored into the unpublished
/// `reopenDrafts`, so a closed window keeps it and a keystroke redraws only
/// here. A refused send leaves it as typed.
private struct ChangeRequestBox: View {
    let card: BoardCard
    let state: BoardState
    let client: DaemonClient
    let dictation: Bool
    @State private var text: String
    @FocusState private var focused: Bool

    init(card: BoardCard, state: BoardState, client: DaemonClient,
         dictation: Bool) {
        self.card = card
        self.state = state
        self.client = client
        self.dictation = dictation
        _text = State(initialValue: AnotherPass.prefill(
            draft: state.reopenDrafts[card.id], stored: card.changeRequest))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(AnotherPass.title)
                .font(Theme.Text.body.prose(.semibold))
                .foregroundStyle(Theme.text)
            HStack(alignment: .top, spacing: 8) {
                TextField(AnotherPass.title, text: $text, axis: .vertical)
                    .labelsHidden()
                    .wrappingBox(lines: 2...6)
                    .font(.system(size: 12))
                    .focused($focused)
                if dictation {
                    DictateButton(focus: { focused = true })
                }
            }
            Text(AnotherPass.example)
                .font(Theme.Text.micro.prose())
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 10) {
                if let excess = AnotherPass.tooLong(text) {
                    Text(excess)
                        .font(Theme.Text.micro.prose())
                        .foregroundStyle(Theme.attention)
                }
                Spacer()
                Button("Cancel") { state.reopenAsk = nil }
                    .buttonStyle(AlarmOutline(variant: .quiet))
                    .keyboardShortcut(.cancelAction)
                    .clickable()
                Button(AnotherPass.button(text: text, column: card.column)) {
                    if card.column == BoardColumn.done.rawValue {
                        PanelUsage.shared.cardVerb(
                            .moveBacklog, via: .cardWindow,
                            column: card.column, source: card.source)
                    }
                    state.sendChangeRequest(card, text: text, client: client)
                }
                .buttonStyle(AlarmOutline(variant: .secondary))
                .clickable()
                .disabled(AnotherPass.over(text))
            }
        }
        .padding(.horizontal, 20)
        .padding(.vertical, 8)
        .onAppear { focused = true }
        .onChange(of: text) { _, new in
            state.reopenDrafts[card.id] = AnotherPass.Draft(
                text: new, over: card.changeRequest)
        }
        // The stored words changed under the box: the newer ones win.
        .onChange(of: card.changeRequest) { _, stored in
            text = stored
            state.reopenDrafts[card.id] = nil
        }
    }
}
