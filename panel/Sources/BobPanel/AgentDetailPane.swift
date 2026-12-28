import SwiftUI

/// One agent's page (`docs/panel-window-contract.md`, *One agent, four
/// tabs*): Summary, Card, Chat and Terminal, each only where it applies, with
/// the agent's question first. Its name, state and tabs stand in the window's
/// toolbar (`PanelView.placeBar`), or in `AgentPaneRow` on top of the page
/// where the toolbar has no room or belongs to another page.
///
/// Each session reopens on the tab it was left on (`DetailMemory`, never
/// persisted). Leaving Terminal takes `TerminalPane` out of the hierarchy,
/// which is the stream's disconnect and the hand-back of the pty's width to
/// the phone; Chat reads the journal and never attaches it.
struct AgentDetailPane: View {
    let agent: Agent
    let category: Category
    let card: Notification?
    let prompt: PermissionPrompt?
    @ObservedObject var actions: RowActions
    @ObservedObject var client: DaemonClient
    /// Where each session was left. Handed in by `PanelView`, which keeps one
    /// for the Agents detail and one for the Terminals view; only this pane
    /// observes it.
    @ObservedObject var memory: DetailMemory
    var onJump: () -> Void = {}
    /// Reveal the board card this session is bound to. **Absent, not inert**:
    /// `nil` where the session is bound to no card.
    var onShowCard: (() -> Void)? = nil
    /// The **board** card this session is on. Not `card` above — that one is
    /// the notification.
    var boardCard: BoardCard? = nil
    /// The session's **own** card with a manual check due (never the bound-or-
    /// refining card above) and the press that opens its check.
    var manualCheckCard: BoardCard? = nil
    var onOpenManualCheck: (() -> Void)? = nil
    var onBack: () -> Void = {}
    /// Where `onBack` lands, for the back button's words.
    var backTitle = "Board"
    /// The window's toolbar is this page's own: it names the agent, and holds
    /// the tabs where it is wide enough (`DetailMemory.tabsInToolbar`).
    var toolbarOwned = false
    var collaborationHelper = ""
    var onCollaborationSession: (String, String, String) -> Void = { _, _, _ in }
    var onCollaborationCard: (BoardCard) -> Void = { _ in }
    var onReplyFocus: (Bool) -> Void = { _ in }
    var onInputFocus: (Bool) -> Void = { _ in }
    var onTerminalFocus: (Bool) -> Void = { _ in }
    /// The question on this page has the keyboard.
    var onAskHold: (Bool) -> Void = { _ in }
    /// Set while a Jump asked for this row's live screen: the pane opens on
    /// Terminal. A count, not a flag, so a second Jump after the person went
    /// to another tab switches again.
    var terminalRequest: Int? = nil

    /// The question the page opened on, or the person asked to answer: it is
    /// given the keyboard. One that arrives later never takes it.
    @State private var keysFor = ""
    /// The close question of an ended terminal, and what was said about it.
    @StateObject private var closeDesk = TerminalTabDesk()

    /// The tab drawn, derived from the session id on every pass and never
    /// copied into `@State`: a copy restored in an `onChange` would draw one
    /// frame of the new row on the old row's tab (and, on Terminal, attach
    /// its stream for that frame).
    private var tab: DetailTab {
        DetailTab.pane(hosted: agent.ownTerminal, tab: memory.place(for: agent.sessionId).tab,
                       carded: boardCard != nil, readable: AgentPaneBar.readable(agent))
    }

    private func show(_ tab: DetailTab) {
        // A tab chosen by hand is a gesture that may land on the chat's field
        // (`CommFocusRules`).
        CommFocusGesture.arm()
        memory.setTab(tab, for: agent.sessionId)
    }

    private var ask: Ask? { AskModel.ask(session: agent.sessionId, in: client.snapshot) }

    private static func key(_ ask: Ask) -> String { "\(ask.id)|\(ask.proof)" }

    private var estimate: RunEstimate.Estimate? { (boardCard ?? originCard)?.runEstimate }

    /// The way to a terminal Dark Army does not draw, where it can be raised.
    private var jump: (() -> Void)? {
        if agent.ownTerminal { return { show(.terminal) } }
        return agent.canJump ? onJump : nil
    }

    var body: some View {
        let tab = self.tab
        let ask = self.ask
        VStack(spacing: 0) {
            if !(toolbarOwned && memory.tabsInToolbar) {
                AgentPaneRow(agent: agent, category: category, card: boardCard,
                             estimate: estimate, asOf: client.snapshot.agentsStamp,
                             ticking: client.visible, titled: !toolbarOwned,
                             backTitle: backTitle,
                             tab: Binding(get: { tab }, set: { show($0) }),
                             onBack: onBack, onShowCard: onShowCard, onJump: onJump)
            }
            AgentRefusal(agent: agent, ask: ask, actions: actions)
                .padding(.horizontal, Look.Size.edge)
            if tab == .card || tab == .terminal {
                AgentVerbBars(agent: agent, category: category, prompt: prompt,
                              actions: actions, client: client, place: .armed)
                    .equatable()
            }
            switch tab {
            case .summary: summary(ask)
            case .card: cardPage(ask)
            case .chat: chat
            case .terminal: terminal
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
        .onAppear {
            applyTerminalRequest()
            PanelUsage.shared.detailTab(self.tab)
            offerKeys()
        }
        .onDisappear { onAskHold(false) }
        .onChange(of: tab) { _, now in PanelUsage.shared.detailTab(now) }
        .onChange(of: agent.sessionId) { _, _ in
            applyTerminalRequest()
            offerKeys()
        }
        .onChange(of: terminalRequest) { _, _ in applyTerminalRequest() }
    }

    /// A page opened on a question gives it the keyboard, unless somebody is
    /// typing. A permission waits for the person to give it.
    private func offerKeys(asked: Bool = false) {
        keysFor = ""
        guard let ask, !ask.isChoices, asked || ask.permission == nil else { return }
        DispatchQueue.main.async {
            guard asked || !AskBandRules.someoneTypes(in: NSApp.keyWindow) else { return }
            keysFor = Self.key(ask)
        }
    }

    // MARK: - the four pages

    private func summary(_ ask: Ask?) -> some View {
        AgentSummary(agent: agent, category: category, notice: card, prompt: prompt, ask: ask,
                     estimate: estimate, actions: actions, client: client,
                     carded: boardCard != nil, readable: AgentPaneBar.readable(agent),
                     askTakesKeys: ask.map { keysFor == Self.key($0) } ?? false,
                     uncheckedFlagged: manualCheckCard != nil, onOpenCheck: onOpenManualCheck,
                     onTab: { show($0) }, onJump: jump, onReplyFocus: onReplyFocus,
                     onAskHold: onAskHold, onSession: onCollaborationSession,
                     onCard: onCollaborationCard) { runRails }
            // Another agent is another page: no word or step crosses over.
            .id(agent.sessionId)
    }

    @ViewBuilder
    private func cardPage(_ ask: Ask?) -> some View {
        if let boardCard {
            AgentCardTab(agent: agent, category: category, card: boardCard, ask: ask,
                         client: client, helperFocus: collaborationHelper,
                         onAnswer: {
                             show(.summary)
                             offerKeys(asked: true)
                         },
                         onShowCard: onShowCard, onSession: onCollaborationSession,
                         onCard: onCollaborationCard) { runRails }
        }
    }

    /// The conversation the journal records, with the question and the verbs
    /// above its field. It is handed plain inputs and skipped while they
    /// compare equal: this body runs on every frame, any agent's included.
    private var chat: some View {
        MissionChatPane(session: agent.sessionId, client: client, status: "ready",
                        onInputFocus: onInputFocus,
                        onShowTerminal: { jump?() },
                        name: chatName,
                        canSend: agent.canTerminalInput,
                        chips: false,
                        answers: CommAnswers(
                            agent: agent, category: category, card: card,
                            prompt: prompt, actions: actions,
                            uncheckedFlagged: manualCheckCard != nil,
                            checkKey: manualCheckCard.map {
                                $0.id + "|" + $0.manualCheckPath } ?? "",
                            onReplyFocus: onReplyFocus,
                            onOpenCheck: onOpenManualCheck),
                        onAskHold: onAskHold)
            .equatable()
            // Another agent is another field: a draft never stands in, or
            // goes out from, the chat of the agent chosen after it.
            .id(agent.sessionId)
    }

    private var closer: TerminalCloser {
        TerminalCloser(session: agent.sessionId, client: client, desk: closeDesk,
                       actions: actions)
    }

    private var terminal: some View {
        VStack(spacing: 0) {
            if let said = closeDesk.refusal, said.id == agent.sessionId {
                LookRefused(words: said.words)
                    .padding(.horizontal, Look.Size.edge)
                    .padding(.vertical, 6)
            }
            terminalFrame
        }
        .lookAsk(closer.question)
        // A question left behind is not asked again on the way back.
        .onDisappear { closeDesk.question = nil }
        .onChange(of: agent.sessionId) { _, _ in closeDesk.question = nil }
    }

    private var terminalFrame: some View {
        GeometryReader { geo in
            TerminalPane(agent: agent, client: client,
                         cols: PanelMetrics.terminalCols(forWidth: geo.size.width),
                         rows: PanelMetrics.terminalRows(forHeight: geo.size.height),
                         asks: true,
                         onInputFocus: onInputFocus,
                         onTerminalFocus: onTerminalFocus,
                         onAskHold: onAskHold,
                         onEnded: { [id = agent.sessionId] in closeDesk.note(id, ended: $0) },
                         // Drawn once the session has ended: one press closes
                         // it, or asks where its card would move with it.
                         onClose: agent.canClose ? { closer.press(byKey: false) } : nil,
                         onReport: { show(.summary) })
                .frame(width: geo.size.width, height: geo.size.height)
        }
    }

    // MARK: - facts

    /// The card a Review & merge (or other card-started) helper was
    /// started for, when the session is bound to none.
    private var originCard: BoardCard? {
        agent.originBy.hasPrefix("card-") && !agent.originCard.isEmpty
            ? client.boardFeed.board.cards.first { $0.id == agent.originCard } : nil
    }

    /// The card's journey and the rail of the run this session is doing,
    /// labelled by kind (`CardJourney.runRails`): the bound or refining
    /// card's, else the card a Review & merge helper was started for, else
    /// — a deploy run's terminal, whose origin names the run — the Deploy
    /// rail alone. Absent where the session is on none of these.
    @ViewBuilder private var runRails: some View {
        let board = client.boardFeed.board
        if let card = boardCard, card.isGoal {
            // A goal card's own map: its route, now, done and ahead
            // (`GoalMissionBand`), never the five-stage journey.
            GoalMissionBand(client: client, card: card)
        } else if let card = boardCard ?? originCard {
            CardJourneyRail(client: client, card: card)
        } else if agent.originBy == "review",
                  let rail = CardJourney.deployRail(runId: agent.originCard,
                                                    deploy: board.deploy) {
            RunRailFace(rail: rail)
        }
    }

    /// A Jump lands on the live screen; a plain open keeps the tab this
    /// session was left on.
    private func applyTerminalRequest() {
        if let terminalRequest {
            TerminalWindows.shared.jump(agent.sessionId, request: terminalRequest)
        }
        memory.setTab(AgentDetailPane.landing(
            hosted: agent.ownTerminal, terminalAsked: terminalRequest != nil,
            current: memory.place(for: agent.sessionId).tab), for: agent.sessionId)
    }

    /// The tab an open or a Jump leaves showing. Only a hosted row with a
    /// Jump outstanding moves to Terminal; everything else keeps `current`.
    static func landing(hosted: Bool, terminalAsked: Bool, current: DetailTab) -> DetailTab {
        hosted && terminalAsked ? .terminal : current
    }

    /// Who speaks in the chat: the agent's name and its provider.
    private var chatName: String {
        let provider = ProviderMark.displayName(agent.provider)
        return agent.nickname.isEmpty ? provider : "\(agent.nickname) · \(provider)"
    }
}

/// The words that name an agent by its card, wherever it is listed.
enum AgentDetailHeader {
    /// A card *bound* to this session is being worked; one only *refining*
    /// under this session is being planned, and says so — plain words, so a
    /// reader can tell the two apart without knowing what a refinement is.
    /// Empty for no card.
    static func cardLine(card: BoardCard?, sessionId: String) -> String {
        guard let card else { return "" }
        let title = card.title.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !title.isEmpty else { return "" }
        if card.sessionId != sessionId, card.isRefining,
           card.refineSessionId == sessionId {
            return "Planning: " + title
        }
        return title
    }
}

/// The session's numbers, as reflowing tiles.
///
/// The same list the phone's `AgentDetailView.factLines` draws, laid out for
/// a pane that is wide rather than tall: a `LazyVGrid` of adaptive columns,
/// so the row count follows the pane's width without anything measuring it.
/// A fact the daemon did not publish is **absent**, never a zero or a dash
/// standing in for one — an unsent cost and a cost of nothing are different
/// news. What does not fit a tile (the helpers' names, the command line)
/// falls to a plain line underneath.
struct AgentFactsGrid: View {
    let agent: Agent
    let category: Category
    /// When the fleet section these figures came from was composed. `ELAPSED`
    /// and `WAITING FOR YOU` are relative numbers and are aged from it —
    /// see `AgentFacts.aged`.
    var asOf: Double = 0
    /// Gate the 1s clock on panel visibility — `TimelineView` does not stop
    /// because the window is ordered out. `ProcessRow.ticking`'s rule.
    var ticking: Bool = true
    /// Only these tiles, by id (`AgentFacts.vitals` on Summary); nil draws
    /// them all.
    var only: Set<String>? = nil
    /// The helpers / tool / cmd lines under the tiles.
    var lines: Bool = true

    /// Narrowest a column may be. The pane divides its width into as many
    /// equal columns of at least this as it can hold, so the tiles are one
    /// grid rather than a ragged row — four or five on the ~1100pt pane a
    /// 520pt rail leaves on a laptop, which wraps this list to two rows.
    static let tileMin: CGFloat = 150
    /// Every tile is this tall, whatever it holds. A `MODEL` whose name
    /// wraps must not be the one box taller than its neighbours, so the
    /// wrapping ones ask for two columns instead (`AgentFacts.Tile.span`).
    static let tileHeight: CGFloat = 52

    private var live: Bool {
        category == .waiting || category == .running || category == .sleeping
    }

    private func tiles(now: Double) -> [AgentFacts.Tile] {
        AgentFacts.tiles(agent: agent, category: category, live: live,
                         asOf: asOf, now: now)
            .filter { only?.contains($0.id) ?? true }
    }

    private var helpers: String {
        guard live, agent.subagents > 0 else { return "" }
        let names = agent.subagentRows.map(\.qualified).filter { !$0.isEmpty }
        if names.isEmpty { return agent.subagentSummary }
        return "\(agent.subagents) · " + names.joined(separator: ", ")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            // The two relative figures here count up on the panel's own second
            // hand: the fleet section only rides a frame when it has news, so
            // printing them as they arrived would freeze them on a quiet
            // machine (see `AgentFacts.aged`).
            if ticking {
                TimelineView(Clocks.SecondHand()) { context in
                    flow(now: context.date.timeIntervalSince1970)
                }
            } else {
                flow(now: Date().timeIntervalSince1970)
            }
            if lines, !helpers.isEmpty {
                factLine(label: "helpers", value: helpers)
            }
            if lines, !agent.currentTool.isEmpty {
                factLine(label: "tool", value: agent.currentTool)
            }
            if lines, !agent.name.isEmpty {
                factLine(label: "cmd", value: agent.name)
            }
        }
    }

    private func flow(now: Double) -> some View {
        FactFlow(unit: Self.tileMin, spacing: 8, rowHeight: Self.tileHeight) {
            ForEach(tiles(now: now)) { tile in
                AgentFactTile(tile: tile)
                    .factSpan(tile.span)
            }
        }
    }

    private func factLine(label: String, value: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(label)
                .font(Theme.mono(10))
                .foregroundStyle(Theme.faint)
                .frame(width: 46, alignment: .leading)
            Text(value)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
                .textSelection(.enabled)
            Spacer(minLength: 0)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(label), \(value)")
    }
}

/// One tile: a label, a figure, an optional meter and an optional note.
/// Every tile reads the same whether or not it has a meter, and the meter is
/// never the only thing that says the number — the figure is above it.
struct AgentFactTile: View {
    let tile: AgentFacts.Tile

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(tile.label)
                .font(Theme.Text.micro.mono(.medium))
                .foregroundStyle(Theme.faint)
                .tracking(0.6)
            Text(tile.value)
                .font(Theme.mono(14, weight: .medium))
                .foregroundStyle(tile.alarming ? Theme.alarm : Theme.phosphorBright)
            if let fill = tile.meter {
                meter(fill)
            }
            if !tile.note.isEmpty {
                Text(tile.note)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.faint)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .padding(.horizontal, 8)
        .padding(.vertical, 6)
        .background(Theme.well)
        .overlay(Rectangle().stroke(Theme.rule, lineWidth: 1))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(tile.spoken)
    }

    private func meter(_ fill: Double) -> some View {
        ZStack(alignment: .leading) {
            Rectangle()
                .fill(Theme.rule)
                .frame(height: 3)
            Rectangle()
                .fill(tile.alarming ? Theme.alarm : Theme.phosphor)
                .frame(width: max(0, min(1, fill)) * 90, height: 3)
        }
        .frame(width: 90, alignment: .leading)
    }
}

/// Which tiles a row earns, and how each figure is spelled.
///
/// Pure and static so the table is testable and cannot drift into the view:
/// the phone's `factLines` and this share one list of facts, differing only
/// in that a phone draws them as lines and the Mac as tiles.
enum AgentFacts {
    struct Tile: Identifiable {
        let id: String
        let label: String
        let value: String
        var note: String = ""
        /// 0…1 where the figure has a natural full. `nil` draws no meter.
        var meter: Double? = nil
        /// Drawn in the alarm colour — never the *only* thing that says so,
        /// the note beside it says it in words.
        var alarming: Bool = false
        /// How many grid columns the tile takes. Two for a figure that is a
        /// name rather than a number (a model id), so it sits on one line
        /// and every box stays the same height as every other.
        var span: Int = 1
        var spoken: String {
            let tail = note.isEmpty ? "" : ", \(note)"
            return "\(label) \(value)\(tail)"
        }
    }

    /// Above this share of the window a context figure reads as an alarm.
    /// Mirrors the daemon's compact line, `signals.CTX_CRIT_PCT`, pinned by
    /// `test_signals.py`; the menu bar's usage cluster keeps its own 90%,
    /// a different quantity.
    static let ctxCrit: Double = 85

    /// Summary's vitals row: the figures a decision reads. Tool calls,
    /// files and helpers live on the Card tab and in the Now line.
    static let vitals: Set<String> = ["ctx", "cost", "elapsed", "waiting", "model", "output", "lines"]

    /// A *relative* figure the daemon composed at `asOf`, read at `now`.
    ///
    /// The fleet section is only re-sent when something about it changes, so
    /// `idleSeconds` and `durationSeconds` are as old as the frame that
    /// carried them — on a genuinely idle machine, minutes old. Printed as
    /// they arrive they freeze; aged against the panel's own second hand they
    /// keep counting, which is what a person watching a stopped agent expects.
    ///
    /// `asOf <= 0` means nothing has stamped the fleet yet (a default
    /// `Snapshot`, or a test), so the figure is returned untouched, and a
    /// clock that has somehow gone backwards adds nothing rather than
    /// subtracting.
    static func aged(_ seconds: Double, asOf: Double, now: Double) -> Double {
        guard asOf > 0 else { return seconds }
        return seconds + max(0, now - asOf)
    }

    static func tiles(agent: Agent, category: Category, live: Bool,
                      asOf: Double = 0, now: Double = 0) -> [Tile] {
        var out: [Tile] = []
        if let ctx = agent.metrics.ctxUsedPct {
            out.append(Tile(id: "ctx", label: "CONTEXT",
                            value: "\(Int(ctx.rounded()))%",
                            note: contextNote(trend: agent.trend),
                            meter: ctx / 100,
                            alarming: ctx >= ctxCrit))
        }
        if let cost = agent.metrics.costUsd {
            out.append(Tile(id: "cost", label: "COST",
                            value: money(cost),
                            note: rate(agent.trend.costUsdPerHour)))
        }
        if agent.stats.durationSeconds > 0 {
            out.append(Tile(id: "elapsed", label: "ELAPSED",
                            value: elapsed(aged(agent.stats.durationSeconds,
                                                asOf: asOf, now: now))))
        }
        if category == .waiting {
            out.append(Tile(id: "waiting", label: "WAITING FOR YOU",
                            value: elapsed(aged(agent.idleSeconds,
                                                asOf: asOf, now: now)),
                            alarming: true))
        }
        if let model = agent.stats.model, !model.isEmpty {
            out.append(Tile(id: "model", label: "MODEL", value: model,
                            note: agent.stats.effort,
                            span: model.count > 12 ? 2 : 1))
        }
        if agent.stats.totalToolCalls > 0 {
            out.append(Tile(id: "tools", label: "TOOL CALLS",
                            value: count(agent.stats.totalToolCalls)))
        }
        if agent.stats.filesTouched > 0 {
            out.append(Tile(id: "files", label: "FILES TOUCHED",
                            value: count(agent.stats.filesTouched)))
        }
        if agent.stats.outputTokens > 0 {
            out.append(Tile(id: "output", label: "OUTPUT",
                            value: count(agent.stats.outputTokens) + " tok",
                            note: perMinute(agent.trend.outputTokensPerMin)))
        }
        if let added = agent.metrics.linesAdded, let removed = agent.metrics.linesRemoved {
            out.append(Tile(id: "lines", label: "LINES",
                            value: "+\(added) −\(removed)"))
        }
        if live, agent.subagents > 0 {
            out.append(Tile(id: "helpers", label: "HELPERS",
                            value: "\(agent.subagents)"))
        }
        return out
    }

    /// One line saying what the session is doing right now, for the pane
    /// that cannot show the screen it is doing it on.
    ///
    /// Composed from what the daemon already publishes and nothing else: the
    /// category, the tool the session is inside, its own reported activity,
    /// its helpers, and how long a stopped session has been waiting. It never
    /// guesses — a row with nothing to say gets the plain state.
    static func happening(agent: Agent, category: Category,
                          asOf: Double = 0, now: Double = 0) -> String {
        var parts: [String] = []
        switch category {
        case .waiting:
            let waited = elapsed(aged(agent.idleSeconds, asOf: asOf, now: now))
            parts.append(agent.idleSeconds > 0
                         ? "Stopped, waiting for you for \(waited)"
                         : "Stopped, waiting for you")
        case .running:
            let tool = agent.currentTool.trimmingCharacters(in: .whitespaces)
            let activity = agent.agentActivity.trimmingCharacters(in: .whitespaces)
            if !tool.isEmpty {
                parts.append("Working — running \(tool)")
            } else if !activity.isEmpty {
                parts.append("Working — \(activity)")
            } else {
                parts.append("Working")
            }
        case .sleeping:
            parts.append("Idle in the editor")
        case .finished, .abandoned:
            parts.append(category.title)
        }
        if agent.subagents > 0 {
            parts.append(agent.subagents == 1 ? "1 helper" : "\(agent.subagents) helpers")
        }
        let summary = agent.lastSummary.trimmingCharacters(in: .whitespacesAndNewlines)
        // With no summary, the work report's one line — the daemon's
        // headline, never a re-parse of the report here.
        let headline = (agent.workReport?.headline ?? "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        if !summary.isEmpty {
            parts.append(summary)
        } else if !headline.isEmpty {
            parts.append(headline)
        }
        return parts.joined(separator: " · ")
    }

    /// `signals.py`'s own sentence, at tile measure: the estimated time to a
    /// full window on a rising line, then the signed rate. Nothing here ever
    /// prints a rate the Mac did not send.
    static func contextNote(trend: Trend) -> String {
        guard let rate = trend.ctxPctPerMin else { return "" }
        var parts: [String] = []
        if rate >= 0.05, let runway = trend.ctxRunwaySeconds {
            parts.append("full in ~\(elapsed(runway))")
        }
        if rate >= 0.05 || rate <= -0.05 {
            parts.append(String(format: "%+.1f%%/min", rate))
        } else {
            parts.append("steady")
        }
        return parts.joined(separator: " · ")
    }

    static func rate(_ perHour: Double?) -> String {
        guard let perHour, perHour > 0 else { return "" }
        return String(format: "$%.2f/h", perHour)
    }

    static func perMinute(_ perMin: Double?) -> String {
        guard let perMin, perMin > 0 else { return "" }
        return "\(count(Int(perMin.rounded())))/min"
    }

    static func money(_ usd: Double) -> String {
        usd < 10 ? String(format: "$%.2f", usd) : String(format: "$%.1f", usd)
    }

    static func count(_ n: Int) -> String {
        if n >= 1_000_000 { return String(format: "%.1fM", Double(n) / 1_000_000) }
        if n >= 1_000 { return String(format: "%.1fk", Double(n) / 1_000) }
        return "\(n)"
    }

    static func elapsed(_ seconds: Double) -> String {
        let total = max(Int(seconds), 0)
        let hours = total / 3600
        let minutes = (total % 3600) / 60
        if hours > 0 { return "\(hours)h \(minutes)m" }
        if minutes > 0 { return "\(minutes)m" }
        return "\(total)s"
    }
}


/// How many columns of the facts grid a tile takes.
private struct FactSpanKey: LayoutValueKey {
    static let defaultValue = 1
}

extension View {
    /// Ask for `n` columns in the enclosing `FactFlow`. Clamped there to the
    /// number of columns that exist, so a two-column tile on a narrow pane
    /// takes the single column it can have rather than overflowing.
    func factSpan(_ n: Int) -> some View {
        layoutValue(key: FactSpanKey.self, value: n)
    }
}

/// The facts grid's own layout: equal columns, equal rows, wrapping.
///
/// A `LazyVGrid` cannot do either of the two things this grid needs — a tile
/// that spans two columns, and every box the same height whatever it holds —
/// so the arithmetic is here. It divides the width it is offered into as many
/// equal columns of at least `unit` as fit, packs the tiles left to right
/// wrapping when the next one will not fit, and gives every one of them the
/// same height. Nothing measures the window: the width is the proposal the
/// parent already made, which is what a `Layout` is handed.
struct FactFlow: Layout {
    var unit: CGFloat
    var spacing: CGFloat
    var rowHeight: CGFloat

    /// How many equal columns fit in `width`.
    ///
    /// **Every proposal is answered, including the ones that are not
    /// numbers.** SwiftUI probes a `Layout` with infinite and zero widths, and
    /// `Int(_:)` of an infinite or NaN `Double` is a *trap*, not a large
    /// number: on 6 Sep 2026 the first such probe killed the whole panel the
    /// moment a row was selected. A non-finite or empty width is one column.
    static func columnCount(width: CGFloat, unit: CGFloat,
                            spacing: CGFloat) -> Int {
        guard width.isFinite, width > 0, unit + spacing > 0 else { return 1 }
        return max(1, Int((width + spacing) / (unit + spacing)))
    }

    /// The width to answer an unbounded proposal with: every tile in one row.
    /// A `Layout` may never *return* an infinite size, so the ideal width is
    /// stated rather than passed through.
    static func idealWidth(spans: [Int], unit: CGFloat,
                           spacing: CGFloat) -> CGFloat {
        let total = spans.reduce(0) { $0 + max(1, $1) }
        guard total > 0 else { return unit }
        return CGFloat(total) * unit + CGFloat(total - 1) * spacing
    }

    private func columns(_ width: CGFloat) -> Int {
        Self.columnCount(width: width, unit: unit, spacing: spacing)
    }

    /// Where each subview sits, as (column, row, span), plus the row count.
    private func pack(_ subviews: Subviews, columns cols: Int)
        -> (slots: [(col: Int, row: Int, span: Int)], rows: Int) {
        var slots: [(col: Int, row: Int, span: Int)] = []
        var col = 0
        var row = 0
        for view in subviews {
            let span = max(1, min(view[FactSpanKey.self], cols))
            if col + span > cols {
                row += 1
                col = 0
            }
            slots.append((col, row, span))
            col += span
        }
        return (slots, subviews.isEmpty ? 0 : row + 1)
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        let proposed = proposal.replacingUnspecifiedDimensions(
            by: CGSize(width: unit, height: rowHeight)).width
        // An unbounded proposal asks what this grid *would like*; answering
        // with the infinity it was handed would trap the arithmetic below.
        let width = proposed.isFinite
            ? max(0, proposed)
            : Self.idealWidth(spans: subviews.map { max(1, $0[FactSpanKey.self]) },
                              unit: unit, spacing: spacing)
        let cols = columns(width)
        let rows = pack(subviews, columns: cols).rows
        guard rows > 0 else { return CGSize(width: width, height: 0) }
        let height = CGFloat(rows) * rowHeight + CGFloat(rows - 1) * spacing
        return CGSize(width: width, height: height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize,
                       subviews: Subviews, cache: inout ()) {
        let cols = columns(bounds.width)
        let colWidth = (bounds.width - spacing * CGFloat(cols - 1)) / CGFloat(cols)
        let slots = pack(subviews, columns: cols).slots
        for (view, slot) in zip(subviews, slots) {
            let width = colWidth * CGFloat(slot.span)
                + spacing * CGFloat(slot.span - 1)
            let x = bounds.minX + CGFloat(slot.col) * (colWidth + spacing)
            let y = bounds.minY + CGFloat(slot.row) * (rowHeight + spacing)
            view.place(at: CGPoint(x: x, y: y), anchor: .topLeading,
                       proposal: ProposedViewSize(width: width, height: rowHeight))
        }
    }
}

/// One Jump to a hosted terminal, held by the panel until the selection
/// moves elsewhere (`PanelView.terminalRequest`).
struct TerminalRequest: Equatable {
    let agentId: String
    let seq: Int
}


/// The session's role, model and thinking level, drawn verbatim from the
/// daemon's `model_line`; amber when the session runs on something other than
/// its role's model (`model_off_plan`). Nothing is drawn where the daemon sent
/// no line, which is an older daemon or a session with no role.
struct AgentModelLine: View {
    let agent: Agent

    var body: some View {
        if !agent.modelLine.isEmpty {
            Text(agent.modelLine)
                .font(Theme.mono(11))
                .foregroundStyle(agent.modelOffPlan ? Theme.amber : Theme.dim)
                .frame(maxWidth: .infinity, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("agent-model-line")
        }
    }
}
