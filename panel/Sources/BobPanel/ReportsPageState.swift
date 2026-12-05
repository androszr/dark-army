import Combine
import Foundation

/// The Reports page's own view state: the search line, the project row, the
/// list, the text search's hits and the keyboard highlight. Held by
/// `PanelView` in a plain `@State` — which does not observe it — and observed
/// by the rail and the pane alone, so a keystroke or an arrow redraws the
/// Reports page and not the whole window (`plans/2026-12-05-panel-redraw-speed.md`,
/// item 1). The merged, sorted, mapped rows and the per-project counts are
/// folded once per input change here, never per body.
@MainActor
final class ReportsPageState: ObservableObject {
    @Published var search = ""
    @Published var project = ""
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
        VisibleKey(indexRev: indexRev, hitsRev: hitsRev, search: search, project: project)
    }

    /// The instant filter's rows and the text search's hits merged, narrowed
    /// to the chosen project (`ScoutReportsPane.visible`).
    func visible() -> [ScoutReportRow] {
        let key = currentVisibleKey
        if visibleKey == key { return visibleRows }
        visibleFolds += 1
        visibleRows = ScoutReportsPane.visible(index, search: search,
                                               project: project, hits: hits)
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
            ReportListRow(id: row.path, title: row.displayTitle,
                          subtitle: row.verdict, dateLine: ScoutDateLines.line(row),
                          projectLabel: row.project, snippet: row.snippet,
                          badges: ScoutReportBadges.items(row),
                          badgesSpoken: ScoutReportBadges.spoken(row))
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
