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
        /// What Agents opens with: `""`, `comm` (the leads' chat pushed),
        /// `terminals` (only the agents with a terminal) or `catchup` (the
        /// Catch up page pushed).
        var agents = ""
        /// The top bar's connection panel.
        var connection = false
        /// The page of a section a link named: the Library's part, or a page
        /// under Your Mac; `""` for the section's own.
        var part = ""
    }

    /// The Menu section that took over another's job, and its page, `nil` for
    /// a section that still has its own. Links and saved places both ask it.
    static func moved(_ section: String) -> (section: String, part: String)? {
        switch section {
        case "accounts", "rebuild": return ("yourMac", "")
        case "maintenance": return ("yourMac", "maintenance")
        case "flags": return ("yourMac", "advanced")
        default: return nil
        }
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
        // The leads are reached from Agents; `comm` still names them.
        case "comm": return Spot(tab: "fleet", agents: "comm")
        case "catchup": return Spot(tab: "fleet", agents: "catchup")
        // The Terminals page is a filter on Agents.
        case "terminals": return Spot(tab: "fleet", agents: "terminals")
        // The buzz "Scout report ready": the reports, in the Library.
        case "scouting":
            guard sections.contains("plans") else { return nil }
            return Spot(tab: nil, menu: true, section: "plans", part: "reports")
        default:
            if let home = moved(word) {
                return Spot(tab: nil, menu: true, section: home.section, part: home.part)
            }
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
        case "fleet":
            let page = section == "comm" || section == "catchup" ? section : ""
            return Spot(tab: tab, agents: page)
        case "dashboard", "chief", "board", "search": return Spot(tab: tab)
        case "needs", "review": return Spot(tab: "dashboard")
        case "worktrees": return Spot(tab: "board")
        case "comm": return Spot(tab: "fleet", agents: "comm")
        case "terminals": return Spot(tab: "fleet", agents: "terminals")
        default:
            guard tab == "menu" || sections.contains(tab) else { return Spot(tab: launch) }
            // The Menu's old Comm and Terminals pages are on Agents.
            if section == "comm" || section == "terminals" {
                return Spot(tab: "fleet", agents: section)
            }
            // Agents left the Menu for a tab of its own.
            if section == "fleet" { return Spot(tab: "fleet") }
            if let home = moved(section) {
                return Spot(tab: host, menu: true, section: home.section, part: home.part)
            }
            // Usage is a sheet, never a page of the Menu.
            let open = sections.contains(section) && section != "usage" ? section : ""
            return Spot(tab: host, menu: true, section: open)
        }
    }

    /// Catch up was a sheet; a place saved with it opens the page instead.
    static func isCatchUpSheet(kind: String, key: String) -> Bool {
        kind == "catchUp" && key == "all"
    }

    /// The tab whose root reopens a draft stamped `word`. A draft stamped
    /// with a tab that has no root would never reopen.
    static func composerTab(_ word: String) -> String {
        hosts.contains(word) ? word : launch
    }
}
