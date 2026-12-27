import SwiftUI

/// A goal card's mission, drawn where any other card draws its five-stage
/// journey (the agent's page, the card window): how far it is, the numbered
/// steps, the first thing that needs you, what is done and ahead and the
/// charter's *Done when*.
///
/// Everything is the Autopilot page's read (`GET /api/autopilot?goal=`,
/// `autopilot_view.py`); `GoalMap` only sorts it. Read again every
/// `GoalMap.pollSeconds` while on screen, since a running goal moves while
/// nobody watches. The phone's twin is `GoalMissionTile`.
struct GoalMissionBand: View {
    @ObservedObject var client: DaemonClient
    let card: BoardCard
    /// False draws what `page` holds and reads nothing (a picture).
    private let reads: Bool
    @StateObject private var page: AutopilotPageState

    /// How many done and ahead steps a column lists before "n more".
    static let columnLimit = 5

    init(client: DaemonClient, card: BoardCard) {
        self.init(client: client, card: card, page: nil)
    }

    init(client: DaemonClient, card: BoardCard, page: AutopilotPageState?) {
        self.client = client
        self.card = card
        reads = page == nil
        _page = StateObject(wrappedValue: page ?? AutopilotPageState(isPage: false))
    }

    /// Opens a step's card on the board, whole where the board has it.
    private var actions: AutopilotActions {
        let (client, goal) = (client, card.id)
        return AutopilotActions(page: page, client: client, openCard: { id in
            guard let card = client.snapshot.board.cards.first(where: { $0.id == id })
            else { return Self.openPage(goal: goal) }
            NotificationCenter.default.post(name: .panelShowCard, object: card)
        })
    }

    static func openPage(goal: String) {
        NotificationCenter.default.post(name: .panelOpenAutopilot, object: goal)
    }

    /// The questions of the goal's steps. The goal's own agent asks on its
    /// own page, which this stands on.
    static func asks(goal id: String, in snapshot: Snapshot) -> [Ask] {
        var seen: Set<String> = []
        return snapshot.board.cards.filter { $0.goalId == id && $0.id != id }
            .compactMap { step in
                guard !step.sessionId.isEmpty, seen.insert(step.sessionId).inserted else { return nil }
                return AskModel.ask(session: step.sessionId, in: snapshot)
            }
    }

    var body: some View {
        LookCard {
            FetchedPage(thing: "This goal", reading: "Reading the goal's route",
                        state: page.goalRead, link: client.link,
                        empty: LookEmptyPage(symbol: "scope", title: "No steps filed yet",
                                             detail: "The pilot reads the charter and files the whole route first."),
                        retry: { page.retryGoal() }) { mission($0) }
        }
        .lookAsk($page.ask)
        .task(id: "\(card.id)\u{1}\(page.reload)\u{1}\(client.visible)") { await keepReading() }
    }

    private func keepReading() async {
        guard reads else { return }
        page.choose(goal: card.id)
        guard client.visible else { return }
        while !Task.isCancelled {
            let fetched = await client.autopilotPage(goal: card.id)
            guard !Task.isCancelled else { return }
            page.apply(page: fetched, for: card.id)
            try? await Task.sleep(nanoseconds: GoalMap.pollSeconds * 1_000_000_000)
        }
    }

    // MARK: parts

    private func mission(_ detail: AutopilotDetail) -> some View {
        let stops = GoalMap.stops(detail.cards)
        return VStack(alignment: .leading, spacing: 12) {
            head(detail, stops: stops)
            if stops.isEmpty {
                VStack(alignment: .leading, spacing: 2) {
                    Text("No steps filed yet").lookFont(.body, .semibold).foregroundStyle(Look.text)
                    quiet("The pilot reads the charter and files the whole route first.")
                }
            } else {
                GoalRouteLine(stops: stops)
            }
            needs(detail)
            if !stops.isEmpty {
                now(stops)
                ViewThatFits(in: .horizontal) {
                    HStack(alignment: .top, spacing: 18) { columns(stops, detail.charter, wide: true) }
                    VStack(alignment: .leading, spacing: 12) {
                        columns(stops, detail.charter, wide: false)
                    }
                }
            } else if !detail.charter.outcomes.isEmpty {
                GoalOutcomes(outcomes: detail.charter.outcomes)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func quiet(_ words: String) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func head(_ detail: AutopilotDetail, stops: [GoalMap.Stop]) -> some View {
        let h = detail.header
        let place = GoalMap.focus(stops).map { "now at step \($0.number)" } ?? ""
        let steps = stops.isEmpty ? "" : AutopilotRules.steps(
            done: GoalMap.done(stops).count, total: stops.count)
        let facts = [h.daysWords, h.deadlineWords, h.budgetWords].filter { !$0.isEmpty }
        return VStack(alignment: .leading, spacing: 4) {
            WrapRow(spacing: 10) {
                Text("Mission")
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .accessibilityAddTraits(.isHeader)
                if !h.stateWords.isEmpty {
                    LookTag(words: h.stateWords, tone: Self.tone(AutopilotTone.state(h.state)))
                }
                quiet([steps, place].filter { !$0.isEmpty }.joined(separator: " · "))
            }
            if !facts.isEmpty { quiet(facts.joined(separator: " · ")) }
            if !h.goalLine.isEmpty { quiet(h.goalLine) }
        }
    }

    static func tone(_ tone: AutopilotTone) -> LookTag.Tone {
        switch tone {
        case .good, .active: return .good
        case .waiting: return .warning
        case .bad: return .failed
        case .neutral: return .plain
        }
    }

    @ViewBuilder
    private func needs(_ detail: AutopilotDetail) -> some View {
        let asks = Self.asks(goal: card.id, in: client.snapshot)
        let asked = Set(asks.map(\.session))
        let cards = client.snapshot.board.cards
        let rest = detail.needsYou.filter { need in
            guard let session = cards.first(where: { $0.id == need.cardId })?.sessionId
            else { return true }
            return session.isEmpty || !asked.contains(session)
        }
        let count = asks.count + rest.count
        if count > 0 {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 6) {
                    Image(systemName: "hand.raised.fill").accessibilityHidden(true)
                    Text("Needs you · \(count)")
                }
                .lookFont(.strong)
                .foregroundStyle(Look.needsYou)
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(.isHeader)
                if let ask = asks.first {
                    // The keys stay with the window this stands in.
                    AskCard(ask: ask, from: .goal, keyboard: false).id(ask.proof)
                } else if let need = rest.first {
                    AutopilotNeedCard(page: page, need: need, actions: actions, inside: card.id)
                }
                if count > 1 {
                    LookVerbButton(verb: LookVerb(
                        id: "more", title: "\(count - 1) more on the Autopilot page",
                        role: .quiet) { Self.openPage(goal: card.id) }).fixedSize()
                }
            }
        }
    }

    @ViewBuilder
    private func now(_ stops: [GoalMap.Stop]) -> some View {
        let running = GoalMap.now(stops) + GoalMap.held(stops)
        let rows = running.isEmpty ? Array(GoalMap.ahead(stops).prefix(1)) : running
        if !rows.isEmpty {
            VStack(alignment: .leading, spacing: 5) {
                LibraryGroupHead(words: running.isEmpty ? "Up next" : "Now")
                ForEach(rows) { step($0, words: [$0.words, $0.figures]
                    .filter { !$0.isEmpty }.joined(separator: " · ")) }
            }
        }
    }

    @ViewBuilder
    private func columns(_ stops: [GoalMap.Stop], _ charter: AutopilotCharter,
                         wide: Bool) -> some View {
        let least: CGFloat = wide ? 150 : 0
        column("Done", GoalMap.tail(GoalMap.done(stops), limit: Self.columnLimit),
               empty: "Nothing merged yet.", hidden: "earlier")
            .frame(minWidth: least, maxWidth: .infinity, alignment: .topLeading)
        column("Ahead", GoalMap.head(GoalMap.ahead(stops), limit: Self.columnLimit),
               empty: "Nothing left to start.", hidden: "more")
            .frame(minWidth: least, maxWidth: .infinity, alignment: .topLeading)
        Group {
            if charter.outcomes.isEmpty {
                quiet("The charter names no outcomes.")
            } else {
                GoalOutcomes(outcomes: charter.outcomes)
            }
        }
        .frame(minWidth: least, maxWidth: .infinity, alignment: .topLeading)
    }

    private func column(_ title: String, _ list: (shown: [GoalMap.Stop], hidden: Int),
                        empty: String, hidden: String) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            LibraryGroupHead(words: title)
            if list.shown.isEmpty { quiet(empty) }
            ForEach(list.shown) { stop in
                step(stop, words: stop.mark == .done ? stop.recap
                        : stop.mark == .next ? "Up next" : "")
            }
            if list.hidden > 0 { quiet("\(list.hidden) \(hidden)") }
        }
    }

    private func step(_ stop: GoalMap.Stop, words: String) -> some View {
        HStack(alignment: .top, spacing: 8) {
            GoalStopDot(mark: stop.mark, size: 14)
            VStack(alignment: .leading, spacing: 1) {
                Text(stop.title)
                    .lookFont(.body)
                    .foregroundStyle(stop.mark == .ahead ? Look.muted : Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                if !words.isEmpty {
                    Text(words)
                        .lookFont(.detail)
                        .foregroundStyle(stop.mark == .held ? Look.warning : Look.muted)
                        .lineLimit(2)
                }
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(stop.title), \(stop.words)")
    }
}

/// The route as one line of numbered steps, the one it stands at named at its
/// end. Scrolls sideways on a long route.
struct GoalRouteLine: View {
    let stops: [GoalMap.Stop]

    var body: some View {
        ScrollViewReader { reader in
            ScrollView(.horizontal, showsIndicators: stops.count > 14) {
                HStack(spacing: 0) {
                    ForEach(Array(stops.enumerated()), id: \.element.id) { index, stop in
                        if index > 0 {
                            Rectangle()
                                .fill(stops[index - 1].mark == .done ? Look.accent : Look.line)
                                .frame(width: 18, height: 2)
                        }
                        GoalStopDot(mark: stop.mark, size: 22, number: stop.number)
                            .id(stop.id)
                    }
                    if let focus = GoalMap.focus(stops) {
                        Text(focus.title)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .padding(.leading, 12)
                    }
                }
                .padding(.vertical, 4)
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

/// One step's mark, by where it stands; nil is a step a later route replaced.
struct GoalStopDot: View {
    let mark: GoalMap.Mark?
    var size: CGFloat = 14
    /// 0 draws no number.
    var number = 0

    private var ink: LookColor {
        switch mark {
        case .done, .now, .next: return Look.accent
        case .held: return Look.warning
        case .ahead, .none: return Look.subtle
        }
    }

    var body: some View {
        ZStack {
            if mark == .done {
                Circle().fill(ink)
                Image(systemName: "checkmark")
                    .font(.system(size: size * 0.5, weight: .bold))
                    .foregroundStyle(Look.accentInk)
            } else {
                Circle().strokeBorder(ink, style: StrokeStyle(
                    lineWidth: mark == .now ? 2.5 : 1.5, dash: mark == .ahead ? [2, 2] : []))
                if number > 0 {
                    Text("\(number)")
                        .font(.system(size: size * 0.45, weight: .semibold))
                        .foregroundStyle(ink)
                } else if mark == .held {
                    Image(systemName: "exclamationmark")
                        .font(.system(size: size * 0.5, weight: .bold))
                        .foregroundStyle(ink)
                } else if mark == nil {
                    Image(systemName: "minus")
                        .font(.system(size: size * 0.5, weight: .bold))
                        .foregroundStyle(ink)
                }
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}
