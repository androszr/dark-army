import SwiftUI
import UIKit

/// What the detail says about a terminal the Mac is **not** drawing.
///
/// A row without a hosted terminal is, almost always, a session in an
/// editor window — but not when Dark Army itself opened its terminal
/// (`originBy == "adhoc"`, the + TERMINAL press, or `"mission"`, Lead
/// Agents' standing terminal): that terminal was never
/// in an editor, and if the daemon no longer holds it the session inside
/// died with it. Saying "find it in the editor yourself" about it sent a
/// person looking for a tab that does not exist. The daemon retires such a
/// row on its own (`_retire_hostless_sessions`); this is the wording for the
/// frames in between, and it is one pure table both clients read.
enum TerminalWhereabouts: Equatable {
    /// The session runs in a terminal Dark Army did not open (an editor, iTerm, a window started by hand); Jump raises it only when the daemon found its window.
    case editor
    /// Dark Army opened this terminal and no longer holds it.
    case gone
    /// The session's tab is gone. The turn may still be working.
    case lost
    /// The session runs in a plain macOS Terminal window.
    case window

    static func of(originBy: String, hosted: Bool, tabGone: Bool = false,
                   terminalApp: Bool = false) -> TerminalWhereabouts {
        if tabGone { return .lost }
        if hosted { return .editor }
        if terminalApp { return .window }
        if originBy == "mission" { return .gone }
        return originBy == "adhoc" ? .gone : .editor
    }

    /// The short label beside `# terminal`.
    var label: String {
        switch self {
        case .editor: return "runs in its own terminal"
        case .gone: return "terminal gone"
        case .lost: return "tab gone"
        case .window: return "runs in a Terminal window"
        }
    }

    /// The dim line under the state, where the Mac cannot raise anything.
    var hint: String {
        switch self {
        case .editor:
            return "Dark Army did not open this terminal, so it cannot raise it — reply here, or find it where you started it."
        case .gone:
            return "Dark Army opened this terminal and no longer holds it — the session inside it has ended."
        case .lost:
            return "The tab is gone, so there is nowhere to open and nowhere to type; the session can still be working."
        case .window:
            return "Jump raises the window. Dark Army cannot type into it — answer questions and tidy up there. Close works on a window with one tab."
        }
    }
}

/// One agent's sheet, at half height: who it is, what it asks and the
/// answers, its card, and two buttons, **Chat** and **Details**
/// (`AgentScreen`, the phone's recorded exception to the Mac's tabs;
/// `docs/phone-contract.md`, *One sheet, two buttons*).
///
/// Chat and Details open at full height and Back returns. A hosted terminal
/// opens full screen because its keyboard needs the height; closing it
/// returns to where it was opened from and releases the terminal watch.
///
/// This view holds what every page shares: the live row, the verbs behind the
/// menu, the terminal cover and the rules for leaving a sheet whose agent is
/// gone. The pages are `AgentSheetMain`, `ConversationScreen` and
/// `AgentFactsView`. Every verb is absent where the Mac says this row cannot.
/// `@MainActor` for the same reason as `PhoneCardDetailView`: a press's mark
/// is `@State`, and a task started from a method must write it on the main
/// actor for the redraw to follow.
@MainActor
struct AgentDetailView: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @Environment(\.phoneSheetEntry) private var sheetEntry
    @Environment(\.phoneSheetDetent) private var sheetDetent
    @Environment(\.phoneSheetChrome) private var chrome
    @Environment(\.decryptFeedback) private var decryptFeedback
    @Environment(\.colorScheme) private var scheme
    let seed: Agent
    let category: Category
    @ObservedObject var client: PhoneClient
    var targetRequestId: String? = nil
    @Environment(\.dismiss) private var dismiss
    /// Allow and Deny held five seconds behind Undo, one instance with
    /// Needs you and Comm (UI audit B2).
    @ObservedObject private var verdicts = VerdictHold.shared
    @State private var note = ""
    /// A verb that cannot be taken back, asked once.
    @State private var ask: LookAsk?
    /// When this screen last sent Rebuild & restart (epoch seconds), so
    /// `RebuildRules` claims "Rebuilt at" only for a finish after it.
    @State private var rebuildPressedAt: Double?
    @State private var hideAccepted = false
    /// A confirmed Delete is in the queue. The screen stays up while the
    /// press is in play — a refusal from the Mac's re-check has to land
    /// somewhere — and pops only once the row is gone from the snapshot,
    /// or the mark leaves with no words against it.
    @State private var deleteQueued = false
    @ObservedObject private var dictation = DictationEngine.shared
    /// Which page of the sheet is showing. A fresh open is the agent's
    /// remembered page (this app run only), else the sheet; the sheet rung
    /// remembers the page for Back and for the saved place
    /// (`docs/phone-contract.md`, *The phone comes back where you left it*).
    @State private var screen: AgentScreen = AgentScreen.defaultScreen
    /// Where closing the raw terminal lands: the page it was opened from.
    @State private var rawReturn: AgentScreen = AgentScreen.afterRaw
    /// The terminal's text size, shared with the pane.
    @AppStorage("terminalFontSize") private var fontSize: Double = PhoneTerminalLook.defaultFontSize
    /// Stepped by the bar's Reconnect.
    @State private var reconnects = 0
    /// Answer was pressed on the terminal's ask line: the cover closes onto
    /// the sheet, whichever agent it shows by then.
    @State private var answering = false
    @State private var terminalEnded = false
    /// The card's timeline for the journey, the id of the card it belongs to,
    /// and the phone's clock when it arrived — so the open line ages from the
    /// Mac's own `generated_at` without asking again.
    @State private var journeyReport: CardTimelineReport?
    @State private var journeyCardId = ""
    /// The `CardJourney.fetchKey` the held report was read under. The open
    /// line is drawn only while it still matches the card, so a caption
    /// from before a move is never shown after it; the stage times stay.
    @State private var journeyHeldKey = ""
    @State private var journeyFetchedAt = Date.distantPast
    /// The card a Review & merge press from this screen went out for, held
    /// until the Mac's own words about it arrive on the card's scope — the
    /// press is the card's, not the session's, so `takeNote` never sees it.
    @State private var reviewMergeSentFor: String?

    /// The terminal the full-screen cover shows when a swipe moved it off the
    /// sheet's own agent; nil is the seed. Written only by `showTerminal`
    /// and the cover's `.onDisappear`.
    @State private var coverSession: String?
    /// The row that arrived with `coverSession`, kept as the fallback if it
    /// ends while shown, so the emulator never jumps back to the seed's
    /// session by itself.
    @State private var coverSeed: Agent?

    /// The session every reading on this screen is about: the seed's, or the
    /// terminal the cover was paged to.
    private var shownSession: String { coverSession ?? seed.sessionId }

    private var agent: Agent {
        client.agent(session: shownSession) ?? coverSeed ?? seed
    }

    private var prompts: [PermissionPrompt] {
        client.snapshot.permissions.filter { $0.sessionId == agent.sessionId && (targetRequestId == nil || $0.requestId == targetRequestId) }
    }

    private var cards: [Notification] {
        client.snapshot.notifications.filter { $0.sessionId == agent.sessionId }
    }

    /// The verb of the press in play for this agent — queued, on its way,
    /// or landed and waiting for the snapshot — or nil. A press is queued,
    /// not awaited, so no control on this screen dims on it.
    private var outAction: String? {
        client.queuedAction(for: agent.sessionId)
    }

    /// A confirmed Stop / Close / Delete the Mac accepted, held until the
    /// snapshot stops listing the agent — so a Mac that takes a few seconds
    /// to comply never reads as a dropped press.
    private var settlingHere: Bool {
        client.settling.contains(agent.sessionId)
    }

    /// The row is leaving — a confirmed Stop / Close / Delete the Mac
    /// accepted, or a Hide it accepted.
    private var busy: Bool { settlingHere || hideAccepted }

    private var rowPresent: Bool {
        client.agent(session: shownSession) != nil
    }

    /// The verbs that take the row off the list once the Mac complies.
    static func leaves(_ action: String?) -> Bool {
        action == PhoneActions.hideSession || action == PhoneActions.dismissFinished
    }

    private func leaveHiddenDetail() {
        if hideAccepted && !rowPresent { dismiss() }
        // The press is queued, not awaited: the recovery waits until the
        // hide has left the queue (landed, or refused — the note then
        // carries the Mac's words) and its settling hold has ended.
        if hideAccepted && rowPresent && !settlingHere
            && !Self.leaves(outAction) {
            hideAccepted = false
            // The Mac's own refusal, where it gave one, is the note; the
            // generic sentence is for a hide it accepted and never applied.
            if client.queueNote(for: agent.sessionId) == nil {
                note = "The Mac still lists this thread; it may have changed since you put it away."
            }
        }
    }

    /// The session's note is one per scope and this screen holds two
    /// readers of it: the answer box takes an answer's or a reply's refusal
    /// (`QueueNote.isAnswer`), this screen every other verb's — the menu's
    /// verbs are said under the head by `AgentPresses`. Reading is drawing:
    /// only the reader that draws it reads it.
    private func takeNote(_ queued: QueueNote?) {
        guard let queued, !queued.isAnswer,
              !AgentPresses.verbActions.contains(queued.action) else { return }
        note = queued.text
        client.readQueueNote(for: agent.sessionId)
    }

    /// An answer half typed here whose question has gone is in the chat's
    /// field now.
    private func sayWordsMoved() {
        let line = client.takeWordsMoved(session: agent.sessionId)
        guard !line.isEmpty else { return }
        note = note.isEmpty ? line : note + "\n" + line
    }

    /// A queued Delete's exit: the row gone from the snapshot pops the
    /// screen; the mark leaving with nothing said pops it too (the press
    /// landed and the row is on its way); the mark leaving **with** the
    /// Mac's words keeps the screen, where those words are drawn.
    private func leaveDeletedDetail() {
        guard deleteQueued else { return }
        if !rowPresent { dismiss(); return }
        if outAction == nil {
            if client.queueNote(for: agent.sessionId) == nil {
                dismiss()
            } else {
                deleteQueued = false
            }
        }
    }

    /// A keyboard is up over this sheet (not the terminal cover's): the chat
    /// scrolls to its foot.
    @State private var keyboardUp = false

    var body: some View {
        page
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .onReceive(NotificationCenter.default.publisher(
                for: UIResponder.keyboardWillShowNotification)) { _ in
                // The terminal cover's keyboard is the emulator's, over its
                // own screen; the sheet underneath keeps its lead.
                guard !sheets.terminalPresented else { return }
                keyboardUp = true
            }
            .onReceive(NotificationCenter.default.publisher(
                for: UIResponder.keyboardWillHideNotification)) { _ in
                keyboardUp = false
            }
            .decryptSurface("AgentDetailView")
            .lookAsk($ask)
            .task(id: boardCard.map(CardJourney.fetchKey) ?? "") {
                if let card = boardCard, card.kind != "goal" {
                    await loadJourney(card, key: CardJourney.fetchKey(card))
                }
            }
            .fullScreenCover(isPresented: terminalCover) {
                terminalScreen
                    .environment(\.decryptActive, true)
                    .onAppear { sheets.terminalPresented = true; syncWatch() }
                    .onDisappear {
                        sheets.terminalPresented = false
                        client.watchTerminal(nil)
                        // Answer leaves a full-height chat for the sheet, and
                        // no height is set while the cover is up.
                        if answering { chrome?.height(false) }
                        // Done on a terminal swiped to lands on that agent's
                        // own page: once the cover is gone, the rung follows.
                        if let next = TerminalPages.rungAfterCover(seed: seed.sessionId,
                                                                   shown: shownSession),
                           sheets.topState?.id == sheetEntry?.id {
                            let toAnswer = answering
                            DispatchQueue.main.async {
                                let opened = toAnswer
                                    ? TerminalSwitcher.answer(next, client: client, sheets: sheets)
                                    : TerminalSwitcher.open(next, client: client, sheets: sheets,
                                                            replacing: true)
                                if !opened {
                                    coverSession = nil
                                    coverSeed = nil
                                }
                            }
                        } else {
                            // No swap is scheduled (the rung is no longer the
                            // top, or nothing was paged): the sheet reads its
                            // own agent again.
                            coverSession = nil
                            coverSeed = nil
                        }
                    }
            }
            .onChange(of: coverSession) { _, _ in
                // Arrival: the one watched stream follows the agent shown.
                syncWatch()
            }
            .onChange(of: client.wordsMoved) { _, _ in sayWordsMoved() }
            .onChange(of: client.snapshot.generatedAt) { _, _ in
                leaveHiddenDetail()
                leaveDeletedDetail()
            }
            .onChange(of: client.snapshot.permissions.map(\.requestId)) { _, ids in
                // An ask answered elsewhere (the Mac, the Lock Screen) drops
                // its held verdict unsent rather than sending it into a
                // refusal.
                verdicts.keep(only: ids)
            }
            .onChange(of: settlingHere) { _, settling in
                if !settling { leaveHiddenDetail() }
            }
            .onChange(of: outAction) { _, action in
                if Self.leaves(action) { hideAccepted = true }
                leaveDeletedDetail()
            }
            .onChange(of: client.queueNote(for: reviewMergeSentFor ?? "")) { _, queued in
                // A refused Review & merge from this screen: the Mac answers
                // on the card's scope, and this screen drew the press.
                guard let queued, let id = reviewMergeSentFor else { return }
                note = queued.text
                client.readQueueNote(for: id)
                reviewMergeSentFor = nil
            }
            .onChange(of: client.queueNote(for: agent.sessionId)) { _, queued in
                // The Mac's own words about the last press from this screen,
                // arriving after the press was queued.
                takeNote(queued)
            }
            .onAppear { arrive() }
            .onChange(of: client.snapshot.board.conversationSupported) { _, supported in
                if screen == AgentScreen.defaultScreen {
                    screen = AgentScreen.defaultScreen(supported: supported)
                }
            }
            .onChange(of: screen) { _, next in
                // The terminal is remembered as the page it was opened from:
                // coming back must not re-attach the live socket by itself.
                sheetEntry?.agentScreen = next == .terminal ? rawReturn : next
                PhonePlaceStore.shared.notePage(next.rawValue, session: agent.sessionId)
                syncWatch()
                noteScreen(next)
                // Chat and Details are full height; back on the sheet it is
                // half again. Never restated under the terminal's cover.
                if next != .terminal, !sheets.terminalPresented {
                    chrome?.height(next != .main)
                }
            }
            .onChange(of: agent.ownTerminal) { _, _ in
                syncWatch()
            }
            .onDisappear {
                dictation.stop()
                noteScreen(.main)
                // A full-screen cover can hide its presenting view. Its own
                // disappearance releases the watch; opening it must not do so.
                if !terminalCover.wrappedValue { client.watchTerminal(nil) }
            }
    }

    @ViewBuilder private var page: some View {
        switch AgentScreen.pane(hosted: hostedTerminal, screen: screen) {
        case .main:
            sheetPage
        case .conversation, .terminal:
            // The chat; under the raw cover too, so closing the cover lands
            // back on it.
            if screen == .terminal && rawReturn == .main {
                sheetPage
            } else {
                chatPage
            }
        case .details:
            detailsPage
        }
    }

    private var sheetPage: some View {
        AgentSheetMain(
            agent: agent, category: liveCategory, state: sheetState, stopped: stopped,
            client: client, prompts: prompts, notices: cards, card: boardCard,
            report: journeyCardId == boardCard?.id ? journeyReport : nil,
            head: head(chrome: chrome, menu: menu),
            note: note, open: { go($0) }, openCard: { sheets.show(.card($0)) },
            dismissNotices: {
                Task { await send(PhoneActions.dismiss, ["session_id": agent.sessionId]) }
            },
            reviewMerge: { pressReviewMerge($0) },
            rebuild: { askRebuild() },
            rebuildLine: rebuildLine, rebuildEnabled: rebuildEnabled)
    }

    private var chatPage: some View {
        ConversationScreen(
            agent: agent, client: client,
            retainedReply: sheetEntry?.replyDraft(for: agent.sessionId),
            typing: keyboardUp,
            running: liveCategory == .running,
            ended: ConversationScreen.ended(category: liveCategory, alive: agent.alive),
            waiting: !prompts.isEmpty || !agent.questionList.isEmpty,
            back: { go(.main) },
            menu: menu.flat,
            verbNote: note)
    }

    private var detailsPage: some View {
        AgentFactsView(
            agent: agent, category: liveCategory, client: client, card: boardCard,
            report: journeyCardId == boardCard?.id ? journeyReport : nil,
            heldKey: journeyHeldKey, fetchedAt: journeyFetchedAt,
            head: head(chrome: nil, menu: AgentMenu()), menu: menu,
            back: { go(.main) }, openChat: { go(.conversation) },
            note: note)
    }

    /// A person's own step between the sheet and a page behind it.
    private func go(_ next: AgentScreen) {
        decryptFeedback?.begin(kind: .screen)
        screen = next
    }

    /// The first arrival of this rung.
    private func arrive() {
        // The rung's own page: the sheet on a fresh open, the page it was on
        // after Back or a restore (`PhoneSheetEntryState.agentScreen`).
        screen = sheetEntry?.agentScreen ?? AgentScreen.defaultScreen(
            supported: client.snapshot.board.conversationSupported)
        // Words left in the old reply box move to the chat's store on any
        // page, so a sheet closed without pressing Chat keeps them.
        client.openChatDrafts()
        client.chatDrafts.adopt(sheetEntry?.replyDraft(for: agent.sessionId),
                                key: ChatDrafts.agentKey(agent.sessionId))
        // A refusal that landed while this screen was not up is still the
        // Mac's last word about this agent: read it on arrival.
        takeNote(client.queueNote(for: agent.sessionId))
        sayWordsMoved()
        // A new open of this agent's own rung lands on the page it was last
        // left on (memory only, this app run), else the sheet; the raw screen
        // comes back as the chat, and Details yields to the sheet while an
        // ask is open.
        if let entry = sheetEntry, entry.opensFromMemory {
            entry.opensFromMemory = false
            screen = AgentScreen(rawValue: PhonePlaceRules.rememberedLanding(
                PhonePlaceStore.shared.rememberedPage(session: agent.sessionId),
                asking: needsYouHere)) ?? AgentScreen.defaultScreen
        }
        // Opened from Terminals: onto the chat, the raw screen one press
        // away.
        if sheets.terminalRequest == agent.sessionId {
            sheets.terminalRequest = nil
            screen = .conversation
        }
        syncWatch()
        noteScreen(screen)
        if screen != .main { chrome?.height(true) }
    }

    /// An open ask or a notification put to the person.
    private var needsYouHere: Bool {
        !prompts.isEmpty || !cards.isEmpty || !agent.questionList.isEmpty
    }

    /// Chat, Details and the terminal are screens of their own to the usage
    /// notes; the sheet itself is `sheet_agent`.
    private func noteScreen(_ next: AgentScreen) {
        let notes = PhoneAnalytics.shared
        for word in ["agent_chat", "agent_details", "agent_terminal"] { notes.popOverlay(word) }
        switch next {
        case .main: break
        case .conversation: notes.pushOverlay("agent_chat")
        case .details: notes.pushOverlay("agent_details")
        case .terminal: notes.pushOverlay("agent_terminal")
        }
    }

    /// The row runs on a terminal Dark Army hosts and the Mac is new enough
    /// to serve its screen: the live terminal is the document.
    private var hostedTerminal: Bool {
        agent.ownTerminal && client.snapshot.board.terminalSupported
    }

    /// Ask for the terminal only while its screen is actually showing. The
    /// stream follows the screen: anywhere else the phone stops asking, and
    /// the Mac may take the pty's width back.
    private func syncWatch() {
        if AgentScreen.terminalAttached(hosted: hostedTerminal, screen: screen) {
            client.watchTerminal(agent.sessionId)
        } else {
            client.watchTerminal(nil)
        }
    }

    /// The terminal on screen takes typing: its keyboard comes up by itself.
    private var terminalInputHere: Bool {
        AgentScreen.terminalAttached(hosted: hostedTerminal, screen: screen)
            && agent.ownTerminal && agent.canTerminalInput
            && client.snapshot.board.terminalStreamSupported
    }

    // MARK: - the head

    private var sheetState: AgentSheetLead.SheetState {
        AgentSheetLead.state(bucket: liveCategory.rawValue,
                             question: !agent.questionList.isEmpty,
                             permission: !prompts.isEmpty)
    }

    /// The face, the state line and its colour, said once for the sheet's
    /// head and the terminal's bar.
    private var stateLine: (face: LookFace.State, words: String, ink: LookColor) {
        let state = sheetState
        let face: LookFace.State
        let ink: LookColor
        let seconds: Double
        switch state {
        case .question, .permission, .waiting:
            face = .needsYou
            ink = Look.needsYou
            seconds = agent.idleSeconds
        case .working:
            face = .working
            ink = Look.accent
            seconds = agent.stats.durationSeconds
        case .resting:
            face = .quiet
            ink = Look.muted
            seconds = 0
        }
        let rest: String
        switch liveCategory {
        case .finished: rest = AgentsRules.finished(agent.finishWord).words
        case .abandoned: rest = "Stopped unexpectedly"
        default: rest = ""
        }
        return (face, AgentSheetLead.stateWords(state, time: AgentsRules.span(Int(seconds)),
                                                rest: rest), ink)
    }

    private func head(chrome: PhoneSheetChrome?, menu: AgentMenu) -> AgentSheetHead {
        let line = stateLine
        return AgentSheetHead(
            slug: Cast.character(for: agent), face: line.face, name: nickname,
            words: line.words, wordsInk: line.ink, menu: menu, chrome: chrome,
            full: sheetDetent == .large)
    }

    // MARK: - the menu

    private var menu: AgentMenu {
        var menu = AgentMenu()
        let words = AgentSheetMain.latestWords(agent)
        if !words.isEmpty {
            let report = agent.lastReport
            menu.local.append(LookVerb(
                id: "copy", title: "Copy its last answer", symbol: "doc.on.doc",
                role: .plain, action: {
                    UIPasteboard.general.string = agent.lastText.isEmpty
                        ? (report.isEmpty ? words : report) : agent.lastText
                }))
        }
        if let card = boardCard {
            menu.local.append(LookVerb(
                id: "card", title: "Open its card", symbol: "rectangle.stack",
                role: .plain, action: { sheets.show(.card(card)) }))
        }
        if AgentScreen.offersRaw(hosted: hostedTerminal) {
            menu.local.append(LookVerb(
                id: "terminal", title: "Show the terminal", symbol: "terminal",
                role: .plain, action: { openRaw() }))
        }
        let offered = InboxAgentVerb.offered(
            for: agent, wrapUpWritable: client.snapshot.board.parityVerbsWritable)
        for verb in InboxAgentVerb.menuOrder where offered.contains(verb) {
            menu.verbs.append(LookVerb(
                id: verb.rawValue, title: verb.label, symbol: Self.symbol(verb),
                role: verb.destructive ? .destructive : .plain,
                action: { press(verb) }))
        }
        if liveCategory == .abandoned {
            menu.verbs.append(LookVerb(
                id: "delete", title: Verbs.delete.label, symbol: "trash",
                role: .destructive, action: { askDelete() }))
        }
        return menu
    }

    static func symbol(_ verb: InboxAgentVerb) -> String {
        switch verb {
        case .close: return "xmark.square"
        case .wrapUp: return "checkmark.seal"
        case .hide: return "eye.slash"
        case .lowPriority: return "arrow.down.circle"
        case .stop: return "stop.circle"
        case .dismissFinished: return "xmark.circle"
        case .switchLocal: return "desktopcomputer"
        }
    }

    /// One place holds, asks for and sends an agent's verbs.
    private func press(_ verb: InboxAgentVerb) {
        note = ""
        let session = agent.sessionId
        let name = nickname
        let client = client
        Task { @MainActor in
            if let question = await AgentPresses.shared.press(verb, session: session,
                                                              name: name, client: client) {
                ask = question
            }
        }
    }

    private func askDelete() {
        let session = agent.sessionId
        ask = LookAsk(id: "delete:" + session, title: "Delete \(nickname)?",
                      detail: Verbs.delete.armedLabel + " The transcript is kept.",
                      act: Verbs.delete.label, keep: "Keep it") {
            Task { @MainActor in
                if await send(PhoneActions.deleteAgent, ["session_id": session]) {
                    deleteQueued = true
                }
            }
        }
    }

    // MARK: - the terminal

    private var terminalCover: Binding<Bool> {
        Binding(get: {
            PhoneSheet.presentsTerminalFullScreen(.agent)
                && AgentScreen.terminalAttached(hosted: hostedTerminal, screen: screen)
        }, set: { presented in
            if !presented { dismissTerminal() }
        })
    }

    /// Resign the emulator before the cover comes down. Dismissing a
    /// full-screen cover that still owns the keyboard, from inside a detent
    /// sheet, is the crash — Close and a swipe both come through here.
    private func dismissTerminal() {
        decryptFeedback?.cancel()
        UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder),
                                        to: nil, from: nil, for: nil)
        if screen != rawReturn { screen = rawReturn }
    }

    /// A swipe on the bar, its menu or VoiceOver's step: show another agent's
    /// terminal in place. The cover stays up and the emulator re-attaches to
    /// the other session; nothing is dismissed or replaced here (the keyboard
    /// lesson). Refused while a confirmed Stop, Close or Delete settles.
    private func showTerminal(_ sid: String) {
        guard sid != shownSession, !busy, !deleteQueued,
              let (row, _) = client.snapshot.agents.row(session: sid) else { return }
        decryptFeedback?.cancel()
        note = ""
        coverSession = sid == seed.sessionId ? nil : sid
        coverSeed = sid == seed.sessionId ? nil : row
    }

    /// The raw-terminal press: the live emulator, full screen. A screen
    /// episode would tick the sheet under the cover it presents.
    private func openRaw() {
        decryptFeedback?.cancel()
        answering = false
        terminalEnded = false
        rawReturn = screen == .main ? .main : AgentScreen.afterRaw
        screen = .terminal
    }

    /// The live screen under one slim bar. Where the agent asks something,
    /// one line says so and Answer closes the screen onto the sheet.
    private var terminalScreen: some View {
        let entries = TerminalSwitcher.entries(client.snapshot)
        let app = scheme
        return VStack(alignment: .leading, spacing: 0) {
            TerminalPagesHeader(entries: entries, current: shownSession,
                                fallbackTitle: nickname,
                                slug: Cast.character(for: agent),
                                face: stateLine.face,
                                words: stateLine.words,
                                close: { dismissTerminal() },
                                menu: terminalMenu(entries),
                                pick: { showTerminal($0) })
                .terminalBar(app: app)
                .lookBarsOverDark(app: app)
                .padding(.horizontal, app == .light ? 8 : 14)
                .padding(.vertical, 8)
            if TerminalStrip.needsPress(prompts: prompts.count,
                                        questions: agent.questionList.count) {
                askLine.lookBarsOverDark(app: app)
            }
            PhoneTerminalPane(agent: agent, client: client, app: app,
                              keyboardOnOpen: terminalInputHere, reconnects: reconnects,
                              onEnded: { terminalEnded = $0 })
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .background(Look.canvas)
        .lookDarkPage()
    }

    private var askLine: some View {
        HStack(spacing: Look.Size.gap) {
            Text("\(nickname) asks you something")
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
            DecryptButton("Answer") {
                answering = true
                rawReturn = .main
                dismissTerminal()
            }
            .buttonStyle(.look(.main, .small))
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .lookGlass(in: RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous))
        .padding(.horizontal, 14)
        .padding(.bottom, 8)
    }

    private func terminalMenu(_ entries: [TerminalTabs.Entry]) -> [LookVerb] {
        var verbs: [LookVerb] = entries.filter { $0.sessionId != shownSession }.map { entry in
            LookVerb(id: entry.sessionId, title: entry.title, symbol: "terminal",
                     role: .plain, action: { showTerminal(entry.sessionId) })
        }
        verbs.append(LookVerb(
            id: "smaller", title: "Smaller text", symbol: "textformat.size.smaller",
            role: .plain,
            action: { fontSize = max(PhoneTerminalLook.minFontSize, fontSize - 1) }))
        verbs.append(LookVerb(
            id: "larger", title: "Larger text", symbol: "textformat.size.larger",
            role: .plain,
            action: { fontSize = min(PhoneTerminalLook.maxFontSize, fontSize + 1) }))
        if !terminalEnded {
            verbs.append(LookVerb(
                id: "reconnect", title: "Reconnect", symbol: "arrow.clockwise", role: .plain,
                action: { reconnects += 1 }))
        }
        return verbs
    }

    // MARK: - the card

    private var nickname: String {
        agent.nickname.isEmpty ? String(agent.sessionId.prefix(8)) : agent.nickname
    }

    /// The board card this session is on, through the board's own two-rung
    /// ladder — never a stale refinement link.
    private var boardCard: BoardCard? {
        client.boardCard(forSession: agent.sessionId)
    }

    /// The card's title as the screen's lead line. A card *bound* to this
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

    /// The card read the card screen makes, for its timeline alone — asked
    /// only when the card has moved on since the held report
    /// (`CardJourney.fetchKey`). A Mac without the timeline, or a read that
    /// failed, keeps the stage times held and draws no open line; a read
    /// overtaken by a newer one is dropped.
    private func loadJourney(_ card: BoardCard, key: String) async {
        if journeyCardId != card.id {
            journeyReport = nil
            journeyHeldKey = ""
            journeyCardId = card.id
        }
        guard journeyHeldKey != key,
              client.snapshot.board.cardTimelineSupported else { return }
        guard let full = await client.fetchCard(card.id),
              !Task.isCancelled,
              let report = full.timeline, report.available,
              journeyCardId == card.id,
              let now = boardCard, CardJourney.fetchKey(now) == key
        else { return }
        journeyReport = report
        journeyHeldKey = key
        journeyFetchedAt = Date()
    }

    /// Review & merge on this session's own Done card, held with Undo; the
    /// press is the card's (scope `card.id`), the same one the card screen
    /// and the Board tab send.
    private func pressReviewMerge(_ card: BoardCard) {
        let id = card.id
        let title = card.title
        let client = client
        note = ""
        Task { @MainActor in
            let held = await CardPress.hold(.reviewMerge, card: id, title: title,
                                            client: client) {
                let result = client.enqueueHeld(action: PhoneActions.boardReviewMerge,
                                                fields: ["card_id": id], scope: id)
                if result.ok {
                    reviewMergeSentFor = id
                } else {
                    note = result.detail
                }
            }
            if !held { note = ReceiptLedger.faceNeededLine }
        }
    }

    // MARK: - the rebuild offer

    /// Offered only where the agent's report said Dark Army needs a rebuild
    /// (`rebuild_offered`) and the Mac can rebuild. Away it is offered only
    /// where the Mac says it accepts an away press, otherwise the line says
    /// so instead of offering a press the Mac would turn away.
    private var rebuildLine: String? {
        guard agent.rebuildOffered, client.snapshot.rebuild.available else { return nil }
        let line = RebuildRules.line(section: client.snapshot.rebuild,
                                     connected: client.status == .live,
                                     away: client.via == .relay,
                                     awayAllowed: client.snapshot.board.rebuildAwaySupported,
                                     pressedAt: rebuildPressedAt)
        return [RebuildRules.agentPrompt, line].filter { !$0.isEmpty }
            .joined(separator: "\n")
    }

    private var rebuildEnabled: Bool {
        let section = client.snapshot.rebuild
        let away = client.via == .relay
        let awayAllowed = client.snapshot.board.rebuildAwaySupported
        return client.status == .live && !busy
            && RebuildRules.offered(section: section, away: away, awayAllowed: awayAllowed)
            && RebuildRules.canPress(section: section, away: away, awayAllowed: awayAllowed)
    }

    private func askRebuild() {
        let away = client.via == .relay
        ask = LookAsk(id: "rebuild:" + agent.sessionId, title: RebuildRules.idleLabel,
                      detail: away ? RebuildRules.awayArmedWarning : RebuildRules.armedWarning,
                      act: RebuildRules.idleLabel, keep: "Not now") { pressRebuild() }
    }

    /// Sent with `post`, never `enqueue`.
    private func pressRebuild() {
        let at = Date().timeIntervalSince1970
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.rebuildApp)
            if result.ok {
                rebuildPressedAt = at
                note = ""
            } else if client.status == .live, !result.detail.isEmpty {
                note = result.detail
            }
        }
    }

    /// The bucket the *current* snapshot holds this agent in, falling back
    /// to the seed category the sheet was opened with (fixed at open: a
    /// decision page always opens `.waiting`). Every drawn reading and verb
    /// gate on this screen reads this, never the seed.
    private var liveCategory: Category {
        let a = client.snapshot.agents
        let id = shownSession
        let name = AgentSheetLead.liveBucket([
            ("waiting", a.waiting.contains { $0.sessionId == id }),
            ("running", a.running.contains { $0.sessionId == id }),
            ("sleeping", a.sleeping.contains { $0.sessionId == id }),
            ("finished", a.finished.contains { $0.sessionId == id }),
            ("abandoned", a.abandoned.contains { $0.sessionId == id }),
        ])
        return name.flatMap(Category.init(rawValue:)) ?? category
    }

    /// End of a turn: waiting or sleeping in the *current* snapshot, not
    /// the seed category the sheet was opened with.
    private var stopped: Bool {
        let a = client.snapshot.agents
        let id = agent.sessionId
        return a.waiting.contains { $0.sessionId == id }
            || a.sleeping.contains { $0.sessionId == id }
    }

    /// The scope is what queues a press from this screen behind the same
    /// agent's earlier ones and lets the row wear its mark. `enqueue` returns
    /// at once: `true` means the press is written down and will go in turn;
    /// the Mac's own later words arrive through `queueNote(for:)`.
    @discardableResult
    private func send(_ action: String, _ fields: [String: String]) async -> Bool {
        let result = await client.enqueue(action: action, fields: fields,
                                          scope: agent.sessionId)
        if result.ok {
            note = ""
            return true
        }
        if !result.detail.isEmpty { note = result.detail }
        return false
    }

    nonisolated static func elapsed(_ seconds: Double) -> String {
        let total = max(Int(seconds), 0)
        let hours = total / 3600
        let minutes = (total % 3600) / 60
        if hours > 0 { return "\(hours)h \(minutes)m" }
        if minutes > 0 { return "\(minutes)m" }
        return "\(total)s"
    }

    /// `signals.py`'s own sentence — the percentage, then the estimated time
    /// to full, then the signed rate per minute — at the fact list's measure.
    /// No rate means the bare percentage; nothing here ever prints a rate the
    /// Mac did not send.
    static func contextLine(ctx: Double, trend: Trend) -> String {
        var line = "\(Int(ctx.rounded()))%"
        guard let pace = trend.pace, let rate = trend.ctxPctPerMin else { return line }
        // The runway rides only a rising line: the Mac publishes one for any
        // positive slope, and a time-to-full beside "(steady)" contradicts itself.
        if pace == .rising, let runway = trend.ctxRunwaySeconds {
            line += " — full in ~\(elapsed(runway))"
        }
        switch pace {
        case .steady: line += " (steady)"
        case .rising, .falling: line += String(format: " (%+.1f%%/min)", rate)
        }
        return line
    }
}

/// A finished agent's report as the parts it names — the Mac's
/// `WorkReportBlock` in the phone's type: `# work done`, then ASKED as prose,
/// CHANGED and VERIFIED as bullets, UNCHECKED as numbered steps with the dim
/// "Why not automated" line, or the one line saying nothing was left, and
/// CARD. Every word and caption is `WorkReport`'s, byte-pinned with the Mac.
/// Text in full at every size: `Theme.mono` alone, no ceiling, every line
/// wraps.
struct PhoneWorkReportBlock: View {
    let parsed: WorkReport.Parsed
    /// The session's own card carries a manual check (`Board.manualCheckCard`).
    var flagged = false
    /// Opens that card, where the check is drawn at the top. Absent: the
    /// caption is plain text.
    var onOpenCheck: (() -> Void)? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(WorkReport.heading)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
            if parsed.cut {
                line(WorkReport.cutNote, color: Theme.faint)
            }
            ForEach(WorkReport.sections(parsed), id: \.self) { section in
                VStack(alignment: .leading, spacing: 3) {
                    captionView(section)
                    content(section)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func caption(_ section: WorkReport.Section) -> String {
        section == .unchecked
            ? WorkReport.uncheckedCaption(count: WorkReport.total(parsed, .unchecked),
                                          nothing: parsed.nothingUnchecked,
                                          flagged: flagged)
            : section.caption
    }

    /// Unchecked's caption is a press when it names the card's check and
    /// there is a way to open it; every other caption is plain text.
    @ViewBuilder
    private func captionView(_ section: WorkReport.Section) -> some View {
        if section == .unchecked, let open = onOpenCheck,
           WorkReport.showsFlag(count: WorkReport.total(parsed, .unchecked),
                                nothing: parsed.nothingUnchecked, flagged: flagged) {
            DecryptButton(action: open) {
                Text(caption(section))
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.amber)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .accessibilityHint("Opens the card and its manual check")
        } else {
            Text(caption(section))
                .font(Theme.mono(11))
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder
    private func content(_ section: WorkReport.Section) -> some View {
        switch section {
        case .asked:
            line(parsed.asked, color: Theme.dim)
        case .changed:
            bullets(parsed.changed, total: WorkReport.total(parsed, .changed))
        case .verified:
            bullets(parsed.verified, total: WorkReport.total(parsed, .verified))
        case .unchecked:
            if parsed.nothingUnchecked {
                line(WorkReport.nothingUnchecked, color: Theme.phosphor)
            } else {
                ForEach(Array(WorkReport.numbered(parsed.unchecked).enumerated()),
                        id: \.offset) { item in
                    line(item.element, color: Theme.phosphorBright)
                }
                moreLine(shown: parsed.unchecked.count,
                         total: WorkReport.total(parsed, .unchecked))
                if !parsed.whyNotAutomated.isEmpty {
                    line(parsed.whyNotAutomated, color: Theme.dim)
                }
            }
        case .card:
            line(parsed.card, color: Theme.dim)
        }
    }

    private func bullets(_ items: [String], total: Int) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            ForEach(Array(items.enumerated()), id: \.offset) { item in
                line("- " + item.element, color: Theme.dim)
            }
            moreLine(shown: items.count, total: total)
        }
    }

    /// "+N more" under a list the Mac clamped; nothing when all is drawn.
    @ViewBuilder
    private func moreLine(shown: Int, total: Int) -> some View {
        let more = WorkReport.more(shown: shown, total: total)
        if !more.isEmpty {
            line(more, color: Theme.faint)
        }
    }

    private func line(_ text: String, color: Color) -> some View {
        Text(Markdown.inline(text))
            .font(Theme.mono(13))
            .foregroundStyle(color)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// What a session is doing right now, in one line.
///
/// The Mac's `AgentFacts.happening` in the phone's own terms — the same
/// facts in the same order, minus the agent's reported activity, which the
/// phone's `Agent` does not decode. Pure, so both surfaces say the same
/// thing about the same row.
enum PhoneAgentFacts {
    /// What it is doing and its helpers, without the summary — the sheet's
    /// status line leads with this, and `happening` adds the summary to it.
    static func head(agent: Agent, category: Category) -> String {
        var parts: [String] = []
        switch category {
        case .waiting:
            parts.append(agent.idleSeconds > 0
                         ? "Stopped, waiting for you for \(AgentDetailView.elapsed(agent.idleSeconds))"
                         : "Stopped, waiting for you")
        case .running:
            let tool = agent.currentTool.trimmingCharacters(in: .whitespaces)
            parts.append(tool.isEmpty ? "Working" : "Working — running \(tool)")
        case .sleeping:
            parts.append("Idle in the editor")
        case .finished:
            parts.append("Recently finished")
        case .abandoned:
            parts.append("Abandoned")
        }
        if agent.subagents > 0 {
            parts.append(agent.subagents == 1 ? "1 helper" : "\(agent.subagents) helpers")
        }
        return parts.joined(separator: " · ")
    }

    static func happening(agent: Agent, category: Category) -> String {
        var parts = [head(agent: agent, category: category)]
        let summary = agent.lastSummary.trimmingCharacters(in: .whitespacesAndNewlines)
        // With no summary, the work report's one line — the Mac's headline.
        let headline = (agent.workReport?.headline ?? "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        if !summary.isEmpty {
            parts.append(summary)
        } else if !headline.isEmpty {
            parts.append(headline)
        }
        return parts.joined(separator: " · ")
    }
}

/// The fold above the live terminal: two pure rules both the view and the
/// tests read. Foundation only, so `swiftc -parse` and the contract suite
/// can drive them without a screen.
enum TerminalStrip {
    /// Something is blocking the agent — a permission ask or a question —
    /// so the terminal says so and offers Answer.
    static func needsPress(prompts: Int, questions: Int) -> Bool {
        prompts > 0 || questions > 0
    }
}


/// The journey rail's rule: where a card stands among five stages — Idea,
/// Plan, Build, Check, Done — and how long each passed stage took, read
/// from the board's own fields and the card's timeline (`card_timeline.py`).
///
/// **Where the card is now comes from the board card, never the clock.**
/// The column, the link, the refinement and the manual steps decide the
/// current stage; the timeline only times what already happened. A passed
/// stage's time runs from its first moment to the earliest later moment of
/// any stage after it, up to the current one, so a stage that was skipped (a scout's plan) or
/// never witnessed reads blank rather than guessed, and a figure that would
/// be negative — a reopened card's earlier Done — is dropped. The current
/// stage carries no figure: the Mac's own open line says how long, under
/// the rail. Pure: no view state, no network.
enum CardJourney {
    enum Stage: Int, CaseIterable {
        case idea, plan, build, check, done

        var label: String {
            switch self {
            case .idea: return "IDEA"
            case .plan: return "PLAN"
            case .build: return "BUILD"
            case .check: return "CHECK"
            case .done: return "DONE"
            }
        }

        var spoken: String { label.capitalized }
    }

    /// `stopped` and `skipped` are the run rails' alone (below): the
    /// build's journey never draws either.
    enum Mark: Equatable { case passed, current, ahead, stopped, skipped }

    struct Step: Identifiable, Equatable {
        let stage: Stage
        let mark: Mark
        /// `"12m"` for a passed stage with both ends witnessed, else `""`.
        let time: String
        /// On Check alone, for a card in Done that is not done yet
        /// (`notDone`): why, and the rail turns down there instead of on
        /// to Done. Empty everywhere else.
        var diverted: [String] = []
        var id: Int { stage.rawValue }
    }

    /// Why a card in Done is not done yet: a hand check still due. Empty
    /// for a card that is done, and for every card outside Done. From the
    /// board card alone. **A branch not on main is not a reason** (14 Dec
    /// 2026): Review & merge is its own workflow with its own rail
    /// (`runRails`), and a card whose work is finished and waiting for that
    /// press has reached Done — turning it off at Check read as unfinished.
    static func notDone(_ card: BoardCard) -> [String] {
        guard card.column == "done" else { return [] }
        var why: [String] = []
        if card.manualCheckDue { why.append("manual check") }
        return why
    }

    /// The stage a timeline moment belongs to; nil for a moment that marks
    /// no stage (asks, queue moves, a refused start).
    static func stage(forKind kind: String) -> Stage? {
        switch kind {
        case "created": return .idea
        case "refine_started", "refine_ended", "plan_attached", "plan_approved":
            return .plan
        case "started", "picked_up", "restarted": return .build
        case "ended", "manual_flagged", "manual_cleared":
            return .check
        // `submitted` is an agent's own close, written at the instant it
        // moved the card to Done: the move into Done, not a check. A review
        // and an acceptance happen on a card already in Done.
        case "submitted", "moved_done", "reviewed", "accepted": return .done
        default: return nil
        }
    }

    /// Where the card stands now, from the board card alone.
    static func current(_ card: BoardCard) -> Stage {
        if card.isRefining { return .plan }
        switch card.column {
        case "prep":
            return .idea
        case "backlog":
            // A planned card is waiting to be built; an unplanned one (or a
            // scout, which has no plan) still has its plan ahead of it.
            return card.planPath.isEmpty && !card.isScout ? .plan : .build
        case "in_progress":
            if card.isInFlight || card.isQueued { return .build }
            let checking = card.linkState == "ended"
                || !card.manualSteps.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            return checking ? .check : .build
        case "done":
            return .done
        default:
            return .idea
        }
    }

    static func steps(card: BoardCard, report: CardTimelineReport?) -> [Step] {
        let now = current(card)
        let why = notDone(card)
        var first: [Stage: Double] = [:]
        for step in report?.steps ?? [] {
            guard step.observed, let at = step.at, at > 0,
                  let stage = stage(forKind: step.kind),
                  first[stage] == nil else { continue }
            first[stage] = at
        }
        return Stage.allCases.map { stage in
            let mark: Mark = stage.rawValue < now.rawValue ? .passed
                : (stage == now ? .current : .ahead)
            var time = ""
            if mark == .passed, let start = first[stage] {
                let next = Stage.allCases
                    .filter { $0.rawValue > stage.rawValue && $0.rawValue <= now.rawValue }
                    .compactMap { first[$0] }
                    // Strictly after: a stage whose next one began the same
                    // second took no witnessed time, and "0s" would be a
                    // guess; an earlier one (a reopened card) is not an end.
                    .filter { $0 > start }
                    .min()
                if let next {
                    time = CardTimeline.elapsed(next - start)
                }
            }
            // Not done yet: Check is where it turned off, Done is still
            // ahead — never ticked.
            if !why.isEmpty && stage == .done {
                return Step(stage: stage, mark: .ahead, time: "")
            }
            return Step(stage: stage, mark: mark, time: time,
                        diverted: stage == .check ? why : [])
        }
    }

    /// Everything the Mac's open line (`card_timeline.open_state`) reads
    /// off the card, as one string: when it changes, the timeline is worth
    /// asking for again. Never the minute, so an open sheet does not poll.
    static func fetchKey(_ card: BoardCard) -> String {
        [card.id, card.column, card.linkState, card.refineState,
         card.queueState, String(card.revision), card.planPath,
         String(card.manualSteps.isEmpty), card.closedBy,
         card.reviewedAt.map { String($0) } ?? "",
         card.queuedAt.map { String($0) } ?? "",
         card.outcomeStatus, String(card.outcomeRevision),
         String(card.runStepCount)]
            .joined(separator: "|")
    }

    /// What the run reported about itself, as the rail draws it
    /// (`card_run_steps.py`): a check's verdict, or a repair round. Declared
    /// by the run, never observed; an unknown verdict reads hollow.
    enum Tone: Equatable { case pass, warn, block, skipped, repair }

    struct CheckMark: Identifiable, Equatable {
        let id: Int
        let step: String
        let tone: Tone
        /// A repair round's digit; empty on every check.
        let text: String
        /// The daemon's own words for the mark.
        let label: String
    }

    /// One mark per reported check under Check, in the order they happened,
    /// from the timeline's `run_path` alone. The handoff is the summary
    /// line's, never a dot. Empty when the run reported nothing.
    static func checkMarks(_ report: CardTimelineReport?) -> [CheckMark] {
        var out: [CheckMark] = []
        for mark in report?.runPath?.marks ?? [] where mark.step != "handoff" {
            let tone: Tone
            switch mark.verdict {
            case "pass": tone = .pass
            case "warn": tone = .warn
            case "block": tone = .block
            case "repair": tone = .repair
            default: tone = .skipped
            }
            out.append(CheckMark(id: out.count, step: mark.step, tone: tone,
                                 text: tone == .repair ? String(mark.round) : "",
                                 label: mark.label))
        }
        return out
    }

    /// The marks as one sentence for a screen reader.
    static func spokenMarks(_ marks: [CheckMark]) -> String {
        guard !marks.isEmpty else { return "" }
        let parts = marks.map { mark -> String in
            let name = String(mark.step.prefix(1)).uppercased()
                + String(mark.step.dropFirst())
            switch mark.tone {
            case .pass: return name + " pass"
            case .warn: return name + " warn"
            case .block: return name + " block"
            case .skipped: return name + " skipped"
            case .repair: return "repair round " + mark.text
            }
        }
        return "Checks: " + parts.joined(separator: "; ")
    }

    /// The word under a stop: the passed stop's time, "now" on the current
    /// one — and a tick on Done, where the journey has ended, not paused.
    static func timeWords(_ step: Step) -> String {
        guard step.mark == .current else { return step.time }
        return step.stage == .done ? "✓" : "now"
    }

    /// The whole rail as one sentence for a screen reader.
    static func spoken(_ steps: [Step]) -> String {
        let parts = steps.map { step -> String in
            switch step.mark {
            case .passed:
                return step.stage.spoken + ", passed"
                    + (step.time.isEmpty ? "" : ", took " + step.time)
            case .current:
                return step.stage.spoken + (step.stage == .done ? ", reached" : ", now")
            case .ahead:
                return step.stage.spoken + ", ahead"
            case .stopped:
                return step.stage.spoken + ", stopped"
            case .skipped:
                return step.stage.spoken + ", skipped"
            }
        }
        let why = steps.flatMap(\.diverted)
        return "Journey. " + parts.joined(separator: "; ")
            + (why.isEmpty ? "" : "; not done: " + why.joined(separator: ", "))
    }

    // MARK: The other runs' rails

    /// The other runs a card goes through, each drawn as its own rail beside
    /// the build's journey and labelled by its kind: the planning run
    /// (Refine), Review & merge, and Deploy. A rail's stops are the steps
    /// Dark Army itself sees that run take — never a step only the
    /// assistant's own words could tell — and where it stands comes from the
    /// board card (for Deploy, the project's newest run), never a clock. A
    /// step the run passed by without taking (a merge nobody reviewed) is
    /// `.skipped`; the step a run ended on without finishing is `.stopped`.
    enum RunKind: String, CaseIterable {
        case prep, reviewMerge, deploy

        var title: String {
            switch self {
            case .prep: return "PREP"
            case .reviewMerge: return "REVIEW & MERGE"
            case .deploy: return "DEPLOY"
            }
        }
    }

    struct Stop: Identifiable, Equatable {
        let index: Int
        let label: String
        let mark: Mark
        var id: Int { index }
    }

    struct RunRail: Identifiable, Equatable {
        let kind: RunKind
        let stops: [Stop]
        /// One line under the rail: the daemon's own words where it wrote
        /// some (`merge_line`, the deploy run's line), else nil.
        let caption: String?
        var id: String { kind.rawValue }
    }

    static let prepLabels = ["START", "INTERVIEW", "PLAN", "FILED"]
    static let reviewMergeLabels = ["START", "REVIEW", "VERDICT", "MERGE", "MERGED"]
    static let deployLabels = ["REVIEW", "FIX", "SECURITY", "COMMIT", "PUSH"]

    /// The stops before `at` passed, `at` itself `mark`, the rest ahead; an
    /// index in `skipped` reads skipped wherever it falls.
    static func stops(_ labels: [String], at: Int, mark: Mark,
                      skipped: Set<Int> = []) -> [Stop] {
        labels.enumerated().map { index, label in
            let drawn: Mark
            if skipped.contains(index) {
                drawn = .skipped
            } else if index < at {
                drawn = .passed
            } else if index == at {
                drawn = mark
            } else {
                drawn = .ahead
            }
            return Stop(index: index, label: label, mark: drawn)
        }
    }

    /// The planning run's rail, on a Prep or Backlog card being or already
    /// planned: START (Refine pressed, the terminal opening) → INTERVIEW (the
    /// session live, no planner yet) → PLAN (`bc-planner` seen on the card's
    /// trail) → FILED (the plan attached). `planner` is whether the trail
    /// names the planner: the two clients keep the trail in different shapes.
    static func prepRail(card: BoardCard, planner: Bool,
                         report: CardTimelineReport?) -> RunRail? {
        guard !card.isScout, card.column == "prep" || card.column == "backlog" else {
            return nil
        }
        let labels = prepLabels
        if !card.planPath.isEmpty {
            return RunRail(kind: .prep, stops: stops(labels, at: 3, mark: .current),
                           caption: planningTook(report).map { "Planned in " + $0 })
        }
        let reached = planner ? 2 : 1
        switch card.refineState {
        case "dispatching":
            return RunRail(kind: .prep, stops: stops(labels, at: 0, mark: .current),
                           caption: nil)
        case "live":
            return RunRail(kind: .prep, stops: stops(labels, at: reached, mark: .current),
                           caption: nil)
        case "ended":
            return RunRail(kind: .prep, stops: stops(labels, at: reached, mark: .stopped),
                           caption: "Planning ended without a plan")
        default:
            return nil
        }
    }

    /// How long the planning took, where the timeline witnessed both its
    /// start and the plan's attaching; nil otherwise.
    static func planningTook(_ report: CardTimelineReport?) -> String? {
        let steps = report?.steps ?? []
        guard let start = steps.first(where: { $0.kind == "refine_started" && $0.observed })?.at,
              let end = steps.last(where: { $0.kind == "plan_attached" && $0.observed })?.at,
              end > start else { return nil }
        return CardTimeline.elapsed(end - start)
    }

    /// The Review & merge rail, on a Done card once a Review & merge or a
    /// merge has begun: START (pressed, waiting its turn or for the card's
    /// finished assistant to close) → REVIEW (the helper at work — the main
    /// line brought in, the review, its fixes and the tests, one terminal
    /// Dark Army sees as one step) → VERDICT (SHIP or STOP) → MERGE →
    /// MERGED. `review_merge_phase` names the step a running press is on;
    /// the stored merge state and verdict name the rest. A merge pressed
    /// with no review skips the first three.
    static func reviewMergeRail(card: BoardCard) -> RunRail? {
        guard card.column == "done" else { return nil }
        let labels = reviewMergeLabels
        let line: String? = card.mergeLine.isEmpty ? nil : card.mergeLine
        let verdict = card.reviewVerdict
        let unreviewed: Set<Int> = verdict.isEmpty ? [0, 1, 2] : []
        if card.mergeState == "merged" {
            return RunRail(kind: .reviewMerge,
                           stops: stops(labels, at: 4, mark: .current, skipped: unreviewed),
                           caption: line)
        }
        if card.mergeState == "merging" || card.mergeState == "queued" || card.mergeFixRunning {
            return RunRail(kind: .reviewMerge,
                           stops: stops(labels, at: 3, mark: .current, skipped: unreviewed),
                           caption: line)
        }
        switch card.reviewMergePhase {
        case "waiting":
            return RunRail(kind: .reviewMerge, stops: stops(labels, at: 0, mark: .current),
                           caption: line)
        case "reviewing":
            return RunRail(kind: .reviewMerge, stops: stops(labels, at: 1, mark: .current),
                           caption: line ?? "Bringing main in, reviewing, fixing and testing on the card branch")
        case "approved":
            return RunRail(kind: .reviewMerge, stops: stops(labels, at: 3, mark: .current),
                           caption: line)
        default:
            break
        }
        if verdict == "stop" {
            let approved = card.limitsStop == "approved" && card.mergeState.isEmpty
            return RunRail(kind: .reviewMerge,
                           stops: stops(labels, at: 2, mark: approved ? .current : .stopped),
                           caption: line ?? CardMerge.limitsReason(card.limitsStop)?.headline
                               ?? "The review said STOP")
        }
        if CardMerge.stopStates.contains(card.mergeState) {
            return RunRail(kind: .reviewMerge,
                           stops: stops(labels, at: 3, mark: .stopped, skipped: unreviewed),
                           caption: line)
        }
        if verdict == "ship" {
            return RunRail(kind: .reviewMerge, stops: stops(labels, at: 3, mark: .current),
                           caption: line ?? "The review said SHIP — ready to merge")
        }
        return nil
    }

    /// The Deploy rail, from a project's newest deploy run (docs/deploy.md):
    /// REVIEW → FIX (every BLOCK and FIX finding; skipped where the review
    /// found none) → SECURITY → COMMIT → PUSH, each the run's own step line.
    /// With no run yet every stop is ahead. The caption is the Deploy
    /// group's own line (`DeployRules.runLine`).
    static func deployRail(run: DeployRun) -> RunRail {
        let labels = deployLabels
        guard !run.id.isEmpty else {
            return RunRail(kind: .deploy, stops: stops(labels, at: -1, mark: .ahead),
                           caption: "Merged to main, not yet on the remote")
        }
        let security = run.steps.first(where: { $0.id == "security" })?.status ?? ""
        let commit = run.steps.first(where: { $0.id == "commit" })?.status ?? ""
        let push = run.steps.first(where: { $0.id == "push" })?.status ?? ""
        var at = 0
        if run.state != "reviewing" {
            if commit == "done" {
                at = 4
            } else if security == "done" {
                at = 3
            } else if security == "started" || security == "failed" || run.findings == 0 {
                at = 2
            } else {
                at = 1
            }
        }
        let failed = security == "failed" || commit == "failed" || commit == "skipped"
            || push == "failed" || push == "skipped"
        let working = run.state == "reviewing" || run.state == "fixing"
        let mark: Mark = push == "done" ? .current
            : (failed || !working ? .stopped : .current)
        let noFix: Set<Int> = at >= 2 && run.findings == 0 ? [1] : []
        return RunRail(kind: .deploy, stops: stops(labels, at: at, mark: mark, skipped: noFix),
                       caption: DeployRules.runLine(run))
    }

    /// Every run rail a card draws beside its journey, in the order the runs
    /// happen. `deploy` is the board's Deploy group: a card listed there
    /// draws its project's rail.
    static func runRails(card: BoardCard, planner: Bool,
                         report: CardTimelineReport?, deploy: DeployGroup) -> [RunRail] {
        var out: [RunRail] = []
        if let rail = prepRail(card: card, planner: planner, report: report) {
            out.append(rail)
        }
        if let rail = reviewMergeRail(card: card) {
            out.append(rail)
        }
        if let project = deploy.projects.first(where: { project in
            project.cards.contains(where: { $0.id == card.id })
        }) {
            // A listed card is not on the remote yet, so a finished run
            // that already pushed was not this card's deploy.
            let run = project.run
            let pushed = run.steps.contains { $0.id == "push" && $0.status == "done" }
            out.append(deployRail(run: pushed && !DeployRules.running(run) ? DeployRun() : run))
        }
        return out
    }

    /// The rail of a session that is itself a deploy run — its row's
    /// origin is `review`, naming the run — or nil.
    static func deployRail(runId: String, deploy: DeployGroup) -> RunRail? {
        guard !runId.isEmpty,
              let project = deploy.projects.first(where: { $0.run.id == runId })
        else { return nil }
        return deployRail(run: project.run)
    }

    /// The word under a run rail's stop: "now" on the current one, a tick
    /// where the run has reached its last stop, "stopped", a dash on a
    /// skipped stop, nothing on a passed or an ahead one.
    static func stopWords(_ stop: Stop, last: Bool) -> String {
        switch stop.mark {
        case .current: return last ? "✓" : "now"
        case .stopped: return "stopped"
        case .skipped: return "–"
        case .passed, .ahead: return ""
        }
    }

    /// A run rail as one sentence for a screen reader.
    static func spoken(_ rail: RunRail) -> String {
        let parts = rail.stops.map { stop -> String in
            let name = stop.label.capitalized
            switch stop.mark {
            case .passed: return name + ", passed"
            case .current:
                return name + (stop.index == rail.stops.count - 1 ? ", reached" : ", now")
            case .ahead: return name + ", ahead"
            case .stopped: return name + ", stopped"
            case .skipped: return name + ", skipped"
            }
        }
        return rail.kind.title.capitalized + ". " + parts.joined(separator: "; ")
    }
}

/// Five stops on one line, the passed ones filled and joined, the current
/// one ringed, the rest faint; each passed stop's time under its name, and
/// the Mac's own open line ("Assistant working · 48m") under the rail.
struct JourneyRail: View {
    let steps: [CardJourney.Step]
    let caption: String?
    var marks: [CardJourney.CheckMark] = []

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("JOURNEY")
                .font(Theme.mono(10))
                .tracking(0.8)
                .foregroundStyle(Theme.dim)
            HStack(alignment: .top, spacing: 0) {
                ForEach(steps) { step in
                    VStack(alignment: .leading, spacing: 4) {
                        HStack(spacing: 0) {
                            dot(step.mark)
                            if step.stage != CardJourney.Stage.allCases.last {
                                Rectangle()
                                    .fill(step.mark == .passed && step.diverted.isEmpty
                                          ? Theme.phosphor : Theme.hair)
                                    .frame(height: 2)
                            }
                        }
                        .frame(height: 12)
                        if step.diverted.isEmpty {
                            Text(step.stage.label)
                                .font(Theme.mono(10, weight: step.mark == .current ? .semibold : .regular))
                                .tracking(0.6)
                                .foregroundStyle(color(step.mark))
                                .fixedSize(horizontal: false, vertical: true)
                            Text(CardJourney.timeWords(step))
                                .font(Theme.mono(10))
                                .foregroundStyle(step.mark == .current ? Theme.phosphorBright : Theme.dim)
                                .fixedSize(horizontal: false, vertical: true)
                            if step.stage == .check && !marks.isEmpty {
                                CheckMarksRow(marks: marks)
                            }
                        } else {
                            // Turned off before Done: the stem runs down
                            // beside Check's words, then out to NOT DONE.
                            HStack(alignment: .top, spacing: 6) {
                                Rectangle().fill(Theme.amber)
                                    .frame(width: 2)
                                    .padding(.leading, 4)
                                VStack(alignment: .leading, spacing: 4) {
                                    Text(step.stage.label)
                                        .font(Theme.mono(10, weight: step.mark == .current ? .semibold : .regular))
                                        .tracking(0.6)
                                        .foregroundStyle(color(step.mark))
                                        .fixedSize(horizontal: false, vertical: true)
                                    Text(CardJourney.timeWords(step))
                                        .font(Theme.mono(10))
                                        .foregroundStyle(step.mark == .current ? Theme.phosphorBright : Theme.dim)
                                        .fixedSize(horizontal: false, vertical: true)
                                    if !marks.isEmpty { CheckMarksRow(marks: marks) }
                                }
                            }
                            .fixedSize(horizontal: false, vertical: true)
                            NotDoneBranch(reasons: step.diverted, size: 11)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            if let caption, !caption.isEmpty {
                Text("> " + caption)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(CardJourney.spoken(steps)
                            + (marks.isEmpty ? "" : ". " + CardJourney.spokenMarks(marks))
                            + ((caption ?? "").isEmpty ? "" : ". " + (caption ?? "")))
    }

    @ViewBuilder private func dot(_ mark: CardJourney.Mark) -> some View {
        switch mark {
        case .passed:
            Circle().fill(Theme.phosphor).frame(width: 10, height: 10)
        case .current:
            Circle().stroke(Theme.phosphorBright, lineWidth: 2)
                .background(Circle().fill(Theme.bg))
                .frame(width: 12, height: 12)
        case .ahead, .skipped:
            Circle().stroke(Theme.faint, lineWidth: 1).frame(width: 10, height: 10)
        case .stopped:
            Circle().fill(Theme.amber).frame(width: 10, height: 10)
        }
    }

    private func color(_ mark: CardJourney.Mark) -> Color {
        switch mark {
        case .passed: return Theme.phosphor
        case .current: return Theme.phosphorBright
        case .ahead, .skipped: return Theme.faint
        case .stopped: return Theme.amber
        }
    }
}

/// The run's own marks under Check: a 6-pt dot per check, green for pass,
/// amber for a warning, red for a block and hollow for a skipped one, and a
/// small amber digit for each repair round. Wraps at six a line so Check's
/// column is never widened; draws nothing when the run reported nothing.
struct CheckMarksRow: View {
    let marks: [CardJourney.CheckMark]
    private let perLine = 6

    var body: some View {
        let lines = stride(from: 0, to: marks.count, by: perLine).map {
            Array(marks[$0..<min($0 + perLine, marks.count)])
        }
        VStack(alignment: .leading, spacing: 3) {
            ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
                HStack(spacing: 3) {
                    ForEach(line) { mark in glyph(mark) }
                }
            }
        }
    }

    @ViewBuilder private func glyph(_ mark: CardJourney.CheckMark) -> some View {
        switch mark.tone {
        case .pass: Circle().fill(Theme.phosphor).frame(width: 6, height: 6)
        case .warn: Circle().fill(Theme.amber).frame(width: 6, height: 6)
        case .block: Circle().fill(Theme.alarm).frame(width: 6, height: 6)
        case .skipped: Circle().stroke(Theme.faint, lineWidth: 1).frame(width: 6, height: 6)
        case .repair: Text(mark.text).font(Theme.mono(9)).foregroundStyle(Theme.amber)
        }
    }
}

/// Where a card in Done that is not done yet turns off the journey: the
/// stem under Check bends right into an amber stop, NOT DONE and why
/// (`CardJourney.notDone`) beside it. Laid out in no width of its own, so
/// the words run on under Done's column instead of widening Check's.
struct NotDoneBranch: View {
    let reasons: [String]
    let size: CGFloat

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            NotDoneElbow()
                .stroke(Theme.amber, lineWidth: 2)
                .frame(width: 14, height: 10)
                .padding(.leading, 4)
            Circle().fill(Theme.amber)
                .frame(width: 10, height: 10)
                .padding(.top, 4)
            VStack(alignment: .leading, spacing: 2) {
                Text("NOT DONE")
                    .font(Theme.mono(size, weight: .semibold))
                    .tracking(0.6)
                    .foregroundStyle(Theme.amber)
                ForEach(reasons, id: \.self) { reason in
                    Text(reason)
                        .font(Theme.mono(size))
                        .foregroundStyle(Theme.amber)
                }
            }
            .padding(.leading, 6)
            .padding(.top, 2)
            .fixedSize(horizontal: false, vertical: true)
        }
        // Wide enough for its words on a phone (two of Done's columns),
        // in no width of its own on the rail.
        .frame(width: 136, alignment: .leading)
        .frame(width: 0, alignment: .leading)
    }
}

/// The stem's bend: straight down from the top, then right along the
/// middle of the amber stop.
struct NotDoneElbow: Shape {
    func path(in rect: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: 1, y: 0))
        p.addLine(to: CGPoint(x: 1, y: rect.maxY - 1))
        p.addLine(to: CGPoint(x: rect.maxX, y: rect.maxY - 1))
        return p
    }
}

/// One other run's rail (`CardJourney.RunRail`: Prep, Review & merge,
/// Deploy) drawn as the journey is — its kind as the heading, the stops on
/// one line, a stopped one amber, skipped and ahead faint, the stop's word
/// under its name and the run's own line under the rail. No press anywhere
/// in it, so it is spoken as one sentence (`CardJourney.spoken`).
struct RunRailView: View {
    let rail: CardJourney.RunRail

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(rail.kind.title)
                .font(Theme.mono(10))
                .tracking(0.8)
                .foregroundStyle(Theme.dim)
            HStack(alignment: .top, spacing: 0) {
                ForEach(rail.stops) { stop in
                    let last = stop.index == rail.stops.count - 1
                    VStack(alignment: .leading, spacing: 4) {
                        HStack(spacing: 0) {
                            dot(stop.mark)
                            if !last {
                                Rectangle()
                                    .fill(stop.mark == .passed ? Theme.phosphor : Theme.hair)
                                    .frame(height: 2)
                            }
                        }
                        .frame(height: 12)
                        Text(stop.label)
                            .font(Theme.mono(10, weight: stop.mark == .current ? .semibold : .regular))
                            .tracking(0.6)
                            .foregroundStyle(color(stop.mark))
                            .fixedSize(horizontal: false, vertical: true)
                        Text(CardJourney.stopWords(stop, last: last))
                            .font(Theme.mono(10))
                            .foregroundStyle(stop.mark == .current ? Theme.phosphorBright
                                             : (stop.mark == .stopped ? Theme.amber : Theme.dim))
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            if let caption = rail.caption, !caption.isEmpty {
                Text("> " + caption)
                    .font(Theme.mono(12))
                    .foregroundStyle(rail.stops.contains { $0.mark == .stopped }
                                     ? Theme.amber : Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(CardJourney.spoken(rail)
                            + ((rail.caption ?? "").isEmpty ? "" : ". " + (rail.caption ?? "")))
    }

    @ViewBuilder private func dot(_ mark: CardJourney.Mark) -> some View {
        switch mark {
        case .passed:
            Circle().fill(Theme.phosphor).frame(width: 10, height: 10)
        case .current:
            Circle().stroke(Theme.phosphorBright, lineWidth: 2)
                .background(Circle().fill(Theme.bg))
                .frame(width: 12, height: 12)
        case .ahead, .skipped:
            Circle().stroke(Theme.faint, lineWidth: 1).frame(width: 10, height: 10)
        case .stopped:
            Circle().fill(Theme.amber).frame(width: 10, height: 10)
        }
    }

    private func color(_ mark: CardJourney.Mark) -> Color {
        switch mark {
        case .passed: return Theme.phosphor
        case .current: return Theme.phosphorBright
        case .ahead, .skipped: return Theme.faint
        case .stopped: return Theme.amber
        }
    }
}
