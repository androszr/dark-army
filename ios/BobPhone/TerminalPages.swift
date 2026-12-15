import Foundation

/// The full-screen raw terminal as pages: where the shown terminal stands
/// among the open ones, whether the band draws dots or a count, what
/// VoiceOver says, which terminal a step reaches, and which rung the sheet
/// stack lands on when the cover comes down. Rules over plain session ids with
/// no view in them; Foundation only, so the host suite compiles and runs them
/// under `swiftc` (`host/tests/test_phone_terminal_pages.py`) and the phone job
/// runs the same table (`TerminalPagesTests.swift`).
///
/// The order is the caller's: `TerminalSwitcher.entries(client.snapshot)`, the
/// byte-pinned `TerminalTabs.entries` order the Terminals screen draws. The
/// swipe's threshold is `AgentSheetSwipe.direction`'s and is not restated here.
enum TerminalPages {
    /// Where a terminal stands among the open ones, in the person's words:
    /// `index` counts from one.
    struct Position: Equatable {
        let index: Int
        let count: Int
    }

    /// At most this many terminals draw one dot each; more read "n of m".
    static let dotCap = 5

    /// The terminal's place in `ids`; nil for a session that is not listed.
    static func position(of id: String, in ids: [String]) -> Position? {
        guard let at = ids.firstIndex(of: id) else { return nil }
        return Position(index: at + 1, count: ids.count)
    }

    /// One dot per terminal, from two up to the cap.
    static func showsDots(count: Int) -> Bool {
        (2...dotCap).contains(count)
    }

    /// Past the cap the dots give way to a count.
    static func showsCount(count: Int) -> Bool {
        count > dotCap
    }

    /// The count text: "n of m", or "m open" for a current terminal that is
    /// no longer listed.
    static func mark(_ position: Position?, count: Int) -> String {
        guard let position else { return "\(count) open" }
        return "\(position.index) of \(position.count)"
    }

    /// What VoiceOver reads for the header's name: the terminal, then its
    /// place when there is more than one and it is listed.
    static func spoken(title: String, position: Position?) -> String {
        guard let position, position.count > 1 else { return "terminal \(title)" }
        return "terminal \(title), \(position.index) of \(position.count)"
    }

    /// The terminal one step along from `id`. No wrap. For an unlisted
    /// current, forward is the first entry and back is nil
    /// (`AgentSheetSwipe.neighbour`'s convention).
    static func neighbour(of id: String, in ids: [String], forward: Bool) -> String? {
        guard let at = ids.firstIndex(of: id) else { return forward ? ids.first : nil }
        let target = forward ? at + 1 : at - 1
        return ids.indices.contains(target) ? ids[target] : nil
    }

    /// The session the sheet stack's top rung follows to when the cover comes
    /// down: the shown terminal when it is not the one the rung was opened
    /// on, else nil.
    static func rungAfterCover(seed: String, shown: String) -> String? {
        shown == seed ? nil : shown
    }
}
