import SwiftUI

/// What one place puts in the toolbar. A place fills this in
/// `PanelView.placeBar(for:)`; no page draws its own title row.
struct PlaceBar {
    var title: String
    var detail: String = ""
    var search: Search = .find
    var tokens: [LookSearchToken] = []
    var segments: [(id: String, title: String)] = []
    var segment: Binding<String>? = nil
    var buttons: [LookBarButton] = []

    /// What the search field writes: the board's query, the report search,
    /// or nothing (the field then opens Find anything).
    enum Search { case board, library, find }
}

/// The window's top row: back and forward, where you are, the one coral
/// label, the limits with the small "+", search, New card, the Chief Agent's
/// column and More (`docs/panel-window-contract.md`, *The window's frame*).
struct WindowToolbar: View {
    @ObservedObject var client: DaemonClient
    let bar: PlaceBar
    @ObservedObject var board: BoardState
    @ObservedObject var reports: ReportsPageState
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
    let onSettings: () -> Void
    let onSearchFocus: (Bool) -> Void
    /// Nil draws no "+": nothing can be started.
    let onNewTerminal: (() -> Void)?
    /// The list under the label.
    @Binding var listShown: Bool
    let list: () -> AnyView

    @State private var limitsShown = false
    @State private var moreShown = false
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
                       locale: Locale = .current, zone: TimeZone = .current) -> String {
        let names = order.filter(shown.contains) + shown.subtracting(order).sorted()
        let projects: String
        switch names.count {
        case 0: projects = "All projects"
        case 1: projects = names[0]
        case 2: projects = "\(names[0]) and \(names[1])"
        default: projects = "\(names.count) projects"
        }
        if link == .connecting { return projects }
        if case .silent(let since) = link {
            return "\(projects) · as of \(WindowLinkRule.stamp(since, locale: locale, zone: zone))"
        }
        return names.isEmpty ? "\(projects) · live" : projects
    }

    /// The label: coral count, All clear, or as of when. Before the first
    /// picture it says neither.
    static func pill(link: WindowLink, needs: Int) -> LookPill.Kind {
        if case .silent(let since) = link {
            return .notAnswering("As of \(WindowLinkRule.stamp(since))")
        }
        if link == .connecting { return .connecting }
        return needs > 0 ? .needsYou(needs) : .clear
    }

    static let searchFloor: CGFloat = 170

    private var compact: Bool { Self.compact(folded: folded, width: width) }

    var body: some View {
        HStack(spacing: 0) {
            navButtons
            LookToolbar(title: bar.title, detail: bar.detail.isEmpty ? nil : bar.detail) {
                label
                rings
                if !compact { search }
                if !bar.segments.isEmpty, let segment = bar.segment {
                    LookSegments(items: bar.segments, choice: segment)
                }
                if !bar.buttons.isEmpty { LookBarGroup(bar.buttons) }
                LookBarGroup(tools)
                    .popover(isPresented: $moreShown, arrowEdge: .bottom) { moreList }
            }
        }
        // Measured on what is offered, not on what the row asks for, so a
        // row too wide for its room is told to turn compact.
        .frame(minWidth: 0, maxWidth: .infinity)
        .frame(height: Look.Size.toolbar)
        .background(WindowDragArea())
        .onChange(of: compact, initial: true) { _, now in onCompact(now) }
        .onGeometryChange(for: Bool.self) { proxy in
            proxy.size.width < WindowLayout.compactToolbarBelow
        } action: { narrow in
            width = narrow ? 1 : WindowLayout.compactToolbarBelow
        }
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
        LookPillView(pill: LookPill(kind: Self.pill(link: client.link, needs: needs),
                                    chevron: !client.link.isSilent && needs > 0,
                                    action: onLabel))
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
                    .frame(minWidth: 320)
            }
        }
    }

    private func ringRow(_ candidate: (shown: [UsageDialRules.WindowRing], more: Int))
        -> some View {
        LookRings(rings: candidate.shown, more: candidate.more,
                  openLimits: openLimits, newTerminal: onNewTerminal)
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
            LookSearchField(prompt: "Search cards", text: $board.query,
                            tokens: .constant(bar.tokens),
                            key: WindowCommands.glyph(.searchView),
                            focusRequest: searchRequest, onFocus: onSearchFocus)
                .frame(minWidth: Self.searchFloor, maxWidth: 240)
        case .library:
            LookSearchField(prompt: "Search reports", text: $reports.search,
                            tokens: .constant(bar.tokens),
                            key: WindowCommands.glyph(.searchView),
                            focusRequest: searchRequest, onFocus: onSearchFocus)
                .frame(minWidth: Self.searchFloor, maxWidth: 240)
        case .find:
            findButton
        }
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
        if compact {
            out.append(LookBarButton(id: "search", symbol: "magnifyingglass",
                                     label: "Find Anything — \(WindowCommands.glyph(.find))",
                                     action: onFind))
        }
        if showsNewCard {
            out.append(LookBarButton(id: "new_card", symbol: "square.and.pencil",
                                     label: "New Card — \(WindowCommands.glyph(.newCard))",
                                     action: onNewCard))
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

    private var moreList: some View {
        VStack(alignment: .leading, spacing: 2) {
            moreRow("Keyboard Shortcuts", WindowCommands.glyph(.shortcuts), onShortcuts)
            moreRow("Flags", "", onFlags)
            moreRow("Settings…", WindowCommands.glyph(.settings), onSettings)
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
