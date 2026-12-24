import Foundation

/// The order the Board draws a stage's cards in, as a rule with no view in
/// it, so a card's sheet swipes to the neighbour that stands under it: the
/// cards that wait for the person first, then the Mac's order
/// (`BoardStageRule.order`). Read by `PhoneSheetFrame`.
///
/// Foundation only, so the host suite compiles and runs it under `swiftc`
/// (`host/tests/test_phone_card_sheet_swipe.py`) and the phone job runs the
/// same table (`CardSheetSwipeTests.swift`).
enum CardSheetSwipe {
    /// The ids in drawn order, a repeated id dropped keeping its first place:
    /// the list `AgentSheetSwipe.neighbour(of:in:_:)` walks.
    static func order<Card>(_ cards: [Card], waiting: Set<String>,
                            id: (Card) -> String) -> [String] {
        var seen = Set<String>()
        let ids = cards.map(id).filter { seen.insert($0).inserted }
        return ids.filter { waiting.contains($0) } + ids.filter { !waiting.contains($0) }
    }
}
