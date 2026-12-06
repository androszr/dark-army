import SwiftUI

/// The Comm tab on the Mac: talk to Mission Control, Dark Army's one
/// standing chief-of-staff session, which answers and acts, with the board beside it.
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
/// Which Mission Control terminal Comm is showing — `""` the main one, else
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
                Text("# darkarmy · mission control")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                Text("Mission Control · \(opening ? "starting" : status)")
                    .font(Theme.mono(12, weight: .medium))
                    .foregroundStyle(Theme.phosphorBright)
                    .accessibilityLabel("Mission Control status: \(opening ? "starting" : status)")
                if !mission.available {
                    Text("This Mac's Dark Army is too old for Mission Control.")
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    chips
                    composer
                    controls
                }
                if !note.isEmpty {
                    Text(note)
                        .font(Theme.mono(11))
                        .foregroundStyle(.orange)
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
                        .overlay(Rectangle().stroke(Theme.hair, lineWidth: 1))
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
                .accessibilityLabel("Question for Mission Control")
        }
    }

    private var controls: some View {
        HStack(spacing: 8) {
            Button("Send") { send(draft) }
                .disabled(CommRules.line(from: draft).isEmpty
                          || !CommRules.canAsk(status: status) || working)
                .accessibilityLabel("Send the question to Mission Control")
            if CommRules.showsOpen(status: status) {
                Button("Open Mission Control") { open() }
                    .disabled(working)
            }
            Spacer(minLength: 0)
            if CommRules.showsEnd(status: status) {
                Button(endArmed ? "Really end?" : "End") { end() }
                    .tint(endArmed ? Color.red : nil)
                    .disabled(working)
                    .accessibilityLabel(endArmed ? "Confirm end Mission Control"
                                        : "End Mission Control")
            }
        }
        .controlSize(.small)
        .buttonStyle(.bordered)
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

    /// Armed then confirmed — `RowActions`' idiom for a destructive verb.
    private func end() {
        guard !working else { return }
        if !endArmed {
            endArmed = true
            return
        }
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

/// The wide pane's trailing column on the Comm tab: Mission Control's live
/// terminal beside the board, or the status sentence and an Open button.
struct MissionTerminalColumn: View {
    @ObservedObject var client: DaemonClient
    var onInputFocus: (Bool) -> Void = { _ in }
    var onTerminalFocus: (Bool) -> Void = { _ in }
    /// The answer bars for a session (permission, questions, reply), built
    /// by the panel that owns `RowActions`; nil draws the chat's own card.
    var answers: (String) -> AnyView? = { _ in nil }

    /// Open is the column's only verb, so in flight it *is* opening and
    /// the header may say "starting".
    @State private var opening = false
    @State private var note = ""
    @State private var adding = false
    /// The extra tab being closed, until the snapshot drops it.
    @State private var closing: String?
    @State private var closeArmed = false
    @ObservedObject private var tabChoice = MissionTabChoice.shared
    /// The tab being renamed (`""` is main), nil when none.
    @State private var renaming: String?
    @State private var renameDraft = ""
    @FocusState private var renameFocused: Bool
    /// A name just sent, drawn until the snapshot carries it (tab id → name).
    @State private var pendingNames: [String: String] = [:]

    private var mission: MissionSection { client.snapshot.mission }

    private func tabLabel(_ id: String) -> String {
        if let pending = pendingNames[id] {
            return pending.isEmpty ? MissionTabRules.defaultLabel(id, tabs: mission.tabs) : pending
        }
        return MissionTabRules.label(id, tabs: mission.tabs, mainName: mission.mainName)
    }

    private func startRename(_ id: String) {
        renameDraft = tabLabel(id)
        renaming = id
        closeArmed = false
        // The key monitor stands aside while the field holds the caret, or
        // every letter typed is a triage verb.
        onInputFocus(true)
        DispatchQueue.main.async { renameFocused = true }
    }

    private func commitRename() {
        guard let id = renaming else { return }
        let name = MissionTabNames.toSend(renameDraft, id: id, tabs: mission.tabs)
        endRename()
        sendName(name, for: id)
    }

    private func endRename() {
        renaming = nil
        renameFocused = false
        onInputFocus(false)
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
    private var showsChat: Bool {
        CommChat.showsChat(preference: client.context.settings.commChat, phone: false,
                           flipped: tabChoice.flipped)
    }

    /// The one-press flip beside +: the other view, for this window's life.
    private var viewFlip: some View {
        Button(showsChat ? "terminal" : "chat") { tabChoice.flipped.toggle() }
            .buttonStyle(AlarmOutline(color: Theme.phosphor, size: 10))
            .clickable()
            .accessibilityLabel(showsChat ? "Show Mission Control's raw terminal"
                                          : "Show Mission Control as a chat")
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

    /// Main, each extra tab, then +; the close verb (armed, then confirmed)
    /// on an extra tab. Absent until Mission Control is up.
    private var tabStrip: some View {
        HStack(spacing: 4) {
            ForEach([""] + mission.tabs.map(\.id), id: \.self) { id in
                let on = id == MissionTabRules.selection(tabChoice.selected, tabs: mission.tabs)
                if renaming == id {
                    TextField("", text: $renameDraft)
                        .textFieldStyle(.plain)
                        .font(Theme.mono(10, weight: .semibold))
                        .foregroundStyle(Theme.phosphorBright)
                        .focused($renameFocused)
                        .frame(width: 110)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 3)
                        .background(RoundedRectangle(cornerRadius: 4)
                            .stroke(Theme.phosphor, lineWidth: 1))
                        .onSubmit { commitRename() }
                        .onExitCommand { endRename() }
                        .onChange(of: renameFocused) { focused in
                            // Clicking away keeps what was typed, Finder's way.
                            if !focused, renaming == id { commitRename() }
                        }
                        .onChange(of: renameDraft) { typed in
                            if typed.count > MissionTabNames.maxLength {
                                renameDraft = String(typed.prefix(MissionTabNames.maxLength))
                            }
                        }
                        .accessibilityLabel("New name for this Mission Control terminal")
                } else {
                    Button {
                        tabChoice.selected = id
                        closeArmed = false
                    } label: {
                        // The agents' terminal tab, drawn the same way
                        // (`TerminalsPane.sessionTab`): a state mark, the
                        // name, the state word, an outlined card.
                        let state = tabState(id)
                        HStack(spacing: 6) {
                            Text(state.glyph)
                                .font(Theme.mono(11, weight: .bold))
                                .foregroundStyle(TerminalsPane<EmptyView, EmptyView>.colour(state))
                                .frame(width: 10)
                                .accessibilityHidden(true)
                            VStack(alignment: .leading, spacing: 1) {
                                Text(tabLabel(id))
                                    .font(Theme.mono(11, weight: on ? .semibold : .regular))
                                    .foregroundStyle(on ? Theme.phosphorBright : Theme.phosphor)
                                    .lineLimit(1)
                                    .truncationMode(.tail)
                                Text(tabWord(id))
                                    .font(Theme.mono(9))
                                    .foregroundStyle(TerminalsPane<EmptyView, EmptyView>.colour(state))
                                    .lineLimit(1)
                            }
                            .frame(maxWidth: 220, alignment: .leading)
                        }
                        .padding(.horizontal, 9)
                        .padding(.vertical, 4)
                        .background(
                            RoundedRectangle(cornerRadius: 6, style: .continuous)
                                .fill(on ? Color.primary.opacity(0.10) : .clear))
                        .overlay(
                            RoundedRectangle(cornerRadius: 6, style: .continuous)
                                .strokeBorder(on ? TerminalsPane<EmptyView, EmptyView>.colour(state).opacity(0.6)
                                                 : Theme.hair, lineWidth: 1))
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .contextMenu {
                        Button(MissionTabNames.renameVerb) { startRename(id) }
                        if MissionTabNames.isNamed(id, mission: mission) {
                            Button(MissionTabNames.resetVerb) { sendName("", for: id) }
                        }
                    }
                    .accessibilityLabel("Mission Control terminal \(tabLabel(id))")
                    .accessibilityAction(named: MissionTabNames.renameVerb) { startRename(id) }
                }
            }
            Spacer(minLength: 4)
            viewFlip
            // + sits on the right beside close, in close's outline; both stay
            // dimmed while either verb is in flight, until the snapshot shows
            // the tab arrived (or left).
            Button(adding ? "…" : MissionTabRules.addLabel) { addTab() }
                .buttonStyle(AlarmOutline(color: Theme.phosphor, size: 10))
                .disabled(busy)
                .opacity(busy ? 0.45 : 1)
                .clickable(!busy)
                .accessibilityLabel("Open another Mission Control terminal")
            if extra != nil || closing != nil {
                Button(closing != nil ? "closing…" : closeArmed ? "close? yes" : "close") { closeTab() }
                    .buttonStyle(AlarmOutline(color: closeArmed ? .orange : Theme.dim, size: 10))
                    .disabled(busy)
                    .opacity(busy ? 0.45 : 1)
                    .clickable(!busy)
                    .accessibilityLabel(closeArmed
                        ? MissionTabRules.closeQuestion + " Press again to close."
                        : MissionTabRules.closeVerb)
            }
        }
        .padding(.horizontal, 12)
        .frame(height: 40)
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

    /// The tab's second line: the state word once its row is on the
    /// snapshot, Mission Control's own status word before that.
    private func tabWord(_ id: String) -> String {
        if client.snapshot.agents.row(session: tabSession(id)) != nil {
            return tabState(id).word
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

    private func addTab() {
        guard !busy else { return }
        adding = true
        closeArmed = false
        note = ""
        Task { @MainActor in
            let result = await client.missionTabOpen()
            if result.ok {
                let id = result.detail
                await settle { mission.tabs.contains { $0.id == id } }
                tabChoice.selected = id
            } else {
                note = result.detail
            }
            adding = false
        }
    }

    /// Armed, then confirmed: the first press asks, the second closes.
    private func closeTab() {
        guard !busy, let extra else { return }
        guard closeArmed else { closeArmed = true; return }
        closeArmed = false
        closing = extra.id
        note = ""
        Task { @MainActor in
            let result = await client.missionTabClose(extra.id)
            if result.ok {
                tabChoice.selected = ""
                await settle { !mission.tabs.contains { $0.id == extra.id } }
            } else {
                note = result.detail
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
                    if extra != nil, !note.isEmpty {
                        Text(note)
                            .font(Theme.mono(11))
                            .foregroundStyle(.orange)
                            .padding(.horizontal, 12)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                if activeAlive, !activeSession.isEmpty {
                    if showsChat {
                        MissionChatPane(session: activeSession, client: client,
                                        status: status,
                                        onInputFocus: onInputFocus,
                                        onShowTerminal: { tabChoice.flipped.toggle() },
                                        answers: answers(activeSession))
                            .id(activeSession)
                            .frame(maxWidth: .infinity, maxHeight: .infinity)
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
                             ? "Mission Control is \(opening ? "starting" : status). Open it to ask what the agents are doing."
                             : "This Mac's Dark Army is too old for Mission Control.")
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                        if mission.available, CommRules.showsOpen(status: status) || mission.sessionId.isEmpty {
                            Button("Open Mission Control") { open() }
                                .controlSize(.small)
                                .buttonStyle(.bordered)
                                .disabled(opening || mission.alive)
                        }
                        if !note.isEmpty {
                            Text(note)
                                .font(Theme.mono(11))
                                .foregroundStyle(.orange)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .padding(12)
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                }
            }
        }
        .background(Theme.bg)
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
