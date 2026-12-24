import SwiftUI

/// The Reports tab's wide pane: the scout-report list, newest first, or one
/// report opened as a document — in the board's place, History's way
/// (`RailLayout.LeftPane.reports`; the board stays mounted underneath).
///
/// The list is fetched when the tab is shown, when the board's set of
/// attached reports changes and on the rail's Refresh (`loadKey`); a body is
/// fetched only when a row is opened. Once the search holds
/// `ScoutReportSearch.minBodyChars` characters and the person pauses for
/// 300 ms, the daemon is asked to search the reports' text too (`hits`,
/// keyed on the needle); `ScoutReportSearch.merge` folds those hits into the
/// instant filter's rows. All three go through `ReportsLoad.apply`,
/// so a reply for something the person has moved on from is dropped and a
/// failed fetch never keeps the previous rows. Drawing is on the main
/// actor; the fetches suspend on `URLSession`, never block it.
///
/// `ReportListView` and `ReportReaderView` take rows, header pairs and a
/// body and know nothing of scouts — the manual-check section draws through
/// them unchanged.
struct ScoutReportsPane: View {
    /// Not observed: the pane reads nothing off the snapshot. The load key
    /// arrives from `PanelView`, which already watches the client.
    let client: DaemonClient
    /// The page's own state (search, project, list, hits, highlight), held
    /// by `PanelView` unobserved and observed here and in the rail alone.
    @ObservedObject var page: ReportsPageState
    @Binding var openPath: String
    let loadKey: String
    /// Opens a card's window (X: `PanelView` wires it to
    /// `BoardState.openEditor`); the reader's Card line presses it with the
    /// report's `cardId`. Does nothing until wired.
    var onOpenCard: (String) -> Void = { _ in }
    private var index: ScoutReportIndex {
        get { page.index }
        nonmutating set { if page.index != newValue { page.index = newValue } }
    }
    private var hits: ScoutReportIndex {
        get { page.hits }
        nonmutating set { if page.hits != newValue { page.hits = newValue } }
    }
    private var search: String { page.search }
    private var project: String { page.project }
    private var detail: String {
        get { page.detail }
        nonmutating set { if page.detail != newValue { page.detail = newValue } }
    }
    private var searching: Bool {
        get { page.searching }
        nonmutating set { if page.searching != newValue { page.searching = newValue } }
    }
    /// The list's keyboard highlight (R4): an index into the shown rows,
    /// drawn as a bar; moved by `PanelView` through `ScoutReportListNav`.
    private var highlight: Int? { page.highlight }

    @AppStorage(ScoutReportsPane.sortKey) private var sortRaw = ScoutReportSort.newest.rawValue
    @State private var armedFollowUp: String?
    @State private var filedFollowUps: Set<String> = []
    @State private var followUpTokens: [String: String] = [:]
    @State private var followUpNote = ""
    @State private var report: ScoutReportBody?
    @State private var bodyDetail = ""
    @State private var hitsDetail = ""
    @State private var loading = false

    /// What the list draws — and the rail counts: the instant filter's rows
    /// and the text search's hits merged (`ScoutReportSearch.merge`), then
    /// narrowed to the chosen project.
    static func visible(_ index: ScoutReportIndex, search: String,
                        project: String, hits: ScoutReportIndex) -> [ScoutReportRow] {
        ScoutReportSearch.merge(
            query: search, rows: index.rows,
            hits: ScoutReportSearch.hitRows(query: search, hits: hits))
            .filter { project.isEmpty || $0.project == project }
    }

    /// The sort choice's `UserDefaults` key; the rail's switch writes it.
    static let sortKey = "scoutReportsSort"

    /// The text search's key: the needle once it is long enough, else
    /// empty (no search, and any held hits are cleared).
    private var bodySearchKey: String {
        ScoutReportSearch.wantsBodySearch(search) ? ScoutReportSearch.bodyNeedle(search) : ""
    }

    var body: some View {
        Group {
            if openPath.isEmpty { list } else { reader }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Theme.bg)
        .task(id: loadKey) { await loadIndex() }
        .task(id: openPath) { await loadBody() }
        // A press armed in one report never confirms in the next, and its
        // refusal note does not follow the reader there.
        .onChange(of: openPath) { _, _ in
            armedFollowUp = nil
            followUpNote = ""
        }
        // Keyed on the list's load key too (`ManualChecksView`'s query +
        // filter shape), so Refresh or a newly attached report re-asks a
        // held text search rather than keeping hits from before it.
        .task(id: bodySearchKey + "\u{1}" + loadKey) { await loadHits() }
        // A new search, project or order is a new list: the highlight would
        // point at a different row.
        .onChange(of: "\(search)\u{1}\(project)\u{1}\(sortRaw)") { _, _ in
            page.highlight = nil
        }
    }

    /// The list's lines, folded once per input change (`ReportsPageState`).
    private var rows: [ReportListRow] { page.lines(sortRaw: sortRaw) }

    /// Whether the text search has answered for what is typed now.
    private var bodySearchAnswered: Bool {
        !bodySearchKey.isEmpty && hits.query == bodySearchKey
    }

    private var emptyLine: String {
        if loading && index.rows.isEmpty { return "reading the reports…" }
        if ScoutReportSearch.isSearching(search), !index.rows.isEmpty {
            if searching { return "searching the reports' text…" }
            return ScoutReportSearch.noMatchLine(
                query: search, searchedText: bodySearchAnswered)
        }
        return index.rows.isEmpty ? "No scout reports yet." : ""
    }

    /// The text search's own words: a failed or unavailable reply, or what
    /// the reading bound and the hit cap left out.
    private var searchDetail: String {
        bodySearchKey.isEmpty ? "" : hitsDetail
    }

    private var list: some View {
        VStack(alignment: .leading, spacing: 0) {
            if !detail.isEmpty {
                Text(detail)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 18)
                    .padding(.top, 14)
                    .padding(.bottom, 6)
            }
            if !searchDetail.isEmpty {
                Text(searchDetail)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 18)
                    .padding(.bottom, 6)
            }
            ReportListView(rows: rows, emptyLine: emptyLine, highlight: highlight) { path in
                openPath = path
            }
        }
    }

    @ViewBuilder
    private var reader: some View {
        let row = index.rows.first { $0.path == openPath }
            ?? hits.rows.first { $0.path == openPath }
        if let report, report.available {
            ReportReaderView(
                title: report.title.isEmpty
                    ? (row?.displayTitle ?? "") : report.title,
                subtitle: [report.project, row.map { ScoutDateLines.line($0) } ?? ""]
                    .filter { !$0.isEmpty }.joined(separator: " · "),
                headerRows: ScoutReportHeader.rows(report.header)
                    .map { ($0.label, $0.value) },
                text: report.body, path: report.path,
                backLabel: "‹ Reports",
                headerAction: { label, value in
                    headerAction(label: label, value: value, report: report, row: row)
                },
                note: followUpNote,
                onBack: { openPath = "" })
        } else {
            ReportReaderView(
                title: row?.displayTitle ?? "",
                subtitle: "", headerRows: [], text: "", path: openPath,
                unavailable: report == nil ? "" : bodyDetail,
                waiting: report == nil,
                backLabel: "‹ Reports",
                onBack: { openPath = "" })
        }
    }

    /// The reader's two presses: the Card line opens its card window; each
    /// Follow-up line files a Prep card (R6), the second press confirms.
    private func headerAction(label: String, value: String, report: ScoutReportBody,
                              row: ScoutReportRow?) -> ReportHeaderAction? {
        if label == "Card" {
            let id = row?.cardId ?? ""
            guard !id.isEmpty else { return nil }
            return ReportHeaderAction(label: "Open card", says: "Open the card window",
                                      run: { onOpenCard(id) })
        }
        guard label == "Follow-up" else { return nil }
        // Keyed by the report as well as the line: two reports can list the
        // same follow-up, and each files its own card.
        let key = report.path + "\u{1}" + value
        if filedFollowUps.contains(key) {
            return ReportHeaderAction(label: "Filed in Prep", says: "Filed in Prep",
                                      enabled: false, run: {})
        }
        let armed = armedFollowUp == key
        return ReportHeaderAction(
            label: armed ? "Press again to file" : "File as card",
            says: armed ? "Press again to file this follow-up as a Prep card"
                        : "File this follow-up as a Prep card",
            run: { pressFollowUp(value, report: report, row: row) })
    }

    private func pressFollowUp(_ line: String, report: ScoutReportBody, row: ScoutReportRow?) {
        let key = report.path + "\u{1}" + line
        let step = ScoutFollowUp.press(armed: armedFollowUp, line: key)
        armedFollowUp = step.armed
        guard step.confirmed else { return }
        let token = followUpTokens[key]
            ?? UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        followUpTokens[key] = token
        let project = report.project.isEmpty ? (row?.project ?? "") : report.project
        let root = report.root.isEmpty ? (row?.root ?? "") : report.root
        let notes = ScoutFollowUp.notes(line: line, path: report.path)
        Task {
            let result = await client.boardCreate(
                title: ScoutFollowUp.title(line), summary: notes, prompt: notes,
                project: project, root: root, tool: "", column: "prep",
                createToken: token)
            if result.ok { filedFollowUps.insert(key) }
            followUpNote = result.ok ? "" : result.detail
        }
    }

    /// The list's last read time and whether a read is out, for the column's
    /// `PageColumnHeader` (the rail draws them from the same page state).
    private func reportRead(_ at: Date?, _ busy: Bool) {
        if page.listLoading != busy { page.listLoading = busy }
        if !busy, let at { page.readAt = at }
    }

    private func loadIndex() async {
        let requested = loadKey
        loading = true
        reportRead(nil, true)
        let fetched = await client.scoutReportsIndex()
        // `.task(id:)` cancels this load when the key moves on; a
        // cancelled load's reply is the stale one, and it reports nothing —
        // the load that replaced it owns the loading mark and the age.
        guard !Task.isCancelled else { return }
        loading = false
        reportRead(fetched == nil ? nil : Date(), false)
        guard let outcome = ReportsLoad.apply(requested: requested,
                                              current: requested,
                                              fetched: fetched)
        else { return }
        index = outcome.value
        detail = outcome.detail
    }

    /// The text search: nothing below the threshold (and the held hits
    /// cleared at once, so no stale snippet lingers), else a 300 ms pause —
    /// `.task(id:)` cancels it when the needle moves, which is the
    /// stale-reply rule — then one read with `q`.
    private func loadHits() async {
        let key = bodySearchKey
        searching = false
        guard !key.isEmpty else {
            hits = ScoutReportIndex()
            hitsDetail = ""
            return
        }
        try? await Task.sleep(nanoseconds: 300_000_000)
        guard !Task.isCancelled else { return }
        searching = true
        let fetched = await client.scoutReportsIndex(query: key)
        guard !Task.isCancelled else { return }
        searching = false
        guard let outcome = ReportsLoad.applyHits(requested: key,
                                                  current: bodySearchKey,
                                                  fetched: fetched)
        else { return }
        hits = outcome.value
        hitsDetail = outcome.detail
    }

    private func loadBody() async {
        let requested = openPath
        report = nil
        bodyDetail = ""
        guard !requested.isEmpty else { return }
        let fetched = await client.scoutReportBody(path: requested)
        guard let outcome = ReportsLoad.apply(requested: requested,
                                              current: openPath,
                                              fetched: fetched)
        else { return }
        report = outcome.value
        bodyDetail = outcome.detail
    }
}

/// One line of a report list, composed by the section that owns the rows.
struct ReportListRow: Identifiable, Equatable {
    let id: String
    let title: String
    let subtitle: String
    let dateLine: String
    let projectLabel: String
    /// A line quoting where a text search found its term; `""` for none.
    var snippet = ""
    /// The confidence / checked badges (`ScoutReportBadges`); empty for none.
    var badges: [String] = []
    var badgesSpoken = ""
}

/// A dated list of documents, one press per row. Generic: it draws what it
/// is handed and names no kind of report.
struct ReportListView: View {
    let rows: [ReportListRow]
    var emptyLine = ""
    /// The keyboard highlight's row index; nil draws none.
    var highlight: Int? = nil
    let onOpen: (String) -> Void

    var body: some View {
        ScrollViewReader { proxy in
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0) {
                if rows.isEmpty, !emptyLine.isEmpty {
                    // A sentence that ends on "…" is a read still in flight
                    // ("reading the reports…", "searching the reports'
                    // text…"), so it wears the small spinner (Q9).
                    Group {
                        if emptyLine.hasSuffix("…") {
                            LoadingLine(text: emptyLine, font: Theme.mono(11),
                                        color: Theme.faint)
                        } else {
                            Text(emptyLine)
                                .font(Theme.mono(11))
                                .foregroundStyle(Theme.faint)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .padding(.horizontal, 18)
                    .padding(.vertical, 10)
                }
                ForEach(Array(rows.enumerated()), id: \.element.id) { at, row in
                    Button { onOpen(row.id) } label: { line(row) }
                        .buttonStyle(.plain)
                        .background(highlight == at ? Theme.well : Color.clear)
                        .id(row.id)
                        .clickable()
                        .accessibilityElement(children: .ignore)
                        .accessibilityLabel(spoken(row))
                        .accessibilityAddTraits(.isButton)
                    Rectangle().fill(Theme.hair).frame(height: 1)
                        .padding(.horizontal, 18)
                }
            }
            .padding(.bottom, 12)
        }
        .onChange(of: highlight) { _, at in
            if let at, rows.indices.contains(at) { proxy.scrollTo(rows[at].id) }
        }
        }
    }

    private func line(_ row: ReportListRow) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Text(row.title)
                    .font(Theme.mono(12, weight: .semibold))
                    .foregroundStyle(Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 8)
                Text(row.dateLine)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
            }
            if !row.subtitle.isEmpty {
                Text(row.subtitle)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !row.snippet.isEmpty {
                Text(row.snippet)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !row.projectLabel.isEmpty || !row.badges.isEmpty {
                HStack(spacing: 8) {
                    if !row.projectLabel.isEmpty {
                        Text(row.projectLabel)
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.faint)
                    }
                    ForEach(row.badges, id: \.self) { badge in
                        Text(badge)
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.dim)
                            .padding(.horizontal, 5)
                            .padding(.vertical, 1)
                            .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 18)
        .padding(.vertical, 9)
        .contentShape(Rectangle())
    }

    private func spoken(_ row: ReportListRow) -> String {
        [row.title, row.subtitle,
         row.snippet.isEmpty ? "" : "found: " + row.snippet,
         row.projectLabel, row.badgesSpoken, row.dateLine]
            .filter { !$0.isEmpty }.joined(separator: ", ")
    }
}

/// One document opened: a way back, the title, the header as labelled
/// lines, then the body through the same renderer plans and cards use.
/// Generic: the header's labels are whatever the caller hands in.
struct ReportReaderView: View {
    let title: String
    var subtitle = ""
    let headerRows: [(String, String)]
    let text: String
    let path: String
    /// The daemon's words when the document could not be served.
    var unavailable = ""
    /// Still fetching.
    var waiting = false
    /// The label drawn in the reader's brightest ink.
    var highlight = "Verdict"
    var backLabel = "‹ Back"
    /// A button beside a header line, asked per `(label, value)`; nil for
    /// none. Generic: the caller decides which lines carry one.
    var headerAction: ((String, String) -> ReportHeaderAction?)? = nil
    /// A line under the header for what a press there answered (a refusal).
    var note = ""
    /// Which reader a copy of the text is counted under.
    var proseReader: DocumentProse.Reader = .reportsPane
    let onBack: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Button(action: onBack) {
                Text(backLabel)
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
            }
            .buttonStyle(.plain)
            .clickable()
            .accessibilityLabel("Back to the list")
            .padding(.horizontal, 18)
            .padding(.top, 12)
            .padding(.bottom, 8)
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    if !title.isEmpty {
                        Text(title)
                            .font(Theme.mono(15, weight: .semibold))
                            .foregroundStyle(Theme.phosphorBright)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !subtitle.isEmpty {
                        Text(subtitle)
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.faint)
                    }
                    if waiting {
                        LoadingLine(text: "fetching…", font: Theme.mono(11),
                                    color: Theme.faint)
                    }
                    if !unavailable.isEmpty {
                        Text(unavailable)
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.amber)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !headerRows.isEmpty { header }
                    if !note.isEmpty {
                        Text(note)
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.amber)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !text.isEmpty {
                        DocumentProseView(source: text, base: 11, reader: proseReader)
                            .equatable()
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    if !path.isEmpty {
                        Text(path)
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.faint)
                            .textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .padding(.horizontal, 18)
                .padding(.bottom, 16)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    private var header: some View {
        Grid(alignment: .leadingFirstTextBaseline, horizontalSpacing: 14,
             verticalSpacing: 5) {
            ForEach(Array(headerRows.enumerated()), id: \.offset) { _, pair in
                GridRow {
                    Text(pair.0)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                        .gridColumnAlignment(.trailing)
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Text(pair.1)
                            .font(Theme.mono(12, weight: pair.0 == highlight ? .semibold : .regular))
                            .foregroundStyle(pair.0 == highlight
                                             ? Theme.phosphorBright : Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                            .textSelection(.enabled)
                        if let action = headerAction?(pair.0, pair.1) {
                            Spacer(minLength: 4)
                            Button(action: action.run) {
                                Text(action.label)
                                    .font(Theme.mono(10, weight: .semibold))
                                    .foregroundStyle(action.enabled ? Theme.phosphor : Theme.faint)
                                    .padding(.horizontal, 7)
                                    .padding(.vertical, 2)
                                    .overlay(Rectangle().strokeBorder(Theme.control, lineWidth: 1))
                                    .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .clickable()
                            .disabled(!action.enabled)
                            .accessibilityLabel(action.says)
                        }
                    }
                }
                .accessibilityElement(children: .contain)
            }
        }
        .padding(10)
        .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
    }
}

/// One press beside a reader's header line (`ReportReaderView.headerAction`).
struct ReportHeaderAction {
    let label: String
    /// Its accessibility label. Not `spoken:`, which names a chatter line
    /// (`test_agent_chatter.py::test_every_call_site_speaks`).
    let says: String
    var enabled = true
    let run: () -> Void
}
