import AppKit
import SwiftUI

/// What the editor holds while a flag is being made or changed. Strings and
/// switches only: the daemon validates every word of it.
struct FlagDraft: Equatable {
    var key = ""
    var description = ""
    var location = ""
    var enabled = true
    var everyProject = true
    var projects: Set<String> = []
    var fromVersion = ""
    var fromCommit = ""
    var mac = false
    var phones: Set<String> = []
    /// One person's label per line; the project's own code recognises them.
    var people = ""
    /// The revision the editor opened at; the save's guard.
    var revision = 0

    init() {}

    init(flag: FeatureFlag) {
        key = flag.key
        description = flag.description
        location = flag.location
        enabled = flag.enabled
        everyProject = flag.projects.isEmpty
        projects = Set(flag.projects)
        fromVersion = flag.fromVersion
        fromCommit = flag.fromCommit
        mac = flag.audiences.contains("mac")
        phones = Set(flag.audiences.compactMap {
            $0.hasPrefix("phone:") ? String($0.dropFirst("phone:".count)) : nil
        })
        people = flag.audiences.compactMap {
            $0.hasPrefix("person:") ? String($0.dropFirst("person:".count)) : nil
        }.joined(separator: "\n")
        revision = flag.revision
    }

    /// The wire form of the audiences: `mac`, `phone:<id>`, `person:<label>`.
    var audienceList: [String] {
        var out: [String] = []
        if mac { out.append("mac") }
        out += phones.sorted().map { "phone:\($0)" }
        out += people.split(separator: "\n")
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty }
            .map { "person:\($0)" }
        return out
    }
}

/// What the Flags window sends and asks. A test stands in for it.
struct FlagsCalls {
    var save: @MainActor (_ draft: FlagDraft, _ revision: Int?) async -> DaemonClient.FlagWriteReply
    var delete: @MainActor (_ key: String, _ revision: Int) async -> DaemonClient.FlagWriteReply
    var report: @MainActor () async -> FlagReport?

    @MainActor
    static func live(_ client: DaemonClient) -> FlagsCalls {
        FlagsCalls(
            save: { [weak client] draft, revision in
                await client?.flagSave(draft, expectedRevision: revision)
                    ?? DaemonClient.FlagWriteReply()
            },
            delete: { [weak client] key, revision in
                await client?.flagDelete(key: key, expectedRevision: revision)
                    ?? DaemonClient.FlagWriteReply()
            },
            report: { [weak client] in await client?.flagReport() })
    }
}

/// The flag being edited, and the one question before words or a flag go.
/// What is typed stays while Dark Army runs, over a close of the window.
@MainActor
final class FlagsWindowState: ObservableObject {
    /// The window is on screen: the report is fetched only while it is.
    @Published var visible = false
    @Published private(set) var selected: String?
    @Published private(set) var creating = false
    @Published var draft = FlagDraft()
    /// The draft as last loaded, to tell an edit from a flag that moved.
    @Published private(set) var baseline = FlagDraft()
    /// The person's own version after a conflict, until the next save.
    @Published private(set) var typed: FlagDraft?
    @Published private(set) var report = FlagReport()
    @Published private(set) var reportLoaded = false
    @Published private(set) var reportFailed = false
    @Published private(set) var saving = false
    @Published private(set) var detail = ""
    @Published private(set) var ask: LookAsk?
    @Published var query = ""

    private let calls: FlagsCalls
    private let count: @MainActor (_ answer: String) -> Void
    /// Steps with every flag shown, so a late answer never lands on another.
    private var turn = 0
    /// Whether the flag on show was in the list, so its absence means it went.
    private var seen = false
    private var acted = false

    init(calls: FlagsCalls, count: @escaping @MainActor (String) -> Void = {
        PanelAnalytics.track("settings_question_answered",
                             ["question": "delete_flag", "answer": $0])
    }) {
        self.calls = calls
        self.count = count
    }

    var dirty: Bool { draft != baseline }
    /// Words that a move to another flag would lose.
    var unsaved: Bool { dirty || typed != nil }
    var isEditing: Bool { creating || selected != nil }
    /// The flag's name in a sentence.
    var name: String { selected ?? (draft.key.isEmpty ? "the new flag" : draft.key) }

    func load(_ flag: FeatureFlag) {
        turn += 1
        creating = false
        selected = flag.key
        draft = FlagDraft(flag: flag)
        baseline = draft
        typed = nil
        detail = ""
        ask = nil
        seen = true
    }

    func startNew() {
        turn += 1
        creating = true
        selected = nil
        draft = FlagDraft()
        baseline = draft
        typed = nil
        detail = ""
        ask = nil
        seen = false
    }

    private func clear() {
        turn += 1
        creating = false
        selected = nil
        draft = FlagDraft()
        baseline = draft
        typed = nil
        detail = ""
        ask = nil
        seen = false
    }

    // MARK: - The two questions

    /// Shows a flag; with unsaved words it asks first.
    func choose(_ flag: FeatureFlag) {
        guard creating || flag.key != selected else { return }
        leave(for: flag.key) { [weak self] in self?.load(flag) }
    }

    func chooseNew() {
        guard !creating else { return }
        leave(for: "") { [weak self] in self?.startNew() }
    }

    private func leave(for target: String, then go: @escaping () -> Void) {
        guard unsaved else {
            go()
            return
        }
        ask = LookAsk(id: Self.leaveId(target), title: "Leave without saving?",
                      detail: "Your changes to \(name) are not saved.",
                      act: "Leave", keep: "Keep editing", perform: go)
    }

    static func leaveId(_ target: String) -> String { "leave:\(target)" }
    static let deleteId = "delete"

    func askDelete() {
        guard let key = selected, !saving else { return }
        let revision = baseline.revision
        acted = false
        ask = LookAsk(id: Self.deleteId, title: "Delete \(key)?",
                      detail: "Projects that still check it will treat it as off. "
                          + "This cannot be taken back.",
                      act: "Delete", keep: "Keep it") { [weak self] in
            guard let self else { return }
            self.acted = true
            self.count("act")
            Task { await self.delete(key, revision: revision) }
        }
    }

    /// The pop-up went. It goes before its act runs, so Keep is counted a
    /// turn later, and only when no act followed.
    func dismissAsk() {
        let was = ask?.id
        ask = nil
        guard was == Self.deleteId else { return }
        DispatchQueue.main.async { [weak self] in
            guard let self, !self.acted else { return }
            self.count("keep")
        }
    }

    /// The question where it is asked: each place shows only its own.
    func asking(_ id: String) -> Binding<LookAsk?> {
        Binding(get: { [weak self] in self?.ask?.id == id ? self?.ask : nil },
                set: { [weak self] now in
                    if now == nil, self?.ask?.id == id { self?.dismissAsk() }
                })
    }

    // MARK: - The live list

    /// The list moved: pick up a flag somebody else changed, but never over
    /// what is typed. A flag deleted elsewhere leaves its words as a new one.
    func resync(_ section: FlagsSection) {
        guard section.available, let key = selected, !creating, !saving else { return }
        if let flag = section.flag(key: key) {
            guard !dirty else {
                seen = true
                return
            }
            guard FlagDraft(flag: flag) != baseline else {
                seen = true
                return
            }
            let mine = typed, words = detail
            load(flag)
            if mine != nil {
                typed = mine
                detail = words
            }
        } else if seen {
            guard unsaved else {
                clear()
                return
            }
            let words = dirty ? draft : typed ?? draft
            startNew()
            draft = words
            draft.revision = 0
            detail = "\(key) was deleted elsewhere. Your words are kept here as a new flag."
        }
    }

    // MARK: - The calls

    var canSave: Bool { !saving && (dirty || creating) && ask == nil }

    func save() async {
        guard canSave else { return }
        let mine = turn
        let sent = draft
        let isNew = creating
        saving = true
        defer { saving = false }
        let reply = await calls.save(sent, isNew ? nil : sent.revision)
        guard mine == turn else { return }
        guard reply.ok else {
            detail = reply.detail.isEmpty ? "The flag was not saved." : reply.detail
            if !isNew, let current = reply.current {
                // Somebody changed it: what is stored is drawn, and the
                // person's own version stays one press away.
                let words = detail, own = draft
                load(current)
                typed = own
                detail = words
            }
            return
        }
        typed = nil
        detail = ""
        var saved = sent
        saved.revision = isNew ? 1 : sent.revision + 1
        // Words typed while it was on the wire stay, as not saved yet.
        var now = draft
        now.revision = saved.revision
        creating = false
        if isNew { seen = false }
        selected = sent.key
        now.key = sent.key
        baseline = saved
        draft = now
        await loadReport()
    }

    /// Back to the person's version, at the revision just read.
    func showTyped() {
        guard var own = typed else { return }
        own.revision = baseline.revision
        draft = own
        typed = nil
        detail = ""
    }

    private func delete(_ key: String, revision: Int) async {
        guard selected == key, !saving else { return }
        let mine = turn
        saving = true
        defer { saving = false }
        let reply = await calls.delete(key, revision)
        guard mine == turn else { return }
        guard !reply.ok else {
            clear()
            return
        }
        let words = reply.detail.isEmpty ? "The flag was not deleted." : reply.detail
        if let current = reply.current {
            let own = dirty ? draft : typed
            load(current)
            typed = own
        }
        detail = words
    }

    /// Fetched when the window opens, after a save, and when the section or a
    /// head moves while it is on screen; never while hidden.
    func loadReport() async {
        guard visible else { return }
        let fetched = await calls.report()
        reportFailed = fetched == nil
        if let fetched {
            report = fetched
            reportLoaded = true
        }
    }

    // MARK: - Keys

    /// Escape: the search, then the window. The question takes its own.
    func escape(close: () -> Void) {
        if !query.isEmpty { query = "" } else { close() }
    }
}

/// The list's groups and the words on a row, from the flag's own fields.
enum FlagsRules {
    struct Group: Identifiable, Equatable {
        let id: String
        let title: String
        let flags: [FeatureFlag]
    }

    static func groups(_ section: FlagsSection, query: String) -> [Group] {
        let asked = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let shown = section.flags.filter { flag in
            asked.isEmpty || [flag.key, flag.description, flag.location]
                .contains { $0.lowercased().contains(asked) }
        }
        var single: [String: [FeatureFlag]] = [:]
        for flag in shown where flag.projects.count == 1 {
            single[flag.projects[0], default: []].append(flag)
        }
        let everywhere = Group(id: "every", title: "Every project",
                               flags: shown.filter(\.projects.isEmpty))
        let several = Group(id: "several", title: "Several projects",
                            flags: shown.filter { $0.projects.count > 1 })
        let own = single.map { root, flags in
            Group(id: root, title: project(root, section), flags: flags)
        }.sorted { ($0.title, $0.id) < ($1.title, $1.id) }
        return ([everywhere] + own + [several]).filter { !$0.flags.isEmpty }
    }

    static func project(_ root: String, _ section: FlagsSection) -> String {
        let name = section.projects.first { $0.root == root }?.project ?? ""
        return name.isEmpty ? URL(fileURLWithPath: root).lastPathComponent : name
    }

    /// "On · everyone", "On from 1.8 · this Mac", "Off".
    static func line(_ flag: FeatureFlag) -> String {
        guard flag.enabled else { return "Off" }
        var head = "On"
        if !flag.fromVersion.isEmpty { head += " from \(flag.fromVersion)" }
        if !flag.fromCommit.isEmpty {
            head += (flag.fromVersion.isEmpty ? " from" : " and") + " commit "
                + flag.fromCommit.prefix(7)
        }
        return head + " · " + who(flag.audiences)
    }

    private static func who(_ audiences: [String]) -> String {
        guard !audiences.isEmpty else { return "everyone" }
        var out: [String] = []
        if audiences.contains("mac") { out.append("this Mac") }
        let phones = audiences.filter { $0.hasPrefix("phone:") }.count
        if phones > 0 { out.append(phones == 1 ? "1 phone" : "\(phones) phones") }
        out += audiences.filter { $0.hasPrefix("person:") }
            .map { String($0.dropFirst("person:".count)) }
        return out.joined(separator: ", ")
    }
}

/// The Flags window's content: the list, the editor and where each flag is on.
/// Whether a flag is on, and why, are the daemon's words.
struct FlagsView: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var state: FlagsWindowState
    @FocusState private var typingPeople: Bool

    static let listWidth: CGFloat = 236
    private static let labelWidth: CGFloat = 104

    private var section: FlagsSection { client.snapshot.flags }

    var body: some View {
        VStack(spacing: 0) {
            bar
                .padding(.leading, LookTitleBar.lights)
            HStack(alignment: .top, spacing: Look.Size.gap) {
                list
                    .frame(width: Self.listWidth)
                    .frame(maxHeight: .infinity)
                    .background(pane)
                editor
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .background(pane)
            }
            .padding(.horizontal, Look.Size.gap)
            .padding(.bottom, Look.Size.gap)
        }
        .onChange(of: section.revision) { _, _ in moved() }
        .onChange(of: heads) { _, _ in Task { await state.loadReport() } }
        .onChange(of: state.saving) { _, saving in if !saving { state.resync(section) } }
    }

    private var pane: some View {
        RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous).fill(Look.card)
    }

    /// Every project's short head: a commit anywhere is a reason to ask again.
    private var heads: [String] { section.projects.map { $0.root + $0.head } }

    private func moved() {
        state.resync(section)
        Task { await state.loadReport() }
    }

    // MARK: - The bar

    private var bar: some View {
        LookToolbar(title: "Flags", detail: "Switches your projects’ code checks") {
            LookSearchField(prompt: "Search flags", text: $state.query, tokens: .constant([]))
                .frame(width: 220)
            LookBarGroup([LookBarButton(id: "new", symbol: "plus", label: "New flag",
                                        enabled: section.available,
                                        action: { state.chooseNew() })])
                .lookAsk(state.asking(FlagsWindowState.leaveId("")))
        }
    }

    // MARK: - The list

    @ViewBuilder
    private var list: some View {
        let groups = FlagsRules.groups(section, query: state.query)
        if !section.available {
            LookFailed(title: "No flags to show",
                       detail: section.reason.isEmpty
                           ? "Dark Army is not publishing flags yet." : section.reason)
                .frame(maxHeight: .infinity)
        } else if section.flags.isEmpty {
            LookEmptyPage(symbol: "flag", title: "No flags yet",
                          detail: "A flag is a switch your code checks.",
                          verb: LookVerb(id: "first", title: "New flag", symbol: "plus",
                                         role: .outlined) { state.chooseNew() })
        } else if groups.isEmpty {
            LookEmptyPage(symbol: "magnifyingglass", title: "Nothing matches “\(state.query)”.",
                          detail: "The search reads names, descriptions and code locations.",
                          verb: LookVerb(id: "clear", title: "Clear search", role: .outlined) {
                              state.query = ""
                          })
        } else {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 2) {
                    ForEach(groups) { group in
                        Text(group.title)
                            .lookFont(.detail, .semibold)
                            .foregroundStyle(Look.muted)
                            .padding(.horizontal, 10)
                            .padding(.top, 10)
                            .padding(.bottom, 4)
                            .accessibilityAddTraits(.isHeader)
                        ForEach(group.flags) { row($0) }
                    }
                }
                .padding(6)
            }
        }
    }

    private func row(_ flag: FeatureFlag) -> some View {
        let chosen = state.selected == flag.key
        let shape = RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
        return DecryptButton { state.choose(flag) } label: {
            VStack(alignment: .leading, spacing: 2) {
                Text(flag.key)
                    .font(Theme.mono(Look.TypeSize.body, weight: .semibold))
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                Text(FlagsRules.line(flag))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .multilineTextAlignment(.leading)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 10)
            .padding(.vertical, 8)
            .background { if chosen { shape.fill(Look.selected) } }
            .contentShape(shape)
        }
        .buttonStyle(LookBareStyle(shape: shape))
        .accessibilityAddTraits(chosen ? .isSelected : [])
        .lookAsk(state.asking(FlagsWindowState.leaveId(flag.key)))
    }

    // MARK: - The editor

    @ViewBuilder
    private var editor: some View {
        if state.isEditing {
            VStack(spacing: 0) {
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        head
                        fields
                        projectsPicker
                        audiencesPicker
                        whereItIsOn
                    }
                    .padding(Look.Size.edge)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                foot
                    .padding(.horizontal, Look.Size.edge)
                    .padding(.vertical, Look.Size.gap)
            }
        } else {
            LookEmptyPage(symbol: "flag", title: "Choose a flag",
                          detail: "Or make one with the plus button.")
        }
    }

    private var head: some View {
        HStack(alignment: .center, spacing: 12) {
            Text(state.creating ? "New flag" : state.selected ?? "")
                .font(state.creating ? LookType.lead.font()
                      : Theme.mono(Look.TypeSize.lead, weight: .semibold))
                .foregroundStyle(Look.text)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityAddTraits(.isHeader)
            Toggle("Switch", isOn: $state.draft.enabled)
                .labelsHidden()
                .toggleStyle(.switch)
                .tint(Look.accent.color(.dark, moreContrast: false))
                .clickable()
            Text(state.draft.enabled ? "On" : "Off")
                .lookFont(.body)
                .foregroundStyle(Look.text)
                .accessibilityHidden(true)
        }
    }

    private func line<Value: View>(_ label: String,
                                   @ViewBuilder _ value: () -> Value) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Text(label)
                .lookFont(.body)
                .foregroundStyle(Look.muted)
                .frame(width: Self.labelWidth, alignment: .leading)
                .padding(.top, 6)
            value()
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func box(_ name: String, _ text: Binding<String>, hint: String,
                     mono: Bool = false) -> some View {
        FlagBox(name: name, text: text, hint: hint, mono: mono)
    }

    private var fields: some View {
        VStack(alignment: .leading, spacing: 10) {
            if state.creating {
                line("Name") {
                    box("Name", $state.draft.key, hint: "The word your code checks", mono: true)
                }
            }
            line("Description") {
                box("Description", $state.draft.description, hint: "What it switches")
            }
            line("Code location") {
                box("Code location", $state.draft.location,
                    hint: "A file and a function", mono: true)
            }
            line("On from") {
                HStack(spacing: 8) {
                    box("On from version", $state.draft.fromVersion, hint: "Any version")
                    Text("and commit").lookFont(.body).foregroundStyle(Look.muted).fixedSize()
                    box("On from commit", $state.draft.fromCommit, hint: "Any commit", mono: true)
                }
            }
        }
    }

    // MARK: - Projects

    private var projectsPicker: some View {
        line("Projects") {
            WrapLayout(spacing: 6, lineSpacing: 6) {
                if state.draft.everyProject || state.draft.projects.isEmpty {
                    chip("Every project", remove: nil)
                } else {
                    ForEach(state.draft.projects.sorted(), id: \.self) { root in
                        chip(FlagsRules.project(root, section)) { drop(root) }
                    }
                }
                Menu {
                    Toggle("Every project", isOn: Binding(
                        get: { state.draft.everyProject || state.draft.projects.isEmpty },
                        set: { every in if every { state.draft.everyProject = true } }))
                    Divider()
                    ForEach(client.snapshot.enrollment.enrolled) { project in
                        Toggle(project.label.isEmpty ? project.root : project.label,
                               isOn: Binding(get: { isOn(project.root) },
                                             set: { $0 ? add(project.root) : drop(project.root) }))
                    }
                } label: {
                    HStack(spacing: 5) {
                        Image(systemName: "plus").accessibilityHidden(true)
                        Text("Add")
                    }
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.muted)
                    .padding(.horizontal, 8)
                    .frame(minHeight: Look.Size.small)
                    .contentShape(Rectangle())
                }
                .menuStyle(.button)
                .buttonStyle(.plain)
                .menuIndicator(.hidden)
                .fixedSize()
                .clickable()
                .accessibilityLabel("Choose the projects")
            }
        }
    }

    private func isOn(_ root: String) -> Bool {
        !state.draft.everyProject && state.draft.projects.contains(root)
    }

    private func add(_ root: String) {
        if state.draft.everyProject { state.draft.projects = [] }
        state.draft.everyProject = false
        state.draft.projects.insert(root)
    }

    /// None left is every project, as the daemon reads it, and it says so.
    private func drop(_ root: String) {
        state.draft.projects.remove(root)
        if state.draft.projects.isEmpty { state.draft.everyProject = true }
    }

    private func chip(_ words: String, remove: (() -> Void)?) -> some View {
        let shape = Capsule(style: .continuous)
        return HStack(spacing: 4) {
            Text(words)
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.accent)
            if let remove {
                DecryptButton(action: remove) {
                    Image(systemName: "xmark")
                        .lookFont(.fine, .bold)
                        .foregroundStyle(Look.accent)
                        .frame(width: 18, height: 18)
                }
                .buttonStyle(LookBareStyle(shape: Circle()))
                .accessibilityLabel("Remove \(words)")
            }
        }
        .padding(.leading, 10)
        .padding(.trailing, remove == nil ? 10 : 5)
        .frame(minHeight: Look.Size.small)
        .background(shape.fill(Look.accentSoft))
    }

    // MARK: - Who gets it

    /// The phones to tick, and one this flag names that is no longer paired.
    private var phones: [(id: String, name: String)] {
        let paired = client.snapshot.devices.devices.map {
            (id: $0.id, name: $0.name.isEmpty ? "A phone" : $0.name)
        }
        let known = Set(paired.map(\.id))
        return paired + state.baseline.phones.union(state.draft.phones).subtracting(known)
            .sorted().map { (id: $0, name: "A phone that is no longer paired") }
    }

    private var audiencesPicker: some View {
        line("Who gets it") {
            VStack(alignment: .leading, spacing: 6) {
                Text("None ticked and nobody named means everyone.")
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .padding(.top, 6)
                Toggle("This Mac", isOn: $state.draft.mac)
                    .toggleStyle(.checkbox)
                    .clickable()
                ForEach(phones, id: \.id) { phone in
                    Toggle(phone.name, isOn: Binding(
                        get: { state.draft.phones.contains(phone.id) },
                        set: { on in
                            if on { state.draft.phones.insert(phone.id) }
                            else { state.draft.phones.remove(phone.id) }
                        }))
                        .toggleStyle(.checkbox)
                        .clickable()
                }
                TextEditor(text: $state.draft.people)
                    .scrollContentBackground(.hidden)
                    .focused($typingPeople)
                    .frame(height: 54)
                    .modifier(CardBox(on: typingPeople))
                    .accessibilityLabel("People")
                Text("People, one on each line. The project’s own code knows them.")
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .lookFont(.body)
            .foregroundStyle(Look.text)
        }
    }

    // MARK: - Where it is on

    private var whereItIsOn: some View {
        line("Where it is on") {
            VStack(alignment: .leading, spacing: 6) {
                if state.creating {
                    CardLine("Save the flag to see where it is on.", style: .body)
                } else if state.reportFailed {
                    LookRefused(words: "Dark Army could not read where it is on.",
                                retry: { Task { await state.loadReport() } })
                } else if !state.reportLoaded {
                    LookLoading("Reading where it is on").fixedSize()
                } else {
                    ForEach(state.report.projects) { projectRow($0) }
                }
            }
            .padding(.top, 6)
        }
    }

    private func projectRow(_ project: FlagReportProject) -> some View {
        let answer = project.flags.first { $0.key == state.selected }
        let on = answer?.on == true
        let build = [project.version, project.head].filter { !$0.isEmpty }.joined(separator: " ")
        return HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: on ? "checkmark.circle.fill" : "circle")
                .foregroundStyle(on ? Look.accent : Look.muted)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 1) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(project.project).foregroundStyle(Look.text)
                    Text(build).lookFont(.fine).foregroundStyle(Look.muted)
                }
                Text(on ? "On" : answer?.why ?? "Not known yet")
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .lookFont(.body)
        .accessibilityElement(children: .combine)
    }

    // MARK: - The foot

    private var foot: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !state.detail.isEmpty || state.typed != nil {
                HStack(spacing: 8) {
                    LookRefused(words: state.detail)
                    if state.typed != nil {
                        LookVerbButton(verb: LookVerb(id: "typed", title: "Show what I typed",
                                                      role: .outlined) { state.showTyped() })
                    }
                }
            }
            HStack(spacing: 10) {
                if !state.creating {
                    LookVerbButton(verb: LookVerb(id: "delete", title: "Delete\u{2026}",
                                                  role: .destructive) { state.askDelete() })
                        .disabled(state.saving || !section.available)
                        .lookAsk(state.asking(FlagsWindowState.deleteId))
                }
                Spacer(minLength: 8)
                if state.unsaved {
                    Text("Not saved yet").lookFont(.detail).foregroundStyle(Look.muted)
                }
                LookVerbButton(verb: LookVerb(id: "save", title: state.saving ? "Saving\u{2026}" : "Save",
                                              role: .main, key: "⌘S") { save() })
                    .disabled(!state.canSave || !section.available)
                    .background {
                        LookChord(character: "s") { _ in
                            if NSApp.currentEvent?.isARepeat != true { save() }
                            return true
                        }
                    }
            }
        }
    }

    private func save() {
        guard section.available else { return }
        Task { await state.save() }
    }
}

/// One text box of the editor, its name beside it.
private struct FlagBox: View {
    let name: String
    @Binding var text: String
    let hint: String
    let mono: Bool
    @FocusState private var typing: Bool

    var body: some View {
        TextField("", text: $text, prompt: Text(hint).foregroundStyle(Look.muted))
            .focused($typing)
            .font(mono ? Theme.mono(Look.TypeSize.body) : LookType.body.font())
            .modifier(CardBox(on: typing))
            .accessibilityLabel(name)
    }
}
