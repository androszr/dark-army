import Foundation

// The Autopilot page's shapes — `GET /api/autopilot` (the list) and
// `?goal=<id>` (one goal's page). **Every word is the daemon's**
// (`autopilot_view.py`): a client draws `stateWords`, `chipWords`, `words`
// and the rest verbatim and derives nothing from them. The phone has a copy
// of this file (`ios/BobPhone/AutopilotModels.swift`). Foundation only;
// every decoder is tolerant, so one absent key never blanks the page.

/// One goal in the list.
struct AutopilotGoalRow: Decodable, Equatable, Identifiable {
    var id = ""
    var title = ""
    var project = ""
    /// `running`, `waiting`, `paused`, `idle`, `finished` or `lapsed` (a
    /// standing loop whose week ran out).
    var state = ""
    var stateWords = ""
    var goalLine = ""
    var done = 0
    var total = 0
    var startedAt: Double?
    var updatedAt: Double?
    /// A standing loop (`docs/standing-loops.md`); `false` from an older
    /// daemon, which sends none.
    var loop = false

    enum CodingKeys: String, CodingKey {
        case id, title, project, state, done, total, loop
        case stateWords = "state_words"
        case goalLine = "goal_line"
        case startedAt = "started_at"
        case updatedAt = "updated_at"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        title = c.value(.title, "")
        project = c.value(.project, "")
        state = c.value(.state, "")
        stateWords = c.value(.stateWords, "")
        goalLine = c.value(.goalLine, "")
        done = c.value(.done, 0)
        total = c.value(.total, 0)
        startedAt = c.maybe(.startedAt)
        updatedAt = c.maybe(.updatedAt)
        loop = c.value(.loop, false)
    }

    var displayTitle: String { title.isEmpty ? "A goal" : title }
}

struct AutopilotList: Decodable, Equatable {
    var supported = false
    var available = false
    var goals: [AutopilotGoalRow] = []

    enum CodingKeys: String, CodingKey { case supported, available, goals }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        supported = c.value(.supported, false)
        available = c.value(.available, false)
        goals = c.value(.goals, [AutopilotGoalRow]())
    }
}

/// One thing only the person can do, with the button that goes to it.
struct AutopilotNeed: Decodable, Equatable, Identifiable {
    var kind = ""
    var words = ""
    var cardId = ""
    var verb = ""

    var id: String { kind + "\u{1}" + cardId + "\u{1}" + words }

    enum CodingKeys: String, CodingKey {
        case kind, words, verb
        case cardId = "card_id"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        kind = c.value(.kind, "")
        words = c.value(.words, "")
        cardId = c.value(.cardId, "")
        verb = c.value(.verb, "")
    }

    /// The button's label: the card window opens either way, but a goal
    /// level item says so.
    var buttonTitle: String {
        kind == "goal_decision" || kind == "paused" ? "Open goal card" : "Open card"
    }
}

/// One card of the goal, in the order it was filed.
struct AutopilotCardRow: Decodable, Equatable, Identifiable {
    var cardId = ""
    var number = 0
    var title = ""
    var chip = ""
    var chipWords = ""
    var runHealth = ""
    var attention = false
    var costWords = ""
    var minutesWords = ""
    var verdict = ""
    var door = ""
    var risk = ""
    var recap = ""
    var note = ""
    /// A routed goal's step: `done`, `running`, `next`, `waiting`, `held`,
    /// `replaced`, or empty for a card that is no step (and from an older
    /// daemon, which sends none of these).
    var routeState = ""
    var routeWords = ""

    var id: String { cardId.isEmpty ? "n\(number)" : cardId }

    enum CodingKeys: String, CodingKey {
        case number, title, chip, attention, verdict, door, risk, recap, note
        case routeState = "route_state"
        case routeWords = "route_words"
        case cardId = "card_id"
        case chipWords = "chip_words"
        case runHealth = "run_health"
        case costWords = "cost_words"
        case minutesWords = "minutes_words"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        cardId = c.value(.cardId, "")
        number = c.value(.number, 0)
        title = c.value(.title, "")
        chip = c.value(.chip, "")
        chipWords = c.value(.chipWords, "")
        runHealth = c.value(.runHealth, "")
        attention = c.value(.attention, false)
        costWords = c.value(.costWords, "")
        minutesWords = c.value(.minutesWords, "")
        verdict = c.value(.verdict, "")
        door = c.value(.door, "")
        risk = c.value(.risk, "")
        recap = c.value(.recap, "")
        note = c.value(.note, "")
        routeState = c.value(.routeState, "")
        routeWords = c.value(.routeWords, "")
    }

    /// Cost and working time as one line, either part absent.
    var figures: String {
        [costWords, minutesWords].filter { !$0.isEmpty }.joined(separator: " · ")
    }
}

/// One thing that went wrong (or, as a `note`, one thing Autopilot did on
/// its own word), newest first.
struct AutopilotTrouble: Decodable, Equatable, Identifiable {
    var at: Double = 0
    var whenWords = ""
    var words = ""
    var heldMinutes: Int?
    var cardId = ""
    /// `trouble` or `note`.
    var severity = "trouble"

    var id: String { "\(at)\u{1}\(cardId)\u{1}\(words)" }

    enum CodingKeys: String, CodingKey {
        case at, words, severity
        case whenWords = "when_words"
        case heldMinutes = "held_minutes"
        case cardId = "card_id"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        at = c.value(.at, 0)
        whenWords = c.value(.whenWords, "")
        words = c.value(.words, "")
        heldMinutes = c.maybe(.heldMinutes)
        cardId = c.value(.cardId, "")
        severity = c.value(.severity, "trouble")
    }
}

struct AutopilotOutcome: Decodable, Equatable, Identifiable {
    var words = ""
    /// `true` met, `nil` unknown — the page never draws "not met".
    var met: Bool?

    var id: String { words }

    enum CodingKeys: String, CodingKey { case words, met }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        words = c.value(.words, "")
        met = c.maybe(.met)
    }
}

struct AutopilotCharter: Decodable, Equatable {
    var outcomes: [AutopilotOutcome] = []
    var next: [String] = []

    enum CodingKeys: String, CodingKey { case outcomes, next }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        outcomes = c.value(.outcomes, [AutopilotOutcome]())
        next = c.value(.next, [String]())
    }
}

struct AutopilotHeader: Decodable, Equatable {
    var id = ""
    var title = ""
    var project = ""
    var state = ""
    var stateWords = ""
    var goalLine = ""
    var done = 0
    var total = 0
    var running = 0
    var deadlineWords = ""
    var daysWords = ""
    var budgetWords = ""
    var charterOk = false
    var goalFor = ""
    /// "Route: 3 of 7 done · 1 running · next: …" — empty on a goal with no
    /// route, and from an older daemon.
    var routeWords = ""

    enum CodingKeys: String, CodingKey {
        case id, title, project, state, done, total, running
        case routeWords = "route_words"
        case stateWords = "state_words"
        case goalLine = "goal_line"
        case deadlineWords = "deadline_words"
        case daysWords = "days_words"
        case budgetWords = "budget_words"
        case charterOk = "charter_ok"
        case goalFor = "goal_for"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        title = c.value(.title, "")
        project = c.value(.project, "")
        state = c.value(.state, "")
        stateWords = c.value(.stateWords, "")
        goalLine = c.value(.goalLine, "")
        done = c.value(.done, 0)
        total = c.value(.total, 0)
        running = c.value(.running, 0)
        deadlineWords = c.value(.deadlineWords, "")
        daysWords = c.value(.daysWords, "")
        budgetWords = c.value(.budgetWords, "")
        charterOk = c.value(.charterOk, false)
        goalFor = c.value(.goalFor, "")
        routeWords = c.value(.routeWords, "")
    }
}

/// One day's reading of a standing loop's number, marked in line or over.
/// A reading with no value is no reading: it throws, and
/// `AutopilotLoop`'s list drops that one row and keeps the rest.
struct AutopilotReading: Decodable, Equatable {
    var dayWords = ""
    var value = 0
    var inLine = false

    enum CodingKeys: String, CodingKey {
        case value
        case dayWords = "day_words"
        case inLine = "in_line"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        guard let number: Int = c.maybe(.value) else {
            throw DecodingError.dataCorruptedError(
                forKey: .value, in: c, debugDescription: "a reading has a value")
        }
        value = number
        dayWords = c.value(.dayWords, "")
        inLine = c.value(.inLine, false)
    }
}

/// An element the lossy list could not read; consumes it so the next one is.
private struct AutopilotSkipped: Decodable {
    init(from decoder: Decoder) throws {}
}

/// A standing loop's page block (`goal_detail["loop"]`): `{}` for an
/// ordinary goal and absent from an older daemon, both an empty value.
struct AutopilotLoop: Decodable, Equatable {
    var numberWords = ""
    var bound = 0
    var unitWords = ""
    var latestWords = ""
    var inLine = false
    /// Newest first, at most fourteen.
    var readings: [AutopilotReading] = []
    var open = 0
    var cap = 0
    var renewsWords = ""
    var lapsed = false
    /// Whether the page draws **Keep going for a week**.
    var renewOffered = false

    enum CodingKeys: String, CodingKey {
        case bound, readings, open, cap, lapsed
        case numberWords = "number_words"
        case unitWords = "unit_words"
        case latestWords = "latest_words"
        case inLine = "in_line"
        case renewsWords = "renews_words"
        case renewOffered = "renew_offered"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        numberWords = c.value(.numberWords, "")
        bound = c.value(.bound, 0)
        unitWords = c.value(.unitWords, "")
        latestWords = c.value(.latestWords, "")
        inLine = c.value(.inLine, false)
        open = c.value(.open, 0)
        cap = c.value(.cap, 0)
        renewsWords = c.value(.renewsWords, "")
        lapsed = c.value(.lapsed, false)
        renewOffered = c.value(.renewOffered, false)
        readings = []
        if var list = try? c.nestedUnkeyedContainer(forKey: .readings) {
            while !list.isAtEnd {
                if let row = try? list.decode(AutopilotReading.self) {
                    readings.append(row)
                } else {
                    _ = try? list.decode(AutopilotSkipped.self)
                }
            }
        }
    }

    /// Whether the goal is a loop at all: the daemon's block is empty for
    /// an ordinary goal.
    var isLoop: Bool { cap > 0 || !numberWords.isEmpty }
}

struct AutopilotDetail: Decodable, Equatable {
    var header = AutopilotHeader()
    var needsYou: [AutopilotNeed] = []
    var cards: [AutopilotCardRow] = []
    var cardsHidden = 0
    var trouble: [AutopilotTrouble] = []
    var charter = AutopilotCharter()
    var loop = AutopilotLoop()

    enum CodingKeys: String, CodingKey {
        case header, cards, trouble, charter, loop
        case needsYou = "needs_you"
        case cardsHidden = "cards_hidden"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        header = c.value(.header, AutopilotHeader())
        needsYou = c.value(.needsYou, [AutopilotNeed]())
        cards = c.value(.cards, [AutopilotCardRow]())
        cardsHidden = c.value(.cardsHidden, 0)
        trouble = c.value(.trouble, [AutopilotTrouble]())
        charter = c.value(.charter, AutopilotCharter())
        loop = c.value(.loop, AutopilotLoop())
    }
}

/// `GET /api/autopilot?goal=<id>`: the page, or `available: false` with the
/// reason in words.
struct AutopilotPage: Decodable, Equatable {
    var supported = false
    var available = false
    var reason = ""
    var detail = AutopilotDetail()

    enum CodingKeys: String, CodingKey { case supported, available, reason, detail }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        supported = c.value(.supported, false)
        available = c.value(.available, false)
        reason = c.value(.reason, "")
        detail = c.value(.detail, AutopilotDetail())
    }
}

/// How a chip or state is drawn — the one place a key becomes a tone. An
/// unknown key is neutral, never an error.
enum AutopilotTone: Equatable {
    case good, active, waiting, bad, neutral

    static func chip(_ key: String) -> AutopilotTone {
        switch key {
        case "merged", "done": return .good
        case "building", "merging", "reviewing": return .active
        case "queued", "planned", "planning", "finished", "replaced": return .neutral
        case "decision", "stalled": return .waiting
        case "stopped", "conflict", "checks_failed", "blocked": return .bad
        default: return .neutral
        }
    }

    static func state(_ key: String) -> AutopilotTone {
        switch key {
        case "running": return .active
        case "finished": return .good
        case "waiting": return .waiting
        case "paused", "lapsed": return .waiting
        default: return .neutral
        }
    }

    static func need(_ kind: String) -> AutopilotTone {
        switch kind {
        case "stop", "conflict", "checks_failed", "blocked": return .bad
        case "paused", "manual": return .neutral
        default: return .waiting
        }
    }
}

enum AutopilotProgress {
    /// Done over filed, clamped to 0…1; zero when nothing is filed.
    static func fraction(done: Int, total: Int) -> Double {
        guard total > 0 else { return 0 }
        return min(1, max(0, Double(done) / Double(total)))
    }

    /// "6 of 11 cards" / "no cards yet".
    static func words(done: Int, total: Int) -> String {
        total > 0 ? "\(done) of \(total) cards" : "no cards yet"
    }
}
