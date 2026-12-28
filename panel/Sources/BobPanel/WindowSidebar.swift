import AppKit
import SwiftUI

/// The window's left edge: the places, the projects and the agents, each by
/// its full name, folding to icons in a narrow window
/// (`docs/design-system.md`, *The sidebar*). The project rows are the
/// window's project choice; the counts that are coral are `NeedsYou`'s.
struct WindowSidebar: View {
    @ObservedObject var client: DaemonClient
    let board: BoardState
    @ObservedObject private var boardMirror: BoardPanelMirror
    /// Where the window is, for the lit row.
    let place: WindowPlace
    let folded: Bool
    let needs: NeedsYou
    /// Hosted terminals in the projects shown.
    let terminalCount: Int
    /// Live sessions in the projects shown, as the Agents page lists them.
    let agentCount: Int
    /// The room left above the first row for the window's three buttons, in
    /// logical points.
    let topInset: CGFloat
    /// Go to one of the eight views.
    let onPlace: (WindowPlace) -> Void
    /// Show a Lead, Support or Chief conversation (a tab id, `""` main).
    let onAgent: (WindowPlace, String) -> Void

    /// Refusals under the agent rows, a key or menu press's among them. A
    /// folded sidebar has no room for words: the banners say them there.
    @Binding var notes: [WindowPlace: String]

    @State private var chiefOpening = false
    @State private var supportOpening = false
    @State private var deliveryOpening = false
    /// Folded, the rows touch: at the window's floor every one of them fits
    /// without scrolling (`WindowFrameTests`).
    private var rowGap: CGFloat { folded ? 0 : 2 }
    @State private var pickerOpen = false
    @State private var unenrolAsk: LookAsk?
    @State private var unenrolNote = ""
    @State private var hovered = ""

    init(client: DaemonClient, board: BoardState, place: WindowPlace, folded: Bool,
         needs: NeedsYou, terminalCount: Int, agentCount: Int = 0, topInset: CGFloat,
         onPlace: @escaping (WindowPlace) -> Void,
         onAgent: @escaping (WindowPlace, String) -> Void,
         notes: Binding<[WindowPlace: String]> = .constant([:])) {
        _notes = notes
        self.client = client
        self.board = board
        _boardMirror = ObservedObject(wrappedValue: board.panelMirror)
        self.place = place
        self.folded = folded
        self.needs = needs
        self.terminalCount = terminalCount
        self.agentCount = agentCount
        self.topInset = topInset
        self.onPlace = onPlace
        self.onAgent = onAgent
    }

    /// One tile per project, its waiting count `NeedsYou`'s (one entry per
    /// subject, named by its project) and never a count of sessions.
    static func tiles(snapshot: Snapshot, needs: NeedsYou,
                      selected: Set<String>) -> [ProjectRailRules.Tile] {
        ProjectRailRules.tiles(
            onBoard: snapshot.board.projects,
            waiting: needs.projects,
            working: ProjectRailRules.split(snapshot.agents.running,
                                            mission: snapshot.mission).projects,
            selected: selected)
    }

    /// The coral number on a place's row: the whole of Needs you on the
    /// Dashboard, whichever project is chosen, and none elsewhere.
    static func waiting(on place: WindowPlace, needs: NeedsYou) -> Int {
        place == .dashboard ? needs.count : 0
    }

    /// Open cards of the projects shown.
    static func openCards(_ cards: [BoardCard], selected: Set<String>) -> Int {
        cards.filter { $0.column != "done"
            && (selected.isEmpty || selected.contains($0.project)) }.count
    }

    private var tiles: [ProjectRailRules.Tile] {
        Self.tiles(snapshot: client.snapshot, needs: needs, selected: boardMirror.projectFilter)
    }

    var body: some View {
        let tiles = tiles
        VStack(spacing: 0) {
            Color.clear.frame(height: max(topInset, 0))
            ScrollView(.vertical, showsIndicators: false) {
                VStack(alignment: .leading, spacing: rowGap) {
                    ForEach(WindowPlace.sidebarTop, id: \.self) {
                        placeRow($0)
                    }
                    projectsHeading
                    ForEach(tiles) { projectRow($0) }
                    if folded { addRow }
                    heading("Team")
                    ForEach(WindowPlace.agents, id: \.self) { agentRow($0) }
                }
                .padding(.horizontal, 6)
                .padding(.bottom, 8)
            }
            VStack(alignment: .leading, spacing: rowGap) {
                heading("More")
                ForEach([WindowPlace.autopilot, .history, .testMachines], id: \.self) {
                    placeRow($0)
                }
            }
            .padding(.horizontal, 6)
            .padding(.bottom, 8)
        }
        .frame(maxHeight: .infinity, alignment: .top)
        .lookAsk($unenrolAsk)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Sidebar")
    }

    // MARK: - parts

    @ViewBuilder
    private func heading(_ words: String) -> some View {
        if folded {
            Color.clear.frame(height: 10)
        } else {
            Text(words)
                .lookFont(.fine, .semibold)
                .foregroundStyle(Look.muted)
                .padding(.horizontal, 8)
                .padding(.top, 12)
                .padding(.bottom, 2)
                .accessibilityAddTraits(.isHeader)
        }
    }

    @ViewBuilder
    private var projectsHeading: some View {
        if folded {
            Color.clear.frame(height: 10)
        } else {
            HStack {
                let shown = boardMirror.projectFilter.count
                Text(shown > 1 ? "Projects · \(shown) shown" : "Projects")
                    .lookFont(.fine, .semibold)
                    .foregroundStyle(Look.muted)
                    .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 0)
                addButton {
                    Image(systemName: "plus")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(Look.muted)
                        .frame(width: 24, height: 20)
                        .contentShape(Rectangle())
                }
            }
            .padding(.leading, 8)
            .padding(.top, 10)
        }
    }

    private var addRow: some View {
        addButton {
            Image(systemName: "plus")
                .foregroundStyle(Look.muted)
                .frame(maxWidth: .infinity, minHeight: 28)
                .contentShape(Rectangle())
        }
    }

    private func addButton<Label: View>(@ViewBuilder label: () -> Label) -> some View {
        Button(action: { pickerOpen.toggle() }, label: label)
            // The key monitor hands the picker every key while it is up.
            .onChange(of: pickerOpen) { _, open in ProjectPickerKeys.isOpen = open }
            .onDisappear { ProjectPickerKeys.isOpen = false }
            .buttonStyle(.plain)
            .clickable()
            .help("More projects — \(WindowCommands.glyph(.pickProject))")
            .accessibilityLabel("More projects")
            .accessibilityHint("Find, bring back or add a project")
            .popover(isPresented: $pickerOpen, arrowEdge: .trailing) {
                ProjectPickerView(client: client, board: board, close: { pickerOpen = false })
            }
            .onReceive(NotificationCenter.default.publisher(for: ProjectRailRules.openPicker)) { _ in
                pickerOpen = true
            }
    }

    /// Every row's chrome: lit where it is the place on show, its hover words
    /// naming the key.
    private func row<Content: View>(id: String, lit: Bool, hover: String,
                                    spoken: String, action: @escaping () -> Void,
                                    @ViewBuilder content: () -> Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: 9, style: .continuous)
        return Button(action: action) {
            content()
                .padding(.horizontal, folded ? 0 : 8)
                .frame(maxWidth: .infinity, minHeight: 30, alignment: folded ? .center : .leading)
                .background(shape.fill(lit ? Look.selected : Look.track)
                    .opacity(lit || hovered == id ? 1 : 0))
                .contentShape(shape)
        }
        .buttonStyle(.plain)
        .clickable()
        .onHover { inside in
            if inside { hovered = id } else if hovered == id { hovered = "" }
        }
        .help(hover)
        .accessibilityLabel(spoken)
        .accessibilityAddTraits(lit ? .isSelected : [])
    }

    private func coral(_ count: Int) -> some View {
        Text("\(count)")
            .lookFont(.fine, .bold)
            .monospacedDigit()
            .foregroundStyle(Look.needsFillInk)
            .padding(.horizontal, 5)
            .frame(minWidth: 18, minHeight: 18)
            .background(Capsule().fill(Look.needsFill))
    }

    private func grey(_ count: Int) -> some View {
        Text("\(count)")
            .lookFont(.fine)
            .monospacedDigit()
            .foregroundStyle(Look.muted)
    }

    private func count(for place: WindowPlace) -> Int {
        switch place {
        case .board:
            return Self.openCards(client.snapshot.board.cards, selected: boardMirror.projectFilter)
        case .terminals: return terminalCount
        case .sessions: return agentCount
        default: return 0
        }
    }

    private func placeRow(_ target: WindowPlace) -> some View {
        let glyph = WindowCommands.glyph(.go(target))
        let waiting = Self.waiting(on: target, needs: needs)
        let count = count(for: target)
        var spoken = target.title
        if waiting > 0 { spoken += ", \(LookWords.needYou(waiting))" }
        if count > 0 { spoken += ", \(count)" }
        return row(id: target.rawValue, lit: place == target,
                   hover: "\(target.title) — \(glyph)", spoken: spoken,
                   action: { onPlace(target) }) {
            if folded {
                Image(systemName: target.symbol)
                    .foregroundStyle(place == target ? Look.accent : Look.muted)
                    .overlay(alignment: .topTrailing) {
                        if waiting > 0 { coral(waiting).offset(x: 14, y: -9) }
                    }
                    .accessibilityHidden(true)
            } else {
                HStack(spacing: 10) {
                    Image(systemName: target.symbol)
                        .foregroundStyle(place == target ? Look.accent : Look.muted)
                        .frame(width: 18)
                        .accessibilityHidden(true)
                    Text(target.title)
                        .lookFont(.body, place == target ? .semibold : .regular)
                        .foregroundStyle(Look.text)
                        .lineLimit(1)
                    Spacer(minLength: 4)
                    if hovered == target.rawValue { LookKeys(glyph) }
                    if waiting > 0 {
                        coral(waiting)
                    } else if count > 0, hovered != target.rawValue {
                        grey(count)
                    }
                }
            }
        }
    }

    private func square(_ tile: ProjectRailRules.Tile) -> some View {
        Text(tile.monogram)
            .lookFont(.fine, .bold)
            .foregroundStyle(Look.text)
            .frame(width: 22, height: 22)
            .background(RoundedRectangle(cornerRadius: 6, style: .continuous)
                .fill(Look.raised))
            .accessibilityHidden(true)
    }

    private func projectRow(_ tile: ProjectRailRules.Tile) -> some View {
        let key = tile.number.map { WindowCommands.glyph(.project($0)) } ?? ""
        return row(id: "p:\(tile.name)", lit: tile.selected,
                   hover: key.isEmpty ? tile.name : "\(tile.name) — \(key)",
                   spoken: ProjectRailRules.spoken(tile),
                   action: { press(tile.name) }) {
            if folded {
                square(tile)
                    .overlay(alignment: .topTrailing) {
                        if tile.needsYou > 0 { coral(tile.needsYou).offset(x: 9, y: -8) }
                    }
                    .overlay(alignment: .bottomTrailing) {
                        if tile.working > 0 {
                            StateMarkView(mark: .working, size: 9).offset(x: 4, y: 4)
                        }
                    }
            } else {
                HStack(spacing: 8) {
                    square(tile)
                    Text(tile.name)
                        .lookFont(.body, tile.selected ? .semibold : .regular)
                        .foregroundStyle(Look.text)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Spacer(minLength: 4)
                    if hovered == "p:\(tile.name)", !key.isEmpty { LookKeys(key) }
                    if tile.working > 0 { StateMarkView(mark: .working, size: 11) }
                    if tile.needsYou > 0 { coral(tile.needsYou) }
                }
            }
        }
        .contextMenu {
            Button("Show Only") { board.soloProjectFilter(tile.name) }
            Button(tile.selected ? "Take Out of View" : "Add to View") {
                board.toggleProjectFilter(tile.name)
            }
            Divider()
            Button("Hide from Sidebar") { hide(tile) }
                .disabled(tile.root.isEmpty)
            Button("Open in Finder") {
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: tile.root)])
            }
            .disabled(tile.root.isEmpty)
            Button("Copy Path") {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(tile.root, forType: .string)
            }
            .disabled(tile.root.isEmpty)
            Divider()
            Button("Un-enrol…", role: .destructive) { askUnenrol(tile) }
                .disabled(tile.root.isEmpty)
        }
    }

    // MARK: - agents

    /// Whether somebody waits on each agent place, and whether it works. No
    /// number: their waits are not in the inbox on either app.
    private func state(_ target: WindowPlace) -> (waiting: Bool, working: Bool, tabs: Int) {
        let snap = client.snapshot
        let waiting = ProjectRailRules.split(snap.agents.waiting, mission: snap.mission)
        let working = ProjectRailRules.split(snap.agents.running, mission: snap.mission)
        let tabs = snap.mission.tabs
        switch target {
        case .chief:
            return (waiting.chief > 0 || ChiefQueueRules.awakeCount(snap.mission.chiefAsks) > 0,
                    working.chief > 0, 0)
        case .delivery:
            return (waiting.delivery > 0, working.delivery > 0, 0)
        case .leads:
            return (waiting.mission > 0, working.mission > 0,
                    tabs.filter {
                        !$0.support && !$0.chief && !$0.delivery && !$0.scout && $0.alive
                    }.count)
        case .scout:
            return (waiting.scout > 0, working.scout > 0, 0)
        default:
            return (waiting.support > 0, working.support > 0,
                    tabs.filter { $0.support && $0.alive }.count)
        }
    }

    private func agentRow(_ target: WindowPlace) -> some View {
        let state = state(target)
        let opening = (target == .chief && chiefOpening) || (target == .support && supportOpening)
            || (target == .delivery && deliveryOpening)
        let glyph = WindowCommands.glyph(.go(target))
        let note = notes[target] ?? ""
        var spoken = target.title
        if state.waiting { spoken += ", waiting for you" }
        if state.working { spoken += ", working" }
        if opening { spoken += ", opening" }
        return VStack(alignment: .leading, spacing: 4) {
            row(id: target.rawValue, lit: place == target, hover: "\(target.title) — \(glyph)",
                spoken: spoken, action: { press(agent: target) }) {
                if folded {
                    icon(target)
                        .opacity(opening ? 0.4 : 1)
                        .overlay(alignment: .topTrailing) {
                            if state.waiting { hand.offset(x: 9, y: -6) }
                        }
                } else {
                    HStack(spacing: 10) {
                        icon(target)
                        Text(target.title)
                            .lookFont(.body, place == target ? .semibold : .regular)
                            .foregroundStyle(Look.text)
                            .lineLimit(1)
                        Spacer(minLength: 4)
                        if opening {
                            Text("Opening").lookFont(.fine).foregroundStyle(Look.muted)
                        } else {
                            if hovered == target.rawValue { LookKeys(glyph) }
                            if state.working { StateMarkView(mark: .working, size: 11) }
                            if state.waiting {
                                hand
                            } else if state.tabs > 1 {
                                grey(state.tabs)
                            }
                        }
                    }
                }
            }
            .disabled(opening)
            if !note.isEmpty, !folded {
                LookRefused(words: note)
                    .padding(.horizontal, 8)
                    .help(note)
            }
        }
    }

    @ViewBuilder
    private func icon(_ target: WindowPlace) -> some View {
        Image(systemName: target == .chief ? ChiefAgent.railSymbol : target.symbol)
            .foregroundStyle(place == target ? Look.accent : Look.muted)
            .frame(width: 18)
            .accessibilityHidden(true)
    }

    private var hand: some View {
        Image(systemName: "hand.raised.fill")
            .font(.system(size: 10))
            .foregroundStyle(Look.needsYou)
            .accessibilityHidden(true)
    }

    private func press(agent target: WindowPlace) {
        let mission = client.snapshot.mission
        switch target {
        case .leads:
            let chosen = MissionTabChoice.shared.selected
            let keeps = mission.tabs.contains { $0.id == chosen }
                && !ProjectRailRules.isChief(chosen, mission: mission)
                && !ProjectRailRules.isSupport(chosen, mission: mission)
                && !ProjectRailRules.isScout(chosen, mission: mission)
                && !ProjectRailRules.isDelivery(chosen, mission: mission)
            onAgent(.leads, keeps ? chosen : "")
        case .chief:
            notes[.chief] = nil
            if let tab = ProjectRailRules.chiefTab(in: mission) {
                onAgent(.chief, tab.id)
                return
            }
            first(.chief) {
                open(.chief, flag: $chiefOpening,
                     refused: ChiefAgent.refusedNote) { await client.chiefOpen() }
            }
        case .scout:
            // The place shows at once: his list needs no open conversation.
            onPlace(.scout)
        case .delivery:
            notes[.delivery] = nil
            if let tab = ProjectRailRules.deliveryTab(in: mission) {
                PanelAnalytics.track("delivery_opened", ["surface": "rail"])
                onAgent(.delivery, tab.id)
                return
            }
            first(.delivery) {
                open(.delivery, flag: $deliveryOpening,
                     refused: DeliveryLead.refusedNote) { await client.deliveryOpen() }
            }
        default:
            notes[.support] = nil
            if let tab = ProjectRailRules.supportTab(in: mission) {
                onAgent(.support, tab.id)
                return
            }
            first(.support) {
                open(.support, flag: $supportOpening,
                     refused: WindowBannerRules.supportRefused) {
                    await client.supportOpen()
                }
            }
        }
    }

    /// A person's first start of a team agent says what it will do first.
    private func first(_ target: WindowPlace, _ start: @escaping () -> Void) {
        FirstVisitGate.shared.start(target,
                                    opened: client.snapshot.mission.opened, start)
    }

    private func open(_ target: WindowPlace, flag: Binding<Bool>,
                      refused: String, call: @escaping () async -> ActionResult) {
        guard !flag.wrappedValue else { return }
        flag.wrappedValue = true
        Task { @MainActor in
            defer { flag.wrappedValue = false }
            let result = await call()
            guard result.ok else {
                notes[target] = result.detail.isEmpty ? refused : result.detail
                return
            }
            let id = result.detail
            await client.awaitMissionTab(id)
            if target == .chief {
                PanelAnalytics.track("chief_opened", ["surface": "rail"])
            } else if target == .delivery {
                PanelAnalytics.track("delivery_opened", ["surface": "rail"])
            }
            onAgent(target, id)
        }
    }

    // MARK: - project verbs

    /// A click shows that project alone (again for all); Shift or ⌘ adds or
    /// removes it.
    private func press(_ name: String) {
        let shown = tiles.first { $0.name == name }
        PanelAnalytics.track("project_selected", [
            "waiting": (shown?.needsYou ?? 0) > 0,
            "working": (shown?.working ?? 0) > 0,
            "where": "sidebar",
        ])
        let flags = NSEvent.modifierFlags
        let kind: ProjectRailRules.Press =
            flags.contains(.shift) || flags.contains(.command) ? .toggle : .solo
        let next = ProjectRailRules.selection(after: kind, on: name, current: board.projectFilter)
        if next.isEmpty {
            board.clearProjectFilter()
        } else if next.count == 1, let only = next.first {
            board.soloProjectFilter(only)
        } else {
            board.toggleProjectFilter(name)
        }
    }

    /// Held five seconds with Undo; the daemon still judges the press.
    private func hide(_ tile: ProjectRailRules.Tile) {
        guard !tile.root.isEmpty else { return }
        let client = client
        let board = board
        LookPresses.shared.press(id: "hide:\(tile.root)",
                                 words: "\(tile.name) hidden · find it under + › Hidden",
                                 counts: .other) {
            LastSends.run {
                let result = await client.boardSetProjectShown(root: tile.root, show: false)
                if result.ok, board.projectFilter.contains(tile.name) {
                    board.toggleProjectFilter(tile.name)
                }
                Task { @MainActor in await client.refresh() }
            }
        }
    }

    private func askUnenrol(_ tile: ProjectRailRules.Tile) {
        unenrolAsk = LookAsk(
            id: tile.root, title: "Un-enrol \(tile.name)?",
            detail: unenrolNote.isEmpty
                ? "Dark Army stops watching this project and it leaves the list. Its cards stay on the board; enrol it again from + or Settings."
                : unenrolNote,
            act: "Un-enrol", keep: LookWords.keepThem, perform: { unenrol(tile) })
    }

    private func unenrol(_ tile: ProjectRailRules.Tile) {
        guard !tile.root.isEmpty else { return }
        Task { @MainActor in
            let result = await client.unenrollProject(tile.root)
            if result.ok {
                if board.projectFilter.contains(tile.name) {
                    board.toggleProjectFilter(tile.name)
                }
                await client.refresh()
            } else {
                unenrolNote = result.detail.isEmpty
                    ? "Dark Army refused the un-enrolment." : result.detail
                askUnenrol(tile)
                unenrolNote = ""
            }
        }
    }
}
