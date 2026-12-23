import Foundation

/// The "Work in hand" card's rules (`docs/comm-composer.md`, *Work in hand*):
/// the tolerant model of what the Mac composed (`work_in_hand.py`), whether it
/// is live or dated, and every word both apps draw. Byte-equal on the Mac and
/// the phone (`test_work_in_hand_swift.py`).

struct WorkInHandRow: Decodable, Equatable {
    var title = ""
    var cardId = ""
    var sessionId = ""
    /// `needs`, `building`, `checking`, `fixing`, `waiting`, `reviewing`,
    /// `merging`, or "" when nobody knows.
    var state = ""
    var who = ""
    var since: Double = 0
    var note = ""
    var project = ""
    /// `open` or `answer`.
    var press = "open"
    var askId = ""

    enum CodingKeys: String, CodingKey {
        case title, state, who, since, note, project, press
        case cardId = "card_id"
        case sessionId = "session_id"
        case askId = "ask_id"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        func s(_ key: CodingKeys) -> String { (try? c.decodeIfPresent(String.self, forKey: key)) ?? "" }
        title = s(.title)
        cardId = s(.cardId)
        sessionId = s(.sessionId)
        state = s(.state)
        who = s(.who)
        since = (try? c.decodeIfPresent(Double.self, forKey: .since)) ?? 0
        note = s(.note)
        project = s(.project)
        press = s(.press).isEmpty ? "open" : s(.press)
        askId = s(.askId)
    }
}

struct WorkInHandGroup: Decodable, Equatable {
    var title = ""
    var unblocks = 0
    var count = 0
    var rows: [WorkInHandRow] = []

    enum CodingKeys: String, CodingKey { case title, unblocks, count, rows }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        title = (try? c.decodeIfPresent(String.self, forKey: .title)) ?? ""
        unblocks = (try? c.decodeIfPresent(Int.self, forKey: .unblocks)) ?? 0
        count = (try? c.decodeIfPresent(Int.self, forKey: .count)) ?? 0
        rows = (try? c.decodeIfPresent([WorkInHandRow].self, forKey: .rows)) ?? []
    }
}

struct WorkInHandEmpty: Decodable, Equatable {
    var line = ""
    var mergeAt: Double = 0

    enum CodingKeys: String, CodingKey {
        case line
        case mergeAt = "merge_at"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        line = (try? c.decodeIfPresent(String.self, forKey: .line)) ?? ""
        mergeAt = (try? c.decodeIfPresent(Double.self, forKey: .mergeAt)) ?? 0
    }
}

struct WorkInHandBody: Decodable, Equatable {
    var counts: [String: Int] = [:]
    var needs: [WorkInHandRow] = []
    var needsMore = 0
    var building: [WorkInHandRow] = []
    var buildingMore = 0
    var free = 0
    var merging: [WorkInHandRow] = []
    var mergingMore = 0
    var queue: [WorkInHandGroup] = []
    var queueMore = 0
    var ready: [WorkInHandRow] = []
    var readyMore = 0
    /// The queue's size while it is full, else 0.
    var full = 0
    var planning: [WorkInHandRow] = []
    var planningMore = 0
    var empty: WorkInHandEmpty?
    /// Said alone where the Mac could not read its board.
    var unreadable = ""

    enum CodingKeys: String, CodingKey {
        case counts, needs, building, free, merging, queue, ready, full, planning, empty
        case unreadable
        case buildingMore = "building_more"
        case mergingMore = "merging_more"
        case needsMore = "needs_more"
        case queueMore = "queue_more"
        case readyMore = "ready_more"
        case planningMore = "planning_more"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        func rows(_ key: CodingKeys) -> [WorkInHandRow] {
            (try? c.decodeIfPresent([WorkInHandRow].self, forKey: key)) ?? []
        }
        func n(_ key: CodingKeys) -> Int { (try? c.decodeIfPresent(Int.self, forKey: key)) ?? 0 }
        counts = (try? c.decodeIfPresent([String: Int].self, forKey: .counts)) ?? [:]
        needs = rows(.needs)
        needsMore = n(.needsMore)
        building = rows(.building)
        buildingMore = n(.buildingMore)
        free = n(.free)
        merging = rows(.merging)
        mergingMore = n(.mergingMore)
        unreadable = (try? c.decodeIfPresent(String.self, forKey: .unreadable)) ?? ""
        queue = (try? c.decodeIfPresent([WorkInHandGroup].self, forKey: .queue)) ?? []
        queueMore = n(.queueMore)
        ready = rows(.ready)
        readyMore = n(.readyMore)
        full = n(.full)
        planning = rows(.planning)
        planningMore = n(.planningMore)
        empty = try? c.decodeIfPresent(WorkInHandEmpty.self, forKey: .empty)
    }
}

/// A conversation page's `work` key; `body` only when its revision moved.
struct WorkInHandPayload: Decodable, Equatable {
    var rev = ""
    var at: Double = 0
    var body: WorkInHandBody?

    enum CodingKeys: String, CodingKey { case rev, at, body }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        rev = (try? c.decodeIfPresent(String.self, forKey: .rev)) ?? ""
        at = (try? c.decodeIfPresent(Double.self, forKey: .at)) ?? 0
        body = try? c.decodeIfPresent(WorkInHandBody.self, forKey: .body)
    }
}

/// What a chat holds: in memory only.
struct WorkInHandReading: Equatable {
    var rev = ""
    var at: Double = 0
    var body = WorkInHandBody()
}

struct WorkInHandChip: Equatable {
    var kind: String
    var label: String
    var value: String
}

enum WorkInHand {
    static let title = "Work in hand"
    static let openWord = "Open"
    static let answerWord = "Answer"
    static let openBoardWord = "Open the board"
    static let notReaching = "Not reaching Dark Army"
    static let emptyTitle = "Nothing running, nothing queued"
    static let needsHeading = "Needs you"
    static let planningHeading = "Being planned"
    static let answerElsewhere = "Answer this in the question queue"
    /// The longest a reading stays live.
    static let liveSeconds: Double = 120

    static func payload(fromJSON object: Any?) -> WorkInHandPayload? {
        guard let object, JSONSerialization.isValidJSONObject(object),
              let data = try? JSONSerialization.data(withJSONObject: object) else { return nil }
        return try? JSONDecoder().decode(WorkInHandPayload.self, from: data)
    }

    /// The reading after one page: a new body replaces it, the same revision
    /// takes the new minute, anything else leaves it.
    static func merged(_ payload: WorkInHandPayload?,
                       into held: WorkInHandReading?) -> WorkInHandReading? {
        guard let payload, !payload.rev.isEmpty else { return held }
        if let body = payload.body {
            return WorkInHandReading(rev: payload.rev, at: payload.at, body: body)
        }
        guard var kept = held, kept.rev == payload.rev else { return held }
        kept.at = payload.at
        return kept
    }

    /// Live: the chat's newest card, read at most two minutes ago.
    static func isLive(newest: Bool, at: Double, now: Double) -> Bool {
        newest && at > 0 && now - at <= liveSeconds
    }

    static func clock(_ ts: Double, calendar: Calendar = .current) -> String {
        let c = calendar.dateComponents([.hour, .minute], from: Date(timeIntervalSince1970: ts))
        return String(format: "%02d:%02d", c.hour ?? 0, c.minute ?? 0)
    }

    static func stamp(live: Bool, at: Double) -> String {
        live ? "live \u{00B7} \(clock(at))" : "as of \(clock(at))"
    }

    static func foldedNote(at: Double) -> String {
        "As of \(clock(at)) \u{00B7} see the newest below"
    }

    /// "22 min", "1 h 05", "2 h", "3 d"; "" when there is no time.
    static func age(since: Double, now: Double) -> String {
        guard since > 0, now >= since else { return "" }
        let minutes = Int((now - since) / 60)
        if minutes < 60 { return "\(max(1, minutes)) min" }
        if minutes >= 24 * 60 { return "\(minutes / (24 * 60)) d" }
        let h = minutes / 60, m = minutes % 60
        return m == 0 ? "\(h) h" : "\(h) h \(String(format: "%02d", m))"
    }

    static func stateWord(_ state: String) -> String {
        switch state {
        case "needs": return "Needs you"
        case "building": return "Building"
        case "checking": return "Checking"
        case "fixing": return "Fixing findings"
        case "waiting": return "Waiting"
        case "reviewing": return "Reviewing"
        case "merging": return "Merging"
        default: return ""
        }
    }

    /// An SF Symbol per state, so no state is colour alone.
    static func symbol(_ state: String) -> String {
        switch state {
        case "needs": return "exclamationmark.circle"
        case "building": return "play"
        case "checking": return "checkmark.circle"
        case "fixing": return "arrow.clockwise"
        case "waiting": return "clock"
        case "reviewing": return "eye"
        case "merging": return "arrow.triangle.merge"
        default: return ""
        }
    }

    /// The header's counts, zeros left out.
    static func chips(_ counts: [String: Int]) -> [WorkInHandChip] {
        func n(_ key: String) -> Int { counts[key] ?? 0 }
        var out: [WorkInHandChip] = []
        func add(_ kind: String, _ label: String, _ value: String) {
            out.append(WorkInHandChip(kind: kind, label: label, value: value))
        }
        if n("needs") > 0 { add("needs", "Needs you", "\(n("needs"))") }
        if n("building") > 0 {
            add("building", "Building",
                n("slots") > 0 ? "\(n("held")) of \(n("slots"))" : "\(n("building"))")
        }
        if n("merging") > 0 { add("merging", "Merging", "\(n("merging"))") }
        if n("queued") > 0 { add("queued", "Queued", "\(n("queued"))") }
        if n("ready") > 0 { add("ready", "Ready", "\(n("ready"))") }
        return out
    }

    static func buildingHeading(_ counts: [String: Int], free: Int) -> String {
        let slots = counts["slots"] ?? 0
        guard slots > 0 else { return "Building \u{00B7} \(counts["building"] ?? 0)" }
        let base = "Building \u{00B7} \(counts["held"] ?? 0) of \(slots) slots"
        return free > 0 ? "\(base) \u{00B7} \(free) free" : base
    }

    static func mergeHeading(_ count: Int) -> String { "Merge line \u{00B7} \(count)" }

    static func queueHeading(_ count: Int) -> String { "Queue \u{00B7} \(count) waiting" }

    static func readyHeading(_ count: Int, full: Int) -> String {
        let base = "Ready to queue \u{00B7} \(count)"
        return full > 0 ? "\(base) \u{00B7} the queue is full at \(full)" : base
    }

    /// A group whose rows are all past the cap keeps its count.
    static func groupHeading(_ group: WorkInHandGroup) -> String {
        group.rows.count < group.count ? "\(group.title) \u{00B7} \(group.count)" : group.title
    }

    static func unblocks(_ count: Int) -> String { count > 0 ? "unblocks \(count)" : "" }

    static func moreQueue(_ count: Int) -> String {
        "+\(count) more waiting \u{00B7} \(openBoardWord)"
    }

    static func moreRows(_ count: Int) -> String { "+\(count) more \u{00B7} \(openBoardWord)" }

    static func emptyLine(_ empty: WorkInHandEmpty) -> String {
        empty.mergeAt > 0
            ? "\(empty.line) \u{00B7} the last merge landed at \(clock(empty.mergeAt))"
            : empty.line
    }

    /// The small line under a row's name. `section` is `needs`, `building`,
    /// `merging`, `queue`, `ready` or `planning`.
    static func meta(_ row: WorkInHandRow, section: String, now: Double) -> String {
        let age = age(since: row.since, now: now)
        var parts: [String] = []
        switch section {
        case "needs":
            if !age.isEmpty { parts.append("waiting \(age)") }
            parts.append(row.note)
        case "building":
            parts.append(row.who)
            parts.append(age)
            parts.append(row.note)
        case "queue":
            if !age.isEmpty { parts.append("queued \(age)") }
            parts.append(row.note)
        case "planning":
            parts.append(row.who)
            parts.append("planning")
        default:
            parts.append(row.who)
            parts.append(row.note)
        }
        parts.append(row.project)
        return parts.filter { !$0.isEmpty }.joined(separator: " \u{00B7} ")
    }

    /// What VoiceOver says for a row.
    static func spoken(_ row: WorkInHandRow, section: String, now: Double) -> String {
        [row.title, stateWord(row.state), meta(row, section: section, now: now)]
            .filter { !$0.isEmpty }.joined(separator: ", ")
    }
}
