import Foundation

// The Menu's rows (`docs/phone-contract.md`, *The Menu*): which show, in which
// of three groups, and the line under each. Foundation only, so the host suite
// runs it under `swiftc` with `PhoneLanding.swift`. It is handed what the phone
// already holds and counts nothing a second way; a number it was not handed
// reads as the row's fixed words, never as zero.

enum MenuRules {
    struct Facts: Equatable {
        /// The Your Mac row's line (`YourMacRules.row`).
        var macLine = ""
        var library = false
        var waitingPlans = 0
        var goals = false
        var runningGoals = 0
        var checks = false
        var openChecks = 0
        var magpie = false
        var lastLinkAt: Double?
        var history = false
        var weekCards: Int?
        var ideas = false
        var ideasLine = ""
        var terminals = false
        var terminalsLine = ""
        var map = false
        var mapLine = ""
        var comm = false
        var commLine = ""
        /// The Mac's open alerts, for the Settings row's line.
        var openAlerts = 0

        init(macLine: String = "") { self.macLine = macLine }
    }

    /// One row. `id` is a `MenuSection`'s raw value, or `settings`.
    struct Item: Equatable, Identifiable {
        let id: String
        let title: String
        let line: String
    }

    static let settingsLine = "Connection, look, access"

    static func settings(openAlerts: Int) -> String {
        guard openAlerts > 0 else { return settingsLine }
        return openAlerts == 1 ? "1 alert to look at" : "\(openAlerts) alerts to look at"
    }

    /// Whether the word still opens a page of the Menu. A row that only takes
    /// people to a tab is gone without an edit here.
    static func stillAPage(_ word: String, sections: Set<String>) -> Bool {
        guard let spot = PhoneLanding.link(word, sections: sections) else { return false }
        return spot.menu && spot.section == word
    }

    /// The groups that have at least one row.
    static func groups(_ f: Facts, sections: Set<String>, now: Double,
                       timeZone: TimeZone = .current) -> [[Item]] {
        var work: [Item] = []
        if f.library {
            work.append(Item(id: "plans", title: "Library", line: plans(f.waitingPlans)))
        }
        if f.goals {
            work.append(Item(id: "autopilot", title: "Goals",
                             line: f.runningGoals > 0 ? "\(f.runningGoals) running"
                                                      : "Long work, step by step"))
        }
        if f.checks {
            work.append(Item(id: "checks", title: "Checks for you",
                             line: f.openChecks > 0 ? "\(f.openChecks) open"
                                                    : "Things only you can check"))
        }
        if f.magpie {
            work.append(Item(id: "magpie", title: "Magpie",
                             line: magpie(f.lastLinkAt, now: now, timeZone: timeZone)))
        }
        var back: [Item] = []
        if f.history {
            back.append(Item(id: "history", title: "History", line: week(f.weekCards)))
        }
        if f.ideas {
            back.append(Item(id: "scouting", title: "Ideas to borrow", line: f.ideasLine))
        }
        let pages = [("terminals", "Terminals", f.terminals, f.terminalsLine),
                     ("map", "Map", f.map, f.mapLine),
                     ("comm", "Comm", f.comm, f.commLine)]
        for (id, title, lit, line) in pages where lit && stillAPage(id, sections: sections) {
            back.append(Item(id: id, title: title, line: line))
        }
        let mac = [Item(id: "yourMac", title: "Your Mac", line: f.macLine),
                   Item(id: "settings", title: "Settings",
                        line: settings(openAlerts: f.openAlerts))]
        return [work, back, mac].filter { !$0.isEmpty }
    }

    private static func plans(_ waiting: Int) -> String {
        if waiting <= 0 { return "Plans, reports and notes" }
        return waiting == 1 ? "1 plan waits for approval"
                            : "\(waiting) plans wait for approval"
    }

    private static func week(_ cards: Int?) -> String {
        guard let cards, cards > 0 else { return "What the work took" }
        return cards == 1 ? "1 card this week" : "\(cards) cards this week"
    }

    /// The time for a link sent today, the day for an older one.
    private static func magpie(_ at: Double?, now: Double, timeZone: TimeZone) -> String {
        guard let at, at > 0 else { return "Send a link or ask" }
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_US_POSIX")
        format.timeZone = timeZone
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = timeZone
        let sent = Date(timeIntervalSince1970: at)
        let today = calendar.isDate(sent, inSameDayAs: Date(timeIntervalSince1970: now))
        format.dateFormat = today ? "HH:mm" : "d MMM"
        return "Last link sent \(format.string(from: sent))"
    }
}
