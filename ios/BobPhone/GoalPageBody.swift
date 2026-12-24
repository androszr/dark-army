import SwiftUI

/// One goal, drawn once: how far it has come in one large number, what needs
/// you, then Now, Next and Done, the trouble and *Done when*. The goal's page
/// (`AutopilotGoalView`), a goal's card and its agent's sheet all draw this;
/// their bars stay their own. Every word is the Mac's Autopilot read
/// (`autopilot_view.py`); `GoalMap` only sorts it. A step opens its card.
/// Re-read every `GoalMap.pollSeconds` while on screen, because a goal's
/// steps move without any press from this phone.
struct GoalPageBody: View {
    @ObservedObject var client: PhoneClient
    let goalId: String
    /// Opens a card; false where the board does not list it.
    let open: (String) -> Bool
    /// Stepped by the host on a pull or after its own press: read again now.
    let pulls: Int
    /// Told each page read, for the bar of the goal's own page.
    var onPage: (AutopilotPage) -> Void

    @State private var fetch: Fetched<AutopilotPage>
    @State private var pageGoal: String
    @State private var showDone = false
    @State private var ask: LookAsk?
    @State private var fixWorking = false
    @State private var fixWords = ""
    /// The pressed row whose card the board does not list, "" for none.
    @State private var missed = ""
    /// The screen reader goes to the words, so they are heard.
    @AccessibilityFocusState private var missedFocus: Bool
    @State private var reloads = 0
    private let handed: Bool

    static let nextLimit = 4
    static let missingCard = "That card is not on the board right now."

    /// `row` names the pressed row, so the words land where the press was.
    private func openCard(_ id: String, from row: String) {
        guard !open(id) else {
            missed = ""
            return
        }
        missed = row
        missedFocus = false
        // After the note is in the tree.
        Task { @MainActor in missedFocus = true }
    }

    /// Drawn in the pressed row's own place, on screen however long the page.
    @ViewBuilder
    private func missedNote(_ row: String) -> some View {
        if missed == row {
            Text(Self.missingCard)
                .lookFont(.body)
                .foregroundStyle(Look.warning)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityFocused($missedFocus)
        }
    }

    /// `page` is drawn as given and never read; `kept` is the copy read for
    /// the list, drawn at once and then read again.
    init(client: PhoneClient, goalId: String, page: AutopilotPage? = nil,
         kept: AutopilotPage? = nil, pulls: Int = 0, open: @escaping (String) -> Bool,
         onPage: @escaping (AutopilotPage) -> Void = { _ in }) {
        self.client = client
        self.goalId = goalId
        self.open = open
        self.pulls = pulls
        self.onPage = onPage
        handed = page != nil
        let first = page ?? kept
        _fetch = State(initialValue: first.map { Fetched(state: .shown($0, old: nil)) }
                       ?? Fetched())
        _pageGoal = State(initialValue: first == nil ? "" : goalId)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            FetchedPage(
                thing: "The goal", state: pageGoal == goalId || handed ? fetch : Fetched(),
                empty: LookEmptyPage(symbol: "flag", title: "Nothing here yet",
                                     detail: "The goal has no page yet."),
                retry: { fetch.retrying(); reloads += 1 }) { page in
                    content(page.detail)
                }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .lookAsk($ask)
        .task(id: "\(goalId)-\(reloads)-\(pulls)") { await keepReading(goalId) }
    }

    private func keepReading(_ goal: String) async {
        guard !handed else { return }
        if pageGoal != goal {
            fetch.reset()
            pageGoal = goal
            fixWords = ""
            missed = ""
        }
        while !Task.isCancelled {
            let reply = await client.autopilotPage(goal: goal)
            guard !Task.isCancelled else { return }
            let good = reply?.available == true
            let why = reply.map {
                $0.reason.isEmpty ? "Your Mac could not read the goal." : $0.reason
            }
            fetch.take(good ? reply : nil, reason: good ? "" : (why ?? ""),
                       isEmpty: { _ in false })
            if let reply, good { onPage(reply) }
            try? await Task.sleep(nanoseconds: GoalMap.pollSeconds * 1_000_000_000)
        }
    }

    @ViewBuilder
    private func content(_ detail: AutopilotDetail) -> some View {
        let stops = GoalMap.stops(detail.cards)
        summary(detail.header, stops: stops)
        needs(detail)
        now(stops)
        next(stops)
        done(GoalMap.done(stops))
        trouble(detail.trouble)
        outcomes(detail.charter)
    }

    private func summary(_ header: AutopilotHeader, stops: [GoalMap.Stop]) -> some View {
        let count = stops.isEmpty ? header.total : stops.count
        let finished = stops.isEmpty ? header.done : GoalMap.done(stops).count
        let fraction = AutopilotProgress.fraction(done: finished, total: count)
        let words = count == 0 ? "No steps filed yet"
            : "\(finished) of \(count) steps done"
        let facts = [header.daysWords, header.deadlineWords, header.budgetWords]
            .filter { !$0.isEmpty }
        return LookCard {
            VStack(alignment: .leading, spacing: 8) {
                Text("\(Int((fraction * 100).rounded()))%")
                    .lookFont(.headline)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .lookProbe("percent")
                LookProgressBar(value: fraction, spoken: words)
                Text(words)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                ForEach(facts, id: \.self) { fact in
                    Text(fact)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !header.stateWords.isEmpty {
                    LookTag(words: header.stateWords,
                            tone: header.state == "running" ? .good : .plain)
                }
            }
        }
    }

    @ViewBuilder
    private func needs(_ detail: AutopilotDetail) -> some View {
        if !detail.needsYou.isEmpty {
            heading("Needs you")
            LookCard(needsYou: true) {
                VStack(spacing: 0) {
                    ForEach(detail.needsYou) { item in
                        missedNote("needs:\(item.id)")
                        LookRow(symbol: "hand.raised.fill", title: item.words,
                                detail: item.cardId.isEmpty ? "" : item.buttonTitle,
                                opens: item.cardId.isEmpty ? nil : { openCard(item.cardId, from: "needs:\(item.id)") },
                                tone: .needsYou)
                    }
                }
            }
        }
    }

    @ViewBuilder
    private func now(_ stops: [GoalMap.Stop]) -> some View {
        let running = GoalMap.now(stops) + GoalMap.held(stops)
        if !running.isEmpty {
            heading("Now")
            steps(running)
        }
    }

    @ViewBuilder
    private func next(_ stops: [GoalMap.Stop]) -> some View {
        let ahead = GoalMap.head(GoalMap.ahead(stops), limit: Self.nextLimit)
        if !ahead.shown.isEmpty {
            heading("Next")
            steps(ahead.shown)
            if ahead.hidden > 0 {
                Text("+ \(ahead.hidden) more")
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
            }
        }
    }

    @ViewBuilder
    private func done(_ finished: [GoalMap.Stop]) -> some View {
        if !finished.isEmpty {
            heading("Done")
            if showDone {
                steps(finished)
            } else {
                LookCard {
                    LookRow(symbol: "checkmark",
                            title: finished.count == 1 ? "1 step" : "\(finished.count) steps",
                            detail: "Show them") { showDone = true }
                }
            }
        }
    }

    private func steps(_ stops: [GoalMap.Stop]) -> some View {
        LookCard {
            VStack(spacing: 0) {
                ForEach(stops) { stop in
                    let sub = stop.mark == .done && !stop.recap.isEmpty ? stop.recap
                        : [stop.words, stop.mark == .now ? stop.figures : ""]
                            .filter { !$0.isEmpty }.joined(separator: " · ")
                    missedNote("step:\(stop.id)")
                    LookRow(symbol: Self.symbol(stop.mark), title: stop.title, detail: sub,
                            opens: stop.cardId.isEmpty ? nil : { openCard(stop.cardId, from: "step:\(stop.id)") },
                            tone: stop.mark == .held ? .warning
                                : (stop.mark == .ahead ? .plain : .good))
                }
            }
        }
    }

    static func symbol(_ mark: GoalMap.Mark) -> String {
        switch mark {
        case .done: return "checkmark"
        case .now: return "bolt.fill"
        case .next: return "arrow.right"
        case .ahead: return "circle"
        case .held: return "exclamationmark.triangle.fill"
        }
    }

    // MARK: trouble

    @ViewBuilder
    private func trouble(_ items: [AutopilotTrouble]) -> some View {
        if !items.isEmpty {
            heading("Trouble · \(items.filter { $0.severity != "note" }.count)")
            LookCard {
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    ForEach(items) { item in
                        VStack(alignment: .leading, spacing: 3) {
                            Text(item.whenWords)
                                .lookFont(.fine)
                                .foregroundStyle(Look.subtle)
                            Text(item.words)
                                .lookFont(.body)
                                .foregroundStyle(item.severity == "note" ? Look.muted
                                                 : Look.text)
                                .fixedSize(horizontal: false, vertical: true)
                            if let held = item.heldMinutes, held > 0 {
                                Text("held the goal up about \(held) min")
                                    .lookFont(.detail)
                                    .foregroundStyle(Look.warning)
                            }
                            if !item.cardId.isEmpty {
                                missedNote("trouble:\(item.id)")
                                DecryptButton("Open card") {
                                    openCard(item.cardId, from: "trouble:\(item.id)")
                                }
                                    .buttonStyle(.look(.plain, .small))
                            }
                        }
                    }
                    if client.snapshot.board.parityVerbsWritable { fix }
                }
            }
        }
    }

    /// Fix with an agent asks once, then sends the goal's id; the Mac
    /// composes the prompt and picks the folder. Never sent twice.
    @ViewBuilder
    private var fix: some View {
        DecryptButton(fixWorking ? "Starting…" : "Fix with an agent") {
            ask = LookAsk(
                id: "fix", title: "Start an agent?",
                detail: "An assistant starts on your Mac, in this goal's project, "
                    + "to work out why this went wrong.",
                act: "Start the agent", keep: "Not now", perform: { pressFix() })
        }
        .buttonStyle(.look(.plain, wide: true))
        .disabled(fixWorking)
        if !fixWords.isEmpty {
            Text(fixWords)
                .lookFont(.body)
                .foregroundStyle(Look.warning)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func pressFix() {
        guard !fixWorking else { return }
        fixWorking = true
        fixWords = ""
        let goal = goalId
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.autopilotFix,
                                           fields: ["goal": goal])
            fixWorking = false
            fixWords = result.ok ? "An agent is starting on the Mac." : result.detail
        }
    }

    @ViewBuilder
    private func outcomes(_ charter: AutopilotCharter) -> some View {
        if !charter.outcomes.isEmpty {
            heading("Done when")
            LookCard {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(charter.outcomes) { outcome in
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Image(systemName: outcome.met == true ? "checkmark.circle.fill"
                                                                  : "circle")
                                .foregroundStyle(outcome.met == true ? Look.accent
                                                                     : Look.muted)
                                .accessibilityLabel(outcome.met == true ? "met" : "open")
                            Text(outcome.words)
                                .lookFont(.body)
                                .foregroundStyle(Look.text)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .accessibilityElement(children: .combine)
                    }
                }
            }
        }
    }

    private func heading(_ words: String) -> some View {
        Text(words)
            .lookFont(.lead)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
    }
}
