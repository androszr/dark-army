import Foundation

/// The Agents list's rules: which group a row stands in, the order inside a
/// group, the words at its end and under its name, and what the filter says
/// (`docs/phone-contract.md`, *Agents*). The buckets are the Mac's, as they
/// arrive; nothing is sorted into a bucket a second time here. Foundation
/// only, so the host suite runs it under `swiftc`.
enum AgentsRules {
    enum Group: String, CaseIterable {
        case waiting, working, resting, leads

        var title: String {
            switch self {
            case .waiting: return "Waiting for you"
            case .working: return "Working"
            case .resting: return "Resting"
            case .leads: return "Leads"
            }
        }
    }

    /// `bucket` is the Mac's word, `asks` whether Needs you has an entry for
    /// the session. A lead is in *Waiting for you* only when it asks.
    static func group(bucket: String, asks: Bool, lead: Bool) -> Group {
        if lead { return asks ? .waiting : .leads }
        switch bucket {
        case "waiting": return .waiting
        case "running": return .working
        default: return .resting
        }
    }

    /// One row of the roster: an agent's session, or a lead's tab.
    struct Member: Equatable {
        /// What the row is known by: the session id, or `lead:<tab id>`, so a
        /// lead keeps its row across a `/clear`.
        var key: String
        var sessionId: String
        var group: Group = .resting
        var bucket = ""
        /// The lead's tab id (`""` is the main one), `nil` on an agent.
        var leadTab: String? = nil
        var project = ""
        /// When it started waiting; `0` where nothing dates it.
        var waitingSince: Double = 0
        var startedAt: Double? = nil
        /// When it came to rest; `0` where nothing dates it.
        var restedAt: Double = 0
    }

    /// The Mac's stamp, else the frame's clock less the idle figure, else `0`.
    static func since(quietSince: Double, generatedAt: Double, idleSeconds: Double) -> Double {
        if quietSince > 0 { return quietSince }
        return generatedAt > 0 && idleSeconds > 0 ? generatedAt - idleSeconds : 0
    }

    struct Lead: Equatable {
        var tab: String
        var sessionId: String
        /// The Chief Agent's tab: he has a tab of his own.
        var chief = false
    }

    /// The whole roster, grouped and ordered. `rows` are the agents as the
    /// buckets hold them (group unset), `leads` the tabs in the Mac's order.
    /// A session appears once, and the Chief Agent not at all.
    static func arrange(rows: [Member], leads: [Lead],
                        asking: Set<String>) -> [Group: [Member]] {
        var out: [Group: [Member]] = [:]
        var taken = Set(leads.map(\.sessionId).filter { !$0.isEmpty })
        for lead in leads where !lead.chief {
            var member = rows.first { !lead.sessionId.isEmpty && $0.sessionId == lead.sessionId }
                ?? Member(key: "", sessionId: lead.sessionId)
            member.key = "lead:" + lead.tab
            member.leadTab = lead.tab
            member.project = ""
            member.group = group(bucket: member.bucket,
                                 asks: asking.contains(lead.sessionId) && !lead.sessionId.isEmpty,
                                 lead: true)
            out[member.group, default: []].append(member)
        }
        for row in rows where !row.sessionId.isEmpty && taken.insert(row.sessionId).inserted {
            var member = row
            member.group = group(bucket: row.bucket, asks: asking.contains(row.sessionId),
                                 lead: false)
            out[member.group, default: []].append(member)
        }
        for key in [Group.waiting, .working, .resting] {
            out[key]?.sort { precedes($0, $1, in: key) }
        }
        return out
    }

    /// Waiting: the longest wait first, unknown last. Working: the newest
    /// start first. Resting: the newest finish first. Ties by session id.
    static func precedes(_ a: Member, _ b: Member, in group: Group) -> Bool {
        switch group {
        case .waiting:
            let l = a.waitingSince > 0 ? a.waitingSince : .greatestFiniteMagnitude
            let r = b.waitingSince > 0 ? b.waitingSince : .greatestFiniteMagnitude
            if l != r { return l < r }
        case .working:
            let l = a.startedAt ?? 0, r = b.startedAt ?? 0
            if l != r { return l > r }
        case .resting:
            if a.restedAt != b.restedAt { return a.restedAt > b.restedAt }
        case .leads:
            break
        }
        return a.sessionId < b.sessionId
    }

    // MARK: - nothing moves under an open menu, question or Undo

    /// How long a menu may hold its row. SwiftUI may never say the menu
    /// closed, and a waiting agent must not stay in its old group.
    static let menuHold: Double = 60

    static func pinHolds(reason: String, since: Double, now: Double) -> Bool {
        reason != "menu" || now - since < menuHold
    }

    /// The lead tab a pushed chat still has to open: once a push, so coming
    /// back from a tab switch, the camera or a picture moves nothing.
    static func leadToOpen(_ tab: String, taken: Bool, extra: [String]) -> String? {
        !taken && extra.contains(tab) ? tab : nil
    }

    /// Where a row stood when its menu, question or Undo opened.
    struct Anchor: Equatable {
        var group: Group
        var index: Int
    }

    static func anchor(of key: String, in groups: [Group: [Member]]) -> Anchor? {
        for (group, members) in groups {
            if let index = members.firstIndex(where: { $0.key == key }) {
                return Anchor(group: group, index: index)
            }
        }
        return nil
    }

    /// `groups` with every anchored row put back where it stood.
    static func steady(_ groups: [Group: [Member]],
                       anchors: [String: Anchor]) -> [Group: [Member]] {
        guard !anchors.isEmpty else { return groups }
        var out = groups
        var held: [(Member, Anchor)] = []
        for (group, members) in out {
            for member in members where anchors[member.key] != nil {
                var kept = member
                kept.group = anchors[member.key]!.group
                held.append((kept, anchors[member.key]!))
            }
            out[group] = members.filter { anchors[$0.key] == nil }
        }
        for (member, anchor) in held.sorted(by: { $0.1.index < $1.1.index }) {
            var members = out[anchor.group] ?? []
            members.insert(member, at: min(anchor.index, members.count))
            out[anchor.group] = members
        }
        return out
    }

    // MARK: - the words

    enum Tone: Equatable { case needsYou, plain, good, warning }

    struct EndWord: Equatable {
        var words: String
        var tone: Tone = .plain
    }

    /// "8 min", "2 h", "3 d"; `""` for nothing to say.
    static func span(_ seconds: Int) -> String {
        if seconds < 60 { return "" }
        if seconds < 3600 { return "\(seconds / 60) min" }
        if seconds < 86400 { return "\(seconds / 3600) h" }
        return "\(seconds / 86400) d"
    }

    /// The time the card's estimate still has, `""` where the Mac sent none,
    /// it is over, or under a minute is left. Never drawn as zero.
    static func timeLeft(remainingSeconds: Int?, over: Bool) -> String {
        guard let remainingSeconds, !over else { return "" }
        let words = span(remainingSeconds)
        return words.isEmpty ? "" : words + " left"
    }

    /// The finished list's word in plain English; the Mac's `done`, `cut`,
    /// `lost` and `end` are codes, and `cut` is not done.
    static func finished(_ word: String) -> EndWord {
        switch word {
        case "cut": return EndWord(words: "Cut off", tone: .warning)
        case "lost": return EndWord(words: "Lost", tone: .warning)
        case "end": return EndWord(words: "Ended")
        default: return EndWord(words: "Done", tone: .good)
        }
    }

    /// The words at a row's end. `waited` and `running` are already said
    /// (`AskRules.waited`), `left` is `timeLeft`'s.
    static func endWord(group: Group, bucket: String, finishWord: String,
                        waited: String, left: String, running: String,
                        yourTurn: Bool = false) -> EndWord {
        switch group {
        case .waiting: return EndWord(words: waited, tone: .needsYou)
        case .working: return EndWord(words: left.isEmpty ? running : left)
        case .resting:
            if bucket == "finished" { return finished(finishWord) }
            if bucket == "abandoned" {
                return EndWord(words: "Stopped unexpectedly", tone: .warning)
            }
            return EndWord(words: yourTurn && bucket == "sleeping" ? "Your turn" : "")
        case .leads: return EndWord(words: "")
        }
    }

    /// The longest a session's own name is drawn on a row.
    static let headlineLimit = 120

    /// A session not titled yet is named by its whole first prompt: the first
    /// line, then the first sentence, then at most `headlineLimit` characters
    /// ending on a whole word.
    static func headline(_ name: String) -> String {
        var text = name.trimmingCharacters(in: .whitespacesAndNewlines)
        if let newline = text.firstIndex(where: \.isNewline) {
            text = String(text[..<newline])
        }
        if let stop = text.range(of: ". ") {
            text = String(text[..<stop.lowerBound]) + "."
        }
        guard text.count > headlineLimit else { return text }
        let cut = text.prefix(headlineLimit)
        let word = cut.lastIndex(of: " ").map { cut[..<$0] } ?? cut
        return word.trimmingCharacters(in: .whitespaces.union(.punctuationCharacters)) + "…"
    }

    /// "with Bravo", or "" for a row whose question is nobody else's.
    static func withWords(_ withWho: String) -> String {
        withWho.isEmpty ? "" : "with \(withWho)"
    }

    static func helpersWords(_ count: Int) -> String {
        if count <= 0 { return "" }
        return count == 1 ? "1 helper" : "\(count) helpers"
    }

    /// Under the name: what it asks (`ask`, Needs you's words), else its last
    /// summary, else its card; who has its question; its helpers; the marks
    /// the row has always said (`tab gone`, LOCAL).
    static func detail(ask: String, summary: String, card: String, withWho: String,
                       helpers: Int, marks: [String]) -> String {
        let what = [ask, summary, card].lazy.map(headline).first { !$0.isEmpty } ?? ""
        var parts = [withWords(withWho), what, helpersWords(helpers)] + marks
        parts.removeAll { $0.isEmpty }
        return parts.isEmpty ? "Nothing to do" : parts.joined(separator: " · ")
    }

    /// A lead's line: what it asks, else what it is on, else its state.
    static func leadDetail(ask: String, topic: String, label: String, status: String,
                           helpers: Int) -> String {
        let state: String
        switch status {
        case "thinking": state = "Working"
        case "ready": state = "Ready"
        case "starting": state = "Starting"
        default: state = "Not running"
        }
        let what = !ask.isEmpty ? headline(ask)
            : (!topic.isEmpty && topic != label ? topic : state)
        let helping = helpersWords(helpers)
        return helping.isEmpty ? what : "\(what) · \(helping)"
    }

    // MARK: - the filter

    /// The members a filter leaves. A lead belongs to no project;
    /// `terminals` is nil unless *Only with a terminal* is on.
    static func filtered(_ groups: [Group: [Member]], project: String,
                         terminals: Set<String>?) -> [Group: [Member]] {
        groups.mapValues { members in
            members.filter { shows($0, project: project, terminals: terminals) }
        }
    }

    static func shows(_ member: Member, project: String, terminals: Set<String>?) -> Bool {
        if !project.isEmpty, member.project != project { return false }
        if let terminals, !terminals.contains(member.sessionId) { return false }
        return true
    }

    /// How many waiting rows the filter hides.
    static func waitingOutside(_ groups: [Group: [Member]], project: String,
                               terminals: Set<String>?) -> Int {
        (groups[.waiting] ?? []).filter {
            !shows($0, project: project, terminals: terminals)
        }.count
    }

    /// The line under the headline while a filter is on, without the project's
    /// name (a button beside it): `""` with no filter.
    static func filterLine(project: String, terminals: Bool) -> String {
        switch (project.isEmpty, terminals) {
        case (true, false): return ""
        case (true, true): return "Only with a terminal"
        case (false, false): return "Only"
        case (false, true): return "Only with a terminal, in"
        }
    }

    static func outsideLine(_ count: Int, project: String, terminals: Bool) -> String {
        guard count > 0, !project.isEmpty || terminals else { return "" }
        let who = count == 1 ? "1 more waits" : "\(count) more wait"
        if !project.isEmpty && terminals { return "\(who) outside this filter" }
        return project.isEmpty ? "\(who) without a terminal" : "\(who) in other projects"
    }
}
