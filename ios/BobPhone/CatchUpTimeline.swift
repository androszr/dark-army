import Foundation

// Catch up's one list: the Mac's diary and the decision history, merged, with
// its headings, words, filter and what the button says. Foundation only, so
// the host tests run it under swiftc.

/// The fields of a diary line the list reads (`LogEntry`).
protocol CatchUpDiaryLine {
    var id: String { get }
    var ts: Double { get }
    var kind: String { get }
    var text: String { get }
    var project: String { get }
    var nickname: String { get }
    var sessionId: String { get }
    var cardId: String { get }
    var detail: [String: String] { get }
}

/// The fields of a decision record the list reads (`DecisionItem`).
protocol CatchUpRecord {
    var id: String { get }
    var cursor: Int { get }
    var root: String { get }
    var project: String { get }
    var sessionId: String { get }
    var cardId: String { get }
    var kind: String { get }
    var title: String { get }
    var questionText: String { get }
    var status: String { get }
    var outcome: String { get }
    var provenance: String { get }
    var openedAt: Double { get }
    var updatedAt: Double { get }
    var unresolved: Bool { get }
}

/// What a row is about. An unknown kind is a plain dot, never a code.
enum CatchUpRowKind: String {
    case started, finished, failed, askedPermission, allowed, denied, permission
    case question, cardStarted, cardDone, manualCheck, manualResult, cardRefused
    case planAttached, other

    var symbol: String {
        switch self {
        case .started: return "play.fill"
        case .finished: return "checkmark"
        case .failed: return "exclamationmark.triangle"
        case .askedPermission, .permission: return "hand.raised"
        case .allowed: return "hand.thumbsup"
        case .denied: return "hand.thumbsdown"
        case .question: return "questionmark.bubble"
        case .cardStarted: return "arrow.right.circle"
        case .cardDone: return "checkmark.seal"
        case .manualCheck: return "checklist"
        case .manualResult: return "checkmark.circle"
        case .cardRefused: return "xmark.octagon"
        case .planAttached: return "doc.text"
        case .other: return "circle.fill"
        }
    }

    /// The symbol, said out loud.
    var spoken: String {
        switch self {
        case .started: return "started"
        case .finished: return "finished"
        case .failed: return "error"
        case .askedPermission: return "asked permission"
        case .allowed: return "allowed"
        case .denied: return "denied"
        case .permission: return "permission"
        case .question: return "question"
        case .cardStarted: return "card started"
        case .cardDone: return "card done"
        case .manualCheck: return "manual check"
        case .manualResult: return "check recorded"
        case .cardRefused: return "card refused"
        case .planAttached: return "plan attached"
        case .other: return ""
        }
    }

    static func diary(_ kind: String, outcome: String) -> CatchUpRowKind {
        switch kind {
        case "session_start": return .started
        case "session_end": return .finished
        case "session_error": return .failed
        case "permission_ask": return .askedPermission
        case "permission_resolved":
            switch outcome {
            case "allow", "allowed": return .allowed
            case "deny", "denied": return .denied
            default: return .permission
            }
        case "card_dispatched": return .cardStarted
        case "card_done": return .cardDone
        case "card_manual": return .manualCheck
        case "card_manual_outcome": return .manualResult
        case "card_dispatch_failed": return .cardRefused
        case "card_plan_attached": return .planAttached
        default: return .other
        }
    }

    static func record(_ kind: String, status: String, outcome: String) -> CatchUpRowKind {
        switch kind {
        case "question", "response_request": return .question
        case "permission":
            if outcome == "allow" { return .allowed }
            if outcome == "deny" { return .denied }
            return status == "open" ? .askedPermission : .permission
        case "card_manual_clear": return .manualResult
        default: return diary(kind, outcome: outcome)
        }
    }

    /// The diary kinds that tell the same event as a record of this kind.
    static func diaryKinds(for record: String, unresolved: Bool) -> [String] {
        switch record {
        case "permission": return unresolved ? ["permission_ask"] : ["permission_resolved"]
        case "card_manual_clear": return ["card_manual_outcome"]
        case "card_done", "card_manual", "card_plan_attached",
             "card_dispatch_failed", "card_dispatched": return [record]
        default: return []
        }
    }
}

struct CatchUpRow: Identifiable, Equatable {
    var id = ""
    var lineId: String?
    var recordId: String?
    var at: Double = 0
    var kind = CatchUpRowKind.other
    var text = ""
    var who = ""
    var project = ""
    var root = ""
    var sessionId = ""
    var cardId = ""
    var unresolved = false
    var isNew = false
}

struct CatchUpSection: Identifiable, Equatable {
    var id: String { title + "/" + (rows.first?.id ?? "") }
    var title: String
    var rows: [CatchUpRow]
}

/// The last "I am caught up": the history cursor and the time the page that
/// was marked opened.
struct CatchUpMark: Equatable {
    var cursor = 0
    var at: Double = 0
}

/// The mark, kept on the phone per pairing. The cursor key and its meaning are
/// older builds' own.
struct CatchUpMarks {
    let defaults: UserDefaults
    let generation: String

    var cursorKey: String { "catchup.cursor." + generation }
    var atKey: String { "catchup.at." + generation }

    var mark: CatchUpMark {
        CatchUpMark(cursor: defaults.integer(forKey: cursorKey),
                    at: defaults.double(forKey: atKey))
    }

    /// Never backwards.
    func write(cursor: Int, at: Double) {
        let now = mark
        defaults.set(max(now.cursor, cursor), forKey: cursorKey)
        defaults.set(max(now.at, at), forKey: atKey)
    }
}

enum CatchUpWindow: String, CaseIterable {
    case since, today, week, all

    var title: String {
        switch self {
        case .since: return "Since last time"
        case .today: return "Today"
        case .week: return "7 days"
        case .all: return "Everything kept"
        }
    }
}

struct CatchUpFilter: Equatable {
    var window = CatchUpWindow.since
    /// `CatchUpProject.id`; empty is every project.
    var projectKey = ""

    var isOn: Bool { window != .since || !projectKey.isEmpty }
}

struct CatchUpProject: Identifiable, Equatable {
    var id: String
    var name: String
    var root: String
    var title: String
}

/// What the bar at the foot says.
enum CatchUpBar: Equatable {
    case waiting, mark, loadingRest, showEverything, caughtUp, noAnswer, notLoaded

    /// Whether the list on screen is the one the mark may cover: read for
    /// "Since last time", with no fresh read of it running.
    static func covers(loaded: CatchUpWindow?, reading: Bool) -> Bool {
        loaded == .since && !reading
    }

    /// `failed`: the Mac did not answer. `partial`: it did, and the diary or
    /// the history is still missing. `current` is `covers`.
    static func state(loaded: Bool, failed: Bool, filtered: Bool, newCount: Int,
                      hasMore: Bool, loadingRest: Bool, partial: Bool = false,
                      current: Bool = true) -> CatchUpBar {
        if loadingRest { return .loadingRest }
        if failed { return .noAnswer }
        if partial { return .notLoaded }
        if filtered { return .showEverything }
        if !loaded || !current { return .waiting }
        return newCount > 0 || hasMore ? .mark : .caughtUp
    }
}

enum CatchUpTimeline {
    static let joinSeconds: Double = 120
    static let stillOpen = "Still open"
    static let footNote = "Everything from the last day; questions and answers for 90 days"

    /// One list, newest first. A diary line and a record are one row when they
    /// share the card or the session, are the same kind of event and are at
    /// most two minutes apart: the line's sentence, the record behind it.
    /// When in doubt, two rows.
    static func rows<L: CatchUpDiaryLine, D: CatchUpRecord>(
        log: [L], decisions: [D], mark: CatchUpMark) -> [CatchUpRow] {
        var joined: [String: String] = [:]   // line id -> record id
        var taken = Set<String>()
        var pairs: [(gap: Double, line: String, record: String)] = []
        // Looked up by kind: a long history is not walked against every line.
        let byKind = Dictionary(grouping: log, by: \.kind)
        for record in decisions {
            let kinds = CatchUpRowKind.diaryKinds(for: record.kind,
                                                  unresolved: stillWaiting(record))
            for line in kinds.flatMap({ byKind[$0] ?? [] }) {
                let gap = abs(line.ts - record.updatedAt)
                if gap <= joinSeconds && same(line, record) {
                    pairs.append((gap, line.id, record.id))
                }
            }
        }
        for pair in pairs.sorted(by: { ($0.gap, $0.line, $0.record) < ($1.gap, $1.line, $1.record) })
        where joined[pair.line] == nil && !taken.contains(pair.record) {
            joined[pair.line] = pair.record
            taken.insert(pair.record)
        }
        let records = Dictionary(decisions.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        // A line with no time to be after: a cursor from an older build.
        let lineIsNew: (Double) -> Bool = { at in
            mark.at > 0 ? at > mark.at : mark.cursor == 0
        }
        var out: [CatchUpRow] = []
        for line in log {
            let record = joined[line.id].flatMap { records[$0] }
            var row = CatchUpRow()
            row.id = record.map { "d:" + $0.id } ?? "l:" + line.id
            row.lineId = line.id
            row.recordId = record?.id
            row.at = line.ts
            row.kind = CatchUpRowKind.diary(line.kind, outcome: line.detail["outcome"] ?? "")
            row.text = line.text
            row.who = line.nickname
            row.project = line.project
            row.root = record?.root ?? ""
            row.sessionId = line.sessionId
            row.cardId = line.cardId
            row.unresolved = record.map { stillWaiting($0) } ?? false
            row.isNew = lineIsNew(line.ts) && (record.map { $0.cursor > mark.cursor } ?? true)
            out.append(row)
        }
        for record in decisions where !taken.contains(record.id) {
            var row = CatchUpRow()
            row.id = "d:" + record.id
            row.recordId = record.id
            row.at = record.updatedAt
            row.kind = CatchUpRowKind.record(record.kind, status: record.status,
                                             outcome: record.outcome)
            row.text = record.questionText.isEmpty ? record.title : record.questionText
            row.project = record.project
            row.root = record.root
            row.sessionId = record.sessionId
            row.cardId = record.cardId
            row.unresolved = stillWaiting(record)
            row.isNew = record.cursor > mark.cursor
            out.append(row)
        }
        return out.sorted { ($0.at, $1.id) > ($1.at, $0.id) }
    }

    /// What stands under "Still open": an answer already sent is not one,
    /// whether or not anybody saw it arrive.
    static func stillWaiting<D: CatchUpRecord>(_ record: D) -> Bool {
        record.unresolved && record.status != "delivered_unconfirmed"
    }

    private static func same<L: CatchUpDiaryLine, D: CatchUpRecord>(_ line: L, _ record: D) -> Bool {
        if !line.cardId.isEmpty && !record.cardId.isEmpty { return line.cardId == record.cardId }
        return !line.sessionId.isEmpty && line.sessionId == record.sessionId
    }

    static func newCount(_ rows: [CatchUpRow]) -> Int { rows.filter(\.isNew).count }

    // MARK: - projects and the filter

    /// One row per project by name; the folder only where two names are equal.
    static func projects(_ rows: [CatchUpRow]) -> [CatchUpProject] {
        var roots: [String: Set<String>] = [:]
        for row in rows where !row.project.isEmpty {
            var held = roots[row.project] ?? []
            if !row.root.isEmpty { held.insert(row.root) }
            roots[row.project] = held
        }
        var out: [CatchUpProject] = []
        for (name, held) in roots {
            if held.count < 2 {
                out.append(CatchUpProject(id: name, name: name, root: "", title: name))
                continue
            }
            for root in held {
                let parts = root.split(separator: "/")
                let folder = parts.count > 1 ? String(parts[parts.count - 2]) : root
                out.append(CatchUpProject(id: root, name: name, root: root,
                                          title: "\(name) (\(folder))"))
            }
        }
        return out.sorted { $0.title < $1.title }
    }

    /// "Since last time" limits the decisions only (the Mac answers that);
    /// the diary's last day always shows. A diary line with no folder of its
    /// own shows under both of two equal names rather than under neither.
    static func filtered(_ rows: [CatchUpRow], filter: CatchUpFilter, project: CatchUpProject?,
                         now: Date, calendar: Calendar) -> [CatchUpRow] {
        let dayStart = calendar.startOfDay(for: now).timeIntervalSince1970
        let weekStart = now.timeIntervalSince1970 - 7 * 86400
        return rows.filter { row in
            if let project {
                if row.project != project.name { return false }
                if !project.root.isEmpty && !row.root.isEmpty && row.root != project.root {
                    return false
                }
            }
            switch filter.window {
            case .since, .all: return true
            case .today: return row.at >= dayStart
            case .week: return row.at >= weekStart
            }
        }
    }

    static func filterLine(_ filter: CatchUpFilter, project: CatchUpProject?) -> String {
        guard filter.isOn else { return "" }
        var parts: [String] = []
        if filter.window != .since { parts.append(filter.window.title) }
        if !filter.projectKey.isEmpty { parts.append(project?.title ?? filter.projectKey) }
        return "Showing " + parts.joined(separator: ", ")
    }

    // MARK: - headings and times

    /// "Still open" first, then the rest by time.
    static func sections(_ rows: [CatchUpRow], now: Date, calendar: Calendar) -> [CatchUpSection] {
        var out: [CatchUpSection] = []
        let open = rows.filter(\.unresolved)
        if !open.isEmpty { out.append(CatchUpSection(title: stillOpen, rows: open)) }
        for row in rows where !row.unresolved {
            let title = heading(row.at, now: now, calendar: calendar)
            if let last = out.indices.last, out[last].title == title {
                out[last].rows.append(row)
            } else {
                out.append(CatchUpSection(title: title, rows: [row]))
            }
        }
        return out
    }

    /// "Tonight" is 22:00 to 07:00, and stays tonight until noon.
    static func heading(_ at: Double, now: Date, calendar: Calendar) -> String {
        let date = Date(timeIntervalSince1970: at)
        let today = calendar.startOfDay(for: now)
        let hour = calendar.component(.hour, from: now)
        func moment(_ day: Date, _ h: Int) -> Date {
            calendar.date(bySettingHour: h, minute: 0, second: 0, of: day) ?? day
        }
        let yesterday = calendar.date(byAdding: .day, value: -1, to: today) ?? today
        if hour < 12 {
            if date >= moment(yesterday, 22) && date < moment(today, 7) { return "Tonight" }
        } else if hour >= 22 {
            if date >= moment(today, 22) { return "Tonight" }
        }
        if date >= today { return "Today" }
        if date >= yesterday { return "Yesterday" }
        return day(date, calendar)
    }

    /// "22:40", "yesterday 22:40", "3 Dec 22:40".
    static func time(_ at: Double, now: Date, calendar: Calendar) -> String {
        let date = Date(timeIntervalSince1970: at)
        let today = calendar.startOfDay(for: now)
        let yesterday = calendar.date(byAdding: .day, value: -1, to: today) ?? today
        if date >= today { return clock(date, calendar) }
        if date >= yesterday { return "yesterday " + clock(date, calendar) }
        return day(date, calendar, short: true) + " " + clock(date, calendar)
    }

    private static let months = [
        "January", "February", "March", "April", "May", "June", "July", "August",
        "September", "October", "November", "December",
    ]

    // Spelled from the parts: a `DateFormatter` made for every row held the
    // page for a sixth of a second at a thousand rows.
    private static func day(_ date: Date, _ calendar: Calendar, short: Bool = false) -> String {
        let parts = calendar.dateComponents([.day, .month], from: date)
        let month = months[((parts.month ?? 1) - 1) % months.count]
        return "\(parts.day ?? 1) \(short ? String(month.prefix(3)) : month)"
    }

    private static func clock(_ date: Date, _ calendar: Calendar) -> String {
        let parts = calendar.dateComponents([.hour, .minute], from: date)
        return String(format: "%02d:%02d", parts.hour ?? 0, parts.minute ?? 0)
    }

    static func since(_ mark: CatchUpMark, now: Date, calendar: Calendar) -> String {
        if mark.at > 0 { return "Since " + time(mark.at, now: now, calendar: calendar) }
        return mark.cursor > 0 ? "Since last time" : "Everything so far"
    }

    /// The row on Agents. `more`: the Mac holds more than was counted.
    static func summary(count: Int, more: Bool, mark: CatchUpMark, now: Date,
                        calendar: Calendar) -> String {
        guard count > 0 else { return "Nothing new" }
        let words = "\(count)\(more ? "+" : "") new"
        if mark.at > 0 {
            return words + " since " + time(mark.at, now: now, calendar: calendar)
        }
        return mark.cursor > 0 ? words + " since last time" : words
    }

    // MARK: - notes

    static func notes(historyGap: Bool, storageGap: Bool, observationStart: Double,
                      calendar: Calendar) -> [String] {
        var out = [footNote]
        if historyGap {
            out.append("Some older records are no longer available. Your previous caught-up position predates retained history.")
        }
        if storageGap {
            out.append("History is incomplete: Dark Army could not save some events.")
        }
        if observationStart > 0 {
            let start = Date(timeIntervalSince1970: observationStart)
            let day = "\(day(start, calendar, short: true)) \(calendar.component(.year, from: start))"
            out.append("The record begins \(day). Earlier decisions are unavailable.")
        }
        return out
    }

    /// One of the two lists loaded: it is shown and the other is named, with
    /// the Mac's own reason where it gave one.
    static func missingLine(diary: Bool, decisions: Bool, reason: String = "") -> String {
        if diary && !decisions {
            let line = "Questions and answers did not load."
            return reason.isEmpty ? line : line + " " + reason
        }
        if decisions && !diary { return "What happened in the last day did not load." }
        if !diary && !decisions {
            // Both reads failed over lines this phone still holds.
            let line = "Neither what happened in the last day nor questions and answers loaded."
            return reason.isEmpty ? line : line + " " + reason
        }
        return ""
    }

    /// The lines this phone holds are drawn whether or not the read answered;
    /// a read that did not is a diary that did not load.
    static func diaryRead<L>(answered: Bool, held: [L]) -> (lines: [L], failed: Bool) {
        (held, !answered)
    }
}

/// A past question in plain words. No stored word is drawn.
enum PastQuestion {
    static let gone = "This agent is gone, so the answer cannot change."

    static func statusWords(kind: String, status: String, outcome: String) -> String {
        if kind == "permission" {
            if outcome == "allow" { return "Allowed" }
            if outcome == "deny" { return "Denied" }
        }
        switch status {
        case "answered_observed", "delivered_unconfirmed": return "Answered"
        case "open": return "Still open"
        case "superseded": return "A newer question replaced it"
        default: return "Nobody saw how this ended"
        }
    }

    static func sourceWords(_ provenance: String) -> String {
        switch provenance {
        case "agent declaration": return "The agent said so"
        case "observed card transition": return "Seen on the board"
        case "verdict staged for hook", "verdict sent to channel": return "Sent to the agent"
        default: return ""
        }
    }

    /// The answer as words, or nil where none was recorded. `options` are the
    /// offered answers, one list per question.
    static func answer(kind: String, status: String, outcome: String,
                       options: [[String]]) -> String? {
        guard status == "answered_observed" || status == "delivered_unconfirmed" else {
            return nil
        }
        if kind == "permission" {
            return outcome == "allow" ? "Allow" : outcome == "deny" ? "Deny" : nil
        }
        let words = outcome.trimmingCharacters(in: .whitespacesAndNewlines)
        if words.isEmpty { return nil }
        if words == "Answer sent in the person's own words" { return "In your own words" }
        let sent = "Answer choices sent: "
        if words.hasPrefix(sent) {
            guard let groups = try? JSONDecoder().decode(
                [[Int]].self, from: Data(words.dropFirst(sent.count).utf8)) else { return nil }
            let picked = groups.enumerated().flatMap { index, group in
                group.compactMap { choice -> String? in
                    guard options.indices.contains(index),
                          options[index].indices.contains(choice) else { return nil }
                    return options[index][choice]
                }
            }
            return picked.isEmpty ? nil : picked.joined(separator: ", ")
        }
        // The harness's own result: `…"question"="answer"…`.
        if words.hasPrefix("User has answered") || words.hasPrefix("Your questions have been answered") {
            let parts = words.components(separatedBy: "\"=\"").dropFirst()
            let picked = parts.compactMap { $0.components(separatedBy: "\"").first }
                .filter { !$0.isEmpty }
            return picked.isEmpty ? nil : picked.joined(separator: ", ")
        }
        return words
    }

    /// A question or a permission was asked of somebody; a card event was not.
    static func wasAsked(kind: String) -> Bool {
        kind == "question" || kind == "response_request" || kind == "permission"
    }

    /// The line over a card event: what happened and when.
    static func happened(kind: String, status: String, outcome: String, at: Double,
                         now: Date, calendar: Calendar) -> String {
        let what = CatchUpRowKind.record(kind, status: status, outcome: outcome).spoken
        let when = CatchUpTimeline.time(at, now: now, calendar: calendar)
        return what.isEmpty ? when : what.prefix(1).uppercased() + what.dropFirst() + ", " + when
    }

    static func asked(who: String, at: Double, now: Date, calendar: Calendar) -> String {
        let name = who.isEmpty ? "The agent" : who
        return "\(name) asked, \(CatchUpTimeline.time(at, now: now, calendar: calendar))"
    }

    /// Only a question whose agent is still there and can be written to.
    static func canChange(kind: String, status: String, present: Bool, writable: Bool) -> Bool {
        (kind == "question" || kind == "response_request") && status != "open"
            && present && writable
    }

    /// Why there is no button: gone, or here and with no way to write to it.
    static func cannotChange(present: Bool) -> String {
        present ? "This agent cannot be written to from here, so the answer cannot change." : gone
    }

    /// The choices that were not the answer. An answer to two questions is
    /// both choices, joined as `answer` joins them.
    static func others(_ options: [[String]], answer: String?) -> [String] {
        let given = ", " + (answer ?? "") + ", "
        return options.flatMap { $0 }.filter { !given.contains(", " + $0 + ", ") }
    }

    static func opening(_ question: String) -> String {
        "About your question \"\(question)\": "
    }

    /// The field's new text, or nil to leave a written one alone.
    static func fill(current: String, question: String) -> String? {
        current.isEmpty ? opening(question) : nil
    }
}
