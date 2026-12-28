import SwiftUI

/// One goal: what it is for and how far it is, what needs you, its steps,
/// where it had trouble and its charter.
struct AutopilotGoalPage: View {
    @ObservedObject var page: AutopilotPageState
    let client: DaemonClient
    let detail: AutopilotDetail
    let actions: AutopilotActions
    let onOpenItem: (InboxItem) -> Void
    let onEditing: (Bool) -> Void
    let onHold: (Bool) -> Void

    /// Steps stand beside Trouble and Charter from this width.
    static let besideFrom: CGFloat = 700
    @State private var beside = true

    var body: some View {
        let entries = actions.entries
        let rest = actions.rest
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            AutopilotGoalHead(page: page, detail: detail, actions: actions,
                              said: headPresses(rest))
            AutopilotNeeds(page: page, client: client, entries: entries, rest: rest,
                           actions: actions, onOpenItem: onOpenItem,
                           onEditing: onEditing, onHold: onHold)
            if detail.loop.isLoop {
                AutopilotReadings(page: page, loop: detail.loop, actions: actions,
                                  renews: !rest.contains { $0.kind == "renew" })
            }
            if beside {
                HStack(alignment: .top, spacing: Look.Size.gap) {
                    steps.frame(maxWidth: .infinity)
                    side(rest).frame(maxWidth: .infinity)
                }
            } else {
                steps
                side(rest)
            }
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .onGeometryChange(for: Bool.self) { $0.size.width >= Self.besideFrom } action: { wide in
            if beside != wide { beside = wide }
        }
    }

    /// The presses whose words no need below says.
    private func headPresses(_ rest: [AutopilotNeed]) -> [String] {
        var out = [AutopilotPageState.moveID(page.selected, .pause)]
        if !rest.contains(where: { $0.kind == "paused" }) {
            out.append(AutopilotPageState.moveID(page.selected, .start))
        }
        if !detail.loop.isLoop { out.append(AutopilotPageState.renewID(page.selected)) }
        return out
    }

    private var steps: some View {
        AutopilotSteps(page: page, detail: detail, client: client, openCard: actions.openCard)
    }

    private func side(_ rest: [AutopilotNeed]) -> some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            AutopilotTroubleCard(page: page, items: detail.trouble, actions: actions,
                                 fixes: !rest.contains { AutopilotRules.press($0.kind) == .fix })
            AutopilotCharterCard(charter: detail.charter)
        }
    }
}

/// A card's heading with its count.
struct AutopilotHead: View {
    let words: String
    var count = 0

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Text(words).lookFont(.strong).foregroundStyle(Look.text)
            if count > 0 {
                Text("\(count)").lookFont(.detail).monospacedDigit().foregroundStyle(Look.muted)
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }
}

/// What a press said: the daemon's refusal, or what happened.
struct AutopilotPressWords: View {
    @ObservedObject var page: AutopilotPageState
    let press: String

    var body: some View {
        if let words = page.refusals[press] {
            LookRefused(words: words)
        } else if let words = page.said[press], !words.isEmpty {
            Text(words)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

// MARK: - the head

private struct AutopilotGoalHead: View {
    @ObservedObject var page: AutopilotPageState
    let detail: AutopilotDetail
    let actions: AutopilotActions
    let said: [String]

    private var header: AutopilotHeader { detail.header }
    private var row: AutopilotGoalRow? { page.selectedRow }

    private func first(_ own: String, _ listed: String?) -> String {
        own.isEmpty ? listed ?? "" : own
    }

    var body: some View {
        let title = first(header.title, row?.displayTitle)
        VStack(alignment: .leading, spacing: 8) {
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .top, spacing: 12) {
                    words(title).frame(minWidth: 260, alignment: .leading)
                    Spacer(minLength: 8)
                    buttons
                }
                VStack(alignment: .leading, spacing: 8) {
                    words(title)
                    buttons
                }
            }
            progress
            ForEach(lines, id: \.self) { line in
                Text(line)
                    .lookFont(.fine)
                    .foregroundStyle(Look.subtle)
                    .fixedSize(horizontal: false, vertical: true)
            }
            ForEach(said, id: \.self) { AutopilotPressWords(page: page, press: $0) }
        }
    }

    private func words(_ title: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text([first(header.project, row?.project), first(header.stateWords, row?.stateWords)]
                .filter { !$0.isEmpty }.joined(separator: " · "))
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
            Text(title)
                .lookFont(.headline)
                .foregroundStyle(Look.text)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            if !header.goalFor.isEmpty {
                Text(header.goalFor)
                    .lookFont(.body)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private var buttons: some View {
        HStack(spacing: 6) {
            if let start = actions.startVerb(page.selected) {
                LookVerbButton(verb: start).fixedSize()
            }
            LookVerbButton(verb: LookVerb(id: "goal_card", title: "Open goal card",
                                          role: .outlined) { actions.openCard(page.selected) })
                .fixedSize()
            Menu {
                AutopilotGoalMenu(page: page, actions: actions, goal: page.selected)
            } label: {
                Image(systemName: "ellipsis").accessibilityHidden(true)
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
            .clickable()
            .accessibilityLabel("More for this goal")
        }
    }

    private var progress: some View {
        let total = header.total > 0 ? header.total : row?.total ?? 0
        let done = header.total > 0 || header.done > 0 ? header.done : row?.done ?? 0
        let words = AutopilotRules.steps(done: done, total: total)
        let share = AutopilotProgress.fraction(done: done, total: total)
        let facts = [total > 0 ? "\(Int((share * 100).rounded()))%" : "",
                     header.running > 0 ? "\(header.running) building" : "", header.daysWords,
                     header.deadlineWords, header.budgetWords].filter { !$0.isEmpty }
        return VStack(alignment: .leading, spacing: 6) {
            WrapRow(spacing: 12) {
                Text(words).lookFont(.lead).monospacedDigit().foregroundStyle(Look.text)
                Text(facts.joined(separator: " · "))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if total > 0 {
                LookProgressBar(value: AutopilotProgress.fraction(done: done, total: total),
                                spoken: words)
            }
        }
    }

    private var lines: [String] {
        var out: [String] = []
        for line in [first(header.goalLine, row?.goalLine), header.routeWords]
        where !line.isEmpty && !out.contains(line) { out.append(line) }
        return out
    }
}

// MARK: - Needs you

private struct AutopilotNeeds: View {
    @ObservedObject var page: AutopilotPageState
    let client: DaemonClient
    let entries: [InboxItem]
    let rest: [AutopilotNeed]
    let actions: AutopilotActions
    let onOpenItem: (InboxItem) -> Void
    let onEditing: (Bool) -> Void
    let onHold: (Bool) -> Void
    @ObservedObject private var presses = AskPresses.shared

    var body: some View {
        let asks = AskModel.asks(entries, in: client.snapshot)
        let left = actions.left(presses.kept(besides: Set(asks.map(\.id))))
        VStack(alignment: .leading, spacing: 8) {
            AutopilotHead(words: "Needs you", count: asks.count + rest.count)
            if asks.isEmpty, left.isEmpty, rest.isEmpty {
                Text("Nothing needs you.")
                    .lookFont(.body)
                    .foregroundStyle(Look.muted)
            }
            ForEach(asks) { ask in card(ask, keyboard: ask.id == asks.first?.id) }
            // An answer that was not sent stays said after its question left.
            ForEach(left) { ask in
                AskCard(ask: ask, from: .goal, keyboard: false, live: false).id(ask.proof)
            }
            ForEach(Array(rest.enumerated()), id: \.element.id) { index, need in
                AutopilotNeedCard(page: page, need: need, actions: actions,
                                  marked: asks.isEmpty && index == 0)
            }
        }
    }

    private func card(_ ask: Ask, keyboard: Bool) -> some View {
        let item = entries.first { $0.id == ask.itemID }
        return AskCard(ask: ask, from: .goal, keyboard: keyboard, wire: item?.wire,
                       onHold: keyboard ? onHold : nil, onField: onEditing,
                       open: item.map { item in { _ in onOpenItem(item) } })
            // Another question under the same key starts clean.
            .id(ask.proof)
    }
}

/// One of the daemon's needs: its words, what to press and what came of it.
struct AutopilotNeedCard: View {
    @ObservedObject var page: AutopilotPageState
    let need: AutopilotNeed
    let actions: AutopilotActions
    var marked = false
    /// The card this is drawn in needs no button that opens it.
    var inside = ""

    var body: some View {
        let first = actions.verb(need, marked: marked)
        let opens = AutopilotRules.press(need.kind) == .openCard
        let elsewhere = !need.cardId.isEmpty && need.cardId != inside
        LookCard(needsYou: true) {
            VStack(alignment: .leading, spacing: 8) {
                Text(need.words)
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                WrapRow(spacing: 8) {
                    if let verb = first.verb, !opens || elsewhere {
                        LookVerbButton(verb: verb)
                            .disabled(first.press.map(page.busy) ?? false)
                            .fixedSize()
                    }
                    if !opens, elsewhere {
                        LookVerbButton(verb: actions.openVerb(need.buttonTitle, need.cardId))
                            .fixedSize()
                    }
                }
                if let press = first.press { AutopilotPressWords(page: page, press: press) }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

// MARK: - Readings

/// A standing loop's number, its limit and its daily readings, newest first.
private struct AutopilotReadings: View {
    @ObservedObject var page: AutopilotPageState
    let loop: AutopilotLoop
    let actions: AutopilotActions
    /// The renewal stands here when no need above offers it.
    let renews: Bool

    var body: some View {
        LookCard {
            VStack(alignment: .leading, spacing: 6) {
                AutopilotHead(words: "Readings", count: loop.readings.count)
                if !loop.numberWords.isEmpty { line("Keeps " + loop.numberWords) }
                Text("\(loop.unitWords.isEmpty ? "Number" : loop.unitWords): \(loop.latestWords) · keep at most \(loop.bound)")
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                line("\(loop.open) of \(loop.cap) cards open")
                if !loop.renewsWords.isEmpty {
                    Text(loop.renewsWords)
                        .lookFont(.detail)
                        .foregroundStyle(loop.lapsed ? Look.warning : Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if loop.readings.isEmpty {
                    line("No reading yet. Dark Army takes one with the daily analytics review.")
                }
                ForEach(Array(loop.readings.enumerated()), id: \.offset) { _, reading in
                    HStack(spacing: 10) {
                        Text(reading.dayWords)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .frame(width: 70, alignment: .leading)
                        Text("\(reading.value)")
                            .lookFont(.body, .semibold)
                            .monospacedDigit()
                            .foregroundStyle(Look.text)
                            .frame(width: 44, alignment: .trailing)
                        LookTag(words: reading.inLine ? "In line" : "Over",
                                tone: reading.inLine ? .good : .warning)
                    }
                    .accessibilityElement(children: .combine)
                }
                if renews {
                    let press = AutopilotPageState.renewID(page.selected)
                    if loop.renewOffered {
                        LookVerbButton(verb: actions.renewVerb(marked: false))
                            .disabled(page.busy(press))
                            .fixedSize()
                    }
                    AutopilotPressWords(page: page, press: press)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func line(_ words: String) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
    }
}

// MARK: - Steps

private struct AutopilotSteps: View {
    @ObservedObject var page: AutopilotPageState
    let detail: AutopilotDetail
    let client: DaemonClient
    let openCard: (String) -> Void

    var body: some View {
        // `GoalMap` alone says where a step stands; a replaced one is no stop.
        let stops = Dictionary(GoalMap.stops(detail.cards).map { ($0.id, $0) },
                               uniquingKeysWith: { first, _ in first })
        LookCard {
            VStack(alignment: .leading, spacing: 4) {
                AutopilotHead(words: "Steps", count: stops.count)
                if detail.cards.isEmpty {
                    Text("The pilot has not filed any steps yet.")
                        .lookFont(.body)
                        .foregroundStyle(Look.muted)
                }
                ForEach(detail.cards) { row in
                    AutopilotStepRow(row: row, stop: stops[row.id], face: face(row),
                                     open: page.openSteps.contains(row.id),
                                     openCard: { openCard(row.cardId) },
                                     fold: {
                                         if page.openSteps.remove(row.id) == nil {
                                             page.openSteps.insert(row.id)
                                         }
                                     })
                }
                if detail.cardsHidden > 0 {
                    Text("\(detail.cardsHidden) more not shown")
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    /// Who is on a step that is being built.
    private func face(_ row: AutopilotCardRow) -> String {
        guard row.chip == "building",
              let session = client.snapshot.board.cards.first(where: { $0.id == row.cardId })?.sessionId,
              let agent = client.snapshot.agents.row(session: session)?.0 else { return "" }
        return Cast.character(for: agent)
    }
}

private struct AutopilotStepRow: View {
    let row: AutopilotCardRow
    let stop: GoalMap.Stop?
    let face: String
    let open: Bool
    let openCard: () -> Void
    let fold: () -> Void

    private var more: Bool {
        !(row.verdict + row.door + row.risk + row.recap + row.note).isEmpty
    }

    private var words: String {
        AutopilotRules.stepWords(row, stop: stop?.words)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .top, spacing: 4) {
                Button { if !row.cardId.isEmpty { openCard() } } label: {
                    HStack(alignment: .top, spacing: 8) {
                        if face.isEmpty {
                            GoalStopDot(mark: stop?.mark, size: 16)
                        } else {
                            LookFace(slug: face, state: .working, size: 18)
                        }
                        VStack(alignment: .leading, spacing: 1) {
                            // A routed step's own words say its number.
                            Text((row.step > 0 ? "" : "\(row.number). ")
                                 + (row.title.isEmpty ? "A step" : row.title))
                                .lookFont(.body)
                                .foregroundStyle(stop == nil ? Look.muted : Look.text)
                                .multilineTextAlignment(.leading)
                                .fixedSize(horizontal: false, vertical: true)
                            if !words.isEmpty {
                                Text(words)
                                    .lookFont(.detail)
                                    .foregroundStyle(stop?.mark == .held || row.attention
                                                     ? Look.warning : Look.muted)
                                    .multilineTextAlignment(.leading)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                        Spacer(minLength: 0)
                    }
                    .padding(6)
                }
                .buttonStyle(LookBareStyle(shape: LibraryRowShape.shape))
                .accessibilityElement(children: .combine)
                .accessibilityHint("Opens the card")
                if more {
                    Button(action: fold) {
                        Image(systemName: open ? "chevron.down" : "chevron.right")
                            .foregroundStyle(Look.muted)
                            .frame(width: Look.Size.control, height: Look.Size.control)
                    }
                    .buttonStyle(LookBareStyle(shape: LibraryRowShape.shape))
                    .accessibilityLabel("Review and recap of \(row.title)")
                    .accessibilityValue(open ? "shown" : "hidden")
                }
            }
            if open, more { facts.padding(.leading, 30).padding(.bottom, 6) }
        }
    }

    private var facts: some View {
        VStack(alignment: .leading, spacing: 4) {
            if !row.verdict.isEmpty || !row.door.isEmpty {
                WrapRow(spacing: 6) {
                    if !row.verdict.isEmpty {
                        LookTag(words: "Review: " + row.verdict,
                                tone: row.verdict == "SHIP" ? .good : .failed)
                    }
                    if !row.door.isEmpty {
                        LookTag(words: row.door, tone: row.door == "one-way" ? .warning : .plain)
                    }
                }
            }
            fact("Risk", row.risk)
            fact("What it did", row.recap)
            fact("Note", row.note)
        }
    }

    @ViewBuilder
    private func fact(_ name: String, _ words: String) -> some View {
        if !words.isEmpty {
            Text("\(name): \(words)")
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

// MARK: - Trouble and Charter

private struct AutopilotTroubleCard: View {
    @ObservedObject var page: AutopilotPageState
    let items: [AutopilotTrouble]
    let actions: AutopilotActions
    /// Fix with an agent stands here when no need above offers it.
    let fixes: Bool

    var body: some View {
        LookCard {
            VStack(alignment: .leading, spacing: 8) {
                AutopilotHead(words: "Trouble", count: items.filter { $0.severity != "note" }.count)
                if items.isEmpty {
                    Text("No trouble so far.").lookFont(.body).foregroundStyle(Look.muted)
                }
                ForEach(items) { row($0) }
                if !items.isEmpty, fixes {
                    let press = AutopilotPageState.fixID(page.selected)
                    LookVerbButton(verb: actions.fixVerb(marked: false))
                        .disabled(page.busy(press))
                        .fixedSize()
                    AutopilotPressWords(page: page, press: press)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func row(_ item: AutopilotTrouble) -> some View {
        HStack(alignment: .top, spacing: 10) {
            VStack(alignment: .leading, spacing: 1) {
                Text(item.words)
                    .lookFont(.body)
                    .foregroundStyle(item.severity == "note" ? Look.muted : Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                Text([item.whenWords,
                      (item.heldMinutes ?? 0) > 0 ? "held the goal up about \(item.heldMinutes ?? 0) min" : ""]
                    .filter { !$0.isEmpty }.joined(separator: " · "))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 8)
            if !item.cardId.isEmpty {
                LookVerbButton(verb: LookVerb(id: "open", title: "Open card", role: .quiet) {
                    actions.openCard(item.cardId)
                }, size: .small).fixedSize()
            }
        }
    }
}

private struct AutopilotCharterCard: View {
    let charter: AutopilotCharter

    var body: some View {
        LookCard {
            VStack(alignment: .leading, spacing: 6) {
                AutopilotHead(words: "Charter")
                if charter.outcomes.isEmpty, charter.next.isEmpty {
                    Text("The charter could not be read.")
                        .lookFont(.body)
                        .foregroundStyle(Look.muted)
                }
                if !charter.outcomes.isEmpty { GoalOutcomes(outcomes: charter.outcomes) }
                if !charter.next.isEmpty {
                    LibraryGroupHead(words: "Next")
                    ForEach(Array(charter.next.enumerated()), id: \.offset) { _, line in
                        Text(line)
                            .lookFont(.body)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// *Done when*: each outcome with whether it is met.
struct GoalOutcomes: View {
    let outcomes: [AutopilotOutcome]

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            LibraryGroupHead(words: "Done when")
            ForEach(outcomes) { outcome in
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Image(systemName: outcome.met == true ? "checkmark.circle.fill" : "circle")
                        .foregroundStyle(outcome.met == true ? Look.accent : Look.subtle)
                        .accessibilityLabel(outcome.met == true ? "Met" : "Open")
                    Text(outcome.words)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .lookFont(.body)
                .accessibilityElement(children: .combine)
            }
        }
    }
}
