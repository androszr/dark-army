import Foundation

/// The phone's own usage notes, as rules (`docs/phone-contract.md`, *The
/// phone counts its own use, and the Mac decides*). Foundation only, so the
/// host tests and `PhoneAnalyticsTests` can run every rule without a view.
/// Nothing here names a title, a project, a session or anything typed: a
/// note is an enum word, a number or a bool, and the Mac checks each against
/// its own closed list (`phone_analytics.py`) before sending it on.

/// The screens a person can be on. The raw values equal `PHONE_SCREENS` in
/// `phone_analytics.py`, byte for byte and in order.
enum PhoneScreen: String, CaseIterable {
    case dashboard, fleet, board, chief, comm, menu
    case menuHistory = "menu_history"
    case menuScouting = "menu_scouting"
    case menuChecks = "menu_checks"
    case menuPlans = "menu_plans"
    case menuRebuild = "menu_rebuild"
    case menuDesignSystem = "menu_design_system"
    case menuTerminals = "menu_terminals"
    case menuFiles = "menu_files"
    case menuFlags = "menu_flags"
    case menuAutopilot = "menu_autopilot"
    case menuMap = "menu_map"
    case menuYourMac = "menu_your_mac"
    case roadStage = "road_stage"
    case menuMagpie = "menu_magpie"
    case usage, profile, costs
    case needsYou = "needs_you"
    case chiefQuestions = "chief_questions"
    case composer
    case sheetAgent = "sheet_agent"
    case sheetCard = "sheet_card"
    case sheetCatchUp = "sheet_catch_up"
    case sheetDecision = "sheet_decision"
    case sheetWorkFile = "sheet_work_file"
    case sheetNotification = "sheet_notification"
    case sheetAgentSide = "sheet_agent_side"
    case agentChat = "agent_chat"
    case agentDetails = "agent_details"
    case agentTerminal = "agent_terminal"
    case newTerminal = "new_terminal"
    case newLook = "new_look"
    case search
    case ship, epic
    case boardSelect = "board_select"
    case project
    case libraryReports = "library_reports"
    case libraryNotes = "library_notes"
    case quickDecisions = "quick_decisions"
    case manualCheck = "manual_check"
    case reportAgents = "report_agents"
    case reportTiming = "report_timing"
    case other
}

/// One note. `at` is the phone's clock, seconds since 1970, when it
/// happened; the send turns it into an age so the Mac never reads the
/// phone's clock. `id` is the phone's own bookkeeping and is never sent.
struct PhoneAnalyticsEvent: Codable, Equatable {
    var id = UUID().uuidString
    var name = ""
    var props: [String: PhoneAnalyticsValue] = [:]
    var at: Double = 0

    enum CodingKeys: String, CodingKey { case id, name, props, at }

    init(name: String, props: [String: PhoneAnalyticsValue], at: Double) {
        self.name = name
        self.props = props
        self.at = at
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decodeIfPresent(String.self, forKey: .id)) ?? UUID().uuidString
        name = (try? c.decodeIfPresent(String.self, forKey: .name)) ?? ""
        props = (try? c.decodeIfPresent([String: PhoneAnalyticsValue].self, forKey: .props)) ?? [:]
        at = (try? c.decodeIfPresent(Double.self, forKey: .at)) ?? 0
    }
}

/// A property's value: a word, a whole number or a bool, never more.
enum PhoneAnalyticsValue: Codable, Equatable {
    case word(String)
    case number(Int)
    case flag(Bool)

    init(from decoder: Decoder) throws {
        let one = try decoder.singleValueContainer()
        if let flag = try? one.decode(Bool.self) { self = .flag(flag); return }
        if let number = try? one.decode(Int.self) { self = .number(number); return }
        self = .word((try? one.decode(String.self)) ?? "")
    }

    func encode(to encoder: Encoder) throws {
        var one = encoder.singleValueContainer()
        switch self {
        case .word(let word): try one.encode(word)
        case .number(let number): try one.encode(number)
        case .flag(let flag): try one.encode(flag)
        }
    }

    /// The JSON the sealed request carries.
    var json: Any {
        switch self {
        case .word(let word): return word
        case .number(let number): return number
        case .flag(let flag): return flag
        }
    }
}

/// How a screen was reached, for `phone_screen_viewed` and a card's open.
enum PhoneArrival: String {
    case tap, link, notification, restore, swipe
}

enum PhoneAnalyticsRules {
    /// The queue never grows past this; the oldest note goes first.
    static let maxQueue = 200
    /// At most this many notes in one send (16 KB fits with room).
    static let maxBatch = 50
    /// The gap between sends, doubled by each failure in a row.
    static let flushGap: TimeInterval = 120
    /// The shorter gap once a full batch is waiting.
    static let fullBatchGap: TimeInterval = 30
    static let backoffCap: TimeInterval = 900
    static let maxDurationSeconds = 3600
    /// A failure of one kind for one reason is noted at most this often.
    static let failureThrottle: TimeInterval = 600

    /// The screen on top: a sheet over an overlay over a menu section over
    /// a tab. All four arrive as the words the app already uses (a sheet
    /// kind's raw value, an overlay's screen word, a menu section's raw
    /// value, a tab's raw value). Three menu sections are named exceptions:
    /// `usage` reports `usage`, `comm` reports `comm` and `fleet` reports
    /// `fleet` (the words those tabs used); the Chief Agent tab reports `chief`.
    static func derive(sheet: String?, overlay: String?, menu: String?, tab: String) -> PhoneScreen {
        // The agent sheet's Chat, Details and terminal are screens of their
        // own, over the sheet they open in.
        if let overlay, overlay.hasPrefix("agent_"), sheet == "agent" {
            return PhoneScreen(rawValue: overlay) ?? .other
        }
        if let sheet, !sheet.isEmpty {
            return PhoneScreen(rawValue: "sheet_" + snake(sheet)) ?? .other
        }
        if let overlay, !overlay.isEmpty {
            return PhoneScreen(rawValue: overlay) ?? .other
        }
        if let menu, !menu.isEmpty {
            if menu == "usage" { return .usage }
            if menu == "comm" { return .comm }
            if menu == "fleet" { return .fleet }
            return PhoneScreen(rawValue: "menu_" + snake(menu)) ?? .other
        }
        return PhoneScreen(rawValue: tab) ?? .other
    }

    /// `catchUp` → `catch_up`.
    static func snake(_ word: String) -> String {
        var out = ""
        for ch in word {
            if ch.isUppercase { out.append("_"); out.append(contentsOf: String(ch).lowercased()) }
            else { out.append(ch) }
        }
        return out
    }

    /// The queue as the cap leaves it: the newest `maxQueue`, in order.
    static func trim(_ events: [PhoneAnalyticsEvent]) -> [PhoneAnalyticsEvent] {
        events.count > maxQueue ? Array(events.suffix(maxQueue)) : events
    }

    /// `base` doubled once per failure in a row, never past 15 minutes.
    static func gap(base: TimeInterval, failures: Int) -> TimeInterval {
        var gap = base
        var left = max(0, failures)
        while left > 0 && gap < backoffCap { gap *= 2; left -= 1 }
        return min(gap, backoffCap)
    }

    /// Whether a send is due: something is waiting, nothing is in flight,
    /// and 120 s have passed since the last attempt (or 50 are waiting and
    /// 30 s have), each gap doubled by the failures in a row.
    static func flushDue(queued: Int, inFlight: Bool, lastAttempt: Date?,
                         failures: Int, now: Date) -> Bool {
        guard queued > 0, !inFlight else { return false }
        guard let lastAttempt else { return true }
        let since = now.timeIntervalSince(lastAttempt)
        if since < 0 { return true }
        let base = queued >= maxBatch ? fullBatchGap : flushGap
        return since >= gap(base: base, failures: failures)
    }

    /// A duration as a whole number of seconds inside the Mac's range.
    static func clampSeconds(_ seconds: Double, upTo cap: Int = maxDurationSeconds) -> Int {
        guard seconds.isFinite, seconds > 0 else { return 0 }
        return min(cap, Int(seconds))
    }

    /// The word for a status outside 200–299.
    static func reason(forStatus status: Int) -> String {
        switch status {
        case 401, 403: return "refused"
        case 409: return "conflict"
        case 413: return "too_large"
        case 429: return "rate"
        case 500...599: return "server"
        case 0: return "no_answer"
        default: return "other"
        }
    }

    /// The request kinds a failure may name; any other is `other`. Equal to
    /// `REQUEST_KINDS` in `phone_analytics.py`.
    static let requestKinds: Set<String> = [
        "state", "usage", "action", "log", "card", "card_sync", "catch_up",
        "outcomes", "work_record", "agent_report", "lifecycle", "terminal",
        "conversation", "done", "knowledge", "access_log", "bearings",
        "scout_reports", "scout_report", "autopilot", "manual_checks", "plans",
        "plan", "image", "history_week", "card_changes", "review_offer",
        "worktrees", "project_git", "costs",
    ]

    static func requestKind(_ kind: String) -> String {
        requestKinds.contains(kind) ? kind : "other"
    }

    /// Whether a trip's outcome is a failure worth a note: outside 200–299,
    /// except 404 (an older Mac), the usage request itself, and `state`,
    /// which the lost / restored pair covers.
    static func noteworthy(kind: String, status: Int) -> Bool {
        if (200...299).contains(status) || status == 404 { return false }
        return kind != "analytics" && kind != "state"
    }

    /// One note per kind and reason per ten minutes.
    struct FailureThrottle {
        private var last: [String: Date] = [:]

        mutating func allows(kind: String, reason: String, refusal: String = "",
                             now: Date) -> Bool {
            let key = kind + "/" + reason + (refusal.isEmpty ? "" : "/" + refusal)
            if let before = last[key], now.timeIntervalSince(before) < PhoneAnalyticsRules.failureThrottle,
               now >= before {
                return false
            }
            last[key] = now
            return true
        }
    }
}
