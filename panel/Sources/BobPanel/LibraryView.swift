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

    func walk(step: Int, scope: Set<String>) {
        state.walk(step: step, plans: plans(scope: scope).order,
                   reports: reportRows.map(\.path))
    }

    var chosenPath: String {
        state.source.showsPlans ? state.chosenPlan?.path ?? "" : state.chosenReport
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

    /// The page's one marked button: Approve, or the first unfiled follow-up.
    var mainPress: LookVerb? {
        if state.source.showsPlans { return approveVerb }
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
    let scope: Set<String>
    /// False draws what the state holds and reads nothing (a picture).
    var reads = true
    var now = Date()
    var onOpenCard: (BoardCard) -> Void = { _ in }
    var onShowOnBoard: (BoardCard) -> Void = { _ in }
    var onOpenBoard: () -> Void = {}
    var onScout: () -> Void = {}
    /// Escape reads whether a search is on.
    var onSearchChange: () -> Void = {}

    @AppStorage(ScoutReportsPane.sortKey) private var sortRaw = ScoutReportSort.newest.rawValue

    init(state: LibraryState, client: DaemonClient, scope: Set<String>,
         reads: Bool = true, now: Date = Date(),
         onOpenCard: @escaping (BoardCard) -> Void = { _ in },
         onShowOnBoard: @escaping (BoardCard) -> Void = { _ in },
         onOpenBoard: @escaping () -> Void = {},
         onScout: @escaping () -> Void = {},
         onSearchChange: @escaping () -> Void = {}) {
        self.state = state
        self.client = client
        self.presses = state.presses
        self.reports = state.reports
        self.scope = scope
        self.reads = reads
        self.now = now
        self.onOpenCard = onOpenCard
        self.onShowOnBoard = onShowOnBoard
        self.onOpenBoard = onOpenBoard
        self.onScout = onScout
        self.onSearchChange = onSearchChange
    }

    private var actions: LibraryActions { LibraryActions(state: state, client: client) }

    /// The board's attached reports: a scout attaching one reads again.
    private var attached: String {
        Set(client.snapshot.board.cards.map(\.reportPath).filter { !$0.isEmpty })
            .sorted().joined(separator: "\u{1}")
    }

    private var listKey: String {
        "\(state.source.rawValue)\u{1}\(state.reload)\u{1}\(state.source == .reports ? attached : "")"
    }

    var body: some View {
        PageSplit(id: "library", sources: 200, list: 330) {
            sourcesColumn
        } list: {
            listColumn
        } reader: {
            readerColumn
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
        .onChange(of: client.link) { old, new in
            if old.isSilent, !new.isSilent { state.refresh() }
        }
        .task(id: listKey) { await loadList() }
        .task(id: "\(state.source.rawValue)\u{1}\(state.bodyKey)\u{1}\(state.reload)\u{1}\(attached)") {
            guard reads, state.source == .reports else { return }
            await state.loadHits { await client.scoutReportsIndex(query: $0) }
        }
        .task(id: "\(state.chosenReport)\u{1}\(state.reload)") { await loadReport() }
        .task(id: "\(state.chosenPlan?.path ?? "")\u{1}\(state.reload)") { await loadPlan() }
    }

    // MARK: reads

    private func loadList() async {
        guard reads else { return }
        if state.source.showsPlans {
            await state.loadPlans { await client.plansIndex() }
        } else {
            await state.loadReports { await client.scoutReportsIndex() }
        }
    }

    private func loadReport() async {
        guard reads else { return }
        await state.loadReport { await client.scoutReportBody(path: $0) }
    }

    private func loadPlan() async {
        guard reads else { return }
        await state.loadPlanDocument()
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
            }
            .padding(Look.Size.gap)
        }
    }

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
        let reportRows = state.source.showsPlans ? [] : actions.reportRows
        return ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    listHead
                    if state.source.showsPlans {
                        planLists(list)
                    } else {
                        reportLists(reportRows)
                    }
                }
                .padding(Look.Size.gap)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .onChange(of: actions.chosenPath) { _, path in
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
        .onChange(of: listedChosen(list), initial: true) { _, row in
            if let row { state.keep(row, board: client.snapshot.board) }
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

    private func groupHead(_ words: String) -> some View {
        Text(words)
            .lookFont(.detail, .semibold)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.top, 6)
            .accessibilityAddTraits(.isHeader)
    }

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
            LibraryRowMenu(path: row.path, showOnBoard: showOnBoard(row.cardId))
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
                              showOnBoard: showOnBoard(row.cardId))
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

    // MARK: the reader

    private var readerColumn: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                if state.source.showsPlans { planReader } else { reportReader }
            }
            .padding(Look.Size.edge)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(LibraryPager(request: state.scrollRequest))
        }
        // Another item starts at its top.
        .id(actions.chosenPath)
    }

    private func nothingChosen(_ words: String) -> some View {
        Text(words)
            .lookFont(.body)
            .foregroundStyle(Look.muted)
            .frame(maxWidth: .infinity)
            .padding(.vertical, Look.Size.edge)
    }

    @ViewBuilder
    private var planReader: some View {
        if let row = state.chosenPlan {
            let card = actions.card(row.cardId)
            FetchedPage(thing: "The plan", reading: "Reading the plan",
                        state: state.planDocument, link: client.link,
                        empty: noPlans, retry: {
                            state.planDocument.retrying()
                            Task { await loadPlan() }
                        }) { document in
                LibraryPlanReader(
                    state: state, row: row, document: document, card: card,
                    approve: actions.approveVerb, now: now,
                    openCard: card.map { card in { onOpenCard(card) } },
                    showOnBoard: showOnBoard(row.cardId))
            }
        } else {
            nothingChosen("Choose a plan to read it here.")
        }
    }

    @ViewBuilder
    private var reportReader: some View {
        if !state.chosenReport.isEmpty {
            FetchedPage(thing: "The report", reading: "Reading the report",
                        state: state.report, link: client.link,
                        empty: noReports, retry: {
                            state.report.retrying()
                            Task { await loadReport() }
                        }) { body in
                let row = actions.reportRows.first { $0.path == body.path }
                let card = actions.card(row?.cardId ?? "")
                let actions = actions
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    LibraryReaderHead(
                        tag: "Scout report",
                        place: [body.project,
                                row.map { LibraryRules.dayWords($0.day, now: now) } ?? ""]
                            .filter { !$0.isEmpty }.joined(separator: " · "),
                        openCard: card.map { card in { onOpenCard(card) } },
                        unchecked: (body.checked ?? row?.checked) == false) {
                        LibraryRowMenu(
                            path: body.path,
                            fileAll: actions.state.unfiled(body).isEmpty ? nil
                                : { actions.file(actions.state.unfiled(body)) },
                            showOnBoard: showOnBoard(row?.cardId ?? ""))
                    }
                    ScoutReportAnswerReader(
                        state: state, report: body, row: row,
                        follow: { actions.followVerb($0, outlined: $1) })
                }
            }
        } else {
            nothingChosen("Choose a report to read it here.")
        }
    }
}
