import Foundation

// The rules under the Queue column: the card a drag lands on, the order held
// until the board reports it, and the "agents at once" counter. A byte copy of
// `ios/BobPhone/BoardQueueRules.swift` from the enum down
// (`host/tests/test_mac_board_columns.py`).

enum BoardQueueRules {
    /// A dropped card stays where it was put for at most this long.
    static let holdSeconds: TimeInterval = 15

    /// The drawn list (top to bottom) after SwiftUI's `onMove`.
    static func moved(_ ids: [String], from: Int, to: Int) -> [String] {
        guard ids.indices.contains(from), to >= 0, to <= ids.count else { return ids }
        var out = ids
        let id = out.remove(at: from)
        out.insert(id, at: to > from ? to - 1 : to)
        return out
    }

    /// The card the drop landed on, the one `BoardQueueLine.onto` trades
    /// with. Nil where nothing moved, or where there is no card it may trade
    /// with between where it was and where it was put. `movable` is the cards
    /// of its own kind that are ready.
    static func target(from: Int, to: Int, ids: [String], movable: Set<String>) -> String? {
        guard ids.indices.contains(from), to >= 0, to <= ids.count,
              movable.contains(ids[from]), to != from, to != from + 1 else { return nil }
        var at = to > from ? to - 1 : to
        while at != from {
            if movable.contains(ids[at]) { return ids[at] }
            at += at < from ? 1 : -1
        }
        return nil
    }

    /// An order held after a drag, drawn top to bottom.
    struct Held: Equatable {
        var order: [String]
        var since: Date
        /// The card that was dragged.
        var moved = ""
    }

    /// What is drawn while a drag is held: the held order, with a card that
    /// joined since at the top (later in line) and one that left gone.
    static func drawn(_ reported: [String], held: Held?) -> [String] {
        guard let held else { return reported }
        let present = Set(reported), known = Set(held.order)
        return reported.filter { !known.contains($0) }
            + held.order.filter { present.contains($0) }
    }

    /// Whether the held order is let go: the board reports it, the Mac
    /// refused, or neither happened in time.
    static func released(_ held: Held, reported: [String], refused: Bool,
                         now: Date) -> Bool {
        if refused || now.timeIntervalSince(held.since) >= holdSeconds { return true }
        let present = Set(reported), known = Set(held.order)
        return held.order.filter { present.contains($0) }
            == reported.filter { known.contains($0) }
    }

    // MARK: - Agents at once

    /// Presses within this long are sent as one.
    static let settleSeconds: TimeInterval = 1

    /// One press of minus (`by` -1) or plus (`by` 1) from `current`, along the
    /// Mac's own list of choices; nil where there is nowhere to go.
    static func step(_ current: Int, by: Int, choices: [Int]) -> Int? {
        let sorted = choices.filter { $0 >= 1 }.sorted()
        return by > 0 ? sorted.first { $0 > current } : sorted.last { $0 < current }
    }

    /// The presses not sent yet.
    struct Burst: Equatable {
        var value: Int
        var at: Date
    }

    /// The number on screen: the presses not sent, else the one sent and not
    /// yet reported, else what the project runs on.
    static func shown(_ burst: Burst?, settling: String?, limit: Int, shared: Int) -> Int {
        if let burst { return burst.value }
        if let settling, let sent = Int(settling) { return sent == 0 ? shared : sent }
        return limit
    }

    static func due(_ burst: Burst, now: Date) -> Bool {
        now.timeIntervalSince(burst.at) >= settleSeconds
    }
}
