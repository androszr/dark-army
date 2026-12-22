import PhotosUI
import SwiftUI

/// The Comm tab: talk to Lead Agents, Dark Army's one standing
/// lead session on the Mac — it answers and, when asked, acts — in plain words.
///
/// **The chat is the tab's only view** (5 Dec 2026, `CommChatView`,
/// `CommChat`): Lead Agents' conversation as bubbles, read from its
/// journal, with a composer pinned at the foot (the mic, the words and the
/// send arrow). The phone never mounts the emulator here and never takes the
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
/// Each page keeps its own unsent words and photos (`MissionPages.swap`), so
/// nothing typed for one terminal is sent to another; the typing dock stays
/// put under the pager and swaps its text. A newly opened terminal shows once
/// the Mac lists it (`pendingTab`); a vanished one falls back to main
/// (`MissionTabRules.selection`). Only the showing page's chat holds the
/// watched conversation. While Lead Agents has helpers running, a strip
/// on the main page names them (`CommHelperTabs`); a helper's tab is its own
/// conversation, read-only (`HelperConversationPane`).
///
/// Every word of state is `CommRules`' (byte-pinned to the Mac); every write
/// rides `client.post` — the receipt token, home-sealed or relay-first —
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
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    @State private var draft = ""
    /// The Chief Agent tab's **Queue | Chat** switch: Queue when the queue
    /// holds anything at the visit's start, else Chat (`ChiefQueuePane`).
    @State private var chiefPane: ChiefQueuePane = .chat
    /// The microphone was started by a talk link (Control Center, the widget):
    /// the next stop runs the release decision (`mode: armed`).
    @State private var armedTalk = false
    /// His reply read aloud after a line spoken into this chat
    /// (`voice.speakReplies`, off by default, this device only): armed by a
    /// spoken send or pick, disarmed by a typed line or leaving the tab.
    @AppStorage("voice.speakReplies") private var speakReplies = false
    @State private var speakArm: CommChat.SpeakArm?
    /// The wait for his reply to the armed line; one at a time.
    @State private var speakWait: Task<Void, Never>?
    @ObservedObject private var speaker = ReplySpeaker.shared
    /// The draft as it stood when listening began: a spoken pick clears only
    /// what the hold added.
    @State private var preHold = ""
    @State private var talkEntry = "chat"
    @ObservedObject private var router = PhoneRouter.shared
    @ObservedObject private var voice = DictationEngine.shared
    @State private var note = ""
    @State private var opening = false
    @State private var openedThisVisit = false
    /// What the person sent that the journal has not recorded yet, per
    /// session (`CommChat.pending` prunes it on every pass).
    @State private var echoes: [String: [CommChat.Echo]] = [:]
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
    /// Every other page's unsent words and photos, by tab id; the showing
    /// page's live in `draft` / `staged` / `stagingId`.
    @State private var parked: [String: MissionPages.Parked] = [:]
    @State private var addingTab = false
    /// The + asked "Claude or Local?" (`MissionLocalChoice`).
    @State private var askLocal = false
    /// Long-press Rename…: the tab being named (`""` is main) and the field.
    @State private var renaming = false
    @State private var renamingTab = ""
    @State private var renameText = ""
    @State private var confirmClose = false
    /// *Clear chat…* from the dock's "…" menu waits for its confirmation.
    @State private var confirmClear = false
    @StateObject private var arm = Arm()
    /// The cyber composer holds the caret (`CyberTextField`, a UIKit field,
    /// so a plain flag rather than `@FocusState`).
    @State private var composerFocused = false
    /// When the last message went out: the dock plays the terminal's Enter
    /// episode from then (`CyberField`), nil at rest.
    @State private var sentAt: Double?
    /// The send chain: one line after another, each waiting for the one
    /// before it, so a second message typed while the first is still on its
    /// way is queued behind it rather than refused.
    @State private var sendChain: Task<Void, Never>?
    /// Photos picked for the next message: uploaded the moment they are
    /// picked into one staging folder, sent as `attachments` with the line.
    @State private var showingPhotos = false
    @State private var picked: [PhotosPickerItem] = []
    @State private var staged: [String] = []
    /// The staging folders with a photo still on its way to the Mac. The
    /// dock says "sending photo" and holds Send only on the page whose
    /// folder it is.
    @State private var uploadingOwners: Set<String> = []
    @State private var stagingId = UUID().uuidString.lowercased()

    private var mission: MissionSection { client.snapshot.mission }

    /// A photo for the showing page's message is still on its way.
    private var uploading: Bool { uploadingOwners.contains(stagingId) }

    /// The extra tab showing, or nil on main.
    private var extraTab: MissionTab? {
        terminalTab.isEmpty ? nil : mission.tabs.first { $0.id == terminalTab }
    }

    /// The session the chat talks to: the main one, or the extra tab's.
    private var activeSessionId: String {
        extraTab?.sessionId ?? mission.sessionId
    }

    private var row: (Agent, String)? {
        client.snapshot.agents.row(session: activeSessionId)
    }

    /// The showing page's status: what the dock and the chips read.
    private var status: String { status(for: terminalTab) }

    /// One page's status word, `CommRules`' own: main's, or that extra tab's.
    private func status(for id: String) -> String {
        if opening { return "starting" }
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

    /// The composer's empty words say what typing does now
    /// (`CommChat.phaseHint`), the plain invitation where the phase has none.
    private var composerHint: String {
        let hint = CommChat.phaseHint(phase(for: terminalTab), name: who)
        return hint.isEmpty ? "Message \(who)" : hint
    }

    /// Whom this chat speaks to in its labels: the Chief Agent in his tab,
    /// Lead Agents everywhere else (21 Dec 2026).
    private var who: String { chief ? ChiefAgent.role : CommChat.title }

    /// The extra tabs' ids, in the Mac's order. The Chief Agent's tab is
    /// his own tab's page, never one of Comm's.
    private var extraIds: [String] { mission.tabs.filter { !$0.chief }.map(\.id) }

    /// The Chief Agent's live tab id, `""` while he is not running.
    private var chiefTabId: String {
        mission.tabs.first { $0.chief && $0.alive }?.id ?? ""
    }

    /// The pager's pages: Comm's terminals, or the Chief Agent's one.
    private var pageIds: [String] {
        guard chief else { return MissionPages.ids(extra: extraIds) }
        return chiefTabId.isEmpty ? [] : [chiefTabId]
    }

    private var helperTabs: [CommHelperTabs.Tab] {
        let live = (row?.0.subagentRows ?? []).map { (id: $0.agentId, label: $0.label) }
        return CommHelperTabs.tabs(
            live: live, selected: helper, selectedLabel: helperLabel,
            supported: client.snapshot.board.subagentConversationSupported
                && mission.alive && terminalTab.isEmpty)
    }

    private var selectedHelper: SubagentRow? {
        row?.0.subagentRows.first { $0.agentId == helper }
    }

    /// The echoes still to draw for one page's session.
    private func echoes(for session: String) -> [CommChat.Echo] {
        let turns = client.conversationCache.turns(session).map {
            CommChat.Turn(seq: $0.seq, kind: $0.kind, ts: $0.ts, text: $0.text)
        }
        return CommChat.pending(echoes[session] ?? [], turns: turns,
                                now: Date().timeIntervalSince1970)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if chief {
                ChiefAgentHeader(status: chiefTabId.isEmpty
                                   ? (opening ? "starting" : "off") : status)
                if !chiefTabId.isEmpty { chiefPaneSwitch }
            } else if mission.available, mission.alive || !mission.tabs.isEmpty {
                terminalHeader
            }
            let tabs = helperTabs
            if !tabs.isEmpty {
                tabStrip(tabs)
            }
            if chief, chiefPane == .queue, !chiefTabId.isEmpty {
                ChiefQueueView(client: client, items: mission.chiefAsks,
                                snoozeChoices: mission.chiefQueueSnoozeChoices)
            } else if !helper.isEmpty, tabs.contains(where: { $0.id == helper }) {
                HelperConversationPane(
                    client: client,
                    session: mission.sessionId,
                    agentId: helper,
                    label: CommHelperTabs.label(helperLabel, id: helper),
                    row: selectedHelper,
                    selected: selected)
                    .id(helper)
            } else {
                // One page per terminal, tagged by tab id so a tab closing in
                // front of the showing one never moves the person; a swipe
                // writes `terminalTab` straight through the binding, so every
                // side effect of a page change lives in its `.onChange`.
                if chief && chiefTabId.isEmpty {
                    chiefClosed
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
                if mission.available, !CommRules.showsOpen(status: status),
                   !(chief && chiefTabId.isEmpty) {
                    dock
                }
            }
        }
        .background(Theme.bg)
        .onAppear {
            openedThisVisit = false
            if chief { chiefPane = .initial(count: ChiefQueuePane.awakeCount(mission.chiefAsks)) }
            if chief, !chiefTabId.isEmpty { terminalTab = chiefTabId }
            openIfNeeded(force: false)
            armTalkIfAsked()
        }
        .onChange(of: router.talkSignal) { _, _ in armTalkIfAsked() }
        .onChange(of: chiefTabId) { _, _ in armTalkIfAsked() }
        .onChange(of: voice.activeField) { old, new in
            if chief, new == "comm.ask" { preHold = draft }
            guard chief, old == "comm.ask", new == nil else { return }
            if armedTalk {
                armedTalk = false
                // Act only on the person's own stop; a cap, a recogniser end,
                // leaving the app or an interruption keeps the words.
                spoke(draft, mode: "armed", byPerson: DictationEngine.shared.lastStop == .person)
            } else if holdEnded {
                holdEnded = false
            } else if !CommRules.line(from: draft).isEmpty {
                // A tap's dictation stays in the field, as it always did.
                PhoneAnalytics.shared.chiefTalked(entry: "chat", mode: "tap", outcome: "kept")
            }
        }
        .onChange(of: selected) { _, isSelected in
            if isSelected {
                openedThisVisit = false
                if chief { chiefPane = .initial(count: ChiefQueuePane.awakeCount(mission.chiefAsks)) }
                openIfNeeded(force: false)
                armTalkIfAsked()
            } else {
                arm.disarm()
                composerFocused = false
                stopReading(.dismissed)
            }
        }
        .onChange(of: speakArm) { _, armed in
            speakWait?.cancel()
            speakWait = armed == nil ? nil : Task { @MainActor in await speakLoop() }
        }
        .onDisappear {
            arm.disarm()
            stopReading(.dismissed)
        }
        .onChange(of: mission.tabs.map(\.id)) { _, ids in
            // The vanish rule first (byte-pinned), then a terminal opened
            // with + becomes the showing page once the Mac lists it. An
            // ordinary update moves nobody.
            if chief {
                // The Chief Agent tab follows the Chief Agent's one tab.
                if terminalTab != chiefTabId { terminalTab = chiefTabId }
                return
            }
            let kept = MissionTabRules.selection(terminalTab, tabs: mission.tabs)
            let next = MissionPages.arrive(kept: kept, pending: pendingTab, extra: ids)
            if next.pending != pendingTab { pendingTab = next.pending }
            if next.shown != terminalTab { terminalTab = next.shown }
            parked = MissionPages.prune(parked, extra: ids)
        }
        .onChange(of: terminalTab) { old, new in
            // Every page change — a swipe, a dot, VoiceOver, the vanish rule
            // or a promotion — lands here.
            helper = ""
            helperLabel = ""
            arm.disarm()
            composerFocused = false
            note = ""
            if !pendingTab.isEmpty, pendingTab != new { pendingTab = "" }
            // Dictation writes into the dock's text from a base frozen when
            // it started: left running, it would carry the leaving page's
            // words into the arriving page's message. Only Comm's own mic —
            // a field elsewhere keeps listening.
            if DictationEngine.shared.isListening("comm.ask") {
                DictationEngine.shared.stop(.system)
            }
            let next = MissionPages.swap(
                current: MissionPages.Parked(draft: draft, staged: staged,
                                             stagingId: stagingId),
                parked: parked, leaving: old, arriving: new,
                fresh: UUID().uuidString.lowercased(),
                uploading: uploadingOwners.contains(stagingId))
            draft = next.current.draft
            staged = next.current.staged
            stagingId = next.current.stagingId
            parked = MissionPages.prune(next.parked, extra: extraIds)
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
        .confirmationDialog(MissionTabRules.closeQuestion,
                            isPresented: $confirmClose, titleVisibility: .visible) {
            DecryptButton(MissionTabRules.closeVerb, role: .destructive) { closeTab() }
            DecryptButton("Cancel", role: .cancel) {}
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
                                Text(tab.live ? tab.label : "\(tab.label) · done")
                                    .font(Theme.Text.meta.mono(on ? .semibold : .regular))
                                    .foregroundStyle(on ? Theme.phosphorBright : Theme.dim)
                                Rectangle()
                                    .fill(on ? Theme.phosphorBright : Color.clear)
                                    .frame(height: 2)
                            }
                            .padding(.horizontal, 8)
                            .frame(minHeight: 44)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel(tab.id.isEmpty ? "Lead Agents"
                                            : "Helper \(tab.label)\(tab.live ? "" : ", finished")")
                        .accessibilityAddTraits(on ? .isSelected : [])
                    }
                }
                .padding(.horizontal, 10)
            }
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
    }

    /// One page's session: main's, or that extra tab's.
    private func pageSession(_ id: String) -> String {
        id.isEmpty ? mission.sessionId : (mission.tabs.first { $0.id == id }?.sessionId ?? "")
    }

    /// The tab's state dot, in its phase's colour (`CommChat.phase`), the
    /// same as the page header's pill.
    private func tabDot(_ id: String) -> Color {
        CommPhoneLook.tint(phase(for: id))
    }

    /// Where one page's chat stands: its status word, whether its row runs
    /// and whether a permission or a question waits on a person.
    private func phase(for id: String) -> CommChat.Phase {
        let session = pageSession(id)
        let row = client.snapshot.agents.row(session: session)
        let waiting = row?.1 == "waiting"
            || !(row?.0.questionList ?? []).isEmpty
            || client.snapshot.permissions.contains { $0.sessionId == session && !session.isEmpty }
        return CommChat.phase(status: status(for: id), running: row?.1 == "running",
                              waiting: waiting)
    }

    /// The pages' header: the showing terminal's state dot and name, one dot
    /// per page (none with one page; a tap jumps), then + to open another.
    /// The name is one VoiceOver element that says where it stands and
    /// steps between pages on a swipe up or down; press and hold it for
    /// Rename… / Reset name.
    private var terminalHeader: some View {
        let extra = extraIds
        let agents = client.snapshot.agents
        let label = MissionTabRules.label(
            terminalTab, tabs: mission.tabs, mainName: mission.mainName,
            titles: MissionTabRules.titles(mainSession: mission.sessionId,
                                           tabs: mission.tabs) {
                agents.row(session: $0)?.0.name
            })
        return VStack(spacing: 0) {
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 4) {
                HStack(spacing: 6) {
                    Circle().fill(tabDot(terminalTab))
                        .frame(width: 7, height: 7)
                        .accessibilityHidden(true)
                    Text(label)
                        .font(Theme.Text.meta.mono(.semibold))
                        .foregroundStyle(Theme.phosphorBright)
                        .fixedSize(horizontal: false, vertical: true)
                    if MissionLocalChoice.isLocal(terminalTab, mission: mission) {
                        // The Mac's record says this page runs locally.
                        Text(LocalMark.local)
                            .font(Theme.mono(9, weight: .bold))
                            .foregroundStyle(Theme.phosphor)
                            .padding(.horizontal, 3)
                            .overlay(Rectangle().strokeBorder(
                                Theme.phosphor.opacity(0.6), lineWidth: 1))
                            .accessibilityHidden(true)
                    }
                }
                .frame(minHeight: 44)
                .contentShape(Rectangle())
                .accessibilityElement(children: .combine)
                .accessibilityLabel(MissionPages.spoken(
                    label: label, position: MissionPages.position(of: terminalTab, extra: extra)))
                .accessibilityAdjustableAction { direction in
                    switch direction {
                    case .increment:
                        if let next = MissionPages.neighbour(of: terminalTab, extra: extra,
                                                             forward: true) {
                            chooseTerminal(next)
                        }
                    case .decrement:
                        if let next = MissionPages.neighbour(of: terminalTab, extra: extra,
                                                             forward: false) {
                            chooseTerminal(next)
                        }
                    @unknown default:
                        break
                    }
                }
                .contextMenu {
                    if client.snapshot.board.parityVerbsWritable {
                        let id = terminalTab
                        DecryptButton(PhoneTabRename.renameLabel) {
                            renameText = tabName(id)
                            renamingTab = id
                            renaming = true
                        }
                        if !tabName(id).isEmpty {
                            DecryptButton(PhoneTabRename.resetLabel) {
                                renameTab(id, to: "")
                            }
                        }
                    }
                    // An extra terminal closes from its name too, through
                    // the same confirmation as the page's own Close.
                    if !terminalTab.isEmpty {
                        let id = terminalTab
                        DecryptButton(MissionTabRules.closeVerb, role: .destructive) {
                            closingTab = id
                            confirmClose = true
                        }
                    }
                }
                .accessibilityAction(named: MissionTabRules.closeVerb) {
                    guard !terminalTab.isEmpty else { return }
                    closingTab = terminalTab
                    confirmClose = true
                }
                // Stacked, a spacer would grow the header down the screen.
                if !dynamicTypeSize.isAccessibilitySize { Spacer(minLength: 0) }
                HStack(spacing: 0) {
                    if MissionPages.showsDots(extra: extra) {
                        ForEach(MissionPages.ids(extra: extra), id: \.self) { id in
                            DecryptButton(action: { chooseTerminal(id) }) {
                                Circle()
                                    .fill(id == terminalTab ? Theme.phosphorBright : Theme.faint)
                                    .frame(width: 7, height: 7)
                                    .frame(minWidth: 44, minHeight: 44)
                                    .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            // The name's adjustable action covers the dots.
                            .accessibilityHidden(true)
                        }
                    }
                    DecryptButton(action: { addTab() }) {
                        Text(addingTab ? "…" : MissionTabRules.addLabel)
                            .font(Theme.Text.body.mono(.semibold))
                            .foregroundStyle(Theme.phosphor)
                            .padding(.horizontal, 10)
                            .frame(minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .disabled(addingTab)
                    .accessibilityLabel("Open another Lead Agents terminal")
                }
            }
            .padding(.horizontal, 10)
            Rectangle().fill(Theme.hair).frame(height: 1)
            if MissionLocalChoice.isLocal(terminalTab, mission: mission),
               !mission.localOffer.caveat.isEmpty {
                // Once under the header, not per message.
                Text(mission.localOffer.caveat)
                    .font(Theme.Text.meta.mono())
                    .foregroundStyle(Theme.dim)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 4)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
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
                let next = MissionPages.arrive(kept: terminalTab, pending: pendingTab,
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

    /// One terminal's page: its header, then its chat (or, off or ended,
    /// Open Lead Agents). Only the showing page's chat is `selected`, so
    /// a neighbour mounted beside it never takes the watched conversation.
    private func missionPage(_ id: String) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            // His own header (`ChiefAgentHeader`) is already above the pager.
            if !chief { pageHeader(id) }
            CommPhoneSweep(phase: phase(for: id), ticking: selected && id == terminalTab)
            if CommRules.showsOpen(status: status(for: id)) || !mission.available {
                closed(id)
            } else {
                CommChatView(client: client, session: pageSession(id),
                             selected: selected && id == terminalTab, status: status(for: id),
                             echoes: echoes(for: pageSession(id)),
                             // The Chief Agent's own conversation speaks as him.
                             name: chief ? ChiefAgent.title : CommChat.title)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .simultaneousGesture(TapGesture().onEnded { composerFocused = false })
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
    }

    /// The typing dock under the pager: the refusal, the staged photos, the
    /// suggested questions and the composer — the showing page's.
    private var dock: some View {
        VStack(alignment: .leading, spacing: 0) {
            refusal
                .padding(.horizontal, 14)
            stagedStrip
                .padding(.horizontal, 14)
            if chief, speaker.speaking {
                speakingRow
                    .padding(.top, 6)
            }
            if chief {
                chiefRow
                    .padding(.top, 6)
            }
            if CommRules.showsChips(messageCount: pageHasMessages ? 1 : 0) {
                chipRow
                    .padding(.top, 6)
            }
            composer
                .padding(.horizontal, 12)
                .padding(.vertical, 8)
        }
    }

    /// Who the page's chat is with and how it is: the mark, the name, the
    /// status with its dot, and End (or Close on an extra terminal); armed,
    /// End's `[Cancel] [End]` pair takes its own line beneath.
    private func pageHeader(_ id: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            pageHeaderLine(id)
            if id.isEmpty, arm.missionEnd != nil,
               CommRules.showsEnd(status: status(for: id)) {
                endConfirm
                    .padding(.horizontal, 14)
                    .padding(.bottom, 8)
            }
        }
    }

    private func pageHeaderLine(_ id: String) -> some View {
        HStack(spacing: 10) {
            CommPhoneBadge(size: 30, nickname: client.snapshot.agents.row(
                session: id.isEmpty ? mission.sessionId
                    : (mission.tabs.first { $0.id == id }?.sessionId ?? "")
            )?.0.nickname ?? "")
            VStack(alignment: .leading, spacing: 2) {
                Text(CommChat.title)
                    .font(Theme.Text.body.mono(.semibold))
                    .foregroundStyle(Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
                CommPhonePhasePill(phase: phase(for: id))
            }
            .accessibilityElement(children: .combine)
            .accessibilityLabel("Lead Agents: \(CommChat.phaseWord(phase(for: id)).capitalized)")
            Spacer(minLength: 0)
            controls(for: id)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 6)
    }

    /// Off or ended: one Open leads the page, the Mac's refusal under it on
    /// the page showing.
    private func closed(_ id: String) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                if client.refreshing {
                    AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                     spoken: "Checking with the Mac")
                        .id("refresh")
                }
                Text("# darkarmy · lead agents")
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.faint)
                    .accessibilityAddTraits(.isHeader)
                if !mission.available {
                    Text(Self.olderMacSentence)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    Text("Lead Agents is \(status(for: id)). Open it to ask what the agents are doing.")
                        .font(Theme.Text.meta.mono())
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                    DecryptButton(action: { openIfNeeded(force: true) }) {
                        Text("Open Lead Agents")
                            .font(Theme.Text.meta.mono())
                            .frame(minHeight: 44)
                    }
                    .disabled(opening)
                    if id == terminalTab { refusal }
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .scrollDismissesKeyboard(.interactively)
        .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
        .tint(Theme.phosphor)
        .background(Theme.bg)
        .overlay(ScanlineOverlay())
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
                .foregroundStyle(Theme.attention)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityLabel("Dark Army says: \(note)")
        }
    }

    // MARK: the composer

    private var sendable: Bool {
        (!CommRules.line(from: draft).isEmpty || !staged.isEmpty)
            && !uploading && !overCap && CommRules.canAsk(status: status)
    }

    /// The draft as `CommRules.message` would send it, unclamped, in scalars.
    private var draftLength: Int { CommRules.length(of: draft) }
    private var overCap: Bool { draftLength > CommRules.maxChars }
    private var counterText: String {
        overCap ? "\(CommRules.counter(length: draftLength)) · \(CommRules.overCapLine(length: draftLength))"
                : CommRules.counter(length: draftLength)
    }
    /// The send circle is Stop while the session works and nothing is typed.
    private var stopShown: Bool {
        status == "thinking" && CommRules.line(from: draft).isEmpty && staged.isEmpty
    }

    /// The photos waiting to go with the next line, each removable.
    @ViewBuilder
    private var stagedStrip: some View {
        if !staged.isEmpty || uploading {
            HStack(spacing: 8) {
                Image(systemName: "photo")
                    .font(Theme.Text.meta.mono())
                    .foregroundStyle(Theme.accent)
                    .accessibilityHidden(true)
                Text(uploading ? "sending photo to the Mac…"
                     : staged.count == 1 ? "1 photo attached"
                     : "\(staged.count) photos attached")
                    .font(Theme.Text.meta.mono())
                    .foregroundStyle(Theme.dim)
                Spacer()
                if !staged.isEmpty && !uploading {
                    DecryptButton(action: { staged = [] }) {
                        Text("clear")
                            .font(Theme.Text.meta.mono())
                            .foregroundStyle(Theme.dim)
                            .frame(minWidth: 44, minHeight: 44)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Remove the attached photos")
                }
            }
        }
    }

    /// The dock's photo button, a 44×44 square beside the microphone.
    private var photoButton: some View {
        DecryptButton(action: { showingPhotos = true }) {
            Image(systemName: "photo.badge.plus")
                .font(Theme.Text.body.mono())
                .foregroundStyle(staged.isEmpty ? Theme.faint : Theme.accent)
                .frame(width: 44, height: 44)
                .overlay(Rectangle().stroke(Theme.control, lineWidth: 1))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(uploading || staged.count >= CommAttach.maxPhotos)
        .accessibilityLabel("Attach a photo or screenshot")
    }

    /// His reply is being read aloud: the mark, and Stop reading.
    private var speakingRow: some View {
        HStack(spacing: 8) {
            Image(systemName: "speaker.wave.2")
                .font(Theme.Text.meta.mono())
                .foregroundStyle(Theme.muted)
                .accessibilityHidden(true)
            Text(CommChat.speakingLine)
                .font(Theme.Text.meta.mono())
                .foregroundStyle(Theme.muted)
            Spacer(minLength: 0)
            DecryptButton(action: { ReplySpeaker.shared.stop(.stopped) }) {
                Text(CommChat.stopSpeakingLabel)
                    .font(Theme.Text.meta.mono(.medium))
                    .foregroundStyle(Theme.accent)
                    .padding(.horizontal, 12)
                    .frame(minHeight: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
        }
        .padding(.horizontal, 12)
    }

    /// The Chief Agent tab's **Queue and Chat** switch, under his header.
    private var chiefPaneSwitch: some View {
        Picker("", selection: $chiefPane) {
            Text(ChiefQueuePane.queueLabel(
                awake: ChiefQueuePane.awakeCount(mission.chiefAsks),
                snoozed: ChiefQueuePane.snoozedCount(mission.chiefAsks)))
                .tag(ChiefQueuePane.queue)
            Text(ChiefQueuePane.chatLabel).tag(ChiefQueuePane.chat)
        }
        .pickerStyle(.segmented)
        .padding(.horizontal, 14)
        .padding(.vertical, 6)
    }

    /// The Chief Agent's buttons, one scrolling line: Status & next first,
    /// then Go, Fix it, Leads? and Lineup (`CommRules.chiefChips`). The
    /// sealed door counts each press by its line (`chief_status_pressed`,
    /// `chief_chip_pressed`).
    private var chiefRow: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(CommRules.chiefChips, id: \.key) { chip in
                    DecryptButton(action: { press(chip.question) }) {
                        Text(chip.label)
                            .font(Theme.Text.meta.mono(.medium))
                            .foregroundStyle(Theme.accent)
                            .padding(.horizontal, 10)
                            .frame(minHeight: 44)
                            .background(Capsule().fill(Theme.accent.opacity(0.08)))
                            .overlay(Capsule().stroke(Theme.accent.opacity(0.35), lineWidth: 1))
                            .contentShape(Capsule())
                    }
                    .buttonStyle(.plain)
                    .disabled(!CommRules.canAsk(status: status))
                    .opacity(CommRules.canAsk(status: status) ? 1 : 0.45)
                    .accessibilityLabel(chip.label)
                    .accessibilityHint(chip.question)
                }
            }
            .padding(.horizontal, 12)
        }
    }

    /// The suggested questions, one scrolling row above the composer.
    private var chipRow: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(Array(CommRules.chips.enumerated()), id: \.offset) { _, chip in
                    DecryptButton(action: { press(chip.question) }) {
                        Text(chip.label)
                            .font(Theme.Text.meta.mono(.medium))
                            .foregroundStyle(Theme.accent)
                            .padding(.horizontal, 12)
                            .frame(minHeight: 44)
                            .background(Capsule().fill(Theme.accent.opacity(0.08)))
                            .overlay(Capsule().stroke(Theme.accent.opacity(0.35), lineWidth: 1))
                            .contentShape(Capsule())
                    }
                    .buttonStyle(.plain)
                    .disabled(!CommRules.canAsk(status: status))
                    .opacity(CommRules.canAsk(status: status) ? 1 : 0.45)
                    .accessibilityLabel(CommRules.isKey(chip.question) ? chip.label : chip.question)
                }
            }
            .padding(.horizontal, 12)
        }
    }

    private var composer: some View {
        VStack(alignment: .trailing, spacing: 4) {
            if !counterText.isEmpty {
                Text(counterText)
                    .font(Theme.Text.meta.mono())
                    .foregroundStyle(overCap || draftLength == CommRules.maxChars
                                     ? Theme.attention : Theme.faint)
                    .accessibilityLabel(overCap ? CommRules.overCapLine(length: draftLength)
                                        : "\(draftLength) of \(CommRules.maxChars) characters")
            }
            composerRow
        }
    }

    /// Whether the showing page's chat has a bubble or a pending send: the
    /// chips fold into the "…" menu from then on (`CommRules.showsChips`).
    private var pageHasMessages: Bool {
        let sid = pageSession(terminalTab)
        // Never the bubbles themselves: the dock is asked on every keystroke
        // (`CommChat.drawsBubble`).
        return client.conversationCache.turns(sid).contains {
            CommChat.drawsBubble(kind: $0.kind, text: $0.text)
        } || !echoes(for: sid).isEmpty
    }

    /// The dock's "…": what the chips were, plus *Clear chat…*, which asks
    /// first (a confirmation dialog) before typing `/clear`.
    private var moreMenu: some View {
        Menu {
            ForEach(CommRules.menuLines(mission: true), id: \.label) { line in
                DecryptButton(line.label) { press(line.question) }
            }
            Divider()
            DecryptButton("Clear chat…", role: .destructive) { confirmClear = true }
        } label: {
            Text("…")
                .font(Theme.Text.body.mono(.bold))
                .foregroundStyle(Theme.dim)
                .frame(width: 44, height: 44)
                .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .stroke(Theme.hair, lineWidth: 1))
                .contentShape(Rectangle())
        }
        .disabled(!CommRules.canAsk(status: status))
        .opacity(CommRules.canAsk(status: status) ? 1 : 0.45)
        .accessibilityLabel("More for \(who)")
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

    private var composerRow: some View {
        HStack(alignment: .bottom, spacing: 8) {
            if pageHasMessages { moreMenu }
            CyberTextField(text: $draft,
                           placeholder: CommRules.canAsk(status: status)
                               ? (ownWordsQuestion != nil ? CommChat.ownWordsPlaceholder : composerHint)
                               : "\(who) is \(status)",
                           focused: $composerFocused,
                           busy: status == "thinking",
                           sentAt: sentAt,
                           font: CyberTextField.scaledMono(13),
                           textColor: UIColor(Theme.text),
                           placeholderColor: UIColor(Theme.faint),
                           fill: UIColor(Theme.well),
                           accessibilityLabel: "Message for \(who)")
                .hidesKeyboard(when: composerFocused)
                .padding(.horizontal, 12)
                .padding(.vertical, 12)
                .frame(minHeight: 44)
                .background(RoundedRectangle(cornerRadius: 20, style: .continuous).fill(Theme.well))
                .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous)
                    .stroke(composerFocused ? CommPhoneLook.cyber.opacity(0.7) : Theme.hair,
                            lineWidth: 1))
                .overlay(CyberEdgeSweep(sentAt: sentAt))
                .shadow(color: composerFocused ? CommPhoneLook.cyber.opacity(0.25) : .clear,
                        radius: 6)
                .contentShape(Rectangle())
                .onTapGesture { composerFocused = true }
            // Two finger-sized squares in a row (UI audit Q6), never the
            // two half-height ones stacked that a thumb could not tell apart.
            HStack(spacing: 4) {
                MicButton(id: "comm.ask", text: $draft, compact: true)
                photoButton
            }
            .environment(\.micHoldEnd, chief ? { words in spoke(words, mode: "hold") } : nil)
            if stopShown {
                DecryptButton(action: { press(CommRules.stopKey) }) {
                    RoundedRectangle(cornerRadius: 3, style: .continuous)
                        .fill(Theme.attention)
                        .frame(width: 14, height: 14)
                        .frame(width: 44, height: 44)
                        .background(Circle().stroke(Theme.attention, lineWidth: 1.5))
                        .contentShape(Circle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Stop \(who)")
            } else {
                DecryptButton(action: { send(draft) }) {
                    Image(systemName: "arrow.up")
                        .font(Theme.Text.body.mono(.bold))
                        .foregroundStyle(sendable ? Theme.accentInk : Theme.dim)
                        .frame(width: 44, height: 44)
                        .background(Circle().fill(sendable ? Theme.accent : Theme.control))
                        .contentShape(Circle())
                }
                .buttonStyle(.plain)
                .disabled(!sendable)
                .accessibilityLabel("Send to \(who)")
            }
        }
        // The terminal's Enter episode over the whole dock on send.
        .overlay(CyberDockRain(sentAt: sentAt, ground: Theme.bg).padding(-6))
        .photosPicker(isPresented: $showingPhotos, selection: $picked,
                      maxSelectionCount: max(1, CommAttach.maxPhotos - staged.count),
                      matching: .images)
        .onChange(of: picked) { _, items in
            guard !items.isEmpty else { return }
            Task { await upload(items) }
        }
    }

    /// Each photo goes to the Mac the moment it is picked, into this
    /// message's staging folder — home Wi-Fi only, as everywhere else. The
    /// page and its folder are taken at the pick: a swipe while a photo is
    /// still on its way never carries it to another terminal's message.
    private func upload(_ items: [PhotosPickerItem]) async {
        let owner = stagingId
        let page = terminalTab
        guard !uploadingOwners.contains(owner) else { return }
        uploadingOwners.insert(owner)
        // The picker is free again at once: another page may pick its own.
        picked = []
        defer { uploadingOwners.remove(owner) }
        note = ""
        var count = staged.count
        for item in items {
            guard count < CommAttach.maxPhotos else { break }
            guard let data = try? await item.loadTransferable(type: Data.self),
                  !data.isEmpty else {
                say("that photo could not be read", for: page)
                continue
            }
            guard data.count <= CommAttach.maxBytes else {
                say("that file is larger than 20 MB", for: page)
                continue
            }
            let ext = item.supportedContentTypes.first?.preferredFilenameExtension ?? "jpg"
            let result = await client.upload(stagingId: owner,
                                             name: "photo-\(count + 1).\(ext)",
                                             data: data)
            if result.ok, !result.detail.isEmpty {
                count += 1
                keepPhoto(result.detail, owner: owner, page: page)
            } else {
                say(result.detail.isEmpty ? "that photo did not reach the Mac" : result.detail,
                    for: page)
            }
        }
    }

    /// An uploaded photo joins the message it was picked for: the showing
    /// one while its folder is still the dock's, else the parked message in
    /// that folder, else the page it was picked on (parked, if the person
    /// has swiped away; dropped if the Mac has closed that terminal).
    private func keepPhoto(_ path: String, owner: String, page: String) {
        if stagingId == owner {
            staged.append(path)
        } else if let key = parked.first(where: { $0.value.stagingId == owner })?.key {
            parked[key]?.staged.append(path)
        } else if page != terminalTab {
            guard MissionPages.ids(extra: extraIds).contains(page) else { return }
            var entry = parked[page]
                ?? MissionPages.Parked(draft: "", staged: [], stagingId: owner)
            entry.staged.append(path)
            parked[page] = entry
        } else {
            staged.append(path)
        }
    }

    // MARK: the controls (End, or Close on an extra terminal tab)

    /// The page's own control: Close on an extra terminal (that terminal,
    /// whichever page shows when the confirmation is answered), End on main.
    private func controls(for id: String) -> some View {
        AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 8) {
            if !id.isEmpty {
                DecryptButton(role: .destructive, action: {
                    closingTab = id
                    confirmClose = true
                }) {
                    Text(MissionTabRules.closeVerb)
                        .font(Theme.Text.meta.mono())
                        .foregroundStyle(Theme.dim)
                        .frame(minHeight: 44)
                }
                .accessibilityLabel("Close this Lead Agents terminal")
            } else if CommRules.showsEnd(status: status(for: id)) {
                // End arms only; the confirm is the pair under the header
                // (`endConfirm`), never a second press on this spot. Armed,
                // this button rests inert so a double tap lands on nothing.
                let armed = arm.missionEnd != nil
                DecryptButton(action: { arm.arm(.missionEnd) }) {
                    Text(CommRules.endVerb)
                        .font(Theme.Text.meta.mono())
                        .foregroundStyle(armed ? Theme.faint : Theme.dim)
                        .frame(minHeight: 44)
                }
                .disabled(armed)
                .accessibilityLabel("End Lead Agents")
                .accessibilityHint("Asks to confirm below")
            }
        }
    }

    /// End's inline confirmation (UI audit B2), the agent screen's
    /// `quietConfirm`: the question, then Cancel and End side by side on
    /// their own line under the header, away from the spot that armed it.
    private var endConfirm: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(CommRules.endQuestion)
                .font(Theme.Text.body.prose(.medium))
                .foregroundStyle(Theme.attention)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 12) {
                DecryptButton("Cancel") { arm.disarm() }
                    .buttonStyle(AlarmOutline(variant: .quiet))
                    .frame(maxWidth: .infinity)
                DecryptButton(CommRules.endVerb) { end() }
                    .buttonStyle(AlarmOutline(variant: .danger))
                    .frame(maxWidth: .infinity)
                    .accessibilityLabel("Confirm end Lead Agents")
            }
        }
    }

    // MARK: the writes

    /// One `mission_open` per appearance where the Mac says it is not
    /// alive; `force` is the Open press, which is a gesture of its own
    /// and never gated on the visit.
    private func openIfNeeded(force: Bool) {
        guard selected || force else { return }
        if chief {
            openChief(force: force)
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

    /// The Chief Agent tab's open: `chief_open` once per visit while the Chief
    /// Agent is not running, or on the person's press.
    private func openChief(force: Bool) {
        guard mission.available, chiefTabId.isEmpty, !opening else { return }
        if !force {
            guard !openedThisVisit else { return }
            openedThisVisit = true
        }
        opening = true
        note = ""
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.chiefOpen)
            opening = false
            if !result.ok {
                say(result.detail, for: terminalTab)
            } else if !chiefTabId.isEmpty {
                // The post's own refresh already listed him, when it could.
                terminalTab = chiefTabId
            }
        }
    }

    /// The Chief Agent tab while the Chief Agent is not running: his face, one
    /// sentence and Open.
    private var chiefClosed: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                ChiefAgentIntro()
                if !mission.available {
                    Text(Self.olderMacSentence)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    DecryptButton(action: { openChief(force: true) }) {
                        Text(opening ? ChiefAgent.opening : ChiefAgent.openVerb)
                            .font(Theme.Text.meta.mono())
                            .frame(minHeight: 44)
                    }
                    .disabled(opening)
                    refusal
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .refreshable { await client.refreshNow() }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
    }

    /// A chip: Stop is the Escape key, sent as a keystroke with no bubble;
    /// every other chip is Send with the chip's question as the line.
    private func press(_ question: String) {
        guard CommRules.isKey(question) else { send(question, ownWords: false); return }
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

    /// One line through the text route. The words show at once as the
    /// person's bubble (`CommChat.Echo`), marked sent once the Mac took
    /// them, orange with the Mac's words if it refused; a chip is Send with
    /// the chip's question as the line.
    @discardableResult
    private func send(_ text: String, ownWords: Bool = true) -> Bool {
        // A typed line never makes him speak: it ends an armed reading and
        // any reading in progress. A spoken send arms after this, in `spoke`.
        if chief {
            if speakArm != nil {
                speakArm = nil
                ReplySpeaker.shared.noteUnspoken(.cancelled)
            }
            if speaker.speaking { ReplySpeaker.shared.stop(.stopped) }
        }
        // Line breaks survive (`message`, as the Mac sends): the daemon's
        // text route fences them as one bracketed paste for both doors.
        let line = CommRules.message(from: text)
        let sid = activeSessionId
        let photos = text == draft ? staged : []
        // Over the cap is refused in words, never clamped.
        if text == draft, overCap { say(CommRules.overCapLine(length: draftLength), for: terminalTab); return false }
        guard !line.isEmpty || !photos.isEmpty, !sid.isEmpty,
              CommRules.canAsk(status: status) else { return false }
        note = ""
        let echo = CommChat.Echo(id: UUID().uuidString,
                                 text: CommAttach.echoText(line, photos: photos.count),
                                 sentAt: Date().timeIntervalSince1970)
        // A refused bubble stays until the person has seen it: the next
        // send never wipes it (it was the second message vanishing).
        var list = echoes[sid] ?? []
        list.append(echo)
        echoes[sid] = Array(list.suffix(CommAttach.keptEchoes))
        if !photos.isEmpty {
            staged = []
            stagingId = UUID().uuidString.lowercased()
        }
        if text == draft {
            // The words scramble away and the dock plays the Enter episode.
            let stamp = CyberClock.now
            sentAt = stamp
            draft = ""
            Task { @MainActor in
                try? await Task.sleep(for: .seconds(CyberField.enterTime + 0.1))
                if sentAt == stamp { sentAt = nil }
            }
        }
        Haptics.light()
        var fields = ["session_id": sid, "text": line]
        if !photos.isEmpty { fields["attachments"] = photos.joined(separator: "\n") }
        let previous = sendChain
        // His open single pick-one question: the line answers it in the
        // person's own words instead of being typed (the Mac refuses a typed
        // line while a question is open). Photos keep the typed route, and so
        // does a pressed line ("/clear", a chip), which is no answer.
        let own = ownWords && photos.isEmpty ? ownWordsQuestion : nil
        sendChain = Task { @MainActor in
            // In order, one at a time: wait for the line before this one.
            await previous?.value
            if let own {
                let refusal = await AnswerBox.answerInOwnWords(
                    text: CommRules.line(from: line), question: own,
                    session: sid, client: client)
                guard var held = echoes[sid],
                      let at = held.firstIndex(where: { $0.id == echo.id }) else { return }
                if refusal.isEmpty { held[at].taken = true } else { held[at].refusal = refusal }
                echoes[sid] = held
                return
            }
            // No state re-read after the write: the bubble is already on
            // screen and the conversation follow says when it landed. The
            // re-read is what held the send lock for a minute from away.
            var result = await client.post(
                action: PhoneActions.terminalInput,
                fields: fields, refreshAfter: false)
            // Another writer on this session (a chip, a permission answer)
            // still holds the lock: wait it out briefly instead of refusing.
            var tries = 0
            while !result.ok, result.detail == PhoneClient.stillSendingRefusal,
                  tries < CommAttach.lockRetries {
                tries += 1
                try? await Task.sleep(for: .milliseconds(500))
                result = await client.post(
                    action: PhoneActions.terminalInput,
                    fields: fields, refreshAfter: false)
            }
            guard var held = echoes[sid],
                  let at = held.firstIndex(where: { $0.id == echo.id }) else { return }
            if result.ok { held[at].taken = true } else { held[at].refusal = result.detail }
            echoes[sid] = held
        }
        return true
    }

    /// A hold's release was decided, so the engine stopping under it is not
    /// also counted as a tap.
    @State private var holdEnded = false

    /// A talk link (`bobphone://chief?talk=1`) brought the Chief Agent's chat
    /// forward: start the microphone once, only when his chat is showing and
    /// he is running. The microphone never starts behind the face check:
    /// this view exists only once the app is unlocked.
    private func armTalkIfAsked() {
        guard chief, selected, !chiefTabId.isEmpty, !opening else { return }
        guard router.takeTalk() else { return }
        chiefPane = .chat           // the only stop button is on his chat
        guard ChiefTalkRules.armsOnArrival(talk: true, listening: voice.isListening("comm.ask")) else { return }
        talkEntry = router.talkEntry
        Task { @MainActor in
            await DictationEngine.shared.start(field: "comm.ask", text: $draft)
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
        // The journal's next turn, as the Mac takes it: never behind the
        // turns held, never behind the cursor.
        let heldBaseline = max(client.conversationCache.nextSeq(activeSessionId),
                               (client.conversationCache.turns(activeSessionId).map(\.seq).max() ?? -1) + 1)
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
            if send(draft) {
                armReading(baseline: heldBaseline, picked: false, answered: "")
            }
        case .other:
            // Answers his open question in the person's own words: `send`
            // routes the line to the own-words write while it is open. His
            // next reply is read like a pick's, past the question it answered.
            word = "other"
            if send(draft), let asked = single {
                armReading(baseline: heldBaseline, picked: true, answered: asked.id)
            }
        case .pick(let index):
            word = "picked"
            // Only what the hold added goes; what was typed before stays.
            draft = preHold
            guard let asked = single, !activeSessionId.isEmpty else { break }
            armReading(baseline: heldBaseline, picked: true, answered: asked.id)
            let sid = activeSessionId
            Task { @MainActor in
                let refusal = await AnswerBox.pickByVoice(index: index, question: asked,
                                                          session: sid, client: client)
                if !refusal.isEmpty { say(refusal, for: terminalTab) }
            }
        }
        PhoneAnalytics.shared.chiefTalked(entry: entry, mode: mode, outcome: word)
    }

    /// Arm one reading of his next reply, for a spoken send or pick, when the
    /// switch is on.
    private func armReading(baseline: Int, picked: Bool, answered: String) {
        guard chief, speakReplies else { return }
        // A second spoken line replaces the first arm, recorded as cancelled.
        if speakArm != nil { ReplySpeaker.shared.noteUnspoken(.cancelled) }
        speakArm = CommChat.SpeakArm(baseline: baseline,
                                     armedAt: Date().timeIntervalSince1970,
                                     picked: picked, answeredQuestion: answered)
    }

    /// Wait for his reply to the armed line, then read it once.
    private func speakLoop() async {
        while !Task.isCancelled, speakStep() {
            try? await Task.sleep(for: .seconds(CommChat.speakPoll))
        }
    }

    /// One look at the armed line; true while it still waits. Kept out of the
    /// async loop: Swift 6.4.2's optimiser crashes on the arm held in there.
    private func speakStep() -> Bool {
        guard let arm = speakArm else { return false }
        // The switch went off while armed: nothing is said.
        guard speakReplies else {
            speakArm = nil
            ReplySpeaker.shared.noteUnspoken(.cancelled)
            return false
        }
        let turns = client.conversationCache.turns(activeSessionId).map {
            CommChat.Turn(seq: $0.seq, kind: $0.kind, ts: $0.ts, text: $0.text)
        }
        let open = row?.0.questionList.first.map {
            CommChat.SpeakQuestion(id: $0.id, text: $0.text, options: $0.options)
        }
        switch CommChat.speakDue(arm: arm, turns: turns, working: status == "thinking",
                                 question: open, now: Date().timeIntervalSince1970,
                                 micOpen: DictationEngine.shared.activeField != nil) {
        case .speak(let script):
            speakArm = nil
            ReplySpeaker.shared.speak(script)
            return false
        case .expire:
            speakArm = nil
            ReplySpeaker.shared.noteUnspoken(.expired)
            return false
        case .wait:
            return true
        }
    }

    /// Leaving the tab or the app: drop an armed reading and quiet the voice.
    private func stopReading(_ why: SpokenEnd) {
        guard chief else { return }
        if speakArm != nil {
            speakArm = nil
            ReplySpeaker.shared.noteUnspoken(why)
        }
        ReplySpeaker.shared.stop(why)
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
                            .onAppear { if item.id == shown.last?.id { atBottom = true } }
                            .onDisappear { if item.id == shown.last?.id { atBottom = false } }
                    }
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 8)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .onAppear {
                if let last = rows.last?.id { proxy.scrollTo(last, anchor: .bottom) }
            }
            .onChange(of: turns.count) { _, _ in
                guard atBottom, let last = rows.last?.id else { return }
                proxy.scrollTo(last, anchor: .bottom)
            }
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
                onImage: { path in picture = PicturePick(sessionId: session, path: path) },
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
