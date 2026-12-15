import Foundation

// The Claude accounts as the Mac publishes them (`accounts` on the state
// frame, `launch_accounts.accounts_section`): each account by **name only**
// with its readings, badge and sessions, the choice, the two limits and the
// hand-off switch. No folder, email or reset clock ever rides the section.
// Decoded through the tolerant helpers (`Models.swift`): an older Mac that
// sends none, or a tile missing a key, never blanks the Menu.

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
    /// `ready`, `near`, `waiting`, `not_ready` or `handing_off`; an unknown
    /// word draws as the quiet tone.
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
