import Combine
import SwiftUI

// What stands above the board's columns: the chosen project and what steers
// it, the running goal, and what became of merging several cards
// (`docs/panel-window-contract.md`, *Above, beside and at the end of the
// columns*).

/// The ground every line above the columns stands on.
struct BoardLineCard<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        content
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(shape.fill(Look.raised))
            .lookContrastEdge(shape)
            .accessibilityElement(children: .contain)
    }
}

/// The three dots of a line.
private struct BoardLineMenu<Items: View>: View {
    let words: String
    @ViewBuilder let items: Items

    var body: some View {
        Menu { items } label: {
            Image(systemName: "ellipsis")
                .lookFont(.body, .semibold)
                .frame(width: 24, height: 24)
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .clickable()
        .accessibilityLabel(words)
    }
}

/// A line's own × .
struct BoardLineClose: View {
    let words: String
    let press: () -> Void

    var body: some View {
        Button(action: press) {
            Image(systemName: "xmark")
                .lookFont(.fine, .bold)
                .foregroundStyle(Look.muted)
                .frame(width: 24, height: 24)
        }
        .buttonStyle(LookBareStyle(shape: Circle()))
        .accessibilityLabel(words)
    }
}

// MARK: - The project

/// The one project chosen, as the board and the menu bar say it. A control
/// whose value is nil is absent.
struct BoardProjectFacts: Equatable {
    var project = ""
    var root = ""
    /// The Queue's own row for it; nil on a Mac that sends none.
    var figures: QueueLine?
    var limit = 1
    var choices: [Int] = []
    /// It runs on a number of its own.
    var ownNumber = false
    /// "on", "off", or "" where the project has no separate folders.
    var isolation = ""
    /// The cards *Start the planned cards* names.
    var planned = 0
    /// What the last *Start* came to, in the daemon's words.
    var report = ""

    /// "1 working \u{00B7} 3 of 20 queued", then "\u{00B7} 5 waiting" where any do.
    var words: String {
        guard let figures else { return "" }
        return "\(figures.taken) working \u{00B7} " + BoardQueueRow.queuedWords(figures)
            + BoardQueueLine.waitingWords(figures.waiting)
    }

    @MainActor
    static func read(_ project: String, board: Board, report: (String) -> String,
                     planned: (BoardCard) -> Bool) -> BoardProjectFacts {
        let cards = board.cards.filter { $0.project == project }
        var out = BoardProjectFacts()
        out.project = project
        out.figures = board.queueLines.first { $0.project == project }
        out.root = BoardProjectControls.projectRoot(cards: cards)
        if out.root.isEmpty { out.root = out.figures?.root ?? "" }
        if out.root.isEmpty {
            out.root = board.projects.first { $0.name == project }?.root ?? ""
        }
        out.limit = BoardProjectControls.resolvedLimit(cards: cards,
                                                       fallback: board.parallelLimit)
        out.choices = board.parallelChoices
        out.ownNumber = out.figures.map { board.parallelOverrides[$0.root] != nil } ?? false
        out.isolation = BoardProjectControls.isolationState(cards: cards)
        out.planned = board.backlog(in: project).filter(planned).count
        out.report = report(out.root)
        return out
    }
}

/// How the project's work stands and what steers it. Where the row has no
/// room, separate folders and Start stand under the three dots.
struct BoardProjectLine: View {
    let client: DaemonClient
    let facts: BoardProjectFacts
    var setLimit: ((String, Int) -> Void)?
    var setIsolation: ((String, Bool) -> Void)?
    var start: ((String) -> Void)?
    let closeReport: () -> Void

    @State private var ask: LookAsk?
    @State private var outcomes = false

    private var root: String { facts.root }
    private var offersFolders: Bool {
        setIsolation != nil && !root.isEmpty && !facts.isolation.isEmpty
    }
    private var offersStart: Bool { start != nil && !root.isEmpty && facts.planned > 0 }

    var body: some View {
        BoardLineCard {
            VStack(alignment: .leading, spacing: 6) {
                ViewThatFits(in: .horizontal) {
                    row(roomy: true)
                    row(roomy: false)
                    VStack(alignment: .leading, spacing: 6) {
                        name(least: 0)
                        HStack(spacing: 10) {
                            counter
                            Spacer(minLength: 0)
                            menu(roomy: false)
                        }
                    }
                }
                if !facts.report.isEmpty {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(facts.report)
                            .lookFont(.detail)
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        BoardLineClose(words: "Put the report away", press: closeReport)
                    }
                }
            }
        }
        .accessibilityLabel("\(facts.project), \(facts.words)")
        .modifier(BoardFrameReport(key: "line:project"))
    }

    private func row(roomy: Bool) -> some View {
        HStack(spacing: 14) {
            name(least: 150)
            Spacer(minLength: 0)
            counter
            if roomy, offersFolders { folders }
            if roomy, offersStart { startButton }
            menu(roomy: roomy)
        }
    }

    private func name(least: CGFloat) -> some View {
        HStack(spacing: 10) {
            Text(ProjectRailRules.monogram(facts.project))
                .lookFont(.detail, .bold)
                .foregroundStyle(Look.text)
                .frame(width: 30, height: 30)
                .background(RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
                    .fill(Look.track))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 1) {
                Text(facts.project)
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.text)
                    .lineLimit(1)
                    .truncationMode(.middle)
                if !facts.words.isEmpty {
                    Text(facts.words)
                        .lookFont(.detail)
                        .monospacedDigit()
                        .foregroundStyle(Look.muted)
                        .lineLimit(1)
                }
            }
            .frame(minWidth: least, idealWidth: least, maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder
    private var counter: some View {
        if let setLimit, let figures = facts.figures, !figures.root.isEmpty {
            BoardAgentsAtOnce(project: facts.project, limit: facts.limit,
                              choices: facts.choices, fill: false,
                              set: { setLimit(figures.root, $0) })
                .id(figures.root)
        }
    }

    private var foldersOn: Binding<Bool> {
        Binding(get: { facts.isolation == "on" }, set: { setIsolation?(root, $0) })
    }

    private var folders: some View {
        Toggle("Separate folders", isOn: foldersOn)
            .accessibilityLabel("Separate folders")
            .toggleStyle(.switch)
            .controlSize(.small)
            .tint(Look.accent)
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .fixedSize()
            .clickable()
            .help(BoardProjectControls.foldersHint(on: facts.isolation == "on"))
            .accessibilityHint(BoardProjectControls.foldersHint(on: facts.isolation == "on"))
    }

    private var startTitle: String {
        facts.planned == 1 ? "Start the 1 planned card\u{2026}"
            : "Start the \(facts.planned) planned cards\u{2026}"
    }

    private var startButton: some View {
        LookVerbButton(verb: LookVerb(id: "board.start_project", title: startTitle,
                                      symbol: "play.fill", role: .plain, action: askStart))
            .fixedSize()
            .lookAsk($ask)
    }

    private func askStart() {
        let root = root
        let start = start
        ask = LookAsk(
            id: "start_project:\(root)",
            title: facts.planned == 1 ? "Start the planned card of \(facts.project)?"
                : "Start the \(facts.planned) planned cards of \(facts.project)?",
            detail: "They start one after another, \(facts.limit) at once; the rest wait in the Queue. "
                + "A card without a plan is left where it is.",
            act: "Start", keep: "Keep them") { start?(root) }
    }

    @ViewBuilder
    private func menu(roomy: Bool) -> some View {
        let shared = facts.ownNumber && setLimit != nil
        if shared || !root.isEmpty {
            BoardLineMenu(words: "\(facts.project) actions") {
                if !roomy, offersFolders {
                    Toggle("Separate folders", isOn: foldersOn)
                        .clickable()
                }
                if !roomy, offersStart {
                    Button(startTitle, action: askStart)
                        .clickable()
                }
                if shared, let setLimit, let figures = facts.figures {
                    Button("Use the shared number of agents") { setLimit(figures.root, 0) }
                        .clickable()
                }
                if !root.isEmpty {
                    Button("Outcomes\u{2026}") { outcomes = true }
                        .clickable()
                }
            }
            .popover(isPresented: $outcomes, arrowEdge: .bottom) {
                MacOutcomeProjects(client: client, project: facts.project, root: root)
            }
            .modifier(BoardLineAsk(ask: roomy ? .constant(nil) : $ask))
        }
    }
}

/// The question at the three dots, where the button it belongs to is a row
/// of their list.
private struct BoardLineAsk: ViewModifier {
    @Binding var ask: LookAsk?
    func body(content: Content) -> some View { content.lookAsk($ask) }
}

// MARK: - The goal

enum BoardGoalRule {
    /// The goals running among the shown projects, in the board's order.
    static func running(_ cards: [BoardCard], shows: (String) -> Bool) -> [BoardCard] {
        cards.filter { isRunning($0) && shows($0.project) }
    }

    static func isRunning(_ card: BoardCard) -> Bool {
        card.kind == "goal" && card.goalOn && card.column != "done"
    }

    /// The goal drawn in full, then the others.
    static func ordered(_ goals: [BoardCard], first: String) -> [BoardCard] {
        goals.filter { $0.id == first } + goals.filter { $0.id != first }
    }

    /// A goal that has just ended lets go of the board it narrowed.
    static func ends(_ goal: String, before: [BoardCard], now: [BoardCard]) -> Bool {
        !goal.isEmpty && before.contains { $0.id == goal && isRunning($0) }
            && !now.contains { $0.id == goal && isRunning($0) }
    }

    /// "step 3 of 7": the one under way, never past the last.
    static func stepWords(done: Int, total: Int) -> String {
        guard total > 0 else { return "no steps yet" }
        return "step \(min(done + 1, total)) of \(total)"
    }

    static func doneWords(_ done: Int, _ total: Int) -> String {
        "\(done) of \(total) steps done"
    }

    static func moreWords(_ count: Int) -> String {
        count == 1 ? "1 more goal:" : "\(count) more goals:"
    }
}

/// One running goal: its step, how far it is, the days and the budget left,
/// and whether the board shows only its cards. Its figures are the Autopilot
/// page's own answer, read again while the line is on screen.
struct BoardGoalLine: View {
    let client: DaemonClient
    let goal: BoardCard
    let others: [BoardCard]
    let filtered: Bool
    let only: (Bool) -> Void
    let show: (String) -> Void
    let openPage: ((String) -> Void)?

    @State private var page: AutopilotPage?
    @State private var pageGoal = ""
    @State private var failed = false
    @State private var panelShown = true
    /// The board is covered by another page.
    @Environment(\.keyboardClaimsSuppressed) private var covered

    private var header: AutopilotHeader? {
        guard pageGoal == goal.id, let page, page.available else { return nil }
        return page.detail.header
    }

    /// Why there are no figures; "" while they are there.
    private var trouble: String {
        if header != nil { return "" }
        if pageGoal == goal.id, let page, !page.available {
            return page.reason.isEmpty ? "Dark Army could not read this goal." : page.reason
        }
        return failed ? "Dark Army could not read this goal." : ""
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            BoardLineCard {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 14) {
                        name.frame(minWidth: 180, idealWidth: 180, maxWidth: .infinity,
                                   alignment: .leading)
                        figures(barWidth: 160)
                        controls
                    }
                    VStack(alignment: .leading, spacing: 6) {
                        HStack(spacing: 10) {
                            name.frame(minWidth: 0, idealWidth: 0, maxWidth: .infinity,
                                       alignment: .leading)
                            controls
                        }
                        figures(barWidth: nil)
                    }
                }
            }
            .accessibilityLabel("Goal, \(goal.title)")
            if !others.isEmpty { more }
        }
        .modifier(BoardFrameReport(key: "line:goal"))
        .task(id: "\(goal.id):\(covered):\(panelShown)") {
            guard !covered, panelShown else { return }
            await keepReading(goal.id)
        }
        .onReceive(client.$visible.removeDuplicates()) { panelShown = $0 }
    }

    private func keepReading(_ id: String) async {
        while !Task.isCancelled {
            let fetched = await client.autopilotPage(goal: id)
            guard !Task.isCancelled else { return }
            if let fetched {
                page = fetched
                pageGoal = id
                failed = false
            } else {
                failed = true
            }
            try? await Task.sleep(nanoseconds: GoalMap.pollSeconds * 1_000_000_000)
        }
    }

    private var name: some View {
        HStack(spacing: 10) {
            Image(systemName: "scope")
                .lookFont(.body, .semibold)
                .foregroundStyle(Look.accentInk)
                .frame(width: 30, height: 30)
                .background(RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
                    .fill(Look.accent))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 1) {
                Text(goal.title)
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.text)
                    .lineLimit(1)
                    .truncationMode(.tail)
                Text(header.map {
                    "Autopilot \u{00B7} " + BoardGoalRule.stepWords(done: $0.done, total: $0.total)
                } ?? "Autopilot")
                    .lookFont(.detail)
                    .monospacedDigit()
                    .foregroundStyle(Look.muted)
                    .lineLimit(1)
            }
        }
    }

    @ViewBuilder
    private func figures(barWidth: CGFloat?) -> some View {
        if let header {
            HStack(spacing: 14) {
                if header.total > 0 {
                    let share = Double(header.done) / Double(header.total)
                    VStack(alignment: .leading, spacing: 4) {
                        Text("\(header.done) of \(header.total) steps done")
                            .lookFont(.detail)
                            .monospacedDigit()
                            .foregroundStyle(Look.muted)
                            .lineLimit(1)
                        LookProgressBar(value: share,
                                        spoken: BoardGoalRule.doneWords(header.done, header.total))
                    }
                    .frame(width: barWidth)
                }
                let time = header.daysWords.isEmpty ? header.deadlineWords : header.daysWords
                ForEach([time, header.budgetWords].filter { !$0.isEmpty }, id: \.self) { words in
                    Text(words)
                        .lookFont(.detail, .semibold)
                        .monospacedDigit()
                        .foregroundStyle(Look.text)
                        .lineLimit(2)
                        .fixedSize(horizontal: barWidth != nil, vertical: true)
                }
            }
        } else {
            Text(trouble.isEmpty ? "Reading the goal" : trouble)
                .lookFont(.detail)
                .foregroundStyle(trouble.isEmpty ? Look.muted : Look.warning)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private var controls: some View {
        HStack(spacing: 8) {
            LookSegments(items: [("all", "All cards"), ("goal", "This goal")],
                         choice: Binding(get: { filtered ? "goal" : "all" },
                                         set: { only($0 == "goal") }))
                .fixedSize()
            if let openPage {
                BoardLineMenu(words: "Goal actions") {
                    Button("Open its page") { openPage(goal.id) }
                        .clickable()
                }
            }
        }
    }

    private var more: some View {
        HStack(spacing: 6) {
            Image(systemName: "scope")
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
                .accessibilityHidden(true)
            Text(BoardGoalRule.moreWords(others.count))
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize()
            Text(others.map(\.title).joined(separator: ", "))
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.text)
                .lineLimit(1)
                .truncationMode(.tail)
            Button("Show") { show(others[0].id) }
                .buttonStyle(.plain)
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.accent)
                .clickable()
                .accessibilityLabel("Show \(others[0].title)")
            Spacer(minLength: 0)
        }
        .padding(.leading, 6)
    }
}

// MARK: - Merging several

/// The sending itself: how many have gone, and *Stop*.
struct BoardMergeSending: View {
    private static let stopWords = "Stop sending the rest"
    let run: BoardMergeRun
    let stop: () -> Void

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        HStack(spacing: 8) {
            Image(systemName: "arrow.triangle.merge")
                .foregroundStyle(Look.accent)
                .accessibilityHidden(true)
            Text("Review & merge")
                .lookFont(.body, .semibold)
                .foregroundStyle(Look.text)
            Text("\u{00B7} " + run.sendingWords)
                .lookFont(.body)
                .monospacedDigit()
                .foregroundStyle(Look.text)
                .lineLimit(1)
            Spacer(minLength: 4)
            if run.stopped {
                Text("Stopping").lookFont(.detail).foregroundStyle(Look.muted)
            } else {
                LookVerbButton(verb: LookVerb(id: "board.merge_stop", title: "Stop", role: .quiet,
                                              spoken: Self.stopWords, action: stop),
                               size: .small)
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
        .background(shape.fill(Look.accentSoft))
        .accessibilityElement(children: .contain)
    }
}

/// What the run came to, with a button for each card that needs the person.
/// Nothing but its × closes it.
struct BoardMergeResult: View {
    let rows: [BoardMergeRun.Row]
    /// A row's own button, or nil while its press waits for Undo.
    let verb: (String) -> LookVerb?
    let open: (String) -> Void
    let close: () -> Void

    /// How many rows stand before the list scrolls.
    private static let most = 4

    var body: some View {
        let yours = rows.filter { $0.outcome == .needsYou }
        BoardLineCard {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 8) {
                    Image(systemName: yours.isEmpty ? "checkmark.circle.fill"
                                                    : "exclamationmark.triangle.fill")
                        .foregroundStyle(yours.isEmpty ? Look.accent : Look.warning)
                        .accessibilityHidden(true)
                    Text(MergeRunRule.headline(rows.map(\.outcome)))
                        .lookFont(.body, .semibold)
                        .monospacedDigit()
                        .foregroundStyle(Look.text)
                    Spacer(minLength: 4)
                    BoardLineClose(words: "Close the result", press: close)
                }
                if yours.count > Self.most {
                    ScrollView(.vertical) { list(yours) }
                        .frame(height: 170)
                } else if !yours.isEmpty {
                    list(yours)
                }
            }
        }
        .modifier(BoardFrameReport(key: "line:merge"))
    }

    private func list(_ yours: [BoardMergeRun.Row]) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(yours) { row in
                HStack(spacing: 8) {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(row.title.isEmpty ? "untitled" : row.title)
                            .lookFont(.body, .semibold)
                            .foregroundStyle(Look.text)
                            .lineLimit(1)
                        Text(row.words)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    if let verb = verb(row.id) {
                        LookVerbButton(verb: verb, size: .small).fixedSize()
                    }
                    LookVerbButton(verb: LookVerb(id: "open:\(row.id)", title: "Open the card",
                                                  role: .quiet) { open(row.id) },
                                   size: .small)
                        .fixedSize()
                }
                .accessibilityElement(children: .contain)
            }
        }
        .padding(.leading, 24)
    }
}

// MARK: - The end of Done, and an empty column

/// One card that is finished with, as one short line.
struct BoardTailLine: View {
    let card: BoardCard
    let kind: CardStateKind
    let showsProject: Bool
    let marked: Bool
    let glows: Bool
    let refusal: String
    let asking: BoardCardAsk?
    let actions: BoardCardActions
    let open: () -> Void

    @Environment(\.keyboardClaimsSuppressed) private var keyboardSuppressed

    /// "Merged" goes without saying under its own heading.
    static func words(_ kind: CardStateKind) -> String {
        switch kind {
        case .merged: return ""
        case .live: return "Live"
        default: return "Finished"
        }
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.field, style: .continuous)
        let title = card.title.isEmpty ? "untitled" : card.title
        VStack(alignment: .leading, spacing: 2) {
            Button(action: open) {
                HStack(spacing: 6) {
                    Image(systemName: "checkmark.circle.fill")
                        .lookFont(.fine)
                        .foregroundStyle(Look.accent)
                    if showsProject, !card.project.isEmpty {
                        Text(ProjectRailRules.monogram(card.project))
                            .lookFont(.fine, .bold)
                            .foregroundStyle(Look.muted)
                    }
                    Text(title)
                        .lookFont(.body)
                        .foregroundStyle(Look.text)
                        .lineLimit(1)
                        .truncationMode(.tail)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    ForEach([card.scoreWords, Self.words(kind)].filter { !$0.isEmpty },
                            id: \.self) { words in
                        Text(words)
                            .lookFont(.fine)
                            .monospacedDigit()
                            .foregroundStyle(Look.muted)
                            .fixedSize()
                    }
                }
                .padding(.horizontal, 6)
                .frame(minHeight: BoardCardView.lineHeight)
            }
            .buttonStyle(LookBareStyle(shape: shape))
            .help(title)
            .focusable(!keyboardSuppressed, interactions: .activate)
            .accessibilityLabel([title, card.scoreSpoken, card.project,
                                 kind == .merged ? "Merged" : Self.words(kind), refusal]
                .filter { !$0.isEmpty }.joined(separator: ", "))
            .accessibilityActions {
                BoardCardMenuItems(card: card, actions: actions, via: .menu, keys: false)
            }
            if !refusal.isEmpty {
                Text(refusal)
                    .lookFont(.detail)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.leading, 22)
            }
        }
        .overlay {
            if marked || glows { shape.strokeBorder(Look.accent, lineWidth: 2).allowsHitTesting(false) }
        }
        .modifier(CardAskPopover(question: asking, actions: actions))
    }
}

/// A fold of Done's end: its words and a chevron.
struct BoardTailHeading: View {
    let words: String
    let open: Bool
    let press: () -> Void

    var body: some View {
        Button(action: press) {
            HStack(spacing: 6) {
                Image(systemName: open ? "chevron.down" : "chevron.right")
                    .lookFont(.fine, .bold)
                    .accessibilityHidden(true)
                Text(words)
                    .lookFont(.detail, .semibold)
                    .monospacedDigit()
                Spacer(minLength: 0)
            }
            .foregroundStyle(Look.muted)
            .padding(.horizontal, 6)
            .frame(maxWidth: .infinity, minHeight: Look.Size.control, alignment: .leading)
        }
        .buttonStyle(LookBareStyle(shape: RoundedRectangle(
            cornerRadius: Look.Radius.field, style: .continuous)))
        .accessibilityValue(open ? "open" : "folded")
    }
}

/// What an empty column says, with its one thing to do.
struct BoardColumnEmpty: View {
    let words: String
    let verb: LookVerb?

    var body: some View {
        VStack(spacing: 8) {
            Text(words)
                .lookFont(.body)
                .foregroundStyle(Look.muted)
                .multilineTextAlignment(.center)
            if let verb { LookVerbButton(verb: verb, size: .small) }
        }
        .frame(maxWidth: .infinity)
        .padding(.horizontal, 12)
        .padding(.vertical, 28)
    }
}
