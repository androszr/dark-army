import Foundation

// The Library's rules (`docs/phone-contract.md`, *The Library*): which plans
// wait for the person, how plans group, what a report is called, and how long
// it takes to read. Foundation only (`test_phone_library.py` runs this file
// under `swiftc`); it reads the board's own cards and counts nothing a second
// way.

enum LibraryRules {
    static let waitingShown = 3
    static let groupShown = 8
    static let noAnswer = "No clear answer yet"

    /// Whether a press would start this plan now and nothing but the
    /// person's approval stands in the way.
    static func waits(_ card: BoardCard) -> Bool {
        card.column == "backlog" && !card.planPath.isEmpty
            && card.planApproved.isEmpty && card.sessionId.isEmpty
            && card.queueState != "queued" && !card.startWhenPlanned
            && card.goalMark.isEmpty
            && !card.dependencies.contains { !$0.met }
    }

    /// The waiting cards in the board's own order. Empty against a Mac that
    /// takes no approval.
    static func waiting(in board: Board) -> [BoardCard] {
        guard board.planApprovalSupported else { return [] }
        return board.cards.filter(waits)
    }

    /// The goals being worked on, in the board's order.
    static func runningGoals(in board: Board) -> [BoardCard] {
        board.cards.filter { $0.kind == "goal" && $0.column == "in_progress" }
    }

    /// The plans whose card waits, in the board's order, each once. Where the
    /// Mac cut the list (`truncated`) a waiting plan it left out is built from
    /// its card, so it never vanishes; on a whole list, a card without a row
    /// has a plan the Mac does not serve.
    static func waitingRows(_ rows: [PlanRow], board: Board,
                            truncated: Bool = false) -> [PlanRow] {
        var byCard: [String: PlanRow] = [:]
        var byPath: [String: PlanRow] = [:]
        for row in rows {
            if !row.cardId.isEmpty && byCard[row.cardId] == nil { byCard[row.cardId] = row }
            byPath[row.path] = row
        }
        var seen = Set<String>()
        return waiting(in: board).compactMap { card -> PlanRow? in
            // A plan two cards share is listed under one of them: the entry
            // is the waiting card's, so its buttons act on that card.
            var shared = byPath[planFile(card)]
            shared?.cardId = card.id
            shared?.cardTitle = card.title
            shared?.cardColumn = card.column
            let row = byCard[card.id] ?? shared ?? (truncated ? cardRow(card) : nil)
            guard let row, seen.insert(row.path).inserted else { return nil }
            return row
        }
    }

    /// The card's plan as the Mac reads it: an absolute path.
    static func planFile(_ card: BoardCard) -> String {
        card.planPath.hasPrefix("/") || card.root.isEmpty
            ? card.planPath : card.root + "/" + card.planPath
    }

    static func cardRow(_ card: BoardCard) -> PlanRow {
        var row = PlanRow()
        row.path = planFile(card)
        row.name = (row.path as NSString).lastPathComponent
        row.root = card.root
        row.project = card.project
        row.day = fileDay(row.name)
        row.title = card.title
        row.cardId = card.id
        row.cardTitle = card.title
        row.cardColumn = card.column
        return row
    }

    /// `2026-12-22` off the front of a plan's file name, else "".
    static func fileDay(_ name: String) -> String {
        name.range(of: #"^\d{4}-\d{2}-\d{2}"#, options: .regularExpression)
            .map { String(name[$0]) } ?? ""
    }

    struct Group: Equatable {
        var project: String
        var rows: [PlanRow]
    }

    /// One group per project: the chosen one first, then by newest plan.
    /// Newest first inside each, by the day in the file name; rows without a
    /// day keep their place at the end. A waiting plan is never listed again.
    static func groups(_ rows: [PlanRow], excluding waiting: [PlanRow],
                       chosen: String) -> [Group] {
        let taken = Set(waiting.map(\.path))
        var seen = Set<String>()
        var byProject: [String: [(Int, PlanRow)]] = [:]
        var order: [String] = []
        for (at, row) in rows.enumerated()
        where !taken.contains(row.path) && seen.insert(row.path).inserted {
            if byProject[row.project] == nil { order.append(row.project) }
            byProject[row.project, default: []].append((at, row))
        }
        let groups = order.map { project -> Group in
            let sorted = byProject[project, default: []].sorted {
                $0.1.day != $1.1.day ? $0.1.day > $1.1.day : $0.0 < $1.0
            }
            return Group(project: project, rows: sorted.map(\.1))
        }
        return groups.sorted { a, b in
            if (a.project == chosen) != (b.project == chosen) { return a.project == chosen }
            let newestA = a.rows.first?.day ?? "", newestB = b.rows.first?.day ?? ""
            return newestA != newestB ? newestA > newestB : a.project < b.project
        }
    }

    static func columnWords(_ column: String) -> String {
        switch column {
        case "prep": return "In Prep"
        case "backlog": return "In Backlog"
        case "queue": return "In line"
        case "in_progress": return "In progress"
        case "done": return "Done"
        default: return ""
        }
    }

    /// `today`, `yesterday`, the weekday within the week, `last week`, then
    /// the date. "" for no day or one that does not read.
    static func dayWords(_ day: String, now: Date,
                         calendar: Calendar = .current) -> String {
        let parts = day.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3,
              let date = calendar.date(from: DateComponents(
                year: parts[0], month: parts[1], day: parts[2]))
        else { return "" }
        let ago = calendar.dateComponents(
            [.day], from: date, to: calendar.startOfDay(for: now)).day ?? 0
        if ago == 0 { return "today" }
        if ago == 1 { return "yesterday" }
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_GB")
        format.calendar = calendar
        format.timeZone = calendar.timeZone
        if ago > 1 && ago < 7 {
            format.dateFormat = "EEEE"
        } else if ago >= 7 && ago < 14 {
            return "last week"
        } else {
            let thisYear = calendar.component(.year, from: now) == parts[0]
            format.dateFormat = thisYear ? "d MMM" : "d MMM yyyy"
        }
        return format.string(from: date)
    }

    // MARK: reports

    static func reportTitle(verdict: String) -> String {
        let words = verdict.trimmingCharacters(in: .whitespacesAndNewlines)
        return words.isEmpty ? noAnswer : words
    }

    /// The words that go with an amber icon; "" where nothing is amber
    /// beyond the title itself.
    static func answerWord(recommendation: String) -> String {
        switch recommendation.trimmingCharacters(in: .whitespacesAndNewlines) {
        case "needs-decision": return "Needs a decision"
        case "more-scouting": return "Needs more looking"
        default: return ""
        }
    }

    static func amber(verdict: String, recommendation: String) -> Bool {
        verdict.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            || !answerWord(recommendation: recommendation).isEmpty
    }

    static func wordCount(_ text: String) -> Int {
        text.split(whereSeparator: { $0.isWhitespace }).count
    }

    /// 200 words a minute, at least one.
    static func readingMinutes(words: Int) -> Int {
        max(1, (words + 199) / 200)
    }

    /// The first paragraph under *What was found*; "" where there is none.
    static func why(_ body: String) -> String {
        var lines = body.components(separatedBy: "\n")[...]
        guard let at = lines.firstIndex(where: {
            $0.hasPrefix("#")
                && $0.drop(while: { $0 == "#" })
                    .trimmingCharacters(in: .whitespaces) == "What was found"
        }) else { return "" }
        lines = lines[(at + 1)...]
        var paragraph: [String] = []
        for line in lines {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            if trimmed.hasPrefix("#") { break }
            if trimmed.isEmpty {
                if paragraph.isEmpty { continue }
                break
            }
            paragraph.append(trimmed)
        }
        return paragraph.joined(separator: " ")
    }
}

/// The plan a person pressed. The reader keeps this row: one worked out again
/// from the path would follow the list, and after Approve could name another
/// card on the same plan.
struct OpenedPlan: Hashable {
    let row: PlanRow

    static func == (a: OpenedPlan, b: OpenedPlan) -> Bool { a.row.path == b.row.path }
    func hash(into hasher: inout Hasher) { hasher.combine(row.path) }
}
