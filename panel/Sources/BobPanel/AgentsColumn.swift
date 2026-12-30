import AppKit
import SwiftUI

/// **The list of agents beside the Chief Agent**
/// (`docs/panel-window-contract.md`, *The list beside the Chief Agent*): the
/// ones that wait for the person first, as tiles or as short rows. It stands
/// on his own page, under the queue and in the column's one scroll. The rules
/// are `AgentOrder`'s; nothing in it moves while somebody aims at it
/// (`OrderHold`).

/// What the list keeps for the window's life and not in the view, which goes
/// whenever the column turns to his chat.
@MainActor
final class AgentsColumnState: ObservableObject {
    static let shared = AgentsColumnState()
    /// The folding groups a person opened.
    @Published var open: Set<AgentGroup> = []
    /// The one project shown, `""` for all.
    @Published var project = ""
    /// The cards this list pressed Restart on: only theirs say a refusal.
    @Published var restarted: Set<String> = []
    /// What became of a Restart that had nothing to do, by card.
    @Published var notes: [String: String] = [:]
}

/// A tile's words: the column's selectable text (`ColumnText`). A plain press
/// on them presses the tile; selecting them or opening a link does not.
struct AgentWords: View {
    /// One subject for every press in the list, so a newer one drops a press
    /// still waiting (`ColumnPress.settle`).
    static let pressSubject = "agent-tile"

    let text: String
    let size: CGFloat
    var weight: NSFont.Weight = .regular
    let color: LookColor
    var lines = 1
    let onPress: () -> Void
    @Environment(\.self) private var environment

    var body: some View {
        ColumnText(text: text, size: size, weight: weight, color: color.color(in: environment),
                   face: .prose, lineLimit: lines, onPress: onPress,
                   pressSubject: Self.pressSubject)
    }
}

/// The age, waking only when its words can change.
private struct AgentAge: View {
    let since: Double
    let ticking: Bool

    var body: some View {
        if ticking {
            TimelineView(DashboardAgeClock(since: since)) { context in
                age(now: context.date.timeIntervalSince1970)
            }
        } else {
            age(now: Date().timeIntervalSince1970)
        }
    }

    private func age(now: Double) -> some View {
        Text(FleetAge.text(startedAt: since, now: now))
            .lookFont(.fine)
            .monospacedDigit()
            .foregroundStyle(Look.muted)
            .lineLimit(1)
            .fixedSize()
    }
}

/// How full the context is: a small ring and its number, at
/// `ProcessRow.ctxColor`'s limits.
private struct AgentContextRing: View {
    let percent: Int
    let over: Bool

    private var ink: LookColor {
        if over || percent >= 85 { return Look.danger }
        return percent >= 75 ? Look.warning : Look.muted
    }

    var body: some View {
        HStack(spacing: 5) {
            ZStack {
                Circle().stroke(Look.track, lineWidth: 2)
                Circle().trim(from: 0, to: min(1, Double(percent) / 100))
                    .stroke(ink, style: StrokeStyle(lineWidth: 2, lineCap: .round))
                    .rotationEffect(.degrees(-90))
            }
            .frame(width: 11, height: 11)
            Text("\(percent)%")
                .lookFont(.fine)
                .monospacedDigit()
                .foregroundStyle(ink)
        }
        .fixedSize()
    }
}

/// One agent, as a tile or a row. Its one button is the ground **behind** the
/// words, since text inside a button cannot be selected: the words press it
/// themselves and everything else drawn lets the click through. The icons and
/// Restart lie over it, each its own stop for the keyboard.
struct AgentTileView: View, Equatable {
    let tile: AgentTile
    var look: AgentsLook = .tiles
    var ticking = true
    /// Restart is pressed and can still be taken back.
    var restarting = false
    /// Why the last press on it did nothing.
    var refusal = ""
    var onVerb: (AgentVerb) -> Void = { _ in }
    var onPutAway: () -> Void = {}
    /// The keyboard's arrows: the next or the one before.
    var onArrow: (Int) -> Void = { _ in }
    var focus: FocusState<String?>.Binding?
    @State private var hover = false

    /// The closures are left out, as `ProcessRow` leaves them.
    static func == (a: AgentTileView, b: AgentTileView) -> Bool {
        a.tile == b.tile && a.look == b.look && a.ticking == b.ticking
            && a.restarting == b.restarting && a.refusal == b.refusal
    }

    private var focused: Bool { focus?.wrappedValue == tile.id }
    private var shape: RoundedRectangle {
        RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Group {
                if look == .tiles { tileFace } else { rowFace }
            }
            // The button says the agent once: its words are not read again.
            .accessibilityHidden(true)
            if !refusal.isEmpty { LookRefused(words: refusal, dismiss: onPutAway) }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, look == .tiles ? 9 : 5)
        .frame(maxWidth: .infinity, maxHeight: look == .tiles ? .infinity : nil,
               alignment: .topLeading)
        .background { ground }
        .overlay(alignment: look == .tiles ? .topTrailing : .trailing) { icons }
        .onHover { hover = $0 }
        .contextMenu { menu }
    }

    /// A press that is not on the words: newer than one still waiting on them.
    private func press(_ verb: AgentVerb) {
        ColumnPress.settle([AgentWords.pressSubject])
        onVerb(verb)
    }

    @ViewBuilder
    private var menu: some View {
        ForEach(AgentVerb.offered(tile), id: \.self) { verb in
            Button(verb.title) { press(verb) }
        }
    }

    private var ground: some View {
        let button = Button { press(.open) } label: {
            ZStack(alignment: .leading) {
                shape.fill(look == .rows && !tile.waits && !hover ? AnyShapeStyle(Color.clear)
                           : AnyShapeStyle(Look.card))
                if tile.waits {
                    LookNeedsWash().clipShape(shape)
                    Capsule().fill(Look.needsFill).frame(width: 3).padding(.vertical, 8)
                }
            }
            .contentShape(shape)
        }
        .buttonStyle(LookBareStyle(shape: shape))
        .reportsKeyboardFocus { press(.open) }
        .onKeyPress(.space) { .handled }
        .onKeyPress(keys: [.upArrow, .leftArrow]) { _ in onArrow(-1); return .handled }
        .onKeyPress(keys: [.downArrow, .rightArrow]) { _ in onArrow(1); return .handled }
        .lookContrastEdge(shape)
        .help(tile.help)
        .accessibilityLabel(spoken)
        .accessibilityValue(AgentOrder.spokenValue(tile))
        .accessibilityActions { menu }
        return Group {
            if let focus { button.focused(focus, equals: tile.id) } else { button }
        }
    }

    private var spoken: String {
        ([tile.name, tile.word, refusal] + tile.help.split(separator: "\n").map(String.init))
            .filter { !$0.isEmpty }.joined(separator: ", ")
    }

    private var portraitState: LookFace.State {
        switch tile.mark {
        case .failed: return .failed
        case .waiting: return .needsYou
        case .working: return .working
        case .idle, nil: return .quiet
        }
    }

    private func portrait(_ size: CGFloat) -> some View {
        LookFace(slug: tile.face.isEmpty ? tile.name.lowercased() : tile.face,
                 state: portraitState, size: size)
            .allowsHitTesting(false)
    }

    private func words(_ text: String, _ size: CGFloat, _ color: LookColor,
                       weight: NSFont.Weight = .regular, lines: Int = 1) -> some View {
        AgentWords(text: text, size: size, weight: weight, color: color, lines: lines,
                   onPress: { onVerb(.open) })
    }

    private var stateWord: some View {
        HStack(spacing: 3) {
            if let mark = tile.mark { StateMarkView(mark: mark, size: 10) }
            Text(tile.word)
                .lookFont(.fine, .semibold)
                .foregroundStyle(tile.mark.map(StateMarkView.colour) ?? Theme.faint)
                .lineLimit(1)
        }
        .fixedSize()
        .allowsHitTesting(false)
    }

    /// What it works on; a Lead's stands at the tile's foot.
    @ViewBuilder
    private func task(lines: Int) -> some View {
        if let since = tile.restingSince {
            if ticking {
                TimelineView(.periodic(from: .now, by: 5)) { context in
                    words(AgentOrder.rowlessWords(
                        openedAt: since, asOf: context.date.timeIntervalSince1970),
                          12, Look.muted)
                }
            } else {
                words(AgentOrder.rowlessWords(
                    openedAt: since, asOf: Date().timeIntervalSince1970), 12, Look.muted)
            }
        } else if !tile.title.isEmpty {
            words(tile.title, 12, tile.quiet ? Look.muted : Look.text, lines: lines)
        }
    }

    // MARK: - a tile

    private var tileFace: some View {
        VStack(alignment: .leading, spacing: 5) {
            if tile.waits {
                HStack(spacing: 6) {
                    Image(systemName: "hand.raised.fill")
                        .lookFont(.fine)
                        .foregroundStyle(Look.needsYou)
                        .allowsHitTesting(false)
                    words(tile.ask, 12, Look.needsYou, weight: .semibold)
                }
            }
            HStack(alignment: .top, spacing: 9) {
                portrait(28)
                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 6) {
                        words(tile.name, 13, Look.text, weight: .semibold)
                        stateWord
                    }
                    if tile.lead {
                        if !tile.place.isEmpty { words(tile.place, 12, Look.muted) }
                    } else {
                        task(lines: tile.quiet ? 1 : 2)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            if !tile.detail.isEmpty {
                words(tile.detail, 11, tile.handoff || tile.gone ? Look.warning : Look.muted,
                      lines: 2)
            }
            if tile.lead { task(lines: 2) }
            Spacer(minLength: 0)
            HStack(spacing: 8) {
                if !tile.lead, !tile.place.isEmpty { words(tile.place, 11, Look.muted) }
                Spacer(minLength: 0)
                if let since = tile.ageSince {
                    AgentAge(since: since, ticking: ticking).allowsHitTesting(false)
                }
                if let ctx = tile.ctx {
                    AgentContextRing(percent: ctx, over: tile.ctxOver).allowsHitTesting(false)
                }
            }
            if tile.gone { restart }
        }
    }

    // MARK: - a row

    private var rowFace: some View {
        HStack(spacing: 9) {
            portrait(24)
            VStack(alignment: .leading, spacing: 1) {
                HStack(spacing: 6) {
                    words(tile.name, 13, Look.text, weight: .semibold)
                    stateWord
                }
                if tile.waits {
                    words(tile.ask, 12, Look.needsYou)
                } else if tile.gone || tile.handoff {
                    words(tile.detail, 12, Look.warning)
                } else {
                    task(lines: 1)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if tile.gone { restart }
            if let since = tile.ageSince {
                AgentAge(since: since, ticking: ticking).allowsHitTesting(false)
            }
            if let ctx = tile.ctx {
                AgentContextRing(percent: ctx, over: tile.ctxOver).allowsHitTesting(false)
            }
            // The icons' slots.
            ForEach(iconVerbs, id: \.self) { _ in
                Color.clear.frame(width: Self.icon, height: Self.icon).allowsHitTesting(false)
            }
        }
        .frame(minHeight: 28)
    }

    // MARK: - over the button

    private static let icon: CGFloat = 24

    private var iconVerbs: [AgentVerb] {
        AgentVerb.offered(tile).filter { $0 == .card || $0 == .jump }.reversed()
    }

    /// The card and the terminal. A row keeps them; a tile shows them under
    /// the pointer or the keyboard, and its menu always has both.
    @ViewBuilder
    private var icons: some View {
        if look == .rows || hover || focused {
            HStack(spacing: 0) {
                ForEach(iconVerbs, id: \.self) { verb in
                    Button { press(verb) } label: {
                        Image(systemName: verb == .card ? "doc.text" : "arrow.up.forward.square")
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .frame(width: Self.icon, height: Self.icon)
                    }
                    .buttonStyle(LookBareStyle(shape: Circle()))
                    .reportsKeyboardFocus()
                    .accessibilityLabel(verb.title)
                }
            }
            .background {
                if look == .tiles { Capsule().fill(Look.raised) }
            }
            .padding(look == .tiles ? 6 : 8)
        }
    }

    @ViewBuilder
    private var restart: some View {
        if restarting {
            Text("Restarting\u{2026}").lookFont(.detail).foregroundStyle(Look.muted).fixedSize()
        } else {
            LookVerbButton(verb: LookVerb(id: "restart", title: AgentVerb.restart.title,
                                          symbol: "arrow.clockwise", role: .quiet,
                                          action: { press(.restart) }))
                .fixedSize()
        }
    }
}

/// Tiles in one or two columns, a line's tiles equally tall. A layout and not
/// stacks of pairs, so a tile that changes its place is still the same tile.
private struct AgentGrid: Layout {
    var columns: Int
    var spacing: CGFloat = 8

    private func lines(_ width: CGFloat, _ subviews: Subviews) -> (CGFloat, [CGFloat]) {
        let one = max(0, (width - spacing * CGFloat(columns - 1)) / CGFloat(columns))
        let heights = subviews.map {
            $0.sizeThatFits(ProposedViewSize(width: one, height: nil)).height
        }
        return (one, stride(from: 0, to: heights.count, by: columns).map {
            heights[$0..<min($0 + columns, heights.count)].max() ?? 0
        })
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        let width = proposal.replacingUnspecifiedDimensions().width
        let lines = lines(width, subviews).1
        return CGSize(width: width, height: lines.reduce(0, +)
            + spacing * CGFloat(max(0, lines.count - 1)))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews,
                       cache: inout ()) {
        let (one, lines) = lines(bounds.width, subviews)
        var y = bounds.minY
        for (index, height) in lines.enumerated() {
            for column in 0..<columns where index * columns + column < subviews.count {
                subviews[index * columns + column].place(
                    at: CGPoint(x: bounds.minX + CGFloat(column) * (one + spacing), y: y),
                    proposal: ProposedViewSize(width: one, height: height))
            }
            y += height + spacing
        }
    }
}

struct AgentsColumn: View {
    static let twoColumnsFrom: CGFloat = 380

    @ObservedObject var client: DaemonClient
    @ObservedObject var board: BoardState
    let needs: NeedsYou
    let sessionCards: [String: BoardCard]
    /// The words of the last refused press, by session id.
    var refusals: [String: String] = [:]
    var width: CGFloat
    /// The column lies over the page: rows, whatever is saved.
    var overlay = false
    /// What the middle draws of him (for the count).
    var middle = ChiefPlacement.Middle.chat
    let onOpen: (AgentTile) -> Void
    /// By session id.
    let onShowCard: (String) -> Void
    let onJump: (String) -> Void
    var onPutAway: (String) -> Void = { _ in }
    var onNewTerminal: (() -> Void)?
    @ObservedObject var state: AgentsColumnState = .shared
    @ObservedObject var presses: LookPresses = .shared

    @State private var saved = PanelPlacement.agentsLook()
    /// A choice made in the overlay, which saves nothing.
    @State private var overlayLook = AgentsLook.rows
    @State private var order = OrderHold<String>()
    @FocusState private var focus: String?

    private var snapshot: Snapshot { client.snapshot }
    private var look: AgentsLook { overlay ? overlayLook : saved }

    private var all: [AgentOrder.Section] {
        AgentOrder.groups(snapshot: snapshot, sessionCards: sessionCards, needs: needs)
    }

    static func restartId(_ card: String) -> String { "card:\(card):start" }

    var body: some View {
        let all = all
        let only = AgentOrder.only(state.project, of: all)
        let live = AgentOrder.order(only.sections)
        var held = order
        held.update(live)
        let sections = AgentOrder.arranged(only.sections, held.drawn)
        return VStack(alignment: .leading, spacing: 10) {
            head(live: AgentOrder.live(only.sections))
            if !state.project.isEmpty { filterLine(outside: only.waitOutside) }
            if client.link == .connecting, all.isEmpty {
                LookLoading("Connecting to Dark Army\u{2026}").padding(.vertical, 12)
            } else if all.isEmpty {
                LookEmptyPage(
                    symbol: "person.2", title: "No agents running",
                    detail: "Start a card on the board, or open a terminal in a project.",
                    verb: onNewTerminal.map {
                        LookVerb(id: "new_terminal",
                                 title: LookWords.newTerminal, symbol: "plus", role: .quiet,
                                 key: WindowCommands.glyph(.newTerminal), action: $0)
                    })
                    .padding(.vertical, 24)
            } else if sections.isEmpty {
                Text("No agent works in \(state.project) now.")
                    .lookFont(.body)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.vertical, 12)
            } else {
                ForEach(sections) { section in
                    groupHead(section)
                    tiles(AgentOrder.drawn(section, open: state.open), in: sections)
                }
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .contentShape(Rectangle())
        .modifier(HoldsOrder(order: $order, live: live, undo: holdsMine))
        .onAppear { trackShown(all) }
        .onChange(of: overlay) { _, _ in overlayLook = .rows }
    }

    /// `LookPresses` holds a Restart made here.
    private var holdsMine: Bool {
        presses.current.map { press in
            state.restarted.contains { Self.restartId($0) == press.id }
        } ?? false
    }

    // MARK: - the head

    private func head(live: Int) -> some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 8) { title(live); Spacer(minLength: 0); choices }
            VStack(alignment: .leading, spacing: 6) { title(live); choices }
        }
    }

    private func title(_ live: Int) -> some View {
        HStack(spacing: 6) {
            Text("Agents").lookFont(.strong).foregroundStyle(Look.text)
            if client.link != .connecting {
                Text("\(live) live").lookFont(.body).foregroundStyle(Look.muted)
            }
        }
        .lineLimit(1)
        .fixedSize()
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }

    private var choices: some View {
        HStack(spacing: 6) {
            LookSegments(items: [(AgentsLook.tiles.rawValue, "Tiles"),
                                 (AgentsLook.rows.rawValue, "Rows")],
                         choice: Binding(get: { look.rawValue }, set: { choose($0) }))
            Menu {
                Picker("Show agents of", selection: $state.project) {
                    Text("All projects").tag("")
                    ForEach(projects, id: \.self) { Text($0).tag($0) }
                }
                .pickerStyle(.inline)
            } label: {
                Image(systemName: state.project.isEmpty
                      ? "line.3.horizontal.decrease" : "line.3.horizontal.decrease.circle.fill")
                    .lookFont(.body)
                    .foregroundStyle(state.project.isEmpty ? Look.muted : Look.accent)
                    .frame(width: 26, height: 26)
                    .contentShape(Rectangle())
            }
            .menuStyle(.button)
            .buttonStyle(.plain)
            .menuIndicator(.hidden)
            .fixedSize()
            .clickable()
            .accessibilityLabel("Show one project's agents")
            .accessibilityValue(state.project.isEmpty ? "All projects" : state.project)
        }
    }

    private func choose(_ raw: String) {
        let look = AgentsLook(rawValue: raw) ?? .tiles
        if overlay {
            overlayLook = look
        } else {
            saved = look
            PanelPlacement.saveAgentsLook(look)
        }
    }

    private var projects: [String] {
        let known = snapshot.board.projects.map(\.name)
        return state.project.isEmpty || known.contains(state.project)
            ? known : known + [state.project]
    }

    private func filterLine(outside: Int) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            VStack(alignment: .leading, spacing: 1) {
                Text("Only \(state.project)").foregroundStyle(Look.text)
                if outside > 0 {
                    Text(AgentOrder.outsideWords(outside)).foregroundStyle(Look.needsYou)
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            LookVerbButton(verb: LookVerb(id: "clear", title: "Clear", role: .plain,
                                          spoken: "Show all projects",
                                          action: { state.project = "" }))
                .fixedSize()
        }
        .lookFont(.detail)
    }

    // MARK: - the groups

    private func groupHead(_ section: AgentOrder.Section) -> some View {
        let open = !section.group.folds || state.open.contains(section.group)
        let words = HStack(spacing: 6) {
            if section.group.folds {
                Image(systemName: open ? "chevron.down" : "chevron.right")
                    .lookFont(.fine, .semibold)
                    .accessibilityHidden(true)
            }
            Text(section.group.title)
            Text("\(section.tiles.count)").monospacedDigit()
            Spacer(minLength: 0)
        }
        .lookFont(.detail, .semibold)
        .foregroundStyle(section.group == .needsYou ? Look.needsYou : Look.muted)
        .frame(minHeight: 22)
        .contentShape(Rectangle())
        return Group {
            if section.group.folds {
                Button { toggle(section.group) } label: { words }
                    .buttonStyle(.plain)
                    .clickable()
                    .reportsKeyboardFocus()
                    .accessibilityLabel("\(section.group.title), \(section.tiles.count)")
                    .accessibilityValue(open ? "open" : "closed")
            } else {
                words
                    .accessibilityElement(children: .combine)
                    .accessibilityAddTraits(.isHeader)
            }
        }
    }

    private func toggle(_ group: AgentGroup) {
        ColumnPress.settle([AgentWords.pressSubject])
        PanelAnalytics.track("chief_team_pressed", ["target": "band_\(group.rawValue)"])
        if state.open.remove(group) == nil { state.open.insert(group) }
    }

    private func tiles(_ tiles: [AgentTile], in sections: [AgentOrder.Section]) -> some View {
        AgentGrid(columns: look == .tiles && width >= Self.twoColumnsFrom ? 2 : 1,
                  spacing: look == .tiles ? 8 : 2) {
            ForEach(tiles) { tile in
                AgentTileView(
                    tile: tile, look: look, ticking: client.visible,
                    restarting: tile.gone && holdsMine
                        && presses.current?.id == Self.restartId(tile.cardId),
                    refusal: refusal(tile),
                    onVerb: { press($0, tile) },
                    onPutAway: { putAway(tile) },
                    onArrow: { step in
                        let ids = sections.flatMap { AgentOrder.drawn($0, open: state.open) }
                            .map(\.id)
                        focus = Self.next(tile.id, by: step, in: ids)
                    },
                    focus: $focus)
                    .equatable()
            }
        }
    }

    static func next(_ id: String, by step: Int, in ids: [String]) -> String? {
        guard let at = ids.firstIndex(of: id) else { return ids.first }
        return ids[min(max(at + step, 0), ids.count - 1)]
    }

    // MARK: - presses

    func refusal(_ tile: AgentTile) -> String {
        if !tile.cardId.isEmpty, state.restarted.contains(tile.cardId) {
            if let note = state.notes[tile.cardId], !note.isEmpty { return note }
            if let said = board.refusals[tile.cardId], !said.isEmpty { return said }
        }
        return tile.sessionId.isEmpty ? "" : refusals[tile.sessionId] ?? ""
    }

    func putAway(_ tile: AgentTile) {
        if state.restarted.contains(tile.cardId) { forget(tile.cardId) }
        if !tile.sessionId.isEmpty { onPutAway(tile.sessionId) }
    }

    private func forget(_ card: String) {
        state.restarted.remove(card)
        state.notes[card] = nil
        if board.refusals[card]?.isEmpty == false { board.refusals[card] = "" }
    }

    private func press(_ verb: AgentVerb, _ tile: AgentTile) {
        let target: String
        switch verb {
        case .open: target = AgentPress.analytics(tile)
        case .jump: target = "terminal_jump"
        case .card: target = "card_window"
        case .restart: target = "card_restart"
        }
        PanelAnalytics.track("chief_team_pressed", ["target": target])
        switch verb {
        case .open: onOpen(tile)
        case .jump: onJump(tile.sessionId)
        case .card: onShowCard(tile.sessionId)
        case .restart: restart(tile)
        }
    }

    /// Held five seconds with Undo; then the card is read again, and only one
    /// that still has nobody on it is started.
    func restart(_ tile: AgentTile) {
        let card = tile.cardId
        let who = tile.sessionId.isEmpty ? tile.title : tile.name
        forget(card)
        state.restarted.insert(card)
        presses.press(id: Self.restartId(card), words: "Restarting \(who)",
                      counts: .start, onDrop: { [state] in state.restarted.remove(card) }) {
            [client, board, state] in
            let now = client.snapshot
            guard let card = now.board.cards.first(where: { $0.id == card }),
                  AgentOrder.isGone(card, in: now, sessionCards: now.board.cardsBySession())
            else {
                state.notes[card] = "\(who) is back"
                return
            }
            board.startCard(card, client: client)
        }
    }

    /// The count, once each time the list takes the column.
    private func trackShown(_ sections: [AgentOrder.Section]) {
        func count(_ group: AgentGroup) -> Int {
            min(50, sections.first { $0.group == group }?.tiles.count ?? 0)
        }
        PanelAnalytics.track("chief_team_shown", [
            "middle": middle == .queue ? "queue" : middle == .chat ? "chat" : "terminal",
            "waiting": LeadTabs.anyWaiting(snapshot: snapshot),
            "needs_you": count(.needsYou), "on_cards": count(.cards),
            "others": count(.others), "idle": count(.idle)])
    }
}

/// Keeps the drawn order still while the pointer, a menu opened over the
/// list, a scroll under the pointer or an Undo of its own is on it. The list
/// asks nothing in a dialog, so `question` is never a reason here.
private struct HoldsOrder: ViewModifier {
    @Binding var order: OrderHold<String>
    let live: [OrderHold<String>.Group]
    let undo: Bool

    private func on(_ name: Foundation.Notification.Name) -> NotificationCenter.Publisher {
        NotificationCenter.default.publisher(for: name)
    }

    /// A notice that began while the pointer was on the list is the list's.
    private func began(_ reason: OrderHold<String>.Reason) {
        if order.reasons.contains(.pointer) { order.hold(reason, true) }
    }

    func body(content: Content) -> some View {
        content
            .onHover { order.hold(.pointer, $0) }
            .onReceive(on(NSMenu.didBeginTrackingNotification)) { _ in began(.menu) }
            .onReceive(on(NSMenu.didEndTrackingNotification)) { _ in order.hold(.menu, false) }
            .onReceive(on(NSScrollView.willStartLiveScrollNotification)) { _ in began(.scroll) }
            .onReceive(on(NSScrollView.didEndLiveScrollNotification)) { _ in
                order.hold(.scroll, false)
            }
            .onChange(of: undo, initial: true) { _, now in order.hold(.undo, now) }
            .onChange(of: live, initial: true) { _, now in order.update(now) }
            .onDisappear {
                OrderHold<String>.Reason.allCases.forEach { order.hold($0, false) }
            }
    }
}
