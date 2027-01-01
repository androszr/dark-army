import SwiftUI

/// Rules the settings rows share, keyed on ids and kinds — never a list of rows.
enum SettingsControls {
    /// A pick run of up to this many choices is a segmented control; a longer
    /// one is a pop-up.
    static let segmentedLimit = 4

    /// `custom:away-days:<device>:<days>`: a phone's away-access lengths,
    /// drawn as one segmented control ticked from `SettingsRow.checked`.
    static let awayDaysPrefix = "custom:away-days:"

    /// `custom:bot-access:<device>:<side>:<mode>`: one side of the bot's
    /// access, drawn as its own segmented control per side.
    static let botAccessPrefix = "custom:bot-access:"

    /// What VoiceOver says for one segment: its title, except for the bot's
    /// access segments, whose tooltip names the side ("Read access: 1
    /// hour") so the two runs of identical lengths are told apart.
    static func spokenName(_ row: SettingsRow) -> String {
        row.id.hasPrefix(botAccessPrefix) && !row.tooltip.isEmpty
            ? row.tooltip : row.title
    }

    /// The id with its last `:` component removed — what a run of one
    /// segmented control shares.
    static func runKey(_ id: String) -> String {
        guard let cut = id.lastIndex(of: ":") else { return id }
        return String(id[..<cut])
    }

    /// Facts that are sentences rather than values: drawn in the prose face,
    /// every other fact in the fixed-width one.
    static func isProseFact(_ rowId: String) -> Bool {
        !machineFacts.contains { SettingsHomes.matches($0, rowId) }
    }

    /// The facts that are a value somebody may copy — a path, an id, a
    /// version — rather than a sentence.
    static let machineFacts = [
        "info:project-root:", "info:device-id:", "info:account-folder:",
        "info:account:", "info:build", "info:deploy-remote:", "info:launch",
        "info:remote-activity:",
    ]

    /// Verbs drawn as red words: the rows that ask first (`danger`).
    static func drawsDanger(_ row: SettingsRow) -> Bool { row.danger }

    /// Restart, Quit, Rebuild and Stop everything go by stdout, so they stay
    /// bright while Dark Army is silent.
    static let goesByStdout: Set<String> = [
        "send:restart", "send:quit_app", "send:rebuild", SettingsMenuModel.killRowId,
    ]

    static func isOnePickRun(_ rows: [SettingsRow]) -> Bool {
        guard let first = rows.first, case .pick(let action, _, _) = first.kind else {
            return false
        }
        return rows.allSatisfy {
            if case .pick(let other, _, _) = $0.kind { return other == action }
            return false
        }
    }

    static func isCustomChoices(_ rows: [SettingsRow]) -> Bool {
        !rows.isEmpty && rows.allSatisfy {
            if case .custom = $0.kind { return true }
            return false
        }
    }

    /// A group's entries as drawn lines: a pick run becomes one line (headed
    /// by its submenu where it has one), a submenu of verbs one line of
    /// buttons, a phone's away lengths one segmented line; dividers go —
    /// the card draws hairlines between every line.
    static func lines(_ entries: [SettingsEntry]) -> [SettingsLine] {
        let items = SettingsSearch.items(entries.filter { !$0.isDivider })
        var out: [SettingsLine] = []
        var pendingHeading: SettingsEntry?
        var index = 0
        while index < items.count {
            switch items[index] {
            case .picks(let action, let run):
                out.append(.picks(heading: pendingHeading, action: action, entries: run))
                pendingHeading = nil
                index += 1
            case .single(let entry):
                if let heading = pendingHeading {
                    out.append(.heading(heading))
                    pendingHeading = nil
                }
                if case .submenu(_, let nested) = entry.row.kind {
                    if isOnePickRun(nested) {
                        pendingHeading = entry
                        index += 1
                        continue
                    }
                    if isCustomChoices(nested) {
                        let ids = Set(nested.map(\.id))
                        var run: [SettingsEntry] = []
                        var next = index + 1
                        while next < items.count, case .single(let candidate) = items[next],
                              ids.contains(candidate.id) {
                            run.append(candidate)
                            next += 1
                        }
                        out.append(.choices(heading: entry, entries: run, segmented: false))
                        index = next
                        continue
                    }
                    out.append(.heading(entry))
                    index += 1
                    continue
                }
                if entry.id.hasPrefix(awayDaysPrefix) {
                    var run = [entry]
                    var next = index + 1
                    while next < items.count, case .single(let candidate) = items[next],
                          candidate.id.hasPrefix(awayDaysPrefix) {
                        run.append(candidate)
                        next += 1
                    }
                    out.append(.choices(heading: nil, entries: run, segmented: true))
                    index = next
                    continue
                }
                if entry.id.hasPrefix(botAccessPrefix) {
                    // One run per side: the fold keys on the id minus its
                    // mode, so Read and Write are two controls, never one
                    // of ten with two ticks.
                    let key = runKey(entry.id)
                    var run = [entry]
                    var next = index + 1
                    while next < items.count, case .single(let candidate) = items[next],
                          candidate.id.hasPrefix(botAccessPrefix),
                          runKey(candidate.id) == key {
                        run.append(candidate)
                        next += 1
                    }
                    out.append(.choices(heading: nil, entries: run, segmented: true))
                    index = next
                    continue
                }
                out.append(.entry(entry))
                index += 1
            }
        }
        if let heading = pendingHeading { out.append(.heading(heading)) }
        return out
    }

    /// A heading drawn for a whole group (Window size's own title and hover
    /// text over its pick run, or Pipeline's sub-heading inside Board's card).
    /// A drawing aid carrying the group's own id and words — not a row.
    static func groupHeading(_ group: SettingsGroup) -> SettingsEntry {
        SettingsEntry(row: SettingsRow(
            id: group.id, title: group.title,
            kind: .submenu(title: group.title, rows: []), tooltip: group.tooltip))
    }
}

/// One drawn line of a settings card.
enum SettingsLine: Identifiable, Equatable {
    /// A switch, a verb, a fact.
    case entry(SettingsEntry)
    /// A nested block's own heading (a phone, a project's pack).
    case heading(SettingsEntry)
    /// A pick run, headed by its submenu where it has one.
    case picks(heading: SettingsEntry?, action: String, entries: [SettingsEntry])
    /// Verbs that stand in a choice, ticked from `SettingsRow.checked`.
    case choices(heading: SettingsEntry?, entries: [SettingsEntry], segmented: Bool)

    var id: String {
        switch self {
        case .entry(let entry): return entry.id
        case .heading(let entry): return "heading:" + entry.id
        case .picks(let heading, let action, let entries):
            return heading?.id ?? "picks:\(action):\(entries.first?.id ?? "")"
        case .choices(let heading, let entries, _):
            return heading?.id ?? "choices:\(entries.first?.id ?? "")"
        }
    }

    /// Every entry the line draws — the anchors a search jump scrolls to.
    var entryIds: [String] {
        switch self {
        case .entry(let entry), .heading(let entry): return [entry.id]
        case .picks(let heading, _, let entries), .choices(let heading, let entries, _):
            return (heading.map { [$0.id] } ?? []) + entries.map(\.id)
        }
    }
}

// MARK: - The row shape

/// Every settings row: the label, its explanation always drawn under it (the
/// hover text stays too), and the control on the right. `dimmed` is drawn at
/// 0.45 and never disables anything — a dependent stays pressable.
struct SettingsRowShell<Control: View>: View {
    var title: String
    var description: String
    var tooltip: String
    var indent: Bool
    var dimmed: Bool
    var highlighted: Bool
    var onFlashEnd: () -> Void
    let control: Control

    static var textMinWidth: CGFloat { 150 }

    init(title: String = "", description: String = "", tooltip: String = "",
         indent: Bool = false, dimmed: Bool = false, highlighted: Bool = false,
         onFlashEnd: @escaping () -> Void = {},
         @ViewBuilder control: () -> Control) {
        self.title = title
        self.description = description
        self.tooltip = tooltip
        self.indent = indent
        self.dimmed = dimmed
        self.highlighted = highlighted
        self.onFlashEnd = onFlashEnd
        self.control = control()
    }

    var body: some View {
        HStack(alignment: .center, spacing: 16) {
            if title.isEmpty && description.isEmpty {
                // A verb with nothing to explain: the button alone, leading.
                control
                Spacer(minLength: 0)
            } else {
                VStack(alignment: .leading, spacing: 3) {
                    if !title.isEmpty {
                        Text(title)
                            .lookFont(.body, .semibold)
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !description.isEmpty {
                        Text(description)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                // The explanation keeps a readable column whatever the
                // control beside it asks for.
                .frame(minWidth: Self.textMinWidth, maxWidth: .infinity, alignment: .leading)
                control
            }
        }
        .padding(.vertical, 10)
        .padding(.horizontal, 14)
        .padding(.leading, indent ? 20 : 0)
        .contentShape(Rectangle())
        .help(tooltip)
        .opacity(dimmed ? 0.45 : 1)
        .modifier(SettingsFlash(active: highlighted, onEnd: onFlashEnd))
    }
}

/// The search jump's mark: an accent wash fading over 1.2 s, or — with
/// Reduce Motion on — a still 1pt outline for the same 1.2 s. Either way it
/// ends by calling `onEnd`, which clears the highlight it was drawn for.
struct SettingsFlash: ViewModifier {
    let active: Bool
    let onEnd: () -> Void
    static let seconds: Double = 1.2

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var wash: Double = 0
    @State private var outlined = false

    func body(content: Content) -> some View {
        content
            .background(Rectangle().fill(Look.accent).opacity(wash))
            .overlay(
                RoundedRectangle(cornerRadius: Look.Radius.field, style: .continuous)
                    .stroke(Look.accent, lineWidth: outlined ? 1 : 0))
            .task(id: active) {
                guard active else {
                    wash = 0
                    outlined = false
                    return
                }
                if reduceMotion {
                    outlined = true
                } else {
                    wash = 0.18
                    try? await Task.sleep(nanoseconds: 30_000_000)
                    Motion.animate(.easeOut(duration: Self.seconds), reduced: reduceMotion) { wash = 0 }
                }
                try? await Task.sleep(nanoseconds: UInt64(Self.seconds * 1_000_000_000))
                outlined = false
                wash = 0
                // A cancelled flash (the row went, or another jump moved the
                // mark) clears nothing: the mark may be somebody else's now.
                guard !Task.isCancelled else { return }
                onEnd()
            }
    }
}

extension View {
    /// Anchors for `ids` plus the flash when the jump's mark is one of them;
    /// the view clears the mark when its flash ends. For every drawn target a
    /// search hit can land on that is not a `SettingsLineView` (which does
    /// both itself). `SettingsWindowState.jump(to:)` clears the mark too, so a
    /// target that is never drawn cannot strand it.
    func settingsMarked(_ ids: [String], state: SettingsWindowState) -> some View {
        settingsAnchors(ids).modifier(SettingsFlash(
            active: state.highlightedRowId.map { ids.contains($0) } ?? false,
            onEnd: {
                if let mark = state.highlightedRowId, ids.contains(mark) {
                    state.highlightedRowId = nil
                }
            }))
    }

    /// Zero-size anchors, one per entry id, so `ScrollViewReader.scrollTo`
    /// finds a row by the id of any entry the line draws.
    func settingsAnchors(_ ids: [String]) -> some View {
        background(
            VStack(spacing: 0) {
                ForEach(ids, id: \.self) { id in
                    Color.clear.frame(width: 0, height: 0).id(id)
                }
            }
            .accessibilityHidden(true))
    }
}

/// A group's solid card, hairlines between the lines it is handed.
struct SettingsCard<Content: View>: View {
    let content: Content

    init(@ViewBuilder content: () -> Content) {
        self.content = content()
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        VStack(alignment: .leading, spacing: 0) {
            content
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(shape.fill(Look.card))
        .clipShape(shape)
        .lookContrastEdge(shape)
    }
}

/// The hairline between two lines of a card.
struct SettingsHairline: View {
    var body: some View {
        Rectangle().fill(Look.line).frame(height: 1)
    }
}

/// A group's label over its card.
struct SettingsGroupHeading: View {
    let title: String

    var body: some View {
        Text(title)
            .lookFont(.strong)
            .foregroundStyle(Look.muted)
            .padding(.horizontal, 6)
            .accessibilityAddTraits(.isHeader)
    }
}

// MARK: - Controls

/// A switch. The binding's setter sends the wanted state and writes the
/// optimistic overlay; the getter reads the overlay ahead of the model.
struct SettingsToggleRow: View {
    let row: SettingsRow
    let action: String
    let modelOn: Bool
    let actions: SettingsActions
    @ObservedObject var state: SettingsWindowState
    var indent = false
    var dimmed = false
    var highlighted = false
    var onFlashEnd: () -> Void = {}

    var body: some View {
        SettingsRowShell(title: row.title, description: row.tooltip, tooltip: row.tooltip,
                         indent: indent, dimmed: dimmed || row.disabled,
                         highlighted: highlighted, onFlashEnd: onFlashEnd) {
            Toggle("", isOn: Binding(
                get: { actions.toggleIsOn(action: action, model: modelOn) },
                set: { actions.change(row: row, to: .bool($0)) }))
                .clickable(!row.disabled)
                .labelsHidden()
                .toggleStyle(.switch)
                .tint(Look.accent.color(.dark, moreContrast: false))
                .disabled(row.disabled)
                .accessibilityLabel(row.title)
        }
    }
}

/// One bordered strip, one segment per choice; the chosen one raised and in
/// the accent. For short pick runs and a phone's away lengths.
struct SettingsSegmented: View {
    let entries: [SettingsEntry]
    let selectedId: String?
    let press: (SettingsEntry) -> Void

    var body: some View {
        // Side by side where the row has room; otherwise stacked, one
        // choice a line, so long choices (the GitHub-issue pair) never run
        // past the pane's edge.
        ViewThatFits(in: .horizontal) {
            strip(HStack(spacing: 2) {
                ForEach(entries) { entry in
                    segment(entry, on: entry.id == selectedId)
                }
            }
            .fixedSize())
            strip(VStack(alignment: .leading, spacing: 2) {
                ForEach(entries) { entry in
                    segment(entry, on: entry.id == selectedId, wraps: true)
                }
            }
            .frame(maxWidth: SettingsBorderedButton.maxWidth + 40))
        }
    }

    private func strip(_ content: some View) -> some View {
        let shape = RoundedRectangle(cornerRadius: Look.Size.control / 2, style: .continuous)
        return content
            .padding(2)
            .background(shape.fill(Look.track))
            .lookContrastEdge(shape)
    }

    private func segment(_ entry: SettingsEntry, on: Bool, wraps: Bool = false) -> some View {
        let shape = RoundedRectangle(cornerRadius: Look.Size.small / 2, style: .continuous)
        return Button {
            press(entry)
        } label: {
            Text(entry.row.title)
                .lookFont(.detail, .semibold)
                .foregroundStyle(on ? Look.text : Look.muted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 10)
                .padding(.vertical, 4)
                .frame(maxWidth: wraps ? .infinity : nil, minHeight: Look.Size.small,
                       alignment: .leading)
                .background { if on { shape.fill(Look.selected) } }
        }
        .buttonStyle(LookBareStyle(shape: shape))
        .disabled(entry.row.disabled)
        .help(entry.row.tooltip)
        .accessibilityLabel(SettingsControls.spokenName(entry.row))
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// A pop-up over one models-table cell (or a pick run too long to segment).
/// The selection is driven from the cell's ticked choice and a press sends
/// only a *different* choice, so a snapshot re-render never re-sends.
struct SettingsPopUp: View {
    let cell: SettingsModelsTable.Cell
    let actions: SettingsActions
    /// In the Models table the pop-up takes its whole column.
    var fills = false

    private var spoken: String { cell.choices.first?.row.tooltip ?? "" }

    var body: some View {
        Picker("", selection: Binding(
            get: { cell.selected?.id ?? "" },
            set: { chosen in
                guard chosen != cell.selected?.id,
                      let choice = cell.choices.first(where: { $0.id == chosen }),
                      case .pick(_, let value, _) = choice.row.kind else { return }
                actions.change(row: choice.row, to: value)
            })) {
            if cell.selected == nil {
                Text("—").tag("")
            }
            ForEach(cell.choices) { choice in
                if choice.row.title == SettingsMenuModel.inheritLabel {
                    Text(choice.row.title).italic().foregroundStyle(Look.muted)
                        .tag(choice.id)
                } else {
                    Text(choice.row.title).tag(choice.id)
                }
            }
        }
        .labelsHidden()
        .pickerStyle(.menu)
        .clickable()
        .modifier(FlexiblePopUp(on: fills))
        .frame(minWidth: SettingsModelsGridMetrics.cellMinWidth,
               maxWidth: fills ? .infinity : SettingsModelsGridMetrics.cellMaxWidth,
               alignment: fills ? .leading : .center)
        .help(spoken)
        .accessibilityLabel(spoken)
    }
}

/// A menu pop-up hugs its words unless told otherwise; before macOS 26 there is
/// no telling it, and it starts under its heading at its own width.
private struct FlexiblePopUp: ViewModifier {
    let on: Bool

    func body(content: Content) -> some View {
        if on, #available(macOS 26.0, *) {
            content.buttonSizing(.flexible)
        } else {
            content
        }
    }
}

/// A verb, one button in words. A row that asks first is red words; `checked`
/// takes the accent outline.
struct SettingsBorderedButton: View {
    let title: String
    var danger = false
    var checked = false
    /// A tick box's state; nil for a button that is not one.
    var tick: Bool? = nil
    var disabled = false
    var fullWidth = false
    var alignment: Alignment = .trailing
    let press: () -> Void

    /// The widest a row's button draws before its title wraps.
    static let maxWidth: CGFloat = 240

    var body: some View {
        Button(action: press) {
            HStack(spacing: 5) {
                if let tick {
                    Image(systemName: tick ? "checkmark.square.fill" : "square")
                        .accessibilityHidden(true)
                }
                Text(title)
                    // Never fixed horizontally: a long title (the Hard rules
                    // line) would claim the whole row and squeeze the
                    // explanation beside it to one letter a line.
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .buttonStyle(.look(danger ? .destructive : (checked ? .outlined : .plain),
                           wide: fullWidth))
        .frame(maxWidth: fullWidth ? .infinity : Self.maxWidth, alignment: alignment)
        .fixedSize(horizontal: false, vertical: true)
        .disabled(disabled)
        .accessibilityAddTraits(checked ? .isSelected : [])
        .accessibilityValue(tick.map { $0 ? "ticked" : "not ticked" } ?? "")
    }
}

/// Empties the search box, beside the field while it holds text.
struct SettingsClearSearch: View {
    let press: () -> Void

    var body: some View {
        Button(action: press) {
            Image(systemName: "xmark.circle.fill")
                .foregroundStyle(Look.muted)
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel("Clear the search")
    }
}

/// The question, at the button that asked it (`SettingsAsks`).
struct SettingsAskAnchor: ViewModifier {
    let rowId: String
    let actions: SettingsActions
    @ObservedObject var state: SettingsWindowState

    func body(content: Content) -> some View {
        content.lookAsk(Binding(
            get: {
                guard let ask = state.ask, ask.rowId == rowId else { return nil }
                return LookAsk(id: ask.id, title: ask.title, detail: ask.detail,
                               act: ask.act, keep: ask.keep,
                               perform: { actions.answerAsk(ask) })
            },
            set: { new in
                if new == nil, let ask = state.ask, ask.rowId == rowId {
                    actions.dismissedAsk(ask)
                }
            }))
    }
}

/// A fact. A value somebody may copy (`SettingsControls.machineFacts`) is
/// fixed-width; a sentence is in the window's own type.
struct SettingsFactRow: View {
    let row: SettingsRow
    var indent = false
    var dimmed = false
    var highlighted = false
    var onFlashEnd: () -> Void = {}

    var body: some View {
        Text(row.title)
            .font(SettingsControls.isProseFact(row.id)
                  ? LookType.detail.font() : Theme.mono(12))
            .foregroundStyle(Look.muted)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.vertical, 9)
            .padding(.horizontal, 14)
            .padding(.leading, indent ? 20 : 0)
            .help(row.tooltip)
            .opacity(dimmed ? 0.45 : 1)
            .modifier(SettingsFlash(active: highlighted, onEnd: onFlashEnd))
    }
}

// MARK: - Drawing a line

/// One entry that is not part of a run, drawn by kind: a switch is a switch,
/// a verb is a bordered button beside its explanation, a fact is a line of
/// text, a nested block's heading is a label with its explanation.
struct SettingsEntryView: View {
    let entry: SettingsEntry
    let actions: SettingsActions
    @ObservedObject var state: SettingsWindowState
    var indent = false
    var dimmed = false
    var highlighted = false
    var onFlashEnd: () -> Void = {}

    private var row: SettingsRow { entry.row }

    var body: some View {
        switch row.kind {
        case .toggle(let action, let isOn):
            SettingsToggleRow(row: row, action: action, modelOn: isOn, actions: actions,
                              state: state, indent: indent, dimmed: dimmed,
                              highlighted: highlighted, onFlashEnd: onFlashEnd)
        case .send(let action, let value):
            verb { actions.sendAction(action: action, value: value) }
        case .custom(let custom):
            verb { actions.handleCustom(custom) }
        case .info:
            SettingsFactRow(row: row, indent: indent, dimmed: dimmed,
                            highlighted: highlighted, onFlashEnd: onFlashEnd)
        case .divider:
            EmptyView()
        case .submenu:
            SettingsRowShell(title: row.title, description: row.tooltip, tooltip: row.tooltip,
                             indent: indent, dimmed: dimmed || row.disabled,
                             highlighted: highlighted, onFlashEnd: onFlashEnd) {
                EmptyView()
            }
        case .pick(let action, let value, let selected):
            // A lone pick (a run of one) is a one-segment control.
            SettingsRowShell(indent: indent, dimmed: dimmed, highlighted: highlighted,
                             onFlashEnd: onFlashEnd) {
                SettingsSegmented(entries: [entry], selectedId: selected ? entry.id : nil) { _ in
                    actions.change(row: row, to: value)
                }
            }
        }
    }

    private func verb(_ press: @escaping () -> Void) -> some View {
        SettingsRowShell(description: row.tooltip, tooltip: row.tooltip,
                         indent: indent, dimmed: dimmed,
                         highlighted: highlighted, onFlashEnd: onFlashEnd) {
            SettingsBorderedButton(
                title: row.title,
                danger: SettingsControls.drawsDanger(row),
                checked: row.checked,
                tick: row.tick,
                disabled: row.disabled,
                alignment: row.tooltip.isEmpty ? .leading : .trailing,
                press: press)
                .modifier(SettingsSheetReturn(rowId: row.id, state: state, press: press))
                .modifier(SettingsAskAnchor(rowId: row.id, actions: actions, state: state))
        }
    }
}

/// One line of a card: an entry, a heading, a pick run, or a run of verbs
/// standing in a choice. Carries an anchor for every entry it draws and
/// flashes when a search jump lands on any of them.
struct SettingsLineView: View {
    let line: SettingsLine
    let actions: SettingsActions
    @ObservedObject var state: SettingsWindowState
    var indent = false
    var dimmed = false
    @Environment(\.settingsLink) private var link

    private var highlighted: Bool {
        guard let mark = state.highlightedRowId else { return false }
        return line.entryIds.contains(mark)
    }

    private func clearFlash() {
        if let mark = state.highlightedRowId, line.entryIds.contains(mark) {
            state.highlightedRowId = nil
        }
    }

    var body: some View {
        content
            .stalePicture(line.entryIds.contains(where: SettingsControls.goesByStdout.contains)
                          ? .live : link)
            .settingsAnchors(line.entryIds)
    }

    @ViewBuilder
    private var content: some View {
        switch line {
        case .entry(let entry):
            SettingsEntryView(entry: entry, actions: actions, state: state,
                              indent: indent, dimmed: dimmed,
                              highlighted: highlighted, onFlashEnd: clearFlash)
        case .heading(let entry):
            SettingsRowShell(title: entry.row.title, description: entry.row.tooltip,
                             tooltip: entry.row.tooltip, indent: indent, dimmed: dimmed,
                             highlighted: highlighted, onFlashEnd: clearFlash) {
                EmptyView()
            }
        case .picks(let heading, let action, let run):
            SettingsRowShell(title: heading?.row.title ?? "",
                             description: heading?.row.tooltip ?? "",
                             tooltip: heading?.row.tooltip ?? "",
                             indent: indent, dimmed: dimmed,
                             highlighted: highlighted, onFlashEnd: clearFlash) {
                pickControl(action: action, run: run)
            }
        case .choices(let heading, let run, let segmented):
            SettingsRowShell(title: heading?.row.title ?? "",
                             description: heading?.row.tooltip ?? "",
                             tooltip: heading?.row.tooltip ?? "",
                             indent: indent, dimmed: dimmed,
                             highlighted: highlighted, onFlashEnd: clearFlash) {
                if segmented {
                    SettingsSegmented(entries: run,
                                      selectedId: run.first(where: \.row.checked)?.id) { entry in
                        if case .custom(let custom) = entry.row.kind {
                            actions.handleCustom(custom)
                        }
                    }
                } else {
                    // Side by side, each title on one line, where the row
                    // has room; otherwise stacked one a line at the
                    // button's width — never squeezed until a title (the
                    // agent pack's "Web — overwrite files?") breaks one
                    // letter a line.
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: 6) {
                            ForEach(run) { entry in
                                choiceButton(entry).fixedSize()
                            }
                        }
                        VStack(alignment: .leading, spacing: 6) {
                            ForEach(run) { entry in
                                choiceButton(entry, fullWidth: true)
                            }
                        }
                        .frame(maxWidth: SettingsBorderedButton.maxWidth)
                    }
                }
            }
        }
    }

    private func choiceButton(_ entry: SettingsEntry, fullWidth: Bool = false) -> some View {
        SettingsBorderedButton(title: entry.row.title,
                               checked: entry.row.checked,
                               tick: entry.row.tick,
                               disabled: entry.row.disabled,
                               fullWidth: fullWidth) {
            if case .custom(let custom) = entry.row.kind {
                actions.handleCustom(custom)
            }
        }
        .modifier(SettingsAskAnchor(rowId: entry.row.id, actions: actions, state: state))
    }

    @ViewBuilder
    private func pickControl(action: String, run: [SettingsEntry]) -> some View {
        let selected = run.first { entry in
            if case .pick(_, _, let on) = entry.row.kind { return on }
            return false
        }
        if run.count <= SettingsControls.segmentedLimit {
            SettingsSegmented(entries: run, selectedId: selected?.id) { entry in
                if case .pick(_, let value, _) = entry.row.kind {
                    actions.change(row: entry.row, to: value)
                }
            }
        } else {
            SettingsPopUp(cell: SettingsModelsTable.Cell(action: action, choices: run,
                                                         selected: selected),
                          actions: actions)
        }
    }
}

/// A card of lines with hairlines between them. `indentIds` / `dimIds` name
/// the lines drawn indented or dimmed (by `SettingsLine.id`).
struct SettingsLinesCard: View {
    let lines: [SettingsLine]
    let actions: SettingsActions
    @ObservedObject var state: SettingsWindowState
    var indentIds: Set<String> = []
    var dimIds: Set<String> = []

    var body: some View {
        SettingsCard {
            ForEach(Array(lines.enumerated()), id: \.element.id) { index, line in
                if index > 0 { SettingsHairline() }
                SettingsLineView(line: line, actions: actions, state: state,
                                 indent: indentIds.contains(line.id),
                                 dimmed: dimIds.contains(line.id))
            }
        }
    }
}

/// Whether the picture behind this window is live: rows that go through Dark
/// Army grey while it is silent.
private struct SettingsLinkKey: EnvironmentKey {
    static let defaultValue = WindowLink.live
}

extension EnvironmentValues {
    var settingsLink: WindowLink {
        get { self[SettingsLinkKey.self] }
        set { self[SettingsLinkKey.self] = newValue }
    }
}
