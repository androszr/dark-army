import Foundation

/// Mission Control's terminals as pages on the phone's Comm tab: which pages
/// there are and in what order, where the showing one stands, what VoiceOver
/// says, when a newly opened terminal becomes the showing page, and how each
/// page keeps its own unsent words and photos. Rules over plain tab ids with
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
            return "Mission Control terminal \(label)"
        }
        return "Mission Control terminal \(label), \(position.index) of \(position.count)"
    }

    /// The page one step along from `id`: forward is the next in the Mac's
    /// order. No wrap; nil at either end and for an id that is not a page.
    static func neighbour(of id: String, extra: [String], forward: Bool) -> String? {
        let all = ids(extra: extra)
        guard let at = all.firstIndex(of: id) else { return nil }
        let target = forward ? at + 1 : at - 1
        return all.indices.contains(target) ? all[target] : nil
    }

    /// The page to show after the Mac's tab list changed, and the id still
    /// waiting. A terminal opened with + waits in `pending` until the Mac
    /// lists it, then becomes the showing page and stops waiting; until then
    /// the page stays `kept`. The caller passes
    /// `MissionTabRules.selection(terminalTab, tabs: mission.tabs)` as
    /// `kept`, so the vanish rule stays the byte-pinned one.
    static func arrive(kept: String, pending: String,
                       extra: [String]) -> (shown: String, pending: String) {
        guard !pending.isEmpty, extra.contains(pending) else {
            return (kept, pending)
        }
        return (pending, "")
    }

    /// One page's unsent message: its words, the photos already on the Mac
    /// for it, and the staging folder they went into.
    struct Parked: Equatable {
        var draft: String
        var staged: [String]
        var stagingId: String

        /// Whether there is anything worth keeping for the page.
        var holdsAnything: Bool { !draft.isEmpty || !staged.isEmpty }
    }

    /// The page change: the leaving page's message is parked under its id
    /// (an empty one parks nothing, unless a photo is still on its way into
    /// its folder — `uploading`), and the arriving page's parked message
    /// comes back out — or, with nothing parked, an empty one in the `fresh`
    /// staging folder. What was typed on one page never becomes another
    /// page's message, and a page whose photo is still uploading comes back
    /// to its own folder, so the photo lands on the message it was picked for.
    static func swap(current: Parked, parked: [String: Parked],
                     leaving: String, arriving: String,
                     fresh: String,
                     uploading: Bool = false) -> (current: Parked, parked: [String: Parked]) {
        guard leaving != arriving else { return (current, parked) }
        var kept = parked
        if current.holdsAnything || uploading {
            kept[leaving] = current
        } else {
            kept.removeValue(forKey: leaving)
        }
        let next = kept.removeValue(forKey: arriving)
            ?? Parked(draft: "", staged: [], stagingId: fresh)
        return (next, kept)
    }

    /// Drops what was parked for a terminal the Mac no longer lists. Main is
    /// never dropped.
    static func prune(_ parked: [String: Parked], extra: [String]) -> [String: Parked] {
        parked.filter { $0.key.isEmpty || extra.contains($0.key) }
    }
}
