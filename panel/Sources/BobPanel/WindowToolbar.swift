import SwiftUI

/// What one place puts in the toolbar. A place fills this in
/// `PanelView.placeBar(for:)`; no page draws its own title row.
struct PlaceBar {
    var title: String
    var detail: String = ""
    var search: Search = .find
    var segments: [(id: String, title: String)] = []
    var segment: Binding<String>? = nil
    /// The segments' hover texts, by id.
    var hints: [String: String] = [:]
    /// Moving words after the detail (an agent's state).
    var after: AnyView? = nil
    /// Under this width the page draws the segments and buttons itself, and
    /// from it search is an icon, so they fit; 0 always draws them here.
    var ownRowBelow: CGFloat = 0
    /// Told whether they are drawn here.
    var onHolds: ((Bool) -> Void)? = nil
    var buttons: [LookBarButton] = []
    /// How old the page's read is, after the detail.
    var freshness: (readAt: Date?, loading: Bool, failed: Bool)? = nil
    /// A choice the page has no room for, in the bar.
    var menu: PlaceMenu? = nil

    /// What the search field writes: the board's query, a page's own search,
    /// or nothing (the field then opens Find anything).
    enum Search { case board, page(PageSearch), find }
}

struct PlaceMenu {
    let title: String
    let symbol: String
    var rows: [(id: String, title: String, on: Bool)]
    var note = ""
    /// Further groups under `rows`, each behind a divider, under its title
    /// where it has one.
    var parts: [(title: String, rows: [(id: String, title: String, on: Bool)])] = []
    /// Its icon alone in a narrow bar, named by its title for VoiceOver.
    var shrinks = false
    let pick: (String) -> Void
}

/// The words after the detail; one leaf that ticks every 5 seconds.
struct PlaceFreshness: View {
    let readAt: Date?
    let loading: Bool
    let failed: Bool

    static func words(readAt: Date?, loading: Bool, failed: Bool, now: Date) -> String {
        if loading { return "reading" }
        if failed { return "could not refresh" }
        return PageFreshness.words(readAt: readAt, loading: false, now: now)
    }

    var body: some View {
        TimelineView(.periodic(from: .now, by: 5)) { context in
            let words = Self.words(readAt: readAt, loading: loading, failed: failed,
                                   now: context.date)
            if !words.isEmpty {
                Text("· " + words)
                    .lookFont(.fine)
                    .foregroundStyle(failed && !loading ? Look.warning : Look.muted)
            }
        }
    }
}

/// The page's search field; observes its text.
struct PageSearchField: View {
    @ObservedObject var page: PageSearch
    let focusRequest: Int
    let onFocus: (Bool) -> Void

    var body: some View {
        LookSearchField(prompt: page.prompt, text: $page.text,
                        tokens: $page.tokens,
                        key: WindowCommands.glyph(.searchView),
                        focusRequest: focusRequest, onFocus: onFocus)
    }
}

/// The window's top row: back and forward, where you are, the one coral
/// label, the limits with the small "+", search, New card, the Chief Agent's
/// column and More (`docs/panel-window-contract.md`, *The window's frame*).
struct WindowToolbar: View {
    @ObservedObject var client: DaemonClient
    let bar: PlaceBar
    @ObservedObject var board: BoardState
    let needs: Int
    /// The sidebar is folded: the toolbar is narrow whatever its width.
    let folded: Bool
    let canBack: Bool
    let canForward: Bool
    let columnOpen: Bool
    let columnWaiting: Bool
    let columnHint: String
    var showsNewCard = true
    /// ⌘F steps this; the field takes the caret.
    let searchRequest: Int
    /// Told whether search is an icon, so ⌘F knows where to go.
    var onCompact: (Bool) -> Void = { _ in }
    let onBack: () -> Void
    let onForward: () -> Void
    let onLabel: () -> Void
    let onColumn: () -> Void
    let onNewCard: () -> Void
    let onFind: () -> Void
    let onShortcuts: () -> Void
    let onFlags: () -> Void
    var onManualChecks: () -> Void = {}
    let onSettings: () -> Void
    let onSearchFocus: (Bool) -> Void
    /// Nil draws no "+": nothing can be started.
    let onNewTerminal: (() -> Void)?
    /// The list under the label.
    @Binding var listShown: Bool
    let list: () -> AnyView

    @State private var limitsShown = false
    /// The board's search as a pop-up, where the bar has no room for a field.
    @State private var boardSearchShown = false
    @State private var moreShown = false
    @State private var quietShown = false
    @State private var width: CGFloat = 0

    /// Narrow: search is an icon, one ring stays, and More goes (its items
    /// are all in the menus).
    static func compact(folded: Bool, width: CGFloat) -> Bool {
        folded || (width > 0 && width < WindowLayout.compactToolbarBelow)
    }

    /// The line under the title: what is shown, then how old it is. Every
    /// project says it is live; two are named in the sidebar's order, more
    /// are counted, and a silent picture says when it was taken.
    static func detail(shown: Set<String>, order: [String], link: WindowLink,
                       blocked: Bool = false,
                       locale: Locale = .current, zone: TimeZone = .current) -> String {
        let names = order.filter(shown.contains) + shown.subtracting(order).sorted()
        let projects: String
        switch names.count {
        case 0: projects = "All projects"
        case 1: projects = names[0]
        case 2: projects = "\(names[0]) and \(names[1])"
        default: projects = "\(names.count) projects"
        }
        // Nothing is being read at all (another program holds the port).
        if blocked { return "\(projects) · not connected" }
        if link == .connecting { return projects }
        if case .silent(let since) = link {
            return "\(projects) · as of \(WindowLinkRule.stamp(since, locale: locale, zone: zone))"
        }
        return names.isEmpty ? "\(projects) · live" : projects
    }

    /// The label: coral count, All clear, or as of when. Before the first
    /// picture it says neither.
    static func pill(link: WindowLink, needs: Int,
                     blocked: Bool = false) -> LookPill.Kind {
        if blocked { return .notAnswering("Not connected") }
        if case .silent(let since) = link {
            return .notAnswering("As of \(WindowLinkRule.stamp(since))")
        }
        if link == .connecting { return .connecting }
        return needs > 0 ? .needsYou(needs) : .clear
    }

    static let searchFloor: CGFloat = 170

    private var compact: Bool { Self.compact(folded: folded, width: width) }
    /// The page has taken the segments and the buttons to a row of its own.
    private var pageRow: Bool { bar.ownRowBelow > 0 && (folded || width < bar.ownRowBelow) }
    private var iconSearch: Bool { compact || bar.ownRowBelow > 0 }
    /// A bar carrying a shrinking menu, with no room for it in full: the menu
    /// is its icon and the bar's parts close up.
    private var tight: Bool {
        bar.menu?.shrinks == true
            && (compact || (width > 0 && width < AgentPaneBar.toolbarFits))
    }
    /// Narrower still, that bar drops its segments too: Settings has the
    /// same switch.
    private var segmentsYield: Bool {
        bar.menu?.shrinks == true && width > 0 && width < WindowLayout.menuBarSegmentsFrom
    }

    var body: some View {
        HStack(spacing: 0) {
            navButtons
            LookToolbar(title: bar.title, detail: detail.isEmpty ? nil : detail,
                        after: bar.after ?? bar.freshness.map {
                            AnyView(PlaceFreshness(readAt: $0.readAt, loading: $0.loading,
                                                   failed: $0.failed))
                        },
                        spacing: tight ? 4 : 8) {
                label
                rings
                if let menu = bar.menu { placeMenu(menu) }
                if !iconSearch { search }
                if !pageRow {
                    if !bar.segments.isEmpty, !segmentsYield, let segment = bar.segment {
                        LookSegments(items: bar.segments, choice: segment, hints: bar.hints)
                    }
                    if !bar.buttons.isEmpty { LookBarGroup(bar.buttons) }
                }
                LookBarGroup(tools)
                    .popover(isPresented: $moreShown, arrowEdge: .bottom) { moreList }
                    .background {
                        Color.clear.popover(isPresented: $quietShown, arrowEdge: .bottom) {
                            QuietTimeMenu(client: client) { quietShown = false }
                        }
                    }
                    .background {
                        Color.clear.popover(isPresented: $boardSearchShown, arrowEdge: .bottom) {
                            BoardSearchField(client: client, board: board, needs: needs,
                                             startsTyping: true, onFocus: onSearchFocus)
                                .frame(width: 340)
                                .padding(12)
                        }
                    }
            }
        }
        // Measured on what is offered, not on what the row asks for, so a
        // row too wide for its room is told to turn compact.
        .frame(minWidth: 0, maxWidth: .infinity)
        .frame(height: Look.Size.toolbar)
        .background(WindowDragArea())
        .onChange(of: compact, initial: true) { _, now in onCompact(now) }
        .onChange(of: searchRequest) { _, _ in
            if compact, searchesBoard { boardSearchShown = true }
        }
        // The strip's menu, its rings pressed: a turn later, so the window it
        // opens over is on screen.
        .onReceive(NotificationCenter.default.publisher(for: .panelOpenLimits)) { _ in
            DispatchQueue.main.async { openLimits() }
        }
        .onChange(of: bar.ownRowBelow > 0 ? (pageRow ? 1 : 2) : 0, initial: true) { _, now in
            if now > 0 { bar.onHolds?(now == 2) }
        }
        // Four steps, so a resize redraws the row only as it crosses one.
        .onGeometryChange(for: CGFloat.self) { proxy in
            proxy.size.width < WindowLayout.compactToolbarBelow ? 1
                : proxy.size.width < WindowLayout.menuBarSegmentsFrom
                ? WindowLayout.compactToolbarBelow
                : proxy.size.width < AgentPaneBar.toolbarFits
                ? WindowLayout.menuBarSegmentsFrom : AgentPaneBar.toolbarFits
        } action: { width = $0 }
    }

    private var searchesBoard: Bool {
        if case .board = bar.search { return true }
        return false
    }

    /// The page's line; how many cards match while the board is searched.
    private var detail: String {
        guard searchesBoard else { return bar.detail }
        return BoardSearchTokens.matchLine(board.matchCount, narrowed: board.searching)
            ?? bar.detail
    }

    private var navButtons: some View {
        LookBarGroup([
            LookBarButton(id: "back", symbol: "chevron.left",
                          label: "Back — \(WindowCommands.glyph(.back))",
                          enabled: canBack, action: onBack),
            LookBarButton(id: "forward", symbol: "chevron.right",
                          label: "Forward — \(WindowCommands.glyph(.forward))",
                          enabled: canForward, action: onForward),
        ])
        .padding(.leading, WindowLayout.inset)
    }

    private var label: some View {
        let blocked = !client.context.apiBlocked.isEmpty
        let pill = LookPill(kind: Self.pill(link: client.link, needs: needs, blocked: blocked),
                            chevron: !blocked && !client.link.isSilent && needs > 0,
                            action: onLabel)
        return ViewThatFits(in: .horizontal) {
            LookPillView(pill: pill)
            if compact { LookPillView(pill: pill, short: true) }
        }
            .popover(isPresented: $listShown, arrowEdge: .bottom) { list() }
    }

    @ViewBuilder
    private var rings: some View {
        let all = UsageDialRules.windowRings(UsageDialRules.dials(UsageRow.collect(client)))
        if !all.isEmpty || onNewTerminal != nil {
            Group {
                if compact {
                    ringRow(UsageDialRules.busiest(all, room: 1))
                } else {
                    ViewThatFits(in: .horizontal) {
                        ForEach(Array(UsageDialRules.topBarCandidates(all).enumerated()),
                                id: \.offset) { _, candidate in
                            ringRow(candidate)
                        }
                    }
                }
            }
            // Offered its room before the search field, which gives way
            // down to its own floor: a ring says more than empty field.
            .layoutPriority(0.5)
            .popover(isPresented: $limitsShown, arrowEdge: .bottom) {
                UsageDialRow(client: client, place: .topBar)
                    .padding(12)
                    // Four dials in one row: a second row would lie under
                    // the details of the first.
                    .frame(minWidth: 332)
            }
        }
    }

    private func ringRow(_ candidate: (shown: [UsageDialRules.WindowRing], more: Int))
        -> some View {
        LookRings(rings: candidate.shown, more: candidate.more,
                  openLimits: openLimits, newTerminal: onNewTerminal, tight: tight)
    }

    private func openLimits() {
        let dials = UsageDialRules.dials(UsageRow.collect(client))
        if let dial = dials.first {
            PanelAnalytics.track("usage_dial_opened", [
                "provider": ["claude", "codex", "grok"].contains(dial.provider)
                    ? dial.provider : "other",
                "pinned": true,
                "worst": UsageDialRules.worst(dial).rawValue,
                "where": UsageDialRules.Place.topBar.rawValue,
            ])
        }
        limitsShown = true
    }

    @ViewBuilder
    private var search: some View {
        switch bar.search {
        case .board:
            BoardSearchField(client: client, board: board, needs: needs,
                             focusRequest: searchRequest, onFocus: onSearchFocus)
                .frame(minWidth: Self.searchFloor,
                       maxWidth: board.searching || !board.projectFilter.isEmpty ? 420 : 240)
        case .page(let page):
            PageSearchField(page: page, focusRequest: searchRequest, onFocus: onSearchFocus)
                .frame(minWidth: Self.searchFloor, maxWidth: 240)
        case .find:
            findButton
        }
    }

    private func menuRows(_ rows: [(id: String, title: String, on: Bool)],
                          pick: @escaping (String) -> Void) -> some View {
        ForEach(rows, id: \.id) { row in
            Toggle(row.title, isOn: Binding(get: { row.on },
                                            set: { _ in pick(row.id) }))
        }
    }

    private func placeMenu(_ menu: PlaceMenu) -> some View {
        let shape = Capsule(style: .continuous)
        let small = menu.shrinks && tight
        return Menu {
            menuRows(menu.rows, pick: menu.pick)
            ForEach(Array(menu.parts.enumerated()), id: \.offset) { _, part in
                Divider()
                if !part.title.isEmpty { Text(part.title) }
                menuRows(part.rows, pick: menu.pick)
            }
            if !menu.note.isEmpty { Text(menu.note) }
        } label: {
            HStack(spacing: 6) {
                // Alone, the icon carries the menu's name.
                Image(systemName: menu.symbol)
                    .accessibilityLabel(menu.title)
                    .accessibilityHidden(!small)
                if !small {
                    Text(menu.title).lineLimit(1)
                    Image(systemName: "chevron.down").accessibilityHidden(true)
                }
            }
            .lookFont(.body, .semibold)
            .foregroundStyle(Look.text)
        }
        .menuStyle(.button)
        .buttonStyle(.plain)
        .menuIndicator(.hidden)
        .fixedSize()
        .padding(.horizontal, small ? 9 : 12)
        .frame(height: Look.Size.group)
        .lookGlass(in: shape, interactive: true)
        .clickable()
        // Its icon alone cannot say its name.
        .help(small ? menu.title : "")
    }

    private var findButton: some View {
        let shape = Capsule(style: .continuous)
        return Button(action: onFind) {
            HStack(spacing: 6) {
                Image(systemName: "magnifyingglass").accessibilityHidden(true)
                Text("Search or jump")
                    .lineLimit(1)
                Spacer(minLength: 8)
                LookKeys(WindowCommands.glyph(.searchView))
            }
            .lookFont(.body)
            .foregroundStyle(Look.muted)
            .padding(.leading, 11)
            .padding(.trailing, 6)
            .frame(minWidth: Self.searchFloor, maxWidth: 220, minHeight: Look.Size.group)
            .lookGlass(in: shape, interactive: true)
            .contentShape(shape)
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel("Find anything")
    }

    private var tools: [LookBarButton] {
        var out: [LookBarButton] = []
        if compact, searchesBoard {
            out.append(LookBarButton(id: "search", symbol: "magnifyingglass",
                                     label: "Search cards — \(WindowCommands.glyph(.searchView))",
                                     isOn: board.searching,
                                     action: { boardSearchShown = true }))
        } else if iconSearch {
            out.append(LookBarButton(id: "search", symbol: "magnifyingglass",
                                     label: "Find Anything — \(WindowCommands.glyph(.find))",
                                     action: onFind))
        }
        if showsNewCard {
            out.append(LookBarButton(id: "new_card", symbol: "square.and.pencil",
                                     label: "New Card — \(WindowCommands.glyph(.newCard))",
                                     menu: board.drafts.isEmpty && board.draftNotice.isEmpty ? nil
                                         : { AnyView(BoardDraftsMenu(state: board,
                                                                     newCard: onNewCard)) },
                                     menuWords: BoardDraftWords.heading(board.drafts.count),
                                     menuAsk: $board.draftAsk,
                                     action: onNewCard))
        }
        if searchesBoard, let ship { out.append(ship) }
        let board = client.snapshot.board
        if board.quietTimeWritable {
            out.append(LookBarButton(
                id: "quiet", symbol: "moon",
                label: board.quietTime.line.isEmpty ? "Quiet time" : board.quietTime.line,
                isOn: board.quietTime.state != "off", action: { quietShown = true }))
        }
        out.append(LookBarButton(id: "column", symbol: "sidebar.right",
                                 label: columnHint, isOn: columnOpen,
                                 waiting: columnWaiting && !columnOpen, action: onColumn))
        if !compact {
            out.append(LookBarButton(id: "more", symbol: "ellipsis.circle", label: "More",
                                     action: { moreShown = true }))
        }
        return out
    }

    /// The box: what is merged and not sent out, absent where there is
    /// nothing to send and nothing live.
    private var ship: LookBarButton? {
        let shown = client.snapshot.board
        guard BoardShip.offered(deploy: shown.deploy, live: shown.live,
                                shows: board.showsProject) else { return nil }
        let count = BoardShip.count(shown.deploy, shows: board.showsProject)
        return LookBarButton(id: "ship", symbol: "shippingbox",
                             label: "Ship — \(BoardShip.words(shown.deploy, live: shown.live, shows: board.showsProject))",
                             isOn: board.shipOpen, count: count,
                             action: { board.shipOpen.toggle() })
    }

    private var moreList: some View {
        VStack(alignment: .leading, spacing: 2) {
            moreRow("Keyboard Shortcuts", WindowCommands.glyph(.shortcuts), onShortcuts)
            moreRow("Manual Checks", WindowCommands.glyph(.manualChecks), onManualChecks)
            moreRow("Flags", WindowCommands.glyph(.flags), onFlags)
            moreRow("Settings…", WindowCommands.glyph(.settings), onSettings)
            moreRow("Show Setup Again", "") {
                NotificationCenter.default.post(name: .panelShowSetup, object: nil)
            }
            moreRow("Stop Everything…", "", WindowMenus.postStopAsk)
        }
        .padding(6)
        .frame(width: 240)
    }

    private func moreRow(_ title: String, _ key: String,
                         _ action: @escaping () -> Void) -> some View {
        Button {
            moreShown = false
            action()
        } label: {
            HStack {
                Text(title).lookFont(.body).foregroundStyle(Look.text)
                Spacer(minLength: 12)
                if !key.isEmpty { LookKeys(key) }
            }
            .padding(.horizontal, 8)
            .frame(minHeight: 28)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
    }
}
