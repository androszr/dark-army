import Foundation

/// Lead Agents' terminals as pages on the phone's Comm tab: which pages
/// there are and in what order, where the showing one stands, what VoiceOver
/// says. Each page's unsent words and photos, and when a newly opened terminal
/// becomes the showing page, are `ChatDrafts`'. Rules over plain tab ids with
/// no view in them; Foundation only, so the host suite compiles and runs them
/// under `swiftc` (`host/tests/test_phone_mission_pages.py`) and the phone job
/// runs the same table (`MissionPagesTests.swift`).
///
/// `""` is the main terminal, every other id an extra tab's, in the Mac's
/// order (`mission.tabs`). The vanish rule — a page the Mac stopped listing
/// falls back to main — is `MissionTabRules.selection`, byte-pinned to the
/// Mac; nothing here re-derives it.
enum MissionPages {
    /// Where a page stands among the pages, in the person's words: `index`
    /// counts from one.
    struct Position: Equatable {
        let index: Int
        let count: Int
    }

    /// Every page, main first, then each extra tab in the Mac's order.
    static func ids(extra: [String]) -> [String] {
        [""] + extra
    }

    /// One dot per page, and none at all while main is the only page.
    static func showsDots(extra: [String]) -> Bool {
        !extra.isEmpty
    }

    /// The page's place among `ids(extra:)`; nil for an id that is not a page.
    static func position(of id: String, extra: [String]) -> Position? {
        let all = ids(extra: extra)
        guard let at = all.firstIndex(of: id) else { return nil }
        return Position(index: at + 1, count: all.count)
    }

    /// What VoiceOver reads for the header's name: the terminal, then its
    /// place when there is more than one page.
    static func spoken(label: String, position: Position?) -> String {
        guard let position, position.count > 1 else {
            return "Lead Agents terminal \(label)"
        }
        return "Lead Agents terminal \(label), \(position.index) of \(position.count)"
    }

    /// The page one step along from `id`: forward is the next in the Mac's
    /// order. No wrap; nil at either end and for an id that is not a page.
    static func neighbour(of id: String, extra: [String], forward: Bool) -> String? {
        let all = ids(extra: extra)
        guard let at = all.firstIndex(of: id) else { return nil }
        let target = forward ? at + 1 : at - 1
        return all.indices.contains(target) ? all[target] : nil
    }
}
