import SwiftUI

/// A goal card's mission map (19 Dec 2026) — drawn where any other card
/// draws its five-stage journey (the detail pane's Summary, the card
/// window), because Idea → Plan → Build → Check → Done says nothing about a
/// goal that runs a whole route of cards. It shows the goal's state and
/// progress, the route as a line of numbered stops, what runs now, what was
/// done and what is ahead, and the charter's *Done when* outcomes.
///
/// Everything is the Autopilot page's read (`GET /api/autopilot?goal=`,
/// `autopilot_view.py`); `GoalMap` only sorts it. Re-read every
/// `GoalMap.pollSeconds` while on screen, since a running goal moves while
/// nobody watches. The phone's twin is `GoalMissionTile`.
struct GoalMissionBand: View {
    let client: DaemonClient
    let card: BoardCard

    @State private var page = AutopilotPage()
    @State private var pageGoal = ""
    @State private var loaded = false

    /// How many done and ahead stops a column lists before "+ n more".
    static let columnLimit = 5

    var body: some View {
        let detail = pageGoal == card.id ? page.detail : AutopilotDetail()
        let stops = GoalMap.stops(detail.cards)
        VStack(alignment: .leading, spacing: 12) {
            header(detail, stops: stops)
            if !loaded || pageGoal != card.id {
                Text("Reading the goal's route…")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
            } else if !page.available {
                Text(page.reason.isEmpty ? "Dark Army could not read this goal." : page.reason)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
            } else if stops.isEmpty {
                Text("No steps filed yet. The pilot reads the charter and files the whole route first; the map fills in as it does.")
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                GoalRouteLine(stops: stops)
                needs(detail)
                nowRow(stops)
                HStack(alignment: .top, spacing: 18) {
                    column("Done", GoalMap.tail(GoalMap.done(stops), limit: Self.columnLimit),
                           empty: "Nothing merged yet.", hiddenWords: "earlier")
                    column("Ahead", GoalMap.head(GoalMap.ahead(stops), limit: Self.columnLimit),
                           empty: "Nothing left to start.", hiddenWords: "more")
                    outcomes(detail.charter)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .task(id: card.id) { await keepReading(card.id) }
    }

    // MARK: reading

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

    // MARK: parts

    private func header(_ detail: AutopilotDetail, stops: [GoalMap.Stop]) -> some View {
        let h = detail.header
        let done = GoalMap.done(stops).count
        let facts = [h.daysWords, h.deadlineWords, h.budgetWords].filter { !$0.isEmpty }
        return VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Text("MISSION")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                AutopilotChip(words: h.stateWords, tone: AutopilotTone.state(h.state))
                if !stops.isEmpty {
                    Text("\(done) of \(stops.count) steps done")
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.text)
                    let place = GoalMap.place(stops)
                    if !place.isEmpty {
                        Text("· now at \(place.lowercased())")
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.faint)
                    }
                }
                Spacer(minLength: 8)
                if !facts.isEmpty {
                    Text(facts.joined(separator: " · "))
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                        .lineLimit(1)
                        .truncationMode(.tail)
                }
            }
            if !stops.isEmpty {
                AutopilotBar(fraction: AutopilotProgress.fraction(done: done, total: stops.count),
                             tone: AutopilotTone.state(h.state), height: 4)
            }
            if !h.goalLine.isEmpty {
                Text(h.goalLine)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    @ViewBuilder private func needs(_ detail: AutopilotDetail) -> some View {
        if let first = detail.needsYou.first {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("NEEDS YOU")
                    .font(Theme.mono(10, weight: .semibold))
                    .foregroundStyle(Theme.amber)
                Text(first.words)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
                if detail.needsYou.count > 1 {
                    Text("+ \(detail.needsYou.count - 1) more on the Autopilot page")
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                }
            }
            .padding(8)
            .frame(maxWidth: .infinity, alignment: .leading)
            .overlay(Rectangle().strokeBorder(Theme.amber.opacity(0.6), lineWidth: 1))
        }
    }

    @ViewBuilder private func nowRow(_ stops: [GoalMap.Stop]) -> some View {
        let running = GoalMap.now(stops) + GoalMap.held(stops)
        let rows = running.isEmpty ? Array(GoalMap.ahead(stops).prefix(1)) : running
        if !rows.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text(running.isEmpty ? "UP NEXT" : "NOW")
                    .font(Theme.mono(10, weight: .semibold))
                    .foregroundStyle(Theme.faint)
                ForEach(rows) { stop in
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        GoalStopDot(stop: stop, size: 16)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(stop.title)
                                .font(Theme.Text.body.prose(.semibold))
                                .foregroundStyle(Theme.text)
                                .fixedSize(horizontal: false, vertical: true)
                            Text([stop.words, stop.figures].filter { !$0.isEmpty }
                                    .joined(separator: " · "))
                                .font(Theme.mono(10))
                                .foregroundStyle(stop.mark == .held ? Theme.amber : Theme.faint)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
            }
            .padding(10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.well)
            .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
        }
    }

    private func column(_ title: String, _ list: (shown: [GoalMap.Stop], hidden: Int),
                        empty: String, hiddenWords: String) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(title.uppercased())
                .font(Theme.mono(10, weight: .semibold))
                .foregroundStyle(Theme.faint)
            if list.shown.isEmpty {
                Text(empty)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
            }
            if title == "Done", list.hidden > 0 {
                Text("+ \(list.hidden) \(hiddenWords)")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
            }
            ForEach(list.shown) { stop in
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    GoalStopDot(stop: stop, size: 12)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(stop.title)
                            .font(Theme.mono(11))
                            .foregroundStyle(stop.mark == .done ? Theme.dim : Theme.text)
                            .lineLimit(2)
                        if stop.mark == .done, !stop.recap.isEmpty {
                            Text(stop.recap)
                                .font(Theme.mono(10))
                                .foregroundStyle(Theme.faint)
                                .lineLimit(2)
                        } else if stop.mark == .next {
                            Text("up next")
                                .font(Theme.mono(10))
                                .foregroundStyle(Theme.phosphor)
                        }
                    }
                }
                .accessibilityElement(children: .combine)
                .accessibilityLabel("\(stop.title), \(stop.words)")
            }
            if title != "Done", list.hidden > 0 {
                Text("+ \(list.hidden) \(hiddenWords)")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
            }
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }

    @ViewBuilder private func outcomes(_ charter: AutopilotCharter) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text("DONE WHEN")
                .font(Theme.mono(10, weight: .semibold))
                .foregroundStyle(Theme.faint)
            if charter.outcomes.isEmpty {
                Text("The charter names no outcomes.")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
            }
            ForEach(charter.outcomes) { outcome in
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(outcome.met == true ? "✓" : "○")
                        .font(Theme.mono(11, weight: .semibold))
                        .foregroundStyle(outcome.met == true ? Theme.phosphor : Theme.faint)
                        .accessibilityLabel(outcome.met == true ? "met" : "open")
                    Text(outcome.words)
                        .font(Theme.mono(11))
                        .foregroundStyle(outcome.met == true ? Theme.dim : Theme.text)
                        .lineLimit(3)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }
}

/// The route as one line of numbered stops: filled when done, a bright ring
/// on the running step, an outlined accent on the next, amber where held and
/// faint ahead. Scrolls sideways on a long route.
struct GoalRouteLine: View {
    let stops: [GoalMap.Stop]

    var body: some View {
        ScrollViewReader { reader in
            ScrollView(.horizontal, showsIndicators: stops.count > 14) {
                HStack(spacing: 0) {
                    ForEach(Array(stops.enumerated()), id: \.element.id) { index, stop in
                        if index > 0 {
                            Rectangle()
                                .fill(stops[index - 1].mark == .done ? Theme.phosphor : Theme.control)
                                .frame(width: 22, height: 2)
                        }
                        GoalStopDot(stop: stop, size: 20, numbered: true)
                            .id(stop.id)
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

/// One stop's mark, by where it stands.
struct GoalStopDot: View {
    let stop: GoalMap.Stop
    var size: CGFloat = 14
    var numbered = false

    static func color(_ mark: GoalMap.Mark) -> Color {
        switch mark {
        case .done: return Theme.phosphor
        case .now: return Theme.phosphorBright
        case .next: return Theme.phosphor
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
