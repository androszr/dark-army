import Combine
import Foundation

/// The Autopilot page's own view state: the goal list, the chosen goal and
/// its page, each its own `Fetched`, and the presses of a goal. Held by
/// `PanelView` in a plain `@State`, which does not observe it, and observed
/// by the page and the toolbar's line alone. A goal's card holds one of its
/// own (`GoalMissionBand`).
@MainActor
final class AutopilotPageState: ObservableObject {
    static let finished = "This goal is finished. Nothing was sent."
    static let changed = "This goal has changed since. Nothing was sent."
    static let starting = "An agent is starting in the project."
    static let paused = "What is being built is finished; nothing new starts."

    @Published var goals: [AutopilotGoalRow] = []
    /// The chosen goal's id; empty until the list arrives.
    @Published var selected = ""
    @Published var goalsRead = Fetched<AutopilotList>()
    @Published var goalRead = Fetched<AutopilotDetail>()
    @Published var readAt: Date?
    @Published var loading = false
    /// The projects chosen in the sidebar; empty is all of them.
    @Published private(set) var scope: Set<String> = []
    /// *Lessons for every pilot* stands where the goal does.
    @Published var lessonsShown: Bool {
        didSet { if lessonsShown != oldValue { countScreen() } }
    }
    let lessons: PilotLessonsState
    let search = PageSearch(prompt: "Search goals")
    /// The steps whose review, risk and recap are unfolded, by row id.
    @Published var openSteps: Set<String> = []
    /// What stands under a button after its press, by press id: the daemon's
    /// refusal, or what happened.
    @Published var refusals: [String: String] = [:]
    @Published var said: [String: String] = [:]
    /// Presses on the wire, by press id.
    @Published var sending: Set<String> = []
    @Published var ask: LookAsk?
    /// Steps on Refresh and after the page's own presses.
    @Published var reload = 0
    let presses: LookPresses
    /// False for a goal's card: it is no screen of the main window.
    private let isPage: Bool
    private var watching: [AnyCancellable] = []

    init(presses: LookPresses? = nil, isPage: Bool = true) {
        self.presses = presses ?? LookPresses.shared
        self.isPage = isPage
        lessons = PilotLessonsState(presses: self.presses)
        lessonsShown = false
        search.$text.removeDuplicates().dropFirst().sink { [weak self] _ in
            self?.objectWillChange.send()
        }.store(in: &watching)
    }

    private func countScreen() {
        if isPage { PanelUsage.shared.autopilotLessons(lessonsShown) }
    }

    var detail: AutopilotDetail { goalRead.value ?? AutopilotDetail() }

    // MARK: the list

    /// The goals a choice in the sidebar leaves: every goal under All, else
    /// those whose project is chosen.
    static func inScope(_ goals: [AutopilotGoalRow],
                        selected: Set<String>) -> [AutopilotGoalRow] {
        selected.isEmpty ? goals : goals.filter { selected.contains($0.project) }
    }

    /// The goals of the projects on show.
    var visibleGoals: [AutopilotGoalRow] { Self.inScope(goals, selected: scope) }

    /// And of those, what the search leaves.
    var foundGoals: [AutopilotGoalRow] {
        visibleGoals.filter { AutopilotRules.matches($0, query: search.text) }
    }

    /// The goal to show after a list read: the one chosen if it is still
    /// listed, else the running goal, else the newest.
    static func choose(current: String, in goals: [AutopilotGoalRow]) -> String {
        if goals.contains(where: { $0.id == current }) { return current }
        return goals.first(where: { $0.state == "running" })?.id
            ?? goals.first(where: { $0.state == "waiting" })?.id
            ?? goals.first?.id ?? ""
    }

    func apply(list: AutopilotList?) {
        loading = false
        guard let list else {
            goalsRead.take(nil, isEmpty: { $0.goals.isEmpty })
            return
        }
        goalsRead.take(list, isEmpty: { $0.goals.isEmpty })
        readAt = Date()
        goals = list.goals
        reselect()
    }

    /// A new choice in the sidebar: keep the chosen goal if it is still in
    /// scope, else move to the scope's running, waiting or newest goal.
    func setScope(_ chosen: Set<String>) {
        guard chosen != scope else { return }
        scope = chosen
        reselect()
    }

    private func reselect() {
        // A goal asked for from its card stands until the list has answered.
        guard !goals.isEmpty || goalsRead.state == .empty else { return }
        select(Self.choose(current: selected, in: visibleGoals))
    }

    private func select(_ goal: String) {
        guard goal != selected else { return }
        selected = goal
        goalRead.reset()
        openSteps = []
        ask = nil
    }

    /// A person's own choice, which also leaves the lessons.
    func choose(goal: String) {
        lessonsShown = false
        select(goal)
    }

    /// ↑ and ↓ in the order drawn, the lessons last.
    func walk(step: Int, order: [String]) {
        let at = lessonsShown ? order.count : order.firstIndex(of: selected)
        guard let next = ScoutReportListNav.next(index: at, count: order.count + 1, step: step)
        else { return }
        if next == order.count { lessonsShown = true } else { choose(goal: order[next]) }
    }

    var selectedRow: AutopilotGoalRow? { visibleGoals.first { $0.id == selected } }

    // MARK: the goal

    /// A reply for a goal the person has left is dropped. An earlier copy
    /// stays when a later read fails.
    func apply(page: AutopilotPage?, for goal: String) {
        guard goal == selected else { return }
        if let page, page.available {
            goalRead.take(page.detail, isEmpty: { _ in false })
        } else {
            goalRead.take(nil, reason: page?.reason ?? "", isEmpty: { _ in false })
        }
    }

    func refresh() { reload += 1 }

    func retryList() {
        goalsRead.retrying()
        refresh()
    }

    func retryGoal() {
        goalRead.retrying()
        refresh()
    }

    var freshness: (readAt: Date?, loading: Bool, failed: Bool) {
        var failed = false
        if case .failed = goalsRead.state { failed = true }
        if case .shown(_, let old) = goalsRead.state, old != nil { failed = true }
        return (readAt, loading, failed)
    }

    // MARK: the presses

    enum Move: String {
        case pause, start

        var verb: CardVerb { self == .pause ? .pause : .start }
        var counts: UndoAction { self == .pause ? .pause : .start }
        /// The column a goal must still stand in when the wait ends.
        func stands(_ card: BoardCard) -> Bool {
            (card.column == "in_progress") == (self == .pause)
        }
    }

    static func fixID(_ goal: String) -> String { "goal:\(goal):fix" }
    static func renewID(_ goal: String) -> String { "goal:\(goal):renew" }
    static func moveID(_ goal: String, _ move: Move) -> String {
        BoardCardActions.pressID(goal, move.rawValue)
    }

    func busy(_ id: String) -> Bool { presses.current?.id == id || sending.contains(id) }

    /// Asked once: it opens an agent.
    func askFix(goal: String, project: String,
                send: @escaping @MainActor () async -> ActionResult) {
        guard !goal.isEmpty, !busy(Self.fixID(goal)) else { return }
        ask = LookAsk(
            id: Self.fixID(goal),
            title: project.isEmpty ? "Open an agent for this goal?" : "Open an agent in \(project)?",
            detail: "It works out what went wrong with this goal and repairs it.",
            act: "Open an agent", keep: "Not now") { [weak self] in
                self?.fix(goal: goal, send: send)
            }
    }

    private func fix(goal: String, send: @escaping @MainActor () async -> ActionResult) {
        deliver(Self.fixID(goal), said: Self.starting) {
            let result = await send()
            PanelAnalytics.track("autopilot_fix_pressed", ["ok": result.ok])
            return result
        }
    }

    /// **Keep going for a week**: the person's own press, the one thing that
    /// extends a loop.
    func renew(goal: String, send: @escaping @MainActor () async -> ActionResult) {
        guard !goal.isEmpty else { return }
        deliver(Self.renewID(goal), said: nil, send: send)
    }

    /// Pause is a move back to Backlog and Go on is Start, both held with
    /// Undo. The goal's card is looked up again when the wait ends.
    func hold(_ move: Move, goal: String, card: @escaping @MainActor () -> BoardCard?,
              send: @escaping @MainActor () async -> ActionResult) {
        let id = Self.moveID(goal, move)
        guard !goal.isEmpty, !sending.contains(id) else { return }
        clear(goal)
        presses.press(id: id, words: CardVerbWords.held(move.verb),
                      counts: move.counts) { [weak self] in
            guard let self else { return }
            guard let now = card(), now.column != "done" else {
                self.refusals[id] = Self.finished
                return
            }
            guard move.stands(now) else {
                self.refusals[id] = Self.changed
                return
            }
            self.deliver(id, said: move == .pause ? Self.paused : "", send: send)
        }
    }

    /// `said` nil says the daemon's own words.
    private func deliver(_ id: String, said words: String?,
                         send: @escaping @MainActor () async -> ActionResult) {
        guard !sending.contains(id) else { return }
        refusals[id] = nil
        said[id] = nil
        sending.insert(id)
        LastSends.run {
            let result = await send()
            self.sending.remove(id)
            if result.ok {
                self.said[id] = words ?? result.detail
                self.refresh()
            } else {
                self.refusals[id] = FetchedRule.reason(result.detail)
            }
        }
    }

    /// The words under a goal's buttons stay until its next press.
    private func clear(_ goal: String) {
        for id in [Self.fixID(goal), Self.renewID(goal),
                   Self.moveID(goal, .pause), Self.moveID(goal, .start)] {
            refusals[id] = nil
            said[id] = nil
        }
    }
}
