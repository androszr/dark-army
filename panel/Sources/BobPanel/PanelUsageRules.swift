import Foundation

/// The pure half of the panel's own usage notes (`PanelUsage`,
/// `docs/analytics.md`). Foundation only: no view, no client, no clock of its
/// own. Every enum below is written `case name = "raw"`, one per line, because
/// `host/tests/test_panel_analytics.py` reads this file and compares each set
/// with `host/dark_army_daemon/panel_analytics.py`, the daemon's allow-list. A
/// raw value here that the allow-list does not know is dropped by the daemon,
/// so the two move together.

/// The view on show. Derived from what the panel draws, never held twice.
enum PanelScreen: String {
    case dashboard = "dashboard"
    case board = "board"
    case detailSummary = "detail_summary"
    case detailCard = "detail_card"
    case detailChat = "detail_chat"
    case detailTerminal = "detail_terminal"
    case terminals = "terminals"
    case terminalsGit = "terminals_git"
    case comm = "comm"
    case history = "history"
    case reports = "reports"
    case libraryPlans = "library_plans"
    case libraryKnowledge = "library_knowledge"
    case libraryRules = "library_rules"
    case libraryMagpie = "library_magpie"
    case autopilot = "autopilot"
    case autopilotLessons = "autopilot_lessons"
    case scouting = "scouting"
    case agents = "agents"
    case testMachines = "test_machines"
    case costs = "costs"
    /// The Chief Agent's page on its Queue side.
    case chiefQueue = "chief_queue"
    case other = "other"
}

/// The right-hand rail's state.
enum PanelRail: String {
    case inbox = "inbox"
    case agents = "agents"
    case map = "map"
    case hidden = "hidden"
    /// The Chief Agent's column on its Queue side.
    case chiefQueue = "chief_queue"
}

/// How a view was reached.
enum PanelVia: String {
    case click = "click"
    case key = "key"
    case palette = "palette"
    case dashboard = "dashboard"
    case inbox = "inbox"
    case banner = "banner"
    case chip = "chip"
    case back = "back"
    case `return` = "return"
    case launch = "launch"
    case menu = "menu"
}

enum WindowShownHow: String {
    case toggle = "toggle"
    case banner = "banner"
    case dock = "dock"
    case boardRequest = "board_request"
    case launch = "launch"
    case stripMenu = "strip_menu"
    case dockMenu = "dock_menu"
    case other = "other"
}

enum WindowHiddenHow: String {
    case escape = "escape"
    case close = "close"
    case toggle = "toggle"
    case jump = "jump"
    case quit = "quit"
    case other = "other"
}

enum CardVerbEvent: String {
    case start = "start"
    case startHere = "start_here"
    case startUnplanned = "start_unplanned"
    case approve = "approve"
    case refine = "refine"
    case done = "done"
    case reviewed = "reviewed"
    case reviewMerge = "review_merge"
    case reviewRun = "review_run"
    case merge = "merge"
    case fix = "fix"
    case promote = "promote"
    case unqueue = "unqueue"
    case queueSooner = "queue_sooner"
    case queueLater = "queue_later"
    case queueNext = "queue_next"
    case mergeNext = "merge_next"
    case reset = "reset"
    case delete = "delete"
    case moveBacklog = "move_backlog"
    case moveInProgress = "move_in_progress"
    case undo = "undo"
    case ask = "ask"
    case message = "message"
    case manualPassed = "manual_passed"
    case manualFailed = "manual_failed"
    case manualClear = "manual_clear"
    case startWhenPlanned = "start_when_planned"
    case startBatch = "start_batch"
    case refineBatch = "refine_batch"
    case startEpic = "start_epic"
    case reviewMergeAll = "review_merge_all"
    case clearDone = "clear_done"
    case leaveBatch = "leave_batch"
    case movePrep = "move_prep"
    case moveUp = "move_up"
    case moveDown = "move_down"
    case copyTitle = "copy_title"
    case mergeBatch = "merge_batch"
}

enum CardVia: String {
    case tile = "tile"
    case cardWindow = "card_window"
    case menu = "menu"
    case drop = "drop"
    case batch = "batch"
    case row = "row"
    case library = "library"
    case contextMenu = "context_menu"
    case key = "key"
    case chat = "chat"
}

enum SessionVerb: String {
    case jump = "jump"
    case dismiss = "dismiss"
    case stop = "stop"
    case delete = "delete"
    case closeTerminal = "close_terminal"
    case lowPriority = "low_priority"
    case switchLocal = "switch_local"
    case reply = "reply"
    case answer = "answer"
    case inboxDismiss = "inbox_dismiss"
    case inboxDismissAll = "inbox_dismiss_all"
}

enum SessionVia: String {
    case key = "key"
    case button = "button"
    case palette = "palette"
    case inbox = "inbox"
}

enum SettingsVia: String {
    case open = "open"
    case sidebar = "sidebar"
    case key = "key"
    case search = "search"
    case palette = "palette"
}

/// Where a setting was changed from.
enum SettingPlace: String {
    case settings = "settings"
    case viewMenu = "view_menu"
    /// A proposed setting applied from Needs you.
    case needsYou = "needs_you"
}

enum SettingControl: String {
    case toggle = "toggle"
    case pick = "pick"
    case action = "action"
}

/// What a press held for its undo window, then taken back, was for.
enum UndoAction: String {
    case answer = "answer"
    case start = "start"
    case done = "done"
    case merge = "merge"
    case followUp = "follow_up"
    case plan = "plan"
    case planIdeas = "plan_ideas"
    case move = "move"
    case pause = "pause"
    case other = "other"
}

enum PanelReadKind: String {
    case state = "state"
    case events = "events"
    case card = "card"
    case reports = "reports"
    case plans = "plans"
    case autopilot = "autopilot"
    case history = "history"
    case projectGit = "project_git"
    case knowledge = "knowledge"
    case hardRules = "hard_rules"
    case scouting = "scouting"
}

enum RequestReason: String {
    case refused = "refused"
    case conflict = "conflict"
    case tooLarge = "too_large"
    case rate = "rate"
    case server = "server"
    case noAnswer = "no_answer"
    case other = "other"
}

enum PanelUsageRules {
    /// A stamp ("this press came by key") is good for one second; after that
    /// the next change reads as a click.
    static let stampSeconds: TimeInterval = 1
    /// A dwell under this is a click-through and is not sent.
    static let minimumDwell: TimeInterval = 1
    /// Once per kind and reason per this many seconds.
    static let throttleSeconds: TimeInterval = 600
    static let heldCapacity = 100
    static let heldSeconds: TimeInterval = 3600

    /// The screen the panel draws, from the inputs it is already derived from.
    static func screen(dashboardOpen: Bool, pane: RailLayout.LeftPane,
                       detailTab: DetailTab, terminalsMission: Bool,
                       terminalsGit: Bool, library: PanelScreen = .reports,
                       scout: Bool = false, lessons: Bool = false,
                       chiefQueue: Bool = false) -> PanelScreen {
        if dashboardOpen { return .dashboard }
        switch pane {
        case .board: return .board
        case .detail:
            switch detailTab {
            case .summary: return .detailSummary
            case .card: return .detailCard
            case .chat: return .detailChat
            case .terminal: return .detailTerminal
            }
        case .history: return .history
        case .reports: return library
        case .autopilot: return lessons ? .autopilotLessons : .autopilot
        case .agents: return .agents
        case .testMachines: return .testMachines
        case .costs: return .costs
        case .terminals:
            if terminalsMission { return chiefQueue ? .chiefQueue : scout ? .scouting : .comm }
            if terminalsGit { return .terminalsGit }
            return .terminals
        }
    }

    /// The rail: the panel's `Tab` raw value ("Inbox", "Agents", "Map"), or
    /// hidden. A tucked page keeps the rail on whatever it showed; the caller
    /// passes that tab.
    static func rail(tab: String, hidden: Bool, chiefQueue: Bool = false) -> PanelRail {
        if hidden { return .hidden }
        if chiefQueue { return .chiefQueue }
        switch tab {
        case "Inbox": return .inbox
        case "Map": return .map
        default: return .agents
        }
    }

    /// The board column's wire word for the closed set the allow-list knows.
    static func column(_ raw: String?) -> String {
        switch raw {
        case "prep", "backlog", "queue", "in_progress", "done": return raw ?? "other"
        default: return "other"
        }
    }

    static func reason(status: Int) -> RequestReason {
        switch status {
        case 0: return .noAnswer
        case 401, 403: return .refused
        case 409: return .conflict
        case 413: return .tooLarge
        case 429: return .rate
        case 500...599: return .server
        default: return .other
        }
    }

    static func clampSeconds(_ seconds: TimeInterval, max: Int) -> Int {
        guard seconds.isFinite, seconds > 0 else { return 0 }
        return Swift.min(max, Int(seconds))
    }

    /// How a change was reached: the stamp when it is under a second old,
    /// else a click.
    static func via(stamp: (via: PanelVia, at: Date)?, now: Date) -> PanelVia {
        guard let stamp, now.timeIntervalSince(stamp.at) <= stampSeconds,
              now >= stamp.at else { return .click }
        return stamp.via
    }

    /// A code identifier: lowercase, digits and `_`, 2 to 48 characters. The
    /// daemon applies the same pattern (`panel_analytics.IDENTIFIER`).
    static func identifier(_ raw: String?) -> String? {
        guard let raw, (2...48).contains(raw.utf8.count) else { return nil }
        let bytes = Array(raw.utf8)
        guard let first = bytes.first, first >= 97, first <= 122 else { return nil }
        for byte in bytes {
            let letter = byte >= 97 && byte <= 122
            let digit = byte >= 48 && byte <= 57
            if !(letter || digit || byte == 95) { return nil }
        }
        return raw
    }

    /// The shortcut's name, or nil for the four arrows (they ride
    /// `arrow_moves`).
    static func shortcut(for intent: TriageIntent) -> String? {
        switch intent {
        case .up, .down, .left, .right: return nil
        case .nextTab: return "next_tab"
        case .prevTab: return "prev_tab"
        case .back, .leavePlace: return "back"
        case .open: return "open"
        case .jump: return "jump"
        case .dismiss: return "dismiss"
        case .stop: return "stop"
        case .retire: return "retire"
        case .wrapUp: return "wrap_up"
        case .focusFilter: return "focus_filter"
        case .clearFilter: return "clear_filter"
        case .toggleKeys: return "toggle_keys"
        case .endEditing: return "end_editing"
        case .deselect: return "deselect"
        case .closeList: return "close_list"
        case .showSummary: return "show_summary"
        case .showCard: return "show_card"
        case .showChat: return "show_chat"
        case .showTerminal: return "show_terminal"
        case .window(let command): return WindowCommands.row(command)?.analytics
        }
    }

    /// Once per key per `throttleSeconds`. A refused call is counted.
    struct Throttle {
        private var last: [String: Date] = [:]
        private(set) var suppressed = 0

        mutating func allow(_ key: String, now: Date) -> Bool {
            if let at = last[key], now >= at,
               now.timeIntervalSince(at) < PanelUsageRules.throttleSeconds {
                suppressed += 1
                return false
            }
            last[key] = now
            return true
        }

        mutating func resetSuppressed() { suppressed = 0 }
    }

    /// One event waiting for the desk token or a daemon that answers.
    struct Held {
        let event: String
        let props: [String: Any]
        let made: Date
    }

    /// The in-memory hold: at most 100 events, none older than an hour,
    /// oldest dropped first. Never persisted.
    struct HeldEvents {
        private(set) var items: [Held] = []

        var count: Int { items.count }

        mutating func append(_ held: Held, now: Date) {
            items.append(held)
            prune(now: now)
        }

        /// Everything still young enough, oldest first; the hold empties.
        mutating func drain(now: Date) -> [Held] {
            prune(now: now)
            defer { items = [] }
            return items
        }

        private mutating func prune(now: Date) {
            items.removeAll { now.timeIntervalSince($0.made) > PanelUsageRules.heldSeconds }
            if items.count > PanelUsageRules.heldCapacity {
                items.removeFirst(items.count - PanelUsageRules.heldCapacity)
            }
        }
    }
}
