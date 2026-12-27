import SwiftUI
import UIKit

/// Which of the agent detail's two tabs is on show, and the pure rules that
/// decide whether there are tabs at all.
///
/// A session on a terminal Dark Army hosts has two things worth reading — the
/// live screen and everything the pane showed before hosted terminals arrived
/// — and one pane to draw them in. These are the tabs. **Details is the
/// default for a session with no memory**: the phone remembers a page per
/// agent (`AgentScreen`, `AgentPageMemory` in `PhonePlace.swift`), never the
/// stream tab, so this enum keeps only `defaultTab`.
///
/// `terminalAttached` is the whole of the stream's lifetime, because not
/// drawing `TerminalPane` *is* the disconnect: its `.onDisappear` hands the
/// pty's width back to the phone and its `dismantleNSView` cancels the
/// socket. Nothing on the daemon changes.
enum DetailTab: String, CaseIterable {
    case details = "Details"
    case card = "Card"
    case terminal = "Terminal"

    /// What a fresh open lands on, always.
    static let defaultTab: DetailTab = .details

    /// The tabs a row offers, in order: Details always, Card where the
    /// session is on a board card, Terminal where Dark Army hosts it.
    static func tabs(hosted: Bool, carded: Bool) -> [DetailTab] {
        allCases.filter { $0 == .details || ($0 == .card && carded) || ($0 == .terminal && hosted) }
    }

    /// A row with only Details has nowhere to switch to and draws no tab
    /// bar at all.
    static func showsTabBar(hosted: Bool, carded: Bool = false) -> Bool {
        tabs(hosted: hosted, carded: carded).count > 1
    }

    /// The tab actually drawn. A row that *stops* being hosted mid-view
    /// cannot leave a dead Terminal tab selected, nor a row that leaves its
    /// card a dead Card tab: the pane falls back to Details.
    static func pane(hosted: Bool, tab: DetailTab, carded: Bool = true) -> DetailTab {
        tabs(hosted: hosted, carded: carded).contains(tab) ? tab : .details
    }

    /// Whether the live screen is on show — and so whether the stream is
    /// connected and the Mac is holding that terminal's width.
    static func terminalAttached(hosted: Bool, tab: DetailTab) -> Bool {
        hosted && tab == .terminal
    }
}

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

/// What one agent last said, in a sheet opened from its row.
///
/// The sheet leads with the name, one status line (`AgentSheetLead.statusLine`:
/// what it is doing, for how long, how full its context is) and the card
/// chip, then what needs a press — permission asks, notification cards and
/// the low-priority offer at full shape, then Close, Hide, Stop and Delete as
/// one row of small armed buttons whose sentence shows only while armed. At
/// half height the still is compact (`AgentSheetLead.stillSize`); dragged up,
/// it is the large one. A waiting agent's question sits above its answer
/// controls on the Conversation screen, where every open lands.
/// A hosted terminal opens full screen because its keyboard needs the height;
/// Done returns to these details and releases the terminal watch.
///
/// Details is the panel's `StdoutPane` at phone measure — its header line and
/// its body ladder, with the origin lines and the cast quote above the facts.
/// The agent's last message is drawn as a *document* through the phone's own
/// `MarkdownText`. Every verb is absent where the Mac says this row cannot.
///
/// A row on a terminal Dark Army hosts gets two tabs under its identity
/// line, `DetailTab`: **Details** — the ladder above — and **Terminal**, the
/// live screen (`PhoneTerminalPane`, `TerminalPane.swift`) filling everything
/// under a compact strip of what still needs a press, which the phone types
/// straight into. Details is where every open lands, and the phone asks for
/// the terminal only while the Terminal tab is showing.
/// `@MainActor` for the same reason as `PhoneCardDetailView`: a press's
/// mark is `@State`, and a task started from a method must write it on
/// the main actor for the redraw to follow.
@MainActor
struct AgentDetailView: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @Environment(\.phoneSheetEntry) private var sheetEntry
    @Environment(\.phoneSheetDetent) private var sheetDetent
    @Environment(\.decryptFeedback) private var decryptFeedback
    let seed: Agent
    let category: Category
    @ObservedObject var client: PhoneClient
    var targetRequestId: String? = nil
    @Environment(\.dismiss) private var dismiss
    @StateObject private var arm = Arm()
    /// Allow and Deny held five seconds behind Undo, one instance with
    /// Needs you and Comm (UI audit B2).
    @ObservedObject private var verdicts = VerdictHold.shared
    @State private var note = ""
    /// When this screen last sent Rebuild & restart (epoch seconds), so
    /// `RebuildRules` claims "Rebuilt at" only for a finish after it.
    @State private var rebuildPressedAt: Double?
    @State private var hideAccepted = false
    /// A confirmed Delete is in the queue. The screen stays up while the
    /// press is in play — a refusal from the Mac's re-check has to land
    /// somewhere — and pops only once the row is gone from the snapshot,
    /// or the mark leaves with no words against it.
    @State private var deleteQueued = false
    /// Which permission behavior ("allow"/"deny") fired the verdict that is
    /// out — the two buttons share one verb, so the in-flight record alone
    /// cannot say which of them should read SENDING….
    @State private var sendingBehavior: String?
    /// The verb whose confirmed press is the one settling. `settlingHere`
    /// is shared by Stop, Close and Delete, so a cursor that read it alone
    /// would say "closing the terminal" after a confirmed Stop.
    @State private var settledAs: String?
    @ObservedObject private var dictation = DictationEngine.shared
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    /// Reduce Motion, handed to every `Motion` call on this screen.
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// Which tab a hosted row is showing. Not persisted and never remembered:
    /// it follows the page (`screen`), and the phone's per-session memory is
    /// the page (`AgentScreen`, `PhonePlace.swift`), never the stream tab.
    @State private var hostedTab: DetailTab = DetailTab.defaultTab
    /// Which screen the phone's own container is showing. A fresh open is the
    /// agent's remembered page (this app run only), else Main; the sheet rung
    /// remembers the page for Back and for the saved place (`docs/phone-contract.md`, *The phone comes back where you left
    /// it*).
    @State private var screen: AgentScreen = AgentScreen.defaultScreen
    /// Whether the strip above the live terminal is unfolded. Starts folded
    /// so the screen is the terminal; see `terminalScreen`.
    @State private var stripOpen = false
    /// The card's timeline for the journey rail on Main, the id of the card
    /// it belongs to, and the phone's clock when it arrived — so the open
    /// line ages from the Mac's own `generated_at` without asking again.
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

    /// The terminal the full-screen cover shows when a swipe or a dot moved
    /// it off the sheet's own agent; nil is the seed. Written only by
    /// `showTerminal` and the cover's `.onDisappear`.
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
    /// or landed and waiting for the snapshot — or nil. Feeds the
    /// per-button label swaps alone: a press is queued, not awaited, so no
    /// control on this screen dims on it.
    private var outAction: String? {
        client.queuedAction(for: agent.sessionId)
    }

    /// The word the pressed control wears — QUEUED, SENDING…, SENT.
    private var mark: String {
        client.queueMark(for: agent.sessionId) ?? "SENDING…"
    }

    /// The same word as a screen reader says it — "Queued", "Sending",
    /// "Sent" — never "Sending" for a control drawn QUEUED.
    private var spokenMark: String { Receipt.spoken(mark: mark) }

    /// A confirmed Stop / Close / Delete the Mac accepted, held until the
    /// snapshot stops listing the agent — so a Mac that takes a few seconds
    /// to comply never reads as a dropped press.
    private var settlingHere: Bool {
        client.settling.contains(agent.sessionId)
    }

    /// The row is leaving — a confirmed Stop / Close / Delete the Mac
    /// accepted, or a Hide it accepted — and the screen dims with it. A
    /// press merely in play is **not** busy: a press is queued, not
    /// awaited, and a second identical one is turned away by the queue.
    private var busy: Bool { settlingHere || hideAccepted }

    private var rowPresent: Bool {
        client.agent(session: shownSession) != nil
    }

    private func leaveHiddenDetail() {
        if hideAccepted && !rowPresent { dismiss() }
        // The press is queued, not awaited: the recovery waits until the
        // hide has left the queue (landed, or refused — the note then
        // carries the Mac's words) and its settling hold has ended.
        if hideAccepted && rowPresent && !settlingHere
            && outAction != PhoneActions.hideSession {
            hideAccepted = false
            // The Mac's own refusal, where it gave one, is the note; the
            // generic sentence is for a hide it accepted and never applied.
            if client.queueNote(for: agent.sessionId) == nil {
                note = "The Mac still lists this thread; it may have changed since you hid it."
            }
        }
    }

    /// The session's note is one per scope and this screen holds two
    /// readers of it: the answer box it contains takes an answer's or a
    /// reply's refusal (`QueueNote.isAnswer`), this screen every other
    /// verb's — a refused Stop under the actions, never under the answer
    /// buttons as well. Reading is drawing: only the reader that draws it
    /// reads it, so the box's refusal is not aged off by this screen.
    private func takeNote(_ queued: QueueNote?) {
        guard let queued, !queued.isAnswer else { return }
        note = queued.text
        client.readQueueNote(for: agent.sessionId)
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

    /// Whether the lead still is tucked away on Main: a tap on the name
    /// tucks it or brings it back.
    @State private var photoTucked = false

    /// A keyboard is up over this sheet (not the terminal cover's). The
    /// conversation page scrolls its answer box above it (`typing:`), so
    /// SEND is always in reach (25 Sep 2026); nothing is folded away —
    /// off Main the only fixed line is the card's title.
    @State private var keyboardUp = false

    var body: some View {
        VStack(spacing: 0) {
            // The tabs lead the sheet: Main first (the lead and the verbs),
            // then Terminal (the chat) and Details.
            PhoneAgentScreenBar(screen: $screen, hosted: hostedTerminal,
                                needsPress: TerminalStrip.needsPress(
                                    prompts: prompts.count,
                                    questions: agent.questionList.count))
                .padding(.horizontal, 14)
                .padding(.top, 8)
                .padding(.bottom, 8)
            let pane = AgentScreen.pane(hosted: hostedTerminal, screen: screen)
            // Off Main, the only fixed line is the card's title; everything
            // under it is one scrolling page.
            if AgentScreen.titleOnly(pane) {
                titleLine
                Rectangle().fill(Theme.hair).frame(height: 1)
            }
            switch pane {
            case .main:
                mainScreen
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            case .conversation, .terminal:
                // The chat; under the raw cover too, so closing the cover
                // lands back on it.
                ConversationScreen(
                    agent: agent, stopped: stopped, client: client,
                    retainedReply: sheetEntry?.replyDraft(for: agent.sessionId),
                    typing: keyboardUp,
                    running: liveCategory == .running,
                    ended: liveCategory == .finished || liveCategory == .abandoned,
                    waiting: !prompts.isEmpty || !agent.questionList.isEmpty,
                    onRaw: AgentScreen.offersRaw(hosted: hostedTerminal)
                        ? { openRaw() } : nil,
                    close: agent.canClose
                        ? ConversationClose(label: closeLabel,
                                            armed: arm.close != nil && !closeInPlay,
                                            busy: busy,
                                            press: pressClose,
                                            cancel: { arm.disarm() })
                        : nil)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            case .details:
                detailsScreen
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
        .overlay(ScanlineOverlay())
        .animation(Motion.animation(.easeOut(duration: 0.2), reduced: reduceMotion),
                   value: keyboardUp)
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
        .fullScreenCover(isPresented: terminalCover) {
            terminalScreen
                .environment(\.decryptActive, true)
                .onAppear { sheets.terminalPresented = true; syncWatch() }
                .onDisappear {
                    sheets.terminalPresented = false
                    client.watchTerminal(nil)
                    // Done on a terminal swiped to lands on that agent's own
                    // page: once the cover is gone, the rung follows.
                    if let next = TerminalPages.rungAfterCover(seed: seed.sessionId,
                                                               shown: shownSession),
                       sheets.topState?.id == sheetEntry?.id {
                        DispatchQueue.main.async {
                            if !TerminalSwitcher.open(next, client: client, sheets: sheets,
                                                      replacing: true) {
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
            // Arrival: the fold follows the agent now shown, and the one
            // watched stream follows it too.
            stripOpen = TerminalStrip.needsPress(prompts: prompts.count,
                                                 questions: agent.questionList.count)
            syncWatch()
        }
        .onChange(of: client.snapshot.generatedAt) { _, _ in
            leaveHiddenDetail()
            leaveDeletedDetail()
        }
        .onChange(of: client.snapshot.permissions.map(\.requestId)) { _, ids in
            // An ask answered elsewhere (the Mac, the Lock Screen) drops its
            // held verdict unsent rather than sending it into a refusal.
            verdicts.keep(only: ids)
        }
        .onChange(of: settlingHere) { _, settling in
            if !settling { leaveHiddenDetail() }
        }
        .onChange(of: outAction) { _, _ in
            leaveDeletedDetail()
        }
        .onChange(of: client.queueNote(for: reviewMergeSentFor ?? "")) { _, queued in
            // A refused Review & merge from this screen: the Mac answers on
            // the card's scope, and this screen drew the press, so it draws
            // (and reads) the answer under the actions.
            guard let queued, let id = reviewMergeSentFor else { return }
            note = queued.text
            client.readQueueNote(for: id)
            reviewMergeSentFor = nil
        }
        .onChange(of: client.queueNote(for: agent.sessionId)) { _, queued in
            // The Mac's own words about the last press from this screen,
            // arriving after the press was queued. Drawn here is read:
            // the record ages off the QUEUE list as finished business.
            takeNote(queued)
        }
        .onAppear {
            syncWatch()
            // The rung's own page: Main on a fresh open, the page it was on
            // after Back or a restore (`PhoneSheetEntryState.agentScreen`).
            screen = sheetEntry?.agentScreen ?? AgentScreen.defaultScreen(
                supported: client.snapshot.board.conversationSupported)
            hostedTab = AgentScreen.detailTab(screen)
            // A refusal that landed while this screen was not up is still
            // the Mac's last word about this agent: read it on arrival.
            takeNote(client.queueNote(for: agent.sessionId))
            // A new open of this agent's own rung lands on the page it was last
            // left on (memory only, this app run), else Main; the raw screen
            // comes back as the chat, and Details yields to Main while an ask
            // is open.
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
        }
        .onChange(of: client.snapshot.board.conversationSupported) { _, supported in
            // The first live picture after a cold launch flips this; a page
            // chosen or restored is not put back on Main by it.
            if screen == AgentScreen.defaultScreen {
                screen = AgentScreen.defaultScreen(supported: supported)
            }
        }
        .onChange(of: screen) { _, next in
            hostedTab = AgentScreen.detailTab(next)
            // Terminal is remembered as Details: coming back must not
            // re-attach the live socket by itself.
            sheetEntry?.agentScreen = next == .terminal ? AgentScreen.afterRaw : next
            PhonePlaceStore.shared.notePage(next.rawValue, session: agent.sessionId)
        }
        .onChange(of: agent.ownTerminal) { _, _ in
            syncWatch()
        }
        .onChange(of: hostedTab) { _, _ in
            syncWatch()
        }
        .onDisappear {
            arm.disarm()
            dictation.stop()
            // A full-screen cover can hide its presenting view. Its own
            // disappearance releases the watch; opening it must not do so.
            if !terminalCover.wrappedValue { client.watchTerminal(nil) }
        }
    }

    /// The row runs on a terminal Dark Army hosts and the Mac is new enough
    /// to serve its screen: the live terminal is the document.
    private var hostedTerminal: Bool {
        agent.ownTerminal && client.snapshot.board.terminalSupported
    }

    /// Ask for the terminal only while the Terminal tab is actually showing.
    /// The stream follows the tab: on Details the phone stops asking, and the
    /// Mac may take the pty's width back.
    private func syncWatch() {
        if DetailTab.terminalAttached(hosted: hostedTerminal, tab: hostedTab) {
            client.watchTerminal(agent.sessionId)
        } else {
            client.watchTerminal(nil)
        }
    }

    /// Who this is, beside the lead still: name, provider, and one status
    /// line — the fleet row's facts in words. A tap shows or tucks the
    /// still (`photoTucked`). Not the live terminal — that cover keeps
    /// `hostedIdentity` so the emulator keeps the screen.
    private var identity: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 6) {
                Text(nickname)
                    .font(Theme.prose(20, weight: .semibold))
                    .foregroundStyle(Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
                // Which assistant this is — mark and name together, as the
                // Mac's detail header spells it.
                PhoneProviderMark(provider: agent.provider, size: 11)
                    .accessibilityHidden(true)
                Text(PhoneProviderMark.label(for: agent.provider))
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
            }
            // What it is doing, how long, how full: wraps, never capped.
            // `now` is the snapshot's own stamp, so a held picture does not
            // read as fresh.
            let head = PhoneAgentFacts.head(agent: agent, category: liveCategory)
            let now = client.snapshot.generatedAt
            // The shared state mark before the status line; the line's own
            // label already speaks the state, so the mark is hidden.
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                StateMarkView(mark: AgentStateMark(bucket: liveCategory.rawValue), size: 11)
                Text(AgentSheetLead.statusLine(
                    head: head,
                    age: FleetAge.text(startedAt: ageStart, now: now),
                    ctx: AgentSheetLead.ctxText(pct: agent.metrics.ctxUsedPct,
                                                marker: agent.trend.pace?.marker ?? "")))
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(AgentSheetLead.spokenStatus(
                        head: head,
                        age: FleetAge.spoken(startedAt: ageStart, now: now),
                        ctx: AgentSheetLead.spokenCtx(pct: agent.metrics.ctxUsedPct,
                                                      pace: agent.trend.pace?.spoken ?? "")))
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .contentShape(Rectangle())
        .onTapGesture {
            Motion.animate(.easeOut(duration: 0.2), reduced: reduceMotion) {
                photoTucked.toggle()
            }
        }
        .accessibilityAddTraits(.isButton)
        .accessibilityHint(photoTucked ? "Shows the portrait" : "Hides the portrait")
    }

    /// The lead still at full height, beside the text: smaller than a sheet
    /// still so the name, the status and the card read beside it rather
    /// than under it. At half height the still is `AgentSheetLead
    /// .compactStill`; `leadStill` picks by the sheet's detent.
    static let leadPhotoSize: CGFloat = 96

    private var leadStill: CGFloat {
        AgentSheetLead.stillSize(detent: sheetDetent)
    }

    /// The quote on Details: secondary, one line, shrinking to fit.
    static let quoteSize: CGFloat = 10
    static let quoteMinScale: CGFloat = 0.7

    /// Compact face above the live terminal. Stays 40: a sheet-sized still
    /// here would take the screen the emulator is for.
    private var hostedIdentity: some View {
        HStack(spacing: 10) {
            PixelMark(character: Cast.character(for: agent),
                      state: Cast.state(for: agent, category: liveCategory),
                      size: 40)
            VStack(alignment: .leading, spacing: 2) {
                Text(nickname)
                    .font(Theme.prose(20, weight: .semibold))
                    .foregroundStyle(Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
                HStack(spacing: 5) {
                    PhoneProviderMark(provider: agent.provider, size: 11)
                        .accessibilityHidden(true)
                    Text(PhoneProviderMark.label(for: agent.provider))
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                }
            }
        }
    }

    private var terminalCover: Binding<Bool> {
        Binding(get: {
            PhoneSheet.presentsTerminalFullScreen(.agent)
                && DetailTab.terminalAttached(hosted: hostedTerminal, tab: hostedTab)
        }, set: { presented in
            if !presented { dismissTerminal() }
        })
    }

    /// Resign the emulator before the cover comes down. Dismissing a
    /// full-screen cover that still owns the keyboard, from inside a detent
    /// sheet, is the crash — Done and a swipe both come through here.
    private func dismissTerminal() {
        decryptFeedback?.cancel()
        UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder),
                                        to: nil, from: nil, for: nil)
        if hostedTab != .details { hostedTab = .details }
        if screen != AgentScreen.afterRaw { screen = AgentScreen.afterRaw }
    }

    /// A dot, a swipe on the band or VoiceOver's step: show another agent's
    /// terminal in place. The cover stays up and the emulator re-attaches to
    /// the other session; nothing is dismissed or replaced here (the keyboard
    /// lesson). Refused while a confirmed Stop, Close or Delete settles.
    private func showTerminal(_ sid: String) {
        guard sid != shownSession, !busy, !deleteQueued,
              let (row, _) = client.snapshot.agents.row(session: sid) else { return }
        decryptFeedback?.cancel()
        arm.disarm()
        note = ""
        sendingBehavior = nil
        settledAs = nil
        coverSession = sid == seed.sessionId ? nil : sid
        coverSeed = sid == seed.sessionId ? nil : row
    }

    /// The chat's raw-terminal press: the live emulator, full screen. A
    /// screen episode would tick the sheet under the cover it presents.
    private func openRaw() {
        decryptFeedback?.cancel()
        screen = .terminal
    }

    /// The live screen, with what still needs a press **folded above it**.
    /// The strip — the question, the permission buttons, the card verbs —
    /// is one line until a tap or an arriving ask opens it, because with the
    /// emulator's keyboard up the old always-open strip left the terminal a
    /// sliver under the header: the thing the tab is for was the one thing
    /// not on it. Opened, it is still bounded, and the pane takes the rest.
    private var terminalScreen: some View {
        VStack(alignment: .leading, spacing: 0) {
            // The face and name, then the shown terminal's name with one dot
            // per terminal; a sideways swipe on the band pages in place
            // (`TerminalsView`).
            TerminalPagesHeader(entries: TerminalSwitcher.entries(client.snapshot),
                                current: shownSession,
                                fallbackTitle: nickname,
                                lead: { hostedIdentity },
                                pick: { showTerminal($0) })
                .padding(.horizontal, 14)
                .padding(.top, 8)
            HStack(spacing: 8) {
                DecryptButton(action: { dismissTerminal() }) {
                    Text("Done")
                        .font(Theme.mono(13))
                        .frame(minHeight: 44)
                }
                .accessibilityLabel("Done with terminal, return to details")
                Spacer(minLength: 8)
                DecryptButton(action: { stripOpen.toggle() }) {
                    Text(TerminalStrip.foldLabel(open: stripOpen,
                                                 prompts: prompts.count,
                                                 questions: agent.questionList.count))
                        .font(Theme.mono(13))
                        .foregroundStyle(TerminalStrip.needsPress(prompts: prompts.count,
                                                                  questions: agent.questionList.count)
                                         ? Theme.phosphorBright : Theme.dim)
                        .frame(minHeight: 44)
                }
                .accessibilityLabel(stripOpen ? "Hide the controls" : "Show the controls")
            }
            .buttonStyle(.plain)
            .padding(.horizontal, 14)
            if stripOpen {
                ScrollView {
                    VStack(alignment: .leading, spacing: 10) {
                        questionLead
                        verbs
                        actions
                    }
                    .padding(.horizontal, 14)
                    .padding(.bottom, 8)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxHeight: dynamicTypeSize.isAccessibilitySize
                       ? Self.hostedStripMaxHeightLarge : Self.hostedStripMaxHeight)
                .fixedSize(horizontal: false, vertical: true)
            }
            Rectangle().fill(Theme.hair).frame(height: 1)
            PhoneTerminalPane(agent: agent, client: client)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .background(Theme.bg)
        .foregroundStyle(Theme.phosphor)
        .overlay(ScanlineOverlay())
        // An ask that arrives while the screen is up opens the strip once;
        // a person may fold it again and the fold holds until the next ask.
        .onChange(of: TerminalStrip.needsPress(prompts: prompts.count,
                                               questions: agent.questionList.count)) { _, needs in
            if needs { stripOpen = true }
        }
    }

    /// Main: the sheet's lead as one scrolling page — the still beside who
    /// this is and the card, then every verb, unbounded: the page scrolls,
    /// so no strip has to cap them.
    private var mainScreen: some View {
        ScrollView {
            // A column of cards, the board's and Fleet's tile shape
            // (`phoneTile`): who, what needs you, progress, the journey and
            // the verbs, each its own rounded card.
            VStack(alignment: .leading, spacing: 8) {
                if client.refreshing {
                    AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                     spoken: "Checking with the Mac")
                        .id("refresh")
                }
                HStack(alignment: .top, spacing: 12) {
                    if !photoTucked {
                        PixelMark(character: Cast.character(for: agent),
                                  state: Cast.state(for: agent, category: liveCategory),
                                  size: leadStill)
                            .transition(.opacity)
                            .accessibilityHidden(true)
                    }
                    VStack(alignment: .leading, spacing: 6) {
                        identity
                        cardLead
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 12)
                .phoneTile()
                // An open question (an `AskUserQuestion` dialog) leads Main
                // with its answers, so it is answered where the sheet opens
                // rather than a tab away (13 Dec 2026). The answer buttons
                // only: the free-text reply stays on Terminal and Details.
                if questionHere {
                    PhoneNeedsYouBox(kind: "QUESTION") {
                        questionLead
                        AnswerBox(agent: agent, stopped: stopped, client: client,
                                  terminalWins: true,
                                  retainedReply: sheetEntry?.replyDraft(for: agent.sessionId))
                    }
                }
                // What needs a person leads, in amber, with its answers.
                if needsYouHere {
                    PhoneNeedsYouBox(kind: prompts.isEmpty ? "NOTICE" : "PERMISSION") {
                        askVerbs
                    }
                }
                if let estimate = boardCard?.runEstimate {
                    PhoneProgressBand(estimate: estimate)
                }
                journey
                runRails
                messageQueueBlock
                if needsYouHere ? hasQuietVerbs : hasVerbs {
                    VStack(alignment: .leading, spacing: 10) {
                        if needsYouHere { quietVerbs } else { verbs }
                    }
                    .padding(.horizontal, 14)
                    .padding(.vertical, 12)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .phoneTile()
                }
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .scrollDismissesKeyboard(.interactively)
        .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
        .tint(Theme.phosphor)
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
                    .foregroundStyle(queue.hasUndelivered ? Theme.attention : Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                ForEach(Array(queue.items.enumerated()), id: \.offset) { _, item in
                    VStack(alignment: .leading, spacing: 1) {
                        Text(item.label + " · " + item.status)
                            .font(Theme.mono(12))
                            .foregroundStyle(item.undelivered ? Theme.attention : Theme.text)
                            .fixedSize(horizontal: false, vertical: true)
                        if !item.excerpt.isEmpty {
                            Text(item.excerpt)
                                .font(Theme.prose(13))
                                .foregroundStyle(Theme.dim)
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
                        .foregroundStyle(Theme.dim)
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
            .padding(.horizontal, 14)
            .frame(maxWidth: .infinity, alignment: .leading)
        } else if let card = boardCard, !cardLine.isEmpty {
            let key = CardJourney.fetchKey(card)
            let report = journeyCardId == card.id ? journeyReport : nil
            let current = journeyHeldKey == key ? report : nil
            TimelineView(.everyMinute) { context in
                JourneyRail(
                    steps: CardJourney.steps(card: card, report: report),
                    caption: current.flatMap { report in
                        report.generatedAt <= 0 ? nil : CardTimeline.openLine(
                            report,
                            now: report.generatedAt
                                + max(0, context.date.timeIntervalSince(journeyFetchedAt)))
                    },
                    marks: CardJourney.checkMarks(report))
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .phoneTile()
            .task(id: key) { await loadJourney(card, key: key) }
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
                    report: journeyCardId == card.id ? journeyReport : nil,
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

    /// The card read the card screen makes, for its timeline alone — asked
    /// only when the card has moved on since the held report
    /// (`CardJourney.fetchKey`), so a return to Main reads nothing. A Mac
    /// without the timeline, or a read that failed, keeps the stage times
    /// held and draws no open line; a read overtaken by a newer one (the
    /// task cancelled, or the card moved on) is dropped.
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

    /// The one line kept above every tab but Main: the card's title (a tap
    /// opens the card), else what the session is on, else its name. Wraps,
    /// never clipped.
    @ViewBuilder private var titleLine: some View {
        let title = !cardLine.isEmpty ? cardLine
            : (!sessionLine.isEmpty ? sessionLine : nickname)
        if let card = boardCard, !cardLine.isEmpty {
            DecryptButton(action: { sheets.show(.card(card)) }) {
                titleText(title)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Open card, \(title)")
        } else {
            titleText(title)
        }
    }

    private func titleText(_ title: String) -> some View {
        Text(title)
            .font(Theme.prose(16, weight: .semibold))
            .foregroundStyle(Theme.phosphorBright)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 14)
            .padding(.bottom, 8)
            .contentShape(Rectangle())
    }

    private var detailsScreen: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                if client.refreshing {
                    AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                     spoken: "Checking with the Mac")
                        .id("refresh")
                }
                questionLead
                actions
                rest
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .clipped()
        }
        .scrollDismissesKeyboard(.interactively)
        .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
        .tint(Theme.phosphor)
    }

    @ViewBuilder private var rest: some View {
        PhoneDetailsSection(title: AgentSheetLead.DetailsSection.status.title) {
            statusSummary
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
                        .foregroundStyle(Theme.dim)
                        .lineLimit(1)
                        .minimumScaleFactor(Self.quoteMinScale)
                        .truncationMode(.tail)
                }
            }
        }
        PhoneDetailsSection(title: AgentSheetLead.DetailsSection.collaboration.title, boxed: false) {
            CollaborationView(client: client, focus: .session(provider: agent.provider, id: agent.sessionId))
        }
    }

    /// The most of the screen the strip above the terminal may take, and
    /// the larger allowance at an accessibility text size.
    static let hostedStripMaxHeight: CGFloat = 200
    static let hostedStripMaxHeightLarge: CGFloat = 320

    private var nickname: String {
        agent.nickname.isEmpty ? String(agent.sessionId.prefix(8)) : agent.nickname
    }

    /// The character's one line, drawn on Details under the origin lines
    /// (`rest`) and never in the lead or beside the 40pt `hostedIdentity`.
    /// Empty for a nickname off the roster.
    private var quote: String {
        CastQuotes.line(forNickname: agent.nickname)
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

    private var cardLine: String {
        Self.cardLine(card: boardCard, sessionId: agent.sessionId)
    }

    /// The card, named, above the facts — and a tap that opens it, the same
    /// sheet every other list on the phone opens. On no card — including a
    /// planning session whose card has moved on to Backlog, which the
    /// lookup rightly stops claiming — the session's own name leads
    /// instead, as plain words and no link, so the header still says what
    /// the agent was on (22 Sep 2026: a finished plan left it blank).
    ///
    /// The row *says* it is a link (21 Sep 2026): a title alone read as a
    /// heading, and nobody tapped it. The chip names the card's column
    /// and the verb; the sheet it opens stacks over this one, so Back
    /// returns here and the next agent is one swipe away.
    @ViewBuilder private var cardLead: some View {
        if let card = boardCard, !cardLine.isEmpty {
            DecryptButton(action: { sheets.show(.card(card)) }) {
                VStack(alignment: .leading, spacing: 6) {
                    Text(cardLine)
                        .font(Theme.mono(15, weight: .medium))
                        .foregroundStyle(Theme.phosphorBright)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(spacing: 4) {
                        Text(Self.cardChip(column: card.column))
                            .font(Theme.mono(10))
                            .tracking(0.8)
                        Image(systemName: "chevron.right")
                            .font(Theme.mono(10, weight: .semibold))
                            .accessibilityHidden(true)
                    }
                    .foregroundStyle(Theme.phosphor)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 4)
                    .overlay(RoundedRectangle(cornerRadius: 3)
                        .stroke(Theme.phosphor, lineWidth: 1))
                    // Under the title: beside the still there is no room
                    // for the title and the chip on one line.
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Open card, \(cardLine)")
            .accessibilityHint("Shows the card over this screen; Back returns here")
        } else if !sessionLine.isEmpty {
            Text(sessionLine)
                .font(Theme.mono(15, weight: .medium))
                .foregroundStyle(Theme.phosphorBright)
                .frame(maxWidth: .infinity, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// What the session is on when the board lookup claims no card: the
    /// fleet row's second line, rung for rung (`ProcessTable.command`) —
    /// the daemon's `card_title` first, else the session's own name. The
    /// daemon publishes `card_title` only beside its unnamed-session
    /// placeholder, and it keeps a planning session's card after the plan
    /// moved it to Backlog, which is exactly when the lookup lets go
    /// (23 Sep 2026: the sheet read the placeholder under a titled row).
    private var sessionLine: String {
        let title = agent.cardTitle.trimmingCharacters(in: .whitespacesAndNewlines)
        if !title.isEmpty { return title }
        return agent.name.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// The chip's words: the verb and the column the card stands in,
    /// upper-cased the way the phone's chips are — `OPEN CARD · BACKLOG`.
    /// A column the phone does not know is left off rather than guessed.
    static func cardChip(column: String) -> String {
        let names = ["prep": "PREP", "backlog": "BACKLOG",
                     "in_progress": "IN PROGRESS", "done": "DONE"]
        guard let name = names[column] else { return "OPEN CARD" }
        return "OPEN CARD · " + name
    }

    /// Where this session came from, in the daemon's own words and never
    /// re-composed here — the Mac's panel draws the same string. Absent on a
    /// session the person started themselves. Wraps rather than clipping:
    /// the phone contract forbids clipping prose to a line count.
    @ViewBuilder private var originLead: some View {
        if !agent.modelLine.isEmpty {
            Text(agent.modelLine)
                .font(Theme.mono(11))
                .foregroundStyle(agent.modelOffPlan ? Theme.amber : Theme.dim)
                .frame(maxWidth: .infinity, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
        }
        if !agent.originLine.isEmpty {
            Text(agent.originLine)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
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
            Text(agent.areaLine).font(Theme.mono(11)).foregroundStyle(Theme.dim)
                .frame(maxWidth: .infinity, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// The status box: the state mark, the name, the state word, then what
    /// the agent is doing right now (including how long it has waited).
    private var statusSummary: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                StateMarkView(mark: AgentStateMark(bucket: liveCategory.rawValue), size: 11)
                Text(nickname)
                    .font(Theme.Text.title.prose(.semibold))
                    .foregroundStyle(Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
                Text(liveCategory.rawValue)
                    .font(Theme.Text.meta.mono())
                    .foregroundStyle(liveCategory == .waiting ? Theme.needsYou : Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Text(PhoneAgentFacts.head(agent: agent, category: liveCategory))
                .font(Theme.Text.body.prose())
                .foregroundStyle(Theme.text)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        // One agent, one landmark to jump to.
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(cardLine.isEmpty
                            ? "\(nickname), \(liveCategory.rawValue)"
                            : "\(nickname), \(liveCategory.rawValue), on card \(cardLine)")
        .accessibilityAddTraits(.isHeader)
    }

    private var runFacts: [AgentSheetLead.DetailFact] {
        let isLive = liveCategory == .waiting || liveCategory == .running || liveCategory == .sleeping
        let helpers: String
        if isLive, agent.subagents > 0 {
            let names = agent.subagentRows.map(\.qualified).filter { !$0.isEmpty }
            helpers = AgentSheetLead.helpersValue(count: agent.subagents, names: names,
                                                  summary: agent.subagentSummary)
        } else {
            helpers = ""
        }
        return AgentSheetLead.facts([
            ("time", Self.elapsed(agent.stats.durationSeconds)),
            ("cost", agent.metrics.costUsd.map { String(format: "$%.2f", $0) } ?? ""),
            ("context", agent.metrics.ctxUsedPct.map {
                Self.contextLine(ctx: $0, trend: agent.trend) } ?? ""),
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
            let sentence = PhoneAgentFacts.happening(agent: agent, category: liveCategory)
            let whereabouts = TerminalWhereabouts.of(originBy: agent.originBy,
                                                     hosted: agent.ownTerminal,
                                                     tabGone: agent.tabGone,
                                                     terminalApp: agent.terminalApp)
            let footnote = whereabouts == .gone || whereabouts == .lost
                ? whereabouts.hint : "Its screen is on the Mac, not here."
            VStack(alignment: .leading, spacing: 4) {
                Text("terminal · \(whereabouts.label)")
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                Text(sentence)
                    .font(Theme.prose(15))
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
                Text(footnote)
                    .font(Theme.prose(13))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("Terminal \(whereabouts.label). \(sentence). \(footnote)")
        }
    }

    @ViewBuilder
    private var questionLead: some View {
        // Every question of the dialog, not just the first — a dialog can
        // ask up to four at once, and the ones not shown are the ones left
        // standing in the terminal.
        let question = AgentSheetLead.questionText(agent.questionList.map(\.text))
        if !question.isEmpty {
            Text(question)
                .font(Theme.prose(17))
                .foregroundStyle(Theme.phosphorBright)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder
    private func body(for agent: Agent) -> some View {
        let summary = agent.lastSummary.trimmingCharacters(in: .whitespacesAndNewlines)
        let text = agent.lastText.trimmingCharacters(in: .whitespacesAndNewlines)
        if !summary.isEmpty {
            Text(summary)
                .font(Theme.prose(17))
                .foregroundStyle(Theme.text)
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
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
            }
            workReport(for: agent, latest: text)
        } else {
            workReport(for: agent, latest: "")
            if agent.lastReport.trimmingCharacters(
                in: .whitespacesAndNewlines).isEmpty {
                Text("No message yet.")
                    .font(Theme.prose(15))
                    .foregroundStyle(Theme.faint)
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
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    /// The reply, on the Details tab and in the terminal's strip. The
    /// Conversation tab draws its own `AnswerBox` under the thread; every
    /// other verb is `verbs`, drawn above the tabs.
    @ViewBuilder
    private var actions: some View {
        AnswerBox(agent: agent, stopped: stopped, client: client,
                  terminalWins: terminalInputHere,
                  retainedReply: sheetEntry?.replyDraft(for: agent.sessionId))
    }

    /// Whether `verbs` draws anything, so an empty strip adds no gap above
    /// the tabs. The same gates `verbs` reads, in its order.
    /// Whether Main leads with the amber box: an open permission ask or a
    /// notification card put to the person.
    private var needsYouHere: Bool { !prompts.isEmpty || !cards.isEmpty }
    /// Whether Main leads with the question box: a dialog put to the person
    /// is open on this session (`AnswerBox` shapes 1–3).
    private var questionHere: Bool {
        !agent.questionList.isEmpty || !agent.question.options.isEmpty
    }

    private var hasVerbs: Bool {
        !note.isEmpty || !cards.isEmpty || !prompts.isEmpty
            || agent.canLowPriority || agent.canSwitchLocal || agent.canClose || agent.canHide
            || agent.canDismiss
            || (agent.rebuildOffered && client.snapshot.rebuild.available)
            || agent.canStop || liveCategory == .abandoned
            || reviewMergeShown
    }

    /// Every press on this agent except the reply: first what an ask needs
    /// (`askVerbs`), then the quiet verbs in one row (`quietVerbs`).
    @ViewBuilder
    private var verbs: some View {
        askVerbs
        quietVerbs
    }

    /// The Mac's note, Dismiss on each notification card, Allow / Deny on
    /// each permission ask and the low-priority offer — each at its full
    /// shape, because each is a question put to the person.
    @ViewBuilder
    private var askVerbs: some View {
        if !note.isEmpty {
            Text(note)
                .font(Theme.mono(12))
                .foregroundStyle(Theme.attention)
        }
        ForEach(cards) { card in
            if !card.message.isEmpty {
                Text(card.message)
                    .font(Theme.prose(15))
                    .foregroundStyle(Theme.dim)
            }
            DecryptButton(outAction == PhoneActions.dismiss ? mark : "Dismiss") {
                Task { await send(PhoneActions.dismiss, ["session_id": agent.sessionId]) }
            }
            .buttonStyle(AlarmOutline())
            .disabled(busy)
            // Mid-press the words on it are "SENDING…" alone.
            .accessibilityLabel(outAction == PhoneActions.dismiss
                                ? spokenMark : "Dismiss this card")
        }
        ForEach(prompts) { prompt in
            VStack(alignment: .leading, spacing: 6) {
                Text("wants to run \(prompt.toolName.isEmpty ? "a tool" : prompt.toolName)")
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.phosphorBright)
                if !prompt.detail.isEmpty {
                    Text(prompt.detail)
                        .font(Theme.prose(15))
                        .foregroundStyle(Theme.dim)
                }
                if prompt.answerable {
                // Needs you's and Comm's pair (UI audit Q2): Deny leading,
                // Allow trailing, equal halves, 48pt, 12pt apart; the press
                // holds the verdict five seconds behind Undo (B2).
                HStack(spacing: PermissionVerdictRow.spacing) {
                    permissionButton("deny", requestId: prompt.requestId)
                        .buttonStyle(AlarmOutline(variant: .danger))
                    permissionButton("allow", requestId: prompt.requestId)
                        .buttonStyle(AlarmOutline(variant: .primary))
                }
                } else {
                    Text(prompt.answerNote)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                }
            }
        }
        if agent.canLowPriority {
            lowPriorityBox
        }
        if agent.canSwitchLocal {
            switchLocalBox
        }
        if agent.rebuildOffered, client.snapshot.rebuild.available {
            rebuildBox
        }
    }

    /// Whether any of Review & merge, Close, Hide, Stop and Delete is offered.
    private var hasQuietVerbs: Bool {
        agent.canClose || agent.canHide || agent.canDismiss || agent.canStop
            || liveCategory == .abandoned || reviewMergeShown
    }

    /// The instant the status line's age counts from: a finished row's finish
    /// (`FleetAge.anchor`), the same rule as the Fleet row.
    private var ageStart: Double? {
        FleetAge.anchor(startedAt: agent.startedAt, finishedAt: agent.finishedAt,
                        finished: liveCategory == .finished)
    }

    /// This session's own Done card — bound to it, never a card it is only
    /// planning — when the Mac offers Review & merge on it: the card
    /// screen's rule (`CardMerge.reviewMergeOffered`, the Mac's
    /// `review_merge_offered`, `merge_writable`), so the assistant's screen
    /// offers it exactly where the card's own screen does. The Mac closes a
    /// finished assistant itself before the review starts.
    private var reviewMergeCard: BoardCard? {
        guard let card = boardCard, card.sessionId == agent.sessionId,
              client.snapshot.board.mergeWritable,
              CardMerge.reviewMergeOffered(
                  column: card.column, branch: card.worktreeBranch,
                  running: card.reviewMergeRunning || card.reviewRunning,
                  daemonOffers: card.reviewMergeOffered)
        else { return nil }
        return card
    }

    /// The same card while its review and merge runs: the dim words stand
    /// where the button was, as on the card screen.
    private var reviewMergeRunningHere: Bool {
        guard let card = boardCard, card.sessionId == agent.sessionId else { return false }
        return client.snapshot.board.mergeWritable && card.column == "done"
            && card.reviewMergeRunning
    }

    private var reviewMergeShown: Bool {
        reviewMergeCard != nil || reviewMergeRunningHere
    }

    private func reviewMergeLabel(_ card: BoardCard) -> String {
        if client.queuedAction(for: card.id) == PhoneActions.boardReviewMerge,
           let mark = client.queueMark(for: card.id) {
            return mark
        }
        return PhoneCardSwipe.reviewMergeLabel
    }

    /// Armed then confirmed, in its own slot on the card's id: it ends in a
    /// merge onto main. The press is the card's (scope `card.id`), the same
    /// one the card screen and the Board tab send.
    private func pressReviewMerge(_ card: BoardCard) {
        if arm.confirm(.reviewMerge, id: card.id) {
            reviewMergeSentFor = card.id
            Task {
                if !(await send(PhoneActions.boardReviewMerge,
                                ["card_id": card.id], card: card.id)) {
                    reviewMergeSentFor = nil
                }
            }
        } else {
            arm.arm(.reviewMerge, id: card.id)
        }
    }

    /// Close, Hide, Stop and Delete as one row of small buttons. An
    /// irreversible one — Close terminal, Wrap up, Stop, Delete, Review &
    /// merge — arms on its press, and the inline pair (`quietAsk`: the
    /// question, Cancel, then the verb) takes the row's place until it is
    /// confirmed or cancelled (UI audit B2), never a second press on the
    /// spot that armed it. Hide fires at once. A button's sentence is drawn
    /// only while that button is armed or its press is in play, so a
    /// finished agent's verbs take one line rather than a stacked block.
    @ViewBuilder
    private var quietVerbs: some View {
        if hasQuietVerbs {
            VStack(alignment: .leading, spacing: 8) {
                if let ask = quietAsk {
                    quietConfirm(ask)
                } else {
                AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 8) {
                    if let card = reviewMergeCard {
                        DecryptButton(reviewMergeLabel(card)) { pressReviewMerge(card) }
                            .buttonStyle(AlarmOutline(size: 12))
                            .disabled(busy)
                            .accessibilityLabel(PhoneCardSwipe.reviewMergeSpoken)
                            .accessibilityHint("Reviews this card's work and merges it into main")
                    } else if reviewMergeRunningHere {
                        PhoneReviewMergeRunning(card: boardCard ?? BoardCard())
                            .font(Theme.mono(12))
                            .foregroundStyle(Theme.dim)
                    }
                    if agent.canClose {
                        DecryptButton(closeLabel) { pressClose() }
                        .buttonStyle(AlarmOutline(color: arm.close != nil ? Theme.alarm : Theme.phosphor,
                                                  size: 12))
                        .disabled(busy)
                        .accessibilityHint("Closes the terminal tab and ends the session")
                    }
                    if agent.canClose && client.snapshot.board.parityVerbsWritable {
                        DecryptButton(wrapUpLabel) {
                            // Wrap up is Close's sibling: the same person's
                            // press, and `by_person` is again what lets it
                            // finish the session's board card. Its own arm
                            // slot, so an armed Close never confirms it.
                            press(.wrapUp, action: PhoneActions.wrapUp,
                                  fields: ["session_id": agent.sessionId,
                                           "by_person": "1"])
                        }
                        .buttonStyle(AlarmOutline(color: arm.wrapUp != nil ? Theme.alarm : Theme.phosphor,
                                                  size: 12))
                        .disabled(busy)
                        .accessibilityHint(PhoneWrapUp.hint)
                    }
                    if agent.canHide {
                        DecryptButton(outAction == PhoneActions.hideSession || hideAccepted
                               ? "HIDING…" : Verbs.hide.label) {
                            Task {
                                if await send(PhoneActions.hideSession, ["session_id": agent.sessionId]) {
                                    hideAccepted = true
                                    leaveHiddenDetail()
                                }
                            }
                        }
                        .buttonStyle(AlarmOutline(size: 12))
                        .disabled(busy)
                        .accessibilityLabel(
                            outAction == PhoneActions.hideSession || hideAccepted
                            ? "Hiding" : "Hide \(nickname) until this thread changes")
                        .accessibilityHint("Hides this row on the Mac and phone until Codex writes to the thread again.")
                    }
                    if agent.canDismiss {
                        DecryptButton(outAction == PhoneActions.dismissFinished || hideAccepted
                               ? "DISMISSING…" : Verbs.dismiss.label) {
                            Task {
                                if await send(PhoneActions.dismissFinished,
                                              ["session_id": agent.sessionId]) {
                                    hideAccepted = true
                                    leaveHiddenDetail()
                                }
                            }
                        }
                        .buttonStyle(AlarmOutline(size: 12))
                        .disabled(busy)
                        .accessibilityHint("Clears this finished agent from the list until it runs again.")
                    }
                    if agent.canStop {
                        DecryptButton(stopLabel) {
                            press(.stop, action: PhoneActions.stopSession,
                                  fields: ["session_id": agent.sessionId])
                        }
                        .buttonStyle(AlarmOutline(color: Theme.alarm, size: 12))
                        .disabled(busy)
                    }
                    if liveCategory == .abandoned {
                        DecryptButton(deleteLabel) {
                            press(.deleteAgent, action: PhoneActions.deleteAgent,
                                  fields: ["session_id": agent.sessionId], pop: true)
                        }
                        .buttonStyle(AlarmOutline(color: Theme.alarm, size: 12))
                        .disabled(busy)
                    }
                }
                }
                if agent.canClose {
                    closeBox
                }
            }
        }
    }

    // MARK: - In-flight labels

    /// Stop and Close also read SENDING… through `settling`, so the held
    /// state runs press → accepted → gone-from-the-list without a snap-back
    /// to the plain label while the Mac complies.
    private var stopLabel: String {
        if outAction == PhoneActions.stopSession || settlingHere {
            return outAction == PhoneActions.stopSession ? mark : "SENDING…"
        }
        return Verbs.stop.label
    }

    private var deleteLabel: String {
        if outAction == PhoneActions.deleteAgent { return mark }
        return Verbs.delete.label
    }

    private var lowPriorityLabel: String {
        if outAction == PhoneActions.lowPriority { return mark }
        return arm.lowPriority != nil
            ? Verbs.lowPriority.armedLabel
            : Verbs.lowPriority.label
    }

    private var switchLocalLabel: String {
        if outAction == PhoneActions.switchLocal { return mark }
        return arm.switchLocal != nil
            ? Verbs.switchLocal.armedLabel
            : Verbs.switchLocal.label
    }

    private var wrapUpLabel: String {
        if outAction == PhoneActions.wrapUp { return mark }
        return PhoneWrapUp.label
    }

    /// Close terminal, from Main's quiet row or the Terminal tab's bar.
    /// The extra field is the assertion that a human pressed this button,
    /// and it is what separates this press from `close-out.sh`'s identical
    /// action: only a person's press finishes the session's board card.
    private func pressClose() {
        press(.close, action: PhoneActions.closeTerminal,
              fields: ["session_id": agent.sessionId, "by_person": "1"])
    }

    private var closeLabel: String {
        if outAction == PhoneActions.closeTerminal || settlingHere {
            return outAction == PhoneActions.closeTerminal ? mark : "SENDING…"
        }
        return Verbs.closeTerminal.label
    }

    /// An armed irreversible quiet verb: its question, the confirming word
    /// and the press that confirms (the same `press`, which now confirms).
    private struct QuietAsk {
        let question: String
        let verb: String
        let danger: Bool
        let act: () -> Void
    }

    /// The one armed quiet verb on this screen, if any (UI audit B2). Not
    /// while its press is out: the row then wears the queue's mark.
    private var quietAsk: QuietAsk? {
        if arm.close != nil && !closeInPlay {
            return QuietAsk(question: Verbs.closeTerminal.armedLabel,
                            verb: Verbs.closeTerminal.label, danger: true) { pressClose() }
        }
        if arm.wrapUp != nil && outAction != PhoneActions.wrapUp {
            return QuietAsk(question: PhoneWrapUp.question(nickname),
                            verb: PhoneWrapUp.label, danger: true) {
                press(.wrapUp, action: PhoneActions.wrapUp,
                      fields: ["session_id": agent.sessionId, "by_person": "1"])
            }
        }
        if arm.stop != nil && outAction != PhoneActions.stopSession && !settlingHere {
            return QuietAsk(question: Verbs.stop.armedLabel + " The agent ends at once.",
                            verb: Verbs.stop.label, danger: true) {
                press(.stop, action: PhoneActions.stopSession,
                      fields: ["session_id": agent.sessionId])
            }
        }
        if arm.deleteAgent != nil && outAction != PhoneActions.deleteAgent {
            return QuietAsk(question: Verbs.delete.armedLabel + " The transcript is kept.",
                            verb: Verbs.delete.label, danger: true) {
                press(.deleteAgent, action: PhoneActions.deleteAgent,
                      fields: ["session_id": agent.sessionId], pop: true)
            }
        }
        if arm.reviewMerge != nil, let card = reviewMergeCard {
            return QuietAsk(question: CardMerge.reviewMergeLabel(running: false, armed: true),
                            verb: PhoneCardSwipe.reviewMergeLabel, danger: false) {
                pressReviewMerge(card)
            }
        }
        return nil
    }

    /// The inline confirmation: the question, then Cancel and the verb side
    /// by side — the card screen's `armPair`.
    private func quietConfirm(_ ask: QuietAsk) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(ask.question)
                .font(Theme.Text.body.prose(.medium))
                .foregroundStyle(Theme.attention)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 12) {
                DecryptButton("Cancel") { arm.disarm() }
                    .buttonStyle(AlarmOutline(variant: .quiet))
                    .frame(maxWidth: .infinity)
                DecryptButton(ask.verb, action: ask.act)
                    .buttonStyle(AlarmOutline(variant: ask.danger ? .danger : .primary))
                    .frame(maxWidth: .infinity)
                    .disabled(busy)
            }
        }
    }

    /// One half of the verdict pair, Needs you's half word for word:
    /// unheld it is the verdict; while a verdict is held (`VerdictHold`,
    /// shared with Needs you and Comm, so the ask wears one held face
    /// wherever it is drawn) the pressed half says so and goes inert and the
    /// other half is Undo; in the queue, the pressed half wears the mark.
    private func permissionButton(_ behavior: String, requestId: String) -> some View {
        let held = verdicts.behavior(for: requestId)
        let inPlay = outAction == PhoneActions.permissionVerdict ? sendingBehavior : nil
        let label: String
        let spoken: String
        if inPlay == behavior {
            label = mark
            spoken = spokenMark
        } else if let held {
            label = held == behavior ? PhoneInboxVerdict.heldLabel(behavior)
                : PhoneInboxVerdict.undoLabel
            spoken = held == behavior ? PhoneInboxVerdict.heldSpoken(behavior)
                : PhoneInboxVerdict.undoSpoken(held)
        } else {
            label = PhoneInboxVerdict.pressLabel(behavior)
            spoken = PhoneInboxVerdict.pressSpoken(behavior)
        }
        return DecryptButton(action: { pressPermission(behavior, requestId: requestId) }) {
            Text(label).frame(maxWidth: .infinity)
        }
        .disabled(busy || inPlay != nil || held == behavior)
        .accessibilityLabel(spoken)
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

    /// The one case where the terminal is the box: the row owns a Dark
    /// Army-hosted terminal the phone may type into and the Mac is new
    /// enough to stream it. `AnswerBox`'s free-text reply yields to the
    /// emulator's own keyboard; its buttons stay.
    private var terminalInputHere: Bool {
        agent.ownTerminal && agent.canTerminalInput
            && client.snapshot.board.terminalStreamSupported
            && hostedTab == .terminal
    }

    /// Offered only where the Mac says `can_low_priority`: a rate-limited
    /// Claude session Dark Army can type into. `/low-priority` is a toggle, so the
    /// armed line says what a second run would do.
    private var lowPriorityBox: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(arm.lowPriority != nil
                 ? "Types the low-priority command into this terminal. Running it twice switches it back off."
                 : "This session hit its usage limit. Carry on in low priority?")
                .font(Theme.mono(11))
                .foregroundStyle(arm.lowPriority != nil ? Theme.alarm : Theme.dim)
            DecryptButton(lowPriorityLabel) {
                press(.lowPriority, action: PhoneActions.lowPriority,
                      fields: ["session_id": agent.sessionId])
            }
            .buttonStyle(AlarmOutline(color: arm.lowPriority != nil ? Theme.alarm : Theme.phosphor))
            .disabled(busy)
        }
    }

    /// Offered only where the Mac says `can_switch_local`: a limited Claude
    /// session that can carry on with the local model. The sentence is the
    /// Mac's; armed, the box says the old terminal closes.
    private var switchLocalBox: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(arm.switchLocal != nil
                 ? (Verbs.switchLocal.noUndo ?? "")
                 : agent.switchLocalOffer)
                .font(Theme.mono(11))
                .foregroundStyle(arm.switchLocal != nil ? Theme.alarm : Theme.dim)
            DecryptButton(switchLocalLabel) {
                press(.switchLocal, action: PhoneActions.switchLocal,
                      fields: ["session_id": agent.sessionId])
            }
            .buttonStyle(AlarmOutline(color: arm.switchLocal != nil ? Theme.alarm : Theme.phosphor))
            .disabled(busy)
        }
    }

    /// Offered only where the agent's report said Dark Army needs a rebuild
    /// (`rebuild_offered`) and the Mac can rebuild. Away it is offered only
    /// where the Mac says it accepts an away press, otherwise the box says
    /// so instead of offering a press the Mac would turn away. Armed then confirmed, then sent with `post`, never `enqueue`.
    private var rebuildBox: some View {
        let section = client.snapshot.rebuild
        let away = client.via == .relay
        let awayAllowed = client.snapshot.board.rebuildAwaySupported
        let connected = client.status == .live
        let warning = away ? RebuildRules.awayArmedWarning : RebuildRules.armedWarning
        return VStack(alignment: .leading, spacing: 8) {
            Text(arm.rebuild != nil ? warning : RebuildRules.agentPrompt)
                .font(Theme.mono(11))
                .foregroundStyle(arm.rebuild != nil ? Theme.alarm : Theme.dim)
            Text(RebuildRules.line(section: section, connected: connected,
                                   away: away, awayAllowed: awayAllowed,
                                   pressedAt: rebuildPressedAt))
                .font(Theme.mono(11))
                .foregroundStyle(RebuildRules.isFailure(section: section,
                                                        pressedAt: rebuildPressedAt)
                                 ? Theme.alarm : Theme.dim)
            if RebuildRules.offered(section: section, away: away,
                                    awayAllowed: awayAllowed) {
                DecryptButton(arm.rebuild != nil
                              ? RebuildRules.armedLabel : RebuildRules.idleLabel) {
                    pressRebuild()
                }
                .buttonStyle(AlarmOutline(
                    color: arm.rebuild != nil ? Theme.alarm : Theme.phosphor))
                .disabled(busy || !RebuildRules.canPress(section: section, away: away,
                                                   awayAllowed: awayAllowed)
                          || !connected)
                .accessibilityLabel(arm.rebuild != nil
                    ? "Confirm rebuild and restart, step two of two"
                    : "Rebuild and restart Dark Army, step one of two")
            }
        }
    }

    private func pressRebuild() {
        guard arm.confirm(.rebuild) else {
            arm.arm(.rebuild, id: agent.sessionId)
            return
        }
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

    /// Whether Close's press is in play — queued, on its way, or landed
    /// and settling until the row leaves the list.
    private var closeInPlay: Bool {
        outAction == PhoneActions.closeTerminal
            || (settlingHere && settledAs == PhoneActions.closeTerminal)
    }

    /// What Close says under the quiet row, drawn only while it is armed or
    /// its press is in play: the sentence, and the panel's `WrapUpBar`
    /// cursor from the confirmed press until the row leaves the list — the
    /// same window `closeLabel` reads SENDING… for. The button itself is in
    /// `quietVerbs`.
    @ViewBuilder
    private var closeBox: some View {
        if arm.close != nil || closeInPlay {
            HStack(spacing: 8) {
                if closeInPlay {
                    AgentChatterView(.caret, wait: .closing, seed: agent.sessionId,
                                     spoken: "Closing the terminal")
                        .id(agent.sessionId)
                }
                Text(arm.close != nil
                     ? "Closes the tab and ends this agent. There is no undo."
                     : "Closing the terminal tab and ending the session.")
                    .font(Theme.mono(11))
                    .foregroundStyle(arm.close != nil ? Theme.alarm : Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func press(_ slot: Arm.Slot, action: String,
                       fields: [String: String], pop: Bool = false) {
        if arm.confirm(slot) {
            settledAs = action
            Task {
                let ok = await send(action, fields)
                // Written down is not landed: the screen leaves when the
                // row does (`leaveDeletedDetail`), so a refusal from the
                // Mac's re-check is drawn here rather than on a screen
                // that has already gone.
                if ok && pop { deleteQueued = true }
            }
        } else {
            arm.arm(slot, id: agent.sessionId)
        }
    }

    /// A press holds the verdict five seconds (`VerdictHold`, UI audit B2),
    /// then sends the one `permission_verdict` Needs you and Comm send.
    /// Pressed while the other half is held, it is that half's Undo, never
    /// a second verdict.
    private func pressPermission(_ behavior: String, requestId: String) {
        if let held = verdicts.behavior(for: requestId) {
            if held != behavior { verdicts.undo(requestId: requestId) }
            return
        }
        verdicts.hold(requestId: requestId, behavior: behavior) {
            Task {
                // Held until the verdict leaves the queue, so the pressed
                // button — not both — wears the mark for as long as the
                // press is in play.
                sendingBehavior = behavior
                if !(await send(PhoneActions.permissionVerdict, [
                    "request_id": requestId, "behavior": behavior,
                ])) {
                    sendingBehavior = nil
                }
            }
        }
    }

    /// The scope is what queues a press from this screen behind the same
    /// agent's earlier ones and lets the row wear its mark — a permission
    /// verdict's fields carry only `request_id`, so without it that press
    /// would key on the bare verb. `enqueue` returns at once: `true` means
    /// the press is written down and will go in turn; the Mac's own later
    /// words arrive through `queueNote(for:)`.
    @discardableResult
    /// `card` scopes a press that is the card's rather than the session's
    /// (Review & merge), so it queues and wears its mark where the card
    /// screen and the Board tab look for it.
    private func send(_ action: String, _ fields: [String: String],
                      card: String? = nil) async -> Bool {
        let result = await client.enqueue(action: action, fields: fields,
                                          scope: card ?? agent.sessionId)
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

/// The labels beneath every row's identity: **Main**, **Chat** (the
/// old Terminal; its raw screen opens from inside it) and **Details**.
///
/// `FleetView`'s chip idiom. A **file-scope** struct on purpose, not a
/// member of `AgentDetailView`: the accessibility roster inside that struct
/// is counted, and a chip speaks as one combined element — `.ignore` would
/// drop the press.
struct PhoneAgentScreenBar: View {
    @Environment(\.decryptFeedback) private var decryptFeedback
    @Binding var screen: AgentScreen
    var hosted: Bool
    var needsPress: Bool = false

    var body: some View {
        HStack(spacing: 8) {
            ForEach(AgentScreen.chips(hosted: hosted), id: \.self) { item in
                chip(item)
            }
        }
    }

    private func chip(_ item: AgentScreen) -> some View {
        let on = screen == item
        return DecryptButton {
            if item == .terminal {
                // A screen episode ticks the sheet for 1.5s. That rebuilds
                // detents under the cover that this press is about to present.
                decryptFeedback?.cancel()
            } else {
                decryptFeedback?.begin(kind: .screen)
            }
            screen = item
        } label: {
            Text(item.label)
                .font(Theme.mono(13, weight: on ? .medium : .regular))
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 10)
                .padding(.vertical, 6)
                // A floor, never a cap: the label's own text grows past it.
                .frame(minHeight: 44)
                .background(Rectangle().fill(on ? Theme.card : Color.clear))
                .overlay(Rectangle().stroke(on ? Theme.accent : Theme.control))
                .foregroundStyle(on ? Theme.phosphor : Theme.faint)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(item == .details && needsPress
                            ? "\(item.label) tab, needs a press"
                            : "\(item.label) tab")
        .accessibilityAddTraits(on ? [.isButton, .isSelected] : .isButton)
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
            parts.append(agent.yourTurn ? "Your turn" : "Idle in the editor")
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
    /// Something on the strip is blocking the agent — a permission ask or
    /// a question — so the fold opens by itself and its label says so.
    static func needsPress(prompts: Int, questions: Int) -> Bool {
        prompts > 0 || questions > 0
    }

    /// The one line the fold draws: a chevron for the state, then what it
    /// holds — the ask first, since that is what a reader came to answer.
    static func foldLabel(open: Bool, prompts: Int, questions: Int) -> String {
        let mark = open ? "▾" : "▸"
        if prompts > 0 { return "\(mark) permission" }
        if questions > 0 { return "\(mark) question" }
        return "\(mark) controls"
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
            return RunRail(kind: .reviewMerge, stops: stops(labels, at: 2, mark: .stopped),
                           caption: line ?? "The review said STOP")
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
                        .foregroundStyle(Theme.amber.opacity(0.8))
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

/// Main's first block when the agent needs a person: amber, with the ask's
/// own presses inside it (`askVerbs`), so the answer is the first thing on
/// the screen rather than under the journey.
struct PhoneNeedsYouBox<Content: View>: View {
    let kind: String
    @ViewBuilder var content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("NEEDS YOU · " + kind)
                .font(Theme.mono(11, weight: .semibold))
                .tracking(0.8)
                .foregroundStyle(Theme.needsYou)
                .accessibilityAddTraits(.isHeader)
            content()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .phoneTile(fill: Theme.needsYou.opacity(0.08), edge: Theme.needsYou, width: 1.5)
    }
}

/// Main's progress band: the board's estimate ring for this card's run, the
/// time left in words, the basis, and a wide bar — the Mac's figure, drawn
/// verbatim and never aged here.
struct PhoneProgressBand: View {
    let estimate: RunEstimate.Estimate

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 12) {
                EstimateRing(fraction: RunEstimate.fraction(estimate),
                             over: estimate.over, size: 44, lineWidth: 5)
                VStack(alignment: .leading, spacing: 2) {
                    Text(RunEstimate.timeLeft(estimate))
                        .font(Theme.prose(16, weight: .semibold))
                        .foregroundStyle(estimate.over ? Theme.amber : Theme.phosphorBright)
                    Text(RunEstimate.percent(estimate) + " · " + RunEstimate.basisWords(estimate))
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                }
            }
            Capsule()
                .fill(Theme.hair)
                .frame(height: 6)
                .overlay(alignment: .leading) {
                    Capsule()
                        .fill(estimate.over ? Theme.amber : Theme.phosphor)
                        .scaleEffect(x: RunEstimate.fraction(estimate), y: 1, anchor: .leading)
                }
                .accessibilityHidden(true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .phoneTile()
        .accessibilityElement(children: .combine)
        .accessibilityLabel(RunEstimate.spoken(estimate))
    }
}

/// Main's section card: the board tile's shape — `Theme.card` on a rounded
/// rectangle with a hairline edge — so the agent's Main reads as a column
/// of cards like the board and Fleet. `edge` tints the border.
extension View {
    func phoneTile(fill: Color = Theme.card, edge: Color = Theme.hair,
                   width: CGFloat = 1) -> some View {
        self
            .background(RoundedRectangle(cornerRadius: Theme.cardRadius).fill(fill))
            .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius)
                .strokeBorder(edge, lineWidth: width))
    }
}

/// One boxed group on the Details page, in the card screen's raised-panel
/// style: a small heading (none for the status box), then the rows. A
/// **file-scope** struct, outside the counted accessibility roster.
struct PhoneDetailsSection<Content: View>: View {
    let title: String
    var boxed: Bool = true
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !title.isEmpty {
                Text(title)
                    .font(Theme.Text.micro.mono(.semibold))
                    .tracking(0.8)
                    .foregroundStyle(Theme.phosphor)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
            }
            if boxed {
                VStack(alignment: .leading, spacing: 8) { content }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(12)
                    .background(
                        RoundedRectangle(cornerRadius: 12).fill(Theme.card))
                    .overlay(
                        RoundedRectangle(cornerRadius: 12)
                            .strokeBorder(Theme.hair, lineWidth: 1))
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
        AdaptiveStack(stacked: stacked, spacing: 2, rowAlignment: .firstTextBaseline) {
            Text(fact.label)
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.faint)
                .frame(minWidth: 72, alignment: .leading)
            Text(fact.value)
                .font(Theme.Text.meta.mono())
                .foregroundStyle(Theme.text)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
        }
        .accessibilityElement(children: .combine)
    }
}
