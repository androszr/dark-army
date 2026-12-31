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
    /// Every finished deploy's version and its notes, newest first
    /// (`releases.py`); empty from an older Mac.
    var releases: [DeployRelease] = []

    enum CodingKeys: String, CodingKey { case available, projects, releases }

    init(available: Bool = false, projects: [DeployProject] = []) {
        self.available = available
        self.projects = projects
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        projects = c.value(.projects, [])
        releases = c.value(.releases, [])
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
    /// Local branches not yet in the trunk that no card owns, newest first
    /// (`branch_merges.py`), and how many past the page.
    var branches: [DeployBranch] = []
    var branchesMore = 0
    var trunk = ""
    /// Whether REVIEW & MERGE may be pressed on a branch, and why not.
    var mergeOffered = false
    var mergeReason = ""
    /// The project's newest merge run; `id` empty when there is none.
    var mergeRun = DeployRun()
    /// Review & merge all's queue: the branches still to start, one after
    /// another as each run finishes, and why a chain stopped. Empty from an
    /// older Mac.
    var mergeQueue: [String] = []
    var mergeAllNote = ""
    /// The finished run whose terminal is still open and so holds DEPLOY
    /// and REVIEW & MERGE off; empty when none does. Ending it frees both.
    var heldRun = ""
    /// One plain line saying why `heldRun` is named and what ending it
    /// does; empty from an older Mac or when nothing is held.
    var heldNote = ""
    /// True when the held run's session is idle or gone: it holds nothing,
    /// and the next DEPLOY press closes it first.
    var heldStale = false
    /// The version the next Deploy of this project will carry
    /// (`releases.next_version`); empty from an older Mac.
    var nextVersion = ""

    var id: String { root }

    enum CodingKeys: String, CodingKey {
        case root, project, branch, remote, visibility, ahead, cards, other
        case more, changed, offered, reason, run, branches, trunk
        case remoteUrl = "remote_url"
        case branchesMore = "branches_more"
        case mergeOffered = "merge_offered"
        case mergeReason = "merge_reason"
        case mergeRun = "merge_run"
        case mergeQueue = "merge_queue"
        case mergeAllNote = "merge_all_note"
        case heldRun = "held_run"
        case heldNote = "held_note"
        case heldStale = "held_stale"
        case nextVersion = "next_version"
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
        branches = c.value(.branches, [])
        branchesMore = c.value(.branchesMore, 0)
        trunk = c.value(.trunk, "")
        mergeOffered = c.value(.mergeOffered, false)
        mergeReason = c.value(.mergeReason, "")
        mergeRun = c.value(.mergeRun, DeployRun())
        mergeQueue = c.value(.mergeQueue, [])
        mergeAllNote = c.value(.mergeAllNote, "")
        heldRun = c.value(.heldRun, "")
        heldNote = c.value(.heldNote, "")
        heldStale = c.value(.heldStale, false)
        nextVersion = c.value(.nextVersion, "")
    }
}

/// One branch waiting to be reviewed and merged.
struct DeployBranch: Decodable, Equatable, Identifiable {
    var name = ""
    var sha = ""
    var subject = ""
    var ahead = 0
    /// The folder that has it checked out; empty when none does.
    var worktree = ""

    var id: String { name }

    enum CodingKeys: String, CodingKey { case name, sha, subject, ahead, worktree }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = c.value(.name, "")
        sha = c.value(.sha, "")
        subject = c.value(.subject, "")
        ahead = c.value(.ahead, 0)
        worktree = c.value(.worktree, "")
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
    /// A merge run's branch; empty on a deploy run.
    var branch = ""
    /// The version a deploy run releases; empty on a merge run or an
    /// older Mac.
    var version = ""

    enum CodingKeys: String, CodingKey {
        case id, state, verdict, error, findings, steps, branch, version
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
        branch = c.value(.branch, "")
        version = c.value(.version, "")
    }
}

/// One released version: the project, the version, when its push landed
/// and the notes the deploy run wrote (`releases.py`).
struct DeployRelease: Decodable, Equatable, Identifiable {
    var project = ""
    var root = ""
    var version = ""
    var at = 0.0
    var notes: [String] = []

    var id: String { root + "@" + version }

    enum CodingKeys: String, CodingKey { case project, root, version, at, notes }

    init(project: String = "", root: String = "", version: String = "",
         at: Double = 0, notes: [String] = []) {
        self.project = project
        self.root = root
        self.version = version
        self.at = at
        self.notes = notes
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        project = c.value(.project, "")
        root = c.value(.root, "")
        version = c.value(.version, "")
        at = c.value(.at, 0.0)
        notes = c.value(.notes, [])
    }
}

struct DeployStep: Decodable, Equatable, Identifiable {
    var id = ""
    var label = ""
    var status = ""
    var words = ""
    /// The GitHub run this step's words linked to; empty from an older Mac
    /// or an older record.
    var url = ""

    enum CodingKeys: String, CodingKey { case id, label, status, words, url }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        label = c.value(.label, "")
        status = c.value(.status, "")
        words = c.value(.words, "")
        url = c.value(.url, "")
    }
}

enum DeployRules {
    /// The releases section's heading.
    static let releasesTitle = "Releases"

    /// A version as drawn: `v0.4.0`; empty in, empty out.
    static func versionTag(_ version: String) -> String {
        version.isEmpty ? "" : "v" + version
    }

    /// The project row's version words: `next v0.4.0`, the running
    /// deploy's own `releasing v0.4.0`, or `released v0.4.0` once it pushed;
    /// empty with no version known. A failed check holds its run on the row
    /// for days, so what is new since is named beside it.
    static func versionLine(_ project: DeployProject) -> String {
        let run = project.run
        let next = project.nextVersion.isEmpty ? "" : "next " + versionTag(project.nextVersion)
        guard !run.version.isEmpty, !run.id.isEmpty else { return next }
        let pushed = step(run, "push")?.status == "done"
        if pushed {
            var line = "released " + versionTag(run.version)
            let ci = step(run, "ci")?.status ?? ""
            if !running(run), ci == "failed" || ci == "waiting",
               project.ahead > 0 || project.changed > 0,
               !next.isEmpty, project.nextVersion != run.version {
                line += " · " + next
            }
            return line
        }
        return running(run) ? "releasing " + versionTag(run.version) : next
    }

    /// One release's heading: `v0.4.0 · dark-army · 2h ago`.
    static func releaseLine(_ r: DeployRelease, now: Double) -> String {
        var parts = [versionTag(r.version)]
        if !r.project.isEmpty { parts.append(r.project) }
        if r.at > 0 { parts.append(ago(seconds: now - r.at)) }
        return parts.joined(separator: " · ")
    }

    /// The newest releases shown before "show all".
    static let releasesShown = 5

    static func ago(seconds: Double) -> String {
        let s = Int(max(0, seconds))
        if s < 60 { return "just now" }
        if s < 3600 { return "\(s / 60)m ago" }
        if s < 86400 { return "\(s / 3600)h ago" }
        return "\(s / 86400)d ago"
    }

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
            + project.branches.count
    }

    /// What an armed press was armed against: a project's offer, what it
    /// would push and its newest run. When this changes, the press disarms
    /// and old refusals are cleared — a press armed an hour ago against
    /// other commits is not one tap from a push.
    static func signature(_ group: DeployGroup) -> [String] {
        group.projects.map {
            "\($0.root)|\($0.offered)|\($0.ahead)|\($0.changed)|\($0.run.id)|\($0.run.state)"
                + "|\($0.mergeOffered)|\($0.mergeRun.id)|\($0.mergeRun.state)|\($0.heldRun)|\($0.mergeQueue.count)|"
                + $0.branches.map { "\($0.name)@\($0.sha)" }.joined(separator: ",")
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

    /// A red GitHub check whose run waits for an answer.
    private static func asking(_ run: DeployRun) -> Bool {
        step(run, "ci")?.words.hasPrefix("waiting for an answer") == true
    }

    /// A Lead stopped the run (the daemon's `error`).
    private static func stopped(_ run: DeployRun) -> Bool {
        run.error.hasPrefix("stopped by")
    }

    /// Pushed, and the terminal ended with the checks not settled.
    private static func unwatched(_ run: DeployRun) -> Bool {
        let ci = step(run, "ci")?.status ?? ""
        return run.state == "exited" && (ci.isEmpty || ci == "started")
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
            let ci = step(run, "ci")
            if ci?.status == "failed" {
                return "Pushed, but the GitHub check failed"
                    + (ci?.words.isEmpty == false ? " — \(ci!.words)" : "")
            }
            if ci?.status == "waiting" {
                return "Pushed — waiting for a GitHub machine when last checked; "
                    + "it is tried again by itself for up to a day"
            }
            if ci?.status == "started" && running(run) {
                if asking(run) {
                    return "Pushed — a GitHub test failed; " + (ci?.words ?? "")
                }
                return "Pushed — following the GitHub checks…"
            }
            if unwatched(run) {
                return "Pushed, then "
                    + (stopped(run) ? run.error : "its terminal closed")
                    + " before the GitHub checks ended"
            }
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
            if !stopped(run) {
                return "The deploy's terminal closed before it finished"
            }
            // A push under way, or a commit settled with no push line yet,
            // may have reached GitHub.
            let pushing = push?.status ?? ""
            let committed = commit?.status ?? ""
            if pushing == "started" || (pushing.isEmpty
                    && (committed == "done" || committed == "skipped")) {
                return "S" + run.error.dropFirst() + " during the push; "
                    + "whether it reached GitHub is not known"
            }
            return "Not pushed — " + run.error
        case "ended":
            return "Ended"
        default:
            return nil
        }
    }

    static func runTone(_ run: DeployRun) -> Tone {
        guard !run.id.isEmpty else { return .quiet }
        if step(run, "security")?.status == "failed" { return .bad }
        if step(run, "push")?.status == "done" {
            let ci = step(run, "ci")?.status
            if ci == "failed" { return .bad }
            if ci == "waiting" { return .quiet }
            if ci == "started" && running(run) {
                return asking(run) ? .bad : .working
            }
            return unwatched(run) ? .bad : .good
        }
        switch run.state {
        case "reviewing", "fixing": return .working
        case "done", "exited": return .bad
        default: return .quiet
        }
    }

    /// The words on that link: a waiting run has not failed.
    static func checkLinkLabel(_ run: DeployRun) -> String {
        step(run, "ci")?.status == "waiting"
            ? "Open the GitHub run" : "Open the failed check"
    }

    /// The link to a failed or waiting check: an `https` page on `github.com`
    /// and nothing else, since the words it came from were written by an agent.
    static func checkURL(_ run: DeployRun) -> URL? {
        guard let ci = step(run, "ci"),
              ci.status == "failed" || ci.status == "waiting",
              let url = URL(string: ci.url), url.scheme == "https",
              url.host == "github.com", url.user == nil, url.password == nil
        else { return nil }
        return url
    }

    /// Whether Deploy is drawn beside "End that run", not in the heading:
    /// an idle terminal is held and the press closes it first.
    static func deployBesideEnd(_ project: DeployProject) -> Bool {
        project.heldStale && project.offered && !project.heldRun.isEmpty
    }

    /// Whether the newest run is still at work.
    static func running(_ run: DeployRun) -> Bool {
        run.state == "reviewing" || run.state == "fixing"
    }
    // --- branches no card owns (branch_merges.py) ---

    /// The heading over a project's unmerged branches.
    static func branchesHeading(_ project: DeployProject) -> String {
        let n = project.branches.count + project.branchesMore
        let trunk = project.trunk.isEmpty ? "main" : project.trunk
        return "Not merged into \(trunk) — \(n) \(n == 1 ? "branch" : "branches") with no card"
    }

    /// The press beside "still has its terminal open": ends the run that
    /// holds it, so the project's own press can start it again.
    static func endHeldLabel(armed: Bool) -> String {
        armed ? "Close its terminal?" : "End that run"
    }

    static func mergeLabel(armed: Bool) -> String {
        armed ? "Review, fix and merge?" : "Review & merge"
    }

    /// Review & merge all is offered beside the heading when a merge may be
    /// pressed, there are two branches or more and no chain is queued.
    static func mergeAllOffered(_ project: DeployProject) -> Bool {
        project.mergeOffered && project.mergeQueue.isEmpty
            && project.branches.count + project.branchesMore >= 2
    }

    static func mergeAllLabel(_ project: DeployProject, armed: Bool) -> String {
        let n = project.branches.count + project.branchesMore
        return armed ? "Review, fix and merge all \(n), one by one?" : "Review & merge all"
    }

    /// The line under the heading while Merge all has branches left to
    /// start; nil when nothing is queued.
    static func mergeQueueLine(_ project: DeployProject) -> String? {
        let n = project.mergeQueue.count
        guard n > 0 else { return nil }
        return "Merge all: \(n) more \(n == 1 ? "branch" : "branches") queued, "
            + "each starting when the one before finishes — next \(project.mergeQueue[0])"
    }

    /// What leads a branch's line: its last commit's words, which say what
    /// the work is, else its name.
    static func branchTitle(_ branch: DeployBranch) -> String {
        branch.subject.isEmpty ? branch.name : branch.subject
    }

    /// `idea/one · 3 commits`, quiet after the title.
    static func branchQuiet(_ branch: DeployBranch) -> String {
        let commits = "\(branch.ahead) \(branch.ahead == 1 ? "commit" : "commits")"
        return branch.subject.isEmpty ? commits : branch.name + " · " + commits
    }

    /// The whole of it, for the hover text and VoiceOver: what the line may
    /// cut, then the hash and the folder that has the branch checked out.
    static func branchWhole(_ branch: DeployBranch) -> String {
        var parts = [branchTitle(branch), branchQuiet(branch), String(branch.sha.prefix(7))]
        if !branch.worktree.isEmpty {
            parts.append("in " + (branch.worktree as NSString).lastPathComponent)
        }
        return parts.filter { !$0.isEmpty }.joined(separator: "\n")
    }

    /// What the project's newest merge run says, on its branch's row; nil
    /// with no run or on another branch's row.
    static func mergeRunLine(_ run: DeployRun, branch: String) -> String? {
        guard !run.id.isEmpty, run.branch == branch else { return nil }
        let merge = step(run, "merge")
        if merge?.status == "done" {
            return "Merged" + (merge?.words.isEmpty == false ? " — \(merge!.words)" : "")
        }
        if merge?.status == "failed" || merge?.status == "skipped" {
            return "Not merged — " + (merge?.words.isEmpty == false ? merge!.words : "see the review run")
        }
        switch run.state {
        case "reviewing": return "Reviewing the branch…"
        case "fixing":
            let fixes = run.findings
            return fixes > 0
                ? "Fixing what the review found (\(fixes) \(fixes == 1 ? "finding" : "findings")), then merging…"
                : "Merging…"
        case "done": return "Finished without a merge — open the review run to read why"
        case "exited": return "The merge's terminal closed before it finished"
        case "ended": return "Ended"
        default: return nil
        }
    }

    static func mergeRunTone(_ run: DeployRun) -> Tone {
        guard !run.id.isEmpty else { return .quiet }
        let merge = step(run, "merge")?.status
        if merge == "done" { return .good }
        if merge == "failed" || merge == "skipped" { return .bad }
        switch run.state {
        case "reviewing", "fixing": return .working
        case "done", "exited": return .bad
        default: return .quiet
        }
    }
}

// The board's **Live** group (`board.live`, docs/deploy.md *Live*): the last
// stage of a card's road, kept in this shared file so both clients decode it
// and word it the same way.
struct LiveGroup: Decodable, Equatable {
    var available = false
    var days = 7
    var cards: [LiveCard] = []
    /// This snapshot's cards the daemon has recorded as deployed (shown or
    /// retired): Done's rows leave them out, so the road ends here.
    var offDone: [String] = []
    /// How many cards in the whole Done column are recorded here: the Done
    /// heading and the dashboard take them off Done's count.
    var doneRecorded = 0
    /// Per enrolled project, the cards Live draws; empty from an older Mac.
    var scopes: [LiveScope] = []

    enum CodingKeys: String, CodingKey {
        case available, days, cards, scopes
        case offDone = "off_done"
        case doneRecorded = "done_recorded"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        days = max(1, c.value(.days, 7))
        cards = c.value(.cards, [])
        offDone = c.value(.offDone, [])
        doneRecorded = max(0, c.value(.doneRecorded, 0))
        let boxes: [LiveScope.Box] = c.value(.scopes, [])
        scopes = boxes.compactMap { $0.scope }
    }
}

/// One project's rows in Live: what a per-project clear would hide.
struct LiveScope: Decodable, Equatable, Identifiable {
    var root = ""
    var project = ""
    var count = 0
    var id: String { root }

    enum CodingKeys: String, CodingKey { case root, project, count }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        root = c.value(.root, "")
        project = c.value(.project, "")
        count = max(0, c.value(.count, 0))
    }

    /// One bad entry never blanks the board.
    struct Box: Decodable {
        var scope: LiveScope?
        init(from decoder: Decoder) throws {
            scope = try? LiveScope(from: decoder)
            if scope?.root.isEmpty == true { scope = nil }
        }
    }
}

struct LiveCard: Decodable, Equatable, Identifiable {
    var id = ""
    var title = ""
    var project = ""
    var deployedAt: Double = 0

    enum CodingKeys: String, CodingKey {
        case id, title, project
        case deployedAt = "deployed_at"
    }

    init(id: String = "", title: String = "", project: String = "",
         deployedAt: Double = 0) {
        self.id = id
        self.title = title
        self.project = project
        self.deployedAt = deployedAt
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        title = c.value(.title, "")
        project = c.value(.project, "")
        deployedAt = c.value(.deployedAt, 0)
    }
}

enum LiveRules {
    static let title = "Live"
    static func caption(days: Int) -> String {
        "on the remote — each card leaves after \(days) days, or press Clear"
    }
    /// The phone's caption: Clear is a desk verb (`live_clear` rides
    /// neither phone tuple), so the phone does not offer it.
    static func phoneCaption(days: Int) -> String {
        "on the remote — each card leaves after \(days) days"
    }
    static func clearProjectLabel(_ project: String, count: Int,
                                  armed: Bool) -> String {
        armed ? "Hide \(count) of \(project) from Live?"
              : "Clear \(project) (\(count))"
    }
    static func clearEveryLabel(count: Int, armed: Bool) -> String {
        armed ? "Hide all \(count) from Live?"
              : "Clear every project (\(count))"
    }
    /// "today", "1 day ago", "3 days ago" from the moment it was seen live.
    static func age(_ deployedAt: Double, now: Double) -> String {
        let days = Int(max(0, now - deployedAt) / 86_400)
        switch days {
        case 0: return "today"
        case 1: return "1 day ago"
        default: return "\(days) days ago"
        }
    }
}
