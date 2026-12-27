import Foundation

/// The rules for a held History report, pure so a test can drive them
/// (`plans/2026-12-05-history-speed.md`, E). A held report shows at once while
/// its range is read again; these say when it may still be shown, when the
/// page must ask again for the report already on screen, and how a refresh
/// that did not land leaves it.
enum HistoryHold {
    /// A held report older than this is not shown as an answer any more.
    static let maxAge: TimeInterval = 600

    /// May a report held since `heldAt` still be shown for `range`? Never past
    /// `maxAge`, and a `today` report never into a different local day.
    static func usable(range: String, heldAt: Date, now: Date = Date(),
                       calendar: Calendar = .current) -> Bool {
        guard now.timeIntervalSince(heldAt) <= maxAge else { return false }
        return !dayRolled(range: range, loadedAt: heldAt, now: now, calendar: calendar)
    }

    /// A `today` report read on an earlier local day.
    static func dayRolled(range: String, loadedAt: Date?, now: Date = Date(),
                          calendar: Calendar = .current) -> Bool {
        guard range == "today", let loadedAt else { return false }
        return !calendar.isDate(loadedAt, inSameDayAs: now)
    }

    /// The page's `.task` guard: ask again unless the report on screen is the
    /// one for this range and project, its last refresh landed and it is not
    /// yesterday's `today`.
    static func needsFetch(loadedMatches: Bool, stale: Bool, range: String,
                           loadedAt: Date?, now: Date = Date(),
                           calendar: Calendar = .current) -> Bool {
        if !loadedMatches || stale { return true }
        return dayRolled(range: range, loadedAt: loadedAt, now: now, calendar: calendar)
    }

    /// How a refresh over a held report ended.
    enum Outcome { case landed, failed, cancelled }

    /// `(stale, failed)` after a refresh over a held report. A cancel only
    /// marks the report stale; only a failure says so out loud.
    static func flags(after outcome: Outcome) -> (stale: Bool, failed: Bool) {
        switch outcome {
        case .landed: return (false, false)
        case .failed: return (true, true)
        case .cancelled: return (true, false)
        }
    }
}

/// Which assistants History adds up, as the toolbar's menu offers them. The
/// last one left cannot be turned off.
enum HistoryAssistants {
    static func picked(_ id: String, claude: Bool, grok: Bool) -> (claude: Bool, grok: Bool) {
        let next = id == "grok" ? (claude, !grok) : (!claude, grok)
        return next.0 || next.1 ? next : (claude, grok)
    }

    static func menu(claude: Bool, grok: Bool,
                     set: @escaping ((claude: Bool, grok: Bool)) -> Void) -> PlaceMenu {
        PlaceMenu(title: claude && grok ? "Claude and Grok" : (grok ? "Grok" : "Claude"),
                  symbol: "sparkle",
                  rows: [("claude", "Claude", claude), ("grok", "Grok", grok)],
                  note: "Codex is always included",
                  pick: { set(picked($0, claude: claude, grok: grok)) })
    }
}
