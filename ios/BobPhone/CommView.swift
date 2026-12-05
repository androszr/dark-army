import PhotosUI
import SwiftUI

/// The Comm tab: talk to Mission Control, Dark Army's one standing
/// chief-of-staff session on the Mac — it answers and, when asked, acts — in plain words.
///
/// **The chat is the tab's only view** (5 Dec 2026, `CommChatView`,
/// `CommChat`): Mission Control's conversation as bubbles, read from its
/// journal, with a composer pinned at the foot (the mic, the words and the
/// send arrow). The phone never mounts the emulator here and never takes the
/// terminal watch; the Mac's terminal keeps its own width. What the person
/// sends shows at once as their bubble marked *sending*, then *sent*, until
/// the journal's own turn replaces it; a refusal turns it orange with the
/// Mac's words.
///
/// **Open-on-appear.** Mission Control is started the first time the tab comes
/// to the front and thereafter merely found alive: where the Mac says
/// `mission.available && !mission.alive`, one `mission_open` is posted per
/// appearance (`openedThisVisit`), never on a timer. A refusal is drawn in
/// the Mac's own words under Open Mission Control, which leads the tab when
/// the status is off or ended. Nothing here remembers a session id — the row
/// is re-read from the snapshot by `mission.sessionId` on every body pass,
/// so a `/clear` successor follows.
///
/// **Tabs.** Mission Control's terminals (main, #2…, +) lead the tab, each
/// with its state dot, as on the Mac; while Mission Control has helpers
/// running, a second strip names them (`CommHelperTabs`). A helper's tab is
/// its own conversation, read-only (`HelperConversationPane`).
///
/// Every word of state is `CommRules`' (byte-pinned to the Mac); every write
/// rides `client.post` — the receipt token, home-sealed or relay-first —
/// and `terminal_input` here is the **text** route: one line, then Enter.
struct CommView: View {
    @ObservedObject var client: PhoneClient
    /// Whether this tab is the one showing. Open-on-appear also fires when
    /// the person switches back to it, so the check runs per visit.
    let selected: Bool
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    @State private var draft = ""
    @State private var note = ""
    @State private var opening = false
    @State private var openedThisVisit = false
    /// What the person sent that the journal has not recorded yet, per
    /// session (`CommChat.pending` prunes it on every pass).
    @State private var echoes: [String: [CommChat.Echo]] = [:]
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
    @State private var uploading = false
    @State private var stagingId = UUID().uuidString.lowercased()

    private var mission: MissionSection { client.snapshot.mission }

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

    /// The echoes still to draw for the session showing.
    private var shownEchoes: [CommChat.Echo] {
        let turns = client.conversationCache.turns(activeSessionId).map {
            CommChat.Turn(seq: $0.seq, kind: $0.kind, ts: $0.ts, text: $0.text)
        }
        return CommChat.pending(echoes[activeSessionId] ?? [], turns: turns,
                                now: Date().timeIntervalSince1970)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if mission.available, mission.alive || !mission.tabs.isEmpty {
                terminalTabStrip
            }
            let tabs = helperTabs
            if !tabs.isEmpty {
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
        .onAppear {
            openedThisVisit = false
            openIfNeeded(force: false)
        }
        .onChange(of: selected) { _, isSelected in
            if isSelected {
                openedThisVisit = false
                openIfNeeded(force: false)
            } else {
                arm.disarm()
                composerFocused = false
            }
        }
        .onDisappear { arm.disarm() }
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

    /// One terminal tab's session: main's, or that extra tab's.
    private func tabSession(_ id: String) -> String {
        id.isEmpty ? mission.sessionId : (mission.tabs.first { $0.id == id }?.sessionId ?? "")
    }

    /// The tab's state dot, the Mac's colours: needs you, working, idle.
    private func tabDot(_ id: String) -> Color {
        switch client.snapshot.agents.row(session: tabSession(id))?.1 ?? "" {
        case "running": return CommPhoneLook.cyber
        case "waiting": return Theme.attention
        case "": return Theme.faint
        default: return Theme.dim
        }
    }

    /// Mission Control's terminals: main, each extra tab, then +. The
    /// showing one is bright and underlined; each carries its state dot;
    /// the strip scrolls sideways.
    private var terminalTabStrip: some View {
        VStack(spacing: 0) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 4) {
                    ForEach([""] + mission.tabs.map(\.id), id: \.self) { id in
                        let on = id == terminalTab
                        DecryptButton(action: { chooseTerminal(id) }) {
                            VStack(spacing: 3) {
                                HStack(spacing: 6) {
                                    Circle().fill(tabDot(id))
                                        .frame(width: 7, height: 7)
                                        .accessibilityHidden(true)
                                    Text(MissionTabRules.label(id, tabs: mission.tabs, mainName: mission.mainName))
                                        .font(Theme.mono(12, weight: on ? .semibold : .regular))
                                        .foregroundStyle(on ? Theme.phosphorBright : Theme.dim)
                                }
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

    /// The tab's body for Mission Control itself: the header, the chat (or,
    /// off or ended, Open Mission Control), then the composer.
    private var missionContent: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Rectangle().fill(Theme.hair).frame(height: 1)
            if CommRules.showsOpen(status: status) || !mission.available {
                closed
            } else {
                CommChatView(client: client, session: activeSessionId,
                             selected: selected, status: status,
                             echoes: shownEchoes)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .simultaneousGesture(TapGesture().onEnded { composerFocused = false })
            }
            if mission.available, !CommRules.showsOpen(status: status) {
                refusal
                    .padding(.horizontal, 14)
                stagedStrip
                    .padding(.horizontal, 14)
                chipRow
                    .padding(.top, 6)
                composer
                    .padding(.horizontal, 12)
                    .padding(.vertical, 8)
            }
        }
    }

    /// Who the chat is with and how it is: the mark, the name, the status
    /// with its dot, and End (or Close on an extra terminal).
    private var header: some View {
        HStack(spacing: 10) {
            CommPhoneBadge(size: 30)
            VStack(alignment: .leading, spacing: 2) {
                Text(CommChat.title)
                    .font(Theme.mono(14, weight: .semibold))
                    .foregroundStyle(Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
                HStack(spacing: 6) {
                    Circle().fill(status == "thinking" ? CommPhoneLook.cyber
                                  : CommRules.canAsk(status: status) ? Theme.accent : Theme.faint)
                        .frame(width: 6, height: 6)
                        .accessibilityHidden(true)
                    Text(CommChat.headline(status: status))
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                }
            }
            .accessibilityElement(children: .combine)
            .accessibilityLabel("Mission Control status: \(status)")
            Spacer(minLength: 0)
            controls
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 6)
    }

    /// Off or ended: one Open leads the tab, the Mac's refusal under it.
    private var closed: some View {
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
                if !mission.available {
                    Text(Self.olderMacSentence)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    Text("Mission Control is \(status). Open it to ask what the agents are doing.")
                        .font(Theme.mono(12))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                    DecryptButton(action: { openIfNeeded(force: true) }) {
                        Text("Open Mission Control")
                            .font(Theme.mono(13))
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
        .scrollDismissesKeyboard(.interactively)
        .refreshable { await client.refreshNow() }
        .tint(Theme.phosphor)
        .background(Theme.bg)
        .overlay(ScanlineOverlay())
        .decryptSurface("CommView")
    }

    static let olderMacSentence = "This Mac's Dark Army is too old for Mission Control."

    /// The Mac's refusal, in its own words. Under Open Mission Control when
    /// that button is leading; otherwise above the composer, where Send and
    /// End report. The leading button is the retry — there is no second one.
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

    // MARK: the composer

    private var sendable: Bool {
        (!CommRules.line(from: draft).isEmpty || !staged.isEmpty)
            && !uploading && CommRules.canAsk(status: status)
    }

    /// The photos waiting to go with the next line, each removable.
    @ViewBuilder
    private var stagedStrip: some View {
        if !staged.isEmpty || uploading {
            HStack(spacing: 8) {
                Image(systemName: "photo")
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.accent)
                    .accessibilityHidden(true)
                Text(uploading ? "sending photo to the Mac…"
                     : staged.count == 1 ? "1 photo attached"
                     : "\(staged.count) photos attached")
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.dim)
                Spacer()
                if !staged.isEmpty && !uploading {
                    DecryptButton(action: { staged = [] }) {
                        Text("clear")
                            .font(Theme.mono(12))
                            .foregroundStyle(Theme.dim)
                            .frame(minWidth: 44, minHeight: 44)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Remove the attached photos")
                }
            }
        }
    }

    /// The dock's small photo square, stacked under the microphone.
    private var photoButton: some View {
        DecryptButton(action: { showingPhotos = true }) {
            Image(systemName: "photo.badge.plus")
                .font(Theme.mono(12))
                .foregroundStyle(staged.isEmpty ? Theme.faint : Theme.accent)
                .frame(width: 34, height: 26)
                .overlay(Rectangle().stroke(Theme.hair, lineWidth: 1))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(uploading || staged.count >= CommAttach.maxPhotos)
        .accessibilityLabel("Attach a photo or screenshot")
    }

    /// The suggested questions, one scrolling row above the composer.
    private var chipRow: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(Array(CommRules.chips.enumerated()), id: \.offset) { _, chip in
                    DecryptButton(action: { press(chip.question) }) {
                        Text(chip.label)
                            .font(Theme.mono(12, weight: .medium))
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
        HStack(alignment: .bottom, spacing: 8) {
            CyberTextField(text: $draft,
                           placeholder: CommRules.canAsk(status: status) ? CommChat.placeholder
                               : "Mission Control is \(status)",
                           focused: $composerFocused,
                           busy: status == "thinking",
                           sentAt: sentAt,
                           font: UIFont.monospacedSystemFont(ofSize: 13, weight: .regular),
                           textColor: UIColor(Theme.text),
                           placeholderColor: UIColor(Theme.faint),
                           fill: UIColor(Theme.well),
                           accessibilityLabel: "Message for Mission Control")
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
            VStack(spacing: 4) {
                MicButton(id: "comm.ask", text: $draft, compact: true)
                photoButton
            }
            DecryptButton(action: { send(draft) }) {
                Image(systemName: "arrow.up")
                    .font(Theme.mono(15, weight: .bold))
                    .foregroundStyle(sendable ? Theme.accentInk : Theme.dim)
                    .frame(width: 44, height: 44)
                    .background(Circle().fill(sendable ? Theme.accent : Theme.control))
                    .contentShape(Circle())
            }
            .buttonStyle(.plain)
            .disabled(!sendable)
            .accessibilityLabel("Send to Mission Control")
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
    /// message's staging folder — home Wi-Fi only, as everywhere else.
    private func upload(_ items: [PhotosPickerItem]) async {
        guard !uploading else { return }
        uploading = true
        defer { uploading = false; picked = [] }
        note = ""
        for item in items {
            guard staged.count < CommAttach.maxPhotos else { break }
            guard let data = try? await item.loadTransferable(type: Data.self),
                  !data.isEmpty else {
                note = "that photo could not be read"
                continue
            }
            guard data.count <= CommAttach.maxBytes else {
                note = "that file is larger than 20 MB"
                continue
            }
            let ext = item.supportedContentTypes.first?.preferredFilenameExtension ?? "jpg"
            let result = await client.upload(stagingId: stagingId,
                                             name: "photo-\(staged.count + 1).\(ext)",
                                             data: data)
            if result.ok, !result.detail.isEmpty {
                staged.append(result.detail)
            } else {
                note = result.detail.isEmpty ? "that photo did not reach the Mac" : result.detail
            }
        }
    }

    // MARK: the controls (End, or Close on an extra terminal tab)

    private var controls: some View {
        AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 8) {
            if extraTab != nil {
                DecryptButton(role: .destructive, action: { confirmClose = true }) {
                    Text(MissionTabRules.closeVerb)
                        .font(Theme.mono(12))
                        .foregroundStyle(Theme.dim)
                        .frame(minHeight: 44)
                }
                .accessibilityLabel("Close this Mission Control terminal")
            } else if CommRules.showsEnd(status: status) {
                let armed = arm.missionEnd != nil
                DecryptButton(role: armed ? .destructive : nil, action: { end() }) {
                    Text(armed ? "Really end?" : "End")
                        .font(Theme.mono(12))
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

    /// A chip: Stop is the Escape key, sent as a keystroke with no bubble;
    /// every other chip is Send with the chip's question as the line.
    private func press(_ question: String) {
        guard CommRules.isKey(question) else { send(question); return }
        let sid = activeSessionId
        guard !sid.isEmpty, CommRules.canAsk(status: status) else { return }
        Haptics.light()
        Task { @MainActor in
            let result = await client.post(
                action: PhoneActions.terminalInput,
                fields: ["session_id": sid,
                         "bytes": Data(question.utf8).base64EncodedString()])
            if !result.ok { note = result.detail }
        }
    }

    /// One line through the text route. The words show at once as the
    /// person's bubble (`CommChat.Echo`), marked sent once the Mac took
    /// them, orange with the Mac's words if it refused; a chip is Send with
    /// the chip's question as the line.
    private func send(_ text: String) {
        let line = CommRules.line(from: text)
        let sid = activeSessionId
        let photos = text == draft ? staged : []
        guard !line.isEmpty || !photos.isEmpty, !sid.isEmpty,
              CommRules.canAsk(status: status) else { return }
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
        sendChain = Task { @MainActor in
            // In order, one at a time: wait for the line before this one.
            await previous?.value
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
