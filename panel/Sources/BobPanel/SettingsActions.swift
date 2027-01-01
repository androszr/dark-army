import AppKit
import SwiftUI

/// The settings window's scratch: the search query, the optimistic switch
/// overlay, the one open question and whether a dictation shortcut capture is
/// in flight. **One slot for the question**, which carries the row and the
/// action together: opening one closes the one before, so an answer can never
/// reach another row's action.
@MainActor
final class SettingsWindowState: ObservableObject {
    /// Whether the window is open. The window object outlives its close, so
    /// `SettingsWindowDoor` draws nothing, and follows nothing, while it is not.
    @Published var isOpen = false
    @Published var query = "" {
        didSet {
            if query != oldValue {
                ask = nil
                searchSelection = 0
            }
            reportSection()
        }
    }
    /// The question on screen (`SettingsAsks`). Closed by a change of section,
    /// page or search, by the window closing, and when what it names changed
    /// (`SettingsActions.reconcileAsk`).
    @Published var ask: SettingsAsk?
    /// The sheet that takes typed words (`SettingsSheets.swift`). The page
    /// under it rests.
    @Published var sheet: SettingsSheet? {
        didSet {
            if sheet != nil {
                ask = nil
            } else if oldValue != nil {
                returnRow = sheetRow
                sheetRow = ""
            }
        }
    }
    /// The row whose press opened the sheet.
    var sheetRow = ""
    /// The row the keyboard goes back to when a sheet closed, until that row
    /// takes it (`SettingsSheetReturn`); left, the row is gone and the search
    /// box takes it.
    @Published private(set) var returnRow: String?

    func takeReturn(_ rowId: String) -> Bool {
        guard !rowId.isEmpty, returnRow == rowId else { return false }
        returnRow = nil
        return true
    }

    /// The window goes with its sheet: nothing takes the keyboard back.
    func dropSheet() {
        sheet = nil
        returnRow = nil
    }

    /// A turn after a sheet closed: no row took the keyboard.
    func returnToSearch() {
        guard returnRow != nil else { return }
        returnRow = nil
        requestFocus()
    }
    /// Why the last press on a Devices row was refused, by row.
    @Published var refusals: [String: String] = [:]
    /// A phone's Lock Screen switch while its request runs, by row: what was
    /// asked for. Kept apart from `pendingToggles`, which every settings push
    /// clears.
    @Published var lockScreenAsked: [String: Bool] = [:]
    /// Said over the project list: the open project was un-enrolled.
    @Published var pageNote = ""
    /// A page shown inside a section, by row id (one project, the
    /// design system); nil is the section itself.
    @Published var page: String? {
        didSet {
            if page != oldValue {
                ask = nil
                pageNote = ""
            }
        }
    }
    /// The search result ↑ ↓ stand on.
    @Published var searchSelection = 0
    /// The five seconds after a changed setting.
    let undo = SettingsUndo()
    /// What a switch *wants*, drawn ahead of the model's `isOn` until the
    /// menu-bar app echoes a new context. Cleared on every `$context` publish
    /// and on nothing else — an agents snapshot arriving between the press and
    /// the echo must not snap the switch back to the stale value.
    @Published var pendingToggles: [String: Bool] = [:]
    @Published var recordingShortcut = false
    /// The talk key's recorder is waiting for a press, and what the Mac has
    /// answered about the microphone and speech recognition.
    @Published var recordingTalkShortcut = false
    @Published var talkConsent = TalkEngine.consent()
    /// What the last "Make a private GitHub repository" press said, by root.
    @Published var githubNotes: [String: String] = [:]
    /// The agent pack kinds ticked since the window opened, by root. Written to
    /// no file and sent nowhere; gone when the window closes.
    @Published var packTicks: [String: Set<String>] = [:]
    /// Temporary folders: the last readout, whether a measure or a press is
    /// in flight and what the last press did, in words.
    @Published var scratchSpace: ScratchSpaceReport?
    @Published var scratchMeasuring = false
    @Published var scratchFreeing = false
    @Published var scratchFreeNote = ""
    /// Foldable headings (`SettingsSearch.foldable`) a person has opened.
    /// Closed by default and not persisted: the window is reused for the
    /// life of the process and a fold is a reading position, not a setting.
    /// Kept for `SettingsSearch.visible`'s tests; since the sidebar redesign
    /// (26 Sep 2026) no view reads it — the Projects page draws each
    /// project's model table open.
    @Published var openBlocks: Set<String> = []
    /// The sidebar's selected section. Scratch like the query: remembered for
    /// the life of the process (the window is reused), never persisted.
    @Published var section: SettingsSectionID = .general {
        didSet {
            if section != oldValue {
                ask = nil
                page = nil
                pageNote = ""
                refusals = [:]
            }
            reportSection()
        }
    }
    /// The row a search jump landed on. Set by `jump(to:)`, cleared by the
    /// row when its flash ends, by `jump(to:)` itself after `markSeconds` and
    /// by every close — left set, the next jump to the same row would not
    /// flash.
    @Published var highlightedRowId: String?
    /// Stepped on every jump, so the page scrolls to the mark even when the
    /// mark has not changed (a second jump to the same row).
    @Published private(set) var jumpSerial = 0
    /// How long a jump's mark lives before `jump(to:)` clears it itself: the
    /// flash's length and a margin. A drawn row clears it sooner, when its
    /// flash ends; this is the floor for a target that draws no flash.
    var markSeconds: Double = SettingsFlash.seconds + 0.5
    private var markClear: Task<Void, Never>?

    /// Whether the window shows search results rather than a page: a query
    /// with something besides white space. The one predicate the page, the
    /// results and the sidebar's selection all read.
    var isSearching: Bool {
        !query.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// Switch sections — the sidebar, ⌘1…⌘9, the arrows. Clears the query, so
    /// the page shown is the section asked for rather than the results.
    func select(section: SettingsSectionID, via: SettingsVia = .key) {
        PanelUsage.shared.stampSettings(via)
        // The section first: with the query still set the page reads as
        // search, so the section being left is the search, once.
        self.section = section
        page = nil
        query = ""
    }

    /// Product analytics: the page the window shows — a section, or the
    /// search results while a query stands (`PanelUsage`).
    private func reportSection() {
        PanelUsage.shared.settingsSection(isSearching ? "search" : section.rawValue)
    }

    /// Open the section a search hit lives in, on its project's page where it
    /// names one, and mark the row so the page scrolls to it and flashes it. A row
    /// inside a closed fold opens the fold first; the scroll lands one turn
    /// later.
    func jump(to hit: SettingsSearch.Hit) {
        PanelUsage.shared.stampSettings(.search)
        ask = nil
        // The section first: changing it clears the page.
        section = hit.section
        page = hit.projectRoot.map(SettingsProjectsPage.page(root:))
        query = ""
        let mark = hit.entry.id
        openBlocks.formUnion(SettingsDeviceRules.folds(rowId: mark))
        if mark == SettingsMenuModel.deskTokenRowId || mark == SettingsHomes.designSystemRowId {
            openBlocks.insert(SettingsHomes.developerFold)
        }
        if mark == SettingsHomes.routerHowToRowId {
            openBlocks.insert(SettingsHomes.routerFold)
        }
        highlightedRowId = mark
        jumpSerial += 1
        let serial = jumpSerial
        let delay = UInt64(max(markSeconds, 0) * 1_000_000_000)
        markClear?.cancel()
        markClear = Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: delay)
            guard !Task.isCancelled, let self, self.jumpSerial == serial,
                  self.highlightedRowId == mark else { return }
            self.highlightedRowId = nil
        }
    }

    func toggleBlock(_ id: String) {
        if openBlocks.contains(id) { openBlocks.remove(id) } else { openBlocks.insert(id) }
    }
    /// Stepped on every present so the search field takes the caret again: the
    /// window is reused, so `onAppear` alone would fire once per process.
    @Published var focusRequest = 0
    /// Where `escape()` sends the second press. The controller sets it.
    var onCloseRequest: (() -> Void)?

    enum EscapeOutcome: Equatable {
        case closedSheet
        case closedAsk
        case leftPage
        case clearedQuery
        case close
    }

    /// Answers the open question with *keep*. The actions set it, so the
    /// Escape ladder's first rung is counted like the button.
    var onKeepAsk: (() -> Void)?

    /// The Escape ladder: the sheet, the question, then the page, then the
    /// search, then the window.
    @discardableResult
    func escape() -> EscapeOutcome {
        if sheet != nil {
            sheet = nil
            return .closedSheet
        }
        if ask != nil {
            if let onKeepAsk { onKeepAsk() } else { ask = nil }
            return .closedAsk
        }
        if page != nil, !isSearching {
            page = nil
            return .leftPage
        }
        if !query.isEmpty {
            query = ""
            return .clearedQuery
        }
        onCloseRequest?()
        return .close
    }

    func requestFocus() {
        focusRequest += 1
    }

    func clearPendingToggles() {
        if !pendingToggles.isEmpty { pendingToggles = [:] }
    }
}

/// The custom-action half lifted out of the old `NSMenu` coordinator: the
/// folder chooser, the shortcut recorder and its one-shot monitor, the pairing
/// window, and the verbs that ask first. Everything
/// crossing to the menu-bar app is `Panel.send` on stdout; everything crossing
/// to the daemon is `client`'s own loopback verbs. Nothing here writes a
/// preference itself.
@MainActor
final class SettingsActions {
    let client: DaemonClient
    let state: SettingsWindowState
    private var pairingWindow: PairingWindowController?
    /// The refused tries, and the answers to their alerts.
    let accessLog: SettingsAccessLog
    private var shortcutHolder: ShortcutMonitor?
    private var talkHolder: ShortcutMonitor?

    init(client: DaemonClient, state: SettingsWindowState) {
        self.client = client
        self.state = state
        accessLog = SettingsAccessLog()
        // A client that was never started asks nobody.
        accessLog.fetch = { [client] in
            client.isStarted
                ? await client.accessLogReport(limit: SettingsAccessLog.limit) : nil
        }
        accessLog.ack = { [client] id in await client.accessAlertAck(id: id).plainly }
        accessLog.refresh = { [client] in await client.refresh() }
        accessLog.live = { [client] in client.snapshot.security }
        state.onKeepAsk = { [weak self] in self?.keepAsk() }
    }

    /// Whether a dictation shortcut capture is in flight — the test seam for
    /// `cancelShortcutRecording()`.
    var recordingShortcut: Bool { state.recordingShortcut }

    /// Presents the knowledge window for an enrolled root. Owned by the app
    /// delegate so hide/close force-close it with card/settings/pairing.
    var onKnowledge: ((String) -> Void)?

    /// Presents the Hard rules window on one enrolled root
    /// (the Library, `LibraryNotes.swift`); owned by the app delegate for the same
    /// reason `onKnowledge` is.
    var onHardRules: ((String, String) -> Void)?

    /// Shows the Library's *Magpie links* in the main window.
    var onMagpieLinks: (() -> Void)?

    /// Presents the Checks window on one enrolled project's manual checks.
    /// Owned by the app delegate for the same reason `onKnowledge` is.
    var onManualChecks: ((String) -> Void)?

    /// Presents the New look window. Owned by the app delegate for the same
    /// reason `onKnowledge` is.
    var onNewLook: (() -> Void)?

    /// The descriptor tree, read fresh on every body evaluation exactly as the
    /// coordinator's `currentRows()` did.
    func rows() -> [SettingsRow] {
        SettingsMenuModel.rows(
            settings: client.context.settings,
            context: client.context,
            enrollment: client.snapshot.enrollment,
            devices: client.snapshot.devices,
            recordingShortcut: state.recordingShortcut,
            agentModels: client.context.settings.agentModels,
            security: client.snapshot.security,
            maintenance: client.snapshot.maintenance,
            epicRegroup: client.snapshot.board.epicRegroup,
            scratchSpace: state.scratchSpace,
            scratchMeasuring: state.scratchMeasuring,
            scratchFreeing: state.scratchFreeing,
            scratchFreeNote: state.scratchFreeNote,
            recordingTalkShortcut: state.recordingTalkShortcut,
            talkConsent: state.talkConsent,
            talkClash: client.context.settings.talkEnabled
                && TalkShortcut.clashesNow(combo: client.context.settings.talkShortcut),
            talkRegistrationRefusal: client.context.settings.talkEnabled
                ? TalkHotKey.shared.registrationRefusal : "",
            githubNotes: state.githubNotes,
            packTicks: state.packTicks,
            localModels: client.snapshot.board.localModels,
            parallelChoices: client.snapshot.board.parallelChoices,
            routerModels: client.snapshot.board.routerModels,
            missionLocal: client.snapshot.mission.localOffer,
            modelRouter: client.snapshot.modelRouter,
            localSplit: client.snapshot.localSplit)
    }

    // MARK: - Temporary folders

    /// Read the scratch-space report off the daemon. Only on request — the
    /// Advanced page being shown, or Measure again — never on a timer, and not
    /// while a measure or a press is already in flight. A new figure closes
    /// an open Free question, so it never names a stale amount.
    func measureScratchSpace(fresh: Bool) {
        guard !state.scratchMeasuring, !state.scratchFreeing else { return }
        state.scratchMeasuring = true
        Task { @MainActor in
            let report = await client.scratchSpaceReport(fresh: fresh)
            if let report { state.scratchSpace = report }
            state.scratchFreeNote = ScratchSpaceRules.noteAfterMeasure(
                state.scratchFreeNote, succeeded: report != nil)
            state.scratchMeasuring = false
            reconcileAsk()
        }
    }

    private func freeScratchSpace() {
        state.scratchFreeing = true
        Task { @MainActor in
            let result = await client.freeScratchSpace()
            state.scratchFreeNote = ScratchSpaceRules.freedLine(result)
            if let report = result.report { state.scratchSpace = report }
            state.scratchFreeing = false
        }
    }

    // MARK: - Sending

    func sendToggle(action: String, wanted: Bool, from place: SettingPlace = .settings) {
        PanelUsage.shared.settingChanged(action, control: .toggle, on: wanted, from: place)
        let payload = SettingsMenuModel.togglePayload(action: action, wanted: wanted)
        Panel.send(action: action, value: payload.boxed)
        state.pendingToggles[action] = wanted
        if action == "set_talk_enabled" && wanted {
            // The person's own press is the moment the system asks, once.
            Task { @MainActor in
                state.talkConsent = await TalkEngine.requestConsent()
            }
        }
        if action == SettingsMenuModel.handoffToggleAction {
            PanelAnalytics.track("account_handoff_switched", ["on": wanted])
        }
    }

    func sendPick(action: String, value: SettingsRow.SendValue) {
        // A sort pick is counted with the order chosen.
        var choice: String?
        if action == "set_board_sort", case .string(let name) = value { choice = name }
        PanelUsage.shared.settingChanged(action, control: .pick, choice: choice)
        // Counted anonymously when a person points the helpers at the local
        // model (the surface, never the model's name).
        if action == "set_helpers_local_model", case .string(let picked) = value,
           !picked.isEmpty {
            PanelAnalytics.track("local_model_chosen",
                                 ["surface": "helpers", "backend": "ollama"])
        }
        Panel.send(action: action, value: value.boxed)
    }

    func sendAction(action: String, value: SettingsRow.SendValue?) {
        PanelUsage.shared.settingChanged(action, control: .action)
        if let value {
            Panel.send(action: action, value: value.boxed)
        } else {
            Panel.send(action: action)
        }
    }

    /// The drawn state of a switch: the optimistic overlay first, the model's
    /// answer otherwise.
    func toggleIsOn(action: String, model: Bool) -> Bool {
        state.pendingToggles[action] ?? model
    }

    // MARK: - A changed setting, and its Undo

    /// Send a switch or a choice at once, then offer the old value back for
    /// five seconds. No offer for Devices and Security (taking access away
    /// must never look unfinished), nor for a choice that had nothing chosen.
    func change(row: SettingsRow, to value: SettingsRow.SendValue) {
        switch row.kind {
        case .toggle(let action, let isOn):
            guard case .bool(let wanted) = value else { return }
            let old = toggleIsOn(action: action, model: isOn)
            sendToggle(action: action, wanted: wanted)
            guard old != wanted else { return }
            offerUndo(row, words: "\(row.title) turned \(wanted ? "on" : "off")") { [weak self] in
                self?.sendToggle(action: action, wanted: old)
            }
        case .pick(let action, _, _):
            let previous = chosenValue(action: action, like: value)
            let words = pickWords(row)
            sendPick(action: action, value: value)
            guard let previous, previous != value else { return }
            offerUndo(row, words: words) { [weak self] in
                self?.sendPick(action: action, value: previous)
            }
        default:
            return
        }
    }

    private func offerUndo(_ row: SettingsRow, words: String,
                           revert: @escaping @MainActor () -> Void) {
        guard let section = SettingsLocator.hit(rowId: row.id, rows: rows())?.section,
              section != .devices, section != .security else { return }
        state.undo.offer(id: row.id + "|change", words: words, revert: revert)
    }

    /// Which choice a value belongs to: the action, and for a record the
    /// parts that name the thing chosen for rather than the choice.
    static func choiceKey(action: String, value: SettingsRow.SendValue) -> String {
        guard case .map(let record) = value else { return action }
        let naming = record.filter { ["provider", "slot", "root"].contains($0.key) }
        return ([action] + record.keys.sorted()
            + naming.keys.sorted().map { naming[$0] ?? "" }).joined(separator: "|")
    }

    private func chosenValue(action: String,
                             like value: SettingsRow.SendValue) -> SettingsRow.SendValue? {
        let key = Self.choiceKey(action: action, value: value)
        for row in SettingsMenuModel.flattened(rows()) {
            if case .pick(let other, let chosen, true) = row.kind,
               other == action, Self.choiceKey(action: other, value: chosen) == key {
                return chosen
            }
        }
        return nil
    }

    private func pickWords(_ row: SettingsRow) -> String {
        if case .pick(_, .map(let record), _) = row.kind, record["slot"] != nil {
            return "\(row.tooltip) is \(row.title)"
        }
        let parent = SettingsMenuModel.flattened(rows()).first { candidate in
            if case .submenu(_, let nested) = candidate.kind {
                return nested.contains { $0.id == row.id }
            }
            return false
        }
        guard let parent else { return row.title }
        // A heading that carries the value in force ("… window  90%") is
        // said without it, or the words would name both numbers.
        let heading = parent.title.replacingOccurrences(
            of: #"\s+\d+%$"#, with: "", options: .regularExpression)
        return "\(heading) is \(row.title)"
    }

    /// Press one row by its id, as the person's click on it would: the
    /// Chief Agent hand-off's Settings press (`SettingsPressWatcher`). A
    /// switch goes to `wanted` when given, else flips; a row that asks opens
    /// its question, and a second press of the same row answers it. False
    /// when no row has that id or the row has nothing to press.
    @discardableResult
    func pressRow(id: String, wanted: Bool?) -> Bool {
        guard let hit = SettingsLocator.hit(rowId: id, rows: rows()) else {
            return false
        }
        let row = hit.entry.row
        guard !row.disabled else { return false }
        // Replacing the settings file is the person's own click, never a
        // hand-off's: this entry serves only the Chief Agent's press.
        if case .custom(.restoreSettings) = row.kind { return false }
        if case .custom(.copyDeskToken) = row.kind { return false }
        // Whether the Chief Agent may restart Dark Army is the person's alone.
        if case .toggle("set_chief_rebuilds", _) = row.kind { return false }
        // Whether a Lead may commit on main is the person's alone.
        if case .toggle("set_fast_track", _) = row.kind { return false }
        if case .toggle("set_factory_fixes", _) = row.kind { return false }
        // And whether a deploy may repair and push by itself.
        if case .toggle("set_deploy_repairs", _) = row.kind { return false }
        switch row.kind {
        case .toggle(let action, let isOn):
            sendToggle(action: action,
                       wanted: wanted ?? !toggleIsOn(action: action, model: isOn))
        case .pick(let action, let value, _):
            sendPick(action: action, value: value)
        case .send(let action, let value):
            sendAction(action: action, value: value)
        case .custom(let custom):
            // A tick goes to `wanted` when given, so pressing it twice the
            // same way leaves it there.
            if case .packKind = custom, wanted == row.checked { return true }
            guard SettingsAsks.asks(custom) else {
                handleCustom(custom)
                return true
            }
            reconcileAsk()
            if let open = state.ask, open.rowId == id, open.action == custom {
                state.ask = nil
                perform(custom)
            } else {
                guard let ask = SettingsAsks.ask(for: custom, rowId: id, facts: facts())
                else { return false }
                state.ask = ask
            }
        case .submenu, .info, .divider:
            return false
        }
        return true
    }

    // MARK: - One question

    /// What a question may name, off the same picture the rows are drawn from.
    func facts() -> SettingsAsks.Facts {
        var facts = SettingsAsks.Facts()
        for device in client.snapshot.devices.devices {
            facts.devices[device.id] = device.name.isEmpty ? device.id : device.name
            if device.leaseDays > 0 { facts.awayDevices.insert(device.id) }
        }
        for project in client.snapshot.enrollment.enrolled {
            facts.projects[project.root] = project.label
        }
        let settings = client.context.settings
        facts.installedPacks = Set(settings.agentPack.projects.map(\.root))
        facts.packProfiles = settings.agentPack.profiles
        for account in settings.launchAccounts {
            facts.accounts[account.id] = account.label
        }
        facts.scratch = state.scratchSpace
        facts.scratchBusy = state.scratchMeasuring || state.scratchFreeing
        facts.restore = settings.settingsRestore
        facts.deskKeyHeld = !client.context.deskToken.isEmpty
        return facts
    }

    /// The row that stands for `action`, if it is still drawn.
    private func row(for action: SettingsRow.CustomAction) -> SettingsRow? {
        SettingsMenuModel.flattened(rows()).first {
            if case .custom(let other) = $0.kind { return other == action }
            return false
        }
    }

    /// The question as the facts stand now, or nil where its row has gone or
    /// greyed, or what it names has changed.
    private func current(_ ask: SettingsAsk) -> SettingsAsk? {
        guard let row = row(for: ask.action), !row.disabled, row.id == ask.rowId,
              SettingsAsks.ask(for: ask.action, rowId: row.id, facts: facts()) == ask
        else { return nil }
        return ask
    }

    /// Close a question whose facts moved under it.
    func reconcileAsk() {
        if let ask = state.ask, current(ask) == nil { state.ask = nil }
    }

    /// Back to the list when the open project is no longer enrolled.
    func reconcilePage() {
        guard let root = SettingsProjectsPage.root(page: state.page) else { return }
        let layout = rows().first { $0.id == "submenu:projects" }
            .map(SettingsProjectsPage.build(projectsRow:))
        if layout.flatMap({ SettingsProjectsPage.open(page: state.page, in: $0) }) == nil {
            state.page = nil
            state.pageNote = "\(URL(fileURLWithPath: root).lastPathComponent) is no longer "
                + "enrolled."
        }
    }

    private var answered: String?

    /// Where the desk key is copied. Tests give their own board, so no run
    /// writes the person's clipboard.
    var clipboard: NSPasteboard = .general

    /// The question's act button.
    func answerAsk(_ asked: SettingsAsk) {
        answered = asked.id
        guard current(asked) != nil else {
            state.ask = nil
            return
        }
        state.ask = nil
        PanelAnalytics.track("settings_question_answered",
                             ["question": asked.question, "answer": "act"])
        perform(asked.action)
    }

    /// The question's keep answer: nothing is sent.
    func keepAsk() {
        guard let ask = state.ask else { return }
        state.ask = nil
        PanelAnalytics.track("settings_question_answered",
                             ["question": ask.question, "answer": "keep"])
    }

    /// The pop-up went. It goes before its act runs, so the keep answer is
    /// counted a turn later, and only when no act followed.
    func dismissedAsk(_ ask: SettingsAsk) {
        state.ask = nil
        answered = nil
        DispatchQueue.main.async { [weak self] in
            guard let self, self.answered != ask.id else { return }
            PanelAnalytics.track("settings_question_answered",
                                 ["question": ask.question, "answer": "keep"])
        }
    }

    func handleCustom(_ action: SettingsRow.CustomAction) {
        if SettingsAsks.asks(action) {
            guard let row = row(for: action), !row.disabled else { return }
            state.ask = SettingsAsks.ask(for: action, rowId: row.id, facts: facts())
            return
        }
        state.ask = nil
        perform(action)
    }

    /// macOS's own list of who may use the microphone.
    static func openMicrophonePrivacy() {
        if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone") {
            NSWorkspace.shared.open(url)
        }
    }

    /// What a press does. An action that asks reaches here only from its
    /// question's act and from a hand-off's second press.
    private func perform(_ action: SettingsRow.CustomAction) {
        switch action {
        case .killSwitch:
            // The menu-bar app owns every process here, this one included,
            // so the verb crosses on stdout like Quit does. Nothing is sent
            // back: the surface this reply would land on is one of the
            // things being stopped.
            AskPresses.dropEverythingHeld()
            Panel.send(action: "kill_all")
        case .enrolFolder:
            chooseFolderToEnrol()
        case .recordShortcut:
            beginRecordingShortcut()
        case .recordTalkShortcut:
            beginRecordingTalkShortcut()
        case .openPrivacySettings:
            Self.openMicrophonePrivacy()
        case .githubRemote(let root):
            guard state.githubNotes[root] != Self.githubWorking else { return }
            state.githubNotes[root] = Self.githubWorking
            Task { @MainActor in
                let result = await client.makeGitHubRemote(root)
                state.githubNotes[root] = result.ok
                    ? "Private GitHub repository made and set as origin — nothing pushed."
                    : (result.detail.isEmpty ? "GitHub refused." : result.detail)
            }
        case .unenrol(let root):
            Task { _ = await client.unenrollProject(root) }
        case .pairDevice:
            presentPairing()
        case .relayAddress(let openLive):
            open(.relay(openLive: openLive), from: action)
        case .unpair(let deviceId):
            say("custom:unpair:\(deviceId)") { [client] in await client.unpairDevice(deviceId) }
        case .awayDays(let deviceId, let days):
            say("custom:away-days:\(deviceId):\(days)") { [client] in
                await client.setAwayDays(deviceId, days: days)
            }
        case .lockScreenActions(let deviceId, let enabled):
            let row = "custom:lock-screen:\(deviceId)"
            guard state.lockScreenAsked[row] == nil else { return }
            state.lockScreenAsked[row] = enabled
            say(row) { [client, state] in
                let result = await client.setLockScreenActions(deviceId, enabled: enabled)
                if result.ok { await client.refresh() }
                state.lockScreenAsked[row] = nil
                return result
            }
        case .botAccess(let deviceId, let side, let mode):
            // First press, Off included: the person asked for Off to bite at
            // once, and on again is one press away.
            say("custom:bot-access:\(deviceId):\(side):\(mode)") { [client] in
                await client.setBotAccess(deviceId, side: side, mode: mode)
            }
        case .awayOff(let deviceId):
            say("custom:away-off:\(deviceId)") { [client] in
                await client.setAwayDays(deviceId, days: 0)
            }
        case .packKind(let root, let kind):
            var ticks = state.packTicks[root] ?? Set(
                client.context.settings.agentPack.project(root: root)?.installedKinds ?? [])
            if ticks.remove(kind) == nil { ticks.insert(kind) }
            state.packTicks[root] = ticks
            // An open install question names the old mix: close it.
            reconcileAsk()
        case .installPack(let root, let profile):
            Panel.send(action: "install_agent_pack",
                       value: ["root": root, "profile": profile])
            // The ticks stay: a refused mix says to untick one of them.
        case .stopPackSync(let root):
            state.packTicks[root] = nil
            Panel.send(action: "stop_agent_pack_sync", value: root)
        case .knowledge(let root):
            onKnowledge?(root)
        case .hardRules(let root, let via):
            onHardRules?(root, via)
        case .manualChecks(let root):
            onManualChecks?(root)
        case .deployRemote(let root, let current):
            open(.deployRemote(root: root, current: current), from: action)
        case .routerModels(let current):
            open(.routerModels(current: current), from: action)
        case .routerKey:
            open(.routerKey, from: action)
        case .accessLog:
            NotificationCenter.default.post(name: .panelOpenAccessLog, object: nil)
        case .newLook:
            PanelUsage.shared.settingChanged("open_new_look", control: .action)
            onNewLook?()
        case .designSystem:
            state.page = SettingsHomes.designSystemRowId
        case .addAccount:
            open(.account, from: action)
        case .removeAccount(let id):
            Panel.send(action: "remove_launch_account", value: id)
        case .repairAccount(let id):
            Panel.send(action: "repair_launch_account", value: id)
        case .accountLogin(let id):
            Panel.send(action: "open_account_login", value: id)
        case .accountHandoffNow:
            Panel.send(action: "account_handoff_now")
        case .measureScratch:
            measureScratchSpace(fresh: true)
        case .freeScratch:
            guard !state.scratchFreeing, !state.scratchMeasuring else { return }
            freeScratchSpace()
        case .restoreSettings(let stamp):
            Panel.send(action: "restore_preferences", value: ["stamp": stamp])
        case .copyDeskToken:
            let token = client.context.deskToken
            // Never an empty clipboard: the row is drawn only while the panel
            // holds a key, and a push could not have emptied it.
            guard !token.isEmpty else { return }
            DeskTokenClipboard.copy(token, to: clipboard)
        }
    }

    // MARK: - Another Claude account

    /// What the sheet says above **Set up**, before anything is written.
    static let accountConfirmation =
        "Dark Army will make a new folder for it in your home folder — or use "
        + "the one you chose — and write its live updates, status line and "
        + "session channel into that folder's settings, keeping a copy of "
        + "anything already there. Then a Terminal window opens for you to "
        + "sign in. Dark Army never sees your sign-in."

    /// The folder of an account the person already has. A seam, so a test can
    /// stand in a cancel.
    static var accountFolderPicker: () -> URL? = {
        let picker = NSOpenPanel()
        picker.canChooseFiles = false
        picker.canChooseDirectories = true
        picker.allowsMultipleSelection = false
        picker.showsHiddenFiles = true
        picker.prompt = "Use"
        picker.message = "Choose the folder this Claude account keeps its settings in."
        return picker.runModal() == .OK ? picker.url : nil
    }

    /// One sheet at a time: a second row's press does nothing to the first.
    private func open(_ sheet: SettingsSheet, from action: SettingsRow.CustomAction) {
        guard state.sheet == nil else { return }
        state.sheetRow = row(for: action)?.id ?? ""
        state.sheet = sheet
    }

    // MARK: - Other windows

    /// A press on a Devices row: what refused the last one goes, and a refusal
    /// of this one stands at its row.
    private func say(_ rowId: String, _ call: @escaping @MainActor () async -> ActionResult) {
        state.refusals = [:]
        Task { @MainActor [state] in
            let result = await call().plainly
            guard !result.ok else { return }
            state.refusals[rowId] = SettingsMenuModel.deviceRefusal(result)
        }
    }

    /// A first code; the window asks for the later ones. A refusal stands at
    /// the button.
    func presentPairing() {
        state.refusals = [:]
        Task { @MainActor in
            let result = await client.beginPairing()
            guard result.ok else {
                state.refusals[SettingsDevicesPage.pairRowId] = result.detail.isEmpty
                    ? "Phone access is not listening." : result.detail
                return
            }
            let window = pairingWindow ?? PairingWindowController(client: client)
            pairingWindow = window
            window.present(result)
        }
    }

    func relayForm(openLive: Bool) -> RelayForm {
        RelayForm(openLive: openLive, devices: client.snapshot.devices, state: state,
                  calls: RelayForm.Calls(
                    relay: { [client] in await client.setRelay($0, pushSecret: $1) },
                    live: { [client] in await client.setRelayWS($0) }))
    }

    /// The notes behind an enrolment's success ("… is enrolled — note") that
    /// the person has to know: no first commit, files left out as secrets,
    /// GitHub failed, a key git does not ignore. What went as meant is not
    /// said.
    nonisolated static func enrolNote(_ detail: String) -> String {
        detail.components(separatedBy: " — ").dropFirst()
            .filter { note in
                !["git started", "first commit made",
                  "default setup script and merge check written"].contains(note)
                    && !note.hasPrefix("no .gitignore written")
                    && !(note.hasPrefix("private GitHub repository")
                         && note.contains("made and set as origin"))
            }
            .joined(separator: " — ")
    }

    /// The directory chooser, modal so the key monitor's sheet guard sees it.
    func chooseFolderToEnrol() {
        Self.enrolChosenFolder(client: client) { result in
            guard let result, result.ok else { return }
            let note = SettingsActions.enrolNote(result.detail)
            guard !note.isEmpty else { return }
            let alert = NSAlert()
            alert.messageText = "Project added"
            alert.informativeText = note
            alert.runModal()
        }
    }

    /// The one directory chooser, shared by the settings window and the
    /// first-run checklist. A seam rather than an inline `NSOpenPanel` so a
    /// test can stand in a cancel, and so the two surfaces cannot drift in
    /// what they ask.
    static var folderPicker: () -> URL? = {
        let picker = NSOpenPanel()
        picker.canChooseFiles = false
        picker.canChooseDirectories = true
        picker.allowsMultipleSelection = false
        picker.prompt = "Enrol"
        picker.message = "Choose a project folder for Dark Army to watch."
        // The one-click GitHub option, remembered between enrolments.
        let box = NSButton(checkboxWithTitle:
            "Also make a private GitHub repository its origin (nothing is pushed)",
            target: nil, action: nil)
        box.state = UserDefaults.standard.bool(forKey: githubDefaultsKey) ? .on : .off
        box.sizeToFit()
        let holder = NSView(frame: NSRect(x: 0, y: 0,
                                          width: box.frame.width + 24,
                                          height: box.frame.height + 16))
        box.setFrameOrigin(NSPoint(x: 12, y: 8))
        holder.addSubview(box)
        picker.accessoryView = holder
        picker.isAccessoryViewDisclosed = true
        guard picker.runModal() == .OK else { return nil }
        let wanted = box.state == .on
        UserDefaults.standard.set(wanted, forKey: githubDefaultsKey)
        pickerWantsGitHub = wanted
        return picker.url
    }

    /// Whether the last folder chosen in `folderPicker` asked for a private
    /// GitHub repository. Reset by every reader; a test's stand-in picker
    /// leaves it false.
    static var pickerWantsGitHub = false
    static let githubDefaultsKey = "enrolWithPrivateGitHub"
    static let githubWorking = "Making the repository…"

    /// Read and clear `pickerWantsGitHub`.
    static func takePickerGitHub() -> Bool {
        defer { pickerWantsGitHub = false }
        return pickerWantsGitHub
    }

    /// Run the chooser and enrol what it names. `completion` gets `nil` on a
    /// cancel — inert, nothing sent — and the daemon's own `ActionResult`
    /// otherwise, so the calling surface can show a refusal where the person
    /// is looking. No optimistic tick: the checklist's step 1 turns green
    /// only when a later snapshot lists the folder.
    static func enrolChosenFolder(client: DaemonClient,
                                  completion: @escaping (ActionResult?) -> Void) {
        guard let url = folderPicker() else {
            completion(nil)
            return
        }
        let github = takePickerGitHub()
        Task { @MainActor in
            let result = await client.enrollProject(url.path, github: github)
            completion(result)
        }
    }

    // MARK: - The shortcut recorder

    func beginRecordingShortcut() {
        guard !state.recordingShortcut else { return }
        state.recordingShortcut = true
        let holder = ShortcutMonitor()
        shortcutHolder = holder
        holder.token = NSEvent.addLocalMonitorForEvents(
            matching: [.keyDown, .flagsChanged]
        ) { [weak self] event in
            guard let self else { return event }
            if event.type == .flagsChanged {
                guard let flag = DictationKey.modifierFlag[event.keyCode] else {
                    return event
                }
                if event.modifierFlags.contains(flag) {
                    holder.pendingModifier = event.keyCode
                    return nil
                }
                guard holder.pendingModifier == event.keyCode else {
                    return nil
                }
                self.finishShortcutMonitor(holder)
                let label = DictationKey.sidedLabel[event.keyCode]
                    ?? String("key\(event.keyCode)".prefix(8))
                Panel.send(action: "set_dictation_shortcut", value: [
                    "key_code": Int(event.keyCode),
                    "modifiers": Int(flag.rawValue),
                    "label": label,
                ] as [String: Any])
                return nil
            }
            self.finishShortcutMonitor(holder)
            if event.keyCode == 53 { return nil }
            let mods = event.modifierFlags.intersection([.shift, .control,
                                                         .option, .command])
            let label = dictationShortcutLabel(
                keyCode: event.keyCode, modifiers: mods,
                chars: event.charactersIgnoringModifiers ?? "")
            Panel.send(action: "set_dictation_shortcut", value: [
                "key_code": Int(event.keyCode),
                "modifiers": Int(mods.rawValue),
                "label": label,
            ] as [String: Any])
            return nil
        }
    }

    /// Record the talk key. Unlike the dictation recorder it waits for a real
    /// key: a modifier-only press is ignored and a key with no modifier is
    /// refused (`TalkShortcut.accepts`). Escape cancels.
    func beginRecordingTalkShortcut() {
        guard !state.recordingTalkShortcut else { return }
        state.recordingTalkShortcut = true
        let holder = ShortcutMonitor()
        talkHolder = holder
        holder.token = NSEvent.addLocalMonitorForEvents(matching: [.keyDown]) { [weak self] event in
            guard let self else { return event }
            if event.keyCode == 53 {
                self.finishTalkMonitor(holder)
                return nil
            }
            let mods = event.modifierFlags.intersection([.shift, .control, .option, .command])
            guard TalkShortcut.accepts(keyCode: Int(event.keyCode), modifiers: mods.rawValue) else {
                return nil
            }
            self.finishTalkMonitor(holder)
            let label = TalkShortcut.label(
                keyCode: Int(event.keyCode), modifiers: mods.rawValue,
                chars: event.charactersIgnoringModifiers ?? "")
            Panel.send(action: "set_talk_shortcut", value: [
                "key_code": Int(event.keyCode),
                "modifiers": Int(mods.rawValue),
                "label": label,
            ] as [String: Any])
            return nil
        }
    }

    /// Abandon a talk-key capture in flight (the window closing mid-capture).
    func cancelTalkShortcutRecording() {
        guard let holder = talkHolder else {
            state.recordingTalkShortcut = false
            return
        }
        finishTalkMonitor(holder)
    }

    private func finishTalkMonitor(_ holder: ShortcutMonitor) {
        if let token = holder.token {
            NSEvent.removeMonitor(token)
            holder.token = nil
        }
        state.recordingTalkShortcut = false
        talkHolder = nil
    }

    /// Abandon a capture in flight. The one-shot local `NSEvent` monitor
    /// removes itself only on the next key or modifier, so a window closed
    /// mid-capture would otherwise leave it swallowing the next press anywhere
    /// in the panel for the life of the process.
    func cancelShortcutRecording() {
        guard let holder = shortcutHolder else {
            state.recordingShortcut = false
            return
        }
        finishShortcutMonitor(holder)
    }

    private func finishShortcutMonitor(_ holder: ShortcutMonitor) {
        if let token = holder.token {
            NSEvent.removeMonitor(token)
            holder.token = nil
        }
        holder.pendingModifier = nil
        state.recordingShortcut = false
        shortcutHolder = nil
    }
}

/// Holds the one-shot `NSEvent` monitor so the callback can remove it.
private final class ShortcutMonitor {
    var token: Any?
    var pendingModifier: UInt16?
}

private func dictationShortcutLabel(keyCode: UInt16,
                                    modifiers: NSEvent.ModifierFlags,
                                    chars: String) -> String {
    var parts = ""
    if modifiers.contains(.control) { parts += "⌃" }
    if modifiers.contains(.option) { parts += "⌥" }
    if modifiers.contains(.shift) { parts += "⇧" }
    if modifiers.contains(.command) { parts += "⌘" }
    let letter = chars.uppercased().filter { $0.isLetter || $0.isNumber }
    if let first = letter.first {
        parts.append(first)
    }
    if parts.isEmpty {
        parts = "key\(keyCode)"
    }
    return String(parts.prefix(8))
}

/// Puts the desk key on the clipboard the way a password manager does: the
/// string, plus the `org.nspasteboard` markers that tell clipboard-history
/// managers to skip it (concealed) and not to keep it (transient), and a
/// clear after `clearAfter` seconds unless something else has been copied
/// since. The markers are a convention those apps honour, not a lock.
@MainActor
enum DeskTokenClipboard {
    static let concealed = NSPasteboard.PasteboardType("org.nspasteboard.ConcealedType")
    static let transient = NSPasteboard.PasteboardType("org.nspasteboard.TransientType")
    /// Seconds the key stays on the clipboard.
    static let clearAfter: TimeInterval = 60

    /// Every type the copy declares, the plain string first so a paste works.
    static var types: [NSPasteboard.PasteboardType] { [.string, concealed, transient] }

    static func copy(_ token: String, to board: NSPasteboard = .general) {
        board.declareTypes(types, owner: nil)
        board.setString(token, forType: .string)
        board.setString(token, forType: concealed)
        board.setString("", forType: transient)
        let stamp = board.changeCount
        DispatchQueue.main.asyncAfter(deadline: .now() + clearAfter) {
            clearIfUnchanged(board, since: stamp)
        }
    }

    /// Clears the board only if nothing was copied since `stamp`.
    @discardableResult
    static func clearIfUnchanged(_ board: NSPasteboard, since stamp: Int) -> Bool {
        guard board.changeCount == stamp else { return false }
        board.clearContents()
        return true
    }
}
