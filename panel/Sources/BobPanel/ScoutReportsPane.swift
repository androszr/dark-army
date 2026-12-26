import SwiftUI

/// The Library's scout reports: the list, each report titled by its answer,
/// and the reader that draws the answer above the full text. The reads are
/// `LibraryView`'s; the search, sort and folds are `ReportsPageState`'s.
struct ScoutReportsPane: View {
    /// The list's state, observed here and by the page alone.
    @ObservedObject var page: ReportsPageState
    let chosen: String
    let now: Date
    let onChoose: (String) -> Void
    let menu: (ScoutReportRow) -> LibraryRowMenu

    @AppStorage(ScoutReportsPane.sortKey) private var sortRaw = ScoutReportSort.newest.rawValue

    /// What the list draws — the instant filter's rows and the text search's
    /// hits merged (`ScoutReportSearch.merge`), then narrowed to one project.
    static func visible(_ index: ScoutReportIndex, search: String,
                        project: String, hits: ScoutReportIndex) -> [ScoutReportRow] {
        ScoutReportSearch.merge(
            query: search, rows: index.rows,
            hits: ScoutReportSearch.hitRows(query: search, hits: hits))
            .filter { project.isEmpty || $0.project == project }
    }

    /// The sort choice's `UserDefaults` key.
    static let sortKey = "scoutReportsSort"

    var body: some View {
        let lines = page.lines(sortRaw: sortRaw)
        let rows = page.shown(sortRaw: sortRaw)
        LazyVStack(alignment: .leading, spacing: 4) {
            ForEach(Array(zip(lines, rows)), id: \.0.id) { line, row in
                Button { onChoose(line.id) } label: { face(line, day: row.day) }
                    .buttonStyle(LookBareStyle(shape: LibraryRowShape.shape))
                    .background(LibraryRowShape.shape
                        .fill(chosen == line.id ? Look.selected : Look.card))
                    .contextMenu { menu(row) }
                    .id(line.id)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(spoken(line))
                    .accessibilityAddTraits(chosen == line.id ? [.isButton, .isSelected]
                                                             : .isButton)
            }
        }
    }

    private func face(_ row: ReportListRow, day: String) -> some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: row.amber ? "exclamationmark.circle.fill" : "binoculars")
                .foregroundStyle(row.amber ? Look.warning : Look.accent)
                .frame(width: 18)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(row.title)
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                if !row.subtitle.isEmpty {
                    Text(row.subtitle)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !row.snippet.isEmpty {
                    Text(row.snippet)
                        .lookFont(.detail)
                        .foregroundStyle(Look.subtle)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if row.unchecked { LookTag(words: "unchecked", tone: .warning) }
                Text([row.answer, row.projectLabel, dayLine(day, row)]
                    .filter { !$0.isEmpty }.joined(separator: " · "))
                    .lookFont(.fine)
                    .foregroundStyle(row.answer.isEmpty ? Look.subtle : Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
        }
        .padding(8)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func dayLine(_ day: String, _ row: ReportListRow) -> String {
        let words = LibraryRules.dayWords(day, now: now)
        return words.isEmpty ? row.dateLine : words
    }

    private func spoken(_ row: ReportListRow) -> String {
        [row.title, row.answer, row.subtitle,
         row.snippet.isEmpty ? "" : "found: " + row.snippet,
         row.projectLabel, row.badgesSpoken, row.dateLine]
            .filter { !$0.isEmpty }.joined(separator: ", ")
    }
}

/// One line of the report list, composed by `ReportsPageState`.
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
    /// The report failed its shape check.
    var unchecked = false
    /// An amber icon: no clear answer, or one that asks for something.
    var amber = false
    var answer = ""
}

/// One report opened: the question as the headline, a card with the answer,
/// why, the follow-ups and the confidence, then the text and its path.
struct ScoutReportAnswerReader: View {
    @ObservedObject var state: LibraryState
    let report: ScoutReportBody
    let row: ScoutReportRow?
    /// The verb beside one follow-up line, nil where it is filed or held.
    let follow: (String, Bool) -> LookVerb?

    private var question: String {
        let asked = report.header["question"]?.lines.joined(separator: " ") ?? ""
        if !asked.isEmpty { return asked }
        return report.title.isEmpty ? (row?.displayTitle ?? "") : report.title
    }

    private func line(_ key: String) -> String {
        report.header[key]?.lines.joined(separator: ", ") ?? ""
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            Text(question)
                .lookFont(.headline)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            LookCard {
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    part("Answer", LibraryRules.reportTitle(verdict: line("verdict")),
                         strong: true)
                    let why = LibraryRules.why(report.body)
                    if !why.isEmpty { part("Why", why) }
                    followUps
                    if !line("confidence").isEmpty { part("Confidence", line("confidence")) }
                }
            }
            if !report.body.isEmpty {
                DocumentProseView(source: report.body, base: Look.TypeSize.body,
                                  reader: .reportsPane)
                    .equatable()
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            LibraryPathLine(path: report.path)
        }
    }

    private func part(_ name: String, _ words: String, strong: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(name).lookFont(.fine, .semibold).foregroundStyle(Look.muted)
            Text(words)
                .lookFont(.body, strong ? .semibold : nil)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
        }
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private var followUps: some View {
        let lines = report.header["follow_ups"]?.lines ?? []
        let first = state.unfiled(report).first
        ForEach(Array(lines.enumerated()), id: \.offset) { _, text in
            let key = LibraryState.followKey(report.path, text)
            VStack(alignment: .leading, spacing: 4) {
                part("Follow-up", text)
                if state.filed.contains(key) {
                    LookTag(words: "Filed in Prep", symbol: "checkmark", tone: .good)
                } else if let verb = follow(text, text == first) {
                    LookVerbButton(verb: verb)
                }
                if let words = state.refusals[key] { LookRefused(words: words) }
            }
        }
    }
}
