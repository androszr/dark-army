import SwiftUI

/// One section's page: its headings as cards. Every row drawn comes out of the
/// page's groups (`SettingsHomes.pages`), and `rows` (the same tree) is read
/// only to split Projects into its list and detail. Dependents of a switch are
/// indented and dimmed on the switch's *drawn* state, and never disabled.
struct SettingsPageView: View {
    let page: SettingsPage
    let rows: [SettingsRow]
    let actions: SettingsActions
    @ObservedObject var state: SettingsWindowState
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        if let shown = state.page {
            subpage(shown)
        } else {
            scrolling
        }
    }

    private var scrolling: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    pageBody
                }
                .padding(.horizontal, SettingsWindowMetrics.pagePadding)
                .padding(.top, 4)
                .padding(.bottom, SettingsWindowMetrics.pagePadding)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            // Keyed on the jump, not the mark: a second jump to the row still
            // marked scrolls again. `initial` covers a page switched in by it.
            .onChange(of: state.jumpSerial, initial: true) { _, _ in
                guard let mark = state.highlightedRowId else { return }
                // One turn later, so a page that has just switched in (or a
                // fold that has just opened) is laid out before it is scrolled.
                DispatchQueue.main.async {
                    Motion.animate(.easeInOut(duration: 0.25), reduced: reduceMotion) {
                        proxy.scrollTo(mark, anchor: .center)
                    }
                }
            }
        }
    }

    /// Pilot lessons, or the design system: a page inside its section.
    private func subpage(_ rowId: String) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Button {
                state.page = nil
            } label: {
                HStack(spacing: 4) {
                    Image(systemName: "chevron.left").accessibilityHidden(true)
                    Text(page.title)
                }
            }
            .buttonStyle(.look(.quiet, .small))
            .accessibilityLabel("Back to \(page.title)")
            .padding(.horizontal, SettingsWindowMetrics.pagePadding)
            if rowId == SettingsHomes.designSystemRowId {
                SignalWorkshopMac()
            } else {
                ScrollView {
                    PilotLessonsPage(actions: actions, state: state)
                        .padding(SettingsWindowMetrics.pagePadding)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
    }

    @ViewBuilder
    private var pageBody: some View {
        switch page.id {
        case .board: boardBody
        case .accounts: accountsBody
        case .models: modelsBody
        case .projects: projectsBody
        case .devices: devicesBody
        case .advanced: advancedBody
        default: plainBody
        }
    }

    // MARK: - The drawn state of a master switch

    /// The master's drawn (optimistic) state, read off its row in `entries`.
    private func masterOn(_ masterId: String, in entries: [SettingsEntry]) -> Bool {
        guard let entry = entries.first(where: { $0.id == masterId }),
              case .toggle(let action, let isOn) = entry.row.kind else { return true }
        return actions.toggleIsOn(action: action, model: isOn)
    }

    private var everyEntry: [SettingsEntry] { page.groups.flatMap(\.entries) }

    /// A group's drawn lines: the headings that are no longer drawn go, and a
    /// group that is one pick run takes its own head as the run's label.
    static func groupLines(_ group: SettingsGroup) -> [SettingsLine] {
        SettingsControls.lines(group.entries.filter { !SettingsHomes.undrawn.contains($0.id) })
    }

    /// The lines a master switch governs: each dependent id's line.
    static func dependentLines(_ lines: [SettingsLine], master: String) -> Set<String> {
        let dependents = Set(SettingsSections.dependents[master] ?? [])
        return Set(lines.filter { line in
            line.entryIds.contains(where: dependents.contains)
        }.map(\.id))
    }

    /// A heading over its card, the lines a switch governs indented and dimmed
    /// while it is off.
    @ViewBuilder
    private func groupBlock(_ group: SettingsGroup, master: String? = nil) -> some View {
        let lines = Self.groupLines(group)
        let governed = master.map { Self.dependentLines(lines, master: $0) } ?? []
        let on = master.map { masterOn($0, in: everyEntry) } ?? true
        if !lines.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                if !group.title.isEmpty {
                    SettingsGroupHeading(title: group.title)
                }
                if !group.tooltip.isEmpty {
                    caption(group.tooltip)
                }
                SettingsLinesCard(lines: lines, actions: actions, state: state,
                                  indentIds: governed, dimIds: on ? [] : governed)
            }
        }
    }

    private func caption(_ words: String) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 6)
    }

    // MARK: - General, Security, This Mac

    private var plainBody: some View {
        ForEach(page.groups) { group in
            groupBlock(group)
        }
    }

    // MARK: - Board, Accounts

    private var boardBody: some View {
        VStack(alignment: .leading, spacing: 18) {
            ForEach(page.groups) { group in
                groupBlock(group, master: "toggle:set_board_dispatch")
            }
            // Where the board is kept (`BoardSource.swift`): the same choice
            // the first-run checklist offers. A view, not a row.
            VStack(alignment: .leading, spacing: 8) {
                SettingsGroupHeading(title: "Where the board is kept")
                SettingsCard {
                    BoardSourceChooser(client: actions.client, look: true)
                        .padding(14)
                }
            }
        }
    }

    private var accountsBody: some View {
        VStack(alignment: .leading, spacing: 18) {
            SettingsAccountTiles(client: actions.client)
            ForEach(page.groups) { group in
                groupBlock(group, master: "toggle:" + SettingsMenuModel.accountsToggleAction)
            }
        }
    }

    // MARK: - Advanced

    private var advancedBody: some View {
        ForEach(page.groups) { group in
            if group.title == SettingsHomes.pilotLessons {
                pilotRow(group)
            } else if group.title == SettingsHomes.developerTools {
                developerFold(group)
            } else {
                groupBlock(group)
            }
        }
    }

    /// The page is opened from here; its row's words are the group's own.
    private func pilotRow(_ group: SettingsGroup) -> some View {
        let words = group.entries.first { $0.id == "info:pilot-lessons" }?.row.title ?? ""
        return SettingsCard {
            SettingsRowShell(title: SettingsHomes.pilotLessons, description: words,
                             highlighted: group.entries.contains { $0.id == state.highlightedRowId },
                             onFlashEnd: { state.highlightedRowId = nil }) {
                SettingsBorderedButton(title: "Open") {
                    state.page = SettingsHomes.pilotLessonsRowId
                }
            }
            .settingsAnchors(group.entries.map(\.id))
        }
    }

    private func developerFold(_ group: SettingsGroup) -> some View {
        let open = state.openBlocks.contains(SettingsHomes.developerFold)
        return VStack(alignment: .leading, spacing: 8) {
            Button {
                state.toggleBlock(SettingsHomes.developerFold)
            } label: {
                HStack(spacing: 6) {
                    Image(systemName: open ? "chevron.down" : "chevron.right")
                        .accessibilityHidden(true)
                    Text(SettingsHomes.developerTools)
                }
            }
            .buttonStyle(.look(.quiet))
            .accessibilityValue(open ? "shown" : "hidden")
            if open {
                SettingsLinesCard(lines: Self.groupLines(group), actions: actions, state: state)
            }
        }
    }

    // MARK: - Devices

    private var devicesBody: some View {
        ForEach(page.groups) { group in
            let entries = group.entries.filter { !SettingsHomes.undrawn.contains($0.id) }
            let split = Self.splitBlocks(entries)
            let devices = split.blocks.filter { $0.head.id.hasPrefix("submenu:device:") }
            let others = split.blocks.filter { !$0.head.id.hasPrefix("submenu:device:") }
            let lines = SettingsControls.lines(split.loose)
            let master = "toggle:set_lan_access"
            let governed = Self.dependentLines(lines, master: master)
            let on = masterOn(master, in: everyEntry)
            VStack(alignment: .leading, spacing: 8) {
                SettingsGroupHeading(title: group.title)
                if !lines.isEmpty {
                    SettingsLinesCard(lines: lines, actions: actions, state: state,
                                      indentIds: governed, dimIds: on ? [] : governed)
                }
                ForEach(devices, id: \.head.id) { block in
                    SettingsLinesCard(lines: [.heading(block.head)]
                                          + SettingsControls.lines(block.entries),
                                      actions: actions, state: state)
                }
                ForEach(others, id: \.head.id) { block in
                    SettingsGroupHeading(title: block.head.row.title)
                        .settingsMarked([block.head.id], state: state)
                    SettingsLinesCard(lines: SettingsControls.lines(block.entries),
                                      actions: actions, state: state)
                }
            }
        }
    }

    struct Block: Equatable {
        var head: SettingsEntry
        var entries: [SettingsEntry]
    }

    /// A heading's entries split at its top level: the loose rows (`block`
    /// empty, not a phone or the activity log) and each nested block — its
    /// heading entry plus everything under it — in inventory order.
    static func splitBlocks(_ entries: [SettingsEntry]) -> (loose: [SettingsEntry], blocks: [Block]) {
        var loose: [SettingsEntry] = []
        var blocks: [Block] = []
        for entry in entries {
            let isBlock = entry.id.hasPrefix("submenu:device:")
                || entry.id == "submenu:remote-activity"
            if isBlock && entry.block.isEmpty {
                blocks.append(Block(head: entry, entries: []))
            } else if !entry.block.isEmpty, let last = blocks.last,
                      entry.block.hasPrefix(last.head.row.title) {
                blocks[blocks.count - 1].entries.append(entry)
            } else {
                loose.append(entry)
            }
        }
        return (loose, blocks)
    }

    // MARK: - Models

    @ViewBuilder
    private var modelsBody: some View {
        let table = page.groups.first { $0.title.isEmpty }
        if let table {
            let modelRows = table.entries.filter { !SettingsHomes.undrawn.contains($0.id) }
            VStack(alignment: .leading, spacing: 12) {
                if !table.tooltip.isEmpty {
                    caption(table.tooltip)
                }
                SettingsModelsGrid(table: SettingsModelsTable.build(entries: modelRows),
                                   actions: actions, state: state)
            }
        } else {
            caption("Dark Army has not sent the list of models yet.")
        }
        ForEach(page.groups.filter { !$0.title.isEmpty }) { group in
            groupBlock(group)
        }
    }

    // MARK: - Projects

    @ViewBuilder
    private var projectsBody: some View {
        if let projectsRow = rows.first(where: { $0.id == "submenu:projects" }) {
            let layout = SettingsProjectsPage.build(projectsRow: projectsRow,
                                                    selectedRoot: state.selectedProjectRoot)
            VStack(alignment: .leading, spacing: 18) {
                HStack(alignment: .top, spacing: SettingsModelsGridMetrics.projectListSpacing) {
                    SettingsProjectList(layout: layout, actions: actions, state: state)
                        .frame(width: SettingsModelsGridMetrics.projectListWidth)
                    if let selected = layout.selected {
                        SettingsProjectDetail(item: selected, actions: actions, state: state)
                            .id(selected.root)
                    } else {
                        Spacer(minLength: 0)
                    }
                }
                // The project's model table and Un-enrol take the page's
                // full width: beside the list the detail pane is too narrow
                // for three assistants' columns
                // (`SettingsModelsGridMetrics`).
                if let selected = layout.selected {
                    SettingsProjectFoot(item: selected, actions: actions, state: state)
                        .id("foot:" + selected.root)
                }
            }
        }
    }
}

/// The Models table's widths. The page and the Projects page both draw it
/// at the page's content width, and `minimumWidth` has to fit that at the
/// window's smallest and first sizes (`SettingsModelsGridMetricsTests`).
enum SettingsModelsGridMetrics {
    /// The card's inset around the grid.
    static let padding: CGFloat = 14
    static let columnSpacing: CGFloat = 10
    /// The slot label wraps inside these.
    static let labelMinWidth: CGFloat = 72
    static let labelMaxWidth: CGFloat = 112
    /// A pop-up truncates its title below its ideal width, never below this.
    static let cellMinWidth: CGFloat = 88
    static let cellMaxWidth: CGFloat = 170
    /// The Projects page's list pane, beside the selected project's rows.
    static let projectListWidth: CGFloat = 190
    static let projectListSpacing: CGFloat = 16

    /// The narrowest the table draws with every column: the widest label,
    /// then each assistant's column at its floor.
    static func minimumWidth(columns: Int) -> CGFloat {
        2 * padding + labelMaxWidth + CGFloat(columns) * (columnSpacing + cellMinWidth)
    }

    /// What the Projects detail pane gets beside the list, in a window this
    /// wide — why the project's table is not drawn there.
    static func projectDetailWidth(windowWidth: CGFloat) -> CGFloat {
        SettingsWindowMetrics.pageContentWidth(windowWidth: windowWidth)
            - projectListWidth - projectListSpacing
    }
}

/// The Models table: roles down, assistants across, one pop-up per cell.
struct SettingsModelsGrid: View {
    let table: SettingsModelsTable.Table
    let actions: SettingsActions
    @ObservedObject var state: SettingsWindowState

    private typealias Metrics = SettingsModelsGridMetrics

    // Anchors and flashes sit on cells, never on a `GridRow`: a modified
    // `GridRow` is no longer a row to the `Grid`, which would draw it as one
    // view spanning every column.
    var body: some View {
        SettingsCard {
            Grid(alignment: .leading, horizontalSpacing: Metrics.columnSpacing,
                 verticalSpacing: 10) {
                GridRow {
                    Text("")
                    ForEach(table.providers, id: \.self) { provider in
                        Text(provider)
                            .lookFont(.detail, .semibold)
                            .foregroundStyle(Look.muted)
                            .settingsMarked(table.providerIds[provider].map { [$0] } ?? [],
                                            state: state)
                    }
                }
                ForEach(table.rows) { slot in
                    let ids = slot.infoIds + table.providers.flatMap { provider in
                        (slot.cells[provider]?.choices.map(\.id) ?? [])
                            + (slot.effortCells[provider]?.choices.map(\.id) ?? [])
                    }
                    GridRow {
                        Text(slot.label)
                            .lookFont(.body)
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(minWidth: Metrics.labelMinWidth,
                                   maxWidth: Metrics.labelMaxWidth, alignment: .leading)
                            .settingsMarked(ids, state: state)
                        ForEach(table.providers, id: \.self) { provider in
                            if let cell = slot.cells[provider] {
                                // The effort pop-up stacks under the model's, so
                                // the column keeps the width the window's
                                // minimum is measured against; absent where the
                                // menu bar lists no levels for the slot.
                                VStack(alignment: .leading, spacing: 4) {
                                    SettingsPopUp(cell: cell, actions: actions)
                                        .id("\(slot.id)|\(provider)|"
                                            + (cell.choices.first.flatMap(SettingsSearch.runKey) ?? ""))
                                    if let effort = slot.effortCells[provider] {
                                        SettingsPopUp(cell: effort, actions: actions)
                                            .id("\(slot.id)|\(provider)|effort|"
                                                + (effort.choices.first.flatMap(SettingsSearch.runKey) ?? ""))
                                    }
                                }
                            } else {
                                Text("—").foregroundStyle(Look.muted)
                            }
                        }
                    }
                }
            }
            .padding(Metrics.padding)
        }
    }
}

/// Projects' left pane: the enrolled folders, then the enrolment line and
/// **Enrol a folder…**.
struct SettingsProjectList: View {
    let layout: SettingsProjectsPage.Layout
    let actions: SettingsActions
    @ObservedObject var state: SettingsWindowState

    var body: some View {
        SettingsCard {
            ForEach(Array(layout.projects.enumerated()), id: \.element.id) { index, item in
                if index > 0 { SettingsHairline() }
                let chosen = item.root == layout.selected?.root
                Button {
                    state.selectedProjectRoot = item.root
                } label: {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(item.label)
                            .lookFont(.body, chosen ? .semibold : .regular)
                            .foregroundStyle(Look.text)
                        if let profile = SettingsMenuModel.flattened(item.rows)
                            .first(where: \.checked)?.title {
                            Text(profile)
                                .lookFont(.fine)
                                .foregroundStyle(Look.muted)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.vertical, 8)
                    .padding(.horizontal, 12)
                    .background { if chosen { Rectangle().fill(Look.selected) } }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityAddTraits(chosen ? .isSelected : [])
                .settingsMarked([SettingsProjectsPage.projectPrefix + item.root], state: state)
            }
            let footer = SettingsControls.lines(layout.listFooter.map { SettingsEntry(row: $0) })
            ForEach(footer) { line in
                SettingsHairline()
                SettingsLineView(line: line, actions: actions, state: state)
            }
        }
    }
}

/// A project's rows split by where they are drawn: the root line, the agent
/// pack and the rest in the detail pane; its own model table and Un-enrol
/// under both panes, at full width. Every row lands in exactly one part.
struct SettingsProjectParts {
    var rootRow: SettingsRow?
    var pack: [SettingsRow]
    var rest: [SettingsRow]
    var models: SettingsRow?
    var unenrol: [SettingsRow]

    private static let packPrefixes = ["info:pack-", "submenu:pack:", "custom:stopPackSync:"]

    init(item: SettingsProjectsPage.ProjectItem) {
        rootRow = item.rows.first { $0.id.hasPrefix("info:project-root:") }
        pack = item.rows.filter { row in Self.packPrefixes.contains { row.id.hasPrefix($0) } }
        models = item.rows.first {
            $0.id.hasPrefix(SettingsMenuModel.projectAgentModelsPrefix)
        }
        unenrol = item.rows.filter { $0.id.hasPrefix("custom:unenrol:") }
        let placed = Set(([rootRow].compactMap { $0 } + pack + [models].compactMap { $0 }
                          + unenrol).map(\.id))
        rest = item.rows.filter { row in
            if case .divider = row.kind { return false }
            return !placed.contains(row.id)
        }
    }

    /// Rows (a pack submenu's children included) as drawn lines.
    static func lines(_ rows: [SettingsRow]) -> [SettingsLine] {
        SettingsControls.lines(SettingsMenuModel.flattened(rows).map { SettingsEntry(row: $0) })
    }
}

/// Projects' right pane: the project's name and root, its agent pack, and
/// its Knowledge and Checks.
struct SettingsProjectDetail: View {
    let item: SettingsProjectsPage.ProjectItem
    let actions: SettingsActions
    @ObservedObject var state: SettingsWindowState

    var body: some View {
        let parts = SettingsProjectParts(item: item)
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 3) {
                Text(item.label)
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                if let rootRow = parts.rootRow {
                    Text(rootRow.title)
                        .font(Theme.mono(12))
                        .foregroundStyle(Look.muted)
                        .textSelection(.enabled)
                        .settingsMarked([rootRow.id], state: state)
                }
            }
            if !parts.pack.isEmpty {
                VStack(alignment: .leading, spacing: 8) {
                    SettingsGroupHeading(title: "Agent pack")
                    SettingsLinesCard(lines: SettingsProjectParts.lines(parts.pack),
                                      actions: actions, state: state)
                }
            }
            if !parts.rest.isEmpty {
                SettingsLinesCard(lines: SettingsProjectParts.lines(parts.rest),
                                  actions: actions, state: state)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .environment(\.settingsStacked, true)
    }
}

/// Under both Projects panes, at the page's full width: the selected
/// project's own model table (always open), then Un-enrol.
struct SettingsProjectFoot: View {
    let item: SettingsProjectsPage.ProjectItem
    let actions: SettingsActions
    @ObservedObject var state: SettingsWindowState

    var body: some View {
        let parts = SettingsProjectParts(item: item)
        VStack(alignment: .leading, spacing: 16) {
            if let models = parts.models, case .submenu(let title, let nested) = models.kind {
                VStack(alignment: .leading, spacing: 8) {
                    SettingsGroupHeading(title: title)
                        .settingsMarked([models.id], state: state)
                    if !models.tooltip.isEmpty {
                        Text(models.tooltip)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    SettingsModelsGrid(table: SettingsModelsTable.build(rows: nested),
                                       actions: actions, state: state)
                }
            }
            ForEach(SettingsProjectParts.lines(parts.unenrol)) { line in
                SettingsLineView(line: line, actions: actions, state: state)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// What a search finds, across every section: a count, then one row per hit
/// with its place over it. A press opens the hit's section on its row; ↑ ↓
/// move and ⏎ goes there.
struct SettingsResultsView: View {
    let hits: [SettingsSearch.Hit]
    let query: String
    @ObservedObject var state: SettingsWindowState

    private var tokens: [String] {
        query.split(whereSeparator: { $0.isWhitespace }).map(String.init)
    }

    private var asked: String {
        query.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    static func count(_ hits: Int, query: String) -> String {
        hits == 1 ? "1 setting matches \u{201C}\(query)\u{201D}"
                  : "\(hits) settings match \u{201C}\(query)\u{201D}"
    }

    var body: some View {
        if hits.isEmpty {
            LookEmptyPage(symbol: "magnifyingglass",
                          title: "Nothing matches \u{201C}\(asked)\u{201D}",
                          detail: "Try a shorter word.",
                          verb: LookVerb(id: "clear", title: "Clear search", role: .outlined) {
                              state.query = ""
                          })
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else {
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) {
                        Text(Self.count(hits.count, query: asked))
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                        SettingsCard {
                            ForEach(Array(hits.enumerated()), id: \.element.id) { index, hit in
                                if index > 0 { SettingsHairline() }
                                hitRow(hit, chosen: index == state.searchSelection)
                                    .id(hit.id)
                            }
                        }
                    }
                    .padding(.horizontal, SettingsWindowMetrics.pagePadding)
                    .padding(.bottom, SettingsWindowMetrics.pagePadding)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .onChange(of: state.searchSelection) { _, index in
                    if hits.indices.contains(index) { proxy.scrollTo(hits[index].id) }
                }
            }
        }
    }

    private func hitRow(_ hit: SettingsSearch.Hit, chosen: Bool) -> some View {
        Button {
            state.jump(to: hit)
        } label: {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 3) {
                    Text(hit.crumb)
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                    Text(Self.emphasised(hit.entry.row.title, tokens: tokens,
                                         size: LookType.body.size))
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    if !hit.entry.row.tooltip.isEmpty {
                        Text(Self.emphasised(hit.entry.row.tooltip, tokens: tokens,
                                             size: LookType.detail.size))
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                if chosen {
                    HStack(spacing: 6) {
                        LookKeys("↩")
                        Text("go there")
                            .lookFont(.fine)
                            .foregroundStyle(Look.muted)
                    }
                }
            }
            .padding(.vertical, 9)
            .padding(.horizontal, 14)
            .background { if chosen { Rectangle().fill(Look.selected) } }
        }
        .buttonStyle(LookBareStyle(shape: Rectangle()))
        .accessibilityLabel("\(hit.crumb), \(hit.entry.row.title)")
    }

    /// The text with every matched token in the semibold weight.
    static func emphasised(_ text: String, tokens: [String], size: CGFloat) -> AttributedString {
        var out = AttributedString(text)
        out.font = Theme.prose(size)
        for token in tokens where !token.isEmpty {
            var from = text.startIndex
            while from < text.endIndex,
                  let found = text.range(of: token,
                                         options: [.caseInsensitive, .diacriticInsensitive],
                                         range: from..<text.endIndex) {
                if let range = Range(found, in: out) {
                    out[range].font = Theme.prose(size, weight: .semibold)
                }
                from = found.upperBound
            }
        }
        return out
    }
}
