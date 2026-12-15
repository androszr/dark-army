import Combine
import Foundation

/// The Autopilot page's own view state: the goal list, the chosen goal and
/// its page. Held by `PanelView` in a plain `@State` — which does not
/// observe it — and observed by the rail and the pane alone, so a reload
/// redraws this page and not the window (`ReportsPageState`'s rule).
@MainActor
final class AutopilotPageState: ObservableObject {
    @Published var goals: [AutopilotGoalRow] = []
    /// The chosen goal's id; empty until the list arrives.
    @Published var selected = ""
    @Published var detail = AutopilotDetail()
    /// The reason a page could not be read, in the daemon's words.
    @Published var note = ""
    @Published var readAt: Date?
    @Published var loading = false
    /// The list has been read at least once, so "no goals" is an answer.
    @Published var listed = false

    /// The goal to show after a list read: the one chosen if it is still
    /// listed, else the running goal, else the newest.
    static func choose(current: String, in goals: [AutopilotGoalRow]) -> String {
        if goals.contains(where: { $0.id == current }) { return current }
        return goals.first(where: { $0.state == "running" })?.id
            ?? goals.first(where: { $0.state == "waiting" })?.id
            ?? goals.first?.id ?? ""
    }

    func apply(list: AutopilotList) {
        goals = list.goals
        listed = true
        let next = Self.choose(current: selected, in: list.goals)
        if next != selected {
            selected = next
            detail = AutopilotDetail()
        }
    }

    func apply(page: AutopilotPage, for goal: String) {
        guard goal == selected else { return }
        if page.available {
            detail = page.detail
            note = ""
        } else {
            detail = AutopilotDetail()
            note = page.reason.isEmpty ? "Dark Army could not read that goal." : page.reason
        }
    }

    var selectedRow: AutopilotGoalRow? { goals.first { $0.id == selected } }
}
