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
    /// The held press (`LookPresses`): its card draws the word and seconds.
    @ObservedObject var presses = LookPresses.shared
    /// START PROJECT on the Backlog heading. **Nil is how the press stays
    /// absent** — launching switched off — and it is drawn only while the
    /// project picker names exactly one project, so there is a folder to
    /// aim at. Called with that project's root.
    var onStartProject: ((String) -> Void)? = nil
    /// *Agents at once* in the Queue: `(root, number)`, 0 for back to the
    /// machine's shared number.
    var onSetLimit: ((String, Int) -> Void)? = nil
    /// The card-isolation switch on the In progress heading: `(root, on)`.
    /// Same single-project rule; drawn only for a git project.
    var onSetIsolation: ((String, Bool) -> Void)? = nil
    /// Each scroll of the board: its AppKit view, so a reveal can wait for the
    /// laid-out frame rather than guess a delay, and what a fold holds still.
    @State private var scrolls = BoardScrolls()
    /// Stepped when the width asks for another shape: a wider column is no
    /// reason to run this body again.
    @State private var shapeSteps = 0
    /// What is merged and what is live, opened under the columns.
    @State private var shipOpen = false
    /// The card the next reported frame should scroll to. Set by `reveal`,
    /// spent by the first frame the card reports (`revealLanded`), so the scroll
    /// happens once per reveal and never re-runs on every frame the scroll
    /// itself changes.
    @State private var pendingScrollCard: String?
    /// The question whose card had no tile drawn to ask at (a line scrolled
    /// far away): asked at the board's top edge instead.
    @State private var undrawnAsk: Int?
    /// The tripped projects whose Resume press is in flight (`resume`).
    @State private var resumingTrips: Set<String> = []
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
    @State private var visibleSlot = BoardVisible.Slot()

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
        visibleSlot.refresh(board: board, state: state, rows: feed.rows, hold: holdsStill)
    }

    /// While a card is dragged, a list or a question is open or a press is
    /// held, nothing under the pointer changes places.
    private var holdsStill: Bool {
        state.drag.dropTarget != nil || state.cardAsk != nil || presses.current != nil
            || BoardMenuWatch.shared.open
    }

    // MARK: - The board's shape

    /// The columns as they stand on screen, left to right.
    private var displayed: [BoardColumn] { BoardColumn.displayed(for: board) }

    /// Columns or one stage, by the last width laid out; nil until there is one.
    private var shape: BoardColumnsRule.Shape? {
        guard scrolls.width > 0 else { return nil }
        return BoardColumnsRule.shape(
            width: scrolls.width, windowNarrow: state.windowNarrow,
            folded: Set(displayed.filter { state.rowFolded($0) }.map(\.rawValue)),
            lastOpened: state.lastOpened?.rawValue,
            columns: displayed.map(\.rawValue))
    }

    private enum Arrangement { case lines, columns, stage }

    private var arrangement: Arrangement {
        if state.compactCards { return .lines }
        return shape == .stage ? .stage : .columns
    }

    /// The stage a narrow window shows.
    private var stage: BoardColumn {
        displayed.contains(state.stage) ? state.stage : .inProgress
    }

    /// Whether a column's cards are on screen: no strip, no fold, no other stage.
    private func isOpen(_ column: BoardColumn) -> Bool {
        switch arrangement {
        case .lines: return !state.rowFolded(column)
        case .stage: return stage == column
        case .columns:
            guard case .columns(let open, _)? = shape else { return false }
            return open.contains(column.rawValue)
        }
    }

    /// The scroll a column's cards stand in: its own, or the one of the lines.
    private func place(of column: BoardColumn) -> BoardScrolls.Place {
        scrolls.at(state.compactCards ? "lines" : column.rawValue)
    }

    var body: some View {
        refreshVisible()
        _ = shapeSteps
        state.drawnLayout = arrangement == .lines ? "lines"
            : (arrangement == .stage ? "stages" : "columns")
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
                    boardArea
                } else {
                    noMatches
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Look.canvas)
        .onChange(of: board) { _, new in
            noteReviewMergeAllBusy(new.cards.filter(ReviewMergeAll.busy).map(\.id))
            state.reconcile(with: new)
            // A card that left the board takes its question with it.
            if let question = state.cardAsk,
               !new.cards.contains(where: { $0.id == question.cardId }) {
                state.cardAsk = nil
            }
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
        // A card's question is drawn at its button; where that card is folded
        // away or the card window is over the board (its own Start), at the
        // board's top edge (`CardAskPopover`).
        .overlay(alignment: .top) {
            Color.clear
                .frame(width: 1, height: 1)
                .modifier(CardAskPopover(question: askAtEdge ? state.cardAsk : nil,
                                         actions: actions))
                .allowsHitTesting(false)
        }
        .onChange(of: state.cardAsk) { _, question in
            guard let question, !askAtEdge else { return }
            // A question needs a drawn tile: bring it into view.
            pendingScrollCard = question.cardId
            // A drawn tile reports its frame at the next layout
            // (`revealLanded`). A line scrolled out of a lazy stack never
            // does, and a question nobody sees would keep every key.
            Task { @MainActor in
                try? await Task.sleep(for: .milliseconds(300))
                guard state.cardAsk?.seq == question.seq,
                      pendingScrollCard == question.cardId else { return }
                pendingScrollCard = nil
                undrawnAsk = question.seq
            }
        }
        // Changing what the board shows, or filtering the card away, takes
        // its question with it.
        .onChange(of: state.query) { _, _ in dropHiddenAsk() }
        .onChange(of: state.projectFilter) { _, _ in dropHiddenAsk() }
        .onChange(of: state.facets) { _, _ in dropHiddenAsk() }
        .onDisappear { state.cardAsk = nil }
    }

    private var actions: BoardCardActions {
        BoardCardActions(state: state, client: client, presses: presses)
    }

    /// Whether the card asking has no tile on screen to ask at.
    private var askAtEdge: Bool {
        guard let question = state.cardAsk,
              let card = board.cards.first(where: { $0.id == question.cardId })
        else { return false }
        if state.editing != nil || undrawnAsk == question.seq { return true }
        let row = holding(card)
        if !isOpen(row) { return true }
        let shown = BoardVisible.shown(
            visible.cards(row), column: row,
            expanded: row == .queue || state.rowCompact(row) || state.expandedRows.contains(row),
            searching: !state.query.isEmpty)
        if !shown.cards.contains(where: { $0.id == card.id }) { return true }
        return row != .queue && Self.foldedAway(
            card, row: row, cards: shown.cards, epicIds: Set(board.epics.map(\.id)),
            folds: state.epicFolds, searching: !state.query.isEmpty,
            waiting: state.waitingCards)
    }

    /// Whether a card's epic, autopilot band or "No epic" section is folded in
    /// its row, so no tile of its own is drawn. `rowTiles`' own sectioning.
    static func foldedAway(_ card: BoardCard, row: BoardColumn, cards: [BoardCard],
                           epicIds: Set<String>, folds: Set<String>,
                           searching: Bool, waiting: Set<String> = []) -> Bool {
        // What waits for the person stands above every group.
        if waiting.contains(card.id) { return false }
        let cards = cards.filter { !waiting.contains($0.id) }
        func goal(_ c: BoardCard) -> String {
            BoardAutopilot.goal(of: BoardAutopilot.Member(id: c.id, kind: c.kind,
                                                          goalId: c.goalId))
        }
        let known = BoardEpics.groups(row.rawValue) ? epicIds : []
        let key: String
        if !goal(card).isEmpty {
            key = BoardAutopilot.foldKey(goal: goal(card), row: row.rawValue)
        } else if known.contains(card.epicId) {
            key = card.epicId
        } else if cards.contains(where: { !goal($0).isEmpty || known.contains($0.epicId) }) {
            key = BoardEpics.looseKey(row.rawValue)
        } else {
            return false
        }
        return BoardEpics.drawnFolded(key, folds: folds, searching: searching)
    }

    private func dropHiddenAsk() {
        guard let question = state.cardAsk else { return }
        guard let card = board.cards.first(where: { $0.id == question.cardId }),
              state.showsProject(card.project), state.matches(card),
              state.keepsFacets(card)
        else {
            state.cardAsk = nil
            return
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
        // Its stage, or its column opened, whatever the width says.
        if !state.compactCards { state.show(stage: holding(card)) }
        state.revealedCard = card.id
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
        guard pendingScrollCard == id,
              let card = board.cards.first(where: { $0.id == id }) else { return }
        guard let scroller = place(of: holding(card)).scroller else {
            // A column that opened for this card has no scroll yet.
            scrolls.landed = (id, frame)
            return
        }
        pendingScrollCard = nil
        // A card asking a question is left where it is while it is in view.
        if state.revealedCard != id,
           frame.minY >= 0, frame.maxY <= scroller.contentView.bounds.height { return }
        scrollRevealed(to: frame, in: scroller)
    }

    /// Scroll the board so `frame` — the revealed card, in `scrollSpace` —
    /// sits at the centre of the viewport, clamped to the document. One
    /// axis: the board is a vertical scroll and nothing is ever off to the
    /// right. AppKit rather than `ScrollViewProxy` so the scroll can be
    /// keyed off the card's *reported* frame (see `scroller`).
    private func scrollRevealed(to frame: CGRect, in scrollView: NSScrollView) {
        guard frame.width > 0 else { return }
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
        if state.revealedCard == card.id || state.cardAsk?.cardId == card.id {
            GeometryReader { geo in
                let frame = geo.frame(in: .named(Self.scrollSpace))
                Color.clear
                    .onAppear { revealLanded(card.id, frame) }
                    .onChange(of: frame) { _, now in revealLanded(card.id, now) }
            }
        }
    }

    /// The probe a fold anchor rides on (`BoardScrollAnchor`).
    private func anchorProbe(_ key: String, _ column: BoardColumn) -> AnchorProbe {
        AnchorProbe(key: key, space: Self.scrollSpace) { key, frame in
            anchorLanded(key, column, frame)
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
    private func keepInPlace(_ key: String, _ column: BoardColumn, _ toggle: () -> Void) {
        let anchor = place(of: column).anchor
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
            anchorLanded(key, column, frame)
        }
    }

    /// A heading's viewport frame: remembered, and while its press is
    /// pending, the board shifts by however far it moved. A row heading's
    /// frame also decides which heading is pinned over the board.
    private func anchorLanded(_ key: String, _ column: BoardColumn, _ frame: CGRect) {
        let place = place(of: column)
        if BoardScrollAnchor.isRowFrame(key) { repin() }
        guard let delta = place.anchor.report(key, frame),
              let scrollView = place.scroller else { return }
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
        let columns = displayed
        let anchor = scrolls.at("lines").anchor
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
            redraw(pinned.column) { rowHeadingStrip(pinned.column) }
                .offset(y: pinned.offset)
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
        open(.done)
    }

    // MARK: - Columns, one stage, or lines

    /// The board under its top rows. The width is read here, once, and only
    /// another shape draws the board again.
    private var boardArea: some View {
        Group {
            switch arrangement {
            case .lines: rows
            case .stage: withShipLine { oneStage }
            case .columns:
                if case .columns(let open, let strips)? = shape {
                    withShipLine { columns(open: open, strips: strips) }
                } else {
                    Color.clear
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .onGeometryChange(for: Double.self) { Double($0.size.width) } action: { width in
            // The columns stand inside their own margin.
            let was = shape
            scrolls.width = max(0, width - Double(Self.margin) * 2)
            if shape != was { shapeSteps &+= 1 }
        }
        // Another project's board starts at its top: the old offset can lie
        // past the end of the new, shorter list.
        .onChange(of: state.projectFilter) { _, _ in
            for place in scrolls.places.values { place.toStart() }
        }
    }

    private static let margin: CGFloat = 12

    private func columns(open: [String], strips: [String]) -> some View {
        BoardColumnsLayout(columns: displayed.map(\.rawValue), strips: Set(strips)) {
            ForEach(displayed) { column in
                if strips.contains(column.rawValue) {
                    redraw(column) { strip(column) }
                } else {
                    openColumn(column)
                }
            }
        }
        .padding(.horizontal, Self.margin)
        .padding(.vertical, 10)
    }

    /// Its own observer: a row re-runs its own content when the board state,
    /// the feed or the archive publishes, without waiting for this body.
    private func redraw<Content: View>(_ column: BoardColumn,
                                       @ViewBuilder _ content: @escaping () -> Content)
    -> BoardRowRedraw<Content> {
        BoardRowRedraw(state: state, feed: feed, archive: doneArchive,
                       rowDrag: state.drag.row(column), refresh: refreshVisible,
                       content: content)
    }

    private func openColumn(_ column: BoardColumn) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            redraw(column) { columnHeading(column) }
            cardScroll(column)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .background { redraw(column) { columnGround(column) } }
        .overlay(alignment: .top) { redraw(column) { dropWords(column).padding(.top, 44) } }
        .clipShape(RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous))
    }

    /// The column's own ground, lit while a dragged card is over it.
    private func columnGround(_ column: BoardColumn) -> some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        let lit = state.drag.row(column).target != nil
        return shape.fill(Look.raised)
            .overlay { if lit { shape.fill(Look.accentSoft) } }
            .overlay { if lit { shape.strokeBorder(Look.accent, lineWidth: 2) } }
    }

    /// One column's cards, scrolling by themselves.
    private func cardScroll(_ column: BoardColumn) -> some View {
        cardDrop(column, ScrollView(.vertical) {
            redraw(column) {
                if column == .queue { queueRow } else { rowTiles(column) }
            }
            .id(RowStackIdentity(revealEpoch: revealEpoch,
                                 projects: state.projectFilter.sorted()))
            .background(ScrollViewFinder { found($0, for: column) })
        }
        .coordinateSpace(name: Self.scrollSpace)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .contentShape(Rectangle())
        .onTapGesture { state.disarm() }
        )
    }

    /// The AppKit scroll of a column is there: Queue's holds to its foot, and
    /// a card that landed before it did is scrolled to now.
    private func found(_ scroller: NSScrollView, for column: BoardColumn) {
        let place = place(of: column)
        if place.scroller !== scroller {
            place.scroller = scroller
            place.foot = column == .queue && !state.compactCards ? BoardFoot(scroller) : nil
        }
        guard let landed = scrolls.landed else { return }
        scrolls.landed = nil
        revealLanded(landed.id, landed.frame)
    }

    private func strip(_ column: BoardColumn) -> some View {
        headingDrop(column, BoardColumnStrip(
            title: column.title, count: countWord(column), waiting: waitingCount(column),
            lit: state.drag.row(column).target != nil,
            open: { state.show(stage: column) }))
            .contextMenu { columnMenuItems(column) }
    }

    /// The column's number: its visible cards, and the store-wide Done count
    /// only while nothing narrows the board (`BoardVisible.headingCount`).
    private func countWord(_ column: BoardColumn) -> String {
        visible.headingCount(column, storeDone: board.doneShownCount,
                             archiveReady: doneArchive.state == .ready)
            .map(String.init) ?? "\u{2026}"
    }

    /// The coral number: this column's cards in the one need-you list.
    private func waitingCount(_ column: BoardColumn) -> Int {
        visible.cards(column).filter { state.needsYouCards.contains($0.id) }.count
    }

    private func columnHeading(_ column: BoardColumn) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            headingDrop(column, BoardColumnHeading(
                title: column.title, count: countWord(column), waiting: waitingCount(column),
                fold: { state.toggleRowFold(column) }) {
                    if column == .prep { newCardButton }
                    columnMenu(column)
                })
                .contextMenu { columnMenuItems(column) }
            headingExtras(column)
                .padding(.horizontal, 12)
                .padding(.bottom, 4)
        }
        .modifier(BoardFrameReport(key: BoardScrollAnchor.rowKey(column)))
    }

    /// A narrow window: the five stages as one row of choices, then the
    /// chosen one's cards.
    private var oneStage: some View {
        VStack(alignment: .leading, spacing: 0) {
            redraw(stage) {
                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 8) {
                        BoardStageChoice(
                            stages: displayed.map {
                                .init(column: $0, count: countWord($0), waiting: waitingCount($0))
                            },
                            chosen: stage,
                            choose: { state.show(stage: $0) },
                            over: { column, face in AnyView(headingDrop(column, face)) })
                        Spacer(minLength: 0)
                        if stage == .prep { newCardButton }
                        columnMenu(stage)
                    }
                    headingExtras(stage)
                }
            }
            .padding(.horizontal, Self.margin)
            .padding(.vertical, 8)
            cardScroll(stage)
                .id(stage)
        }
        .overlay(alignment: .top) {
            ZStack(alignment: .top) {
                ForEach(displayed) { column in
                    redraw(column) { dropWords(column) }
                }
            }
            .padding(.top, 48)
        }
    }

    /// What letting go here does with the card in the hand, while it comes
    /// from another column.
    @ViewBuilder
    private func dropWords(_ column: BoardColumn) -> some View {
        if state.drag.row(column).target != nil,
           let id = state.drag.carried,
           let card = board.cards.first(where: { $0.id == id }), holding(card) != column {
            BoardDropWords(words: wordsForDrop(card, on: column))
        }
    }

    private func wordsForDrop(_ card: BoardCard, on column: BoardColumn) -> String {
        if case .refuse(let words) = BoardQueueDrop.action(
            card: card, onto: nil, column: column, supported: board.queueColumnSupported) {
            return words
        }
        return BoardColumnsRule.dropWords(
            column.rawValue, launching: board.dispatchEnabled && card.sessionId.isEmpty)
    }

    /// The line under the columns, and what it opens over at most half the
    /// height. Absent where nothing is merged and nothing is live.
    private func withShipLine<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        let words = BoardShipLine.words(
            deploy: board.deploy,
            live: board.live.available
                ? board.live.cards.filter { state.showsProject($0.project) }.count : 0)
        return BoardShipLayout {
            content()
            VStack(spacing: 0) {
                if let words {
                    Rectangle().fill(Look.line).frame(height: 1)
                    BoardShipLine(words: words, open: shipOpen) { shipOpen.toggle() }
                    if shipOpen {
                        ScrollView(.vertical) { shipGroups }
                    }
                }
            }
        }
    }

    /// What is merged but not yet sent out and what is live (docs/deploy.md).
    /// Not a column: no card moves into either. A row that names a card finds
    /// it on the board, or opens it once it is live.
    private var shipGroups: some View {
        VStack(alignment: .leading, spacing: 0) {
            DeployGroupView(client: client, feed: feed, state: state,
                            onCard: { id in
                                if let card = board.cards.first(where: { $0.id == id }) {
                                    reveal(card)
                                }
                            })
            LiveGroupView(client: client, feed: feed, state: state,
                          onCard: { id in
                              if let card = board.cards.first(where: { $0.id == id }) {
                                  state.openEditor(card, client: client)
                              }
                          })
        }
    }

    /// A column's heading, its strip or its choice as a drop target: **a
    /// folded one takes a drop too**, resolved to the move its cards' own
    /// `.column` is. Its slot value is its own (`.heading`): two views writing
    /// one value into the shared hover slot is how a late leave from one wiped
    /// the light of the other (`BoardDropTarget`).
    private func headingDrop<V: View>(_ column: BoardColumn, _ view: V) -> some View {
        view.dropDestination(for: String.self) { ids, _ in
            handleDrop(ids, fallback: .heading(column))
            return true
        } isTargeted: { hovering in
            state.noteHover(.heading(column), hovering: hovering)
        }
    }

    /// The room a column's cards stand in as a drop target, its empty parts
    /// included. A view may only *clear* the slot while the slot still holds
    /// its own value, so every view writes a distinct one
    /// (`BoardState.noteHover`).
    private func cardDrop<V: View>(_ column: BoardColumn, _ view: V) -> some View {
        view.dropDestination(for: String.self) { ids, _ in
            handleDrop(ids, fallback: .column(column))
            return true
        } isTargeted: { hovering in
            state.noteHover(.column(column), hovering: hovering)
        }
    }

    /// The lines view: one vertical scroll over the five parts, each a
    /// heading, pinned while its part scrolls under it, and its cards as
    /// lines. A folded part draws its heading alone; a search (and a reveal is
    /// a search) draws every part open (`BoardState.rowFolded`).
    private var rows: some View {
        ScrollView(.vertical) {
            // **Eager, not lazy** (13 Dec 2026). A `LazyVStack` guesses the
            // height of every child it has not drawn: a part above the
            // viewport, re-guessed whenever the ones below changed height,
            // moved everything under the reader. A plain stack measures what
            // it draws, so the place the person pressed stays put. The
            // headings still pin (`pinnedHeading`), drawn over the scroll.
            VStack(alignment: .leading, spacing: 0) {
                ForEach(displayed) { column in
                    redraw(column) { rowHeading(column) }
                    redraw(column) {
                        if !state.rowFolded(column) {
                            Group {
                                if column == .queue { cardDrop(column, queueRow) }
                                else { cardDrop(column, rowTiles(column)) }
                            }
                            // A click on the empty part of a row is "not
                            // pressing anything", and moving on disarms.
                            .contentShape(Rectangle())
                            .onTapGesture { state.disarm() }
                        }
                    }
                }
                // Where the last part ends: its heading stops pinning here.
                Color.clear.frame(height: 0)
                    .modifier(anchorProbe(BoardScrollAnchor.rowsEndKey, .done))
                shipGroups
            }
            // A reveal lays the board out afresh (`revealEpoch`) so the
            // revealed card reports a frame to scroll to even when the search
            // was already up; a project choice does too. A fold does **not**:
            // rebuilding on a fold threw the measured heights away and moved
            // the reader.
            .id(RowStackIdentity(revealEpoch: revealEpoch,
                                 projects: state.projectFilter.sorted()))
            .background(ScrollViewFinder { found($0, for: .inProgress) })
        }
        .coordinateSpace(name: Self.scrollSpace)
        .overlay(alignment: .top) { pinnedHeading }
        .clipped()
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

    /// One part's heading in the lines view: the chevron, name, number and
    /// coral number, pinned above its lines. The whole strip is a press that
    /// folds the part, and a drop target that moves a card into it, folded or
    /// not. Opaque, because the lines scroll under it.
    private func rowHeading(_ column: BoardColumn) -> some View {
        rowHeadingStrip(column)
            .modifier(anchorProbe(BoardScrollAnchor.rowKey(column), column))
            .modifier(BoardFrameReport(key: BoardScrollAnchor.rowKey(column)))
    }

    /// The heading itself, shared by the part's own heading and its pinned
    /// copy (`pinnedHeading`).
    private func rowHeadingStrip(_ column: BoardColumn) -> some View {
        let folded = state.rowFolded(column)
        let count = countWord(column)
        let waiting = waitingCount(column)
        let targeted = state.drag.row(column).target != nil
        let fold = {
            keepInPlace(BoardScrollAnchor.rowKey(column), column) { state.toggleRowFold(column) }
        }
        return headingDrop(column, VStack(alignment: .leading, spacing: 1) {
            HStack(spacing: 6) {
                Image(systemName: "chevron.down")
                    .lookFont(.fine, .bold)
                    .rotationEffect(.degrees(folded ? -90 : 0))
                    .foregroundStyle(Look.muted)
                    .accessibilityHidden(true)
                Text(column.title)
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.text)
                    .accessibilityHidden(true)
                Text(count)
                    .lookFont(.body)
                    .monospacedDigit()
                    .foregroundStyle(Look.muted)
                    .accessibilityHidden(true)
                if waiting > 0 { LookWaitingCount(count: waiting) }
                Spacer()
                if column == .prep { newCardButton }
                columnMenu(column)
            }
            headingExtras(column, folded: folded)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        // Tint first, ground second: the inner background is drawn in front,
        // and an opaque one in front of the tint would hide the hover.
        .background { if targeted { Rectangle().fill(Look.accentSoft) } }
        .background(Look.raised)
        .overlay(alignment: .top) {
            if targeted { Rectangle().fill(Look.accent).frame(height: 2) }
        }
        .overlay(alignment: .bottom) { Rectangle().fill(Look.line).frame(height: 1) }
        // The whole strip is the hit area, not just the text.
        .contentShape(Rectangle())
        .onTapGesture(perform: fold)
        .clickable()
        .accessibilityElement(children: .contain)
        .accessibilityLabel(BoardColumnWords.spoken(column.title, count, waiting: waiting,
                                                    folded: folded))
        .accessibilityHint(folded ? "Shows the cards" : "Hides the cards")
        .accessibilityAddTraits([.isHeader, .isButton])
        .accessibilityAction(.default, fold))
    }

    /// What stands under a heading: what an empty column is for, the one
    /// project's controls, select mode's bar, and Done's questions.
    @ViewBuilder
    private func headingExtras(_ column: BoardColumn, folded: Bool = false) -> some View {
        // The caption shows only while the column is empty, and says what
        // its heading does (UI audit B6): an occupied one explains itself.
        if visible.cards(column).isEmpty {
            Text(column.caption)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
        if !folded { projectControl(column) }
        // A selecting column keeps its bar when folded: the ticks survive the
        // fold, so the count and Cancel must too.
        if state.selectingRow == column {
            rowBatchControl(column)
        }
        if column == .done && !folded {
            reviewMergeAllControl
            if doneCount > 0 && board.hasSafeDoneClearToken {
                clearDoneControl(scope: armedDoneScope ?? doneScope)
            }
            // Also when a narrowed heading reads "\u{2026}" over a failed fetch:
            // the heading waits on the finished list, so the Retry that
            // fetches it must be on screen even with some Done cards shown.
            if doneCount > 0
                && (visible.cards(.done).isEmpty
                    || (visible.narrowed && doneArchive.state == .failed)) {
                doneEmptyLine
            }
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
                .lookFont(.body, .semibold)
                .frame(width: 24, height: 24)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .foregroundStyle(Look.accent)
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

    /// What a heading's `⋯` and its right-click list holds, each only where it
    /// can act: Select…, Review & merge all and Clear done (one project's, or
    /// every project's), Queue's own switch and number, and Fold column. An
    /// item that asks draws its question under the heading.
    @ViewBuilder
    private func columnMenuItems(_ column: BoardColumn) -> some View {
        let canSelect = offersSelect(column, chrome: feed.chrome)
            && state.selectingRow != column
        let mergeAll = column == .done && state.reviewMergeAllBatch.isEmpty
            && !ReviewMergeAll.ids(board.cards).isEmpty
        let clearDone = column == .done && doneCount > 0
            && board.hasSafeDoneClearToken && state.clearDoneGate == .idle
        if canSelect {
            Button("Select\u{2026}") {
                open(column)
                state.enterRowSelection(column)
            }
            .clickable()
        }
        if mergeAll {
            Button("Review & merge all") {
                state.disarm()
                state.reviewMergeAllArmed = true
                open(column)
            }
            .clickable()
        }
        if clearDone { clearDoneMenuItems }
        if column == .queue {
            Toggle("Start queued cards automatically", isOn: Binding(
                get: { board.autostartEnabled },
                set: { Panel.send(action: "set_board_autostart", value: $0) }))
                .clickable()
            if let root = overriddenRoot, let onSetLimit {
                Button("Use the shared number of agents") { onSetLimit(root, 0) }
                    .clickable()
            }
            if !isOpen(.backlog) {
                Button("Open Backlog") { open(.backlog) }
                    .clickable()
            }
        }
        if arrangement == .columns {
            if isOpen(column) {
                Button("Fold column") { state.toggleRowFold(column) }
                    .clickable()
            } else {
                Button("Open column") { open(column) }
                    .clickable()
            }
        }
    }

    /// The chosen project's folder while it runs on a number of its own.
    private var overriddenRoot: String? {
        guard let project = state.singleProject,
              let root = board.queueLines.first(where: { $0.project == project })?.root,
              board.parallelOverrides[root] != nil else { return nil }
        return root
    }

    /// Bring a column's cards on screen, in whatever shape the board has.
    private func open(_ column: BoardColumn) {
        guard !isOpen(column) else { return }
        if arrangement == .lines { state.toggleRowFold(column) } else { state.show(stage: column) }
    }

    /// Whether `columnMenuItems` has anything to list.
    private func hasMenu(_ column: BoardColumn) -> Bool {
        arrangement == .columns || column == .queue
            || (offersSelect(column, chrome: feed.chrome) && state.selectingRow != column)
            || (column == .done
                && ((state.reviewMergeAllBatch.isEmpty && !ReviewMergeAll.ids(board.cards).isEmpty)
                    || (doneCount > 0 && board.hasSafeDoneClearToken
                        && state.clearDoneGate == .idle)))
    }

    @ViewBuilder
    private func columnMenu(_ column: BoardColumn) -> some View {
        if hasMenu(column) {
            Menu { columnMenuItems(column) } label: {
                Image(systemName: "ellipsis")
                    .lookFont(.body, .semibold)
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

    /// The one project's control a heading carries: Start project under
    /// Backlog, separate folders under In progress. Drawn only where the
    /// picker has named **one** project and its cards name a folder.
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
                // A project with nothing running still decides where its next
                // Start works. Its state is the daemon's, off the cards.
                let cards = board.cards.filter { $0.project == project }
                let root = BoardProjectControls.projectRoot(cards: cards)
                let isolation = BoardProjectControls.isolationState(cards: cards)
                if let onSetIsolation, !root.isEmpty, !isolation.isEmpty {
                    IsolationSwitch(on: isolation == "on") { onSetIsolation(root, $0) }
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
        if compact {
            // A line has no gap beside it: a release on it lands before it
            // (`.card`), which is the placement the gap gives.
            tile(item, column: column)
        } else if arrangement == .stage {
            HStack(alignment: .top, spacing: 0) {
                gapView(column, beforeId: card.id, axis: .vertical)
                tile(item, column: column)
            }
        } else {
            VStack(alignment: .leading, spacing: 0) {
                gapView(column, beforeId: card.id, axis: .horizontal)
                tile(item, column: column)
            }
        }
    }

    private func tile(_ item: BoardTileItem, column: BoardColumn) -> some View {
        let card = item.card
        return BoardCardView(client: client, state: state, facts: item.facts,
                             card: card, chrome: item.chrome, face: item.face)
            .equatable()
            .frame(maxWidth: .infinity, alignment: .leading)
            .background { revealProbe(card) }
            .modifier(BoardFrameReport(key: card.id))
            // The payload is the card id, not the card: a drop is resolved
            // against the *current* snapshot on the way in, so a card that
            // moved or was deleted while the pointer was down cannot be acted
            // on as the copy that was picked up.
            .draggable(state.drag.carry(card.id))
            .dropDestination(for: String.self) { ids, _ in
                handleDrop(ids, fallback: .card(card.id))
                return true
            } isTargeted: { hovering in
                state.noteHover(.card(card.id), row: column, hovering: hovering)
            }
            .contextMenu {
                BoardCardMenuItems(card: card, actions: actions, via: .contextMenu)
            }
    }

    /// The Queue's cards (`BoardQueueRow`): blocks, or lines in the lines view.
    private var queueRow: some View {
        let cards = visible.cards(.queue)
        let needs = Set(cards.filter {
            $0.needsYou || agent(for: $0)?.bucket == "waiting"
        }.map(\.id))
        let lines = state.compactCards
        return BoardQueueRow(
            board: board, cards: cards, lines: lines,
            singleProject: state.singleProject,
            revealed: state.revealedCard, refusals: state.refusals,
            needsYou: needs, held: state.queueHeld,
            open: { card in
                state.disarm()
                state.openEditor(card, client: client)
            },
            actions: actions,
            asking: askAtEdge ? nil : state.cardAsk,
            setLimit: onSetLimit,
            carry: { state.drag.carry($0) },
            move: { card, move, via in actions.queue(card, move, via: via) },
            takeOut: { card, via in actions.takeOut(card, via: via) },
            drop: { ids, card in handleDrop(ids, fallback: .card(card.id)) },
            hover: { card, hovering in
                state.noteHover(.card(card.id), row: .queue, hovering: hovering)
            },
            probe: { AnyView(revealProbe($0)) })
            .padding(.horizontal, lines ? 12 : 8)
            .padding(.bottom, 8)
            .frame(maxWidth: .infinity, alignment: .topLeading)
            .background {
                if lines && state.drag.row(.queue).target != nil {
                    Rectangle().fill(Look.accentSoft)
                }
            }
    }

    /// A card released on Queue from Backlog or Prep: the same as pressing
    /// Start, with the same questions first. With a free place it starts at
    /// once; otherwise the daemon queues it at the back. With the launcher
    /// off the daemon refuses in words.
    private func join(_ card: BoardCard) {
        state.disarm()
        if card.isRefining {
            state.refuse(card.id, "this card is being refined — wait for the planner")
            return
        }
        if board.dispatchEnabled && card.tool.isEmpty {
            state.refuse(card.id,
                         "Choose an assistant on the card first — dropping it here starts one.")
            return
        }
        if board.dispatchEnabled && card.planPath.isEmpty && !card.isScout {
            state.askCard(BoardCardAsk(
                cardId: card.id, verb: .startUnplanned, via: .drop,
                move: PendingMove(cardId: card.id,
                                  column: BoardColumn.inProgress.rawValue,
                                  beforeId: nil, dispatches: true)))
            return
        }
        actions.heldStart(card, via: .drop)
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
            showsStart: false, inPrep: 0, renaming: false,
            showsMenu: false, report: "",
            onToggle: { keepInPlace(key, column) { state.toggleEpicFold(key, known: known) } },
            onStart: {}, onRename: { _ in }, onBeginRename: {}, onDelete: {},
            onDropCards: { ids in
                for id in ids where all.contains(where: { $0.id == id }) {
                    state.moveCardToEpic(id, epicId: "", client: client)
                }
            })
            .modifier(anchorProbe(key, column))
        if !folded {
            RowCardStack(compact: compact, oneColumn: arrangement == .columns, items: mine) {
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
                count: visible.cards(column).filter { $0.goalId == goalId || $0.id == goalId }.count,
                folded: folded,
                showsStart: false, inPrep: 0, renaming: false,
                showsMenu: false, stages: stages, report: "",
                onToggle: { keepInPlace(key, column) { state.toggleEpicFold(key, known: known) } },
                onStart: {}, onRename: { _ in }, onBeginRename: {}, onDelete: {},
                onDropCards: { _ in })
                .modifier(anchorProbe(key, column))
            if !folded {
                RowCardStack(compact: compact, oneColumn: arrangement == .columns, items: mine) {
                    ForEach(mine) { item in
                        tileCell(item, column: column, compact: compact)
                    }
                }
            }
        }
        .modifier(BoardGroupEdge(accent: true, tight: arrangement == .columns))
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
                inPrep: column == .backlog ? others : 0,
                renaming: state.renamingEpic == epicId,
                project: board.cards.first { $0.epicId == epicId }?.project ?? "",
                stages: stages,
                planned: plannedCount,
                report: state.refusals[epicId] ?? "",
                onToggle: { keepInPlace(probe, column) { state.toggleEpicFold(epicId, known: known) } },
                onStart: { state.startEpic(epicId, client: client) },
                onRename: { state.renameEpic(epicId, to: $0, client: client) },
                onBeginRename: { state.renamingEpic = epicId },
                onDelete: { state.deleteEpic(epicId, client: client) },
                onDropCards: { ids in
                    for id in ids where all.contains(where: { $0.id == id }) {
                        state.moveCardToEpic(id, epicId: epicId, client: client)
                    }
                })
                .modifier(anchorProbe(probe, column))
            if !folded {
                RowCardStack(compact: compact, oneColumn: arrangement == .columns, items: mine) {
                    ForEach(mine) { item in
                        tileCell(item, column: column, compact: compact)
                    }
                }
            }
        }
        .modifier(BoardGroupEdge(accent: false, tight: arrangement == .columns))
    }

    /// One column's cards: what waits for the person, then its groups. Tiles
    /// one under the other in a column, two beside each other in a stage, a
    /// line each in the lines view. **No scroll of its own**.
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
        let targeted = compact && state.drag.row(column).target != nil
        // The facts ride in the data, never only in the closure: the grid
        // skips content whose data is unchanged (`BoardTileItem`), and so
        // does `RowCardStack`, which is handed the same items for that
        // reason.
        let atEdge = askAtEdge
        let items = cards.map { card in
            BoardTileItem(card: card,
                          facts: BoardTileFacts(
                              card: card, state: state, chrome: feed.chrome,
                              board: board, row: { feed.rows[$0] },
                              now: feed.frameTime, rowsAt: feed.rowsTime,
                              press: presses.current,
                              askAtEdge: atEdge),
                          chrome: feed.chrome,
                          face: BoardRowDensity.face(compact: compact))
        }
        // What waits for the person stands above every group.
        let waits = state.waitingCards
        let first = cards.filter { waits.contains($0.id) }
        let rest = cards.filter { !waits.contains($0.id) }
        // Autopilot cards first, one band per goal (`BoardAutopilot`); the
        // person's own cards keep the row's usual layout below them.
        let auto = BoardAutopilot.split(rest.map {
            BoardAutopilot.Member(id: $0.id, kind: $0.kind, goalId: $0.goalId)
        })
        let autoIds = Set(auto.bands.flatMap(\.ids))
        let ownCards = rest.filter { !autoIds.contains($0.id) }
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
        let above = first.compactMap { byId[$0.id] }
        return VStack(alignment: .leading, spacing: 0) {
            if !above.isEmpty {
                RowCardStack(compact: compact, oneColumn: arrangement == .columns, items: above) {
                    ForEach(above) { tileCell($0, column: column, compact: compact) }
                }
                .padding(.bottom, arrangement == .stage ? 8 : 0)
            }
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
                        RowCardStack(compact: compact, oneColumn: arrangement == .columns, items: mine) {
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
                    Text("Show all \(all.count), \(held) more")
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(Look.accent)
                        .padding(.vertical, 6)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel("Show all \(all.count) cards in \(column.title)")
            }
        }
        .padding(.horizontal, compact ? 12 : 8)
        .padding(.bottom, 8)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .background { if targeted { Rectangle().fill(Look.accentSoft) } }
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

    /// The drop target for order inside a column; hovering it draws the accent
    /// line, not the whole column. `.vertical` is the strip before a tile that
    /// stands beside others; `.horizontal` the one above a tile in a column,
    /// and the last, under them all, which appends. Both fall back to
    /// `.gap(column, beforeId:)`.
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
                    Rectangle().fill(Look.accent)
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
        case .move, .nothing:
            guard holding(card) == .queue, column == .queue, let under else {
                state.disarm()
                return true
            }
            trade(card, on: under)
        case .unqueue:
            actions.takeOut(card, via: .drop)
        case .join:
            join(card)
        case .refuse(let words):
            state.disarm()
            state.refuse(card.id, words)
        }
        return true
    }

    /// A queued card let go on another of its project: it trades with the
    /// nearest one it may trade with, and the Queue shows it there until the
    /// board says so (`BoardQueueRules`).
    private func trade(_ card: BoardCard, on under: BoardCard) {
        let cards = board.queued(in: card.project)
        let ids = BoardQueueRules.drawn(cards.reversed().map(\.id),
                                        held: state.queueHeld[card.project])
        let movable = Set(cards.filter {
            $0.queueReady != false && $0.isScout == card.isScout
        }.map(\.id))
        guard let from = ids.firstIndex(of: card.id),
              let at = ids.firstIndex(of: under.id) else { return state.disarm() }
        let to = at > from ? at + 1 : at
        let line = BoardQueueRow.line(card.project, in: board)
        guard let onto = BoardQueueRules.target(from: from, to: to, ids: ids, movable: movable),
              let before = BoardQueueLine.onto(card.id, target: onto, in: line)
        else { return state.disarm() }
        actions.queueSend(card, before: before,
                          verb: at > from ? .queueSooner : .queueLater, via: .drop)
        state.holdQueue(card.project, .init(order: BoardQueueRules.moved(ids, from: from, to: to),
                                            since: Date(), moved: card.id))
    }

    /// Same-column gap is order only, never a dispatch. A release into
    /// another row is that row's move with the slot, through
    /// `BoardCardActions.move`, which holds the plan gate and the other
    /// guards: a drop that starts is held with Undo like the Start button.
    private func place(_ card: BoardCard, into column: BoardColumn,
                       beforeId: String) {
        state.disarm()
        // A queued card is drawn in Queue, so it is never "already here".
        if holding(card) == column {
            actions.reorder(card, column: column, beforeId: beforeId)
            return
        }
        actions.move(card, to: column, beforeId: beforeId, via: .drop)
    }

    /// A card released over a column. **This is the board's one dispatch
    /// gesture**: a drag is picked up, carried and released, not something a
    /// slipped click does. Dropping into **In progress** starts the assistant
    /// the card names — held with Undo — and the daemon, not this view, moves
    /// the column, so a refused spawn leaves the card where it was. A card
    /// with no assistant is refused in words; a card with a session, or a
    /// board that may not launch, only moves; an unplanned card is asked about
    /// first (`BoardCardActions.move`).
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
        actions.move(card, to: column, via: .drop)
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
    /// One dictionary lookup in the feed's card-named rows, which are
    /// `Agents.row(session:)`'s answers for exactly those ids.
    private func agent(for card: BoardCard) -> FleetRow? {
        card.sessionId.isEmpty ? nil : feed.rows[card.sessionId]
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
/// unchanged, and then a changed line never redraws (13 Nov 2026).
private struct RowCardStack<Content: View>: View {
    static var eagerTileLimit: Int { 60 }

    let compact: Bool
    /// One under the other, each with its own gap above it.
    let oneColumn: Bool
    let items: [BoardTileItem]
    @ViewBuilder let content: () -> Content

    var body: some View {
        if compact {
            NearbyLines(height: BoardRowDensity.trayHeight(items),
                        items: items, content: content)
        } else if oneColumn {
            if items.count <= Self.eagerTileLimit {
                VStack(alignment: .leading, spacing: 0) { content() }
            } else {
                LazyVStack(alignment: .leading, spacing: 0) { content() }
            }
        } else if items.count <= Self.eagerTileLimit {
            TileFlow(minimum: PanelMetrics.boardTileMin,
                     maximum: PanelMetrics.boardColumn,
                     hSpacing: 12, vSpacing: 8, most: 2) { content() }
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
/// guessed and nothing under the reader moves. A line saying why its press
/// was refused is taller by as many rows as the words need, so its tray is
/// drawn and measured instead: `height` is nil then.
private struct NearbyLines<Content: View>: View {
    let height: CGFloat?
    /// Held for the same reason as `RowCardStack.items`.
    let items: [BoardTileItem]
    @ViewBuilder let content: () -> Content
    @State private var near = false

    var body: some View {
        Group {
            if near || height == nil {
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
    /// Never more columns than this.
    var most = Int.max

    /// Columns and column width for `width`.
    func columns(for width: CGFloat) -> (count: Int, width: CGFloat) {
        guard width.isFinite, width > 0 else { return (1, max(0, min(maximum, minimum))) }
        let count = min(most, max(1, Int(((width + hSpacing) / (minimum + hSpacing)).rounded(.down))))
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

/// The edge of an epic's or a goal's group.
private struct BoardGroupEdge: ViewModifier {
    let accent: Bool
    let tight: Bool

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        content
            .padding(.horizontal, tight ? 6 : 12)
            .padding(.vertical, 8)
            .overlay {
                shape.strokeBorder(accent ? Look.accent : Look.line, lineWidth: 1)
                    .opacity(accent ? 0.5 : 1)
                    .allowsHitTesting(false)
            }
            .padding(.vertical, 4)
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
/// Observing the three sources here makes each column re-run its own content
/// on any change to them, without the board's whole body.
struct BoardRowRedraw<Content: View>: View {
    @ObservedObject var state: BoardState
    @ObservedObject private var presses = LookPresses.shared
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
