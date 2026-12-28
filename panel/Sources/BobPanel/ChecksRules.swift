import Foundation

// The Checks window's filters, groups and words. The rules both clients share
// are `ManualCheckRules`; what is here is the Mac's own. Foundation only.

enum ChecksRules {
    enum Filter: String, CaseIterable {
        case open, passed, failed, all

        var word: String {
            switch self {
            case .open: return "Open"
            case .passed: return "Passed"
            case .failed: return "Failed"
            case .all: return "All"
            }
        }
    }

    struct Group: Equatable, Identifiable {
        let id: String
        let title: String
        let entries: [ManualCheckEntry]
        var head: String { "\(title) · \(entries.count)" }
    }

    /// Nothing to list, and which of the pages says so.
    enum Empty: Equatable {
        case nothing(earlier: Int), noneOf(Filter), noMatch(String)
    }

    static let gone = "This check is not there any more."
    static let nothingOpen = "Nothing to check by hand."

    /// A file out of shape waits for the person whatever its status line says.
    static func waits(_ entry: ManualCheckEntry) -> Bool {
        !entry.malformed && ManualCheckRules.isOpen(entry)
    }

    static func openCount(_ entries: [ManualCheckEntry]) -> Int {
        entries.filter(waits).count
    }

    static func groups(_ entries: [ManualCheckEntry], filter: Filter) -> [Group] {
        let sorted = ManualCheckRules.openFirst(entries)
        let sound = sorted.filter { !$0.malformed }
        let open = Group(id: "open", title: "Open", entries: sorted.filter(waits))
        let broken = Group(id: "broken", title: "Cannot be used",
                           entries: sorted.filter(\.malformed))
        func done(_ status: String...) -> Group {
            Group(id: "done", title: "Done", entries: sound.filter {
                status.contains($0.status)
            })
        }
        // A status this build does not know is listed, never dropped.
        let known = ["open", "passed", "failed", ""]
        let unchecked = Group(id: "unchecked", title: "Not checked", entries: sound.filter {
            !known.contains($0.status)
        })
        let all: [Group]
        switch filter {
        case .open: all = [open, broken]
        case .passed: all = [done("passed")]
        case .failed: all = [done("failed")]
        case .all: all = [open, broken, done("passed", "failed"), unchecked]
        }
        return all.filter { !$0.entries.isEmpty }
    }

    static func empty(_ entries: [ManualCheckEntry], filter: Filter,
                      query: String) -> Empty? {
        guard groups(entries, filter: filter).isEmpty else { return nil }
        let asked = query.trimmingCharacters(in: .whitespacesAndNewlines)
        if !asked.isEmpty { return .noMatch(asked) }
        if filter == .open || entries.isEmpty { return .nothing(earlier: entries.count) }
        return .noneOf(filter)
    }

    static func title(_ entry: ManualCheckEntry) -> String {
        if !entry.check.isEmpty { return entry.check }
        if !entry.title.isEmpty { return entry.title }
        return URL(fileURLWithPath: entry.path).deletingLastPathComponent().lastPathComponent
    }

    /// The row's second line: what is wrong with it, or its card, with the
    /// project while every project's are listed.
    static func under(_ entry: ManualCheckEntry, allProjects: Bool) -> String {
        if entry.malformed {
            return entry.problem.isEmpty ? "The file is out of shape." : entry.problem
        }
        let card = entry.card.isEmpty && !entry.check.isEmpty ? entry.title : entry.card
        return [allProjects ? entry.project : "", card].filter { !$0.isEmpty }
            .joined(separator: " · ")
    }

    /// "1 h", "yesterday", "passed Mon": the row's end.
    static func age(_ entry: ManualCheckEntry, now: Date, calendar: Calendar = .current) -> String {
        guard !waits(entry), !entry.malformed else {
            return ago(entry.created, now: now, calendar: calendar)
        }
        let word: String
        switch entry.status {
        case "passed", "failed": word = entry.status
        default: word = ""
        }
        let stamp = entry.checkedAt.isEmpty ? entry.created : entry.checkedAt
        return [word, ago(stamp, now: now, calendar: calendar)].filter { !$0.isEmpty }
            .joined(separator: " ")
    }

    static func ago(_ stamp: String, now: Date, calendar: Calendar = .current) -> String {
        let moment = ManualCheckRules.moment(stamp)
        guard moment > 0 else { return "" }
        let date = Date(timeIntervalSince1970: moment)
        let seconds = now.timeIntervalSince(date)
        if seconds < 60 { return "now" }
        if seconds < 3_600 { return "\(Int(seconds / 60)) min" }
        let days = calendar.dateComponents([.day], from: calendar.startOfDay(for: date),
                                           to: calendar.startOfDay(for: now)).day ?? 0
        if days == 0 { return "\(Int(seconds / 3_600)) h" }
        if days == 1 { return "yesterday" }
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_GB")
        format.timeZone = calendar.timeZone
        format.dateFormat = days < 7 ? "EEE" : "d MMM"
        return format.string(from: date)
    }

    /// The person's own words in the file, or "".
    static func outcome(_ entry: ManualCheckEntry) -> String {
        let note = entry.outcome.trimmingCharacters(in: .whitespacesAndNewlines)
        return note.lowercased() == "none" ? "" : note
    }

    static func statusWord(_ entry: ManualCheckEntry) -> String {
        if entry.malformed { return "Cannot be used" }
        let word = ManualCheckRules.statusWord(entry).lowercased()
        return word.prefix(1).uppercased() + word.dropFirst()
    }

    /// The window's second line.
    static func detail(project: String, open: Int) -> String {
        "\(project.isEmpty ? "All projects" : project) · \(open) open"
    }

    static func steps(_ count: Int) -> String {
        count == 1 ? "1 step" : "\(count) steps"
    }

    /// Answered on the phone or in the file while the press here waited.
    static func answeredElsewhere(_ entry: ManualCheckEntry) -> String {
        let note = outcome(entry)
        return "Already answered elsewhere: \(statusWord(entry))"
            + (note.isEmpty ? "." : " — \(note)") + " Nothing was sent."
    }

    /// What ⇧⌘K opens on: the one project chosen in the sidebar, else all.
    static func root(_ roots: [String], chosen: Set<String>) -> String {
        chosen.count == 1 && roots.count == 1 ? roots[0] : ""
    }

    // MARK: - The held answer

    static func pressId(_ path: String, _ status: String) -> String {
        "check:\(path):\(status)"
    }

    /// Whether a held press is an answer to this check.
    static func isAnswer(_ id: String?, to path: String) -> Bool {
        id == pressId(path, "passed") || id == pressId(path, "failed")
    }
}
