import SwiftUI

/// The Comm tab: talk to Mission Control, Dark Army's one standing
/// chief-of-staff session on the Mac — it answers and, when asked, acts — in plain words.
///
/// **The terminal is the tab's main view** and takes keys itself; with the
/// keyboard up the tab goes immersive (`CommTabRules.immersive`) — the
/// identity bar, the strips and the switch step aside so the grid fills the
/// screen above the keys, and the terminal's header offers Hide keyboard. A
/// small switch above flips to the column, whose foot is the question box
/// (the mic, the text and Send): the identity line, the status word, then — when that word is off or
/// ended — Open Mission Control on its own row, the latest reply as readable
/// prose (the row's `lastSummary`, else `lastText`, drawn the way the agent
/// sheet draws a hosted session's last message — wrapping fully, never
/// clipped), the four quick-question chips and an armed-then-confirmed End.
/// `CommTabRules` (phone only, at the foot of this file) decides which view
/// shows. The Mac's one-session rule still holds: the phone asks for the
/// terminal only while this tab is in front and showing the terminal view
/// (`syncWatch`), so leaving the tab lets the Mac take the width back.
///
/// **Open-on-appear.** Mission Control is started the first time the tab comes
/// to the front and thereafter merely found alive: where the Mac says
/// `mission.available && !mission.alive`, one `mission_open` is posted per
/// appearance (`openedThisVisit`), never on a timer. A refusal is drawn in
/// the Mac's own words under Open Mission Control, which leads the column
/// when the status is off or ended. Nothing here remembers a session id —
/// the row is re-read from the snapshot by `mission.sessionId` on every
/// body pass, so a `/clear` successor follows.
///
/// **Helpers.** While Mission Control has helpers running, a tab strip sits
/// under the identity line — Mission Control, then one tab per helper
/// (`CommHelperTabs`). A helper's tab is its own conversation, read-only
/// and paged from the helper's journal (`ConversationSubject`'s
/// `<session>#<agent>` key on the one watched conversation); the chips, the
/// composer and End stay on Mission Control's tab, because a helper takes
/// no typed line. A helper that finishes while its tab is open keeps it.
///
/// Every word of state is `CommRules`' (byte-pinned to the Mac); every write
/// rides `client.post` — the receipt token, home-sealed or relay-first —
/// and `terminal_input` here is the **text** route: one line, then Enter.
struct CommView: View {
    @ObservedObject var client: PhoneClient
    /// Read for `terminalPresented`: an agent's terminal cover over this tab
    /// owns the phone's one terminal watch while it is up.
    @EnvironmentObject private var sheets: PhoneSheetRouter
    /// Whether this tab is the one showing. Open-on-appear also fires when
    /// the person switches back to it, so the check runs per visit.
    let selected: Bool
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    @State private var draft = ""
    @State private var note = ""
    @State private var opening = false
    @State private var sending = false
    @State private var openedThisVisit = false
    /// The view the person flipped to, `nil` for the rule's own choice
    /// (`CommTabRules.view`): the terminal while Mission Control can be asked.
    @State private var chosenView: CommTabRules.View?
    /// The session id this tab last took the terminal watch for, `""` for
    /// none: what it may give back.
    @State private var ownedWatch = ""
    /// The helper tab showing, by agent id; `""` is Mission Control.
    @State private var helper = ""
    /// The label the selected helper had while live, so its tab keeps a
    /// name after it finishes.
    @State private var helperLabel = ""
    /// The terminal tab showing: `""` is the main Mission Control, else an
    /// extra tab's id (`MissionTabRules`).
    @State private var terminalTab = ""
    @State private var addingTab = false
    /// Long-press Rename…: the tab being named (`""` is main) and the field.
    @State private var renaming = false
    @State private var renamingTab = ""
    @State private var renameText = ""
    @State private var confirmClose = false
    @StateObject private var arm = Arm()
    @FocusState private var composerFocused: Bool
    /// Whether the keyboard is up. On the terminal view that makes the tab
    /// **immersive**: the strips, the switch and the identity bar step
    /// aside so the grid takes the screen above the keys.
    @State private var keyboardUp = false

    private var mission: MissionSection { client.snapshot.mission }

    /// The extra tab showing, or nil on main.
    private var extraTab: MissionTab? {
        terminalTab.isEmpty ? nil : mission.tabs.first { $0.id == terminalTab }
    }

    /// The session the column talks to: the main one, or the extra tab's.
    private var activeSessionId: String {
        extraTab?.sessionId ?? mission.sessionId
    }

    private var row: (Agent, String)? {
        client.snapshot.agents.row(session: activeSessionId)
    }

    private var status: String {
        if opening { return "starting" }
        if let extra = extraTab {
            return CommRules.status(
                available: mission.available, alive: extra.alive,
                exited: false, sessionId: extra.sessionId,
                rowState: row?.1 ?? "")
        }
        return CommRules.status(
            available: mission.available, alive: mission.alive,
            exited: mission.exited, sessionId: mission.sessionId,
            rowState: row?.1 ?? "")
    }

    /// The snapshot's row, or a stub carrying only the id — the cover is
    /// drawn before the row's first hook lands.
    private var missionAgent: Agent {
        row?.0 ?? Agent.stub(sessionId: activeSessionId)
    }

    /// Which of the tab's two views shows right now.
    private var shownView: CommTabRules.View {
        CommTabRules.view(status: status, chosen: chosenView)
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

    /// The terminal showing with the keyboard up (`CommTabRules.immersive`).
    private var immersive: Bool {
        CommTabRules.immersive(view: shownView, keyboardUp: keyboardUp,
                               onHelper: !helper.isEmpty, selected: selected)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if !immersive, mission.available, mission.alive || !mission.tabs.isEmpty {
                terminalTabStrip
            }
            let tabs = helperTabs
            if !immersive, !tabs.isEmpty {
                tabStrip(tabs)
            }
            if !helper.isEmpty, tabs.contains(where: { $0.id == helper }) {
                HelperConversationPane(
                    client: client,
                    session: mission.sessionId,
                    agentId: helper,
                    label: CommHelperTabs.label(helperLabel, id: helper),
                    row: selectedHelper,
                    selected: selected)
                    .id(helper)
            } else {
                missionContent
            }
        }
        .background(Theme.bg)
        .preference(key: ImmersiveTerminalKey.self, value: immersive)
        .onReceive(NotificationCenter.default.publisher(
            for: UIResponder.keyboardWillShowNotification)) { _ in keyboardUp = true }
        .onReceive(NotificationCenter.default.publisher(
            for: UIResponder.keyboardWillHideNotification)) { _ in keyboardUp = false }
        .onAppear {
            openedThisVisit = false
            openIfNeeded(force: false)
            syncWatch()
        }
        .onChange(of: selected) { _, isSelected in
            if isSelected {
                openedThisVisit = false
                openIfNeeded(force: false)
            } else {
                arm.disarm()
            }
            syncWatch()
        }
        .onChange(of: shownView) { _, _ in syncWatch() }
        .onChange(of: activeSessionId) { _, _ in syncWatch() }
        .onChange(of: status) { _, _ in syncWatch() }
        // Another screen (an agent's terminal cover) gave the watch back
        // while this tab is in front: take it again, guarded on `selected`
        // and the terminal view inside `syncWatch`.
        .onChange(of: client.terminalWatching) { _, watching in
            guard watching == nil else { return }
            syncWatch()
        }
        .onDisappear {
            arm.disarm()
            releaseWatch()
        }
        .onChange(of: mission.tabs.map(\.id)) { _, _ in
            let next = MissionTabRules.selection(terminalTab, tabs: mission.tabs)
            if next != terminalTab { terminalTab = next }
        }
        .alert("Rename terminal", isPresented: $renaming) {
            TextField("Name", text: $renameText)
                .hidesKeyboard()
            DecryptButton("Save") { renameTab(renamingTab, to: renameText) }
            DecryptButton("Cancel", role: .cancel) {}
        } message: {
            Text("At most \(PhoneTabRename.maxChars) characters. Empty goes back to the number.")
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

    /// Mission Control, then each helper. Scrolls sideways when the names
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
                                    .font(Theme.mono(12, weight: on ? .semibold : .regular))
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
                        .accessibilityLabel(tab.id.isEmpty ? "Mission Control"
                                            : "Helper \(tab.label)\(tab.live ? "" : ", finished")")
                        .accessibilityAddTraits(on ? .isSelected : [])
                    }
                }
                .padding(.horizontal, 10)
            }
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
    }

    /// Mission Control's terminals: main, each extra tab, then +. The
    /// showing one is bright and underlined; the strip scrolls sideways.
    private var terminalTabStrip: some View {
        VStack(spacing: 0) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 4) {
                    ForEach([""] + mission.tabs.map(\.id), id: \.self) { id in
                        let on = id == terminalTab
                        DecryptButton(action: { chooseTerminal(id) }) {
                            VStack(spacing: 3) {
                                Text(MissionTabRules.label(id, tabs: mission.tabs, mainName: mission.mainName))
                                    .font(Theme.mono(12, weight: on ? .semibold : .regular))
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
                        .accessibilityLabel("Mission Control terminal \(MissionTabRules.label(id, tabs: mission.tabs, mainName: mission.mainName))")
                        .accessibilityAddTraits(on ? .isSelected : [])
                        .contextMenu {
                            if client.snapshot.board.parityVerbsWritable {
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
                        }
                    }
                    DecryptButton(action: { addTab() }) {
                        Text(addingTab ? "…" : MissionTabRules.addLabel)
                            .font(Theme.mono(14, weight: .semibold))
                            .foregroundStyle(Theme.phosphor)
                            .padding(.horizontal, 10)
                            .frame(minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .disabled(addingTab)
                    .accessibilityLabel("Open another Mission Control terminal")
                }
                .padding(.horizontal, 10)
            }
            Rectangle().fill(Theme.hair).frame(height: 1)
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
        Task { @MainActor in
            let result = await client.post(
                action: PhoneActions.missionTabRename,
                fields: PhoneTabRename.fields(tab: id, name: name))
            if !result.ok { note = result.detail }
        }
    }

    private func chooseTerminal(_ id: String) {
        terminalTab = id
        helper = ""
        helperLabel = ""
        composerFocused = false
        arm.disarm()
    }

    private func addTab() {
        guard !addingTab else { return }
        addingTab = true
        note = ""
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.missionTabOpen)
            addingTab = false
            if result.ok {
                // The new tab shows once the Mac lists it.
                terminalTab = result.detail
            } else {
                note = result.detail
            }
        }
    }

    private func closeTab() {
        let id = terminalTab
        guard !id.isEmpty else { return }
        note = ""
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.missionTabClose,
                                           fields: ["tab": id])
            if result.ok {
                terminalTab = ""
            } else {
                note = result.detail
            }
        }
    }

    private func choose(_ tab: CommHelperTabs.Tab) {
        helper = tab.id
        helperLabel = tab.id.isEmpty ? "" : tab.label
        composerFocused = false
    }

    /// The tab's body for Mission Control itself: the switch, then the
    /// showing view filling what is left. The terminal takes keys itself,
    /// so the question box is the reply view's foot only.
    private var missionContent: some View {
        VStack(alignment: .leading, spacing: 0) {
            if !immersive, mission.available, CommRules.canAsk(status: status) {
                viewSwitch
            }
            if shownView == .terminal {
                terminalPane
            } else {
                missionColumn
            }
            if mission.available {
                if shownView == .terminal {
                    refusal
                        .padding(.horizontal, 14)
                } else {
                    composer
                        .padding(.horizontal, 14)
                        .padding(.vertical, 8)
                }
            }
        }
    }

    /// The small switch above the terminal: the live screen, or the last
    /// reply with the quick questions and End.
    @ViewBuilder
    private var viewSwitch: some View {
        HStack(spacing: 8) {
            ForEach([CommTabRules.View.terminal, .column], id: \.self) { which in
                let on = shownView == which
                DecryptButton(action: {
                    chosenView = which
                    composerFocused = false
                }) {
                    Text(which == .terminal ? "terminal" : "reply")
                        .font(Theme.mono(12, weight: on ? .semibold : .regular))
                        .foregroundStyle(on ? Theme.phosphorBright : Theme.dim)
                        .padding(.horizontal, 12)
                        .frame(minHeight: 44)
                        .overlay(Rectangle().stroke(on ? Theme.phosphor : Theme.hair, lineWidth: 1)
                                    .padding(.vertical, 6))
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(which == .terminal
                                    ? "Show Mission Control's live terminal"
                                    : "Show the last reply and the quick questions")
                .accessibilityAddTraits(on ? .isSelected : [])
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 14)
        Rectangle().fill(Theme.hair).frame(height: 1)
    }

    /// Mission Control's live terminal, filling the space the composer
    /// leaves. A tap on it lets go of the composer's keyboard, as choosing a
    /// terminal tab does.
    private var terminalPane: some View {
        // Drawn only while this tab is in front and no agent terminal cover
        // is up over it (`CommTabRules.drawsPane`; the cover's watch change
        // redraws this view): a covered pane would keep its socket and the
        // phone's size at home, and away the cover's pause would leave it
        // frozen. Unmounting under the cover and mounting fresh after it
        // re-attaches and repaints. A
        // `TabView` keeps an unselected tab mounted, and a mounted pane would
        // keep its stream (and at home the phone's size on the pty) after the
        // tab left. Leaving unmounts it; coming back mounts it fresh, which
        // re-attaches and repaints.
        Group {
            if CommTabRules.drawsPane(view: shownView, selected: selected,
                                      coverUp: sheets.terminalPresented) {
                // The keyboard waits for a tap on the terminal: entering
                // Comm is reading first, and an unasked keyboard took half
                // the screen (and made the tab immersive) on every visit.
                PhoneTerminalPane(agent: missionAgent, client: client, keyboardOnOpen: false)
                    .simultaneousGesture(TapGesture().onEnded { composerFocused = false })
            } else {
                Theme.bg
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    /// Ask for the terminal only while this tab is in front and showing it.
    /// The stream follows the tab, the agent screen's rule
    /// (`AgentDetailView.syncWatch`): on the reply view, or on another tab,
    /// the phone stops asking and the Mac may take the pty's width back.
    ///
    /// The phone has **one** terminal watch, so this tab takes and gives back
    /// only what it holds (`CommTabRules.watchStep`): it never takes it while
    /// an agent's terminal cover is up or another session holds it, and never
    /// releases a watch another screen took.
    private func syncWatch() {
        let wants = CommTabRules.watches(status: status, view: shownView, selected: selected)
            && !activeSessionId.isEmpty
        switch CommTabRules.watchStep(
            wants: wants, held: client.terminalWatching, mine: activeSessionId,
            owned: ownedWatch, coverUp: sheets.terminalPresented) {
        case .take:
            client.watchTerminal(activeSessionId)
            ownedWatch = activeSessionId
        case .release:
            releaseWatch()
        case .leave:
            break
        }
    }

    /// Give back the watch only if it is this tab's own.
    private func releaseWatch() {
        // A cover may be showing Mission Control's own session: not ours to end.
        guard !sheets.terminalPresented else { return }
        let held = client.terminalWatching
        if held != nil, held == ownedWatch || held == activeSessionId {
            client.watchTerminal(nil)
        }
        ownedWatch = ""
    }

    private var missionColumn: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                if client.refreshing {
                    AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                     spoken: "Checking with the Mac")
                        .id("refresh")
                }
                Text("# darkarmy · mission control")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .accessibilityAddTraits(.isHeader)
                Text("Mission Control · \(status)")
                    .font(Theme.mono(13, weight: .medium))
                    .foregroundStyle(Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel("Mission Control status: \(status)")
                if CommRules.showsOpen(status: status) {
                    DecryptButton(action: { openIfNeeded(force: true) }) {
                        Text("Open Mission Control")
                            .font(Theme.mono(13))
                            .frame(minHeight: 44)
                    }
                    .disabled(opening)
                    refusal
                }
                if !mission.available {
                    Text(Self.olderMacSentence)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    reply
                    chips
                    controls
                }
                if !CommRules.showsOpen(status: status) {
                    refusal
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .scrollDismissesKeyboard(.interactively)
        .refreshable { await client.refreshNow() }
        .tint(Theme.phosphor)
        .background(Theme.bg)
        .overlay(ScanlineOverlay())
        .decryptSurface("CommView")
    }

    static let olderMacSentence = "This Mac's Dark Army is too old for Mission Control."

    /// The Mac's refusal, in its own words. Under Open Mission Control when
    /// that button is leading; otherwise at the foot, where Send and End
    /// report. The leading button is the retry — there is no second one.
    @ViewBuilder
    private var refusal: some View {
        if !note.isEmpty {
            Text(note)
                .font(Theme.mono(12))
                .foregroundStyle(.orange)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityLabel("Dark Army says: \(note)")
        }
    }

    // MARK: the reply

    /// Earlier replies above the latest one, newest at the bottom, from the
    /// conversation the Mac already serves (`PhoneCommHistory`: the last 20
    /// agent turns). The watch is taken while this view shows and given back
    /// only if it is still this tab's.
    private var reply: some View {
        VStack(alignment: .leading, spacing: 10) {
            replyHistory
            replyLatest
        }
        .onAppear { watchHistory() }
        .onChange(of: activeSessionId) { _, _ in watchHistory() }
        .onDisappear {
            client.watchConversation(nil, ifWatching: activeSessionId)
        }
    }

    private func watchHistory() {
        let sid = activeSessionId
        guard !sid.isEmpty else { return }
        client.watchConversation(sid)
        Task { await client.catchUpConversation(sid) }
    }

    @ViewBuilder
    private var replyHistory: some View {
        // The last turn is the reply `replyLatest` already draws, so it is
        // left out here rather than drawn twice.
        let earlier = Array(PhoneCommHistory.replies(
            from: client.conversationCache.turns(activeSessionId)).dropLast())
        if !earlier.isEmpty {
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 10) {
                        ForEach(earlier) { item in
                            Text(item.text)
                                .font(Theme.mono(12))
                                .foregroundStyle(Theme.faint)
                                .textSelection(.enabled)
                                .fixedSize(horizontal: false, vertical: true)
                                .id(item.id)
                            Rectangle().fill(Theme.hair).frame(height: 1)
                        }
                    }
                }
                .frame(maxHeight: 220)
                .onAppear {
                    if let last = earlier.last { proxy.scrollTo(last.id, anchor: .bottom) }
                }
                .onChange(of: earlier.last?.id) { _, id in
                    if let id { proxy.scrollTo(id, anchor: .bottom) }
                }
            }
            .accessibilityLabel("Earlier replies from Mission Control")
        }
    }

    @ViewBuilder
    private var replyLatest: some View {
        if let (agent, bucket) = row {
            let summary = agent.lastSummary.trimmingCharacters(in: .whitespacesAndNewlines)
            let text = agent.lastText.trimmingCharacters(in: .whitespacesAndNewlines)
            if !summary.isEmpty {
                Text(summary)
                    .font(Theme.mono(13))
                    .foregroundStyle(Theme.dim)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            } else if !text.isEmpty {
                MarkdownText(source: text, base: 13, mono: true)
                    .equatable()
                    .foregroundStyle(Theme.dim)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                Text("— nothing yet —")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if bucket == "running" {
                AgentChatterView(.line, wait: .sending, seed: agent.sessionId,
                                 spoken: "Mission Control is thinking")
                    .id(agent.sessionId)
            }
        } else {
            Text("— nothing yet —")
                .font(Theme.mono(11))
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    // MARK: the chips

    private var chips: some View {
        AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 8) {
            ForEach(Array(CommRules.chips.enumerated()), id: \.offset) { _, chip in
                DecryptButton(action: { send(chip.question) }) {
                    Text(chip.label.uppercased())
                        .font(Theme.mono(11, weight: .semibold))
                        .foregroundStyle(Theme.phosphor)
                        .padding(.horizontal, 8)
                        .frame(minHeight: 44)
                        .overlay(Rectangle().stroke(Theme.hair, lineWidth: 1))
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .disabled(!CommRules.canAsk(status: status) || sending)
                .accessibilityLabel(chip.question)
            }
        }
    }

    // MARK: the composer

    private var composer: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Text("Ask")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                Spacer(minLength: 0)
                MicButton(id: "comm.ask", text: $draft)
            }
            TextField("", text: $draft,
                      prompt: Text("What do you want to know?").foregroundStyle(Theme.faint),
                      axis: .vertical)
                .font(Theme.mono(13))
                .foregroundStyle(Theme.phosphor)
                .textInputAutocapitalization(.sentences)
                .focused($composerFocused)
                .lineLimit(2...)
                .fieldWell(focused: composerFocused, multiline: true,
                           onTap: { composerFocused = true })
                .accessibilityLabel("Question for Mission Control")
            DecryptButton(action: { send(draft) }) {
                Text(sending ? "SENDING…" : "Send")
                    .font(Theme.mono(13))
                    .frame(minHeight: 44)
            }
            .disabled(CommRules.line(from: draft).isEmpty
                      || !CommRules.canAsk(status: status) || sending)
            .accessibilityLabel("Send the question to Mission Control")
        }
    }

    // MARK: the controls (End, or Close on an extra terminal tab)

    private var controls: some View {
        AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 8) {
            Spacer(minLength: 0)
            if extraTab != nil {
                DecryptButton(role: .destructive, action: { confirmClose = true }) {
                    Text(MissionTabRules.closeVerb)
                        .font(Theme.mono(13))
                        .foregroundStyle(Theme.dim)
                        .frame(minHeight: 44)
                }
                .accessibilityLabel("Close this Mission Control terminal")
            } else if CommRules.showsEnd(status: status) {
                let armed = arm.missionEnd != nil
                DecryptButton(role: armed ? .destructive : nil, action: { end() }) {
                    Text(armed ? "Really end?" : "End")
                        .font(Theme.mono(13))
                        .foregroundStyle(armed ? Theme.alarm : Theme.dim)
                        .frame(minHeight: 44)
                }
                .accessibilityLabel(armed ? "Confirm end Mission Control, step two of two"
                                    : "End Mission Control, step one of two")
            }
        }
    }

    // MARK: the writes

    /// One `mission_open` per appearance where the Mac says it is not
    /// alive; `force` is the Open press, which is a gesture of its own
    /// and never gated on the visit.
    private func openIfNeeded(force: Bool) {
        guard selected || force else { return }
        guard mission.available, !mission.alive, !opening else { return }
        if !force {
            guard !openedThisVisit else { return }
            openedThisVisit = true
        }
        opening = true
        note = ""
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.missionOpen)
            opening = false
            if !result.ok { note = result.detail }
        }
    }

    /// A chip is Send with the chip's question as the line.
    private func send(_ text: String) {
        let line = CommRules.line(from: text)
        let sid = activeSessionId
        guard !line.isEmpty, !sid.isEmpty, !sending else { return }
        sending = true
        note = ""
        Task { @MainActor in
            let result = await client.post(
                action: PhoneActions.terminalInput,
                fields: ["session_id": sid, "text": line])
            sending = false
            if result.ok {
                if text == draft { draft = "" }
            } else {
                note = result.detail
            }
        }
    }

    private func end() {
        guard arm.confirm(.missionEnd) else {
            arm.arm(.missionEnd)
            return
        }
        note = ""
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.missionEnd)
            if !result.ok { note = result.detail }
        }
    }
}

/// One of Mission Control's helpers, read-only: who it is, what it is on,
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
                .font(Theme.mono(13, weight: .medium))
                .foregroundStyle(Theme.phosphorBright)
                .fixedSize(horizontal: false, vertical: true)
            if let row, !row.description.isEmpty {
                Text(row.description)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let row, !row.activity.isEmpty {
                HStack(spacing: 8) {
                    Text(row.activity)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                    AgentChatterView(.caret, wait: .sending, seed: agentId,
                                     spoken: "\(label) is working")
                        .id(agentId)
                }
            }
            Text("read-only · a helper takes no typed line")
                .font(Theme.mono(10))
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
                            .font(Theme.mono(11))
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
                onImage: { path in picture = PicturePick(sessionId: session, path: path) })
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

/// Raised by the Comm tab while it is immersive (`CommTabRules.immersive`);
/// the tab root reads it to put the identity bar and its banners away.
struct ImmersiveTerminalKey: PreferenceKey {
    static let defaultValue = false
    static func reduce(value: inout Bool, nextValue: () -> Bool) {
        value = value || nextValue()
    }
}

/// Which of the Comm tab's two views shows, and when the phone asks for the
/// terminal. **Phone only** and Foundation only, so a `swiftc` probe runs it
/// (`test_comm_rules.py`); `CommRules`, which is byte-pinned to the Mac, is
/// not touched.
enum CommTabRules {
    enum View: Hashable {
        /// Mission Control's live terminal, the tab's main view.
        case terminal
        /// The last reply, the quick questions and End.
        case column
    }

    /// The view to draw: the terminal only while Mission Control can be
    /// asked (`CommRules.canAsk`) and the person has not flipped to the
    /// column; the column otherwise, which is where Open lives.
    static func view(status: String, chosen: View?) -> View {
        guard CommRules.canAsk(status: status) else { return .column }
        return chosen ?? .terminal
    }

    /// Whether the phone asks the Mac for the terminal: this tab in front
    /// and showing the terminal view of a Mission Control that can be asked.
    static func watches(status: String, view: View, selected: Bool) -> Bool {
        selected && view == .terminal && CommRules.canAsk(status: status)
    }

    /// Whether the terminal pane is mounted: only while the tab is in front
    /// and showing the terminal view, so leaving closes the stream and coming
    /// back re-attaches.
    static func drawsPane(view: View, selected: Bool, coverUp: Bool) -> Bool {
        selected && view == .terminal && !coverUp
    }

    /// Whether the tab goes immersive: Mission Control's terminal in front
    /// with the keyboard up, so the identity bar, the tab strips and the
    /// view switch step aside and the grid fills the screen above the keys.
    /// A helper's conversation is not the terminal and keeps its chrome.
    static func immersive(view: View, keyboardUp: Bool, onHelper: Bool, selected: Bool) -> Bool {
        selected && keyboardUp && view == .terminal && !onHelper
    }

    enum WatchStep: Equatable { case take, release, leave }

    /// The phone has one terminal watch. Take it only when it is free or
    /// already this tab's (`mine`, or the id the tab last `owned`) and no
    /// agent terminal cover is up; release only what is this tab's; otherwise
    /// leave it alone.
    static func watchStep(wants: Bool, held: String?, mine: String, owned: String,
                          coverUp: Bool) -> WatchStep {
        // Under an agent's terminal cover (which may be on this very session)
        // the tab neither takes nor gives back.
        if coverUp { return .leave }
        let ours = held != nil && (held == mine || held == owned)
        if wants {
            return held == nil || ours ? .take : .leave
        }
        return ours ? .release : .leave
    }
}
