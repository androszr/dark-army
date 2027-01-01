import Foundation

/// One row of the ⋯ menu, as a descriptor. The AppKit host builds an `NSMenu`
/// from these; tests pin the inventory against them. Labels, tooltips, grouping
/// and action names are copied from the SwiftUI menu this replaced — a renamed
/// key would read as absent on every installed machine.
struct SettingsRow: Equatable, Identifiable {
    var id: String
    var title: String
    var kind: Kind
    var tooltip: String = ""
    var disabled: Bool = false
    /// Drawn as red words: the press asks first. Colour is never the
    /// only signal — the title already says what the press does — so this is
    /// additive, and today exactly one row sets it.
    var danger: Bool = false
    /// A drawing hint for a `.custom` row that stands in a choice — an
    /// away-days grant, a pack profile: this one is the length or profile in
    /// force. Not part of the id, and never a `.pick`: those rows post to the
    /// daemon, not on the preference channel.
    var checked: Bool = false

    /// The state of a row drawn with a tick box; nil for every other row.
    var tick: Bool? {
        if case .custom(.packKind) = kind { return checked }
        return nil
    }

    /// True for checkboxes and exclusive pickers (Agents per project).
    /// Action rows, Un-enrol and the rest still close.
    var staysOpen: Bool {
        switch kind {
        case .toggle, .pick: return true
        default: return false
        }
    }

    /// What `Panel.send` already takes, made equatable so tests can pin it.
    /// `Panel.send`'s `value` is `Any?`; there is no parallel type to reuse.
    enum SendValue: Equatable {
        case bool(Bool)
        case int(Int)
        case string(String)
        /// A small string-keyed record — the Agent models chips send
        /// `provider` / `slot` / `model` (and `root` per project). Boxed as
        /// the dictionary itself, which `Panel.send` already JSON-encodes.
        /// `[String: String]`, never `[String: Any]`: this enum is Equatable.
        case map([String: String])

        var boxed: Any {
            switch self {
            case .bool(let value): return value
            case .int(let value): return value
            case .string(let value): return value
            case .map(let value): return value
            }
        }
    }

    enum CustomAction: Equatable {
        case enrolFolder
        case recordShortcut
        /// Record the talk key again (`TalkShortcut.accepts`).
        case recordTalkShortcut
        /// Open System Settings on Privacy ▸ Microphone.
        case openPrivacySettings
        case unenrol(root: String)
        /// Make a private GitHub repository the project's origin.
        case githubRemote(root: String)
        case pairDevice
        case unpair(deviceId: String)
        /// The relay sheet; `openLive` opens its live link part.
        case relayAddress(openLive: Bool)
        /// Grant this phone a length, in days, from `awayDayChoices`.
        case awayDays(deviceId: String, days: Int)
        /// End this phone's away access now — the same verb at zero days.
        case awayOff(deviceId: String)
        /// Let this phone answer a buzz from its lock screen, or stop.
        case lockScreenActions(deviceId: String, enabled: Bool)
        /// Put one side (`read` / `write`) of the bot's access in one
        /// position from `botAccessModes`; the same mode again restarts
        /// its timer.
        case botAccess(deviceId: String, side: String, mode: String)
        /// Tick or untick one kind of app for `root`. Writes no file and
        /// sends nothing.
        case packKind(root: String, kind: String)
        /// Install (or re-install) the shared agent pack under `root`;
        /// `profile` is the ticked kinds joined with `+`.
        case installPack(root: String, profile: String)
        /// Drop `root` from the pack ledger; leave the files where they are.
        case stopPackSync(root: String)
        /// Inspect this enrolled project's knowledge notes.
        case knowledge(root: String)
        /// Open the Hard rules window on this root: which of its "never" and
        /// "always" rules are enforced and which are only asked for.
        case hardRules(root: String, via: String = "settings")
        /// Open the Checks window on this enrolled project's manual checks.
        case manualChecks(root: String)
        /// Settings ▸ Models ▸ Model router ▸ Model names…: a text prompt for
        /// the names to offer when the router lists none, sent as
        /// `set_model_router_models` (`current` is the stored list, comma
        /// separated).
        case routerModels(current: String)
        /// … and Client key…: a secure prompt, sent as `set_model_router_key`
        /// and never shown, logged or tracked.
        case routerKey
        /// Settings ▸ Projects ▸ Deploy ▸ Set the remote…: a text prompt for a
        /// git remote name or URL, sent as `set_deploy_remote_root`.
        case deployRemote(root: String, current: String)
        /// Show the refused tries: Settings, Security.
        case accessLog
        /// Open the bundled, offline Signal component workshop.
        case designSystem
        /// Open the New look window: the redesign's shared parts, on made-up
        /// data.
        case newLook
        /// Stop everything of Dark Army's that is running, in one press.
        case killSwitch
        /// Copy the loopback door's desk token to the clipboard, armed then
        /// confirmed — for the person's own command-line tools.
        case copyDeskToken
        /// Settings ▸ Advanced ▸ Temporary folders: measure again.
        case measureScratch
        /// … and Free: armed, then confirmed (`ScratchSpaceRules`).
        case freeScratch
        /// Settings ▸ Advanced ▸ the last-good copy of the settings, put
        /// back: armed, then confirmed. `stamp` is the copy's identity the
        /// row was drawn from; the menu bar re-checks it when it fires.
        case restoreSettings(stamp: String)
        /// Settings ▸ Accounts: the add dialog, then
        /// `add_launch_account` (`docs/launch-accounts.md`).
        case addAccount
        /// Remove an account, armed then confirmed.
        case removeAccount(id: String)
        /// Write Dark Army's settings back into an account's folder.
        case repairAccount(id: String)
        /// Open a Terminal window on the account for the person to sign in.
        case accountLogin(id: String)
        /// Hand every running session that has an account with room over
        /// now, armed then confirmed (`account_handoff_now`).
        case accountHandoffNow
    }

    enum Kind: Equatable {
        case toggle(action: String, isOn: Bool)
        case send(action: String, value: SendValue?)
        case pick(action: String, value: SendValue, selected: Bool)
        case custom(CustomAction)
        case info
        case divider
        case submenu(title: String, rows: [SettingsRow])
    }
}

enum SettingsMenuModel {
    /// The dial's rungs: the daemon's published `parallel_choices`. A stored
    /// number inside their range that is not one of them (a hand-edited 5 or
    /// 7) is listed too, so the row shows the number in force.
    static func parallelOptions(
        choices: [Int] = Board.fallbackParallelChoices,
        stored: Int? = nil
    ) -> [(label: String, value: Int)] {
        var values = choices
        if let stored, !values.contains(stored),
           let low = values.min(), let high = values.max(),
           stored >= low, stored <= high {
            values.append(stored)
            values.sort()
        }
        return values.map { ($0 == 1 ? "1 (one at a time)" : "\($0)", $0) }
    }

    /// The load ceiling's rungs (`set_board_load_ceiling`), percent of
    /// this Mac; 0 is off.
    static let loadCeilingOptions: [(label: String, value: Int)] = [
        ("30%", 30),
        ("50%", 50),
        ("70%", 70),
        ("90%", 90),
        ("Off", 0),
    ]

    /// Big test runs at once (`set_suite_parallel`): one or two.
    static let suiteParallelOptions: [(label: String, value: Int)] = [
        ("1 (one at a time)", 1),
        ("2", 2),
    ]

    /// Default assistant's picks (`set_default_tool`): the assistant a card
    /// naming none is given, and the one the new-card composer opens on.
    static let defaultToolOptions: [(label: String, value: String)] = [
        ("Claude", "claude"),
        ("Codex", "codex"),
        ("Grok", "grok"),
    ]

    /// "Dark Army's helpers run on": Claude, then each local choice
    /// (`set_helpers_local_model`). `nil` when there is nothing to choose.
    static func helpersLocalSubmenu(settings s: DaemonClient.Settings,
                                    localModels: [String]) -> SettingsRow? {
        let chosen = s.helpersLocalModel
        let choices = localModels + (chosen.isEmpty || localModels.contains(chosen)
                                     ? [] : [chosen])
        guard !choices.isEmpty else { return nil }
        return submenu(
            "Dark Army's helpers run on",
            id: "submenu:helpers-local-model",
            tooltip: "Naming sessions, scoring a card's importance, grouping "
                + "cards and drafting with Prepare. On the local model they "
                + "cost no Claude tokens but are slower and weaker; when "
                + "Ollama is off they quietly use Claude as before.",
            rows: [pick("Claude", action: "set_helpers_local_model",
                        value: .string(""), selected: chosen.isEmpty)]
                + choices.map { choice in
                    pick(Board.modelLabel(choice), action: "set_helpers_local_model",
                         value: .string(choice), selected: chosen == choice)
                })
    }

    /// "Support Agents' local model" (`set_mission_local_model`), drawn
    /// right after the helpers' row where the daemon lists a local choice.
    /// The first pick is the daemon's own suggestion (`offer.suggested`); no
    /// client holds the order. The old "Lead Agents may run on the local
    /// model" switch is gone (2026-12-20): the rail's Support Agents tile is
    /// the one door to Lead Agents on the local model.
    /// The model router's names (`router:<name>`) are listed after Ollama's
    /// tags, so Support Agents can run on any router model too.
    static func missionLocalRows(settings s: DaemonClient.Settings,
                                 localModels: [String],
                                 routerModels: [String] = [],
                                 offer: MissionLocalOffer) -> [SettingsRow] {
        let listed = localModels + routerModels
        guard !listed.isEmpty else { return [] }
        let chosen = s.missionLocalModel
        let choices = listed + (chosen.isEmpty || listed.contains(chosen)
                                ? [] : [chosen])
        var picks: [SettingsRow] = []
        if !offer.suggested.isEmpty {
            picks.append(pick("Suggested \u{2014} \(offer.suggested)",
                              action: "set_mission_local_model",
                              value: .string(""), selected: chosen.isEmpty))
        }
        picks += choices.map { choice in
            pick(Board.modelLabel(choice), action: "set_mission_local_model",
                 value: .string(choice), selected: chosen == choice)
        }
        return [
            submenu("Support Agents' local model",
                    id: "submenu:mission-local-model",
                    tooltip: "The model Support Agents (the rail's tile above "
                        + "Lead Agents) runs on. "
                        + (offer.caveat.isEmpty ? "" : offer.caveat),
                    rows: picks),
        ]
    }

    /// The three modes of split traffic (`set_local_split_mode`).
    static let localSplitModeOptions: [(label: String, value: String)] = [
        ("Off \u{2014} everything on Anthropic", "off"),
        ("Quick background turns", "background"),
        ("Background turns and helpers", "helpers"),
    ]

    /// Settings ▸ Models ▸ Local models (`docs/local-model.md`, *Split
    /// traffic*): "Send some work to the local model" (the mode) and "Local
    /// model for that work" (the Ollama tag, `""` the default), with the
    /// daemon's own headline drawn verbatim. The main conversation always
    /// stays on Claude.
    static func localSplitSubmenu(settings s: DaemonClient.Settings,
                                  localModels: [String],
                                  section: LocalSplitSection) -> SettingsRow {
        let chosen = s.localSplitModel
        let choices = localModels + (chosen.isEmpty || localModels.contains(chosen)
                                     ? [] : [chosen])
        var modelPicks: [SettingsRow] = [
            pick("Default" + (section.model.isEmpty ? "" : " \u{2014} \(section.model)"),
                 action: "set_local_split_model", value: .string(""),
                 selected: chosen.isEmpty),
        ]
        modelPicks += choices.map { choice in
            pick(Board.modelLabel(choice), action: "set_local_split_model",
                 value: .string(choice), selected: chosen == choice)
        }
        var rows: [SettingsRow] = [
            submenu("Send some work to the local model",
                    id: "submenu:local-split-mode",
                    tooltip: "Claude Code's quick background turns (titles, "
                        + "summaries, small checks) \u{2014} and, if you choose, "
                        + "the helpers its agents spawn \u{2014} run on the local "
                        + "model through Ollama. The main conversation stays on "
                        + "Anthropic, on your own Claude login, which never "
                        + "reaches Ollama. Applies to sessions started after "
                        + "you change it.",
                    rows: localSplitModeOptions.map { option in
                        pick(option.label, action: "set_local_split_mode",
                             value: .string(option.value),
                             selected: s.localSplitMode == option.value)
                    }),
            submenu("Local model for that work",
                    id: "submenu:local-split-model",
                    tooltip: "The Ollama model that does it. One model serves "
                        + "both: this Mac holds one large model with a long "
                        + "context at a time.",
                    rows: modelPicks),
        ]
        if !section.headline.isEmpty {
            rows.append(info(section.headline, id: "info:local-split-status"))
        }
        return submenu("Local model", id: "submenu:local-split",
                       tooltip: "Run part of a Claude session on the local "
                           + "model.",
                       rows: rows)
    }

    /// Settings ▸ Models ▸ Model router (`docs/local-model.md`, *The model
    /// router*): the switch, the daemon's own status line and set-up words,
    /// and the two verbs. The words come from the `model_router` section and
    /// are drawn verbatim.
    static func modelRouterSubmenu(settings s: DaemonClient.Settings,
                                   section: ModelRouterSection) -> SettingsRow {
        var rows: [SettingsRow] = [
            toggle("Use a model router", action: "set_model_router",
                   isOn: s.modelRouterEnabled,
                   tooltip: "Run agents on other models through Claude Code "
                       + "Router or a similar gateway on this Mac. Off, "
                       + "Dark Army never contacts it."),
            info(section.headline.isEmpty ? "Model router off" : section.headline,
                 id: "info:model-router-status"),
        ]
        if !section.howTo.isEmpty {
            rows.append(info(section.howTo, id: "info:model-router-how-to"))
        }
        rows.append(SettingsRow(
            id: "custom:model-router-models", title: "Model names…",
            kind: .custom(.routerModels(
                current: s.modelRouterModels.joined(separator: ", "))),
            tooltip: "Type the model names to offer when the router lists "
                + "none, exactly as the router shows them."))
        rows.append(SettingsRow(
            id: "custom:model-router-key",
            title: s.modelRouterKeySet ? "Client key… (set)" : "Client key…",
            kind: .custom(.routerKey),
            tooltip: "Only if the router asks for a client key. Kept in a "
                + "file only you can read; never shown or sent anywhere."))
        if s.modelRouterKeySet {
            rows.append(send("Forget client key", action: "set_model_router_key",
                             value: .string("")))
        }
        return submenu("Model router", id: "submenu:model-router",
                       tooltip: "Start agents on the models a router offers.",
                       rows: rows)
    }

    /// The deploy watch's re-run rungs (`set_deploy_ci_reruns`): how many
    /// times a GitHub run no runner picked up is run again; 0 is off.
    static let ciRerunOptions: [(label: String, value: Int)] = [
        ("Off", 0),
        ("Once", 1),
        ("Twice", 2),
        ("Three times", 3),
    ]

    /// The action the two launcher picks send; its value is one of
    /// `launcherOptions`' strings. The menu bar's `set_board_launcher`
    /// refuses any other.
    static let launcherAction = "set_board_launcher"

    /// The two places a started card can open, matching the daemon's
    /// `dispatch.LAUNCHERS`. The value is what `set_board_launcher` sends.
    static let launcherOptions: [(label: String, value: String, tooltip: String)] = [
        ("Dark Army's panel", "own",
         "Start runs the assistant on a terminal Dark Army opens itself, "
            + "drawn under the session in this window."),
        ("The Terminal app", "terminal",
         "Start opens a new Terminal window. Dark Army cannot type into it, "
            + "and Close works only on a window with one tab."),
    ]

    /// Every checkbox action, in the order the tree emits them. Away access
    /// is only in the tree while the daemon states `remote_enabled`, and
    /// Socket link only while it also states `relay_ws_enabled`, so a
    /// default `Settings()` yields all of these bar those two.
    static let toggleActions: [String] = [
        "set_notification_sound",
        "set_notification_banners",
        "pause_notifications",
        "set_channel",
        "set_auto_compact",
        "set_limit_resume",
        "set_repo_facts_enabled",
        "set_stuck_turn_enabled",
        "set_tool_suggestions_enabled",
        "set_stuck_nudge_enabled",
        "set_board_dispatch",
        "set_chief_rebuilds",
        "set_fast_track",
        "set_factory_fixes",
        "set_deploy_repairs",
        "set_board_autostart",
        "set_model_router",
        "set_launch_accounts_enabled",
        "set_account_handoff_enabled",
        "set_account_early_move_enabled",
        "set_maintenance",
        "set_maintenance_docs",
        "set_maintenance_sweep",
        "set_maintenance_crew",
        "set_maintenance_full_tests",
        "set_board_close_terminal",
        "set_board_compact",
        "set_board_show_epics",
        "set_board_sort_turned",
        "set_board_epics",
        "set_classic_look",
        "set_cyber_cursor",
        "set_comm_chat",
        "set_analytics_enabled",
        "set_analytics_review_enabled",
        "set_talk_enabled",
        "set_talk_to_chief",
        "set_lan_access",
        "set_magpie_enabled",
        "set_remote_access",
        "set_relay_ws",
    ]

    /// The help on the two sort rows.
    static let sortTooltip = "Only what you see changes. The Queue starts "
        + "cards in the same order."

    /// `Panel.send` carries the state a switch *wants*. Every surviving
    /// toggle is a Bool.
    static func togglePayload(action _: String, wanted: Bool) -> SettingsRow.SendValue {
        return .bool(wanted)
    }

    /// Today's ⋯ inventory, verbatim. Grouped by what a row is *about*:
    /// notifications, then what Dark Army does inside your sessions, then the board,
    /// then repairs, then the app itself.
    static func rows(
        settings: DaemonClient.Settings,
        context: DaemonClient.PanelContext,
        enrollment: Enrollment,
        devices: Devices = Devices(),
        recordingShortcut: Bool,
        agentModels: DaemonClient.AgentModels? = nil,
        security: SecuritySection = SecuritySection(),
        maintenance: MaintenanceSection = MaintenanceSection(),
        epicRegroup: EpicRegroupStatus = .none,
        scratchSpace: ScratchSpaceReport? = nil,
        scratchMeasuring: Bool = false,
        scratchFreeing: Bool = false,
        scratchFreeNote: String = "",
        recordingTalkShortcut: Bool = false,
        talkConsent: TalkConsent = .unknown,
        talkClash: Bool = false,
        talkRegistrationRefusal: String = "",
        githubNotes: [String: String] = [:],
        packTicks: [String: Set<String>] = [:],
        localModels: [String] = [],
        parallelChoices: [Int] = Board.fallbackParallelChoices,
        routerModels: [String] = [],
        missionLocal: MissionLocalOffer = MissionLocalOffer(),
        modelRouter: ModelRouterSection = ModelRouterSection(),
        localSplit: LocalSplitSection = LocalSplitSection()
    ) -> [SettingsRow] {
        let s = settings
        // The table rides the settings push; a caller may hand a different
        // one (tests do). Nil means "whatever the settings carry".
        let models = agentModels ?? s.agentModels
        var out: [SettingsRow] = []

        // Stop everything, under This Mac. It asks once (`SettingsAsks`), and
        // the menus open this row with the question showing.
        out.append(SettingsRow(
            id: killRowId,
            title: killTitle,
            kind: .custom(.killSwitch),
            tooltip: killTooltip,
            danger: true))
        out.append(divider("after-kill"))

        var alerts = [
            toggle("Sound", action: "set_notification_sound", isOn: s.notificationSound,
                   tooltip: "A sound when a session needs you."),
            toggle("Banners", action: "set_notification_banners", isOn: s.notificationBanners,
                   tooltip: "A notification on screen when a session needs you."),
        ]
        if !s.notificationButtons {
            alerts.append(info(noButtonsNote, id: "info:notification-buttons"))
        }
        alerts.append(toggle("Pause for an hour", action: "pause_notifications",
                             isOn: s.notificationsPausedUntil > 0,
                             tooltip: pauseHint(until: s.notificationsPausedUntil)))
        alerts.append(divider("notifications-end"))
        alerts.append(send("Open System Settings…", action: "open_notification_settings"))
        out.append(submenu("Notifications", id: "submenu:notifications", rows: alerts))

        out.append(divider("after-notifications"))

        out.append(toggle(
            "Session channel (new sessions)",
            action: "set_channel", isOn: s.channelEnabled,
            tooltip: channelHelp(s)))
        out.append(toggle(
            "Compact full sessions",
            action: "set_auto_compact", isOn: s.autoCompact,
            tooltip: "When a session runs out of context, type /compact into its "
                + "terminal instead of asking you to. Needs the session to "
                + "be in a terminal Dark Army can type into; if the compact does "
                + "not land, the notification comes back."))
        out.append(toggle(
            "Resume after usage limit",
            action: "set_limit_resume", isOn: s.limitResume,
            tooltip: "When a session stops because it hit its usage limit, type "
                + "continue into its terminal once the limit resets. Needs "
                + "the session to be in a terminal Dark Army can type into; "
                + "it gives up after three tries."))
        out.append(toggle(
            "Learn working commands per project",
            action: "set_repo_facts_enabled", isOn: s.repoFactsEnabled,
            tooltip: "When an agent runs a command that is not found and a "
                + "slightly different one works straight after, in three "
                + "separate sessions, Dark Army remembers the pair and tells "
                + "new sessions in that project at their start. Only the "
                + "commands agents typed are kept, never what they printed."))
        out.append(toggle(
            "Mark sessions stuck on the same failure",
            action: "set_stuck_turn_enabled", isOn: s.stuckTurnEnabled,
            tooltip: "When one turn runs the same failing step three times, the "
                + "session's row shows a stuck warning and its run-health line "
                + "turns amber. It clears when you type the next message. "
                + "Nothing is sent to the session."))
        out.append(toggle(
            "Suggest turning off unused tool servers",
            action: "set_tool_suggestions_enabled", isOn: s.toolSuggestionsEnabled,
            tooltip: "When a project's sessions stop using a tool server they "
                + "used before, for five sessions in a row, Dark Army files one "
                + "suggestion card in Prep with the reasons: at most one a day "
                + "per project, and never the same server twice. Dark Army "
                + "never changes any settings itself."))
        out.append(toggle(
            "Nudge a stuck session (needs the session channel)",
            action: "set_stuck_nudge_enabled", isOn: s.stuckNudgeEnabled,
            tooltip: "When a session is stuck on the same failure, a small, cheap "
                + "model checks it, and if it is fairly sure, Dark Army sends the "
                + "agent one short message to step back and try a different "
                + "approach, at most once per turn. It only reaches sessions "
                + "started with the session channel, and it never stops an agent "
                + "or answers a question for it."))

        out.append(divider("after-session"))

        out.append(toggle(
            "Dark Army may start sessions",
            action: "set_board_dispatch", isOn: s.boardDispatch,
            tooltip: "The one switch for Dark Army opening an assistant at all. "
                + "It covers Start on a board card, which opens that assistant "
                + "in the project's own terminal, and the + beside the usage "
                + "rings (+ Terminal), which opens one in a project you pick with no card "
                + "behind it. When off, no agent starts from Dark Army at all."))

        out.append(toggle(
            "The Chief Agent may rebuild and restart Dark Army",
            action: "set_chief_rebuilds", isOn: s.chiefRebuilds,
            tooltip: "Once finished work that changes the app is merged, the "
                + "Chief Agent has Dark Army rebuilt and restarted at a quiet "
                + "moment and tells you what is new. At most once an hour. "
                + "Off, only your own press rebuilds it. Only you can change "
                + "this."))

        out.append(toggle(
            "Fast track: a Lead makes small changes on main",
            action: "set_fast_track", isOn: s.fastTrack,
            tooltip: "A Lead may plan, make and commit a small change in one "
                + "run, with no Review & merge. Dark Army decides what is "
                + "small, runs the tests and has a second agent read it first. "
                + "Nothing is pushed. Only you can change this."))

        out.append(toggle(
            "Delivery Agent: puts its own fixes on main",
            action: "set_factory_fixes", isOn: s.factoryFixes,
            tooltip: "The Delivery Agent may build small repairs that shorten "
                + "waits, with no card and no Review & merge: one at a time, "
                + "three tries a day. Every test runs and a second agent reads "
                + "it first. Nothing is pushed, and each one can be taken "
                + "back. Off, it only watches and proposes, though it may "
                + "still run tests on this Mac. Only you can change this."))

        out.append(toggle(
            "Deploy: repairs a failed GitHub test by itself",
            action: "set_deploy_repairs", isOn: s.deployRepairs,
            tooltip: "When a test fails on GitHub after a deploy, the run "
                + "repairs it once and pushes again without asking. Off, it "
                + "says what failed and what it would change, and waits for "
                + "whoever pressed Deploy. Only you can change this."))

        out.append(submenu(
            "Pipeline", id: "submenu:pipeline",
            rows: [
                submenu(
                    "Agents per project",
                    id: "submenu:agents-per-project",
                    tooltip: "How many assistants may work at once in any one project. "
                        + "Above 1, two agents may edit the same files in one "
                        + "project; Dark Army no longer holds work back for that. "
                        + "This is the default: a project given its own dial "
                        + "on the pipeline heading keeps that instead.",
                    rows: parallelOptions(choices: parallelChoices,
                                          stored: s.boardParallel).map { option in
                        pick(option.label, action: "set_board_parallel",
                             value: .int(option.value),
                             selected: s.boardParallel == option.value)
                    }),
                toggle(
                    "Start queued cards automatically",
                    action: "set_board_autostart", isOn: s.boardAutostart,
                    tooltip: "When a project has no free place, the card waits its "
                        + "turn. On, Dark Army starts the next one as soon as a place "
                        + "frees. Off, it waits for your press — and says so on "
                        + "the card."),
                submenu(
                    "Where Start opens its terminal",
                    id: "submenu:board-launcher",
                    tooltip: "Where a started card's assistant runs. Dark Army's "
                        + "panel is a terminal Dark Army itself opens, drawn "
                        + "under the session and watchable from the phone. "
                        + "The Terminal app is an ordinary Terminal "
                        + "window you can move and resize; Dark Army cannot "
                        + "type into it, so answer questions and tidy up "
                        + "there. The choice changes the next Start and "
                        + "nothing already running.",
                    rows: launcherOptions.map { option in
                        pick(option.label, action: launcherAction,
                             value: .string(option.value),
                             selected: s.effectiveBoardLauncher == option.value,
                             tooltip: option.tooltip)
                    }),
                submenu(
                    "Load ceiling",
                    id: "submenu:load-ceiling",
                    tooltip: "How much of this Mac Dark Army's agents may use "
                        + "before it stops starting more. While the assistants "
                        + "it watches, everything they run and Dark Army itself "
                        + "use at least this share of the processor or the "
                        + "memory, a new card waits in the queue and says why; "
                        + "it starts once the load falls. The first card always "
                        + "starts, and nothing already running is stopped.",
                    rows: loadCeilingOptions.map { option in
                        pick(option.label, action: "set_board_load_ceiling",
                             value: .int(option.value),
                             selected: s.boardLoadCeiling == option.value)
                    }),
                submenu(
                    "Big test runs at once",
                    id: "submenu:suite-parallel",
                    tooltip: "How many big test runs may go side by side on "
                        + "this Mac. Two go together only when they are of "
                        + "different kinds and the Mac has room. A change "
                        + "counts for the next run.",
                    rows: suiteParallelOptions.map { option in
                        pick(option.label, action: "set_suite_parallel",
                             value: .int(option.value),
                             selected: s.suiteParallel == option.value)
                    }),
                submenu(
                    "Re-run checks GitHub never started",
                    id: "submenu:deploy-ci-reruns",
                    tooltip: "After DEPLOY pushes, it waits for the project's "
                        + "GitHub checks (a TestFlight build among them). A "
                        + "check GitHub gave no machine to — it fails after "
                        + "about 15 minutes without running a step — is run "
                        + "again this many times. A check that failed in its "
                        + "own build or tests is reported, never re-run. "
                        + "Dark Army's own TestFlight step follows the same "
                        + "rule. A project that restarts such checks by "
                        + "itself, as Dark Army's own does, is left to do so.",
                    rows: ciRerunOptions.map { option in
                        pick(option.label, action: "set_deploy_ci_reruns",
                             value: .int(option.value),
                             selected: s.deployCiReruns == option.value)
                    }),
                submenu(
                    "Default assistant",
                    id: "submenu:default-assistant",
                    tooltip: "The assistant a new card is given when nobody "
                        + "names one — the card you add here starts on it, and "
                        + "so does a card an agent or a goal's autopilot files. "
                        + "A card that already names an assistant keeps it.",
                    rows: defaultToolOptions.map { option in
                        pick(option.label, action: "set_default_tool",
                             value: .string(option.value),
                             selected: s.defaultTool == option.value)
                    }),
                // Dark Army's own small helpers (session names, importance
                // scores, grouping, Prepare) on the local model, or Claude.
                // Drawn only where the daemon lists a local choice, or one
                // is already set so it can be cleared (`docs/local-model.md`).
                // The stuck-turn judge stays on Claude.
                helpersLocalSubmenu(settings: s, localModels: localModels),
            ].compactMap { $0 }
                + missionLocalRows(settings: s, localModels: localModels,
                                   routerModels: routerModels,
                                   offer: missionLocal)))

        // The model router (`docs/local-model.md`, *The model router*): its
        // own group on Board, after Pipeline's helpers choice.
        out.append(modelRouterSubmenu(settings: s, section: modelRouter))

        // Split traffic (`docs/local-model.md`, *Split traffic*): which of a
        // Claude session's turns run on the local model.
        out.append(localSplitSubmenu(settings: s, localModels: localModels,
                                     section: localSplit))

        // Which Claude account the sessions Dark Army opens use
        // (`docs/launch-accounts.md`); drawn on Board after Pipeline.
        out.append(submenu(
            "Accounts", id: accountsGroupId,
            tooltip: "Which Claude subscription the sessions Dark Army opens "
                + "sign in as.",
            rows: accountRows(s)))

        // Scheduled maintenance (`docs/maintenance-runs.md`); drawn on Board
        // after Accounts. The switches come from the settings push (the
        // menu-bar app owns `preferences.json`), the lines from the daemon's
        // `maintenance` section, drawn verbatim.
        out.append(submenu(
            "Maintenance", id: "submenu:maintenance",
            tooltip: maintenanceTooltip,
            rows: maintenanceRows(s, maintenance, enrollment: enrollment)))

        // Absent, not empty, against a menu bar that sends no table.
        if models.available {
            out.append(submenu(
                "Agent models", id: agentModelsRowId,
                tooltip: agentModelsTooltip,
                rows: agentModelRows(models, root: nil)))
        }

        out.append(toggle(
            "Close the terminal when a card is done",
            action: "set_board_close_terminal", isOn: s.boardCloseTerminal,
            tooltip: "Moving a card to Done closes that assistant's terminal tab "
                + "outright — there is no undo. Where Dark Army cannot close it "
                + "(a Terminal window with more than one tab, or an assistant "
                + "it has no handle on), the tab is left alone."))

        // Lines or cards, one choice for the whole board
        // (13 Nov 2026, `BoardRowDensity`). The key is never renamed; the
        // action rides the stdin/stdout channel, no daemon table.
        out.append(toggle(
            "Show the board as lines",
            action: "set_board_compact", isOn: s.boardCompact,
            tooltip: "On, every card on the board is one line: its title, "
                + "project, state and one button. Click a line to open the "
                + "card's window. Off, the board is columns of cards."))

        // The view of epics, never their making: that is the next row.
        out.append(toggle(
            "Show cards in epics",
            action: "set_board_show_epics", isOn: s.boardShowEpics,
            tooltip: "On, Prep and Backlog show each epic as a box with its "
                + "cards. Off, they are one plain list, highest score first. "
                + "Only the view changes: epics and their cards stay."))

        // The order inside each column (`BoardSort`). Project is always
        // offered here; the View menu leaves it out under one project.
        let sort = BoardSort.named(s.boardSort)
        out.append(submenu(
            "Sort cards by", id: "submenu:board-sort",
            tooltip: sortTooltip,
            rows: BoardSort.allCases.map { one in
                pick(one.word, action: "set_board_sort",
                     value: .string(one.rawValue), selected: sort == one)
            }))
        out.append(toggle(
            "Turn the order round",
            action: "set_board_sort_turned", isOn: s.boardSortTurned,
            tooltip: sortTooltip))

        // Epics (`docs/epics.md`): the switch stops the after-filing and
        // twice-a-day runs; "Regroup now" works whatever it says.
        out.append(toggle(
            "Group new cards into epics automatically",
            action: "set_board_epics", isOn: s.boardEpics,
            tooltip: "Dark Army puts cards that belong together into an epic, "
                + "a few minutes after new ones arrive and twice a day. It works "
                + "whether epics are shown or not; Show cards in epics decides "
                + "what you see."))
        out.append(send("Regroup now", action: "regroup_epics"))
        out.append(info(EpicRegroupStatus.line(epicRegroup),
                        id: "info:epic-regroup"))

        // The one size dial, back on 25 Sep 2026: the four steps exist and
        // were reachable only by hand-editing `panel_scale`. The key is never
        // renamed; the action rides the stdin/stdout channel, no daemon table.
        out.append(submenu(
            "Window size", id: "submenu:panel-size",
            tooltip: "Grows the window's text, rows, faces and spacing together. "
                + "Does not change the colours.",
            rows: PanelScale.steps.map { step in
                pick(step.label, action: "set_panel_scale",
                     value: .int(step.percent),
                     selected: PanelScale.resolved(s.panelScale) == step.percent)
            }))

        // The Classic look switch (19 Dec 2026): the opaque look from before
        // Liquid Glass. A panel-only look, the cyber cursor's shape; the key
        // is never renamed and it is not one of the proposable settings.
        out.append(toggle(
            "Classic look", action: "set_classic_look", isOn: s.classicLook,
            tooltip: "The opaque look from before Liquid Glass. Older macOS always uses it."))
        out.append(SettingsRow(
            id: "custom:new-look", title: "New look",
            kind: .custom(.newLook),
            tooltip: "Try the parts of the new look on made-up data. No other screen changes."))

        // The cyber cursor's one switch (31 Oct 2026). The key is never
        // renamed; the action rides the stdin/stdout channel, no daemon table.
        out.append(submenu(
            "Hosted terminal", id: "submenu:terminal",
            rows: [
                toggle("Cyber cursor", action: "set_cyber_cursor", isOn: s.cyberCursor,
                       tooltip: "The Matrix-style cursor in Dark Army's own terminal: "
                           + "glyph rain on Enter, a sweep when the answer lands. "
                           + "Off is the plain cursor."),
                toggle(CommChat.preferenceTitle, action: CommChat.preferenceAction,
                       isOn: s.commChat, tooltip: "Lead Agents and the Chief Agent show as a chat. Off is the raw terminal."),
            ]))

        // Product analytics (`docs/analytics.md`). Sends nothing until a key
        // is written into ~/.dark-army/analytics.json; off drops the queue.
        out.append(submenu(
            "Analytics", id: "submenu:analytics",
            rows: [
                toggle("Share anonymous usage analytics", action: "set_analytics_enabled",
                       isOn: s.analyticsEnabled,
                       tooltip: "Counts which features are used and what fails, sent to "
                           + "your own PostHog project once you add its key. Never a "
                           + "title, a path, a prompt or anything you typed."),
                toggle("Review the numbers daily and suggest cards",
                       action: "set_analytics_review_enabled",
                       isOn: s.analyticsReviewEnabled,
                       tooltip: "Once a day, when Lead Agents is open and quiet, it "
                           + "reads your usage numbers and files up to three suggestion "
                           + "cards per project in Prep. Nothing is started, moved, "
                           + "merged or pushed. Needs read access to your PostHog "
                           + "project, and never runs while sharing usage analytics "
                           + "is off."),
            ]))

        out.append(submenu("Dictation", id: "submenu:dictation",
                           rows: dictationRows(s, recordingShortcut: recordingShortcut)))

        out.append(submenu("Talk by voice", id: "submenu:talk",
                           rows: talkRows(s, recordingTalkShortcut: recordingTalkShortcut,
                                          consent: talkConsent, clash: talkClash,
                                          registrationRefusal: talkRegistrationRefusal)))

        out.append(divider("after-board"))

        out.append(submenu("Projects", id: "submenu:projects",
                           rows: projectRows(enrollment, pack: s.agentPack,
                                             agentModels: models,
                                             deployRemotes: s.deployRemotes,
                                             quietRoots: s.quietRoots,
                                             agentIssueRoots: s.agentIssueRoots,
                                             githubNotes: githubNotes,
                                             packTicks: packTicks)))

        out.append(submenu("Devices", id: "submenu:devices",
                           rows: deviceRows(devices, lanAccess: s.lanAccess,
                                            remoteAccess: s.remoteAccess,
                                            relayWS: s.relayWS,
                                            batteryBuzzPercent: s.batteryBuzzPercent,
                                            magpieEnabled: s.magpieEnabled,
                                            magpieInstalled: s.magpieInstalled)))

        out.append(submenu("Security", id: "submenu:security",
                           rows: securityRows(security)))

        out.append(divider("after-projects"))

        out.append(submenu("Design system", id: "submenu:design-system", rows: [
            SettingsRow(id: "custom:design-system", title: "Open Signal workshop",
                        kind: .custom(.designSystem),
                        tooltip: "Explore and export Signal tokens and components"),
        ]))
        out.append(divider("after-design-system"))

        // Everything a person presses only when something is wrong, or only
        // on a development checkout, under one heading: the installers, the
        // launch line, the log, the build line and Rebuild. Restart and Quit
        // stay on the top level — they are how the app is left, not
        // diagnosed.
        var advanced: [SettingsRow] = [
            send(s.hooksInstalled ? "Reinstall hooks" : "Install hooks",
                 action: "install_hooks"),
        ]
        if s.agentPack.available {
            advanced.append(send("Re-sync agent packs", action: "resync_agent_packs"))
        }
        // What this launch actually did, in one line. Here as well as on
        // the first-run checklist, so it stays reachable after the checklist
        // has gone; pending results update in place through the context.
        advanced.append(info(FirstRunChecklist.launchLine(s.launch),
                             id: launchRowId))
        advanced.append(divider("advanced-log"))
        advanced.append(send("Open log", action: "open_log"))
        advanced.append(contentsOf: restoreRows(s.settingsRestore))
        // The desk key, for the person's own command-line tools. Drawn only
        // once the panel holds one, so a press never copies an empty string;
        // it asks first, because it puts a secret on the clipboard.
        if !context.deskToken.isEmpty {
            advanced.append(SettingsRow(
                id: deskTokenRowId,
                title: deskTokenTitle,
                kind: .custom(.copyDeskToken),
                tooltip: deskTokenTooltip,
                danger: true))
        }
        let line = buildLine(settings: s, context: context)
        if !line.isEmpty {
            advanced.append(info(line, id: "info:build", disabled: true))
        }
        if context.canRebuild {
            advanced.append(send(
                s.rebuilding ? "Rebuilding…" : RebuildControl.name,
                action: "rebuild",
                tooltip: RebuildControl.explanation(label: context.rebuildLabel),
                disabled: s.rebuilding))
        }
        out.append(submenu("Advanced", id: "submenu:advanced", rows: advanced))
        out.append(submenu(
            "Temporary folders", id: "submenu:temporary-folders",
            rows: scratchRows(report: scratchSpace, measuring: scratchMeasuring,
                              freeing: scratchFreeing,
                              note: scratchFreeNote)))

        out.append(divider("after-advanced"))

        out.append(send("Restart", action: "restart"))
        out.append(divider("before-quit"))
        out.append(send("Quit", action: "quit_app"))
        return out
    }

    /// Temporary folders' rows, in order: the total, what running agents
    /// use, what can be freed now, when it was measured, Measure again, Free
    /// and — once a press has answered — what it did. Drawn from the daemon's
    /// figures verbatim (`ScratchSpaceRules`); nothing here derives a number.
    static func scratchRows(report: ScratchSpaceReport?, measuring: Bool,
                            freeing: Bool, note: String) -> [SettingsRow] {
        var rows: [SettingsRow] = [
            info(ScratchSpaceRules.totalTitle(report, measuring: measuring),
                 id: "info:scratch-total"),
        ]
        if let r = report, r.available {
            rows.append(info(ScratchSpaceRules.keptTitle(r), id: "info:scratch-kept"))
            rows.append(info(ScratchSpaceRules.freeableTitle(r), id: "info:scratch-freeable"))
            rows.append(info(ScratchSpaceRules.measuredTitle(r), id: "info:scratch-measured"))
        }
        rows.append(SettingsRow(
            id: "custom:measureScratch", title: ScratchSpaceRules.measureTitle,
            kind: .custom(.measureScratch),
            disabled: measuring || freeing))
        rows.append(SettingsRow(
            id: "custom:freeScratch",
            title: ScratchSpaceRules.freeTitle(report, freeing: freeing),
            kind: .custom(.freeScratch),
            tooltip: ScratchSpaceRules.freeTooltip,
            disabled: !ScratchSpaceRules.canFree(report, measuring: measuring,
                                                 freeing: freeing),
            danger: true))
        if !note.isEmpty {
            rows.append(info(note, id: "info:scratch-freed"))
        }
        return rows
    }

    /// The Agent models page's row id, spelled once for the tests.
    static let agentModelsRowId = "submenu:agent-models"
    /// The per-project block's id prefix. Its own prefix, because
    /// `SettingsSearch.foldable` folds exactly these behind their heading:
    /// twenty-one chip runs per enrolled project would otherwise sit open
    /// between the pack rows and Un-enrol.
    static let projectAgentModelsPrefix = "submenu:project-agent-models:"
    /// What a chip says on hover, and what a search matches beside the
    /// name: which assistant and which slot the chip sets, so a search for
    /// `opus` finds each slot's chip and never one run reading `opus opus`.
    static func agentModelTooltip(provider: String, slot: String,
                                  root: String?) -> String {
        let where_ = root.map { " · \(($0 as NSString).lastPathComponent)" } ?? ""
        return "\(provider) · \(slotLabel(slot))\(where_)"
    }
    static let agentModelsTooltip =
        "Which model each assistant runs on: the main session Start, Refine "
        + "and Ask open, and each helper role the agent pack writes a brief "
        + "for. This is the machine-wide setup; a project under Projects may "
        + "say otherwise for any one choice. Default means the assistant's "
        + "own default. The line lands in a project's briefs on the next "
        + "pack install or the next launch."
    /// The chip that removes a project's own choice for a slot.
    static let inheritLabel = "Inherit"
    static let defaultModelLabel = "Default"
    static let agentModelAction = "set_agent_model"
    static let agentEffortAction = "set_agent_effort"
    static func agentEffortTooltip(provider: String, slot: String,
                                   root: String?) -> String {
        "\(agentModelTooltip(provider: provider, slot: slot, root: root)) · effort"
    }
    /// What a slot is called on its row. `main` is the session Dark Army
    /// opens; `worker` is the shunt skill's cheap helper (the model
    /// `bulk_read.py` / `code_write.py` run on, written into each project's
    /// `workers.json`); every other slot is a helper role by its brief's name.
    static func slotLabel(_ slot: String) -> String {
        switch slot {
        case "main": return "Builder session"
        case "chief": return "Chief Agent"
        case "lead": return "Lead Agents"
        case "refine": return "Planning session"
        case "review": return "Review session"
        case "worker": return "Shunt worker"
        default: return slot
        }
    }

    /// The kill switch's row, spelled once. The id is `SettingsSearch`'s key
    /// for the heading it lands under, and the menus' *Stop Everything…*
    /// opens it by this id.
    static let killRowId = "custom:killSwitch"
    /// The Copy desk key row under Advanced, spelled once for the tests.
    static let deskTokenRowId = "custom:copyDeskToken"

    // MARK: - Restore settings from the last-good copy

    static let restoreRowId = "custom:restoreSettings"
    static let restoreReasonRowId = "info:restoreSettingsReason"
    static let restoreNoteRowId = "info:restoreSettingsNote"
    static let restoreTitle = "Restore settings from the last-good copy"
    static let restoreUnreadable =
        "The last-good copy cannot be read, so there is nothing safe to put back."
    static let restoreSame = "The last-good copy already matches your settings."

    /// The row, only while a last-good copy exists; greyed with its reason
    /// when the copy cannot be read or already matches. The press carries the
    /// copy's stamp, and a changed copy drops the question.
    static func restoreRows(_ r: DaemonClient.SettingsRestore) -> [SettingsRow] {
        guard r.available else { return [] }
        var rows: [SettingsRow] = []
        if !r.readable || r.same {
            rows.append(SettingsRow(
                id: restoreRowId, title: restoreTitle,
                kind: .custom(.restoreSettings(stamp: r.stamp)),
                disabled: true))
            rows.append(info(r.readable ? restoreSame : restoreUnreadable,
                             id: restoreReasonRowId))
        } else {
            var tip = "Your current settings file is kept beside it first, "
                + "then Dark Army restarts."
            if !r.consentBack.isEmpty {
                tip += " These come back from the copy too: "
                    + r.consentBack.joined(separator: ", ") + "."
            }
            rows.append(SettingsRow(
                id: restoreRowId,
                title: restoreTitle,
                kind: .custom(.restoreSettings(stamp: r.stamp)),
                tooltip: tip,
                danger: true))
        }
        if !r.note.isEmpty {
            rows.append(info(r.note, id: restoreNoteRowId))
        }
        return rows
    }
    static let deskTokenTitle = "Copy desk key"
    static let deskTokenTooltip =
        "Puts Dark Army's desk key on the clipboard, for your own command-line "
        + "tools: export it as DARK_ARMY_DESK_TOKEN in the terminal that runs "
        + "them. It opens every action the panel can take, and Dark Army makes "
        + "a new one each time it starts. The key file on disk only closes "
        + "terminals and reads."
    /// The launch line's row id under Advanced.
    static let launchRowId = "info:launch"
    static let killTitle = "Stop everything…"
    static let killTooltip =
        "Stops everything of Dark Army's that is running on this Mac, at once: "
        + "this app and its daemon, the panel, the terminal host and every "
        + "session inside a terminal Dark Army itself opened, the helper Dark "
        + "Army runs inside each of your sessions, and any background helper. "
        + "There is no clean shutdown and no undo — open Dark Army again to "
        + "come back.\n\nAn assistant you started by hand in another app's "
        + "terminal (Terminal.app, VS Code) is left alone: that tab belongs to "
        + "that app, not to Dark Army. It carries on without it."

    /// Display titles of the top-level rows, with dividers as "—". The inventory
    /// test pins this so a rebuild cannot quietly drop or reorder a row.
    static func topLevelLabels(_ rows: [SettingsRow]) -> [String] {
        rows.map { row in
            if case .divider = row.kind { return "—" }
            return row.title
        }
    }

    /// Ids in display order, walking into submenus. Same ids in the same order
    /// means the host can update ticks in place; a mismatch rebuilds that menu.
    static func structureIds(_ rows: [SettingsRow]) -> [String] {
        rows.flatMap { row -> [String] in
            switch row.kind {
            case .submenu(_, let nested):
                return [row.id] + structureIds(nested)
            default:
                return [row.id]
            }
        }
    }

    static func flattened(_ rows: [SettingsRow]) -> [SettingsRow] {
        rows.flatMap { row -> [SettingsRow] in
            switch row.kind {
            case .submenu(_, let nested):
                return [row] + flattened(nested)
            default:
                return [row]
            }
        }
    }

    /// Build state and version as one string. Either half may be missing: a
    /// release build with no source beside it has no staleness to report, and
    /// an unstamped one has no version.
    static func buildLine(settings: DaemonClient.Settings,
                          context: DaemonClient.PanelContext) -> String {
        let build = context.build
        let version = settings.version
        if build.isEmpty { return version.isEmpty ? "" : "Version \(version)" }
        return version.isEmpty ? build : "\(build) — \(version)"
    }

    // MARK: - Construction helpers
    //
    // Module-internal rather than private: `SettingsProjectRows.swift` and
    // `SettingsDeviceRows.swift` build their rows with the same seven.

    static let noButtonsNote =
        "This build cannot show buttons on notifications. Click one to open the question."

    /// Under the pause's switch: until when, or what it does.
    static func pauseHint(until: Double) -> String {
        guard until > 0 else {
            return "No sound and no notification from agents on this Mac. What waits "
                + "is still listed, and security messages still come."
        }
        return "Until \(WindowLinkRule.stamp(Date(timeIntervalSince1970: until))). "
            + "What waits is still listed."
    }

    static func toggle(_ title: String, action: String, isOn: Bool,
                               tooltip: String = "") -> SettingsRow {
        SettingsRow(id: "toggle:\(action)", title: title,
                    kind: .toggle(action: action, isOn: isOn), tooltip: tooltip)
    }

    static func send(_ title: String, action: String,
                             value: SettingsRow.SendValue? = nil,
                             tooltip: String = "",
                             disabled: Bool = false) -> SettingsRow {
        SettingsRow(id: "send:\(action)", title: title,
                    kind: .send(action: action, value: value),
                    tooltip: tooltip, disabled: disabled)
    }

    static func pick(_ label: String, action: String,
                             value: SettingsRow.SendValue,
                             selected: Bool,
                             tooltip: String = "") -> SettingsRow {
        // Bare label: StayOpenToggleView draws the check, the same as a
        // checkbox. A "✓  " prefix here would double it.
        SettingsRow(
            id: "pick:\(action):\(pickId(value))",
            title: label,
            kind: .pick(action: action, value: value, selected: selected),
            tooltip: tooltip)
    }

    static func pickId(_ value: SettingsRow.SendValue) -> String {
        switch value {
        case .bool(let flag): return flag ? "true" : "false"
        case .int(let number): return String(number)
        case .string(let text): return text
        case .map(let record):
            // Sorted, so the id is stable whatever order the record was built in.
            return record.keys.sorted().map { "\($0)=\(record[$0] ?? "")" }
                .joined(separator: ";")
        }
    }

    // MARK: - Agent models

    /// One block per provider; inside it one `info` row naming the slot,
    /// then the chip run: `Inherit` first on a project's rows, `Default`,
    /// then every allowed name. The `info` row is what keeps six slots from
    /// merging into one chip run (`SettingsSearch.items` joins consecutive
    /// picks sharing an action). `root` nil is the machine-wide page.
    static func agentModelRows(_ models: DaemonClient.AgentModels,
                               root: String?) -> [SettingsRow] {
        let suffix = root.map { ":\($0)" } ?? ""
        return DaemonClient.AgentModels.providers.map { provider in
            var rows: [SettingsRow] = []
            for slot in models.slots {
                rows.append(info(slotLabel(slot),
                                 id: "info:agent-model:\(provider):\(slot)\(suffix)"))
                let chosen = root.map {
                    models.override(root: $0, provider: provider, slot: slot)
                } ?? models.chosen(provider: provider, slot: slot)
                var base = ["provider": provider, "slot": slot]
                if let root { base["root"] = root }
                let help = agentModelTooltip(provider: provider, slot: slot, root: root)
                if root != nil {
                    var value = base
                    value["model"] = "inherit"
                    rows.append(pick(inheritLabel, action: agentModelAction,
                                     value: .map(value), selected: chosen == nil,
                                     tooltip: help))
                }
                var defaultValue = base
                defaultValue["model"] = ""
                rows.append(pick(defaultModelLabel, action: agentModelAction,
                                 value: .map(defaultValue), selected: chosen == "",
                                 tooltip: help))
                for name in models.allowed(provider: provider, slot: slot) {
                    var value = base
                    value["model"] = name
                    rows.append(pick(name, action: agentModelAction,
                                     value: .map(value), selected: chosen == name,
                                     tooltip: help))
                }
                // The effort beside the model, only where the menu bar lists
                // levels for this slot: its own info row (so the two pick
                // runs never merge) and an Inherit / Default / levels run on
                // its own action, `{provider, slot, effort, root?}`.
                let levels = models.allowedEfforts(provider: provider, slot: slot, root: root)
                if !levels.isEmpty {
                    rows.append(info("\(slotLabel(slot)) effort",
                                     id: "info:agent-effort:\(provider):\(slot)\(suffix)"))
                    let picked = root.map {
                        models.effortOverride(root: $0, provider: provider, slot: slot)
                    } ?? models.chosenEffort(provider: provider, slot: slot)
                    let effortHelp = agentEffortTooltip(provider: provider, slot: slot,
                                                        root: root)
                    if root != nil {
                        var value = base
                        value["effort"] = "inherit"
                        rows.append(pick(inheritLabel, action: agentEffortAction,
                                         value: .map(value), selected: picked == nil,
                                         tooltip: effortHelp))
                    }
                    var defaultEffort = base
                    defaultEffort["effort"] = ""
                    rows.append(pick(defaultModelLabel, action: agentEffortAction,
                                     value: .map(defaultEffort), selected: picked == "",
                                     tooltip: effortHelp))
                    for level in levels {
                        var value = base
                        value["effort"] = level
                        rows.append(pick(level, action: agentEffortAction,
                                         value: .map(value), selected: picked == level,
                                         tooltip: effortHelp))
                    }
                }
            }
            return submenu(provider, id: "submenu:agent-models:\(provider)\(suffix)",
                           rows: rows)
        }
    }

    /// The Security group: how many burst alerts are open off the phone
    /// doors' access log, and the window that lists the log. The count is
    /// stated in words; an older daemon (no section) or one whose log failed
    /// to open says the log is unavailable rather than pretending it is quiet.
    static func securityRows(_ security: SecuritySection) -> [SettingsRow] {
        let line: String
        if !security.available {
            line = "Refused tries have not been reported yet"
        } else {
            let open = security.alerts.count
            switch open {
            case 0: line = "No open alerts"
            case 1: line = "1 open alert"
            default: line = "\(open) open alerts"
            }
        }
        return [
            info(line, id: "info:security"),
            SettingsRow(id: "custom:accessLog", title: "Every refused try",
                        kind: .custom(.accessLog),
                        tooltip: "The access log: every refused attempt to reach Dark Army over "
                            + "the phone doors, with when, where from and why."),
        ]
    }

    static let maintenanceTooltip =
        "Small chores Dark Army runs by itself at night: a docs check and a "
        + "survey of leftover work folders. Each opens a read-only session, "
        + "writes a report you can read in Reports, and may suggest one card "
        + "in Prep. The full test run opens no session: it runs every test and "
        + "files a card only when one fails. Nothing here starts work, merges "
        + "or pushes, or runs while \"Dark Army may start sessions\" is off. "
        + "The chores that open a session also wait while the five-hour "
        + "window is busier than a light share."

    /// The start hours the night window offers (00 to 06).
    static let maintenanceHours: [Int] = Array(0...6)

    /// The Maintenance group: the master switch (off until you turn it on),
    /// one switch per chore with the daemon's one line under it, and the
    /// start hour. A chore the daemon does not list (an older Mac) still
    /// gets its switch; its line says so.
    static func maintenanceRows(_ s: DaemonClient.Settings,
                                _ section: MaintenanceSection,
                                enrollment: Enrollment? = nil) -> [SettingsRow] {
        var rows: [SettingsRow] = []
        // Chores run only in Dark Army's own checkout, so the line above the
        // switch is that project's hard rules, in the daemon's words: how
        // many checkable rules are only asked for before the night runs.
        if let enrollment,
           let own = enrollment.checklist?.ownCheckoutRoots.sorted().first {
            let line = enrollment.readiness?.summary(for: own)?.rules?.line ?? ""
            rows.append(info(
                line.isEmpty ? "Hard rules · not measured yet"
                             : "Hard rules · \(line)",
                id: "info:maintenance-hardrules"))
            rows.append(SettingsRow(
                id: "custom:hardRules:maintenance:\(own)",
                title: "See the rules",
                kind: .custom(.hardRules(root: own, via: "maintenance")),
                tooltip: "A warning, never a gate: the chores run whatever "
                    + "this says."))
        }
        rows.append(
            toggle("Run maintenance at night",
                   action: "set_maintenance", isOn: s.maintenanceEnabled,
                   tooltip: "Off until you turn it on. On, each switched-on "
                       + "chore below runs inside the night window, at most "
                       + "once a day."))
        let chores: [(id: String, title: String, action: String, isOn: Bool)] = [
            ("docs", "Docs check", "set_maintenance_docs", s.maintenanceDocs),
            ("sweep", "Leftover folders", "set_maintenance_sweep", s.maintenanceSweep),
            ("crew", "Crew check", "set_maintenance_crew", s.maintenanceCrew),
            ("full_tests", "Full test run", "set_maintenance_full_tests",
             s.maintenanceFullTests),
        ]
        for chore in chores {
            rows.append(toggle(chore.title, action: chore.action, isOn: chore.isOn))
            let line = section.chore(id: chore.id)?.line ?? ""
            rows.append(info(line.isEmpty ? "No report from this Mac yet" : line,
                             id: "info:maintenance-\(chore.id)"))
        }
        rows.append(submenu(
            "Start hour", id: "submenu:maintenance-hour",
            tooltip: "The night window opens at this hour, local time, and "
                + "stays open for four hours. There is no catch-up later in "
                + "the day. Set at the desk; the phone cannot change it.",
            rows: maintenanceHours.map { hour in
                pick(String(format: "%02d:00", hour), action: "set_maintenance_hour",
                     value: .int(hour), selected: s.maintenanceHour == hour)
            }))
        return rows
    }

    static func info(_ title: String, id: String,
                             disabled: Bool = true) -> SettingsRow {
        SettingsRow(id: id, title: title, kind: .info, disabled: disabled)
    }

    static func divider(_ key: String) -> SettingsRow {
        SettingsRow(id: "divider:\(key)", title: "", kind: .divider)
    }

    static func submenu(_ title: String, id: String,
                                tooltip: String = "",
                                rows: [SettingsRow]) -> SettingsRow {
        SettingsRow(id: id, title: title,
                    kind: .submenu(title: title, rows: rows), tooltip: tooltip)
    }

    private static func channelHelp(_ s: DaemonClient.Settings) -> String {
        let base = "Answer a session's permission prompts in Dark Army, reply to it "
            + "from the panel, and let it write its own board cards."
        if s.channelCommand.isEmpty { return base }
        return base + "\n\nStart a session with:\n\(s.channelCommand)"
    }

    private static func dictationRows(_ s: DaemonClient.Settings,
                                      recordingShortcut: Bool) -> [SettingsRow] {
        let recordTitle: String
        if recordingShortcut {
            recordTitle = "Press the dictation shortcut…"
        } else if s.dictationShortcutLabel.isEmpty {
            recordTitle = "Record shortcut…"
        } else {
            recordTitle = "\(s.dictationShortcutLabel) — record again"
        }
        var rows: [SettingsRow] = [
            SettingsRow(
                id: "custom:recordShortcut",
                title: recordTitle,
                kind: .custom(.recordShortcut),
                tooltip: "The hotkey MacWhisper is bound to. Dark Army holds it while you "
                    + "press Dictate."),
        ]
        if !s.macwhisperInstalled {
            rows.append(info("MacWhisper is not in Applications",
                             id: "info:macwhisper"))
        }
        if !s.accessibilityTrusted {
            rows.append(divider("dictation-access"))
            rows.append(send(
                "Open Accessibility Settings",
                action: "open_accessibility_settings",
                tooltip: "Dark Army needs permission to press keys on your behalf."))
        }
        return rows
    }

    /// The "Talk by voice" group: the switch, the key, and a line
    /// for each thing that can keep it from working — the Mac's own use of
    /// the combo, another app holding it, a refused permission.
    static func talkRows(_ s: DaemonClient.Settings,
                         recordingTalkShortcut: Bool,
                         consent: TalkConsent,
                         clash: Bool,
                         registrationRefusal: String = "") -> [SettingsRow] {
        let recordTitle = recordingTalkShortcut
            ? "Press the new shortcut…"
            : "\(s.talkShortcut.label) — record again"
        var rows: [SettingsRow] = [
            toggle("Hold a key to talk", action: "set_talk_enabled",
                   isOn: s.talkEnabled,
                   tooltip: "Hold the key in any app, speak, let go. Speech is recognised "
                       + "on this Mac and the words go to the Chief Agent's chat, "
                       + "or Lead Agents' when the switch below is off."),
            toggle("Talk goes to the Chief Agent", action: "set_talk_to_chief",
                   isOn: s.talkToChief,
                   tooltip: "On: the key talks to the Chief Agent, and opens him if he is "
                       + "closed. Off: it talks to Lead Agents."),
            SettingsRow(
                id: "custom:recordTalkShortcut",
                title: recordTitle,
                kind: .custom(.recordTalkShortcut),
                tooltip: "The key you hold to talk. It needs at least one modifier."),
        ]
        if clash {
            rows.append(info("The Mac uses this key to switch keyboard languages. Record "
                             + "another, or turn that off in Keyboard Shortcuts.",
                             id: "info:talk-clash"))
        }
        if !registrationRefusal.isEmpty {
            rows.append(info(registrationRefusal, id: "info:talk-registration"))
        }
        if consent == .denied {
            rows.append(info("The Mac has not allowed the microphone or speech recognition "
                             + "for Dark Army.", id: "info:talk-consent"))
            rows.append(SettingsRow(
                id: "custom:openPrivacySettings",
                title: "Open Privacy Settings",
                kind: .custom(.openPrivacySettings),
                tooltip: "Allow Dark Army under Microphone and Speech Recognition."))
        }
        return rows
    }

    static func relativeSpan(_ seconds: Double) -> String {
        let value = max(0, seconds)
        if value < 90 { return "\(Int(value.rounded()))s" }
        if value < 5400 { return "\(Int((value / 60).rounded()))m" }
        if value < 172_800 { return "\(Int((value / 3600).rounded()))h" }
        return "\(Int((value / 86400).rounded()))d"
    }
}
