import SwiftUI
import UIKit

/// Whether the Board's list is scrolled off its top. A plain class held in
/// `@State`: it is written on every crossing and read only at a chip press.
private final class BoardScrollSpot {
    var down = false
}

/// Board, four stacked rows in one scroll. New-card pushes the composer; the
/// card screen is where Start, Refine, move and delete live.
///
/// The paged `TabView` and its chip strip this replaced showed one column at
/// a time and hid the other three behind a swipe. The rows are the Mac's
/// board on the phone — Prep, Backlog, In progress, Done, top to bottom, each
/// folding to its heading line — and which rows start folded is the Mac's
/// own rule (`BoardRowFold`, copied byte-equal at the bottom of this file).
/// A person's folds are held in `@AppStorage` rather than view state, which
/// is what makes them survive a relaunch — as `@State` they reset on every
/// rebuild.
struct BoardView: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @ObservedObject var client: PhoneClient
    @ObservedObject var outbox: OutboxStore
    /// The rows whose fold differs from the default, comma-joined
    /// (`BoardRowFold.encode(joined:)`); "" is the defaults. `RecentlyView`'s
    /// `fleet.recently.collapsed` is the precedent for a remembered fold.
    @AppStorage("board.rowFlips") private var rowFlipsJoined: String = ""
    /// The epics a person folded, comma-joined (`BoardEpics.encode(joined:)`).
    @AppStorage("board.epicFolds") private var epicFoldsJoined: String = ""
    /// What each epic's last START EPIC answered, and the one in flight.
    @State private var epicReports: [String: String] = [:]
    @State private var epicSending: String?
    @StateObject private var arm = Arm()
    @State private var armedClear: ClearDoneScope?
    @State private var pendingClear: ClearDoneScope?
    @State private var clearDoneRefusal = ""
    /// Review & merge all (`ReviewMergeAll`, the Mac's rule byte for byte):
    /// the cards of the press in flight (empty: none), the ones seen at work
    /// since, the ones the Mac refused, whether the presses are still going
    /// out, and the refusals in the Mac's words.
    @State private var reviewMergeAllBatch: [String] = []
    @State private var reviewMergeAllSeenBusy: Set<String> = []
    @State private var reviewMergeAllRefusedIds: Set<String> = []
    @State private var reviewMergeAllSending = false
    @State private var reviewMergeAllRefusals: [String] = []
    @State private var query = ""
    /// What the Filter beside the search keeps (`BoardFacets`). View state
    /// only: a launch starts unfiltered.
    @State private var facets = BoardFacets.Selection()
    @FocusState private var searchFocused: Bool
    /// Which row is in select mode, `nil` for none — one row at a time, the
    /// Mac's `selectingRow` shape: `"prep"` (batch Refine) or `"backlog"`
    /// (batch Start). Each row's SELECT is drawn only while this is nil.
    @State private var selectingRow: String? = nil
    /// The ticked card ids, in tick order (the first names the project the
    /// rest must share); the press sends them in board order.
    @State private var selection: [String] = []
    /// The batch press's refusal in the Mac's own words (or the phone's own
    /// two: the queue's duplicate and a declined Face ID), drawn under the
    /// batch button. The ticks stay, so one can be fixed and pressed again.
    @State private var batchRefusal = ""
    /// The receipt whose refusal was last drawn, so a redraw reads a note
    /// once (`CardDetailView.noteArrived`'s pattern).
    @State private var batchNoteSeen = ""
    /// The Backlog row's synchronous batch Start is out. A synchronous press
    /// has no receipt, so this — not the queue mark — is its in-flight state.
    @State private var batchSending = false
    /// The Mac's report of the last batch Start, verbatim, drawn under the
    /// Backlog heading outside select mode until the next SELECT or the
    /// Board goes away.
    @State private var startReport = ""
    /// The assistant just picked for every ticked card, held on the tile
    /// until the board names it on all of them (or a write is refused).
    @State private var pendingBatchTool: String? = nil
    /// The assistant just picked under an opened card, by card id, held on
    /// the tile until the board names it (or the write is refused).
    @State private var pendingTool: [String: String] = [:]
    /// The one project choice every tab reads (`PhoneProjectChoice`), `""`
    /// for `ALL`, resolved through `FleetProjects.resolve` on every read.
    @EnvironmentObject private var choice: PhoneProjectChoice
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// The card whose swipe buttons are showing, `nil` for none: one card is
    /// open at a time (`docs/phone-contract.md`, *A Prep or Backlog card is
    /// swiped on the Board tab*).
    @State private var revealed: String?
    /// The one card drawn in full among the lines (`PhoneCardLine`), or nil.
    /// View state for this visit: a fresh Board tab starts every line closed.
    @State private var opened: String?
    /// The receipt whose note a swiped card last drew, so a redraw reads a
    /// note once (`batchNoteSeen`'s pattern).
    @State private var swipeNoteSeen = ""
    /// A swiped press the phone's own queue turned down (the duplicate, a
    /// declined Face ID), in its words, drawn under that card.
    @State private var swipeRefusal: [String: String] = [:]
    /// The card the hold just ticked, so the release that follows the hold
    /// is swallowed once instead of unticking it
    /// (`PhoneCardHold.consumesTap`).
    @State private var heldCard: String?
    /// When the hold ticked it: a release that never arrives must not eat a
    /// later tap, so the swallow lasts `PhoneCardHold.releaseWindow` only.
    @State private var heldAt: Date?
    /// Whether the list is scrolled off its top, for the project choice's
    /// count. A plain class, so a scroll redraws nothing.
    @State private var spot = BoardScrollSpot()

    /// The scroll anchor of the list's first content.
    private static let listTop = "board:top"

    private var board: Board { client.snapshot.board }
    private var rowFlips: Set<String> { BoardRowFold.decode(joined: rowFlipsJoined) }
    private var searching: Bool { BoardSearch.isSearching(query) }

    /// The captions are copied **verbatim** from the panel's
    /// `BoardColumn.caption`, and `test_phone_theme_drift.py` pins them, with
    /// one exception (UI audit B6): In progress, whose Mac caption names the
    /// Mac's own press and drop, says what the row is. A caption shows only
    /// while its row is empty.
    private static let columns: [(id: String, title: String, caption: String)] = [
        ("prep", "Prep",
         "Nothing to refine yet — new cards land here"),
        ("backlog", "Backlog",
         "Nothing planned yet — a refined card lands here"),
        ("queue", "Queue",
         "Nothing is waiting — a card you start when every place is taken waits here"),
        ("in_progress", "In progress",
         "Being worked on now"),
        ("done", "Done",
         "Nothing finished yet"),
    ]

    /// The rows this Mac's board draws: no Queue from one that publishes no
    /// places, whose queued cards stay in Backlog and Prep.
    private var drawnColumns: [(id: String, title: String, caption: String)] {
        board.queueColumnSupported ? Self.columns
            : Self.columns.filter { $0.id != "queue" }
    }

    var body: some View {
        Group {
            if board.available {
                columnsHandled
            } else {
                unavailable
            }
        }
        .background(Theme.bg)
    }

    /// Stated, never inferred from an empty card list: a board that is not
    /// there and a board with nothing on it are different facts.
    private var unavailable: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) {
                if client.refreshing {
                    AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                     spoken: "Checking with the Mac")
                        .id("refresh")
                }
                PromptLine(path: "~/board")
                CommentLine(text: "the Mac's board is not available")
                // The queue is the one part of the board that is genuinely
                // here, so it shows even when the Mac's own is not.
                waitingSection
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
        }
        .tint(Theme.phosphor)
        .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
    }

    /// Cards written on this phone that the Mac has not taken yet. Absent at
    /// zero — a heading over nothing is a queue that looks stuck.
    @ViewBuilder
    private var waitingSection: some View {
        if !outbox.entries.isEmpty {
            BoardProjectHeader(title: "WAITING FOR THE MAC (\(outbox.entries.count))")
            ForEach(outbox.entries) { entry in
                OutboxRow(entry: entry, armed: arm.deleteCard == entry.id,
                          sending: outbox.syncing,
                          onRetry: {
                    outbox.retryNow(entry.id)
                    // Swept immediately rather than on the next poll; the
                    // snapshot on hand is at most one poll old, which is
                    // what the landed check reads anyway.
                    Task { await outbox.sync(using: client) }
                }, onRemove: {
                    // The id is load-bearing here and nowhere else in the
                    // app: this is the one list that draws many rows over
                    // one `Arm`. Without it, arming REMOVE on one card
                    // confirmed the first press on any other.
                    if arm.confirm(.deleteCard, id: entry.id) {
                        outbox.remove(entry.id)
                    } else {
                        arm.arm(.deleteCard, id: entry.id)
                    }
                })
            }
        }
    }

    /// The column stack with its first handlers; `columnsHandled` adds the rest.
    /// Split in two so the type-checker takes each chain in reasonable time.
    private var columnsBody: some View {
        // Filtered once for all four rows; everything below reads this.
        let visible = visibleCards
        return VStack(spacing: 0) {
            // The project strip is pinned above the one vertical scroll, so
            // another project is always one tap away. Every row is in that
            // scroll: `ScrollView` + `LazyVStack`, a folded row its heading
            // alone, and the heading is the press that opens it. PIPELINE
            // and the search scroll with the list (UI audit Q10).
            ScrollViewReader { proxy in
            // Fleet's rule, and for Fleet's reason: `ALL` stays pressable
            // while a choice is up, even one with no names listed.
            if !projects.isEmpty || !activeProject.isEmpty {
                projectStrip.background(Theme.bg)
            }
            ScrollView {
                VStack(spacing: 0) {
                    if board.outcomesSupported {
                        PhoneOutcomeProjects(client: client)
                    }
                    pipelineLink
                    searchField
                    filterChips
                    if searching && !visible.anyVisible {
                        CommentLine(text: BoardSearch.noMatchLine(query: query))
                    } else if !activeProject.isEmpty && !visible.anyVisible {
                        // Said in words: a filter that hides every card is not an
                        // empty board.
                        CommentLine(text: BoardProjects.boardLine(project: activeProject))
                    } else if !facets.isEmpty && !visible.anyVisible {
                        CommentLine(text: BoardFacets.noMatchLine(facets))
                    }
                }
                .id(Self.listTop)
                .onGeometryChange(for: Bool.self,
                                  of: { $0.frame(in: .scrollView).minY < -44 },
                                  action: { spot.down = $0 })
                LazyVStack(spacing: 8) {
                    if client.refreshing {
                        AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                         spoken: "Checking with the Mac")
                            .id("refresh")
                    }
                    ForEach(drawnColumns, id: \.id) { item in
                        rowHeading(for: item, visible: visible)
                        if !BoardRowFold.drawnFolded(item.id, flipped: rowFlips,
                                                     searching: searching) {
                            rowBody(for: item.id, visible: visible)
                        }
                    }
                    // The Deploy group under Done (docs/deploy.md): merged
                    // to main, not yet on the remote. Not a column; absent
                    // when nothing is unpushed or the Mac sends no group.
                    PhoneDeployGroupView(client: client, activeProject: activeProject,
                                         onCard: openDeployCard)
                    // The Live group under Deploy (docs/deploy.md *Live*):
                    // on the remote, for a week. Absent when empty or when
                    // the Mac sends no group.
                    PhoneLiveGroupView(client: client, activeProject: activeProject,
                                       onCard: openLiveCard)
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 8)
            }
            .tint(Theme.phosphor)
            .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
            // While a row selects, its count, verb and assistant row sit in
            // a bar above the tab bar; the inset keeps the last card clear.
            .safeAreaInset(edge: .bottom, spacing: 0) { selectionBar }
            // Another project is another list: show it from its top. Watched
            // on what is drawn, so a second tap on the chosen chip (which
            // opens the project) moves nothing.
            .onChange(of: activeProject) { _, _ in landAtTop(proxy) }
            // Dragging the rows puts the keyboard away too, the way the
            // composer's scroll does.
            .scrollDismissesKeyboard(.interactively)
            // Leaving the Board keeps the ticks: a person who goes to
            // another tab and comes back finds the batch where they left it.
            // Only a waiting confirmation goes.
            .onDisappear {
                arm.disarm()
                revealed = nil
                startReport = ""
            }
            }
        }
        // A changed tick list buzzes once, the hold's first tick included.
        .sensoryFeedback(.selection, trigger: selection)
        .onChange(of: client.snapshot.generatedAt) { _, _ in
            noteClearDoneSnapshot()
            noteReviewMergeAllSnapshot()
            pruneSelection()
            if let open = revealed,
               !PhoneCardSwipe.rows.contains(where: { row in
                   board.cards(in: row).contains { $0.id == open }
               }) {
                revealed = nil
            }
        }
        // The search and the project filter keep the ticks — the batch
        // button's count names every ticked card, drawn or not — and disarm
        // a waiting press, confirmed over a board no longer on screen.
        .onChange(of: query) { _, _ in disarmBatch() }
        .onChange(of: choice.name) { _, _ in disarmBatch() }
        // A swiped-open card shuts when the list under it changes.
        .onChange(of: query) { _, _ in revealed = nil }
        .onChange(of: choice.name) { _, _ in revealed = nil }
        // A card in select mode does not swipe, and entering it shuts one.
        .onChange(of: selectingRow) { _, _ in revealed = nil }
    }

    private var columnsHandled: some View {
        columnsBody
        // A changed set of ticks is a different press: the arm was keyed on
        // the old list, so it goes rather than firing on a set nobody read.
        .onChange(of: selection) { _, _ in disarmBatch() }
        // The batch press left the queue. Landed with nothing said: select
        // mode is done. Refused: the note below keeps the ticks.
        .onChange(of: client.queueMark(for: PhoneRowSelection.scope)) { _, mark in
            // Only the Prep row's own press ends the Prep row's select mode:
            // a Refine receipt leaving the queue never ends a Backlog one.
            guard selectingRow == "prep" else { return }
            if mark == nil && client.queueNote(for: PhoneRowSelection.scope) == nil {
                leaveSelectMode()
            }
        }
        .onChange(of: client.queueNote(for: PhoneRowSelection.scope)) { _, queued in
            batchNoteArrived(queued)
        }
        .onAppear {
            batchNoteArrived(client.queueNote(for: PhoneRowSelection.scope))
        }
        .onChange(of: arm.clearDone) { _, id in
            if id == nil { armedClear = nil }
        }
        // The write-back that forgets a project that has gone is
        // `PhoneProjectChoice.sync(board:)`, run once from `ContentView`.
    }

    // MARK: - Project filter

    /// The strip Fleet draws (`PhoneProjectStrip`), fed the board's facts:
    /// open cards (Prep, Backlog, In progress) per project, as Fleet counts
    /// live agents rather than finished ones.
    private var projectStrip: some View {
        PhoneProjectStrip(names: projects, active: activeProject,
                          total: openProjects.count,
                          counts: BoardProjects.counts(openProjects),
                          live: client.snapshot.projectChipFacts,
                          noun: (one: "open card", many: "open cards"),
                          addable: PhoneProjectShow.addable(board: board, choice: choice),
                          onShow: PhoneProjectShow.onShow(board: board, client: client,
                                                          choice: choice,
                                                          surface: PhoneTab.board.rawValue),
                          onHide: PhoneProjectShow.onHide(board: board, client: client,
                                                          choice: choice,
                                                          surface: PhoneTab.board.rawValue),
                          surface: PhoneTab.board.rawValue,
                          pinned: true,
                          press: { press in
                              noteProjectPress(press)
                              choice.handle(press, on: .board)
                          })
    }

    /// Every card the Mac listed, all four rows, before any filter.
    private var allCards: [BoardCard] {
        Self.columns.flatMap { board.cards(in: $0.id) }
    }

    private var openProjects: [String] {
        BoardProjects.openColumns.flatMap { board.cards(in: $0).map(\.project) }
    }

    /// Only the projects the Mac says have a live session — a
    /// project whose session ended leaves the strip (its cards stay under
    /// ALL), and the write-back below forgets it as a choice.
    private var projects: [String] {
        choice.names(board: board)
    }

    /// The stored choice resolved against the names on screen, on read as
    /// well as on write-back — Fleet's `activeProject`, for the same reason.
    private var activeProject: String {
        // `""` is `ALL` whatever the names are (`resolve`'s own first
        // line), so the walk over every card that builds them is skipped.
        guard !choice.name.isEmpty else { return choice.name }
        return choice.active(board: board)
    }

    /// Daemon tally when the Mac sent one; listed-card count only for an
    /// older daemon that sends no map. A non-empty map that omits a column
    /// is 0, never a recount of the preview — Done's chip may honestly
    /// outnumber the cards on the page.
    ///
    /// Nothing is subtracted for a card whose delete is in flight. The
    /// subtraction existed because such a card was hidden from the page; it
    /// is now drawn, greyed, so taking it off the chip would be the count
    /// and the list disagreeing rather than agreeing.
    ///
    /// While a search is up the heading chip counts the visible cards -
    /// the list actually drawn — instead of this tally. Clearing the field
    /// returns here.
    private func count(for id: String) -> Int {
        if board.counts.isEmpty || id == "queue" {
            return board.shownCards(in: id).count
        }
        // The Mac counts by the stored column: a queued card is counted in
        // Queue, so it comes off its stored column's number.
        let queued = board.queueColumnSupported && id != "done"
            ? board.cards(in: id).filter(\.isQueued).count : 0
        return id == "done" ? board.doneShownCount
            : (board.counts[id] ?? 0) - queued
    }

    /// The project filter first, then the search, for every column, once.
    ///
    /// `activeProject` is read **once**, before the filter, and that hoist
    /// is load-bearing: it is a computed property (it once walked every
    /// card on the board through `projects`), so reading it inside the
    /// closure made one call O(cards²). The body re-runs on every publish of
    /// the client - about half a second of main thread per poll on a
    /// 180-card board (measured in a debug build on the live board: 457 ms
    /// before, 3 ms after), which is what froze the Board tab's scroll. The
    /// partition is built once per redraw (`columnsBody`) and passed down,
    /// and an action that runs outside a redraw builds its own. Pinned by
    /// `test_phone_board_project_filter.py`.
    private var visibleCards: BoardVisibleCards<BoardCard> {
        let activeProject = activeProject
        let query = query
        return BoardVisibleCards(
            columns: Self.columns.map(\.id),
            cards: { board.shownCards(in: $0) },
            keepProject: { BoardProjects.matches(project: $0.project, active: activeProject) },
            keepSearch: { BoardSearch.matches(query: query, title: $0.title, summary: $0.summary, project: $0.project, id: $0.id) && keepsFacets($0) })
    }

    /// Whether the Filter keeps this card. An id search (`#4c78…`) names
    /// exactly the cards it names, so it **bypasses** the Filter: a reveal
    /// must never land on an emptied board.
    private func keepsFacets(_ card: BoardCard) -> Bool {
        if facets.isEmpty || BoardSearch.idPrefix(query) != nil { return true }
        return BoardFacets.keeps(
            facets, source: card.source, kind: card.kind, area: card.area,
            tool: card.tool,
            needsYou: BoardFacets.needsYou(
                decisionDue: card.decisionDue,
                manualCheckDue: card.manualCheckDue,
                awaitsReview: card.awaitsReview,
                refused: !card.dispatchError.isEmpty,
                startAsked: !card.startAskId.isEmpty))
    }

    /// One choice in the Filter's menu or a chip's ×, counted by facet and
    /// closed-list value only (`phone_board_filter_changed`).
    private func toggleFacet(_ facet: BoardFacets.Facet, _ value: String) {
        let on = facets.toggle(facet: facet, value: value)
        PhoneAnalytics.shared.boardFilterChanged(
            facet: BoardFacets.eventFacet(facet),
            value: BoardFacets.eventValue(facet, value),
            on: on, active: facets.activeCount)
    }

    private func clearFacets() {
        guard !facets.isEmpty else { return }
        facets.clear()
        PhoneAnalytics.shared.boardFilterChanged(
            facet: "clear", value: "none", on: false, active: 0)
    }

    /// The way through to the per-project pipeline. Drawn only where the Mac
    /// has said it will honour something on that screen — absent, never a
    /// link to a page of inert controls. No new tab: `PhoneTab`,
    /// `PhoneRouter` and the widget's deep links are untouched, so this is a
    /// push inside the Board tab's own navigation stack.
    @ViewBuilder
    private var pipelineLink: some View {
        if board.queueWritable || board.preferencesWritable {
            NavigationLink {
                PipelineView(client: client)
            } label: {
                HStack(spacing: 6) {
                    Text("PIPELINE")
                        .font(Theme.Text.meta.mono(.semibold))
                        .tracking(0.8)
                    Text("›").font(Theme.Text.meta.mono())
                        .accessibilityHidden(true)
                }
                .foregroundStyle(Theme.dim)
                .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                .padding(.horizontal, 12)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
        }
    }

    /// Scrolls with the rows. The tab root hides the navigation bar, so a
    /// system search field drawn into that bar would be invisible.
    private var searchField: some View {
        HStack(spacing: 8) {
            Text(">")
                .font(Theme.Text.meta.mono(.medium))
                .foregroundStyle(Theme.phosphor)
            TextField("", text: $query,
                      prompt: Text(BoardSearch.placeholder).foregroundStyle(Theme.faint))
                .font(Theme.Text.meta.mono())
                .foregroundStyle(Theme.phosphorBright)
                .textFieldStyle(.plain)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .submitLabel(.search)
                // The keyboard's Search key is the way out: the query
                // stays, the keyboard goes. Without this the key did
                // nothing and an empty search had no exit at all.
                .onSubmit { searchFocused = false }
                .focused($searchFocused)
                .accessibilityLabel("Search the board")
                .accessibilityHint("Narrows every column to cards whose title, summary or project contain the words")
            // One control with two words: DONE while the keyboard is up
            // over an empty query (puts it away), CLEAR once there is a
            // query (empties it and puts the keyboard away).
            if searchFocused || !query.isEmpty {
                DecryptButton(query.isEmpty ? "× DONE" : "× CLEAR") {
                    query = ""
                    searchFocused = false
                }
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.phosphor)
                    .frame(minWidth: 44, minHeight: 44)
                    .contentShape(Rectangle())
                    .buttonStyle(.plain)
                    .accessibilityLabel(query.isEmpty ? "Hide the keyboard"
                                                      : "Clear the search")
            }
            filterMenu
        }
        .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
        .padding(.horizontal, 12)
        .fieldWell(focused: searchFocused, glass: true, onTap: { searchFocused = true })
        .padding(.horizontal, 12)
    }

    /// The Filter at the end of the search line (`BoardFacets`): who added a
    /// card, its kind, area, assistant and "needs you". The Added-by section
    /// is drawn only where the Mac composes a source.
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
                    facetItem(.kind, value, BoardFacets.chipLabel(.kind, value))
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
                        facetItem(.tool, tool, BoardFacets.chipLabel(.tool, tool))
                    }
                }
            }
            Section("Needs you") {
                facetItem(.needsYou, "needs_you", "Needs you")
            }
            if !facets.isEmpty {
                DecryptButton("Clear filters") { clearFacets() }
            }
        } label: {
            Text(facets.isEmpty ? "FILTER" : "FILTER \(facets.activeCount)")
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.phosphor)
                .frame(minWidth: 44, minHeight: 44)
                .contentShape(Rectangle())
        }
        .accessibilityLabel("Filter the board")
        .accessibilityHint("Narrows the board by who added a card, its kind, area or assistant, or whether it needs you")
    }

    @ViewBuilder
    private func facetItem(_ facet: BoardFacets.Facet, _ value: String,
                           _ title: String) -> some View {
        DecryptButton(action: { toggleFacet(facet, value) }) {
            if facets.has(facet: facet, value: value) {
                Label(title, systemImage: "checkmark")
            } else {
                Text(title)
            }
        }
    }

    /// One removable chip per active choice, wrapping under the search line.
    @ViewBuilder
    private var filterChips: some View {
        let chips = BoardFacets.chips(facets, areaName: Areas.name)
        if !chips.isEmpty {
            BoardFilterFlow(spacing: 6) {
                ForEach(chips, id: \.self) { chip in
                    DecryptButton(action: { toggleFacet(chip.facet, chip.value) }) {
                        Text("× \(chip.label)")
                            .font(Theme.Text.micro.mono())
                            .foregroundStyle(Theme.phosphor)
                            .padding(.horizontal, 8).padding(.vertical, 6)
                            .chipChrome(stroke: Theme.faint)
                            .frame(minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Remove the \(chip.label) filter")
                }
            }
            .padding(.horizontal, 12)
        }
    }

    /// Finished cards waiting on a person's manual check.
    private var manualChecksDue: Int {
        board.shownCards(in: "done").filter(\.manualCheckDue).count
    }

    /// A chip tap that changes the project is counted: whether it is one
    /// project or ALL, and whether the list was scrolled down. Never a name.
    private func noteProjectPress(_ press: ProjectChipFacts.Press) {
        guard case .choose(let name) = press, name != activeProject else { return }
        PhoneAnalytics.shared.boardProjectChosen(
            scope: name.isEmpty ? "all" : "one", scrolled: spot.down)
    }

    /// The top of the list, after the new project's rows are laid out: a
    /// short list must not be left scrolled past its end. Not animated, and
    /// no fold is touched.
    private func landAtTop(_ proxy: ScrollViewProxy) {
        DispatchQueue.main.async {
            proxy.scrollTo(Self.listTop, anchor: .top)
        }
    }

    /// A row's heading, and the press that folds it. The count is the same
    /// folded or open — a fold hides cards, never the number of them. The
    /// glyph is `RecentlyView`'s; the label is the old per-page heading's.
    /// No cap on the caption: it wraps.
    private func rowHeading(for item: (id: String, title: String, caption: String),
                            visible: BoardVisibleCards<BoardCard>) -> some View {
        let folded = BoardRowFold.drawnFolded(item.id, flipped: rowFlips, searching: searching)
        // A search or a project filter counts what is drawn: the daemon's
        // tally spans every project.
        let count = searching || !activeProject.isEmpty
            ? visible.visible(in: item.id).count : count(for: item.id)
        // The fold, once: the heading's press, and the `⋯` items that need
        // the row open to draw their confirmation.
        let toggle = {
            rowFlipsJoined = BoardRowFold.encode(joined: BoardRowFold.toggled(item.id, flipped: rowFlips))
        }
        // UI audit B6: chevron, name, the count in a pill and the row's `⋯`;
        // the caption only while the row is empty.
        return HStack(alignment: .center, spacing: 6) {
            DecryptButton {
                toggle()
            } label: {
                VStack(alignment: .leading, spacing: 2) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(folded ? "▸" : "▾")
                            .font(Theme.Text.body.mono(.semibold))
                            .foregroundStyle(Theme.faint)
                            .accessibilityHidden(true)
                        Text(item.title)
                            .font(Theme.Text.heading.prose(.semibold))
                            .foregroundStyle(Theme.text)
                        Text(String(count))
                            .font(Theme.Text.meta.mono(.semibold))
                            .foregroundStyle(Theme.muted)
                            .padding(.horizontal, 8)
                            .padding(.vertical, 2)
                            .background(Capsule().fill(Theme.raised))
                    }
                    if count == 0 {
                        Text(item.caption)
                            .font(Theme.Text.body.prose())
                            .foregroundStyle(Theme.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    } else if item.id == "done" && manualChecksDue > 0 {
                        // The header's fact line: what in this row waits on you.
                        Text("\(manualChecksDue) waiting on a manual check")
                            .font(Theme.Text.meta.mono())
                            .foregroundStyle(Theme.amber)
                    }
                }
                .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                .padding(.top, 6)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            // On the `Button`, so `.combine`: `.ignore` would drop the press.
            .accessibilityElement(children: .combine)
            .accessibilityLabel("\(item.title), \(count) cards, \(folded ? "folded" : "open")")
            .accessibilityHint(folded ? "Shows the cards" : "Hides the cards")
            .accessibilityAddTraits(.isHeader)
            if item.id == "prep" { newCardButton }
            rowMenu(for: item.id, visible: visible, open: folded ? toggle : {})
        }
    }

    /// `+` on the Prep heading (UI audit B6, the Mac heading's own): the
    /// composer, whose card lands in Prep. The same route as the top bar's
    /// New card and the `bobphone://compose` link — `PhoneRouter.openComposer`,
    /// which the Board tab's root answers by pushing its composer.
    private var newCardButton: some View {
        DecryptButton(action: { PhoneRouter.shared.openComposer() }) {
            Image(systemName: "plus")
                .font(Theme.Text.title.mono(.semibold))
                .foregroundStyle(Theme.phosphor)
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("New card")
    }

    /// Whether the row offers Select…: the Mac takes the row's batch verb,
    /// no row is selecting, no batch press is out, and at least two drawn
    /// cards could be ticked. Absent, never inert.
    private func offersSelect(_ id: String, _ all: BoardVisibleCards<BoardCard>) -> Bool {
        guard selectingRow == nil else { return false }
        switch id {
        case "prep":
            return board.refineBatchSupported && batchMark == nil
                && PhoneRowSelection.offersSelect("prep", cards: all.visible(in: "prep"),
                                                  dispatchEnabled: board.dispatchEnabled)
        case "backlog":
            return board.startBatchSupported && !batchSending
                && PhoneRowSelection.offersSelect("backlog", cards: all.visible(in: "backlog"),
                                                  dispatchEnabled: board.dispatchEnabled)
        default:
            return false
        }
    }

    /// Select…'s steps: the old SELECT word's, for either row.
    private func enterSelect(_ id: String) {
        arm.disarm()
        selection = []
        batchRefusal = ""
        if id == "backlog" { startReport = "" }
        selectingRow = id
    }

    /// The heading's `⋯` (UI audit B6): Select…, Review & merge all and
    /// Clear done…, each only where it can act, and the menu absent when
    /// none can. An item is the first press; its confirmation is drawn
    /// under the heading as an inline pair.
    @ViewBuilder
    private func rowMenu(for id: String, visible all: BoardVisibleCards<BoardCard>,
                         open: @escaping () -> Void) -> some View {
        let canSelect = offersSelect(id, all)
        let mergeIds = id == "done" && board.available && board.mergeWritable
            && reviewMergeAllBatch.isEmpty ? ReviewMergeAll.ids(board.cards) : []
        let clearDone = id == "done" && board.available && board.clearDoneWritable
            && board.hasSafeDoneClearToken && board.doneCount > 0
            && pendingClear == nil && arm.clearDone == nil
        if canSelect || !mergeIds.isEmpty || clearDone {
            Menu {
                if canSelect {
                    DecryptButton("Select…") { enterSelect(id) }
                }
                if !mergeIds.isEmpty {
                    DecryptButton("Review & merge all") {
                        open()
                        reviewMergeAllRefusals = []
                        arm.arm(.reviewMergeAll, id: mergeIds.joined(separator: ","))
                    }
                }
                if clearDone {
                    if board.clearDoneProjectWritable
                        && !board.doneScopes.isEmpty {
                        Menu("Clear done in one project") {
                            ForEach(orderedDoneScopes) { one in
                                DecryptButton(doneScopeTitle(one)) {
                                    open()
                                    armClearDone(one)
                                }
                            }
                        }
                    }
                    DecryptButton("Clear done in every project…") {
                        open()
                        armClearDone()
                    }
                }
            } label: {
                Image(systemName: "ellipsis")
                    .font(Theme.Text.title.mono(.semibold))
                    .foregroundStyle(Theme.phosphor)
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .accessibilityLabel("Row actions")
        }
    }

    /// What an open row draws under its heading — the old page body minus
    /// its own `ScrollView`, since the four rows share one now.
    @ViewBuilder
    private func rowBody(for id: String, visible all: BoardVisibleCards<BoardCard>) -> some View {
        // Every card the Mac listed, including one whose delete is in
        // flight — that one is drawn greyed and inert by `cardLink`, not
        // filtered away. `Board.cards(in:)` stays raw: the outbox's landed
        // check reads the same list. Only Done's cards that moved on to Live
        // are left out here (`Board.shownCards(in:)`).
        let cards = board.shownCards(in: id)
        let visible = all.visible(in: id)
        if id == "prep" {
            prepBatchControl(all)
            waitingSection
        }
        if id == "backlog" {
            backlogBatchControl(all)
        }
        if id == "done" {
            reviewMergeAllChrome
            clearDoneChrome
        }
        if cards.isEmpty {
            if id == "done" && board.doneShownCount > 0 {
                doneEmptyLine(count: board.doneShownCount)
            } else {
                CommentLine(text: "nothing here")
            }
        } else if all.projectCards(in: id).isEmpty {
            CommentLine(text: BoardProjects.rowLine(project: activeProject))
        } else if visible.isEmpty {
            CommentLine(text: "no cards match")
        } else if id == "queue" {
            queueStack(visible)
        } else if BoardEpics.groups(id) && !board.epics.isEmpty {
            groupedStack(tickedFirst(visible, in: id), row: id, all)
        } else {
            cardsStack(tickedFirst(visible, in: id), all)
        }
    }

    /// Queue's cards, one group for each project in the board's order. No
    /// epics, no swipe and no hold in this row.
    private func queueStack(_ cards: [BoardCard]) -> some View {
        let names = Set(cards.map(\.project)).sorted {
            if $0.isEmpty != $1.isEmpty { return !$0.isEmpty }
            return $0.localizedCaseInsensitiveCompare($1) == .orderedAscending
        }
        return ForEach(names, id: \.self) { name in
            PhoneQueueGroup(client: client, project: name,
                            cards: cards.filter { $0.project == name },
                            showName: activeProject.isEmpty, showAll: searching)
        }
    }

    /// Prep and Backlog under their epic headings (`BoardEpics`), every
    /// other row — and a Mac that sends no epics — as the flat stack.
    @ViewBuilder
    private func groupedStack(_ cards: [BoardCard], row id: String,
                              _ all: BoardVisibleCards<BoardCard>) -> some View {
        let known = Set(board.epics.map(\.id))
        let sections = BoardEpics.sections(cards.map {
            BoardEpics.Member(id: $0.id, epic: $0.epicId,
                              rank: BoardEpics.rank($0.epicRank))
        }, known: known)
        let byId = Dictionary(cards.map { ($0.id, $0) },
                              uniquingKeysWith: { first, _ in first })
        ForEach(Array(sections.enumerated()), id: \.offset) { _, section in
            switch section {
            case .loose(let ids):
                if BoardEpics.hasEpics(sections) {
                    looseHeading(row: id, count: ids.count)
                }
                if !BoardEpics.hasEpics(sections)
                    || !BoardEpics.drawnFolded(BoardEpics.looseKey(id), folds: epicFolds,
                                               searching: !query.isEmpty) {
                    cardsStack(ids.compactMap { byId[$0] }, all)
                }
            case .epic(let epicId, let ids):
                // The epic's tray: one step lighter than the page, holding
                // its heading, its stage bar and, unless folded, its cards.
                VStack(alignment: .leading, spacing: 8) {
                    epicHeading(epicId, row: id, members: ids.compactMap { byId[$0] })
                    if !BoardEpics.drawnFolded(epicId, folds: epicFolds,
                                               searching: !query.isEmpty) {
                        cardsStack(ids.compactMap { byId[$0] }, all)
                    }
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 6)
                .background(RoundedRectangle(cornerRadius: 14).fill(Theme.surface))
                .overlay(RoundedRectangle(cornerRadius: 14).stroke(Theme.hair, lineWidth: 1))
            }
        }
    }

    /// The "No epic" heading a row with epics ends in: foldable like an epic,
    /// with no START and no report.
    @ViewBuilder
    private func looseHeading(row id: String, count: Int) -> some View {
        let key = BoardEpics.looseKey(id)
        let folded = BoardEpics.drawnFolded(key, folds: epicFolds,
                                            searching: !query.isEmpty)
        DecryptButton(action: {
            epicFoldsJoined = BoardEpics.encode(
                joined: BoardEpics.toggled(epicFolds, key))
        }) {
            // A quiet left-aligned divider, never a tray: loose cards must
            // not read as a broken epic.
            HStack(spacing: 8) {
                Image(systemName: folded ? "chevron.right" : "chevron.down")
                    .font(Theme.Text.micro.mono(.bold))
                    .foregroundStyle(Theme.faint)
                    .accessibilityHidden(true)
                Text(BoardEpics.looseTitle)
                    .font(Theme.Text.meta.prose(.semibold))
                    .foregroundStyle(Theme.dim)
                Text(String(count))
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.faint)
                Rectangle().fill(Theme.hair).frame(height: 1)
                    .accessibilityHidden(true)
            }
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(folded ? "Open \(count) cards not in an epic"
                                   : "Fold \(count) cards not in an epic")
        .accessibilityAddTraits(.isHeader)
    }

    private var epicFolds: Set<String> { BoardEpics.decode(joined: epicFoldsJoined) }

    /// An epic's heading, the top of its tray: fold chevron, the name with
    /// its fact line (`BoardEpics.tallyLine`), in Backlog an armed-then-
    /// confirmed START that says how many it starts (`BoardEpics.startWord`)
    /// where the Mac says it takes the verb, and the epic's stage bar — full
    /// width when open, short under the name when folded.
    @ViewBuilder
    private func epicHeading(_ epicId: String, row id: String,
                             members: [BoardCard]) -> some View {
        let title = board.epics.first { $0.id == epicId }?.title ?? ""
        let name = title.trimmingCharacters(in: .whitespacesAndNewlines)
        let folded = BoardEpics.drawnFolded(epicId, folds: epicFolds,
                                            searching: !query.isEmpty)
        let planned = id == "backlog"
            ? members.filter { !$0.planPath.isEmpty && $0.batchRank.isEmpty }.count : 0
        let canStart = planned > 0 && board.startEpicSupported && board.dispatchEnabled
        let stages = BoardEpics.stageCounts(epicId, cards: board.cards.map {
            (epic: $0.epicId, row: $0.column)
        })
        let fact = BoardEpics.tallyLine(stages: stages, here: members.count)
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                DecryptButton(action: {
                    epicFoldsJoined = BoardEpics.encode(
                        joined: BoardEpics.toggled(epicFolds, epicId))
                }) {
                    HStack(spacing: 8) {
                        Image(systemName: folded ? "chevron.right" : "chevron.down")
                            .font(Theme.Text.micro.mono(.bold))
                            .foregroundStyle(Theme.dim)
                            .accessibilityHidden(true)
                        VStack(alignment: .leading, spacing: 3) {
                            Text(name.isEmpty ? "Epic" : name)
                                .font(Theme.Text.body.prose(.semibold))
                                .foregroundStyle(Theme.text)
                                .multilineTextAlignment(.leading)
                            Text(fact)
                                .font(Theme.Text.micro.mono())
                                .foregroundStyle(Theme.dim)
                            if folded {
                                PhoneEpicStageBar(stages: stages, height: 4)
                                    .frame(maxWidth: 160)
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityElement(children: .combine)
                .accessibilityLabel("Epic \(name.isEmpty ? "Epic" : name), \(fact), "
                                    + (folded ? "folded" : "open"))
                .accessibilityHint(folded ? "Shows the cards" : "Hides the cards")
                .accessibilityAddTraits(.isHeader)
                if canStart {
                    let armed = arm.startEpic == epicId
                    DecryptButton(action: { pressStartEpic(epicId) }) {
                        Text(epicSending == epicId ? "Starting…"
                             : BoardEpics.startWord(planned: planned, armed: armed))
                            .font(Theme.Text.micro.mono(.semibold))
                            .foregroundStyle(armed ? Theme.amber : Theme.phosphor)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 6)
                            .overlay(RoundedRectangle(cornerRadius: 8)
                                .stroke(armed ? Theme.amber : Theme.phosphor, lineWidth: 1))
                            .frame(minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .disabled(epicSending != nil)
                    .accessibilityLabel(armed
                        ? "Confirm: start \(planned) planned cards in epic \(title)"
                        : "Start \(planned) planned cards in epic \(title)")
                }
            }
            if !folded {
                PhoneEpicStageBar(stages: stages, height: 6)
            }
            if let report = epicReports[epicId], !report.isEmpty {
                Text(report)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(report)
            }
        }
    }

    /// Armed on the first press, sent on the second, keyed on the epic's id.
    private func pressStartEpic(_ epicId: String) {
        if arm.confirm(.startEpic, id: epicId) {
            Task { @MainActor in await sendStartEpic(epicId) }
        } else {
            arm.arm(.startEpic, id: epicId)
        }
    }

    /// Sent synchronously and never banked, `sendStartBatch`'s rule: it opens
    /// a terminal, so it happens at the person's press or not at all. The
    /// reply's words — including what it left behind — are drawn under the
    /// heading whether or not the press landed.
    private func sendStartEpic(_ epicId: String) async {
        arm.disarm()
        epicSending = epicId
        epicReports[epicId] = ""
        let result = await client.post(action: PhoneActions.boardStartEpic,
                                       fields: ["epic_id": epicId],
                                       scope: PhoneRowSelection.startScope)
        epicSending = nil
        epicReports[epicId] = result.detail
    }

    /// The selecting row draws its ticked cards first, in the row's own
    /// order among themselves, so a batch being gathered sits together at
    /// the top of Prep or Backlog. Every other row is untouched.
    private func tickedFirst(_ cards: [BoardCard], in id: String) -> [BoardCard] {
        guard selectingRow == id, !selection.isEmpty else { return cards }
        let ticked = Set(selection)
        return cards.filter { ticked.contains($0.id) }
            + cards.filter { !ticked.contains($0.id) }
    }

    /// What the finished row says when it draws no cards.
    ///
    /// The count is store-wide, so a blank row under a number must never be
    /// left unexplained. Until the finished column has been fetched it is
    /// *incomplete*, not empty, and it says so; a fetch that failed says that
    /// and offers to ask again. Only once it is in hand is the old sentence
    /// the honest one.
    @ViewBuilder
    private func doneEmptyLine(count: Int) -> some View {
        switch client.doneArchiveState {
        case .loading:
            Text("Reading the \(count) finished items…")
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
        case .failed:
            VStack(alignment: .leading, spacing: 6) {
                Text("Could not read the finished items.")
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
                DecryptButton("Retry") { client.retryDoneArchive() }
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.phosphor)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        case .ready:
            Text("\(count) Done items exist across all projects, "
                 + "but none are on this page.")
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    /// Group under project headings only when the column spans more than one
    /// named project. 0–1 projects keep the flat snapshot order. The decision
    /// lives in `CardSheetSwipe.drawnGroups`, shared with the card sheet's swipe.
    @ViewBuilder
    private func cardsStack(_ cards: [BoardCard], _ all: BoardVisibleCards<BoardCard>) -> some View {
        let groups = CardSheetSwipe.drawnGroups(cards, project: \.project)
        ForEach(groups, id: \.name) { group in
            if groups.count > 1 {
                BoardProjectHeader(title: group.name)
            }
            ForEach(group.cards) { card in
                cardLink(card, all)
            }
        }
    }

    /// A Deploy row's press: find that card on the board — the search opens
    /// every row — and open its line in place. A card the phone does not
    /// hold (outside the Done preview) is left alone.
    private func openDeployCard(_ id: String) {
        guard let card = board.cards.first(where: { $0.id == id }) else { return }
        arm.disarm()
        query = card.title
        opened = card.id
    }

    /// A Live row's press: its card has left Done's rows, so there is no
    /// line to open in place — open its card screen. A card the phone does
    /// not hold (outside the Done preview) is left alone.
    private func openLiveCard(_ id: String) {
        guard let card = board.cards.first(where: { $0.id == id }) else { return }
        arm.disarm()
        sheets.show(.card(card))
    }

    @ViewBuilder
    private func cardLink(_ card: BoardCard, _ all: BoardVisibleCards<BoardCard>) -> some View {
        if selectingRow == "prep" && card.column == "prep" {
            // Select mode: the tile is a tick box, and the press toggles it
            // rather than opening the card.
            tickableCard(card)
        } else if selectingRow == "backlog" && card.column == "backlog" {
            // The Backlog row's select mode: the same tick box, judged by
            // the Start rule.
            tickableCard(card)
        } else {
            // A card on its way out stays where it is, dimmed and saying so,
            // and the way through to its detail screen is shut: the press
            // happened on that screen, `apply(result, pop: true)` popped back
            // here, and re-opening a card being destroyed is not a route.
            let leaving = client.cardLeaving(card.id)
            let swipes = PhoneCardSwipe.rows.contains(card.column) && !leaving
            let primary = swipePrimary(for: card)
            let isOpen = opened == card.id
            // The line's one verb, pressed without opening the card: what
            // its button wears right now, and the room the line leaves it.
            let verbWords = primary.flatMap { lineVerbWords($0, for: card) }
            let verbSlot = PhoneCardLine.verbSlot(primary: primary != nil && !leaving,
                                                  worded: verbWords != nil)
            let tile = DecryptButton(action: {
                // A slid-aside card closes instead of opening.
                if revealed == card.id {
                    revealed = nil
                    return
                }
                // A tap goes straight to the card screen (13 Dec 2026: the
                // in-between card opened in place was taken away).
                arm.disarm()
                swipeRefusal[card.id] = nil
                sheets.show(.card(card))
            }) {
                PhoneBoardCard(card: card,
                               notice: client.boardNotices[card.id] ?? "",
                               leaving: leaving,
                               live: liveStageNames(card),
                               bucket: sessionBucket(card),
                               face: isOpen ? .opened : .line,
                               verbSlot: isOpen ? 0 : verbSlot)
                    .equatable()
            }
            .buttonStyle(.plain)
            .disabled(leaving)
            // The line's verb: its own button over the room the line keeps
            // clear, never a button inside the line's button.
            .overlay(alignment: .trailing) {
                if !isOpen, let primary, verbSlot > 0 {
                    lineVerbButton(primary, for: card, words: verbWords)
                        .frame(width: verbSlot)
                        .padding(.trailing, SignalTokens.Spacing.md)
                }
            }
            .accessibilityHint(isOpen ? "" : "Opens the card screen")
            .accessibilityAction(named: "Open card screen") {
                swipeRefusal[card.id] = nil
                sheets.show(.card(card))
            }
            // The way back to the line, where the line's chevron was: its
            // own button over the corner the opened face keeps clear.
            .overlay(alignment: .topLeading) {
                if isOpen {
                    DecryptButton(action: { opened = nil }) {
                        Image(systemName: "chevron.down")
                            .font(Theme.Text.meta.mono(.semibold))
                            .foregroundStyle(Theme.phosphor)
                            .frame(width: PhoneBoardCard.closeSlot, height: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Close back to one line")
                }
            }
            // Beside the tap and the swipe's drag, never instead of them: a
            // finger that moves is a scroll or a swipe and the hold fails.
            .simultaneousGesture(LongPressGesture(minimumDuration: PhoneCardHold.minimumDuration, maximumDistance: PhoneCardHold.maximumDistance)
                .onEnded { _ in hold(card, fromTouch: true) })
            let holdable = PhoneCardHold.entersSelect(
                column: card.column, card: card, cards: all.visible(in: card.column),
                supported: card.column == "prep" ? board.refineBatchSupported
                                                 : board.startBatchSupported,
                pressOut: card.column == "prep" ? batchMark != nil : batchSending,
                selecting: selectingRow, dispatchEnabled: board.dispatchEnabled)
            if swipes {
                VStack(alignment: .leading, spacing: 4) {
                    SwipeRevealRow(revealed: revealed == card.id, onReveal: { open in
                        // Only a real change disarms: a drag that ends where
                        // it began leaves a waiting "Really start?" alone.
                        if open, revealed != card.id {
                            revealed = card.id
                            arm.disarm()
                        } else if !open, revealed == card.id {
                            revealed = nil
                            arm.disarm()
                        }
                    }, actions: {
                        swipeButtons(for: card, primary: primary)
                    }, content: {
                        tile
                            .accessibilityActions {
                                // The same rule as the line's verb (UI audit
                                // B2): an irreversible verb arms, the pair
                                // under the line confirms.
                                if let primary {
                                    DecryptButton(swipeLabel(primary, for: card)) {
                                        pressArmed(primary, card)
                                    }
                                }
                                DecryptButton(PhoneCardSwipe.deleteSpoken) {
                                    arm.arm(.deleteCard, id: card.id)
                                }
                                if holdable {
                                    DecryptButton("Select") { hold(card) }
                                }
                            }
                    })
                    if isOpen {
                        openedActions(for: card, primary: primary, holdable: holdable)
                    }
                    swipeNote(for: card)
                    lineConfirm(for: card)
                }
                .onAppear { swipeNoteArrived(client.queueNote(for: card.id), for: card) }
                .onChange(of: client.queueNote(for: card.id)) { _, queued in
                    swipeNoteArrived(queued, for: card)
                }
                // The press is on its way: the phone's own refusal of an
                // earlier one is stale.
                .onChange(of: client.queueMark(for: card.id)) { _, mark in
                    if mark != nil { swipeRefusal[card.id] = nil }
                }
            } else if isOpen && !leaving {
                VStack(alignment: .leading, spacing: 4) {
                    tile
                    openedActions(for: card, primary: primary, holdable: false)
                    if card.column == "done" { swipeNote(for: card) }
                    lineConfirm(for: card)
                }
                .onAppear { swipeNoteArrived(client.queueNote(for: card.id), for: card) }
                .onChange(of: client.queueNote(for: card.id)) { _, queued in
                    swipeNoteArrived(queued, for: card)
                }
            } else if card.column == "done" {
                // A Done line's Review & merge answers on the line too: a
                // refusal in the Mac's words, under it.
                VStack(alignment: .leading, spacing: 4) {
                    tile
                    swipeNote(for: card)
                    lineConfirm(for: card)
                }
                .onAppear { swipeNoteArrived(client.queueNote(for: card.id), for: card) }
                .onChange(of: client.queueNote(for: card.id)) { _, queued in
                    swipeNoteArrived(queued, for: card)
                }
            } else {
                tile
            }
        }
    }

    // MARK: - Verbs on a line and under the opened card

    /// The words the line's verb wears in place of its icon: the queue's
    /// mark while the press is out. An armed verb keeps its face — the
    /// question and its `[Cancel] [Verb]` pair are drawn under the line
    /// (`lineConfirm`), never on the spot that armed it (UI audit B2).
    private func lineVerbWords(_ primary: PhoneCardSwipe.Primary,
                               for card: BoardCard) -> String? {
        let label = swipeLabel(primary, for: card)
        let plain: String
        switch primary {
        case .start: plain = PhoneCardSwipe.startLabel
        case .refine: plain = PhoneCardSwipe.refineLabel
        case .reviewMerge: plain = PhoneCardSwipe.reviewMergeShort
        case .fix: plain = PhoneCardSwipe.fixShort
        case .finish: plain = PhoneCardSwipe.finishShort
        }
        return label != plain ? label : nil
    }

    /// The line's verb, as an icon. One confirmation rule (UI audit B2):
    /// Refine and a planned Start fire at once; an unplanned Start, Review &
    /// merge, Fix and Clear arm, and the inline pair under the line confirms.
    private func lineVerbButton(_ primary: PhoneCardSwipe.Primary, for card: BoardCard,
                                words: String?) -> some View {
        DecryptButton(action: { pressArmed(primary, card) }) {
            Group {
                if let words {
                    Text(words)
                        .font(Theme.Text.micro.mono(.semibold))
                        .foregroundStyle(Theme.accent)
                } else {
                    Image(systemName: PhoneCardLine.verbIcon(primary))
                        .font(Theme.Text.meta.mono(.semibold))
                        .foregroundStyle(lineArmed(primary, card) ? Theme.attention : Theme.phosphor)
                }
            }
            .frame(maxWidth: .infinity, minHeight: PhoneCardLine.verbBoxHeight)
            .overlay(Rectangle().strokeBorder(words == nil && !lineArmed(primary, card)
                                              ? Theme.faint : Theme.accent,
                                              lineWidth: 1))
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(client.queuedAction(for: card.id) != nil)
        .accessibilityLabel(words ?? swipeLabel(primary, for: card))
    }

    /// The line verb's arm slot, and whether this card holds it.
    private func lineSlot(_ primary: PhoneCardSwipe.Primary) -> Arm.Slot {
        switch primary {
        case .start: return .start
        case .refine: return .refine
        case .reviewMerge: return .reviewMerge
        case .fix: return .mergeFix
        // Clear ends in a delete, so it holds Delete's own slot; Delete is
        // offered only in Prep and Backlog and Clear only in Done.
        case .finish: return .deleteCard
        }
    }

    private func lineArmed(_ primary: PhoneCardSwipe.Primary, _ card: BoardCard) -> Bool {
        let held: String?
        switch primary {
        case .start: held = arm.start
        case .refine: held = arm.refine
        case .reviewMerge: held = arm.reviewMerge
        case .fix: held = arm.mergeFix
        case .finish: held = card.column == "done" ? arm.deleteCard : nil
        }
        return held == card.id
    }

    /// Whether a line verb is irreversible and so confirms (UI audit B2):
    /// Start without a plan skips the plan gate, Fix ends on main, Clear
    /// closes the terminal and deletes the card. Refine opens an interview
    /// that asks before it does anything, a planned Start is the expected
    /// verb, and Review & merge reviews first and merges only on a SHIP
    /// verdict (the person's word, 13 Dec 2026): all three fire at once.
    private func lineConfirms(_ primary: PhoneCardSwipe.Primary, _ card: BoardCard) -> Bool {
        switch primary {
        case .refine, .reviewMerge: return false
        case .start: return card.planPath.isEmpty && !card.isScout
        case .fix, .finish: return true
        }
    }

    /// A line verb's press: a confirming verb arms (the pair under the line
    /// sends), any other sends at once.
    private func pressArmed(_ primary: PhoneCardSwipe.Primary, _ card: BoardCard) {
        if lineConfirms(primary, card) {
            arm.arm(lineSlot(primary), id: card.id)
        } else {
            arm.disarm()
            pressSwipe(primary, card)
        }
    }

    /// The question an armed line verb asks, and the confirming verb.
    private func lineAsk(_ primary: PhoneCardSwipe.Primary,
                         for card: BoardCard) -> (question: String, verb: String, danger: Bool)? {
        guard lineArmed(primary, card) else { return nil }
        switch primary {
        case .refine: return nil
        case .start: return ("Start without a plan?", "Start unplanned", false)
        case .reviewMerge:
            return (CardMerge.reviewMergeLabel(running: false, armed: true),
                    PhoneCardSwipe.reviewMergeLabel, false)
        case .fix: return (CardMerge.fixLabel(armed: true), PhoneCardSwipe.fixLabel, false)
        case .finish: return ("Close its terminal and clear the card?",
                              PhoneCardSwipe.finishLabel, true)
        }
    }

    /// The inline confirmation of an armed line verb (UI audit B2): the
    /// question, then Cancel and the verb side by side, the card screen's
    /// `armPair` — the confirming press is never where the arming one was.
    @ViewBuilder
    private func lineConfirm(for card: BoardCard) -> some View {
        // Whichever line verb this card has armed — the opened card offers
        // Start beside a Prep card's Refine, so not only the primary.
        let verbs: [PhoneCardSwipe.Primary] = [.start, .reviewMerge, .fix, .finish]
        if let primary = verbs.first(where: { lineArmed($0, card) }),
           let ask = lineAsk(primary, for: card) {
            VStack(alignment: .leading, spacing: 6) {
                Text(ask.question)
                    .font(Theme.Text.meta.prose(.medium))
                    .foregroundStyle(Theme.attention)
                    .fixedSize(horizontal: false, vertical: true)
                HStack(spacing: 12) {
                    DecryptButton(PhoneCardSwipe.cancelLabel) { arm.disarm() }
                        .buttonStyle(AlarmOutline(variant: .quiet, size: 11))
                        .frame(maxWidth: .infinity)
                    DecryptButton(ask.verb) {
                        arm.disarm()
                        pressSwipe(primary, card)
                    }
                    .buttonStyle(AlarmOutline(variant: ask.danger ? .danger : .primary, size: 11))
                    .frame(maxWidth: .infinity)
                    .disabled(client.queuedAction(for: card.id) != nil)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func pressArmedDelete(_ card: BoardCard) {
        if arm.deleteCard == card.id {
            arm.disarm()
            sendSwipeDelete(card)
        } else {
            arm.arm(.deleteCard, id: card.id)
        }
    }

    /// Under the opened card: every verb the Board can send for it, then
    /// the way on to the card's own screen, which holds the rest.
    @ViewBuilder
    private func openedActions(for card: BoardCard, primary: PhoneCardSwipe.Primary?,
                               holdable: Bool) -> some View {
        let actions = PhoneCardLine.actions(
            primary: primary,
            canStart: PhoneCardSwipe.canStart(card: card,
                                              dispatchEnabled: board.dispatchEnabled),
            deletes: PhoneCardSwipe.rows.contains(card.column),
            selects: holdable)
        let out = client.queuedAction(for: card.id) != nil
        VStack(alignment: .leading, spacing: 6) {
            // Which assistant runs it, the card screen's own tile row,
            // while that is still the person's to choose.
            if PhoneCardLine.retools(card), !board.tools.isEmpty {
                // Local beside Claude: the tile the card's (tool, model)
                // pair shows; the pending entry holds a tile, not a tool.
                let shown = ProviderChoice.shown(tool: card.tool, model: card.model)
                let waiting = pendingTool[card.id].map { $0 != shown } ?? false
                PhoneProviderSwitch(tools: ProviderChoice.offered(
                                        tools: board.tools, localModels: board.localModels,
                                        model: card.model),
                                    installed: board.installed,
                                    selected: waiting ? (pendingTool[card.id] ?? "") : shown,
                                    sending: waiting,
                                    pick: { setOpenedTool($0, for: card) })
                    .onChange(of: shown) { _, now in
                        if now == pendingTool[card.id] { pendingTool[card.id] = nil }
                    }
            }
            if actions.count > 1 {
                HStack(spacing: 6) {
                    ForEach(actions.filter { $0 != .more }, id: \.self) { action in
                        switch action {
                        case .refine:
                            DecryptButton(lineVerbWords(.refine, for: card)
                                          ?? PhoneCardSwipe.refineLabel) {
                                pressArmed(.refine, card)
                            }
                            .buttonStyle(AlarmOutline(size: 11))
                            .disabled(out)
                        case .start:
                            DecryptButton(lineVerbWords(.start, for: card)
                                          ?? PhoneCardSwipe.startLabel) {
                                pressArmed(.start, card)
                            }
                            .buttonStyle(AlarmOutline(size: 11))
                            .disabled(out)
                        case .delete:
                            if arm.deleteCard == card.id {
                                // The inline pair (UI audit B2).
                                DecryptButton(PhoneCardSwipe.cancelLabel) { arm.disarm() }
                                    .buttonStyle(AlarmOutline(variant: .quiet, size: 11))
                                DecryptButton(PhoneCardSwipe.deleteLabel) {
                                    pressArmedDelete(card)
                                }
                                .buttonStyle(AlarmOutline(variant: .danger, size: 11))
                                .disabled(out)
                                .accessibilityLabel(PhoneCardSwipe.deleteSpoken)
                            } else {
                                DecryptButton(PhoneCardSwipe.deleteLabel) {
                                    pressArmedDelete(card)
                                }
                                .buttonStyle(AlarmOutline(color: SwipeInk.close, size: 11))
                                .disabled(out)
                                .accessibilityLabel(PhoneCardSwipe.deleteSpoken)
                            }
                        case .reviewMerge:
                            DecryptButton(lineVerbWords(.reviewMerge, for: card)
                                          ?? PhoneCardSwipe.reviewMergeLabel) {
                                pressArmed(.reviewMerge, card)
                            }
                            .buttonStyle(AlarmOutline(size: 11))
                            .disabled(out)
                            .accessibilityLabel(PhoneCardSwipe.reviewMergeSpoken)
                        case .fix:
                            DecryptButton(lineVerbWords(.fix, for: card)
                                          ?? PhoneCardSwipe.fixLabel) {
                                pressArmed(.fix, card)
                            }
                            .buttonStyle(AlarmOutline(size: 11))
                            .disabled(out)
                            .accessibilityLabel(PhoneCardSwipe.fixSpoken)
                        case .finish:
                            DecryptButton(lineVerbWords(.finish, for: card)
                                          ?? PhoneCardSwipe.finishLabel) {
                                pressArmed(.finish, card)
                            }
                            .buttonStyle(AlarmOutline(color: SwipeInk.close, size: 11))
                            .disabled(out)
                            .accessibilityLabel(PhoneCardSwipe.finishSpoken)
                        case .select:
                            DecryptButton(PhoneCardLine.selectLabel) { hold(card) }
                                .buttonStyle(AlarmOutline(color: Theme.dim, size: 11))
                        case .more:
                            EmptyView()
                        }
                    }
                }
            }
            moveVerbs(for: card)
            DecryptButton(PhoneCardLine.moreLabel) {
                swipeRefusal[card.id] = nil
                sheets.show(.card(card))
            }
            .buttonStyle(AlarmOutline(color: Theme.phosphor, size: 11))
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.bottom, 6)
    }

    /// Move up and Move down on an opened line, within its column and among
    /// the cards the person sees (`PhoneCardReorder`). Sent at once through
    /// `post`, never banked: a move replayed later would land against an
    /// order that has changed. Unarmed, because the undo is the other
    /// button. Drawn only where the Mac says `parity_verbs_writable`.
    @ViewBuilder
    private func moveVerbs(for card: BoardCard) -> some View {
        let column = visibleCards.projectCards(in: card.column)
            .map { (id: $0.id, priority: $0.priority) }
        let up = PhoneCardReorder.slot(moving: card.id, up: true,
                                       column: card.column, in: column)
        let down = PhoneCardReorder.slot(moving: card.id, up: false,
                                         column: card.column, in: column)
        if board.parityVerbsWritable, up != nil || down != nil {
            HStack(spacing: 6) {
                if let up {
                    DecryptButton(PhoneCardReorder.upLabel) { moveCard(card, to: up) }
                        .buttonStyle(AlarmOutline(color: Theme.dim, size: 11))
                }
                if let down {
                    DecryptButton(PhoneCardReorder.downLabel) { moveCard(card, to: down) }
                        .buttonStyle(AlarmOutline(color: Theme.dim, size: 11))
                }
            }
        }
    }

    private func moveCard(_ card: BoardCard, to slot: PhoneCardReorder.Slot) {
        swipeRefusal[card.id] = nil
        Task { @MainActor in
            let result = await client.post(
                action: PhoneActions.boardReorder,
                fields: PhoneCardReorder.fields(cardId: card.id, slot: slot),
                scope: card.id)
            if !result.ok { swipeRefusal[card.id] = result.detail }
        }
    }

    /// The card screen's `setTool`: one field, sent at once, the tile
    /// moved on the tap and let go on a refusal.
    /// A tap on the opened row's tiles. `ProviderChoice.write` turns the
    /// tile into the card's (tool, model) pair: Local is Claude on a local
    /// model, so a pick may write the model, the tool, or both at once.
    private func setOpenedTool(_ picked: String, for card: BoardCard) {
        guard let write = ProviderChoice.write(picked: picked, tool: card.tool,
                                               model: card.model,
                                               localModels: board.localModels)
        else { return }
        arm.disarm()
        swipeRefusal[card.id] = nil
        pendingTool[card.id] = picked
        var fields = ["card_id": card.id]
        if write.tool != card.tool { fields["tool"] = write.tool }
        if write.tool == card.tool || !write.model.isEmpty { fields["model"] = write.model }
        Task { @MainActor in
            let result = await client.enqueue(action: PhoneActions.boardUpdate,
                                              fields: fields,
                                              scope: card.id)
            if !result.ok {
                pendingTool[card.id] = nil
                swipeRefusal[card.id] = result.detail
            }
        }
    }

    // MARK: - Swipe on Prep and Backlog cards

    /// The verb the first swipe button wears: the card screen's own two
    /// reaches (`PhoneCardDetailView.canRefine` / `canStart`) through the
    /// one rule, `PhoneCardSwipe.primary`.
    private func swipePrimary(for card: BoardCard) -> PhoneCardSwipe.Primary? {
        PhoneCardSwipe.primary(
            column: card.column,
            canRefine: PhoneRowSelection.tickable("prep", card: card,
                                                  dispatchEnabled: board.dispatchEnabled),
            canStart: PhoneCardSwipe.canStart(card: card,
                                              dispatchEnabled: board.dispatchEnabled),
            reviewMerge: showsReviewMerge(card),
            fix: showsFix(card),
            finish: PhoneCardSwipe.finishOffered(column: card.column,
                                                 mergeState: card.mergeState))
    }

    /// Fix on a Done card's line: the merge stopped on a conflict or failed
    /// checks, the Mac takes the verb, and no Fix helper is already at work.
    private func showsFix(_ card: BoardCard) -> Bool {
        board.mergeWritable && card.column == "done"
            && CardMerge.fixOffered(mergeState: card.mergeState,
                                    daemonOffers: card.mergeOffered,
                                    fixRunning: card.mergeFixRunning)
    }

    /// Review & merge on a Done card's line and opened card: the Mac takes
    /// the verb (`merge_writable`) and says this card offers it. A manual
    /// check still open does not hide it.
    private func showsReviewMerge(_ card: BoardCard) -> Bool {
        board.mergeWritable
            && CardMerge.reviewMergeOffered(
                column: card.column, branch: card.worktreeBranch,
                running: card.reviewMergeRunning || card.reviewRunning,
                daemonOffers: card.reviewMergeOffered)
    }

    private func swipeLabel(_ primary: PhoneCardSwipe.Primary, for card: BoardCard) -> String {
        switch primary {
        case .start:
            if client.queuedAction(for: card.id) == PhoneActions.boardDispatch,
               let mark = client.queueMark(for: card.id) {
                return mark
            }
            return PhoneCardSwipe.startLabel
        case .refine:
            if client.queuedAction(for: card.id) == PhoneActions.boardRefine,
               let mark = client.queueMark(for: card.id) {
                return mark
            }
            return PhoneCardSwipe.refineLabel
        case .reviewMerge:
            if client.queuedAction(for: card.id) == PhoneActions.boardReviewMerge,
               let mark = client.queueMark(for: card.id) {
                return mark
            }
            return PhoneCardSwipe.reviewMergeShort
        case .fix:
            if client.queuedAction(for: card.id) == PhoneActions.boardMergeFix,
               let mark = client.queueMark(for: card.id) {
                return mark
            }
            return PhoneCardSwipe.fixShort
        case .finish:
            if client.queuedAction(for: card.id) == PhoneActions.boardDelete,
               let mark = client.queueMark(for: card.id) {
                return mark
            }
            return PhoneCardSwipe.finishShort
        }
    }

    private func pressSwipe(_ primary: PhoneCardSwipe.Primary, _ card: BoardCard) {
        switch primary {
        case .start: pressSwipeStart(card)
        case .refine: pressSwipeRefine(card)
        case .reviewMerge: pressSwipeReviewMerge(card)
        case .fix: pressSwipeFix(card)
        case .finish: pressSwipeFinish(card)
        }
    }

    /// The buttons under a slid-aside card: the one next action and Delete.
    /// One confirmation rule (UI audit B2), the line's own: Refine and a
    /// planned Start send on the first press; an unplanned Start, Review &
    /// merge, Fix and Clear arm through `pressArmed` and the pair under the
    /// line confirms; Delete arms and its pair replaces these two buttons.
    /// Only Prep and Backlog swipe, so the first button is Start or Refine.
    @ViewBuilder
    private func swipeButtons(for card: BoardCard,
                              primary: PhoneCardSwipe.Primary?) -> some View {
        HStack(spacing: 6) {
            if arm.deleteCard == card.id {
                // Delete always confirms (UI audit B2): the armed row is
                // the inline pair, Cancel then Delete, never the trash
                // pressed twice.
                DecryptButton(PhoneCardSwipe.cancelLabel) { arm.disarm() }
                    .buttonStyle(AlarmOutline(variant: .quiet, size: 11))
                    .frame(maxWidth: .infinity)
                DecryptButton(PhoneCardSwipe.deleteLabel) {
                    arm.disarm()
                    sendSwipeDelete(card)
                }
                .buttonStyle(AlarmOutline(variant: .danger, size: 11))
                .frame(maxWidth: .infinity)
                .disabled(client.queuedAction(for: card.id) == PhoneActions.boardDelete)
                .accessibilityLabel(PhoneCardSwipe.deleteSpoken)
            } else {
            if let primary {
                DecryptButton(swipeLabel(primary, for: card)) {
                    pressArmed(primary, card)
                }
                .buttonStyle(AlarmOutline(size: 11))
                .frame(maxWidth: .infinity)
            }
            DecryptButton(action: { arm.arm(.deleteCard, id: card.id) }) {
                Image(systemName: PhoneCardSwipe.deleteIcon)
                    .font(Theme.Text.title.mono(.medium))
                    .foregroundStyle(.white)
                    .frame(minWidth: 44, minHeight: 44)
                    .background(SwipeInk.close)
                    .clipShape(RoundedRectangle(cornerRadius: 6))
            }
            .buttonStyle(.plain)
            .disabled(client.queuedAction(for: card.id) == PhoneActions.boardDelete)
            .accessibilityLabel(PhoneCardSwipe.deleteSpoken)
            }
        }
    }

    /// The Mac's own words about a swiped press, or the phone's own refusal,
    /// under the card in orange.
    @ViewBuilder
    private func swipeNote(for card: BoardCard) -> some View {
        let words = client.queueNote(for: card.id)?.text ?? swipeRefusal[card.id] ?? ""
        if arm.deleteCard == card.id && card.column != "done" {
            Text(PhoneCardSwipe.deleteQuestion)
                .font(Theme.Text.meta.prose(.medium))
                .foregroundStyle(Theme.attention)
                .frame(maxWidth: .infinity, alignment: .leading)
        } else if client.queuedAction(for: card.id) == PhoneActions.boardDelete,
           let mark = client.queueMark(for: card.id) {
            Text("Deleting this card · \(mark)")
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.dim)
                .frame(maxWidth: .infinity, alignment: .leading)
        } else if !words.isEmpty {
            Text(words)
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.attention)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    /// Start's send: `board_dispatch` through `enqueue` under the card's
    /// scope. A card with no plan (and not a scout) skips the plan gate —
    /// it reaches here only from the confirming half of the inline pair
    /// (`pressArmed` arms it), so the person has already answered.
    private func pressSwipeStart(_ card: BoardCard) {
        var fields = ["card_id": card.id]
        if card.planPath.isEmpty && !card.isScout { fields["skip_plan_gate"] = "true" }
        swipeRefusal[card.id] = nil
        let sent = fields
        Task {
            let result = await client.enqueue(action: PhoneActions.boardDispatch,
                                              fields: sent, scope: card.id)
            if !result.ok { swipeRefusal[card.id] = result.detail }
        }
    }

    private func pressSwipeRefine(_ card: BoardCard) {
        swipeRefusal[card.id] = nil
        Task {
            let result = await client.enqueue(action: PhoneActions.boardRefine,
                                              fields: ["card_id": card.id], scope: card.id)
            if !result.ok { swipeRefusal[card.id] = result.detail }
        }
    }

    /// Review & merge from the line or the opened card: already armed by
    /// `pressArmed`, so this is the send. The Mac re-checks the folder, the
    /// hand-check and the branch at the press and answers in its own words.
    private func pressSwipeReviewMerge(_ card: BoardCard) {
        swipeRefusal[card.id] = nil
        Task {
            let result = await client.enqueue(action: PhoneActions.boardReviewMerge,
                                              fields: ["card_id": card.id], scope: card.id)
            if !result.ok { swipeRefusal[card.id] = result.detail }
        }
    }

    /// Fix from a line: the card's assistant opens in the card's folder to
    /// bring the main line in and settle the conflict.
    private func pressSwipeFix(_ card: BoardCard) {
        swipeRefusal[card.id] = nil
        Task {
            let result = await client.enqueue(action: PhoneActions.boardMergeFix,
                                              fields: ["card_id": card.id], scope: card.id)
            if !result.ok { swipeRefusal[card.id] = result.detail }
        }
    }

    /// Clear on a merged Done card, already armed by `pressArmed`: the
    /// card's terminal first, while its run is still live — the fleet's own
    /// Close terminal with `by_person`, sent at once and awaited, so a refused
    /// close (an open permission prompt) stops here in the Mac's words and
    /// deletes nothing — then the card itself, through Delete's own send.
    private func pressSwipeFinish(_ card: BoardCard) {
        swipeRefusal[card.id] = nil
        let live = card.linkState == "live" && !card.sessionId.isEmpty
        guard live else {
            sendSwipeDelete(card)
            return
        }
        Task { @MainActor in
            let closed = await client.post(
                action: PhoneActions.closeTerminal,
                fields: ["session_id": card.sessionId, "by_person": "1"],
                scope: card.id)
            guard closed.ok else {
                swipeRefusal[card.id] = closed.detail
                return
            }
            sendSwipeDelete(card)
        }
    }

    /// Delete in one press: no `Arm` and no dialog, and there is no screen
    /// to leave — the tile dims through `client.cardLeaving`.
    private func sendSwipeDelete(_ card: BoardCard) {
        revealed = nil
        swipeRefusal[card.id] = nil
        Task {
            let result = await client.enqueue(action: PhoneActions.boardDelete,
                                              fields: ["card_id": card.id], scope: card.id)
            if !result.ok { swipeRefusal[card.id] = result.detail }
        }
    }

    /// The Mac's note about a swiped press, drawn and therefore read, once
    /// per receipt. A plan-gate refusal is read too: it is drawn here, and
    /// the card screen's `noteArrived` arms its confirmation off the note
    /// whether or not it was read, so leaving it unread only left the
    /// receipt stuck on the QUEUE list.
    private func swipeNoteArrived(_ queued: QueueNote?, for card: BoardCard) {
        guard let queued, queued.id != swipeNoteSeen else { return }
        swipeNoteSeen = queued.id
        swipeRefusal[card.id] = nil
        client.readQueueNote(for: card.id)
    }

    // MARK: - Select mode (batch Refine on Prep, batch Start on Backlog)

    /// The batch press's queue mark — `QUEUED`, `SENDING…`, `SENT` — or nil.
    private var batchMark: String? {
        client.queueMark(for: PhoneRowSelection.scope)
    }

    /// The row whose ticks `selection` holds — read everywhere a literal
    /// row would be, so a Backlog tick is never judged by the Prep rule.
    private var selectingColumn: String { selectingRow ?? "prep" }

    /// Whether the selecting row's press is out: the Prep row's queue mark,
    /// or the Backlog row's synchronous send.
    private var pressOut: Bool {
        selectingRow == "backlog" ? batchSending : batchMark != nil
    }

    /// The ticked cards, in tick order, off the live board.
    private var selectedCards: [BoardCard] {
        let row = board.cards(in: selectingColumn)
        return selection.compactMap { id in row.first { $0.id == id } }
    }

    /// The ticked ids in board order: what the press sends and what the
    /// arm is keyed on, computed the same way on both presses.
    private var batchIds: [String] {
        PhoneRowSelection.orderedIds(selected: selection,
                                     in: board.cards(in: selectingColumn))
    }

    private func tick(for card: BoardCard) -> PhoneRowSelection.Tick {
        if selection.contains(card.id) { return .ticked }
        return PhoneRowSelection.admits(selectingColumn, card: card, given: selectedCards,
                                        dispatchEnabled: board.dispatchEnabled)
            ? .open : .barred
    }

    private func tickableCard(_ card: BoardCard) -> some View {
        let tick = tick(for: card)
        let leaving = client.cardLeaving(card.id)
        return DecryptButton(action: {
            // The release that follows the hold is not a tick.
            if !PhoneCardHold.consumesTap(held: heldCard, tapped: card.id,
                                          heldAt: heldAt, now: Date()) {
                toggle(card)
            }
            heldCard = nil
            heldAt = nil
        }) {
            PhoneBoardCard(card: card,
                           notice: client.boardNotices[card.id] ?? "",
                           leaving: leaving,
                           live: liveStageNames(card),
                           bucket: sessionBucket(card),
                           tick: tick,
                           face: .line)
                .equatable()
        }
        .buttonStyle(.plain)
        // A barred card does not tick; nor does anything while the press
        // is out, so the set that went is the set on screen.
        .disabled(tick == .barred || leaving || pressOut)
        .accessibilityLabel((selectingRow == "backlog" ? "Select for batch start: "
                                                       : "Select for batch refine: ")
                            + (card.title.isEmpty ? "untitled" : card.title))
        .accessibilityValue(PhoneBoardCard.tickWord(tick))
    }

    private func toggle(_ card: BoardCard) {
        if let index = selection.firstIndex(of: card.id) {
            selection.remove(at: index)
        } else if tick(for: card) == .open {
            selection.append(card.id)
        }
    }

    /// The hold: the SELECT word's steps with the held card already ticked.
    /// A card the SELECT word's own gate would not open a row for ignores it.
    private func hold(_ card: BoardCard, fromTouch: Bool = false) {
        // A card whose delete is in flight is inert, as its tap is.
        guard !client.cardLeaving(card.id), PhoneCardHold.entersSelect(
            column: card.column, card: card, cards: visibleCards.visible(in: card.column),
            supported: card.column == "prep" ? board.refineBatchSupported
                                             : board.startBatchSupported,
            pressOut: card.column == "prep" ? batchMark != nil : batchSending,
            selecting: selectingRow, dispatchEnabled: board.dispatchEnabled)
        else { return }
        arm.disarm()
        selection = [card.id]
        batchRefusal = ""
        if card.column == "backlog" { startReport = "" }
        selectingRow = card.column
        // Only a finger has a release to swallow; the VoiceOver action has none.
        if fromTouch {
            heldCard = card.id
            heldAt = Date()
        }
    }

    /// Under the Prep heading: SELECT where the Mac takes the batch verb
    /// and at least two of the drawn cards could be refined — **absent**,
    /// never inert — or, in select mode, CANCEL alone (the verb and the note
    /// are in `selectionBar`). SELECT is absent too while a batch press is
    /// out: a select mode entered then would be a greyed QUEUED button over
    /// no ticks.
    @ViewBuilder
    private func prepBatchControl(_ all: BoardVisibleCards<BoardCard>) -> some View {
        if selectingRow != "prep" {
            // Select… is the heading's `⋯` (UI audit B6, `offersSelect`).
            EmptyView()
        } else {
            // The verb, the assistant row and the refusal live in the bar
            // above the tab bar (`selectionBar`); CANCEL stays here too, a
            // way out where the bar is behind a presented sheet. Enabled
            // while the press is out: CANCEL leaves select mode and never
            // cancels the queued press, which stays on the QUEUE list with
            // its mark and RETRY — a press queued offline must not lock the
            // row until reconnect.
            DecryptButton("Cancel") { leaveSelectMode() }
                .font(Theme.Text.meta.mono())
                .foregroundStyle(Theme.faint)
                .frame(minWidth: 44, minHeight: 44, alignment: .leading)
                .contentShape(Rectangle())
                .buttonStyle(.plain)
                .accessibilityLabel("Leave select mode")
        }
    }

    private var batchButton: some View {
        let count = selection.count
        let words = batchMark ?? PhoneRowSelection.verb("prep", count: count)
        return DecryptButton(words) { pressBatch() }
            .font(Theme.Text.meta.mono(.semibold))
            .foregroundStyle(Theme.phosphorBright)
            .frame(minWidth: 44, minHeight: 44)
            .contentShape(Rectangle())
            .buttonStyle(.plain)
            .disabled(count < PhoneRowSelection.minimum || batchMark != nil)
            .accessibilityLabel(words)
    }

    /// Armed on the first press, sent on the second. The arm's id is the
    /// joined list in board order, so a tick changed in between fails the
    /// confirm and re-arms rather than firing on a set nobody read.
    private func pressBatch() {
        let ids = batchIds
        let key = ids.joined(separator: ",")
        if arm.confirm(.refineBatch, id: key) {
            Task { await sendBatch(ids) }
        } else {
            batchRefusal = ""
            arm.arm(.refineBatch, id: key)
        }
    }

    /// Written into the queue under one scope and returned at once; the
    /// board shows every ticked card being planned when it lands. A refused
    /// enqueue (the duplicate, a declined Face ID) never entered the queue,
    /// so its words go under the button and the ticks stay.
    private func sendBatch(_ ids: [String]) async {
        arm.disarm()
        batchRefusal = ""
        let result = await client.enqueue(action: PhoneActions.boardRefineBatch,
                                          fields: ["card_ids": ids.joined(separator: ",")],
                                          scope: PhoneRowSelection.scope)
        if !result.ok { batchRefusal = result.detail }
    }

    /// The Mac's refusal of the batch press, drawn and therefore read, once
    /// per receipt. Only while the row is selecting: a note nobody can see
    /// is not read, and stays STUCK on the QUEUE list with its RETRY.
    private func batchNoteArrived(_ queued: QueueNote?) {
        guard selectingRow == "prep", let queued, queued.id != batchNoteSeen else {
            return
        }
        batchNoteSeen = queued.id
        batchRefusal = queued.text
        client.readQueueNote(for: PhoneRowSelection.scope)
    }

    /// Drop ticks the new board no longer allows — never while a press is
    /// out, whose members stop being tickable the moment the frame shows
    /// them refining. Judged against the whole row, not what is drawn: a
    /// search or a project filter hides a ticked card, it does not untick it.
    private func pruneSelection() {
        if selectingRow == "backlog" {
            guard !batchSending else { return }
            let pruned = PhoneRowSelection.prune("backlog", selected: selection,
                                                 in: board.cards(in: "backlog"),
                                                 dispatchEnabled: board.dispatchEnabled)
            if pruned != selection { selection = pruned }
            return
        }
        guard selectingRow == "prep", batchMark == nil else { return }
        let pruned = PhoneRowSelection.prune("prep", selected: selection,
                                             in: board.cards(in: "prep"),
                                             dispatchEnabled: board.dispatchEnabled)
        if pruned != selection { selection = pruned }
    }

    /// A changed set of ticks, search or project is a different press: the
    /// arm was keyed on the old one, so it goes rather than firing on a set
    /// nobody read.
    private func disarmBatch() {
        if arm.refineBatch != nil || arm.startBatch != nil { arm.disarm() }
    }

    private func leaveSelectMode() {
        disarmBatch()
        selectingRow = nil
        selection = []
        batchRefusal = ""
        pendingBatchTool = nil
        heldCard = nil
        heldAt = nil
    }

    // MARK: - The selection bar

    /// Drawn above the tab bar while a row selects, and nowhere else: the
    /// count, the row's one verb, CANCEL, the assistant row and the Mac's
    /// refusal. A fixed strip, so it stays in reach while the list scrolls.
    @ViewBuilder
    private var selectionBar: some View {
        if selectingRow != nil {
            VStack(alignment: .leading, spacing: 6) {
                Text(PhoneCardHold.countLine(count: selection.count))
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.dim)
                if batchArmed {
                    batchConfirm
                } else {
                HStack(spacing: 12) {
                    if selectingRow == "backlog" {
                        startBatchButton
                    } else {
                        batchButton
                    }
                    // Prep's CANCEL is never disabled (a press queued offline
                    // must not lock the row); Backlog's is while it sends.
                    DecryptButton("Cancel") { leaveSelectMode() }
                        .font(Theme.Text.meta.mono())
                        .foregroundStyle(Theme.faint)
                        .frame(minWidth: 44, minHeight: 44)
                        .contentShape(Rectangle())
                        .buttonStyle(.plain)
                        .disabled(selectingRow == "backlog" && batchSending)
                        .accessibilityLabel("Leave select mode")
                }
                }
                batchAssistantRow
                if !batchRefusal.isEmpty {
                    Text(batchRefusal)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(Theme.attention)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .background(Theme.bar)
            .overlay(alignment: .top) {
                Rectangle().fill(Theme.faint).frame(height: 1)
            }
            .accessibilityElement(children: .contain)
            .accessibilityLabel(PhoneCardHold.barLabel(column: selectingRow,
                                                       count: selection.count))
        }
    }

    /// Whether the selecting row's batch verb is armed: the bar then draws
    /// the inline pair in the verb's place (UI audit B2).
    private var batchArmed: Bool {
        selectingRow == "backlog" ? arm.startBatch != nil : arm.refineBatch != nil
    }

    /// The armed batch verb's inline confirmation: the question (the count
    /// in it), then Cancel and the verb side by side — the confirming press
    /// is never where the arming one was. The verb re-runs the press, which
    /// confirms on the same joined ids or re-arms on a changed set.
    private var batchConfirm: some View {
        let column = selectingRow ?? "prep"
        let count = selection.count
        return VStack(alignment: .leading, spacing: 6) {
            Text(PhoneRowSelection.armedVerb(column, count: count))
                .font(Theme.Text.meta.prose(.medium))
                .foregroundStyle(Theme.attention)
            HStack(spacing: 12) {
                DecryptButton("Cancel") { arm.disarm() }
                    .buttonStyle(AlarmOutline(variant: .quiet, size: 11))
                    .frame(maxWidth: .infinity)
                DecryptButton(PhoneRowSelection.verb(column, count: count)) {
                    if column == "backlog" { pressStartBatch() } else { pressBatch() }
                }
                .buttonStyle(AlarmOutline(variant: .primary, size: 11))
                .frame(maxWidth: .infinity)
                .disabled(count < PhoneRowSelection.minimum || batchSending || batchMark != nil)
            }
        }
    }

    /// In select mode, once a card is ticked: one assistant for every ticked
    /// card, the card screen's own tile row. A batch runs in one session, so
    /// the Mac refuses a set naming different assistants; one tap here
    /// writes the pick to each ticked card that names another one — the
    /// card screen's `boardUpdate` with `tool` alone, one per card.
    @ViewBuilder
    private var batchAssistantRow: some View {
        let cards = selectedCards
        if !cards.isEmpty && !board.tools.isEmpty {
            let shared = PhoneRowSelection.sharedTool(cards)
            let waiting = pendingBatchTool != nil && shared != pendingBatchTool
            VStack(alignment: .leading, spacing: 6) {
                Text(shared.isEmpty && !waiting
                     ? "assistant for all — the ticked cards differ"
                     : (waiting ? "assistant for all — sending…" : "assistant for all"))
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(shared.isEmpty && !waiting ? Theme.attention : Theme.faint)
                    .accessibilityHidden(true)
                PhoneProviderSwitch(tools: board.tools,
                                    installed: board.installed,
                                    selected: waiting ? (pendingBatchTool ?? "") : shared,
                                    sending: waiting,
                                    pick: setBatchTool)
                    .disabled(pressOut)
            }
            .onChange(of: shared) { _, now in
                if now == pendingBatchTool { pendingBatchTool = nil }
            }
        }
    }

    /// Writes `tool` to every ticked card naming another assistant. Each is
    /// queued under its own card's scope, exactly as the card screen's pick,
    /// so its receipt settles when that card names the tool. The first
    /// refusal is drawn under the button and lets the tiles go.
    private func setBatchTool(_ tool: String) {
        let ids = PhoneRowSelection.retoolIds(selectedCards, to: tool)
        guard !ids.isEmpty else { return }
        arm.disarm()
        batchRefusal = ""
        pendingBatchTool = tool
        Task { @MainActor in
            for id in ids {
                let result = await client.enqueue(action: PhoneActions.boardUpdate,
                                                  fields: ["card_id": id, "tool": tool],
                                                  scope: id)
                if !result.ok {
                    pendingBatchTool = nil
                    batchRefusal = result.detail
                    return
                }
            }
        }
    }

    // MARK: - Batch Start on Backlog

    /// Under the Backlog heading: the Mac's report of the last batch Start;
    /// SELECT where the Mac takes the batch verb, no row is selecting and at
    /// least two of the drawn cards could be started — **absent**, never
    /// inert — or, in select mode, CANCEL alone (the verb and the refusal
    /// are in `selectionBar`).
    @ViewBuilder
    private func backlogBatchControl(_ all: BoardVisibleCards<BoardCard>) -> some View {
        if selectingRow != "backlog" {
            if !startReport.isEmpty {
                Text(startReport)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(startReport)
            }
            // Select… is the heading's `⋯` (UI audit B6, `offersSelect`).
        } else {
            // The verb, the assistant row and the refusal live in the bar
            // (`selectionBar`); CANCEL stays here too. Disabled while the
            // press is out: a synchronous press has no queue row to fall
            // back on, and it returns within the client's own timeout.
            DecryptButton("Cancel") { leaveSelectMode() }
                .font(Theme.Text.meta.mono())
                .foregroundStyle(Theme.faint)
                .frame(minWidth: 44, minHeight: 44, alignment: .leading)
                .contentShape(Rectangle())
                .buttonStyle(.plain)
                .disabled(batchSending)
                .accessibilityLabel("Leave select mode")
        }
    }

    private var startBatchButton: some View {
        let count = selection.count
        let words = batchSending ? "Starting…"
            : PhoneRowSelection.verb("backlog", count: count)
        return DecryptButton(words) { pressStartBatch() }
            .font(Theme.Text.meta.mono(.semibold))
            .foregroundStyle(Theme.phosphorBright)
            .frame(minWidth: 44, minHeight: 44)
            .contentShape(Rectangle())
            .buttonStyle(.plain)
            .disabled(count < PhoneRowSelection.minimum || batchSending)
            .accessibilityLabel(words)
    }

    /// Armed on the first press, sent on the second, keyed on the joined
    /// list in board order — `pressBatch()`'s rule on its own slot.
    private func pressStartBatch() {
        let ids = batchIds
        let key = ids.joined(separator: ",")
        if arm.confirm(.startBatch, id: key) {
            Task { @MainActor in await sendStartBatch(ids) }
        } else {
            batchRefusal = ""
            arm.arm(.startBatch, id: key)
        }
    }

    /// Sent synchronously and never banked: a batch Start opens a terminal,
    /// so it happens at the person's press or not at all — an unreachable
    /// Mac is a refusal in words and nothing fires later on its own. The
    /// reply's `detail` is the Mac's report and is drawn whether or not the
    /// press succeeded, START PROJECT's rule: under the heading on success,
    /// under the button with the ticks kept on a refusal. `post` refetches
    /// the board itself, which is where the batch lines come from.
    private func sendStartBatch(_ ids: [String]) async {
        arm.disarm()
        batchRefusal = ""
        batchSending = true
        let result = await client.post(action: PhoneActions.boardStartBatch,
                                       fields: ["card_ids": ids.joined(separator: ",")],
                                       scope: PhoneRowSelection.startScope)
        batchSending = false
        if result.ok {
            startReport = result.detail
            selection = []
            selectingRow = nil
        } else {
            batchRefusal = result.detail
        }
    }

    /// The stages running under this card's session right now — the panel's
    /// `liveStageNames`, resolved through the fleet's own `row(session:)` so
    /// the two surfaces cannot disagree about which row a card is bound to.
    /// Empty for a card whose session the fleet has forgotten, which is
    /// correct: nothing is active, and every stage it reached stays done.
    private func liveStageNames(_ card: BoardCard) -> Set<String> {
        let sid = !card.sessionId.isEmpty
            ? card.sessionId
            : (card.isRefining ? card.refineSessionId : "")
        guard let (agent, _) = client.fleetRow(session: sid) else {
            return []
        }
        return Set(agent.subagentRows.map(\.label).filter { !$0.isEmpty })
    }

    /// One press for every Done card offered Review & merge — armed, then
    /// confirmed, because each ends in a merge onto main. Drawn only while a
    /// card is offered (or a press is in flight), and only against a Mac that
    /// accepts the merge verbs. While a press is in flight the button stays,
    /// dimmed and inert, and a line under it counts the batch.
    @ViewBuilder
    private var reviewMergeAllChrome: some View {
        let ids = ReviewMergeAll.ids(board.cards)
        let inFlight = !reviewMergeAllBatch.isEmpty
        let progress = ReviewMergeAll.progress(
            batch: reviewMergeAllBatch, cards: board.cards,
            seenBusy: reviewMergeAllSeenBusy, refused: reviewMergeAllRefusedIds)
        if board.available && board.mergeWritable
            && ((!ids.isEmpty && arm.reviewMergeAll == ids.joined(separator: ","))
                || inFlight || !reviewMergeAllRefusals.isEmpty) {
            VStack(alignment: .leading, spacing: 8) {
                if inFlight {
                    Text(ReviewMergeAll.label(count: progress.total, armed: false))
                        .font(Theme.Text.meta.mono(.semibold))
                        .foregroundStyle(Theme.faint)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .frame(minHeight: 44)
                        .opacity(0.5)
                        .accessibilityHidden(true)
                    Text(ReviewMergeAll.progressLine(done: progress.done,
                                                     total: progress.total))
                        .font(Theme.Text.micro.mono(.medium))
                        .foregroundStyle(Theme.faint)
                        .accessibilityLabel("Review and merge all, in progress. "
                            + ReviewMergeAll.progressLine(done: progress.done,
                                                          total: progress.total))
                } else if !ids.isEmpty && arm.reviewMergeAll == ids.joined(separator: ",") {
                    // Armed from the heading's `⋯`: the inline pair (B2).
                    Text(ReviewMergeAll.label(count: ids.count, armed: true))
                        .font(Theme.Text.body.prose(.medium))
                        .foregroundStyle(Theme.attention)
                    HStack(spacing: 12) {
                        DecryptButton("Cancel") { arm.disarm() }
                            .buttonStyle(AlarmOutline(variant: .quiet))
                            .frame(maxWidth: .infinity)
                        DecryptButton("Review & merge \(ids.count)") {
                            pressReviewMergeAll(ids)
                        }
                        .buttonStyle(AlarmOutline(variant: .primary))
                        .frame(maxWidth: .infinity)
                    }
                }
                ForEach(reviewMergeAllRefusals, id: \.self) { line in
                    Text(line)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(Theme.attention)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func pressReviewMergeAll(_ ids: [String]) {
        let key = ids.joined(separator: ",")
        guard arm.confirm(.reviewMergeAll, id: key) else {
            reviewMergeAllRefusals = []
            arm.arm(.reviewMergeAll, id: key)
            return
        }
        reviewMergeAllSending = true
        reviewMergeAllRefusals = []
        reviewMergeAllBatch = ids
        reviewMergeAllSeenBusy = []
        reviewMergeAllRefusedIds = []
        let titles = Dictionary(board.cards.map { ($0.id, $0.title) },
                                uniquingKeysWith: { a, _ in a })
        Task { @MainActor in
            var refused: [String] = []
            for id in ids {
                let result = await client.post(
                    action: PhoneActions.boardReviewMerge,
                    fields: ["card_id": id])
                if !result.ok {
                    let why = (result.detail == PhoneActions.olderMac
                               || result.detail == "not found")
                        ? PhoneActions.olderMac : result.detail
                    refused.append("\(titles[id] ?? id): \(why)")
                    reviewMergeAllRefusedIds.insert(id)
                }
            }
            reviewMergeAllRefusals = refused
            reviewMergeAllSending = false
            endReviewMergeAllIfFinished()
            // The refusals are news about this press, not a standing state:
            // they clear on their own unless a newer press replaced them.
            guard !refused.isEmpty else { return }
            try? await Task.sleep(
                nanoseconds: ReviewMergeAll.refusalsHoldSeconds * 1_000_000_000)
            if reviewMergeAllRefusals == refused {
                reviewMergeAllRefusals = []
            }
        }
    }

    /// Records the batch's cards seen at work on each snapshot, and ends the
    /// batch once every card in it is finished.
    private func noteReviewMergeAllSnapshot() {
        guard !reviewMergeAllBatch.isEmpty else { return }
        let busy = board.cards.filter(ReviewMergeAll.busy).map(\.id)
        reviewMergeAllSeenBusy.formUnion(busy.filter(reviewMergeAllBatch.contains))
        endReviewMergeAllIfFinished()
    }

    private func endReviewMergeAllIfFinished() {
        guard !reviewMergeAllBatch.isEmpty, !reviewMergeAllSending else { return }
        let p = ReviewMergeAll.progress(
            batch: reviewMergeAllBatch, cards: board.cards,
            seenBusy: reviewMergeAllSeenBusy, refused: reviewMergeAllRefusedIds)
        if p.done >= p.total {
            reviewMergeAllBatch = []
            reviewMergeAllSeenBusy = []
            reviewMergeAllRefusedIds = []
        }
    }

    /// The daemon's bucket for this card's session (`running`, `waiting`,
    /// ...), through the fleet's own `row(session:)`. Empty for a Done card
    /// and for a row the fleet no longer lists: the Mac's `isLive` gate.
    private func sessionBucket(_ card: BoardCard) -> String {
        if card.column == "done" || card.sessionId.isEmpty { return "" }
        guard let (_, bucket) = client.fleetRow(session: card.sessionId) else {
            return ""
        }
        return bucket
    }

    /// Store-wide Done sweep. Drawn only on the Done page, and absent rather
    /// than inert against a Mac that does not publish `clear_done_writable`.
    @ViewBuilder
    private var clearDoneChrome: some View {
        let shown = board.available && board.clearDoneWritable
            && board.hasSafeDoneClearToken && board.doneCount > 0
        if shown {
            VStack(alignment: .leading, spacing: 8) {
                if pendingClear != nil {
                    HStack(spacing: 7) {
                        AgentChatterView(.caret, wait: .clearingDone,
                                         seed: "clear-done",
                                         spoken: "Clearing done items")
                            .id("clear-done")
                        Text(pendingClear?.root == nil
                             ? "Clearing all Done items…"
                             : "Clearing \(pendingClear?.displayName ?? "")'s Done items…")
                            .font(Theme.Text.micro.mono(.medium))
                            .foregroundStyle(Theme.faint)
                    }
                } else if let armed = armedClear,
                          arm.clearDone == armed.armId {
                    Text(armed.warning)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityHidden(true)
                    HStack(spacing: 12) {
                        DecryptButton("Cancel") {
                            arm.disarm()
                            armedClear = nil
                        }
                        .buttonStyle(AlarmOutline(variant: .quiet))
                        .frame(maxWidth: .infinity)
                        DecryptButton(armed.word) {
                            confirmClearDone()
                        }
                        .buttonStyle(AlarmOutline(variant: .danger))
                        .frame(maxWidth: .infinity)
                        .accessibilityLabel("\(armed.warning) \(armed.word).")
                    }
                }
                // Idle, the first press is the heading's `⋯` ▸ Clear done….
                if !clearDoneRefusal.isEmpty {
                    Text(clearDoneRefusal)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(Theme.attention)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityHidden(true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .allowsHitTesting(pendingClear == nil)
        }
    }

    /// The single filtered project first, then by name.
    private var orderedDoneScopes: [DoneScope] {
        board.doneScopes.sorted { a, b in
            let first = a.project == activeProject
            let second = b.project == activeProject
            if first != second { return first }
            let order = a.project.localizedCaseInsensitiveCompare(b.project)
            if order != .orderedSame { return order == .orderedAscending }
            return a.root < b.root
        }
    }

    /// A name two projects share is said with its folder.
    private func doneScopeTitle(_ one: DoneScope) -> String {
        let name = DoneScope.name(one.project, root: one.root,
                                  among: board.doneScopes)
        return "\(name) (\(one.count))…"
    }

    /// The same kind of scope as the board holds it now.
    private func currentDoneScope(_ scope: ClearDoneScope) -> ClearDoneScope {
        guard let root = scope.root else { return .every(board) }
        guard let one = board.doneScopes.first(where: { $0.root == root })
        else {
            return ClearDoneScope(count: 0, token: "", root: root,
                                  project: scope.project)
        }
        return ClearDoneScope(one, among: board.doneScopes)
    }

    private func armClearDone(_ one: DoneScope? = nil) {
        clearDoneRefusal = ""
        let scope = one.map { ClearDoneScope($0, among: board.doneScopes) }
            ?? .every(board)
        armedClear = scope
        arm.arm(.clearDone, id: scope.armId)
    }

    private func confirmClearDone() {
        guard let expected = armedClear else { return }
        guard arm.confirm(.clearDone, id: expected.armId) else { return }
        armedClear = nil
        if currentDoneScope(expected) != expected {
            clearDoneRefusal = "Done changed while you were confirming. "
                + "Nothing was cleared; confirm again against the new set."
            return
        }
        clearDoneRefusal = ""
        pendingClear = expected
        var fields = [
            "expected_count": String(expected.count),
            "expected_done_token": expected.token,
        ]
        if let root = expected.root { fields["root"] = root }
        Task { @MainActor in
            let result = await client.post(
                action: PhoneActions.boardClearDone,
                fields: fields,
                scope: "clear-done")
            if result.ok {
                if currentDoneScope(expected) != expected {
                    pendingClear = nil
                }
                return
            }
            pendingClear = nil
            clearDoneRefusal = (result.detail == PhoneActions.olderMac
                                || result.detail == "not found")
                ? PhoneActions.olderMac : result.detail
        }
    }

    private func noteClearDoneSnapshot() {
        if let sent = pendingClear {
            if currentDoneScope(sent) != sent {
                pendingClear = nil
            }
            return
        }
        if let expected = armedClear, arm.clearDone == expected.armId {
            if currentDoneScope(expected) != expected {
                arm.disarm()
                armedClear = nil
                clearDoneRefusal = "Done changed while you were confirming. "
                    + "Nothing was cleared; confirm again against the new set."
            }
        }
    }
}

/// Count and membership token stashed at arm, re-checked at confirm: every
/// project (`root` nil) or one.
struct ClearDoneScope: Equatable {
    var count: Int
    var token: String
    var root: String? = nil
    var project = ""
    /// Words only, never part of the comparison. `displayName` is the
    /// project told apart from a namesake; `live` is nil where unknown.
    var displayName = ""
    var live: Int? = nil
    var retired = 0

    init(count: Int, token: String, root: String? = nil, project: String = "",
         live: Int? = nil) {
        self.count = count
        self.token = token
        self.root = root
        self.project = project
        self.displayName = project
        self.live = live
    }

    static func every(_ board: Board) -> ClearDoneScope {
        ClearDoneScope(count: board.doneCount, token: board.doneClearToken,
                       live: board.doneLive)
    }

    init(_ scope: DoneScope, among scopes: [DoneScope]) {
        count = scope.count
        token = scope.token
        root = scope.root
        project = scope.project
        displayName = DoneScope.name(scope.project, root: scope.root,
                                     among: scopes)
        live = scope.live
        retired = scope.retired
    }

    static func == (a: ClearDoneScope, b: ClearDoneScope) -> Bool {
        a.root == b.root && a.count == b.count && a.token == b.token
    }

    var armId: String { root.map { "clear-done:\($0)" } ?? "clear-done" }

    var warning: String {
        let ending = "There is no undo. Outcome evidence stays in history."
        guard root != nil else {
            let shown = live.map {
                "\($0) of them are shown under Live. "
            } ?? ""
            return "This includes all \(count) Done items across every project, "
                + "including ones not on this page. " + shown + ending
        }
        let left = retired > 0 ? ", and \(retired) have already left Live" : ""
        let shown = live.map {
            "\($0) of them are shown under Live\(left). "
        } ?? ""
        return "This deletes all \(count) finished cards of \(displayName), "
            + "including ones not on this page. " + shown
            + "Other projects' cards are not touched. " + ending
    }

    var word: String {
        root == nil ? "Clear all \(count) now"
                    : "Clear \(count) in \(displayName) now"
    }
}

/// PhoneSectionHeader's type, minus the 12pt horizontal padding that file
/// adds for Fleet's zero-inset list rows. The board page already pads the
/// stack; repeating it here would inset the heading past the cards.
private struct BoardProjectHeader: View {
    let title: String

    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        Text(title)
            .font(Theme.Text.micro.mono(.semibold))
            .tracking(dynamicTypeSize.isAccessibilitySize ? 0 : 0.8)
            .foregroundStyle(Theme.faint)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.top, 14)
            .padding(.bottom, 4)
            // A landmark the rotor can jump between, rather than one more
            // line to swipe past.
            .accessibilityAddTraits(.isHeader)
    }
}

/// The Mac's card, at phone measure. It carries no verb of its own; its one
/// disabled state names a verb pressed elsewhere — a Delete confirmed on the
/// card's own screen, still out or still settling.
struct PhoneBoardCard: View {
    let card: BoardCard
    /// The phone's own line about this card — today, only the settling
    /// backstop's. Empty on every card that has nothing to admit.
    var notice = ""
    /// A confirmed Delete for this card is out or settling. Drawn dimmed and
    /// with the word, never dimmed alone: colour-alone says nothing.
    var leaving = false
    /// The stages running under this card's session right now. Empty is a
    /// legitimate answer everywhere — the fleet has forgotten the row, or
    /// nothing is running — and reads as "every stage it reached is done".
    var live: Set<String> = []
    /// The daemon's bucket for the card's session, from `Agents.row(session:)`
    /// - never `needsYou`, which is the lost-session bit. Stored so
    /// `.equatable()` redraws the line when it moves.
    var bucket = ""
    /// The select-mode box, `nil` outside select mode — every other
    /// constructor is unchanged and draws no box.
    var tick: PhoneRowSelection.Tick? = nil
    /// Tile, line or the one card opened among the lines (`PhoneCardLine`).
    /// The Board tab draws lines; `.tile` is the bare constructor's face.
    var face: PhoneCardLine.Face = .tile
    /// The room a line keeps clear at its trailing edge for the board's
    /// verb button; 0 draws the chevron there instead.
    var verbSlot: CGFloat = 0

    /// The opened face's top-left corner, kept clear for the board's close
    /// button: the title starts after it.
    static let closeSlot: CGFloat = 36

    var body: some View {
        // One element whichever face is drawn, and the same sentence: a
        // line hides nothing from VoiceOver that the full card says.
        Group {
            if face == .line { lineFace } else { tileFace }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken)
    }

    /// The card as one line: the importance number, the title in full,
    /// and the first of its marks — whose turn it is, or what
    /// stands in its way. Everything else is one tap away, in place.
    private var lineFace: some View {
        let marks = PhoneCardLine.marks(
            card, leaving: leaving, noticed: !notice.isEmpty, bucket: bucket,
            attention: card.column != "done" && card.runHealth?.attention == true)
        return HStack(alignment: .center, spacing: 8) {
            if let tick {
                Text(Self.tickGlyph(tick))
                    .font(Theme.Text.meta.mono(.semibold))
                    .foregroundStyle(Self.tickColour(tick))
            }
            if !card.priority.isEmpty {
                Text(card.priority)
                    .font(Theme.Text.meta.mono(.semibold))
                    .foregroundStyle(Theme.phosphor)
                    .monospacedDigit()
                    .frame(minWidth: 22, alignment: .trailing)
            }
            Text(card.title.isEmpty ? "untitled" : card.title)
                .font(Theme.Text.body.prose(.semibold))
                .foregroundStyle(Theme.text)
                // In full, like every title on the phone: it wraps and the
                // line grows, never an ellipsis (`phone-contract.md`).
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
            if let mark = marks.first {
                let ink = Self.markColour(mark)
                // The shared state mark's glyph before the two words that
                // are an agent's state; the `+n` suffix is kept.
                let shown = mark == "NEEDS YOU" ? AgentStateMark.waiting.labelled(mark)
                    : mark == "WORKING" ? AgentStateMark.working.labelled(mark) : mark
                Text(marks.count > 1 ? "\(shown) +\(marks.count - 1)" : shown)
                    .font(Theme.Text.micro.mono(.medium))
                    .foregroundStyle(ink)
                    .padding(.horizontal, 5).padding(.vertical, 2)
                    .overlay(Rectangle().strokeBorder(ink, lineWidth: 1))
                    // Its own width first: the title takes what is left.
                    .layoutPriority(1)
            }
            if tick == nil {
                if verbSlot > 0 {
                    Color.clear.frame(width: verbSlot, height: 1)
                } else {
                    Image(systemName: "chevron.right")
                        .font(Theme.Text.micro.mono(.semibold))
                        .foregroundStyle(Theme.faint)
                        .accessibilityHidden(true)
                }
            }
        }
        .padding(.horizontal, SignalTokens.Spacing.md)
        .padding(.vertical, 6)
        .frame(maxWidth: .infinity, minHeight: PhoneCardLine.minHeight, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: Theme.cardRadius).fill(Theme.card))
        .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius)
            .strokeBorder(Theme.line, lineWidth: 1))
        .contentShape(Rectangle())
        .opacity(leaving ? 0.45 : 1)
    }

    static func markColour(_ mark: String) -> Color {
        switch mark {
        case "NEEDS YOU": return StateMarkView.colour(.waiting)
        case "ATTENTION": return Theme.amber
        case "MANUAL CHECK": return Theme.amber
        case "REFUSED", "NOTICE": return Theme.attention
        case "WORKING": return StateMarkView.colour(.working)
        case "REVIEW": return Theme.phosphor
        case "SENSITIVE": return Theme.amber
        default: return Theme.dim
        }
    }

    private var tileFace: some View {
        VStack(alignment: .leading, spacing: 6) {
            if card.decisionDue {
                // The agent stopped and asked: your turn, in the check's
                // amber and never the orange a refusal wears. The title is
                // never rewritten.
                Text("DECISION NEEDED")
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.amber)
                    .tracking(0.8)
                    .padding(.leading, closeInset)
            }
            if card.manualCheckDue {
                // Above the title, because it is the first thing about this
                // card that is true. Amber rather than the orange a refusal
                // wears: orange means Dark Army refused something, this means your
                // turn. The title is never rewritten.
                Text("MANUAL CHECK NEEDED")
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.amber)
                    .tracking(0.8)
                    .padding(.leading, card.decisionDue ? 0 : closeInset)
            }
            // Every line on this tile runs on as far as it needs: these
            // are `VStack` children in a full-width cell, so they wrap
            // without a `fixedSize`, and the column scrolls further.
            if let tick {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(Self.tickGlyph(tick))
                        .font(Theme.Text.meta.mono(.semibold))
                        .foregroundStyle(Self.tickColour(tick))
                        .accessibilityHidden(true)
                    titleLine
                }
            } else {
                titleLine
            }
            if card.isScout {
                Text("SCOUT")
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.phosphor)
                    .padding(.horizontal, 5).padding(.vertical, 2)
                    .overlay(Rectangle().strokeBorder(Theme.faint, lineWidth: 1))
            }
            if !card.area.isEmpty {
                Text(Areas.name(card.area))
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.phosphor)
                    .padding(.horizontal, 5).padding(.vertical, 2)
                    .overlay(Rectangle().strokeBorder(Theme.faint, lineWidth: 1))
            }
            if !BoardFacets.badge(card.source).isEmpty {
                // Who added it: a provenance word beside the area and the
                // project, never a mark (the line draws only its first).
                Text(BoardFacets.badge(card.source))
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.dim)
            }
            if !card.project.isEmpty {
                Text(card.project)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.faint)
            }
            if !metaLine.isEmpty {
                // The panel's `liveState` cursor, in the row: a card being
                // started or refined blinks beside its state word. Drawn
                // from the daemon's own `linkState` / `refineState`, never
                // derived. The 9pt caret carries the chatter's tap-to-skip,
                // so a tap exactly on it finishes nothing visible.
                HStack(spacing: 5) {
                    if card.linkState == "dispatching" {
                        AgentChatterView(.caret, wait: .starting, seed: card.id,
                                         spoken: "Starting this card")
                            .id(card.id)
                    } else if card.isRefining {
                        AgentChatterView(.caret, wait: .refining, seed: card.id,
                                         spoken: "Refining this card")
                            .id(card.id)
                    }
                    Text(metaLine)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(Theme.faint)
                }
            }
            if !card.summary.isEmpty {
                Text(card.summary)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.muted)
            }
            // The crew, same view and same style as the Mac's card face.
            // Decoration inside a row that is already one accessibility
            // element; the sentence rides `spoken` instead.
            CrewBand(workflow: Specialists.parse(card.workflow),
                     trail: Specialists.parse(card.agentTrail),
                     live: live,
                     crew: card.crew,
                     lead: card.area,
                     promised: card.leadFace,
                     style: .strip)
                .accessibilityHidden(true)
            if card.queueState == "queued" {
                // Verbatim, or the bare word if the Mac sent none. Never a
                // phone-built sentence — that is how two surfaces disagree.
                Text(card.queueReason.isEmpty ? "queued" : card.queueReason)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.dim)
            }
            // Its place in a batch — the Mac's line, faint while it waits.
            if !card.batchLine.isEmpty {
                Text(card.batchLine)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(card.isBatchWaiting ? Theme.faint : Theme.phosphor)
            }
            // Autopilot: the goal's progress line and the AUTO mark, the
            // Mac's words, verbatim, each only where the Mac sent one.
            if !card.goalLine.isEmpty {
                Text(card.goalLine)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.accent)
            }
            // How ready the project is for unattended work: the Mac's line,
            // amber when a check that protects main is missing, with the
            // word "missing" in it so colour is never alone.
            if let readiness = card.readiness, !readiness.line.isEmpty {
                Text(readiness.line)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(readiness.warn ? Theme.amber : Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !card.goalMark.isEmpty {
                // The Mac's tone picks the ink (amber stuck, dim
                // finished); the words say the state too.
                Text(card.goalMark)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(card.goalMarkTone == "warn" ? Theme.amber
                                     : card.goalMarkTone == "quiet" ? Theme.faint
                                     : Theme.accent)
            }
            // What this card waits on and what it unblocks — the Mac's two
            // sentences, verbatim, each only where the Mac sent one.
            if !card.dependencyLine.isEmpty {
                Text(card.dependencyLine)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.dim)
            }
            if !card.dependentsLine.isEmpty {
                Text(card.dependentsLine)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.dim)
            }
            // Which preparation step the card is on, or where it stopped —
            // the Mac's line, verbatim; absent from an older Mac.
            if let prep = card.worktreePrepare, !prep.line.isEmpty {
                if !prep.failed, prep.stepStartedAt > 0 {
                    TimelineView(.periodic(from: .now, by: 1)) { context in
                        Text(PrepareClock.line(
                            prep.line, running: true,
                            startedAt: prep.stepStartedAt,
                            now: context.date.timeIntervalSince1970))
                            .font(Theme.Text.micro.mono())
                            .monospacedDigit()
                            .foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                } else {
                    Text(prep.line)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            if !card.dispatchError.isEmpty {
                Text(card.dispatchError)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.attention)
            }
            if leaving {
                // The notice slot. Only one of the two is ever set: the
                // backstop writes `notice` when it gives up, which is the
                // same moment the settling hold — and so `leaving` — ends.
                // The typed line above the word: the card is
                // `.disabled(leaving)` for the whole window, so the
                // chatter's tap-to-skip never steals a link press here.
                AgentChatterView(.line, wait: .deleting, seed: card.id,
                                 spoken: "Deleting this card")
                    .id(card.id)
                Text(PhoneClient.cardLeavingLine)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.dim)
            } else if !notice.isEmpty {
                Text(notice)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.attention)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(SignalTokens.Spacing.md)
        .background(RoundedRectangle(cornerRadius: Theme.cardRadius).fill(Theme.card))
        .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius)
            .strokeBorder(Theme.line, lineWidth: 1))
        .contentShape(Rectangle())
        .opacity(leaving ? 0.45 : 1)
    }

    private var titleLine: some View {
        Text(card.title.isEmpty ? "untitled" : card.title)
            .font(Theme.Text.title.prose(.semibold))
            .foregroundStyle(Theme.text)
            // Room for the board's close button on the opened face — only
            // when the title is the face's first line; a banner above it
            // takes the room instead.
            .padding(.leading, card.decisionDue || card.manualCheckDue ? 0 : closeInset)
    }

    /// The room the opened face's first line leaves for the board's close
    /// chevron, which sits over the top-left corner. Whichever line comes
    /// first — DECISION NEEDED, MANUAL CHECK NEEDED or the title — takes it,
    /// so the chevron never lands on words. None with a tick box, which
    /// draws no close button.
    private var closeInset: CGFloat {
        face == .opened && tick == nil ? Self.closeSlot - SignalTokens.Spacing.md : 0
    }

    static func tickColour(_ tick: PhoneRowSelection.Tick) -> Color {
        switch tick {
        case .ticked: return Theme.phosphorBright
        case .open: return Theme.phosphor
        case .barred: return Theme.faint
        }
    }

    /// The drawn box: `[x]` ticked, `[ ]` open, `[-]` barred — the shape
    /// differs, never the colour alone (`tickColour` is the second cue).
    static func tickGlyph(_ tick: PhoneRowSelection.Tick) -> String {
        switch tick {
        case .ticked: return "[x]"
        case .open: return "[ ]"
        case .barred: return "[-]"
        }
    }

    /// The box in words — the spoken half of the drawn `[x]` / `[ ]` / `[-]`.
    static func tickWord(_ tick: PhoneRowSelection.Tick) -> String {
        switch tick {
        case .ticked: return "ticked"
        case .open: return "not ticked"
        case .barred: return "cannot be ticked"
        }
    }

    /// The whole card as one sentence. Every part is a string this card
    /// already draws — `card.queueReason` and `card.dispatchError` **verbatim**,
    /// because the Mac composed them and a second phrasing is how two surfaces
    /// come to disagree.
    private var spoken: String {
        var parts: [String] = []
        if card.decisionDue { parts.append("decision needed") }
        if card.manualCheckDue { parts.append("manual check needed") }
        if card.column != "done" && bucket.elementsEqual("waiting") { parts.append("needs you") }
        if card.column != "done" && card.runHealth?.attention == true {
            parts.append("run needs attention")
        }
        parts.append(card.title.isEmpty ? "untitled" : card.title)
        if let tick { parts.append(Self.tickWord(tick)) }
        if !card.project.isEmpty { parts.append(card.project) }
        if !BoardFacets.badge(card.source).isEmpty {
            parts.append(BoardFacets.badge(card.source).lowercased())
        }
        if !metaLine.isEmpty { parts.append(metaLine) }
        if !card.summary.isEmpty { parts.append(card.summary) }
        if card.queueState == "queued" {
            parts.append(card.queueReason.isEmpty ? "queued" : card.queueReason)
        }
        if !card.batchLine.isEmpty { parts.append(card.batchLine) }
        if !card.goalLine.isEmpty { parts.append(card.goalLine) }
        if let readiness = card.readiness, !readiness.line.isEmpty {
            parts.append(readiness.line)
        }
        if !card.goalMark.isEmpty { parts.append(card.goalMark) }
        if !card.dependencyLine.isEmpty { parts.append(card.dependencyLine) }
        if !card.dependentsLine.isEmpty { parts.append(card.dependentsLine) }
        if !card.dispatchError.isEmpty { parts.append(card.dispatchError) }
        // Composed once, in the shared file, so the Mac's tooltip and this
        // sentence cannot come to say different things.
        parts.append(CrewBand.caption(workflow: Specialists.parse(card.workflow),
                                      trail: Specialists.parse(card.agentTrail),
                                      live: live, crew: card.crew, lead: card.area,
                                      promised: card.leadFace))
        if leaving {
            parts.append(PhoneClient.cardLeavingLine)
        } else if !notice.isEmpty {
            parts.append(notice)
        }
        return parts.filter { !$0.isEmpty }.joined(separator: ", ")
    }

    private var metaLine: String {
        var parts: [String] = []
        // The importance number first: it is what the column is ordered by,
        // so it is the first thing to read. `""` is "nobody has scored this"
        // and adds nothing. `spoken` already appends `metaLine`, so VoiceOver
        // gets the number with no second edit and the rule that a spoken row
        // is composed only from fields it draws still holds by construction.
        if !card.priority.isEmpty { parts.append("P \(card.priority)") }
        if !card.tool.isEmpty { parts.append(card.tool) }
        if !card.planPath.isEmpty { parts.append("planned") }
        if !card.linkState.isEmpty { parts.append(card.linkState) }
        // A refinement claims no `linkState` — the card stays in Prep with
        // its agent under `refineState` — so without this word the row
        // says nothing about a session at work on it. In `metaLine`
        // rather than beside it, so `spoken` says it too.
        if card.isRefining { parts.append("refining") }
        return parts.joined(separator: " · ")
    }
}


/// A tile is its inputs and nothing else — no state, no environment, no
/// clock — so two tiles with equal inputs draw the same, and `.equatable()`
/// at both call sites lets SwiftUI skip the body of every row whose card did
/// not move. The client publishes several times a poll (the phase line, the
/// link note, `lastHeard`, the agents' churn), and each publish re-runs
/// `BoardView.body`; without this every visible tile rebuilt its crew band,
/// its two `Specialists.parse` calls and its spoken sentence each time.
extension PhoneBoardCard: Equatable {}

/// One queued card and its two verbs. Two presses to remove, so a stray tap
/// cannot throw away words nobody else has a copy of; one press to RETRY a
/// refused entry now — a person overriding the refusal's backoff window.
private struct OutboxRow: View {
    let entry: OutboxEntry
    let armed: Bool
    /// The store's own sweep flag, not a view-local one: `sync` returns at
    /// its guard when a sweep is already running, so a flag raised around
    /// the call would clear in the same frame and say nothing.
    let sending: Bool
    let onRetry: () -> Void
    let onRemove: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("> \(entry.title.isEmpty ? "untitled" : entry.title)")
                .font(Theme.Text.meta.mono())
                .foregroundStyle(Theme.phosphorBright)
            if !entry.project.isEmpty {
                Text(entry.project)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.faint)
            }
            if !entry.summary.isEmpty {
                Text(entry.summary)
                    .font(Theme.Text.meta.mono())
                    .foregroundStyle(Theme.dim)
            }
            HStack(spacing: 8) {
                // The Mac's own words when it refused, never a phone-built
                // sentence — that is how two surfaces come to disagree.
                Text(entry.lastError.isEmpty
                     ? OutboxStore.waitingLine : entry.lastError)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(entry.lastError.isEmpty ? Theme.faint : Theme.attention)
                Spacer(minLength: 0)
                // 11pt text is a ~13pt-tall target. These two sit eight
                // points apart and one of them destroys a card, so both
                // carry `BrandBar`'s 44pt hit area rather than their own
                // glyph height — the ink stays small, the target does not.
                if !entry.lastError.isEmpty {
                    DecryptButton(sending ? "SENDING…" : "Retry") { onRetry() }
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(Theme.phosphorBright)
                        .frame(minWidth: 44, minHeight: 44)
                        .contentShape(Rectangle())
                        .buttonStyle(.plain)
                        .disabled(sending)
                        .accessibilityLabel(sending
                                            ? "Sending \(rowTitle) now"
                                            : "Send \(rowTitle) again now")
                }
                DecryptButton(armed ? "Remove?" : "Remove") { onRemove() }
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(armed ? Theme.alarm : Theme.faint)
                    .frame(minWidth: 44, minHeight: 44)
                    .contentShape(Rectangle())
                    .buttonStyle(.plain)
                    // Throwing the card away mid-send is the conflicting
                    // sibling: the sweep is already carrying these words.
                    .disabled(sending)
                    // The armed step says so out loud: an armed control that
                    // sounds identical to an unarmed one is a trap.
                    .accessibilityLabel(armed ? "Throw \(rowTitle) away?"
                                              : "Throw \(rowTitle) away")
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(10)
        .background(Rectangle().fill(Theme.card))
        .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
        .contentShape(Rectangle())
    }

    private var rowTitle: String {
        entry.title.isEmpty ? "untitled" : entry.title
    }
}

// MARK: - PhoneCardLine

/// The Board tab draws one line per card, in every row, and a tap shows
/// that card in full in place — the Mac's compact board (`BoardRowDensity`,
/// 13 Nov 2026) at phone measure. **No choice**: the phone has no standard
/// board to switch back to, so there is no preference and nothing stored.
///
/// A tap on a line opens the card screen at once (13 Dec 2026). A card
/// still draws opened among the lines when a Deploy row finds it — VIEW
/// MORE under it goes on to its screen; its chevron closes it. Foundation
/// only.
enum PhoneCardLine {
    enum Face: Equatable {
        /// The full card, outside the Board tab's rows.
        case tile
        /// One line.
        case line
        /// The full card among the lines: the one a person opened.
        case opened
    }

    /// A line's least height: a finger's target.
    static let minHeight: CGFloat = 44

    /// What a person has to know before opening the card, most pressing
    /// first; the line draws the first and counts the rest. The Mac's order
    /// (`BoardCardView.lineMarks`) less its ENDED, with the phone's own two:
    /// DELETING in front and NOTICE after ATTENTION. NEEDS YOU and WORKING
    /// read the session `bucket` (`waiting` / `running`), never `needsYou`.
    // MARK: Verbs

    /// The width a line's verb takes: an icon, or — armed, or with its
    /// press out — the word. None where the card has no verb to offer.
    static let verbIconWidth: CGFloat = 44
    static let verbWordWidth: CGFloat = 92
    static func verbSlot(primary: Bool, worded: Bool) -> CGFloat {
        guard primary else { return 0 }
        return worded ? verbWordWidth : verbIconWidth
    }

    static func verbIcon(_ primary: PhoneCardSwipe.Primary) -> String {
        switch primary {
        case .start: return CardActionWeight.icon(.start)
        case .refine: return CardActionWeight.icon(.refine)
        case .reviewMerge: return CardActionWeight.icon(.reviewMerge)
        case .fix: return CardActionWeight.icon(.fix)
        case .finish: return PhoneCardSwipe.finishIcon
        }
    }

    /// The armed face of a verb: the same word as a question.
    static func armedLabel(_ label: String) -> String { label + "?" }

    static let moreLabel = "View more"

    /// Whether the opened card offers its assistant tiles: the card
    /// screen's `canRetool` — no bound session, not being started, not
    /// finished.
    static func retools(_ card: BoardCard) -> Bool {
        card.sessionId.isEmpty && card.linkState != "dispatching"
            && card.column != "done"
    }
    /// The opened card's way into select mode, the hold's own word.
    static let selectLabel = "Select"
    /// The drawn box of a line's verb, inside its 44pt touch target.
    static let verbBoxHeight: CGFloat = 32

    /// What the opened card offers, in the order drawn: the line's verb,
    /// START beside Refine where a Prep card may be started as it stands,
    /// Delete and Select where the row has them, and always the way on to
    /// the card's screen. In progress and Done answer from that screen.
    enum Action: Equatable {
        case refine, start, reviewMerge, fix, finish, delete, select, more
    }

    static func actions(primary: PhoneCardSwipe.Primary?, canStart: Bool,
                        deletes: Bool, selects: Bool) -> [Action] {
        var out: [Action] = []
        switch primary {
        case .refine?:
            out.append(.refine)
            if canStart { out.append(.start) }
        case .start?:
            out.append(.start)
        case .reviewMerge?:
            out.append(.reviewMerge)
        case .fix?:
            out.append(.fix)
        case .finish?:
            out.append(.finish)
        case nil:
            break
        }
        if deletes { out.append(.delete) }
        if selects { out.append(.select) }
        out.append(.more)
        return out
    }

    static func marks(_ card: BoardCard, leaving: Bool = false,
                      noticed: Bool = false, bucket: String = "",
                      attention: Bool = false) -> [String] {
        var out: [String] = []
        if leaving { out.append("DELETING") }
        // Where the merge stands comes first on a Done card: MERGED,
        // CONFLICT, FIXING… — the line draws only its first mark.
        if card.column == "done",
           let word = CardMerge.statusWord(mergeState: card.mergeState,
                                           fixRunning: card.mergeFixRunning) {
            out.append(word)
        }
        if card.decisionDue { out.append("DECISION") }
        if card.manualCheckDue { out.append("MANUAL CHECK") }
        if card.column == "done" && card.awaitsReview && !card.goalMerging {
            out.append("REVIEW")
        }
        // How much the change can hurt, the Mac's own word (`ChangeRiskLabel`,
        // byte-equal); the daemon publishes it on Done cards alone.
        if card.column == "done",
           let risk = ChangeRiskLabel.word(card.changeRisk) {
            out.append(risk)
        }
        if bucket == "waiting" { out.append("NEEDS YOU") }
        if !card.dispatchError.isEmpty { out.append("REFUSED") }
        if attention { out.append("ATTENTION") }
        if noticed && !leaving { out.append("NOTICE") }
        if card.linkState == "dispatching" { out.append("STARTING") }
        if card.isRefining { out.append("REFINING") }
        if bucket == "running" { out.append("WORKING") }
        // A running goal whose pilot idles between wakes, or a goal's
        // finished card autopilot is merging: running, nobody's turn.
        if (card.goalOn && card.column == "in_progress"
                && bucket != "running" && bucket != "waiting")
            || (card.goalMerging && card.column == "done") {
            out.append("AUTOPILOT")
        }
        if card.isQueued { out.append("QUEUED") }
        if !card.dependencyLine.isEmpty { out.append("WAITS") }
        return out
    }
}

// MARK: - BoardProjects

/// The Board tab's project filter as pure rules. The resolution step is
/// Fleet's own `FleetProjects`; this adds only what is the board's.
enum BoardProjects {
    /// The rows whose cards a chip counts — every row but Done, as a Fleet
    /// chip counts live agents and not finished ones.
    static let openColumns = ["prep", "backlog", "in_progress"]

    /// Chip names: the Mac's open projects only (an enrolled folder with a live
    /// session), through `FleetProjects.names` (unique, non-empty, sorted).
    static func names(open: [String]) -> [String] {
        FleetProjects.names(open)
    }

    /// `""` is `ALL` and matches every card, an unnamed one included.
    static func matches(project: String, active: String) -> Bool {
        active.isEmpty || project == active
    }

    static func counts(_ projects: [String]) -> [String: Int] {
        projects.reduce(into: [:]) { $0[$1, default: 0] += 1 }
    }

    /// A row that has cards, none of them the chosen project's.
    static func rowLine(project: String) -> String {
        "no \(project) cards in this row"
    }

    /// Every row hidden by the filter.
    static func boardLine(project: String) -> String {
        "no \(project) cards on the board · ALL shows every project"
    }
}

// MARK: - BoardRowFold

/// Which rows are folded, as one pure rule — a **byte-equal copy** of the
/// panel's `panel/Sources/BobPanel/BoardRowFold.swift` from the `enum` line
/// down (`host/tests/test_board_rows.py` pins the two equal; edit both
/// copies together). Foundation only; the rows are the daemon's column ids
/// as plain strings.
enum BoardRowFold {
    /// The five rows, top to bottom: the column ids the daemon speaks, and
    /// `queue`, a view of the queued cards that is never sent as one.
    static let rows = ["prep", "backlog", "queue", "in_progress", "done"]

    /// Done starts folded; the three working rows start open.
    static func defaultFolded(_ id: String) -> Bool {
        id == "done"
    }

    /// Folded right now, given the rows a person has flipped away from the
    /// default. XOR: flipping a row that starts folded opens it.
    static func folded(_ id: String, flipped: Set<String>) -> Bool {
        defaultFolded(id) != flipped.contains(id)
    }

    /// What is drawn: a search overrides every fold, so a matching card is
    /// never hidden behind a heading.
    static func drawnFolded(_ id: String, flipped: Set<String>, searching: Bool) -> Bool {
        !searching && folded(id, flipped: flipped)
    }

    /// The set after a press on this row's heading — symmetric difference
    /// on `id`. An id that names no row is a no-op, so a stray value can
    /// never be written into the habit file.
    static func toggled(_ id: String, flipped: Set<String>) -> Set<String> {
        guard rows.contains(id) else { return flipped }
        var out = flipped
        if out.contains(id) {
            out.remove(id)
        } else {
            out.insert(id)
        }
        return out
    }

    /// A stored array back to the flipped set. Members of `rows` only —
    /// anything else is dropped, and nil (never saved) is the defaults.
    static func decode(_ raw: [String]?) -> Set<String> {
        Set((raw ?? []).filter { rows.contains($0) })
    }

    /// The flipped set as an array in `rows` order, so the stored value is
    /// stable across runs. Empty for the defaults.
    static func encode(_ flipped: Set<String>) -> [String] {
        rows.filter { flipped.contains($0) }
    }

    /// The comma-joined spelling the phone's `@AppStorage` string holds.
    static func decode(joined: String) -> Set<String> {
        decode(joined.split(separator: ",").map(String.init))
    }

    static func encode(joined flipped: Set<String>) -> String {
        encode(flipped).joined(separator: ",")
    }
}

/// A card that slides left to show the buttons under it.
///
/// On iOS 18 and later the slide is a UIKit pan (`CardSwipePan`) that begins
/// only on a sideways movement and that the Board's scroll view waits on,
/// the way the system's own swipe rows (Needs you's `.swipeActions`) are
/// arbitrated. A SwiftUI `DragGesture` inside a `ScrollView` loses that
/// race: the scroll view claims the touch after a few points of travel, the
/// drag is cancelled before its `minimumDistance`, and the card snaps back,
/// which is why a swipe took two or three tries (3 Oct 2026). iOS 17 keeps
/// the SwiftUI drag, attached beside the tile's own button
/// (`.simultaneousGesture`), so the tap and the vertical pan both survive.
/// The arithmetic is `PhoneCardSwipe`'s, pinned by
/// `host/tests/test_phone_card_swipe.py`.
private struct SwipeRevealRow<Actions: View, Content: View>: View {
    let revealed: Bool
    let onReveal: (Bool) -> Void
    @ViewBuilder let actions: () -> Actions
    @ViewBuilder let content: () -> Content
    /// iOS 17's drag. Reset by SwiftUI when the gesture ends *or is
    /// cancelled* (the scroll view taking the touch), so the tile never
    /// stays part-slid.
    @GestureState private var legacyDrag: CGFloat = 0
    /// iOS 18's pan travel, zeroed by the pan on its end, cancel or failure.
    @State private var panDrag: CGFloat = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var drag: CGFloat { legacyDrag + panDrag }

    var body: some View {
        ZStack(alignment: .trailing) {
            actions()
                .frame(width: PhoneCardSwipe.actionsWidth)
                // Drawn only while the tile moves or stands aside: the
                // buttons are taller than a one-line card (48pt against
                // 44pt), and at rest their outline would peek out above and
                // below every swipeable line.
                .opacity(revealed || drag != 0 ? 1 : 0)
                .accessibilityHidden(!revealed)
                .allowsHitTesting(revealed)
            slide(content()
                .background(Theme.bg)
                .offset(x: PhoneCardSwipe.offset(forTranslation: drag, revealed: revealed)))
        }
        .animation(Motion.animation(.snappy, reduced: reduceMotion), value: drag)
        .animation(Motion.animation(.snappy, reduced: reduceMotion), value: revealed)
    }

    @ViewBuilder private func slide<V: View>(_ tile: V) -> some View {
        if #available(iOS 18.0, *) {
            tile.gesture(CardSwipePan(
                onChange: { panDrag = $0 },
                onEnd: { translation, velocity in
                    panDrag = 0
                    onReveal(PhoneCardSwipe.revealAfter(
                        translation: translation, velocity: velocity,
                        revealed: revealed))
                },
                onCancel: { panDrag = 0 }))
        } else {
            tile.simultaneousGesture(DragGesture(minimumDistance: PhoneCardSwipe.minimumDrag)
                .updating($legacyDrag) { value, state, _ in
                    guard PhoneCardSwipe.dominantHorizontal(
                        dx: value.translation.width,
                        dy: value.translation.height) else { return }
                    state = value.translation.width
                }
                .onEnded { value in
                    guard PhoneCardSwipe.dominantHorizontal(
                        dx: value.translation.width,
                        dy: value.translation.height) else { return }
                    onReveal(PhoneCardSwipe.revealAfter(
                        translation: value.translation.width, revealed: revealed))
                })
        }
    }
}

/// The card's sideways pan, as UIKit's own swipe rows do it: it begins only
/// when the finger's first movement is more sideways than up or down
/// (`PhoneCardSwipe.dominantHorizontal` on the velocity), and any enclosing
/// scroll view's pan is made to wait for it to fail, so a vertical drag
/// fails it at once and scrolls, and a sideways one is never stolen. A tap
/// never moves, never begins it, and reaches the tile's button untouched.
@available(iOS 18.0, *)
private struct CardSwipePan: UIGestureRecognizerRepresentable {
    let onChange: (CGFloat) -> Void
    let onEnd: (_ translation: CGFloat, _ velocity: CGFloat) -> Void
    let onCancel: () -> Void

    func makeCoordinator(converter: CoordinateSpaceConverter) -> Coordinator {
        Coordinator()
    }

    func makeUIGestureRecognizer(context: Context) -> UIPanGestureRecognizer {
        let pan = UIPanGestureRecognizer()
        pan.maximumNumberOfTouches = 1
        pan.delegate = context.coordinator
        return pan
    }

    func handleUIGestureRecognizerAction(_ recognizer: UIPanGestureRecognizer,
                                         context: Context) {
        let translation = recognizer.translation(in: recognizer.view).x
        switch recognizer.state {
        case .began, .changed:
            onChange(translation)
        case .ended:
            onEnd(translation, recognizer.velocity(in: recognizer.view).x)
        case .cancelled, .failed:
            onCancel()
        default:
            break
        }
    }

    final class Coordinator: NSObject, UIGestureRecognizerDelegate {
        func gestureRecognizerShouldBegin(_ recognizer: UIGestureRecognizer) -> Bool {
            guard let pan = recognizer as? UIPanGestureRecognizer else { return false }
            let velocity = pan.velocity(in: pan.view)
            return PhoneCardSwipe.dominantHorizontal(dx: velocity.x, dy: velocity.y)
        }

        /// The scroll view's pan waits for this one to fail: the
        /// arbitration the system's swipe rows get for free.
        func gestureRecognizer(_ recognizer: UIGestureRecognizer,
                               shouldBeRequiredToFailBy other: UIGestureRecognizer) -> Bool {
            other is UIPanGestureRecognizer && other.view is UIScrollView
        }
    }
}


/// An epic's progress across the board, the panel's `EpicStageBar`: four
/// segments — Prep, Backlog, In progress, Done — sized by how many of its
/// cards sit in each, stepping in lightness as well as hue. A stage with no
/// cards draws nothing.
struct PhoneEpicStageBar: View {
    let stages: [Int]
    let height: CGFloat

    private static let fills: [Color] = [Theme.line, Theme.control, Theme.accent, Theme.text]

    var body: some View {
        Canvas { context, size in
            let total = CGFloat(max(1, stages.reduce(0) { $0 + max(0, $1) }))
            let shown = stages.indices.filter { stages[$0] > 0 && $0 < Self.fills.count }
            let room = max(0, size.width - CGFloat(max(0, shown.count - 1)) * 2)
            var x: CGFloat = 0
            for i in shown {
                let w = room * CGFloat(stages[i]) / total
                context.fill(Path(CGRect(x: x, y: 0, width: w, height: size.height)),
                             with: .color(Self.fills[i]))
                x += w + 2
            }
        }
        .accessibilityHidden(true)
        .frame(height: height)
        .clipShape(RoundedRectangle(cornerRadius: height / 2))
    }
}

/// How Prep and Backlog group their cards under epics — a **byte-equal copy**
/// of the panel's `panel/Sources/BobPanel/BoardEpics.swift` from the `enum`
/// line down (`host/tests/test_board_epics_pin.py` pins the two equal; edit
/// both copies together). Foundation only; plain strings and integers.
enum BoardEpics {
    /// The rows that draw epic headings; In progress and Done stay flat.
    static let groupedRows = ["prep", "backlog"]

    /// Folds kept on disk, a bound so a long-lived board cannot grow the file.
    static let foldCap = 200

    static func groups(_ row: String) -> Bool {
        groupedRows.contains(row)
    }

    /// A card's place in its epic: the daemon's string as a positive number,
    /// 0 for empty or garbage (unranked, drawn after the ranked ones).
    static func rank(_ raw: String) -> Int {
        guard let n = Int(raw.trimmingCharacters(in: .whitespaces)), n > 0 else { return 0 }
        return n
    }

    struct Member: Equatable {
        var id: String
        var epic: String
        var rank: Int
    }

    enum Section: Equatable {
        case epic(id: String, members: [String])
        case loose([String])
    }

    /// Cut one row's cards, in the order given, into sections: every epic
    /// first, in the order of its best-placed member, its members in the
    /// order given (the board's order: priority first, so a row reads by
    /// priority inside every epic; the epic's own rank orders its starts,
    /// not its drawing); then **one** loose section holding
    /// every card with no epic (or an epic the board does not know), in the
    /// order given. A row with no epic card at all is that one loose section
    /// and is drawn flat; with epics, the loose section gets its own
    /// collapsible heading (`looseKey`, `hasEpics`).
    static func sections(_ cards: [Member], known: Set<String>) -> [Section] {
        var out: [Section] = []
        var done = Set<String>()
        var loose: [String] = []
        for card in cards {
            if known.contains(card.epic) && !card.epic.isEmpty {
                if done.contains(card.epic) { continue }
                done.insert(card.epic)
                let ordered = cards.filter { $0.epic == card.epic }
                out.append(.epic(id: card.epic, members: ordered.map(\.id)))
            } else {
                loose.append(card.id)
            }
        }
        if !loose.isEmpty { out.append(.loose(loose)) }
        return out
    }

    /// Whether any section is an epic, i.e. whether the loose section needs
    /// its own heading rather than being the whole row.
    static func hasEpics(_ sections: [Section]) -> Bool {
        sections.contains { if case .epic = $0 { return true } else { return false } }
    }

    /// The fold key of a row's "No epic" section; never an epic id.
    static func looseKey(_ row: String) -> String {
        "none:" + row
    }

    /// Whether an epic's cards are hidden: folded, unless a search is on, in
    /// which case every matching card is shown inside its epic.
    static func drawnFolded(_ epic: String, folds: Set<String>, searching: Bool) -> Bool {
        !searching && folds.contains(epic)
    }

    static func toggled(_ folds: Set<String>, _ epic: String) -> Set<String> {
        var next = folds
        if next.contains(epic) { next.remove(epic) } else { next.insert(epic) }
        return next
    }

    /// Folds for epics the board still knows, so a deleted epic's fold does
    /// not linger on disk.
    static func pruned(_ folds: Set<String>, known: Set<String>) -> Set<String> {
        folds.filter { known.contains($0) || $0.hasPrefix("none:") }
    }

    /// The stored form: sorted, comma-joined, at most `foldCap` ids.
    static func encode(joined folds: Set<String>) -> String {
        folds.filter { !$0.isEmpty && !$0.contains(",") }
            .sorted().prefix(foldCap).joined(separator: ",")
    }

    static func decode(joined text: String) -> Set<String> {
        Set(text.split(separator: ",").map(String.init).filter { !$0.isEmpty }.prefix(foldCap))
    }

    /// The heading's count: `Login flow · 3`.
    static func countLine(title: String, count: Int) -> String {
        let name = title.trimmingCharacters(in: .whitespacesAndNewlines)
        return "\(name.isEmpty ? "Epic" : name) · \(max(0, count))"
    }

    /// The four stages an epic's bar is cut into, in board order.
    static let stageRows = ["prep", "backlog", "in_progress", "done"]

    /// How many of an epic's cards sit in each stage, in `stageRows` order,
    /// counted across the whole board; a card in any other row is left out.
    static func stageCounts(_ epic: String, cards: [(epic: String, row: String)]) -> [Int] {
        stageRows.map { row in cards.filter { $0.epic == epic && $0.row == row }.count }
    }

    /// The fact line under an epic's name: `3 of 7 done · 2 here`.
    static func tallyLine(stages: [Int], here: Int) -> String {
        let total = stages.reduce(0) { $0 + max(0, $1) }
        let done = stages.count == stageRows.count ? max(0, stages[3]) : 0
        return "\(done) of \(total) done · \(max(0, here)) here"
    }

    /// START's words on an epic, before and after the first press.
    static func startWord(planned: Int, armed: Bool) -> String {
        let n = max(0, planned)
        return armed ? "CONFIRM START \(n)" : "START \(n) PLANNED"
    }

    /// The heading over a row's cards that belong to no epic.
    static let looseTitle = "Not in an epic"
}

// MARK: - BoardFilterFlow

/// A wrapping row for the Filter's chips: children flow left to right and
/// onto the next line, so nothing is cut off on a narrow screen. Also the
/// card screen's tab bar (`PhoneCardDetailView.tabBar`).
struct BoardFilterFlow: Layout {
    var spacing: CGFloat = 6

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        let width = proposal.width ?? .infinity
        var x: CGFloat = 0, y: CGFloat = 0, rowHeight: CGFloat = 0
        var widest: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.unspecified)
            if x > 0 && x + size.width > width + 0.5 {
                x = 0; y += rowHeight + spacing; rowHeight = 0
            }
            x += size.width + spacing
            rowHeight = max(rowHeight, size.height)
            widest = max(widest, x - spacing)
        }
        return CGSize(width: widest, height: y + rowHeight)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize,
                       subviews: Subviews, cache: inout ()) {
        var x = bounds.minX, y = bounds.minY, rowHeight: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.unspecified)
            // Half a point of slack: the bounds are the width `sizeThatFits`
            // reported, rounded, and a strict test wrapped the last chip onto
            // a line nobody measured.
            if x > bounds.minX && x + size.width > bounds.maxX + 0.5 {
                x = bounds.minX; y += rowHeight + spacing; rowHeight = 0
            }
            view.place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(size))
            x += size.width + spacing
            rowHeight = max(rowHeight, size.height)
        }
    }
}
