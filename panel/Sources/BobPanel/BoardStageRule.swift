import Foundation

/// How the cards of one column stand: those that wait for the person first.
/// `order` is the iPhone's body word for word
/// (`host/tests/test_mac_board_columns.py`).
enum BoardStageRule {
    /// The cards that wait for the person, then the others, each half in the
    /// order it was given. Nothing else sorts.
    static func order(_ ids: [String], waiting: Set<String>) -> [String] {
        ids.filter { waiting.contains($0) } + ids.filter { !waiting.contains($0) }
    }

    /// The order drawn while a card is dragged, a list or a question is open
    /// or a press is held: the one on screen, with the cards that have gone
    /// dropped and the new ones at the end. Nothing held is the live order.
    static func steady(_ live: [String], held: [String]?) -> [String] {
        guard let held else { return live }
        let present = Set(live), known = Set(held)
        return held.filter { present.contains($0) } + live.filter { !known.contains($0) }
    }
}
