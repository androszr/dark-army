import Foundation

/// The menu bar's context push, decoded — every preference the `⋯` menu
/// draws. Nested in `DaemonClient` (via extension) so the names every
/// caller uses — `DaemonClient.PanelContext`, `DaemonClient.Settings` —
/// are unchanged by the move out of `API.swift`.
extension DaemonClient {
    struct PanelContext {
        var build = ""
        var buildStale = false
        var grokPercent: Double?
        var grokResetsAt: Double?
        var canRebuild = false
        /// What the rebuild actually does, in the menu bar's words: it installs
        /// to /Applications from an installed copy and only fills host/dist from
        /// a checkout, and the button must not promise the wrong one.
        var rebuildLabel = "Rebuild & Reload"
        /// How the last rebuild ended (`"failed"` or empty) and the tail of
        /// its error, for the window's Rebuild button; and when the running
        /// one began. Pushed by the menu bar, never derived here.
        var rebuildOutcome = ""
        var rebuildError = ""
        var rebuildStartedAt: Double?
        /// The loopback door's desk token, handed over on the menu bar's
        /// context push — this pipe and nowhere else, never a file, the
        /// environment or an argv (`docs/transport-contract.md`, *The
        /// loopback door has two tokens*). Empty until the first push; every
        /// panel write sends it as `X-Bob-Token`.
        var deskToken: String = ""
        /// Why the daemon's port is somebody else's (another account's Dark
        /// Army), or empty. Non-empty, the panel connects to nothing.
        var apiBlocked: String = ""
        /// The menu bar is one from before the desk token: its pushes carry no
        /// such key, so no token is coming.
        var olderApp = false
        /// The email each Claude account signed in with, keyed by account id
        /// (`"main"` for Main), for the usage chips' hover. Pushed on this
        /// pipe only — the API never carries an email — and empty with one
        /// account or the switch off.
        var accountEmails: [String: String] = [:]
        /// Every preference, pushed by the menu bar.
        ///
        /// The panel is the only surface now, so it is also the only place these
        /// can be read or set — the dropdown that used to hold them is gone. It
        /// never guesses: a switch shows what the menu bar last said, and a flip
        /// sends the wanted state and waits for the answer, so a refusal (macOS
        /// blocking banners, launchd declining) corrects the switch rather than
        /// leaving it lying about the state of the app.
        var settings = Settings()
        /// The status item's frame in screen coordinates (origin bottom-left),
        /// from the menu bar's context push: where the talk pill and bubble
        /// hang. Nil until a push carries one; the panel keeps the last.
        var statusAnchor: CGRect?
    }

    struct Settings {
        var notificationSound = true
        var notificationBanners = true
        /// Whether a raised banner also buzzes the paired phone. True by
        /// default like the banners themselves — the switch is a mute, and
        /// the buzz is inert until away access and a registered phone exist.
        var phonePush = true
        /// Dark Army's channel — the only route that reaches *into* a session, and
        /// the one switch here that cannot change anything already on screen:
        /// a channel is a launch flag, so turning it on hands over a command.
        var channelEnabled = false
        var channelCommand = ""
        /// Whether a reply is typed onto the session's own input line in its
        /// hosted terminal first, with the channel as the fallback — so a
        /// session need not be started with the channel command to be
        /// answered. The daemon publishes the outcome per row as `reply_via`.
        var typedReply = false
        /// Whether Dark Army types `/compact` at a session that has filled up instead
        /// of raising a banner about it. Only ever reaches a session whose
        /// terminal Dark Army hosts; otherwise the banner fires.
        var autoCompact = true
        /// Whether Dark Army types `continue` at a session stopped by its
        /// usage limit once the window has reset. Same reach as the compact.
        var limitResume = true
        /// Whether the Chief Agent may rebuild and restart Dark Army once
        /// meaningful work is merged. On unless the daemon says otherwise.
        var chiefRebuilds = true
        /// Whether a Lead may plan, make and commit a small change on main
        /// in one run. Off unless the daemon says otherwise.
        var fastTrack = false
        /// Whether the Delivery Agent may put its own checked repairs on main.
        /// Off unless the daemon says otherwise.
        var factoryFixes = false
        /// Whether a deploy repairs a red test and pushes without asking.
        var deployRepairs = false
        /// The repo-economy switches: learned command facts, the stuck-turn
        /// watch and unused-tool-server suggestions are on; the nudge, which
        /// sends a session a message, is off until the person turns it on.
        /// Defaults match when a key is absent; the keys are never renamed.
        var repoFactsEnabled = true
        var stuckTurnEnabled = true
        var toolSuggestionsEnabled = true
        var stuckNudgeEnabled = false
        /// Scheduled maintenance (docs/maintenance-runs.md): the master switch
        /// is off until the person turns it on, one switch per chore, and the
        /// night window's start hour (00 to 06). Defaults match
        /// `preferences.DEFAULTS`.
        var maintenanceEnabled = false
        var maintenanceHour = 3
        var maintenanceDocs = true
        var maintenanceSweep = true
        /// Crew check: off even under the master switch (it spends more).
        var maintenanceCrew = false
        var maintenanceFullTests = false
        /// Whether Dark Army may start a session from a board card at all. The one
        /// switch here that removes a capability rather than changing what an
        /// existing one does — with it off, Start is absent from every card.
        var boardDispatch = true
        var boardAutostart = true
        /// Group new cards into epics automatically; "Regroup now" works either way.
        var boardEpics = true
        /// How many agents may work at once in one project. The menu ticks
        /// this row; the daemon clamps what it is told, so a stored figure
        /// outside the daemon's range simply fails to match any row rather than drawing a
        /// tick beside a number Dark Army is not obeying.
        var boardParallel = 1
        /// The load ceiling, percent of this Mac (`fleet_load.py`): while
        /// Dark Army's processes use at least this much CPU or memory, no
        /// further card starts while one runs. 0 is off; an older menu bar
        /// omits the key and the row draws the default, 50.
        var boardLoadCeiling = 50
        /// How many times a deploy re-runs a GitHub run no runner picked up
        /// (`deploys.rerun_rule`), 0 to 3; 0 is off. An older menu bar
        /// omits the key and the row draws the default, 2.
        var deployCiReruns = 2
        /// How many big test runs may go side by side on this Mac, 1 or 2
        /// (`tools/suite_lock.py`). An older menu bar omits the key and the
        /// row draws the default, 2.
        var suiteParallel = 2
        /// The battery level the paired phone is buzzed at, once per
        /// discharge. 0 is off; an older menu bar omits the key and the row
        /// draws Off.
        var batteryBuzzPercent = 0
        /// Settings → Pipeline → Default assistant (`default_tool`). An older
        /// menu bar omits the key and the row draws Claude.
        var defaultTool = "claude"
        /// Settings → Pipeline → Dark Army's helpers run on
        /// (`helpers_local_model`): `""` is Claude, else a local choice. An
        /// older menu bar omits the key and the row draws Claude.
        var helpersLocalModel = ""
        /// Settings → Pipeline → Lead Agents may run on the local model
        /// (`mission_local_enabled`) and its chosen model
        /// (`mission_local_model`, `""` is the daemon's suggestion). An
        /// older menu bar omits both: off, unpicked.
        var missionLocalEnabled = false
        var missionLocalModel = ""
        /// Settings ▸ Models ▸ Model router (`model_router_enabled`,
        /// `model_router_models`, `model_router_key_set`): the switch, the
        /// names typed when the router lists none, and whether a client key
        /// file exists (never the key). An older menu bar omits them: off,
        /// none, no key.
        var modelRouterEnabled = false
        var modelRouterModels: [String] = []
        var modelRouterKeySet = false
        /// Settings ▸ Models ▸ Local models ▸ Send some work to the local model
        /// (`local_split_mode`: `off`, `background`, `helpers`) and the
        /// model it runs on (`local_split_model`, `""` is the default). An
        /// older menu bar omits them: off, default.
        var localSplitMode = "off"
        var localSplitModel = ""
        /// The panel's size as a percent of the design (100/125/150/175).
        /// Stored raw and resolved at every read, for `boardParallel`'s
        /// stated reason (one bound, not two that can drift). An unknown
        /// value draws at 100%.
        var panelScale = PanelScale.defaultPercent
        /// The Matrix-style cyber cursor in the hosted terminal. On by
        /// default and when the key is absent (an older menu bar never sends
        /// it); the key is never renamed.
        var cyberCursor = true
        /// The opaque look from before Liquid Glass. Off by default and when
        /// the key is absent; the key is never renamed.
        var classicLook = false
        /// *Always dark* for the new look (`always_dark`): off by default and
        /// when the key is absent; the key is never renamed. Only the New
        /// look window reads it until the screens change.
        var alwaysDark = false
        /// *Share anonymous usage analytics* (`docs/analytics.md`).
        var analyticsEnabled = true
        /// The daily analytics review (`analytics_review_enabled`): on unless
        /// the Mac says otherwise.
        var analyticsReviewEnabled = true
        /// Whether hosted terminals draw as a chat (`CommChat`). On by
        /// default and when the key is absent (an older menu bar never sends
        /// it); the key is never renamed.
        var commChat = true
        /// Whether the board draws one line per card (`BoardRowDensity`).
        /// On by default and when the key is absent (an older menu bar
        /// never sends it); the key is never renamed.
        var boardCompact = false
        /// Whether Prep and Backlog are drawn in epic boxes
        /// (`board_show_epics`). On by default and when the key is absent.
        var boardShowEpics = true
        /// How the cards stand inside each column (`board_sort`, a
        /// `BoardSort` name) and whether that is turned round.
        var boardSort = "score"
        var boardSortTurned = false
        /// Whether the phone's Magpie tile works (`magpie_enabled`). On by
        /// default and when the key is absent; the key is never renamed.
        var magpieEnabled = true
        /// Whether the daemon last found Magpie on this Mac
        /// (`magpie_installed`); nil before its first look or from an older
        /// menu bar, and the row then draws no verdict.
        var magpieInstalled: Bool? = nil
        /// Whether a card arriving in Done disposes the assistant's terminal
        /// tab. False by default — a pre-upgrade daemon omits the key
        /// entirely, and the toggle must render off rather than blank the
        /// menu.
        var boardCloseTerminal = false
        /// Whether a started card runs on a terminal Dark Army itself owns rather
        /// than in Terminal.app. False by default: an older
        /// menu bar omits the key, and the toggle must render off rather
        /// than blank the menu.
        var boardOwnTerminal = false
        /// Where a started card opens: "own" or "terminal". Empty or an
        /// old "editor" means Dark Army's own terminal — `effectiveBoardLauncher`.
        var boardLauncher = ""
        var effectiveBoardLauncher: String {
            return boardLauncher == "terminal" ? "terminal" : "own"
        }
        /// The recorded dictation hotkey's drawing label. Empty means none
        /// has been recorded, so Dictate is absent.
        var dictationShortcutLabel = ""
        /// Hold-to-talk to Lead Agents from any app. Off until a person
        /// turns it on; the key defaults to Control-Option-Space. Not the
        /// dictation shortcut above — that one is MacWhisper's.
        var talkEnabled = false
        /// Whether the global talk key goes to the Chief Agent (default) or
        /// to Lead Agents (`talk_to_chief`; absent from an older Mac = on).
        var talkToChief = true
        var talkShortcut = TalkShortcut.Combo.standard
        /// Live Accessibility grant for the menu-bar process, which is the
        /// bundle that posts the key. Read on every context push, not latched.
        var accessibilityTrusted = false
        /// Whether `/Applications/MacWhisper.app` is on disk.
        var macwhisperInstalled = false
        var hooksInstalled = false
        /// Whether the phone listener is up. Off by default — an older menu
        /// bar omitting the key must render the toggle off, never open a LAN
        /// door the daemon is not actually listening on.
        var lanAccess = false
        /// Whether the phone's away path is on — the relay connector. Its
        /// own key beside `lanAccess`, deliberately: new reach, new consent.
        var remoteAccess = false
        /// Whether the away link's socket lane is on — a trial switch beside
        /// `remoteAccess`, inert without it. Its own key.
        var relayWS = false
        var version = ""
        /// Long jobs in flight, so their rows can say they are working rather
        /// than looking like a click that did nothing.
        var rebuilding = false
        /// Shared agent-pack installer. Absent (available false) draws no
        /// rows — never an inert button against an older menu bar.
        var agentPack = AgentPack()
        /// Which model each agent and helper runs on, per assistant, for
        /// the settings window's Agent models page. Absent from an older
        /// menu bar: `available` stays false and the page is not drawn.
        var agentModels = AgentModels()
        /// Where each project deploys to, and whether that remote is public
        /// (`deploy_remote_by_root`, docs/deploy.md), keyed by root. Absent
        /// from an older menu bar: empty, and every project reads "the
        /// branch's own upstream, not said".
        var deployRemotes: [String: DeployRemoteSetting] = [:]
        /// The quiet projects (`alerts_quiet_by_root`), keyed by root: their
        /// agents chime nothing, post no banner and buzz no phone. Only the
        /// roots stored `true`. Absent from an older menu bar: empty, every
        /// project on sound and banners.
        var quietRoots: Set<String> = []
        /// The projects whose agents may open a GitHub issue themselves
        /// (`agent_issues_by_root`, `docs/agent-issues.md`), keyed by root:
        /// only the roots stored `true`. Absent from an older menu bar:
        /// empty, every project waits for the person's press.
        var agentIssueRoots: Set<String> = []
        /// What this launch did to hooks and the
        /// login item — `launch_report`'s vocabulary, one outcome each. An
        /// older menu bar omits the block and every field stays `pending`,
        /// which draws as "checking…", never as a claim.
        var launch = LaunchReport()
        /// What this Mac still lacks (`setup_rows`); empty from an older menu
        /// bar or before its first look.
        var setupRows: [SetupRow] = []
        /// The last-good copy of the settings file: whether it exists, reads,
        /// its key count against the current file's. An older menu bar omits
        /// the block and the restore row is absent.
        var settingsRestore = SettingsRestore()
        /// macOS's own answer about banners for this app, in
        /// `notifier.STATUSES`' words. `unknown` until the menu bar has read
        /// it; only an explicit `denied` draws the warning.
        var notificationStatus = "unknown"
        /// When the hour's pause ends, epoch seconds; 0 for no pause, and
        /// against an older menu bar. Its own answer, never the press.
        var notificationsPausedUntil: Double = 0
        /// Whether macOS draws buttons on this build's notifications; true
        /// until the menu bar knows better.
        var notificationButtons = true
        /// The other Claude accounts (`docs/launch-accounts.md`). Off, on
        /// Automatic and empty against an older menu bar, which draws the
        /// switch off and no list — never an account that is not there.
        var launchAccountsEnabled = false
        var launchAccountChoice = "auto"
        /// "Helpers use": `main` or an account id, which account the agents'
        /// shunt helper runs on. Desk-only; defaults to Main against an older
        /// menu bar.
        var helperAccountChoice = "main"
        /// The two limits Automatic moves on at and a hand-off triggers on,
        /// and the hand-off switch (`docs/launch-accounts.md`, *Two
        /// thresholds*). Defaults against an older menu bar that sends none.
        var launchAccountFiveHourPercent = 90
        var launchAccountSevenDayPercent = 97
        var accountHandoffEnabled = false
        /// On unless turned off; an older menu bar sends no key.
        var accountEarlyMoveEnabled = true
        var launchAccounts: [LaunchAccount] = []
        /// Main's own reading, for the list's first row.
        var launchAccountMain = LaunchAccount.main
        /// Ids whose Add / Remove / Repair is running (`"new"` for an add).
        var accountBusy: Set<String> = []
        /// The last refusal, in words; empty when there is none.
        var accountError = ""
        /// What a set-up that worked wants said (its own status line, the
        /// channel not there yet) — a note, never drawn as a refusal.
        var accountNote = ""

        init() {}

        /// Decoded field by field from the stdin payload, defaulting to whatever
        /// is already held: a context push may carry only some keys, and a
        /// missing one must not silently reset a preference to `false`.
        init(_ raw: [String: Any], base: Settings) {
            self = base
            if let v = raw["notification_sound"] as? Bool { notificationSound = v }
            if let v = raw["notification_banners"] as? Bool { notificationBanners = v }
            if let v = raw["phone_push"] as? Bool { phonePush = v }
            if let v = raw["channel_enabled"] as? Bool { channelEnabled = v }
            if let v = raw["channel_command"] as? String { channelCommand = v }
            if let v = raw["typed_reply"] as? Bool { typedReply = v }
            if let v = raw["auto_compact"] as? Bool { autoCompact = v }
            if let v = raw["limit_resume"] as? Bool { limitResume = v }
            if let v = raw["chief_rebuilds"] as? Bool { chiefRebuilds = v }
            if let v = raw["fast_track"] as? Bool { fastTrack = v }
            if let v = raw["factory_fixes"] as? Bool { factoryFixes = v }
            if let v = raw["deploy_repairs"] as? Bool { deployRepairs = v }
            if let v = raw["repo_facts_enabled"] as? Bool { repoFactsEnabled = v }
            if let v = raw["stuck_turn_enabled"] as? Bool { stuckTurnEnabled = v }
            if let v = raw["tool_suggestions_enabled"] as? Bool { toolSuggestionsEnabled = v }
            if let v = raw["stuck_nudge_enabled"] as? Bool { stuckNudgeEnabled = v }
            if let v = raw["maintenance_enabled"] as? Bool { maintenanceEnabled = v }
            if let v = raw["maintenance_hour"] as? Int { maintenanceHour = v }
            if let v = raw["maintenance_docs"] as? Bool { maintenanceDocs = v }
            if let v = raw["maintenance_sweep"] as? Bool { maintenanceSweep = v }
            if let v = raw["maintenance_crew"] as? Bool { maintenanceCrew = v }
            if let v = raw["maintenance_full_tests"] as? Bool { maintenanceFullTests = v }
            if let v = raw["board_dispatch"] as? Bool { boardDispatch = v }
            if let v = raw["board_autostart"] as? Bool { boardAutostart = v }
            if let v = raw["board_epics"] as? Bool { boardEpics = v }
            if let v = raw["board_parallel"] as? Int { boardParallel = v }
            if let v = raw["board_load_ceiling"] as? Int { boardLoadCeiling = v }
            if let v = raw["deploy_ci_reruns"] as? Int { deployCiReruns = v }
            if let v = raw["suite_parallel"] as? Int { suiteParallel = v }
            if let v = raw["battery_buzz_percent"] as? Int { batteryBuzzPercent = v }
            if let v = raw["default_tool"] as? String, !v.isEmpty { defaultTool = v }
            if let v = raw["helpers_local_model"] as? String { helpersLocalModel = v }
            if let v = raw["mission_local_enabled"] as? Bool { missionLocalEnabled = v }
            if let v = raw["mission_local_model"] as? String { missionLocalModel = v }
            if let v = raw["model_router_enabled"] as? Bool { modelRouterEnabled = v }
            if let v = raw["model_router_models"] as? [String] { modelRouterModels = v }
            if let v = raw["model_router_key_set"] as? Bool { modelRouterKeySet = v }
            if let v = raw["local_split_mode"] as? String { localSplitMode = v }
            if let v = raw["local_split_model"] as? String { localSplitModel = v }
            if let v = raw["panel_scale"] as? Int { panelScale = v }
            if let v = raw["cyber_cursor"] as? Bool { cyberCursor = v }
            if let v = raw["classic_look"] as? Bool { classicLook = v }
            if let v = raw["always_dark"] as? Bool { alwaysDark = v }
            if let v = raw["analytics_enabled"] as? Bool { analyticsEnabled = v }
            if let v = raw["analytics_review_enabled"] as? Bool { analyticsReviewEnabled = v }
            if let v = raw["comm_chat"] as? Bool { commChat = v }
            if let v = raw["board_compact"] as? Bool { boardCompact = v }
            if let v = raw["board_show_epics"] as? Bool { boardShowEpics = v }
            if let v = raw["board_sort"] as? String { boardSort = v }
            if let v = raw["board_sort_turned"] as? Bool { boardSortTurned = v }
            if let v = raw["magpie_enabled"] as? Bool { magpieEnabled = v }
            if let v = raw["magpie_installed"] as? Bool { magpieInstalled = v }
            if let v = raw["board_close_terminal"] as? Bool { boardCloseTerminal = v }
            if let v = raw["board_own_terminal"] as? Bool { boardOwnTerminal = v }
            if let v = raw["board_launcher"] as? String { boardLauncher = v }
            if let shortcut = raw["dictation_shortcut"] as? [String: Any] {
                dictationShortcutLabel = shortcut["label"] as? String ?? ""
            }
            if let v = raw["talk_enabled"] as? Bool { talkEnabled = v }
            if let v = raw["talk_to_chief"] as? Bool { talkToChief = v }
            if let combo = TalkShortcut.Combo(raw: raw["talk_shortcut"]) { talkShortcut = combo }
            if let v = raw["accessibility_trusted"] as? Bool { accessibilityTrusted = v }
            if let v = raw["macwhisper_installed"] as? Bool { macwhisperInstalled = v }
            if let v = raw["hooks_installed"] as? Bool { hooksInstalled = v }
            if let v = raw["lan_access"] as? Bool { lanAccess = v }
            if let v = raw["remote_access"] as? Bool { remoteAccess = v }
            if let v = raw["relay_ws"] as? Bool { relayWS = v }
            if let v = raw["version"] as? String { version = v }
            if let v = raw["rebuilding"] as? Bool { rebuilding = v }
            if let pack = raw["agent_pack"] as? [String: Any] {
                agentPack = AgentPack(pack)
            }
            if let table = raw["deploy_remote_by_root"] as? [String: Any] {
                deployRemotes = DeployRemoteSetting.table(table)
            }
            if let table = raw["alerts_quiet_by_root"] as? [String: Any] {
                quietRoots = Set(table.compactMap { root, value in
                    (value as? Bool) == true && !root.isEmpty ? root : nil
                })
            }
            if let table = raw["agent_issues_by_root"] as? [String: Any] {
                agentIssueRoots = Set(table.compactMap { root, value in
                    (value as? Bool) == true && !root.isEmpty ? root : nil
                })
            }
            if AgentModels.carried(raw) {
                agentModels = AgentModels(raw)
            }
            if let rows = raw["setup_rows"] as? [Any] {
                setupRows = SetupRow.decode(rows)
            }
            if let block = raw["launch"] as? [String: Any] {
                launch = LaunchReport(block, base: launch)
            }
            if let block = raw["settings_restore"] as? [String: Any] {
                settingsRestore = SettingsRestore(block, base: settingsRestore)
            }
            if let v = raw["notification_status"] as? String {
                notificationStatus = v
            }
            if let v = raw["notifications_paused_until"] as? Double {
                notificationsPausedUntil = max(0, v)
            }
            if let v = raw["notification_buttons"] as? Bool { notificationButtons = v }
            if let v = raw["launch_accounts_enabled"] as? Bool { launchAccountsEnabled = v }
            if let v = raw["launch_account_choice"] as? String, !v.isEmpty {
                launchAccountChoice = v
            }
            if let v = raw["helper_account_choice"] as? String, !v.isEmpty {
                helperAccountChoice = v
            }
            if let v = raw["launch_account_five_hour_percent"] as? Int {
                launchAccountFiveHourPercent = v
            }
            if let v = raw["launch_account_seven_day_percent"] as? Int {
                launchAccountSevenDayPercent = v
            }
            if let v = raw["account_handoff_enabled"] as? Bool {
                accountHandoffEnabled = v
            }
            if let v = raw["account_early_move_enabled"] as? Bool {
                accountEarlyMoveEnabled = v
            }
            if let rows = raw["launch_accounts"] as? [[String: Any]] {
                launchAccounts = rows.compactMap(LaunchAccount.init(row:))
            }
            if let main = raw["launch_account_main"] as? [String: Any] {
                launchAccountMain = LaunchAccount.main.withReading(main)
            }
            if let ids = raw["account_busy"] as? [String] { accountBusy = Set(ids) }
            if let v = raw["account_error"] as? String { accountError = v }
            if let v = raw["account_note"] as? String { accountNote = v }
        }
    }

    /// One Claude account the settings window lists. Decoded tolerantly: a
    /// row without an id is dropped, every other absent key reads empty.
    struct LaunchAccount: Equatable {
        var id = ""
        var label = ""
        var configDir = ""
        /// `account_setup.STATUSES`' word, `""` before the first reading.
        var status = ""
        var statusWords = ""
        var seen = false
        var ready = false
        var fiveHourPct: Double?
        var sevenDayPct: Double?
        /// "Helpers today: 3 hand-offs", drawn verbatim; empty reads no row.
        var helperLine = ""

        static let main = LaunchAccount(
            id: "main", label: "Main", configDir: "~/.claude",
            status: "current", statusWords: "", seen: true, ready: true)

        init(id: String, label: String, configDir: String, status: String,
             statusWords: String, seen: Bool, ready: Bool,
             fiveHourPct: Double? = nil, sevenDayPct: Double? = nil) {
            self.id = id
            self.label = label
            self.configDir = configDir
            self.status = status
            self.statusWords = statusWords
            self.seen = seen
            self.ready = ready
            self.fiveHourPct = fiveHourPct
            self.sevenDayPct = sevenDayPct
        }

        init?(row: [String: Any]) {
            guard let id = row["id"] as? String, !id.isEmpty else { return nil }
            self.id = id
            label = row["label"] as? String ?? ""
            if label.isEmpty { label = id }
            configDir = row["config_dir"] as? String ?? ""
            status = row["status"] as? String ?? ""
            statusWords = row["status_words"] as? String ?? ""
            seen = row["seen"] as? Bool ?? false
            ready = row["ready"] as? Bool ?? false
            fiveHourPct = Self.percent(row["five_hour_pct"])
            sevenDayPct = Self.percent(row["seven_day_pct"])
            helperLine = row["helper_line"] as? String ?? ""
        }

        func withReading(_ raw: [String: Any]) -> LaunchAccount {
            var copy = self
            copy.fiveHourPct = Self.percent(raw["five_hour_pct"])
            copy.sevenDayPct = Self.percent(raw["seven_day_pct"])
            copy.helperLine = raw["helper_line"] as? String ?? ""
            return copy
        }

        static func percent(_ value: Any?) -> Double? {
            if let v = value as? Double { return v }
            if let v = value as? Int { return Double(v) }
            return nil
        }
    }

    /// One installer's outcome for this launch. `status` is one of
    /// `pending`, `changed`, `unchanged`, `skipped`, `failed`, `unknown`;
    /// anything else decodes as `unknown` so a typo can never read as
    /// success. `detail` is the menu bar's one safe clause.
    struct LaunchOutcome: Equatable {
        static let statuses: Set<String> = [
            "pending", "changed", "unchanged", "skipped", "failed", "unknown",
        ]
        var status = "pending"
        var detail = ""

        init(status: String = "pending", detail: String = "") {
            self.status = Self.statuses.contains(status) ? status : "unknown"
            self.detail = detail
        }

        init(_ raw: [String: Any], base: LaunchOutcome) {
            self = base
            if let v = raw["status"] as? String {
                status = Self.statuses.contains(v) ? v : "unknown"
            }
            if let v = raw["detail"] as? String { detail = v }
        }
    }

    /// The settings file's last-good copy (`settings_restore.facts()`), decoded
    /// per key with `as?`: a ragged block keeps the default for that key only.
    struct SettingsRestore: Equatable {
        var available = false
        var readable = false
        var same = false
        var prevKeys = 0
        /// -1 when the current file cannot be read.
        var currentKeys = -1
        var stamp = ""
        var consentBack: [String] = []
        var note = ""

        init() {}

        init(_ raw: [String: Any], base: SettingsRestore) {
            self = base
            if let v = raw["available"] as? Bool { available = v }
            if let v = raw["readable"] as? Bool { readable = v }
            if let v = raw["same"] as? Bool { same = v }
            if let v = raw["prev_keys"] as? Int { prevKeys = v }
            if let v = raw["current_keys"] as? Int { currentKeys = v }
            if let v = raw["stamp"] as? String { stamp = v }
            if let v = raw["consent_back"] as? [String] { consentBack = v }
            if let v = raw["note"] as? String { note = v }
        }
    }

    /// The outcomes the launch line names. Decoded field by field
    /// from the context push; a missing field keeps what was held.
    struct LaunchReport: Equatable {
        var hooks = LaunchOutcome()
        var loginItem = LaunchOutcome()

        init() {}

        init(hooks: LaunchOutcome, loginItem: LaunchOutcome) {
            self.hooks = hooks
            self.loginItem = loginItem
        }

        init(_ raw: [String: Any], base: LaunchReport) {
            self = base
            if let v = raw["hooks"] as? [String: Any] {
                hooks = LaunchOutcome(v, base: hooks)
            }
            if let v = raw["login_item"] as? [String: Any] {
                loginItem = LaunchOutcome(v, base: loginItem)
            }
        }

        var anyPending: Bool {
            [hooks, loginItem].contains { $0.status == "pending" }
        }

        var anyFailed: Bool {
            [hooks, loginItem].contains { $0.status == "failed" }
        }
    }

    /// Which model each agent and helper runs on: the resolved machine-wide
    /// table (`agent_models`, every provider and slot present), the override
    /// map as stored (`agent_models_by_root`), the allowlist per provider
    /// and slot (`agent_model_options`) and the drawable slots
    /// (`agent_model_slots`). `available` is true only when the options
    /// decoded — an older menu bar sends none of the four keys and the
    /// page is absent rather than empty. Decoded with `as?` per key, so a
    /// ragged push never blanks the rest of the settings.
    struct AgentModels: Equatable {
        var available = false
        var global: [String: [String: String]] = [:]
        var byRoot: [String: [String: [String: String]]] = [:]
        var options: [String: [String: [String]]] = [:]
        var slots: [String] = []
        /// The reasoning effort beside each model: the resolved machine-wide
        /// table (`agent_efforts`), the override map as stored
        /// (`agent_efforts_by_root`), the levels per provider and slot for that
        /// slot's resolved model (`agent_effort_options`) and the drawable
        /// slots (`agent_effort_slots`). Each decodes with `as?` on its own and
        /// an older menu bar sends none — `available` stays keyed on the model
        /// options alone, and a slot with no options draws no effort control.
        var efforts: [String: [String: String]] = [:]
        var effortsByRoot: [String: [String: [String: String]]] = [:]
        var effortOptions: [String: [String: [String]]] = [:]
        var effortSlots: [String] = []
        /// The levels each *project's* models offer, keyed like
        /// `effortsByRoot` (`agent_effort_options_by_root`). A root absent here
        /// — or an older menu bar that sends none — falls back to the
        /// machine-wide `effortOptions`.
        var effortOptionsByRoot: [String: [String: [String: [String]]]] = [:]
        /// Provider order as the menu bar states it; a table is unordered.
        static let providers = ["claude", "codex", "grok"]

        init() {}

        static func carried(_ raw: [String: Any]) -> Bool {
            raw["agent_model_options"] != nil
        }

        init(_ raw: [String: Any]) {
            if let table = raw["agent_models"] as? [String: [String: String]] {
                global = table
            }
            if let table = raw["agent_models_by_root"] as? [String: [String: [String: String]]] {
                byRoot = table
            }
            if let table = raw["agent_model_options"] as? [String: [String: [String]]] {
                options = table
                available = true
            }
            if let rows = raw["agent_model_slots"] as? [String] {
                slots = rows
            }
            if let table = raw["agent_efforts"] as? [String: [String: String]] {
                efforts = table
            }
            if let table = raw["agent_efforts_by_root"] as? [String: [String: [String: String]]] {
                effortsByRoot = table
            }
            if let table = raw["agent_effort_options"] as? [String: [String: [String]]] {
                effortOptions = table
            }
            if let rows = raw["agent_effort_slots"] as? [String] {
                effortSlots = rows
            }
            if let table = raw["agent_effort_options_by_root"]
                as? [String: [String: [String: [String]]]] {
                effortOptionsByRoot = table
            }
        }

        /// The levels a pop-up offers for one provider and slot; empty — so the
        /// control is absent — where the menu bar sent none or the slot has no
        /// effort cell.
        func allowedEfforts(provider: String, slot: String, root: String? = nil) -> [String] {
            guard effortSlots.contains(slot) else { return [] }
            if let root, let table = effortOptionsByRoot[root] {
                return table[provider]?[slot] ?? []
            }
            return effortOptions[provider]?[slot] ?? []
        }

        /// The machine-wide effort; `""` is Default.
        func chosenEffort(provider: String, slot: String) -> String {
            efforts[provider]?[slot] ?? ""
        }

        /// One project's own effort, or nil where it inherits.
        func effortOverride(root: String, provider: String, slot: String) -> String? {
            effortsByRoot[root]?[provider]?[slot]
        }

        /// The names a chip run offers for one provider and slot.
        func allowed(provider: String, slot: String) -> [String] {
            options[provider]?[slot] ?? []
        }

        /// The machine-wide choice; `""` is Default.
        func chosen(provider: String, slot: String) -> String {
            global[provider]?[slot] ?? ""
        }

        /// One project's own choice, or nil where it inherits.
        func override(root: String, provider: String, slot: String) -> String? {
            byRoot[root]?[provider]?[slot]
        }
    }

    /// The pack installer the ⋯ → Projects rows draw. Tolerant: an older
    /// menu bar omits the block, and that is `available: false`.
    struct AgentPack {
        var available = false
        var projects: [AgentPackProject] = []
        var installing: [String] = []
        var selfRoot = ""
        /// Every enrolled root the write path would refuse, including a
        /// checkout that only carries `host/build.sh` with no repo-root stamp.
        var selfRoots: [String] = []
        /// The Install submenu's rows as the daemon lists them: the three
        /// built-ins plus every profile folder, the person's own included.
        /// Empty from an older daemon, where the menu keeps its fixed three.
        var profiles: [(id: String, label: String)] = []

        init() {}

        init(_ raw: [String: Any]) {
            available = raw["available"] as? Bool ?? false
            if let rows = raw["profiles"] as? [[String: Any]] {
                profiles = rows.compactMap { row in
                    guard let id = row["id"] as? String, !id.isEmpty else { return nil }
                    let label = row["label"] as? String ?? ""
                    return (id: id, label: label.isEmpty ? id : label)
                }
            }
            selfRoot = raw["self_root"] as? String ?? ""
            if let rows = raw["installing"] as? [String] {
                installing = rows
            }
            if let rows = raw["self_roots"] as? [String] {
                selfRoots = rows
            }
            if let rows = raw["projects"] as? [[String: Any]] {
                projects = rows.map(AgentPackProject.init)
            }
        }

        func project(root: String) -> AgentPackProject? {
            projects.first { $0.root == root }
        }

        func isInstalling(_ root: String) -> Bool {
            installing.contains(root)
        }

        func isSelf(_ root: String) -> Bool {
            if selfRoots.contains(root) { return true }
            return !selfRoot.isEmpty && root == selfRoot
        }
    }

    struct AgentPackProject {
        /// The kinds installed: `both` is web and iOS.
        var installedKinds: [String] {
            if let kinds, !kinds.isEmpty { return kinds }
            if profile == "both" { return ["web", "ios"] }
            return profile.split(separator: "+").map(String.init)
        }

        var root = ""
        var profile = ""
        /// The kinds that id names, in the daemon's order. Nil from an app
        /// that sends none, where `installedKinds` reads `profile`.
        var kinds: [String]?
        var lastSyncAt: Double = 0
        var lastResult = ""

        init() {}

        init(_ raw: [String: Any]) {
            root = raw["root"] as? String ?? ""
            profile = raw["profile"] as? String ?? ""
            kinds = raw["kinds"] as? [String]
            lastResult = raw["last_result"] as? String ?? ""
            if let value = raw["last_sync_at"] as? Double {
                lastSyncAt = value
            } else if let value = raw["last_sync_at"] as? Int {
                lastSyncAt = Double(value)
            }
        }
    }
}
