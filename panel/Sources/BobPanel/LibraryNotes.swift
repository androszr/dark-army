import AppKit
import SwiftUI

// The Library's *Knowledge* and *Hard rules*: what is held for each project,
// the presses, the lists and the readers (`docs/panel-window-contract.md`,
// *The Library*). One project's answer never stands in for another's: every
// read, choice, draft and press is keyed on the project's root.

/// One onboarded project, named as the board names it.
struct LibraryProject: Equatable, Identifiable {
    var root = ""
    var name = ""
    var id: String { root }

    @MainActor
    static func named(_ root: String, in snapshot: Snapshot) -> LibraryProject {
        let label = snapshot.enrollment.enrolled.first { $0.root == root }?.label ?? ""
        let name = snapshot.board.projects.first { $0.root == root }?.name
            ?? (label.isEmpty ? URL(fileURLWithPath: root).lastPathComponent : label)
        return LibraryProject(root: root, name: name)
    }

    /// The projects a list shows: the one in the search field, else the ones
    /// chosen in the sidebar, else all.
    @MainActor
    static func shown(_ snapshot: Snapshot, scope: Set<String>,
                      token: LibraryProject?) -> [LibraryProject] {
        if let token { return [token] }
        return snapshot.enrollment.enrolled.map { named($0.root, in: snapshot) }
            .filter { scope.isEmpty || scope.contains($0.name) }
    }
}

struct NoteID: Hashable {
    var root = ""
    var key = ""
    var id: String { "\(root)\u{1}\(key)" }
}

struct NoteDraft: Equatable {
    var question = ""
    var answer = ""
}

enum NotePress: String {
    case confirm, archive

    var title: String { self == .confirm ? "Confirm" : "Mark as archived" }
    var going: String { self == .confirm ? "Confirming" : "Archiving" }
    var done: String { self == .confirm ? "Confirmed" : "Archived" }
}

/// The one Prep card *Ask for a check* files: up to twenty of the rules that
/// are only in words. Its token is made from the project and those rules, so
/// asking twice files nothing new.
struct HardRulesAsk: Equatable {
    static let listed = 20
    static let ruleChars = 240

    var count = 0
    var title = ""
    var summary = ""
    var notes = ""
    var token = ""

    init?(_ report: HardRulesReport, project: LibraryProject) {
        let words = report.rules.filter { HardRuleGroup.of($0.kind) == .proseOnly }
        guard !words.isEmpty else { return nil }
        count = words.count
        title = count == 1 ? "Add a check for 1 rule that is only in words"
            : "Add checks for \(count) rules that are only in words"
        summary = count == 1
            ? "One hard rule of \(project.name) is only written down. Nothing checks it, so an agent can miss it."
            : "\(count) hard rules of \(project.name) are only written down. Nothing checks them, so an agent can miss one."
        var lines = [
            summary, "",
            "Add a check for each one that can have one: a test, a hook, a CI step or a refused command. Say which ones have to stay a matter of judgement.",
            "",
        ]
        for rule in words.prefix(Self.listed) {
            let text = rule.text.count > Self.ruleChars
                ? rule.text.prefix(Self.ruleChars) + "…" : rule.text[...]
            lines.append("- \(text)" + (rule.source.isEmpty ? "" : " (\(rule.source))"))
        }
        if count > Self.listed { lines += ["", "\(count - Self.listed) more left out."] }
        if report.truncated { lines += ["", "\(HardRulesReport.truncatedLine)."] }
        notes = lines.joined(separator: "\n")
        token = String(BoardCardSheet.digest(
            (["hard rules", project.root] + words.map(\.id)).joined(separator: "\u{1}"))
            .prefix(32))
    }
}

/// The Library's date words for a time in seconds.
enum LibraryDates {
    private static func format(_ pattern: String, _ calendar: Calendar) -> DateFormatter {
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_GB")
        format.calendar = calendar
        format.timeZone = calendar.timeZone
        format.dateFormat = pattern
        return format
    }

    static func day(_ stamp: Double, now: Date, calendar: Calendar = .current) -> String {
        let iso = format("yyyy-MM-dd", calendar).string(from: Date(timeIntervalSince1970: stamp))
        return LibraryRules.dayWords(iso, now: now, calendar: calendar)
    }

    static func full(_ stamp: Double, calendar: Calendar = .current) -> String {
        format("d MMMM yyyy, HH:mm", calendar)
            .string(from: Date(timeIntervalSince1970: stamp))
    }
}

extension KnowledgeEntry {
    var heading: String { question.isEmpty ? key : question }
    var writer: String { source == "person" ? "from you" : "from an agent" }

    func fine(now: Date) -> String {
        isUnconfirmed ? writer
            : "Confirmed \(LibraryDates.day(lastConfirmed, now: now)) · \(writer)"
    }

    var tag: String? {
        isStale ? "Archived" : isUnconfirmed ? "Not yet confirmed" : nil
    }
}

// MARK: - what is held

extension LibraryState {
    static let noteGone = "That note is not there any more. Nothing was sent."
    static let rulesGone = "Those rules are not on screen any more. Nothing was sent."

    static func pressID(_ note: NoteID, _ press: NotePress) -> String {
        "note:\(note.root):\(note.key):\(press.rawValue)"
    }

    static func saveID(_ note: NoteID) -> String { "note:\(note.root):\(note.key):save" }
    static func askID(_ root: String) -> String { "rules:\(root):ask" }

    /// The one project a press from elsewhere named, in the search field.
    var project: LibraryProject? {
        search.tokens.first.map { LibraryProject(root: $0.id, name: $0.words) }
    }

    /// Opens a source at one project, from Settings, a card or a goal. The
    /// sidebar's choice is left alone.
    func open(_ next: LibrarySource, project: LibraryProject, via: String) {
        search.text = ""
        search.tokens = [LookSearchToken(id: project.root, words: project.name,
                                         removable: true)]
        if chosenNote?.root != project.root { chosenNote = nil }
        chosenRules = project.root
        show(next, via: via)
        refresh()
    }

    func entry(_ note: NoteID) -> KnowledgeEntry? {
        notes[note.root]?.value?.entries.first { $0.key == note.key }
    }

    func mayWrite(_ note: NoteID) -> Bool {
        KnowledgeLoad.mayWrite(report: notes[note.root]?.value ?? KnowledgeReport(),
                               root: note.root, key: note.key)
    }

    /// Each project with the notes the search leaves.
    func noteGroups(_ projects: [LibraryProject])
        -> [(project: LibraryProject, entries: [KnowledgeEntry])] {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return projects.map { project in
            let all = notes[project.root]?.value?.entries ?? []
            return (project, needle.isEmpty ? all : all.filter {
                "\($0.question) \($0.key) \($0.answer)".lowercased().contains(needle)
            })
        }
    }

    /// One project after another; leaving the page cancels the rest. One
    /// project's failed read keeps the others.
    func loadNotes(_ roots: [String],
                   _ fetch: (String) async -> KnowledgeReport?) async {
        reading.insert(.knowledge)
        listed[.knowledge] = roots
        for root in roots {
            notes[root, default: Fetched()].retrying()
            let reply = await fetch(root)
            guard !Task.isCancelled else { return }
            notes[root, default: Fetched()].take(
                reply?.available == true ? reply : nil,
                reason: reply == nil ? KnowledgeReport.fetchFailedLine
                    : KnowledgeReport.unavailableLine,
                isEmpty: { $0.entries.isEmpty })
            // A note changed since may be confirmed or archived again.
            for entry in reply?.available == true ? reply?.entries ?? [] : [] {
                let note = NoteID(root: root, key: entry.key)
                if (kept[note] == .confirm && entry.isUnconfirmed)
                    || (kept[note] == .archive && !entry.isStale) { kept[note] = nil }
            }
        }
        reading.remove(.knowledge)
    }

    func loadRules(_ root: String, _ fetch: (String) async -> HardRulesReport?) async {
        guard !root.isEmpty else { return }
        reading.insert(.rules)
        listed[.rules] = [root]
        rules[root, default: Fetched()].retrying()
        let reply = await fetch(root)
        guard !Task.isCancelled else { return }
        reading.remove(.rules)
        rules[root, default: Fetched()].take(
            reply?.available == true ? reply : nil,
            reason: reply == nil ? HardRulesReport.fetchFailedLine
                : HardRulesReport.unavailableLine,
            isEmpty: { $0.rules.isEmpty })
    }

    // MARK: presses

    typealias SendNote = @MainActor (NoteID) async -> ActionResult

    /// Confirm and Mark as archived wait five seconds with Undo. The note is
    /// looked up again when the press leaves.
    func press(_ press: NotePress, note: NoteID, title: String, send: @escaping SendNote) {
        let id = Self.pressID(note, press)
        refusals[note.id] = nil
        presses.press(id: id, words: "\(press.going) “\(title)”",
                      counts: .other) { [weak self] in
            guard let self else { return }
            guard self.mayWrite(note) else {
                self.refusals[note.id] = Self.noteGone
                return
            }
            self.sending.insert(id)
            LastSends.run {
                let result = await send(note)
                self.sending.remove(id)
                if result.ok {
                    self.kept[note] = press
                    self.pressLanded()
                } else {
                    self.refusals[note.id] = result.detail
                }
            }
        }
    }

    func edit(_ note: NoteID) {
        guard let entry = entry(note) else { return }
        if drafts[note] == nil {
            drafts[note] = NoteDraft(question: entry.question, answer: entry.answer)
        }
        refusals[note.id] = nil
        editing = note
    }

    /// Escape and *Leave the edit*: changed words are kept for this note
    /// until the app quits.
    func leaveEdit() {
        guard let note = editing else { return }
        editing = nil
        if let entry = entry(note),
           drafts[note] == NoteDraft(question: entry.question, answer: entry.answer) {
            drafts[note] = nil
        }
    }

    /// Sent at once. A refusal keeps every word, and words typed while it was
    /// on the wire stay.
    func save(_ note: NoteID,
              send: @escaping @MainActor (NoteID, NoteDraft) async -> ActionResult) {
        let id = Self.saveID(note)
        guard let draft = drafts[note], !sending.contains(id),
              !draft.answer.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        else { return }
        guard mayWrite(note) else {
            refusals[note.id] = Self.noteGone
            return
        }
        refusals[note.id] = nil
        sending.insert(id)
        LastSends.run {
            let result = await send(note, draft)
            self.sending.remove(id)
            guard result.ok else {
                self.refusals[note.id] = result.detail
                return
            }
            if self.drafts[note] == draft {
                self.drafts[note] = nil
                if self.editing == note { self.editing = nil }
            }
            self.pressLanded()
        }
    }

    /// *Ask for a check*: one Prep card for the project's rules in words only.
    func ask(_ project: LibraryProject,
             create: @escaping @MainActor (HardRulesAsk, LibraryProject) async -> ActionResult) {
        guard let report = rules[project.root]?.value,
              let card = HardRulesAsk(report, project: project) else { return }
        let id = Self.askID(project.root)
        refusals[id] = nil
        presses.press(id: id, words: card.count == 1 ? "Asking for a check"
                        : "Asking for \(card.count) checks", counts: .other) { [weak self] in
            guard let self else { return }
            guard self.rules[project.root]?.value != nil else {
                self.refusals[id] = Self.rulesGone
                return
            }
            self.sending.insert(id)
            LastSends.run {
                let result = await create(card, project)
                self.sending.remove(id)
                if result.ok {
                    self.asked.insert(card.token)
                    self.pressLanded()
                } else {
                    self.refusals[id] = result.detail
                }
            }
        }
    }
}

// MARK: - the verbs

extension LibraryActions {
    func noteVerb(_ press: NotePress, _ note: NoteID) -> LookVerb? {
        guard let entry = state.entry(note), state.mayWrite(note),
              !(press == .archive && entry.isStale), state.kept[note] != press else { return nil }
        let id = LibraryState.pressID(note, press)
        guard state.presses.current?.id != id, !state.sending.contains(id) else { return nil }
        let state = state
        let client = client
        return LookVerb(id: press.rawValue, title: press.title,
                        role: press == .confirm ? .outlined : .plain,
                        key: press == .confirm ? "⌘↩" : nil) {
            state.press(press, note: note, title: entry.heading) { note in
                press == .confirm
                    ? await client.knowledgeConfirm(root: note.root, key: note.key)
                    : await client.knowledgeStale(root: note.root, key: note.key)
            }
        }
    }

    func saveNote(_ note: NoteID) {
        let client = client
        state.save(note) { note, draft in
            await client.knowledgeEdit(root: note.root, key: note.key,
                                       question: draft.question, answer: draft.answer)
        }
    }

    func askVerb(_ project: LibraryProject) -> LookVerb? {
        guard let report = state.rules[project.root]?.value,
              let card = HardRulesAsk(report, project: project),
              !state.asked.contains(card.token) else { return nil }
        let id = LibraryState.askID(project.root)
        guard state.presses.current?.id != id, !state.sending.contains(id) else { return nil }
        let state = state
        let client = client
        return LookVerb(id: "ask", title: "Ask for a check", role: .outlined, key: "⌘↩") {
            state.ask(project) { card, project in
                await client.boardCreate(title: card.title, summary: card.summary,
                                         prompt: card.notes, project: project.name,
                                         root: project.root, tool: "", column: "prep",
                                         createToken: card.token)
            }
        }
    }

    /// The file the project's first rule stands in, inside the project.
    static func rulesFile(_ report: HardRulesReport?, root: String) -> String? {
        guard let source = report?.rules.first(where: { $0.line > 0 })?.source else { return nil }
        let name = source.replacingOccurrences(of: #":\d+$"#, with: "",
                                               options: .regularExpression)
        return BoardDocuments.resolve(name, root: root)
    }
}

// MARK: - a row

/// A row of the Library's lists.
struct LibraryRow: View {
    let symbol: String
    var ink: LookColor = Look.accent
    let title: String
    var detail = ""
    var fine = ""
    var tag: String?
    let chosen: Bool
    let press: () -> Void

    static func ink(_ tone: LookTag.Tone) -> LookColor {
        switch tone {
        case .plain: return Look.muted
        case .good: return Look.accent
        case .needsYou: return Look.needsYou
        case .warning: return Look.warning
        case .failed: return Look.danger
        }
    }

    var body: some View {
        Button(action: press) {
            HStack(alignment: .top, spacing: 8) {
                Image(systemName: symbol)
                    .foregroundStyle(ink)
                    .frame(width: 18)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title)
                        .lookFont(.body, .semibold)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    if !detail.isEmpty {
                        Text(detail)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .lineLimit(2)
                    }
                    if !fine.isEmpty {
                        Text(fine)
                            .lookFont(.fine)
                            .foregroundStyle(Look.subtle)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if let tag { LookTag(words: tag) }
                }
                Spacer(minLength: 0)
            }
            .padding(8)
        }
        .buttonStyle(LookBareStyle(shape: LibraryRowShape.shape))
        .background(LibraryRowShape.shape.fill(chosen ? Look.selected : Look.card))
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(chosen ? .isSelected : [])
    }
}

// MARK: - Knowledge

struct LibraryNotesList: View {
    @ObservedObject var state: LibraryState
    let link: WindowLink
    let projects: [LibraryProject]
    let now: Date
    let noMatch: LookEmptyPage
    let onTerminals: () -> Void
    let retry: () -> Void

    var body: some View {
        let groups = state.noteGroups(projects)
        let searching = !state.query.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        if searching, groups.allSatisfy({ $0.entries.isEmpty }),
           projects.allSatisfy({ settled($0) }) {
            noMatch.frame(minHeight: 220)
        } else if projects.allSatisfy({ state.notes[$0.root]?.state == .empty }) {
            empty.frame(minHeight: 220)
        } else {
            LazyVStack(alignment: .leading, spacing: 4) {
                ForEach(drawn(groups, searching: searching), id: \.project.root) { group in
                    if projects.count > 1 {
                        LibraryGroupHead(words: group.project.name)
                    }
                    FetchedPage(thing: "The notes", reading: "Reading the notes",
                                state: state.notes[group.project.root] ?? Fetched(),
                                link: link, empty: empty, retry: retry) { report in
                        VStack(alignment: .leading, spacing: 4) {
                            ForEach(group.entries) { row($0, root: group.project.root) }
                            if report.truncated {
                                Text(report.truncatedLine)
                                    .lookFont(.detail)
                                    .foregroundStyle(Look.muted)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                    }
                }
            }
        }
    }

    private func settled(_ project: LibraryProject) -> Bool {
        switch state.notes[project.root]?.state {
        case .shown, .empty: return true
        default: return false
        }
    }

    /// A project with no notes draws no group, and only the first one still
    /// being read says so.
    private func drawn(_ groups: [(project: LibraryProject, entries: [KnowledgeEntry])],
                       searching: Bool)
        -> [(project: LibraryProject, entries: [KnowledgeEntry])] {
        var waiting = false
        return groups.filter { group in
            switch state.notes[group.project.root]?.state ?? .loading {
            case .empty: return false
            case .failed: return true
            case .shown: return !searching || !group.entries.isEmpty
            case .loading:
                defer { waiting = true }
                return !waiting
            }
        }
    }

    private var empty: LookEmptyPage {
        let name = projects.count == 1 ? projects[0].name : ""
        return LookEmptyPage(
            symbol: "lightbulb",
            title: projects.isEmpty ? "No project here yet"
                : name.isEmpty ? "No notes yet" : "\(name) has no notes",
            detail: projects.isEmpty ? "Notes belong to a project you have added."
                : "Agents add them as they work. To start now, type /knowledge to an agent in this project.",
            verb: LookVerb(id: "terminals", title: "Open Terminals", role: .outlined,
                           action: onTerminals))
    }

    private func row(_ entry: KnowledgeEntry, root: String) -> some View {
        let note = NoteID(root: root, key: entry.key)
        let open = state.openWindow
        return LibraryRow(
            symbol: "lightbulb.fill", ink: entry.isStale ? Look.muted : Look.accent,
            title: entry.heading,
            detail: entry.answer.replacingOccurrences(of: "\n", with: " "),
            fine: entry.fine(now: now), tag: entry.tag,
            chosen: state.chosenNote == note) { state.choose(note: note) }
            .contextMenu {
                if let open { LibraryMenuItem("Open in New Window") { open(.note(note)) } }
                LibraryMenuItem("Copy Answer") { LibraryFiles.copy(entry.answer) }
            }
            .id(note.id)
    }
}

struct LibraryGroupHead: View {
    let words: String

    var body: some View {
        Text(words)
            .lookFont(.detail, .semibold)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.top, 6)
            .accessibilityAddTraits(.isHeader)
    }
}

/// One note opened: read, confirmed, archived or edited in place.
struct LibraryNoteReader: View {
    @ObservedObject var state: LibraryState
    let note: NoteID
    let entry: KnowledgeEntry
    let project: LibraryProject
    let actions: LibraryActions
    /// The project's hard rules in the daemon's sentence.
    let rulesLine: String
    let now: Date
    let onRules: () -> Void
    let onEditing: (Bool) -> Void

    @FocusState private var field: Field?
    private enum Field { case question, answer }

    private var editing: Bool { state.editing == note }

    var body: some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            LibraryReaderHead(tag: entry.isStale ? "Archived" : "Knowledge",
                              tone: entry.isStale ? .plain : .good,
                              place: project.name, openCard: nil) {
                if let open = state.openWindow {
                    LibraryMenuItem("Open in New Window") { open(.note(note)) }
                }
                LibraryMenuItem("Copy Answer") { LibraryFiles.copy(entry.answer) }
            }
            if editing { editor } else { text }
            if let words = state.refusals[note.id] { LookRefused(words: words) }
            Rectangle().fill(Look.line).frame(height: 1).padding(.vertical, 4)
            also
        }
        .onChange(of: field) { _, now in onEditing(now != nil) }
        .onDisappear { if field != nil { onEditing(false) } }
    }

    @ViewBuilder
    private var text: some View {
        Text(entry.heading)
            .lookFont(.headline)
            .foregroundStyle(Look.text)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
        Text(entry.answer)
            .lookFont(.body)
            .foregroundStyle(Look.text)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
        LookCard {
            VStack(alignment: .leading, spacing: 6) {
                fact("Last confirmed", entry.isUnconfirmed ? "Not yet confirmed"
                        : LibraryDates.full(entry.lastConfirmed))
                fact("Written by", entry.source == "person" ? "You" : "An agent")
                // The name agents ask for it by.
                if !entry.question.isEmpty { fact("Name", entry.key) }
                fact("Folder", project.root)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        WrapRow(spacing: 8) {
            if let confirm = actions.noteVerb(.confirm, note) {
                LookVerbButton(verb: confirm).fixedSize()
            } else if state.kept[note] == .confirm {
                LookTag(words: NotePress.confirm.done, symbol: "checkmark", tone: .good)
            }
            LookVerbButton(verb: LookVerb(
                id: "edit", title: state.drafts[note] == nil ? "Edit" : "Go on editing",
                symbol: "pencil", role: .plain) { state.edit(note) }).fixedSize()
            if let archive = actions.noteVerb(.archive, note) {
                LookVerbButton(verb: archive).fixedSize()
            }
        }
        Text("Agents read this before they plan in \(project.name).")
            .lookFont(.fine)
            .foregroundStyle(Look.subtle)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func fact(_ name: String, _ words: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text(name)
                .foregroundStyle(Look.muted)
                .frame(width: 110, alignment: .leading)
            Text(words)
                .foregroundStyle(Look.text)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
        }
        .lookFont(.detail)
        .accessibilityElement(children: .combine)
    }

    private var draft: Binding<NoteDraft> {
        Binding(get: { state.drafts[note] ?? NoteDraft(question: entry.question,
                                                       answer: entry.answer) },
                set: { state.drafts[note] = $0 })
    }

    @ViewBuilder
    private var editor: some View {
        let saving = state.sending.contains(LibraryState.saveID(note))
        TextField("Question", text: draft.question, axis: .vertical)
            .textFieldStyle(.plain)
            .lookFont(.strong)
            .foregroundStyle(Look.text)
            .focused($field, equals: .question)
            .padding(10)
            .background(LibraryRowShape.shape.fill(Look.well))
            .lookFocusRing(LibraryRowShape.shape, on: field == .question)
            .accessibilityLabel("Question")
        TextEditor(text: draft.answer)
            .lookFont(.body)
            .foregroundStyle(Look.text)
            .scrollContentBackground(.hidden)
            .focused($field, equals: .answer)
            .frame(minHeight: 160)
            .padding(6)
            .background(LibraryRowShape.shape.fill(Look.well))
            .lookFocusRing(LibraryRowShape.shape, on: field == .answer)
            .accessibilityLabel("Answer")
            .onAppear { field = .answer }
        WrapRow(spacing: 8) {
            LookVerbButton(verb: LookVerb(id: "save", title: saving ? "Saving" : "Save",
                                          role: .main, key: "⌘S") { actions.saveNote(note) })
                .disabled(saving || draft.wrappedValue.answer
                    .trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                .fixedSize()
            LookVerbButton(verb: LookVerb(id: "leave", title: "Leave the edit",
                                          role: .plain) { state.leaveEdit() }).fixedSize()
        }
        .background {
            LookChord(character: "s") { _ in
                actions.saveNote(note)
                return true
            }
        }
    }

    @ViewBuilder
    private var also: some View {
        LibraryGroupHead(words: "Also in this project")
        door("Hard rules", rulesLine.isEmpty ? "What agents must never or always do" : rulesLine,
             symbol: "shield.fill", press: onRules)
        if let checks = state.openChecks {
            door("Checks by hand", "Open the project's checks", symbol: "checklist") {
                checks(project.root)
            }
        }
    }

    private func door(_ title: String, _ detail: String, symbol: String,
                      press: @escaping () -> Void) -> some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: symbol)
                .foregroundStyle(Look.accent)
                .frame(width: 18)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).lookFont(.body, .semibold).foregroundStyle(Look.text)
                Text(detail)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 8)
            LookVerbButton(verb: LookVerb(id: "open:\(title)", title: "Open", role: .quiet,
                                          spoken: "Open \(title)", action: press),
                           size: .small).fixedSize()
        }
        .padding(.vertical, 4)
    }
}

// MARK: - Hard rules

struct LibraryRulesList: View {
    @ObservedObject var state: LibraryState
    let projects: [LibraryProject]
    let readiness: ReadinessTable?
    let noMatch: LookEmptyPage

    static func shown(_ projects: [LibraryProject], query: String) -> [LibraryProject] {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return needle.isEmpty ? projects
            : projects.filter { $0.name.lowercased().contains(needle) }
    }

    var body: some View {
        let rows = Self.shown(projects, query: state.query)
        if projects.isEmpty {
            LookEmptyPage(symbol: "shield", title: "No project here yet",
                          detail: "Hard rules belong to a project you have added.")
                .frame(minHeight: 220)
        } else if rows.isEmpty {
            noMatch.frame(minHeight: 220)
        } else {
            LazyVStack(alignment: .leading, spacing: 4) {
                ForEach(rows) { row($0) }
            }
        }
    }

    private func row(_ project: LibraryProject) -> some View {
        let rules = readiness?.summary(for: project.root)?.rules
        let open = state.openWindow
        return LibraryRow(
            symbol: "shield.fill",
            ink: (rules?.proseOnly ?? 0) > 0 ? Look.warning : Look.accent,
            title: project.name,
            detail: rules?.line.isEmpty == false ? rules?.line ?? "" : "Not measured yet",
            chosen: state.chosenRules == project.root) { state.chosenRules = project.root }
            .contextMenu {
                if let open {
                    LibraryMenuItem("Open in New Window") { open(.rules(project.root)) }
                }
            }
            .id(project.root)
    }
}

struct LibraryRulesReader: View {
    @ObservedObject var state: LibraryState
    let project: LibraryProject
    let report: HardRulesReport
    let actions: LibraryActions

    @State private var opened: Set<HardRuleGroup> = []

    var body: some View {
        LazyVStack(alignment: .leading, spacing: 8) {
            LibraryReaderHead(tag: "Hard rules", place: project.name, openCard: nil) {
                if let open = state.openWindow {
                    LibraryMenuItem("Open in New Window") { open(.rules(project.root)) }
                }
                if let file { LibraryRowMenu(path: file) }
            }
            Text("Hard rules for \(project.name)")
                .lookFont(.headline)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            LibraryPathLine(path: project.root)
            if !report.line.isEmpty {
                Text(report.line)
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let file {
                LookVerbButton(verb: LookVerb(id: "rules_file", title: "Open the rules file",
                                              role: .plain) { LibraryFiles.openFile(file) })
                    .fixedSize()
            }
            words
            ForEach(report.groups, id: \.group.rawValue) { entry in
                section(entry.group, entry.rules)
            }
            if report.truncated {
                Text(HardRulesReport.truncatedLine)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private var file: String? { LibraryActions.rulesFile(report, root: project.root) }

    @ViewBuilder
    private var words: some View {
        if let card = HardRulesAsk(report, project: project) {
            let one = card.count == 1
            LookBanner(tone: .warning,
                       title: one ? "1 rule is in words only."
                           : "\(card.count) rules are in words only.",
                       detail: one ? "Nothing checks it; an agent can miss it."
                           : "Nothing checks them; an agent can miss one.",
                       verb: actions.askVerb(project),
                       refusal: state.refusals[LibraryState.askID(project.root)] ?? "")
            if state.asked.contains(card.token) {
                LookTag(words: "Filed in Prep", symbol: "checkmark", tone: .good)
            }
        }
    }

    private func folds(_ group: HardRuleGroup) -> Bool { group == .judgment || group == .other }

    @ViewBuilder
    private func section(_ group: HardRuleGroup, _ rules: [HardRule]) -> some View {
        let shown = !folds(group) || opened.contains(group)
        if folds(group) {
            Button {
                if opened.contains(group) { opened.remove(group) } else { opened.insert(group) }
            } label: {
                HStack(spacing: 6) {
                    Image(systemName: shown ? "chevron.down" : "chevron.right")
                        .foregroundStyle(Look.muted)
                        .accessibilityHidden(true)
                    Text("\(group.heading) · \(rules.count)")
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(Look.muted)
                }
                .frame(minHeight: Look.Size.control)
            }
            .buttonStyle(LookBareStyle(shape: LibraryRowShape.shape))
            .accessibilityValue(shown ? "shown" : "hidden")
        } else {
            LibraryGroupHead(words: "\(group.heading) · \(rules.count)")
        }
        if shown {
            ForEach(rules) { row($0, group) }
        }
    }

    private func row(_ rule: HardRule, _ group: HardRuleGroup) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(rule.text)
                .lookFont(.body)
                .foregroundStyle(Look.text)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
            WrapRow(spacing: 8) {
                switch group {
                case .proseOnly:
                    LookTag(words: "In words only", symbol: "exclamationmark.triangle.fill",
                            tone: .warning)
                case .enforced:
                    LookTag(words: "Enforced", symbol: "checkmark", tone: .good)
                case .judgment, .other:
                    EmptyView()
                }
                if !rule.source.isEmpty { LibraryPathLine(path: rule.source) }
            }
            if !rule.how.isEmpty {
                Text(rule.how)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Rectangle().fill(Look.line).frame(height: 1).padding(.top, 4)
        }
    }
}
