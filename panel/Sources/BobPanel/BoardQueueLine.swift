import Foundation

/// The Queue column's one rule: what is drawn of a project's line, the words,
/// and the `before_id` each move sends.
///
/// The column reads **bottom up**: place 1, the card that starts next, is the
/// lowest, so down is sooner and up is later. That direction lives here and
/// nowhere else; no view computes an index. The places themselves are the
/// daemon's (`queue_place`), never worked out on this side.
///
/// Foundation only. The Mac and the phone carry this block byte-equal
/// (`host/tests/test_board_queue_column.py`).
enum BoardQueueLine {
    /// One queued card as the rule reads it.
    struct Member: Equatable {
        let id: String
        let place: Int
        let ready: Bool
        let scout: Bool
    }

    /// How many of the nearest to start a long line shows before it is opened.
    static let openCount = 6

    /// The ids drawn, **top to bottom** (place 1 last), and how many later
    /// ones are held back. `all` is a search, or a line opened in full.
    static func drawn(_ members: [Member], shown all: Bool) -> (ids: [String], held: Int) {
        let line = ordered(members).map(\.id)
        let count = all ? line.count : min(line.count, openCount)
        return (Array(line.prefix(count).reversed()), line.count - count)
    }

    /// The `before_id` that starts this card one place sooner, or nil where it
    /// cannot: it waits, or it is already first of its kind.
    static func sooner(_ id: String, in line: [Member]) -> String? {
        let kind = movable(id, in: line)
        guard let at = kind.firstIndex(of: id), at > 0 else { return nil }
        return kind[at - 1]
    }

    /// The `before_id` that starts it next of its kind.
    static func next(_ id: String, in line: [Member]) -> String? {
        let kind = movable(id, in: line)
        guard let at = kind.firstIndex(of: id), at > 0 else { return nil }
        return kind.first
    }

    /// The `before_id` that starts it one place later: the ready card two
    /// places behind, or `""`, the back of the queue.
    static func later(_ id: String, in line: [Member]) -> String? {
        let kind = movable(id, in: line)
        guard let at = kind.firstIndex(of: id), at < kind.count - 1 else { return nil }
        return at + 2 < kind.count ? kind[at + 2] : ""
    }

    /// A card dropped on another: it takes exactly the number of the card it
    /// was dropped on. Nil on itself and on a card it cannot trade with.
    static func onto(_ id: String, target: String, in line: [Member]) -> String? {
        let kind = movable(id, in: line)
        guard id != target, let at = kind.firstIndex(of: id),
              let to = kind.firstIndex(of: target) else { return nil }
        if to < at { return target }
        return to + 1 < kind.count ? kind[to + 1] : ""
    }

    static func placeWord(_ place: Int, ready: Bool) -> String {
        ready && place == 1 ? "Next" : "\(place)"
    }

    /// " · 5 waiting", the queued cards that only wait on other cards and use
    /// no queue place; nothing while there are none.
    static func waitingWords(_ n: Int) -> String {
        n == 0 ? "" : " · \(n) waiting"
    }

    static func headline(queued: Int, limit: Int, taken: Int, places: Int,
                         waiting: Int = 0) -> String {
        "\(queued) of \(limit) queued" + waitingWords(waiting)
            + " · \(taken) of \(places) "
            + (places == 1 ? "place taken" : "places taken")
    }

    static func moreLine(_ held: Int) -> String {
        "Show \(held) more, later in line"
    }

    /// The line for VoiceOver.
    static func spoken(place: Int, ready: Bool, title: String, wait: String) -> String {
        let word = placeWord(place, ready: ready)
        var parts = [word == "Next" ? word : "Place \(word)", title]
        if !ready, let first = wait.first {
            parts.append(first.lowercased() + wait.dropFirst())
        }
        return parts.joined(separator: ", ")
    }

    private static func ordered(_ members: [Member]) -> [Member] {
        members.sorted { $0.place == $1.place ? $0.id < $1.id : $0.place < $1.place }
    }

    /// The ready cards of this card's kind, soonest first; empty for a card
    /// that waits or is not in the line. A scout trades with scouts alone.
    private static func movable(_ id: String, in line: [Member]) -> [String] {
        guard let mine = line.first(where: { $0.id == id }), mine.ready else { return [] }
        return ordered(line).filter { $0.ready && $0.scout == mine.scout }.map(\.id)
    }
}
