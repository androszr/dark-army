import SwiftUI
import UIKit

/// The verbs behind the "…" on an agent's pages, in the order they are listed:
/// what stays on the phone, then what the Mac does.
struct AgentMenu {
    var local: [LookVerb] = []
    var verbs: [LookVerb] = []

    /// One list, for a top bar's button.
    var flat: [LookVerb] { local + verbs }
}

/// Who the agent is, above every page of its sheet: face, name, one state
/// line and the menu. On the sheet it also carries Back where the trail has
/// one, Close at full height, and the swipe between waiting agents.
struct AgentSheetHead: View {
    let slug: String
    let face: LookFace.State
    let name: String
    let words: String
    let wordsInk: LookColor
    var menu = AgentMenu()
    /// Nil where the head is not the sheet's own top.
    var chrome: PhoneSheetChrome? = nil
    var full = false
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        HStack(alignment: .top, spacing: Look.Size.gap) {
            if let back = chrome?.back {
                LookRoundButton(symbol: "chevron.left", label: "Back", action: back)
            }
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 12) {
                LookFace(slug: slug, state: face, size: AgentSheetLead.faceSize)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 1) {
                    Text(name)
                        .lookFont(.lead, .bold)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityAddTraits(.isHeader)
                        .accessibilityLabel(spokenName)
                        .accessibilityActions { swipeActions }
                    Text(words)
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(wordsInk)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
            // The head only: the body's drag resizes the sheet and scrolls.
            .simultaneousGesture(DragGesture(minimumDistance: 24, coordinateSpace: .local)
                .onEnded { value in
                    if let direction = AgentSheetSwipe.direction(dx: value.translation.width,
                                                                 dy: value.translation.height) {
                        chrome?.move(direction)
                    }
                })
            menuButton
            if let close = chrome?.close, full {
                LookRoundButton(symbol: "xmark", label: "Close", action: close)
            }
        }
        .modifier(SheetEscape(close: chrome?.close))
        .lookProbe("agent.head")
    }

    private var spokenName: String {
        guard let position = chrome?.position else { return name }
        return name + ", " + AgentSheetSwipe.spokenMark(position)
    }

    @ViewBuilder private var swipeActions: some View {
        if let chrome, let labels = chrome.labels {
            DecryptButton(labels.next) { chrome.move(.next) }
            DecryptButton(labels.previous) { chrome.move(.previous) }
        }
    }

    @ViewBuilder private var menuButton: some View {
        let position = chrome?.position
        if !menu.flat.isEmpty || position != nil {
            Menu {
                if let chrome, let labels = chrome.labels, let position {
                    Section(AgentSheetSwipe.mark(position)) {
                        DecryptButton(action: { chrome.move(.next) }) {
                            Label(labels.next, systemImage: "chevron.right")
                        }
                        DecryptButton(action: { chrome.move(.previous) }) {
                            Label(labels.previous, systemImage: "chevron.left")
                        }
                    }
                }
                Section { items(menu.local) }
                Section { items(menu.verbs) }
            } label: {
                LookRoundFace(symbol: "ellipsis")
            }
            .buttonStyle(.plain)
            .accessibilityLabel("More")
        }
    }

    private func items(_ verbs: [LookVerb]) -> some View {
        ForEach(verbs) { verb in
            DecryptButton(role: verb.role == .destructive ? .destructive : nil,
                          action: verb.action) {
                Label(verb.title, systemImage: verb.symbol ?? "circle")
            }
            .accessibilityLabel(verb.spoken ?? verb.title)
        }
    }
}

/// VoiceOver's escape closes the sheet where this head is its top; elsewhere
/// nothing is attached, so the page's own escape is not swallowed.
private struct SheetEscape: ViewModifier {
    let close: (() -> Void)?

    func body(content: Content) -> some View {
        if let close {
            content.accessibilityAction(.escape, close)
        } else {
            content
        }
    }
}

/// What a press from the menu is doing, on every page of the sheet: its Undo
/// while it is held, the queue's word until the Mac has complied, and the
/// refusal where it did not.
struct AgentVerbLines: View {
    let agent: Agent
    @ObservedObject var client: PhoneClient
    /// What the screen itself has to say.
    let note: String
    @ObservedObject private var agentPresses = AgentPresses.shared
    @ObservedObject private var lookPresses = LookPresses.shared

    var body: some View {
        if let held = lookPresses.current,
           AgentPresses.session(ofPressId: held.id) == agent.sessionId {
            LookUndoBar(words: held.words, since: held.since) { agentPresses.undo() }
        }
        if client.queuedAction(for: agent.sessionId) == PhoneActions.closeTerminal {
            AgentChatterView(.caret, wait: .closing, seed: agent.sessionId,
                             spoken: "Closing the terminal")
                .id(agent.sessionId)
        }
        if let mark = outMark {
            line(mark, Look.muted)
                .accessibilityLabel(Receipt.spoken(mark: mark))
        }
        if let refusal = agentPresses.note(for: agent.sessionId, client: client) {
            VStack(alignment: .leading, spacing: 4) {
                line(refusal.text, Look.warning)
                DecryptButton("Dismiss") {
                    agentPresses.putAway(session: agent.sessionId, client: client)
                }
                .buttonStyle(.look(.plain, .small))
                .accessibilityLabel("Put this message away")
            }
        }
        if !note.isEmpty { line(note, Look.warning) }
    }

    /// The queue's word while a verb is in play, and "SENDING\u{2026}" for one
    /// the Mac accepted and has not yet carried out, so it never reads as a
    /// dropped press. An answer's mark is the answer box's own.
    private var outMark: String? {
        let session = agent.sessionId
        if let action = client.queuedAction(for: session),
           AgentPresses.verbActions.contains(action) || action == PhoneActions.deleteAgent {
            return client.queueMark(for: session)
        }
        return client.settling.contains(session) ? "SENDING\u{2026}" : nil
    }

    private func line(_ words: String, _ ink: LookColor) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// The sheet itself, at half height: the head, what the agent asks or is
/// doing, its card, and the two buttons. One filled green button per state.
/// Text is never cut; the page scrolls.
struct AgentSheetMain: View {
    let agent: Agent
    let category: Category
    let state: AgentSheetLead.SheetState
    let stopped: Bool
    @ObservedObject var client: PhoneClient
    let prompts: [PermissionPrompt]
    let notices: [Notification]
    let card: BoardCard?
    let report: CardTimelineReport?
    let head: AgentSheetHead
    /// What the screen itself has to say: a refusal, or a hide not applied.
    let note: String
    let open: (AgentScreen) -> Void
    let openCard: (BoardCard) -> Void
    let dismissNotices: () -> Void
    let reviewMerge: (BoardCard) -> Void
    let rebuild: () -> Void
    /// The Mac's rebuild line while the offer stands.
    let rebuildLine: String?
    let rebuildEnabled: Bool
    @ObservedObject private var press = AskPress.shared
    @ObservedObject private var lookPresses = LookPresses.shared
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    private var reading: CardStateReading? { card.map { client.boardReading($0) } }

    var body: some View {
        VStack(spacing: 0) {
            head
                .padding(.horizontal, Look.Size.edge)
                .padding(.top, 14)
                .padding(.bottom, Look.Size.gap)
            GeometryReader { room in
                ScrollView {
                    VStack(alignment: .leading, spacing: Look.Size.gap) {
                        AgentVerbLines(agent: agent, client: client, note: note)
                        lead
                        Spacer(minLength: 0)
                        cardPanel
                        foot
                    }
                    .padding(.horizontal, Look.Size.edge)
                    .padding(.bottom, Look.Size.gap)
                    // The buttons rest at the bottom where everything fits.
                    .frame(maxWidth: .infinity, minHeight: room.size.height,
                           alignment: .topLeading)
                }
                .scrollDismissesKeyboard(.interactively)
                .scrollBounceBehavior(.basedOnSize)
                .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
            }
        }
    }

    // MARK: - under the head

    @ViewBuilder private var lead: some View {
        ForEach(prompts) { permission($0) }
        // Always mounted: a note about an answer outlives the question.
        AnswerBox(agent: agent, stopped: stopped, client: client)
        limitOffers
        if state == .waiting || state == .resting { latest }
        notifications
    }

    /// Offered only where the Mac says a session that hit its usage limit can
    /// carry on: the sentence, and the menu's own verb beside it.
    @ViewBuilder private var limitOffers: some View {
        if agent.canLowPriority {
            offer("This session hit its usage limit. Carry on in low priority?",
                  verb: .lowPriority)
        }
        if agent.canSwitchLocal {
            offer(agent.switchLocalOffer, verb: .switchLocal)
        }
    }

    @ViewBuilder
    private func offer(_ words: String, verb: InboxAgentVerb) -> some View {
        if let press = head.menu.verbs.first(where: { $0.id == verb.rawValue }) {
            VStack(alignment: .leading, spacing: 6) {
                if !words.isEmpty { text(words, .detail, Look.muted) }
                DecryptButton(press.title, action: press.action)
                    .buttonStyle(.look(.plain, .small))
            }
        }
    }

    /// The last thing it said: where it waits, or what it finished.
    @ViewBuilder private var latest: some View {
        let words = Self.latestWords(agent)
        if !words.isEmpty {
            MarkdownText(source: words, base: 15)
                .equatable()
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        if state == .waiting, !agent.interactionNote.isEmpty, agent.question.text.isEmpty {
            text(agent.interactionNote, .detail, Look.muted)
        }
    }

    static func latestWords(_ agent: Agent) -> String {
        let tries = [agent.lastSummary, agent.workReport?.headline ?? "", agent.lastText]
        return tries.map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .first { !$0.isEmpty } ?? ""
    }

    @ViewBuilder private var notifications: some View {
        ForEach(notices) { notice in
            if !notice.message.isEmpty {
                text(notice.message, .detail, Look.muted)
            }
        }
        if !notices.isEmpty {
            DecryptButton(dismissing ? (client.queueMark(for: agent.sessionId) ?? "Dismiss")
                                     : "Dismiss", action: dismissNotices)
                .buttonStyle(.look(.plain, .small))
                .accessibilityLabel("Dismiss this card")
        }
    }

    private var dismissing: Bool {
        client.queuedAction(for: agent.sessionId) == PhoneActions.dismiss
    }

    @ViewBuilder
    private func permission(_ prompt: PermissionPrompt) -> some View {
        let words = AskRules.permission(tool: prompt.toolName, detail: prompt.detail,
                                        preview: prompt.inputPreview)
        Text(words.question)
            .lookFont(.lead, .bold)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
            .lookProbe("agent.question")
        if !words.block.isEmpty { command(words.block) }
        if !words.preview.isEmpty { command(words.preview) }
        if !words.cut.isEmpty { text(words.cut, .detail, Look.warning) }
        switch press.permissionState(requestId: prompt.requestId, client: client) {
        case .held(let said, let since):
            LookUndoBar(words: said, since: since) {
                press.undoVerdict(requestId: prompt.requestId)
            }
        case .sent(let said, let line):
            VStack(alignment: .leading, spacing: 2) {
                text(said, .strong, Look.text)
                text(line, .detail, Look.muted)
            }
            .accessibilityElement(children: .combine)
        case .open(let refused):
            if prompt.answerable {
                AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize,
                              spacing: Look.Size.gap) {
                    verdictButton("deny", "Deny", .plain, prompt)
                    verdictButton("allow", "Allow", .main, prompt)
                }
            } else {
                text(prompt.answerNote, .detail, Look.muted)
            }
            if !refused.isEmpty { text(refused, .detail, Look.warning) }
        }
    }

    private func verdictButton(_ behavior: String, _ title: String,
                               _ role: LookButtonStyle.Role,
                               _ prompt: PermissionPrompt) -> some View {
        DecryptButton(title) {
            let session = agent.sessionId
            let client = client
            Task { @MainActor in
                await AskPress.shared.verdict(requestId: prompt.requestId, scope: session,
                                              behavior: behavior, client: client)
            }
        }
        .buttonStyle(.look(role, wide: true))
        .accessibilityLabel(PhoneInboxVerdict.pressSpoken(behavior))
        .lookProbe("agent." + behavior)
    }

    private func command(_ words: String) -> some View {
        Text(words)
            .font(Theme.mono(14))
            .foregroundStyle(Look.text)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(14)
            .background(RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
                .fill(Look.raised))
    }

    private func text(_ words: String, _ size: LookType, _ ink: LookColor) -> some View {
        Text(words)
            .lookFont(size)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
    }

    // MARK: - the card

    @ViewBuilder private var cardPanel: some View {
        if let card, !AgentDetailView.cardLine(card: card, sessionId: agent.sessionId).isEmpty {
            if state == .working {
                journeyPanel(card)
            } else {
                cardRow(card)
            }
        }
        if card == nil, !sessionLine.isEmpty {
            // No card: the row's own title, else the session's name, as words.
            text(sessionLine, .detail, Look.muted)
        }
        if state == .working {
            if card == nil {
                text(PhoneAgentFacts.happening(agent: agent, category: category),
                     .body, Look.text)
            }
            helpers
        }
    }

    /// The daemon's `card_title` for the row, else the session's name: what a
    /// planning session whose card moved on is still about.
    private var sessionLine: String {
        let title = agent.cardTitle.trimmingCharacters(in: .whitespacesAndNewlines)
        return title.isEmpty
            ? agent.name.trimmingCharacters(in: .whitespacesAndNewlines) : title
    }

    private func cardDetail(_ card: BoardCard) -> String {
        guard let reading else { return "" }
        return [reading.headline, reading.timeLeft].filter { !$0.isEmpty }
            .joined(separator: " \u{00B7} ")
    }

    private func cardRow(_ card: BoardCard) -> some View {
        LookCard {
            LookRow(symbol: "rectangle.stack",
                    title: AgentDetailView.cardLine(card: card, sessionId: agent.sessionId),
                    detail: cardDetail(card),
                    opens: { openCard(card) })
        }
        .lookProbe("agent.card")
    }

    /// The card while it is being built: title, the five dots, the bar where
    /// the Mac has an estimate and what is happening now.
    private func journeyPanel(_ card: BoardCard) -> some View {
        let title = AgentDetailView.cardLine(card: card, sessionId: agent.sessionId)
        let steps = CardJourney.steps(card: card, report: report)
        let now = PhoneAgentFacts.happening(agent: agent, category: category)
        let left = reading?.timeLeft ?? ""
        return DecryptButton(action: { openCard(card) }) {
            LookCard {
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    Text(title)
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    CardJourneyTrack(dots: CardJourneyTrack.dots(steps),
                                     spoken: CardJourney.spoken(steps))
                    if let progress = reading?.progress {
                        LookProgressBar(value: progress, spoken: left)
                    }
                    text("Now: " + now, .detail, Look.muted)
                    if !left.isEmpty { text(left, .fine, Look.muted) }
                }
            }
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Open card, \(title). \(CardJourney.spoken(steps)). \(now). \(left)")
        .lookProbe("agent.card")
    }

    @ViewBuilder private var helpers: some View {
        if agent.subagents > 0 {
            let names = agent.subagentRows.map(\.qualified).filter { !$0.isEmpty }
            LookCard {
                LookRow(symbol: "person.2",
                        title: agent.subagents == 1 ? "1 helper" : "\(agent.subagents) helpers",
                        detail: names.joined(separator: ", "))
            }
        }
    }

    // MARK: - the buttons

    /// A finished card's own Review & merge, held with Undo, where the Mac
    /// offers it: the card screen's rule.
    private var reviewMergeCard: BoardCard? {
        guard let card, card.sessionId == agent.sessionId,
              client.snapshot.board.mergeWritable,
              CardMerge.reviewMergeOffered(
                  column: card.column, branch: card.worktreeBranch,
                  running: card.reviewMergeRunning || card.reviewRunning,
                  daemonOffers: card.reviewMergeOffered)
        else { return nil }
        return card
    }

    /// A question or a permission already has its filled button.
    private var asking: Bool { state == .question || state == .permission }

    @ViewBuilder private var foot: some View {
        if let rebuildLine {
            VStack(alignment: .leading, spacing: 6) {
                text(rebuildLine, .detail, Look.muted)
                DecryptButton(RebuildRules.idleLabel, action: rebuild)
                    .buttonStyle(.look(.plain, .small))
                    .disabled(!rebuildEnabled)
            }
        }
        let offered = reviewMergeCard
        if let offered {
            if let held = lookPresses.current, held.id == CardPress.id(.reviewMerge, card: offered.id) {
                LookUndoBar(words: held.words, since: held.since) {
                    CardPress.undo(card: offered.id)
                    PhoneAnalytics.shared.undoPressed("reviewMerge")
                }
            } else {
                DecryptButton(PhoneCardSwipe.reviewMergeLabel) { reviewMerge(offered) }
                    .buttonStyle(.look(asking ? .plain : .main, wide: true))
                    .accessibilityLabel(PhoneCardSwipe.reviewMergeSpoken)
                    .accessibilityHint("Reviews this card's work and merges it into main")
                    .lookProbe("agent.reviewMerge")
            }
        } else if let card, card.sessionId == agent.sessionId, card.column == "done",
                  client.snapshot.board.mergeWritable, card.reviewMergeRunning {
            PhoneReviewMergeRunning(card: card)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
        }
        let filled = offered == nil && !asking
        AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: Look.Size.gap) {
            ForEach(AgentScreen.buttons, id: \.self) { page in
                LookVerbButton(verb: LookVerb(
                    id: page.label, title: page.label,
                    symbol: page == .details ? "info.circle" : "text.bubble",
                    role: page == .conversation && filled ? .main : .plain,
                    action: { open(page) }), wide: true)
                .lookProbe("agent.button." + page.label)
            }
        }
    }
}
