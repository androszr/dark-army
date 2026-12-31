import Foundation

// The Flow view's wire shape and its two rules, where a face stands and what a
// lane says (`docs/fleet-map-contract.md`, *Flow*). `host/dark_army_daemon/
// card_flow.py` decides every state; nothing here changes one, only the time
// and the place move on.

enum CardFlow {

    static let columnIds = ["start", "build", "check", "repair", "wait", "merge", "main"]
    static let states = ["moving", "waiting", "slow", "stopped", "retrying", "merged"]

    struct Say: Decodable, Equatable {
        var tone = "empty"
        var line = ""
        var lane = ""

        init() {}
        private enum CodingKeys: String, CodingKey { case tone, line, lane }
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            tone = c.value(.tone, "empty")
            line = c.value(.line, "")
            lane = c.value(.lane, "")
        }
    }

    struct Column: Decodable, Equatable, Identifiable {
        var id = ""
        var name = ""
        var short = ""
        var half: Double = 0

        init(id: String, name: String, short: String) {
            self.id = id
            self.name = name
            self.short = short
        }
        private enum CodingKeys: String, CodingKey { case id, name, short, half }
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = c.value(.id, "")
            name = c.value(.name, "")
            short = c.value(.short, "")
            half = c.value(.half, 0)
        }
    }

    struct Waiting: Decodable, Equatable {
        var count = 0
        var more = 0
        var oldest: Double = 0
        var line = ""

        init() {}
        private enum CodingKeys: String, CodingKey { case count, more, oldest, line }
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            count = c.value(.count, 0)
            more = c.value(.more, 0)
            oldest = c.value(.oldest, 0)
            line = c.value(.line, "")
        }
    }

    struct Past: Decodable, Equatable {
        var column = ""
        var seconds: Double = 0

        private enum CodingKeys: String, CodingKey { case column, seconds }
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            column = c.value(.column, "")
            seconds = c.value(.seconds, 0)
        }
    }

    struct Lane: Decodable, Equatable, Identifiable {
        var id = ""
        var title = ""
        var project = ""
        var column = "build"
        var step = ""
        var state = "moving"
        var since: Double = 0
        var known = false
        var half: Double = 0
        var slowAt: Double = 0
        var doing = ""
        var line = ""
        var note = ""
        var face = ""
        var past: [Past] = []
        var skipped: [String] = []

        private enum CodingKeys: String, CodingKey {
            case id, title, project, column, step, state, since, known, half
            case slowAt = "slow_at"
            case doing, line, note, face, past, skipped
        }
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = c.value(.id, "")
            title = c.value(.title, "")
            project = c.value(.project, "")
            let at = c.value(.column, "build")
            column = CardFlow.columnIds.contains(at) ? at : "build"
            step = c.value(.step, "")
            let how = c.value(.state, "moving")
            state = CardFlow.states.contains(how) ? how : "moving"
            since = c.value(.since, 0)
            known = c.value(.known, false)
            half = c.value(.half, 0)
            slowAt = c.value(.slowAt, 0)
            doing = c.value(.doing, "")
            line = c.value(.line, "")
            note = c.value(.note, "")
            face = c.value(.face, "")
            past = c.value(.past, [])
            skipped = c.value(.skipped, [])
        }
    }

    struct Since: Decodable, Equatable {
        var since: Double = 0
        var merged = 0
        var stopped = 0
        var repairs = 0
        var failedTests = 0
        var inTestLine = 0

        init() {}
        private enum CodingKeys: String, CodingKey {
            case since, merged, stopped, repairs
            case failedTests = "failed_tests"
            case inTestLine = "in_test_line"
        }
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            since = c.value(.since, 0)
            merged = c.value(.merged, 0)
            stopped = c.value(.stopped, 0)
            repairs = c.value(.repairs, 0)
            failedTests = c.value(.failedTests, 0)
            inTestLine = c.value(.inTestLine, 0)
        }
    }

    struct Answer: Decodable, Equatable {
        var available = false
        var reason = ""
        var now: Double = 0
        var truncated = false
        var say = Say()
        var columns: [Column] = []
        var waiting = Waiting()
        var lanes: [Lane] = []
        var more = 0
        var sinceStart = Since()

        private enum CodingKeys: String, CodingKey {
            case available, reason, now, truncated, say, columns, waiting, lanes, more
            case sinceStart = "since_start"
        }
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            available = c.value(.available, false)
            reason = c.value(.reason, "")
            now = c.value(.now, 0)
            truncated = c.value(.truncated, false)
            say = c.value(.say, Say())
            columns = c.value(.columns, [])
            waiting = c.value(.waiting, Waiting())
            lanes = c.value(.lanes, [])
            more = c.value(.more, 0)
            sinceStart = c.value(.sinceStart, Since())
        }
    }

    // MARK: - places

    /// The seven columns' edges as shares of the track; the last is 0.62 wide.
    static let edges: [Double] = [0, 1, 2, 3, 4, 5, 6, 6.62].map { $0 / 6.62 }
    /// Where the usual time is marked inside a column.
    static let usualShare = 0.6

    static func index(_ column: String) -> Int {
        columnIds.firstIndex(of: column) ?? 1
    }

    /// A place inside a column, `share` 0 to 1, as a share of the whole track.
    static func place(column: String, share: Double) -> Double {
        let at = index(column)
        return edges[at] + (edges[at + 1] - edges[at]) * (0.17 + 0.72 * share)
    }

    /// How far through its column a lane's face stands.
    static func progress(_ lane: Lane, now: Double) -> Double {
        if lane.state == "merged" { return 0.5 }
        if lane.state == "stopped" || lane.state == "retrying" { return 0.85 }
        guard lane.known, lane.half > 0 else { return 0.5 }
        let age = max(0, now - lane.since)
        if age < lane.half { return usualShare * age / lane.half }
        return usualShare
            + (1 - usualShare) * (1 - exp(-(age - lane.half) / max(lane.slowAt, 1)))
    }

    static func face(_ lane: Lane, now: Double) -> Double {
        place(column: lane.column, share: progress(lane, now: now))
    }

    /// One slide where a card changes column; a jump under Reduce Motion.
    static func slides(reduceMotion: Bool) -> Bool { !reduceMotion }

    // MARK: - words

    /// `41 min`, `2 h 05`, `9 h`.
    static func time(_ seconds: Double) -> String {
        let minutes = max(0, Int((seconds / 60).rounded()))
        if minutes < 60 { return "\(minutes) min" }
        let hours = minutes / 60
        let rest = minutes % 60
        if hours > 9 || rest == 0 { return "\(hours) h" }
        return "\(hours) h \(rest < 10 ? "0" : "")\(rest)"
    }

    static func words(_ lane: Lane, now: Double) -> String {
        let age = max(0, now - lane.since)
        let why = lane.line.isEmpty ? "" : ": \(lane.line)"
        switch lane.state {
        case "stopped": return "Stopped \(time(age)) ago\(why)"
        case "retrying": return "Stopped, trying again\(why)"
        case "merged": return "Merged into main"
        default: break
        }
        var out = "\(lane.doing) \(time(age))"
        if lane.known {
            out += ", usually \(time(lane.half))"
            if lane.state == "slow" { out += ", slower than usual" }
        } else {
            out += ", No usual time yet"
        }
        if !lane.note.isEmpty { out += ", \(lane.note)" }
        if !lane.line.isEmpty { out += ". \(lane.line)" }
        return out
    }
}
