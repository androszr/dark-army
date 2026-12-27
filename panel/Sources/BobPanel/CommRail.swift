import SwiftUI

/// The Comm tab on the Mac: talk to Lead Agents, Dark Army's one
/// standing lead session, which answers and acts, with the board beside it.
///
/// Two views. `CommRail` is the rail's content while `PanelView.Tab.comm`
/// is up — the status line, the four quick-question chips, a composer with
/// the card composer's dictation gate, Send, Open and an armed-then-confirmed
/// End. `MissionTerminalColumn` is the wide pane's trailing column: the same
/// session's live `TerminalPane`, drawn **only** on this tab so at most one
/// pane ever states `panel_terminal` for it and the pty's width keeps one
/// owner. The reply prose is not drawn here: the transcript is on screen.
///
/// Source of truth for what is drawn: `snapshot.mission` (which session,
/// alive) and `snapshot.agents.row(session:)` (the row's bucket). Nothing is
/// re-derived; the words are `CommRules`', byte-pinned to the phone.
/// Which Lead Agents terminal Comm is showing — `""` the main one, else
/// an extra tab's id — shared by the column (which draws it) and the rail
/// (whose Send types into it). One per process, `GraceCover.shared`'s shape.
@MainActor
final class MissionTabChoice: ObservableObject {
    static let shared = MissionTabChoice()
    @Published var selected = ""
    /// The person flipped Comm to the other view than the setting's
    /// (`CommChat.showsChat`), for this window's life; never written.
    @Published var flipped = false

    /// The session the tab showing runs, the main one's when none.
    func session(in mission: MissionSection) -> String {
        let tab = MissionTabRules.selection(selected, tabs: mission.tabs)
        if tab.isEmpty { return mission.sessionId }
        return mission.tabs.first { $0.id == tab }?.sessionId ?? mission.sessionId
    }

    func extra(in mission: MissionSection) -> MissionTab? {
        let tab = MissionTabRules.selection(selected, tabs: mission.tabs)
        return tab.isEmpty ? nil : mission.tabs.first { $0.id == tab }
    }
}

struct CommRail: View {
    @ObservedObject var client: DaemonClient
    /// `PanelView.setStripEditing`: the key monitor stands aside while the
    /// composer holds the caret, or every letter typed is a triage verb.
    var onEditing: (Bool) -> Void = { _ in }

    @State private var draft = ""
    @State private var note = ""
    /// A verb is in flight — Send, Open or End — and the buttons wait.
    @State private var working = false
    /// Open alone is in flight: the only verb that rewrites the status
    /// word to "starting" (the phone's `opening` rule). Send and End keep
    /// the snapshot's word.
    @State private var opening = false
    @State private var endArmed = false
    @FocusState private var composerFocused: Bool
    @ObservedObject private var tabChoice = MissionTabChoice.shared

    private var mission: MissionSection { client.snapshot.mission }

    private var status: String {
        CommRules.status(
            available: mission.available, alive: mission.alive,
            exited: mission.exited, sessionId: mission.sessionId,
            rowState: client.snapshot.agents.row(session: mission.sessionId)?.1 ?? "")
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) {
                Text("# darkarmy · lead agents")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                Text("Lead Agents · \(opening ? "starting" : status)")
                    .font(Theme.mono(12, weight: .medium))
                    .foregroundStyle(Theme.phosphorBright)
                    .accessibilityLabel("Lead Agents status: \(opening ? "starting" : status)")
                if !mission.available {
                    Text("This Mac's Dark Army is too old for Lead Agents.")
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    chips
                    composer
                    controls
                    if endArmed, CommRules.showsEnd(status: status) {
                        endConfirm
                    }
                }
                if !note.isEmpty {
                    Text(note)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.attention)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityLabel("Dark Army says: \(note)")
                }
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .onChange(of: composerFocused) { _, focused in onEditing(focused) }
        .onDisappear {
            endArmed = false
            onEditing(false)
        }
    }

    private var chips: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(Array(CommRules.chips.enumerated()), id: \.offset) { _, chip in
                Button { press(chip.question) } label: {
                    Text(chip.label.uppercased())
                        .font(Theme.mono(10, weight: .semibold))
                        .tracking(0.8)
                        .foregroundStyle(Theme.phosphor)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .overlay(Rectangle().stroke(Theme.control, lineWidth: 1))
                }
                .buttonStyle(.plain)
                .disabled(!CommRules.canAsk(status: status)
                          || (working && !CommRules.isKey(chip.question)))
                .accessibilityLabel(CommRules.isKey(chip.question) ? chip.label : chip.question)
                .clickable()
            }
        }
    }

    private var composer: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Text("Ask")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                Spacer(minLength: 0)
                if DictateButton.available(client.context.settings) {
                    DictateButton(focus: { composerFocused = true })
                }
            }
            TextEditor(text: $draft)
                .font(.system(size: 12))
                .frame(minHeight: 60)
                .focused($composerFocused)
                .accessibilityLabel("Question for Lead Agents")
        }
    }

    private var controls: some View {
        HStack(spacing: 8) {
            Button("Send") { send(draft) }
                .clickable()
                .disabled(CommRules.line(from: draft).isEmpty
                          || !CommRules.canAsk(status: status) || working)
                .accessibilityLabel("Send the question to Lead Agents")
            if CommRules.showsOpen(status: status) {
                Button("Open Lead Agents") { open() }
                    .disabled(working)
                    .clickable()
            }
            Spacer(minLength: 0)
            if CommRules.showsEnd(status: status) {
                // End arms only; the confirm is `endConfirm`'s pair on its
                // own line below (UI audit B2). Armed, this button rests
                // inert, so a double click lands on nothing.
                Button(CommRules.endVerb) { endArmed = true }
                    .disabled(working || endArmed)
                    .accessibilityLabel("End Lead Agents")
            }
        }
        .controlSize(.small)
        .buttonStyle(.bordered)
    }

    /// End's inline confirmation (UI audit B2): the question, then
    /// `[Cancel] [End]` at the leading edge on its own line, away from the
    /// trailing spot that armed it — `StopBar`'s `ArmedVerbStrip`.
    private var endConfirm: some View {
        ArmedVerbStrip(prompt: CommRules.endQuestion, armed: true, inset: 0,
                       cancel: { endArmed = false }) {
            Button(CommRules.endVerb) { end() }
                .buttonStyle(AlarmOutline(variant: .danger, size: 10))
                .disabled(working)
                .clickable(!working)
                .accessibilityLabel("Confirm end Lead Agents")
        }
    }

    /// Type one line into the mission session; the daemon's refusal is
    /// drawn verbatim under the composer.
    /// A chip: Stop is the Escape key, every other chip a line.
    private func press(_ question: String) {
        guard CommRules.isKey(question) else { send(question); return }
        let sid = tabChoice.session(in: mission)
        guard !sid.isEmpty else { return }
        Task { @MainActor in
            let result = await client.terminalBytes(session: sid, data: Data(question.utf8))
            if !result.ok { note = result.detail }
        }
    }

    private func send(_ text: String) {
        let line = CommRules.line(from: text)
        // The tab Comm's column is showing: main, or an extra terminal.
        let sid = tabChoice.session(in: mission)
        guard !line.isEmpty, !sid.isEmpty, !working else { return }
        working = true
        note = ""
        Task { @MainActor in
            let result = await client.terminalInput(session: sid, text: line)
            working = false
            if result.ok {
                if text == draft { draft = "" }
            } else {
                note = result.detail
            }
        }
    }

    private func open() {
        guard !working else { return }
        working = true
        opening = true
        note = ""
        Task { @MainActor in
            let result = await client.missionOpen()
            working = false
            opening = false
            if !result.ok { note = result.detail }
            await client.refresh()
        }
    }

    /// The pair's End: the one press that ends Lead Agents.
    private func end() {
        guard !working, endArmed else { return }
        endArmed = false
        working = true
        note = ""
        Task { @MainActor in
            let result = await client.missionEnd()
            working = false
            if !result.ok { note = result.detail }
            await client.refresh()
        }
    }
}

/// The wide pane's trailing column on the Comm tab: Lead Agents' live
/// terminal beside the board, or the status sentence and an Open button.
struct MissionTerminalColumn: View {
    @ObservedObject var client: DaemonClient
    var onInputFocus: (Bool) -> Void = { _ in }
    var onTerminalFocus: (Bool) -> Void = { _ in }
    /// What a session's answer bars (permission, questions, reply) are built
    /// from, handed in by the panel that owns `RowActions`; nil draws the
    /// chat's own card.
    var answers: (String) -> CommAnswers? = { _ in nil }
    /// The dashboard is drawn over this column. His chat is then the right
    /// column's (`ChiefPlacement.missionOnScreen`), so it is not mounted here
    /// too: two panes would hold two drafts and two heartbeats. Leads' chats
    /// and every terminal stay mounted.
    var covered = false
    /// The Delivery Agent's page sends the person to the Chief Agent.
    var onChief: () -> Void = {}
    var onRenaming: (Bool) -> Void = { _ in }
    var onKeyboard: (Bool) -> Void = { _ in }

    /// Open is the column's only verb, so in flight it *is* opening and
    /// the header may say "starting".
    @State private var opening = false
    @State private var note = ""
    @State private var adding = false
    /// The extra tab being closed, until the snapshot drops it.
    @State private var closing: String?
    @ObservedObject private var tabChoice = MissionTabChoice.shared
    /// The open question, the rename field and the close's refusal.
    @ObservedObject var desk = TerminalTabDesk()
    /// A name just sent, drawn until the snapshot carries it (tab id → name).
    @State private var pendingNames: [String: String] = [:]

    private var mission: MissionSection { client.snapshot.mission }

    private func tabLabel(_ id: String) -> String {
        if let pending = pendingNames[id] {
            return pending.isEmpty ? MissionTabRules.defaultLabel(id, tabs: mission.tabs) : pending
        }
        return MissionTabRules.label(id, tabs: mission.tabs, mainName: mission.mainName,
                                     titles: sessionTitles)
    }

    /// Each tab's session title, so an unnamed tab says what it is on.
    private var sessionTitles: [String: String] {
        let snapshot = client.snapshot
        return MissionTabRules.titles(mainSession: mission.sessionId, tabs: mission.tabs) {
            snapshot.agents.row(session: $0)?.0.name
        }
    }

    private func rename(_ id: String, to typed: String) {
        sendName(MissionTabNames.toSend(typed, id: id, tabs: mission.tabs), for: id)
    }

    private func sendName(_ name: String, for id: String) {
        pendingNames[id] = name
        note = ""
        Task { @MainActor in
            let result = await client.missionTabRename(id, name: name)
            if !result.ok { note = result.detail }
            await client.refresh()
            pendingNames.removeValue(forKey: id)
        }
    }

    /// Names given before Dark Army kept them lived in `panel-position.json`
    /// for one build: sent once, then the local key is cleared.
    private func moveLocalNames() {
        guard let local = PanelPlacement.missionTabNames(), !local.isEmpty else { return }
        PanelPlacement.saveMissionTabNames([:])
        for (key, name) in local {
            let id = key == "main" ? "" : key
            guard id.isEmpty || mission.tabs.contains(where: { $0.id == id }) else { continue }
            sendName(MissionTabNames.cleaned(name), for: id)
        }
    }

    /// The extra tab showing, nil on main.
    private var extra: MissionTab? { tabChoice.extra(in: mission) }

    /// Chat or terminal: the setting, unless flipped for this window's life.
    /// The Chief's tab too (`ChiefPlacement`): the right column steps its
    /// own copy of his chat aside while this one shows it.
    private var showsChat: Bool {
        return CommChat.showsChat(preference: client.context.settings.commChat, phone: false,
                                  flipped: tabChoice.flipped)
    }

    /// The session the column draws: main's, or the extra tab's.
    private var activeSession: String { tabChoice.session(in: mission) }

    private var activeAlive: Bool { extra?.alive ?? mission.alive }

    private var status: String {
        if let extra {
            return CommRules.status(
                available: mission.available, alive: extra.alive,
                exited: false, sessionId: extra.sessionId,
                rowState: client.snapshot.agents.row(session: extra.sessionId)?.1 ?? "")
        }
        return CommRules.status(
            available: mission.available, alive: mission.alive,
            exited: mission.exited, sessionId: mission.sessionId,
            rowState: client.snapshot.agents.row(session: mission.sessionId)?.1 ?? "")
    }

    /// The snapshot's row, or a stub carrying only the id — the pane is
    /// drawn before the row's first hook lands.
    private var missionAgent: Agent {
        client.snapshot.agents.row(session: activeSession)?.0
            ?? Agent.stub(sessionId: activeSession)
    }

    /// Main, each extra tab, then +, in the agents' tab (`TerminalTabRow`).
    /// The order is fixed: main, then as opened. Only an extra tab has a ×,
    /// and it asks the one question before `closeTab`. Absent until Lead
    /// Agents is up.
    private var tabStrip: some View {
        TerminalTabRow(
            items: ProjectRailRules.stripIds(selected: tabChoice.selected, mission: mission)
                .map(tabItem),
            selected: MissionTabRules.selection(tabChoice.selected, tabs: mission.tabs),
            desk: desk,
            holds: false,
            newTab: newTab,
            renameLimit: MissionTabNames.maxLength,
            renameLabel: "New name for this Lead Agents terminal",
            onSelect: { id in
                CommFocusGesture.arm()
                tabChoice.selected = id
            },
            onAction: { id, action in
                switch action {
                case .close: armClose(id, byKey: false)
                case .chat: show(chat: true)
                case .terminal: show(chat: false)
                default:
                    CommFocusGesture.arm()
                    tabChoice.selected = id
                }
            },
            onRename: { id, typed in rename(id, to: typed) },
            onConfirm: { closeTab($0) },
            onRenaming: { on in
                // The key monitor stands aside while the field holds the
                // caret, or every letter typed is a triage verb.
                onInputFocus(on)
                onRenaming(on)
            },
            onKeyboard: onKeyboard)
    }

    private func show(chat: Bool) {
        guard chat != showsChat else { return }
        CommFocusGesture.arm()
        tabChoice.flipped.toggle()
    }

    private func tabItem(_ id: String) -> TerminalTabItem {
        let row = client.snapshot.agents.row(session: tabSession(id))
        let chief = mission.tabs.first { $0.id == id }?.chief == true
        let delivery = mission.tabs.first { $0.id == id }?.delivery == true
        let label = delivery ? DeliveryLead.title : tabLabel(id)
        let state = tabState(id)
        let said = delivery ? "\(label), \(tabWord(id))"
            : "Lead Agents terminal \(label), \(tabWord(id))"
        return TerminalTabItem(
            id: id,
            slug: row.map { Cast.character(for: $0.0) }
                ?? (chief ? "chief" : Cast.character(for: Agent.stub(sessionId: tabSession(id)))),
            face: state == .waiting ? .needsYou : state == .working ? .working : .quiet,
            mark: tabMark(id),
            label: label,
            who: label,
            spoken: said,
            closable: !id.isEmpty && !chief && !delivery,
            busy: closing == id && !id.isEmpty,
            local: MissionLocalChoice.isLocal(id, mission: mission),
            localSpoken: localTabLabel(id),
            menu: TerminalTabMenu.leadItems(
                renamed: MissionTabNames.isNamed(id, mission: mission),
                closable: !id.isEmpty && !chief && !delivery))
    }

    /// The + at the end of the strip. It is gone for the Chief Agent's one
    /// conversation, the Scout Agent's and once Support Agents has both of its tabs.
    private var newTab: TerminalTabNewTab? {
        guard !chiefShowing, !deliveryShowing, !scoutShowing,
              !supportShowing || supportCount < ProjectRailRules.maxSupportTabs else { return nil }
        let label = supportShowing ? "Open another Support Agents terminal"
                                   : "Open another Lead Agents terminal"
        guard !supportShowing, MissionLocalChoice.asks(mission.localOffer) else {
            return .button(label: label, busy: busy, press: { addTab() })
        }
        let offer = mission.localOffer
        return .menu(label: label, title: "New conversation on", busy: busy, choices: [
            (MissionLocalChoice.claudeLabel, { openTab(model: "") }),
            (offer.label, {
                PanelAnalytics.track("local_model_chosen", ["surface": "mission", "backend": "ollama"])
                openTab(model: MissionLocalChoice.fields(local: true, offer: offer)["model"] ?? "")
            }),
        ], caveat: offer.caveat)
    }

    /// One tab's session: main's, or that extra tab's.
    private func tabSession(_ id: String) -> String {
        id.isEmpty ? mission.sessionId
            : (mission.tabs.first { $0.id == id }?.sessionId ?? "")
    }

    /// The bucket the snapshot files the tab's row under, as the agents'
    /// tabs read it.
    private func tabState(_ id: String) -> TerminalTabs.State {
        TerminalTabs.State(bucket: client.snapshot.agents.row(session: tabSession(id))?.1 ?? "")
    }

    /// What the tab draws and says: the row's bucket and the daemon's reason.
    private func tabMark(_ id: String) -> AgentStateMark {
        let row = client.snapshot.agents.row(session: tabSession(id))
        return TerminalTabs.mark(bucket: row?.1 ?? "",
                                 waitingReason: row?.0.waitingReason ?? "")
    }

    /// The tab's second line: the state word once its row is on the
    /// snapshot, Lead Agents' own status word before that.
    private func tabWord(_ id: String) -> String {
        if !id.isEmpty, closing == id { return "closing…" }
        if client.snapshot.agents.row(session: tabSession(id)) != nil {
            return tabMark(id).word
        }
        if id.isEmpty { return opening ? "starting" : status }
        return CommRules.status(available: mission.available,
                                alive: mission.tabs.first { $0.id == id }?.alive ?? false,
                                exited: false, sessionId: tabSession(id), rowState: "")
    }

    /// Either tab verb in flight: + and close both wait for it.
    private var busy: Bool { adding || closing != nil }

    /// Refreshes until the snapshot agrees the verb landed, about four
    /// seconds at most — the daemon's reply comes before its next push.
    private func settle(until landed: @escaping () -> Bool) async {
        for _ in 0..<16 {
            await client.refresh()
            if landed() { return }
            try? await Task.sleep(nanoseconds: 250_000_000)
        }
    }

    /// A Support Agents tab is the one showing.
    private var supportShowing: Bool {
        ProjectRailRules.isSupport(tabChoice.selected, mission: mission)
    }

    /// The Delivery Agent's tab is the one showing.
    private var deliveryShowing: Bool {
        ProjectRailRules.isDelivery(tabChoice.selected, mission: mission)
    }

    /// The Chief Agent's tab is the one showing.
    private var chiefShowing: Bool {
        ProjectRailRules.isChief(tabChoice.selected, mission: mission)
    }

    /// The Scout Agent's tab is the one showing.
    private var scoutShowing: Bool {
        ProjectRailRules.isScout(tabChoice.selected, mission: mission)
    }

    /// Support Agents' live tabs.
    private var supportCount: Int {
        mission.tabs.filter { $0.support && $0.alive }.count
    }

    private func addTab() {
        guard !busy else { return }
        if supportShowing {
            openSupportTab()
            return
        }
        openTab(model: "")
    }

    /// The LOCAL mark's spoken label, with the tab's recorded model.
    private func localTabLabel(_ id: String) -> String {
        let model: String = mission.tabs.first(where: { $0.id == id })?.localModel ?? ""
        return "running on the local model, " + model
    }

    private func openTab(model: String) {
        guard !busy else { return }
        adding = true
        note = ""
        Task { @MainActor in
            let result = await client.missionTabOpen(model: model)
            if result.ok {
                let id = result.detail
                await settle { mission.tabs.contains { $0.id == id } }
                CommFocusGesture.arm()
                tabChoice.selected = id
            } else {
                note = result.detail
            }
            adding = false
        }
    }

    /// The + on Support Agents' strip: its second tab, on the model the
    /// daemon picks — no Claude-or-Local question, it is always local.
    private func openSupportTab() {
        guard !busy else { return }
        adding = true
        note = ""
        Task { @MainActor in
            let result = await client.supportOpen(another: true)
            if result.ok {
                let id = result.detail
                await settle { mission.tabs.contains { $0.id == id } }
                CommFocusGesture.arm()
                tabChoice.selected = id
            } else {
                note = result.detail
            }
            adding = false
        }
    }

    /// A tab's × (its menu's Close terminal, ⇧⌘W or ⌘W): shows that tab and
    /// puts the question at it.
    private func armClose(_ id: String, byKey: Bool) {
        guard !busy, !id.isEmpty,
              mission.tabs.contains(where: { $0.id == id && !$0.chief && !$0.delivery }) else { return }
        tabChoice.selected = id
        note = ""
        desk.forgetRefusal(id)
        desk.put(id, ask: .close(TerminalCloseRule.Words(
            title: MissionTabRules.closeQuestion,
            detail: "Its conversation ends. This cannot be undone.",
            verb: MissionTabRules.closeVerb)), byKey: byKey, name: tabLabel(id))
    }

    /// The question's answer: the one press that closes the extra tab, looked
    /// up again by id.
    private func closeTab(_ question: TerminalTabQuestion) {
        desk.question = nil
        guard !busy else { return }
        guard let tab = mission.tabs.first(where: { $0.id == question.tabId }) else {
            desk.drop(question)
            return
        }
        if question.byKey { PanelUsage.shared.stamp(.key) }
        closing = tab.id
        note = ""
        let label = tabLabel(tab.id)
        Task { @MainActor in
            let result = await client.missionTabClose(tab.id)
            if result.ok {
                // Closing a Support Agents tab stays on Support Agents
                // while its other tab lives; else back to main.
                tabChoice.selected = tab.support
                    ? (mission.tabs.first { $0.support && $0.alive && $0.id != tab.id }?.id ?? "")
                    : ""
                await settle { !mission.tabs.contains { $0.id == tab.id } }
            } else {
                desk.refusal = TerminalTabRefusal(id: tab.id, words: "\(label): \(result.detail)")
            }
            closing = nil
        }
    }

    var body: some View {
        // Full width in the Terminals view, laid out as an agent's terminal
        // is there: the tab strip, a hairline, then the terminal pane.
        HStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 0) {
                if mission.available, mission.alive || !mission.tabs.isEmpty {
                    tabStrip
                        .onAppear { moveLocalNames() }
                    Rectangle().fill(Theme.hair).frame(height: 1)
                    if let local = extra, !local.localModel.isEmpty,
                       !mission.localOffer.caveat.isEmpty {
                        // Once above the conversation, not per message.
                        Text(mission.localOffer.caveat)
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.dim)
                            .padding(.horizontal, 12)
                            .padding(.vertical, 4)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    // Main's too: a refused + or rename is said on every tab.
                    // With no live session the block below says it.
                    if activeAlive, !note.isEmpty {
                        Text(note)
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.attention)
                            .padding(.horizontal, 12)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                if deliveryShowing {
                    DeliveryStrip(factory: client.snapshot.factory)
                }
                if activeAlive, !activeSession.isEmpty {
                    if showsChat, covered, extra?.chief == true {
                        Color.clear
                            .frame(maxWidth: .infinity, maxHeight: .infinity)
                    } else if showsChat {
                        MissionChatPane(session: activeSession, client: client,
                                        status: status,
                                        onInputFocus: onInputFocus,
                                        onShowTerminal: { tabChoice.flipped.toggle() },
                                        // The Chief Agent's own conversation speaks as
                                        // him, never as Lead Agents.
                                        name: extra?.chief == true
                                            ? ChiefAgent.title
                                            : deliveryShowing ? DeliveryLead.title
                                            : extra?.scout == true ? "Scout Agent" : CommChat.title,
                                        chief: extra?.chief == true,
                                        onAskChief: deliveryShowing ? onChief : nil,
                                        answers: deliveryShowing ? nil : answers(activeSession))
                            .equatable()
                            .id(activeSession)
                            .frame(maxWidth: .infinity, maxHeight: .infinity)
                            .modifier(MissionFocusHeartbeat(session: activeSession,
                                                            client: client))
                    } else {
                        TerminalPane(agent: missionAgent, client: client,
                                     onInputFocus: onInputFocus,
                                     onTerminalFocus: onTerminalFocus)
                            .id(activeSession)
                            .frame(maxWidth: .infinity, maxHeight: .infinity)
                    }
                } else {
                    VStack(alignment: .leading, spacing: 10) {
                        Text(mission.available
                             ? "Lead Agents is \(opening ? "starting" : status). Open it to ask what the agents are doing."
                             : "This Mac's Dark Army is too old for Lead Agents.")
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                        if mission.available, CommRules.showsOpen(status: status) || mission.sessionId.isEmpty {
                            Button("Open Lead Agents") { open() }
                                .clickable()
                                .controlSize(.small)
                                .buttonStyle(.bordered)
                                .disabled(opening || mission.alive)
                        }
                        if !note.isEmpty {
                            Text(note)
                                .font(Theme.mono(11))
                                .foregroundStyle(Theme.attention)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .padding(12)
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                }
            }
        }
        .background(Theme.bg)
        .onChange(of: desk.keyRequest) { _, _ in
            armClose(MissionTabRules.selection(tabChoice.selected, tabs: mission.tabs),
                     byKey: true)
        }
    }

    private func open() {
        guard !opening else { return }
        opening = true
        note = ""
        Task { @MainActor in
            let result = await client.missionOpen()
            opening = false
            if !result.ok { note = result.detail }
            await client.refresh()
        }
    }
}
