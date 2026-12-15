import Foundation

/// How Prep and Backlog group their cards under epics (`docs/epics.md`).
///
/// Plain strings and integers, Foundation only: the phone carries a byte
/// copy at the bottom of its `BoardView.swift` beside `BoardRowFold`, and
/// `test_board_epics_pin.py` holds the two equal. The daemon decides who is
/// in which epic and in what order; this file only decides how a row of cards
/// is cut into sections and which sections are drawn folded.
enum BoardEpics {
    /// The rows that draw epic headings; In progress and Done stay flat.
    static let groupedRows = ["prep", "backlog"]

    /// Folds kept on disk, a bound so a long-lived board cannot grow the file.
    static let foldCap = 200

    static func groups(_ row: String) -> Bool {
        groupedRows.contains(row)
    }

    /// A card's place in its epic: the daemon's string as a positive number,
    /// 0 for empty or garbage (unranked, drawn after the ranked ones).
    static func rank(_ raw: String) -> Int {
        guard let n = Int(raw.trimmingCharacters(in: .whitespaces)), n > 0 else { return 0 }
        return n
    }

    struct Member: Equatable {
        var id: String
        var epic: String
        var rank: Int
    }

    enum Section: Equatable {
        case epic(id: String, members: [String])
        case loose([String])
    }

    /// Cut one row's cards, in the order given, into sections: every epic
    /// first, in the order of its best-placed member, its members by
    /// `(rank, index)` with unranked last; then **one** loose section holding
    /// every card with no epic (or an epic the board does not know), in the
    /// order given. A row with no epic card at all is that one loose section
    /// and is drawn flat; with epics, the loose section gets its own
    /// collapsible heading (`looseKey`, `hasEpics`).
    static func sections(_ cards: [Member], known: Set<String>) -> [Section] {
        var out: [Section] = []
        var done = Set<String>()
        var loose: [String] = []
        for card in cards {
            if known.contains(card.epic) && !card.epic.isEmpty {
                if done.contains(card.epic) { continue }
                done.insert(card.epic)
                let mine = cards.enumerated().filter { $0.element.epic == card.epic }
                let ordered = mine.sorted { a, b in
                    let ra = a.element.rank == 0 ? Int.max : a.element.rank
                    let rb = b.element.rank == 0 ? Int.max : b.element.rank
                    return ra != rb ? ra < rb : a.offset < b.offset
                }
                out.append(.epic(id: card.epic, members: ordered.map { $0.element.id }))
            } else {
                loose.append(card.id)
            }
        }
        if !loose.isEmpty { out.append(.loose(loose)) }
        return out
    }

    /// Whether any section is an epic, i.e. whether the loose section needs
    /// its own heading rather than being the whole row.
    static func hasEpics(_ sections: [Section]) -> Bool {
        sections.contains { if case .epic = $0 { return true } else { return false } }
    }

    /// The fold key of a row's "No epic" section; never an epic id.
    static func looseKey(_ row: String) -> String {
        "none:" + row
    }

    /// Whether an epic's cards are hidden: folded, unless a search is on, in
    /// which case every matching card is shown inside its epic.
    static func drawnFolded(_ epic: String, folds: Set<String>, searching: Bool) -> Bool {
        !searching && folds.contains(epic)
    }

    static func toggled(_ folds: Set<String>, _ epic: String) -> Set<String> {
        var next = folds
        if next.contains(epic) { next.remove(epic) } else { next.insert(epic) }
        return next
    }

    /// Folds for epics the board still knows, so a deleted epic's fold does
    /// not linger on disk.
    static func pruned(_ folds: Set<String>, known: Set<String>) -> Set<String> {
        folds.filter { known.contains($0) || $0.hasPrefix("none:") }
    }

    /// The stored form: sorted, comma-joined, at most `foldCap` ids.
    static func encode(joined folds: Set<String>) -> String {
        folds.filter { !$0.isEmpty && !$0.contains(",") }
            .sorted().prefix(foldCap).joined(separator: ",")
    }

    static func decode(joined text: String) -> Set<String> {
        Set(text.split(separator: ",").map(String.init).filter { !$0.isEmpty }.prefix(foldCap))
    }

    /// The heading's count: `Login flow · 3`.
    static func countLine(title: String, count: Int) -> String {
        let name = title.trimmingCharacters(in: .whitespacesAndNewlines)
        return "\(name.isEmpty ? "Epic" : name) · \(max(0, count))"
    }

    /// The four stages an epic's bar is cut into, in board order.
    static let stageRows = ["prep", "backlog", "in_progress", "done"]

    /// How many of an epic's cards sit in each stage, in `stageRows` order,
    /// counted across the whole board; a card in any other row is left out.
    static func stageCounts(_ epic: String, cards: [(epic: String, row: String)]) -> [Int] {
        stageRows.map { row in cards.filter { $0.epic == epic && $0.row == row }.count }
    }

    /// The fact line under an epic's name: `3 of 7 done · 2 here`.
    static func tallyLine(stages: [Int], here: Int) -> String {
        let total = stages.reduce(0) { $0 + max(0, $1) }
        let done = stages.count == stageRows.count ? max(0, stages[3]) : 0
        return "\(done) of \(total) done · \(max(0, here)) here"
    }

    /// START's words on an epic, before and after the first press.
    static func startWord(planned: Int, armed: Bool) -> String {
        let n = max(0, planned)
        return armed ? "CONFIRM START \(n)" : "START \(n) PLANNED"
    }

    /// The heading over a row's cards that belong to no epic.
    static let looseTitle = "Not in an epic"
}
