import SwiftUI

/// Details: everything else about one agent, as one list. Its status, its
/// latest message, the run, where it is, where it came from, what waits to be
/// typed into it, its card's journey or goal page, and who it works with.
struct AgentFactsView: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    let agent: Agent
    let category: Category
    @ObservedObject var client: PhoneClient
    let card: BoardCard?
    /// The card's timeline, the fetch key it was read under and when.
    let report: CardTimelineReport?
    let heldKey: String
    let fetchedAt: Date
    let head: AgentSheetHead
    let menu: AgentMenu
    let back: () -> Void
    let openChat: () -> Void
    /// What the screen itself has to say.
    var note: String = ""
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        VStack(spacing: 0) {
            LookTopBar(lead: .back(back),
                       buttons: [LookBarButton(id: "more", symbol: "ellipsis",
                                               label: "More", menu: menu.flat)])
                .padding(.horizontal, Look.Size.edge)
                .padding(.top, 8)
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    head
                    AgentVerbLines(agent: agent, client: client, note: note)
                    rest
                }
                .padding(.horizontal, Look.Size.edge)
                .padding(.vertical, 12)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .scrollDismissesKeyboard(.interactively)
            .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
            DecryptButton("Chat", action: openChat)
                .buttonStyle(.look(.main, wide: true))
                .padding(.horizontal, Look.Size.edge)
                .padding(.vertical, 8)
        }
    }

    private var nickname: String {
        agent.nickname.isEmpty ? String(agent.sessionId.prefix(8)) : agent.nickname
    }

    /// The character's one line, under the origin lines. Empty for a nickname
    /// off the roster.
    private var quote: String {
        CastQuotes.line(forNickname: agent.nickname)
    }

    static let quoteSize: CGFloat = 10
    static let quoteMinScale: CGFloat = 0.7

    @ViewBuilder private var rest: some View {
        PhoneDetailsSection(title: AgentSheetLead.DetailsSection.status.title) {
            Text(PhoneAgentFacts.head(agent: agent, category: category))
                .lookFont(.body)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
        }
        PhoneDetailsSection(title: AgentSheetLead.DetailsSection.latest.title, boxed: false) {
            body(for: agent)
        }
        PhoneDetailsSection(title: AgentSheetLead.DetailsSection.run.title) {
            ForEach(runFacts, id: \.self) { fact in
                PhoneFactRow(fact: fact, stacked: dynamicTypeSize.isAccessibilitySize)
            }
        }
        PhoneDetailsSection(title: AgentSheetLead.DetailsSection.place.title) {
            ForEach(placeFacts, id: \.self) { fact in
                PhoneFactRow(fact: fact, stacked: dynamicTypeSize.isAccessibilitySize)
            }
            elsewhereTerminal
        }
        if !agent.originLine.isEmpty || !agent.handoffLine.isEmpty
            || !agent.modelLine.isEmpty
            || !agent.areaLine.isEmpty || !quote.isEmpty {
            PhoneDetailsSection(title: AgentSheetLead.DetailsSection.origin.title) {
                originLead
                // Secondary and always one line: a size smaller than the facts,
                // shrinking to fit (the longest line is 52 characters, ~0.75 on a
                // 375pt phone) and truncating only below that floor.
                if !quote.isEmpty {
                    Text(quote)
                        .font(Theme.mono(Self.quoteSize))
                        .foregroundStyle(Look.muted)
                        .lineLimit(1)
                        .minimumScaleFactor(Self.quoteMinScale)
                        .truncationMode(.tail)
                }
            }
        }
        messageQueueBlock
        journey
        runRails
        PhoneDetailsSection(title: AgentSheetLead.DetailsSection.collaboration.title, boxed: false) {
            CollaborationView(client: client, focus: .session(provider: agent.provider, id: agent.sessionId))
        }
    }

    private var boardCard: BoardCard? { card }

    private var cardLine: String {
        AgentDetailView.cardLine(card: card, sessionId: agent.sessionId)
    }

    /// What waits to be typed into this agent and what Dark Army could not
    /// deliver: the Mac's own list (`message_queue`), every word composed there
    /// and drawn here verbatim and in full, with no verb and no clock. The
    /// colour is the only decision: amber for a not-delivered entry.
    @ViewBuilder private var messageQueueBlock: some View {
        if let queue = agent.messageQueue, !queue.items.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                Text(queue.headline)
                    .font(Theme.mono(12, weight: .medium))
                    .foregroundStyle(queue.hasUndelivered ? Theme.attention : Look.muted.adaptive)
                    .fixedSize(horizontal: false, vertical: true)
                ForEach(Array(queue.items.enumerated()), id: \.offset) { _, item in
                    VStack(alignment: .leading, spacing: 1) {
                        Text(item.label + " · " + item.status)
                            .font(Theme.mono(12))
                            .foregroundStyle(item.undelivered ? Theme.attention : Look.text.adaptive)
                            .fixedSize(horizontal: false, vertical: true)
                        if !item.excerpt.isEmpty {
                            Text(item.excerpt)
                                .font(Theme.prose(13))
                                .foregroundStyle(Look.muted)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        if !item.why.isEmpty {
                            Text(item.why)
                                .font(Theme.prose(12))
                                .foregroundStyle(Theme.attention)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
                if !queue.moreLine.isEmpty {
                    Text(queue.moreLine)
                        .font(Theme.mono(12))
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .phoneTile(edge: queue.hasUndelivered ? Theme.attention.opacity(0.7) : Theme.hair)
        }
    }

    /// The journey rail, on a session working (or planning) a card: five
    /// stages, where the card is now, and the Mac's open line under it.
    /// Drawn from the board card at once and timed once the card's
    /// timeline arrives; an older Mac without the timeline gets the rail
    /// with no times.
    @ViewBuilder private var journey: some View {
        if let card = boardCard, card.kind == "goal" {
            // A goal card's own page (`GoalPageBody`): what needs you, what
            // runs now, what is next and what was done.
            GoalPageBody(client: client, goalId: card.id, open: { id in
                guard let step = client.snapshot.board.cards.first(where: { $0.id == id })
                else { return false }
                sheets.show(.card(step))
                return true
            })
            .frame(maxWidth: .infinity, alignment: .leading)
        } else if let card = boardCard, !cardLine.isEmpty {
            let key = CardJourney.fetchKey(card)
            let current = heldKey == key ? report : nil
            TimelineView(.everyMinute) { context in
                JourneyRail(
                    steps: CardJourney.steps(card: card, report: report),
                    caption: current.flatMap { report in
                        report.generatedAt <= 0 ? nil : CardTimeline.openLine(
                            report,
                            now: report.generatedAt
                                + max(0, context.date.timeIntervalSince(fetchedAt)))
                    },
                    marks: CardJourney.checkMarks(report))
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .phoneTile()
        }
    }

    /// The rail of the run this session is doing, beside the journey and
    /// labelled by kind (`CardJourney.runRails`): its own card's — or the
    /// card a Review & merge helper was started for — else, for a deploy
    /// run's terminal (origin `review`, naming the run), the Deploy rail.
    @ViewBuilder private var runRails: some View {
        let board = client.snapshot.board
        let origin = agent.originBy.hasPrefix("card-") && !agent.originCard.isEmpty
            ? board.cards.first { $0.id == agent.originCard } : nil
        let rails: [CardJourney.RunRail] = {
            if let card = boardCard ?? origin {
                return CardJourney.runRails(
                    card: card,
                    planner: Specialists.parse(card.agentTrail).contains("bc-planner"),
                    report: report,
                    deploy: board.deploy)
            }
            if agent.originBy == "review",
               let rail = CardJourney.deployRail(runId: agent.originCard, deploy: board.deploy) {
                return [rail]
            }
            return []
        }()
        ForEach(rails) { rail in
            RunRailView(rail: rail)
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .phoneTile()
        }
    }

    /// Where this session came from, in the daemon's own words and never
    /// re-composed here — the Mac's panel draws the same string. Absent on a
    /// session the person started themselves. Wraps rather than clipping:
    /// the phone contract forbids clipping prose to a line count.
    @ViewBuilder private var originLead: some View {
        if !agent.modelLine.isEmpty {
            Text(agent.modelLine)
                .font(Theme.mono(11))
                .foregroundStyle(agent.modelOffPlan ? Theme.amber : Look.muted.adaptive)
                .frame(maxWidth: .infinity, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
        }
        if !agent.originLine.isEmpty {
            Text(agent.originLine)
                .font(Theme.mono(11))
                .foregroundStyle(Look.muted)
                .frame(maxWidth: .infinity, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
        }
        if !agent.handoffLine.isEmpty {
            Text(agent.handoffLine)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.phosphor)
                .frame(maxWidth: .infinity, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
        }
        if !agent.areaLine.isEmpty {
            Text(agent.areaLine).font(Theme.mono(11)).foregroundStyle(Look.muted)
                .frame(maxWidth: .infinity, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private var runFacts: [AgentSheetLead.DetailFact] {
        let isLive = category == .waiting || category == .running || category == .sleeping
        let helpers: String
        if isLive, agent.subagents > 0 {
            let names = agent.subagentRows.map(\.qualified).filter { !$0.isEmpty }
            helpers = AgentSheetLead.helpersValue(count: agent.subagents, names: names,
                                                  summary: agent.subagentSummary)
        } else {
            helpers = ""
        }
        return AgentSheetLead.facts([
            ("time", agent.stats.durationSeconds > 0
                ? AgentDetailView.elapsed(agent.stats.durationSeconds) : ""),
            ("cost", agent.metrics.costUsd.map { String(format: "$%.2f", $0) } ?? ""),
            ("context", agent.metrics.ctxUsedPct.map {
                AgentDetailView.contextLine(ctx: $0, trend: agent.trend) } ?? ""),
            ("tool", agent.currentTool),
            ("helpers", helpers),
        ])
    }

    private var placeFacts: [AgentSheetLead.DetailFact] {
        AgentSheetLead.facts([
            ("project", agent.project.isEmpty ? "—" : agent.project),
            ("branch", agent.branch),
            ("provider", agent.provider.isEmpty ? "—" : agent.provider),
            ("model", agent.stats.model),
            ("command", agent.name),
        ])
    }

    /// Where this session's terminal is, when the Mac does not host it.
    ///
    /// A session running in another app's terminal has no screen to stream, so
    /// this says so and says what the session is doing right now instead.
    /// There is no jump: raising a terminal window is a thing the Mac does,
    /// and the phone is not at the Mac.
    @ViewBuilder
    private var elsewhereTerminal: some View {
        if !agent.ownTerminal {
            let sentence = PhoneAgentFacts.happening(agent: agent, category: category)
            let whereabouts = TerminalWhereabouts.of(originBy: agent.originBy,
                                                     hosted: agent.ownTerminal,
                                                     tabGone: agent.tabGone,
                                                     terminalApp: agent.terminalApp)
            let footnote = whereabouts == .gone || whereabouts == .lost
                ? whereabouts.hint : "Its screen is on the Mac, not here."
            VStack(alignment: .leading, spacing: 4) {
                Text("terminal · \(whereabouts.label)")
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                Text(sentence)
                    .font(Theme.prose(15))
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                Text(footnote)
                    .font(Theme.prose(13))
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("Terminal \(whereabouts.label). \(sentence). \(footnote)")
        }
    }

    @ViewBuilder
    private func body(for agent: Agent) -> some View {
        let summary = agent.lastSummary.trimmingCharacters(in: .whitespacesAndNewlines)
        let text = agent.lastText.trimmingCharacters(in: .whitespacesAndNewlines)
        if !summary.isEmpty {
            Text(summary)
                .font(Theme.prose(17))
                .foregroundStyle(Look.text)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
            workReport(for: agent, latest: summary)
        } else if !text.isEmpty {
            // A message that *is* a labelled report keeps only the prose
            // before its heading; the sections below draw the rest.
            let shown = agent.workReport?.labelled == true
                ? WorkReport.prose(before: text) : text
            if !shown.isEmpty {
                MarkdownText(source: shown, base: 15)
                    .equatable()
                    .lineSpacing(4)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
            }
            workReport(for: agent, latest: text)
        } else {
            workReport(for: agent, latest: "")
            if agent.lastReport.trimmingCharacters(
                in: .whitespacesAndNewlines).isEmpty {
                Text("No message yet.")
                    .font(Theme.prose(15))
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// What the last finished piece of work actually was, under the words that
    /// came after it. The Mac's `StdoutPane.reportToShow` rule, said once here:
    /// nothing where there is no report, and never a second copy of a message
    /// that *is* the report. A report the Mac split into its labelled parts
    /// is drawn as those parts (`PhoneWorkReportBlock`) — the message above
    /// has already given up its copy, so it is drawn either way.
    @ViewBuilder
    private func workReport(for agent: Agent, latest: String) -> some View {
        let report = agent.lastReport.trimmingCharacters(
            in: .whitespacesAndNewlines)
        if let parsed = agent.workReport, parsed.labelled, !report.isEmpty {
            let flaggedCard = client.snapshot.board
                .manualCheckCard(forSession: agent.sessionId)
            PhoneWorkReportBlock(
                parsed: parsed, flagged: flaggedCard != nil,
                onOpenCheck: flaggedCard.map { c in { sheets.show(.card(c)) } })
        } else if !report.isEmpty, !latest.contains("## Work done") {
            VStack(alignment: .leading, spacing: 6) {
                Text("WORK DONE")
                    .font(Theme.Text.micro.mono(.semibold))
                    .tracking(0.8)
                    .foregroundStyle(Theme.phosphor)
                    .accessibilityAddTraits(.isHeader)
                MarkdownText(source: report, base: 13, mono: true)
                    .equatable()
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// One boxed group on the Details page: a small heading (none for the status
/// box), then the rows.
struct PhoneDetailsSection<Content: View>: View {
    let title: String
    var boxed: Bool = true
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !title.isEmpty {
                Text(title.capitalized)
                    .lookFont(.detail, .semibold)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
            }
            if boxed {
                LookCard {
                    VStack(alignment: .leading, spacing: 8) { content }
                }
            } else {
                VStack(alignment: .leading, spacing: 8) { content }
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// One labelled fact: a small grey label and its value. The label stacks
/// above the value at an accessibility text size, and its column is a
/// minimum width, never a fixed one, so nothing truncates.
struct PhoneFactRow: View {
    let fact: AgentSheetLead.DetailFact
    let stacked: Bool

    var body: some View {
        AdaptiveStack(stacked: stacked, spacing: 8, rowAlignment: .firstTextBaseline) {
            Text(fact.label.capitalized)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .frame(minWidth: 72, alignment: .leading)
            if fact.label == "provider", fact.value != "\u{2014}" {
                // The assistant's mark with its name spelled beside it.
                HStack(spacing: 6) {
                    PhoneProviderMark(provider: fact.value, size: 11)
                    words(PhoneProviderMark.label(for: fact.value))
                }
            } else {
                words(fact.value)
            }
        }
        .accessibilityElement(children: .combine)
    }

    private func words(_ value: String) -> some View {
        Text(value)
            .lookFont(.detail)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .textSelection(.enabled)
    }
}

/// The card's section card for the rails: the board tile's shape, `edge`
/// tinting the border.
extension View {
    func phoneTile(fill: Color = Theme.card, edge: Color = Theme.hair,
                   width: CGFloat = 1) -> some View {
        self
            .background(RoundedRectangle(cornerRadius: Theme.cardRadius).fill(fill))
            .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius)
                .strokeBorder(edge, lineWidth: width))
    }
}
