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

@MainActor
final class FlagsWindowState: ObservableObject {
    /// The window is on screen: the report is fetched only while it is.
    @Published var visible = false
    @Published var selected: String?
    @Published var creating = false
    @Published var draft = FlagDraft()
    /// The draft as last loaded, to tell an edit from a flag that moved.
    @Published var baseline = FlagDraft()
    @Published var report = FlagReport()
    @Published var reportLoaded = false
    @Published var loading = false
    @Published var saving = false
    @Published var detail = ""
    @Published var deleteArmed = false

    var dirty: Bool { draft != baseline }

    func load(_ flag: FeatureFlag) {
        creating = false
        selected = flag.key
        draft = FlagDraft(flag: flag)
        baseline = draft
        detail = ""
        deleteArmed = false
    }

    func startNew() {
        creating = true
        selected = nil
        draft = FlagDraft()
        baseline = draft
        detail = ""
        deleteArmed = false
    }
}

/// The Flags window's content: the list, the editor and where each flag is on.
/// It decides nothing — `summary`, `on` and `why` are the daemon's words.
struct FlagsView: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var state: FlagsWindowState

    private var section: FlagsSection { client.snapshot.flags }

    var body: some View {
        HStack(spacing: 0) {
            list
                .frame(width: 270)
            Rectangle().fill(Theme.line).frame(width: 1)
            editor
        }
        .background(Theme.bg)
        .onChange(of: section.revision) { _, _ in resync() }
        .onChange(of: heads) { _, _ in
            Task { await Self.loadReport(client: client, state: state) }
        }
    }

    /// Every project's short head: a commit anywhere is a reason to ask again.
    private var heads: [String] { section.projects.map { $0.root + $0.head } }

    // MARK: - The list

    private var list: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Flags")
                    .font(Theme.mono(12, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                Spacer(minLength: 0)
                Button("+ New flag") { state.startNew() }
                    .buttonStyle(.plain)
                    .clickable()
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                    .disabled(!section.available)
            }
            if !section.available {
                Text(section.reason.isEmpty
                     ? "Dark Army is not publishing flags yet." : section.reason)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.amber)
                    .textSelection(.enabled)
            }
            if section.flags.isEmpty {
                Blankslate(mark: .symbol("flag"),
                           heading: "No flags yet",
                           line: "A flag is a switch your code checks. Make one with + New flag.")
            } else {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 6) {
                        ForEach(section.flags) { flag in row(flag) }
                    }
                }
            }
        }
        .padding(14)
    }

    private func row(_ flag: FeatureFlag) -> some View {
        Button { state.load(flag) } label: {
            VStack(alignment: .leading, spacing: 2) {
                Text(flag.key)
                    .font(Theme.mono(12, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                Text(flag.summary)
                    .font(Theme.mono(11))
                    .foregroundStyle(flag.enabled ? Theme.dim : Theme.faint)
                    .lineLimit(2)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(8)
            .background(state.selected == flag.key ? Theme.well : Theme.bg)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
    }

    // MARK: - The editor

    @ViewBuilder
    private var editor: some View {
        if state.creating || state.selected != nil {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    fields
                    projectsPicker
                    audiencesPicker
                    buttons
                    if !state.detail.isEmpty {
                        Text(state.detail)
                            .font(Theme.mono(12))
                            .foregroundStyle(Theme.amber)
                            .textSelection(.enabled)
                    }
                    whereItIsOn
                }
                .padding(16)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        } else {
            Text("Pick a flag, or make one.")
                .font(Theme.mono(12))
                .foregroundStyle(Theme.dim)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    private func field(_ title: String, _ text: Binding<String>,
                       hint: String = "", editable: Bool = true) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(title)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
            TextField(hint, text: text)
                .textFieldStyle(.plain)
                .font(Theme.mono(12))
                .foregroundStyle(editable ? Theme.phosphor : Theme.faint)
                .disabled(!editable)
                .padding(6)
                .background(Theme.well)
        }
    }

    private var fields: some View {
        VStack(alignment: .leading, spacing: 10) {
            field("Key", $state.draft.key, hint: "the string your code checks",
                  editable: state.creating)
            field("Description", $state.draft.description)
            field("Code location", $state.draft.location,
                  hint: "a file and function, for the next reader")
            Button { state.draft.enabled.toggle() } label: {
                Text(state.draft.enabled ? "Switch: on" : "Switch: off")
                    .font(Theme.mono(12, weight: .semibold))
                    .foregroundStyle(state.draft.enabled ? Theme.phosphor : Theme.dim)
            }
            .buttonStyle(.plain)
            .clickable()
            .accessibilityLabel("Switch")
            .accessibilityValue(state.draft.enabled ? "on" : "off")
            field("On from version", $state.draft.fromVersion,
                  hint: "e.g. 1.2.0 — empty for any release")
            field("On from commit", $state.draft.fromCommit,
                  hint: "a commit hash — empty for any commit")
        }
    }

    private func check(_ label: String, _ isOn: Bool,
                       _ flip: @escaping () -> Void) -> some View {
        Button(action: flip) {
            Text((isOn ? "[x] " : "[ ] ") + label)
                .font(Theme.mono(12))
                .foregroundStyle(isOn ? Theme.phosphor : Theme.dim)
        }
        .buttonStyle(.plain)
        .clickable()
    }

    private var projectsPicker: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Projects")
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
            check("every project", state.draft.everyProject) {
                state.draft.everyProject.toggle()
            }
            if !state.draft.everyProject {
                ForEach(client.snapshot.enrollment.enrolled) { project in
                    check(project.label.isEmpty ? project.root : project.label,
                          state.draft.projects.contains(project.root)) {
                        if state.draft.projects.contains(project.root) {
                            state.draft.projects.remove(project.root)
                        } else {
                            state.draft.projects.insert(project.root)
                        }
                    }
                }
            }
        }
    }

    private var audiencesPicker: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Devices and people — none ticked means everyone")
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
            check("this Mac", state.draft.mac) { state.draft.mac.toggle() }
            ForEach(client.snapshot.devices.devices) { device in
                check(device.name.isEmpty ? "a phone" : device.name,
                      state.draft.phones.contains(device.id)) {
                    if state.draft.phones.contains(device.id) {
                        state.draft.phones.remove(device.id)
                    } else {
                        state.draft.phones.insert(device.id)
                    }
                }
            }
            Text("People — one label per line, for the project's own code")
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
            TextEditor(text: $state.draft.people)
                .font(Theme.mono(12))
                .foregroundStyle(Theme.phosphor)
                .scrollContentBackground(.hidden)
                .frame(minHeight: 50, maxHeight: 80)
                .padding(6)
                .background(Theme.well)
        }
    }

    private var buttons: some View {
        HStack(spacing: 16) {
            Button(state.saving ? "Saving…" : "Save") {
                Task { await save() }
            }
            .buttonStyle(.plain)
            .clickable()
            .font(Theme.mono(12, weight: .semibold))
            .foregroundStyle(Theme.phosphor)
            .disabled(state.saving || !section.available)
            if !state.creating {
                Button(state.deleteArmed ? "Delete — really?" : "Delete") {
                    if state.deleteArmed {
                        Task { await delete() }
                    } else {
                        state.deleteArmed = true
                    }
                }
                .buttonStyle(.plain)
                .clickable()
                .font(Theme.mono(12))
                .foregroundStyle(Theme.amber)
                .disabled(state.saving || !section.available)
                if state.deleteArmed {
                    Button("Keep it") { state.deleteArmed = false }
                        .buttonStyle(.plain)
                        .clickable()
                        .font(Theme.mono(12))
                        .foregroundStyle(Theme.dim)
                }
            }
        }
    }

    // MARK: - Where it is on

    @ViewBuilder
    private var whereItIsOn: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Where it is on")
                .font(Theme.mono(12, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
            if state.creating || state.selected == nil {
                Text("Save the flag to see where it is on.")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
            } else if state.loading && !state.reportLoaded {
                LoadingLine(text: "loading…", font: Theme.mono(12), color: Theme.dim)
            } else {
                ForEach(state.report.projects) { project in
                    projectRow(project)
                }
            }
        }
    }

    private func projectRow(_ project: FlagReportProject) -> some View {
        let answer = project.flags.first { $0.key == state.selected }
        let on = answer?.on == true
        return HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(project.project)
                .font(Theme.mono(12, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
            Text([project.version, project.head].filter { !$0.isEmpty }
                .joined(separator: " "))
                .font(Theme.mono(11))
                .foregroundStyle(Theme.faint)
            Spacer(minLength: 0)
            Text(on ? "on" : (answer?.why ?? "—"))
                .font(Theme.mono(11, weight: on ? .semibold : .regular))
                .foregroundStyle(on ? Theme.phosphor : Theme.dim)
        }
    }

    // MARK: - The calls

    /// The snapshot moved: pick up a flag somebody else changed, but never
    /// over what is being typed.
    private func resync() {
        if let key = state.selected, !state.creating, !state.dirty,
           let flag = section.flag(key: key) {
            state.load(flag)
        } else if let key = state.selected, !state.creating,
                  section.flag(key: key) == nil, !state.dirty {
            state.selected = nil
        }
        Task { await Self.loadReport(client: client, state: state) }
    }

    private func save() async {
        state.saving = true
        defer { state.saving = false }
        let creating = state.creating
        let reply = await client.flagSave(
            state.draft, expectedRevision: creating ? nil : state.draft.revision)
        if reply.ok {
            var saved = state.draft
            saved.revision = creating ? 1 : saved.revision + 1
            state.creating = false
            state.selected = saved.key
            state.draft = saved
            state.baseline = saved
            state.detail = ""
            await Self.loadReport(client: client, state: state)
            return
        }
        state.detail = reply.detail
        if !creating, let current = reply.current {
            // Somebody changed it: redraw with what is stored, words kept.
            let words = reply.detail
            state.load(current)
            state.detail = words
        }
    }

    private func delete() async {
        guard let key = state.selected else { return }
        state.saving = true
        defer { state.saving = false }
        let reply = await client.flagDelete(key: key,
                                            expectedRevision: state.draft.revision)
        state.deleteArmed = false
        if reply.ok {
            state.selected = nil
            state.draft = FlagDraft()
            state.baseline = state.draft
            state.detail = ""
            return
        }
        let words = reply.detail
        if let current = reply.current { state.load(current) }
        state.detail = words
    }

    /// Fetched when the window opens and when the section or a head moves
    /// while it is on screen — never on a timer, never while hidden.
    static func loadReport(client: DaemonClient, state: FlagsWindowState) async {
        guard state.visible else { return }
        state.loading = true
        defer { state.loading = false }
        if let report = await client.flagReport() {
            state.report = report
            state.reportLoaded = true
        }
    }
}
