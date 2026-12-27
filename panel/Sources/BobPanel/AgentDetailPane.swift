import SwiftUI

/// The selected agent, drawn large in the board's place.
///
/// The rail keeps the compact process table; picking a row there hands the
/// wide left pane to this view (`RailLayout.leftPane`). Top to bottom: a
/// **hero band** naming the agent — a large portrait, the name at reading
/// size, where it is working, and a reflowing grid of the same facts the
/// phone's detail lists (context with its meter, cost, elapsed, model,
/// tools, files, output, lines, helpers) — then the body.
///
/// Where Dark Army does not host a terminal there is one body and no tab bar: the
/// `StdoutPane` (last message, answer buttons, permission bar, reply box,
/// low-priority and wrap-up bars), under `ElsewhereTerminalBand`. Where Dark Army
/// *does* host the terminal there are two tabs, `DetailTab`: **Details** is
/// that same `StdoutPane`, and **Terminal** is the live screen with those
/// bars kept as a compact strip above it, only when they have something to
/// show. Summary also carries `HostedTerminalBand` (its jump opens the
/// Terminal tab) and, for a session on a card, `CardBriefBand` — the card's
/// summary, instructions and plan. Each session reopens on the tab and the
/// Terminal view it was left on (`DetailMemory`, the panel's memory, never
/// persisted); a session with nothing remembered lands on Details. Leaving
/// the Terminal tab takes the pane out of the hierarchy — which is the
/// stream's disconnect and the hand-back of the pty's width to the phone.
///
/// The one geometry read here takes the pane's own size to size the pty. It
/// does not size the window — the frame stays `Placement.swift`'s, and the
/// rail stays `PanelMetrics.width`. There is no divider: the terminal takes
/// every point under the hero (and under the action strip, when that strip
/// is present).
struct AgentDetailPane: View {
    let agent: Agent
    let category: Category
    let card: Notification?
    let prompt: PermissionPrompt?
    @ObservedObject var actions: RowActions
    @ObservedObject var client: DaemonClient
    /// Where each session was left: its tab and its Terminal view. Handed
    /// in by `PanelView`, which keeps one for the Agents detail and one for
    /// the Terminals view; only this pane observes it.
    @ObservedObject var memory: DetailMemory
    var onJump: () -> Void = {}
    /// Reveal the board card this session is bound to. **Absent, not inert**:
    /// `nil` where the session is bound to no card, so the chip is not drawn.
    var onShowCard: (() -> Void)? = nil
    /// The **board** card this session is on, for the header's lead line.
    /// Not `card` above — that one is the notification. `nil` where the
    /// session is on no card, and the header then draws no title line.
    var boardCard: BoardCard? = nil
    /// The session's **own** card with a manual check due (never the bound-or-
    /// refining card above) and the press that opens its check.
    var manualCheckCard: BoardCard? = nil
    var onOpenManualCheck: (() -> Void)? = nil
    var onBack: () -> Void = {}
    /// Where `onBack` lands, for the back button's words: "Board", or
    /// "Dashboard" when the dashboard opened this detail.
    var backTitle = "Board"
    var collaborationHelper = ""
    var onCollaborationSession: (String, String, String) -> Void = { _, _, _ in }
    var onCollaborationCard: (BoardCard) -> Void = { _ in }
    var onReplyFocus: (Bool) -> Void = { _ in }
    var onInputFocus: (Bool) -> Void = { _ in }
    var onTerminalFocus: (Bool) -> Void = { _ in }
    /// Set while a Jump asked for this row's live screen: the pane opens on
    /// Terminal instead of Details. A count, not a flag, so a second Jump
    /// after the person went back to Details switches again.
    var terminalRequest: Int? = nil

    /// Where this session was left — derived from the session id on every
    /// pass, never copied into `@State`: SwiftUI keeps this view's identity
    /// when the selection moves between rows, and a copy restored in an
    /// `onChange` would draw one frame of the new row on the old row's tab
    /// (and, on Terminal, attach its stream for that frame).
    private var place: DetailPlace { memory.place(for: agent.sessionId) }

    /// The Terminal tab draws the chat: Settings' switch, unless this
    /// session was left on the other view by hand. Never written back to
    /// the setting.
    private var showsChat: Bool {
        CommChat.showsChat(preference: client.context.settings.commChat, phone: false,
                           flipped: place.flipped(preference: client.context.settings.commChat))
    }

    /// The tab bar's binding, writing through the memory.
    private var tabBinding: Binding<DetailTab> {
        Binding(get: { place.tab },
                set: {
                    // A tab chosen by hand (click or chord) is a gesture that
                    // may land on the chat (`CommFocusRules`).
                    CommFocusGesture.arm()
                    memory.setTab($0, for: agent.sessionId)
                })
    }

    /// The chat / raw terminal flip, remembered for this session.
    private func flipChat() {
        CommFocusGesture.arm()
        memory.toggleChat(for: agent.sessionId,
                          preference: client.context.settings.commChat)
    }

    var body: some View {
        let terminalUp = DetailTab.terminalAttached(hosted: agent.ownTerminal, tab: place.tab)
        return VStack(spacing: 0) {
            // The way back and the chips, always; on the Terminal tab it also
            // carries the card's title, since the hero is not drawn there.
            AgentDetailHeader(agent: agent, category: category,
                              asOf: client.snapshot.agentsStamp,
                              ticking: client.visible,
                              onBack: onBack, backTitle: backTitle, onJump: onJump,
                              onShowCard: onShowCard, boardCard: boardCard,
                              part: terminalUp ? .navWithTitle : .nav)
            // The tabs sit at the top: Summary (the hero and the details)
            // and Terminal, each with the pane's full height below.
            if DetailTab.showsTabBar(hosted: agent.ownTerminal, carded: boardCard != nil) {
                DetailTabBar(tab: tabBinding,
                             tabs: DetailTab.tabs(hosted: agent.ownTerminal, carded: boardCard != nil))
            }
            Rectangle().fill(Theme.hair).frame(height: 1)
            // What waits to be typed and what was not delivered: the daemon's
            // own list, on both tabs, drawn verbatim.
            if let queue = agent.messageQueue, !queue.items.isEmpty {
                MessageQueueBand(queue: queue)
                Rectangle().fill(Theme.hair).frame(height: 1)
            }
            if terminalUp && showsChat {
                // The same terminal, wrapped in the chat: the conversation
                // the journal records, typed into the terminal underneath,
                // with the answer bars (permission, questions, reply)
                // above the composer. The chat is handed the plain inputs
                // `stdout(...)` uses and skipped while they compare equal:
                // this body runs on every frame, any agent's included.
                VStack(spacing: 0) {
                    viewFlip
                    MissionChatPane(session: agent.sessionId, client: client,
                                    status: "ready",
                                    onInputFocus: onInputFocus,
                                    onShowTerminal: { flipChat() },
                                    name: chatName,
                                    canSend: agent.canTerminalInput,
                                    chips: false,
                                    answers: showsActions
                                        ? CommAnswers(
                                            agent: agent, category: category, card: card,
                                            prompt: prompt, actions: actions,
                                            uncheckedFlagged: manualCheckCard != nil,
                                            checkKey: manualCheckCard.map {
                                                $0.id + "|" + $0.manualCheckPath } ?? "",
                                            onReplyFocus: onReplyFocus,
                                            onOpenCheck: onOpenManualCheck)
                                        : nil)
                        .equatable()
                }
            } else if terminalUp {
                VStack(spacing: 0) {
                    viewFlip
                    if showsActions {
                        stdout(messageHidden: true)
                    }
                    GeometryReader { geo in
                        TerminalPane(agent: agent, client: client,
                                     cols: PanelMetrics.terminalCols(forWidth: geo.size.width),
                                     rows: PanelMetrics.terminalRows(forHeight: geo.size.height),
                                     onInputFocus: onInputFocus,
                                     onTerminalFocus: onTerminalFocus)
                            .frame(width: geo.size.width, height: geo.size.height)
                    }
                }
            } else if DetailTab.pane(hosted: agent.ownTerminal, tab: place.tab,
                                     carded: boardCard != nil) == .card,
                      let boardCard {
                // The long reading: what the card asks for, its whole
                // journey, every figure and who this session works with.
                ScrollView {
                    VStack(alignment: .leading, spacing: 0) {
                        CardBriefBand(card: boardCard, onShowCard: onShowCard)
                        runRails
                        VStack(alignment: .leading, spacing: 6) {
                            AgentModelLine(agent: agent)
                            if !agent.originLine.isEmpty {
                                Text(agent.originLine)
                                    .font(Theme.mono(11))
                                    .foregroundStyle(Theme.dim)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            if !agent.handoffLine.isEmpty {
                                Text(agent.handoffLine)
                                    .font(Theme.mono(11))
                                    .foregroundStyle(Theme.accent)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            if !agent.areaLine.isEmpty {
                                Text(agent.areaLine).font(Theme.mono(11)).foregroundStyle(Theme.dim)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            AgentFactsGrid(agent: agent, category: category,
                                           asOf: client.snapshot.agentsStamp,
                                           ticking: client.visible)
                        }
                        .padding(.horizontal, 14)
                        .padding(.vertical, 10)
                        Rectangle().fill(Theme.hair).frame(height: 1)
                        CollaborationView(client: client, focus: .session(provider: agent.provider, id: agent.sessionId),
                                          helperFocus: collaborationHelper,
                                          onSession: onCollaborationSession, onCard: onCollaborationCard)
                    }
                }
            } else {
                // Summary: only what a decision needs, most urgent first —
                // a column of cards, the board's and Fleet's tile shape.
                VStack(alignment: .leading, spacing: 8) {
                AgentDetailHeader(agent: agent, category: category,
                                  asOf: client.snapshot.agentsStamp,
                                  ticking: client.visible,
                                  onShowCard: onShowCard, boardCard: boardCard,
                                  part: .hero)
                    .summaryTile()
                if !agent.modelLine.isEmpty {
                    AgentModelLine(agent: agent)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 8)
                        .summaryTile()
                }
                if needsYou {
                    NeedsYouBand(agent: agent, prompt: prompt, card: card) {
                        stdout(messageHidden: true, chrome: false)
                    }
                }
                AgentProgressBand(agent: agent, category: category,
                                  estimate: (boardCard ?? originCard)?.runEstimate,
                                  asOf: client.snapshot.agentsStamp,
                                  ticking: client.visible,
                                  onHelpers: boardCard == nil ? nil
                                      : { memory.setTab(.card, for: agent.sessionId) }) {
                    runRails
                }
                if !agent.ownTerminal {
                    // A hosted row needs no band: its Terminal tab is above.
                    ElsewhereTerminalBand(agent: agent, category: category,
                                          asOf: client.snapshot.agentsStamp,
                                          ticking: client.visible,
                                          onJump: onJump)
                }
                stdout(messageHidden: false, chrome: false, barsAbove: needsYou)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .summaryTile()
                AgentFactsGrid(agent: agent, category: category,
                               asOf: client.snapshot.agentsStamp,
                               ticking: client.visible,
                               only: AgentFacts.vitals, lines: false)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 10)
                    .summaryTile()
                if let boardCard {
                    CardFootnote(card: boardCard,
                                 onOpen: { memory.setTab(.card, for: agent.sessionId) })
                }
                }
                .padding(10)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
        .onAppear {
            applyTerminalRequest()
            PanelUsage.shared.detailTab(place.tab)
        }
        .onChange(of: place.tab) { _, tab in PanelUsage.shared.detailTab(tab) }
        .onChange(of: agent.sessionId) { _, _ in
            applyTerminalRequest()
        }
        .onChange(of: terminalRequest) { _, _ in applyTerminalRequest() }
    }

    /// The card's journey and the rail of the run this session is doing,
    /// labelled by kind (`CardJourney.runRails`): the bound or refining
    /// card's, else the card a Review & merge helper was started for, else
    /// — a deploy run's terminal, whose origin names the run — the Deploy
    /// rail alone. Absent where the session is on none of these.
    /// The card a Review & merge (or other card-started) helper was
    /// started for, when the session is bound to none.
    private var originCard: BoardCard? {
        agent.originBy.hasPrefix("card-") && !agent.originCard.isEmpty
            ? client.boardFeed.board.cards.first { $0.id == agent.originCard } : nil
    }

    @ViewBuilder private var runRails: some View {
        let board = client.boardFeed.board
        if let card = boardCard, card.isGoal {
            // A goal card's own map: its route, now, done and ahead
            // (`GoalMissionBand`), never the five-stage journey.
            GoalMissionBand(client: client, card: card)
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
            Rectangle().fill(Theme.hair).frame(height: 1)
        } else if let card = boardCard ?? originCard {
            CardJourneyRail(client: client, card: card)
                .padding(.horizontal, 14)
                .padding(.vertical, 6)
            Rectangle().fill(Theme.hair).frame(height: 1)
        } else if agent.originBy == "review",
                  let rail = CardJourney.deployRail(runId: agent.originCard,
                                                    deploy: board.deploy) {
            RunRailFace(rail: rail)
                .padding(.horizontal, 14)
                .padding(.vertical, 6)
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
    }

    /// A Jump lands on the live screen; a plain open keeps the tab this
    /// session was left on.
    private func applyTerminalRequest() {
        memory.setTab(AgentDetailPane.landing(hosted: agent.ownTerminal,
                                              terminalAsked: terminalRequest != nil,
                                              current: place.tab),
                      for: agent.sessionId)
    }

    /// The tab an open or a Jump leaves showing. Only a hosted row with a
    /// Jump outstanding moves to Terminal; everything else keeps `current`.
    static func landing(hosted: Bool, terminalAsked: Bool, current: DetailTab) -> DetailTab {
        hosted && terminalAsked ? .terminal : current
    }

    /// Permission, a question, reply, wrap-up, low-priority, or a refusal
    /// — the bars that still do something. The last-message dump does not
    /// count: the terminal already is that document.
    private var showsActions: Bool {
        if prompt != nil { return true }
        if agent.canHide { return true }
        if agent.canDismiss { return true }
        let stopped = category == .waiting || category == .sleeping
        let layout = StdoutPane.answerLayout(
            hasOptions: !agent.question.options.isEmpty,
            questionCount: agent.questionList.count,
            multiSelect: agent.question.multiSelect,
            canType: agent.canType,
            promptUp: prompt != nil,
            stopped: stopped,
            channel: agent.channel)
        if layout.options != .none { return true }
        if layout.reply { return true }
        if stopped, agent.canLowPriority { return true }
        if stopped, agent.canSwitchLocal { return true }
        if agent.rebuildOffered, client.context.canRebuild { return true }
        if stopped, agent.canClose { return true }
        if !actions.refusal(for: agent).isEmpty { return true }
        return false
    }

    /// Whether Summary leads with the amber Needs you band: an open
    /// permission prompt, a question with choices, or a session stopped and
    /// waiting on a person — and only where there is a bar to press.
    private var needsYou: Bool {
        guard showsActions else { return false }
        return prompt != nil || !agent.question.options.isEmpty || category == .waiting
    }

    /// Who speaks in the chat: the agent's name and its provider.
    private var chatName: String {
        let provider = ProviderMark.displayName(agent.provider)
        return agent.nickname.isEmpty ? provider : "\(agent.nickname) · \(provider)"
    }

    /// The one-press flip between the chat and the raw terminal, remembered
    /// for this session.
    private var viewFlip: some View {
        HStack {
            Spacer()
            Button(showsChat ? "raw terminal" : "chat") { flipChat() }
                .buttonStyle(AlarmOutline(color: Theme.phosphor, size: 10))
                .clickable()
                .accessibilityLabel(showsChat ? "Show the raw terminal" : "Show as a chat")
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 4)
    }

    private func stdout(messageHidden: Bool, chrome: Bool = true,
                        barsAbove: Bool = false) -> some View {
        StdoutPane(
            agent: agent,
            category: category,
            card: card,
            prompt: prompt,
            actions: actions,
            client: client,
            onReplyFocus: onReplyFocus,
            uncheckedFlagged: manualCheckCard != nil,
            onOpenCheck: onOpenManualCheck,
            checkKey: manualCheckCard.map { $0.id + "|" + $0.manualCheckPath } ?? "",
            messageHidden: messageHidden,
            chrome: chrome,
            barsAbove: barsAbove)
            // Redrawn only for this agent's own inputs (`StdoutPane ==`), not
            // for the fleet frame that re-creates this pane every second.
            .equatable()
    }
}

/// The two labels beneath the hero band on a hosted row: **DETAILS** and
/// **TERMINAL**.
///
/// `PanelView.tabs`' idiom at the detail's measure — the selected cell is
/// *filled* as well as tinted, so the selection is form before colour.
/// Option-Command-1 and Option-Command-2 switch the two cells
/// (`TriageKeys.detailChords`), named on each cell's tooltip from that same
/// list — a two-modifier chord, so the rail's single-letter verbs gain no
/// meaning and Escape's rungs are unchanged.
struct DetailTabBar: View {
    @Binding var tab: DetailTab
    /// The tabs this row offers (`DetailTab.tabs`), in order.
    var tabs: [DetailTab] = DetailTab.allCases

    var body: some View {
        HStack(spacing: 0) {
            ForEach(tabs, id: \.self) { item in
                Button { tab = item } label: {
                    Text(Self.label(item).uppercased())
                        .font(Theme.mono(10, weight: tab == item ? .semibold : .regular))
                        .tracking(0.8)
                        .foregroundStyle(tab == item ? Theme.phosphor : Theme.faint)
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 6)
                        .background(tab == item ? Theme.well : Color.clear)
                        .quietHover()
                }
                .buttonStyle(.plain)
                .clickable()
                .help(Self.tooltip(item))
                .accessibilityLabel("\(Self.label(item)) tab")
                .accessibilityHint("Shortcut \(Self.shortcut(item))")
                .accessibilityAddTraits(tab == item ? [.isButton, .isSelected] : .isButton)
            }
        }
        .overlay(Rectangle().strokeBorder(Theme.control, lineWidth: 1))
        .padding(.horizontal, 14)
        .padding(.top, 2)
        .padding(.bottom, 8)
    }

    /// The Mac's word for each tab. `DetailTab.details` is byte-pinned with
    /// the phone, so the case keeps its name; on the Mac it holds the hero
    /// as well as the details, and reads **Summary**.
    static func label(_ item: DetailTab) -> String {
        item == .details ? "Summary" : item.rawValue
    }

    /// The chord that shows `item`, from the key monitor's own list.
    static func shortcut(_ item: DetailTab) -> String {
        let intent: TriageIntent
        switch item {
        case .details: intent = .showSummary
        case .card: intent = .showCard
        case .terminal: intent = .showTerminal
        }
        return TriageKeys.detailChords.first { $0.intent == intent }?.glyph ?? ""
    }

    /// The cell's tooltip: the tab's word and its key.
    static func tooltip(_ item: DetailTab) -> String {
        "\(label(item)) — \(shortcut(item))"
    }
}

/// The detail's hero: the way back to the board and the two chips that used
/// to sit on the stdout pane's header — `card ⌗` (absent where the session
/// is bound to no card) and `jump ↗` (absent unless the row can be jumped to
/// an editor, and absent on a hosted session: this pane *is* that terminal)
/// — then the agent itself, drawn at a size the wide pane can afford: a
/// large portrait beside its name, its place, its provider and its state,
/// over `AgentFactsGrid`.
///
/// The wide pane is where the facts belong. The rail's row has six narrow
/// columns and can only say `run` and a context percentage; here there is
/// room for everything the daemon already publishes about the session, and
/// the phone has been showing that list for months.
struct AgentDetailHeader: View {
    let agent: Agent
    let category: Category
    /// When the fleet section this row came from was composed, and whether the
    /// panel is on screen — both handed straight to `AgentFactsGrid`, whose
    /// two relative figures count up on the panel's own second hand.
    var asOf: Double = 0
    var ticking: Bool = true
    var onBack: () -> Void = {}
    var backTitle = "Board"
    var onJump: () -> Void = {}
    var onShowCard: (() -> Void)? = nil
    /// The board card this session is on, drawn as the header's lead line.
    /// Named `boardCard` because the pane's `card` is the notification.
    var boardCard: BoardCard? = nil
    /// Which slice of the header to draw. The pane draws the navigation row
    /// at the very top, above the tabs, and the hero only on Summary.
    var part: Part = .full

    enum Part { case full, nav, navWithTitle, hero }

    /// The portrait's size in the hero. Large enough to read as a person
    /// rather than a bullet — this is the one place a face has the room.
    static let avatar: CGFloat = 56

    private var name: String {
        agent.nickname.isEmpty ? String(agent.sessionId.prefix(8)) : agent.nickname
    }

    private var place: String {
        agent.branch.isEmpty ? agent.project : "\(agent.project) · \(agent.branch)"
    }

    /// The card's title as the header's lead line. A card *bound* to this
    /// session is being worked; one only *refining* under this session is
    /// being planned, and says so — plain words, so a reader can tell the
    /// two apart without knowing what a refinement is. Empty for no card.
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

    private var cardLine: String {
        Self.cardLine(card: boardCard, sessionId: agent.sessionId)
    }

    /// The header's lead line: the bound card's, else the daemon's
    /// `card_title` — the agents-list row's own order
    /// (`ProcessRow.baseTitle`), so a card the board no longer carries
    /// still reads the same in the row and here.
    private var titleLine: String {
        cardLine.isEmpty
            ? agent.cardTitle.trimmingCharacters(in: .whitespacesAndNewlines)
            : cardLine
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if part != .hero { navRow }
            if part == .full || part == .hero { hero }
        }
        .padding(.horizontal, 14)
        .padding(.top, 8)
        .padding(.bottom, part == .nav ? 6 : 10)
    }

    private var navRow: some View {
            HStack(spacing: 10) {
                Button(action: onBack) {
                    Text("‹ \(backTitle)")
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.phosphor)
                        .padding(.horizontal, 4)
                        .padding(.vertical, 2)
                        .quietHover()
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel("Back to the \(backTitle.lowercased())")
                if part == .navWithTitle {
                    Text(titleLine.isEmpty ? name : titleLine)
                        .font(Theme.prose(15, weight: .semibold))
                        .foregroundStyle(Theme.text)
                        .truncationMode(.tail)
                        .accessibilityLabel(titleLine.isEmpty ? name : "Card: \(titleLine)")
                }
                Spacer(minLength: 4)
                if let onShowCard {
                    Button(action: onShowCard) {
                        Text("card ⌗")
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.phosphor)
                            .padding(.horizontal, 4)
                            .padding(.vertical, 2)
                            .quietHover()
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .accessibilityLabel("Open this session's card")
                }
                if agent.canJump && !agent.ownTerminal {
                    Button(action: onJump) {
                        Text("jump ↗")
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.phosphor)
                            .padding(.horizontal, 4)
                            .padding(.vertical, 2)
                            .quietHover()
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .accessibilityLabel("Jump to terminal")
                }
            }
    }

    /// Summary's header: the portrait, the card's title, and one line
    /// saying who, where, on what and in which state. The cast quote, the
    /// origin sentence, the area line and the facts moved to the Card tab
    /// (the vitals row keeps six figures on Summary).
    private var hero: some View {
            HStack(alignment: .center, spacing: 14) {
                AvatarView(character: Cast.character(for: agent),
                           state: Cast.state(for: agent, category: category),
                           size: Self.avatar)
                VStack(alignment: .leading, spacing: 4) {
                    if !titleLine.isEmpty {
                        Button(action: { onShowCard?() }) {
                            Text(titleLine)
                                .font(Theme.prose(24, weight: .bold))
                                .foregroundStyle(Theme.text)
                                .multilineTextAlignment(.leading)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .buttonStyle(.plain)
                        .clickable()
                        .disabled(onShowCard == nil)
                        .accessibilityLabel(onShowCard == nil ? "Card: \(titleLine)"
                                            : "Card: \(titleLine). Show it on the board")
                    }
                    HStack(spacing: 6) {
                        Text(name)
                            .font(titleLine.isEmpty ? Theme.prose(22, weight: .semibold)
                                                    : Theme.mono(11, weight: .medium))
                            .foregroundStyle(titleLine.isEmpty ? Theme.text : Theme.muted)
                        if !place.isEmpty {
                            Text("·").foregroundStyle(Theme.faint)
                            Text(place).foregroundStyle(Theme.dim)
                        }
                        Text("·").foregroundStyle(Theme.faint)
                        Text(ProviderMark.displayName(agent.provider))
                            .foregroundStyle(Theme.dim)
                        Text("·").foregroundStyle(Theme.faint)
                        // The shared state mark and word for a live agent; a
                        // finished or abandoned one is a record and keeps its
                        // plain word.
                        if let mark = AgentStateMark(bucket: category.rawValue) {
                            StateMarkView(mark: mark, size: 11)
                            Text(category == .sleeping && !ProcessRow.quietWords(agent).isEmpty
                                 ? ProcessRow.quietWords(agent) : mark.word)
                                .font(Theme.mono(11, weight: .medium))
                                .foregroundStyle(StateMarkView.colour(mark))
                        } else {
                            Text(category.rawValue)
                                .font(Theme.mono(11, weight: .medium))
                                .foregroundStyle(Theme.dim)
                        }
                        Spacer(minLength: 4)
                    }
                    .font(Theme.mono(11))
                }
            }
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


/// Where the terminal is, when it is not here.
///
/// A session running in another app's terminal (one started by hand, say) has no screen Dark Army can draw — the
/// pane below it is the last message, not the live terminal — so the band
/// says so in one line, says what the session is doing right now in a
/// second, and offers the one route to the real screen. `jump ↗` in the
/// hero is the same verb; this is the one a person reaches for when they
/// have just read "runs in the editor" and want to go there.
///
/// **Absent, never inert**: the button is drawn only where the daemon says
/// the editor can raise this terminal, and where it cannot, the reason is
/// one dim line instead.
struct ElsewhereTerminalBand: View {
    let agent: Agent
    let category: Category
    /// When the fleet section this row came from was composed — the line says
    /// how long a stopped session has been waiting, which is a relative figure
    /// and has to keep counting (see `AgentFacts.aged`).
    var asOf: Double = 0
    /// Gate the 1s clock on panel visibility, `ProcessRow.ticking`'s rule.
    var ticking: Bool = true
    var onJump: () -> Void = {}

    private var whereabouts: TerminalWhereabouts {
        TerminalWhereabouts.of(originBy: agent.originBy, hosted: agent.ownTerminal, tabGone: agent.tabGone,
                               terminalApp: agent.terminalApp)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Text("# terminal")
                    .foregroundStyle(Theme.faint)
                Text("·")
                    .foregroundStyle(Theme.faint)
                Text(whereabouts.label)
                    .foregroundStyle(Theme.dim)
                Spacer(minLength: 4)
                if agent.canJump && (whereabouts == .editor || whereabouts == .window) {
                    Button(action: onJump) {
                        Text("jump to terminal ↗")
                            .font(Theme.mono(10, weight: .medium))
                            .foregroundStyle(Theme.phosphor)
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .accessibilityLabel(whereabouts == .window
                        ? "Jump to this session's Terminal window"
                        : "Jump to this session's terminal in the editor")
                }
            }
            .font(Theme.mono(10))
            if ticking {
                TimelineView(Clocks.SecondHand()) { context in
                    happeningLine(now: context.date.timeIntervalSince1970)
                }
            } else {
                happeningLine(now: Date().timeIntervalSince1970)
            }
            if !agent.canJump || whereabouts == .gone || whereabouts == .lost
                || whereabouts == .window {
                Text(whereabouts.hint)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .summaryTile()
        .accessibilityElement(children: .combine)
    }

    private func happeningLine(now: Double) -> some View {
        Text(AgentFacts.happening(agent: agent, category: category,
                                  asOf: asOf, now: now))
            .font(Theme.mono(12))
            .foregroundStyle(Theme.phosphorBright)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// Summary's terminal strip for a session Dark Army hosts: what is happening
/// now and the way to its live screen, which is the Terminal tab. The twin of
/// `ElsewhereTerminalBand`, whose jump raises a window somewhere else.
struct HostedTerminalBand: View {
    let agent: Agent
    let category: Category
    var asOf: Double = 0
    var ticking: Bool = true
    var onOpen: () -> Void = {}

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Text("# terminal").foregroundStyle(Theme.faint)
                Text("·").foregroundStyle(Theme.faint)
                Text(HostedTerminalBand.label).foregroundStyle(Theme.dim)
                Spacer(minLength: 4)
                Button(action: onOpen) {
                    Text("jump to terminal ↗")
                        .font(Theme.mono(10, weight: .medium))
                        .foregroundStyle(Theme.phosphor)
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel("Open this session's terminal")
            }
            .font(Theme.mono(10))
            if ticking {
                TimelineView(Clocks.SecondHand()) { context in
                    happeningLine(now: context.date.timeIntervalSince1970)
                }
            } else {
                happeningLine(now: Date().timeIntervalSince1970)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(Theme.bar)
        .overlay(alignment: .bottom) {
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
    }

    static let label = "runs in Dark Army's terminal"

    private func happeningLine(now: Double) -> some View {
        Text(AgentFacts.happening(agent: agent, category: category,
                                  asOf: asOf, now: now))
            .font(Theme.mono(12))
            .foregroundStyle(Theme.phosphorBright)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// Summary's card section: the board card this session is on — its column,
/// its summary, its instructions and its plan — so the pane says what the
/// work *is*, not only who is doing it. `open card ⌗` reaches the full card.
struct CardBriefBand: View {
    let card: BoardCard
    var onShowCard: (() -> Void)? = nil

    /// The lines the band draws, in order, each a label and its text; empty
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

    private var columnTitle: String {
        BoardColumn(rawValue: card.column)?.title ?? card.column
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Text("# card").foregroundStyle(Theme.faint)
                Text("·").foregroundStyle(Theme.faint)
                Text(columnTitle).foregroundStyle(Theme.dim)
                Spacer(minLength: 4)
                if let onShowCard {
                    Button(action: onShowCard) {
                        Text("open card ⌗")
                            .font(Theme.mono(10, weight: .medium))
                            .foregroundStyle(Theme.phosphor)
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .accessibilityLabel("Open this session's card")
                }
            }
            .font(Theme.mono(10))
            ForEach(Array(Self.lines(card).enumerated()), id: \.offset) { _, line in
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    Text(line.0)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                        .frame(width: 86, alignment: .leading)
                    Text(line.1)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.text)
                        .lineLimit(line.0 == "instructions" ? 6 : 3)
                        .truncationMode(.tail)
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .overlay(alignment: .bottom) {
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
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
