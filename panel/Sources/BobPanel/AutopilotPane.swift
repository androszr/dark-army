import SwiftUI

/// What the Autopilot page's and a goal card's buttons do, built from the
/// state and the client at the press. The page draws these verbs and
/// `PanelView.mainPress` performs the same ones.
@MainActor
struct AutopilotActions {
    let page: AutopilotPageState
    let client: DaemonClient
    /// Every entry of Needs you.
    var needs: [InboxItem] = []
    var openCard: (String) -> Void = { _ in }

    private var cards: [BoardCard] { client.snapshot.board.cards }

    /// The goals an entry of Needs you is about: the coral group.
    func needing(_ goals: [AutopilotGoalRow]) -> Set<String> {
        guard !needs.isEmpty else { return [] }
        let cards = cards
        return Set(goals.map(\.id).filter { id in
            !AutopilotRules.entries(for: AutopilotRules.subjects(goal: id, board: cards),
                                    in: needs).isEmpty
        })
    }

    /// The list as drawn: what ↑ and ↓ walk.
    var groups: [(group: AutopilotRules.Group, goals: [AutopilotGoalRow])] {
        let goals = page.foundGoals
        return AutopilotRules.groups(goals, needing: needing(goals))
    }

    func walk(step: Int) {
        page.walk(step: step, order: groups.flatMap { $0.goals.map(\.id) })
    }

    /// The chosen goal's entries of Needs you.
    var entries: [InboxItem] {
        guard !page.selected.isEmpty else { return [] }
        return AutopilotRules.entries(
            for: AutopilotRules.subjects(goal: page.selected,
                                         steps: page.detail.cards.map(\.cardId), board: cards),
            in: needs)
    }

    /// Of the answers still said about questions that left, this goal's.
    func left(_ asks: [Ask]) -> [Ask] {
        let sessions = AutopilotRules.subjects(goal: page.selected,
                                               steps: page.detail.cards.map(\.cardId),
                                               board: cards).sessions
        return asks.filter { !$0.session.isEmpty && sessions.contains($0.session) }
    }

    /// The daemon's needs those entries do not say already.
    var rest: [AutopilotNeed] {
        AutopilotRules.rest(page.detail.needsYou, entries: entries, board: cards)
    }

    // MARK: the verbs

    func fixVerb(marked: Bool) -> LookVerb {
        let goal = page.selected
        let project = page.detail.header.project.isEmpty
            ? page.selectedRow?.project ?? "" : page.detail.header.project
        let working = page.busy(AutopilotPageState.fixID(goal))
        let (page, client) = (page, client)
        return LookVerb(id: "fix", title: working ? "Opening" : "Fix with an agent",
                        symbol: "wand.and.stars", role: marked ? .main : .plain,
                        spoken: "Fix with an agent. Opens an agent in the goal's project.",
                        key: marked ? "⌘↩" : nil) {
            page.askFix(goal: goal, project: project) {
                let result = await client.autopilotFix(goal: goal)
                if result.ok { Task { @MainActor in await client.refresh() } }
                return result
            }
        }
    }

    func renewVerb(marked: Bool) -> LookVerb {
        let goal = page.selected
        let working = page.busy(AutopilotPageState.renewID(goal))
        let (page, client) = (page, client)
        return LookVerb(id: "renew", title: working ? "Keeping going" : "Keep going for a week",
                        symbol: "arrow.triangle.2.circlepath", role: marked ? .main : .outlined,
                        spoken: "Keep going for a week. Renews this loop to a week from today.",
                        key: marked ? "⌘↩" : nil) {
            page.renew(goal: goal) {
                let result = await client.renewLoop(goal: goal)
                Task { @MainActor in await client.refresh() }
                return result
            }
        }
    }

    /// The daemon's word for where a goal stands.
    private func state(_ goal: String) -> String {
        page.goals.first { $0.id == goal }?.state
            ?? (goal == page.selected ? page.detail.header.state : "")
    }

    /// *Start* on a goal that was never started: a button of its own, as no
    /// need offers it.
    func startVerb(_ goal: String) -> LookVerb? {
        state(goal) == "idle" ? moveVerb(.start, goal: goal) : nil
    }

    /// Whether Start goes: *Go on* on a paused goal, *Start* where the board
    /// offers it on one never started. A loop whose week ended is renewed.
    private func starts(_ card: BoardCard) -> Bool {
        switch state(card.id) {
        case "paused": return true
        case "idle":
            return DashboardDense.canStart(
                card, dispatchEnabled: client.snapshot.board.dispatchEnabled)
        default: return false
        }
    }

    /// Pause, Go on or Start, nil where the goal's card is not where it starts
    /// from or the press is held already.
    func moveVerb(_ move: AutopilotPageState.Move, goal: String, marked: Bool = false) -> LookVerb? {
        guard let card = cards.first(where: { $0.id == goal }), card.column != "done",
              move.stands(card), move == .pause || starts(card),
              !page.busy(AutopilotPageState.moveID(goal, move)) else { return nil }
        let (page, client) = (page, client)
        return LookVerb(id: move.rawValue, title: move == .pause ? "Pause"
                            : state(goal) == "idle" ? "Start" : "Go on",
                        symbol: CardVerbWords.symbol(move.verb),
                        role: marked ? .main : .outlined, key: marked ? "⌘↩" : nil) {
            page.hold(move, goal: goal, card: {
                client.snapshot.board.cards.first { $0.id == goal }
            }, send: {
                let result = move == .pause
                    ? await client.boardReset(goal, fields: ["column_name": "backlog"])
                    : await client.boardDispatch(goal)
                Task { @MainActor in await client.refresh() }
                return result
            })
        }
    }

    /// One need's first button, and the press its words stand under.
    func verb(_ need: AutopilotNeed, marked: Bool) -> (verb: LookVerb?, press: String?) {
        switch AutopilotRules.press(need.kind) {
        case .fix: return (fixVerb(marked: marked), AutopilotPageState.fixID(page.selected))
        case .renew: return (renewVerb(marked: marked), AutopilotPageState.renewID(page.selected))
        case .goOn:
            return (moveVerb(.start, goal: page.selected, marked: marked),
                    AutopilotPageState.moveID(page.selected, .start))
        case .openCard:
            guard !need.cardId.isEmpty else { return (nil, nil) }
            return (openVerb(need.buttonTitle, need.cardId, marked: marked), nil)
        }
    }

    func openVerb(_ title: String, _ card: String, marked: Bool = false) -> LookVerb {
        LookVerb(id: "open:\(card)", title: title, role: marked ? .main : .plain,
                 key: marked ? "⌘↩" : nil) { openCard(card) }
    }

    /// The first need's button; a question's keys are its own.
    var mainPress: LookVerb? {
        guard !page.lessonsShown, page.ask == nil, page.goalRead.value != nil,
              entries.isEmpty, let first = rest.first else { return nil }
        return verb(first, marked: true).verb
    }
}

/// The Autopilot page: the goals with what needs you on top, and the chosen
/// goal's own page or *Lessons for every pilot* beside them
/// (`docs/panel-window-contract.md`, *The Autopilot page*). Every word about
/// a goal is the daemon's (`autopilot_view.py`).
///
/// Reads the list and the chosen goal when it appears, on Refresh, when the
/// choice changes, after its own presses and every `pollSeconds` while the
/// window is on screen: nothing pushes when a goal moves.
struct AutopilotPane: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var page: AutopilotPageState
    let needs: [InboxItem]
    let scope: Set<String>
    /// False draws what the state holds and reads nothing (a picture).
    var reads = true
    var onOpenCard: (String) -> Void = { _ in }
    var onOpenItem: (InboxItem) -> Void = { _ in }
    var onLeads: () -> Void = {}
    /// A field took the caret, or gave it up.
    var onEditing: (Bool) -> Void = { _ in }
    /// A question's card holds the keyboard.
    var onHold: (Bool) -> Void = { _ in }
    var onSearchChange: () -> Void = {}

    static let pollSeconds: UInt64 = 15

    private var actions: AutopilotActions {
        AutopilotActions(page: page, client: client, needs: needs, openCard: onOpenCard)
    }

    var body: some View {
        PageSplit(id: "autopilot", sources: nil, list: 270) {
            EmptyView()
        } list: {
            AutopilotGoalList(page: page, actions: actions, link: client.link,
                              onLeads: onLeads)
        } reader: {
            reader
        }
        .background(Look.canvas)
        .lookAsk($page.ask)
        .task(id: "\(page.reload)\u{1}\(page.selected)\u{1}\(client.visible)") {
            await keepReading()
        }
        .onChange(of: scope, initial: true) { _, chosen in page.setScope(chosen) }
        .onChange(of: page.search.text) { _, _ in onSearchChange() }
        .onChange(of: client.link) { old, new in
            if old.isSilent, !new.isSilent { page.refresh() }
        }
        .onDisappear {
            page.ask = nil
            onHold(false)
        }
    }

    @ViewBuilder
    private var reader: some View {
        if page.lessonsShown {
            PilotLessonsEditor(state: page.lessons, client: client, link: client.link,
                               reads: reads, onEditing: onEditing)
        } else if page.selected.isEmpty {
            Text("A goal's steps, its trouble and its charter stand here.")
                .lookFont(.body)
                .foregroundStyle(Look.muted)
                .frame(maxWidth: .infinity, minHeight: 220)
        } else {
            ScrollView {
                FetchedPage(thing: "This goal", reading: "Reading the goal",
                            state: page.goalRead, link: client.link,
                            empty: LookEmptyPage(symbol: "scope", title: "Nothing here yet",
                                                 detail: "This goal has no page yet."),
                            retry: { page.retryGoal() }) { detail in
                    AutopilotGoalPage(page: page, client: client, detail: detail,
                                      actions: actions, onOpenItem: onOpenItem,
                                      onEditing: onEditing, onHold: onHold)
                }
                .padding(Look.Size.edge)
                .frame(maxWidth: .infinity, alignment: .topLeading)
            }
            .id(page.selected)
        }
    }

    private func keepReading() async {
        guard reads, client.visible else { return }
        defer { page.loading = false }
        while !Task.isCancelled {
            page.loading = true
            let list = await client.autopilotList()
            guard !Task.isCancelled else { return }
            page.apply(list: list)
            let goal = page.selected
            if !goal.isEmpty {
                let fetched = await client.autopilotPage(goal: goal)
                guard !Task.isCancelled else { return }
                page.apply(page: fetched, for: goal)
            }
            try? await Task.sleep(nanoseconds: Self.pollSeconds * 1_000_000_000)
        }
    }
}

// MARK: - the list

struct AutopilotGoalList: View {
    @ObservedObject var page: AutopilotPageState
    let actions: AutopilotActions
    let link: WindowLink
    let onLeads: () -> Void

    var body: some View {
        VStack(spacing: 0) {
            ScrollViewReader { proxy in
                ScrollView {
                    FetchedPage(thing: "The goals", reading: "Reading the goals",
                                state: page.goalsRead, link: link, empty: empty,
                                retry: { page.retryList() }) { _ in goals }
                        .padding(Look.Size.gap)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .onChange(of: page.selected) { _, id in
                    if !id.isEmpty { proxy.scrollTo(id) }
                }
            }
            Rectangle().fill(Look.line).frame(height: 1)
            lessonsRow
        }
    }

    private var empty: LookEmptyPage {
        LookEmptyPage(symbol: "scope", title: "No goals yet",
                      detail: "Write one with an assistant, then press Start on its card.",
                      verb: LookVerb(id: "leads", title: "Open Lead Agents", role: .outlined,
                                     action: onLeads))
    }

    @ViewBuilder
    private var goals: some View {
        let groups = actions.groups
        if page.visibleGoals.isEmpty {
            LookEmptyPage(symbol: "scope", title: "No goals here",
                          detail: "The projects chosen in the sidebar have no goal. "
                            + "Choose All projects to see every goal.")
        } else if groups.isEmpty {
            LookEmptyPage(symbol: "magnifyingglass",
                          title: "Nothing called “\(page.search.text)”",
                          detail: "Goals are found by their title and their project.",
                          verb: LookVerb(id: "clear", title: "Clear search", role: .outlined) {
                              page.search.text = ""
                          })
        } else {
            LazyVStack(alignment: .leading, spacing: 4) {
                ForEach(groups, id: \.group) { group in
                    head(group.group)
                    ForEach(group.goals) { goal in
                        AutopilotGoalButton(goal: goal, needsYou: group.group == .needsYou,
                                            chosen: !page.lessonsShown && goal.id == page.selected) {
                            page.choose(goal: goal.id)
                        }
                        .contextMenu { AutopilotGoalMenu(page: page, actions: actions, goal: goal.id) }
                        .id(goal.id)
                    }
                }
            }
        }
    }

    private func head(_ group: AutopilotRules.Group) -> some View {
        HStack(spacing: 6) {
            if group == .needsYou {
                Image(systemName: "hand.raised.fill").accessibilityHidden(true)
            }
            Text(group.title)
        }
        .lookFont(.detail, .semibold)
        .foregroundStyle(group == .needsYou ? Look.needsYou : Look.muted)
        .padding(.horizontal, 8)
        .padding(.top, 6)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }

    private var lessonsRow: some View {
        Button { page.lessonsShown = true } label: {
            HStack(spacing: 8) {
                Image(systemName: "book.closed.fill")
                    .foregroundStyle(Look.accent)
                    .frame(width: 18)
                    .accessibilityHidden(true)
                Text("Lessons for every pilot")
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 4)
                AutopilotLessonsVersion(state: page.lessons)
            }
            .lookFont(.body)
            .padding(.horizontal, 8)
            .frame(minHeight: Look.Size.control)
        }
        .buttonStyle(LookBareStyle(shape: LibraryRowShape.shape))
        .background(LibraryRowShape.shape.fill(page.lessonsShown ? Look.selected : Look.canvas))
        .accessibilityAddTraits(page.lessonsShown ? .isSelected : [])
        .padding(Look.Size.gap)
    }
}

/// The lessons' version, once they were read.
private struct AutopilotLessonsVersion: View {
    @ObservedObject var state: PilotLessonsState

    var body: some View {
        if let report = state.report, report.version > 0 {
            Text("v\(report.version)")
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .accessibilityLabel("Version \(report.version)")
        }
    }
}

/// What a goal's right-click and its ⋯ offer.
struct AutopilotGoalMenu: View {
    @ObservedObject var page: AutopilotPageState
    let actions: AutopilotActions
    let goal: String

    var body: some View {
        LibraryMenuItem("Open Goal Card") { actions.openCard(goal) }
        // The press chooses the goal, so its answer is on screen.
        if let pause = actions.moveVerb(.pause, goal: goal) {
            LibraryMenuItem("Pause") {
                page.choose(goal: goal)
                pause.action()
            }
        }
        if let goOn = actions.moveVerb(.start, goal: goal) {
            LibraryMenuItem(goOn.title == "Start" ? "Start" : "Go On") {
                page.choose(goal: goal)
                goOn.action()
            }
        }
        if goal == page.selected, page.detail.loop.renewOffered {
            LibraryMenuItem("Keep Going for a Week") { actions.renewVerb(marked: false).action() }
        }
    }
}

/// One goal in the list: its title, how far it is, its project and a thin bar.
struct AutopilotGoalButton: View {
    let goal: AutopilotGoalRow
    let needsYou: Bool
    let chosen: Bool
    let press: () -> Void

    private var symbol: String {
        if needsYou { return "hand.raised.fill" }
        if goal.state == "finished" { return "checkmark.circle" }
        if goal.state == "paused" { return "pause.circle" }
        return goal.loop ? "arrow.triangle.2.circlepath" : "scope"
    }

    var body: some View {
        Button(action: press) {
            HStack(alignment: .top, spacing: 8) {
                Image(systemName: symbol)
                    .foregroundStyle(needsYou ? Look.needsYou
                        : goal.state == "finished" ? Look.muted : Look.accent)
                    .frame(width: 18)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(goal.displayTitle)
                        .lookFont(.body, .semibold)
                        .foregroundStyle(Look.text)
                        .lineLimit(2)
                        .multilineTextAlignment(.leading)
                    Text(AutopilotRules.second(goal))
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                    if !goal.project.isEmpty {
                        Text(goal.project)
                            .lookFont(.fine)
                            .foregroundStyle(Look.subtle)
                            .lineLimit(1)
                    }
                    if goal.total > 0 {
                        LookProgressBar(
                            value: AutopilotProgress.fraction(done: goal.done, total: goal.total),
                            spoken: AutopilotRules.steps(done: goal.done, total: goal.total))
                            .padding(.top, 3)
                    }
                }
                Spacer(minLength: 0)
            }
            .padding(8)
        }
        .buttonStyle(LookBareStyle(shape: LibraryRowShape.shape))
        .background(LibraryRowShape.shape.fill(chosen ? Look.selected : Look.card))
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(chosen ? .isSelected : [])
    }
}
