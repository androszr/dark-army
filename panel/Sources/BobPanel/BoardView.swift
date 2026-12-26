import AppKit
import SwiftUI

// MARK: - The view

/// A search phrase that names exactly one card: `#card` followed by the
/// leading hex digits of a card id.
///
/// Pure statics, `BoardSearchBar`'s testability shape. It is an ordinary
/// search — it rides `state.query`, the × CLEAR button and Escape clear it,
/// and typing over it makes it a text search again — so "the narrowing never
/// lifts itself" holds by construction: nothing but the user writes `query`
/// after the gesture that aimed the board.
enum CardToken {
    /// The one place the marker is spelled.
    static let marker = "#card"

    /// The hex prefix this query names, or nil where it is ordinary text.
    ///
    /// The whole query must be the marker, whitespace, and one word of hex
    /// digits — nothing before it and nothing after. A bare marker, a marker
    /// mid-sentence, extra words or a non-hex word are all ordinary searches.
    static func parse(_ query: String) -> String? {
        let trimmed = query.trimmingCharacters(in: .whitespacesAndNewlines)
        let parts = trimmed.split(whereSeparator: { $0.isWhitespace })
        guard parts.count == 2 else { return nil }
        guard parts[0].lowercased() == marker else { return nil }
        let token = parts[1].lowercased()
        guard !token.isEmpty,
              token.allSatisfy({ $0.isHexDigit }) else { return nil }
        return token
    }

    /// Every hex prefix the query names: the marker followed by **one or
    /// more** hex words — `#card ab12cd34 ef56ab78` names two cards, the
    /// phrase a line's WAITS mark writes for the cards it waits on. Nil where
    /// the query is ordinary text; `parse` is this with exactly one word.
    static func parseAll(_ query: String) -> [String]? {
        let trimmed = query.trimmingCharacters(in: .whitespacesAndNewlines)
        let parts = trimmed.split(whereSeparator: { $0.isWhitespace })
        guard parts.count >= 2,
              parts[0].lowercased() == marker else { return nil }
        let tokens = parts.dropFirst().map { $0.lowercased() }
        guard tokens.allSatisfy({ !$0.isEmpty && $0.allSatisfy(\.isHexDigit) })
        else { return nil }
        return tokens
    }

    /// The phrase that names several cards at once, in the order given.
    /// One id is `query(for:)`'s phrase exactly.
    static func query(forIds ids: [String]) -> String {
        ([marker] + ids.map { String($0.prefix(8)) }).joined(separator: " ")
    }

    /// The chip while a phrase naming several cards is up.
    static func chipLabel(count: Int) -> String {
        "⌗ \(count) cards"
    }

    /// Prefix matching: an id is 32 hex characters and the phrase carries the
    /// first eight of them.
    static func matches(token: String, cardId: String) -> Bool {
        cardId.lowercased().hasPrefix(token)
    }

    /// The phrase that names this card, in the panel's existing short-id
    /// convention.
    static func query(for card: BoardCard) -> String {
        "\(marker) \(card.id.prefix(8))"
    }

    /// The chip drawn beside the field while a token is up. The title is the
    /// **first** card in snapshot order the token matches — a hand-typed
    /// one-character token can name several, which is search behaviour rather
    /// than an error.
    static func chipLabel(resolvedTitle: String?) -> String {
        let title = (resolvedTitle ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        return title.isEmpty ? "⌗ card not on the board" : "⌗ \(title)"
    }
}

struct BoardView: View {
    /// Reduce Motion, handed to every `Motion` call on the board.
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// Held, **not observed**: the verbs and the press-time reads go through
    /// it, but the board redraws on `feed` — the client republishes on every
    /// agents frame, and observing it re-ran the board and every card each
    /// time a tool changed anywhere on the fleet.
    let client: DaemonClient
    /// What the board draws from: the board, the fleet rows its cards name,
    /// the card faces' board-wide facts — each republished only on change.
    @ObservedObject var feed: BoardFeed
    /// The Done column's fetch state, which `doneEmptyLine` draws. Its own
    /// publisher, observed here because the client no longer is.
    @ObservedObject var doneArchive: DoneArchive
    @ObservedObject var state: BoardState
    /// START PROJECT on the Backlog heading. **Nil is how the press stays
    /// absent** — launching switched off — and it is drawn only while the
    /// project picker names exactly one project, so there is a folder to
    /// aim at. Called with that project's root.
    var onStartProject: ((String) -> Void)? = nil
    /// The `RUN n/m` picker on the In progress heading: `(root, rung)`, 0 for
    /// back to the machine default. Same single-project rule.
    var onSetLimit: ((String, Int) -> Void)? = nil
    /// The card-isolation switch on the In progress heading: `(root, on)`.
    /// Same single-project rule; drawn only for a git project.
    var onSetIsolation: ((String, Bool) -> Void)? = nil
    /// The AppKit scroll view under `rows`, captured by `ScrollViewFinder`
    /// so the reveal can wait for the narrowed layout's frame rather than
    /// guess a delay, and move the clip to it in one animated step. Nothing
    /// else uses it.
    @State private var scroller: NSScrollView?
    /// The card the next reported frame should scroll to. Set by `reveal`,
    /// spent by the first frame the card reports (`revealLanded`), so the scroll
    /// happens once per reveal and never re-runs on every frame the scroll
    /// itself changes.
    @State private var pendingScrollCard: String?
    /// The tripped projects whose Resume press is in flight (`resume`).
    @State private var resumingTrips: Set<String> = []
    /// Where each epic and row heading sits in the viewport, and the one a
    /// fold just pressed (`BoardScrollAnchor`). A reference held in `@State`
    /// and never observed: a heading reporting its frame on every scroll step
    /// must not redraw the board.
    @State private var anchor = BoardScrollAnchor()
    /// The row heading drawn pinned over the top of the board, and how far
    /// the next row's heading has pushed it up (`pinnedHeading`). Written
    /// only when it changes, from the headings' reported frames.
    @State private var pinnedRow: PinnedRow?
    /// Bumped by every reveal and folded into the row stack's `.id`, so a
    /// reveal always lays the board out afresh. Without it a reveal over a
    /// search that was *already* up (both queries non-empty, so no fold
    /// changes and the `.id` stays put) kept the lazy stack's retained
    /// section heights and scroll offset from the old, longer result: the
    /// one revealed card sat outside the viewport, never laid out, never
    /// reported its frame, and the board read as empty. A second press on
    /// the same card reported no *new* frame either, so it did nothing.
    @State private var revealEpoch = 0
    @FocusState private var searchFieldFocused: Bool
    /// The drafts list. `@State` on the view is enough — the sheet is modal,
    /// and its own arms live inside it for `BoardCardSheet`'s stated reason:
    /// a shared `BoardState` slot would leave something behind it armed after
    /// it closed.
    @State private var showingDrafts = false
    /// This redraw's `BoardVisible`, for the row functions — see
    /// `BoardVisible.Slot`.
    private let visibleSlot = BoardVisible.Slot()

    /// The memberwise signature every call site already uses, spelled out so
    /// the two observed publishers come off the client.
    init(client: DaemonClient, state: BoardState,
         onStartProject: ((String) -> Void)? = nil,
         onSetLimit: ((String, Int) -> Void)? = nil,
         onSetIsolation: ((String, Bool) -> Void)? = nil) {
        self.client = client
        _feed = ObservedObject(wrappedValue: client.boardFeed)
        _doneArchive = ObservedObject(wrappedValue: client.doneArchive)
        _state = ObservedObject(wrappedValue: state)
        self.onStartProject = onStartProject
        self.onSetLimit = onSetLimit
        self.onSetIsolation = onSetIsolation
    }

    private var board: Board { feed.board }

    /// The visible cards of this redraw, computed once at the top of `body`.
    private var visible: BoardVisible { visibleSlot.value }

    /// Recompute this redraw's `BoardVisible` into the slot. `body` calls it
    /// first; a `BoardRowRedraw` calls it again before drawing its row, so
    /// a row redrawn on its own reads the current filter, never the pass
    /// of whichever body last ran.
    private func refreshVisible() {
        visibleSlot.refresh(board: board, state: state)
    }

    var body: some View {
        refreshVisible()
        return VStack(spacing: 0) {
            MacOutcomeProjects(client: client)
            if !board.available {
                unavailable
            } else if board.isStoreEmpty {
                empty
            } else {
                searchBar
                createRow
                mergeTripBanners
                if visible.anyVisible || board.doneCount > 0 {
                    rows
                } else {
                    noMatches
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
        .preferredColorScheme(.dark)
        .onChange(of: board) { _, new in
            noteReviewMergeAllBusy(new.cards.filter(ReviewMergeAll.busy).map(\.id))
            state.reconcile(with: new)
        }
        // The panel's own presses — the band's ⌗, the detail header's chip,
        // a banner — arrive here. Resolved against the *current* snapshot:
        // a card that left the board between the press and this frame is
        // not revealed and the board is left exactly as it was, so a search
        // cannot be narrowed to a card that is not there to scroll to.
        .onChange(of: state.revealRequest) { _, request in
            guard let request,
                  let card = board.cards.first(where: { $0.id == request.id })
            else { return }
            reveal(card)
        }
        // A line's WAITS mark: narrow to the cards it waits on. The ones no
        // longer on the board are left out; none left is the board as it was.
        .onChange(of: state.filterRequest) { _, request in
            guard let request else { return }
            let cards = request.ids.compactMap { id in
                board.cards.first(where: { $0.id == id })
            }
            guard !cards.isEmpty else { return }
            if cards.count == 1 { reveal(cards[0]); return }
            narrow(to: cards)
        }
        // The card screen is **not** a sheet any more: it is its own ordinary
        // window, driven off the same single `state.editing` slot by the
        // controller in the card-window file. Nothing to present here — and
        // the refusal that used to block an interactive dismiss while
        // `state.composerSaving` now lives in that controller's
        // `windowShouldClose`. Nothing in *this* file names that window: the
        // reveal above aims the board and opens nothing, and a grep for the
        // type here is the acceptance check that says so.
        // The plan gate's confirmation. On `BoardView`, deliberately not on
        // the card view: the board redraws on every frame and a card
        // vanishing mid-flap would dismiss its own dialog. `presenting:`
        // hands the held move to the buttons so the action never has to read
        // a slot the dismissal may already have cleared. A dialog is a sheet
        // on macOS, and `PanelExit.requested` already ends attached sheets
        // before quitting — nothing new to do there.
        .confirmationDialog(
            // Two rungs, two questions. A card whose *approved* plan has been
            // edited since is not an unplanned card, and a dialog that said so
            // would be asking somebody to agree to something that is not true.
            (state.pendingUnplanned?.planChanged ?? false)
                ? "Start with a changed plan?" : "Start without a plan?",
            isPresented: unplannedDialogShown,
            titleVisibility: .visible,
            presenting: state.pendingUnplanned
        ) { pending in
            Button(pending.planChanged
                   ? (pending.dispatches ? "Start with the changed plan"
                                         : "Move with the changed plan")
                   : (pending.dispatches ? "Start without a plan"
                                         : "Move without a plan")) {
                confirmUnplanned(pending)
            }
            .cursorAffordances(true)
            Button("Cancel", role: .cancel) { state.pendingUnplanned = nil }
                .cursorAffordances(true)
        } message: { pending in
            // What is being *skipped*, in words — the gesture cannot see the
            // gate, so the dialog is where the discard is said out loud.
            if pending.planChanged {
                Text("The plan file has been edited since somebody approved "
                     + "it, so what runs is not the wording that was read.")
            } else {
                Text(pending.dispatches
                     ? "No interview, no written plan, no acceptance checklist — "
                       + "the assistant starts from the card text alone."
                     : "No interview, no written plan, no acceptance checklist — "
                       + "the card moves with nothing behind it.")
            }
        }
    }

    // MARK: - Paused projects

    /// One banner per tripped project the filter shows, above the rows: the
    /// daemon's line and a Resume button (`MergeTripBanner`).
    @ViewBuilder
    private var mergeTripBanners: some View {
        ForEach(board.mergeTrips.filter { state.showsProject($0.project) }) { trip in
            MergeTripBanner(trip: trip,
                            refusal: state.refusals[trip.root] ?? "",
                            busy: resumingTrips.contains(trip.root)) {
                resume(trip)
            }
        }
    }

    /// The press: one request, the refusal kept against the project, then a
    /// fresh reading (`InboxView.write`'s shape).
    private func resume(_ trip: MergeTrip) {
        guard !resumingTrips.contains(trip.root) else { return }
        resumingTrips.insert(trip.root)
        Task { @MainActor in
            let result = await client.boardMergeTripResume(root: trip.root)
            state.refusals[trip.root] = result.ok ? "" : result.detail
            resumingTrips.remove(trip.root)
            await client.refresh()
        }
    }

    // MARK: - Revealing a card

    /// The coordinate space the revealed card reports its frame in: the
    /// scroll view's viewport, so the frame is where the card is *on screen*
    /// and the document position is that plus the clip's current origin.
    static let scrollSpace = "boardScroll"

    /// Narrow the board to several cards at once, `reveal`'s rules without
    /// the scroll and the glow: widen the project filter for each, write the
    /// one `#card` phrase naming them all, take the caret out of the field.
    private func narrow(to cards: [BoardCard]) {
        for card in cards { state.includeProjectInFilter(card.project) }
        searchFieldFocused = false
        state.query = CardToken.query(forIds: cards.map(\.id))
        revealEpoch &+= 1
    }

    /// Put one card in front of the reader: widen whatever hides it, narrow
    /// the search to it alone, scroll it into view and glow it briefly.
    private func reveal(_ card: BoardCard) {
        // Widen, never clear: the ticks persist to disk, and an automated
        // reveal must not erase a selection the user made by hand
        // (`PanelView.showCard`'s rule).
        state.includeProjectInFilter(card.project)
        // Narrow the board to this one card, the way a search does. This
        // overwrites whatever the user had typed — deliberate: the press is an
        // explicit aim at this card, and `PanelView.showCard` already behaves
        // this way. Only the user takes it back off (× CLEAR, Escape, typing
        // over it); no card move and no session ending lifts it.
        // The caret leaves the field too: a press is not typing, and a caret
        // left in it would make the next letters edit the token.
        searchFieldFocused = false
        state.query = CardToken.query(for: card)
        state.revealedCard = card.id
        // In a compact row the revealed card stays open after the glow
        // fades: a card that shut again 2.5s later moved everything under
        // it, and its close chevron opened it instead.
        state.openedLine = card.id
        // A fresh layout for the narrowed board (`revealEpoch`).
        revealEpoch &+= 1
        let id = card.id
        // The scroll itself waits for the card's frame: the narrowed board
        // has to be laid out first, and the revealed card reports its frame
        // (`revealLanded`) once it is — no guessed delay.
        pendingScrollCard = id
        Task { @MainActor in
            try? await Task.sleep(for: .milliseconds(2500))
            // Still this card: a second press before the fade must not have
            // its own glow cut short by the first one's timer.
            if state.revealedCard == card.id {
                Motion.animate(.easeOut(duration: 0.3), reduced: reduceMotion) {
                    state.revealedCard = nil
                }
            }
        }
    }

    /// The revealed card's frame, reported by the card itself once the
    /// narrowed board has laid it out. One shot per reveal: the frame changes
    /// on every scroll step, and re-aiming on each would restart the
    /// animation for ever.
    private func revealLanded(_ id: String, _ frame: CGRect) {
        guard pendingScrollCard == id else { return }
        pendingScrollCard = nil
        scrollRevealed(to: frame)
    }

    /// Scroll the board so `frame` — the revealed card, in `scrollSpace` —
    /// sits at the centre of the viewport, clamped to the document. One
    /// axis: the board is a vertical scroll and nothing is ever off to the
    /// right. AppKit rather than `ScrollViewProxy` so the scroll can be
    /// keyed off the card's *reported* frame (see `scroller`).
    private func scrollRevealed(to frame: CGRect) {
        guard let scrollView = scroller, frame.width > 0 else { return }
        let clip = scrollView.contentView
        let viewport = clip.bounds.size
        let doc = scrollView.documentView?.bounds.size ?? viewport
        let current = clip.bounds.origin
        let target = NSPoint(
            x: current.x,
            y: (current.y + frame.midY - viewport.height / 2)
                .clamped(to: 0...max(0, doc.height - viewport.height)))
        NSAnimationContext.runAnimationGroup { context in
            context.duration = 0.18
            context.allowsImplicitAnimation = true
            clip.animator().setBoundsOrigin(target)
            scrollView.reflectScrolledClipView(clip)
        }
    }

    /// The revealed card reports where it is, so the reveal can scroll it
    /// into view once the narrowed board has laid it out. Only that card:
    /// every other card reports nothing. This is the board's one
    /// `GeometryReader`, shared by the tiles and Queue's lines, and it
    /// measures the card, never the window. It hands the frame straight to
    /// `revealLanded`, never through a preference: a preference key on every
    /// tile made SwiftUI combine the key across the whole board on each
    /// layout, the single largest cost of opening or folding a row
    /// (6 Dec 2026).
    @ViewBuilder
    private func revealProbe(_ card: BoardCard) -> some View {
        if state.revealedCard == card.id {
            GeometryReader { geo in
                let frame = geo.frame(in: .named(Self.scrollSpace))
                Color.clear
                    .onAppear { revealLanded(card.id, frame) }
                    .onChange(of: frame) { _, now in revealLanded(card.id, now) }
            }
        }
    }

    /// The probe a fold anchor rides on (`BoardScrollAnchor`).
    private func anchorProbe(_ key: String) -> AnchorProbe {
        AnchorProbe(key: key, space: Self.scrollSpace) { key, frame in
            anchorLanded(key, frame)
        }
    }

    /// Fold or open the thing under `key` without moving the reader.
    ///
    /// The row stack is eager (`rows`), so a fold only changes what is
    /// under the pressed heading and the heading itself stays where it was.
    /// Two cases still need the board moved, and the anchor covers both: a
    /// row folded from its *pinned* copy, whose real heading sits above the
    /// viewport — it comes back to the top, where the press was — and the
    /// document shrinking under a board scrolled to its end. The heading's
    /// place in the viewport is recorded before the press and restored from
    /// the frames it reports afterwards (`BoardScrollAnchor`).
    private func keepInPlace(_ key: String, _ toggle: () -> Void) {
        if let was = anchor.frames[key]?.minY {
            anchor.arm(key, y: max(0, was))
        }
        toggle()
        guard anchor.isPending else { return }
        // A heading whose frame the fold did not change reports nothing;
        // correct it from the frame it last reported.
        DispatchQueue.main.async {
            guard anchor.isPending, !anchor.landed,
                  let frame = anchor.frames[key] else { return }
            anchorLanded(key, frame)
        }
    }

    /// A heading's viewport frame: remembered, and while its press is
    /// pending, the board shifts by however far it moved. A row heading's
    /// frame also decides which heading is pinned over the board.
    private func anchorLanded(_ key: String, _ frame: CGRect) {
        if BoardScrollAnchor.isRowFrame(key) { repin() }
        guard let delta = anchor.report(key, frame), let scrollView = scroller else { return }
        let clip = scrollView.contentView
        let room = max(0, (scrollView.documentView?.frame.height ?? 0) - clip.bounds.height)
        let y = (clip.bounds.origin.y + delta).clamped(to: 0...room)
        guard abs(y - clip.bounds.origin.y) > 0.5 else { return }
        clip.setBoundsOrigin(NSPoint(x: clip.bounds.origin.x, y: y))
        scrollView.reflectScrolledClipView(clip)
    }

    /// Which row heading is pinned: the last one scrolled above the top
    /// whose row still reaches into the viewport, pushed up by the next.
    private func repin() {
        let columns = BoardColumn.shown(for: board)
        let now = BoardScrollAnchor.pinned(
            tops: columns.map { anchor.frames[BoardScrollAnchor.rowKey($0)] },
            end: anchor.frames[BoardScrollAnchor.rowsEndKey]?.minY)
            .map { PinnedRow(column: columns[$0.index], offset: $0.offset) }
        if now != pinnedRow { pinnedRow = now }
    }

    /// The pinned copy of a row heading, over the top of the scroll — what
    /// the lazy stack's pinned section headers used to draw. The same
    /// heading, press, menu and drop target, without the frame probe: only
    /// the heading in the stack reports where the row is.
    @ViewBuilder
    private var pinnedHeading: some View {
        if let pinned = pinnedRow {
            BoardRowRedraw(state: state, feed: feed,
                           archive: doneArchive, rowDrag: state.drag.row(pinned.column),
                           refresh: refreshVisible) {
                rowHeadingStrip(pinned.column)
            }
            .offset(y: pinned.offset)
        }
    }

    /// Read-only in the getter and clearing in the setter, `sheetTarget`'s
    /// shape: dismissing the dialog by any route lands in one place.
    private var unplannedDialogShown: Binding<Bool> {
        Binding(
            get: { state.pendingUnplanned != nil },
            set: { if !$0 { state.pendingUnplanned = nil } })
    }

    /// Replay the held move with the skip flag set — through the same verbs
    /// the unheld gesture would have used, resolved against the *current*
    /// snapshot: the card can have moved or died while the dialog was up.
    private func confirmUnplanned(_ pending: PendingMove) {
        state.pendingUnplanned = nil
        guard let card = board.cards.first(where: { $0.id == pending.cardId })
        else { return }
        if !pending.dispatches {
            // Launcher off: a plain move, confirmed. Reorder when the drop
            // named a slot, update otherwise.
            Task { @MainActor in
                let result: ActionResult
                if let beforeId = pending.beforeId {
                    result = await client.boardReorder(
                        card.id, column: pending.column, beforeId: beforeId,
                        skipPlanGate: true)
                } else {
                    result = await client.boardUpdate(
                        card.id, fields: ["column_name": pending.column],
                        skipPlanGate: true)
                }
                state.refusals[card.id] = result.ok ? "" : result.detail
                await client.refresh()
            }
            return
        }
        Task { @MainActor in
            let result = await state.dispatchStart(
                card.id, client: client, skipPlanGate: true,
                ownTerminal: pending.ownTerminal)
            if !result.ok {
                state.refusals[card.id] = result.detail
                await client.refresh()
                return
            }
            if let beforeId = pending.beforeId {
                let placed = await client.boardReorder(
                    card.id, column: pending.column, beforeId: beforeId,
                    skipPlanGate: true)
                if !placed.ok { state.refusals[card.id] = placed.detail }
            }
            await client.refresh()
        }
    }

    /// The one empty state (Q9, `Blankslate`), with the log one press away:
    /// the log is where the reason is.
    private var unavailable: some View {
        Blankslate(mark: .symbol("exclamationmark.triangle"),
                   heading: BlankslateCopy.boardUnavailableHeading,
                   line: BlankslateCopy.boardUnavailableLine,
                   action: BlankslateAction(title: BlankslateCopy.boardUnavailableAction) {
                       Panel.send(action: "open_log")
                   })
            .background(Theme.well)
    }

    /// The one empty state (Q9). The absence is explained rather than left
    /// mysterious: Codex and Grok have no channel, so they cannot author
    /// cards and there is no second route. Never drawn while nothing is
    /// enrolled — the first-run checklist covers the board then (B5).
    private var empty: some View {
        Blankslate(mark: .symbol("rectangle.split.3x1"),
                   heading: BlankslateCopy.boardEmptyHeading,
                   line: BlankslateCopy.boardEmptyLine,
                   action: BlankslateAction(title: BlankslateCopy.boardEmptyAction) {
                       state.openComposer(defaultProject: defaultProject,
                                          defaultRoot: defaultRoot,
                                          offeredTools: board.tools,
                               preferredTool: board.defaultTool)
                   })
            .background(Theme.well)
    }

    /// The chip's words while a `#card` phrase is up, or nil where the query
    /// is ordinary text: the one card's title (or that it is gone), or how
    /// many cards a phrase naming several narrows to.
    ///
    /// Computed from the query each frame; no stored state. Resolution is the
    /// **first** match in snapshot order, which is deterministic.
    private var pinnedCardTitle: String? {
        guard let tokens = CardToken.parseAll(state.query) else { return nil }
        if tokens.count > 1 { return CardToken.chipLabel(count: tokens.count) }
        let title = board.cards.first {
            CardToken.matches(token: tokens[0], cardId: $0.id)
        }?.title ?? ""
        return CardToken.chipLabel(resolvedTitle: title.isEmpty ? nil : title)
    }

    /// Always on once there is a card to find. A board you cannot search
    /// is a pile, and this one is already past that.
    private var searchBar: some View {
        let chrome = BoardSearchBar.chrome(queryEmpty: state.query.isEmpty)
        return VStack(spacing: 0) {
        GlassGroup(spacing: 8) {
        HStack(spacing: 8) {
            GlassCluster(horizontal: 12, vertical: 5) {
            HStack(spacing: 8) {
            Text(">")
                .font(Theme.mono(12, weight: .medium))
                .foregroundStyle(Theme.phosphor)
            TextField("grep title, summary…", text: $state.query)
                .textFieldStyle(.plain)
                .font(Theme.mono(12))
                .foregroundStyle(Theme.phosphorBright)
                .focused($searchFieldFocused)
                .frame(maxWidth: BoardSearchBar.fieldMaxWidth, alignment: .leading)
            }
            }
            if let title = pinnedCardTitle {
                // Non-interactive: it says *why* the board looks narrow. The
                // clear affordance is the × beside it, unchanged.
                Text(title)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.phosphor)
                    .lineLimit(1)
                    .padding(.horizontal, AlarmOutline.hPad)
                    .padding(.vertical, AlarmOutline.vPad)
                    .overlay {
                        RoundedRectangle(cornerRadius: 3)
                            .stroke(Theme.phosphor.opacity(0.5),
                                    lineWidth: AlarmOutline.stroke)
                    }
            }
            if chrome.showClear {
                Button {
                    state.query = ""
                    searchFieldFocused = false
                } label: {
                    Text(BoardSearchBar.clearLabel)
                }
                .buttonStyle(AlarmOutline(color: Theme.phosphor, size: 10))
                .clickable()
            }
            filterMenu
            Spacer(minLength: 16)
        }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        filterChips
        }
        .backgroundUnlessGlass(Theme.bar)
        .onChange(of: searchFieldFocused) { _, focused in
            state.searchFocused = focused
        }
        .onChange(of: state.searchFocused) { _, focused in
            if !focused { searchFieldFocused = false }
        }
    }

    /// The height the chip row takes under the search bar.
    private static let chipRowHeight: CGFloat = 30

    /// The Filter beside the search (`BoardFacets`): who added a card, its
    /// kind, area, assistant and "needs you". The Added-by section is drawn
    /// only where the daemon composes a source.
    private var filterMenu: some View {
        Menu {
            if board.cardSourceSupported {
                Section("Added by") {
                    ForEach(BoardFacets.sources, id: \.self) { value in
                        facetItem(.source, value, BoardFacets.sourceName(value))
                    }
                }
            }
            Section("Kind") {
                ForEach(BoardFacets.kinds, id: \.self) { value in
                    facetItem(.kind, value,
                              BoardFacets.chipLabel(.kind, value))
                }
            }
            Section("Area") {
                ForEach(BoardFacets.areaSlugs, id: \.self) { slug in
                    facetItem(.area, slug, Areas.name(slug))
                }
            }
            if !board.tools.isEmpty {
                Section("Assistant") {
                    ForEach(board.tools, id: \.self) { tool in
                        facetItem(.tool, tool,
                                  BoardFacets.chipLabel(.tool, tool))
                    }
                }
            }
            Section("Needs you") {
                facetItem(.needsYou, "needs_you", "Needs you")
            }
            if !state.facets.isEmpty {
                Divider()
                Button("Clear filters") { state.clearFacets() }
            }
        } label: {
            Text(state.facets.isEmpty
                 ? "FILTER" : "FILTER \(state.facets.activeCount)")
                .font(Theme.mono(10, weight: .medium))
                .foregroundStyle(Theme.phosphor)
                .fixedSizeWhenGlass()
                .padding(.horizontal, AlarmOutline.hPad)
                .padding(.vertical, AlarmOutline.vPad / 2)
                .modifier(FilterChipLook())
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .clickable()
        .accessibilityLabel("Filter the board")
        .accessibilityHint("Narrow the board by who added a card, its kind, area or assistant, or whether it needs you")
    }

    @ViewBuilder
    private func facetItem(_ facet: BoardFacets.Facet, _ value: String,
                           _ title: String) -> some View {
        Button {
            state.toggleFacet(facet, value)
        } label: {
            if state.facets.has(facet: facet, value: value) {
                Label(title, systemImage: "checkmark")
            } else {
                Text(title)
            }
        }
    }

    /// One removable chip per active choice. A row that scrolls sideways
    /// rather than clipping or overlapping the search box.
    @ViewBuilder
    private var filterChips: some View {
        let chips = BoardFacets.chips(state.facets, areaName: Areas.name)
        if !chips.isEmpty {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 6) {
                    ForEach(chips, id: \.self) { chip in
                        Button {
                            state.toggleFacet(chip.facet, chip.value)
                        } label: {
                            Text("× \(chip.label)")
                                .font(Theme.mono(10))
                                .foregroundStyle(Theme.phosphor)
                                .padding(.horizontal, AlarmOutline.hPad)
                                .padding(.vertical, 3)
                                .overlay {
                                    RoundedRectangle(cornerRadius: 3)
                                        .stroke(Theme.phosphor.opacity(0.5),
                                                lineWidth: AlarmOutline.stroke)
                                }
                        }
                        .buttonStyle(.plain)
                        .clickable()
                        .accessibilityLabel("Remove the \(chip.label) filter")
                    }
                }
                .padding(.horizontal, 14)
            }
            .frame(height: Self.chipRowHeight)
        }
    }

    /// Hairline lives here so the chrome block has exactly one rule under
    /// it, not two a band apart.
    private var createRow: some View {
        GlassGroup(spacing: 8) {
        HStack(spacing: 8) {
            Button {
                state.openComposer(defaultProject: defaultProject,
                                   defaultRoot: defaultRoot,
                                   offeredTools: board.tools,
                               preferredTool: board.defaultTool)
            } label: {
                Text("+ New card")
            }
            .buttonStyle(GlassOutlineButtonStyle())
            .clickable()
            // Absent rather than inert at zero, the house rule: a button that
            // can do nothing is a row the ⋯ menu's sweep took four out for.
            if !state.drafts.isEmpty {
                Button {
                    showingDrafts = true
                } label: {
                    Text("Drafts (\(state.drafts.count))")
                }
                .buttonStyle(GlassOutlineButtonStyle())
                .clickable()
            }
            Spacer()
        }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .backgroundUnlessGlass(Theme.bar)
        .overlay(alignment: .bottom) {
            GlassReader { on in
                if !on { Rectangle().fill(Theme.hair).frame(height: 1) }
            }
        }
        // A sheet on the panel window, not a second `NSWindow`. `CardWindow` became a window so a half-typed card
        // could be *minimised and left*; a drafts list is pick-one-and-dismiss
        // with nothing to leave open, and a window would cost a controller, a
        // key-monitor guard and a widened SSE occlusion gate for a surface
        // that gains nothing from any of them.
        .sheet(isPresented: $showingDrafts) {
            DraftsSheet(client: client, state: state)
                .cursorAffordances(true)
        }
    }

    private var noMatches: some View {
        VStack(spacing: 6) {
            Text("no cards match")
                .font(Theme.prose(15, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
            Text(CardToken.parseAll(state.query).map {
                    $0.count > 1 ? "those cards are no longer on the board."
                                 : "that card is no longer on the board."
                 }
                 ?? (state.query.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                     && !state.facets.isEmpty
                     ? BoardFacets.noMatchLine(state.facets)
                     : "“\(state.query)” is not in a title or a summary."))
                .font(Theme.mono(11))
                .foregroundStyle(Theme.faint)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .padding(24)
        .background(Theme.well)
        .scanlinesUnlessGlass()
    }

    private var doneCount: Int { board.doneCount }

    /// Which rows are drawn folded right now, search overrides included —
    /// the same list the row stack's identity is built from.
    private var doneScope: BulkClearDoneScope {
        BulkClearDoneScope(board: board)
    }

    /// The scope the open confirmation was armed with: every project or one.
    private var armedDoneScope: BulkClearDoneScope? {
        switch state.clearDoneGate {
        case .firstConfirmation(let scope), .finalConfirmation(let scope),
             .requesting(let scope), .awaitingSnapshot(let scope):
            return scope
        case .idle:
            return nil
        }
    }

    private func armDone(_ scope: BulkClearDoneScope) {
        state.armClearDone(scope: scope)
        if state.rowFolded(.done) { state.toggleRowFold(.done) }
    }

    /// One vertical scroll over the rows — Prep, Backlog, Queue, In progress,
    /// Done, top to bottom — each a `Section` whose pinned header is its
    /// heading, so a heading stays above the row it names while the row
    /// scrolls under it. **One axis.** The four side-by-side 600pt columns
    /// this replaced were wider than the pane on most windows and forced a
    /// two-axis scroll in which a revealed card could sit off the right edge
    /// looking like it was not there; a row's cards wrap as tiles instead
    /// (`rowTiles`), so nothing is ever to the right of the pane. A folded
    /// row draws its heading alone; a search (and a reveal is a search)
    /// draws every row open — `BoardState.rowFolded` states the rule.
    private var rows: some View {
        ScrollView(.vertical) {
            // **Eager, not lazy** (13 Dec 2026). A `LazyVStack` guesses the
            // height of every child it has not drawn, and each row here is one
            // tall child: a row above the viewport, re-guessed whenever the
            // rows below changed height — an epic opening, a started card
            // leaving Backlog — moved everything under the reader, and a fold
            // that rebuilt the stack threw every measured height away. A plain
            // stack measures what it draws, so a change can only move what is
            // below it, and the place the person pressed stays put. The row
            // headings still pin (`pinnedHeading`), drawn over the scroll.
            VStack(alignment: .leading, spacing: 0) {
                ForEach(BoardColumn.shown(for: board)) { column in
                    // Each piece in a `BoardRowRedraw`: a row re-runs its own
                    // content when the board state, the feed or the archive
                    // publishes, without waiting for this body (23 Sep 2026).
                    BoardRowRedraw(state: state, feed: feed,
                                   archive: doneArchive, rowDrag: state.drag.row(column),
                                   refresh: refreshVisible) {
                        rowHeading(column)
                    }
                    BoardRowRedraw(state: state, feed: feed,
                                   archive: doneArchive, rowDrag: state.drag.row(column),
                                   refresh: refreshVisible) {
                        if !state.rowFolded(column) {
                            if column == .queue {
                                queueRow
                            } else {
                                rowTiles(column)
                            }
                        }
                    }
                }
                // Where the last row ends: the Done heading stops pinning here.
                Color.clear.frame(height: 0)
                    .modifier(anchorProbe(BoardScrollAnchor.rowsEndKey))
                // The Deploy group under Done (docs/deploy.md): what is
                // merged but not yet on each project's remote. Not a
                // column — no card moves into it; it draws the daemon's
                // `board.deploy` and is absent when nothing is unpushed.
                DeployGroupView(client: client, feed: feed, state: state,
                                onCard: { id in
                                    if let card = board.cards.first(where: { $0.id == id }) {
                                        reveal(card)
                                    }
                                })
                // The Live group under Deploy (docs/deploy.md, *Live*): the
                // road's last stage — deployed cards for a week, or until
                // Clear. A row opens the card.
                LiveGroupView(client: client, feed: feed, state: state,
                              onCard: { id in
                                  if let card = board.cards.first(where: { $0.id == id }) {
                                      state.openEditor(card, client: client)
                                  }
                              })
            }
            // A reveal lays the board out afresh (`revealEpoch`) so the
            // revealed card reports a frame to scroll to even when the search
            // was already up; a project choice does too, starting the new
            // board at its top. A fold does **not**: rebuilding on a fold was
            // what threw the measured heights away and moved the reader.
            .id(RowStackIdentity(revealEpoch: revealEpoch,
                                 projects: state.projectFilter.sorted()))
            .background(ScrollViewFinder { scroller = $0 })
        }
        .coordinateSpace(name: Self.scrollSpace)
        .overlay(alignment: .top) { pinnedHeading }
        .clipped()
        // Another project's board starts at its top: the old offset can lie
        // past the end of the new, shorter document.
        .onChange(of: state.projectFilter) { _, _ in
            guard let scrollView = scroller else { return }
            let clip = scrollView.contentView
            clip.setBoundsOrigin(NSPoint(x: clip.bounds.origin.x, y: 0))
            scrollView.reflectScrolledClipView(clip)
        }
        .background(Theme.well)
        .scanlinesUnlessGlass()
        .overlay { VignetteOverlay() }
    }

    /// What the Done heading says when the row under it draws nothing.
    ///
    /// The count this line names is store-wide, so a blank row beneath it is
    /// the one thing this must never leave unexplained. Until the archive has
    /// landed the row is *incomplete*, not empty, and it says so; a fetch
    /// that failed says that and offers to ask again. Only once the archive is
    /// in hand is the old sentence the honest one — a search that matched
    /// nothing.
    @ViewBuilder
    private var doneEmptyLine: some View {
        switch doneArchive.state {
        case .loading:
            LoadingLine(text: "Reading the \(doneCount) finished items…",
                        font: Theme.mono(10), color: Theme.faint)
        case .failed:
            VStack(alignment: .leading, spacing: 2) {
                Text("Could not read the finished items.")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
                Button("Retry") { client.retryDoneArchive() }
                    .buttonStyle(.plain)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.phosphor)
                    .clickable()
            }
        case .ready:
            Text("\(doneCount) Done items exist across all projects, "
                 + "but none are in this search or recent preview.")
                .font(Theme.mono(10))
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// One row's heading: the chevron, the `[ TITLE ] count` line and its
    /// caption, pinned above the row. The whole strip is a press that folds
    /// the row, and a drop target that moves a card into the row — **the
    /// folded heading still accepts a drop**, resolved to the same move the
    /// tiles' `.column` is, so a card can be filed into a folded pile
    /// without opening it. Its slot value is its own (`.heading`), never the
    /// tiles' `.column`: two views writing one value into the shared hover
    /// slot is how a late leave from one wiped the tint of the other
    /// (`BoardDropTarget`). Opaque background, because the tiles scroll
    /// under it. The Done heading keeps the bulk-clear control and the
    /// empty line while the row is open — row chrome, not card content —
    /// and drops both when folded: the reader folded it away.
    private func rowHeading(_ column: BoardColumn) -> some View {
        rowHeadingStrip(column)
            .modifier(anchorProbe(BoardScrollAnchor.rowKey(column)))
            .modifier(BoardFrameReport(key: BoardScrollAnchor.rowKey(column)))
    }

    /// The heading itself, shared by the row's own heading and its pinned
    /// copy (`pinnedHeading`).
    private func rowHeadingStrip(_ column: BoardColumn) -> some View {
        let folded = state.rowFolded(column)
        // `BoardVisible.headingCount`: the row's visible cards, and the
        // store-wide Done count only while nothing narrows the board.
        let counted = visible.headingCount(
            column, storeDone: board.doneShownCount,
            archiveReady: doneArchive.state == .ready)
        let displayedCount = counted.map(String.init) ?? "…"
        // The heading and the tiles are one row to the eye, so either
        // being the target lights both.
        let targeted = state.drag.dropTarget?.row == column
        return VStack(alignment: .leading, spacing: 1) {
            HStack(spacing: 6) {
                // Rotated rather than swapped for a second glyph, so the
                // chevron animates between the two states — `SectionHeader`'s.
                // Hidden from VoiceOver: the label below says "folded" or
                // "open" in words, and a spoken "chevron down" beside it
                // would be the state said twice, once as a picture.
                Image(systemName: "chevron.down")
                    .font(.system(size: 9, weight: .semibold))
                    .rotationEffect(.degrees(folded ? -90 : 0))
                    .foregroundStyle(Theme.subtle)
                    .accessibilityHidden(true)
                // Name, then the count in a pill (UI audit B6).
                Text(column.title)
                    .font(Theme.Text.body.prose(.semibold))
                    .foregroundStyle(Theme.text)
                    .accessibilityHidden(true)
                // Full ink, not `muted`: a lone digit on the `raised` pill
                // must read at a glance, at the `meta` size (and to the heading
                // redraw test, which reads it back off the pixels).
                Text(displayedCount)
                    .font(Theme.Text.meta.mono(.semibold))
                    .foregroundStyle(Theme.text)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 1)
                    .background(Capsule().fill(Theme.raised))
                    .accessibilityHidden(true)
                Spacer()
                if column == .prep { newCardButton }
                rowMenu(column)
            }
            // The caption shows only while the row is empty, and says what
            // the button does (UI audit B6): an occupied row explains itself.
            if visible.cards(column).isEmpty {
                Text(column.caption)
                    .font(Theme.Text.meta.prose())
                    .foregroundStyle(Theme.muted)
            }
            if !folded { projectControl(column) }
            // A selecting row keeps its batch control when folded: the
            // ticks survive the fold, so the count and Cancel must too.
            if state.selectingRow == column {
                rowBatchControl(column)
            }
            if column == .done && !folded {
                reviewMergeAllControl
            }
            if column == .done && !folded && doneCount > 0
                && board.hasSafeDoneClearToken {
                clearDoneControl(scope: armedDoneScope ?? doneScope)
            }
            // Also when a narrowed heading reads "…" over a failed fetch:
            // the heading waits on the finished list, so the Retry that
            // fetches it must be on screen even with some Done cards shown.
            if column == .done && !folded && doneCount > 0
                && (visible.cards(.done).isEmpty
                    || (visible.narrowed && doneArchive.state == .failed)) {
                doneEmptyLine
            }
        }
        .padding(.horizontal, 12)
        .padding(.top, 8)
        .padding(.bottom, 6)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        // Tint first, bar second: the inner background is drawn in front,
        // and an opaque bar in front of the tint would hide the hover.
        .background(targeted ? Theme.phosphor.opacity(0.10) : Color.clear)
        .background(Theme.bar)
        .overlay(alignment: .top) {
            if targeted {
                Rectangle().fill(Theme.phosphor).frame(height: 2)
            }
        }
        .overlay(alignment: .bottom) {
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
        // The whole strip is the hit area, not just the text.
        .contentShape(Rectangle())
        .onTapGesture { keepInPlace(BoardScrollAnchor.rowKey(column)) { state.toggleRowFold(column) } }
        .clickable()
        // The strip is one element to VoiceOver — a button that says the
        // pile, its count and whether it is folded, and folds on activate —
        // the phone heading's own label, so the two surfaces read alike.
        .accessibilityElement(children: .contain)
        .accessibilityLabel(
            "\(column.title), \(displayedCount) cards, "
            + (folded ? "folded" : "open"))
        .accessibilityHint(folded ? "Shows the cards" : "Hides the cards")
        .accessibilityAddTraits([.isHeader, .isButton])
        .accessibilityAction { keepInPlace(BoardScrollAnchor.rowKey(column)) { state.toggleRowFold(column) } }
        .dropDestination(for: String.self) { ids, _ in
            handleDrop(ids, fallback: .heading(column))
            return true
        } isTargeted: { hovering in
            state.noteHover(.heading(column), hovering: hovering)
        }
    }

    /// `+` on the Prep heading: the composer, whose card lands in Prep.
    private var newCardButton: some View {
        Button {
            state.openComposer(defaultProject: defaultProject,
                               defaultRoot: defaultRoot,
                               offeredTools: board.tools,
                               preferredTool: board.defaultTool)
        } label: {
            Image(systemName: "plus")
                .font(.system(size: 12, weight: .semibold))
                .frame(width: 24, height: 24)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .foregroundStyle(Theme.phosphor)
        .quietHover()
        .clickable()
        .accessibilityLabel("New card")
    }

    /// Whether the row offers Select at all — Dark Army may start sessions
    /// and two of its drawn cards could be ticked. Absent, never inert.
    private func offersSelect(_ column: BoardColumn, chrome: BoardChrome) -> Bool {
        !RowSelection.verb(column, count: 0).isEmpty && chrome.dispatchEnabled
            && RowSelection.offersSelect(column, cards: visible.cards(column),
                                         chrome: chrome)
    }

    /// The heading's `⋯` (UI audit B6): Select…, Review & merge all and
    /// Clear done (one project's, or every project's), each only where it can act; the menu is absent when
    /// none can. Each item is the first press of its control, which draws
    /// its own confirmation under the heading.
    @ViewBuilder
    private func rowMenu(_ column: BoardColumn) -> some View {
        let canSelect = offersSelect(column, chrome: feed.chrome)
            && state.selectingRow != column
        let mergeAll = column == .done && state.reviewMergeAllBatch.isEmpty
            && !ReviewMergeAll.ids(board.cards).isEmpty
        let clearDone = column == .done && doneCount > 0
            && board.hasSafeDoneClearToken && state.clearDoneGate == .idle
        if canSelect || mergeAll || clearDone {
            Menu {
                if canSelect {
                    Button("Select…") { state.enterRowSelection(column) }
                }
                if mergeAll {
                    Button("Review & merge all") {
                        state.disarm()
                        state.reviewMergeAllArmed = true
                        if state.rowFolded(column) { state.toggleRowFold(column) }
                    }
                }
                if clearDone { clearDoneMenuItems }
            } label: {
                Image(systemName: "ellipsis")
                    .font(.system(size: 12, weight: .semibold))
                    .frame(width: 24, height: 24)
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
            .clickable()
            .accessibilityLabel("\(column.title) actions")
        }
    }

    /// Done's two clears: one project's, listed by name with its number,
    /// and every project's. Menu rows, so the hand is inert on them.
    @ViewBuilder
    private var clearDoneMenuItems: some View {
        if !board.doneScopes.isEmpty {
            Menu("Clear done in one project") {
                ForEach(DoneScopeMenu.ordered(
                    board.doneScopes, filter: state.projectFilter)) { one in
                    Button(DoneScopeMenu.title(one, among: board.doneScopes)) {
                        armDone(BulkClearDoneScope(
                            one, among: board.doneScopes))
                    }
                    .clickable()
                }
            }
        }
        Button("Clear done in every project…") { armDone(doneScope) }
            .clickable()
    }

    /// The row's select mode — Select…, then Refine n together / Cancel — for
    /// the rows `RowSelection` gives a verb (Prep, here). Drawn while that
    /// row is selecting, and otherwise only where Dark Army may start
    /// sessions and the row shows at least two cards that could be ticked:
    /// absent, never inert. Another row's select mode hides this one's
    /// SELECT, so one selection is ever on screen.
    @ViewBuilder
    private func rowBatchControl(_ column: BoardColumn) -> some View {
        let chrome = feed.chrome
        let selecting = state.selectingRow == column
        if RowSelection.verb(column, count: 0).isEmpty {
            EmptyView()
        } else if selecting || offersSelect(column, chrome: chrome) {
            // Another row's SELECT stays drawn while one row selects: taking
            // it away shortened that heading and moved every card below it
            // (28 Sep 2026). Pressing it moves select mode to that row, which
            // `enterRowSelection` already does cleanly.
            RowBatchControl(
                column: column,
                count: state.rowSelection.count,
                selecting: selecting,
                refusal: state.rowBatchRefusal,
                onSelect: { state.enterRowSelection(column) },
                onCancel: { state.exitRowSelection() },
                onDisarm: { state.rowBatchArmed = false },
                onFire: {
                    // Backlog arms first and fires on the second press — a
                    // batch Start opens a terminal, the single START's
                    // argument; Prep's Refine fires at once, as its tile's
                    // Refine does.
                    if column == .backlog {
                        state.pressStartSelected(board: board, client: client)
                    } else {
                        state.refineSelected(board: board, client: client)
                    }
                },
                armed: column == .backlog && state.rowBatchArmed)
            .padding(.top, 4)
        }
    }

    /// The per-project control a heading carries — START PROJECT under
    /// Backlog, the `RUN n/m` capacity picker under In progress — drawn
    /// only where the picker has named **one** project and its cards name a
    /// folder. Both used to live on the rail's pipeline band; the cards it
    /// drew are these rows, so the two controls moved onto them.
    @ViewBuilder
    private func projectControl(_ column: BoardColumn) -> some View {
        if let project = state.singleProject {
            switch column {
            case .backlog:
                let ready = board.backlog(in: project)
                let root = BoardProjectControls.projectRoot(cards: ready)
                if let onStartProject, !root.isEmpty {
                    StartProjectButton(report: state.refusals[root] ?? "") {
                        onStartProject(root)
                    }
                    .padding(.top, 4)
                }
            case .inProgress:
                let running = board.running(in: project)
                let queued = board.queued(in: project)
                let cards = running + queued + board.backlog(in: project)
                let root = BoardProjectControls.projectRoot(cards: cards)
                let showsRun = onSetLimit != nil && !root.isEmpty
                    && BoardProjectControls.showsRunHeading(running: running.count,
                                                            queued: queued.count)
                // The isolation switch is independent of the RUN heading: a
                // project with nothing running still decides where its next
                // Start works. Its state is the daemon's, off the cards.
                let isoCards = board.cards.filter { $0.project == project }
                let isoRoot = BoardProjectControls.projectRoot(cards: isoCards)
                let isolation = BoardProjectControls.isolationState(cards: isoCards)
                let showsIsolation = onSetIsolation != nil && !isoRoot.isEmpty
                    && !isolation.isEmpty
                if showsRun || showsIsolation {
                    HStack(spacing: 8) {
                        if showsRun, let onSetLimit {
                            RunLimitPicker(
                                count: running.count,
                                limit: BoardProjectControls.resolvedLimit(
                                    cards: cards, fallback: board.parallelLimit),
                                defaultLimit: board.parallelLimit,
                                overridden: board.parallelOverrides[root] != nil,
                                choices: board.parallelChoices,
                                onSetLimit: { onSetLimit(root, $0) })
                        }
                        if showsIsolation, let onSetIsolation {
                            IsolationSwitch(on: isolation == "on") {
                                onSetIsolation(isoRoot, $0)
                            }
                        }
                    }
                    .padding(.top, 2)
                }
            case .prep, .queue, .done:
                EmptyView()
            }
        }
    }

    /// One tile with its gap, drag and drop — what each row's grid draws,
    /// whether the row is grouped under epics or not.
    @ViewBuilder
    private func tileCell(_ item: BoardTileItem, column: BoardColumn,
                          compact: Bool) -> some View {
        let card = item.card
                    HStack(alignment: .top, spacing: 0) {
                        // A compact row has no gap beside a card: a release
                        // on a line lands before it (`.card`), which is the
                        // placement the gap gives, and 48 gaps would put
                        // the air back that the lines took out.
                        if !compact {
                            gapView(column, beforeId: card.id, axis: .vertical)
                        }
                        BoardCardView(client: client, state: state,
                                      facts: item.facts,
                                      card: card,
                                      chrome: item.chrome,
                                      agent: agent(for: card),
                                      authorAgent: authorAgent(for: card),
                                      refinerAgent: refinerAgent(for: card),
                                      reviewerAgent: reviewerAgent(for: card),
                                      face: item.face)
                            .equatable()
                            // A line takes the row's width, and so does
                            // the card opened among them: a tile capped at
                            // a column's width left most of the row empty
                            // beside it.
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(.vertical, item.face == .opened ? 6 : 0)
                            // The payload is the card id, not the card: a
                            // drop is resolved against the *current*
                            // snapshot on the way in, so a card that moved
                            // or was deleted while the pointer was down
                            // cannot be acted on as the copy that was
                            // picked up.
                            .background { revealProbe(card) }
                            .draggable(card.id)
                            .dropDestination(for: String.self) { ids, _ in
                                handleDrop(ids, fallback: .card(card.id))
                                return true
                            } isTargeted: { hovering in
                                state.noteHover(.card(card.id), row: column, hovering: hovering)
                            }
                            .contextMenu { epicMenu(card, column: column) }
                    }
    }

    /// The right-click verbs that place a card in an epic, in Prep and
    /// Backlog only. Each is a person's placement: the daemon pins the card
    /// so a later regroup never undoes it.
    @ViewBuilder
    private func epicMenu(_ card: BoardCard, column: BoardColumn) -> some View {
        if BoardEpics.groups(column.rawValue) {
            let mine = board.epics.filter {
                $0.id != card.epicId && ($0.root == card.root || $0.project == card.project)
            }
            if !mine.isEmpty {
                Menu("Move to epic") {
                    ForEach(mine) { epic in
                        Button(epic.title.isEmpty ? "Epic" : epic.title) {
                            state.moveCardToEpic(card.id, epicId: epic.id, client: client)
                        }
                    }
                }
            }
            Button("New epic from this card") { state.createEpic(from: card, client: client) }
            if !card.epicId.isEmpty {
                Button("Take out of epic") {
                    state.moveCardToEpic(card.id, epicId: "", client: client)
                }
                let order = epicOrder(card.epicId)
                if let at = order.firstIndex(of: card.id) {
                    if at > 0 {
                        Button("Move earlier in epic") {
                            state.moveCardToEpic(card.id, epicId: card.epicId,
                                                 before: order[at - 1], client: client)
                        }
                    }
                    if at < order.count - 1 {
                        Button("Move later in epic") {
                            // Inserted before the card two places on, or last.
                            state.moveCardToEpic(
                                card.id, epicId: card.epicId,
                                before: at + 2 < order.count ? order[at + 2] : "",
                                client: client)
                        }
                    }
                }
            }
        }
    }

    /// The Queue row's cards (`BoardQueueRow`): lines, never trays, with a
    /// drop on the row's empty space resolved like its heading.
    private var queueRow: some View {
        let cards = visible.cards(.queue)
        let targeted = state.drag.dropTarget?.row == .queue
        let needs = Set(cards.filter {
            $0.needsYou || agent(for: $0)?.bucket == "waiting"
        }.map(\.id))
        return VStack(alignment: .leading, spacing: 0) {
            BoardQueueRow(
                board: board, cards: cards, searching: !state.query.isEmpty,
                openedProjects: state.openedQueueLines,
                singleProject: state.singleProject != nil,
                revealed: state.revealedCard, refusals: state.refusals,
                needsYou: needs,
                showAll: { state.openedQueueLines.insert($0) },
                open: { card in
                    state.disarm()
                    state.openEditor(card, client: client)
                },
                move: { card, move, via in queueMove(card, move, via: via) },
                takeOut: { card, via in takeOut(card, via: via) },
                drop: { ids, card in handleDrop(ids, fallback: .card(card.id)) },
                hover: { card, hovering in
                    state.noteHover(.card(card.id), row: .queue, hovering: hovering)
                },
                probe: { AnyView(revealProbe($0)) })
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
        .padding(.horizontal, 12)
        .padding(.bottom, 6)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .background(targeted ? Theme.phosphor.opacity(0.10) : Color.clear)
        .contentShape(Rectangle())
        .onTapGesture { state.disarm() }
        .dropDestination(for: String.self) { ids, _ in
            handleDrop(ids, fallback: .column(.queue))
            return true
        } isTargeted: { hovering in
            state.noteHover(.column(.queue), hovering: hovering)
        }
    }

    /// One move in the queue, from a button, a menu or a drag.
    private func queueMove(_ card: BoardCard, _ move: BoardQueueMove, via: CardVia) {
        let line = BoardQueueRow.line(card.project, in: board)
        guard let before = move.beforeId(card.id, in: line) else { return }
        sendQueueMove(card, before: before, verb: move.verb, via: via)
    }

    private func sendQueueMove(_ card: BoardCard, before: String,
                               verb: CardVerb, via: CardVia) {
        state.disarm()
        PanelUsage.shared.cardVerb(verb, via: via, column: BoardColumn.queue.rawValue,
                                   source: card.source)
        Task { @MainActor in
            let result = await client.boardQueueMove(card.id, beforeId: before)
            state.refusals[card.id] = result.ok ? "" : result.detail
            await client.refresh()
        }
    }

    private func takeOut(_ card: BoardCard, via: CardVia) {
        state.disarm()
        PanelUsage.shared.cardVerb(.unqueue, via: via, column: BoardColumn.queue.rawValue,
                                   source: card.source)
        Task { @MainActor in
            let result = await client.boardUnqueue(card.id)
            state.refusals[card.id] = result.ok ? "" : result.detail
            await client.refresh()
        }
    }

    /// A card released on Queue from Backlog or Prep: the same as pressing
    /// Start, with the same questions first. With a free place it starts at
    /// once; otherwise the daemon queues it at the back. With the launcher
    /// off the daemon refuses in words.
    private func join(_ card: BoardCard) {
        state.disarm()
        if card.isRefining {
            state.refusals[card.id] =
                "this card is being refined — wait for the planner"
            return
        }
        if board.dispatchEnabled && card.tool.isEmpty {
            state.refusals[card.id] =
                "Choose an assistant on the card first — dropping it here starts one."
            return
        }
        if board.dispatchEnabled && card.planPath.isEmpty && !card.isScout {
            state.pendingUnplanned = PendingMove(
                cardId: card.id, column: BoardColumn.inProgress.rawValue,
                beforeId: nil, dispatches: true)
            return
        }
        start(card)
    }

    /// The epic's cards in its own order: rank, unranked last, then the
    /// board's order.
    private func epicOrder(_ epicId: String) -> [String] {
        board.cards.enumerated()
            .filter { $0.element.epicId == epicId }
            .sorted { a, b in
                let ra = BoardEpics.rank(a.element.epicRank)
                let rb = BoardEpics.rank(b.element.epicRank)
                let ka = ra == 0 ? Int.max : ra
                let kb = rb == 0 ? Int.max : rb
                return ka != kb ? ka < kb : a.offset < b.offset
            }
            .map { $0.element.id }
    }

    /// The "No epic" section a row with epics ends in: its own foldable
    /// heading (no START, no menu) over every card that belongs to none.
    @ViewBuilder
    private func looseSection(_ column: BoardColumn, all: [BoardCard],
                              mine: [BoardTileItem], compact: Bool,
                              known: Set<String>,
                              title: String = BoardEpics.looseTitle) -> some View {
        let key = BoardEpics.looseKey(column.rawValue)
        let folded = BoardEpics.drawnFolded(key, folds: state.epicFolds,
                                            searching: !state.query.isEmpty)
        EpicHeading(
            epicId: key, title: title, count: mine.count, folded: folded,
            showsStart: false, startArmed: false, inPrep: 0, renaming: false,
            showsMenu: false, report: "",
            onToggle: { keepInPlace(key) { state.toggleEpicFold(key, known: known) } },
            onStart: {}, onRename: { _ in }, onBeginRename: {}, onDelete: {},
            onDropCards: { ids in
                for id in ids where all.contains(where: { $0.id == id }) {
                    state.moveCardToEpic(id, epicId: "", client: client)
                }
            })
            .modifier(anchorProbe(key))
        if !folded {
            RowCardStack(compact: compact, items: mine) {
                ForEach(mine) { item in
                    tileCell(item, column: column, compact: compact)
                }
            }
        }
    }

    /// One goal's autopilot band in a row: a tray headed
    /// `Autopilot · <goal>`, with the goal's stage bar across the whole
    /// board, folding per goal and per row (`BoardAutopilot.foldKey`). No
    /// START, no menu and no drop: the pilot decides what belongs to a goal.
    @ViewBuilder
    private func autopilotSection(_ goalId: String, column: BoardColumn,
                                  mine: [BoardTileItem], compact: Bool,
                                  known: Set<String>) -> some View {
        let key = BoardAutopilot.foldKey(goal: goalId, row: column.rawValue)
        let goal = board.cards.first { $0.id == goalId }
        let slot = Dictionary(uniqueKeysWithValues:
            BoardEpics.stageRows.enumerated().map { ($0.element, $0.offset) })
        let stages = board.cards.lazy
            .filter { $0.goalId == goalId && $0.id != goalId }
            .reduce(into: BoardEpics.stageRows.map { _ in 0 }) { acc, card in
                if let at = slot[card.column] { acc[at] += 1 }
            }
        let folded = BoardEpics.drawnFolded(key, folds: state.epicFolds,
                                            searching: !state.query.isEmpty)
        VStack(alignment: .leading, spacing: 8) {
            EpicHeading(
                epicId: key,
                title: BoardAutopilot.title(goalTitle: goal?.title ?? ""),
                count: mine.count, folded: folded,
                showsStart: false, startArmed: false, inPrep: 0, renaming: false,
                showsMenu: false, stages: stages, report: "",
                onToggle: { keepInPlace(key) { state.toggleEpicFold(key, known: known) } },
                onStart: {}, onRename: { _ in }, onBeginRename: {}, onDelete: {},
                onDropCards: { _ in })
                .modifier(anchorProbe(key))
            if !folded {
                RowCardStack(compact: compact, items: mine) {
                    ForEach(mine) { item in
                        tileCell(item, column: column, compact: compact)
                    }
                }
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .background(RoundedRectangle(cornerRadius: 12).fill(Theme.surface))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(Theme.phosphor.opacity(0.35),
                                                         lineWidth: 1))
        .padding(.vertical, 4)
    }

    /// One epic's heading and, unless folded, its tiles.
    @ViewBuilder
    private func epicSection(_ epicId: String, column: BoardColumn,
                             all: [BoardCard], mine: [BoardTileItem],
                             compact: Bool, known: Set<String>,
                             tally: EpicTally) -> some View {
        let epic = board.epics.first { $0.id == epicId }
        let members = tally.members[epicId] ?? []
        let plannedCount = column == .backlog
            ? members.filter { !$0.planPath.isEmpty && $0.batchRank.isEmpty }.count : 0
        let stages = tally.stages[epicId] ?? BoardEpics.stageRows.map { _ in 0 }
        // Cards of this epic in Prep: the first stage.
        let others = stages.first ?? 0
        let folded = BoardEpics.drawnFolded(epicId, folds: state.epicFolds,
                                            searching: !state.query.isEmpty)
        // This row's copy of the heading, the one a press anchors on.
        let probe = BoardScrollAnchor.epicKey(epicId, row: column)
        // The epic's tray: one step lighter than the row, holding its heading,
        // its stage bar and, unless folded, its tiles reflowing as before.
        VStack(alignment: .leading, spacing: 8) {
            EpicHeading(
                epicId: epicId,
                title: epic?.title ?? "",
                count: members.count,
                folded: folded,
                showsStart: plannedCount > 0 && board.dispatchEnabled && board.startEpicSupported,
                startArmed: state.epicStartArmed == epicId,
                inPrep: column == .backlog ? others : 0,
                renaming: state.renamingEpic == epicId,
                stages: stages,
                planned: plannedCount,
                report: state.refusals[epicId] ?? "",
                onToggle: { keepInPlace(probe) { state.toggleEpicFold(epicId, known: known) } },
                onStart: { state.pressStartEpic(epicId, client: client) },
                onRename: { state.renameEpic(epicId, to: $0, client: client) },
                onBeginRename: { state.renamingEpic = epicId },
                onDelete: { state.deleteEpic(epicId, client: client) },
                onDropCards: { ids in
                    for id in ids where all.contains(where: { $0.id == id }) {
                        state.moveCardToEpic(id, epicId: epicId, client: client)
                    }
                })
                .modifier(anchorProbe(probe))
            if !folded {
                RowCardStack(compact: compact, items: mine) {
                    ForEach(mine) { item in
                        tileCell(item, column: column, compact: compact)
                    }
                }
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .background(RoundedRectangle(cornerRadius: 12).fill(Theme.surface))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(Theme.hair, lineWidth: 1))
        .padding(.vertical, 4)
    }

    /// One row's cards, as tiles that wrap to the pane: an adaptive grid
    /// between `PanelMetrics.boardTileMin` and `PanelMetrics.boardColumn`
    /// wide, as many per line as fit, one per line on a narrow window. No
    /// `GeometryReader` — the grid measures nothing, it is offered the
    /// pane's width and reflows. **No `ScrollView` of its own** — the
    /// scroll is `rows`', or four scroll views would let the rows scroll
    /// independently, and a card is read against its neighbours.
    ///
    /// A row is natural height and its whole area is a drop target by
    /// construction: the grid, the trailing gap and the padding all sit
    /// inside the one `.contentShape`, so a release anywhere in the row —
    /// beside the last tile on a half-filled line included — lands on
    /// `.column`.
    private func rowTiles(_ column: BoardColumn) -> some View {
        let all = visible.cards(column)
        // A compact row draws every card: a line is cheap to lay out, and
        // a row held back at `rowTileCap` could not be read for what is
        // worth starting, which is what the lines are for.
        let compact = state.rowCompact(column)
        let (cards, held) = BoardVisible.shown(
            all, column: column,
            expanded: compact || state.expandedRows.contains(column),
            searching: !state.query.isEmpty)
        // With cards held back, the row's trailing gap drops before the first
        // of them — where the drop visibly lands — never after the last card
        // of the whole column, which is off the screen.
        let tailBefore = held > 0 ? all[cards.count].id : ""
        let targeted = state.drag.dropTarget?.row == column
        // The facts ride in the data, never only in the closure: the grid
        // skips content whose data is unchanged (`BoardTileItem`), and so
        // does `RowCardStack`, which is handed the same items for that
        // reason.
        let items = cards.map { card in
            BoardTileItem(card: card,
                          facts: BoardTileFacts(card: card, state: state,
                                                chrome: feed.chrome),
                          chrome: feed.chrome,
                          face: BoardRowDensity.face(
                              compact: compact, card: card.id,
                              opened: state.openedLine,
                              revealed: state.revealedCard))
        }
        // Autopilot cards first, one band per goal (`BoardAutopilot`); the
        // person's own cards keep the row's usual layout below them.
        let auto = BoardAutopilot.split(cards.map {
            BoardAutopilot.Member(id: $0.id, kind: $0.kind, goalId: $0.goalId)
        })
        let autoIds = Set(auto.bands.flatMap(\.ids))
        let ownCards = cards.filter { !autoIds.contains($0.id) }
        let epicIds = Set(board.epics.map(\.id))
        // The fold store is shared with the epics and pruned to what is
        // known, so every autopilot band on the board counts as known.
        let goalsOnBoard = Set(board.cards.map {
            BoardAutopilot.goal(of: BoardAutopilot.Member(id: $0.id, kind: $0.kind,
                                                          goalId: $0.goalId))
        }.filter { !$0.isEmpty })
        let known = epicIds.union(goalsOnBoard.flatMap { goal in
            BoardColumn.allCases.map { BoardAutopilot.foldKey(goal: goal, row: $0.rawValue) }
        })
        let grouped = BoardEpics.groups(column.rawValue) && !epicIds.isEmpty
        let sections: [BoardEpics.Section] = grouped
            ? BoardEpics.sections(ownCards.map {
                BoardEpics.Member(id: $0.id, epic: $0.epicId,
                                  rank: BoardEpics.rank($0.epicRank))
            }, known: epicIds)
            : [.loose(ownCards.map(\.id))]
        let byId = Dictionary(items.map { ($0.card.id, $0) },
                              uniquingKeysWith: { first, _ in first })
        let tally = grouped ? EpicTally(row: all, board: board.cards) : EpicTally()
        return VStack(alignment: .leading, spacing: 0) {
            ForEach(auto.bands, id: \.goal) { band in
                autopilotSection(band.goal, column: column,
                                 mine: band.ids.compactMap { byId[$0] },
                                 compact: compact, known: known)
            }
            ForEach(Array(sections.enumerated()), id: \.offset) { _, section in
                switch section {
                case .loose(let ids):
                    let mine = ids.compactMap { byId[$0] }
                    if !auto.bands.isEmpty && !BoardEpics.hasEpics(sections) {
                        if !mine.isEmpty {
                            looseSection(column, all: all, mine: mine, compact: compact,
                                         known: known, title: BoardAutopilot.ownTitle)
                        }
                    } else if BoardEpics.hasEpics(sections) {
                        looseSection(column, all: all, mine: mine, compact: compact,
                                     known: known)
                    } else {
                        RowCardStack(compact: compact, items: mine) {
                            ForEach(mine) { item in
                                tileCell(item, column: column, compact: compact)
                            }
                        }
                    }
                case .epic(let epicId, let ids):
                    let mine = ids.compactMap { byId[$0] }
                    epicSection(epicId, column: column, all: all, mine: mine,
                                compact: compact, known: known, tally: tally)
                }
            }
            gapView(column, beforeId: tailBefore, axis: .horizontal)
            if held > 0 {
                Button {
                    state.expandedRows.insert(column)
                } label: {
                    Text("show all \(all.count) — \(held) more")
                        .font(Theme.mono(10, weight: .semibold))
                        .tracking(0.8)
                        .foregroundStyle(Theme.phosphor)
                        .padding(.vertical, 6)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel("Show all \(all.count) cards in \(column.title)")
            }
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
        .padding(.horizontal, 12)
        .padding(.bottom, 6)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .background(targeted ? Theme.phosphor.opacity(0.10) : Color.clear)
        // A click on the empty part of a row is "not pressing anything", and
        // moving on disarms.
        .contentShape(Rectangle())
        .onTapGesture { state.disarm() }
        .dropDestination(for: String.self) { ids, _ in
            handleDrop(ids, fallback: .column(column))
            return true
        } isTargeted: { hovering in
            // A view may only *clear* the slot while the slot still holds
            // its own value. `dropTarget` is one shared slot and every row
            // and every heading writes it, so dragging from one view to the
            // next fires an enter on the new one and a leave on the old one
            // with no ordering promise between them — and the leave commonly
            // lands second. Written as `hovering ? target : nil` that stray
            // leave wiped the highlight the new view had just set, so the
            // tint and the accent bar went dark with the pointer sitting
            // over a perfectly valid target, which is the moment the board
            // is being asked where the card will land. The drop itself was
            // never affected; only the answer to that question was. The
            // test only works while every view writes a *distinct* value,
            // which is why this row's heading writes `.heading(column)` and
            // not this `.column(column)`: with both writing the same value,
            // a late leave from the heading was indistinguishable from a
            // leave from these tiles and cleared their tint.
            state.noteHover(.column(column), hovering: hovering)
        }
    }

    /// One press for every Done card offered Review & merge — armed, then
    /// confirmed, because each ends in a merge onto main. Drawn only while at
    /// least one card is offered (or the presses are still going out).
    @ViewBuilder
    private var reviewMergeAllControl: some View {
        let ids = ReviewMergeAll.ids(board.cards)
        let inFlight = !state.reviewMergeAllBatch.isEmpty
        let progress = ReviewMergeAll.progress(
            batch: state.reviewMergeAllBatch, cards: board.cards,
            seenBusy: state.reviewMergeAllSeenBusy, refused: state.reviewMergeAllRefusedIds)
        if (!ids.isEmpty && state.reviewMergeAllArmed) || inFlight
            || !state.reviewMergeAllRefusals.isEmpty {
            VStack(alignment: .leading, spacing: 7) {
                if inFlight {
                    // Pressed: the button stays, dimmed and inert, and the
                    // line under it counts the batch down.
                    Button(ReviewMergeAll.label(count: progress.total, armed: false)) {}
                        .buttonStyle(AlarmOutline(color: Theme.faint))
                        .allowsHitTesting(false)
                        .opacity(0.5)
                        .accessibilityLabel("Review and merge all, in progress")
                    Text(ReviewMergeAll.progressLine(done: progress.done,
                                                     total: progress.total))
                        .font(Theme.mono(11, weight: .medium))
                        .foregroundStyle(Theme.faint)
                } else if !ids.isEmpty && state.reviewMergeAllArmed {
                    // Armed from the heading's `⋯`: the inline pair (B2).
                    HStack(spacing: 8) {
                        Text(ReviewMergeAll.label(count: ids.count, armed: true))
                            .font(Theme.Text.meta.prose(.medium))
                            .foregroundStyle(Theme.attention)
                        Button("Cancel") { state.reviewMergeAllArmed = false }
                            .buttonStyle(AlarmOutline(variant: .quiet, size: 11))
                            .clickable()
                        Button("Review & merge \(ids.count)") {
                            reviewMergeAll(ids)
                        }
                        .buttonStyle(AlarmOutline(variant: .primary, size: 11))
                        .clickable()
                    }
                }
                ForEach(state.reviewMergeAllRefusals, id: \.self) { line in
                    Text(line)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.alarm)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.top, 10)
        }
    }

    /// Records the batch's cards seen at work, and ends the batch once every
    /// card in it is finished (and the presses have all gone out).
    private func noteReviewMergeAllBusy(_ busy: [String]) {
        guard !state.reviewMergeAllBatch.isEmpty else { return }
        state.reviewMergeAllSeenBusy.formUnion(busy.filter(state.reviewMergeAllBatch.contains))
        endReviewMergeAllIfFinished()
    }

    private func endReviewMergeAllIfFinished() {
        guard !state.reviewMergeAllBatch.isEmpty, !state.reviewMergeAllSending else { return }
        let p = ReviewMergeAll.progress(
            batch: state.reviewMergeAllBatch, cards: board.cards,
            seenBusy: state.reviewMergeAllSeenBusy, refused: state.reviewMergeAllRefusedIds)
        if p.done >= p.total {
            state.reviewMergeAllBatch = []
            state.reviewMergeAllSeenBusy = []
            state.reviewMergeAllRefusedIds = []
        }
    }

    private func reviewMergeAll(_ ids: [String]) {
        PanelUsage.shared.cardVerb(.reviewMergeAll, via: .row, column: BoardColumn.done.rawValue)
        state.reviewMergeAllArmed = false
        state.reviewMergeAllSending = true
        state.reviewMergeAllRefusals = []
        state.reviewMergeAllBatch = ids
        state.reviewMergeAllSeenBusy = []
        state.reviewMergeAllRefusedIds = []
        let titles = Dictionary(board.cards.map { ($0.id, $0.title) },
                                uniquingKeysWith: { a, _ in a })
        Task { @MainActor in
            var refused: [String] = []
            for id in ids {
                state.refusals[id] = ""
                let result = await client.boardReviewMerge(id)
                if !result.ok {
                    state.refusals[id] = result.detail
                    refused.append("\(titles[id] ?? id): \(result.detail)")
                    state.reviewMergeAllRefusedIds.insert(id)
                }
            }
            state.reviewMergeAllRefusals = refused
            state.reviewMergeAllSending = false
            await client.refresh()
            endReviewMergeAllIfFinished()
            // The refusals are news about this press, not a standing state:
            // they clear on their own unless a newer press replaced them.
            guard !refused.isEmpty else { return }
            try? await Task.sleep(
                nanoseconds: ReviewMergeAll.refusalsHoldSeconds * 1_000_000_000)
            if state.reviewMergeAllRefusals == refused {
                state.reviewMergeAllRefusals = []
            }
        }
    }

    @ViewBuilder
    private func clearDoneControl(scope: BulkClearDoneScope) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            if state.clearingDone {
                HStack(spacing: 7) {
                    AgentChatterView(.caret, wait: .clearingDone, seed: "clear-done",
                                     spoken: "Clearing done items")
                        .id("clear-done")
                    Text(scope.root == nil ? "Clearing all Done items…"
                         : "Clearing \(scope.displayName)'s Done items…")
                        .font(Theme.mono(11, weight: .medium))
                        .foregroundStyle(Theme.faint)
                }
            } else {
                switch state.clearDoneGate {
                case .idle:
                    // The first press is the heading's `⋯` ▸ Clear done…
                    EmptyView()

                case .firstConfirmation:
                    Text(scope.warning)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(spacing: 8) {
                        Button("Keep done items") { state.cancelClearDone() }
                            .buttonStyle(AlarmOutline(variant: .quiet, size: 11))
                            .clickable()
                        Button(scope.confirmWord) {
                            state.advanceClearDone(
                                currentScope: scope.current(in: board))
                        }
                        .buttonStyle(AlarmOutline(color: Theme.danger))
                        .clickable()
                    }

                case .finalConfirmation:
                    Text(scope.finalWarning)
                        .font(Theme.mono(10, weight: .medium))
                        .foregroundStyle(Theme.alarm)
                        .fixedSize(horizontal: false, vertical: true)
                    // The final confirm sits one place further right than
                    // the first, so the two presses never land on one spot.
                    HStack(spacing: 8) {
                        Button("Keep done items") { state.cancelClearDone() }
                            .buttonStyle(AlarmOutline(variant: .quiet, size: 11))
                            .clickable()
                        Spacer().frame(width: 24)
                        Button(scope.finalWord) {
                            clearAllDone(currentScope: scope.current(in: board))
                        }
                        .buttonStyle(AlarmOutline(color: Theme.danger))
                        .clickable()
                    }
                case .requesting, .awaitingSnapshot:
                    EmptyView()
                }
            }
            if !state.clearDoneRefusal.isEmpty {
                Text(state.clearDoneRefusal)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.alarm)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.vertical, 10)
        .overlay(alignment: .bottom) {
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
        .allowsHitTesting(!state.clearingDone)
    }

    private func clearAllDone(currentScope: BulkClearDoneScope) {
        guard let expected = state.beginClearDone(currentScope: currentScope)
        else { return }
        PanelUsage.shared.cardVerb(.clearDone, via: .row, column: BoardColumn.done.rawValue)
        Task { @MainActor in
            let result = await client.boardClearDone(
                expectedCount: expected.count, doneToken: expected.token,
                root: expected.root)
            state.finishClearDone(result, currentBoard: client.snapshot.board)
            await client.refresh()
            state.reconcile(with: client.snapshot.board)
        }
    }

    /// The drop target for order inside a row; hovering it draws the accent
    /// line, not the whole row. Two shapes: `.vertical` is the 8pt-wide,
    /// full-height strip before a tile — "insert before this card", which
    /// in a wrapping grid is reading order, so the same strip covers a move
    /// onto the previous line (a drop on the first tile's strip on a later
    /// line lands after the last tile of the line above; the accent is
    /// drawn at the left of the line, not the right of the previous one).
    /// `.horizontal` is the 8pt-high strip under the grid — "append". Both
    /// fall back to `.gap(column, beforeId:)`.
    private func gapView(_ column: BoardColumn, beforeId: String,
                         axis: Axis) -> some View {
        let active: Bool = {
            if case .gap(let col, let bid) = state.drag.dropTarget {
                return col == column && bid == beforeId
            }
            return false
        }()
        return Color.clear
            .frame(maxWidth: axis == .horizontal ? .infinity : 8,
                   maxHeight: axis == .vertical ? .infinity : 8)
            .overlay(alignment: .center) {
                if active {
                    Rectangle().fill(Theme.phosphor)
                        .frame(width: axis == .vertical ? 2 : nil,
                               height: axis == .horizontal ? 2 : nil)
                }
            }
            .contentShape(Rectangle())
            .dropDestination(for: String.self) { ids, _ in
                handleDrop(ids, fallback: .gap(column, beforeId: beforeId))
                return true
            } isTargeted: { hovering in
                state.noteHover(.gap(column, beforeId: beforeId),
                                hovering: hovering)
            }
    }

    /// First destination to fire wins, keyed off the last hover rather than
    /// off which view SwiftUI delivered the release to. Nested
    /// `.dropDestination` is not a platform promise.
    private func handleDrop(_ ids: [String], fallback: BoardDropTarget) {
        guard let target = state.takeDrop(fallback: fallback) else { return }
        guard let id = ids.first,
              let card = board.cards.first(where: { $0.id == id })
        else { return }
        if queueDrop(card, on: target) { return }
        switch target {
        case .card(let targetId):
            // A release over another card lands *before* it, in its row:
            // the same placement the gap beside it would give, so a drop
            // that misses the gap by a few points still does what the
            // hand meant. (It used to make the dragged card wait on the
            // target; cards no longer wait on cards.)
            guard let target = board.cards.first(where: { $0.id == targetId })
            else { return }
            place(card, into: holding(target), beforeId: targetId)
        case .gap(let column, let beforeId):
            place(card, into: column, beforeId: beforeId)
        case .column(let column), .heading(let column):
            drop(card, into: column)
        }
    }

    private func holding(_ card: BoardCard) -> BoardColumn {
        BoardColumn.holding(card, supported: board.queueColumnSupported)
    }

    /// The Queue column's part of a release (`BoardQueueDrop.action`).
    /// False where the ordinary drop should carry on.
    private func queueDrop(_ card: BoardCard, on target: BoardDropTarget) -> Bool {
        var under: BoardCard?
        let column: BoardColumn
        switch target {
        case .card(let targetId):
            guard let found = board.cards.first(where: { $0.id == targetId })
            else { return false }
            under = found
            column = holding(found)
        case .gap(let row, _), .column(let row), .heading(let row):
            column = row
        }
        switch BoardQueueDrop.action(card: card, onto: under, column: column,
                                     supported: board.queueColumnSupported) {
        case .asToday:
            return false
        case .nothing:
            state.disarm()
        case .move(let onto):
            let line = BoardQueueRow.line(card.project, in: board)
            guard let before = BoardQueueLine.onto(card.id, target: onto, in: line),
                  let from = card.queuePlace, let to = under?.queuePlace
            else { return true }
            sendQueueMove(card, before: before,
                          verb: to < from ? .queueSooner : .queueLater, via: .drop)
        case .unqueue:
            takeOut(card, via: .drop)
        case .join:
            join(card)
        case .refuse(let words):
            state.disarm()
            state.refusals[card.id] = words
        }
        return true
    }

    /// Same-column gap is order only, never a dispatch. Cross-column into In
    /// progress keeps today's three non-dispatch branches and the dispatch
    /// branch, then places at the slot. Always `board_reorder` — Backlog
    /// unlink is the daemon's job so this path never sends a raw float.
    ///
    /// The plan gate holds an *unplanned* drop (no plan, no session, not
    /// dispatching) as a `PendingMove` carrying the slot, instead of sending
    /// anything — the confirmation dialog replays it with the skip flag. A
    /// card with a session (or a run in flight) is tracking, not admitting
    /// unplanned work, and moves as before; the daemon applies the same
    /// exemption.
    private func place(_ card: BoardCard, into column: BoardColumn,
                       beforeId: String) {
        state.disarm()
        // A queued card is drawn in Queue, so it is never "already here".
        if holding(card) == column {
            Task { @MainActor in
                let result = await client.boardReorder(
                    card.id, column: column.rawValue, beforeId: beforeId)
                state.refusals[card.id] = result.ok ? "" : result.detail
                await client.refresh()
            }
            return
        }
        if column == .inProgress {
            let hasRun = !card.sessionId.isEmpty || card.isDispatching
            if hasRun {
                Task { @MainActor in
                    let result = await client.boardReorder(
                        card.id, column: column.rawValue, beforeId: beforeId)
                    state.refusals[card.id] = result.ok ? "" : result.detail
                    await client.refresh()
                }
                return
            }
            if card.isRefining {
                // `canStart`'s `!card.isRefining`, mirrored on the drag path
                // — and `dispatch.guard`'s own words, so the drag and the
                // press refuse identically. Without this the drag confirmed
                // an unplanned start beside a live planner, and the planner's
                // eventual attach was refused because its card had left Prep.
                state.refusals[card.id] =
                    "this card is being refined — wait for the planner"
                return
            }
            if board.dispatchEnabled && card.tool.isEmpty {
                state.refusals[card.id] =
                    "Choose an assistant on the card first — dropping it here starts one."
                return
            }
            if card.planPath.isEmpty && !card.isScout {
                state.pendingUnplanned = PendingMove(
                    cardId: card.id, column: column.rawValue,
                    beforeId: beforeId, dispatches: board.dispatchEnabled)
                return
            }
            if !board.dispatchEnabled {
                Task { @MainActor in
                    let result = await client.boardReorder(
                        card.id, column: column.rawValue, beforeId: beforeId)
                    if !result.ok && result.isPlanConfirmable {
                        // The daemon gated what `planPath` alone could not
                        // see — the plan *file* is gone — so fall into the
                        // same confirmation the empty-path branch above
                        // raises: the refusal's own words offer it, and a
                        // route that cannot produce the flag is a wall.
                        state.pendingUnplanned = PendingMove(
                            cardId: card.id, column: column.rawValue,
                            beforeId: beforeId, dispatches: false,
                            planChanged: result.isPlanChangedRefusal)
                    } else {
                        state.refusals[card.id] = result.ok ? "" : result.detail
                    }
                    await client.refresh()
                }
                return
            }
            Task { @MainActor in
                let result = await state.dispatchStart(card.id, client: client)
                if !result.ok {
                    if result.isPlanConfirmable {
                        // Same fallback as the launcher-off branch, on the
                        // dispatch route.
                        state.pendingUnplanned = PendingMove(
                            cardId: card.id, column: column.rawValue,
                            beforeId: beforeId, dispatches: true,
                            planChanged: result.isPlanChangedRefusal)
                    } else {
                        state.refusals[card.id] = result.detail
                    }
                    await client.refresh()
                    return
                }
                let placed = await client.boardReorder(
                    card.id, column: column.rawValue, beforeId: beforeId)
                if !placed.ok { state.refusals[card.id] = placed.detail }
                await client.refresh()
            }
            return
        }
        Task { @MainActor in
            let result = await client.boardReorder(
                card.id, column: column.rawValue, beforeId: beforeId)
            state.refusals[card.id] = result.ok ? "" : result.detail
            await client.refresh()
        }
    }

    /// A card released over a column. **This is the board's one dispatch
    /// gesture**, and the whole reason `ready` could go away.
    ///
    /// A drag is picked up, carried across the window and released; it is not
    /// something a slipped click does, which is why it stands in for the
    /// arm-then-confirm that Start still uses (a single click is a cheaper
    /// gesture and keeps the cheaper gate). Dropping into **In progress** is
    /// therefore the confirmation: it starts the assistant the card names, and
    /// the daemon — not this view — moves the column, so a refused spawn leaves
    /// the card exactly where it was.
    ///
    /// Three things are *not* a dispatch and each is handled differently rather
    /// than swept into one branch:
    ///
    /// * **No assistant named.** The drop is refused in words and the card does
    ///   not move. Moving it would put a card in In progress that nothing is
    ///   progressing, which is the board asserting a run that never happened.
    /// * **Dark Army's launcher is switched off.** The card moves, plainly: the person
    ///   is tracking work they started themselves, and the preference removes
    ///   Dark Army's ability to launch, not their ability to use a board.
    /// * **The card already has a session** (live, or a run that ended). Also a
    ///   plain move — starting a second assistant on a card that has one is
    ///   exactly what `dispatch.guard` refuses, and it is right to.
    ///
    /// And one thing that is a dispatch *pending a word*: an **unplanned**
    /// card (no `planPath`, no session) is held behind the confirmation
    /// dialog rather than sent — see `PendingMove`. This is not the
    /// drag-does-not-arm rule broken: that rule says a drag is deliberate *as
    /// a gesture*; the dialog is about **skipping a gate** the gesture cannot
    /// see. Dispatching a planned card does exactly what the column caption
    /// promises, while starting an unplanned one silently discards a whole
    /// stage of the pipeline, and the dialog is where that discard is said
    /// out loud.
    private func drop(_ card: BoardCard, into column: BoardColumn) {
        state.disarm()
        // A release over the row the card is already in is an **append**:
        // in a wrapping grid the empty space a same-row release lands on —
        // the tail of a half-filled line, the spacing between tiles, the
        // space under a short tile — is `.column`, not a gap, and a release
        // the board answered with nothing sprang the card back to where it
        // was as if the drag had been refused. `place` sends it through
        // the reorder verb with the append slot, the same thing the strip
        // under the grid sends; a card already last is a no-op there.
        guard holding(card) != column else {
            place(card, into: column, beforeId: "")
            return
        }
        guard column == .inProgress else {
            move(card, to: column)
            return
        }
        let hasRun = !card.sessionId.isEmpty || card.isDispatching
        if hasRun {
            move(card, to: column)
            return
        }
        if card.isRefining {
            // `canStart`'s `!card.isRefining`, mirrored on the drag path —
            // `place` states the argument, and `dispatch.guard` refuses in
            // the same words so the daemon is never the only thing saying so.
            state.refusals[card.id] =
                "this card is being refined — wait for the planner"
            return
        }
        if board.dispatchEnabled && card.tool.isEmpty {
            state.refusals[card.id] =
                "Choose an assistant on the card first — dropping it here starts one."
            return
        }
        if card.planPath.isEmpty && !card.isScout {
            // The plan gate: held, not sent. See `PendingMove` — the daemon
            // has not been asked, so the card visibly stays put until the
            // dialog answers. A scout has no plan to skip.
            state.pendingUnplanned = PendingMove(
                cardId: card.id, column: column.rawValue,
                beforeId: nil, dispatches: board.dispatchEnabled)
            return
        }
        if !board.dispatchEnabled {
            move(card, to: column)
            return
        }
        start(card)
    }

    private func move(_ card: BoardCard, to column: BoardColumn) {
        switch column {
        case .backlog: PanelUsage.shared.cardVerb(.moveBacklog, via: .drop, column: card.column, source: card.source)
        case .inProgress: PanelUsage.shared.cardVerb(.moveInProgress, via: .drop, column: card.column, source: card.source)
        case .done: PanelUsage.shared.cardVerb(.done, via: .drop, column: card.column, source: card.source,
                                               working: card.beingWorked)
        // Nothing moves a card to Queue: it is not a stored column.
        case .prep, .queue: break
        }
        guard column != .queue else { return }
        Task { @MainActor in
            let fields = ["column_name": column.rawValue]
            let result = column.clearsSessionLink
                ? await client.boardReset(card.id, fields: fields)
                : await client.boardUpdate(card.id, fields: fields)
            if !result.ok && result.isPlanConfirmable
                && column == .inProgress {
                // The plan-gate fallback (`place` states it): the daemon
                // gated a move `planPath` said was planned — the file is
                // gone — so the confirmation must still be reachable here,
                // which is `drop`'s launcher-off route into In progress.
                state.pendingUnplanned = PendingMove(
                    cardId: card.id, column: column.rawValue,
                    beforeId: nil, dispatches: false,
                    planChanged: result.isPlanChangedRefusal)
            } else {
                state.refusals[card.id] = result.ok ? "" : result.detail
            }
            await client.refresh()
        }
    }

    /// Shared with the card's own Start button so there is one launch path.
    /// Optimistic only about the *spinner*, never about the outcome.
    private func start(_ card: BoardCard) {
        PanelUsage.shared.cardVerb(.start, via: .drop, column: card.column, source: card.source)
        Task { @MainActor in
            let result = await state.dispatchStart(card.id, client: client)
            if !result.ok {
                if result.isPlanConfirmable {
                    // The plan-gate fallback (`place` states it): this send
                    // carried no flag, so the daemon's refusal is answered
                    // with the confirmation that can carry one.
                    state.pendingUnplanned = PendingMove(
                        cardId: card.id,
                        column: BoardColumn.inProgress.rawValue,
                        beforeId: nil, dispatches: true,
                        planChanged: result.isPlanChangedRefusal)
                } else {
                    state.refusals[card.id] = result.detail
                }
            }
            await client.refresh()
        }
    }

    /// The column's order — `BoardVisible.cardOrder`, where the one pass
    /// that uses it lives. Kept here so its callers read unchanged.
    static func cardOrder(_ a: BoardCard, _ b: BoardCard,
                          column: BoardColumn) -> Bool {
        BoardVisible.cardOrder(a, b, column: column)
    }

    /// The session doing this card, looked up in the agents snapshot the panel
    /// already decodes. **The board renders the fleet's answer and never derives
    /// its own** — that is what keeps it from disagreeing with the menu-bar strip
    /// about what an assistant is doing.
    private func agent(for card: BoardCard) -> FleetRow? {
        guard !card.sessionId.isEmpty else { return nil }
        return agent(session: card.sessionId)
    }

    /// The session that *wrote* this card, if it is still in the fleet.
    ///
    /// Deliberately the author and not `sessionId`: the card names its author
    /// on its face ("added by …") and Jump on that line acts on that session.
    /// `isAgentAuthored` is the guard that makes a hand-typed card — whose
    /// `author` is the literal string `user` — resolve to nothing.
    private func authorAgent(for card: BoardCard) -> FleetRow? {
        guard card.isAgentAuthored else { return nil }
        return agent(session: card.author)
    }

    /// The session *refining* this card, if the refinement is live and the
    /// fleet still lists it. `nil` during `dispatching` on purpose — the
    /// refiner id is empty until the bind, and there is nothing to jump to
    /// yet, which matches the "waiting for the session to appear" wording
    /// already on the card.
    private func refinerAgent(for card: BoardCard) -> FleetRow? {
        guard card.refineState == "live", !card.refineSessionId.isEmpty
        else { return nil }
        return agent(session: card.refineSessionId)
    }

    /// The helper at work on this Done card — reviewing it (Run review,
    /// Review & merge) or fixing its stopped merge (Fix) — once its session
    /// has bound and while the fleet still lists it.
    private func reviewerAgent(for card: BoardCard) -> FleetRow? {
        if card.reviewRunning || card.reviewMergeRunning,
           let row = agent(session: card.reviewSessionId) {
            return row
        }
        guard card.mergeFixRunning else { return nil }
        return agent(session: card.mergeFixSessionId)
    }

    /// One dictionary lookup in the feed's card-named rows, which are
    /// `Agents.row(session:)`'s answers for exactly those ids.
    private func agent(session: String) -> FleetRow? {
        guard !session.isEmpty else { return nil }
        return feed.rows[session]
    }

    private var defaultProject: String {
        state.filingProject(board: board, agents: client.snapshot.agents)
    }

    private var defaultRoot: String {
        state.filingRoot(board: board, agents: client.snapshot.agents)
    }
}

/// The parent route: `PanelView` rebuilds this view on every client frame and
/// hands it two fresh closures each time, which SwiftUI cannot compare, so
/// without this every fleet frame re-ran the board's body from above even
/// with the client unobserved. `PanelView.widePane` applies `.equatable()`.
///
/// Identity of the three objects, plus whether each closure is present: the
/// two closures capture only the client and the board state (both compared
/// here by identity), so identity plus presence is the whole of their
/// meaning. Presence must be compared — `onStartProject` is nil exactly
/// while launching is switched off, and an identity-only test would keep
/// START PROJECT drawn from a stale closure until something else moved.
extension BoardView: Equatable {
    nonisolated static func == (lhs: BoardView, rhs: BoardView) -> Bool {
        MainActor.assumeIsolated {
            lhs.client === rhs.client
                && lhs.state === rhs.state
                && (lhs.onStartProject == nil) == (rhs.onStartProject == nil)
                && (lhs.onSetLimit == nil) == (rhs.onSetLimit == nil)
                && (lhs.onSetIsolation == nil) == (rhs.onSetIsolation == nil)
        }
    }
}

/// What holds one row's cards: the adaptive tile grid, or — for a compact
/// row — a stack of lines.
///
/// **A compact row is lazy.** It is not held back at the tile cap, and Done
/// is the whole finished column: a plain stack built every line of it at
/// once, each with its drag, drop, hover and focus, the moment the row
/// unfolded. Every line is `BoardCardView.lineHeight` tall, so what a lazy
/// stack guesses for the lines it has not drawn is exact but for the one
/// opened card.
///
/// **A tile row is eager** up to `eagerTileLimit` (13 Dec 2026). Tiles are
/// of every height, and a lazy grid's guess for the ones it had not drawn
/// changed whenever a card came or went — a Start moved the board under
/// the reader. Rows are held at `BoardVisible.rowTileCap` unless opened
/// past it, so an eager grid draws a few dozen tiles; a row opened past
/// the limit falls back to the lazy grid rather than build hundreds.
///
/// **It holds the items it draws**, though only `content` reads them: a
/// view whose one moving input is a closure is a view SwiftUI may judge
/// unchanged, and then an opened line never draws its tile
/// (`BoardRowDensityTests`, 13 Nov 2026).
private struct RowCardStack<Content: View>: View {
    static var eagerTileLimit: Int { 60 }

    let compact: Bool
    let items: [BoardTileItem]
    @ViewBuilder let content: () -> Content

    var body: some View {
        if compact {
            if items.contains(where: { $0.face != .line }) {
                LazyVStack(alignment: .leading, spacing: 0) { content() }
            } else {
                NearbyLines(height: CGFloat(items.count) * BoardCardView.lineHeight,
                            items: items, content: content)
            }
        } else if items.count <= Self.eagerTileLimit {
            TileFlow(minimum: PanelMetrics.boardTileMin,
                     maximum: PanelMetrics.boardColumn,
                     hSpacing: 12, vSpacing: 8) { content() }
        } else {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: PanelMetrics.boardTileMin,
                                                   maximum: PanelMetrics.boardColumn),
                                         spacing: 12, alignment: .top)],
                      alignment: .leading, spacing: 8) { content() }
        }
    }
}

/// A stack of closed lines that exists only near the viewport.
///
/// The board is one eager stack of trays, a lazy stack of lines in each, and
/// a lazy stack costs something on every frame of a scroll however far away
/// it is: with 160 epic trays, two thirds of the board's time (26 Dec 2026).
/// Every closed line is `BoardCardView.lineHeight` tall, so a tray more than
/// a screen away can be an empty space of exactly its own height: nothing is
/// guessed and nothing under the reader moves.
private struct NearbyLines<Content: View>: View {
    let height: CGFloat
    /// Held for the same reason as `RowCardStack.items`.
    let items: [BoardTileItem]
    @ViewBuilder let content: () -> Content
    @State private var near = false

    var body: some View {
        Group {
            if near {
                LazyVStack(alignment: .leading, spacing: 0) { content() }
            } else {
                Color.clear
            }
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .frame(height: height, alignment: .topLeading)
        .onGeometryChange(for: Bool.self) { proxy in
            guard let seen = proxy.bounds(of: .scrollView) else { return true }
            return BoardVisible.near(top: 0, bottom: proxy.size.height,
                                     seenTop: seen.minY, seenBottom: seen.maxY)
        } action: { near = $0 }
    }
}

/// The eager twin of `GridItem.adaptive(minimum:maximum:)`: as many columns
/// of at least `minimum` as the width holds, each widened up to `maximum`,
/// tiles top-aligned in rows as tall as their tallest. Every tile is
/// measured, so the row's height is never a guess.
struct TileFlow: Layout {
    let minimum: CGFloat
    let maximum: CGFloat
    let hSpacing: CGFloat
    let vSpacing: CGFloat

    /// Columns and column width for `width`.
    func columns(for width: CGFloat) -> (count: Int, width: CGFloat) {
        guard width.isFinite, width > 0 else { return (1, max(0, min(maximum, minimum))) }
        let count = max(1, Int(((width + hSpacing) / (minimum + hSpacing)).rounded(.down)))
        let fill = (width - hSpacing * CGFloat(count - 1)) / CGFloat(count)
        return (count, max(0, min(maximum, fill)))
    }

    /// Each row's height, tiles proposed at `columnWidth`.
    func rowHeights(_ subviews: Subviews, count: Int, columnWidth: CGFloat) -> [CGFloat] {
        stride(from: 0, to: subviews.count, by: count).map { first in
            subviews[first..<min(first + count, subviews.count)]
                .map { $0.sizeThatFits(ProposedViewSize(width: columnWidth, height: nil)).height }
                .max() ?? 0
        }
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        // An ideal-size pass proposes no width, or an infinite one: one
        // column at its narrowest, as the adaptive grid answers.
        let width = proposal.width.flatMap { $0.isFinite ? $0 : nil } ?? minimum
        let (count, columnWidth) = columns(for: width)
        let heights = rowHeights(subviews, count: count, columnWidth: columnWidth)
        let total = heights.reduce(0, +) + vSpacing * CGFloat(max(0, heights.count - 1))
        return CGSize(width: width, height: total)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize,
                       subviews: Subviews, cache: inout ()) {
        let (count, columnWidth) = columns(for: bounds.width)
        let heights = rowHeights(subviews, count: count, columnWidth: columnWidth)
        var y = bounds.minY
        for (row, height) in heights.enumerated() {
            for col in 0..<count {
                let index = row * count + col
                guard index < subviews.count else { break }
                subviews[index].place(
                    at: CGPoint(x: bounds.minX + CGFloat(col) * (columnWidth + hSpacing), y: y),
                    anchor: .topLeading,
                    proposal: ProposedViewSize(width: columnWidth, height: nil))
            }
            y += height + vSpacing
        }
    }
}

/// Every epic's members in one row and its cards per stage across the board,
/// counted in **one pass** per row draw. Each epic heading used to filter the
/// whole board five times over (`BoardEpics.stageCounts` plus the Prep count)
/// and the row once more — epics × cards work on every row redraw, which
/// re-runs on each feed tick and drag-hover step, and made the board lag once
/// the epic trays landed (12 Dec 2026). `stages[epic]` is exactly
/// `BoardEpics.stageCounts(epic, …)`; `EpicTallyTests` holds the two equal.
struct EpicTally {
    var members: [String: [BoardCard]] = [:]
    var stages: [String: [Int]] = [:]

    init() {}

    init(row: [BoardCard], board: [BoardCard]) {
        for card in row where !card.epicId.isEmpty {
            members[card.epicId, default: []].append(card)
        }
        let slot = Dictionary(uniqueKeysWithValues:
            BoardEpics.stageRows.enumerated().map { ($0.element, $0.offset) })
        let empty = BoardEpics.stageRows.map { _ in 0 }
        for card in board where !card.epicId.isEmpty {
            guard let at = slot[card.column] else { continue }
            stages[card.epicId, default: empty][at] += 1
        }
    }
}

private struct RowStackIdentity: Hashable {
    let revealEpoch: Int
    /// The project filter, sorted: a project choice lays the stack out afresh.
    let projects: [String]
}

/// The row heading pinned over the board and its push-up offset (`repin`).
private struct PinnedRow: Equatable {
    let column: BoardColumn
    let offset: CGFloat
}

/// Hands back the `NSScrollView` a SwiftUI `ScrollView` is built on, found
/// by walking up from a view placed in its content. The reveal takes the
/// AppKit object so it can scroll to the revealed card's *reported* frame —
/// after the narrowed board has laid it out — rather than ask a proxy to
/// find an id that may not be instantiated yet inside a lazy stack.
private struct ScrollViewFinder: NSViewRepresentable {
    let found: (NSScrollView) -> Void

    func makeNSView(context: Context) -> Probe {
        let probe = Probe()
        probe.found = found
        return probe
    }

    func updateNSView(_ nsView: Probe, context: Context) {}

    final class Probe: NSView {
        var found: ((NSScrollView) -> Void)?
        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            guard let scrollView = enclosingScrollView else { return }
            DispatchQueue.main.async { [found] in found?(scrollView) }
        }
    }
}

private extension CGFloat {
    func clamped(to range: ClosedRange<CGFloat>) -> CGFloat {
        Swift.min(Swift.max(self, range.lowerBound), range.upperBound)
    }
}

/// One board row's heading or tiles, redrawn whenever the board's own
/// state, the feed or the finished-column archive publishes.
///
/// `BoardView.rows` is a `LazyVStack` of pinned sections, and a lazy stack
/// keeps the row views it already built: a `BoardView` body that re-ran on a
/// project tick produced new counts that no heading ever drew, and an armed
/// Clear Done that no heading ever showed. Observing the three sources here
/// makes each row re-run its own content on any change to them.
struct BoardRowRedraw<Content: View>: View {
    @ObservedObject var state: BoardState
    @ObservedObject var feed: BoardFeed
    @ObservedObject var archive: DoneArchive
    /// This row's slice of the drag hover: a hover step re-runs the row it
    /// lands in (so the tile under the pointer gets fresh facts) and no other.
    @ObservedObject var rowDrag: BoardRowDrag
    let refresh: () -> Void
    @ViewBuilder let content: () -> Content

    var body: some View {
        refresh()
        return content()
    }
}

/// The board's FILTER chip: a glass capsule where glass is on, the 3pt
/// outline it always was where it is off.
private struct FilterChipLook: ViewModifier {
    func body(content: Content) -> some View {
        GlassReader { on in
            if on {
                content.glassOnly(in: Capsule(style: .continuous), interactive: true)
            } else {
                content.overlay {
                    RoundedRectangle(cornerRadius: 3)
                        .stroke(Theme.phosphor.opacity(0.5), lineWidth: AlarmOutline.stroke)
                }
            }
        }
    }
}
