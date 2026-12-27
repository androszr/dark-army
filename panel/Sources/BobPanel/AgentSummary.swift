import SwiftUI

/// What an agent said last and the report under it: which words, from which
/// field. Pure, so the two rules are testable.
enum AgentSaid {
    /// The heading `WORK_REPORT_HINT` dictates, and the daemon slices on.
    static let reportHeading = WorkReport.reportHeading

    static func latest(_ agent: Agent) -> String {
        agent.lastSummary.isEmpty ? agent.lastText : agent.lastSummary
    }

    /// The latest words as they are drawn: unchanged, unless the report is
    /// drawn as labelled sections; then a message that *is* the report keeps
    /// only the prose before its heading, so it is never on screen twice.
    static func latestToShow(latest: String, labelled: Bool) -> String {
        labelled ? WorkReport.prose(before: latest) : latest
    }

    /// The report to draw beneath the latest words, or "" for none: an absent
    /// report draws nothing, and a report the latest message *is* is never
    /// drawn twice.
    static func reportToShow(latest: String, report: String) -> String {
        let trimmed = report.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty || latest.contains(reportHeading) { return "" }
        return trimmed
    }

    /// Nothing said, no report and no review: the page says so in words.
    static func isEmpty(_ agent: Agent) -> Bool {
        latest(agent).isEmpty && agent.reviewReports.isEmpty
            && agent.lastReport.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// The line over the words of an agent that is gone.
    static func ending(name: String, category: Category, tabGone: Bool) -> String {
        let last = "This is the last thing \(name) said."
        if tabGone { return "The terminal tab closed. " + last }
        return category == .finished || category == .abandoned
            ? "The session ended. " + last : ""
    }
}

/// The newest steps of one session, read from its journal when the page opens
/// and when its tool or state changes; no clock of its own.
struct AgentRecent: Equatable {
    struct Step: Equatable, Identifiable {
        let id: Int
        let words: String
        let at: Double
    }

    enum Read: Equatable { case reading, unreadable, read }

    var read: Read = .reading
    var steps: [Step] = []
    /// When it last said something, 0 unknown.
    var saidAt: Double = 0

    static let limit = 5
    /// How far back the journal's tail is asked for.
    static let tail = 60

    static func of(_ turns: [CommChat.Turn]) -> AgentRecent {
        let sorted = turns.sorted { $0.seq > $1.seq }
        return AgentRecent(
            read: .read,
            steps: sorted.filter { $0.kind == "tool" }.prefix(limit).map {
                Step(id: $0.seq,
                     words: CommChat.stepWords(
                        tool: $0.tool, brief: CommChat.named($0.brief, names: $0.names)),
                     at: $0.ts)
            },
            saidAt: sorted.first { $0.kind == "agent" }?.ts ?? 0)
    }

    @MainActor
    static func load(_ session: String, client: DaemonClient) async -> AgentRecent {
        guard var page = await client.conversationPage(session: session, since: 0, key: ""),
              page.available else { return AgentRecent(read: .unreadable) }
        if page.end > page.nextSeq,
           let tail = await client.conversationPage(
               session: session, since: max(0, page.end - Self.tail), key: page.key),
           tail.available {
            page = tail
        }
        return of(page.turns)
    }

    static func time(_ at: Double) -> String {
        at > 0 ? Date(timeIntervalSince1970: at).formatted(date: .omitted, time: .shortened) : ""
    }
}

/// An agent's page on Summary: its question, what it said last and its recent
/// steps at the left; progress, this session and who it works with at the
/// right; its verbs under both. One column under `twoColumnsFrom`.
struct AgentSummary<Rails: View>: View {
    static var twoColumnsFrom: CGFloat { 900 }

    let agent: Agent
    let category: Category
    /// The notification, where it says something of its own.
    let notice: Notification?
    let prompt: PermissionPrompt?
    let ask: Ask?
    let estimate: RunEstimate.Estimate?
    let actions: RowActions
    let client: DaemonClient
    let carded: Bool
    let readable: Bool
    var askTakesKeys = false
    var uncheckedFlagged = false
    var onOpenCheck: (() -> Void)?
    var onTab: (DetailTab) -> Void = { _ in }
    var onJump: (() -> Void)?
    var onReplyFocus: (Bool) -> Void = { _ in }
    var onAskHold: (Bool) -> Void = { _ in }
    var onSession: (String, String, String) -> Void = { _, _, _ in }
    var onCard: (BoardCard) -> Void = { _ in }
    @ViewBuilder let rails: () -> Rails

    @State private var recent = AgentRecent()
    @State private var wide = false

    private var name: String { AgentPaneBar.name(agent) }

    /// The reply field stands only where nothing else takes the words: no
    /// permission is up, and an open question is either answered with named
    /// choices, asks for words, or cannot be typed at from here.
    static func showsReply(agent: Agent, category: Category, prompt: PermissionPrompt?,
                           ask: Ask?) -> Bool {
        guard prompt == nil, category == .waiting || category == .sleeping, agent.channel
        else { return false }
        guard let ask else { return true }
        if ask.isChoices { return true }
        switch ask.shape {
        case .row, .readOnly: return true
        default: return false
        }
    }

    var body: some View {
        let columns = wide
            ? AnyLayout(HStackLayout(alignment: .top, spacing: Look.Size.gap))
            : AnyLayout(VStackLayout(alignment: .leading, spacing: Look.Size.gap))
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                // One layout that turns, never two trees: the reply keeps its
                // words when the window is resized.
                columns {
                    VStack(alignment: .leading, spacing: Look.Size.gap) { left }
                        .frame(maxWidth: .infinity, alignment: .leading)
                    VStack(alignment: .leading, spacing: Look.Size.gap) { right }
                        .frame(maxWidth: wide ? 380 : .infinity, alignment: .leading)
                }
                if let queue = agent.messageQueue, !queue.items.isEmpty {
                    LookCard { MessageQueueBand(queue: queue) }
                }
                if AgentVerbBars.any(agent: agent, category: category, prompt: prompt,
                                     client: client) {
                    LookCard {
                        AgentVerbBars(agent: agent, category: category, prompt: prompt,
                                      actions: actions, client: client, place: .page)
                            .equatable()
                    }
                }
            }
            .padding(Look.Size.edge)
        }
        .onGeometryChange(for: Bool.self) { $0.size.width >= Self.twoColumnsFrom }
            action: { wide = $0 }
        .task(id: "\(agent.sessionId)|\(category.rawValue)|\(agent.currentTool)") {
            guard readable else { return }
            let next = await AgentRecent.load(agent.sessionId, client: client)
            if !Task.isCancelled, next != recent { recent = next }
        }
    }

    // MARK: - left

    @ViewBuilder
    private var left: some View {
        asked
        if Self.showsReply(agent: agent, category: category, prompt: prompt, ask: ask) {
            ReplyBar(agent: replying, actions: actions, client: client,
                     bar: client.answerBars, onFocusChange: onReplyFocus)
                .equatable()
        }
        said
        steps
    }

    /// The named choices are the ask's own buttons.
    private var replying: Agent {
        var row = agent
        if ask?.isChoices == true { row.replyOptions = [] }
        return row
    }

    @ViewBuilder
    private var asked: some View {
        if let ask {
            LookCard(needsYou: !ask.isChoices) {
                VStack(alignment: .leading, spacing: 8) {
                    AgentAskView(ask: ask, from: .agent,
                                 parts: AgentAskView.parts(of: agent, ask: ask),
                                 keyboard: true, jump: onJump, wantsKeys: askTakesKeys,
                                 onHold: onAskHold, onField: onReplyFocus)
                        .equatable()
                    AgentAskNotes(agent: agent, ask: ask, prompt: prompt)
                }
            }
            .id("\(ask.id)|\(ask.proof)")
        } else if let notice, !notice.isGenericWait, !notice.message.isEmpty {
            LookCard(needsYou: true) {
                VStack(alignment: .leading, spacing: 8) {
                    MemoizedCodexOutput(source: notice.message).equatable()
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    AgentAskNotes(agent: agent, ask: nil, prompt: prompt)
                }
            }
        } else if !AgentAskNotes.lines(agent: agent, ask: nil, permission: false).isEmpty {
            LookCard { AgentAskNotes(agent: agent, ask: nil, prompt: prompt) }
        }
    }

    private var said: some View {
        AgentPart(title: "What \(name) said last", corner: AgentRecent.time(recent.saidAt)) {
            let ending = AgentSaid.ending(name: name, category: category,
                                          tabGone: agent.tabGone)
            if AgentSaid.isEmpty(agent) {
                quiet("Nothing said yet")
            } else {
                if !ending.isEmpty { quiet(ending) }
                let latest = AgentSaid.latestToShow(
                    latest: AgentSaid.latest(agent),
                    labelled: agent.workReport?.labelled == true)
                if !latest.isEmpty { prose(latest) }
                report
                ForEach(Array(agent.reviewReports.enumerated()), id: \.offset) { _, report in
                    Text(report.label)
                        .lookFont(.body, .semibold)
                        .foregroundStyle(Look.text)
                    MemoizedCodexOutput(source: report.text, truncated: report.truncated)
                        .equatable()
                }
                if agent.reviewReportsOmitted > 0 {
                    quiet("\(agent.reviewReportsOmitted) older reviews omitted")
                }
            }
        }
    }

    @ViewBuilder
    private var report: some View {
        let words = AgentSaid.reportToShow(latest: AgentSaid.latest(agent),
                                           report: agent.lastReport)
        if let parsed = agent.workReport, parsed.labelled,
           !agent.lastReport.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            WorkReportBlock(parsed: parsed, flagged: uncheckedFlagged, onOpenCheck: onOpenCheck)
        } else if !words.isEmpty {
            Text("Work done")
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.muted)
            prose(words)
        }
    }

    private func prose(_ words: String) -> some View {
        MarkdownText(source: words, base: LookType.body.size)
            .equatable()
            .foregroundStyle(Look.text)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func quiet(_ words: String) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder
    private var steps: some View {
        if readable, recent.read != .unreadable {
            AgentPart(title: "Recent steps", corner: recent.steps.isEmpty ? "" : "newest first") {
                if recent.read == .reading {
                    LookLoading("Reading its steps")
                } else if recent.steps.isEmpty {
                    quiet("No steps yet")
                }
                ForEach(recent.steps) { step in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(step.words)
                            .lookFont(.detail)
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        Text(AgentRecent.time(step.at))
                            .lookFont(.fine)
                            .monospacedDigit()
                            .foregroundStyle(Look.muted)
                    }
                    .accessibilityElement(children: .combine)
                }
                LookVerbButton(verb: LookVerb(
                    id: "chat", title: "Open the chat", role: .plain,
                    key: AgentPaneBar.shortcut(.chat), action: { onTab(.chat) }))
            }
        }
    }

    // MARK: - right

    @ViewBuilder
    private var right: some View {
        AgentPart(title: "Progress") {
            AgentProgressBand(agent: agent, category: category, estimate: estimate,
                              asOf: client.snapshot.agentsStamp, ticking: client.visible,
                              onHelpers: carded ? { onTab(.card) } : nil, rail: rails)
        }
        AgentPart(title: "This session") {
            AgentSessionFacts(agent: agent, category: category,
                              asOf: client.snapshot.agentsStamp, ticking: client.visible)
        }
        AgentPart(title: "Works with") {
            AgentWorksWith(client: client, name: name,
                           focus: .session(provider: agent.provider, id: agent.sessionId),
                           onSession: onSession, onCard: onCard)
        }
    }
}

/// One solid card of an agent's page: its title, a quiet word at its corner.
struct AgentPart<Content: View>: View {
    let title: String
    var corner = ""
    @ViewBuilder let content: () -> Content

    var body: some View {
        LookCard {
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(title)
                        .lookFont(.body, .semibold)
                        .foregroundStyle(Look.text)
                        .accessibilityAddTraits(.isHeader)
                    Spacer(minLength: 0)
                    if !corner.isEmpty {
                        Text(corner).lookFont(.fine).foregroundStyle(Look.muted)
                    }
                }
                content()
            }
        }
    }
}

/// One figure under its plain word.
struct AgentFigure: View {
    let tile: AgentFacts.Tile

    /// The figures' plain words; an id without one keeps its own label.
    static let words = [
        "ctx": "Context used", "cost": "Cost so far", "elapsed": "Running for",
        "waiting": "Waiting for you", "model": "Model", "output": "Written",
        "lines": "Lines changed", "tools": "Tool calls", "files": "Files changed",
        "time": "Working time", "attempts": "Attempts", "assistant": "Assistant",
        "branch": "Branch",
    ]

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
        VStack(alignment: .leading, spacing: 2) {
            Text(Self.words[tile.id] ?? tile.label.capitalized)
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
            Text(tile.value)
                .lookFont(.body, .semibold)
                .monospacedDigit()
                .foregroundStyle(tile.alarming ? Look.warning : Look.text)
                .fixedSize(horizontal: false, vertical: true)
            if !tile.note.isEmpty {
                Text(tile.note)
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .padding(.horizontal, 10)
        .padding(.vertical, 7)
        .background(shape.fill(Look.raised))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(Self.words[tile.id] ?? tile.label) \(tile.value)"
                            + (tile.note.isEmpty ? "" : ", \(tile.note)"))
    }
}

/// Figures side by side, as many columns as the width holds.
struct AgentFigures: View {
    let tiles: [AgentFacts.Tile]

    var body: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 130), spacing: 8, alignment: .top)],
                  alignment: .leading, spacing: 8) {
            ForEach(tiles) { AgentFigure(tile: $0) }
        }
    }
}

/// *This session*: what it runs on, its figures, its branch, and where its
/// terminal is when Dark Army cannot raise it.
struct AgentSessionFacts: View {
    let agent: Agent
    let category: Category
    var asOf: Double = 0
    var ticking = true

    static func tiles(agent: Agent, category: Category, asOf: Double, now: Double)
        -> [AgentFacts.Tile] {
        let model = agent.stats.model ?? ""
        var out = [AgentFacts.Tile(id: "assistant", label: "ASSISTANT",
                                   value: ProviderMark.displayName(agent.provider),
                                   note: [model, agent.stats.effort].filter { !$0.isEmpty }
                                       .joined(separator: " · "))]
        out += AgentFacts.tiles(agent: agent, category: category, live: true,
                                asOf: asOf, now: now)
            .filter { AgentFacts.vitals.contains($0.id) && $0.id != "model" }
        if !agent.branch.isEmpty {
            out.append(AgentFacts.Tile(id: "branch", label: "BRANCH", value: agent.branch))
        }
        return out
    }

    /// Why there is no way to its terminal, or "".
    static func whereabouts(_ agent: Agent) -> String {
        let place = AgentPaneBar.whereabouts(agent)
        guard !agent.ownTerminal || agent.tabGone else { return "" }
        return !agent.canJump || place != .editor ? place.hint : ""
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if ticking {
                TimelineView(Clocks.SecondHand()) { context in
                    figures(context.date.timeIntervalSince1970)
                }
            } else {
                figures(Date().timeIntervalSince1970)
            }
            AgentModelLine(agent: agent)
            let place = Self.whereabouts(agent)
            if !place.isEmpty {
                Text(place)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func figures(_ now: Double) -> some View {
        AgentFigures(tiles: Self.tiles(agent: agent, category: category, asOf: asOf, now: now))
    }
}

/// Who this session works with, as faces and card chips: `CollaborationView`'s
/// own evidence, the addresses and counts left to the Card tab.
struct AgentWorksWith: View {
    @ObservedObject var client: DaemonClient
    let name: String
    let focus: CollaborationFocus
    var onSession: (String, String, String) -> Void = { _, _, _ in }
    var onCard: (BoardCard) -> Void = { _ in }
    @State private var note = ""

    static let limit = 8

    /// The others on the retained relations, each once, and the cards they
    /// and this session are on.
    static func others(_ focus: CollaborationFocus, in evidence: Collaboration)
        -> (agents: [CollaborationNode], cards: [CollaborationCard]) {
        let roots = focus.roots(in: evidence)
        var ids: [String] = []
        for edge in focus.edges(in: evidence) {
            for id in [edge.source, edge.target] where !roots.contains(id) && !ids.contains(id) {
                ids.append(id)
            }
        }
        let nodes = ids.compactMap { id in evidence.nodes.first { $0.id == id } }
        var cards: [CollaborationCard] = []
        for node in evidence.nodes.filter({ roots.contains($0.id) }) + nodes {
            for card in node.cards where !cards.contains(where: { $0.id == card.id }) {
                cards.append(card)
            }
        }
        return (nodes, cards)
    }

    static func opens(_ node: CollaborationNode) -> String {
        "Open \(node.label), \(node.stateLabel)"
    }

    static func opens(_ card: CollaborationCard) -> String { "Open card: \(card.title)" }

    /// What is said with nobody to show.
    static func alone(name: String, evidence: Collaboration?) -> String {
        guard let evidence, evidence.supported else {
            return "Dark Army is still reading this session."
        }
        return "\(name) has worked alone so far."
    }

    var body: some View {
        let evidence = client.snapshot.collaboration
        let with = Self.others(focus, in: evidence ?? Collaboration())
        VStack(alignment: .leading, spacing: 6) {
            if with.agents.isEmpty {
                quiet(Self.alone(name: name, evidence: evidence))
            }
            RoadWrap(spacing: 6) {
                ForEach(with.agents.prefix(Self.limit)) { node in
                    LookVerbButton(verb: LookVerb(
                        id: node.id, title: node.label, symbol: "person.fill", role: .plain,
                        spoken: Self.opens(node),
                        action: {
                            note = CollaborationControls.openAgent(
                                node.id, client: client, onSession: onSession) ?? ""
                        }), size: .small)
                }
                ForEach(with.cards.prefix(Self.limit), id: \.self) { link in
                    LookVerbButton(verb: LookVerb(
                        id: link.id, title: link.title, symbol: "rectangle.stack", role: .plain,
                        spoken: Self.opens(link),
                        action: {
                            note = CollaborationControls.openCard(
                                link, client: client, onCard: onCard) ?? ""
                        }), size: .small)
                }
            }
            let more = max(0, with.agents.count - Self.limit) + max(0, with.cards.count - Self.limit)
            if more > 0 { quiet("and \(more) more") }
            if !note.isEmpty { quiet(note) }
        }
    }

    private func quiet(_ words: String) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
    }
}
