import SwiftUI

/// The Reports tab's rail: the `>` search line, the project rows, the
/// count and the way back to the board. The list itself is
/// `ScoutReportsPane`, in the board's place. The search field reports its
/// caret through `onEditing` (`PanelView.setStripEditing`, `CommRail`'s
/// hop), so the key monitor stands aside while somebody types.
struct ScoutReportsRail: View {
    /// Search, project, the list, the hits, the read state: the page's own
    /// state, observed here and by the pane alone.
    @ObservedObject var page: ReportsPageState
    var onEditing: (Bool) -> Void = { _ in }
    var onRefresh: () -> Void = {}
    var onBoard: () -> Void = {}
    var boardTitle = "Board"

    @FocusState private var searchFocused: Bool
    /// The pane reads the same key.
    @AppStorage(ScoutReportsPane.sortKey) private var sortRaw = ScoutReportSort.newest.rawValue

    private var index: ScoutReportIndex { page.index }
    private var searching: Bool { page.searching }
    private var search: String { page.search }
    private var project: String { page.project }
    /// The merged list's length, folded once per input change.
    private var shown: Int { page.visible().count }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    PageColumnHeader(page: "reports", readAt: page.readAt, loading: page.listLoading,
                                     onRefresh: onRefresh, onBoard: onBoard,
                                     boardTitle: boardTitle)
                    searchField
                    Text("\(index.rows.count) reports · \(shown) shown"
                         + (searching ? " · searching…" : ""))
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                    sortRow
                    projectRows
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 8)
            }
        }
        .onChange(of: searchFocused) { _, focused in onEditing(focused) }
        .onDisappear { onEditing(false) }
    }

    private var searchField: some View {
        HStack(spacing: 6) {
            Text(">")
                .font(Theme.mono(12, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
                .accessibilityHidden(true)
            TextField(Self.placeholder, text: $page.search)
                .textFieldStyle(.plain)
                .font(Theme.mono(12))
                .foregroundStyle(Theme.phosphorBright)
                .focused($searchFocused)
                .accessibilityLabel("Search the reports")
                .accessibilityHint("Matches titles, verdicts, questions and projects at once, and the reports' text after a pause")
            if !search.isEmpty {
                railButton(label: "×", spoken: "Clear the search", active: false,
                           fill: false) { page.search = "" }
            }
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 5)
        .overlay(Rectangle().strokeBorder(Theme.control, lineWidth: 1))
    }

    /// The column's one placeholder (R3).
    static let placeholder = "Search reports"

    private var sortRow: some View {
        HStack(spacing: 6) {
            Text("sort")
                .font(Theme.mono(10))
                .foregroundStyle(Theme.faint)
            ForEach(ScoutReportSort.allCases, id: \.self) { sort in
                railButton(label: sort.label, spoken: "Sort \(sort.label)",
                           active: ScoutReportSort.named(sortRaw) == sort,
                           fill: false) { sortRaw = sort.rawValue }
            }
        }
    }

    private var projectRows: some View {
        VStack(alignment: .leading, spacing: 3) {
            let counts = page.counts()
            projectButton(label: "ALL", value: "", count: counts.all)
            ForEach(counts.projects, id: \.self) { name in
                projectButton(label: name, value: name,
                              count: counts.perProject[name] ?? 0)
            }
        }
    }

    private func projectButton(label: String, value: String, count: Int) -> some View {
        let active = project == value
        return railButton(label: "\(label) · \(count)",
                          spoken: (value.isEmpty ? "Every project" : "Project \(label)")
                              + ", \(count) reports",
                          active: active, leading: true) { page.project = value }
            .background(active ? Theme.well : Color.clear)
    }

    /// Every press in this rail is a word in the rail's monospace: one
    /// button shape, one cursor affordance.
    private func railButton(label: String, spoken: String, active: Bool,
                            leading: Bool = false, fill: Bool = true,
                            action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(label)
                .font(Theme.mono(11, weight: active ? .semibold : .regular))
                .foregroundStyle(active ? Theme.phosphor : Theme.faint)
                .frame(maxWidth: fill ? .infinity : nil,
                       alignment: leading ? .leading : .center)
                .padding(.horizontal, 6)
                .padding(.vertical, leading ? 2 : 6)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel(spoken)
    }
}
