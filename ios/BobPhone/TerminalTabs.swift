import Foundation

/// The Terminals view's rules: every terminal Dark Army hosts, grouped first
/// by project and then one tab per session, each saying whether it waits on a
/// person, is working or is idle. Foundation only, and copied **byte-equal**
/// into `ios/BobPhone/TerminalTabs.swift` (`test_terminal_tabs.py`), so the
/// Mac and the phone pick the same project, the same tab and the same words.
enum TerminalTabs {
    /// What a tab says about its session — the fleet's own bucket, never a
    /// second reading of the session.
    enum State: String, Equatable {
        case waiting, working, idle

        /// The bucket name the snapshot files the row under.
        init(bucket: String) {
            switch bucket {
            case "waiting": self = .waiting
            case "running": self = .working
            default: self = .idle
            }
        }

        /// The shared mark for this state; `glyph` and `word` forward to it,
        /// so this file holds no glyph or word of its own.
        var mark: AgentStateMark {
            switch self {
            case .waiting: return .waiting
            case .working: return .working
            case .idle: return .idle
            }
        }

        var word: String { mark.word }

        /// The mark a tab draws for its state, so a waiting tab stands out by
        /// shape as well as colour. Drawn beside the word, never instead of
        /// it, and not a second reading of the session: it follows `self`,
        /// which is the fleet's own bucket. `!` is the project tab's
        /// needs-you mark too, so the two read the same.
        var glyph: String { mark.glyph }

        /// The order a project's tabs are counted in: who needs a person first.
        var rank: Int {
            switch self {
            case .waiting: return 0
            case .working: return 1
            case .idle: return 2
            }
        }
    }

    /// The mark a tab draws: the bucket's, or the one the daemon's waiting
    /// reason asks for. `State` stays three cases; the phone switches on it.
    static func mark(bucket: String, waitingReason: String) -> AgentStateMark {
        AgentStateMark(bucket: bucket, waitingReason: waitingReason) ?? State(bucket: bucket).mark
    }

    /// One hosted terminal.
    struct Entry: Equatable, Identifiable {
        var id: String { sessionId }
        let sessionId: String
        let project: String
        /// The card's title where the session works a card, else the
        /// agent's name.
        let title: String
        let nickname: String
        let state: State
        /// What the tab draws and says; `state` still sorts and colours it.
        let mark: AgentStateMark
        let startedAt: Double
        /// The row's origin stamp (`mission` on a Lead Agents tab), so
        /// `entries` can tell a Lead tab from project work.
        let originBy: String

        init(sessionId: String, project: String, cardTitle: String,
             nickname: String, bucket: String, startedAt: Double?,
             originBy: String = "", waitingReason: String = "") {
            self.originBy = originBy
            self.sessionId = sessionId
            self.project = project
            let card = cardTitle.trimmingCharacters(in: .whitespacesAndNewlines)
            self.title = card.isEmpty ? (nickname.isEmpty ? "session" : nickname) : card
            self.nickname = nickname
            self.state = State(bucket: bucket)
            self.mark = TerminalTabs.mark(bucket: bucket, waitingReason: waitingReason)
            self.startedAt = startedAt ?? 0
        }
    }

    /// One project tab.
    struct Project: Equatable, Identifiable {
        var id: String { name }
        let name: String
        let count: Int
        let waiting: Int
    }

    /// The label of a session with no project.
    static let otherProject = "Other"

    /// Hosted, live sessions only, every Lead Agents tab left out — the
    /// first, the extra ones and the Chief Agent's, helpers or not
    /// (the Lead-row rule in `CommRules`; they live under Lead Agents and the
    /// Chief's team, and one session may have one screen at a time).
    /// Stable order — project, then oldest first — so a tab never jumps
    /// when a session's state changes; the state is drawn on the tab.
    static func entries(_ rows: [Entry], mission: String,
                        tabs: [String] = []) -> [Entry] {
        var seen = Set<String>()
        let kept = rows.filter { row in
            guard !row.sessionId.isEmpty,
                  !CommRules.isMissionRow(sessionId: row.sessionId,
                                          originBy: row.originBy,
                                          missionSessionId: mission,
                                          tabSessionIds: tabs),
                  !seen.contains(row.sessionId) else { return false }
            seen.insert(row.sessionId)
            return true
        }
        return kept.sorted { a, b in
            if a.project != b.project { return projectOrder(a.project, b.project) }
            if a.startedAt != b.startedAt { return a.startedAt < b.startedAt }
            return a.sessionId < b.sessionId
        }
    }

    /// Named projects alphabetically, the unnamed one last.
    static func projectOrder(_ a: String, _ b: String) -> Bool {
        if a.isEmpty != b.isEmpty { return !a.isEmpty }
        return a.localizedCaseInsensitiveCompare(b) == .orderedAscending
    }

    /// The project tabs, in `entries` order, with their counts.
    static func projects(_ entries: [Entry]) -> [Project] {
        var order: [String] = []
        var count: [String: Int] = [:]
        var waiting: [String: Int] = [:]
        for row in entries {
            if count[row.project] == nil { order.append(row.project) }
            count[row.project, default: 0] += 1
            if row.state == .waiting { waiting[row.project, default: 0] += 1 }
        }
        return order.map { Project(name: $0, count: count[$0] ?? 0,
                                   waiting: waiting[$0] ?? 0) }
    }

    static func label(_ project: String) -> String {
        project.isEmpty ? otherProject : project
    }

    /// The project to show: the chosen one while it still has a terminal,
    /// else the first with somebody waiting, else the first. `nil` when
    /// nothing is hosted.
    static func project(selected: String?, in entries: [Entry]) -> String? {
        let names = projects(entries)
        if let selected, names.contains(where: { $0.name == selected }) {
            return selected
        }
        return (names.first { $0.waiting > 0 } ?? names.first)?.name
    }

    /// The session to show inside `project`: the chosen one while it is
    /// still there, else the first waiting on a person, else the first.
    static func session(selected: String?, project: String?,
                        in entries: [Entry]) -> String? {
        guard let project else { return nil }
        let mine = entries.filter { $0.project == project }
        if let selected, mine.contains(where: { $0.sessionId == selected }) {
            return selected
        }
        return (mine.first { $0.state == .waiting } ?? mine.first)?.sessionId
    }

    /// What VoiceOver says for a tab.
    static func spoken(_ entry: Entry, selected: Bool) -> String {
        var words = entry.title
        if !entry.nickname.isEmpty, entry.nickname != entry.title {
            words += ", \(entry.nickname)"
        }
        words += ", \(entry.mark.word)"
        if selected { words += ", showing" }
        return words
    }
}
