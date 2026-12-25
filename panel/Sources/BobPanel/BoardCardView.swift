import SwiftUI

/// One card, and the verbs that apply to the column it is in.
///
/// **The card leads with the summary, not the prompt.** A board is read by
/// whoever walks past it, and what a card used to show under its title was the
/// first three lines of an agent instruction — "Implement the accepted plan at
/// plans/2026-08-22-agent-stage-track.md. Read it in full first…" — which tells
/// that reader nothing at all about what the work is *for*. The prompt is still
/// here, below and quieter, and in full in the detail sheet; it is simply no
/// longer the thing the card is about.
///
/// **Start is absent, not disabled**, when the card names no assistant, already
/// has one, is waiting on another card, or Dark Army is not allowed to start sessions.
/// That is the rule `WrapUpBar` already follows for `can_type`, and it is worth
/// restating: a button that is present and inert is a promise the app cannot
/// keep, and the user has to press it to find out.
struct BoardCardView: View {
    /// Held for the verbs, **not observed**: a card redraws when its own
    /// inputs below differ, never because the client published a frame about
    /// somebody else.
    let client: DaemonClient
    /// Held for the verbs and their refusal writes, **not observed** — the
    /// client's rule. What the face reads from it arrives as `facts`, so a
    /// press on another card, a tick or a hover redraws only the tiles whose
    /// facts it changed.
    let state: BoardState
    /// This card's slice of `BoardState` (`BoardTileFacts`).
    let facts: BoardTileFacts
    let card: BoardCard
    /// The board-wide facts this face reads (`BoardChrome`), as a value.
    let chrome: BoardChrome
    /// The session doing this card and which bucket it is in, straight from the
    /// agents snapshot. `nil` when the card has no session, or has one the fleet
    /// no longer lists.
    let agent: FleetRow?
    /// The session that wrote this card, if the fleet still lists it. `nil` on a
    /// card a person typed (`author == "user"`), and on one whose author is gone.
    let authorAgent: FleetRow?
    /// The session *refining* this card, if the refinement is live and the fleet
    /// still lists it. `nil` while a refinement is merely dispatching — no
    /// session exists yet, so there is nothing a chip could aim at.
    let refinerAgent: FleetRow?
    /// The helper reviewing this Done card (Run review, Review & merge), once
    /// its session has bound and the fleet still lists it; `nil` otherwise.
    var reviewerAgent: FleetRow? = nil
    /// Tile, one line, or the tile a line opened into
    /// (`BoardRowDensity.Face`). Tile unless the row is compact.
    var face: BoardRowDensity.Face = .tile

    private var isArmed: Bool { facts.armed }
    private var isArmedHere: Bool { facts.armedHere }
    private var isDeleteArmed: Bool { facts.deleteArmed }
    private var isDoneArmed: Bool { facts.doneArmed }
    private var isMergeArmed: Bool { facts.mergeArmed }
    private var isFixArmed: Bool { facts.fixArmed }
    private var isReviewMergeArmed: Bool { facts.reviewMergeArmed }
    private var isVerbPressed: Bool { facts.verbPressed }
    private var isStarting: Bool { facts.starting }
    /// Start is held disabled while the press is in flight and while the
    /// card sits in the queue: a second press there re-queues to no effect,
    /// and an enabled Start beside QUEUED reads as a click that did nothing.
    private var startHeld: Bool { isStarting || card.isQueued || card.isPreparingFolder }
    /// Confirmed Delete, not yet gone from a snapshot. Same rule as
    /// `RowActions.stopping`: the press has to change the screen immediately or
    /// it reads as dropped, and the second or so before the board agrees is
    /// exactly when a third press arrives.
    private var isDeleting: Bool { facts.deleting }
    /// Refine pressed (optimistic) or the snapshot says a refinement is
    /// underway. `isStarting`'s twin, drawn with the same spinner treatment.
    private var isRefining: Bool {
        facts.refiningPressed || card.isRefining
    }
    @State private var jumpHover = false
    @State private var lineHover = false
    /// Which jump chip holds the keyboard focus, keyed by its row and its
    /// words: a focused chip brightens as a hovered one does.
    @FocusState private var jumpFocus: String?
    /// Under an agent's detail the board is covered: its tile leaves the
    /// focus chain (`keyboardClaimsSuppressed`).
    @Environment(\.keyboardClaimsSuppressed) private var keyboardSuppressed
    /// Reduce Motion, for the reveal ring and the delete fade.
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// True while a card reveal (the `card ⌗` chip) has just brought this card
    /// into view. A brief phosphor ring, not a selection: the board has no card
    /// selection and this must not invent one, so it fades on the applier's
    /// own timer and leaves nothing behind.
    private var isRevealed: Bool { facts.revealed }

    /// Every condition, in one place. The button is drawn only if all of them
    /// hold; the daemon re-checks all of them again at the moment of dispatch,
    /// against the database rather than against this view.
    private var canStart: Bool {
        chrome.dispatchEnabled
            && card.column != BoardColumn.done.rawValue
            && !card.tool.isEmpty
            && card.runLinkFree
            && !card.isDispatching
            && !card.isRefining
            // A card waiting its turn in a batch is bound by that batch's
            // own session; the daemon refuses a second Start on it in
            // words, so the button is absent rather than inert.
            && !card.holdsBatchMark
    }

    /// Refine's own gate, `canStart`'s shape: absent, never disabled. Prep
    /// only, no plan yet, nothing already refining or running it, and Dark Army
    /// allowed to start sessions at all — Refine *is* Dark Army starting a session,
    /// so it sits behind the same `dispatchEnabled` the daemon checks.
    ///
    /// The terms live in `RowSelection.tickable(.prep, …)`, so the Prep row's
    /// batch tick and this button can never disagree about a card.
    private var canRefine: Bool {
        RowSelection.tickable(.prep, card: card, chrome: chrome)
    }

    /// Promote is offered on a Done scout that already has a report. The
    /// daemon re-checks; this only hides a button that cannot succeed.
    private var canPromote: Bool {
        card.isScout && !card.reportPath.isEmpty
            && card.column == BoardColumn.done.rawValue
    }

    /// Review and merge on a Done card (`CardMerge`, one rule on the Mac and
    /// the phone). The daemon re-checks the hand-check, the folder and the
    /// main checkout at the press; these only hide a control that cannot
    /// succeed.
    private var mergeOffered: Bool {
        CardMerge.offered(column: card.column, branch: card.worktreeBranch,
                          mergeState: card.mergeState,
                          manualDue: card.needsManualCheck,
                          daemonOffers: card.mergeOffered)
    }
    private var fixOffered: Bool {
        CardMerge.fixOffered(mergeState: card.mergeState,
                             daemonOffers: card.mergeOffered,
                             fixRunning: card.mergeFixRunning)
    }
    private var reviewOffered: Bool {
        CardMerge.reviewOffered(column: card.column, branch: card.worktreeBranch,
                                reviewRunning: card.reviewRunning,
                                manualDue: card.needsManualCheck,
                                daemonOffers: card.mergeOffered)
    }
    /// Review & merge (`CardMerge.reviewMergeOffered`): offered on a Done
    /// card with a branch **also while its hand-check is still open** — the
    /// daemon's own `review_merge_offered` carries that rung. Running shows
    /// dim `Reviewing…` words and no button.
    private var reviewMergeShown: Bool {
        CardMerge.reviewMergeOffered(column: card.column, branch: card.worktreeBranch,
                                     running: card.reviewMergeRunning,
                                     daemonOffers: card.reviewMergeOffered)
    }
    private var reviewMergeRunningShown: Bool {
        card.column == BoardColumn.done.rawValue && card.reviewMergeRunning
    }
    private var isMerging: Bool {
        card.column == BoardColumn.done.rawValue && card.mergeState == "merging"
    }
    /// The merge line is amber where the person is wanted ("Merge needs
    /// you"), dim otherwise.
    private var mergeNeedsYou: Bool {
        CardMerge.stopStates.contains(card.mergeState)
    }

    /// Whether a confirmed Start would skip the plan gate — the armed label
    /// says so ("Start unplanned?") and the confirmed press carries the flag.
    /// The arm *is* the confirmation; a popup stacked on an arm is ceremony,
    /// not safety.
    ///
    /// `planPath` alone, deliberately — no file stat here, this is read on
    /// every redraw. It can therefore say "planned" about a card whose plan
    /// *file* is gone; the daemon's gate catches that case and `start`'s
    /// plan-gate fallback raises the confirmation dialog instead, so the
    /// route through still exists — it just takes the daemon's word for it
    /// rather than keeping a second copy of the `isfile` check that could
    /// drift. A scout has no plan to skip, so it is never "unplanned".
    private var startsUnplanned: Bool { card.planPath.isEmpty && !card.isScout }

    /// START HERE: spawn Dark Army's own terminal for a card that has none
    /// connected. Absent when Start already does that (the machine-wide
    /// preference is on), so the two buttons cannot do the same thing.
    private var canSpawnHere: Bool {
        canStart && !chrome.ownTerminalEnabled
    }

    /// What a queued card says about its wait — the daemon's own sentence,
    /// shown verbatim, else a plain queued promise for a daemon that predates
    /// `queue_reason`. Nothing is composed here. The preference order lives
    /// on `BoardCard` so it is a testable function rather than a private view
    /// property. See `BoardCard.queuedLine(autostart:)`.
    private var queuedLine: String {
        card.queuedLine(autostart: chrome.autostartEnabled)
    }

    private var isDropTarget: Bool {
        facts.dropTargeted
    }

    /// Whether the assistant is still somebody's choice to make. Once a session
    /// is bound the field is a record of what ran, not a setting — offering a
    /// menu there would let a click rewrite history the board is reporting.
    private var canRetool: Bool {
        card.sessionId.isEmpty && !card.isDispatching
    }

    /// The tick box leading the title while this card's row is in select
    /// mode. Phosphor when ticked; faint and inert where the card could not
    /// join the selection (`RowSelection.admits`: not refinable right now, or
    /// a different project from the first card ticked). The Refine button
    /// stays where it is — the tick is an addition, never a replacement.
    private func rowTick(_ row: BoardColumn) -> some View {
        let ticked = facts.ticked
        let admitted = facts.tickAdmitted
        return Button {
            state.toggleRowSelection(card, chrome: chrome)
        } label: {
            Image(systemName: ticked ? "checkmark.square" : "square")
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(ticked ? Theme.phosphor : Theme.faint)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(!admitted)
        .clickable(admitted)
        // Backlog's batch verb starts sessions; Prep's refines.
        .accessibilityLabel(row == .backlog ? "Select for batch start"
                                            : "Select for batch refine")
        .accessibilityValue(ticked ? "selected" : "not selected")
        .accessibilityHint(!admitted ? "This card cannot join this batch"
                           : row == .backlog ? "Ticks this card to start with the others"
                           : "Ticks this card to refine with the others")
    }

    /// The row in select mode, when it is this card's row.
    private var selectingOwnRow: BoardColumn? { facts.selectingRow }

    #if DEBUG
    /// How many times any tile's `body` ran — the redraw tests' probe
    /// (`BoardScrollRedrawTests`). Debug builds only; a release panel
    /// counts nothing.
    @MainActor static var bodyEvaluations = 0
    /// The ids whose last drawn face was armed — the arm test's probe.
    @MainActor static var armedDrawn: Set<String> = []
    /// The ids whose last drawn face was the drag-targeted one — the drag test's probe.
    @MainActor static var dropTargetedDrawn: Set<String> = []
    #endif

    var body: some View {
        #if DEBUG
        Self.bodyEvaluations += 1
        if isArmed { Self.armedDrawn.insert(card.id) } else { Self.armedDrawn.remove(card.id) }
        if facts.dropTargeted { Self.dropTargetedDrawn.insert(card.id) } else { Self.dropTargetedDrawn.remove(card.id) }
        #endif
        return Group {
            if face == .line { lineFace } else { tileFace }
        }
    }

    // MARK: - The line

    /// The card as one line, in a compact row (`BoardRowDensity`): what a
    /// person reads to decide whether to open it — the importance number,
    /// the title, as much of the summary as the width allows, whatever
    /// stands between the card and its next step, where it belongs — and
    /// the column's one outlined verb (`CardActionWeight`: Refine, START,
    /// Done, none in Done), so that step does not need the card opened.
    /// Everything else the tile says is one click away, on the tile.
    ///
    /// **One tap gesture, never a double tap beside it**: a tap that shares
    /// a view with a double tap waits out the double-click interval, and a
    /// list read by opening one line after another cannot afford that
    /// pause. The press reads the click count instead (`pressLine`). And a
    /// gesture rather than a `Button`, which would swallow the press the
    /// row's `.draggable` needs.
    private var lineFace: some View {
        HStack(spacing: 8) {
            Group {
                HStack(spacing: 8) {
                    lineLead
                    Text(card.priority)
                        .font(Theme.mono(11, weight: .semibold))
                        .foregroundStyle(Theme.phosphor)
                        .monospacedDigit()
                        .lineLimit(1)
                        .frame(width: 24, alignment: .trailing)
                    (Text(card.title)
                        .font(Theme.prose(13, weight: .semibold))
                        .foregroundColor(Theme.text)
                     + Text(card.summary.isEmpty ? "" : "   " + card.summary)
                        .font(Theme.prose(12))
                        .foregroundColor(Theme.muted))
                        .lineLimit(1)
                        .truncationMode(.tail)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    ForEach(lineMarks, id: \.text) { mark in
                        // The shared state mark before the two words that
                        // are an agent's state; decorated here only, so the
                        // pinned words and the spoken sentence stay plain.
                        let chip = Text(Self.decorated(mark.text))
                            .font(Theme.Text.micro.mono(.medium))
                            .foregroundStyle(mark.color)
                            .padding(.horizontal, 5)
                            .padding(.vertical, 1)
                            .overlay(Rectangle().strokeBorder(mark.color, lineWidth: 1))
                            .fixedSize()
                        if mark.text == "WAITS" {
                            // WAITS is a way there: the press narrows the
                            // board to the cards this one waits on.
                            chip
                                .contentShape(Rectangle())
                                .onTapGesture { showWaitedOn() }
                                .clickable()
                        } else {
                            chip
                        }
                    }
                    Text(card.area.isEmpty ? "" : Areas.name(card.area))
                        .font(Theme.Text.micro.mono(.medium))
                        .foregroundStyle(Theme.phosphor)
                        .lineLimit(1)
                        .frame(width: 66, alignment: .leading)
                    // Who added it (`BoardFacets.badge`): a provenance word,
                    // not a status mark, so it is not in `lineMarks`. Your
                    // own cards carry none.
                    if !BoardFacets.badge(card.source).isEmpty {
                        Text(BoardFacets.badge(card.source))
                            .font(Theme.Text.micro.mono(.medium))
                            .foregroundStyle(Theme.dim)
                            .fixedSize()
                    }
                    if facts.showsProjectChip {
                        Text(card.project)
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.faint)
                            .lineLimit(1)
                            .truncationMode(.middle)
                            .frame(width: 104, alignment: .leading)
                    }
                    Text(card.tool.isEmpty ? "assign\u{2026}" : card.tool)
                        .font(Theme.Text.micro.mono(.medium))
                        .foregroundStyle(Theme.faint)
                        .lineLimit(1)
                        .frame(width: 52, alignment: .leading)
                }
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(lineSpoken)
            .accessibilityHint(facts.selectingRow != nil
                               ? "Ticks this card" : "Opens this card")
            .accessibilityAddTraits(.isButton)
            .accessibilityAction { pressLine() }
            .accessibilityAction(named: "Open card") { openDetail() }
            .accessibilityAction(named: "Show the cards it waits on") { showWaitedOn() }
            // One slot whether or not there is a session to jump to, so
            // the columns before it line up down the row.
            Group {
                if let row = lineJumpTarget {
                    jumpChip(to: row, help: lineJumpHelp)
                }
            }
            .frame(width: 16)
            if facts.selectingRow == nil { lineVerb }
        }
        .padding(.horizontal, 6)
        .frame(height: BoardCardView.lineHeight)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(facts.dropTargeted ? Theme.phosphor.opacity(0.10)
                    : (lineHover ? Theme.card : Color.clear))
        .overlay(alignment: .top) {
            // A release on a line lands before it; the bar says where.
            if facts.dropTargeted {
                Rectangle().fill(Theme.phosphor).frame(height: 2)
            }
        }
        .overlay(alignment: .bottom) {
            Rectangle().fill(Theme.hair.opacity(0.55)).frame(height: 1)
        }
        .onHover { lineHover = $0 }
        .contentShape(Rectangle())
        .onTapGesture { pressLine() }
        .clickable()
        // The keyboard's way in, the tile's own: Tabbed onto, the line
        // opens on Return or Space.
        .focusable(!keyboardSuppressed, interactions: .activate)
        .reportsKeyboardFocus(keys: [.return, .space], onPress: { pressLine() })
    }

    /// The column's one verb on a line, the one `CardActionWeight` names
    /// and the tile outlines, behind the tile's own gates: absent, never
    /// inert. Done arms where it would clear a session (`doneButton`);
    /// Refine never arms (`refineButton`).
    @ViewBuilder
    private var lineVerb: some View {
        if let ask = pendingConfirm {
            // An armed irreversible verb is confirmed by its inline pair,
            // never by a second press on the same spot (UI audit B2).
            confirmBar(ask)
        } else if !facts.undoWords.isEmpty {
            undoBar
        } else {
            lineVerbButton
        }
    }

    @ViewBuilder
    private var lineVerbButton: some View {
        switch CardActionWeight.primary(column: card.column, kind: card.kind,
                                        reviewMergeOffered: reviewMergeShown,
                                        fixOffered: fixOffered,
                                        answerOffered: card.decisionDue,
                                        deleteOffered: card.noWorkDue,
                                        working: card.beingWorked ?? false) {
        case .delete:
            // A refinement found nothing to plan: the line's one verb is
            // clearing the card, armed then confirmed like the tile's.
            lineBox("Delete", armed: false) {
                state.armDelete(card.id)
            }
        case .answer:
            // Opens the card window, where the answer field sits; writes nothing.
            lineBox("Answer", armed: false) {
                state.disarm()
                openDetail()
            }
        case .fix:
            lineBox(CardMerge.fixLabel(armed: false),
                    armed: false, enabled: !isVerbPressed) {
                state.armFix(card.id)
            }
        case .start:
            if canStart { lineStartButton }
        case .reviewMerge:
            lineBox(CardMerge.reviewMergeLabel(running: false, armed: false),
                    armed: false, enabled: !isVerbPressed) {
                state.armReviewMerge(card.id)
            }
        case .refine:
            if canRefine {
                lineBox("Refine", armed: false, enabled: !isRefining) {
                    state.disarm()
                    refine()
                }
            }
        case .done:
            lineBox("Done", armed: false, enabled: !isVerbPressed) {
                pressDone()
            }
        default:
            if card.column == BoardColumn.inProgress.rawValue
                && card.beingWorked == true {
                // Somebody is on it: the words stand in the verb's place.
                inProgressWords
                    .font(Theme.mono(10))
            } else if card.mergeFixRunning {
                Text("Fixing…")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.dim)
                    .lineLimit(1)
            } else if reviewMergeRunningShown {
                ReviewMergeRunning(card: card)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.dim)
                    .lineLimit(1)
            } else if card.column == BoardColumn.done.rawValue
                        && !isMerging && !card.reviewRunning {
                // A Done card with nothing left to land (merged, reviewed):
                // the line's one verb is clearing it off the board —
                // the tile's own Delete, armed then confirmed.
                lineBox("Delete", armed: false) {
                    state.armDelete(card.id)
                }
            } else {
                EmptyView()
            }
        }
    }

    /// Start on a line: the tile's verb and its confirmation rule
    /// (`startButton`), in a box that fits the line. The tile's filled
    /// outline is taller than a line, and forty of them stacked read as
    /// one green column rather than forty verbs; here it is the outline
    /// alone, which is still the only outlined thing on the line.
    private var lineStartButton: some View {
        lineBox("Start", armed: false, enabled: !startHeld) {
            pressStart(ownTerminal: false)
        }
    }

    /// A line's verb: the outline alone, orange while armed.
    private func lineBox(_ title: String, armed: Bool, enabled: Bool = true,
                         _ action: @escaping () -> Void) -> some View {
        let ink = armed ? Theme.attention : Theme.phosphor
        return Button(action: action) {
            Text(title)
                .font(Theme.prose(11, weight: .semibold))
                .foregroundStyle(ink)
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .overlay(Rectangle().strokeBorder(ink, lineWidth: 1))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .opacity(enabled ? 1 : 0.5)
        .disabled(!enabled)
        .clickable(enabled)
        .reportsKeyboardFocus()
    }

    /// The session a line's jump chip reaches: the tile's own choice
    /// (`liveState`) — the refiner while the card is refining, otherwise
    /// the session bound to it, and none on a Done card.
    /// Done included: a bare arrow asserts nothing outstanding, it only
    /// reaches a terminal still connected to the card (a fix run, or the
    /// session that closed it and is still open).
    ///
    /// A Done card under review reaches the reviewing helper's terminal
    /// first: that is the work going on, the closed session is history.
    private var lineJumpTarget: Agent? {
        if let r = reviewerAgent?.agent, r.isJumpable { return r }
        let row = BoardCardView.lineJumpsToRefiner(refining: isRefining)
            ? refinerAgent?.agent
            : agent?.agent
        guard let row, row.isJumpable else { return nil }
        return row
    }

    /// The jump's words: Done says "terminal", never "working".
    private var lineJumpHelp: String {
        if let r = reviewerAgent?.agent, r.isJumpable {
            return helperJumpHelp
        }
        if isRefining { return "Jump to the session refining this card" }
        return card.column == BoardColumn.done.rawValue
            ? "Jump to this card's terminal"
            : "Jump to the session working on this card"
    }

    /// The helper chip's words: a Fix helper is fixing, never reviewing.
    private var helperJumpHelp: String {
        BoardCardView.helperJumpHelp(
            reviewing: card.reviewRunning || card.reviewMergeRunning,
            fixing: card.mergeFixRunning)
    }

    /// Pure, so a test holds the words: reviewing wins over fixing, as
    /// `BoardView.reviewerAgent` prefers the reviewer's session.
    static func helperJumpHelp(reviewing: Bool, fixing: Bool) -> String {
        !reviewing && fixing
            ? "Jump to the session fixing this card"
            : "Jump to the session reviewing this card"
    }

    /// Pure, so a test holds the rule: a refining card's jump is to its
    /// refiner, never to a session an earlier run left bound.
    static func lineJumpsToRefiner(refining: Bool) -> Bool { refining }

    /// A line's height: one row of 13pt type with room to press.
    static let lineHeight: CGFloat = 28

    /// The line's first slot: the chevron that says it opens, or, while
    /// this row is selecting, the card's tick. One width for both, so
    /// entering select mode moves no title.
    @ViewBuilder
    private var lineLead: some View {
        if facts.selectingRow != nil {
            Image(systemName: facts.ticked ? "checkmark.square" : "square")
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(facts.ticked ? Theme.phosphor : Theme.faint)
                .opacity(facts.tickAdmitted ? 1 : 0.4)
                .frame(width: 12)
                .accessibilityHidden(true)
        } else {
            Image(systemName: "chevron.right")
                .font(.system(size: 8, weight: .semibold))
                .foregroundStyle(Theme.subtle)
                .frame(width: 12)
                .accessibilityHidden(true)
        }
    }

    /// What a person has to know about this card before opening it, as
    /// short marks: the tile says each in a sentence, the line only that
    /// there is one to read. The session's state is read only while the
    /// card is live — a Done card asserts nothing outstanding (`isLive`).
    private var lineMarks: [(text: String, color: Color)] {
        let bucket = isLive ? (agent?.bucket ?? "") : ""
        return BoardCardView.lineMarks(
            merge: card.column == BoardColumn.done.rawValue
                ? CardMerge.statusWord(mergeState: card.mergeState,
                                       fixRunning: card.mergeFixRunning) : nil,
            manualCheck: card.manualCheckDue, starting: isStarting,
            queued: card.isQueued, waits: !card.dependencyLine.isEmpty,
            refused: !facts.refusal.isEmpty || !card.dispatchError.isEmpty,
            review: card.column == BoardColumn.done.rawValue && card.awaitsReview
                && !card.goalMerging,
            needsYou: bucket == "waiting",
            ended: card.sessionEnded && !card.waitsToStart
                && card.column != BoardColumn.done.rawValue,
            refining: isRefining,
            working: bucket == "running",
            autopilot: (card.goalOn && isLive && bucket != "running" && bucket != "waiting")
                || (card.goalMerging && card.column == BoardColumn.done.rawValue),
            attention: card.column != BoardColumn.done.rawValue
                && (card.runHealth?.attention ?? false),
            decision: card.decisionDue,
            risk: card.column == BoardColumn.done.rawValue
                ? ChangeRiskLabel.word(card.changeRisk) : nil
        ).map { word in
            switch word {
            case "DECISION", "MANUAL CHECK", "CONFLICT", "CHECKS FAILED", "MERGE STOPPED":
                return (word, Theme.amber)
            case "MERGED", "FIXING…", "MERGING…": return (word, Theme.phosphor)
            case "REFUSED", "ENDED": return (word, Theme.attention)
            case "NEEDS YOU": return (word, StateMarkView.colour(.waiting))
            case "ATTENTION": return (word, Theme.amber)
            case "WORKING", "AUTOPILOT": return (word, StateMarkView.colour(.working))
            case "REVIEW": return (word, Theme.phosphor)
            case "SENSITIVE": return (word, Theme.amber)
            default: return (word, Theme.dim)
            }
        }
    }

    /// A line mark as drawn: `NEEDS YOU` and `WORKING` wear the shared state
    /// mark's glyph, every other word is itself. Never used for the spoken
    /// sentence or the chip's identity.
    static func decorated(_ word: String) -> String {
        switch word {
        case "NEEDS YOU": return AgentStateMark.waiting.labelled(word)
        case "WORKING": return AgentStateMark.working.labelled(word)
        default: return word
        }
    }

    /// The marks, in the order they are drawn: whose turn it is first,
    /// then what went wrong, then what is happening, then what it waits
    /// for. Pure, so a test holds it.
    static func lineMarks(merge: String? = nil,
                          manualCheck: Bool, starting: Bool, queued: Bool,
                          waits: Bool, refused: Bool, review: Bool = false,
                          needsYou: Bool = false, ended: Bool = false,
                          refining: Bool = false, working: Bool = false,
                          autopilot: Bool = false,
                          attention: Bool = false,
                          decision: Bool = false,
                          risk: String? = nil) -> [String] {
        var out: [String] = []
        // Where a Done card's merge stands comes first: MERGED, CONFLICT,
        // FIXING… (`CardMerge.statusWord`).
        if let merge { out.append(merge) }
        if decision { out.append("DECISION") }
        if manualCheck { out.append("MANUAL CHECK") }
        if review { out.append("REVIEW") }
        // How much the change can hurt, a label only (`ChangeRiskLabel`):
        // right after REVIEW, so a Done card reads what it wants, then how
        // hard to look.
        if let risk { out.append(risk) }
        if needsYou { out.append("NEEDS YOU") }
        if ended { out.append("ENDED") }
        if refused { out.append("REFUSED") }
        if attention { out.append("ATTENTION") }
        if starting { out.append("STARTING") }
        if refining { out.append("REFINING") }
        if working { out.append("WORKING") }
        // A running goal whose pilot idles between wakes, or a goal's
        // finished card autopilot is merging: running, nobody's turn.
        if autopilot { out.append("AUTOPILOT") }
        if queued { out.append("QUEUED") }
        if waits { out.append("WAITS") }
        return out
    }

    /// The line for VoiceOver: the title, then what the eye reads beside it.
    private var lineSpoken: String {
        var parts = [card.title]
        if !card.priority.isEmpty { parts.append("priority \(card.priority)") }
        parts += lineMarks.map { $0.text.lowercased() }
        if !BoardFacets.badge(card.source).isEmpty {
            parts.append(BoardFacets.badge(card.source).lowercased())
        }
        if facts.selectingRow != nil {
            parts.append(facts.ticked ? "selected" : "not selected")
        }
        return parts.joined(separator: ", ")
    }

    /// The WAITS mark's press: narrow the board to the cards this one waits
    /// on (`BoardState.requestFilter`). Nothing in select mode, where a
    /// press on the line is the tick.
    private func showWaitedOn() {
        guard facts.selectingRow == nil else { return }
        state.disarm()
        state.requestFilter(card.dependencies.map(\.id))
    }

    /// A press on the line. In select mode the line is the tick, the rule
    /// the tile's title follows; otherwise it opens the card window at once
    /// — no in-between expanded tile (13 Dec 2026, `BoardRowDensity`).
    private func pressLine() {
        // Anything that is not the armed button is moving on.
        state.disarm()
        if facts.selectingRow != nil {
            if facts.tickAdmitted { state.toggleRowSelection(card, chrome: chrome) }
            return
        }
        openDetail()
    }

    /// The click count of the event being handled, 1 for a key press:
    /// `clickCount` raises on an event that is not a mouse event.
    static func currentClickCount() -> Int {
        guard let event = NSApp.currentEvent,
              event.type == .leftMouseUp || event.type == .leftMouseDown
        else { return 1 }
        return event.clickCount
    }

    // MARK: - The tile

    private var tileFace: some View {
        VStack(alignment: .leading, spacing: 6) {
            statusBanner
            if card.noWorkDue {
                // The planner found nothing to do: your turn to delete, in
                // the same amber, with its reason in its own words.
                Text("Nothing to do — \(card.noWorkNote)")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.amber)
                    .lineLimit(3)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel("Nothing to do: \(card.noWorkNote)")
            }
            if card.decisionDue {
                // The agent stopped and asked: your turn, in the check's
                // amber and never the orange a refusal wears. Above the
                // title, which is never rewritten.
                Text("DECISION NEEDED")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.amber)
                    .tracking(0.8)
                    .accessibilityLabel("Decision needed")
            }
            if card.manualCheckDue {
                // Above the title, because it is the first thing about this
                // card that is true: the work is finished and it is now
                // somebody's turn — which is why the flag is `manualCheckDue`
                // and not the bare note. While the assistant is still typing
                // it is *not* somebody's turn, and the line stays away; it
                // returns by itself the moment that session stops, with
                // nothing cleared and nothing pressed. The **title is never rewritten** to say so
                // — that would edit the person's own words and would not
                // survive being cleared. Amber rather than the orange
                // `dispatchError` wears below: orange means Dark Army refused
                // something, this means your turn, and a reader who cannot
                // tell those apart has two different problems and one colour.
                Text("MANUAL CHECK NEEDED")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.amber)
                    .tracking(0.8)
                    .accessibilityLabel("Manual check needed")
            }
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                let titleTicks = facts.tickAdmitted
                if face == .opened {
                    // The way back to the line, where the line's own
                    // chevron was. Never `pressLine`: in select mode that
                    // ticks, and the opened card could not be closed.
                    Button { state.toggleLine(card.id) } label: {
                        Image(systemName: "chevron.down")
                            .font(.system(size: 9, weight: .semibold))
                            .foregroundStyle(Theme.phosphor)
                            .frame(width: 16, height: 16)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .reportsKeyboardFocus()
                    .accessibilityLabel("Close back to one line")
                }
                Text(card.title)
                    .font(Theme.prose(14, weight: .semibold))
                    .foregroundStyle(Theme.text)
                    // Four lines, in a column twice as wide as it was: a
                    // title is the one thing on the face a person reads to
                    // decide, and a clipped one sends them into the card.
                    .lineLimit(4)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(card.title)
                    // In select mode the title is a second, larger tick box:
                    // a click on it does exactly what the box beside it
                    // does. On a card opened in place from its line, the
                    // title is a second, larger chevron: a click closes it
                    // back to one line, and the second click of a double
                    // click (landing on that line) opens the card window,
                    // exactly as a double click on the line does. Anywhere
                    // else the gesture is switched off, so the tile's own
                    // clicks (double-click opens) are untouched.
                    .contentShape(Rectangle())
                    .gesture(TapGesture().onEnded {
                                 if titleTicks {
                                     state.toggleRowSelection(card, chrome: chrome)
                                 } else {
                                     state.disarm()
                                     state.toggleLine(card.id)
                                 }
                             },
                             including: (titleTicks || face == .opened) ? .all : .subviews)
                    .clickable(titleTicks || face == .opened)
                if card.threadCount > 0 {
                    let label = card.threadCount == 1
                        ? "1 message" : "\(card.threadCount) messages"
                    chip(label)
                        .accessibilityLabel(label)
                }
                // The importance number, beside the assistant chip where the
                // card's other short facts already sit. Drawn only when the
                // card has one: `""` is "nobody has scored this" and draws
                // nothing, so the face gains nothing on an unscored board,
                // while `"0"` is a real score and draws `P 0`.
                if card.isScout {
                    chip("SCOUT")
                        .accessibilityLabel("scout card")
                }
                if !card.area.isEmpty { chip(Areas.name(card.area)) }
                if !BoardFacets.badge(card.source).isEmpty {
                    chip(BoardFacets.badge(card.source))
                        .accessibilityLabel(BoardFacets.addedLine(card.source))
                }
                if !card.priority.isEmpty {
                    chip("P \(card.priority)")
                        .accessibilityLabel("priority \(card.priority)")
                }
                Spacer(minLength: 4)
                toolControl
            }
            // The card face never names its lane: every card is drawn under a
            // band heading that has just said it — including Unfiled — which
            // is the same rule the project chip below follows for the filter.
            // The chip shows whenever the filter has *not* just said the
            // project — `singleProject == nil`, which covers both "all" and
            // "several ticked". Under two or more ticks the projects mix, so
            // hiding the chip there would make them indistinguishable.
            if facts.showsProjectChip && !card.project.isEmpty {
                Text(card.project)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
            }
            if !card.summary.isEmpty {
                Text(card.summary)
                    .font(Theme.prose(12))
                    .foregroundStyle(Theme.muted)
                    // Six, for the same reason as the title's four: the
                    // summary is the field written to be read on the face.
                    .lineLimit(6)
                    .fixedSize(horizontal: false, vertical: true)
            } else if !card.prompt.isEmpty {
                // No summary written, so the instructions are all there is. Two
                // lines rather than three: they are a fallback, and a card that
                // is mostly clipped machine input is the thing to make people
                // notice the summary field, not to make comfortable.
                Text(card.prompt)
                    .font(Theme.prose(11))
                    .foregroundStyle(Theme.faint)
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // The phone's journey rail — Idea, Plan, Build, Check, Done,
            // where the card stands and how long each passed stage took —
            // on the one card a person opened from its line. Never on every
            // tile: it reads the card's timeline, and one open card is one
            // read (`CardJourneyRail`).
            if face == .opened {
                CardJourneyRail(client: client, card: card)
            }
            // What a finished scout found — the verdict and the scout's
            // recommendation as the daemon stored them at the attach,
            // through `ScoutVerdictLine`, the wording shared with the phone.
            // One line on the tile, cut short at the end; the card window
            // draws it in full. Absent where the report had no answer block.
            if card.isScout,
               let verdict = ScoutVerdictLine.text(
                   verdict: card.reportVerdict,
                   recommendation: card.reportRecommendation) {
                Text(verdict)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.phosphor)
                    .lineLimit(1)
                    .truncationMode(.tail)
                    .accessibilityLabel(ScoutVerdictLine.spoken(
                        verdict: card.reportVerdict,
                        recommendation: card.reportRecommendation))
            }
            // What the card has cost so far and how long its assistant has
            // worked — `RunFigures.line`, the wording shared with the phone.
            // Drawn only where the daemon sent figures: a card nobody has
            // run shows nothing here, not a zero and not a dash. No clock:
            // the daemon buys the frame when a minute, a cent or a percent
            // moves, and the line is drawn as it arrived.
            if let figures = RunFigures.line(card.runFigures) {
                Text(figures)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(figures)
            }
            // How the run is going — `RunHealthLine.text`, the daemon's own
            // reading drawn verbatim, the size word first so it reads
            // without colour. Amber on the daemon's `attention` bit, never
            // colour alone. Drawn only where the card carries a reading: a
            // card nobody has started shows nothing here.
            if let health = card.runHealth {
                Text(RunHealthLine.text(health))
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(health.attention ? Theme.amber : Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(RunHealthLine.spoken(health))
            }
            // How much the change can hurt — `ChangeRiskLabel.text`, the
            // daemon's word drawn verbatim and first, so it reads without
            // colour; amber on sensitive. Absent where the card has none.
            if let risk = ChangeRiskLabel.text(card.changeRisk) {
                Text(risk)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(ChangeRiskLabel.warns(card.changeRisk) ? Theme.amber : Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(ChangeRiskLabel.spoken(card.changeRisk) ?? risk)
            }
            // Which Claude account ran it, verbatim; absent on a Main run.
            if !card.accountLine.isEmpty {
                Text(card.accountLine)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // The local model's own line, verbatim; absent on every other card.
            if !card.localLine.isEmpty {
                Text(card.localLine)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if card.isAgentAuthored {
                // Attribution matters here in a way it does not for a card
                // somebody typed: this one arrived through a socket that
                // authenticates nothing, and the daemon refused to file it at
                // all unless it could name the session that asked.
                // The author chip exists only while nothing is running the
                // card: once a worker or a refiner resolves, that session is
                // the card's subject and owns the card's one jump chip.
                let authorShown = card.authorName.isEmpty ? card.author : card.authorName
                reporterRow(character: Cast.character(forAuthor: card.author,
                                                      name: authorShown),
                            name: authorShown,
                            prefix: "added by",
                            jumpTarget: (agent == nil && refinerAgent == nil)
                                ? authorAgent?.agent : nil,
                            jumpHelp: "Jump to the session that added this card")
            }
            if card.isAgentClosed {
                // Why a reader can tell a *checked* close from a drag. Dark Army
                // decided nothing here: the assistant that was doing the work
                // said it was finished, and this is its name and its sentence.
                // A card a human dragged into Done shows neither, which is the
                // whole difference the two fields exist to draw.
                // The chip targets the *bound* session, not a second resolve
                // of `closedBy`: `board.py`'s `declare_done` refuses a card
                // that is not the declaring session's, so on every
                // agent-closed card `closed_by == session_id` and the bound
                // row *is* the closer — resolving `closedBy` separately would
                // be a second copy of the same fact. If that guard is ever
                // loosened to accept a card id, this aim stops being right.
                let closerShown = card.closedByName.isEmpty ? card.closedBy : card.closedByName
                reporterRow(character: Cast.character(forNickname: closerShown),
                            name: closerShown,
                            prefix: "closed by",
                            jumpTarget: agent?.agent,
                            jumpHelp: "Jump to the session that closed this card")
                Text(card.closeNote)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                    .lineLimit(3)
                    .fixedSize(horizontal: false, vertical: true)
            }
            liveState
            // The crew, under the status they belong to. Draws nothing on a
            // card that has neither run anything nor declared anything, which
            // is most of the backlog. The spoken caption lives here rather
            // than inside the band, which is byte-shared with the phone.
            CrewBand(workflow: card.workflow,
                     trail: card.agentTrail,
                     live: liveStageNames,
                     crew: card.crew,
                     lead: card.area,
                     promised: card.leadFace,
                     style: .strip)
                .accessibilityLabel(CrewBand.caption(workflow: card.workflow,
                                                     trail: card.agentTrail,
                                                     live: liveStageNames,
                                                     crew: card.crew, lead: card.area,
                                                     promised: card.leadFace))
            if case let refusal = facts.refusal, !refusal.isEmpty {
                Text(refusal)
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.attention)
                    .fixedSize(horizontal: false, vertical: true)
                if facts.offersRetry {
                    // The Mac's reason says "this changed" or "busy right
                    // now". Retry on Start arms Start's own confirmation:
                    // nothing is sent until the person presses that.
                    Button("Retry") { state.retry(card, client: client) }
                        .buttonStyle(.link)
                        .font(.system(size: 10))
                        .clickable()
                        .accessibilityLabel("Retry")
                }
            }
            if !card.batchLine.isEmpty {
                // Where this card stands in a batch session — the daemon's
                // three fields, composed into one line. Phosphor for the
                // card being worked, faint for one waiting its turn.
                Text(card.batchLine)
                    .font(.system(size: 10))
                    .foregroundStyle(card.isBatchWaiting ? Theme.faint
                                                         : Theme.phosphor)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !card.worktreeBranch.isEmpty {
                // The card's own branch (`docs/card-worktrees.md`), dim:
                // where its work lands, for the person who will merge it.
                Text("\u{2387} \(card.worktreeBranch)")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !card.worktreeNote.isEmpty {
                // The daemon's own words about the folder — preparing, or
                // kept because it holds unsaved work. Verbatim.
                Text(card.worktreeNote)
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let prep = card.worktreePrepare, !prep.failed, !prep.line.isEmpty {
                // Which preparation step the card is on — the daemon's own
                // line, verbatim, plus the running time (`PrepareClock`).
                PrepareStepLine(prep: prep, client: client,
                                font: .system(size: 10))
            }
            if card.column == BoardColumn.done.rawValue, let line = CardMerge.branchLine(
                branch: CardMerge.workBranch(card.worktreeBranch, kind: card.kind), mergeState: card.mergeState) {
                Text(line)
                    .font(.system(size: 10, design: .monospaced))
                    .foregroundStyle(card.mergeState == "merged" ? Theme.phosphor : Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !card.mergeLine.isEmpty {
                // What the last MERGE press came to, the daemon's words
                // verbatim: dim while it works or once it landed, amber
                // where it needs you.
                Text(card.mergeLine)
                    .font(.system(size: 10))
                    .foregroundStyle(mergeNeedsYou ? Theme.amber : Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let verdict = CardMerge.verdictLine(
                verdict: card.reviewVerdict, running: card.reviewRunning,
                current: true) {
                Text(verdict)
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if card.isQueued {
                // Secondary ink, deliberately **not** the orange
                // `dispatchError` style: queued is not an error, it is the
                // gesture working. And the wording is keyed off the daemon's
                // own flag rather than assumed — with the drain switched off
                // nobody is coming, and a card that says otherwise is the app
                // promising something it will not do.
                // Naming the holder is the difference between a queue a
                // person can read and one they have to reconstruct from the
                // daemon log: four cards once sat here marked Queued for an
                // hour with nothing on screen saying which session held them.
                Text(queuedLine)
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // The cards this one waits on and the ones it unblocks — the
            // daemon's two sentences, verbatim, each drawn only where it sent
            // one. Secondary ink for the queued line's reason: a link is a
            // fact about order, not an error.
            // Autopilot: the goal card's progress line and the AUTO mark on
            // the cards its pilot filed — the daemon's words, verbatim, each
            // only where it sent one (`goals.py`).
            if !card.goalLine.isEmpty {
                Text(card.goalLine)
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(Theme.accent)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // How ready the project is for unattended work: the daemon's one
            // line, amber when a check that protects main is missing — and
            // the words say "missing" too, so colour is never alone.
            if let readiness = card.readiness, !readiness.line.isEmpty {
                Text(readiness.line)
                    .font(.system(size: 10))
                    .foregroundStyle(readiness.warn ? Theme.amber : Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // Which hard rules are only asked for: the daemon's line under
            // the readiness line, a press opens the list. Amber when any is
            // only asked for, and the words say so too — colour is never
            // alone. A warning, never a gate.
            if let rules = card.readiness?.rules, rules.hasLine {
                Button {
                    requestHardRules(root: card.root, via: "goal_card")
                } label: {
                    Text(rules.line)
                        .font(.system(size: 10))
                        .foregroundStyle(rules.proseOnly > 0 ? Theme.amber : Theme.dim)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .buttonStyle(.plain)
                .accessibilityHint("Opens the list of rules and what keeps each")
                .clickable()
            }
            if !card.goalMark.isEmpty {
                // Where the card stands in its goal, first, so the clip
                // takes the goal's title and not the state; the daemon's
                // tone picks the ink (amber stuck, dim finished).
                Text(card.goalMark)
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(card.goalMarkTone == "warn" ? Theme.amber
                                     : card.goalMarkTone == "quiet" ? Theme.dim
                                     : Theme.accent)
                    .truncationMode(.tail)
                    .lineLimit(1)
            }
            if !card.dependencyLine.isEmpty {
                Text(card.dependencyLine)
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                // Each card it waits on, with a way to it: Jump to card
                // narrows the board to that one card (`requestReveal`).
                ForEach(card.dependencies) { dep in
                    HStack(spacing: 6) {
                        Text("· " + (dep.title.isEmpty ? String(dep.id.prefix(8)) : dep.title))
                            .font(.system(size: 10))
                            .foregroundStyle(Theme.dim)
                            .lineLimit(1)
                            .truncationMode(.tail)
                        Button("Jump to card") { state.requestReveal(dep.id) }
                            .buttonStyle(.link)
                            .font(.system(size: 10))
                            .clickable()
                            .reportsKeyboardFocus()
                    }
                }
            }
            if !card.dependentsLine.isEmpty {
                Text(card.dependentsLine)
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !card.dispatchError.isEmpty {
                if let prep = card.worktreePrepare, prep.failed, !prep.line.isEmpty {
                    // Where it stopped, dim, above the reason.
                    Text(prep.line)
                        .font(.system(size: 10))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                HStack(spacing: 4) {
                    Text(card.dispatchError)
                        .font(.system(size: 10))
                        .foregroundStyle(Theme.attention)
                        .fixedSize(horizontal: false, vertical: true)
                    if let prep = card.worktreePrepare, prep.failed, prep.retry {
                        // Retry is Start: the same verb, the same gates; the
                        // daemon resumes at the step that failed.
                        Button("Retry") {
                            state.startCard(card, client: client,
                                            ownTerminal: prep.ownTerminal)
                        }
                        .buttonStyle(.link)
                        .font(.system(size: 10))
                        .clickable()
                        .reportsKeyboardFocus()
                    }
                    Button("Clear") { clearError() }
                        .buttonStyle(.link)
                        .font(.system(size: 10))
                        .clickable()
                        .reportsKeyboardFocus()
                }
            }
            actions
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: Theme.cardRadius).fill(Theme.card))
        .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius).strokeBorder(stroke, lineWidth: 1))
        // The select-mode tick sits on the card's corner, **outside the
        // layout**. Inline before the title it narrowed every title in the
        // row the moment select mode began, titles re-wrapped, the cards
        // above the reader grew and the one being read slid off the screen
        // (28 Sep 2026). An overlay changes no card's size.
        .overlay(alignment: .topLeading) {
            if let row = selectingOwnRow {
                rowTick(row)
                    .padding(3)
                    .background(RoundedRectangle(cornerRadius: 3).fill(Theme.card))
                    .offset(x: -6, y: -6)
            }
        }
        // Above the ordinary border rather than instead of it: the card's own
        // stroke still says what state it is in, and this only says "here".
        .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius)
            .strokeBorder(Theme.phosphor, lineWidth: 2)
            .opacity(isRevealed ? 1 : 0))
        .shadow(color: isRevealed ? Theme.phosphor.opacity(0.45)
                                  : (isLive ? Theme.phosphor.opacity(0.12) : .clear),
                radius: isRevealed ? 16 : (isLive ? 12 : 0))
        .animation(Motion.animation(.easeOut(duration: 0.25), reduced: reduceMotion),
                   value: isRevealed)
        .opacity(isDeleting ? 0.45 : 1)
        // Nothing on a card that is going anywhere is worth pressing, and a
        // Delete pressed twice is a refusal on a card that no longer exists.
        .allowsHitTesting(!isDeleting)
        .overlay {
            if isDeleting {
                // An overlay, so the line cannot change the card's size; applied
                // after the hit-testing gate so the skip tap still lands
                // while the card underneath ignores clicks.
                AgentChatterView(.line, wait: .deleting, seed: card.id,
                                 spoken: "Deleting this card")
                    .id(card.id)
                    .padding(.horizontal, 10)
            }
        }
        .animation(Motion.animation(.easeOut(duration: 0.15), reduced: reduceMotion),
                   value: isDeleting)
        .contentShape(Rectangle())
        // One click opens the card window (13 Dec 2026: the in-between
        // expanded tile was taken away). The verbs inside keep their own
        // presses, and pressing anything that is not the armed button is
        // moving on, which disarms (`pressTile`).
        .onTapGesture { pressTile() }
        // The hand states the two gestures the card itself answers: pick it up
        // and drag it into a column, or click it open. It goes dark with
        // `allowsHitTesting(!isDeleting)` above, so a card mid-deletion does not
        // promise a press it is already ignoring.
        .clickable(!isDeleting)
        // VoiceOver's way in, beside the pointer's double click: the tile
        // reads as a button and opens the card on its default action, and
        // "Open card" is listed among its actions. The verbs inside stay
        // reachable as their own elements.
        .accessibilityElement(children: .contain)
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { openDetail() }
        .accessibilityAction(named: "Open card") { openDetail() }
        // And the keyboard's: Tabbed onto (Full Keyboard Access), the tile
        // takes the focus like a button and opens on Return or Space, which
        // the key monitor hands to a focused control — only while the tile
        // itself is focused (never a verb inside it), never on a covered
        // board, and never on a card already being deleted.
        .focusable(!keyboardSuppressed, interactions: .activate)
        .reportsKeyboardFocus(keys: [.return, .space],
                              onPress: isDeleting ? nil : { openDetail() })
    }

    /// The card's loud header, above everything else on it, because it is the
    /// first thing about the card that is true: the work stopped, and what
    /// happens next is a person's move. Two bands, both derived from fields
    /// the daemon already states on the frame — a second flag saying what
    /// `closed_by` and `link_state` already say would be the "computes a count
    /// a second way" failure — and both carry their meaning in words: the
    /// tints (green / red) distinguish, but they are never the sole carrier,
    /// and each band's words are a unique string beside the amber manual-check
    /// line and the orange `dispatchError` text — distinguishable even in
    /// monochrome.
    /// Whether the "SESSION ENDED · NO REPORT" band is drawn on this card.
    ///
    /// One name for the condition rather than two copies of it: `liveState`
    /// asks the same question to decide whether it still has to state the
    /// fact, and two spellings of one gate is how the band and the line drift
    /// apart.
    private var endedBannerDrawn: Bool {
        card.column == BoardColumn.inProgress.rawValue
            && card.sessionEnded && !card.isAgentClosed && !card.waitsToStart
    }

    @ViewBuilder
    private var statusBanner: some View {
        if card.column == BoardColumn.done.rawValue && card.awaitsReview {
            // An assistant said this work is finished and no human has looked
            // yet. The banner stays up — overnight, across restarts — until
            // the Reviewed press below drops it; nothing else can. One click,
            // no arm: nothing is destroyed (the name and the note stay on the
            // card), and a gate here would dilute the gates that guard real
            // losses. No fourth `BoardState` arm slot.
            HStack(spacing: 6) {
                // A running goal's card is Dark Army's to Review & merge
                // (`goal_merging`): say so, not that a person must look.
                Text(card.goalMerging ? "FINISHED · AUTOPILOT MERGING" : "FINISHED · REVIEW")
                    .font(Theme.mono(10, weight: .bold))
                    .foregroundStyle(Theme.phosphorBright)
                    .tracking(0.8)
                Spacer(minLength: 4)
                Button("Reviewed") { review() }
                    .buttonStyle(.link)
                    .font(Theme.mono(10))
                    .clickable()
            }
            .padding(.horizontal, 6)
            .padding(.vertical, 3)
            .frame(maxWidth: .infinity)
            .background(Rectangle().fill(Color.green.opacity(0.18)))
            .accessibilityLabel(card.goalMerging
                                ? "Finished — autopilot is merging it"
                                : "Finished — waiting for your review")
        } else if endedBannerDrawn {
            // The session went away without declaring anything. Marked in
            // place, never moved — the daemon still never infers Done — and
            // no button: the verbs are the ones the card already has (Done,
            // Back, Start). The `liveState` row below keeps the instruction
            // and the jump chip; this band states the fact.
            Text("SESSION ENDED · NO REPORT")
                .font(Theme.mono(10, weight: .bold))
                .foregroundStyle(Theme.phosphorBright)
                .tracking(0.8)
                .padding(.horizontal, 6)
                .padding(.vertical, 3)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Rectangle().fill(Theme.danger.opacity(0.18)))
                .accessibilityLabel("Session ended with no report")
        }
    }

    /// The subagents running under this card's session right now, by name.
    ///
    /// Read off the live agents snapshot rather than out of the card, for the
    /// same reason the card's status is: `agent_trail` records that a stage
    /// *ran*, and only the fleet knows whether it is still running. A card
    /// whose session has ended resolves to no agent and therefore to an empty
    /// set, which leaves every stage it reached drawn as done — correct, and
    /// the reason this is not persisted anywhere.
    private var liveStageNames: Set<String> {
        guard let agent = agent?.agent else { return [] }
        return Set(agent.subagentRows.map(\.label).filter { !$0.isEmpty })
    }

    /// Bound session still listed, and this card is not Done. Done must not
    /// assert anything outstanding — same gate `liveState` hoists.
    private var isLive: Bool {
        agent != nil && card.column != BoardColumn.done.rawValue
    }

    /// Drop-target phosphor, Delete red, Start- or Done-armed orange, live
    /// phosphor, else the idle hairline. Distinct from each other on purpose.
    /// Start and Done share the orange because they share the meaning — an
    /// armed press that will do something on the far end of a terminal — and
    /// the button's own label is what says which.
    private var stroke: Color {
        if isDropTarget { return Theme.phosphor }
        if isDeleteArmed { return Theme.danger }
        if isArmed || isArmedHere || isDoneArmed { return Theme.attention }
        // Ticked for a batch: the whole card says so, not only its corner.
        if facts.ticked { return Theme.phosphor }
        if isLive { return Theme.phosphor }
        return Theme.hair
    }

    private func reporterRow(character: String, name: String, prefix: String,
                             jumpTarget: Agent? = nil,
                             jumpHelp: String = "") -> some View {
        HStack(spacing: 6) {
            PixelMark(character: character,
                      state: .sleep, size: 16)
            Text("\(prefix) \(name)")
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.faint)
            if let target = jumpTarget, target.isJumpable {
                Spacer(minLength: 4)
                jumpChip(to: target, help: jumpHelp)
            }
        }
    }

    /// Compact Jump, copied from the attention tile rather than the row rail —
    /// a 38pt pill does not fit a 220pt column. Absent, never disabled:
    /// `isJumpable` is the daemon's `canJump` or a terminal Dark Army itself hosts,
    /// and every draw site checks it before drawing this.
    private func jumpChip(to row: Agent, help: String) -> some View {
        let key = "\(row.id)|\(help)"
        let lit = jumpHover || jumpFocus == key
        return Button {
            jump(to: row)
        } label: {
            Image(systemName: "arrow.up.forward")
                .font(.system(size: 9, weight: .semibold))
                .foregroundStyle(lit ? Theme.phosphorBright : Theme.faint)
                .frame(width: 16, height: 16)
                .background(Theme.phosphor.opacity(lit ? 0.16 : 0.08))
                .overlay(Rectangle().strokeBorder(Theme.control, lineWidth: 1))
        }
        .buttonStyle(.plain)
        .clickable()
        .focused($jumpFocus, equals: key)
        .modifier(ClaimsKeyboardFocus(focused: jumpFocus == key))
        .onHover { jumpHover = $0 }
        .accessibilityLabel(help)
    }

    // MARK: - Choosing the assistant

    /// The assistant, chosen on the card itself rather than only inside the
    /// editor. It is the one field that decides whether the card can be started
    /// at all, and a person deciding "codex should take this one" should not
    /// have to open a form to say so — especially now that the drop into In
    /// progress reads it.
    @ViewBuilder
    private var toolControl: some View {
        // Local is a tile of its own beside Claude (a Claude card on a
        // `local:<tag>` model), so the row reads the pair, not the tool.
        let offered = ProviderChoice.offered(tools: chrome.tools,
                                             localModels: chrome.localModels,
                                             model: card.model)
        let shown = ProviderChoice.shown(tool: card.tool, model: card.model)
        let chipOnly = ProviderChoice.wordChipOnly(tools: offered,
                                                   selected: shown)
        if canRetool {
            if chipOnly {
                // A row that cannot show the truth hands back to the word
                // that can — and only for the two dishonest cases: nothing
                // on offer, or a card naming an assistant no longer offered.
                // Inert rather than a menu: a menu kept alive for a
                // hypothetical fourth assistant is dead code the day it ships.
                chip(toolChipLabel, muted: card.tool.isEmpty)
                    .help("Dark Army offers no assistant to switch to, or this "
                          + "card names one it no longer offers — choose again "
                          + "in the card's detail window.")
            } else {
                ProviderSwitch(tools: offered, installed: chrome.installed,
                               selected: shown,
                               interactive: true,
                               showsNobody: false,
                               pick: pickAssistant,
                               // The panel's key monitor stands aside while
                               // the row holds the keyboard. Reported with
                               // this card's identity: another tile's
                               // disappearance must not release this one.
                               onFocusChange: { now in
                                   state.noteSwitcherFocus(card: card.id,
                                                           focused: now)
                               })
                    // An image-only view has no text baseline, so it sinks in
                    // the title row's `.firstTextBaseline` HStack unless it
                    // says where its own baseline is.
                    .alignmentGuide(.firstTextBaseline) { $0[.bottom] }
            }
        } else if !card.tool.isEmpty {
            // A record of what ran, not a setting. The model left the card
            // face with the menu; the hover text still names it.
            if let mark = ProviderSwitch.recordMark(selected: card.tool) {
                ProviderSwitch(tools: [mark],
                               selected: mark,
                               interactive: false,
                               showsNobody: false)
                    .help(toolChipLabel)
                    .alignmentGuide(.firstTextBaseline) { $0[.bottom] }
            } else {
                chip(toolChipLabel)
            }
        }
    }

    /// `claude`, or `claude · opus` once the card names a model. Both branches
    /// of `toolControl` read it, so the badge says the same thing before and
    /// after a session binds — the menu is what goes away, not the record of
    /// what ran.
    private var toolChipLabel: String {
        BoardCardView.toolChipLabel(tool: card.tool, model: card.model,
                                    effort: card.effort)
    }

    /// The label rule, pure so a test can hold it. `""` for the tool is the
    /// unassigned placeholder and a model beside it would be a claim about
    /// nobody.
    ///
    /// The model's own `<tool>-` prefix is dropped, because the chip has just
    /// said it: a pinned id on a 260pt card came out as
    /// `claude · claude-opus-5[1m]`, whose first two thirds are the same word
    /// twice. Display only — the stored value and everything sent to the
    /// daemon is the full id.
    ///
    /// **Only when a family name survives the cut**, which is why the rest is
    /// required to start with a letter: `claude-opus-5` → `opus-5` still says
    /// which model it is, while `grok-4.5` → `4.5` is a bare version number
    /// that names nothing, and losing the word is worse than repeating it.
    ///
    /// The card's effort, when it names one, follows as ` · <effort>`
    /// (`claude · opus · high`); Default adds nothing, so a card from before
    /// the setting reads exactly as it did.
    static func toolChipLabel(tool: String, model: String,
                              effort: String = "") -> String {
        if tool.isEmpty { return "assign…" }
        var label = tool
        if !model.isEmpty {
            var shown = model
            if shown.hasPrefix(tool + "-") {
                let rest = shown.dropFirst(tool.count + 1)
                if rest.first?.isLetter == true { shown = String(rest) }
            }
            label = tool + " · " + shown
        }
        if !effort.isEmpty { label += " · " + effort }
        return label
    }

    /// What the *fleet* says the session is doing. Read off the agents snapshot
    /// and never re-derived, so the board and the menu-bar strip cannot disagree.
    ///
    /// **No status is drawn on a Done card** (only the bare jump arrow, when a
    /// terminal is still connected), and the gate is hoisted to one
    /// `isDone` rather than repeated per arm so the next status line added
    /// inherits it. Both arms need it and only one of them used to have it. The
    /// ended arm *offers a choice* — "mark done or send it back" — which is
    /// nonsense under a card already in Done. The live arm is the worse half
    /// and it is the steady state, not an edge: `/buildidea` calls `dark_army_close_card`
    /// while the session goes on running for the rest of the turn, so a closed
    /// card would sit in Done reading "closed by …", the note, and
    /// `Gil — working`; and the moment that session ends a turn, `Gil — needs
    /// you` in red beneath a card the board has just said is finished. A Done
    /// card must not assert that anything is outstanding. What the session is
    /// doing *now* is a fact about the session, not about the card, and the
    /// fleet view is where it belongs once the card is closed.
    @ViewBuilder
    private var liveState: some View {
        let isDone = card.column == BoardColumn.done.rawValue
        if isStarting || card.isDispatching {
            HStack(spacing: 5) {
                AgentChatterView(.caret, wait: .starting, seed: card.id,
                                 spoken: "Starting this card")
                    .id(card.id)
                Text("starting — waiting for the session to appear")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
            }
        } else if isRefining {
            // The card stays in Prep for the whole refinement — the plan
            // arriving is what moves it — so this line is the only thing that
            // says a session is at work on it. Drawn from `refineState`,
            // never derived: the daemon owns the refinement's liveness.
            HStack(spacing: 5) {
                AgentChatterView(.caret, wait: .refining, seed: card.id,
                                 spoken: "Refining this card")
                    .id(card.id)
                Text(BoardCard.refiningLine(state: card.refineState))
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                // Keyed off the *resolved* refiner, never off `isRefining`:
                // the optimistic/dispatching phase has no session yet, so a
                // chip drawn from the phase would target nothing.
                if let r = refinerAgent?.agent, r.isJumpable {
                    Spacer(minLength: 4)
                    jumpChip(to: r,
                             help: "Jump to the session refining this card")
                }
            }
        } else if isDone {
            // No status words (see the note above) — only the bare arrow to a
            // terminal still connected, which claims nothing outstanding.
            // A review at work is the terminal worth reaching first.
            if let r = reviewerAgent?.agent, r.isJumpable {
                HStack {
                    Spacer(minLength: 4)
                    jumpChip(to: r, help: helperJumpHelp)
                }
            } else if let row = agent?.agent, row.isJumpable {
                HStack {
                    Spacer(minLength: 4)
                    jumpChip(to: row, help: "Jump to this card's terminal")
                }
            }
        } else if card.sessionEnded && !card.waitsToStart {
            // Never moved to Done by Dark Army. A session ending says nothing about
            // whether the work was finished. Where the "SESSION ENDED · NO
            // REPORT" band is drawn above, it states the fact and this line
            // keeps only the instruction and the jump chip. The band is gated
            // to In progress, so everywhere else — a card hand-dragged back to
            // Backlog still carries its dead link, since a plain drag never
            // clears it, only `board_reset` does — this line keeps the old
            // prefix. The instruction must never be the only thing on a card
            // whose stated fact lives nowhere.
            HStack(spacing: 4) {
                Text(endedBannerDrawn
                     ? "mark done or send it back"
                     : "session ended — mark done or send it back")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                // The daemon's `can_jump` is the authority — a tombstoned
                // session it still says is jumpable is jumpable.
                if let row = agent?.agent, row.isJumpable {
                    Spacer(minLength: 4)
                    jumpChip(to: row,
                             help: "Jump to the session working on this card")
                }
            }
        } else if let row = agent?.agent, let bucket = agent?.bucket {
            HStack(spacing: 4) {
                PixelMark(character: Cast.character(for: row),
                          state: liveMarkState(bucket),
                          size: 16)
                StateMarkView(mark: AgentStateMark(bucket: bucket), size: 10)
                Text(liveLabel(row, bucket))
                    .font(Theme.mono(10))
                    .foregroundStyle(AgentStateMark(bucket: bucket).map(StateMarkView.colour)
                                     ?? Theme.faint)
                if row.isJumpable {
                    Spacer(minLength: 4)
                    jumpChip(to: row,
                             help: "Jump to the session working on this card")
                }
            }
        }
    }

    /// **A row in the `finished` bucket has not necessarily finished.** That
    /// bucket also holds sessions merely quiet past `FINISHED_IDLE_GRACE_SECONDS`,
    /// flagged `alive` — which is exactly why `_reconcile_board` consults the
    /// flag before calling a card's session ended. Reading the bucket name alone
    /// here would have the daemon correctly keeping the card live while the card
    /// told the user its session had finished. `AgentRowView.endReason` already
    /// gates on `alive != true`; this is the same test, not a third convention.
    private func liveLabel(_ row: Agent, _ bucket: String) -> String {
        let who = row.nickname.isEmpty ? String(row.sessionId.prefix(8)) : row.nickname
        // A running goal's pilot idles between wakes by design: the goal is
        // on, so the row says so rather than "idle" or "quiet".
        if card.goalOn && bucket != "running" && bucket != "waiting"
            && (bucket == "sleeping" || row.alive == true) {
            return "\(who) — autopilot on, between cards"
        }
        switch bucket {
        case "running", "waiting", "sleeping":
            return "\(who) — \(AgentStateMark(bucket: bucket)?.word ?? "idle")"
        default: return row.alive == true ? "\(who) — quiet" : "\(who) — finished"
        }
    }

    private func liveMarkState(_ bucket: String) -> Cast.State {
        Cast.state(forBucket: bucket)
    }

    /// The card's verbs, or — while an irreversible verb is armed — its
    /// inline confirmation pair in their place (UI audit B2). A standing
    /// Undo sits above the verbs for its 5 seconds.
    @ViewBuilder
    private var actions: some View {
        if let ask = pendingConfirm {
            confirmBar(ask)
        } else {
            if !facts.undoWords.isEmpty { undoBar }
            verbRows
        }
    }

    @ViewBuilder
    private var verbRows: some View {
        if (BoardColumn(rawValue: card.column) ?? .backlog) == .prep {
            prepActions
        } else if mergeOffered || fixOffered || reviewOffered || isMerging
                    || reviewMergeShown || reviewMergeRunningShown {
            // A Done card with a branch to land: the merge verbs take a
            // line of their own beneath the usual ones, or the row wraps
            // mid-word (`prepActions`' reason).
            VStack(alignment: .leading, spacing: 6) {
                otherActions
                mergeActions
            }
        } else {
            otherActions
        }
    }

    /// Review & merge (outlined where offered: `CardActionWeight`'s Done
    /// verb), MERGE (armed, then confirmed), Fix (armed, then confirmed) and
    /// Run review (one press), the last three dim words. An absent primary
    /// promotes nothing.
    @ViewBuilder
    private var mergeActions: some View {
        HStack(spacing: 8) {
            if reviewMergeShown {
                reviewMergeButton
            } else if reviewMergeRunningShown {
                ReviewMergeRunning(card: card)
                    .foregroundStyle(Theme.dim)
                if card.reviewMergePlace > 0 {
                    // Waiting its turn in the project's line: unarmed and
                    // clear-never-set (`board_unqueue`), a Backlog queue's rule.
                    dimVerb("Take out", armed: false) { leaveReviewMergeLine() }
                }
            }
            if mergeOffered {
                dimVerb(CardMerge.mergeLabel(mergeState: card.mergeState,
                                             armed: false),
                        armed: false) {
                    state.armMerge(card.id)
                }
            } else if isMerging {
                Text(CardMerge.mergeLabel(mergeState: "merging", armed: false))
                    .foregroundStyle(Theme.dim)
            }
            if fixOffered {
                // Fix is the Done card's outlined verb while a merge stands
                // stopped (`CardActionWeight`), a dim word otherwise.
                weighted(.fix) {
                    Button(CardMerge.fixLabel(armed: false)) {
                        state.armFix(card.id)
                    }
                }
            } else if card.mergeFixRunning {
                Text("Fixing…").foregroundStyle(Theme.dim)
            }
            if reviewOffered {
                dimVerb("Review", armed: false) {
                    state.disarm()
                    runReview()
                }
            }
            Spacer(minLength: 0)
        }
        .font(Theme.mono(10))
        // Confirmed and not yet picked up: every merge verb on the card
        // stays disabled until the snapshot shows the daemon took it.
        .disabled(isVerbPressed)
        .opacity(isVerbPressed ? 0.45 : 1)
    }

    /// Review & merge: armed, then confirmed by the inline pair — it ends
    /// in a merge onto main.
    private var reviewMergeButton: some View {
        weighted(.reviewMerge, enabled: !isVerbPressed) {
            Button(CardMerge.reviewMergeLabel(running: false, armed: false)) {
                state.armReviewMerge(card.id)
            }
        }
    }

    /// A dim word that is really a button, `weighted`'s dim branch for a
    /// verb `CardActionWeight` does not name. Not built on `small`, which
    /// disarms before it acts.
    private func dimVerb(_ title: String, armed: Bool,
                         _ action: @escaping () -> Void) -> some View {
        DimVerbFocus { hovered, focused in
            Button(title, action: action)
                .buttonStyle(.plain)
                .controlSize(.small)
                .foregroundStyle(armed ? Theme.attention : Theme.dim)
                .underline(hovered || focused,
                           color: armed ? Theme.attention : Theme.dim)
                .clickable()
        }
    }

    /// Prep carries the widest pair of buttons on the board — **Refine**,
    /// outlined, beside **START** — and a card is only a column wide. Crammed
    /// onto one line beside Details and Delete they wrapped mid-word ("Ref /
    /// ine"), so here the two verbs take a line of their own and the small
    /// neutral controls sit under them, the auto tick beneath the Refine it
    /// belongs to.
    @ViewBuilder
    private var prepActions: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                // Refine leads: it is the column's own verb, and the one
                // `CardActionWeight` outlines here, unless a decision waits:
                // Answer then (Delete still first). Start ▾ survives beside
                // it as dim words because the gate is a confirmation, not a
                // wall — the inline pair says what a press would skip.
                if card.decisionDue { answerButton }
                if card.noWorkDue {
                    // The refinement found nothing to plan: Delete leads, and
                    // closes the planning terminal with the card.
                    noWorkDeleteButton
                } else {
                    if canRefine { refineButton }
                    if canStart { startSplit }
                }
                Spacer(minLength: 0)
            }
            HStack(spacing: 8) {
                small("Details") { openDetail() }
                // Gated on `canRefine` as well as the marker, so the tick
                // appears exactly where a Refine could still happen and
                // disappears with it: there is nothing to arm on a card whose
                // plan has already landed.
                if canRefine {
                    startWhenPlannedTick
                }
                if card.holdsBatchMark { small("Leave batch") { leaveBatch() } }
                Spacer(minLength: 0)
                if card.noWorkDue {
                    // Delete is the primary above; Refine stays reachable.
                    if canRefine { small("Refine") { refine() } }
                } else {
                    deleteButton
                }
            }
        }
        .font(Theme.mono(10))
    }

    @ViewBuilder
    private var otherActions: some View {
        HStack(spacing: 8) {
            small("Details") { openDetail() }
            Spacer(minLength: 0)
            switch BoardColumn(rawValue: card.column) ?? .backlog {
            case .prep:
                EmptyView()
            // `queue` is never a stored column; a queued card's tile reads
            // as its Backlog one.
            case .backlog, .queue:
                if card.decisionDue { answerButton }
                if canStart { startSplit }
                // LEAVE BATCH is drawn below the switch, for every column.
            case .inProgress:
                // Done is the row's outlined verb unless a decision waits,
                // when Answer leads; Back keeps its place beside it and
                // nothing takes a second line.
                if card.decisionDue { answerButton }
                // While somebody is working it, Done is a dim word after
                // these (`CardActionWeight`), so a card can still be
                // finished by hand.
                if card.beingWorked == true && !card.decisionDue { inProgressWords }
                doneButton
                small("Back") { move(to: .backlog) }
                // A card can sit here with nothing progressing it — Dark Army's
                // launcher was off when it was dropped, or the run it had was
                // sent back. Without this the only way to start it is to drag
                // it out and drag it in again, which reads as the board having
                // forgotten how.
                if canStart { startSplit }
            case .done:
                // Opens the card window on the question; the order matters,
                // as `openEditor` disarms.
                small("Reopen") {
                    openDetail()
                    state.askReopen(card)
                }
                if canPromote { small("Promote") { promote() } }
            }
            // A card still carrying a batch mark with no session of its
            // own, in whatever column a drag left it: its one way to a
            // Start of its own is leaving the batch (`board_reset`, which
            // clears the mark) — the words the daemon's refusal names.
            if card.holdsBatchMark { small("Leave batch") { leaveBatch() } }
            deleteButton
        }
        .font(Theme.mono(10))
    }

    private var inProgressWords: some View {
        Text("In progress").foregroundStyle(Theme.dim).lineLimit(1)
    }

    /// Whether pressing **Done** would also clear a session. Moving a card into
    /// Done wraps up the session bound to it, which types `/clear` — so this is
    /// the same pair the daemon's own gate reads off the card (`link_state ==
    /// "live"` with a session id), and nothing more: a card with no live
    /// session has nothing to destroy and keeps its plain single click.
    ///
    /// Read off the card rather than off the agents snapshot on purpose. The
    /// daemon re-checks this at the moment of the write, against the row, and a
    /// second source here would be a gate that disagrees with the real one.
    ///
    /// `dispatching` arms too, and that is the whole reason this is not simply
    /// the daemon's own test. A card is stamped `live` by the bind and the panel
    /// learns it one frame later, so a gate that waited for `live` would draw an
    /// *unarmed* Done for the frame in between — and the daemon, re-reading the
    /// row at the write, would find `live` and clear a session on a single
    /// click. The safe direction for a gate that lags its subject is to
    /// over-arm: an arm on a card that turns out to have nothing to clear costs
    /// one extra press, the other way costs a conversation.
    ///
    /// Codex never arms, because the daemon's matching rung returns silently
    /// there — Dark Army cannot type into a Codex session. A confirm step warning
    /// about an act that cannot happen is the inverse of the rule against a
    /// button that is present and inert.
    private var doneClears: Bool {
        CardVerbRoute.doneClears(card)
    }

    /// Answer on a card waiting on a decision: the tile's one outlined verb
    /// there, in any column but Done. It opens the card window, where the answer field is, and writes nothing.
    private var answerButton: some View {
        weighted(.answer) {
            Button("Answer") { openDetail() }
        }
    }

    /// **Done is a destructive verb now**, on the cards where it reaches a live
    /// session: it moves the card *and* types `/clear` into that session, which
    /// has no undo. Unarmed, it was the one press on this board that could
    /// destroy a conversation by a slip — while `START` and `Delete` either
    /// side of it both arm first. In progress it wears the red outline as the
    /// row's primary (`CardActionWeight`), which is weight, not a gate: the
    /// arm below is still what stands between a click and `/clear`.
    ///
    /// The drag into Done is deliberately still unarmed, and that is not an
    /// inconsistency: `startButton` states the argument and it is unchanged
    /// here — carrying a card across the window is a deliberate gesture, where
    /// a single click is the one thing a slipped hand produces. This arms the
    /// *click*, which is the gesture that argument does not cover.
    ///
    /// The armed label says what it will do rather than "Really?", because the
    /// half a person needs warning about is the half the button does not name.
    private var doneButton: some View {
        weighted(.done, enabled: !isVerbPressed) {
            Button("Done") { pressDone() }
        }
    }

    /// Done's one press. Where it would type `/clear` into a live session it
    /// arms, and the inline pair confirms (`pendingConfirm`); otherwise it
    /// moves the card at once and leaves a 5-second Undo that moves it back
    /// to In progress — a plain update, the link kept (UI audit B2).
    private func pressDone() {
        if doneClears {
            state.armDone(card.id)
            return
        }
        state.disarm()
        move(to: .done)
        let moved = card
        state.offerUndo(card.id, words: "Moved to Done") { [state, client] in
            state.moveCard(moved, to: .inProgress, client: client)
        }
    }

    /// Start, sentence case (UI audit F6). One confirmation rule (B2): a
    /// planned card starts at once — the expected verb, and the drag's own
    /// rule; an unplanned one skips the plan gate, which cannot be taken
    /// back, so it arms and the inline pair confirms with the skip flag.
    /// The armed state lives in `BoardState`, not here, so there is one copy.
    private var startButton: some View {
        weighted(.start, enabled: !startHeld) {
            Button("Start") { pressStart(ownTerminal: false) }
        }
    }

    /// `Start ▾`: Start, and beside it the menu holding Start in a new tab
    /// where that differs from Start (`canSpawnHere`).
    private var startSplit: some View {
        HStack(spacing: 2) {
            startButton
            if canSpawnHere { startHereButton }
        }
    }

    /// The split half of `Start ▾`: a menu whose one item, Start in a new
    /// tab, spawns a terminal Dark Army itself opens (the old HERE). Its own
    /// arm slot, so arming Start cannot fire this or the other way around.
    /// Never the outlined verb.
    private var startHereButton: some View {
        weighted(.startHere, enabled: !startHeld) {
            Menu {
                Button("Start in a new tab") { pressStart(ownTerminal: true) }
                    .accessibilityLabel("Start on Dark Army's own terminal")
            } label: {
                Image(systemName: "chevron.down")
                    .font(.system(size: 9, weight: .semibold))
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
            .clickable()
            .help("Start this assistant on a terminal Dark Army itself opens")
            .accessibilityLabel("More ways to start")
            .accessibilityHint("Start in a new tab: a terminal Dark Army itself opens")
        }
    }

    private func pressStart(ownTerminal: Bool) {
        if startsUnplanned {
            if ownTerminal { state.armHere(card.id) } else { state.arm(card.id) }
            return
        }
        state.disarm()
        start(ownTerminal: ownTerminal)
    }

    /// The Prep column's verb: open a planning session on this card. It is
    /// the column's outlined primary (`CardActionWeight`) — it spends money
    /// and opens a window — but no arm: the session it opens is an
    /// *interview*, which asks before it does anything, so a slipped click
    /// costs a terminal and a question rather than anything irreversible.
    private var refineButton: some View {
        weighted(.refine, enabled: !isRefining) {
            Button("Refine") {
                state.disarm()
                refine()
            }
        }
    }

    /// "Start the work by itself the moment the plan lands." A real
    /// checkbox labelled Start when planned (UI audit F6). Unarmed: setting
    /// it destroys nothing and the undo is unticking it. It arms Dark Army to
    /// take the *ordinary* Start route later — every guard that route runs
    /// still runs — and it is spent on that attempt, so it clears itself once
    /// Dark Army has acted.
    private var startWhenPlannedTick: some View {
        Toggle("Start when planned", isOn: Binding(
            get: { card.startWhenPlanned },
            set: { on in
                state.disarm()
                setStartWhenPlanned(on)
            }))
            .toggleStyle(.checkbox).controlSize(.small)
            .font(Theme.prose(11))
            .foregroundStyle(Theme.dim)
            .accessibilityHint(hardRulesHint)
            .clickable()
    }

    /// The card's project's hard-rules line, for the tick's spoken hint (the
    /// panel draws no tooltips): the daemon's words, `""` where unmeasured.
    private var hardRulesHint: String {
        client.snapshot.enrollment.readiness?.summary(for: card.root)?
            .rules?.line ?? ""
    }

    private func setStartWhenPlanned(_ on: Bool) {
        state.refusals[card.id] = ""
        Task { @MainActor in
            let result = await client.boardStartWhenPlanned(card.id, on: on)
            if !result.ok { state.refusals[card.id] = result.detail }
            await client.refresh()
        }
    }

    /// The only irreversible thing on this board: the store archives nothing, so
    /// a deleted card is gone and whatever somebody typed into it is gone with
    /// it. Hence it always arms, and the inline `Delete card? [Cancel]
    /// [Delete]` pair confirms (UI audit B2), and hence `danger` ink rather
    /// than the neutral row of small buttons beside it.
    private var deleteButton: some View {
        Button("Delete") {
            state.armDelete(card.id)
        }
        .buttonStyle(.plain)
        .controlSize(.small)
        .foregroundStyle(Theme.danger)
        .quietHover()
        .clickable()
        .reportsKeyboardFocus()
    }

    /// A Prep card whose refinement found nothing to plan: Delete is the
    /// column's outlined primary (`CardActionWeight`'s `deleteOffered`). It
    /// arms like the tile's own Delete and the inline pair confirms; the
    /// daemon closes the planning terminal as the card goes.
    private var noWorkDeleteButton: some View {
        weighted(.delete) {
            Button("Delete", action: { state.armDelete(card.id) })
        }
    }

    /// An armed irreversible verb: the question, the confirming word, and
    /// what the confirm does.
    private struct ConfirmAsk {
        let question: String
        let verb: String
        let danger: Bool
        let act: () -> Void
    }

    /// The one armed irreversible verb on this card, if any (UI audit B2:
    /// Delete, Done that clears a session, Start unplanned, Merge, Fix,
    /// Review & merge). `nil` draws the verbs as usual.
    private var pendingConfirm: ConfirmAsk? {
        if isDeleteArmed {
            return ConfirmAsk(question: "Delete card?", verb: "Delete", danger: true) {
                delete()
            }
        }
        if isDoneArmed {
            return ConfirmAsk(question: "Done, and clear its session?",
                              verb: "Done & clear", danger: true) {
                move(to: .done)
            }
        }
        if isArmed {
            return ConfirmAsk(question: "Start without a plan?",
                              verb: "Start unplanned", danger: false) {
                start(skipPlanGate: true)
            }
        }
        if isArmedHere {
            return ConfirmAsk(question: "Start in a new tab without a plan?",
                              verb: "Start unplanned", danger: false) {
                start(skipPlanGate: true, ownTerminal: true)
            }
        }
        if isMergeArmed {
            return ConfirmAsk(question: CardMerge.mergeLabel(mergeState: "", armed: true),
                              verb: "Merge", danger: false) { merge() }
        }
        if isFixArmed {
            return ConfirmAsk(question: CardMerge.fixLabel(armed: true),
                              verb: "Fix", danger: false) { fixMerge() }
        }
        if isReviewMergeArmed {
            return ConfirmAsk(question: CardMerge.reviewMergeLabel(running: false, armed: true),
                              verb: "Review & merge", danger: false) { reviewAndMerge() }
        }
        return nil
    }

    /// The inline confirmation: the question, then Cancel, then the verb —
    /// the confirming press is never where the arming press was.
    private func confirmBar(_ ask: ConfirmAsk) -> some View {
        HStack(spacing: 8) {
            Text(ask.question)
                .font(Theme.prose(11, weight: .medium))
                .foregroundStyle(Theme.attention)
                .lineLimit(1)
            Button("Cancel") { state.disarm() }
                .buttonStyle(AlarmOutline(variant: .quiet, size: 11))
                .clickable()
                .reportsKeyboardFocus()
            Button(ask.verb) {
                state.disarm()
                ask.act()
            }
            .buttonStyle(AlarmOutline(variant: ask.danger ? .danger : .primary, size: 11))
            .clickable()
            .reportsKeyboardFocus()
        }
    }

    /// A reversible verb's 5-second Undo (`BoardState.offerUndo`).
    private var undoBar: some View {
        HStack(spacing: 8) {
            Text(facts.undoWords)
                .font(Theme.prose(11))
                .foregroundStyle(Theme.dim)
                .lineLimit(1)
            Button("Undo") { state.pressUndo() }
                .buttonStyle(.plain)
                .font(Theme.prose(11, weight: .semibold))
                .foregroundStyle(Theme.accent)
                .padding(.horizontal, 3)
                .quietHover()
                .clickable()
                .reportsKeyboardFocus()
        }
    }

    private func chip(_ text: String, muted: Bool = false) -> some View {
        Text(text)
            .font(Theme.mono(9, weight: .medium))
            .foregroundStyle(muted ? Theme.faint : Theme.phosphor)
            .padding(.horizontal, 5)
            .padding(.vertical, 1)
            .overlay(Rectangle().strokeBorder(Theme.control, lineWidth: 1))
    }

    private func small(_ title: String, _ action: @escaping () -> Void) -> some View {
        Button(title) {
            state.disarm()
            action()
        }
        .buttonStyle(.plain)
        .controlSize(.small)
        .foregroundStyle(Theme.faint)
        .padding(.horizontal, 3)
        .quietHover()
        .clickable()
        .reportsKeyboardFocus()
    }

    /// One primary per card, chosen by column (`CardActionWeight`): the
    /// column's verb wears the red outline, every other verb the dim words
    /// `small` uses. This is the one `AlarmOutline` on a card face. Not
    /// built on `small`, which disarms before it acts: an arm-then-confirm
    /// verb drawn through it would disarm and re-arm forever. Each branch
    /// carries its own `.clickable`, so a call site adds none.
    @ViewBuilder
    private func weighted<Content: View>(_ verb: CardActionWeight.Verb,
                                         armed: Bool = false,
                                         enabled: Bool = true,
                                         @ViewBuilder _ button: () -> Content) -> some View {
        if CardActionWeight.isPrimary(verb, column: card.column, kind: card.kind,
                                      reviewMergeOffered: reviewMergeShown,
                                      fixOffered: fixOffered,
                                      answerOffered: card.decisionDue,
                                      deleteOffered: card.noWorkDue,
                                      working: card.beingWorked ?? false) {
            button()
                .buttonStyle(AlarmOutline(filled: true))
                .disabled(!enabled)
                .clickable(enabled)
                .reportsKeyboardFocus()
        } else {
            // A dim word that is really a button says so: the readable dim
            // ink, and an underline the moment the pointer or the keyboard
            // focus lands on it.
            // Built once here: `button` does not escape, the focus
            // wrapper's closure does.
            let verb = button()
            DimVerbFocus { hovered, focused in
                verb
                    .buttonStyle(.plain)
                    .controlSize(.small)
                    .foregroundStyle(armed ? Theme.attention : Theme.dim)
                    .underline(hovered || focused, color: armed ? Theme.attention : Theme.dim)
                    .padding(.horizontal, 3)
                    .quietHover()
                    .disabled(!enabled)
                    .clickable(enabled)
            }
        }
    }

    // MARK: - Verbs

    private func openDetail() {
        state.openEditor(card, client: client)
    }

    /// A click on the tile: moving on disarms, and the card window opens —
    /// except in select mode, where the title and the box are the tick and
    /// a click elsewhere on the tile only moves on.
    private func pressTile() {
        state.disarm()
        guard facts.selectingRow == nil else { return }
        openDetail()
    }

    /// Press-time re-check on purpose: `row` is a snapshot copy and the fleet
    /// moves between draw and press. The daemon's reveal refuses safely
    /// anyway; the guard keeps the silent-looking no-op path out.
    private func jump(to row: Agent) {
        guard row.isJumpable else { return }
        state.disarm()
        state.refusals[card.id] = ""
        if row.ownTerminal {
            // Same destination `Triage.jump` takes: the agent's full pane,
            // which is the live terminal. Never `reveal_session` — a 200
            // there used to post `.panelDidJump` and hide the panel that
            // holds the screen.
            NotificationCenter.default.post(
                name: .panelShowSession, object: row.sessionId,
                userInfo: ["terminal": true])
            return
        }
        Task { @MainActor in
            let result = await client.act("reveal_session", session: row.sessionId)
            // A failed Jump leaves the screen exactly as it was, which is what a
            // dead button looks like — `Triage.jump`'s reasoning, and the reason
            // this does not discard `detail` the way `BoardCardSheet.jump` does.
            if result.ok {
                NotificationCenter.default.post(name: .panelDidJump, object: nil)
            } else {
                state.refusals[card.id] = result.detail
            }
        }
    }

    /// A press on the row: `ProviderChoice.write` turns the tile into the
    /// card's (tool, model) pair — Local is Claude on a local model.
    private func pickAssistant(_ picked: String) {
        guard let write = ProviderChoice.write(picked: picked, tool: card.tool,
                                               model: card.model,
                                               localModels: chrome.localModels)
        else { return }
        if write.tool != card.tool {
            setTool(write.tool, model: write.model)
        } else {
            setTool(nil, model: write.model)
        }
    }

    private func setTool(_ tool: String?, model: String = "") {
        state.disarm()
        Task { @MainActor in
            // `tool` alone for an ordinary pick — the store clears a
            // now-wrong model itself. A pick of Local, or Claude from Local,
            // names the model too, in the same write.
            var fields: [String: String] = [:]
            if let tool { fields["tool"] = tool }
            if tool == nil || !model.isEmpty { fields["model"] = model }
            let result = await client.boardUpdate(card.id, fields: fields)
            state.refusals[card.id] = result.ok ? "" : result.detail
            await client.refresh()
        }
    }


    /// The three verbs are `BoardState`'s now, so the card window presses
    /// the same code as this tile (`startCard` / `refineCard` / `moveCard`);
    /// what stays here is the arm, the label and the layout.
    private func start(skipPlanGate: Bool = false, ownTerminal: Bool = false) {
        PanelUsage.shared.cardVerb(
            skipPlanGate ? .startUnplanned : (ownTerminal ? .startHere : .start),
            via: ownTerminal ? .menu : .tile, column: card.column,
            source: card.source)
        state.startCard(card, client: client, skipPlanGate: skipPlanGate,
                        ownTerminal: ownTerminal)
    }

    private func refine() {
        PanelUsage.shared.cardVerb(.refine, via: .tile, column: card.column, source: card.source)
        state.refineCard(card, client: client)
    }

    /// Every route back into a startable column clears the card's link —
    /// `BoardState.moveCard` states the rule and keeps it.
    private func move(to column: BoardColumn) {
        switch column {
        case .backlog: PanelUsage.shared.cardVerb(.moveBacklog, via: .tile, column: card.column, source: card.source)
        case .inProgress: PanelUsage.shared.cardVerb(.moveInProgress, via: .tile, column: card.column, source: card.source)
        case .done: PanelUsage.shared.cardVerb(.done, via: .tile, column: card.column, source: card.source,
                                               working: card.beingWorked)
        case .prep, .queue: break
        }
        state.moveCard(card, to: column, client: client)
    }

    /// The Reviewed press. Unarmed on purpose — the codebase's stated test is
    /// reversibility-of-consequence, and this destroys nothing: the close
    /// signature stays drawn, the card stays in Done, and a slipped click
    /// costs a dropped highlight. Refusals (a card reopened under the press,
    /// an old daemon without the verb) land in the card's refusal line.
    private func review() {
        state.disarm()
        state.refusals[card.id] = ""
        // No verb un-reviews a card, so the press is held 5 seconds
        // client-side and Undo cancels it (UI audit B2).
        let id = card.id
        let column = card.column
        let source = card.source
        state.hold(id, words: "Marked reviewed") { [state, client] in
            // Counted when the hold sends, never for a press Undo cancelled.
            PanelUsage.shared.cardVerb(.reviewed, via: .tile, column: column,
                                       source: source)
            Task { @MainActor in
                let result = await client.boardReview(id)
                if !result.ok { state.refusals[id] = result.detail }
                await client.refresh()
            }
        }
    }

    /// Promote a finished scout into a Prep build card. Unarmed — it
    /// creates a card and starts nothing, and a second press is refused
    /// in words. No reveal: `post` discards a 200 body, so the new id
    /// is not in hand; the new card is the newest in Prep.
    private func promote() {
        PanelUsage.shared.cardVerb(.promote, via: .tile, column: card.column, source: card.source)
        state.disarm()
        state.refusals[card.id] = ""
        Task { @MainActor in
            let result = await client.boardPromote(card.id)
            if !result.ok { state.refusals[card.id] = result.detail }
            await client.refresh()
        }
    }

    /// MERGE, confirmed: land the card's branch on the local main line. The
    /// daemon answers at once and works in the background, so a refusal in
    /// words is the only thing that comes back here; the progress and the
    /// result ride the card's `merge_line`.
    private func merge() {
        PanelUsage.shared.cardVerb(.merge, via: .tile, column: card.column, source: card.source)
        state.sendVerb(card, client: client) { [client, card] in
            await client.boardMerge(card.id)
        }
    }

    /// Fix, confirmed: start the card's assistant in the card's folder.
    private func fixMerge() {
        PanelUsage.shared.cardVerb(.fix, via: .tile, column: card.column, source: card.source)
        state.sendVerb(card, client: client) { [client, card] in
            await client.boardMergeFix(card.id)
        }
    }

    /// Take a card out of its project's Review & merge line. Unarmed: it
    /// starts and destroys nothing, and the undo is pressing Review & merge
    /// again (at the back of the line).
    private func leaveReviewMergeLine() {
        PanelUsage.shared.cardVerb(.unqueue, via: .tile, column: card.column, source: card.source)
        state.disarm()
        state.refusals[card.id] = ""
        Task { @MainActor in
            let result = await client.boardUnqueue(card.id)
            if !result.ok { state.refusals[card.id] = result.detail }
            await client.refresh()
        }
    }

    /// Review & merge, confirmed: the daemon reviews the branch, fixes what it
    /// finds on the card branch and merges once the reviewer's terminal
    /// closes. A refusal in words is all that comes back here.
    private func reviewAndMerge() {
        PanelUsage.shared.cardVerb(.reviewMerge, via: .tile, column: card.column, source: card.source)
        state.sendVerb(card, client: client) { [client, card] in
            await client.boardReviewMerge(card.id)
        }
    }

    /// Run review. Unarmed, `promote`'s shape: it changes no files, and a
    /// second press is refused in words while one is running.
    private func runReview() {
        PanelUsage.shared.cardVerb(.reviewRun, via: .tile, column: card.column, source: card.source)
        state.sendVerb(card, client: client) { [client, card] in
            await client.boardReviewRun(card.id)
        }
    }

    /// Take a waiting card out of its batch: the existing reset, which
    /// clears the batch mark with the link (the daemon's `reset_card`).
    private func leaveBatch() {
        PanelUsage.shared.cardVerb(.leaveBatch, via: .tile, column: card.column, source: card.source)
        clearErrorQuietly()
    }

    /// The Clear press (an error line): the existing reset.
    private func clearError() {
        PanelUsage.shared.cardVerb(.reset, via: .tile, column: card.column, source: card.source)
        clearErrorQuietly()
    }

    private func clearErrorQuietly() {
        Task { @MainActor in
            let result = await client.boardReset(card.id)
            state.refusals[card.id] = result.ok ? "" : result.detail
            await client.refresh()
        }
    }

    private func delete() {
        PanelUsage.shared.cardVerb(.delete, via: .tile, column: card.column, source: card.source)
        let id = card.id
        state.deleting.insert(id)
        state.refusals[id] = ""
        Task { @MainActor in
            let result = await client.boardDelete(id)
            if !result.ok {
                // The card is staying, so the fade and the spinner have to go
                // with it, or a refusal reads as a delete that is still running.
                state.deleting.remove(id)
                state.refusals[id] = result.detail
            }
            await client.refresh()
        }
    }
}

/// Hover and keyboard focus for one dim card verb, handed to the closure
/// that draws it, so `weighted` can underline a dim word the moment the
/// pointer or the focus lands on it. One per verb: a shared flag would
/// underline every verb on the card at once.
private struct DimVerbFocus<Content: View>: View {
    @ViewBuilder let content: (_ hovered: Bool, _ focused: Bool) -> Content
    @State private var hovered = false
    @FocusState private var focused: Bool

    var body: some View {
        content(hovered, focused)
            .focused($focused)
            .onHover { hovered = $0 }
            // The claim, from this wrapper's own focus: a second `.focused`
            // on one view would split it.
            .modifier(ClaimsKeyboardFocus(focused: focused))
    }
}

/// A tile redraws when what it draws differs: its card, the board-wide
/// chrome, the three fleet rows it names and its `BoardTileFacts`. The client
/// and the state are the same objects for every tile and are held for the
/// verbs, so they take no part (`.equatable()` at the call site).
extension BoardCardView: Equatable {
    static func == (a: BoardCardView, b: BoardCardView) -> Bool {
        a.card == b.card && a.chrome == b.chrome && a.facts == b.facts
            && a.face == b.face
            && a.agent == b.agent && a.authorAgent == b.authorAgent
            && a.refinerAgent == b.refinerAgent
            && a.reviewerAgent == b.reviewerAgent
    }
}

/// The running preparation's step line: the daemon's own `line`, plus the
/// setup step's running time through `PrepareClock` while the window is on
/// screen (`client.visible`, the `InboxView` gate). A leaf, so only a
/// preparing card observes the client; the tile itself still observes nothing.
struct PrepareStepLine: View {
    let prep: WorktreePrepare
    @ObservedObject var client: DaemonClient
    let font: Font

    var body: some View {
        if prep.stepStartedAt > 0, !prep.failed, client.visible {
            TimelineView(Clocks.SecondHand()) { context in
                text(now: context.date.timeIntervalSince1970)
            }
        } else if prep.stepStartedAt > 0, !prep.failed {
            text(now: Date().timeIntervalSince1970)
        } else {
            text(now: 0)
        }
    }

    private func text(now: Double) -> some View {
        Text(PrepareClock.line(prep.line, running: !prep.failed,
                               startedAt: prep.stepStartedAt, now: now))
            .font(font)
            .monospacedDigit()
            .foregroundStyle(Theme.dim)
            .fixedSize(horizontal: false, vertical: true)
    }
}
