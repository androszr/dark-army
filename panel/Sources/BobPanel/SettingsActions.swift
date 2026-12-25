import AppKit
import SwiftUI

/// The settings window's scratch: the search query, the optimistic switch
/// overlay, the armed confirmations and whether a dictation shortcut capture is
/// in flight. One slot per armed verb, for `BoardState`'s stated reason: a
/// shared slot would let arming one row silently re-aim another's confirmation.
@MainActor
final class SettingsWindowState: ObservableObject {
    @Published var query = "" {
        didSet { reportSection() }
    }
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
    @Published var unenrolArmed: String?
    /// What the last "Make a private GitHub repository" press said, by root.
    @Published var githubNotes: [String: String] = [:]
    @Published var unpairArmed: String?
    @Published var awayOffArmed: String?
    @Published var packArmed: String?
    @Published var stopSyncArmed: String?
    /// The kill switch's arming slot. Its own, for the reason every other
    /// armed verb has one: a shared slot would let arming one row aim
    /// another's confirmation — and this is the row where that matters most.
    @Published var killArmed = false
    /// Copy desk key's arming slot — its own, `killArmed`'s reason.
    @Published var deskTokenArmed = false
    /// Temporary folders: the last readout, whether a measure or a press is
    /// in flight, the Free button's own arming slot (`killArmed`'s reason)
    /// and what the last press did, in words.
    @Published var scratchSpace: ScratchSpaceReport?
    @Published var scratchMeasuring = false
    @Published var scratchFreeing = false
    @Published var scratchFreeArmed = false
    /// Restore settings from the last-good copy: the stamp of the copy the
    /// first press armed. Its own slot, `killArmed`'s reason.
    @Published var restoreSettingsArmed: String?
    @Published var scratchFreeNote = ""
    /// Pilot lessons: the last report, the editor's draft (the text a person is
    /// typing), whether a read or a press is in flight, the daemon's words after
    /// a press, and the version row opened to read.
    @Published var pilotLessons: PilotLessonsReport?
    @Published var pilotLessonsDraft = ""
    @Published var pilotLessonsBusy = false
    @Published var pilotLessonsLine = ""
    @Published var pilotLessonsShown: Int?
    /// The account whose Remove is armed — its own slot, `killArmed`'s reason.
    @Published var removeAccountArmed: String?
    /// "Hand off running sessions now", armed then confirmed.
    @Published var handoffNowArmed = false
    @Published var designSystemOpen = false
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
        didSet { reportSection() }
    }
    /// The project the Projects page shows; nil means the first enrolled one.
    @Published var selectedProjectRoot: String?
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
        query = ""
    }

    /// Product analytics: the page the window shows — a section, or the
    /// search results while a query stands (`PanelUsage`).
    private func reportSection() {
        PanelUsage.shared.settingsSection(isSearching ? "search" : section.rawValue)
    }

    /// Open the section a search hit lives in, on its project where it names
    /// one, and mark the row so the page scrolls to it and flashes it. A hit
    /// in the sidebar's foot keeps the current section.
    func jump(to hit: SettingsSearch.Hit) {
        PanelUsage.shared.stampSettings(.search)
        if let target = hit.section { section = target }
        if let root = hit.projectRoot { selectedProjectRoot = root }
        query = ""
        let mark = hit.entry.id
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
        case clearedQuery
        case close
    }

    /// The Escape ladder: a non-empty query is emptied first; an empty one asks
    /// the window to close.
    @discardableResult
    func escape() -> EscapeOutcome {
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
/// and relay window controllers, and the arm-then-confirm verbs. Everything
/// crossing to the menu-bar app is `Panel.send` on stdout; everything crossing
/// to the daemon is `client`'s own loopback verbs. Nothing here writes a
/// preference itself.
@MainActor
final class SettingsActions {
    let client: DaemonClient
    let state: SettingsWindowState
    private var pairingWindow: PairingWindowController?
    private var relayWindow: RelaySheetController?
    private var shortcutHolder: ShortcutMonitor?
    private var talkHolder: ShortcutMonitor?

    init(client: DaemonClient, state: SettingsWindowState) {
        self.client = client
        self.state = state
    }

    /// Whether a dictation shortcut capture is in flight — the test seam for
    /// `cancelShortcutRecording()`.
    var recordingShortcut: Bool { state.recordingShortcut }

    /// Presents the knowledge window for an enrolled root. Owned by the app
    /// delegate so hide/close force-close it with card/settings/pairing.
    var onKnowledge: ((String) -> Void)?

    /// Presents the Hard rules window on one enrolled root
    /// (`HardRulesWindow.swift`); owned by the app delegate for the same
    /// reason `onKnowledge` is.
    var onHardRules: ((String, String) -> Void)?

    /// Presents the Checks window on one enrolled project's manual checks.
    /// Owned by the app delegate for the same reason `onKnowledge` is.
    var onManualChecks: ((String) -> Void)?

    /// Presents the access-log window. Owned by the app delegate for the
    /// same reason `onKnowledge` is.
    var onAccessLog: (() -> Void)?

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
            unenrolArmed: state.unenrolArmed,
            unpairArmed: state.unpairArmed,
            awayOffArmed: state.awayOffArmed,
            packArmed: state.packArmed,
            stopSyncArmed: state.stopSyncArmed,
            killArmed: state.killArmed,
            deskTokenArmed: state.deskTokenArmed,
            removeAccountArmed: state.removeAccountArmed,
            handoffNowArmed: state.handoffNowArmed,
            agentModels: client.context.settings.agentModels,
            security: client.snapshot.security,
            maintenance: client.snapshot.maintenance,
            epicRegroup: client.snapshot.board.epicRegroup,
            scratchSpace: state.scratchSpace,
            scratchMeasuring: state.scratchMeasuring,
            scratchFreeing: state.scratchFreeing,
            scratchFreeArmed: state.scratchFreeArmed,
            scratchFreeNote: state.scratchFreeNote,
            restoreSettingsArmed: state.restoreSettingsArmed,
            recordingTalkShortcut: state.recordingTalkShortcut,
            talkConsent: state.talkConsent,
            talkClash: client.context.settings.talkEnabled
                && TalkShortcut.clashesNow(combo: client.context.settings.talkShortcut),
            talkRegistrationRefusal: client.context.settings.talkEnabled
                ? TalkHotKey.shared.registrationRefusal : "",
            githubNotes: state.githubNotes,
            localModels: client.snapshot.board.localModels,
            parallelChoices: client.snapshot.board.parallelChoices,
            routerModels: client.snapshot.board.routerModels,
            missionLocal: client.snapshot.mission.localOffer,
            modelRouter: client.snapshot.modelRouter,
            localSplit: client.snapshot.localSplit)
    }

    // MARK: - Pilot lessons

    /// Read the page. When `keepDraft` is false (the page appearing, or after
    /// a landed Save or Restore) the draft takes the daemon's text.
    func loadPilotLessons(keepDraft: Bool = false) {
        guard !state.pilotLessonsBusy else { return }
        state.pilotLessonsBusy = true
        Task { @MainActor in
            let report = await client.pilotLessons()
            if let report {
                state.pilotLessons = report
                if !keepDraft { state.pilotLessonsDraft = report.text }
            } else if state.pilotLessons == nil {
                state.pilotLessonsLine = "Dark Army did not answer."
            }
            state.pilotLessonsBusy = false
        }
    }

    func savePilotLessons() {
        guard let loaded = state.pilotLessons, !state.pilotLessonsBusy,
              PilotLessonsRules.canSave(draft: state.pilotLessonsDraft,
                                        loaded: loaded.text, busy: false,
                                        limit: loaded.limit)
        else { return }
        state.pilotLessonsBusy = true
        let text = state.pilotLessonsDraft
        Task { @MainActor in
            let result = await client.savePilotLessons(text: text, basedOn: loaded.version)
            finishPilotLessonsPress(result, saved: "Saved.")
        }
    }

    func restorePilotLessons(version: Int) {
        guard let loaded = state.pilotLessons, !state.pilotLessonsBusy else { return }
        state.pilotLessonsBusy = true
        Task { @MainActor in
            let result = await client.restorePilotLessons(
                version: version, basedOn: loaded.version)
            finishPilotLessonsPress(
                result, saved: "Restored version \(version) as a new version.")
        }
    }

    private func finishPilotLessonsPress(_ result: PilotLessonsResult, saved: String) {
        state.pilotLessonsLine = result.ok ? saved : result.detail
        state.pilotLessonsBusy = false
        // Re-read after every press; the draft takes the new text only when
        // the press landed, so a refused Save never loses what was typed.
        loadPilotLessons(keepDraft: !result.ok)
    }

    func togglePilotLessonsVersion(_ version: Int) {
        state.pilotLessonsShown = state.pilotLessonsShown == version ? nil : version
    }

    // MARK: - Temporary folders

    /// Read the scratch-space report off the daemon. Only on request — the
    /// Advanced page being shown, or Measure again — never on a timer, and not
    /// while a measure or a press is already in flight. A new figure that moves
    /// `freeableBytes` disarms Free, so the armed label never names a stale amount.
    func measureScratchSpace(fresh: Bool) {
        guard !state.scratchMeasuring, !state.scratchFreeing else { return }
        state.scratchMeasuring = true
        Task { @MainActor in
            let report = await client.scratchSpaceReport(fresh: fresh)
            if let report {
                if ScratchSpaceRules.disarmsOnNewReport(old: state.scratchSpace, new: report) {
                    state.scratchFreeArmed = false
                }
                state.scratchSpace = report
            }
            state.scratchFreeNote = ScratchSpaceRules.noteAfterMeasure(
                state.scratchFreeNote, succeeded: report != nil)
            state.scratchMeasuring = false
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

    func sendToggle(action: String, wanted: Bool) {
        PanelUsage.shared.settingChanged(action, control: .toggle, on: wanted)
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
        PanelUsage.shared.settingChanged(action, control: .pick)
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

    /// Press one row by its id, as the person's click on it would: the
    /// Chief Agent hand-off's Settings press (`SettingsPressWatcher`). A
    /// switch goes to `wanted` when given, else flips; a row that arms
    /// first arms, and a second press fires it. False when no row has that
    /// id or the row has nothing to press.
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
        switch row.kind {
        case .toggle(let action, let isOn):
            sendToggle(action: action,
                       wanted: wanted ?? !toggleIsOn(action: action, model: isOn))
        case .pick(let action, let value, _):
            sendPick(action: action, value: value)
        case .send(let action, let value):
            sendAction(action: action, value: value)
        case .custom(let custom):
            handleCustom(custom)
        case .submenu, .info, .divider:
            return false
        }
        return true
    }

    func handleCustom(_ action: SettingsRow.CustomAction) {
        // One slot per armed verb: any press but Free's own disarms Free.
        if action != .freeScratch { state.scratchFreeArmed = false }
        if case .restoreSettings = action {} else { state.restoreSettingsArmed = nil }
        switch action {
        case .killSwitch:
            state.deskTokenArmed = false
            state.removeAccountArmed = nil
            state.unenrolArmed = nil
            state.unpairArmed = nil
            state.awayOffArmed = nil
            state.packArmed = nil
            state.stopSyncArmed = nil
            if state.killArmed {
                state.killArmed = false
                // The menu-bar app owns every process here, this one included,
                // so the verb crosses on stdout like Quit does. Nothing is
                // sent back: the surface this reply would land on is one of
                // the things being stopped.
                Panel.send(action: "kill_all")
            } else {
                state.killArmed = true
            }
        case .enrolFolder:
            state.killArmed = false
            state.deskTokenArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            chooseFolderToEnrol()
        case .recordShortcut:
            state.killArmed = false
            state.deskTokenArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            beginRecordingShortcut()
        case .recordTalkShortcut:
            state.killArmed = false
            state.deskTokenArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            beginRecordingTalkShortcut()
        case .openPrivacySettings:
            if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone") {
                NSWorkspace.shared.open(url)
            }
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
            state.killArmed = false
            state.deskTokenArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            if state.unenrolArmed == root {
                state.unenrolArmed = nil
                Task { _ = await client.unenrollProject(root) }
            } else {
                state.unenrolArmed = root
            }
        case .pairDevice:
            state.killArmed = false
            state.deskTokenArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            presentPairing()
        case .relayAddress:
            state.killArmed = false
            state.deskTokenArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            presentRelaySheet()
        case .unpair(let deviceId):
            state.killArmed = false
            state.deskTokenArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            if state.unpairArmed == deviceId {
                state.unpairArmed = nil
                Task { _ = await client.unpairDevice(deviceId) }
            } else {
                state.unpairArmed = deviceId
            }
        case .awayDays(let deviceId, let days):
            state.killArmed = false
            state.deskTokenArmed = false
            // Granting is not destructive, so it fires on the first press —
            // and it disarms any half-pressed End, which the person has
            // plainly changed their mind about.
            state.packArmed = nil
            state.stopSyncArmed = nil
            state.awayOffArmed = nil
            Task { _ = await client.setAwayDays(deviceId, days: days) }
        case .lockScreenActions(let deviceId, let enabled):
            state.killArmed = false
            state.deskTokenArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            state.awayOffArmed = nil
            // A consent switch, not a destruction: it fires on the first
            // press, and the info line above the row says where it stands.
            Task { _ = await client.setLockScreenActions(deviceId, enabled: enabled) }
        case .botAccess(let deviceId, let side, let mode):
            state.killArmed = false
            state.deskTokenArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            state.awayOffArmed = nil
            // First press, Off included: the person asked for Off to bite
            // at once, and on again is one press away. The info line above
            // the run says which position is in force.
            Task {
                let result = await client.setBotAccess(deviceId, side: side, mode: mode)
                if let words = SettingsMenuModel.botAccessRefusal(result) {
                    let alert = NSAlert()
                    alert.messageText = "Could not change the bot's access"
                    alert.informativeText = words
                    alert.alertStyle = .warning
                    alert.runModal()
                }
            }
        case .awayOff(let deviceId):
            state.killArmed = false
            state.deskTokenArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            if state.awayOffArmed == deviceId {
                state.awayOffArmed = nil
                Task { _ = await client.setAwayDays(deviceId, days: 0) }
            } else {
                state.awayOffArmed = deviceId
            }
        case .installPack(let root, let profile):
            state.killArmed = false
            state.deskTokenArmed = false
            state.unenrolArmed = nil
            state.unpairArmed = nil
            state.awayOffArmed = nil
            state.stopSyncArmed = nil
            let key = "\(root)|\(profile)"
            if state.packArmed == key {
                state.packArmed = nil
                Panel.send(action: "install_agent_pack",
                           value: ["root": root, "profile": profile])
            } else {
                state.packArmed = key
            }
        case .stopPackSync(let root):
            state.killArmed = false
            state.deskTokenArmed = false
            state.unenrolArmed = nil
            state.unpairArmed = nil
            state.awayOffArmed = nil
            state.packArmed = nil
            if state.stopSyncArmed == root {
                state.stopSyncArmed = nil
                Panel.send(action: "stop_agent_pack_sync", value: root)
            } else {
                state.stopSyncArmed = root
            }
        case .knowledge(let root):
            state.killArmed = false
            state.deskTokenArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            onKnowledge?(root)
        case .hardRules(let root, let via):
            state.killArmed = false
            state.deskTokenArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            onHardRules?(root, via)
        case .manualChecks(let root):
            state.killArmed = false
            state.deskTokenArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            onManualChecks?(root)
        case .deployRemote(let root, let current):
            state.killArmed = false
            state.deskTokenArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            let alert = NSAlert()
            alert.messageText = "Deploy remote"
            alert.informativeText = "A git remote name such as origin, or its URL. "
                + "It must be one of this project's git remotes. Leave it empty "
                + "to push to the branch's own upstream."
            let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 340, height: 24))
            field.stringValue = current
            field.placeholderString = "origin"
            alert.accessoryView = field
            alert.addButton(withTitle: "Save")
            alert.addButton(withTitle: "Cancel")
            alert.window.initialFirstResponder = field
            if alert.runModal() == .alertFirstButtonReturn {
                let typed = field.stringValue.trimmingCharacters(
                    in: .whitespacesAndNewlines)
                if let why = DeployRemoteSetting.problem(typed) {
                    // Said here, not dropped in silence by the app.
                    let refused = NSAlert()
                    refused.messageText = "Deploy remote not saved"
                    refused.informativeText = why
                    refused.runModal()
                    return
                }
                Panel.send(action: "set_deploy_remote_root",
                           value: ["root": root, "remote": typed])
            }
        case .routerModels(let current):
            state.killArmed = false
            state.deskTokenArmed = false
            let alert = NSAlert()
            alert.messageText = "Model names"
            alert.informativeText = "Model names to offer when the router "
                + "lists none, separated by commas or new lines, exactly as "
                + "the router shows them."
            let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 340, height: 24))
            field.stringValue = current
            field.placeholderString = "provider/model"
            alert.accessoryView = field
            alert.addButton(withTitle: "Save")
            alert.addButton(withTitle: "Cancel")
            alert.window.initialFirstResponder = field
            if alert.runModal() == .alertFirstButtonReturn {
                Panel.send(action: "set_model_router_models",
                           value: field.stringValue)
            }
        case .routerKey:
            state.killArmed = false
            state.deskTokenArmed = false
            let alert = NSAlert()
            alert.messageText = "Model router client key"
            alert.informativeText = "Only if the router asks for one. It is "
                + "kept in a file only you can read and handed to agents "
                + "through that file; it is never shown again."
            let field = NSSecureTextField(frame: NSRect(x: 0, y: 0, width: 340, height: 24))
            alert.accessoryView = field
            alert.addButton(withTitle: "Save")
            alert.addButton(withTitle: "Cancel")
            alert.window.initialFirstResponder = field
            if alert.runModal() == .alertFirstButtonReturn {
                let typed = field.stringValue.trimmingCharacters(
                    in: .whitespacesAndNewlines)
                if !typed.isEmpty {
                    // The value rides the stdout pipe only; nothing logs or
                    // tracks it.
                    Panel.send(action: "set_model_router_key", value: typed)
                }
            }
        case .accessLog:
            state.killArmed = false
            state.deskTokenArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            onAccessLog?()
        case .newLook:
            state.killArmed = false
            state.deskTokenArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            PanelUsage.shared.settingChanged("open_new_look", control: .action)
            onNewLook?()
        case .designSystem:
            state.designSystemOpen = true
        case .addAccount:
            state.killArmed = false
            state.deskTokenArmed = false
            state.removeAccountArmed = nil
            if let request = Self.accountRequest() {
                Panel.send(action: "add_launch_account", value: request)
            }
        case .removeAccount(let id):
            state.killArmed = false
            state.deskTokenArmed = false
            if state.removeAccountArmed == id {
                state.removeAccountArmed = nil
                Panel.send(action: "remove_launch_account", value: id)
            } else {
                state.removeAccountArmed = id
            }
        case .repairAccount(let id):
            state.removeAccountArmed = nil
            Panel.send(action: "repair_launch_account", value: id)
        case .accountLogin(let id):
            state.removeAccountArmed = nil
            Panel.send(action: "open_account_login", value: id)
        case .accountHandoffNow:
            state.killArmed = false
            state.deskTokenArmed = false
            state.removeAccountArmed = nil
            if state.handoffNowArmed {
                state.handoffNowArmed = false
                Panel.send(action: "account_handoff_now")
            } else {
                state.handoffNowArmed = true
            }
        case .measureScratch:
            measureScratchSpace(fresh: true)
        case .freeScratch:
            state.killArmed = false
            state.deskTokenArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            guard !state.scratchFreeing, !state.scratchMeasuring else { return }
            if state.scratchFreeArmed {
                state.scratchFreeArmed = false
                freeScratchSpace()
            } else {
                state.scratchFreeArmed = true
            }
        case .restoreSettings(let stamp):
            state.killArmed = false
            state.deskTokenArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            if state.restoreSettingsArmed == stamp {
                state.restoreSettingsArmed = nil
                Panel.send(action: "restore_preferences", value: ["stamp": stamp])
            } else {
                state.restoreSettingsArmed = stamp
            }
        case .copyDeskToken:
            state.killArmed = false
            state.packArmed = nil
            state.stopSyncArmed = nil
            if state.deskTokenArmed {
                state.deskTokenArmed = false
                let token = client.context.deskToken
                // Never an empty clipboard: the row is drawn only while the
                // panel holds a key, and a push could not have emptied it.
                guard !token.isEmpty else { return }
                DeskTokenClipboard.copy(token)
            } else {
                state.deskTokenArmed = true
            }
        }
    }

    // MARK: - Another Claude account

    /// What the confirmation says before anything is written.
    static let accountConfirmation =
        "Dark Army will make a new folder for it in your home folder — or use "
        + "the one you chose — and write its live updates, status line and "
        + "session channel into that folder's settings, keeping a copy of "
        + "anything already there. Then a Terminal window opens for you to "
        + "sign in. Dark Army never sees your sign-in."

    /// The add dialog: a name and where the folder comes from, the folder
    /// chooser when it is one the person has, then the confirmation. Nil on
    /// any cancel — nothing is sent. `{label}` or `{label, folder}`.
    static func accountRequest() -> [String: String]? {
        let alert = NSAlert()
        alert.messageText = "Add a Claude account"
        alert.informativeText = "A short name for it, such as Work. Dark Army "
            + "keeps a separate folder for each account; you sign in there yourself."
        let stack = NSStackView(frame: NSRect(x: 0, y: 0, width: 340, height: 56))
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 8
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 340, height: 24))
        field.placeholderString = "Work"
        let where_ = NSPopUpButton(frame: NSRect(x: 0, y: 0, width: 340, height: 24),
                                   pullsDown: false)
        where_.addItems(withTitles: ["Make a new folder for it",
                                     "Use a folder I already have…"])
        stack.addArrangedSubview(field)
        stack.addArrangedSubview(where_)
        field.widthAnchor.constraint(equalToConstant: 340).isActive = true
        alert.accessoryView = stack
        alert.addButton(withTitle: "Continue")
        alert.addButton(withTitle: "Cancel")
        alert.window.initialFirstResponder = field
        guard alert.runModal() == .alertFirstButtonReturn else { return nil }
        let label = field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !label.isEmpty else { return nil }
        var request = ["label": label]
        if where_.indexOfSelectedItem == 1 {
            let picker = NSOpenPanel()
            picker.canChooseFiles = false
            picker.canChooseDirectories = true
            picker.allowsMultipleSelection = false
            picker.showsHiddenFiles = true
            picker.prompt = "Use"
            picker.message = "Choose the folder this Claude account keeps its settings in."
            guard picker.runModal() == .OK, let url = picker.url else { return nil }
            request["folder"] = url.path
        }
        let confirm = NSAlert()
        confirm.messageText = "Set up \(label)?"
        confirm.informativeText = accountConfirmation
        confirm.addButton(withTitle: "Set up")
        confirm.addButton(withTitle: "Cancel")
        guard confirm.runModal() == .alertFirstButtonReturn else { return nil }
        return request
    }

    // MARK: - Other windows

    /// `allowTyped` arms the daemon's plain (typed-address) pair branch for
    /// this one pairing; the window's tick restarts through here, and the
    /// existing window-reuse path swaps in the fresh code either way.
    func presentPairing(allowTyped: Bool = false) {
        Task {
            let result = await client.beginPairing(allowTyped: allowTyped)
            if !result.ok {
                let alert = NSAlert()
                alert.messageText = "Could not start pairing"
                alert.informativeText = result.detail.isEmpty
                    ? "Phone access is not listening." : result.detail
                alert.alertStyle = .warning
                alert.runModal()
                return
            }
            if pairingWindow == nil {
                pairingWindow = PairingWindowController(client: client)
            }
            pairingWindow?.present(result, onRestart: { [weak self] on in
                self?.presentPairing(allowTyped: on)
            })
        }
    }

    func presentRelaySheet() {
        if relayWindow == nil {
            relayWindow = RelaySheetController(client: client)
        }
        relayWindow?.present()
    }

    /// The directory chooser, modal so the key monitor's sheet guard sees it.
    func chooseFolderToEnrol() {
        Self.enrolChosenFolder(client: client) { _ in }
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
