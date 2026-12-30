import SwiftUI

/// The Comm tab: talk to Lead Agents, Dark Army's one standing
/// lead session on the Mac — it answers and, when asked, acts — in plain words.
///
/// **The chat is the tab's only view** (5 Dec 2026, `CommChatView`,
/// `CommChat`): Lead Agents' conversation as bubbles, read from its
/// journal, with the message field pinned at the foot (`MessageField`: plus,
/// words, and one button to talk, send or stop). The phone never mounts the emulator here and never takes the
/// terminal watch; the Mac's terminal keeps its own width. What the person
/// sends shows at once as their bubble marked *sending*, then *sent*, until
/// the journal's own turn replaces it; a refusal turns it orange with the
/// Mac's words.
///
/// **Open-on-appear.** Lead Agents is started the first time the tab comes
/// to the front and thereafter merely found alive: where the Mac says
/// `mission.available && !mission.alive`, one `mission_open` is posted per
/// appearance (`openedThisVisit`), never on a timer. A refusal is drawn in
/// the Mac's own words under Open Lead Agents, which leads the tab when
/// the status is off or ended. Nothing here remembers a session id — the row
/// is re-read from the snapshot by `mission.sessionId` on every body pass,
/// so a `/clear` successor follows.
///
/// **Pages.** Each of Lead Agents' terminals is a page, swiped sideways:
/// main first, then each extra tab in the Mac's order (`MissionPages`, tagged
/// by tab id, never by index). A small header names the showing terminal
/// with its state dot, one dot per page (none with one page; a tap jumps),
/// and + to open another; press and hold the name for Rename… / Reset name.
/// Each page keeps its own unsent words and photos (`ChatDrafts`), so
/// nothing typed for one terminal is sent to another; the field stays
/// put under the pager and shows that page's draft (`ChatDrafts`). A newly opened terminal shows once
/// the Mac lists it (`pendingTab`); a vanished one falls back to main
/// (`MissionTabRules.selection`). Only the showing page's chat holds the
/// watched conversation. While Lead Agents has helpers running, a strip
/// on the main page names them (`CommHelperTabs`); a helper's tab is its own
/// conversation, read-only (`HelperConversationPane`).
///
/// Every word of state is `CommRules`' (byte-pinned to the Mac); every write
/// rides `client.post`, or `client.enqueue` for a typed line (kept until
/// the Mac took it) —
/// and `terminal_input` here is the **text** route: one line, then Enter.
struct CommView: View {
    @ObservedObject var client: PhoneClient
    /// Whether this tab is the one showing. Open-on-appear also fires when
    /// the person switches back to it, so the check runs per visit.
    let selected: Bool
    /// The **Chief Agent** tab: the same chat pinned to the Chief Agent's one
    /// conversation (`ChiefAgent.swift`) — no pages, no +, opened on the
    /// first visit with `chief_open`. Off, Comm leaves his tab out.
    var chief = false
    /// The Scout Agent's or the Delivery Agent's own page: pinned to its one
    /// conversation as the Chief Agent's is, with no + and no Close, a button
    /// for its sheet and a quiet line over the field (`StandingAgent.swift`).
    var standing: StandingAgent?
    /// To the Chief Agent's tab, from that line.
    var askChief: () -> Void = {}
    /// The lead tab to open on (`""` is the main one); an id the Mac no
    /// longer lists stays on main.
    var openTab: String = ""
    /// `openTab` has been acted on in this push.
    @State private var openTabTaken = false
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    /// The microphone was started by a talk link (Control Center, the widget):
    /// the next stop runs the release decision (`mode: armed`).
    @State private var armedTalk = false
    /// The draft as it stood when listening began: a spoken pick clears only
    /// what the hold added.
    @State private var preHold = ""
    @State private var talkEntry = "chat"
    @ObservedObject private var router = PhoneRouter.shared
    @ObservedObject private var voice = DictationEngine.shared
    @State private var note = ""
    @State private var opening = false
    @ObservedObject private var chrome = ChatChrome.shared
    /// The question the person chose to answer in their own words.
    @State private var dismissedAsk = ""
    /// *End* or *Close terminal* from "…", waiting for its yes.
    @State private var endAsk: LookAsk?
    @State private var showingMore = false
    @State private var pickingLead = false
    @State private var showingWork = false
    @State private var showingSide = false
    /// A card opened in that sheet, shown once the sheet has gone.
    @State private var fromSide: PhoneSheet?
    @Environment(\.phoneSheets) private var sheets
    @Environment(\.dismiss) private var dismiss
    @State private var openedThisVisit = false
    /// The helper tab showing, by agent id; `""` is Lead Agents.
    @State private var helper = ""
    /// The label the selected helper had while live, so its tab keeps a
    /// name after it finishes.
    @State private var helperLabel = ""
    /// The terminal tab showing: `""` is the main Lead Agents, else an
    /// extra tab's id (`MissionTabRules`).
    @State private var terminalTab = ""
    /// A terminal opened with + that the Mac has not listed yet: it becomes
    /// the showing page once listed (`MissionPages.arrive`), never before —
    /// a pager handed an id that is not a page shows a blank one.
    @State private var pendingTab = ""
    /// The terminal Close terminal was pressed on, kept for the confirmation.
    @State private var closingTab = ""
    @State private var addingTab = false
    /// The + asked "Claude or Local?" (`MissionLocalChoice`).
    @State private var askLocal = false
    /// Long-press Rename…: the tab being named (`""` is main) and the field.
    @State private var renaming = false
    @State private var renamingTab = ""
    @State private var renameText = ""
    /// *Clear chat…* from the dock's "…" menu waits for its confirmation.
    @State private var confirmClear = false
    @StateObject private var arm = Arm()
    /// The message field holds the caret (`CyberTextField`, a UIKit field,
    /// so a plain flag rather than `@FocusState`).
    @State private var composerFocused = false
    /// The message field is at full height: state of the screen, never of
    /// the draft, and not saved.
    @State private var fullHeight = false
    /// The height of the chat and field together, above the keyboard.
    @State private var area: CGFloat = 0
    /// Messages seen waiting for the Mac, so one that goes by itself is
    /// counted.
    @State private var waited: Set<String> = []
    /// Which side of the Chief Agent's tab shows. It opens on the chat.
    @State private var pane: ChiefQueuePane = .chat
    /// What the Queue side remembers while the chat shows. Held, not watched:
    /// only the queue observes it, so typing there redraws no chat.
    @State private var desk = ChiefQueueDesk()

    /// Whether the chat is what the person sees: a hidden one neither polls
    /// nor writes the jump's words.
    private var chatShown: Bool { selected && (!chief || pane == .chat) }

    /// Every page's unsent words and pictures (`ChatDrafts`).
    private var drafts: ChatDrafts { client.chatDrafts }

    /// The showing page's draft key.
    private var draftKey: String {
        standing?.draftKey
            ?? (chief ? ChatDrafts.chiefKey : ChatDrafts.leadKey(terminalTab))
    }

    /// One agent's page: no pager, and it follows that agent's one tab.
    private var pinned: Bool { chief || standing != nil }

    private var mission: MissionSection { client.snapshot.mission }

    /// The extra tab showing, or nil on main.
    private var extraTab: MissionTab? {
        terminalTab.isEmpty ? nil : mission.tabs.first { $0.id == terminalTab }
    }

    /// The session the chat talks to: the main one, or the extra tab's.
    private var activeSessionId: String {
        ChatPageRules.activeSession(
            chief: pinned, chiefTab: pinnedTab?.sessionId,
            extra: extraTab?.sessionId, main: mission.sessionId)
    }

    private var row: (Agent, String)? {
        client.snapshot.agents.row(session: activeSessionId)
    }

    /// The showing page's status: what the dock and the chips read.
    private var status: String { status(for: terminalTab) }

    /// One page's status word, `CommRules`' own: main's, or that extra tab's.
    private func status(for id: String) -> String {
        if opening { return "starting" }
        if pinned, pinnedTabId.isEmpty { return "off" }
        let id = pinned ? pinnedTabId : id
        let extra = id.isEmpty ? nil : mission.tabs.first { $0.id == id }
        let rowState = client.snapshot.agents.row(
            session: extra?.sessionId ?? mission.sessionId)?.1 ?? ""
        if let extra {
            return CommRules.status(
                available: mission.available, alive: extra.alive,
                exited: false, sessionId: extra.sessionId,
                rowState: rowState)
        }
        return CommRules.status(
            available: mission.available, alive: mission.alive,
            exited: mission.exited, sessionId: mission.sessionId,
            rowState: rowState)
    }

    /// Whom this chat speaks to in its labels: the Chief Agent in his tab,
    /// Lead Agents everywhere else (21 Dec 2026).
    private var who: String {
        standing?.title ?? (chief ? ChiefAgent.role : CommChat.title)
    }

    /// The extra tabs' ids, in the Mac's order. The Chief Agent's tab and a
    /// standing agent's have pages of their own, never one of Comm's.
    private var extraIds: [String] {
        mission.tabs.filter { !$0.chief && StandingAgent.of($0, in: mission) == nil }.map(\.id)
    }

    /// The one tab a pinned page follows, `nil` while its agent is not running.
    private var pinnedTab: MissionTab? {
        if let standing { return standing.tab(in: mission) }
        return chief ? mission.tabs.first { $0.chief && $0.alive } : nil
    }

    private var pinnedTabId: String { pinnedTab?.id ?? "" }

    /// The pager's pages: Comm's terminals, or the pinned agent's one.
    private var pageIds: [String] {
        guard pinned else { return MissionPages.ids(extra: extraIds) }
        return pinnedTabId.isEmpty ? [] : [pinnedTabId]
    }

    private var helperTabs: [CommHelperTabs.Tab] {
        let live = (row?.0.subagentRows ?? []).map { (id: $0.agentId, label: $0.label) }
        return CommHelperTabs.tabs(
            live: live, selected: helper, selectedLabel: helperLabel,
            supported: client.snapshot.board.subagentConversationSupported
                && (standing != nil || mission.alive) && (pinned || terminalTab.isEmpty))
    }

    private var selectedHelper: SubagentRow? {
        row?.0.subagentRows.first { $0.agentId == helper }
    }

    /// One page's messages the journal has not recorded yet: one receipt
    /// record, one bubble (`ChatOutgoing`).
    private func outgoing(for id: String) -> [ChatOutgoing.Bubble] {
        let (records, session) = sentRecords(for: id)
        guard !records.isEmpty else { return [] }
        let elsewhere = Dictionary(uniqueKeysWithValues:
            Set(records.map(\.earlierSession)).subtracting([""]).map { ($0, said($0)) })
        return ChatOutgoing.bubbles(records: records, turns: said(session), elsewhere: elsewhere,
                                    macSilent: client.macIsSilent,
                                    now: Date().timeIntervalSince1970)
    }

    /// The page's messages recorded with their words in another order.
    private func changedArrivals(for id: String) -> [CommChat.Changed] {
        let (records, session) = sentRecords(for: id)
        guard !records.isEmpty else { return [] }
        return ChatOutgoing.changed(records: records, turns: said(session),
                                    now: Date().timeIntervalSince1970)
    }

    private func said(_ sid: String) -> [CommChat.Turn] {
        client.conversationCache.turns(sid).map {
            CommChat.Turn(seq: $0.seq, kind: $0.kind, ts: $0.ts, text: $0.text)
        }
    }

    private func sentRecords(for id: String) -> ([ChatOutgoing.Record], String) {
        let session = pageSession(id)
        let page = pageKey(id)
        let pages = pinned ? [pageKey("")]
            : MissionPages.ids(extra: extraIds).map { ChatDrafts.leadKey($0) }
        let homes = Self.pageHomes
        let records = client.receipts.receipts
            // His question answered in the person's own words is kept the
            // same way until the Mac took it.
            .filter { receipt in
                guard let sentTo = receipt.fields["session_id"],
                      ChatPageRules.showsMessage(
                        sentTo: sentTo, session: session,
                        holdsWords: receipt.holdsUnsentWords, home: homes[sentTo],
                        page: page, pages: pages)
                else { return false }
                if receipt.action == PhoneActions.terminalInput {
                    return receipt.fields["text"] != nil
                }
                return receipt.action == PhoneActions.answerQuestion
                    && receipt.fields["other_text"] != nil
                    && receipt.state != .accepted && receipt.state != .done
            }
            .map { receipt in
                let sentTo = receipt.fields["session_id"] ?? ""
                return ChatOutgoing.Record(
                    id: receipt.id,
                    text: receipt.fields["text"] ?? receipt.fields["other_text"] ?? "",
                    paths: (receipt.fields["attachments"] ?? "")
                        .split(separator: "\n").map(String.init),
                    state: receipt.state.rawValue, lastError: receipt.lastError,
                    createdAt: receipt.createdAt, attempts: receipt.attempts,
                    replyLost: receipt.attempts > 0
                        && (receipt.lastError == ReceiptLedger.gaveUpLine
                            || receipt.lastError == ReceiptLedger.tooOldLine),
                    earlierSession: sentTo == session ? "" : sentTo,
                    mayHaveArrived: receipt.mayHaveArrived,
                    since: receipt.lostSince > 0 ? receipt.lostSince : nil)
            }
        return (records, session)
    }

    private func pageKey(_ id: String) -> String {
        standing?.draftKey ?? (chief ? ChatDrafts.chiefKey : ChatDrafts.leadKey(id))
    }

    /// Which page each session has served, kept across a relaunch so words
    /// the Mac refused are still in that page's chat.
    private static let pageHomesKey = "chat_page_homes"
    static var pageHomes: [String: String] {
        UserDefaults.standard.dictionary(forKey: pageHomesKey) as? [String: String] ?? [:]
    }

    private var servedPages: [String] {
        pageIds.compactMap { id in
            let session = pageSession(id)
            return session.isEmpty ? nil : "\(session)\n\(pageKey(id))"
        }
    }

    private func notePages(_ served: [String]) {
        var homes = Self.pageHomes
        // Only the sessions still holding words are worth keeping.
        if homes.count > 100 {
            let held = Set(client.receipts.receipts.compactMap { $0.fields["session_id"] })
            homes = homes.filter { held.contains($0.key) }
        }
        for pair in served {
            let parts = pair.components(separatedBy: "\n")
            homes[parts[0]] = parts[1]
        }
        if homes != Self.pageHomes {
            UserDefaults.standard.set(homes, forKey: Self.pageHomesKey)
        }
    }

    /// Why a message did not go, as the event's closed word.
    private func rescueReason(_ id: String) -> String {
        guard let receipt = client.receipts.receipts.first(where: { $0.id == id }) else {
            return "unreachable"
        }
        if receipt.lastError == ReceiptLedger.tooOldLine { return "too_old" }
        // A refusal nobody read yet is `.stuck` in the Mac's own words.
        return receipt.statusWord == "REFUSED" ? "refused" : "unreachable"
    }

    /// Try again on a bubble that did not go.
    private func retryMessage(_ id: String) {
        PhoneAnalytics.shared.messageRescued(action: "retry", reason: rescueReason(id))
        let session = activeSessionId
        // Sent to a session that has since gone from this page: the same
        // words go to the one the page talks to now.
        guard let receipt = client.receipts.receipts.first(where: { $0.id == id }),
              receipt.holdsUnsentWords, receipt.fields["session_id"] != session else {
            Task { await client.retryReceipt(id) }
            return
        }
        guard !session.isEmpty, CommRules.canAsk(status: status) else {
            say("Open this chat again first", for: terminalTab)
            return
        }
        var fields = ["session_id": session,
                      "text": receipt.fields["text"] ?? receipt.fields["other_text"] ?? ""]
        if let paths = receipt.fields["attachments"] { fields["attachments"] = paths }
        let page = terminalTab
        Task { @MainActor in
            let result = await client.resendElsewhere(id, fields: fields, to: session)
            if !result.ok { say(result.detail, for: page) }
        }
    }

    /// Edit on a bubble that did not go: its words and pictures come back
    /// into the field, under what is already there.
    private func editMessage(_ id: String) {
        guard let receipt = client.receipts.receipts.first(where: { $0.id == id }),
              receipt.state != .sending else { return }
        let paths = (receipt.fields["attachments"] ?? "").split(separator: "\n").map(String.init)
        PhoneAnalytics.shared.messageRescued(action: "edit", reason: rescueReason(id))
        drafts.restore(text: receipt.fields["text"] ?? receipt.fields["other_text"] ?? "",
                       paths: paths,
                       reason: ChatOutgoing.returnedReason(
                           receipt.lastError, pictures: paths.count,
                           mayHaveArrived: receipt.fields["session_id"] != activeSessionId
                               && receipt.mayHaveArrived),
                       to: draftKey)
        // On disk before the record goes, or a crash between loses the words.
        drafts.flushNow()
        client.discardPress(id)
        composerFocused = true
    }

    var body: some View {
        pageBody
            .onChange(of: servedPages, initial: true) { _, served in notePages(served) }
    }

    /// The page and what watches it, in four parts: as one expression it is
    /// more than Xcode 26 can type-check (GitHub's second TestFlight machine).
    private var pageStack: some View {
        Group {
            if chief { sides } else { chatPage }
        }
        .onAppear {
            client.openChatDrafts()
            moveScoutWords()
            openedThisVisit = false
            if pinned, !pinnedTabId.isEmpty { terminalTab = pinnedTabId }
            if !pinned, let lead = AgentsRules.leadToOpen(openTab, taken: openTabTaken,
                                                         extra: extraIds) {
                openTabTaken = true
                pendingTab = lead
                let next = ChatDrafts.arrive(kept: terminalTab, pending: pendingTab,
                                             extra: extraIds)
                pendingTab = next.pending
                terminalTab = next.shown
            }
            openIfNeeded(force: false)
            takeQueueLink()
            armTalkIfAsked()
        }
    }

    /// The Chief Agent's tab: the Queue | Chat switch over its two sides. The
    /// chat stays mounted under the queue, so its place, its words and its
    /// picks are all there on return.
    private var sides: some View {
        VStack(spacing: 0) {
            if ChatPageRules.showsSwitch(fullHeight: fullHeight, typing: composerFocused,
                                         largestText: dynamicTypeSize.isAccessibilitySize) {
                paneSwitch
            }
            ZStack {
                chatPage
                    .opacity(pane == .chat ? 1 : 0)
                    .allowsHitTesting(pane == .chat)
                    .accessibilityHidden(pane == .queue)
                if pane == .queue { queueSide }
            }
        }
        .background(ChatInk.bg)
        .onChange(of: pane) { _, side in
            guard side == .queue else { return }
            composerFocused = false
            fullHeight = false
            arm.disarm()
            // A talk link still waiting for him to start is over: he must not
            // pull the person back and open the microphone.
            _ = router.takeTalk()
            if DictationEngine.shared.isListening("comm.ask") {
                DictationEngine.shared.stop(.system)
            }
        }
        .onChange(of: router.queueSignal) { _, _ in takeQueueLink() }
    }

    private var paneSwitch: some View {
        let badge = ChiefPaneRules.queue(
            awake: ChiefQueuePane.awakeCount(mission.chiefAsks),
            snoozed: ChiefQueuePane.snoozedCount(mission.chiefAsks),
            known: client.snapshot.generatedAt != 0)
        return LookSegments(
            items: [(id: "queue", title: ChiefPaneRules.queueName),
                    (id: "chat", title: ChiefPaneRules.chatName)],
            choice: Binding(get: { pane == .queue ? "queue" : "chat" },
                            set: { pane = $0 == "queue" ? .queue : .chat }),
            badges: ["queue": badge])
            .background(ChatFrameMark(kind: "panes " + ChiefPaneRules.words(badge)))
            .padding(.horizontal, Look.Size.edge)
            .padding(.vertical, 4)
    }

    private var queueSide: some View {
        ChiefQueueSide(client: client, page: .chief, desk: desk, hisLine: hisLine,
                       openChat: {
                           helper = ""
                           pane = .chat
                       })
    }

    /// His own open question or permission, in words for the Queue side. Read
    /// without `dismissedAsk` and `helper`, each of which hides it from `ask`.
    private var hisLine: String {
        let session = activeSessionId
        guard !session.isEmpty else { return "" }
        let open = (row?.0.questionList ?? []).filter { !$0.text.isEmpty || !$0.options.isEmpty }
        return ChatPageRules.hisLine(
            permission: client.snapshot.permissions.contains { $0.sessionId == session },
            questions: open.count)
    }

    /// A queue link, the bar's label or the line over the field.
    private func takeQueueLink() {
        if chief, router.takeQueue() { pane = .queue }
    }

    private var chatPage: some View {
        VStack(alignment: .leading, spacing: 0) {
            // The Chief Agent's bar is the tab root's (`PhoneTopBar`); every
            // other page draws its own.
            if let standing { standingBar(standing) } else if !chief { leadBar }
            let tabs = helperTabs
            // A pinned page reaches its helpers through "What he is doing";
            // the strip shows there only as the way back.
            if !tabs.isEmpty, !pinned || !helper.isEmpty {
                tabStrip(tabs)
            }
            if !helper.isEmpty, tabs.contains(where: { $0.id == helper }) {
                HelperConversationPane(
                    client: client,
                    session: activeSessionId,
                    agentId: helper,
                    label: CommHelperTabs.label(helperLabel, id: helper),
                    row: selectedHelper,
                    selected: chatShown)
                    .id(helper)
            } else {
                // One page per terminal, tagged by tab id so a tab closing in
                // front of the showing one never moves the person; a swipe
                // writes `terminalTab` straight through the binding, so every
                // side effect of a page change lives in its `.onChange`.
                if pinned && pinnedTabId.isEmpty {
                    pinnedClosed
                } else {
                    TabView(selection: $terminalTab) {
                        ForEach(pageIds, id: \.self) { id in
                            missionPage(id).tag(id)
                        }
                    }
                    .tabViewStyle(.page(indexDisplayMode: .never))
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
                // The dock stays put under the pager — one typing field —
                // and swaps its words with the page.
                if mission.available,
                   !CommRules.showsOpen(status: status) || status == "starting",
                   !(pinned && pinnedTabId.isEmpty && !opening) {
                    if standing != nil, showsAdvice {
                        AskChiefLine {
                            dismiss()
                            askChief()
                        }
                    }
                    dock
                        .layoutPriority(1)
                }
            }
        }
        .background(ChatInk.bg)
        .background(GeometryReader { proxy in
            Color.clear
                .onAppear { area = proxy.size.height }
                .onChange(of: proxy.size.height) { _, height in area = height }
        })
        // After the backgrounds, so they and `area` get the full height too.
        // On the chat alone: the queue beside it keeps the ordinary room.
        .chatKeyboardRoom(typing: composerFocused, stuck: roomKept)
    }

    /// Counted only for the page in front.
    private var roomKept: ((Bool) -> Void)? {
        guard chatShown else { return nil }
        let surface = chromeOwner
        return { typed in
            PhoneAnalytics.shared.chatRoomKept(surface: surface,
                                               after: typed ? "typed" : "opened")
        }
    }

    private var pageAsked: some View {
        pageStack
        // A talk link leaves the queue: his chat has the stop button.
        .onChange(of: router.talkSignal) { _, _ in
            if chief { pane = .chat }
            armTalkIfAsked()
        }
        .onChange(of: pinnedTabId) { _, _ in armTalkIfAsked() }
        .onChange(of: composerFocused) { _, focused in
            chrome.field(chromeOwner, focused: focused)
        }
        .onChange(of: chrome.closeSignal) { _, _ in composerFocused = false }
        #if DEBUG
        .onChange(of: chrome.standIn) { _, word in
            guard selected, !word.isEmpty else { return }
            chrome.standIn = ""
            if word == "send" { send() }
            if word == "full" { fullHeight = true }
            if word == "smaller" { fullHeight = false }
            if word == "chat" { pane = .chat }
            // Words typed under *Something else*, for one listed question.
            if word.hasPrefix("other:") {
                let parts = word.split(separator: ":", maxSplits: 2).map(String.init)
                desk.otherText[parts[1]] = parts[2]
                desk.otherOpen[parts[1]] = true
            }
            if word.hasPrefix("edit:") { editMessage(String(word.dropFirst(5))) }
        }
        #endif
        // A question or a permission takes the field's place, and with it the
        // keyboard and full height. The draft stays behind it.
        .onChange(of: ask) { _, kind in
            guard kind != .none else {
                // Why it was not listening goes with what stood in the way.
                if note.hasPrefix(ChatPageRules.notListening) {
                    note = ""
                }
                return
            }
            composerFocused = false
            fullHeight = false
        }
        .lookAsk($endAsk)
        .sheet(isPresented: $pickingLead) {
            LeadPicker(leads: leads, shown: terminalTab,
                       choose: { chooseTerminal($0) }, open: { addTab() })
                .lookSheet()
        }
        .sheet(isPresented: $showingWork) {
            WorkingSheet(client: client, session: activeSessionId,
                         openHelper: { id in
                             guard let tab = helperTabs.first(where: { $0.id == id }) else { return }
                             choose(tab)
                         })
                .lookSheet()
        }
        .sheet(isPresented: $showingSide, onDismiss: {
            guard let entry = fromSide else { return }
            fromSide = nil
            sheets?.show(entry)
        }) {
            if let standing {
                AgentSideSheet(agent: standing, client: client) { entry in
                    fromSide = entry
                    showingSide = false
                }
                .lookSheet()
            }
        }
        .confirmationDialog(leadName, isPresented: $showingMore, titleVisibility: .visible) {
            moreVerbs
        }
    }

    private var pageHeard: some View {
        pageAsked
        .onChange(of: voice.activeField) { old, new in
            if chief, new == "comm.ask" { preHold = drafts.text(draftKey) }
            guard chief, old == "comm.ask", new == nil else { return }
            if armedTalk {
                armedTalk = false
                // Act only on the person's own stop; a cap, a recogniser end,
                // leaving the app or an interruption keeps the words.
                spoke(drafts.text(draftKey), mode: "armed", byPerson: DictationEngine.shared.lastStop == .person)
            } else if holdEnded {
                holdEnded = false
            } else if !CommRules.line(from: drafts.text(draftKey)).isEmpty {
                // A tap's dictation stays in the field, as it always did.
                PhoneAnalytics.shared.chiefTalked(entry: "chat", mode: "tap", outcome: "kept")
            }
        }
        .onChange(of: selected) { _, isSelected in
            if isSelected {
                openedThisVisit = false
                openIfNeeded(force: false)
                armTalkIfAsked()
            } else {
                arm.disarm()
                composerFocused = false
                // Something in it went to another tab.
                showingSide = false
            }
        }
        .onDisappear {
            arm.disarm()
            chrome.field(chromeOwner, focused: false)
        }
        .onChange(of: voice.note) { _, note in
            // The microphone was refused in his chat: said, and counted.
            guard chief, selected, !note.isEmpty, voice.noteField == MessageField.dictationField
            else { return }
            PhoneAnalytics.shared.chiefTalked(entry: armedTalk ? talkEntry : "chat",
                                              mode: armedTalk ? "armed" : "tap",
                                              outcome: "refused")
        }
    }

    private var pageBody: some View {
        pageHeard
        .onChange(of: client.receipts.receipts.map { "\($0.id) \($0.state.rawValue)" }) { _, _ in
            noteWaiting()
        }
        .onChange(of: client.macIsSilent) { _, _ in noteWaiting() }
        .onChange(of: mission.tabs.map(\.id)) { _, ids in
            // The vanish rule first (byte-pinned), then a terminal opened
            // with + becomes the showing page once the Mac lists it. An
            // ordinary update moves nobody.
            moveScoutWords()
            if pinned {
                // A pinned page follows its agent's one tab.
                if terminalTab != pinnedTabId { terminalTab = pinnedTabId }
                return
            }
            let kept = MissionTabRules.selection(terminalTab, tabs: mission.tabs)
            let next = ChatDrafts.arrive(kept: kept, pending: pendingTab, extra: ids)
            if next.pending != pendingTab { pendingTab = next.pending }
            if next.shown != terminalTab { terminalTab = next.shown }
            // Only a fresh picture may drop a gone terminal's draft.
            drafts.prune(keeping: Set(ids.map { ChatDrafts.leadKey($0) }),
                         fresh: client.status == .live && mission.available)
        }
        .onChange(of: terminalTab) { old, new in
            // Every page change — a swipe, a dot, VoiceOver, the vanish rule
            // or a promotion — lands here.
            helper = ""
            helperLabel = ""
            arm.disarm()
            composerFocused = false
            // His one page landing is no page change: a talk link's reason
            // for not listening, said on arrival, stays.
            if !(pinned && old.isEmpty) {
                note = ""
                dismissedAsk = ""
            }
            if !pendingTab.isEmpty, pendingTab != new { pendingTab = "" }
            // Dictation writes into the field's words from a base frozen when
            // it started: left running, it would carry the leaving page's
            // words into the arriving page's message. Only Comm's own mic —
            // a field elsewhere keeps listening. Each page's draft is its own
            // (`ChatDrafts`), so nothing moves.
            fullHeight = false
            if DictationEngine.shared.isListening("comm.ask") {
                DictationEngine.shared.stop(.system)
            }
        }
        .alert("Rename terminal", isPresented: $renaming) {
            TextField("Name", text: $renameText)
                .hidesKeyboard()
            DecryptButton("Save") { renameTab(renamingTab, to: renameText) }
            DecryptButton("Cancel", role: .cancel) {}
        } message: {
            Text("At most \(PhoneTabRename.maxChars) characters. Empty goes back to the number.")
        }
        .confirmationDialog(CommRules.clearQuestion,
                            isPresented: $confirmClear, titleVisibility: .visible) {
            DecryptButton(CommRules.clearVerb, role: .destructive) { press(CommRules.clearLine) }
            DecryptButton("Cancel", role: .cancel) {}
        }
        .confirmationDialog(MissionLocalChoice.prompt,
                            isPresented: $askLocal, titleVisibility: .visible) {
            DecryptButton(MissionLocalChoice.claudeLabel) { openTab(local: false) }
            DecryptButton(mission.localOffer.label) { openTab(local: true) }
            DecryptButton("Cancel", role: .cancel) {}
        } message: {
            Text(mission.localOffer.caveat)
        }
        .onChange(of: helperTabs.map(\.id)) { _, _ in
            let next = CommHelperTabs.selection(helper, tabs: helperTabs)
            if next != helper { helper = next }
        }
        .onChange(of: selectedHelper?.label ?? "") { _, label in
            if !label.isEmpty { helperLabel = label }
        }
    }

    /// Lead Agents, then each helper. Scrolls sideways when the names
    /// outgrow the width; the showing tab is bright and underlined.
    private func tabStrip(_ tabs: [CommHelperTabs.Tab]) -> some View {
        VStack(spacing: 0) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 4) {
                    ForEach(tabs, id: \.id) { tab in
                        let on = tab.id == helper
                        DecryptButton(action: { choose(tab) }) {
                            VStack(spacing: 3) {
                                Text(tab.id.isEmpty ? mainTabName
                                     : tab.live ? tab.label : "\(tab.label) · done")
                                    .font(Theme.Text.meta.mono(on ? .semibold : .regular))
                                    .foregroundStyle(on ? ChatInk.phosphorBright : ChatInk.dim)
                                Rectangle()
                                    .fill(on ? ChatInk.phosphorBright : Color.clear)
                                    .frame(height: 2)
                            }
                            .padding(.horizontal, 8)
                            .frame(minHeight: 44)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel(tab.id.isEmpty ? mainTabName
                                            : "Helper \(tab.label)\(tab.live ? "" : ", finished")")
                        .accessibilityAddTraits(on ? .isSelected : [])
                    }
                }
                .padding(.horizontal, 10)
            }
            Rectangle().fill(ChatInk.hair).frame(height: 1)
        }
    }

    private var mainTabName: String {
        standing?.title ?? (chief ? ChiefAgent.role : "Lead Agents")
    }

    /// One page's session: main's, or that extra tab's.
    private func pageSession(_ id: String) -> String {
        id.isEmpty ? mission.sessionId : (mission.tabs.first { $0.id == id }?.sessionId ?? "")
    }

    /// Where one page's chat stands: its status word, whether its row runs
    /// and whether a permission or a question waits on a person.
    private func phase(for id: String) -> CommChat.Phase {
        let session = pageSession(id)
        let row = client.snapshot.agents.row(session: session)
        let waiting = waits(session)
        return CommChat.phase(status: status(for: id), running: row?.1 == "running",
                              waiting: waiting)
    }

    private func waits(_ session: String) -> Bool {
        let row = client.snapshot.agents.row(session: session)
        return row?.1 == "waiting"
            || !(row?.0.questionList ?? []).isEmpty
            || client.snapshot.permissions.contains { $0.sessionId == session && !session.isEmpty }
    }

    private var chromeOwner: String { standing?.rawValue ?? (chief ? "chief" : "lead") }

    /// The names of the leads' terminals, by tab id.
    private func leadLabel(_ id: String) -> String {
        let agents = client.snapshot.agents
        return MissionTabRules.label(
            id, tabs: mission.tabs, mainName: mission.mainName,
            titles: MissionTabRules.titles(mainSession: mission.sessionId,
                                           tabs: mission.tabs) {
                agents.row(session: $0)?.0.name
            })
    }

    private func leadSlug(_ id: String) -> String {
        client.snapshot.agents.row(session: pageSession(id))?.0.nickname.lowercased() ?? ""
    }

    private var leadName: String {
        if let standing { return standing.title }
        let nickname = row?.0.nickname ?? ""
        return nickname.isEmpty ? leadLabel(terminalTab) : nickname
    }

    private var leads: [LeadPicker.Lead] {
        MissionPages.ids(extra: extraIds).map { id in
            let session = pageSession(id)
            let waiting = waits(session)
            let resting = client.snapshot.agents.row(session: session)?.1 != "running"
            let slug = leadSlug(id)
            return LeadPicker.Lead(
                id: id,
                name: slug.isEmpty ? leadLabel(id) : slug.capitalized,
                slug: slug, waiting: waiting,
                line: waiting ? "Asks you something" : resting ? "Resting" : leadLabel(id))
        }
    }

    /// Whether the quiet line has room over the field: never at full height,
    /// nor with the keyboard up at the largest text sizes.
    private var showsAdvice: Bool {
        !fullHeight && helper.isEmpty && !(composerFocused && dynamicTypeSize.isAccessibilitySize)
    }

    /// The Scout Agent had a page among the leads: what stood unsent there
    /// moves to his own, before anything may drop it.
    private func moveScoutWords() {
        for tab in mission.tabs where StandingAgent.of(tab, in: mission) == .scout {
            drafts.move(from: ChatDrafts.leadKey(tab.id), to: ChatDrafts.scoutKey)
        }
    }

    /// A standing agent's bar: back, its face and name, and its sheet's button.
    @ViewBuilder
    private func standingBar(_ agent: StandingAgent) -> some View {
        let waiting = waits(activeSessionId)
        let face = LookTopFace(slug: row?.0.nickname.lowercased() ?? "",
                               state: waiting ? .needsYou
                                   : status == "thinking" || status == "ready" ? .working : .quiet)
        if composerFocused {
            FocusStrip(face: face, name: agent.title,
                       state: ChatPageRules.stateWords(
                           status: status, waiting: waiting, silent: client.silentWords(),
                           working: client.workingSeconds(activeSessionId)),
                       count: 0)
        } else {
            ChatHeader(lead: .back({ dismiss() }), name: agent.title, face: face,
                       status: mission.available ? status : "older", waiting: waiting,
                       session: activeSessionId,
                       buttons: [LookBarButton(id: "side", symbol: agent.sideSymbol,
                                               label: agent.sideTitle) { showingSide = true }],
                       client: client)
        }
    }

    /// A lead's bar: back, the face and name as a button, and "…". While the
    /// field has the caret it folds into the strip.
    @ViewBuilder
    private var leadBar: some View {
        // The Chief Agent's own tab is not a lead: with no main and no other
        // tab there is nobody to name.
        let open = mission.available && (mission.alive || !extraIds.isEmpty)
        let slug = leadSlug(terminalTab)
        let face = LookTopFace(slug: slug,
                               state: waits(activeSessionId) ? .needsYou
                                   : status == "thinking" || status == "ready" ? .working : .quiet,
                               spoken: MissionPages.spoken(
                                   label: leadLabel(terminalTab),
                                   position: MissionPages.position(of: terminalTab,
                                                                   extra: extraIds)),
                               adjust: { forward in
                                   if let next = MissionPages.neighbour(
                                       of: terminalTab, extra: extraIds, forward: forward) {
                                       chooseTerminal(next)
                                   }
                               },
                               action: open ? { pickingLead = true } : nil)
        if composerFocused {
            FocusStrip(face: face, name: leadName,
                       state: ChatPageRules.stateWords(
                           status: status, waiting: waits(activeSessionId),
                           silent: client.silentWords(),
                           working: client.workingSeconds(activeSessionId)),
                       count: 0)
        } else if !open {
            LookTopBar(lead: .back({ dismiss() }), title: CommChat.title)
        } else {
            ChatHeader(lead: .back({ dismiss() }), name: leadName, face: face,
                       status: status, waiting: waits(activeSessionId),
                       session: activeSessionId,
                       buttons: [LookBarButton(id: "more", symbol: "ellipsis",
                                               label: "More for \(leadName)") {
                           showingMore = true
                       }],
                       client: client)
                // Press and hold the bar renames, as it always did.
                .contextMenu { moreVerbs }
                .accessibilityActions {
                    if !terminalTab.isEmpty {
                        DecryptButton(MissionTabRules.closeVerb) { askClose() }
                    }
                }
            if MissionPages.showsDots(extra: extraIds) {
                HStack(spacing: 0) {
                    ForEach(MissionPages.ids(extra: extraIds), id: \.self) { id in
                        DecryptButton(action: { chooseTerminal(id) }) {
                            Circle()
                                .fill(id == terminalTab ? Look.accent : Look.line)
                                .frame(width: 7, height: 7)
                                .frame(minWidth: 44, minHeight: 44)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        // The bar's adjustable action covers the dots.
                        .accessibilityHidden(true)
                    }
                }
                .frame(maxWidth: .infinity)
            }
        }
        if MissionLocalChoice.isLocal(terminalTab, mission: mission),
           !mission.localOffer.caveat.isEmpty, !composerFocused {
            // Once under the bar, not per message.
            Text("\(LocalMark.local) \u{00B7} \(mission.localOffer.caveat)")
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
                .padding(.horizontal, Look.Size.edge)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// Rename, then End (main) or Close terminal (an extra one).
    @ViewBuilder
    private var moreVerbs: some View {
        if client.snapshot.board.parityVerbsWritable {
            let id = terminalTab
            DecryptButton(PhoneTabRename.renameLabel) {
                renameText = tabName(id)
                renamingTab = id
                renaming = true
            }
            if !tabName(id).isEmpty {
                DecryptButton(PhoneTabRename.resetLabel) { renameTab(id, to: "") }
            }
        }
        if !terminalTab.isEmpty {
            DecryptButton(MissionTabRules.closeVerb, role: .destructive) { askClose() }
        } else if CommRules.showsEnd(status: status) {
            DecryptButton(CommRules.endVerb, role: .destructive) { askEnd() }
        }
    }

    /// Close terminal asks, and closes the one the press was made on.
    private func askClose() {
        closingTab = terminalTab
        endAsk = LookAsk(id: "mission.close", title: MissionTabRules.closeQuestion,
                         detail: "", act: MissionTabRules.closeVerb, keep: "Cancel",
                         perform: { closeTab() })
    }

    /// End asks with its one question; the yes arms and confirms.
    private func askEnd() {
        arm.arm(.missionEnd)
        endAsk = LookAsk(id: "mission.end", title: CommRules.endQuestion,
                         detail: "", act: CommRules.endVerb, keep: "Cancel",
                         // The sheet may stand longer than the arm lasts.
                         perform: { arm.arm(.missionEnd); end() })
    }

    /// The name a person gave this tab, `""` for the numbered default.
    private func tabName(_ id: String) -> String {
        id.isEmpty ? mission.mainName : (mission.tabs.first { $0.id == id }?.name ?? "")
    }

    /// `mission_tab_rename`: a label, reversible, so unarmed. The Mac cleans
    /// and caps the name and answers an unknown tab in words.
    private func renameTab(_ id: String, to name: String) {
        guard PhoneTabRename.changes(current: tabName(id), to: name) else { return }
        note = ""
        let page = terminalTab
        Task { @MainActor in
            let result = await client.post(
                action: PhoneActions.missionTabRename,
                fields: PhoneTabRename.fields(tab: id, name: name))
            if !result.ok { say(result.detail, for: page) }
        }
    }

    /// A dot or VoiceOver's step. The page change's side effects (disarm,
    /// focus, the draft swap) run in `.onChange(of: terminalTab)`, the one
    /// place a swipe reaches too.
    private func chooseTerminal(_ id: String) {
        terminalTab = id
    }

    /// The + press: asks "Claude or Local?" only when the Mac offers the
    /// local model, else posts exactly what it always did.
    private func addTab() {
        guard !addingTab else { return }
        if MissionLocalChoice.asks(mission.localOffer) {
            askLocal = true
            return
        }
        openTab(local: false)
    }

    private func openTab(local: Bool) {
        guard !addingTab else { return }
        addingTab = true
        note = ""
        let page = terminalTab
        let fields = MissionLocalChoice.fields(local: local, offer: mission.localOffer)
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.missionTabOpen,
                                           fields: fields)
            addingTab = false
            if result.ok {
                // The new terminal shows once the Mac lists it — which may
                // already have happened in the post's own refresh.
                pendingTab = result.detail
                let next = ChatDrafts.arrive(kept: terminalTab, pending: pendingTab,
                                               extra: extraIds)
                if next.pending != pendingTab { pendingTab = next.pending }
                if next.shown != terminalTab { terminalTab = next.shown }
            } else {
                say(result.detail, for: page)
            }
        }
    }

    /// Closes the terminal Close terminal was pressed on — not whichever page
    /// shows by the time the confirmation is answered.
    private func closeTab() {
        let id = closingTab
        guard !id.isEmpty else { return }
        note = ""
        let page = terminalTab
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.missionTabClose,
                                           fields: ["tab": id])
            if result.ok {
                if terminalTab == id { terminalTab = "" }
            } else {
                say(result.detail, for: page)
            }
        }
    }

    private func choose(_ tab: CommHelperTabs.Tab) {
        helper = tab.id
        helperLabel = tab.id.isEmpty ? "" : tab.label
        composerFocused = false
    }

    /// One terminal's page: its chat (or, off or ended, the way to open it).
    /// Only the showing page's chat is `selected`, so a neighbour mounted
    /// beside it never takes the watched conversation.
    private func missionPage(_ id: String) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            CommPhoneSweep(phase: phase(for: id), ticking: chatShown && id == terminalTab)
            if status(for: id) == "starting", pinned {
                ScrollView { pinnedIntro(starting: true) }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if CommRules.showsOpen(status: status(for: id)) || !mission.available {
                closed(id)
            } else {
                CommChatView(client: client, session: pageSession(id),
                             selected: chatShown && id == terminalTab, status: status(for: id),
                             echoes: [],
                             outgoing: outgoing(for: id),
                             changed: changedArrivals(for: id),
                             resend: { send(CommChat.resendLine($0.typed, limit: CommRules.maxChars)) },
                             retry: retryMessage, edit: editMessage,
                             // The Chief Agent's own conversation speaks as him.
                             name: standing?.title
                                 ?? (chief ? ChiefAgent.title : CommChat.title),
                             asksInField: true,
                             chromeOwner: chromeOwner,
                             emptyPage: chief ? AnyView(emptyChief) : nil,
                             reuse: { text in
                                 drafts.restore(text: text, paths: [], reason: "", to: draftKey)
                                 composerFocused = true
                             },
                             beside: chatShown && id == terminalTab && showsWorking
                                 ? AnyView(WorkingPill(client: client, session: activeSessionId) {
                                     showingWork = true
                                 })
                                 : nil)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .simultaneousGesture(TapGesture().onEnded { composerFocused = false })
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
    }

    private var emptyChief: some View {
        ChiefAgentIntro(
            page: .empty,
            line: ChatPageRules.emptyLine(
                questions: ChiefQueuePane.awakeCount(mission.chiefAsks),
                needs: client.needsYouCount),
            starter: { line, fills in
                if fills {
                    drafts.setText(line, for: draftKey)
                    composerFocused = true
                } else {
                    press(line)
                }
            })
    }

    /// What stands where the field stands (`MessageAsk`).
    private var ask: ChatPageRules.Ask {
        let session = activeSessionId
        guard !session.isEmpty, helper.isEmpty else { return .none }
        let open = (row?.0.questionList ?? []).filter { !$0.text.isEmpty || !$0.options.isEmpty }
        return ChatPageRules.ask(
            permission: client.snapshot.permissions.contains { $0.sessionId == session },
            questions: open.count, multiSelect: open.first?.multiSelect ?? false,
            options: open.first?.options.count ?? 0,
            id: open.first?.id ?? "", dismissed: dismissedAsk)
    }

    private var showsWorking: Bool {
        status == "thinking" && !composerFocused && ask == .none
    }

    /// The message field under the pager, the showing page's: the Mac's
    /// refusal of another verb, then the one field.
    private var dock: some View {
        VStack(alignment: .leading, spacing: 0) {
            refusal
                .padding(.horizontal, 14)
            // Over a helper's pane; a chat draws it on the jump's line.
            if !helper.isEmpty, showsWorking {
                WorkingPill(client: client, session: activeSessionId) { showingWork = true }
            }
            if fullHeight, let last = lastSaid {
                Text(last)
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .lineLimit(1)
                    .truncationMode(.head)
                    .padding(.horizontal, Look.Size.edge)
            }
            if chief, !mission.chiefHeld.waiting.isEmpty { heldLine }
            if ask != .none {
                MessageAsk(kind: ask, session: activeSessionId, client: client,
                           limit: max(0, area - 60), dismiss: { id in
                               dismissedAsk = id
                               // The field takes the caret once it is in the
                               // window, so leaving it brings the answers back.
                               Task { @MainActor in
                                   try? await Task.sleep(for: .milliseconds(150))
                                   composerFocused = true
                               }
                           })
                    .background(ChatFrameMark(kind: "ask"))
            } else {
                field
                    .background(ChatFrameMark(kind: "field"))
            }
        }
    }

    /// What he still has, one fine line; the press opens the Queue side.
    private var heldLine: some View {
        DecryptButton(action: { PhoneRouter.shared.openQuestions() }) {
            Text(ChiefQueuePane.heldLine(waiting: mission.chiefHeld.waiting.count,
                                         settled: 0))
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
                .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .padding(.horizontal, Look.Size.edge)
    }

    /// Who spoke last and the end of what they said, over a full-height field.
    private var lastSaid: String? {
        guard let turn = client.conversationCache.turns(activeSessionId)
            .last(where: { ($0.kind == "user" || $0.kind == "agent") && !$0.text.isEmpty })
        else { return nil }
        let who = turn.kind == "user" ? "You" : chief ? ChiefAgent.role : leadName
        return "\(who): \(CommChat.normalised(turn.text).suffix(120))"
    }

    private var field: some View {
            MessageField(
                drafts: drafts, key: draftKey,
                name: chief ? who : leadName, chief: chief, status: status,
                questionOpen: ownWordsQuestion != nil,
                macSilent: client.macIsSilent,
                room: max(0, area - 130),
                armed: armedTalk,
                focused: $composerFocused, full: $fullHeight,
                send: { send() },
                press: { press($0) },
                stop: { press(CommRules.stopKey) },
                released: chief ? { words in spoke(words, mode: "hold") } : nil,
                finishTalk: { DictationEngine.shared.stop(.person) },
                clearChat: { confirmClear = true },
                cancelled: {
                    // A talk link's cancel brings back what stood before it.
                    let wasArmed = armedTalk
                    if wasArmed { drafts.setText(preHold, for: draftKey) }
                    holdEnded = true
                    armedTalk = false
                    if chief {
                        PhoneAnalytics.shared.chiefTalked(
                            entry: wasArmed ? talkEntry : "chat",
                            mode: wasArmed ? "armed" : "hold", outcome: "cancelled")
                    }
                },
                attach: { data, ext, page in attach(data, ext: ext, on: page) },
                retry: { picture in upload(picture.id, on: draftKey) },
                // "Say something else…" left unused: the answers come back,
                // unless a press for this session is still on its way.
                leftEmpty: {
                    if client.queueMark(for: activeSessionId) == nil { dismissedAsk = "" }
                })
    }

    /// Messages that waited for the Mac and then went by themselves.
    private func noteWaiting() {
        for receipt in client.receipts.receipts
        where receipt.action == PhoneActions.terminalInput && receipt.fields["text"] != nil {
            if client.macIsSilent, receipt.state == .queued || receipt.state == .sent {
                waited.insert(receipt.id)
            } else if waited.contains(receipt.id),
                      receipt.state == .accepted || receipt.state == .done {
                waited.remove(receipt.id)
                PhoneAnalytics.shared.messageRescued(action: "waited", reason: "unreachable")
            }
        }
    }

    // MARK: pictures

    /// Each picture goes to the Mac the moment it is picked, into this
    /// page's staging folder — home Wi-Fi only, as everywhere else. The page
    /// is taken at the pick: a swipe while a picture is still on its way
    /// never carries it to another terminal's message.
    private func attach(_ data: Data, ext: String, on key: String) {
        guard data.count <= CommAttach.maxBytes else {
            say("that file is larger than 20 MB", for: terminalTab)
            return
        }
        let picture = ChatDrafts.Picture(
            data: data, name: "photo-\(drafts.draft(key).pictures.count + 1).\(ext)")
        drafts.add(picture, to: key)
        upload(picture.id, on: key)
    }

    private func upload(_ id: String, on key: String) {
        guard let picture = drafts.draft(key).pictures.first(where: { $0.id == id }),
              let data = picture.data else { return }
        let folder = drafts.stagingId(for: key)
        let page = terminalTab
        drafts.retrying(id, on: key)
        note = ""
        Task { @MainActor in
            let result = await client.upload(stagingId: folder, name: picture.name, data: data)
            let ok = result.ok && !result.detail.isEmpty
            drafts.finished(id, on: key, path: ok ? result.detail : "")
            if !ok {
                say(result.detail.isEmpty ? "that photo did not reach the Mac" : result.detail,
                    for: page)
            }
        }
    }

    /// Off or ended: the way to open leads the page, the Mac's refusal under
    /// it on the page showing.
    private func closed(_ id: String) -> some View {
        ScrollView {
            VStack(spacing: Look.Size.gap) {
                if client.refreshing {
                    AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                     spoken: "Checking with the Mac")
                        .id("refresh")
                }
                if pinned {
                    pinnedIntro(starting: false)
                } else if !mission.available {
                    LookEmptyPage(symbol: "desktopcomputer", title: CommChat.title,
                                  detail: Self.olderMacSentence)
                } else {
                    // An extra terminal can end while others stay open:
                    // there is nothing to open over them, only to say so.
                    let other = !id.isEmpty && mission.alive
                    LookEmptyPage(
                        symbol: "person.crop.circle",
                        title: other ? "This lead has \(status(for: id))" : "No lead is open",
                        detail: other ? "Choose another from the name at the top."
                            : "Open one to ask what the agents are doing.",
                        verb: other ? nil : LookVerb(id: "open", title: "Open a lead",
                                                     role: .main) {
                            openIfNeeded(force: true)
                        })
                }
                if id == terminalTab { refusal }
            }
            .padding(.vertical, Look.Size.edge)
            .frame(maxWidth: .infinity)
        }
        .scrollDismissesKeyboard(.interactively)
        .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
        .tint(Theme.phosphor)
        .background(ChatInk.bg)
        .decryptSurface("CommView")
    }

    static let olderMacSentence = "This Mac's Dark Army is too old for Lead Agents."

    /// The Mac's refusal, in its own words. Under Open Lead Agents when
    /// that button is leading; otherwise above the composer, where Send and
    /// End report. The leading button is the retry — there is no second one.
    @ViewBuilder
    private var refusal: some View {
        if !note.isEmpty {
            Text(note)
                .font(Theme.Text.meta.mono())
                .foregroundStyle(ChatInk.attention)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityLabel("Dark Army says: \(note)")
        }
    }

    /// His open single pick-one question, while a typed or spoken line may
    /// answer it in the person's own words (`CommChat.answersInOwnWords`).
    private var ownWordsQuestion: AgentQuestion? {
        let open = (row?.0.questionList ?? []).filter { !$0.text.isEmpty || !$0.options.isEmpty }
        guard let first = open.first,
              CommChat.answersInOwnWords(questionCount: open.count, multiSelect: first.multiSelect,
                                         optionCount: first.options.count) else { return nil }
        return first
    }

    // MARK: the writes

    /// One `mission_open` per appearance where the Mac says it is not
    /// alive; `force` is the Open press, which is a gesture of its own
    /// and never gated on the visit.
    private func openIfNeeded(force: Bool) {
        guard selected || force else { return }
        if pinned {
            openPinned(force: force)
            return
        }
        guard mission.available, !mission.alive, !opening else { return }
        if !force {
            guard !openedThisVisit else { return }
            openedThisVisit = true
        }
        opening = true
        note = ""
        let page = terminalTab
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.missionOpen)
            opening = false
            if !result.ok { say(result.detail, for: page) }
        }
    }

    /// A pinned page's open: once per visit while its agent is not running, or
    /// on the person's press.
    private func openPinned(force: Bool) {
        guard mission.available, pinnedTabId.isEmpty, !opening else { return }
        if !force {
            guard !openedThisVisit else { return }
            openedThisVisit = true
        }
        opening = true
        note = ""
        Task { @MainActor in
            let result = await client.post(
                action: standing?.openAction ?? PhoneActions.chiefOpen)
            opening = false
            if !result.ok {
                say(result.detail, for: terminalTab)
            } else if !pinnedTabId.isEmpty {
                // The post's own refresh already listed it, when it could.
                terminalTab = pinnedTabId
            }
        }
    }

    /// What a pinned page says while there is no conversation: off, opening,
    /// or a Mac too old.
    @ViewBuilder
    private func pinnedIntro(starting: Bool) -> some View {
        if let standing {
            LookEmptyPage(
                symbol: standing.sideSymbol,
                title: starting ? StandingAgent.startingTitle : standing.offTitle,
                detail: mission.available ? standing.offLine : Self.olderMacSentence,
                verb: starting || !mission.available ? nil
                    : LookVerb(id: "open", title: standing.openVerb, role: .main) {
                        openIfNeeded(force: true)
                    })
        } else {
            ChiefAgentIntro(page: !mission.available ? .older : starting ? .starting : .off,
                            start: { openIfNeeded(force: true) })
        }
    }

    /// A pinned page while its agent is not running.
    private var pinnedClosed: some View {
        ScrollView {
            VStack(spacing: Look.Size.gap) {
                pinnedIntro(starting: mission.available && opening)
                if mission.available, !opening { refusal }
            }
        }
        .refreshable { await client.refreshNow() }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(ChatInk.bg)
    }

    /// A phrase: Stop is the Escape key, sent as a keystroke with no bubble;
    /// every other phrase is Send with its question as the line.
    private func press(_ question: String) {
        guard CommRules.isKey(question) else { send(question); return }
        let sid = activeSessionId
        guard !sid.isEmpty, CommRules.canAsk(status: status) else { return }
        Haptics.light()
        let page = terminalTab
        Task { @MainActor in
            let result = await client.post(
                action: PhoneActions.terminalInput,
                fields: ["session_id": sid,
                         "bytes": Data(question.utf8).base64EncodedString()])
            if !result.ok { say(result.detail, for: page) }
        }
    }

    /// One line through the text route, **queued** (`client.enqueue`): the
    /// words show at once as the person's bubble (`ChatOutgoing`), wait for
    /// the Mac when it is away, and stay with the reason and a way to try
    /// again when they could not go. The field empties only once the line is
    /// written down. `pressed` is a phrase from the menu; without it the
    /// showing draft goes.
    private func send(_ pressed: String? = nil) {
        let key = draftKey
        let draft = drafts.draft(key)
        // An unchanged phrase sent from the field is a pressed line.
        let typed = pressed == nil && !MessageFieldRules.isPhrase(draft.text)
        // Line breaks survive (`message`, as the Mac sends): the daemon's
        // text route keeps them for both doors, fenced as one bracketed
        // paste only for a session that is not Claude's.
        let line = CommRules.message(from: pressed ?? draft.text)
        let photos = pressed == nil ? draft.paths : []
        // Over the cap is refused in words, never clamped.
        let length = CommRules.length(of: draft.text)
        if pressed == nil, length > CommRules.maxChars {
            say(CommRules.overCapLine(length: length), for: terminalTab)
            return
        }
        let sid = activeSessionId
        guard !line.isEmpty || !photos.isEmpty, !sid.isEmpty,
              CommRules.canAsk(status: status),
              pressed != nil || !draft.uploading else { return }
        note = ""
        let page = terminalTab
        var fields = ["session_id": sid, "text": line]
        if !photos.isEmpty { fields["attachments"] = photos.joined(separator: "\n") }
        // His open single pick-one question: the line answers it in the
        // person's own words instead of being typed (the Mac refuses a typed
        // line while a question is open). Photos keep the typed route, and so
        // does a pressed line ("/clear", a phrase), which is no answer.
        let own = typed && photos.isEmpty ? ownWordsQuestion : nil
        Task { @MainActor in
            let refusal: String
            if let own {
                refusal = await AnswerBox.answerInOwnWords(
                    text: CommRules.line(from: line), question: own,
                    session: sid, client: client)
            } else {
                let result = await client.enqueue(action: PhoneActions.terminalInput,
                                                  fields: fields, scope: sid)
                refusal = result.ok ? "" : result.detail
            }
            // Refused before it was written down: the words stay where they
            // are, with the reason.
            guard refusal.isEmpty else { say(refusal, for: page); return }
            Haptics.light()
            guard pressed == nil else { return }
            drafts.sent(key, text: draft.text, paths: photos)
            fullHeight = false
            // On its way: the keyboard goes and the bar comes back.
            composerFocused = false
        }
    }

    /// A hold's release was decided, so the engine stopping under it is not
    /// also counted as a tap.
    @State private var holdEnded = false

    /// A talk link (`bobphone://chief?talk=1`) brought the Chief Agent's chat
    /// forward: start the microphone once, only when his chat is showing and
    /// he is running. The microphone never starts behind the face check:
    /// this view exists only once the app is unlocked.
    private func armTalkIfAsked() {
        guard chief, selected, !pinnedTabId.isEmpty, !opening else { return }
        guard router.takeTalk() else { return }
        // A cold start by a talk link lands here before any signal does.
        pane = .chat
        guard ChiefTalkRules.armsOnArrival(talk: true, listening: voice.isListening("comm.ask")) else { return }
        switch ChatPageRules.talkArrival(over: ask) {
        case .listen: break
        case .bringFieldBack: dismissedAsk = row?.0.questionList.first {
            !$0.text.isEmpty || !$0.options.isEmpty
        }?.id ?? ""
        case .refuse(let why):
            say(why, for: terminalTab)
            return
        }
        talkEntry = router.talkEntry
        Task { @MainActor in
            let key = draftKey
            await DictationEngine.shared.start(
                field: "comm.ask",
                text: Binding(get: { drafts.text(key) }, set: { drafts.setText($0, for: key) }))
            // The start waits for consent: what changed meanwhile ends it.
            if ask != .none || pane == .queue { DictationEngine.shared.stop(.system) }
            // Armed only once listening really began (a refusal leaves it off).
            armedTalk = DictationEngine.shared.isListening("comm.ask")
        }
    }

    /// A spoken line ended in his chat: send it, pick his open question's
    /// option, or keep the words with a line saying why. Never typed while a
    /// question is open (the Mac refuses it).
    private func spoke(_ words: String, mode: String, byPerson: Bool = true) {
        if mode == "hold" { holdEnded = true }
        let entry = mode == "armed" ? talkEntry : "chat"
        let questions = row?.0.questionList ?? []
        let single = (questions.count == 1 && !questions[0].multiSelect) ? questions[0] : nil
        var outcome = ChiefTalkRules.afterRelease(
            words: words, status: status, questionOpen: !questions.isEmpty,
            singleChoiceOptions: single?.options ?? [])
        if !byPerson, outcome != .empty { outcome = .keep }
        let word: String
        switch outcome {
        case .empty:
            word = "empty"
        case .keep:
            word = "kept"
            say(!byPerson ? ChiefTalkRules.endedLine
                    : CommRules.canAsk(status: status) ? ChiefTalkRules.keepLine
                    : ChiefTalkRules.notReadyLine, for: terminalTab)
        case .send:
            word = "sent"
            send()
        case .other:
            // Answers his open question in the person's own words: `send`
            // routes the line to the own-words write while it is open.
            word = "other"
            send()
        case .pick(let index):
            word = "picked"
            // Only what the hold added goes; what was typed before stays.
            drafts.setText(preHold, for: draftKey)
            guard let asked = single, !activeSessionId.isEmpty else { break }
            let sid = activeSessionId
            Task { @MainActor in
                let refusal = await AnswerBox.pickByVoice(index: index, question: asked,
                                                          session: sid, client: client)
                if !refusal.isEmpty { say(refusal, for: terminalTab) }
            }
        }
        PhoneAnalytics.shared.chiefTalked(entry: entry, mode: mode, outcome: word)
    }

    /// The pair's End: the one press that ends Lead Agents.
    private func end() {
        guard arm.confirm(.missionEnd) else { return }
        note = ""
        let page = terminalTab
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.missionEnd)
            if !result.ok { say(result.detail, for: page) }
        }
    }

    /// The Mac's words for a press, drawn only while the page it was made on
    /// still shows: a refusal that lands after a swipe never sits under
    /// another terminal's dock.
    private func say(_ words: String, for page: String) {
        if page == terminalTab { note = words }
    }
}

/// One of Lead Agents' helpers, read-only: who it is, what it is on,
/// then its own turns — the brief it was handed first — drawn with the
/// conversation screen's rows. It watches `<session>#<agent>` on the one
/// watched conversation, so the ordinary check-in keeps it current; it
/// takes the watch on appear and gives back only its own.
struct HelperConversationPane: View {
    @ObservedObject var client: PhoneClient
    let session: String
    let agentId: String
    let label: String
    /// The live row; nil once the helper has finished.
    let row: SubagentRow?
    /// Whether the Comm tab is the one showing.
    let selected: Bool

    @State private var expanded: Set<Int> = []
    @State private var openRuns: Set<Int> = []
    @State private var atBottom = true
    /// Says whether a finger is moving the list (`ChatFollowsBottom`).
    @State private var keeper = ChatPlaceKeeper()
    /// A chip's picture, in its own sheet over this pane (`PicturePopup`).
    @State private var picture: PicturePick?

    private var key: String { ConversationSubject.key(session: session, agent: agentId) }

    private var turns: [ConversationTurn] { client.conversationCache.turns(key) }

    private var rows: [ConversationFold.Row] {
        ConversationFold.rows(Array(turns.suffix(300)))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            lead
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
            Rectangle().fill(Theme.hair).frame(height: 1)
            list
        }
        .picturePopup($picture, client: client)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .background(Theme.bg)
        .overlay(ScanlineOverlay())
        .onAppear { take() }
        .onDisappear { client.watchConversation(nil, ifWatching: key) }
        .onChange(of: selected) { _, isSelected in
            if isSelected { take() } else { client.watchConversation(nil, ifWatching: key) }
        }
        .onChange(of: client.conversationWatching) { _, watching in
            // Back in front with the watch gone: take it again.
            guard selected, watching == nil else { return }
            take()
        }
    }

    private func take() {
        guard selected, !session.isEmpty else { return }
        client.watchConversation(key)
        let own = key
        Task { await client.catchUpConversation(own) }
    }

    private var lead: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("helper · \(label)\(row == nil ? " · done" : "")")
                .font(Theme.Text.meta.mono(.medium))
                .foregroundStyle(Theme.phosphorBright)
                .fixedSize(horizontal: false, vertical: true)
            if let row, !row.description.isEmpty {
                Text(row.description)
                    .font(Theme.Text.meta.mono())
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let row, !row.activity.isEmpty {
                HStack(spacing: 8) {
                    Text(row.activity)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                    AgentChatterView(.caret, wait: .sending, seed: agentId,
                                     spoken: "\(label) is working")
                        .id(agentId)
                }
            }
            Text("read-only · a helper takes no typed line")
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.faint)
        }
        .accessibilityElement(children: .combine)
    }

    private var list: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 10) {
                    if turns.isEmpty {
                        Text(emptyLine)
                            .font(Theme.Text.micro.mono())
                            .foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    let shown = rows
                    ForEach(shown) { item in
                        rowView(item)
                            .id(item.id)
                            // Before iOS 18 the last row is the only signal.
                            .onAppear {
                                if #unavailable(iOS 18), item.id == shown.last?.id { atBottom = true }
                            }
                            .onDisappear {
                                if #unavailable(iOS 18), item.id == shown.last?.id { atBottom = false }
                            }
                    }
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 8)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(ChatPlaceProbe(keeper: keeper))
            }
            .modifier(ChatFollowsBottom(atBottom: atBottom, keeper: keeper,
                                        changed: { atBottom = $0 }) { keepAtEnd() })
            .onAppear {
                if let last = rows.last?.id { proxy.scrollTo(last, anchor: .bottom) }
            }
            .onChange(of: turns.count) { _, _ in
                guard atBottom else { return }
                keepAtEnd()
                // Rows measured late leave it short: land once more.
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { keepAtEnd() }
            }
        }
    }

    /// The scroll view's own offset, as in the chat (`CommChatView`): a
    /// `scrollTo` can stay pending and yank a reader who has since scrolled
    /// up. On the next turn, once the new rows are laid out.
    private func keepAtEnd() {
        DispatchQueue.main.async {
            guard atBottom, !keeper.moving else { return }
            keeper.toEnd()
        }
    }

    private var emptyLine: String {
        if let reason = client.conversationUnavailable[key], !reason.isEmpty {
            return "// no messages yet — \(reason)"
        }
        return "// no messages yet"
    }

    @ViewBuilder private func rowView(_ item: ConversationFold.Row) -> some View {
        switch item {
        case .turn(let turn):
            ConversationTurnRow(
                turn: turn, nickname: label,
                expanded: expanded.contains(turn.seq),
                result: result(for: turn),
                onToggle: { toggle(turn.seq) },
                onImage: { path in
                    picture = PicturePick(
                        sessionId: session, path: path,
                        sent: turn.kind == "user"
                            && SentPictures.split(turn.text).pictures.contains(path))
                },
                client: client, sessionId: session)
        case .run(let tools):
            ConversationRunRow(
                tools: tools,
                open: ConversationFold.runIsOpen(tools, id: item.id,
                                                 openRuns: openRuns, expanded: expanded),
                nickname: label,
                expanded: expanded,
                result: { result(for: $0) },
                onToggleRun: {
                    if ConversationFold.runIsOpen(tools, id: item.id,
                                                  openRuns: openRuns, expanded: expanded) {
                        openRuns.remove(item.id)
                        for tool in tools { expanded.remove(tool.seq) }
                    } else {
                        openRuns.insert(item.id)
                    }
                },
                onToggleTool: { toggle($0) })
        }
    }

    private func result(for turn: ConversationTurn) -> ConversationTurn? {
        guard turn.kind == "tool", expanded.contains(turn.seq),
              !turn.callId.isEmpty else { return nil }
        return turns.first { $0.kind == "result" && $0.callId == turn.callId }
    }

    private func toggle(_ seq: Int) {
        if expanded.contains(seq) { expanded.remove(seq) } else { expanded.insert(seq) }
    }
}

/// Photos on a Comm message: the bounds and the bubble's words. The Mac
/// refuses past the same bounds (`attachments.py`); these keep the phone
/// from asking for what it would only be refused.
enum CommAttach {
    static let maxPhotos = 8
    static let maxBytes = 20 * 1024 * 1024
    /// Bubbles kept per session, refused ones included, so a refusal is
    /// never wiped by the next send yet the list cannot grow for ever.
    static let keptEchoes = 12
    /// Half-second waits for another writer's lock before giving up.
    static let lockRetries = 20

    /// The person's bubble: the line, then how many photos went with it.
    static func echoText(_ line: String, photos: Int) -> String {
        guard photos > 0 else { return line }
        let tag = photos == 1 ? "[1 photo]" : "[\(photos) photos]"
        return line.isEmpty ? tag : "\(line) \(tag)"
    }
}

/// The leads' chat pushed over Agents. Its screen word stays `comm`.
struct LeadsPush: ViewModifier {
    @Binding var open: Bool
    /// The lead whose row was pressed.
    var tab: String = ""
    @ObservedObject var client: PhoneClient
    /// Whether Agents is the tab in front: only then is the chat watched.
    let front: Bool

    func body(content: Content) -> some View {
        content.navigationDestination(isPresented: $open) {
            CommView(client: client, selected: front && open, openTab: tab)
                .toolbar(.hidden, for: .navigationBar)
                .onAppear { PhoneAnalytics.shared.pushOverlay("comm") }
                .onDisappear { PhoneAnalytics.shared.popOverlay("comm") }
        }
    }
}
