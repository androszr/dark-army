import SwiftUI

/// The Menu's Scouting screen: an **Ideas | Reports** switch, Ideas first
/// where the Mac serves the Scouting page (`scouting_supported`), and
/// today's scout-report list otherwise (`ScoutReportsView`, unchanged and
/// one tap away). Ideas are the daemon's words drawn verbatim
/// (`ScoutingModels.swift`); the ticking rule is `ScoutingRules`, byte-equal
/// with the Mac's.
struct ScoutingScreen: View {
    @ObservedObject var client: PhoneClient

    enum Mode: String, CaseIterable, Identifiable {
        case ideas = "Ideas"
        case reports = "Reports"
        var id: String { rawValue }
    }

    @State private var mode: Mode = .ideas

    var body: some View {
        if client.snapshot.board.scoutingSupported {
            VStack(spacing: 0) {
                Picker("Scouting", selection: $mode) {
                    ForEach(Mode.allCases) { Text($0.rawValue).tag($0) }
                }
                .pickerStyle(.segmented)
                .padding(.horizontal, 14)
                .padding(.vertical, 8)
                switch mode {
                case .ideas: ScoutingIdeasView(client: client)
                case .reports: ScoutReportsView(client: client)
                }
            }
            .background(Theme.bg)
            .navigationTitle("scouting")
            .navigationBarTitleDisplayMode(.inline)
            .toolbarBackground(Theme.bar, for: .navigationBar)
            .toolbarBackground(.visible, for: .navigationBar)
        } else {
            ScoutReportsView(client: client)
        }
    }
}

/// The ideas list: add-a-link line, pages still being read, then each
/// source with its ranked ideas to tick, plan or delete. Asked when the tab
/// appears, on pull-to-refresh and after the screen's own writes — never on
/// the poll or the background refresh.
struct ScoutingIdeasView: View {
    @ObservedObject var client: PhoneClient
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @StateObject private var arm = Arm()
    @State private var list = ScoutingList()
    @State private var loaded = false
    @State private var failed = false
    @State private var pulling = false
    @State private var selection: Set<String> = []
    @State private var expanded: Set<String> = []
    /// Scouted pages whose ideas are shown: every page starts folded each
    /// time the screen is entered and opens on a tap on its heading.
    @State private var openSources: Set<String> = []
    @State private var link = ""
    @State private var working = false
    @State private var words = ""
    @State private var task: Task<Void, Never>?

    private var order: [String] { list.openKeys }
    private var joined: String { ScoutingRules.joined(selection, order: order) }

    var body: some View {
        List {
            if pulling {
                AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                 spoken: "Checking with the Mac")
                    .id("refresh")
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            addLine
                .listRowInsets(EdgeInsets(top: 6, leading: 14, bottom: 6, trailing: 14))
                .listRowSeparator(.hidden)
                .listRowBackground(Theme.bg)
            if failed {
                Text("The Mac did not answer.")
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.amber)
                    .listRowInsets(EdgeInsets(top: 6, leading: 14, bottom: 6, trailing: 14))
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
                RetryButton { Task { await load() } }
                    .listRowInsets(EdgeInsets(top: 0, leading: 14, bottom: 6, trailing: 14))
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            if loaded, !failed, !list.available {
                Text(list.detail.isEmpty ? "The Mac could not read scouting just now." : list.detail)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.amber)
                    .listRowInsets(EdgeInsets(top: 6, leading: 14, bottom: 6, trailing: 14))
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            ForEach(list.pending) { row in
                pendingRow(row)
                    .listRowInsets(EdgeInsets(top: 4, leading: 14, bottom: 4, trailing: 14))
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            if loaded, !failed, list.available, list.sources.isEmpty, list.pending.isEmpty {
                CommentLine(text: "no pages scouted yet — paste a link above")
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            } else if !loaded, !failed {
                CommentLine(text: "reading the ideas…")
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            ForEach(list.sources) { source in
                let isOpen = openSources.contains(source.id)
                Section {
                    if isOpen {
                        if !source.inspiration.isEmpty {
                            VStack(alignment: .leading, spacing: 4) {
                                Text("THE BIG PICTURE")
                                    .font(Theme.mono(10, weight: .semibold))
                                    .foregroundStyle(Theme.faint)
                                Text(source.inspiration)
                                    .font(Theme.Text.body.prose())
                                    .foregroundStyle(Theme.text)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            .listRowInsets(EdgeInsets(top: 8, leading: 14, bottom: 8, trailing: 14))
                            .listRowSeparator(.hidden)
                            .listRowBackground(Theme.bg)
                        }
                        ForEach(source.ideas) { idea in
                            ideaRow(idea)
                                .listRowInsets(EdgeInsets(top: 8, leading: 14, bottom: 8, trailing: 14))
                                .listRowSeparator(.hidden)
                                .listRowBackground(Theme.bg)
                        }
                    }
                } header: {
                    DecryptButton {
                        if isOpen { openSources.remove(source.id) }
                        else { openSources.insert(source.id) }
                    } label: {
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Image(systemName: isOpen ? "chevron.down" : "chevron.right")
                                .font(Theme.mono(11, weight: .semibold))
                                .foregroundStyle(Theme.faint)
                                .frame(width: 14)
                                .accessibilityHidden(true)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(source.title.isEmpty ? source.host : source.title)
                                    .font(Theme.Text.heading.prose(.semibold))
                                    .foregroundStyle(Theme.text)
                                    .multilineTextAlignment(.leading)
                                    .fixedSize(horizontal: false, vertical: true)
                                Text("\(source.host) · \(source.fetched) · \(source.open) open · \(source.planned) planned")
                                    .font(Theme.mono(11))
                                    .foregroundStyle(Theme.faint)
                            }
                            Spacer(minLength: 0)
                        }
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityHint(isOpen ? "Folds this page's ideas" : "Shows this page's ideas")
                    .textCase(nil)
                }
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .background(Theme.bg)
        .safeAreaInset(edge: .bottom) {
            if !selection.isEmpty { selectionBar }
        }
        .decryptSurface("ScoutingIdeasView")
        .task { await load() }
        .refreshable {
            PhoneAnalytics.shared.pulled()
            pulling = true
            await load()
            pulling = false
        }
        .onDisappear {
            arm.disarm()
            task?.cancel()
        }
    }

    // MARK: the add line

    private var addLine: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                TextField("Paste an article link", text: $link)
                    .keyboardType(.URL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .font(Theme.mono(13))
                    .foregroundStyle(Theme.text)
                    .padding(.horizontal, 8)
                    .frame(minHeight: 44)
                    .overlay(Rectangle().strokeBorder(Theme.control, lineWidth: 1))
                    .hidesKeyboard()
                    .onSubmit { add() }
                DecryptButton("Add") { add() }
                    .buttonStyle(AlarmOutline(color: Theme.phosphor, size: 12))
                    .disabled(link.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
            if !words.isEmpty {
                Text(words)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func add() {
        let url = link.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !url.isEmpty else { return }
        // The field empties as the link is sent and an add never holds the
        // add line, so a second link pasted while the Mac is still making the
        // first card is neither ignored nor wiped by the first reply. Its own
        // task, never the shared one: a later add or load must not cancel it.
        link = ""
        words = "Adding that page…"
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.scoutingAdd,
                                           fields: ["url": url])
            if !result.ok, link.isEmpty { link = url }
            if result.ok {
                words = result.detail.isEmpty ? "The Mac is reading that page." : result.detail
            } else {
                words = result.detail
            }
            await load()
        }
    }

    // MARK: pending and ideas

    private func pendingRow(_ row: ScoutingPending) -> some View {
        DecryptButton(action: { open(row.cardId) }) {
            VStack(alignment: .leading, spacing: 2) {
                Text(row.title.isEmpty ? "Scouting" : row.title)
                    .font(Theme.Text.body.prose(.medium))
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
                Text(row.line)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityHint("Opens the card")
    }

    private func ideaRow(_ idea: ScoutingIdea) -> some View {
        let ticked = selection.contains(idea.key)
        let isOpen = expanded.contains(idea.key)
        return VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .top, spacing: 10) {
                if ScoutingRules.selectable(state: idea.state) {
                    DecryptButton(action: { toggle(idea.key) }) {
                        Image(systemName: ticked ? "checkmark.circle.fill" : "circle")
                            .font(Theme.mono(22))
                            .foregroundStyle(ticked ? Theme.phosphor : Theme.dim)
                            .frame(width: 44, height: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(ticked ? "Untick \(idea.title)" : "Tick \(idea.title)")
                }
                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 8) {
                        Text(String(format: "%02d", idea.rank))
                            .font(Theme.mono(11, weight: .semibold))
                            .foregroundStyle(Theme.faint)
                        Text(ScoutingRules.priorityWord(idea.priority))
                            .font(Theme.mono(10, weight: .semibold))
                            .foregroundStyle(idea.priority == "high" ? Theme.amber : Theme.faint)
                        if !ScoutingRules.kindWord(idea.kind).isEmpty {
                            Text(ScoutingRules.kindWord(idea.kind))
                                .font(Theme.mono(10, weight: .semibold))
                                .foregroundStyle(idea.kind == "direction" ? Theme.phosphor : Theme.faint)
                        }
                        if !idea.effort.isEmpty {
                            Text("effort " + idea.effort)
                                .font(Theme.mono(10))
                                .foregroundStyle(Theme.faint)
                        }
                    }
                    Text(idea.title)
                        .font(Theme.Text.body.prose(.medium))
                        .foregroundStyle(Theme.text)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(idea.summary)
                        .font(Theme.Text.body.prose())
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                    if idea.state == "planned" {
                        DecryptButton(action: { open(idea.cardId) }) {
                            Text("PLANNED · " + idea.cardLine)
                                .font(Theme.mono(10, weight: .semibold))
                                .foregroundStyle(Theme.phosphor)
                                .fixedSize(horizontal: false, vertical: true)
                                .frame(minHeight: 44, alignment: .leading)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityHint("Opens the card")
                    }
                    DisclosureGroup(isExpanded: Binding(
                        get: { isOpen },
                        set: { expanded = $0 ? expanded.union([idea.key])
                                              : expanded.subtracting([idea.key]) })) {
                        VStack(alignment: .leading, spacing: 4) {
                            ForEach(Array(idea.insights.enumerated()), id: \.offset) { _, line in
                                Text("• " + line)
                                    .font(Theme.Text.body.prose())
                                    .foregroundStyle(Theme.text)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            if !idea.touches.isEmpty {
                                Text("Touches: " + idea.touches.joined(separator: ", "))
                                    .font(Theme.mono(10))
                                    .foregroundStyle(Theme.faint)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            if !idea.evidence.isEmpty {
                                Text("Evidence: " + idea.evidence)
                                    .font(Theme.mono(10))
                                    .foregroundStyle(Theme.faint)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                    } label: {
                        Text("Steps")
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.dim)
                    }
                    .tint(Theme.phosphor)
                }
            }
        }
    }

    private func open(_ cardId: String) {
        guard let card = client.snapshot.board.cards.first(where: { $0.id == cardId }) else {
            words = "That card is not on the board right now."
            return
        }
        words = ""
        sheets.show(.card(card))
    }

    // MARK: ticks and the bar

    private func toggle(_ key: String) {
        selection = ScoutingRules.toggled(selection, key)
        arm.disarm()
    }

    private var planArmed: Bool { arm.scoutingPlan == joined && !joined.isEmpty }
    private var deleteArmed: Bool { arm.scoutingDelete == joined && !joined.isEmpty }

    private var selectionBar: some View {
        let count = selection.count
        return VStack(spacing: 6) {
            if count > ScoutingRules.maxPlan {
                Text("Plan at most \(ScoutingRules.maxPlan) at a time.")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.amber)
            }
            HStack(spacing: 10) {
                DecryptButton(ScoutingRules.createTitle(count: count, armed: planArmed)) {
                    pressPlan()
                }
                .buttonStyle(AlarmOutline(color: planArmed ? Theme.alarm : Theme.phosphor, size: 12))
                .disabled(working || !ScoutingRules.createEnabled(count: count))
                DecryptButton(ScoutingRules.deleteTitle(count: count, armed: deleteArmed)) {
                    pressDelete()
                }
                .buttonStyle(AlarmOutline(color: deleteArmed ? Theme.alarm : Theme.dim, size: 12))
                .disabled(working)
                Spacer(minLength: 0)
                DecryptButton("Clear") {
                    selection = []
                    arm.disarm()
                }
                .buttonStyle(AlarmOutline(color: Theme.dim, size: 12))
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(Theme.bar)
    }

    private func pressPlan() {
        guard !working, ScoutingRules.createEnabled(count: selection.count) else { return }
        let keys = joined
        guard arm.confirm(.scoutingPlan, id: keys) else {
            arm.arm(.scoutingPlan, id: keys)
            return
        }
        send(PhoneActions.scoutingPlan, keys: keys,
             done: "Planning started on the Mac.")
    }

    private func pressDelete() {
        guard !working, !selection.isEmpty else { return }
        let keys = joined
        guard arm.confirm(.scoutingDelete, id: keys) else {
            arm.arm(.scoutingDelete, id: keys)
            return
        }
        send(PhoneActions.scoutingDelete, keys: keys, done: "Deleted.")
    }

    /// Sent now and never banked in the outbox: both verbs act on the Mac at
    /// the person's press or not at all.
    private func send(_ action: String, keys: String, done: String) {
        working = true
        words = ""
        task?.cancel()
        task = Task { @MainActor in
            let result = await client.post(action: action, fields: ["keys": keys])
            guard !Task.isCancelled else { return }
            working = false
            words = result.ok ? (result.detail.isEmpty ? done : result.detail) : result.detail
            if result.ok { selection = [] }
            await load()
        }
    }

    private func load() async {
        let fetched = await client.scoutingList()
        guard !Task.isCancelled else { return }
        if let fetched {
            list = fetched
            failed = false
            // A tick on an idea that is no longer open goes, and a reload
            // disarms.
            selection = ScoutingRules.pruned(selection, open: Set(fetched.openKeys))
            arm.disarm()
        } else if !loaded {
            failed = true
        }
        loaded = true
    }
}
