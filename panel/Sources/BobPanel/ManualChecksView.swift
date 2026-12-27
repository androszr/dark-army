import AppKit
import SwiftUI

/// The checks by hand: the list on the left, what is still to check first,
/// and the chosen one on the right with its steps, its answer and its file.
/// Read when the window opens, when the search or the project changes and
/// after an answer; never on the live stream. The words are `ChecksRules`'.
struct ManualChecksView: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var state: ManualChecksWindowState
    var onReveal: (String) -> Void = { _ in }
    var reads = true
    /// The clock the ages are read against; a picture sets its own.
    var now = Date()

    /// Under this the search is an icon until it is pressed.
    static let compactWidth: CGFloat = 900

    var body: some View {
        GeometryReader { space in
            let compact = space.size.width < Self.compactWidth
            VStack(spacing: 0) {
                bar(compact: compact)
                    .padding(.leading, LookTitleBar.lights)
                panes(compact: compact)
                    .padding(.horizontal, Look.Size.gap)
                    .padding(.bottom, Look.Size.gap)
            }
        }
        .task(id: state.root + "\u{1F}" + state.query) {
            guard reads else { return }
            if state.report != nil { try? await Task.sleep(nanoseconds: 300_000_000) }
            guard !Task.isCancelled else { return }
            await state.load()
        }
        .task(id: state.selected ?? "") {
            if reads { await state.loadDocument() }
        }
    }

    // MARK: - The bar

    private var project: String {
        state.root.isEmpty ? "" : LibraryProject.named(state.root, in: client.snapshot).name
    }

    private func bar(compact: Bool) -> some View {
        let open = ChecksRules.openCount(state.entries)
        let field = !compact || state.searching || !state.query.isEmpty
        return LookToolbar(title: "Manual checks",
                           detail: state.report == nil ? (project.isEmpty ? "All projects" : project)
                               : ChecksRules.detail(project: project, open: open)) {
            LookSegments(items: ChecksRules.Filter.allCases.map { filter in
                (id: filter.rawValue, title: filter == .open && open > 0
                    ? "\(filter.word) \(open)" : filter.word)
            }, choice: Binding(get: { state.filter.rawValue },
                               set: { state.filter = ChecksRules.Filter(rawValue: $0) ?? .open }))
            if field {
                LookSearchField(prompt: "Search checks", text: $state.query,
                                tokens: .constant([]), focusRequest: state.searchRequest,
                                startsTyping: compact)
                    .frame(width: compact ? 180 : 220)
            } else {
                LookBarGroup([LookBarButton(id: "search", symbol: "magnifyingglass",
                                            label: "Search checks",
                                            action: { state.searching = true })])
                .background {
                    LookChord(character: "f") { _ in
                        state.searching = true
                        return true
                    }
                }
            }
            if !(compact && field) { projects }
        }
    }

    private var projects: some View {
        let roots = [(id: "", title: "All projects")] + client.snapshot.enrollment.enrolled.map {
            (id: $0.root, title: LibraryProject.named($0.root, in: client.snapshot).name)
        }
        let shape = Capsule(style: .continuous)
        return Menu {
            LookChoiceList(label: "Project",
                           value: Binding(get: { state.root },
                                          set: { state.choose(project: $0) }),
                           choices: roots)
        } label: {
            HStack(spacing: 5) {
                Text(project.isEmpty ? "All projects" : project)
                    .lineLimit(1)
                    .truncationMode(.middle)
                Image(systemName: "chevron.up.chevron.down")
                    .lookFont(.fine, .semibold)
                    .foregroundStyle(Look.muted)
                    .accessibilityHidden(true)
            }
            .lookFont(.body, .medium)
            .foregroundStyle(Look.text)
            .padding(.horizontal, 11)
            .frame(maxWidth: 150, minHeight: Look.Size.control)
            .background(shape.fill(Look.raised))
            .contentShape(shape)
        }
        .menuStyle(.button)
        .buttonStyle(.plain)
        .menuIndicator(.hidden)
        .fixedSize()
        .clickable()
        .accessibilityLabel("Project")
        .accessibilityValue(project.isEmpty ? "All projects" : project)
    }

    // MARK: - The panes

    @ViewBuilder
    private func panes(compact: Bool) -> some View {
        if !state.problem.isEmpty {
            LookFailed(title: "Could not read the checks", detail: state.problem,
                       retry: { Task { await state.retry() } })
                .frame(maxHeight: .infinity)
        } else if state.report == nil {
            LookLoading(project.isEmpty ? "Reading the checks" : "Reading \(project)’s checks")
                .frame(maxHeight: .infinity)
        } else if let empty = ChecksRules.empty(state.entries, filter: state.filter,
                                                query: state.query),
                  !state.isGone, state.selected.flatMap({ state.said[$0] }) == nil {
            page(empty)
        } else {
            HStack(alignment: .top, spacing: Look.Size.gap) {
                list
                    .frame(width: compact ? 230 : 290)
                    .frame(maxHeight: .infinity)
                    .background(RoundedRectangle(cornerRadius: Look.Radius.card,
                                                 style: .continuous).fill(Look.card))
                reader
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
    }

    @ViewBuilder
    private func page(_ empty: ChecksRules.Empty) -> some View {
        switch empty {
        case .nothing(let earlier):
            LookEmptyPage(symbol: "checkmark.circle.fill", title: ChecksRules.nothingOpen,
                          detail: earlier == 0
                              ? "A check a machine cannot make is listed here when an agent leaves one."
                              : "What was checked before is under All.",
                          verb: earlier == 0 ? nil : LookVerb(id: "all", title: "Show all",
                                                              role: .outlined) {
                              state.filter = .all
                          })
        case .noneOf(let filter):
            LookEmptyPage(symbol: "tray", title: "No check has \(filter.rawValue) yet.",
                          detail: "The others are under All.",
                          verb: LookVerb(id: "all", title: "Show all", role: .outlined) {
                              state.filter = .all
                          })
        case .noMatch(let words):
            LookEmptyPage(symbol: "magnifyingglass", title: "Nothing matches “\(words)”.",
                          detail: "The search reads titles, steps and what was recorded.",
                          verb: LookVerb(id: "clear", title: "Clear search", role: .outlined) {
                              state.query = ""
                              state.searching = false
                          })
        }
    }

    private var list: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 2) {
                ForEach(ChecksRules.groups(state.entries, filter: state.filter)) { group in
                    Text(group.head)
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(Look.muted)
                        .padding(.horizontal, 10)
                        .padding(.top, 10)
                        .padding(.bottom, 4)
                        .accessibilityAddTraits(.isHeader)
                    ForEach(group.entries) { row($0) }
                }
                if state.report?.truncated == true {
                    Text("Only the newest checks are listed.")
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                        .padding(10)
                }
            }
            .padding(6)
        }
    }

    private func row(_ entry: ManualCheckEntry) -> some View {
        let chosen = state.selected == entry.path
        let shape = RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
        let under = ChecksRules.under(entry, allProjects: state.root.isEmpty)
        return DecryptButton { state.choose(entry.path) } label: {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                mark(entry)
                VStack(alignment: .leading, spacing: 2) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(ChecksRules.title(entry))
                            .lookFont(.body, .semibold)
                            .foregroundStyle(Look.text)
                            .multilineTextAlignment(.leading)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        Text(ChecksRules.age(entry, now: now))
                            .lookFont(.fine)
                            .foregroundStyle(Look.muted)
                            .fixedSize()
                    }
                    if !under.isEmpty {
                        Text(under)
                            .lookFont(.detail)
                            .foregroundStyle(entry.malformed && !chosen ? Look.warning : Look.muted)
                            .multilineTextAlignment(.leading)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 8)
            .background { if chosen { shape.fill(Look.selected) } }
            .contentShape(shape)
        }
        .buttonStyle(LookBareStyle(shape: shape))
        .accessibilityAddTraits(chosen ? .isSelected : [])
    }

    private func mark(_ entry: ManualCheckEntry) -> some View {
        let symbol: String
        let ink: LookColor
        if entry.malformed {
            (symbol, ink) = ("exclamationmark.triangle.fill", Look.warning)
        } else if ManualCheckRules.isOpen(entry) {
            (symbol, ink) = ("hand.raised.fill", Look.needsYou)
        } else if entry.status == "passed" {
            (symbol, ink) = ("checkmark.circle.fill", Look.accent)
        } else if entry.status == "failed" {
            (symbol, ink) = ("exclamationmark.circle.fill", Look.danger)
        } else {
            (symbol, ink) = ("minus.circle", Look.muted)
        }
        return Image(systemName: symbol)
            .lookFont(.body)
            .foregroundStyle(ink)
            .frame(width: 18)
            .accessibilityLabel(ChecksRules.statusWord(entry))
    }

    // MARK: - The chosen check

    @ViewBuilder
    private var reader: some View {
        if let entry = state.entry {
            ScrollView {
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    if ManualCheckRules.mayRecord(entry) { answer(entry) } else { recorded(entry) }
                    if let said = state.said[entry.path] {
                        if said.refused {
                            LookRefused(words: said.words)
                        } else {
                            CardLine(said.words, ink: Look.text)
                        }
                    }
                    file(entry)
                }
                .padding(.bottom, 60)
            }
        } else if state.isGone {
            LookEmptyPage(symbol: "questionmark.circle", title: ChecksRules.gone,
                          detail: "Its file was moved or deleted. Choose another check from the list.")
        } else {
            LookEmptyPage(symbol: "checklist", title: "Choose a check",
                          detail: "Its steps and its file are shown here.")
        }
    }

    private func answer(_ entry: ManualCheckEntry) -> some View {
        let path = entry.path
        let text = state.document?.available == true ? state.document?.text : nil
        let steps = CardCheckRule.steps(text ?? entry.stepsPreview)
        return CardCheckBlock(
            title: ChecksRules.title(entry),
            detail: state.isHeld(path) ? "Your answer is sent when the time for Undo is over."
                : text == nil && state.document == nil ? "Reading the check\u{2026}"
                : ChecksRules.steps(steps.count),
            steps: steps,
            ticked: Binding(get: { state.ticked(path) }, set: { state.setTicked(path, $0) }),
            note: Binding(get: { state.note(path) }, set: { state.setNote(path, $0) }),
            open: entry.cardId.isEmpty ? nil : { onReveal(entry.cardId) },
            openTitle: "Open the card", passedKey: true,
            failed: { _ in state.answer(entry, status: "failed") },
            passed: { state.answer(entry, status: "passed") })
            // A question left open on one check is not the next one's.
            .id(path)
            .disabled(state.recording.contains(path))
    }

    /// A check with an answer, or a file that cannot take one.
    private func recorded(_ entry: ManualCheckEntry) -> some View {
        let note = entry.malformed ? ChecksRules.under(entry, allProjects: false)
            : ChecksRules.outcome(entry)
        let ago = ChecksRules.ago(entry.checkedAt, now: now)
        return LookCard {
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .top, spacing: 10) {
                    Text(ChecksRules.title(entry))
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .accessibilityAddTraits(.isHeader)
                    if !entry.cardId.isEmpty {
                        LookVerbButton(verb: LookVerb(id: "card", title: "Open the card",
                                                      role: .quiet) { onReveal(entry.cardId) })
                    }
                }
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    mark(entry)
                    CardLine([ChecksRules.statusWord(entry), ago].filter { !$0.isEmpty }
                        .joined(separator: " · "), ink: Look.text, style: .body)
                }
                if !note.isEmpty {
                    CardLine(note, ink: entry.malformed ? Look.warning : Look.muted, style: .body)
                }
            }
        }
    }

    private func file(_ entry: ManualCheckEntry) -> some View {
        LookCard {
            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 10) {
                    Text("What to look for")
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .accessibilityAddTraits(.isHeader)
                    Spacer(minLength: 8)
                    LookVerbButton(verb: LookVerb(id: "file", title: "Open the check file",
                                                  symbol: "doc.text", role: .quiet) {
                        Self.openInEditor(entry.path)
                    })
                }
                if let document = state.document, document.available {
                    LookProse(document.text, reader: .checksWindow)
                } else if let document = state.document {
                    LookRefused(words: document.reason,
                                retry: { Task { await state.loadDocument() } })
                } else {
                    LookLoading("Reading the check")
                }
                CardLine(entry.path, style: .fine)
            }
        }
    }

    /// The card window's `revealInEditor`: VS Code where it is installed,
    /// else the default app for a `.md`.
    static func openInEditor(_ path: String) {
        let url = URL(fileURLWithPath: path)
        let code = URL(fileURLWithPath: "/Applications/Visual Studio Code.app")
        if FileManager.default.fileExists(atPath: code.path) {
            NSWorkspace.shared.open([url], withApplicationAt: code,
                                    configuration: NSWorkspace.OpenConfiguration())
        } else {
            NSWorkspace.shared.open(url)
        }
    }
}
