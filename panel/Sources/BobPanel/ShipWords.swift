import Foundation

// The Ship page's own words, over `DeployRules` (byte-equal with the Mac, and
// unchanged). Foundation only.

enum ShipWords {
    static let title = "Ship"

    /// The line under Done's Ship row.
    /// Only merged cards are counted as merged; other commits and unsaved
    /// files are said as what they are. `live` is a card that went out in the
    /// last week; older releases alone are not.
    static func rowDetail(merged: Int, other: Bool, live: Bool) -> String {
        if merged > 0 { return "\(merged) merged, not yet out" }
        if other { return "Other changes, not yet out" }
        return live ? "Live this week" : "Nothing waiting to go out"
    }

    static func allReleases(_ count: Int) -> String { "Show all \(count) releases" }

    /// What one Ship would send: the cards, the other commits, the ones past
    /// the page, and the files nobody committed as one more.
    static func changeCount(_ project: DeployProject) -> Int {
        project.cards.count + project.other.count + project.more
            + (project.changed > 0 ? 1 : 0)
    }

    private static func counted(_ n: Int) -> String {
        n == 1 ? "1 change" : "\(n) changes"
    }

    /// "3 changes since version 1.4"; without a released version, "3 changes".
    static func changes(_ project: DeployProject, since version: String) -> String {
        let count = counted(changeCount(project))
        return version.isEmpty ? count : "\(count) since version \(version)"
    }

    static func button(_ project: DeployProject) -> String {
        project.nextVersion.isEmpty ? "Ship\u{2026}"
            : "Ship version \(project.nextVersion)\u{2026}"
    }

    /// Only the first project that can ship gets the filled button.
    static func filled(_ root: String, offered: [String]) -> Bool {
        offered.first == root
    }

    static func all(_ count: Int) -> String { "Ship all \(count)\u{2026}" }

    static func name(_ project: DeployProject) -> String {
        project.project.isEmpty ? project.root : project.project
    }

    /// The one question: where it goes, whether that place is public
    /// (`DeployRules.remoteLine`) and how many changes.
    static func question(_ project: DeployProject) -> (title: String, detail: String) {
        let version = project.nextVersion.isEmpty ? "" : " version \(project.nextVersion) of"
        let count = changeCount(project)
        return ("Ship\(version) \(name(project))?",
                DeployRules.remoteLine(project) + "\n" + counted(count)
                    + (count == 1 ? " goes out." : " go out."))
    }

    static func allQuestion(_ projects: [DeployProject]) -> (title: String, detail: String) {
        ("Ship all \(projects.count) projects?",
         projects.map { one in
             "\(name(one)): \(DeployRules.remoteLine(one)), \(counted(changeCount(one)))"
         }.joined(separator: "\n"))
    }

    /// A release's row: "pocket-weather 1.4".
    static func release(_ release: DeployRelease) -> String {
        [release.project, release.version].filter { !$0.isEmpty }.joined(separator: " ")
    }

    static func notes(_ count: Int) -> String {
        count == 1 ? "1 note" : "\(count) notes"
    }
}
