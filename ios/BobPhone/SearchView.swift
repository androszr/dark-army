import SwiftUI

/// What a picture hands the Search tab instead of typing and loading
/// (`TabsPicturesTests`); the app never sets it.
struct PhoneSearchSeed {
    var query = ""
    var plans: [PlanRow] = []
    var reports: [ScoutReportRow] = []
}

private struct PhoneSearchSeedKey: EnvironmentKey {
    static let defaultValue: PhoneSearchSeed? = nil
}

extension EnvironmentValues {
    var phoneSearchSeed: PhoneSearchSeed? {
        get { self[PhoneSearchSeedKey.self] }
        set { self[PhoneSearchSeedKey.self] = newValue }
    }
}

/// The Search tab: one field over cards, agents, plans and reports
/// (`SearchRules`), narrowed by four chips. Cards and agents are filtered
/// from the picture already held and send nothing; plans and reports use the
/// two reads their own screens use. Nothing stores or counts the typed words
/// on the phone; from three characters they also go, sealed, to the Mac as
/// `q` on `scout_reports`, and are kept in memory as that read's memo key.
struct SearchView: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @ObservedObject var client: PhoneClient
    /// The lost pairing's banner press.
    let onForget: () -> Void
    @Environment(\.phoneSearchSeed) private var seed
    @Environment(\.self) private var environment

    @State private var query = ""
    @State private var chip = SearchRules.Chip.everything
    @State private var plans = PlanIndex()
    @State private var reports = ScoutReportIndex()
    @State private var hits = ScoutReportIndex()
    @State private var plansDetail = ""
    @State private var reportsDetail = ""
    @State private var hitsDetail = ""
    /// Groups whose "Show all" was pressed, for this query.
    @State private var expanded: Set<String> = []
    @State private var opened: Opened?

    private enum Opened: Hashable {
        case plan(String), report(String)
    }

    private var board: Board { client.snapshot.board }

    private var bodyKey: String {
        board.scoutReportsBodySearchSupported && ScoutReportSearch.wantsBodySearch(query)
            ? ScoutReportSearch.bodyNeedle(query) : ""
    }

    var body: some View {
        let rows = FleetView.rows(snapshot: client.snapshot)
        let found = results(rows: rows)
        return ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                silentLine
                if !ListSearch.isSearching(query) {
                    Text("Search your cards, agents, plans and reports.")
                        .lookFont(.body)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.horizontal, 6)
                } else {
                    cardGroup(found.cards)
                    agentGroup(found.agents, rows: rows)
                    documentGroup(found.docs)
                    if found.isEmpty {
                        LookEmptyPage(
                            symbol: "magnifyingglass", title: "Nothing found",
                            detail: chip == .everything
                                ? "No card, agent, plan or report has these words."
                                : "Nothing under \(chip.title) has these words.",
                            verb: LookVerb(id: "clear", title: "Clear search",
                                           symbol: "xmark", role: .plain) {
                                query = ""
                                chip = .everything
                            })
                            .frame(minHeight: 320)
                    }
                }
            }
            .padding(Look.Size.edge)
            .containerRelativeFrame(.horizontal, alignment: .leading)
        }
        .background(Look.canvas)
        // Above the results, not above the field: the system's bottom search
        // field is not in the page's safe area while the keyboard is up, so
        // chips stacked there lie on it.
        .safeAreaInset(edge: .top, spacing: 0) { chips.background(Look.canvas) }
        .safeAreaInset(edge: .bottom) {
            if client.status == .unpaired {
                UnpairedBanner(message: client.lastError.isEmpty
                               ? "no longer paired" : client.lastError,
                               onPairAgain: onForget)
            }
        }
        .searchable(text: $query, prompt: "Search")
        .autocorrectionDisabled()
        .textInputAutocapitalization(.never)
        .navigationBarTitleDisplayMode(.inline)
        .navigationDestination(item: $opened) { open in
            switch open {
            case .plan(let path):
                PlanReaderView(client: client, row: planRow(path))
            case .report(let path):
                ScoutReportReaderView(client: client, row: reportRow(path))
            }
        }
        .onAppear {
            if let seed {
                query = seed.query
            }
        }
        .onChange(of: query) { expanded = [] }
        // The held copy first, then a fresh read, each time the tab appears
        // or the Mac starts offering one of the lists.
        .task(id: [board.plansSupported, board.scoutReportsSupported]) { await load() }
        .task(id: bodyKey) { await searchText() }
    }

    private func results(rows: [FleetView.Row]) -> SearchRules.Results {
        SearchRules.search(
            query: query, chip: chip,
            cards: board.cards.map(Self.card),
            agents: rows.map(agent),
            plans: seed?.plans ?? (board.plansSupported ? plans.rows : []),
            reports: seed?.reports ?? (board.scoutReportsSupported ? reports.rows : []),
            hits: hits, now: Date().timeIntervalSince1970)
    }

    private static func card(_ card: BoardCard) -> SearchRules.Card {
        SearchRules.Card(
            id: card.id, title: card.title, summary: card.summary, project: card.project,
            source: card.source, column: card.column, createdAt: card.createdAt,
            needsYou: BoardFacets.needsYou(
                decisionDue: card.decisionDue, manualCheckDue: card.manualCheckDue,
                awaitsReview: card.awaitsReview, refused: !card.dispatchError.isEmpty,
                startAsked: !card.startAskId.isEmpty))
    }

    private func agent(_ row: FleetView.Row) -> SearchRules.Agent {
        let agent = row.agent
        let linked = client.boardCard(forSession: agent.sessionId)
        let cardLine = AgentDetailView.cardLine(card: linked, sessionId: agent.sessionId)
        return SearchRules.Agent(
            id: row.id,
            title: agent.nickname.isEmpty ? agent.name : agent.nickname,
            line: !cardLine.isEmpty ? cardLine
                : (!agent.cardTitle.isEmpty ? agent.cardTitle : agent.name),
            fields: [agent.nickname, String(agent.sessionId.prefix(6)), agent.name,
                     agent.cardTitle, agent.project, cardLine,
                     FleetView.stateWords(row.category)],
            waiting: row.category == .waiting, working: row.category == .running,
            startedAt: agent.startedAt ?? 0, cardId: linked?.id ?? "")
    }

    // MARK: - the groups

    @ViewBuilder
    private func cardGroup(_ cards: [SearchRules.Card]) -> some View {
        group("Cards", key: "cards", count: cards.count) { shown in
            ForEach(Array(cards.prefix(shown).enumerated()), id: \.element.id) { index, found in
                if index > 0 { divider }
                SearchRow(title: marked(found.title),
                          detail: marked([found.project, Self.columnWord(found.column)]
                            .filter { !$0.isEmpty }.joined(separator: " · "))) {
                    symbol(found.column == "done" ? "checkmark.circle.fill" : "square.stack.fill")
                } action: {
                    if let card = board.cards.first(where: { $0.id == found.id }) {
                        sheets.show(.card(card))
                    }
                }
            }
        }
    }

    @ViewBuilder
    private func agentGroup(_ agents: [SearchRules.Agent], rows: [FleetView.Row]) -> some View {
        group("Agents", key: "agents", count: agents.count) { shown in
            ForEach(Array(agents.prefix(shown).enumerated()), id: \.element.id) { index, found in
                if index > 0 { divider }
                if let row = rows.first(where: { $0.id == found.id }) {
                    SearchRow(title: marked(found.title), detail: marked(found.line)) {
                        LookFace(slug: Cast.character(for: row.agent),
                                 state: found.waiting ? .needsYou
                                    : (found.working ? .working : .quiet))
                    } action: {
                        sheets.show(.agent(row.agent, row.category))
                    }
                }
            }
        }
    }

    @ViewBuilder
    private func documentGroup(_ docs: [SearchRules.Doc]) -> some View {
        let failures = [plansDetail, reportsDetail, hitsDetail].filter { !$0.isEmpty }
        group("Plans and reports", key: "docs", count: docs.count,
              failures: failures) { shown in
            ForEach(Array(docs.prefix(shown).enumerated()), id: \.element.key) { index, doc in
                if index > 0 { divider }
                SearchRow(title: marked(doc.title), detail: marked(detail(of: doc))) {
                    symbol("doc.text.fill")
                } action: {
                    opened = doc.kind == .plan ? .plan(doc.path) : .report(doc.path)
                }
            }
        }
    }

    /// One titled group: eight rows, then "Show all N"; a failed read says
    /// so here, with Retry, and hides nothing else.
    @ViewBuilder
    private func group<Rows: View>(_ title: String, key: String, count: Int,
                                   failures: [String] = [],
                                   @ViewBuilder rows: (Int) -> Rows) -> some View {
        if count > 0 || !failures.isEmpty {
            let shown = SearchRules.shown(count: count, expanded: expanded.contains(key))
            Text(title)
                .lookFont(.lead)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 6)
                .padding(.top, 4)
                .accessibilityAddTraits(.isHeader)
            LookCard {
                VStack(alignment: .leading, spacing: 0) {
                    rows(shown.rows)
                    if shown.more > 0 {
                        divider
                        DecryptButton("Show all \(count)") { expanded.insert(key) }
                            .buttonStyle(.look(.plain, .small, wide: true))
                            .padding(.top, 8)
                    }
                    ForEach(failures, id: \.self) { failure in
                        Text(failure)
                            .lookFont(.detail)
                            .foregroundStyle(Look.warning)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(.vertical, 6)
                    }
                    if !failures.isEmpty {
                        DecryptButton("Retry") {
                            PhoneAnalytics.shared.retryPressed()
                            Task {
                                await load()
                                await searchText()
                            }
                        }
                        .buttonStyle(.look(.plain, .small))
                    }
                }
            }
        }
    }

    private var divider: some View {
        Rectangle().fill(Look.line).frame(height: 1).accessibilityHidden(true)
    }

    private func symbol(_ name: String) -> some View {
        Image(systemName: name)
            .lookFont(.body, .semibold)
            .foregroundStyle(Look.accent)
            .padding(4)
            .frame(minWidth: LookRow.iconSide, minHeight: LookRow.iconSide)
            .background(RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
                .fill(Look.accentSoft))
            .accessibilityHidden(true)
    }

    /// `text` with the typed words in the accent colour.
    private func marked(_ text: String) -> AttributedString {
        var out = AttributedString(text)
        for range in SearchRules.ranges(query: query, in: text) {
            if let found = Range(range, in: out) {
                out[found].foregroundColor = Look.accent.color(in: environment)
            }
        }
        return out
    }

    private func detail(of doc: SearchRules.Doc) -> String {
        var parts = [doc.kind == .plan ? "Plan" : "Report"]
        if doc.writtenAt > 0 {
            parts.append(Date(timeIntervalSince1970: doc.writtenAt)
                .formatted(.dateTime.day().month(.abbreviated)))
        }
        if !doc.snippet.isEmpty { parts.append(doc.snippet) }
        return parts.joined(separator: " · ")
    }

    private static func columnWord(_ column: String) -> String {
        switch column {
        case "prep": return "Prep"
        case "backlog", "ready": return "Backlog"
        case "in_progress": return "In progress"
        case "done": return "Done"
        default: return column
        }
    }

    // MARK: - chips and the age line

    private var chips: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            LookGlassGroup(spacing: 8) {
                HStack(spacing: 8) {
                    ForEach(SearchRules.Chip.allCases, id: \.self) { one in
                        let on = chip == one
                        DecryptButton { chip = one } label: {
                            Text(one.title)
                                .lookFont(.detail, .semibold)
                                .foregroundStyle(on ? Look.accent : Look.text)
                                .padding(.horizontal, 16)
                                .frame(minHeight: Look.Size.target)
                                .contentShape(Capsule())
                                .lookGlass(in: Capsule(), interactive: true)
                        }
                        .buttonStyle(.plain)
                        .accessibilityAddTraits(on ? .isSelected : [])
                    }
                }
            }
            .padding(.horizontal, Look.Size.edge)
            .padding(.vertical, 6)
        }
    }

    /// While the Mac is silent, how old the results are.
    private var silentLine: some View {
        ClockReader(clock: client.clock) {
            TimelineView(.periodic(from: .now, by: 2)) { context in
                let standing = LinkStanding.at(context.date, status: client.status,
                                               lastHeard: client.lastHeard,
                                               away: client.via == .relay)
                let asOf = (client.lastHeard ?? client.pictureAsOf)?.timeIntervalSince1970 ?? 0
                if standing != .fine, client.snapshot.generatedAt != 0, asOf > 0 {
                    Text("Your Mac is not answering. "
                         + PillRule.ageWords(asOf: asOf,
                                             now: context.date.timeIntervalSince1970)
                         + ".")
                        .lookFont(.detail)
                        .foregroundStyle(Look.warning)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.horizontal, 6)
                }
            }
        }
    }

    // MARK: - the two reads

    private func planRow(_ path: String) -> PlanRow {
        if let row = (seed?.plans ?? plans.rows).first(where: { $0.path == path }) { return row }
        var row = PlanRow()
        row.path = path
        return row
    }

    private func reportRow(_ path: String) -> ScoutReportRow {
        let held = (seed?.reports ?? reports.rows) + hits.rows
        if let row = held.first(where: { $0.path == path }) { return row }
        var row = ScoutReportRow()
        row.path = path
        return row
    }

    private func load() async {
        guard seed == nil else { return }
        if board.plansSupported {
            if plans.rows.isEmpty, let held = client.heldPlansIndex() { plans = held }
            let fetched = await client.plansIndex()
            if let outcome = PlansLoad.apply(requested: "index", current: "index",
                                             fetched: fetched) {
                if fetched != nil || plans.rows.isEmpty { plans = outcome.value }
                plansDetail = outcome.detail
            }
        }
        if board.scoutReportsSupported {
            if reports.rows.isEmpty, let held = client.heldScoutReportsIndex() { reports = held }
            let fetched = await client.scoutReportsIndex()
            if let outcome = ReportsLoad.apply(requested: "index", current: "index",
                                               fetched: fetched) {
                if fetched != nil || reports.rows.isEmpty { reports = outcome.value }
                reportsDetail = outcome.detail
            }
        }
    }

    /// The reports' text, from three characters and after a pause; an answer
    /// for words typed past is dropped.
    private func searchText() async {
        let asked = bodyKey
        guard seed == nil, !asked.isEmpty else {
            hits = ScoutReportIndex()
            hitsDetail = ""
            return
        }
        try? await Task.sleep(nanoseconds: 300_000_000)
        guard !Task.isCancelled else { return }
        let fetched = await client.scoutReportsIndex(query: asked)
        guard !Task.isCancelled,
              let outcome = ReportsLoad.applyHits(requested: asked, current: bodyKey,
                                                  fetched: fetched)
        else { return }
        hits = outcome.value
        hitsDetail = outcome.detail
    }
}

/// A result: what it is, its title with the typed words marked, one line
/// under it, and a chevron.
private struct SearchRow<Leading: View>: View {
    let title: AttributedString
    let detail: AttributedString
    @ViewBuilder let leading: () -> Leading
    let action: () -> Void
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        DecryptButton(action: action) {
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: Look.Size.gap) {
                leading()
                VStack(alignment: .leading, spacing: 2) {
                    Text(title)
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    if !detail.characters.isEmpty {
                        Text(detail)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .multilineTextAlignment(.leading)
                .frame(maxWidth: .infinity, alignment: .leading)
                if !dynamicTypeSize.isAccessibilitySize {
                    Image(systemName: "chevron.right")
                        .accessibilityHidden(true)
                        .lookFont(.fine, .semibold)
                        .foregroundStyle(Look.subtle)
                }
            }
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, minHeight: Look.Size.row, alignment: .leading)
            .contentShape(Rectangle())
            .accessibilityElement(children: .combine)
        }
        .buttonStyle(.plain)
        .accessibilityHint("Opens")
    }
}
