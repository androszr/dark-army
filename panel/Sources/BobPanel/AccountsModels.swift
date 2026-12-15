import Foundation

// The Claude accounts as the daemon publishes them (`accounts` on the state
// frame, `launch_accounts.accounts_section`): each account by name with its
// readings, badge and sessions, the choice, the two limits and the hand-off
// switch. The same section the phone reads, so the two surfaces cannot
// disagree. Every model decodes through the tolerant helpers (`Models.swift`):
// one absent key must never blank the settings window. No folder, email or
// reset clock rides the section — the folder a tile names on the Mac comes
// from the settings push, never from here.

/// One account's tile. Every word on it is the daemon's, drawn verbatim.
struct AccountTile: Decodable, Equatable, Identifiable {
    var id = ""
    var label = ""
    var main = false
    var ready = false
    /// The account the Automatic choice would pick for the next launch.
    var next = false
    var fiveHourPct: Double?
    var sevenDayPct: Double?
    var nearLimit = false
    /// `ready`, `near`, `waiting`, `not_ready` or `handing_off`.
    var badge = ""
    var stateWord = ""
    var readingLine = ""
    var sessions = 0
    var handingOff = 0
    var sessionsLine = ""

    enum CodingKeys: String, CodingKey {
        case id, label, main, ready, next, badge, sessions
        case fiveHourPct = "five_hour_pct"
        case sevenDayPct = "seven_day_pct"
        case nearLimit = "near_limit"
        case stateWord = "state_word"
        case readingLine = "reading_line"
        case handingOff = "handing_off"
        case sessionsLine = "sessions_line"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        label = c.value(.label, "")
        main = c.value(.main, false)
        ready = c.value(.ready, false)
        next = c.value(.next, false)
        fiveHourPct = c.maybe(.fiveHourPct)
        sevenDayPct = c.maybe(.sevenDayPct)
        nearLimit = c.value(.nearLimit, false)
        badge = c.value(.badge, "")
        stateWord = c.value(.stateWord, "")
        readingLine = c.value(.readingLine, "")
        sessions = c.value(.sessions, 0)
        handingOff = c.value(.handingOff, 0)
        sessionsLine = c.value(.sessionsLine, "")
    }
}

struct AccountsSection: Decodable, Equatable {
    var available = false
    var enabled = false
    /// `auto`, `main` or an account's id.
    var choice = "auto"
    var fiveHourPercent = 90
    var sevenDayPercent = 97
    var fiveHourChoices: [Int] = []
    var sevenDayChoices: [Int] = []
    var handoffEnabled = false
    var accounts: [AccountTile] = []

    enum CodingKeys: String, CodingKey {
        case available, enabled, choice, accounts
        case fiveHourPercent = "five_hour_percent"
        case sevenDayPercent = "seven_day_percent"
        case fiveHourChoices = "five_hour_choices"
        case sevenDayChoices = "seven_day_choices"
        case handoffEnabled = "handoff_enabled"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        enabled = c.value(.enabled, false)
        choice = c.value(.choice, "auto")
        fiveHourPercent = c.value(.fiveHourPercent, 90)
        sevenDayPercent = c.value(.sevenDayPercent, 97)
        fiveHourChoices = c.value(.fiveHourChoices, [])
        sevenDayChoices = c.value(.sevenDayChoices, [])
        handoffEnabled = c.value(.handoffEnabled, false)
        let lossy: [FlagLossy<AccountTile>] = c.value(.accounts, [])
        accounts = lossy.compactMap { $0.value }
    }
}

/// The badge's colour class and the bar's warning, as pure rules the tiles
/// draw and the tests pin. There is no green token in `Theme.swift`, and none
/// is added: ready is the accent.
enum AccountTileRules {
    enum Tone: Equatable { case accent, attention, muted, danger }

    /// `ready` → accent; `near` and `handing_off` → attention; `waiting`,
    /// `not_ready` and any word this build does not know → muted.
    static func tone(for badge: String) -> Tone {
        switch badge {
        case "ready": return .accent
        case "near", "handing_off": return .attention
        default: return .muted
        }
    }

    /// A bar turns attention ten points under its threshold and danger at it.
    static func barTone(pct: Double?, threshold: Int) -> Tone {
        guard let pct else { return .muted }
        if pct >= Double(threshold) { return .danger }
        if pct >= Double(threshold - 10) { return .attention }
        return .accent
    }

    /// Tiles shown: only while the master switch is on and the daemon
    /// published the section.
    static func shown(_ section: AccountsSection) -> Bool {
        section.available && section.enabled && !section.accounts.isEmpty
    }
}
