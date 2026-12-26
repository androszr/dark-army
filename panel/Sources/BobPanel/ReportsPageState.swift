import Combine
import Foundation

/// The Library's report list state: the search, the list, the text search's
/// hits and the folds. Held by `LibraryState`; the merged, sorted, mapped rows
/// and the per-project counts are folded once per input change here, never per
/// body (`plans/2026-12-05-panel-redraw-speed.md`, item 1).
@MainActor
final class ReportsPageState: ObservableObject {
    @Published var search = ""
    @Published var project = ""
    /// The sidebar's chosen projects; empty is all of them.
    @Published var scope: Set<String> = []
    @Published var index = ScoutReportIndex() { didSet { indexRev &+= 1; highlight = nil } }
    /// The text search's reply, beside `index` so the rail's count and the
    /// pane's list read one merged list.
    @Published var hits = ScoutReportIndex() { didSet { hitsRev &+= 1; highlight = nil } }
    @Published var searching = false
    @Published var detail = ""
    /// When the list was last read and whether a read is out, for the
    /// column's freshness line; the pane reports both.
    @Published var readAt: Date?
    @Published var listLoading = false
    /// The list's keyboard highlight (R4), an index into the shown rows.
    /// Cleared whenever the index or the hits are replaced: after a refresh
    /// the same position may be another report, and Return must never open
    /// one the person did not point at.
    @Published var highlight: Int?

    private var indexRev = 0
    private var hitsRev = 0

    struct VisibleKey: Equatable {
        var indexRev: Int
        var hitsRev: Int
        var search: String
        var project: String
        var scope: Set<String>
    }

    struct RowsKey: Equatable {
        var visible: VisibleKey
        var sort: String
    }

    struct Counts: Equatable {
        var all = 0
        var perProject: [String: Int] = [:]
        /// The project names in first-seen order (`ScoutReportIndex.projects`).
        var projects: [String] = []
    }

    private var visibleKey: VisibleKey?
    private var visibleRows: [ScoutReportRow] = []
    private var rowsKey: RowsKey?
    private var sortedRows: [ScoutReportRow] = []
    private var listRows: [ReportListRow] = []
    private var countsRev: Int?
    private var countsValue = Counts()
    /// How many times each fold actually ran — read by the tests.
    private(set) var visibleFolds = 0
    private(set) var rowFolds = 0
    private(set) var countFolds = 0

    private var currentVisibleKey: VisibleKey {
        VisibleKey(indexRev: indexRev, hitsRev: hitsRev, search: search, project: project,
                   scope: scope)
    }

    /// The instant filter's rows and the text search's hits merged, narrowed
    /// to the chosen project (`ScoutReportsPane.visible`).
    func visible() -> [ScoutReportRow] {
        let key = currentVisibleKey
        if visibleKey == key { return visibleRows }
        visibleFolds += 1
        visibleRows = ScoutReportsPane.visible(index, search: search,
                                               project: project, hits: hits)
            .filter { scope.isEmpty || scope.contains($0.project) }
        visibleKey = key
        return visibleRows
    }

    private func sorted(sortRaw: String) -> [ScoutReportRow] {
        let key = RowsKey(visible: currentVisibleKey, sort: sortRaw)
        if rowsKey == key { return sortedRows }
        let rows = visible()
        rowFolds += 1
        sortedRows = ScoutReportSort.named(sortRaw).sorted(rows)
        listRows = sortedRows.map { row in
            ReportListRow(id: row.path,
                          title: LibraryRules.reportTitle(verdict: row.verdict),
                          subtitle: row.question.isEmpty ? row.displayTitle : row.question,
                          dateLine: ScoutDateLines.line(row),
                          projectLabel: row.project, snippet: row.snippet,
                          badges: ScoutReportBadges.items(row),
                          badgesSpoken: ScoutReportBadges.spoken(row),
                          unchecked: row.checked == false,
                          amber: LibraryRules.amber(verdict: row.verdict,
                                                    recommendation: row.recommendation),
                          answer: LibraryRules.answerWord(
                              recommendation: row.recommendation))
        }
        rowsKey = key
        return sortedRows
    }

    /// What the list draws, in the chosen order — what `highlight` indexes.
    func shown(sortRaw: String) -> [ScoutReportRow] { sorted(sortRaw: sortRaw) }

    /// The same rows as the list's lines.
    func lines(sortRaw: String) -> [ReportListRow] {
        _ = sorted(sortRaw: sortRaw)
        return listRows
    }

    /// The rail's counts: every report, and one pass for each project.
    func counts() -> Counts {
        if countsRev == indexRev { return countsValue }
        countFolds += 1
        var per: [String: Int] = [:]
        for row in index.rows { per[row.project, default: 0] += 1 }
        countsValue = Counts(all: index.rows.count, perProject: per,
                             projects: index.projects)
        countsRev = indexRev
        return countsValue
    }
}
