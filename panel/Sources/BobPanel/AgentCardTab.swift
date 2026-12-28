import SwiftUI

/// An agent's page on Card: where its card stands, the figures of its run,
/// who it works with and how the work got here. The plan and the history stay
/// in the card window.
struct AgentCardTab<Rails: View>: View {
    let agent: Agent
    let category: Category
    let card: BoardCard
    let ask: Ask?
    let client: DaemonClient
    var helperFocus = ""
    var onAnswer: () -> Void = {}
    var onShowCard: (() -> Void)?
    var onSession: (String, String, String) -> Void = { _, _, _ in }
    var onCard: (BoardCard) -> Void = { _ in }
    @ViewBuilder let rails: () -> Rails

    @State private var allFigures = false

    private var asOf: Double { client.snapshot.agentsStamp }

    /// Six at most, an absent one left out.
    static func figures(agent: Agent, category: Category, card: BoardCard) -> [AgentFacts.Tile] {
        let run = card.runFigures
        let live = AgentFacts.tiles(agent: agent, category: category, live: true)
        func own(_ id: String) -> AgentFacts.Tile? { live.first { $0.id == id } }
        var out: [AgentFacts.Tile] = []
        if let seconds = run?.activeSeconds {
            out.append(.init(id: "time", label: "TIME", value: RunFigures.duration(seconds)))
        }
        if let usd = run?.costUsd, run?.costCoverage != "unknown" {
            out.append(.init(id: "cost", label: "COST", value: RunFigures.money(usd)))
        } else if let tile = own("cost") {
            out.append(tile)
        }
        if let percent = run?.ctxPercent {
            out.append(.init(id: "ctx", label: "CONTEXT", value: "\(percent)%"))
        } else if let tile = own("ctx") {
            out.append(tile)
        }
        if let attempts = run?.attempts, attempts > 0 {
            out.append(.init(id: "attempts", label: "ATTEMPTS", value: "\(attempts)"))
        }
        out += ["tools", "files"].compactMap(own)
        return out
    }

    /// How the work got here, in the daemon's own sentences.
    static func trail(_ agent: Agent) -> [String] {
        [agent.originLine, agent.handoffLine, agent.areaLine].filter { !$0.isEmpty }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                if let ask, !ask.isChoices { asks(ask) }
                LookCard {
                    VStack(alignment: .leading, spacing: 10) {
                        CardBriefBand(card: card)
                        rails()
                        if let onShowCard {
                            HStack(spacing: 10) {
                                LookVerbButton(verb: LookVerb(
                                    id: "open_card", title: "Open card",
                                    role: ask == nil || ask?.isChoices == true ? .main : .outlined,
                                    action: onShowCard))
                                Text("The plan and the full history are in the card window.")
                                    .lookFont(.detail)
                                    .foregroundStyle(Look.muted)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                    }
                }
                if let queue = agent.messageQueue, !queue.items.isEmpty {
                    LookCard { MessageQueueBand(queue: queue) }
                }
                AgentPart(title: "Figures") {
                    AgentFigures(tiles: Self.figures(agent: agent, category: category, card: card))
                    LookVerbButton(verb: LookVerb(
                        id: "all_figures", title: allFigures ? "Fewer figures" : "All figures",
                        role: .plain, action: { allFigures.toggle() }))
                    if allFigures {
                        AgentFactsGrid(agent: agent, category: category, asOf: asOf,
                                       ticking: client.visible)
                    }
                }
                LookCard {
                    CollaborationView(client: client,
                                      focus: .session(provider: agent.provider,
                                                      id: agent.sessionId),
                                      helperFocus: helperFocus,
                                      onSession: onSession, onCard: onCard)
                }
                let trail = Self.trail(agent)
                if !trail.isEmpty || !agent.modelLine.isEmpty {
                    AgentPart(title: "How it got here") {
                        ForEach(trail, id: \.self) { line in
                            Text(line)
                                .lookFont(.detail)
                                .foregroundStyle(Look.text)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        AgentModelLine(agent: agent)
                    }
                }
            }
            .padding(Look.Size.edge)
        }
    }

    private func asks(_ ask: Ask) -> some View {
        let answers = "Answer \(ask.who)"
        return LookCard(needsYou: true) {
            HStack(spacing: 8) {
                Text(ask.permission == nil ? "\(ask.who) asks a question"
                     : "\(ask.who) asks for a permission")
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.text)
                    .frame(maxWidth: .infinity, alignment: .leading)
                LookVerbButton(verb: LookVerb(id: "answer", title: "Answer", role: .main,
                                              spoken: answers, action: onAnswer))
            }
        }
    }
}

/// What the card asks for: its column, title, summary, instructions and plan.
struct CardBriefBand: View {
    let card: BoardCard

    /// The lines under the title, in order, each a label and its text; empty
    /// fields are left out. Pure, so a test holds it.
    static func lines(_ card: BoardCard) -> [(String, String)] {
        func clean(_ s: String) -> String {
            s.trimmingCharacters(in: .whitespacesAndNewlines)
        }
        var out: [(String, String)] = []
        if !clean(card.summary).isEmpty { out.append(("summary", clean(card.summary))) }
        if !clean(card.prompt).isEmpty { out.append(("instructions", clean(card.prompt))) }
        if !clean(card.planPath).isEmpty {
            out.append(("plan", (clean(card.planPath) as NSString).lastPathComponent))
        }
        return out
    }

    private var column: String { BoardColumn(rawValue: card.column)?.title ?? card.column }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                LookTag(words: column)
                Text(card.project)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
            }
            Text(card.title)
                .lookFont(.lead)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            ForEach(Array(Self.lines(card).enumerated()), id: \.offset) { _, line in
                if line.0 == "summary" {
                    text(line.1)
                } else {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(line.0.capitalized)
                            .lookFont(.fine, .semibold)
                            .foregroundStyle(Look.muted)
                        text(line.1)
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func text(_ words: String) -> some View {
        Text(words)
            .lookFont(.body)
            .foregroundStyle(Look.text)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
    }
}
