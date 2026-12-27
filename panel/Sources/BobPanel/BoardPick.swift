import CoreGraphics
import Foundation

/// The card the keyboard is on and the cards picked together
/// (`docs/panel-window-contract.md`, *Searching and picking cards*). Pure: it
/// reads the columns as they stand on screen and sends nothing.
struct BoardPick: Equatable {
    /// One open column's cards, top first, as drawn.
    struct Column: Equatable {
        var id: String
        var cards: [String]
    }

    enum Way: Equatable { case left, right, up, down }

    /// How the cards stand: columns side by side, one stage two cards wide,
    /// or one list of lines.
    enum Shape: Equatable { case columns, stage, lines }

    /// The card with the ring.
    var chosen: String? = nil
    /// The ticked cards, in the order they were ticked.
    var ticked: [String] = []
    /// Where a run of cards starts.
    var anchor: String? = nil
    /// The column that draws tick boxes, by its name.
    var column: String? = nil

    /// Whether the bar for several cards is on show.
    var several: Bool { !ticked.isEmpty || column != nil }
    var isEmpty: Bool { chosen == nil && !several }

    mutating func choose(_ id: String?) {
        chosen = id
        if ticked.isEmpty { anchor = id }
    }

    mutating func clear() { self = BoardPick() }

    /// The ticks go; the chosen card stays.
    mutating func clearTicks() {
        ticked = []
        column = nil
        anchor = chosen
    }

    /// Show the tick boxes of one column. Ticks made in another are dropped.
    mutating func select(in name: String, holding: Set<String>) {
        ticked.removeAll { !holding.contains($0) }
        column = name
    }

    mutating func toggle(_ id: String) {
        if let at = ticked.firstIndex(of: id) {
            ticked.remove(at: at)
        } else {
            ticked.append(id)
        }
        anchor = id
    }

    /// Everything between the anchor and `id` in `cards`, one column as drawn
    /// now. With no anchor in that column the card alone is ticked.
    mutating func run(to id: String, in cards: [String]) {
        guard let end = cards.firstIndex(of: id) else { return }
        let start = anchor.flatMap { cards.firstIndex(of: $0) } ?? end
        for one in cards[min(start, end)...max(start, end)] where !ticked.contains(one) {
            ticked.append(one)
        }
        if anchor == nil || !cards.contains(anchor ?? "") { anchor = id }
    }

    /// A card that left the board leaves the choice; no neighbour takes it.
    mutating func keep(_ onBoard: Set<String>) {
        if let id = chosen, !onBoard.contains(id) { chosen = nil }
        if let id = anchor, !onBoard.contains(id) { anchor = nil }
        ticked.removeAll { !onBoard.contains($0) }
    }

    /// The ticked cards the bar counts, names and sends: on screen, and still
    /// fit for the step.
    func acting(visible: Set<String>, fits: (String) -> Bool) -> [String] {
        ticked.filter { visible.contains($0) && fits($0) }
    }

    /// The ticked cards a search or a filter hides. They stay ticked and are
    /// not sent.
    func hidden(visible: Set<String>) -> Int {
        ticked.filter { !visible.contains($0) }.count
    }

    // MARK: - The arrows

    /// The card one step that way, or nil where the edge stops it. `frames`
    /// are the cards as laid out, for the nearest height; a card with none
    /// is judged by its number in the column. The first arrow chooses the
    /// first card of In progress that waits, else the first card there is.
    func moved(_ way: Way, in columns: [Column], shape: Shape, waiting: Set<String>,
               frames: [String: CGRect]) -> String? {
        let columns = columns.filter { !$0.cards.isEmpty }
        guard let id = chosen,
              let at = columns.firstIndex(where: { $0.cards.contains(id) }),
              let row = columns[at].cards.firstIndex(of: id)
        else {
            let first = columns.first { $0.id == "in_progress" }?.cards
                .first { waiting.contains($0) }
            return first ?? columns.first?.cards.first
        }
        let cards = columns[at].cards
        switch shape {
        case .columns:
            switch way {
            case .up: return row > 0 ? cards[row - 1] : nil
            case .down: return row + 1 < cards.count ? cards[row + 1] : nil
            case .left, .right:
                let next = way == .left ? at - 1 : at + 1
                guard columns.indices.contains(next) else { return nil }
                return Self.nearest(id, row: row, in: columns[next].cards, frames: frames)
            }
        case .stage:
            return Self.beside(id, row: row, way: way, in: cards, frames: frames)
        case .lines:
            let all = columns.flatMap(\.cards)
            guard let here = all.firstIndex(of: id) else { return nil }
            switch way {
            case .up: return here > 0 ? all[here - 1] : nil
            case .down: return here + 1 < all.count ? all[here + 1] : nil
            case .left: return at > 0 ? columns[at - 1].cards.first : nil
            case .right: return at + 1 < columns.count ? columns[at + 1].cards.first : nil
            }
        }
    }

    private static func nearest(_ id: String, row: Int, in cards: [String],
                                frames: [String: CGRect]) -> String? {
        guard let from = frames[id]?.midY else { return cards[min(row, cards.count - 1)] }
        let drawn = cards.compactMap { one in frames[one].map { (one, abs($0.midY - from)) } }
        return drawn.min { $0.1 < $1.1 }?.0 ?? cards[min(row, cards.count - 1)]
    }

    /// One stage stands two cards wide: beside is the card on the same row,
    /// above and below the nearest row that way, in the same half where it
    /// has one.
    private static func beside(_ id: String, row: Int, way: Way, in cards: [String],
                               frames: [String: CGRect]) -> String? {
        guard let from = frames[id] else {
            let next = way == .up || way == .left ? row - 1 : row + 1
            return cards.indices.contains(next) ? cards[next] : nil
        }
        let others = cards.compactMap { one in
            one == id ? nil : frames[one].map { (id: one, frame: $0) }
        }
        func sameRow(_ frame: CGRect) -> Bool { abs(frame.minY - from.minY) < 1 }
        switch way {
        case .left:
            return others.filter { sameRow($0.frame) && $0.frame.midX < from.midX }
                .max { $0.frame.midX < $1.frame.midX }?.id
        case .right:
            return others.filter { sameRow($0.frame) && $0.frame.midX > from.midX }
                .min { $0.frame.midX < $1.frame.midX }?.id
        case .up, .down:
            let beyond = others.filter {
                way == .down ? $0.frame.minY > from.minY + 1 : $0.frame.minY < from.minY - 1
            }
            guard let edge = way == .down ? beyond.map(\.frame.minY).min()
                                          : beyond.map(\.frame.minY).max() else { return nil }
            return beyond.filter { abs($0.frame.minY - edge) < 1 }
                .min { abs($0.frame.midX - from.midX) < abs($1.frame.midX - from.midX) }?.id
        }
    }
}
