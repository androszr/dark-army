import Foundation

// The board's Deploy group (docs/deploy.md): per project, what is merged to
// the main line but not yet on the remote, and the one press that reviews,
// fixes, checks for secrets, commits and pushes it. The daemon decides every
// fact (`board.deploy`, `deploys.py`); this file only decodes and words it.
// Foundation-only and byte-equal between `panel/Sources/BobPanel/` and
// `ios/BobPhone/` from the top of the file down (`test_deploy_rules.py`).

/// `board.deploy`. Absent from an older Mac: `available` false, no group.
struct DeployGroup: Decodable, Equatable {
    var available = false
    var projects: [DeployProject] = []

    enum CodingKeys: String, CodingKey { case available, projects }

    init(available: Bool = false, projects: [DeployProject] = []) {
        self.available = available
        self.projects = projects
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        projects = c.value(.projects, [])
    }
}

/// One project's row: its unpushed cards, the other commits, the
/// uncommitted files and its newest deploy run.
struct DeployProject: Decodable, Equatable, Identifiable {
    var root = ""
    var project = ""
    var branch = ""
    var remote = ""
    var remoteUrl = ""
    /// `public`, `private` or `unset`.
    var visibility = "unset"
    var ahead = 0
    var cards: [DeployCard] = []
    var other: [DeployCommit] = []
    var more = 0
    var changed = 0
    var offered = false
    var reason = ""
    var run = DeployRun()

    var id: String { root }

    enum CodingKeys: String, CodingKey {
        case root, project, branch, remote, visibility, ahead, cards, other
        case more, changed, offered, reason, run
        case remoteUrl = "remote_url"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        root = c.value(.root, "")
        project = c.value(.project, "")
        branch = c.value(.branch, "")
        remote = c.value(.remote, "")
        remoteUrl = c.value(.remoteUrl, "")
        visibility = c.value(.visibility, "unset")
        ahead = c.value(.ahead, 0)
        cards = c.value(.cards, [])
        other = c.value(.other, [])
        more = c.value(.more, 0)
        changed = c.value(.changed, 0)
        offered = c.value(.offered, false)
        reason = c.value(.reason, "")
        run = c.value(.run, DeployRun())
    }
}

struct DeployCard: Decodable, Equatable, Identifiable {
    var id = ""
    var title = ""
    var sha = ""

    enum CodingKeys: String, CodingKey { case id, title, sha }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        title = c.value(.title, "")
        sha = c.value(.sha, "")
    }
}

struct DeployCommit: Decodable, Equatable, Identifiable {
    var sha = ""
    var subject = ""

    var id: String { sha }

    enum CodingKeys: String, CodingKey { case sha, subject }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sha = c.value(.sha, "")
        subject = c.value(.subject, "")
    }
}

/// The project's newest deploy run; `id` empty when there is none to show.
struct DeployRun: Decodable, Equatable {
    var id = ""
    var state = ""
    var verdict = ""
    var error = ""
    var findings = 0
    var steps: [DeployStep] = []

    enum CodingKeys: String, CodingKey {
        case id, state, verdict, error, findings, steps
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        state = c.value(.state, "")
        verdict = c.value(.verdict, "")
        error = c.value(.error, "")
        findings = c.value(.findings, 0)
        steps = c.value(.steps, [])
    }
}

struct DeployStep: Decodable, Equatable, Identifiable {
    var id = ""
    var label = ""
    var status = ""
    var words = ""

    enum CodingKeys: String, CodingKey { case id, label, status, words }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        label = c.value(.label, "")
        status = c.value(.status, "")
        words = c.value(.words, "")
    }
}

enum DeployRules {
    /// How a run's line is coloured.
    enum Tone: Equatable { case working, good, bad, quiet }

    static let title = "Deploy"
    static let caption = "merged to main, not yet on the remote — Deploy "
        + "reviews it, fixes what the review finds, checks for secrets, "
        + "commits and pushes"

    /// The projects one Deploy all press reaches, in the order drawn.
    static func offeredRoots(_ group: DeployGroup) -> [String] {
        group.projects.filter(\.offered).map(\.root)
    }

    /// What the heading counts: every card and every other change listed.
    static func count(_ group: DeployGroup) -> Int {
        group.projects.reduce(0) { $0 + rowCount($1) }
    }

    /// One project's listed items: its cards, then one "other changes"
    /// line when there are other commits or uncommitted files.
    static func rowCount(_ project: DeployProject) -> Int {
        project.cards.count + (otherLine(project) == nil ? 0 : 1)
    }

    /// What an armed press was armed against: a project's offer, what it
    /// would push and its newest run. When this changes, the press disarms
    /// and old refusals are cleared — a press armed an hour ago against
    /// other commits is not one tap from a push.
    static func signature(_ group: DeployGroup) -> [String] {
        group.projects.map {
            "\($0.root)|\($0.offered)|\($0.ahead)|\($0.changed)|\($0.run.id)|\($0.run.state)"
        }
    }

    static func allLabel(count: Int, armed: Bool) -> String {
        armed ? "Deploy all \(count) \(count == 1 ? "project" : "projects") to their remotes?"
              : "Deploy all (\(count))"
    }

    static func label(armed: Bool) -> String {
        armed ? "Review, commit and push?" : "Deploy"
    }

    /// `→ origin · main · private`, with the visibility in words.
    static func remoteLine(_ project: DeployProject) -> String {
        var parts: [String] = []
        if !project.remote.isEmpty { parts.append("→ \(project.remote)") }
        if !project.branch.isEmpty { parts.append(project.branch) }
        parts.append(visibilityWords(project.visibility))
        return parts.joined(separator: " · ")
    }

    static func visibilityWords(_ visibility: String) -> String {
        switch visibility {
        case "public": return "public — stricter checks"
        case "private": return "private"
        default: return "not marked — checked as public"
        }
    }

    /// The "other changes" line: commits that are not a card, and files
    /// nobody has committed. Nil when there are neither.
    static func otherLine(_ project: DeployProject) -> String? {
        var parts: [String] = []
        let commits = project.other.count
        if commits > 0 {
            parts.append("\(commits) other \(commits == 1 ? "commit" : "commits")")
        }
        // Past the page, cards and other commits alike: just "more".
        if project.more > 0 {
            parts.append("\(project.more) more \(project.more == 1 ? "commit" : "commits")")
        }
        if project.changed > 0 {
            parts.append("\(project.changed) \(project.changed == 1 ? "file" : "files") not committed")
        }
        return parts.isEmpty ? nil : "Other changes: " + parts.joined(separator: ", ")
    }

    /// The subjects under the other-changes line, newest first, then how
    /// many more there are.
    static func otherDetail(_ project: DeployProject) -> [String] {
        var out = project.other.map { "\(String($0.sha.prefix(7)))  \($0.subject)" }
        if project.more > 0 { out.append("and \(project.more) more") }
        return out
    }

    private static func step(_ run: DeployRun, _ id: String) -> DeployStep? {
        run.steps.first { $0.id == id }
    }

    /// What the newest deploy run says, in one line; nil with no run.
    static func runLine(_ run: DeployRun) -> String? {
        guard !run.id.isEmpty else { return nil }
        let security = step(run, "security")
        let commit = step(run, "commit")
        let push = step(run, "push")
        if security?.status == "failed" {
            return "Stopped: the security check failed — "
                + (security?.words.isEmpty == false ? security!.words : "nothing was pushed")
        }
        if push?.status == "done" {
            return "Deployed" + (push?.words.isEmpty == false ? " — \(push!.words)" : "")
        }
        if push?.status == "failed" || push?.status == "skipped" {
            return "Not pushed — " + (push?.words.isEmpty == false ? push!.words : "see the review run")
        }
        switch run.state {
        case "reviewing":
            return "Reviewing what is not on the remote…"
        case "fixing":
            if commit?.status == "done" { return "Committed — pushing…" }
            if security?.status == "done" { return "Security check passed — committing…" }
            let fixes = run.findings
            return fixes > 0
                ? "Fixing what the review found (\(fixes) \(fixes == 1 ? "finding" : "findings")), then the security check…"
                : "Running the security check…"
        case "done":
            return "Finished without a push — open the review run to read why"
        case "exited":
            return "The deploy's terminal closed before it finished"
        case "ended":
            return "Ended"
        default:
            return nil
        }
    }

    static func runTone(_ run: DeployRun) -> Tone {
        guard !run.id.isEmpty else { return .quiet }
        if step(run, "security")?.status == "failed" { return .bad }
        if step(run, "push")?.status == "done" { return .good }
        switch run.state {
        case "reviewing", "fixing": return .working
        case "done", "exited": return .bad
        default: return .quiet
        }
    }

    /// Whether the newest run is still at work.
    static func running(_ run: DeployRun) -> Bool {
        run.state == "reviewing" || run.state == "fixing"
    }
}
