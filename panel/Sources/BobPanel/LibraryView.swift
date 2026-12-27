import SwiftUI

/// What the Library's buttons and keys do, built from the state and the
/// client at the press. The page draws these verbs and `PanelView.mainPress`
/// performs the same ones.
@MainActor
struct LibraryActions {
    let state: LibraryState
    let client: DaemonClient

    static let followSpoken = "File this follow-up as a Prep card"

    var board: Board { client.snapshot.board }

    func card(_ id: String) -> BoardCard? {
        id.isEmpty ? nil : board.cards.first { $0.id == id }
    }

    func plans(scope: Set<String>) -> LibraryPlanList {
        LibraryPlanList.make(index: state.plans.value ?? PlanIndex(), board: board,
                             scope: scope, query: state.query, source: state.source,
                             expanded: state.expanded)
    }

    var reportRows: [ScoutReportRow] {
        state.reports.shown(sortRaw: UserDefaults.standard.string(
            forKey: ScoutReportsPane.sortKey) ?? "")
    }

    /// The projects of the notes and the rules on show.
    func projects(scope: Set<String>) -> [LibraryProject] {
        LibraryProject.shown(client.snapshot, scope: scope, token: state.project)
    }

    /// The names the plans and reports are narrowed by.
    func narrowed(_ scope: Set<String>) -> Set<String> {
        state.project.map { [$0.name] } ?? scope
    }

    func notes(scope: Set<String>) -> [NoteID] {
        state.noteGroups(projects(scope: scope)).flatMap { group in
            group.entries.map { NoteID(root: group.project.root, key: $0.key) }
        }
    }

    func walk(step: Int, scope: Set<String>) {
        var others: [String] = []
        if state.source == .rules {
            others = LibraryRulesList.shown(projects(scope: scope), query: state.query)
                .map(\.root)
        } else if state.source == .magpie {
            others = MagpieRules.shown(client.snapshot.magpie.sends, query: state.query)
                .map(\.id)
        }
        state.walk(step: step, plans: plans(scope: narrowed(scope)).order,
                   reports: reportRows.map(\.path),
                   notes: state.source == .knowledge ? notes(scope: scope) : [],
                   others: others)
    }

    /// What the reader is about: another one starts at its top.
    var chosenID: String {
        switch state.source {
        case .approve, .plans: return state.chosenPlan?.path ?? ""
        case .reports: return state.chosenReport
        case .knowledge: return state.chosenNote?.id ?? ""
        case .rules: return state.chosenRules
        case .magpie: return state.chosenLink
        }
    }

    /// The file ⌥⌘C copies; a note and a link have none.
    var chosenPath: String {
        switch state.source {
        case .approve, .plans, .reports: return chosenID
        case .rules:
            return Self.rulesFile(state.rules[state.chosenRules]?.value,
                                  root: state.chosenRules) ?? ""
        case .knowledge, .magpie: return ""
        }
    }

    /// What *Open in New Window* shows.
    var chosenItem: LibraryItem? {
        switch state.source {
        case .approve, .plans: return state.chosenPlan.map { .plan($0) }
        case .reports: return state.chosenReport.isEmpty ? nil : .report(state.chosenReport)
        case .knowledge: return state.chosenNote.map { .note($0) }
        case .rules: return state.chosenRules.isEmpty ? nil : .rules(state.chosenRules)
        case .magpie: return state.chosenLink.isEmpty ? nil : .link(state.chosenLink)
        }
    }

    /// ⌥⌘O.
    func openInWindow() {
        if let item = chosenItem { state.openWindow?(item) }
    }

    /// Approve the plan: only for the text on screen, only while its card
    /// waits for this very file, and not while the press is held or sent.
    var approveVerb: LookVerb? {
        guard state.source.showsPlans, board.planApprovalSupported,
              let row = state.chosenPlan, let card = card(row.cardId),
              let document = state.planDocument.value, document.path == row.path,
              LibraryRules.waits(card),
              !state.isApproved(card, digest: document.digest),
              let cardFile = BoardDocuments.resolve(card.planPath, root: card.root),
              cardFile == BoardDocuments.resolve(row.path, root: row.root)
        else { return nil }
        let id = LibraryState.approveID(card.id)
        guard state.presses.current?.id != id, !state.sending.contains(id) else { return nil }
        let state = state
        let client = client
        let digest = document.digest
        return LookVerb(id: "approve", title: "Approve the plan", role: .main, key: "⌘↩") {
            state.approve(card: card, digest: digest, board: { client.snapshot.board },
                          send: { cardId, planPath, digest in
                let result = await client.approvePlan(cardId: cardId, planPath: planPath,
                                                      digest: digest)
                Task { @MainActor in await client.refresh() }
                return result
            })
        }
    }

    func file(_ lines: [String]) {
        guard let body = state.report.value, body.path == state.chosenReport else { return }
        let client = client
        state.file(lines, body: body, row: reportRows.first { $0.path == body.path }) {
            title, notes, project, root, token in
            await client.boardCreate(title: title, summary: notes, prompt: notes,
                                     project: project, root: root, tool: "",
                                     column: "prep", createToken: token)
        }
    }

    /// File as card beside one follow-up; nil while it is filed or held.
    func followVerb(_ line: String, outlined: Bool) -> LookVerb? {
        guard let body = state.report.value,
              !state.filed.contains(LibraryState.followKey(body.path, line)) else { return nil }
        let id = state.followPressID(body.path, line)
        let all = LibraryState.followAllID(body.path)
        let held = state.presses.current?.id
        guard held != id, held != all,
              !state.sending.contains(id), !state.sending.contains(all) else { return nil }
        return LookVerb(id: "file:\(line)", title: "File as card",
                        role: outlined ? .outlined : .plain,
                        spoken: Self.followSpoken,
                        key: outlined ? "⌘↩" : nil) { file([line]) }
    }

    /// The page's one marked button: Approve, the first unfiled follow-up,
    /// Confirm or Ask for a check.
    var mainPress: LookVerb? {
        switch state.source {
        case .approve, .plans: return approveVerb
        case .knowledge:
            guard state.editing == nil else { return nil }
            return state.chosenNote.flatMap { noteVerb(.confirm, $0) }
        case .rules:
            return state.chosenRules.isEmpty ? nil
                : askVerb(.named(state.chosenRules, in: client.snapshot))
        case .magpie: return nil
        case .reports: break
        }
        guard let body = state.report.value, body.path == state.chosenReport,
              let first = state.unfiled(body).first else { return nil }
        return followVerb(first, outlined: true)
    }
}

/// Draws again when a page's state moves: the toolbar's line.
struct PageWatch<State: ObservableObject, Content: View>: View {
    @ObservedObject var state: State
    @ViewBuilder var content: () -> Content

    var body: some View { content() }
}

/// The Library in the wide pane: the sources, a list and the text side by
/// side (`docs/panel-window-contract.md`, *The Library*). Reads happen when a
/// source is opened, on Refresh and after the page's own presses; there is no
/// timer.
struct LibraryView: View {
    @ObservedObject var state: LibraryState
    @ObservedObject var client: DaemonClient
    @ObservedObject private var presses: LookPresses
    @ObservedObject private var reports: ReportsPageState
    /// The sidebar's chosen projects; empty is all of them.
    let chosen: Set<String>
    /// The project in the search field narrows further than the sidebar.
    private var scope: Set<String> { actions.narrowed(chosen) }
    /// False draws what the state holds and reads nothing (a picture).
    var reads = true
    var now = Date()
    var onOpenCard: (BoardCard) -> Void = { _ in }
    var onShowOnBoard: (BoardCard) -> Void = { _ in }
    var onOpenBoard: () -> Void = {}
    var onScout: () -> Void = {}
    var onTerminals: () -> Void = {}
    var onLessons: () -> Void = {}
    /// A note's field took the caret, or gave it up.
    var onEditing: (Bool) -> Void = { _ in }
    /// Escape reads whether a search is on.
    var onSearchChange: () -> Void = {}

    @AppStorage(ScoutReportsPane.sortKey) private var sortRaw = ScoutReportSort.newest.rawValue

    init(state: LibraryState, client: DaemonClient, scope: Set<String>,
         reads: Bool = true, now: Date = Date(),
         onOpenCard: @escaping (BoardCard) -> Void = { _ in },
         onShowOnBoard: @escaping (BoardCard) -> Void = { _ in },
         onOpenBoard: @escaping () -> Void = {},
         onScout: @escaping () -> Void = {},
         onTerminals: @escaping () -> Void = {},
         onLessons: @escaping () -> Void = {},
         onEditing: @escaping (Bool) -> Void = { _ in },
         onSearchChange: @escaping () -> Void = {}) {
        self.state = state
        self.client = client
        self.presses = state.presses
        self.reports = state.reports
        self.chosen = scope
        self.reads = reads
        self.now = now
        self.onOpenCard = onOpenCard
        self.onShowOnBoard = onShowOnBoard
        self.onOpenBoard = onOpenBoard
        self.onScout = onScout
        self.onTerminals = onTerminals
        self.onLessons = onLessons
        self.onEditing = onEditing
        self.onSearchChange = onSearchChange
    }

    private var actions: LibraryActions { LibraryActions(state: state, client: client) }

    /// The board's attached reports: a scout attaching one reads again.
    private var attached: String {
        Set(client.snapshot.board.cards.map(\.reportPath).filter { !$0.isEmpty })
            .sorted().joined(separator: "\u{1}")
    }

    private var listKey: String {
        let more: String
        switch state.source {
        case .reports: more = attached
        case .knowledge: more = projects.map(\.root).joined(separator: "\u{1}")
        case .rules: more = state.chosenRules
        default: more = ""
        }
        return "\(state.source.rawValue)\u{1}\(state.reload)\u{1}\(more)"
    }

    private var projects: [LibraryProject] { actions.projects(scope: chosen) }

    var body: some View {
        PageSplit(id: "library", sources: 200, list: 330,
                  hidesList: state.source == .rules && projects.count == 1) {
            sourcesColumn
        } list: {
            listColumn
        } reader: {
            LibraryReader(state: state, client: client, reads: reads, now: now,
                          onOpenCard: onOpenCard, onShowOnBoard: onShowOnBoard,
                          onEditing: onEditing,
                          onRules: { state.chosenRules = $0; state.show(.rules) })
        }
        .background(Look.canvas)
        .onGeometryChange(for: Bool.self) { proxy in
            proxy.size.width < PageSplitRule.wideFrom
        } action: { narrow in
            if state.sourcesInMenu != narrow { state.sourcesInMenu = narrow }
        }
        .onChange(of: scope, initial: true) { _, now in
            if reports.scope != now {
                reports.scope = now
                state.narrow(to: now)
            }
        }
        .onChange(of: state.query) { _, _ in onSearchChange() }
        .onChange(of: state.narrowed) { _, _ in onSearchChange() }
        .onChange(of: client.link) { old, new in
            if old.isSilent, !new.isSilent { state.refresh() }
        }
        .task(id: listKey) { await loadList() }
        .task(id: "\(state.source.rawValue)\u{1}\(state.bodyKey)\u{1}\(state.reload)\u{1}\(attached)") {
            guard reads, state.source == .reports else { return }
            await state.loadHits { await client.scoutReportsIndex(query: $0) }
        }
    }

    // MARK: reads

    private func loadList() async {
        guard reads else { return }
        switch state.source {
        case .approve, .plans: await state.loadPlans { await client.plansIndex() }
        case .reports: await state.loadReports { await client.scoutReportsIndex() }
        case .knowledge:
            await state.loadNotes(projects.map(\.root)) { await client.knowledgeReport(root: $0) }
        case .rules:
            await state.loadRules(state.chosenRules) { await client.hardRulesReport(root: $0) }
        case .magpie: break
        }
    }

    // MARK: sources

    private func count(_ source: LibrarySource) -> Int? {
        func scoped(_ project: String) -> Bool { scope.isEmpty || scope.contains(project) }
        switch source {
        case .approve:
            guard client.snapshot.board.available else { return nil }
            // Plans, not cards: two waiting cards may share one plan.
            return LibraryRules.waitingRows(state.plans.value?.rows ?? [],
                                            board: client.snapshot.board, truncated: true)
                .filter { scoped($0.project) }.count
        case .plans:
            return state.plans.value.map { $0.rows.filter { scoped($0.project) }.count }
        case .reports:
            return state.reportList.value.map { $0.rows.filter { scoped($0.project) }.count }
        case .knowledge:
            // Only once every project on show has answered: a part is no count.
            let held = projects.map { state.notes[$0.root] }
            guard !held.isEmpty, held.allSatisfy({ $0?.state == .empty || $0?.value != nil })
            else { return nil }
            return held.reduce(0) { $0 + ($1?.value?.entries.count ?? 0) }
        case .rules:
            let table = client.snapshot.enrollment.readiness
            let totals = projects.compactMap { table?.summary(for: $0.root)?.rules?.total }
            return totals.isEmpty ? nil : totals.reduce(0, +)
        case .magpie:
            let magpie = client.snapshot.magpie
            return magpie.supported && magpie.enabled ? magpie.sends.count : nil
        }
    }

    private var sourcesColumn: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 6) {
                    Image(systemName: "hand.raised.fill").accessibilityHidden(true)
                    Text("Waiting for you")
                }
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.muted)
                .padding(.horizontal, 8)
                sourceRow(.approve)
                Rectangle().fill(Look.line).frame(height: 1).padding(.vertical, 6)
                sourceRow(.plans)
                sourceRow(.reports)
                sourceRow(.knowledge)
                sourceRow(.rules)
                sourceRow(.magpie)
                lessonsRow
            }
            .padding(Look.Size.gap)
        }
    }

    /// The pilots' one page of lessons, edited on the Autopilot page.
    private var lessonsRow: some View {
        Button(action: onLessons) {
            HStack(spacing: 8) {
                Image(systemName: "book.closed")
                    .foregroundStyle(Look.accent)
                    .frame(width: 18)
                    .accessibilityHidden(true)
                Text(Self.lessons)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 4)
                Image(systemName: "arrow.up.forward")
                    .foregroundStyle(Look.muted)
                    .accessibilityHidden(true)
            }
            .lookFont(.body)
            .padding(.horizontal, 8)
            .frame(minHeight: Look.Size.control)
        }
        .buttonStyle(LookBareStyle(shape: LibraryRowShape.shape))
        .accessibilityHint("Opens the Autopilot page")
    }

    static let lessons = "Pilot lessons"

    private func sourceRow(_ source: LibrarySource) -> some View {
        let count = count(source)
        return Button { state.show(source) } label: {
            HStack(spacing: 8) {
                Image(systemName: source.symbol)
                    .foregroundStyle(Look.accent)
                    .frame(width: 18)
                    .accessibilityHidden(true)
                Text(source.title)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 4)
                if let count {
                    Text("\(count)").lookFont(.detail).monospacedDigit()
                        .foregroundStyle(Look.muted)
                }
            }
            .lookFont(.body)
            .padding(.horizontal, 8)
            .frame(minHeight: Look.Size.control)
        }
        .buttonStyle(LookBareStyle(shape: LibraryRowShape.shape))
        .background(LibraryRowShape.shape
            .fill(state.source == source ? Look.selected : Look.canvas))
        .accessibilityAddTraits(state.source == source ? .isSelected : [])
    }

    // MARK: the list

    private var listColumn: some View {
        let list = state.source.showsPlans ? actions.plans(scope: scope) : LibraryPlanList()
        let reportRows = state.source == .reports ? actions.reportRows : []
        return ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    listHead
                    switch state.source {
                    case .approve, .plans: planLists(list)
                    case .reports: reportLists(reportRows)
                    case .knowledge:
                        LibraryNotesList(state: state, link: client.link, projects: projects,
                                         now: now, noMatch: noMatch, onTerminals: onTerminals,
                                         retry: { state.refresh() })
                    case .rules:
                        LibraryRulesList(state: state, projects: projects,
                                         readiness: client.snapshot.enrollment.readiness,
                                         noMatch: noMatch)
                    case .magpie:
                        MagpieLinksList(state: state, magpie: client.snapshot.magpie,
                                        now: now, noMatch: noMatch)
                    }
                }
                .padding(Look.Size.gap)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .onChange(of: actions.chosenID) { _, path in
                if !path.isEmpty { proxy.scrollTo(path) }
            }
        }
        // The first item stands chosen, so the text is beside the list: also
        // after a narrowing that let the choice go and left the first row.
        .onChange(of: [list.order.first?.path ?? "",
                       state.chosenPlan == nil ? "none" : ""], initial: true) { _, _ in
            state.chooseFirst(plan: list.order.first, report: nil)
        }
        .onChange(of: [reportRows.first?.path ?? "", state.chosenReport],
                  initial: true) { _, _ in
            state.chooseFirst(plan: nil, report: reportRows.first?.path)
        }
        .onChange(of: firstOther, initial: true) { _, _ in chooseFirstOther() }
        .onChange(of: listedChosen(list), initial: true) { _, row in
            if let row { state.keep(row, board: client.snapshot.board) }
        }
    }

    /// The first note, project or link of the list on show and what is chosen
    /// there; a change of either may leave nothing standing chosen.
    private var firstOther: [String] {
        switch state.source {
        case .approve, .plans, .reports: return []
        case .knowledge:
            return [state.chosenNote?.id ?? ""] + actions.notes(scope: chosen).map(\.id)
        case .rules: return [state.chosenRules] + projects.map(\.root)
        case .magpie: return [state.chosenLink] + client.snapshot.magpie.sends.map(\.id)
        }
    }

    /// Nothing is chosen, or what was is not listed any more. A note being
    /// edited is never let go.
    private func chooseFirstOther() {
        switch state.source {
        case .approve, .plans, .reports: break
        case .knowledge:
            let notes = actions.notes(scope: chosen)
            let kept = state.chosenNote.map { note in
                notes.contains(note) || state.editing == note
                    || (projects.contains { $0.root == note.root } && notes.isEmpty)
            } ?? false
            if !kept, let first = notes.first { state.choose(note: first) }
        case .rules:
            if !projects.contains(where: { $0.root == state.chosenRules }) {
                state.chosenRules = projects.first?.root ?? ""
            }
        case .magpie:
            let sends = client.snapshot.magpie.sends
            if !sends.contains(where: { $0.id == state.chosenLink }) {
                state.chosenLink = sends.first?.id ?? ""
            }
        }
    }

    /// The chosen plan as the list and the board name it now.
    private func listedChosen(_ list: LibraryPlanList) -> PlanRow? {
        guard let path = state.chosenPlan?.path else { return nil }
        return list.order.first { $0.path == path }
            ?? state.plans.value?.rows.first { $0.path == path }
    }

    private var listHead: some View {
        HStack(spacing: 8) {
            Text(state.source.title)
                .lookFont(.strong)
                .foregroundStyle(Look.text)
                .accessibilityAddTraits(.isHeader)
            Spacer(minLength: 4)
            if state.source == .reports {
                Menu {
                    Picker("Order", selection: $sortRaw) {
                        ForEach(ScoutReportSort.allCases, id: \.rawValue) {
                            Text($0.label).tag($0.rawValue)
                        }
                    }
                    .pickerStyle(.inline)
                } label: {
                    Image(systemName: "line.3.horizontal.decrease")
                        .accessibilityHidden(true)
                }
                .menuStyle(.borderlessButton)
                .menuIndicator(.hidden)
                .fixedSize()
                .clickable()
                .accessibilityLabel("Order of the reports")
            }
        }
    }

    private var noMatch: LookEmptyPage {
        LookEmptyPage(symbol: "magnifyingglass",
                      title: "Nothing called “\(state.query.trimmingCharacters(in: .whitespacesAndNewlines))”",
                      detail: "Try another word.",
                      verb: LookVerb(id: "clear", title: "Clear search", role: .outlined) {
                          state.search.text = ""
                      })
    }

    private var searching: Bool { ScoutReportSearch.isSearching(state.query) }

    @ViewBuilder
    private func planLists(_ list: LibraryPlanList) -> some View {
        if !list.waiting.isEmpty {
            LazyVStack(alignment: .leading, spacing: 4) {
                if state.source != .approve {
                    groupHead("Waiting for your approval")
                }
                ForEach(list.waiting) { planRow($0, waiting: true) }
                if list.waitingTotal > list.waiting.count {
                    more("Show all \(list.waitingTotal)") { state.show(.approve) }
                }
            }
        }
        if state.source == .approve {
            if list.waiting.isEmpty {
                if searching {
                    noMatch.frame(minHeight: 220)
                } else {
                    FetchedPage(thing: "The plans", reading: "Reading the plans",
                                state: state.plans, link: client.link,
                                empty: nothingWaits, retry: retryPlans) { _ in
                        nothingWaits.frame(minHeight: 220)
                    }
                }
            }
        } else if searching, list.isEmpty, state.plans.value != nil {
            noMatch.frame(minHeight: 220)
        } else if state.plans.state != .empty || list.waiting.isEmpty {
            FetchedPage(thing: "The plans", reading: "Reading the plans",
                        state: state.plans, link: client.link,
                        empty: noPlans, retry: retryPlans) { index in
                LazyVStack(alignment: .leading, spacing: 4) {
                    // A project with no plan of its own draws the empty page.
                    if list.isEmpty { noPlans.frame(minHeight: 220) }
                    ForEach(list.groups, id: \.project) { group in
                        groupHead(group.project.isEmpty ? "Other" : group.project)
                        ForEach(group.rows) { planRow($0, waiting: false) }
                        if list.totals[group.project, default: 0] > group.rows.count {
                            more("Show all \(list.totals[group.project, default: 0])") {
                                state.expanded.insert(group.project)
                            }
                        }
                    }
                    // The line about older plans left out stays last.
                    if index.truncated {
                        Text(index.truncatedLine)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
    }

    private var noPlans: LookEmptyPage {
        LookEmptyPage(symbol: "doc.text", title: "No plans yet",
                      detail: "Agents write one before they build.",
                      verb: LookVerb(id: "board", title: "Open the Board",
                                     role: .outlined, action: onOpenBoard))
    }

    private var nothingWaits: LookEmptyPage {
        LookEmptyPage(symbol: "checkmark.seal", title: "No plan waits for you",
                      detail: "A plan stands here while it needs your approval.",
                      verb: LookVerb(id: "board", title: "Open the Board",
                                     role: .outlined, action: onOpenBoard))
    }

    private func retryPlans() {
        state.plans.retrying()
        state.refresh()
    }

    private func groupHead(_ words: String) -> some View { LibraryGroupHead(words: words) }

    private func more(_ words: String, _ press: @escaping () -> Void) -> some View {
        LookVerbButton(verb: LookVerb(id: "more", title: words, role: .quiet, action: press),
                       size: .small)
    }

    private func planRow(_ row: PlanRow, waiting: Bool) -> some View {
        let chosen = state.chosenPlan?.path == row.path
        let day = LibraryRules.dayWords(row.day, now: now)
        return Button { state.choose(plan: row) } label: {
            HStack(alignment: .top, spacing: 8) {
                Image(systemName: waiting ? "hand.raised" : "doc.text")
                    .foregroundStyle(waiting ? Look.warning : Look.accent)
                    .frame(width: 18)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(row.displayTitle)
                        .lookFont(.body, .semibold)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    Text([row.project, day].filter { !$0.isEmpty }.joined(separator: " · "))
                        .lookFont(.fine)
                        .foregroundStyle(Look.subtle)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
            }
            .padding(8)
        }
        .buttonStyle(LookBareStyle(shape: LibraryRowShape.shape))
        .background(LibraryRowShape.shape.fill(chosen ? Look.selected : Look.card))
        .contextMenu {
            LibraryRowMenu(path: row.path, showOnBoard: showOnBoard(row.cardId),
                           openWindow: state.openWindow.map { open in { open(.plan(row)) } })
        }
        .id(row.path)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(chosen ? .isSelected : [])
    }

    private func showOnBoard(_ cardId: String) -> (() -> Void)? {
        guard let card = actions.card(cardId) else { return nil }
        return { onShowOnBoard(card) }
    }

    private func reportMenu(_ row: ScoutReportRow) -> LibraryRowMenu {
        var fileAll: (() -> Void)?
        if let body = state.report.value, body.path == row.path {
            let lines = state.unfiled(body)
            let actions = actions
            if !lines.isEmpty, state.chosenReport == row.path {
                fileAll = { actions.file(lines) }
            }
        }
        return LibraryRowMenu(path: row.path, fileAll: fileAll,
                              showOnBoard: showOnBoard(row.cardId),
                              openWindow: state.openWindow.map { open in
                                  { open(.report(row.path)) }
                              })
    }

    @ViewBuilder
    private func reportLists(_ rows: [ScoutReportRow]) -> some View {
        let waiting = count(.approve) ?? 0
        if waiting > 0 {
            HStack(spacing: 8) {
                Image(systemName: "hand.raised.fill")
                    .foregroundStyle(Look.warning)
                    .accessibilityHidden(true)
                Text(waiting == 1 ? "1 plan waits for your approval"
                                  : "\(waiting) plans wait for your approval")
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 4)
                LookVerbButton(verb: LookVerb(id: "show", title: "Show", role: .quiet) {
                    state.show(.approve)
                }, size: .small)
                .fixedSize()
            }
            .padding(8)
            .background(LibraryRowShape.shape.fill(Look.raised))
        }
        if searching, rows.isEmpty, state.reportList.value != nil {
            if reports.searching {
                LookLoading("Searching the reports' text")
            } else {
                noMatch.frame(minHeight: 220)
            }
        } else {
            FetchedPage(thing: "The reports", reading: "Reading the reports",
                        state: state.reportList, link: client.link,
                        empty: noReports, retry: {
                            state.reportList.retrying()
                            state.refresh()
                        }) { index in
                VStack(alignment: .leading, spacing: 6) {
                    if rows.isEmpty, !searching { noReports.frame(minHeight: 220) }
                    ScoutReportsPane(page: reports, chosen: state.chosenReport, now: now,
                                     onChoose: { state.choose(report: $0) },
                                     menu: { reportMenu($0) })
                    ForEach([state.bodyKey.isEmpty ? "" : state.hitsDetail,
                             index.truncated ? index.truncatedLine : ""]
                        .filter { !$0.isEmpty }, id: \.self) { words in
                        Text(words)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
    }

    private var noReports: LookEmptyPage {
        LookEmptyPage(symbol: "books.vertical", title: "Nothing written down yet",
                      detail: "Scout reports land here as agents write them.",
                      verb: LookVerb(id: "scout", title: "Scout a question",
                                     role: .outlined, action: onScout))
    }
}
