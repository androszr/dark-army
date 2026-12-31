import Foundation

/// How the Done column ends: what still wants somebody stands on top as cards,
/// then what was finished with today, then what is older
/// (`docs/panel-window-contract.md`, *Above, beside and at the end of the
/// columns*). Each list is in the order it is drawn.
struct BoardDoneTail: Equatable {
    var top: [String] = []
    var today: [String] = []
    var older: [String] = []

    /// Merged, live or done, and nothing in it waits for the person. A close
    /// an agent made that nobody has read stays on top.
    static func finishedWith(_ kind: CardStateKind, waits: Bool, unread: Bool) -> Bool {
        guard !waits else { return false }
        switch kind {
        case .merged, .live: return true
        case .done: return !unread
        default: return false
        }
    }

    struct Card: Equatable {
        var id: String
        /// When it finished; nil where nobody said, which counts as older.
        var finishedAt: Double?
    }

    /// `cards` in the column's own order; `finished` are the ones finished
    /// with. Today is the Mac's own day, newest first, unless `keepsOrder`:
    /// the board is sorted another way, and each list keeps the given order.
    static func split(_ cards: [Card], finished: Set<String>, now: Date,
                      calendar: Calendar = .current,
                      keepsOrder: Bool = false) -> BoardDoneTail {
        let start = calendar.startOfDay(for: now).timeIntervalSince1970
        var out = BoardDoneTail()
        var tail: [Card] = []
        for card in cards {
            if finished.contains(card.id) { tail.append(card) } else { out.top.append(card.id) }
        }
        let sorted = keepsOrder ? tail : tail.enumerated().sorted { a, b in
            let x = a.element.finishedAt ?? 0, y = b.element.finishedAt ?? 0
            return x != y ? x > y : a.offset < b.offset
        }.map(\.element)
        out.today = sorted.filter { ($0.finishedAt ?? 0) >= start }.map(\.id)
        out.older = sorted.filter { ($0.finishedAt ?? 0) < start }.map(\.id)
        return out
    }

    /// The cards with a line of their own, top first.
    func drawn(todayOpen: Bool, olderOpen: Bool) -> [String] {
        (todayOpen ? today : []) + (olderOpen ? older : [])
    }

    static func todayWords(_ count: Int) -> String { "Merged today \u{00B7} \(count)" }
    static func olderWords(_ count: Int, open: Bool) -> String {
        open ? "Hide \(count) older" : "Show \(count) older"
    }
    static func readingWords(_ count: Int) -> String {
        "Reading the \(count) older \(count == 1 ? "card" : "cards")"
    }
}
