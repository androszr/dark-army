import SwiftUI

/// The Menu's Autopilot screen: every goal the Mac's Autopilot ran or runs,
/// newest first, each with its state and a progress bar; a tapped goal
/// pushes its page — progress, what needs you (each with a button that
/// opens the card), the cards in the order they were filed, what went wrong
/// and the charter's outcomes. **Every word is the Mac's**
/// (`autopilot_view.py`, `AutopilotModels.swift`); this file draws them
/// verbatim. Asked when the screen appears and re-read while it shows
/// (`rereadWhileShowing`) — never on the poll or the background refresh —
/// over the sealed door, `scoutReportsIndex`' route.
struct AutopilotView: View {
    @ObservedObject var client: PhoneClient
    @State private var list = AutopilotList()
    @State private var loaded = false
    @State private var failed = false
    @State private var opened: String?
    /// True while a pull-to-refresh is out.
    @State private var pulling = false

    var body: some View {
        List {
            if pulling {
                AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                 spoken: "Checking with the Mac")
                    .id("refresh")
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            if failed {
                Text("The Mac did not answer.")
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.amber)
                    .listRowInsets(EdgeInsets(top: 6, leading: 14, bottom: 6, trailing: 14))
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
                RetryButton { Task { await load() } }
                    .listRowInsets(EdgeInsets(top: 0, leading: 14, bottom: 6, trailing: 14))
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            if loaded, list.goals.isEmpty, !failed {
                CommentLine(text: "no goals yet — file a goal card and press START")
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            } else if !loaded, !failed {
                CommentLine(text: "reading the goals…")
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            ForEach(list.goals) { goal in
                AutopilotGoalListRow(goal: goal) { opened = goal.id }
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .background(Theme.bg)
        .navigationTitle("autopilot")
        .navigationBarTitleDisplayMode(.inline)
        .toolbarBackground(Theme.bar, for: .navigationBar)
        .toolbarBackground(.visible, for: .navigationBar)
        .decryptSurface("AutopilotView")
        .navigationDestination(item: $opened) { id in
            AutopilotGoalView(client: client, goalId: id,
                              row: list.goals.first { $0.id == id })
        }
        .task { await load() }
        .rereadWhileShowing { await load() }
        .refreshable {
            PhoneAnalytics.shared.pulled()
            pulling = true
            await load()
            pulling = false
        }
        .tint(Theme.phosphor)
    }

    private func load() async {
        let fetched = await client.autopilotList()
        guard !Task.isCancelled else { return }
        if let fetched {
            list = fetched
            failed = false
        } else if !loaded {
            failed = true
        }
        loaded = true
    }
}

/// Tone to colour, the phone's: one place a key becomes a colour.
enum AutopilotColors {
    static func color(_ tone: AutopilotTone) -> Color {
        switch tone {
        case .good: return Theme.phosphor
        case .active: return Theme.phosphorBright
        case .waiting: return Theme.amber
        case .bad: return Theme.alarm
        case .neutral: return Theme.faint
        }
    }
}

struct AutopilotChipView: View {
    let words: String
    let tone: AutopilotTone

    var body: some View {
        if !words.isEmpty {
            Text(words.uppercased())
                .font(Theme.mono(10, weight: .semibold))
                .foregroundStyle(AutopilotColors.color(tone))
                .padding(.horizontal, 6)
                .padding(.vertical, 2)
                .overlay(Rectangle().strokeBorder(AutopilotColors.color(tone), lineWidth: 1))
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

struct AutopilotBarView: View {
    let fraction: Double
    var tone: AutopilotTone = .good
    var height: CGFloat = 6

    var body: some View {
        GeometryReader { geometry in
            ZStack(alignment: .leading) {
                Rectangle().fill(Theme.control)
                Rectangle()
                    .fill(AutopilotColors.color(tone == .neutral ? .good : tone))
                    .frame(width: geometry.size.width * CGFloat(min(1, max(0, fraction))))
            }
        }
        .frame(height: height)
        .accessibilityHidden(true)
    }
}

struct AutopilotGoalListRow: View {
    let goal: AutopilotGoalRow
    let onOpen: () -> Void

    var body: some View {
        DecryptButton(action: onOpen) {
            HStack(alignment: .top, spacing: 8) {
                VStack(alignment: .leading, spacing: 6) {
                    Text(goal.displayTitle)
                        .font(Theme.mono(12, weight: .semibold))
                        .foregroundStyle(Theme.phosphorBright)
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(spacing: 8) {
                        AutopilotChipView(words: goal.stateWords,
                                          tone: AutopilotTone.state(goal.state))
                        if !goal.project.isEmpty {
                            Text(goal.project)
                                .font(Theme.mono(11))
                                .foregroundStyle(Theme.faint)
                        }
                    }
                    AutopilotBarView(
                        fraction: AutopilotProgress.fraction(done: goal.done, total: goal.total),
                        tone: AutopilotTone.state(goal.state))
                    Text(AutopilotProgress.words(done: goal.done, total: goal.total))
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                    if !goal.goalLine.isEmpty {
                        Text(goal.goalLine)
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                Spacer(minLength: 4)
                Text("›")
                    .font(Theme.mono(14))
                    .foregroundStyle(Theme.faint)
                    .accessibilityHidden(true)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(goal.displayTitle), \(goal.stateWords), "
                            + AutopilotProgress.words(done: goal.done, total: goal.total))
        .accessibilityHint("Opens the goal")
    }
}

/// One goal's page.
struct AutopilotGoalView: View {
    @ObservedObject var client: PhoneClient
    @EnvironmentObject private var sheets: PhoneSheetRouter
    let goalId: String
    let row: AutopilotGoalRow?
    @State private var page = AutopilotPage()
    @State private var loaded = false
    @State private var failed = false
    @State private var note = ""
    /// True while a pull-to-refresh is out.
    @State private var pulling = false
    /// Fix with an agent: armed then confirmed, like + Terminal.
    @StateObject private var arm = Arm()
    @State private var fixWorking = false
    @State private var fixWords = ""
    @State private var fixTask: Task<Void, Never>?

    private var detail: AutopilotDetail { page.detail }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                if pulling {
                    AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                     spoken: "Checking with the Mac")
                        .id("refresh")
                }
                header
                if failed {
                    Text("The Mac did not answer.")
                        .font(Theme.mono(12))
                        .foregroundStyle(Theme.amber)
                    RetryButton { Task { await load() } }
                }
                if loaded, !page.available, !page.reason.isEmpty {
                    Text(page.reason)
                        .font(Theme.mono(12))
                        .foregroundStyle(Theme.amber)
                }
                if !note.isEmpty {
                    Text(note)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.amber)
                }
                needsYou
                cards
                trouble
                charter
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Theme.bg)
        .navigationTitle("goal")
        .navigationBarTitleDisplayMode(.inline)
        .toolbarBackground(Theme.bar, for: .navigationBar)
        .toolbarBackground(.visible, for: .navigationBar)
        .decryptSurface("AutopilotGoalView")
        .task { await load() }
        .rereadWhileShowing { await load() }
        .refreshable {
            PhoneAnalytics.shared.pulled()
            pulling = true
            await load()
            pulling = false
        }
        .tint(Theme.phosphor)
        .onDisappear {
            arm.disarm()
            fixTask?.cancel()
        }
    }

    private var fixArmed: Bool { arm.autopilotFix == goalId }

    /// One button, shown while the Trouble list is not empty. The wire
    /// carries the goal's id only; the Mac composes the prompt and picks the
    /// folder, and its words come back verbatim.
    private var fixControl: some View {
        VStack(alignment: .leading, spacing: 6) {
            DecryptButton(fixWorking ? "STARTING…"
                          : fixArmed ? "Really start an agent?" : "Fix with an agent") { pressFix() }
                .buttonStyle(AlarmOutline(color: fixArmed ? Theme.alarm : Theme.phosphor, size: 12))
                .disabled(fixWorking)
                .accessibilityLabel(fixArmed ? "Confirm fixing with an agent, step two of two"
                                    : "Fix with an agent, step one of two")
            if fixArmed {
                Text("Starts an assistant on the Mac, in this goal's project, to work out why this went wrong.")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !fixWords.isEmpty {
                Text(fixWords)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func pressFix() {
        guard !fixWorking else { return }
        guard arm.confirm(.autopilotFix, id: goalId) else {
            fixWords = ""
            arm.arm(.autopilotFix, id: goalId)
            return
        }
        fixWorking = true
        fixWords = ""
        fixTask?.cancel()
        fixTask = Task { @MainActor in
            let result = await client.post(
                action: PhoneActions.autopilotFix,
                fields: ["goal": goalId])
            guard !Task.isCancelled else { return }
            fixWorking = false
            fixWords = result.ok
                ? "An agent is starting on the Mac."
                : result.detail
        }
    }

    private func load() async {
        let fetched = await client.autopilotPage(goal: goalId)
        guard !Task.isCancelled else { return }
        if let fetched {
            page = fetched
            failed = false
        } else if !loaded {
            failed = true
        }
        loaded = true
    }

    private func heading(_ words: String, count: Int? = nil) -> some View {
        HStack(spacing: 8) {
            Text(words.uppercased())
                .font(Theme.mono(11, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
            if let count, count > 0 {
                Text("\(count)")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
            }
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
    }

    /// The card screen the phone already has; a card the board no longer
    /// carries says so rather than opening nothing.
    private func open(_ cardId: String) {
        guard let card = client.snapshot.board.cards.first(where: { $0.id == cardId }) else {
            note = "That card is not on the board right now."
            return
        }
        note = ""
        sheets.show(.card(card))
    }

    private func openButton(_ title: String, id: String) -> some View {
        DecryptButton(action: { open(id) }) {
            Text(title)
                .font(Theme.mono(12, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
                .padding(.horizontal, 10)
                .frame(minHeight: 44)
                .overlay(Rectangle().strokeBorder(Theme.phosphor, lineWidth: 1))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(title)
    }

    private var header: some View {
        let h = detail.header
        let title = h.title.isEmpty ? (row?.displayTitle ?? "") : h.title
        let state = h.state.isEmpty ? (row?.state ?? "") : h.state
        let stateWords = h.stateWords.isEmpty ? (row?.stateWords ?? "") : h.stateWords
        let total = h.total > 0 ? h.total : (row?.total ?? 0)
        let done = h.total > 0 ? h.done : (row?.done ?? 0)
        let line = h.goalLine.isEmpty ? (row?.goalLine ?? "") : h.goalLine
        return VStack(alignment: .leading, spacing: 10) {
            Text(title)
                .font(Theme.Text.heading.prose(.semibold))
                .foregroundStyle(Theme.text)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 8) {
                AutopilotChipView(words: stateWords, tone: AutopilotTone.state(state))
                let project = h.project.isEmpty ? (row?.project ?? "") : h.project
                if !project.isEmpty {
                    Text(project).font(Theme.mono(11)).foregroundStyle(Theme.faint)
                }
            }
            if !h.goalFor.isEmpty {
                Text(h.goalFor)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack(alignment: .firstTextBaseline) {
                Text(AutopilotProgress.words(done: done, total: total))
                    .font(Theme.mono(13, weight: .semibold))
                    .foregroundStyle(Theme.text)
                if h.running > 0 {
                    Text("\(h.running) building")
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                }
                Spacer()
                if total > 0 {
                    Text("\(Int((AutopilotProgress.fraction(done: done, total: total) * 100).rounded()))%")
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                }
            }
            AutopilotBarView(fraction: AutopilotProgress.fraction(done: done, total: total),
                             tone: AutopilotTone.state(state), height: 10)
            ForEach([h.deadlineWords, h.daysWords, h.budgetWords].filter { !$0.isEmpty },
                    id: \.self) { words in
                Text(words).font(Theme.mono(11)).foregroundStyle(Theme.faint)
            }
            if !line.isEmpty {
                Text(line)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !h.routeWords.isEmpty {
                Text(h.routeWords)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private var needsYou: some View {
        VStack(alignment: .leading, spacing: 10) {
            heading("Needs you", count: detail.needsYou.count)
            if loaded, detail.needsYou.isEmpty {
                Text("Nothing needs you.")
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.faint)
            }
            ForEach(detail.needsYou) { item in
                VStack(alignment: .leading, spacing: 6) {
                    HStack(alignment: .top, spacing: 10) {
                        Rectangle()
                            .fill(AutopilotColors.color(AutopilotTone.need(item.kind)))
                            .frame(width: 3)
                        Text(item.words)
                            .font(Theme.Text.body.prose())
                            .foregroundStyle(Theme.text)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .fixedSize(horizontal: false, vertical: true)
                    if !item.cardId.isEmpty {
                        openButton(item.buttonTitle, id: item.cardId)
                    }
                }
            }
        }
    }

    private var cards: some View {
        VStack(alignment: .leading, spacing: 10) {
            heading(detail.header.routeWords.isEmpty ? "Cards" : "Route",
                    count: detail.cards.filter { $0.chip != "replaced" }.count)
            if loaded, detail.cards.isEmpty {
                Text("The pilot has not filed any cards yet.")
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.faint)
            }
            ForEach(detail.cards) { card in cardRow(card) }
            if detail.cardsHidden > 0 {
                Text("+\(detail.cardsHidden) more cards not shown")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
            }
        }
    }

    private func cardRow(_ card: AutopilotCardRow) -> some View {
        DecryptButton(action: { if !card.cardId.isEmpty { open(card.cardId) } }) {
            VStack(alignment: .leading, spacing: 5) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(String(format: "%02d", card.number))
                        .font(Theme.mono(12, weight: .semibold))
                        .foregroundStyle(Theme.faint)
                    Text(card.title)
                        .font(Theme.Text.body.prose(.medium))
                        .foregroundStyle(Theme.text)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                }
                HStack(spacing: 6) {
                    AutopilotChipView(words: card.chipWords, tone: AutopilotTone.chip(card.chip))
                    if !card.verdict.isEmpty {
                        AutopilotChipView(words: "review " + card.verdict,
                                          tone: card.verdict == "SHIP" ? .good : .bad)
                    }
                    if !card.door.isEmpty {
                        AutopilotChipView(words: card.door,
                                          tone: card.door == "one-way" ? .waiting : .neutral)
                    }
                }
                if !card.routeWords.isEmpty {
                    Text(card.routeWords)
                        .font(Theme.mono(11))
                        .foregroundStyle(card.routeState == "held" ? Theme.amber : Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                let meta = [card.runHealth, card.figures].filter { !$0.isEmpty }
                if !meta.isEmpty {
                    Text(meta.joined(separator: " · "))
                        .font(Theme.mono(11))
                        .foregroundStyle(card.attention ? Theme.amber : Theme.faint)
                }
                if !card.risk.isEmpty { labelled("Risk", card.risk) }
                if !card.recap.isEmpty { labelled("What it did", card.recap) }
                if !card.note.isEmpty { labelled("Note", card.note) }
            }
            .padding(10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.card)
            .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Card \(card.number), \(card.title), \(card.chipWords)"
            + (card.routeWords.isEmpty ? "" : ", \(card.routeWords)"))
        .accessibilityHint("Opens the card")
    }

    private func labelled(_ label: String, _ words: String) -> some View {
        (Text(label + "  ").font(Theme.mono(11, weight: .semibold)).foregroundColor(Theme.faint)
            + Text(words).font(Theme.Text.meta.prose()).foregroundColor(Theme.dim))
            .fixedSize(horizontal: false, vertical: true)
    }

    private var trouble: some View {
        VStack(alignment: .leading, spacing: 10) {
            heading("Trouble", count: detail.trouble.filter { $0.severity != "note" }.count)
            if loaded, detail.trouble.isEmpty {
                Text("No trouble so far.")
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.faint)
            }
            if !detail.trouble.isEmpty, client.snapshot.board.parityVerbsWritable {
                fixControl
            }
            ForEach(detail.trouble) { item in
                VStack(alignment: .leading, spacing: 3) {
                    Text(item.whenWords)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                    Text(item.words)
                        .font(Theme.Text.body.prose())
                        .foregroundStyle(item.severity == "note" ? Theme.dim : Theme.text)
                        .fixedSize(horizontal: false, vertical: true)
                    if let held = item.heldMinutes, held > 0 {
                        Text("held the goal up about \(held) min")
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.amber)
                    }
                    if !item.cardId.isEmpty {
                        openButton("Open card", id: item.cardId)
                    }
                }
            }
        }
    }

    private var charter: some View {
        let c = detail.charter
        return VStack(alignment: .leading, spacing: 8) {
            heading("Charter")
            if loaded, c.outcomes.isEmpty, c.next.isEmpty {
                Text("The charter could not be read.")
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.faint)
            }
            if !c.outcomes.isEmpty {
                Text("Done when")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.faint)
                ForEach(c.outcomes) { outcome in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(outcome.met == true ? "✓" : "○")
                            .font(Theme.mono(13, weight: .semibold))
                            .foregroundStyle(outcome.met == true ? Theme.phosphor : Theme.faint)
                            .accessibilityLabel(outcome.met == true ? "met" : "open")
                        Text(outcome.words)
                            .font(Theme.Text.body.prose())
                            .foregroundStyle(Theme.text)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            if !c.next.isEmpty {
                Text("Next")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.faint)
                    .padding(.top, 4)
                ForEach(Array(c.next.enumerated()), id: \.offset) { _, line in
                    Text("· " + line)
                        .font(Theme.Text.body.prose())
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }
}

/// A goal card's mission map on the phone (19 Dec 2026) — the Mac's
/// `GoalMissionBand` laid out for a narrow screen: state and progress, the
/// route as a sideways line of numbered stops, then Now, Ahead, Done and
/// *Done when* stacked. Drawn on a goal card's agent and card screens in
/// place of the five-stage journey. Every word is the Mac's Autopilot read
/// (`autopilot_view.py`); `GoalMap` only sorts it. A step row opens its
/// card. Re-read every `GoalMap.pollSeconds` while on screen.
struct GoalMissionTile: View {
    @ObservedObject var client: PhoneClient
    let goalId: String
    /// Opens a step's card; `nil` draws the rows as plain text.
    var onOpen: ((String) -> Void)? = nil

    @State private var page = AutopilotPage()
    @State private var pageGoal = ""
    @State private var loaded = false
    @State private var showAllDone = false

    static let aheadLimit = 4
    static let doneLimit = 3

    var body: some View {
        let detail = pageGoal == goalId ? page.detail : AutopilotDetail()
        let stops = GoalMap.stops(detail.cards)
        VStack(alignment: .leading, spacing: 14) {
            header(detail, stops: stops)
            if !loaded || pageGoal != goalId {
                Text("Reading the goal's route…")
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.faint)
            } else if !page.available {
                Text(page.reason.isEmpty ? "The Mac could not read this goal." : page.reason)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
            } else if stops.isEmpty {
                Text("No steps filed yet. The pilot reads the charter and files the whole route first; the map fills in as it does.")
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                PhoneGoalRouteLine(stops: stops)
                needs(detail)
                nowBlock(stops)
                section("Ahead", GoalMap.head(GoalMap.ahead(stops), limit: Self.aheadLimit).shown,
                        hidden: GoalMap.head(GoalMap.ahead(stops), limit: Self.aheadLimit).hidden,
                        empty: "Nothing left to start.")
                doneSection(GoalMap.done(stops))
                outcomes(detail.charter)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .task(id: goalId) { await keepReading(goalId) }
    }

    private func keepReading(_ goal: String) async {
        while !Task.isCancelled {
            if let fetched = await client.autopilotPage(goal: goal), !Task.isCancelled {
                page = fetched
                pageGoal = goal
                loaded = true
            }
            try? await Task.sleep(nanoseconds: GoalMap.pollSeconds * 1_000_000_000)
        }
    }

    private func label(_ words: String, _ color: Color = Theme.faint) -> some View {
        Text(words.uppercased())
            .font(Theme.mono(11, weight: .semibold))
            .foregroundStyle(color)
    }

    private func header(_ detail: AutopilotDetail, stops: [GoalMap.Stop]) -> some View {
        let h = detail.header
        let done = GoalMap.done(stops).count
        let facts = [h.daysWords, h.deadlineWords].filter { !$0.isEmpty }
        return VStack(alignment: .leading, spacing: 7) {
            HStack(spacing: 8) {
                label("Mission", Theme.phosphor)
                AutopilotChipView(words: h.stateWords, tone: AutopilotTone.state(h.state))
                Spacer(minLength: 4)
                if !stops.isEmpty {
                    Text("\(done)/\(stops.count) done")
                        .font(Theme.mono(12, weight: .semibold))
                        .foregroundStyle(Theme.text)
                }
            }
            if !stops.isEmpty {
                AutopilotBarView(fraction: AutopilotProgress.fraction(done: done, total: stops.count),
                                 tone: AutopilotTone.state(h.state), height: 5)
            }
            if !facts.isEmpty {
                Text(facts.joined(separator: " · "))
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !h.goalLine.isEmpty {
                Text(h.goalLine)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    @ViewBuilder private func needs(_ detail: AutopilotDetail) -> some View {
        if let first = detail.needsYou.first {
            VStack(alignment: .leading, spacing: 4) {
                label(detail.needsYou.count > 1 ? "Needs you · \(detail.needsYou.count)" : "Needs you",
                      Theme.amber)
                Text(first.words)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .overlay(Rectangle().strokeBorder(Theme.amber.opacity(0.6), lineWidth: 1))
        }
    }

    @ViewBuilder private func nowBlock(_ stops: [GoalMap.Stop]) -> some View {
        let running = GoalMap.now(stops) + GoalMap.held(stops)
        let rows = running.isEmpty ? Array(GoalMap.ahead(stops).prefix(1)) : running
        if !rows.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                label(running.isEmpty ? "Up next" : "Now")
                ForEach(rows) { stop in
                    row(stop, big: true)
                }
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.well)
            .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
        }
    }

    private func section(_ title: String, _ shown: [GoalMap.Stop], hidden: Int,
                         empty: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            label(title)
            if shown.isEmpty {
                Text(empty)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.faint)
            }
            ForEach(shown) { stop in row(stop, big: false) }
            if hidden > 0 {
                Text("+ \(hidden) more")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
            }
        }
    }

    private func doneSection(_ done: [GoalMap.Stop]) -> some View {
        let list = showAllDone ? (shown: done, hidden: 0)
            : GoalMap.tail(done, limit: Self.doneLimit)
        return VStack(alignment: .leading, spacing: 8) {
            label(done.isEmpty ? "Done" : "Done · \(done.count)")
            if done.isEmpty {
                Text("Nothing merged yet.")
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.faint)
            }
            if list.hidden > 0 {
                DecryptButton("Show \(list.hidden) earlier") { showAllDone = true }
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.phosphor)
                    .frame(minHeight: 44, alignment: .leading)
            }
            ForEach(list.shown) { stop in row(stop, big: false) }
        }
    }

    @ViewBuilder private func row(_ stop: GoalMap.Stop, big: Bool) -> some View {
        let content = HStack(alignment: .top, spacing: 10) {
            PhoneGoalStopDot(stop: stop, size: big ? 18 : 14)
                .padding(.top, 2)
            VStack(alignment: .leading, spacing: 2) {
                Text(stop.title)
                    .font(big ? Theme.Text.body.prose(.semibold) : Theme.Text.body.prose())
                    .foregroundStyle(stop.mark == .done ? Theme.dim : Theme.text)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
                let sub = stop.mark == .done && !stop.recap.isEmpty ? stop.recap
                    : [stop.words, big ? stop.figures : ""].filter { !$0.isEmpty }
                        .joined(separator: " · ")
                if !sub.isEmpty {
                    Text(sub)
                        .font(Theme.mono(11))
                        .foregroundStyle(stop.mark == .held ? Theme.amber
                                         : stop.mark == .next ? Theme.phosphor : Theme.faint)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .contentShape(Rectangle())
        if let onOpen, !stop.cardId.isEmpty {
            DecryptButton(action: { onOpen(stop.cardId) }) { content }
                .buttonStyle(.plain)
                .accessibilityHint("Opens this step's card")
        } else {
            content
        }
    }

    @ViewBuilder private func outcomes(_ charter: AutopilotCharter) -> some View {
        if !charter.outcomes.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                label("Done when")
                ForEach(charter.outcomes) { outcome in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(outcome.met == true ? "✓" : "○")
                            .font(Theme.mono(13, weight: .semibold))
                            .foregroundStyle(outcome.met == true ? Theme.phosphor : Theme.faint)
                            .accessibilityLabel(outcome.met == true ? "met" : "open")
                        Text(outcome.words)
                            .font(Theme.Text.body.prose())
                            .foregroundStyle(outcome.met == true ? Theme.dim : Theme.text)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
    }
}

/// The route as a sideways line of numbered stops, scrolled to the stop
/// the map centres on.
struct PhoneGoalRouteLine: View {
    let stops: [GoalMap.Stop]

    var body: some View {
        ScrollViewReader { reader in
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 0) {
                    ForEach(Array(stops.enumerated()), id: \.element.id) { index, stop in
                        if index > 0 {
                            Rectangle()
                                .fill(stops[index - 1].mark == .done ? Theme.phosphor : Theme.control)
                                .frame(width: 16, height: 2)
                        }
                        PhoneGoalStopDot(stop: stop, size: 24, numbered: true)
                            .id(stop.id)
                    }
                }
                .padding(.vertical, 5)
                .padding(.horizontal, 4)
            }
            .onAppear {
                if let focus = GoalMap.focus(stops) { reader.scrollTo(focus.id, anchor: .center) }
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Route: \(GoalMap.done(stops).count) of \(stops.count) steps done. "
                            + GoalMap.place(stops))
    }
}

/// One stop's mark — the Mac's `GoalStopDot` in the phone's ink.
struct PhoneGoalStopDot: View {
    let stop: GoalMap.Stop
    var size: CGFloat = 14
    var numbered = false

    static func color(_ mark: GoalMap.Mark) -> Color {
        switch mark {
        case .done, .next: return Theme.phosphor
        case .now: return Theme.phosphorBright
        case .held: return Theme.amber
        case .ahead: return Theme.faint
        }
    }

    var body: some View {
        let color = Self.color(stop.mark)
        ZStack {
            if stop.mark == .done {
                Circle().fill(color)
            } else if stop.mark == .now {
                Circle().fill(Theme.well)
                Circle().strokeBorder(color, lineWidth: 2.5)
                Circle().strokeBorder(Theme.phosphor.opacity(0.45), lineWidth: 1)
                    .padding(-3)
            } else {
                Circle().fill(Theme.well)
                Circle().strokeBorder(color, style: StrokeStyle(
                    lineWidth: stop.mark == .next || stop.mark == .held ? 1.5 : 1,
                    dash: stop.mark == .ahead ? [2, 2] : []))
            }
            if numbered {
                Text("\(stop.number)")
                    .font(Theme.mono(size * 0.45, weight: .semibold))
                    .foregroundStyle(stop.mark == .done ? Theme.bg : color)
            } else if stop.mark == .done {
                Text("✓")
                    .font(Theme.mono(size * 0.55, weight: .bold))
                    .foregroundStyle(Theme.bg)
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}
