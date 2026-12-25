import Foundation

/// The one table from a word to a place: every link, widget, notification,
/// saved place and banked draft lands through here (`docs/phone-contract.md`,
/// *Where a word lands*). It only decides; `ContentView` applies, after the
/// face check. Foundation only, so the host suite runs it under `swiftc`;
/// tabs and Menu sections travel as their raw values, and the section words
/// are passed in.
enum PhoneLanding {
    struct Spot: Equatable {
        /// The tab to bring forward; `nil` keeps the one in front.
        var tab: String?
        /// Whether the Menu opens over that tab.
        var menu = false
        /// The Menu section to open, `""` for the Menu itself.
        var section = ""
        /// Settings, pushed from the Menu.
        var settings = false
        /// The usage sheet.
        var usage = false
        /// The new-card composer.
        var composer = false
        /// The top bar's connection panel.
        var connection = false
        /// The Library part a link named, `""` for its own.
        var part = ""
    }

    /// The tabs a composer or the Menu can stand on: the four with the
    /// shared top bar.
    static let hosts = ["dashboard", "chief", "board", "fleet"]
    static let launch = "dashboard"

    /// Where a link's word lands, `nil` for a word nobody knows.
    static func link(_ word: String, sections: Set<String>) -> Spot? {
        switch word {
        case "dashboard", "needs", "review": return Spot(tab: "dashboard")
        case "chief", "board", "search", "fleet": return Spot(tab: word)
        case "worktrees": return Spot(tab: "board")
        case "compose": return Spot(tab: "board", composer: true)
        case "usage": return Spot(tab: "dashboard", usage: true)
        case "connection": return Spot(tab: "dashboard", connection: true)
        case "menu": return Spot(tab: "dashboard", menu: true)
        case "comm": return Spot(tab: nil, menu: true, section: word)
        // The buzz "Scout report ready": the reports, in the Library.
        case "scouting":
            guard sections.contains("plans") else { return nil }
            return Spot(tab: nil, menu: true, section: "plans", part: "reports")
        default:
            return sections.contains(word) ? Spot(tab: nil, menu: true, section: word) : nil
        }
    }

    /// Where a saved place lands. `tab` is `menu` while the Menu was in
    /// front, and `menuHost` then names the tab it stood over.
    static func place(tab: String, section: String, push: String, menuHost: String,
                      sections: Set<String>) -> Spot {
        let host = hosts.contains(menuHost) ? menuHost : launch
        if push == "profile" {
            return Spot(tab: hosts.contains(tab) ? tab : host, menu: true, settings: true)
        }
        switch tab {
        case "dashboard", "chief", "board", "fleet", "search": return Spot(tab: tab)
        case "needs", "review": return Spot(tab: "dashboard")
        case "worktrees": return Spot(tab: "board")
        case "comm": return Spot(tab: host, menu: true, section: "comm")
        default:
            guard tab == "menu" || sections.contains(tab) else { return Spot(tab: launch) }
            // Agents left the Menu for a tab of its own.
            if section == "fleet" { return Spot(tab: "fleet") }
            // Usage is a sheet, never a page of the Menu.
            let open = sections.contains(section) && section != "usage" ? section : ""
            return Spot(tab: host, menu: true, section: open)
        }
    }

    /// The tab whose root reopens a draft stamped `word`. A draft stamped
    /// with a tab that has no root would never reopen.
    static func composerTab(_ word: String) -> String {
        hosts.contains(word) ? word : launch
    }
}
