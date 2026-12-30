import AppKit
import SwiftUI

/// One write a group press makes, as a value: what a test reads instead of a
/// daemon.
enum BoardPickSend: Equatable {
    case plan([String])
    case start([String])
    case reviewMerge(String)
}

/// What several picked cards can do together, and the one place it is sent
/// from (`docs/panel-window-contract.md`, *Searching and picking cards*).
@MainActor
struct BoardPickActions {
    let state: BoardState
    let client: DaemonClient
    var presses: LookPresses = .shared
    /// Stands in for the daemon in a test; nil sends for real.
    var transport: (@MainActor (BoardPickSend) async -> ActionResult)? = nil

    private var board: Board { client.snapshot.board }

    /// The bar's words and its button read this one value.
    struct Reading: Equatable {
        var count = 0
        /// "magpie \u{00B7} Prep"
        var place = ""
        var step: RowSelection.Step? = nil
        /// The cards the button acts on.
        var ids: [String] = []
        /// Why there is no button.
        var why = ""
        /// What stays out: "1 hidden by the search".
        var aside = ""
    }

    var reading: Reading {
        let pick = state.pick
        let byId = Dictionary(board.cards.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        let seen = Set(pick.ticked.filter { id in
            byId[id].map { state.showsProject($0.project) && state.keepsFacets($0)
                && state.matches($0) } ?? false
        })
        let cards = pick.ticked.filter(seen.contains).compactMap { byId[$0] }
        let shared = RowSelection.shared(cards, chrome: BoardChrome(board),
                                         supported: board.queueColumnSupported)
        var out = Reading()
        out.count = pick.ticked.count
        out.step = shared.step
        out.ids = pick.acting(visible: seen) { shared.ids.contains($0) }
        out.why = shared.why
        let projects = Set(cards.map(\.project))
        let columns = Set(cards.map { BoardColumn.holding($0, supported: board.queueColumnSupported) })
        out.place = [projects.count == 1 ? projects.first ?? "" : "",
                     columns.count == 1 ? columns.first?.title ?? "" : ""]
            .filter { !$0.isEmpty }.joined(separator: " \u{00B7} ")
        var aside: [String] = []
        let hidden = pick.hidden(visible: seen)
        if hidden > 0 { aside.append("\(hidden) hidden by the search") }
        let unfit = shared.step == nil ? 0 : cards.count - out.ids.count
        if unfit > 0 { aside.append("\(unfit) cannot join") }
        out.aside = aside.joined(separator: " \u{00B7} ")
        return out
    }

    /// One press for exactly these cards, whatever is ticked by then.
    static func pressID(_ step: RowSelection.Step, _ ids: [String]) -> String {
        "board:\(step.rawValue):\(ids.sorted().joined(separator: ","))"
    }

    /// The bar's button, held with Undo like the button on one card.
    func press() {
        let now = reading
        guard let step = now.step, !now.ids.isEmpty, !state.pickSending else { return }
        let ids = now.ids.sorted()
        let id = Self.pressID(step, ids)
        guard presses.current?.id != id else { return }
        state.disarm()
        state.pickRefusal = ""
        presses.press(id: id, words: step.held(ids.count), counts: step.undo) {
            LastSends.run { await send(step, ids) }
        }
    }

    /// The cards as they stand now, by id: one that no longer fits is left
    /// out and named, and stays ticked.
    private func send(_ step: RowSelection.Step, _ ids: [String]) async {
        let named = board.cards.filter { ids.contains($0.id) }
        let now = RowSelection.shared(named, chrome: BoardChrome(board),
                                      supported: board.queueColumnSupported)
        guard now.step == step else {
            state.pickRefusal = "Those cards have changed since, so nothing was sent."
            return
        }
        let going = named.filter { now.ids.contains($0.id) }
        let left = named.filter { !now.ids.contains($0.id) }.map(\.title)
        let sent = going.map(\.id)
        state.pickSending = true
        defer { state.pickSending = false }
        for id in sent { state.refusals[id] = "" }
        let result: ActionResult
        switch step {
        case .plan:
            count(.refineBatch, .prep)
            state.refining.formUnion(sent)
            result = await deliver(.plan(sent))
            if !result.ok { state.refining.subtract(sent) }
        case .start:
            count(.startBatch, .backlog)
            state.starting.formUnion(sent)
            result = await deliver(.start(sent))
            if result.ok, let root = going.first?.root, !root.isEmpty {
                state.refusals[root] = result.detail
            }
            if !result.ok { state.starting.subtract(sent) }
        case .merge:
            count(.mergeBatch, .done)
            settle(sent, left)
            await state.reviewMergeAll(sent, client: client) { await deliver(.reviewMerge($0)) }
            return
        }
        if result.ok { settle(sent, left) } else { state.pickRefusal = result.detail }
        if transport == nil { await client.refresh() }
    }

    /// The press was taken: those cards are no longer picked.
    private func settle(_ sent: [String], _ left: [String]) {
        state.pick.ticked.removeAll { sent.contains($0) }
        if state.pick.ticked.isEmpty { state.pick.clearTicks() }
        state.pickRefusal = left.isEmpty ? "" : "Left out: " + left.joined(separator: ", ")
    }

    private func count(_ verb: CardVerbEvent, _ column: BoardColumn) {
        PanelUsage.shared.cardVerb(verb, via: .batch, column: column.rawValue)
    }

    private func deliver(_ write: BoardPickSend) async -> ActionResult {
        if let transport { return await transport(write) }
        switch write {
        case .plan(let ids): return await client.boardRefineBatch(ids)
        case .start(let ids): return await client.boardStartBatch(ids)
        case .reviewMerge(let id): return await client.boardReviewMerge(id)
        }
    }

    func cancel() {
        state.pick.clearTicks()
        state.pickRefusal = ""
    }

    /// What ⌘↩ presses on the board: the bar's button while cards are ticked,
    /// else the chosen card's own, else nothing.
    var mainPress: LookVerb? {
        if state.pick.several {
            let now = reading
            guard let step = now.step else { return nil }
            return LookVerb(id: "board.pick", title: step.words(now.ids.count), role: .main,
                            key: BoardKeys.glyph(.press), action: press)
        }
        guard let id = state.pick.chosen, !state.deleting.contains(id),
              let card = board.cards.first(where: { $0.id == id }),
              let main = CardMainVerb.of(card, board: BoardChrome(board)) else { return nil }
        let verb = CardMainVerb.word(main)
        let actions = BoardCardActions(state: state, client: client, presses: presses)
        guard !actions.facts(card).taken.contains(verb) else { return nil }
        return LookVerb(id: BoardCardActions.pressID(id, verb.rawValue),
                        title: CardVerbWords.title(verb), role: .outlined) {
            actions.press(verb, card, via: .key)
        }
    }
}

/// The bar for several cards, over the foot of the board.
struct BoardPickBar: View {
    let actions: BoardPickActions
    let held: Bool

    var body: some View {
        let now = actions.reading
        let shape = RoundedRectangle(cornerRadius: 22, style: .continuous)
        VStack(alignment: .leading, spacing: 4) {
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 12) {
                    words(now)
                    buttons(now)
                }
                VStack(alignment: .leading, spacing: 6) {
                    words(now)
                    buttons(now)
                }
            }
            if !actions.state.pickRefusal.isEmpty {
                Text(actions.state.pickRefusal)
                    .lookFont(.detail)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .lookGlass(in: shape)
        .frame(maxWidth: 720)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Several cards")
    }

    private func words(_ now: BoardPickActions.Reading) -> some View {
        HStack(spacing: 10) {
            Text(now.count == 0 ? "Choose cards" : "\(now.count) selected")
                .lookFont(.body, .semibold)
                .foregroundStyle(Look.text)
                .monospacedDigit()
                .fixedSize()
            let more = [now.place, now.aside].filter { !$0.isEmpty }.joined(separator: " \u{00B7} ")
            if !more.isEmpty {
                Text(more)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .lineLimit(1)
                    .truncationMode(.middle)
            }
        }
    }

    private func buttons(_ now: BoardPickActions.Reading) -> some View {
        HStack(spacing: 10) {
            if let step = now.step {
                LookVerbButton(verb: LookVerb(
                    id: "board.pick", title: step.words(now.ids.count), role: .main,
                    key: BoardKeys.glyph(.press), action: actions.press))
                    .disabled(held || actions.state.pickSending)
                    .fixedSize()
                    .clickable(!held && !actions.state.pickSending)
                    .accessibilityHint(step.hint)
            } else {
                Text(now.why)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            LookVerbButton(verb: LookVerb(id: "board.pick.cancel", title: "Cancel",
                                          role: .quiet, key: "esc", action: actions.cancel))
                .fixedSize()
                .clickable()
                .accessibilityHint("Leaves select mode; nothing is sent")
        }
    }
}

/// Where each drawn card stands, asked for only when a key needs it: nothing
/// reports while the board scrolls.
@MainActor
final class BoardSpots {
    private struct Weak { weak var view: NSView? }
    private var views: [String: Weak] = [:]
    weak var ground: NSView?
    /// A card asked for before it was drawn, for a moment only: a line that
    /// comes into being later must not move the reader.
    private var awaited: (id: String, until: Date, landed: () -> Void)?

    /// Call `landed` once, when the card is first laid out.
    func whenDrawn(_ id: String, _ landed: @escaping () -> Void) {
        awaited = (id, Date().addingTimeInterval(1), landed)
    }

    fileprivate func laidOut(_ id: String) {
        guard let waiting = awaited, waiting.id == id else { return }
        awaited = nil
        guard waiting.until > Date() else { return }
        // The rest of the board is still being laid out.
        DispatchQueue.main.async(execute: waiting.landed)
    }

    func note(_ view: NSView, as id: String) { views[id] = Weak(view: view) }

    func forget(_ view: NSView, as id: String) {
        if views[id]?.view === view { views[id] = nil }
    }

    /// The card's frame on the board, top left first.
    func frame(_ id: String) -> CGRect? {
        guard let view = views[id]?.view, view.window != nil, let ground else { return nil }
        return ground.convert(view.bounds, from: view)
    }

    func frames(_ ids: [String]) -> [String: CGRect] {
        Dictionary(ids.compactMap { id in frame(id).map { (id, $0) } },
                   uniquingKeysWith: { a, _ in a })
    }

    /// Bring the card into its column's view. `above` is what stands pinned
    /// over the top of the scroll.
    func show(_ id: String, above: CGFloat) {
        awaited = nil
        guard let view = views[id]?.view else { return }
        view.scrollToVisible(NSRect(x: 0, y: -8 - above, width: view.bounds.width,
                                    height: view.bounds.height + 16 + above))
    }
}

/// The mark a card leaves in `BoardSpots`; it draws nothing and takes no press.
struct BoardSpot: NSViewRepresentable {
    let spots: BoardSpots
    /// The card, or nil for the board's own ground.
    let id: String?

    func makeNSView(context: Context) -> Mark {
        let mark = Mark()
        mark.set(spots, id)
        return mark
    }

    func updateNSView(_ mark: Mark, context: Context) { mark.set(spots, id) }

    static func dismantleNSView(_ mark: Mark, coordinator: ()) { mark.leave() }

    @MainActor
    final class Mark: NSView {
        private var spots: BoardSpots?
        private var id: String?

        override var isFlipped: Bool { true }
        override func hitTest(_ point: NSPoint) -> NSView? { nil }

        func set(_ spots: BoardSpots, _ id: String?) {
            if self.spots === spots, self.id == id { return }
            leave()
            self.spots = spots
            self.id = id
            if let id { spots.note(self, as: id) } else { spots.ground = self }
        }

        override func layout() {
            super.layout()
            if let id { spots?.laidOut(id) }
        }

        func leave() {
            if let id { spots?.forget(self, as: id) }
        }
    }
}

/// Puts the quick look beside its card: under it, over it where there is no
/// room below, and always inside the board.
struct BoardLookPlace: Layout {
    let card: CGRect
    static let gap: CGFloat = 8
    static let width: CGFloat = 320

    static func origin(card: CGRect, size: CGSize, in room: CGSize) -> CGPoint {
        let below = card.maxY + gap
        let y = below + size.height <= room.height ? below : card.minY - gap - size.height
        return CGPoint(x: min(max(gap, card.minX), max(gap, room.width - size.width - gap)),
                       y: min(max(gap, y), max(gap, room.height - size.height - gap)))
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        proposal.replacingUnspecifiedDimensions()
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews,
                       cache: inout ()) {
        for view in subviews {
            let size = view.sizeThatFits(ProposedViewSize(
                width: min(Self.width, bounds.width - Self.gap * 2), height: nil))
            let at = Self.origin(card: card, size: size, in: bounds.size)
            view.place(at: CGPoint(x: bounds.minX + at.x, y: bounds.minY + at.y),
                       anchor: .topLeading, proposal: ProposedViewSize(size))
        }
    }
}

/// A look at one card without opening it. It counts nothing as read.
struct BoardQuickLook: View {
    let card: BoardCard
    let facts: BoardTileFacts
    let column: BoardColumn

    /// The most of a summary it shows.
    static let summaryLines = 6

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 16, style: .continuous)
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 8) {
                if !facts.faceSlug.isEmpty {
                    LookFace(slug: facts.faceSlug, state: facts.lookState, size: 28)
                        .accessibilityHidden(true)
                }
                VStack(alignment: .leading, spacing: 1) {
                    Text(card.title.isEmpty ? "untitled" : card.title)
                        .lookFont(.body, .semibold)
                        .foregroundStyle(Look.text)
                        .lineLimit(3)
                        .fixedSize(horizontal: false, vertical: true)
                    Text([card.project, column.title, card.scoreWords]
                        .filter { !$0.isEmpty }.joined(separator: " \u{00B7} "))
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .lineLimit(1)
                        .truncationMode(.middle)
                }
            }
            Text(facts.reading.headline)
                .lookFont(.body, .semibold)
                .foregroundStyle(facts.reading.tone == .needsYou ? Look.needsYou : Look.text)
                .fixedSize(horizontal: false, vertical: true)
            if let progress = facts.reading.progress {
                LookProgressBar(value: progress, spoken: facts.reading.timeLeft)
            }
            if !card.summary.isEmpty {
                Text(card.summary)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .lineLimit(Self.summaryLines)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack(spacing: 6) {
                hint(BoardKeys.glyph(.open), "open")
                if facts.canJump { hint(BoardKeys.glyph(.jump), "jump to terminal") }
                hint(BoardKeys.glyph(.look), "close")
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .lookGlass(in: shape)
        .allowsHitTesting(false)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Quick look")
    }

    private func hint(_ key: String, _ word: String) -> some View {
        HStack(spacing: 4) {
            LookKeys(key)
            Text(word)
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
                .fixedSize()
        }
    }
}

/// The board's search, with its filters as labels inside it and their list
/// behind the button at its end.
struct BoardSearchField: View {
    let client: DaemonClient
    @ObservedObject var board: BoardState
    /// `NeedsYou.count`.
    let needs: Int
    var focusRequest = 0
    var startsTyping = false
    let onFocus: (Bool) -> Void

    var body: some View {
        let all = board.searchTokens(cards: client.snapshot.board.cards)
        LookSearchField(
            prompt: "Search cards",
            text: Binding(
                get: { BoardSearchTokens.text(board.query) },
                // The field writes back what it shows as it takes the caret:
                // that is no new search, and must not drop a named card.
                set: { if $0 != BoardSearchTokens.text(board.query) { board.query = $0 } }),
            tokens: Binding(
                get: {
                    all.map { LookSearchToken(id: $0.id, words: $0.words,
                                              needsYou: $0.kind == .facet(.needsYou, "needs_you"),
                                              removable: true) }
                },
                set: { left in
                    let removed = BoardSearchTokens.removed(all, left: Set(left.map(\.id)))
                    for token in removed { board.remove(token) }
                }),
            key: WindowCommands.glyph(.searchView), focusRequest: focusRequest,
            filter: AnyView(BoardFilterItems(client: client, board: board, needs: needs)),
            filterHint: "Narrow the board by project or goal, who added a card, its kind, "
                + "area or assistant, or whether it needs you",
            startsTyping: startsTyping, onFocus: onFocus)
    }
}

/// The filters: what needs you, the projects, a goal, the kind, the area, the
/// assistant and who added a card.
struct BoardFilterItems: View {
    let client: DaemonClient
    @ObservedObject var board: BoardState
    let needs: Int

    var body: some View {
        let shown = client.snapshot.board
        facet(.needsYou, "needs_you", needs > 0 ? "Needs you \u{00B7} \(needs)" : "Needs you")
        Section("Project") {
            ForEach(shown.projects.map(\.name), id: \.self) { name in
                Toggle(name.isEmpty ? "Other" : name, isOn: Binding(
                    get: { board.projectFilter.contains(name) },
                    set: { _ in board.filterProject(name) }))
            }
        }
        Divider()
        let goals = shown.cards.filter { $0.kind == "goal" }
        if !goals.isEmpty {
            Menu("Goal") {
                ForEach(goals) { goal in
                    Toggle(goal.title.isEmpty ? "Goal" : goal.title, isOn: Binding(
                        get: { board.goalFilter == goal.id },
                        set: { _ in board.setGoal(goal.id) }))
                }
            }
        }
        Menu("Kind") {
            ForEach(BoardFacets.kinds, id: \.self) {
                facet(.kind, $0, BoardFacets.chipLabel(.kind, $0))
            }
        }
        Menu("Area") {
            ForEach(BoardFacets.areaSlugs, id: \.self) { facet(.area, $0, Areas.name($0)) }
        }
        if !shown.tools.isEmpty {
            Menu("Assistant") {
                ForEach(shown.tools, id: \.self) {
                    facet(.tool, $0, BoardFacets.chipLabel(.tool, $0))
                }
            }
        }
        // Only where the Mac says who added a card.
        if shown.cardSourceSupported {
            Menu("Added by") {
                ForEach(BoardFacets.sources, id: \.self) {
                    facet(.source, $0, BoardFacets.sourceName($0))
                }
            }
        }
        if board.searching {
            Divider()
            Button("Clear filters") { board.clearSearch() }
                .clickable()
        }
    }

    private func facet(_ facet: BoardFacets.Facet, _ value: String, _ title: String) -> some View {
        Toggle(title, isOn: Binding(get: { board.facets.has(facet: facet, value: value) },
                                    set: { _ in board.toggleFacet(facet, value) }))
    }
}
