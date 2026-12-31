import Foundation

// The board as the panel decodes it: cards, the board payload, the card
// thread, the work record. Split out of `Models.swift` on 20 Sep 2026.

/// One unit of work somebody wrote down. Decoded **only** through the tolerant
/// helpers above, and that is not habit: this payload is ragged by construction
/// — `session_id`, `dispatch_error`, `done_at` and `session_ended_at` exist on
/// some cards and not others — and Swift's synthesized `Decodable` throws on a
/// missing key even where the property has a default. One absent field must
/// never blank the board.
/// What `GET /api/board` answers with — the Done archive, or a single card
/// fetched in full. Tolerant like everything else here: a daemon that predates
/// the single-card query answers with an archive, and an empty `cards` is a
/// miss rather than an error.
struct BoardReport: Decodable {
    var available = false
    var cards: [BoardCard] = []
    /// The two Done tokens, on the `?column=done` shape alone — empty on the
    /// archive and single-card shapes, and empty from an older daemon. They
    /// are the stamps a held copy carries, and they are read *before* the
    /// cards on the daemon's side for a stated reason (`done_archive_cards`).
    var doneClearToken = ""
    var doneViewToken = ""
    /// The card's timeline, on the single-card on-open read alone — a
    /// top-level sibling of `plan`, never on the card. Nil from an older
    /// daemon, and nil on every other shape.
    var timeline: CardTimelineReport?
    /// The questions the card's plan recorded, a sibling of `timeline` on the
    /// on-open read alone. Nil from an older daemon (the section draws absent).
    var decisions: [CardDecision]?
    /// What the agent checked itself before it closed the card, on the
    /// single-card read (`docs/agent-checks.md`). Nil from an older daemon.
    var evidence: CardEvidence?

    enum CodingKeys: String, CodingKey {
        case available, cards, timeline, decisions, evidence
        case doneClearToken = "done_clear_token"
        case doneViewToken = "done_view_token"
    }

    init(from decoder: Decoder) throws {
        try AreaWireFields.validate(decoder)
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        cards = c.value(.cards, [])
        doneClearToken = c.value(.doneClearToken, "")
        doneViewToken = c.value(.doneViewToken, "")
        timeline = c.maybe(.timeline)
        decisions = c.maybe(.decisions)
        evidence = c.maybe(.evidence)
    }

    init() {}
}

/// One question a planning interview asked, as the plan recorded it and the
/// daemon copied it onto the card (`card_decisions`): the options, the one
/// chosen, who chose it (`person` or `assumed`), the plan's date and one line
/// of why. Served on the on-open card read alone, beside the timeline; drawn
/// verbatim, never derived from plan text. Every key is tolerant.
struct CardDecision: Decodable, Equatable, Identifiable {
    var id = ""
    var question = ""
    var options: [String] = []
    var chosen = ""
    var decidedBy = ""
    var why = ""
    var decidedOn = ""
    var reopened = false

    enum CodingKeys: String, CodingKey {
        case id, question, options, chosen, why, reopened
        case decidedBy = "decided_by"
        case decidedOn = "decided_on"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        question = c.value(.question, "")
        options = c.value(.options, [String]())
        chosen = c.value(.chosen, "")
        decidedBy = c.value(.decidedBy, "")
        why = c.value(.why, "")
        decidedOn = c.value(.decidedOn, "")
        reopened = c.value(.reopened, false)
    }

    /// The options the person did not take.
    var others: [String] { options.filter { $0 != chosen } }

    /// `"you · 6 Dec 2026"` or `"assumed · 6 Dec 2026"`; the date is left off
    /// where the plan carried none.
    var byLine: String {
        let who = decidedBy == "person" ? "you" : "assumed"
        let parts = decidedOn.split(separator: "-").compactMap { Int($0) }
        let months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                      "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        guard parts.count == 3, (1...12).contains(parts[1]) else { return who }
        return "\(who) · \(parts[2]) \(months[parts[1] - 1]) \(parts[0])"
    }
}

/// One file the agent's `evidence.md` names: its name and the absolute path
/// the daemon resolved (only files that exist and are regular are listed).
struct CardEvidenceFile: Decodable, Equatable {
    var name = ""
    var path = ""

    enum CodingKeys: String, CodingKey { case name, path }

    init(name: String = "", path: String = "") {
        self.name = name
        self.path = path
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = c.value(.name, "")
        path = c.value(.path, "")
    }
}

/// The agent's own proof for a card it closed: the text of its `evidence.md`
/// and the files beside it. `available` false carries the reason in words.
struct CardEvidence: Decodable, Equatable {
    var available = false
    var path = ""
    var text = ""
    var reason = ""
    var files: [CardEvidenceFile] = []

    enum CodingKeys: String, CodingKey { case available, path, text, reason, files }

    init(available: Bool = false, path: String = "", text: String = "",
         reason: String = "", files: [CardEvidenceFile] = []) {
        self.available = available
        self.path = path
        self.text = text
        self.reason = reason
        self.files = files
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        path = c.value(.path, "")
        text = c.value(.text, "")
        reason = c.value(.reason, "")
        files = c.value(.files, [])
    }

    /// The files drawn as pictures: the extensions a bitmap decoder reads.
    var pictures: [CardEvidenceFile] {
        files.filter { ["png", "jpg", "jpeg"].contains(
            ($0.name as NSString).pathExtension.lowercased()) }
    }
}

/// One message on a card's question-and-answer thread. Rides the per-card
/// `GET /api/board?card=` fetch, never the SSE frame — only `threadCount`
/// does that.
struct CardMessage: Decodable, Equatable, Identifiable {
    var id = ""
    var cardId = ""
    var author = ""
    var authorName = ""
    var kind = "question"
    var via = ""
    var text = ""
    var createdAt: Double = 0
    /// A goal-thread post's own words about who it woke and who it only
    /// told, drawn verbatim; `""` on every other message and on an older
    /// daemon's.
    var delivery = ""

    enum CodingKeys: String, CodingKey {
        case id, author, kind, via, text, delivery
        case cardId = "card_id"
        case authorName = "author_name"
        case createdAt = "created_at"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        cardId = c.value(.cardId, "")
        author = c.value(.author, "")
        authorName = c.value(.authorName, "")
        kind = c.value(.kind, "question")
        via = c.value(.via, "")
        text = c.value(.text, "")
        createdAt = c.value(.createdAt, 0)
        delivery = c.value(.delivery, "")
    }

    init() {}
}

/// What Dark Army observed a card's last finished run do — the headline the board
/// frame carries, eight scalars and nothing else.
///
/// **Absence is the load-bearing part.** A card nobody has run and a run that
/// changed nothing are different facts; if this decoded to an empty record the
/// two would look identical on every surface, which is the one thing a person
/// judging an outcome must be able to tell apart. So `BoardCard.workRecord` is
/// an optional decoded with `maybe`, never a defaulted value.
struct WorkRecordHead: Decodable, Equatable {
    var verdict = ""
    /// When Dark Army wrote it down.
    var at: Double = 0
    /// How many files the record *lists*, and how many actually changed. The
    /// two differ where the list hit its bound, and the count stays honest.
    var files = 0
    var filesTotal = 0
    var added = 0
    var removed = 0
    /// Whether the run left any closing words at all.
    var report = false
    /// Whether Dark Army could read the folder. **False is not zero** — the card
    /// draws the daemon's own reason instead of a count.
    var filesAvailable = false
    /// What the shunt skill's helper did during the run: how many
    /// delegations, how many lines never entered the main model, and what
    /// the helper cost where the assistant reported it — `nil` otherwise,
    /// never a zero. A missing key is an older daemon and draws nothing.
    var shuntDelegations = 0
    var shuntLinesKeptOut = 0
    var shuntWorkerCostUsd: Double?

    enum CodingKeys: String, CodingKey {
        case verdict, at, files, added, removed, report
        case filesTotal = "files_total"
        case filesAvailable = "files_available"
        case shuntDelegations = "shunt_delegations"
        case shuntLinesKeptOut = "shunt_lines_kept_out"
        case shuntWorkerCostUsd = "shunt_worker_cost_usd"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        verdict = c.value(.verdict, "")
        at = c.value(.at, 0)
        files = c.value(.files, 0)
        filesTotal = c.value(.filesTotal, 0)
        added = c.value(.added, 0)
        removed = c.value(.removed, 0)
        report = c.value(.report, false)
        filesAvailable = c.value(.filesAvailable, false)
        shuntDelegations = c.value(.shuntDelegations, 0)
        shuntLinesKeptOut = c.value(.shuntLinesKeptOut, 0)
        shuntWorkerCostUsd = c.maybe(.shuntWorkerCostUsd)
    }
}

/// Where an agent-filed bug report stands on GitHub (`docs/agent-issues.md`),
/// the daemon's `card_issues` ledger. **nil on the card is no row**, decoded
/// with `maybe`; every inner key goes through the tolerant helpers, so a
/// partial `issue` still decodes and one absent key never drops the card.
/// `line` is the daemon's one sentence, drawn verbatim; nothing is derived.
struct CardIssue: Decodable, Equatable {
    var state = ""
    var url = ""
    var number = 0
    var line = ""
    var labels: [String] = []
    var fromCard = ""

    enum CodingKeys: String, CodingKey {
        case state, url, number, line, labels
        case fromCard = "from_card"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        state = c.value(.state, "")
        url = c.value(.url, "")
        number = c.value(.number, 0)
        line = c.value(.line, "")
        labels = c.value(.labels, [String]())
        fromCard = c.value(.fromCard, "")
    }

    /// The press the card offers: the report is still the person's to open.
    var canOpen: Bool { state == "held" || state == "failed" }

    /// The link to draw, only for an `https://` address on a report that is
    /// open on GitHub already.
    var link: URL? {
        guard state == "opened" || state == "duplicate",
              url.hasPrefix("https://") else { return nil }
        return URL(string: url)
    }
}

/// One changed file. `added` / `removed` are **optionals**, not zeros: git
/// says `-` for a binary file and a zero there would read as a file that
/// changed by nothing.
struct WorkRecordFile: Decodable, Equatable, Identifiable {
    var path = ""
    var added: Int?
    var removed: Int?
    var binary = false
    var isNew = false

    var id: String { path }

    enum CodingKeys: String, CodingKey {
        case path, added, removed, binary
        case isNew = "new"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        path = c.value(.path, "")
        added = c.maybe(.added)
        removed = c.maybe(.removed)
        binary = c.value(.binary, false)
        isNew = c.value(.isNew, false)
    }
}

/// The whole record: the closing words the run left, and what changed.
struct WorkRecord: Decodable, Equatable {
    var cardId = ""
    var runAt: Double = 0
    var sessionId = ""
    var verdict = ""
    var report = ""
    var summary = ""
    var files: [WorkRecordFile] = []
    var filesAvailable = false
    var filesReason = ""
    var filesChanged = 0
    var filesTotal = 0
    var linesAdded = 0
    var linesRemoved = 0
    var recordedAt: Double?
    /// The helper's figures and the daemon's one sentence about them
    /// (`work_record.shunt_words`), drawn verbatim when `shuntDelegations`
    /// is above zero. The view composes nothing from the numbers.
    var shuntDelegations = 0
    var shuntLinesKeptOut = 0
    var shuntWorkerCostUsd: Double?
    var shuntWords = ""
    /// What the partner did, the daemon's own sentence (`partner_words`),
    /// drawn verbatim when `partnerHandoffs` is above zero. Absent from an
    /// older daemon, which decodes to nothing drawn.
    var partnerHandoffs = 0
    var partnerWords = ""
    /// Which of the three CLAUDE.md procedure rules the run kept, the
    /// daemon's own sentence (`procedure_words`), drawn verbatim. Empty for a
    /// run that was not checked and for an older daemon: nothing is drawn.
    var procedureWords = ""

    enum CodingKeys: String, CodingKey {
        case verdict, report, summary, files
        case cardId = "card_id"
        case runAt = "run_at"
        case sessionId = "session_id"
        case filesAvailable = "files_available"
        case filesReason = "files_reason"
        case filesChanged = "files_changed"
        case filesTotal = "files_total"
        case linesAdded = "lines_added"
        case linesRemoved = "lines_removed"
        case recordedAt = "recorded_at"
        case shuntDelegations = "shunt_delegations"
        case shuntLinesKeptOut = "shunt_lines_kept_out"
        case shuntWorkerCostUsd = "shunt_worker_cost_usd"
        case shuntWords = "shunt_words"
        case partnerHandoffs = "partner_handoffs"
        case partnerWords = "partner_words"
        case procedureWords = "procedure_words"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        cardId = c.value(.cardId, "")
        runAt = c.value(.runAt, 0)
        sessionId = c.value(.sessionId, "")
        verdict = c.value(.verdict, "")
        report = c.value(.report, "")
        summary = c.value(.summary, "")
        files = c.value(.files, [])
        filesAvailable = c.value(.filesAvailable, false)
        filesReason = c.value(.filesReason, "")
        filesChanged = c.value(.filesChanged, 0)
        filesTotal = c.value(.filesTotal, 0)
        linesAdded = c.value(.linesAdded, 0)
        linesRemoved = c.value(.linesRemoved, 0)
        recordedAt = c.maybe(.recordedAt)
        shuntDelegations = c.value(.shuntDelegations, 0)
        shuntLinesKeptOut = c.value(.shuntLinesKeptOut, 0)
        shuntWorkerCostUsd = c.maybe(.shuntWorkerCostUsd)
        shuntWords = c.value(.shuntWords, "")
        partnerHandoffs = c.value(.partnerHandoffs, 0)
        partnerWords = c.value(.partnerWords, "")
        procedureWords = c.value(.procedureWords, "")
    }
}

/// `GET /api/work-record?card=` — `available` is **stated**, so "the board is
/// not open" and "this card has no record" never look like each other.
struct WorkRecordReport: Decodable {
    var available = false
    var generatedAt: Double = 0
    var record: WorkRecord?
    var caption = ""
    var reason = ""

    enum CodingKeys: String, CodingKey {
        case available, record, caption, reason
        case generatedAt = "generated_at"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        generatedAt = c.value(.generatedAt, 0)
        record = c.maybe(.record)
        caption = c.value(.caption, "")
        reason = c.value(.reason, "")
    }
}

/// One file's changes, fetched on demand. `truncated` is stated by the daemon,
/// never inferred from a length.
struct WorkRecordDiff: Decodable {
    var available = false
    var path = ""
    var isNew = false
    var text = ""
    var truncated = false
    var reason = ""

    init() {}

    enum CodingKeys: String, CodingKey {
        case available, path, text, truncated, reason
        case isNew = "new"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        path = c.value(.path, "")
        isNew = c.value(.isNew, false)
        text = c.value(.text, "")
        truncated = c.value(.truncated, false)
        reason = c.value(.reason, "")
    }
}

/// One commit on a card's branch, as the Changes read lists it.
struct CardChangeCommit: Decodable, Equatable, Identifiable {
    var sha8 = ""
    var author = ""
    var at: Double = 0
    var subject = ""

    var id: String { sha8 + subject }

    enum CodingKeys: String, CodingKey { case sha8, author, at, subject }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sha8 = c.value(.sha8, "")
        author = c.value(.author, "")
        at = c.value(.at, 0)
        subject = c.value(.subject, "")
    }
}

/// One file the branch changed. A binary file carries no counts of its own
/// (`binary` is stated); the view names it rather than drawing zeros.
struct CardChangeFile: Decodable, Equatable, Identifiable {
    var path = ""
    var added = 0
    var removed = 0
    var binary = false
    /// The daemon's rule (`tests_first.is_test_path`); the listing is already
    /// tests-first and the panel never re-derives either.
    var isTest = false

    var id: String { path }

    enum CodingKeys: String, CodingKey {
        case path, added, removed, binary
        case isTest = "is_test"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        path = c.value(.path, "")
        added = c.value(.added, 0)
        removed = c.value(.removed, 0)
        binary = c.value(.binary, false)
        isTest = c.value(.isTest, false)
    }
}

/// The review a card carries, as the Changes read states it: `current` is
/// false when the branch moved since the version judged.
struct CardChangeReview: Decodable, Equatable {
    var verdict = ""
    var tip = ""
    var current = false
    /// The review's pull-request rubric in the daemon's words, drawn
    /// verbatim under the review line; `[]` when absent (an older Mac) or
    /// malformed.
    var rubricLines: [String] = []

    enum CodingKeys: String, CodingKey {
        case verdict, tip, current
        case rubricLines = "rubric_lines"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        verdict = c.value(.verdict, "")
        tip = c.value(.tip, "")
        current = c.value(.current, false)
        rubricLines = c.value(.rubricLines, [])
    }

    init() {}
}

/// `GET /api/card-changes?card=` — a Done card's branch against the main
/// line. `available` is **stated**; `files` absent decodes empty.
/// `branchTip` is echoed back on a file's changes and on MERGE.
struct CardChangesReport: Decodable, Equatable {
    var available = false
    var cardId = ""
    var branch = ""
    var trunk = ""
    var mergeBase = ""
    var branchTip = ""
    var ahead = 0
    var behind = 0
    var commits: [CardChangeCommit] = []
    var files: [CardChangeFile] = []
    var filesTotal = 0
    var filesTruncated = false
    var commitsTruncated = false
    var mergeOffered = false
    var mergeRefusal = ""
    var mergeState = ""
    var mergeNote = ""
    var review = CardChangeReview()
    var generatedAt: Double = 0
    var reason = ""

    enum CodingKeys: String, CodingKey {
        case available, branch, trunk, ahead, behind, commits, files, review, reason
        case cardId = "card_id"
        case mergeBase = "merge_base"
        case branchTip = "branch_tip"
        case filesTotal = "files_total"
        case filesTruncated = "files_truncated"
        case commitsTruncated = "commits_truncated"
        case mergeOffered = "merge_offered"
        case mergeRefusal = "merge_refusal"
        case mergeState = "merge_state"
        case mergeNote = "merge_note"
        case generatedAt = "generated_at"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        cardId = c.value(.cardId, "")
        branch = c.value(.branch, "")
        trunk = c.value(.trunk, "")
        mergeBase = c.value(.mergeBase, "")
        branchTip = c.value(.branchTip, "")
        ahead = c.value(.ahead, 0)
        behind = c.value(.behind, 0)
        commits = c.value(.commits, [])
        files = c.value(.files, [])
        filesTotal = c.value(.filesTotal, 0)
        filesTruncated = c.value(.filesTruncated, false)
        commitsTruncated = c.value(.commitsTruncated, false)
        mergeOffered = c.value(.mergeOffered, false)
        mergeRefusal = c.value(.mergeRefusal, "")
        mergeState = c.value(.mergeState, "")
        mergeNote = c.value(.mergeNote, "")
        review = c.value(.review, CardChangeReview())
        generatedAt = c.value(.generatedAt, 0)
        reason = c.value(.reason, "")
    }
}

/// One file's changes on a card's branch, fetched on demand.
struct CardChangeDiff: Decodable, Equatable {
    var available = false
    var path = ""
    var text = ""
    var truncated = false
    var reason = ""

    /// What the sheet draws when the read itself failed (no answer, or the
    /// branch moved since the list was read): words, never a blank.
    static var unreadable: CardChangeDiff {
        var diff = CardChangeDiff()
        diff.reason = "Dark Army could not read that file's changes — "
            + "open the list again."
        return diff
    }

    init() {}

    enum CodingKeys: String, CodingKey {
        case available, path, text, truncated, reason
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        path = c.value(.path, "")
        text = c.value(.text, "")
        truncated = c.value(.truncated, false)
        reason = c.value(.reason, "")
    }
}

/// Formatting for a record, in one place so the sheet composes nothing.
enum WorkRecordFormat {
    /// `+3 −1`, or the word for a file with no line counts. A binary file and
    /// a new file are **named**, never drawn as a pair of zeros.
    static func counts(_ file: WorkRecordFile) -> String {
        if file.binary { return "binary" }
        guard let added = file.added, let removed = file.removed else {
            return file.isNew ? "new" : "—"
        }
        let head = file.isNew ? "new · " : ""
        return "\(head)+\(added) −\(removed)"
    }

    /// The one line under the verdict: how many files, and how many lines.
    /// Says "more than listed" rather than quietly drawing the bound as if it
    /// were the truth.
    static func summary(_ record: WorkRecord) -> String {
        guard record.filesAvailable else { return record.filesReason }
        if record.filesTotal == 0 { return "No files changed." }
        let noun = record.filesTotal == 1 ? "file" : "files"
        var line = "\(record.filesTotal) \(noun) changed"
        line += ", +\(record.linesAdded) −\(record.linesRemoved)"
        if record.filesChanged < record.filesTotal {
            line += " · \(record.filesChanged) listed"
        }
        return line + "."
    }
}

/// One choice of a parked question: what the button says, and `answer`, the
/// words a press sends (the daemon composes them).
struct DecisionChoice: Equatable, Decodable {
    var label = ""
    var detail = ""
    var answer = ""
}

extension DecisionChoice {
    private enum Keys: String, CodingKey { case label, detail, answer }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        label = c.value(.label, "")
        detail = c.value(.detail, "")
        answer = c.value(.answer, "")
    }
}

/// The choices of a card's parked question (`decision_choices`), read by the
/// daemon and drawn as sent: the short question, whether it leaves words out,
/// whether a press should ask once more, and the choices, recommended first.
struct DecisionChoices: Equatable, Decodable {
    var question = ""
    var more = false
    var risky = false
    var options: [DecisionChoice] = []
}

extension DecisionChoices {
    private enum Keys: String, CodingKey { case question, more, risky, options }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        question = c.value(.question, "")
        more = c.value(.more, false)
        // Unreadable counts as risky: asking once more costs one press.
        risky = c.value(.risky, true)
        options = c.value(.options, [DecisionChoice]())
            .filter { !$0.label.isEmpty && !$0.answer.isEmpty }
    }

    /// Nothing to draw with fewer than two choices or no question.
    var readable: DecisionChoices? {
        question.isEmpty || options.count < 2 ? nil : self
    }
}

/// A finished card's one status on the way into main, as the Mac publishes it
/// (`merge_spot`). Every key is tolerant; a state this build does not know
/// reads as none.
struct MergeSpot: Decodable, Equatable {
    var state = ""
    var place = 0
    var step = ""
    var since = 0.0
    var why = ""
    /// The one press the Mac offers: `next`, `review_merge` or "".
    var action = ""

    static let states: Set<String> = ["merging", "reviewing", "line", "held"]

    init(state: String = "", place: Int = 0, step: String = "", since: Double = 0,
         why: String = "", action: String = "") {
        self.state = state
        self.place = place
        self.step = step
        self.since = since
        self.why = why
        self.action = action
    }

    private enum CodingKeys: String, CodingKey {
        case state, place, step, since, why, action
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        state = (try? c.decodeIfPresent(String.self, forKey: .state)) ?? ""
        place = (try? c.decodeIfPresent(Int.self, forKey: .place)) ?? 0
        step = (try? c.decodeIfPresent(String.self, forKey: .step)) ?? ""
        since = (try? c.decodeIfPresent(Double.self, forKey: .since)) ?? 0
        why = (try? c.decodeIfPresent(String.self, forKey: .why)) ?? ""
        action = (try? c.decodeIfPresent(String.self, forKey: .action)) ?? ""
    }
}

struct BoardCard: Decodable, Identifiable, Equatable {
    var outcomeRevision = 0
    var outcomeStatus = "unaccepted"
    var id = ""
    var project = ""
    /// The absolute folder a Start would launch into. Shown so a card cannot
    /// silently point somewhere other than where its project heading says.
    var root = ""
    var title = ""
    /// One or two plain sentences saying what this is for, written for somebody
    /// who will never open the prompt. **The card leads with this**, not with
    /// the instructions: a board is read by whoever walks past it, and the first
    /// three lines of an agent prompt ("Implement the accepted plan at plans/…")
    /// say nothing to that reader. Empty on nearly every card, which is why the
    /// prompt preview is still drawn underneath rather than replaced by it.
    var summary = ""
    var prompt = ""
    /// `""` (nobody yet), `claude`, `codex`, `grok`.
    var tool = ""
    /// Which model that assistant runs on. `""` is **Default** — the card
    /// names none and Start launches with no model flag at all — and it is
    /// also what an older daemon's cards decode to, which is why every model
    /// chooser is gated on a non-empty catalogue rather than on this.
    var model = ""
    /// The reasoning effort the card's session launches at. `""` is
    /// **Default** — no effort flag — and what an older daemon's cards decode
    /// to, which is why the effort chooser gates on the catalogue, not on this.
    var effort = ""
    var column = "backlog"
    var sessionId = ""
    /// `""`, `dispatching`, `live`, `ended`. Never a session *category* — that
    /// is read live off `snapshot.agents` by looking `sessionId` up, so the board
    /// can never disagree with the rest of the panel about what an agent is doing.
    var linkState = ""
    var dispatchError = ""
    var author = "user"
    var createdAt: Double = 0
    var sessionEndedAt: Double?
    var doneAt: Double?

    /// The specialists this card *says* it expects, in order — declared by
    /// whoever wrote the card, never inferred from what has run. This is the
    /// only thing that may draw a still-to-come marker, and that restriction is
    /// the whole design: a confident marker for a stage that never happens is
    /// worse than no marker at all.
    var workflow: [String] = []
    /// The specialists Dark Army actually saw run, in the order they ran. Dark Army's own
    /// record — no surface can write it.
    var agentTrail: [String] = []
    /// Which cast member took each observed stage, allocated by the daemon
    /// when the stage was first seen and remembered on the card forever.
    /// Empty for a card recorded before the crew existed and for every card an
    /// older daemon serves — `CrewBand` falls back to the roles' anchor faces,
    /// which is the same thing the board drew before this arrived.
    var crew: [String: String] = [:]
    /// The lead Start will give this card (`lead_face`), so the face shown
    /// before Start is the face that starts. Empty from an older daemon.
    var leadFace: String = ""
    /// Whether `prompt` here is a preview rather than the whole thing. Stated by
    /// the daemon rather than guessed from a length, because the editor blocks
    /// Save on it: saving a truncated body would overwrite somebody's
    /// instructions with the first 400 characters of them.
    var promptTruncated = false
    /// Same contract as `promptTruncated` for the plain-words description.
    /// Absent (an older daemon) must decode as not-truncated, or Save would
    /// hold on every card.
    var summaryTruncated = false
    /// Relative paths of files attached when the card was written. Empty on
    /// a daemon that predates the field — absent must never blank the panel.
    var attachments: [String] = []

    /// Which session declared this card finished, and the one sentence it said
    /// it with. Empty on a card a human dragged into Done, which is the whole
    /// point of the pair: a reader can tell a checked close from a drag.
    ///
    /// Dark Army's record of somebody's *statement*, not a fact Dark Army established —
    /// nothing inspects the work — so the panel draws it as "closed by …" and
    /// never as a tick. Read-only here: no surface can write either field, and
    /// both are cleared by the store when a card leaves Done, so Reopen undoes
    /// the whole close rather than just the column.
    var closedBy = ""
    var closeNote = ""
    /// What the person wants changed, waiting for the next Start to carry
    /// it (`AnotherPass`); empty on every other card.
    var changeRequest = ""
    /// Nickname Dark Army already assigned the filing session. Empty on a human
    /// card (`author == "user"`) and on a daemon that has not been restarted
    /// after this field shipped — the board must still decode.
    var authorName = ""
    var closedByName = ""
    /// The plan attached by a refinement (or by a hand-run /buildidea). The Prep
    /// column's exit condition: written only by the store's `attach_plan`, so
    /// a non-empty value really means a plan was attached. Read-only here —
    /// the API's field allow-list excludes it.
    var planPath = ""
    /// The plan *version* a person read and said yes to — the SHA-256 of the
    /// plan file's bytes at that moment, `""` for never approved. Written by
    /// the store's `approve_plan` alone, so a card can never read as approved
    /// against a plan nobody read; empty **never** holds a Start up.
    var planApproved = ""
    /// When they said it. `0` where nobody has.
    var planApprovedAt: Double = 0
    /// The standing instruction "start this by itself the moment its plan
    /// lands". `'1'` on the wire is on; `''` and an **absent** key are both
    /// off, and off is the required direction — a daemon older than the
    /// column must never make every card look armed. Spent by the daemon on
    /// the attempt, so it clears itself once Dark Army has acted on it.
    var startWhenPlanned = false
    /// The "Run with a partner" switch: `'1'` on the wire is on, `''` and an
    /// **absent** key are both off (a daemon older than the column must never
    /// make every card look opted in). Only a person sets it, on a Claude card.
    var withPartner = false
    /// How important this piece of work is, `"0"`..`"100"`, or `""` for
    /// **nobody has scored it**. A string end to end, because the store's
    /// column is TEXT and `""` and `"0"` are different states: `""` draws
    /// nothing on the face, `"0"` draws `P 0`. An absent key — a daemon
    /// older than the column — decodes `""` and is indistinguishable from
    /// unscored, which is the required direction.
    var priority = ""
    var area = ""
    /// The Lead Agent following the card, by the name the daemon gives it
    /// (`lead_label`); `""` where none does.
    var leadLabel = ""
    /// The card's status on the way into main (`merge_spot`); nil where it is
    /// ready, stopped or merged, and from an older daemon.
    var mergeSpot: MergeSpot? = nil
    /// Who added the card: `owner`, `workflow` or `analytics`, composed once
    /// by the daemon (`card_source.py`, `BoardFacets`). `""` from an older
    /// daemon, which draws no badge and matches no chosen source.
    var source = ""
    /// The card's kind. `""` is a build card (never published as the word
    /// `"ship"`); `"scout"` is an investigation ending in a report. An
    /// absent key — a daemon older than the column — decodes `""` and is
    /// a build card, which is the required direction.
    var kind = ""
    /// The scout's attached report. Written by `attach_report` alone; an
    /// absent key — a daemon older than the column — decodes `""`.
    var reportPath = ""
    /// The attached report's one-line verdict and recommendation token, as
    /// the daemon read the answer block at the attach (`attach_report`
    /// alone writes both). An absent key — a daemon older than the column
    /// — decodes `""`, and an empty verdict draws nothing.
    var reportVerdict = ""
    var reportRecommendation = ""
    /// Card isolation for this card's project, as the daemon resolved it:
    /// `"on"` / `"off"` for a git project, `""` where there is no checkout
    /// to isolate — or a daemon older than the field.
    var isolation = ""
    /// The branch this card works on in its own worktree (`card/…`), `""`
    /// where it works in the main checkout.
    var worktreeBranch = ""
    /// The daemon's one line about the card's folder — being prepared, or
    /// kept because it holds unsaved work. Drawn verbatim; `""` for none.
    var worktreeNote = ""
    /// Which preparation step the card is on, or where it stopped
    /// (`docs/card-worktrees.md`, *Prepare, then dispatch*). **nil is nothing
    /// to draw**: an absent key, an older daemon, a malformed value.
    var worktreePrepare: WorktreePrepare?
    /// Review and merge on a Done card (`docs/card-worktrees.md`): what the
    /// last MERGE press came to (`""`, `merging`, `blocked`, `conflict`,
    /// `checks_failed`, `merged`), the daemon's one sentence about it, a
    /// review's verdict (`""`, `ship`, `stop`) and whether a review is
    /// running. Drawn verbatim; an absent key — an older daemon — decodes
    /// empty or false and draws nothing.
    var mergeState = ""
    var mergeLine = ""
    var reviewVerdict = ""
    /// What a STOP on the test limits alone waits for; `""` otherwise.
    var limitsStop = ""
    var reviewRunning = false
    /// The daemon's one fact for MERGE, Fix and Run review: the gate without
    /// its busy rungs (`merge_offered`). Absent — an older daemon — is false.
    var mergeOffered = false
    /// Review & merge (`review_merge_offered` / `review_merge_running`): the
    /// gate with a still-open hand-check allowed, and the consult or its
    /// waiting merge in flight. Absent — an older daemon — is false.
    var reviewMergeOffered = false
    var reviewMergeRunning = false
    /// Which of Review & merge's steps a running press is on
    /// (`review_merge_phase`): `waiting`, `reviewing` or `approved` (SHIP
    /// recorded, the merge waiting). Absent — none, or an older daemon — is "".
    var reviewMergePhase = ""
    /// Its place in the project's Review & merge line
    /// (`review_merge_place`, 1 = next to start); 0 when it is not
    /// waiting, or from an older daemon. Keys "Take out of the line".
    var reviewMergePlace = 0
    /// The reviewing helper's session once it has bound
    /// (`review_session_id`), so a Done card can jump to the terminal doing
    /// the review. Absent — not bound yet, or an older daemon — is `""`.
    var reviewSessionId = ""
    /// A Fix helper is at work on this card's stopped merge
    /// (`merge_fix_running`): the card reads FIXING… and offers no Fix.
    var mergeFixRunning = false
    /// The Fix helper's session once it is seen in the card's folder
    /// (`merge_fix_session_id`), so FIXING… can jump to its terminal.
    /// Absent — not seen yet, or an older daemon — is `""`.
    var mergeFixSessionId = ""
    var isScout: Bool { kind == "scout" }
    /// The number `cardOrder` sorts on. `""` and `"0"` fold together here
    /// exactly as `CAST(priority AS INTEGER)` folds them in
    /// `board.CARD_ORDER_SQL` — one rule, stated once in SQL and once here.
    var priorityValue: Int { Int(priority) ?? 0 }
    /// The card's change number — the store's own counter, stepped up
    /// whenever a write changes something a person reads. Sent straight back
    /// as `expected_revision` on a Save, so a card somebody changed
    /// underneath is refused in the daemon's words rather than overwritten.
    /// A daemon older than the column sends no key, which reads as `0` and
    /// simply guards nothing.
    var revision = 0
    /// The *refinement's* link: `""`, `dispatching`, `live`, `ended`. A
    /// separate pair from `sessionId`/`linkState` because a refining card
    /// stays in Prep — `bind_session` moves cards, and the refinement must
    /// never ride it. Dark Army's own bookkeeping, not writable from here.
    var refineState = ""
    var refineSessionId = ""
    /// In-column order. Default 0 on a daemon that predates the field, which
    /// keeps the old created-at sort as a tie-break rather than blanking.
    var position: Double = 0
    /// `""` or `"queued"` — this card is holding a place in its project's
    /// work queue because somebody pressed Start (or dropped it into In
    /// progress) while colliding work was already running there. Dark Army's own
    /// bookkeeping: the API's field allow-list excludes it, so a surface can
    /// only ever *clear* a slot (`board_unqueue`), never claim one.
    var queueState = ""
    /// When the person made that gesture. The record of the press, not the
    /// drain's order — a drag writes `queueRank` beside this and leaves
    /// the stamp alone.
    var queuedAt: Double?
    /// The person's preferred place in line, on the same axis as `queuedAt`
    /// (epoch seconds). Nil means never dragged, so the stamp is the order.
    /// Decoded with `maybe`: JSON `null` and a missing key both become nil.
    var queueRank: Double?
    /// The queue gate's own per-card answer — whether this card is holding
    /// its project's files — kept on the wire for older panels and as the
    /// fallback for `runActive`. Not the band's split any more: the gate
    /// releases on a manual-check flag (so queued work flows past it) while
    /// the flagged card's assistant may still be working.
    ///
    /// Defaults **true**, which is the direction that degrades safely: a
    /// daemon from before this field shipped says nothing, and the band goes
    /// on drawing what it always drew.
    var workActive = true
    /// Whether an assistant is *working* this card, right now — the daemon's
    /// `board_queue.run_active`, the band's RUN/DONE split. It differs from
    /// `workActive` on exactly one term: a card flagged for a hand-check
    /// stops holding its files but its session may still be busy, and this
    /// field is what keeps it in RUN while it is.
    ///
    /// Decoded with a fallback to `workActive`, never to a literal: an older
    /// daemon sends only `work_active`, and falling back to it reproduces
    /// that daemon's behaviour exactly — a constant `true` would over-fill
    /// RUN with genuinely finished cards, a constant `false` would empty it.
    var runActive = true
    /// The daemon's `being_worked`: somebody is still working on this In
    /// progress card. Nil on every other column and from a Mac too old to
    /// say: nil never hides Done and never adds one.
    var beingWorked: Bool?
    /// What this card is waiting on, in the daemon's own words — the whole
    /// sentence, not a fragment to interpolate. Published per queued card and
    /// shown verbatim, so the refusal the press answered with and the badge
    /// the card wears a moment later are the same words.
    ///
    /// Empty is an **older daemon**, not a card with no reason: the fallback
    /// is a plain queued line. See `queuedLine(autostart:)`.
    var queueReason = ""
    /// The daemon's place for a queued card (1 = next, per project), whether
    /// it can start, and the words for why it cannot (`board_queue
    /// .line_order`). Nil and empty on every other card, and from a daemon
    /// that predates the Queue column.
    var queuePlace: Int?
    var queueReady: Bool?
    var queueWait = ""
    /// What somebody still has to check by hand, in the words the session that
    /// did the work wrote. Non-empty **is** the flag — there is no separate
    /// boolean, because a flag and a note are two things that can disagree and
    /// a badge with no steps behind it is the state the column exists to be
    /// incapable of.
    ///
    /// Read-only here in one direction only: the API's field allow-list
    /// excludes it, so a surface can say the check has been done
    /// (`boardManualClear`) and can never claim one is outstanding.
    var manualSteps = ""
    /// The one-way question a session parked on this card, and the person's
    /// answer (v38). Written by the daemon alone, never by this client's
    /// card save; `decisionAnswer` goes back only through `answerDecision`.
    var decisionQuestion = ""
    var decisionAnswer = ""
    /// A question waits on the person: the daemon's `decision_due`, with the
    /// two strings folded in so a question with nothing behind it cannot
    /// exist and an older daemon (no key) still draws a pending question.
    var decisionDue = false
    /// The waiting question's choices (`decision_choices`); nil where it has
    /// none, the value is unreadable or the daemon is older.
    var decisionChoices: DecisionChoices? = nil
    /// The daemon's sentence saying the answer did not reach the agent (its
    /// `decision_undelivered`), drawn verbatim beside Send again. Empty when
    /// there is nothing to say, and from an older daemon, which sends no key.
    var decisionUndelivered = ""
    /// The title of the press beside that sentence (`decision_send_word`):
    /// "Send now" or "Send again"; an older daemon sends none.
    var decisionSendWord = "Send again"
    /// The answer failed or is late, so the card is in Needs you for it
    /// (`answer_unsent`).
    var answerUnsent = false
    /// Why a refinement found nothing to plan on this Prep card (the
    /// daemon's `no_work_note`), and whether the card waits on the person to
    /// delete it (`no_work_due`: the note on a Prep card, which the daemon
    /// publishes and neither client re-derives). Written by the daemon alone;
    /// an older daemon sends neither and the card has no such note.
    var noWorkNote = ""
    var noWorkDue = false
    /// The check file the flag named — the realpath of a
    /// `manual-check/<date>-<slug>/check.md` under the card's root — or `""`
    /// for a card flagged with steps alone. With a file, the card window draws
    /// the file and Passed / Failed instead of Mark checked. Read-only here:
    /// written by the daemon's `flag_manual` alone.
    var manualCheckPath = ""
    /// When a person pressed Reviewed on an assistant's close. `nil` means
    /// nobody has acknowledged it yet, which is what pins the card to the top
    /// of Done wearing its "FINISHED · REVIEW" banner. Read-only here: the
    /// API's field allow-list excludes it — a card-sheet Save must never
    /// silently acknowledge a review — and the gesture is the named verb
    /// `boardReview`.
    var reviewedAt: Double?
    /// Whether this finished card reached the frame through the daemon's
    /// *recent preview* read alone — that is, whether it is one of the ones
    /// a client asking for `?done=review` stops receiving. A record of which
    /// store read produced the row, never a second judgment about who is
    /// waiting: `awaitsReview` is still the panel's own reading, and the
    /// daemon's `done_awaiting_review` SQL is still the only place it is
    /// decided. `false` from an older daemon, which withholds nothing.
    var donePreview = false
    /// How many messages the card's thread holds. Count only — the text
    /// rides the per-card fetch as `messages`. Default 0 on a daemon that
    /// predates the field, so one absent key cannot blank the board.
    var threadCount = 0
    /// How many steps the card's build run reported about itself
    /// (`card_run_steps.py`): a count only, so the card's open timeline is
    /// read again when a new one arrives. Default 0 on a daemon without it.
    var runStepCount = 0
    /// The thread itself, populated only on the per-card fetch. Empty on
    /// snapshot cards; the sheet fetches rather than reading this off the
    /// live board.
    var messages: [CardMessage] = []

    /// Whether the amber `MANUAL CHECK NEEDED` line is drawn — the note is
    /// stored *and* it is a person's turn. Composed by the daemon per card
    /// beside `work_active` / `run_active`, never re-derived here: the rail's
    /// own rows call a roster-only stub `running`, so a join against them
    /// would hide the badge on exactly the finished-and-quiet card that most
    /// needs it. Only the daemon holds the hook-stream freshness reading.
    var manualCheckDue = false
    /// The daemon decides which cards have lost their session.
    var needsYou = false
    /// Which stop this is (`needs_you_mark`), the Dismiss fingerprint's
    /// material, and what the daemon says about it (`needs_you_line`). Both
    /// empty from an older Mac, or on a card that needs nobody.
    var needsYouMark = ""
    var needsYouLine = ""
    /// Lead Agents asked for this card to be started (the daemon's
    /// `start_ask_id`, fresh and still startable). The ask starts nothing:
    /// it puts the card on Needs you, and the person's press on START is the
    /// start. `""` for no ask; the id is the Dismiss fingerprint's material.
    var startAskId = ""
    var startAskedAt: Double = 0
    /// How many agents may work at once in **this card's project** — the
    /// daemon's own resolution of the machine-wide dial against the project's
    /// own override, published per card beside `workActive` / `runActive` for
    /// their reason: the rule lives in one place and the panel joins nothing.
    ///
    /// **0 means an older daemon** sent no key, and is never drawn: the band
    /// falls back to `Board.parallelLimit`, the machine default, which is
    /// exactly what that daemon's own panel drew.
    var parallelLimit = 0
    /// What Dark Army observed this card's last finished run do — the headline
    /// alone. **nil is no record**, decoded with `maybe`: an empty value here
    /// would make "nobody has run this" and "this run changed nothing" the
    /// same thing on screen.
    var workRecord: WorkRecordHead?
    /// Where this card's bug report stands on GitHub (`CardIssue`); nil where
    /// the card has no row.
    var issue: CardIssue?
    /// The whole record, present only on the per-card fetch (`boardCard`).
    /// The closing words and the file list never ride an SSE frame.
    var workRecordFull: WorkRecord?
    /// What this card has cost so far and how long its assistant has
    /// actually worked, composed by the daemon off its two ledgers. **nil
    /// is no run** — `workRecord`'s rule: a card nobody has ever run sends
    /// no key and draws no line, not a zero and not a dash.
    var runFigures: RunFigures.Figures?
    /// How far along the run probably is (`run_estimate.py`); nil where
    /// the card is not running or too little similar work has finished.
    var runEstimate: RunEstimate.Estimate?
    /// How far the running Review & merge probably is, against earlier
    /// Review & merge runs (`review_merge_estimate`); nil unless reviewing
    /// with enough history.
    var reviewMergeEstimate: RunEstimate.Estimate?
    /// How the run is going — the daemon's own reading, drawn verbatim by
    /// `RunHealthLine`. **nil is no run**, `workRecord`'s rule: a card
    /// nobody has started sends no key and draws no line.
    var runHealth: RunHealth?
    /// Where this card stands in a batch-implement session — the card the
    /// session is on, or one waiting its turn. **nil is no batch**,
    /// `workRecord`'s rule: the daemon sends the key only for those two, and
    /// an absent or malformed one decodes to nil rather than blanking the
    /// board.
    var batch: BatchMark?
    /// The daemon's `batch_rank`: a 1-based place, as a string, written
    /// beside `refine_state` for a refinement batch and beside `link_state`
    /// for an implement batch. `""` for no batch, for an older daemon, and
    /// once the plan attaches or the planning session ends.
    var batchRank = ""
    /// The epic this card belongs to, its place in that epic's order (a
    /// 1-based string, `""` unranked) and whether a person placed it
    /// (`docs/epics.md`). All `""` from an older daemon and on a loose card.
    var epicId = ""
    var epicRank = ""
    var epicPinned = ""
    /// The one line the tile draws for `batch`: `BATCH 2/3 · working`, or
    /// `""` where there is no batch. Composed from the daemon's three
    /// fields; nothing is counted here.
    var batchLine: String {
        guard let batch else { return "" }
        // `left` is a card dragged out of the batch's line that still
        // carries its mark: said in words, because its Start is refused.
        let state = batch.state == "left" ? "left the line" : batch.state
        return "BATCH \(batch.rank)/\(batch.size) \u{00B7} \(state)"
    }
    /// The first clause of the daemon's `BATCH_UNPLANNED_NOTE` with this
    /// card's rank, while this Prep card is being refined as one of several.
    /// Rank only: the daemon publishes no size for a refinement batch.
    /// `""` for a single refinement, a card not refining, a card outside
    /// Prep, an unreadable rank, or an older daemon. Never drawn beside
    /// `batchLine`: the daemon's `batch` mark is absent on a refining card.
    /// The phone's `batchPlanningLine`, byte for byte.
    var batchPlanningLine: String {
        guard isRefining, column == "prep",
              let rank = Int(batchRank.trimmingCharacters(in: .whitespaces)),
              rank > 0 else { return "" }
        return "card \(rank) of a batch planning session"
    }
    /// Waiting its turn in a batch: its own Start is refused by the daemon
    /// until it leaves the batch.
    var isBatchWaiting: Bool { batch?.state == "waiting" }
    /// Carries a batch mark and no session of its own — waiting in Backlog,
    /// or dragged out of the line (`left`). The daemon refuses its single
    /// Start until Leave batch (`board_reset`) clears the mark, in any column.
    var holdsBatchMark: Bool {
        batch?.state == "waiting" || batch?.state == "left"
    }
    /// The cards this one waits on, as the store holds them: card ids joined
    /// by newlines. A thing a person states — written back whole through
    /// `board_update` with `expected_revision` — and gated at Start by the
    /// daemon, which queues the card until each one is done or finished and
    /// waiting only on a manual check. `""` from an older daemon.
    var blockedBy = ""
    /// Those cards as the daemon resolved them this frame — title, column
    /// and whether each counts as finished — in the stored order. A card
    /// that no longer exists is left out. `[]` where there are none.
    var dependencies: [CardDependency] = []
    /// The cards waiting on this one, off the same frame. `[]` for none.
    var dependents: [CardLink] = []
    /// `Waits on: "X" (done) · "Y" (not yet)` and `Unblocks: "A"` — the
    /// daemon's sentences, drawn verbatim and only where non-empty.
    var dependencyLine = ""
    var dependentsLine = ""
    /// Autopilot (`goals.py`): the one line a goal card wears
    /// (`AUTOPILOT · 6 of 11 done · …`) and the `AUTO · <goal>` mark on a
    /// card a goal's pilot filed — the daemon's words, drawn verbatim, `""`
    /// from an older daemon and on every other card.
    var goalLine = ""
    var goalMark = ""
    /// `goal_mark_tone`: how the AUTO mark is drawn — `warn` (amber: the
    /// step is stuck and somebody has to look), `quiet` (dim: finished or
    /// replaced), `""` (the accent). The words say the state too, so colour
    /// is never alone. `""` from an older daemon.
    var goalMarkTone = ""
    /// `goal_on`: a goal card whose autopilot is running. Its pilot idles
    /// between wakes by design, so the card reads as running whatever the
    /// pilot's session is doing. `false` from an older daemon.
    var goalOn = false
    /// `goal_merging`: a goal's finished card that Dark Army will Review &
    /// merge by itself — not the person's call yet. `false` from an older
    /// daemon and once that merge stops.
    var goalMerging = false
    /// A goal card waiting to start carries how ready its project is for
    /// unattended work (`readiness.py`): a warning that never gates. `nil`
    /// from an older daemon, in In progress and Done, and on every other
    /// card.
    var readiness: ProjectReadiness?
    /// The goal card this card was filed under by its pilot (`goal_id`),
    /// `""` on every other card and from an older daemon. What the agents
    /// list's pilot row reads to say which of its cards is running.
    var goalId = ""
    /// "Ran on account <label>" on a card whose run Dark Army opened on
    /// another Claude account (`docs/launch-accounts.md`) — the daemon's
    /// words, drawn verbatim; `""` on a Main run and from an older daemon.
    var accountLine = ""
    /// "Ran on this Mac · qwen3.6:27b · …" on a card that ran on the local
    /// model (`docs/local-model.md`) — the daemon's words, drawn verbatim;
    /// `""` on every other card and from an older daemon.
    var localLine = ""
    /// The model this goal's step cards run on: `""` (Claude) or a local
    /// choice. Meaningful on a goal card only; `""` elsewhere and from an
    /// older daemon.
    var stepModel = ""
    /// `docs`, `ordinary` or `sensitive` on a finished card whose run the
    /// daemon labelled (`change_risk.py`); `""` everywhere else and from an
    /// older daemon. Spelled by `ChangeRiskLabel`, never classified here.
    var changeRisk = ""
    var isGoal: Bool { kind == "goal" }

    /// `blockedBy` as a list of ids, the store's own split.
    var dependencyIds: [String] { BoardCard.stages(blockedBy) }

    /// The ids of the dependencies that still name a card, in the stored
    /// order — what every write sends back. A deleted card's id stays in
    /// `blockedBy` (the store's rule) but is neither counted against the
    /// limit nor kept by the next edit, so ✕ never faces an id it cannot show.
    var linkedIds: [String] { dependencies.map(\.id) }

    /// What a card's **Add…** may offer as a card to wait on: the cards of
    /// `card`'s own folder, not `card` itself, not already listed, none in
    /// Done — and nothing once the list holds the store's eight
    /// (`board.MAX_BLOCKERS`, which would otherwise cut a ninth without a
    /// word). Pure; the store still refuses a loop, a self-wait and another
    /// project whatever a picker offers.
    static func dependencyChoices(for card: BoardCard,
                                  in cards: [BoardCard]) -> [BoardCard] {
        DependencyEditor.choices(root: card.root, selfId: card.id,
                                 listed: card.linkedIds, in: cards)
    }

    /// The store's own bound on one card's list (`board.MAX_BLOCKERS`).
    static let maxDependencies = 8

    /// Somebody still has to check this by hand.
    var needsManualCheck: Bool { !manualSteps.isEmpty }

    /// An assistant declared this card finished and no human has looked yet.
    /// On a daemon from before `reviewed_at` shipped, every agent-closed card
    /// reads as pending — the banner draws with a Reviewed press that fails
    /// into the card's refusal line. Accepted degradation, stated in the plan
    /// rather than papered over with a capability flag.
    var awaitsReview: Bool { isAgentClosed && reviewedAt == nil }

    /// Waiting its turn in this project's pipeline.
    var isQueued: Bool { queueState == "queued" }

    /// Where "Send back" returns a card whose run ended: Backlog with a plan,
    /// Prep without — the daemon's own bind-window expiry rule, pinned
    /// against `daemon_board.py` by `host/tests/test_needs_you_cards.py`.
    var sendBackColumn: BoardColumn { planPath.isEmpty ? .prep : .backlog }

    /// Whether Done arms before confirming: wherever the press could reach a
    /// live session.
    var doneArms: Bool { linkState == "live" }

    /// What a queued card says about its wait.
    ///
    /// **The daemon's sentence, verbatim, whenever it sent one.** Under the
    /// slot rule the wait has no single holder to name — the project is full,
    /// not one card in the way — and the count that explains it lives on the
    /// daemon, so composing the sentence here would be the panel guessing at
    /// arithmetic it cannot see. Publishing it also means the refusal a press
    /// answers with and this badge are the same words.
    ///
    /// The two plain strings below are the **older-daemon fallback** and
    /// nothing else: a daemon from before `queue_reason` shipped sends no
    /// sentence, and a bare promise is the only honest thing to draw when the
    /// arithmetic behind the wait is not on this side. It is a function
    /// rather than a view's private property so the preference order is a
    /// test.
    func queuedLine(autostart: Bool) -> String {
        let published = queueReason.trimmingCharacters(
            in: .whitespacesAndNewlines)
        if !published.isEmpty { return published }
        return autostart ? "Queued — Dark Army will start it"
                         : "Queued — press Start"
    }

    /// When this card's run stopped mattering, best available. Three stamps
    /// rather than one because none of them is always there: a card closed by
    /// its agent has `doneAt`, one whose session died has `sessionEndedAt`,
    /// and one that simply went quiet has neither — it falls back to when the
    /// card was written, which at least keeps the order stable instead of
    /// reshuffling the group on every frame.
    ///
    /// This is the **ordering** key and only that. Its `createdAt` fallback is
    /// a sort key, not a finish time — a card written two days ago and
    /// finished a minute ago would read as two days old. The **age** key is
    /// `knownFinishedAt`, which states nothing it was not told; do not merge
    /// the two back together.
    var finishedClock: Double { doneAt ?? sessionEndedAt ?? createdAt }

    /// When this run actually finished, in the daemon's own words — `nil`
    /// where it said nothing. The age key beside `finishedClock`'s ordering
    /// key: no `createdAt` fallback, because a shelf life measured off when
    /// the card was *written* would hide work that finished a minute ago.
    var knownFinishedAt: Double? { doneAt ?? sessionEndedAt }

    static func stages(_ raw: String) -> [String] {
        raw.split(separator: "\n")
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty }
    }

    /// Written by an assistant through Dark Army's channel rather than by hand.
    var isAgentAuthored: Bool { !author.isEmpty && author != "user" }
    var isDispatching: Bool { linkState == "dispatching" }
    /// Dark Army is preparing this card's own folder after a Start: the
    /// press was accepted, the terminal opens once the folder is ready, and
    /// until then the card is neither `dispatching` nor queued. The daemon
    /// publishes `worktree_note` off a Done card only while it prepares
    /// (`_worktree_note`), so a note outside Done is that state.
    var isPreparingFolder: Bool {
        !worktreeNote.isEmpty && column != BoardColumn.done.rawValue
    }
    /// Dark Army has a session on this card, or is about to. The set the pipeline
    /// band starts from before `runActive` splits it into working and over.
    var isInFlight: Bool { linkState == "live" || linkState == "dispatching" }
    var sessionEnded: Bool { linkState == "ended" }
    /// Dark Army will start this card by itself (queued, its folder being
    /// prepared, or starting), so an ended run on it is nothing to mark.
    var waitsToStart: Bool { isQueued || isPreparingFolder || isDispatching }
    /// No run holds this card: it never had a session, or the one it had
    /// `ended`. Start is offered on such a card. The daemon decides at the
    /// press: it refuses when the recorded session is live again or the card
    /// is a batch member.
    var runLinkFree: Bool { sessionId.isEmpty || linkState == "ended" }
    /// A refinement is underway (binding or bound). What draws "refining…" and
    /// withholds Refine.
    var isRefining: Bool { refineState == "dispatching" || refineState == "live" }
    /// The one line for a refinement underway, read by the board tile
    /// (`BoardCardView.liveState`) and the card window
    /// (`BoardCardSheet.statusSection`) so the two cannot drift. Two
    /// readings off the daemon's `refine_state` alone: `live` is a bound
    /// session waiting on the interview; anything else — `dispatching`, or
    /// `""` under the tile's optimistic press — is a session not yet seen.
    /// The phone's card screen spells both inline
    /// (`ios/BobPhone/CardDetailView.swift`); `test_card_window_refining_status.py`
    /// pins the three copies equal.
    static func refiningLine(state: String) -> String {
        state == "live"
            ? "refining — answer the interview in the terminal"
            : "refining — waiting for the session to appear"
    }
    /// `""` unless the daemon says a refinement is underway (`isRefining`):
    /// the card window's gate, snapshot only, no optimistic press.
    var refiningLine: String {
        isRefining ? Self.refiningLine(state: refineState) : ""
    }
    /// Closed by the assistant that was doing it, rather than dragged across by
    /// hand.
    var isAgentClosed: Bool { !closedBy.isEmpty }

    enum CodingKeys: String, CodingKey {
        case outcomeRevision = "outcome_revision"
        case outcomeStatus = "outcome_status"
        case id, project, root, title, summary, prompt, tool, author
        case column = "column_name"
        case sessionId = "session_id"
        case linkState = "link_state"
        case dispatchError = "dispatch_error"
        case createdAt = "created_at"
        case sessionEndedAt = "session_ended_at"
        case doneAt = "done_at"
        case model
        case effort
        case workflow
        case agentTrail = "agent_trail"
        case crew
        case leadFace = "lead_face"
        case promptTruncated = "prompt_truncated"
        case summaryTruncated = "summary_truncated"
        case closedBy = "closed_by"
        case closeNote = "close_note"
        case changeRequest = "change_request"
        case authorName = "author_name"
        case closedByName = "closed_by_name"
        case position
        case planPath = "plan_path"
        case planApproved = "plan_approved"
        case planApprovedAt = "plan_approved_at"
        case startWhenPlanned = "start_when_planned"
        case withPartner = "with_partner"
        case priority, area, kind, source
        case leadLabel = "lead_label"
        case mergeSpot = "merge_spot"
        case reportPath = "report_path"
        case reportVerdict = "report_verdict"
        case reportRecommendation = "report_recommendation"
        case isolation
        case worktreeBranch = "worktree_branch"
        case worktreeNote = "worktree_note"
        case worktreePrepare = "worktree_prepare"
        case mergeState = "merge_state"
        case mergeLine = "merge_line"
        case reviewVerdict = "review_verdict"
        case limitsStop = "limits_stop"
        case reviewRunning = "review_running"
        case mergeOffered = "merge_offered"
        case reviewMergeOffered = "review_merge_offered"
        case reviewMergeRunning = "review_merge_running"
        case reviewMergePhase = "review_merge_phase"
        case reviewMergePlace = "review_merge_place"
        case reviewSessionId = "review_session_id"
        case mergeFixRunning = "merge_fix_running"
        case mergeFixSessionId = "merge_fix_session_id"
        case revision
        case refineState = "refine_state"
        case refineSessionId = "refine_session_id"
        case queueState = "queue_state"
        case queuedAt = "queued_at"
        case queueRank = "queue_rank"
        case queueReason = "queue_reason"
        case queuePlace = "queue_place"
        case queueReady = "queue_ready"
        case queueWait = "queue_wait"
        case workActive = "work_active"
        case runActive = "run_active"
        case beingWorked = "being_worked"
        case manualSteps = "manual_steps"
        case decisionQuestion = "decision_question"
        case decisionAnswer = "decision_answer"
        case decisionDue = "decision_due"
        case decisionChoices = "decision_choices"
        case decisionUndelivered = "decision_undelivered"
        case decisionSendWord = "decision_send_word"
        case answerUnsent = "answer_unsent"
        case noWorkNote = "no_work_note"
        case noWorkDue = "no_work_due"
        case manualCheckPath = "manual_check_path"
        case manualCheckDue = "manual_check_due"
        case needsYou = "needs_you"
        case needsYouMark = "needs_you_mark"
        case needsYouLine = "needs_you_line"
        case startAskId = "start_ask_id"
        case startAskedAt = "start_asked_at"
        case parallelLimit = "parallel_limit"
        case reviewedAt = "reviewed_at"
        case donePreview = "done_preview"
        case attachments
        case threadCount = "thread_count"
        case runStepCount = "run_step_count"
        case messages
        case workRecord = "work_record"
        case issue
        case workRecordFull = "work_record_full"
        case runFigures = "run_figures"
        case runEstimate = "run_estimate"
        case reviewMergeEstimate = "review_merge_estimate"
        case runHealth = "run_health"
        case batch
        case batchRank = "batch_rank"
        case epicId = "epic_id"
        case epicRank = "epic_rank"
        case epicPinned = "epic_pinned"
        case blockedBy = "blocked_by"
        case dependencies, dependents
        case dependencyLine = "dependency_line"
        case dependentsLine = "dependents_line"
        case goalLine = "goal_line"
        case goalMark = "goal_mark"
        case goalMarkTone = "goal_mark_tone"
        case goalOn = "goal_on"
        case goalMerging = "goal_merging"
        case readiness
        case goalId = "goal_id"
        case accountLine = "account_line"
        case localLine = "local_line"
        case stepModel = "step_model"
        case changeRisk = "change_risk"
    }

    init(from decoder: Decoder) throws {
        try AreaWireFields.validate(decoder)
        let c = try decoder.container(keyedBy: CodingKeys.self)
        outcomeRevision = c.value(.outcomeRevision, 0)
        outcomeStatus = c.value(.outcomeStatus, "unaccepted")
        id = c.value(.id, "")
        project = c.value(.project, "")
        root = c.value(.root, "")
        title = c.value(.title, "")
        summary = c.value(.summary, "")
        prompt = c.value(.prompt, "")
        tool = c.value(.tool, "")
        model = c.value(.model, "")
        effort = c.value(.effort, "")
        column = c.value(.column, "backlog")
        sessionId = c.value(.sessionId, "")
        linkState = c.value(.linkState, "")
        dispatchError = c.value(.dispatchError, "")
        author = c.value(.author, "user")
        createdAt = c.value(.createdAt, 0)
        // Newline-separated in the store, so a plain string is what arrives.
        // Split here rather than at each view, or three call sites end up with
        // three ideas of what an empty list looks like.
        workflow = BoardCard.stages(c.value(.workflow, ""))
        agentTrail = BoardCard.stages(c.value(.agentTrail, ""))
        // Absent on every card with no crew, and on every frame an older
        // daemon sends — the tolerant helper, never `decode`.
        crew = c.value(.crew, [:])
        leadFace = c.value(.leadFace, "")
        promptTruncated = c.value(.promptTruncated, false)
        summaryTruncated = c.value(.summaryTruncated, false)
        // Through the tolerant helper, never `decode`: a daemon that has not
        // been restarted after a panel upgrade sends cards without these keys,
        // and Swift's synthesized `Decodable` throws on a missing key even
        // where the property has a default — one absent field would blank the
        // whole board.
        closedBy = c.value(.closedBy, "")
        closeNote = c.value(.closeNote, "")
        changeRequest = c.value(.changeRequest, "")
        authorName = c.value(.authorName, "")
        closedByName = c.value(.closedByName, "")
        position = c.value(.position, 0)
        // Three new fields on a daemon not yet restarted: the tolerant helper
        // with `""` defaults, never `decode` — Models.swift's documented trap.
        planPath = c.value(.planPath, "")
        planApproved = c.value(.planApproved, "")
        planApprovedAt = c.value(.planApprovedAt, 0)
        startWhenPlanned = c.value(.startWhenPlanned, "") == "1"
        withPartner = c.value(.withPartner, "") == "1"
        priority = c.value(.priority, "")
        area = c.value(.area, "")
        leadLabel = c.value(.leadLabel, "")
        source = c.value(.source, "")
        kind = c.value(.kind, "")
        reportPath = c.value(.reportPath, "")
        // An absent key — a daemon older than the column — decodes "".
        reportVerdict = c.value(.reportVerdict, "")
        reportRecommendation = c.value(.reportRecommendation, "")
        // Card isolation (`docs/card-worktrees.md`). Absent keys — an older
        // daemon, or a card with nothing to say — decode "".
        isolation = c.value(.isolation, "")
        worktreeBranch = c.value(.worktreeBranch, "")
        worktreeNote = c.value(.worktreeNote, "")
        worktreePrepare = c.maybe(.worktreePrepare)
        mergeState = c.value(.mergeState, "")
        mergeLine = c.value(.mergeLine, "")
        mergeSpot = c.maybe(.mergeSpot)
        reviewVerdict = c.value(.reviewVerdict, "")
        limitsStop = c.value(.limitsStop, "")
        reviewRunning = c.value(.reviewRunning, false)
        mergeOffered = c.value(.mergeOffered, false)
        reviewMergeOffered = c.value(.reviewMergeOffered, false)
        reviewMergeRunning = c.value(.reviewMergeRunning, false)
        reviewMergePhase = c.value(.reviewMergePhase, "")
        reviewMergePlace = c.value(.reviewMergePlace, 0)
        reviewSessionId = c.value(.reviewSessionId, "")
        mergeFixRunning = c.value(.mergeFixRunning, false)
        mergeFixSessionId = c.value(.mergeFixSessionId, "")
        revision = c.value(.revision, 0)
        refineState = c.value(.refineState, "")
        refineSessionId = c.value(.refineSessionId, "")
        // The queue pair, same trap, same answer. `queuedAt` is `maybe`
        // rather than a defaulted number because there is no zero time that
        // means "not queued" — nil is the state, and a 0 would sort the card
        // to the head of a queue it is not in.
        queueState = c.value(.queueState, "")
        queuedAt = c.maybe(.queuedAt)
        queueRank = c.maybe(.queueRank)
        // Same trap, same answer: `""` means the daemon predates the field,
        // and `queuedLine(autostart:)`'s plain fallback stands in for it.
        queueReason = c.value(.queueReason, "")
        queuePlace = c.maybe(.queuePlace)
        queueReady = c.maybe(.queueReady)
        queueWait = c.value(.queueWait, "")
        workActive = c.value(.workActive, true)
        // `maybe` with a fallback to the field just decoded, never
        // `value(.runActive, true)`: on a daemon that predates the split the
        // key is absent, and the old single answer is the only honest one —
        // a literal default would over- or under-fill RUN on every frame.
        runActive = c.maybe(.runActive) ?? workActive
        beingWorked = c.maybe(.beingWorked)
        // Same trap, same answer: a daemon not yet restarted after this
        // shipped sends cards with no `manual_steps` key at all, and Swift's
        // synthesized `Decodable` would throw on the absence even though the
        // property has a default — one missing field must never blank the board.
        manualSteps = c.value(.manualSteps, "")
        // Every key tolerant: an older daemon sends none of the three and
        // the card simply has no decision.
        decisionQuestion = c.value(.decisionQuestion, "")
        decisionAnswer = c.value(.decisionAnswer, "")
        decisionDue = !decisionQuestion.isEmpty && decisionAnswer.isEmpty
            && (c.maybe(.decisionDue) ?? true)
        decisionChoices = (c.maybe(.decisionChoices) as DecisionChoices?)?.readable
        decisionUndelivered = c.value(.decisionUndelivered, "")
        decisionSendWord = c.value(.decisionSendWord, "Send again")
        answerUnsent = c.value(.answerUnsent, false)
        noWorkNote = c.value(.noWorkNote, "")
        noWorkDue = !noWorkNote.isEmpty && column == "prep"
            && (c.maybe(.noWorkDue) ?? true)
        manualCheckPath = c.value(.manualCheckPath, "")
        needsYou = c.value(.needsYou, false)
        needsYouMark = c.value(.needsYouMark, "")
        needsYouLine = c.value(.needsYouLine, "")
        startAskId = c.value(.startAskId, "")
        startAskedAt = c.value(.startAskedAt, 0)
        // `maybe` with a sibling-shaped fallback, `runActive`'s documented
        // pattern: an absent key means a daemon from before the badge learned
        // to wait its turn, and `true` there reproduces today's always-show
        // behaviour exactly — a half-upgraded machine never hides a check it
        // should be showing. The steps term is folded in so the invariant
        // "non-empty steps *is* the flag, a badge with nothing behind it
        // cannot exist" survives any wire value.
        manualCheckDue = !manualSteps.isEmpty && (c.maybe(.manualCheckDue) ?? true)
        // Tolerant, and defaulting to the sentinel rather than to 1: absent
        // must be distinguishable from a real limit of 1, because it is what
        // sends the band to the board-level scalar instead.
        parallelLimit = max(0, c.value(.parallelLimit, 0))
        // `maybe`, never `decode`, and never a defaulted number: nil is the
        // "not yet reviewed" state itself, and a daemon from before this
        // shipped sends cards with no key at all — one absent field must
        // never blank the board (Models.swift's documented trap).
        reviewedAt = c.maybe(.reviewedAt)
        donePreview = c.value(.donePreview, false)
        sessionEndedAt = c.maybe(.sessionEndedAt)
        doneAt = c.maybe(.doneAt)
        // Newline-separated in the store, `workflow`'s shape. The tolerant
        // helper with `""` so a daemon not yet restarted after this shipped
        // cannot blank the board.
        attachments = BoardCard.stages(c.value(.attachments, ""))
        threadCount = c.value(.threadCount, 0)
        runStepCount = c.value(.runStepCount, 0)
        messages = c.value(.messages, [])
        // `maybe`, deliberately, and the comment is the design: an absent key
        // must decode to **nil**, not to an empty record. A daemon that
        // predates this sends nothing; a card nobody has run sends nothing;
        // both mean "there is no record", and a zero-filled value would draw
        // as a run that changed nothing.
        workRecord = c.maybe(.workRecord)
        issue = c.maybe(.issue)
        workRecordFull = c.maybe(.workRecordFull)
        runFigures = c.maybe(.runFigures)
        runEstimate = c.maybe(.runEstimate)
        reviewMergeEstimate = c.maybe(.reviewMergeEstimate)
        runHealth = c.maybe(.runHealth)
        // `maybe`, never `decode`: absent is no batch, and a malformed value
        // (`"batch": 3`) is nil rather than a thrown frame.
        batch = c.maybe(.batch)
        batchRank = c.value(.batchRank, "")
        epicId = c.value(.epicId, "")
        epicRank = c.value(.epicRank, "")
        epicPinned = c.value(.epicPinned, "")
        // The dependency five, each through the tolerant helper with an
        // empty default: an older daemon sends none of them, and a card with
        // no links sends none of the four derived ones either.
        blockedBy = c.value(.blockedBy, "")
        dependencies = c.value(.dependencies, [])
        dependents = c.value(.dependents, [])
        dependencyLine = c.value(.dependencyLine, "")
        dependentsLine = c.value(.dependentsLine, "")
        goalLine = c.value(.goalLine, "")
        goalMark = c.value(.goalMark, "")
        goalMarkTone = c.value(.goalMarkTone, "")
        goalOn = c.value(.goalOn, false)
        goalMerging = c.value(.goalMerging, false)
        readiness = c.maybe(.readiness)
        goalId = c.value(.goalId, "")
        accountLine = c.value(.accountLine, "")
        localLine = c.value(.localLine, "")
        stepModel = c.value(.stepModel, "")
        changeRisk = c.value(.changeRisk, "")
    }

    init() {}
}

/// A card's place in a batch-implement session, as the daemon published it:
/// `rank` of `size`, `state` `working` or `waiting`. Tolerant on every key,
/// and a mark with no usable rank is no mark at all.
struct BatchMark: Decodable, Equatable {
    var rank = 0
    var size = 0
    var state = ""

    enum CodingKeys: String, CodingKey { case rank, size, state }

    init(rank: Int, size: Int, state: String) {
        self.rank = rank
        self.size = size
        self.state = state
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        rank = c.value(.rank, 0)
        size = c.value(.size, 0)
        state = c.value(.state, "")
        guard rank > 0, !state.isEmpty else {
            throw DecodingError.dataCorrupted(.init(
                codingPath: decoder.codingPath,
                debugDescription: "a batch mark needs a rank and a state"))
        }
        size = max(size, rank)
    }
}

/// One card another waits on, as the daemon resolved it for this frame.
/// `met` is the daemon's word — Done, or finished and waiting only on a
/// manual check — and is never re-derived from `column` here.
struct CardDependency: Decodable, Identifiable, Equatable {
    var id = ""
    var title = ""
    var column = ""
    var met = false
    /// The daemon's word for this row (`done`, `check pending`,
    /// `merge pending`, `not yet`); `""` from an older daemon.
    var word = ""

    enum CodingKeys: String, CodingKey {
        case id, title, met
        case word
        case column = "column_name"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        title = c.value(.title, "")
        column = c.value(.column, "")
        met = c.value(.met, false)
        word = c.value(.word, "")
    }

    init(id: String = "", title: String = "", column: String = "",
         met: Bool = false, word: String = "") {
        self.id = id
        self.title = title
        self.column = column
        self.met = met
        self.word = word
    }
}

/// A card named by another — the "Unblocks" list. Id and title only.
struct CardLink: Decodable, Identifiable, Equatable {
    var id = ""
    var title = ""

    enum CodingKeys: String, CodingKey { case id, title }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        title = c.value(.title, "")
    }

    init(id: String = "", title: String = "") {
        self.id = id
        self.title = title
    }
}


/// How a card's run is going, as the daemon publishes it under
/// `run_health` (`run_health.py`): the size class against the project's own
/// finished runs, what the session asked and was refused, how full its
/// context is, and the attempt / return / fix-round counts off the store's
/// ledgers. Every figure is the daemon's; `RunHealthLine` spells them and
/// neither client re-derives one.
///
/// Every field decodes through `value` / `maybe` with a default, and the
/// struct holds no non-optional sub-object, so a ragged object from a newer
/// or older daemon still decodes. `turns`, `tokensK`, `ctxPct` and
/// `fixRounds` are **optionals**, not zeros: the daemon omits each where it
/// is unknown, and a zero there would say something it never said.
struct RunHealth: Decodable, Equatable {
    /// `"typical"`, `"large"`, `"worrying"`, or `""` where the run could not
    /// be sized. The line's first word.
    var sizeClass = ""
    /// `"project"` when judged against this project's own finished runs,
    /// `"default"` before it has enough of them.
    var basis = ""
    var turns: Int?
    var tokensK: Int?
    var ctxPct: Int?
    var asks = 0
    var refusals = 0
    var attempts = 0
    var returns = 0
    var fixRounds: Int?
    /// Failed tool calls (quantised) and their most common kind, a closed key
    /// `RunHealthLine.failureWord` spells; absent where not counted.
    var failedCalls: Int?
    var failedKind = ""
    /// The effort the running session itself reported (`stats.effort`), `""`
    /// where unknown or from an older daemon — drawn verbatim, never derived.
    var effort = ""
    /// The daemon's amber bit. Never the only signal: the word comes first.
    var attention = false
    /// Whether the reading came off a live row on this frame rather than
    /// the daemon's frozen record of a finished run.
    var live = false

    enum CodingKeys: String, CodingKey {
        case sizeClass = "class"
        case basis, turns, asks, refusals, attempts, returns, attention, live, effort
        case tokensK = "tokens_k"
        case ctxPct = "ctx_pct"
        case fixRounds = "fix_rounds"
        case failedCalls = "failed_calls"
        case failedKind = "failed_kind"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sizeClass = c.value(.sizeClass, "")
        basis = c.value(.basis, "")
        turns = c.maybe(.turns)
        tokensK = c.maybe(.tokensK)
        ctxPct = c.maybe(.ctxPct)
        asks = c.value(.asks, 0)
        refusals = c.value(.refusals, 0)
        attempts = c.value(.attempts, 0)
        returns = c.value(.returns, 0)
        fixRounds = c.maybe(.fixRounds)
        failedCalls = c.maybe(.failedCalls)
        failedKind = c.value(.failedKind, "")
        effort = c.value(.effort, "")
        attention = c.value(.attention, false)
        live = c.value(.live, false)
    }

    init() {}
}

/// The daemon's reading of a card's folder preparation — one of its steps
/// running, or the step it stopped at. **`line` is drawn verbatim** and `retry`
/// is the only thing that shows Retry: no client derives a step, a count or
/// the button's visibility. The one client-side rule is `PrepareClock`, which
/// appends the setup step's running time from the daemon's fixed
/// `step_started_at`; absent, wrong-typed or zero draws `line` alone. Every
/// field is tolerant: one absent key never blanks the card.
struct WorktreePrepare: Decodable, Equatable {
    /// `"running"` or `"failed"`; `""` where unknown.
    var state = ""
    var step = 0
    var steps = 0
    var label = ""
    var line = ""
    /// Whether the daemon offers Retry (a failed single-card preparation).
    var retry = false
    /// The press's own terminal choice, handed back on Retry.
    var ownTerminal = false
    /// The whole-second epoch instant a running `setup` step began, fixed for
    /// the step; 0 where absent or damaged (an older Mac).
    var stepStartedAt: Double = 0

    var failed: Bool { state == "failed" }

    enum CodingKeys: String, CodingKey {
        case state, step, steps, label, line, retry
        case ownTerminal = "own_terminal"
        case stepStartedAt = "step_started_at"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        state = c.value(.state, "")
        step = c.value(.step, 0)
        steps = c.value(.steps, 0)
        label = c.value(.label, "")
        line = c.value(.line, "")
        retry = c.value(.retry, false)
        ownTerminal = c.value(.ownTerminal, false)
        stepStartedAt = c.value(.stepStartedAt, 0.0)
    }

    init() {}
}

/// The one client-side rule over a preparation's `line`: the setup step's
/// running time, aged from the daemon's fixed `step_started_at`. Byte-pinned
/// between the Mac's `BoardModels.swift` and the phone's `Models.swift`
/// (`test_prepare_clock.py`); Foundation only.
enum PrepareClock {
    /// Whole seconds from `startedAt` to `now`, never negative; nil when
    /// there is no usable instant (absent, zero, negative, not finite).
    static func elapsed(startedAt: Double, now: Double) -> Int? {
        guard startedAt.isFinite, startedAt > 0, now.isFinite else { return nil }
        // Clamped before `Int(_:)`, which traps on a value out of its range:
        // a damaged instant must draw a wrong time, never crash the client.
        return Int(min(max(0, now - startedAt), 1e9))
    }

    /// "42s", "3m 07s", "1h 02m".
    static func words(_ seconds: Int) -> String {
        let s = max(0, seconds)
        if s < 60 { return "\(s)s" }
        if s < 3600 { return "\(s / 60)m " + String(format: "%02d", s % 60) + "s" }
        return "\(s / 3600)h " + String(format: "%02d", (s % 3600) / 60) + "m"
    }

    /// The daemon's line plus " · " and the words while `running` with a
    /// usable instant; the line unchanged otherwise.
    static func line(_ base: String, running: Bool, startedAt: Double,
                     now: Double) -> String {
        guard running, let s = elapsed(startedAt: startedAt, now: now) else {
            return base
        }
        return base + " · " + words(s)
    }
}


/// The board as one payload: the cards, the per-column counts, and whether Dark Army
/// is allowed to start anything.
///
/// **No version markers.** The daemon publishes fourteen `*_supported` /
/// `*_writable` flags for the phone, which can meet an older Mac; the panel
/// ships in the same bundle as its daemon and never can, so it decodes none
/// of them (20 Sep 2026). `dispatchEnabled`, `ownTerminalEnabled` and
/// `autostartEnabled` are live preferences, not markers, and stay.
/// One epic (`docs/epics.md`): a named group of cards in one project. Every
/// key through `c.value`, so a missing `title` still decodes.
struct BoardEpic: Decodable, Equatable, Identifiable {
    var id = ""
    var root = ""
    var project = ""
    var title = ""
    /// `daemon` or `person`.
    var madeBy = ""

    enum CodingKeys: String, CodingKey {
        case id, root, project, title
        case madeBy = "made_by"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        root = c.value(.root, "")
        project = c.value(.project, "")
        title = c.value(.title, "")
        madeBy = c.value(.madeBy, "")
    }

    /// Decodes an element without ever throwing, so one malformed epic is
    /// dropped and the rest survive.
    struct Box: Decodable {
        var epic: BoardEpic?
        init(from decoder: Decoder) throws {
            epic = try? BoardEpic(from: decoder)
            if epic?.id.isEmpty == true { epic = nil }
        }
    }
}

/// What the last epic regroup did, for Settings' status line.
struct EpicRegroupStatus: Decodable, Equatable {
    var running = false
    var lastAt: Double = 0
    var note = ""
    var enabled = true

    static let none = EpicRegroupStatus()

    enum CodingKeys: String, CodingKey {
        case running, note, enabled
        case lastAt = "last_at"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        running = c.value(.running, false)
        lastAt = c.value(.lastAt, 0)
        note = c.value(.note, "")
        enabled = c.value(.enabled, true)
    }

    /// The Settings line: "Regrouping now…", "Last regrouped <when> — <note>"
    /// or "Not regrouped yet". `when` formats the stamp, so the line is a
    /// pure function a test can pin.
    static func line(_ status: EpicRegroupStatus,
                     when: (Double) -> String = EpicRegroupStatus.absolute) -> String {
        if status.running { return "Regrouping now…" }
        if status.lastAt <= 0 { return "Not regrouped yet" }
        let stamp = when(status.lastAt)
        return status.note.isEmpty
            ? "Last regrouped \(stamp)"
            : "Last regrouped \(stamp) — \(status.note)"
    }

    static func absolute(_ at: Double) -> String {
        let f = DateFormatter()
        f.dateStyle = .medium
        f.timeStyle = .short
        return f.string(from: Date(timeIntervalSince1970: at))
    }
}

/// One project's finished cards (`board.done_scopes`): what a per-project
/// Clear Done confirms against. `live` and `retired` are how many of them
/// Live draws or has retired.
struct DoneScope: Decodable, Equatable, Identifiable {
    var root = ""
    var project = ""
    var count = 0
    var token = ""
    var live = 0
    var retired = 0
    var id: String { root }

    enum CodingKeys: String, CodingKey {
        case root, project, count, token, live, retired
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        root = c.value(.root, "")
        project = c.value(.project, "")
        count = max(0, c.value(.count, 0))
        token = c.value(.token, "")
        live = max(0, c.value(.live, 0))
        retired = max(0, c.value(.retired, 0))
    }

    /// A blank root or a token that is not a digest is dropped, so the clear
    /// is absent rather than count-only.
    struct Box: Decodable {
        var scope: DoneScope?
        init(from decoder: Decoder) throws {
            scope = try? DoneScope(from: decoder)
            if let s = scope, s.root.isEmpty || s.token.count != 64
                || !s.token.allSatisfy({ "0123456789abcdef".contains($0) }) {
                scope = nil
            }
        }
    }
}

struct Board: Decodable, Equatable {
    var generatedAt: Double = 0
    var cards: [BoardCard] = []
    /// The `?cards=delta` marker: this board's `cards` holds only the cards
    /// that moved, and `cardOrder` names every card in the daemon's order.
    /// `DaemonClient.apply` merges it into the board it holds
    /// (`BoardCardDelta.merge`) and clears both before anything downstream
    /// reads the board, so no view ever sees a delta. False from a daemon
    /// that sends whole boards, and the merge never runs.
    var cardsDelta = false
    var cardOrder: [String] = []
    /// The project's epics (`docs/epics.md`), decoded element by element so
    /// one bad epic never blanks the rest, and what the last regroup did.
    var epics: [BoardEpic] = []
    var epicRegroup = EpicRegroupStatus()
    /// Whether this daemon takes `board_start_epic`; false from an older one.
    var startEpicSupported = false
    /// The daemon takes a plan approval (`plan_approval_supported`).
    var planApprovalSupported = false
    /// Whether this daemon knows the `with_partner` card column
    /// (`partner_supported`). Absent from an older daemon, which decodes
    /// false, so the *Run with a partner* switch is drawn absent rather than
    /// present and refused.
    var partnerSupported = false
    /// The Queue column's heading figures, one per project, and the marker
    /// that this daemon publishes places at all.
    var queueLines: [QueueLine] = []
    var queueColumnSupported = false
    var counts: [String: Int] = [:]
    /// `counts` over the projects with an open window only (`open_counts`).
    /// Nil when absent; empty means "no window is open — count everything".
    var openCounts: [String: Int]? = nil
    /// Exact store-wide Done membership. Empty from an older daemon, which
    /// keeps the destructive control hidden instead of degrading to count-only
    /// protection.
    var doneClearToken = ""
    /// What a *held* copy of the Done column can go stale against:
    /// membership, any revised column, and a review. Beside
    /// `doneClearToken` and never a substitute for it — `clear_done`
    /// compares membership and only membership, and passing this to it
    /// would refuse every Clear Done after any finished card was edited.
    /// Empty from an older daemon, which simply never asks for a refetch.
    var doneViewToken = ""
    /// Per enrolled project; empty from an older daemon, which keeps the
    /// per-project clear hidden.
    var doneScopes: [DoneScope] = []
    /// How many of all Done cards Live draws, scoped or not. Nil from an
    /// older daemon, and the confirmation then says nothing about Live.
    var doneLive: Int? = nil
    /// Whether Start may be drawn *at all*. Absent rather than disabled when
    /// this is false — the rule the wrap-up button already follows: a
    /// button that is present and inert is a promise the app cannot keep.
    var dispatchEnabled = false
    /// Whether the next Start opens Dark Army's own terminal. Live fact from
    /// the snapshot, not the ⋯ menu: START HERE is drawn only while this is
    /// off, so the two buttons cannot do the same thing.
    var ownTerminalEnabled = false
    /// Where the next Start opens its terminal — "editor", "own" or
    /// "terminal" — as the daemon resolved it. Empty is an older daemon.
    var launcher = ""
    var available = false
    /// The assistants Dark Army can actually start, in the daemon's own words.
    var tools: [String] = []
    var installed: [String: Bool] = [:]
    func isInstalled(_ tool: String) -> Bool { installed[tool] ?? true }
    /// Settings → Pipeline → Default assistant: the composer's starting
    /// pick. An older daemon omits it and the composer opens on Claude.
    var defaultTool = "claude"
    /// Whether this daemon composes each card's `source` (`card_source_supported`):
    /// the Added-by section of the board's Filter is drawn only where it does.
    var cardSourceSupported = false
    /// And which models each of them may be run on — the daemon's own
    /// `dispatch.MODELS`, published rather than duplicated here so the panel
    /// re-derives nothing. Empty from an older daemon, which is exactly the
    /// gate every model chooser keys off: absent, never blank.
    var models: [String: [String]] = [:]
    /// The effort levels per assistant and model — the daemon's own
    /// `dispatch.effort_catalogue()`: `{tool: {"": [...], "<model>": [...]}}`,
    /// where `""` is the assistant's own default model. Empty from an older
    /// daemon, which is the gate every effort chooser keys off.
    var efforts: [String: [String: [String]]] = [:]
    /// The local choices (`local:<tag>`) already inside `models["claude"]`,
    /// named apart so the pickers can tell them from the shipped ones, and
    /// the one caveat sentence drawn under a picker holding one
    /// (`docs/local-model.md`). Both empty from an older daemon.
    var localModels: [String] = []
    var localNote = ""
    /// The model router's choices (`router:<name>`, already inside
    /// `models["claude"]`) and the caveat drawn under them
    /// (`docs/local-model.md`, *The model router*). Both empty from an older
    /// daemon, and while the router is switched off.
    var routerModels: [String] = []
    var routerNote = ""

    /// The effort levels on offer for one assistant on one model: the model's
    /// own entry, else the assistant's `""` entry, else nothing — in which
    /// case the chooser is *absent* rather than empty.
    static func effortOptions(efforts: [String: [String: [String]]],
                              tool: String, model: String) -> [String] {
        efforts[tool]?[model] ?? efforts[tool]?[""] ?? []
    }

    /// The models on offer for one assistant, and the whole of the panel's
    /// model logic. Empty for `""` (no assistant chosen), for a tool the
    /// daemon ships no catalogue for, and for an older daemon that sends none
    /// — in all three cases the chooser is *absent* rather than empty.
    static func modelOptions(models: [String: [String]], tool: String) -> [String] {
        models[tool] ?? []
    }

    /// Presentation only; selection and dispatch keep the daemon's raw id.
    static func modelLabel(_ model: String) -> String {
        if model.hasPrefix("local:"), model.count > 6 {
            return "Local \u{00B7} " + model.dropFirst(6)
        }
        if model.hasPrefix("router:"), model.count > 7 {
            return "Router \u{00B7} " + model.dropFirst(7)
        }
        return model == "gpt-6-astra" ? "Astra 6" : model
    }

    /// Whether a model id names a local choice the daemon listed.
    func isLocal(_ model: String) -> Bool { localModels.contains(model) }

    /// Whether a model id names a model router choice the daemon listed.
    func isRouter(_ model: String) -> Bool { routerModels.contains(model) }

    /// Every open project (an enrolled folder with a live session) as name + folder, which is the same list the
    /// dispatch guard checks a card's root against. Offered rather than typed:
    /// a folder Dark Army does not recognise is refused at the moment somebody
    /// presses Start, which is the worst place to learn it was wrong.
    var projects: [BoardProject] = []
    /// The enrolled projects not on the strip: what its + offers
    /// (`addable_projects`). Absent from an older daemon, so no + menu.
    var addableProjects: [BoardProject] = []
    /// The projects whose automatic starts are paused because their merges
    /// kept stopping (`merge_trips`, the daemon's `merge_trip.py`), one per
    /// paused project, oldest first. Empty from an older daemon. Drawn
    /// verbatim: the panel counts nothing itself.
    var mergeTrips: [MergeTrip] = []
    /// The live speed-up, composed once by the daemon (`speed_up`,
    /// `speed_up.py`'s `wire`) and drawn verbatim: its `line` and a Stop.
    /// Empty from an older daemon and whenever none is on.
    var speedUp: [SpeedUp] = []
    /// A version marker: this daemon carries `board_speed_up_stop`. Absent
    /// from an older one, so Stop is drawn absent rather than inert.
    var speedUpStopWritable = false
    /// Quiet time, composed by the daemon, and whether it takes the presses.
    var quietTime = QuietTime()
    var quietTimeWritable = false
    /// Whether Dark Army will start the head of a project's queue by itself. Drives
    /// a queued card's *wording*, not a button: "Dark Army will start it when the
    /// files are free" against "press Start when the files are free".
    ///
    /// Defaults **false**, which is the conservative direction and the point
    /// of decoding it tolerantly: a daemon that predates this field promises
    /// nothing, and a card must never promise an action Dark Army will not take.
    var autostartEnabled = false
    /// How many agents may work at once in one project — the daemon's own
    /// clamped number, which is what the Pipeline readout draws as the
    /// denominator of "RUN 2/3".
    ///
    /// Defaults to **1** and is floored at 1 on decode. Both matter: an older
    /// daemon sends no key at all, and a zero — from a hand-edited
    /// preferences file that somehow reached the wire — would render "RUN
    /// 2/0", a readout stating a rule nothing obeys.
    var parallelLimit = 1
    /// Which projects have said otherwise: canonical project root → the
    /// number that project runs on. **Tick-state only** — what a project
    /// actually runs on arrives already resolved on each card, and this map
    /// is never a denominator. `[:]` on a daemon that predates the field.
    var parallelOverrides: [String: Int] = [:]
    /// What the pickers offer when the daemon publishes no list.
    static let fallbackParallelChoices = [1, 2, 3, 4]
    /// The numbers the "agents at once" pickers offer, the daemon's list.
    var parallelChoices = Board.fallbackParallelChoices
    /// The projects whose card isolation is switched off: canonical root →
    /// `false`. **Tick-state only** — each card carries its own project's
    /// resolved `isolation`. `[:]` on a daemon that predates the field.
    var isolationOverrides: [String: Bool] = [:]
    /// The Deploy group (`board.deploy`, docs/deploy.md): what is merged
    /// but not yet on each project's remote. Absent from an older daemon,
    /// so no group is drawn.
    var deploy = DeployGroup()
    /// The Live group (`board.live`, docs/deploy.md *Live*): deployed cards
    /// for a week, and which cards Done's rows leave out. Absent from an
    /// older daemon, so no group is drawn and Done is unchanged.
    var live = LiveGroup()

    /// Only the published flag determines membership. Newest finishes first.
    func needsYouCards() -> [BoardCard] {
        cards.filter(\.needsYou).sorted { a, b in
            a.finishedClock == b.finishedClock
                ? a.id < b.id : a.finishedClock > b.finishedClock
        }
    }

    /// This project's queue, in the order the daemon's drain obeys: the
    /// published `queue_place`, and from a daemon without it the coalesced
    /// key (`queueRank ?? queuedAt ?? 0`, then id).
    func queued(in project: String) -> [BoardCard] {
        cards.filter { $0.isQueued && $0.project == project }
            .sorted { a, b in
                if let p = a.queuePlace, let q = b.queuePlace, p != q { return p < q }
                let x = a.queueRank ?? a.queuedAt ?? 0
                let y = b.queueRank ?? b.queuedAt ?? 0
                return x == y ? a.id < b.id : x < y
            }
    }

    /// The cards this project has in flight right now — the same two link
    /// states the daemon's gate starts from, so the RUN heading and the gate
    /// are reading one list rather than two kept in step.
    ///
    /// The narrowing rules — a card in Done holds nothing, a `live` card whose
    /// session the daemon can no longer hear holds nothing — are facts about
    /// the fleet, not about the card, so they are not re-derived here: they
    /// arrive already decided as `runActive`, and a second opinion computed
    /// in the panel is the two-surfaces-disagree failure in its purest form.
    /// `runActive`, not `workActive`: a card flagged for a hand-check stops
    /// holding its files, but while its assistant is still working it belongs
    /// in RUN — the gate's answer filed every flagged live card under done.
    func running(in project: String) -> [BoardCard] {
        cards.filter { $0.project == project && $0.isInFlight && $0.runActive }
    }

    /// This project's Backlog, in the snapshot's own order — which is the
    /// store's `CARD_ORDER_SQL`: `column_name`, then
    /// `CAST(priority AS INTEGER) DESC`, then `position`, then `created_at`.
    /// So it is the order the board itself draws — most important first — and
    /// the order one press would walk.
    ///
    /// Deliberately the whole column: which of these cards will actually
    /// start is the daemon's judgment (the plan gate, `dispatch.guard`, the
    /// slot rule), and a filter here would be a second copy of it that
    /// drifts. The press reports what happened to each one.
    func backlog(in project: String) -> [BoardCard] {
        cards.filter { $0.project == project && $0.column == "backlog" }
    }

    func cards(in column: String) -> [BoardCard] {
        cards.filter { $0.column == column }
    }

    /// The card this session is bound to — the fleet→board mirror of
    /// `Snapshot.row(session:)`, resolved against the daemon's own bookkeeping
    /// (`session_id` / `refine_session_id`) and never a second notion computed
    /// here.
    ///
    /// The card being **executed** outranks the card being **refined**: the
    /// work a session is doing is a stronger answer to "which card is this?"
    /// than the plan a session is writing *for* a card, and `dispatch.py`'s
    /// one-session-per-card bound makes at most one of each exist anyway.
    ///
    /// An empty id resolves to nothing rather than to the first unbound card —
    /// `board.py`'s `by_session()` guard, for the same reason: `sessionId`
    /// defaults to `""` on every card nobody has started.
    ///
    /// **The refine rung is gated on `isRefining`, and that gate is the whole
    /// point of the rung.** `refine_session_id` is not a live link — it is an
    /// *audit trail*. `BoardStore.attach_plan` clears `refine_state` and
    /// deliberately leaves `refine_session_id` standing, so the session that
    /// wrote a plan keeps that field for the life of the card, long after the
    /// card has moved to Backlog and been dispatched to somebody else. Reading
    /// it ungated makes a `/buildidea` session claim a card another agent is now
    /// working, for ever. Every other reader here already gates on
    /// `refineState` (`Board.refiningAgent`, `BoardCardSheet`,
    /// `PipelineBand`); this one is the outlier, not the precedent.
    /// The small line over a goal pilot's row in the agents list: which of
    /// the goal's own cards (`goalId`) is running now, else which comes
    /// next, and how many are done — so a person sees what the autopilot is
    /// working on without opening the board. `""` for a card that is not a
    /// goal. The board's own order (`CARD_ORDER_SQL`) picks "next".
    func pilotLine(goal: BoardCard) -> String {
        guard goal.isGoal, !goal.id.isEmpty else { return "" }
        let children = cards.filter { $0.goalId == goal.id && $0.id != goal.id }
        func short(_ title: String) -> String {
            title.trimmingCharacters(in: .whitespacesAndNewlines)
        }
        let running = children.filter { $0.column == "in_progress" }
        let done = children.filter { $0.column == "done" }.count
        var parts = ["autopilot"]
        if let first = running.first {
            let more = running.count > 1 ? " +\(running.count - 1)" : ""
            parts.append("running: " + short(first.title) + more)
        } else if let next = children.first(where: { $0.column == "backlog" || $0.column == "prep" }) {
            parts.append("next: " + short(next.title))
        } else if children.isEmpty {
            parts.append("planning")
        }
        if !children.isEmpty { parts.append("\(done) of \(children.count) done") }
        return parts.joined(separator: " · ")
    }

    func card(forSession id: String) -> BoardCard? {
        guard !id.isEmpty else { return nil }
        return cards.first { $0.sessionId == id }
            ?? cards.first { $0.isRefining && $0.refineSessionId == id }
    }

    /// Every session's card in one pass — what `card(forSession:)` answers
    /// one id at a time, with the same rule: the card whose own `sessionId`
    /// it is, else a card being refined by that session. Built once per
    /// pass over the process table (`SessionCardCache`) instead of two
    /// linear scans per row.
    func cardsBySession() -> [String: BoardCard] {
        var out: [String: BoardCard] = [:]
        for card in cards where !card.sessionId.isEmpty && out[card.sessionId] == nil {
            out[card.sessionId] = card
        }
        for card in cards where card.isRefining && !card.refineSessionId.isEmpty
            && out[card.refineSessionId] == nil {
            out[card.refineSessionId] = card
        }
        return out
    }

    /// The session's own card with a manual check due, for the Unchecked
    /// caption: its own `sessionId` (never the refinement rung), steps written,
    /// `manualCheckDue`. One rule, `WorkReport.flagged`, on both clients.
    func manualCheckCard(forSession id: String) -> BoardCard? {
        cards.first {
            WorkReport.flagged(cardSession: $0.sessionId, due: $0.manualCheckDue,
                               steps: $0.manualSteps, session: id)
        }
    }

    /// Cards not started: Prep + Backlog, the same sum the menu bar's to-do
    /// figure makes. `backlog` is the store's name; `ready` is the
    /// one-generation alias so an older daemon does not blank the badge, and
    /// `prep` is simply absent from one.
    var todo: Int {
        (counts["backlog"] ?? counts["ready"] ?? 0) + (counts["prep"] ?? 0)
    }

    /// Store-wide, unlike the bounded Done preview in `cards`.
    var doneCount: Int { max(0, counts["done"] ?? 0) }
    /// Done's count less the cards that moved on to Live — what the Done
    /// heading and the dashboard say. `doneCount` stays the store's whole
    /// Done, the scope Clear Done confirms against.
    var doneShownCount: Int { max(0, doneCount - live.doneRecorded) }

    var hasSafeDoneClearToken: Bool {
        doneClearToken.count == 64
            && doneClearToken.allSatisfy { "0123456789abcdef".contains($0) }
    }

    /// The board is empty only when every canonical store count is zero. Done
    /// previews can be absent because they are old or filtered out.
    var isStoreEmpty: Bool {
        ["prep", "backlog", "in_progress", "done"].allSatisfy {
            max(0, counts[$0] ?? 0) == 0
        }
    }

    /// Every project that has a card, plus every project with an open window —
    /// the union, so a project you could file work against shows up in the
    /// filter before the first card exists in it.
    var projectNames: [String] {
        var seen: [String] = []
        for card in cards where !seen.contains(card.project) {
            seen.append(card.project)
        }
        for project in projects where !seen.contains(project.name) {
            seen.append(project.name)
        }
        return seen.sorted { a, b in
            if a.isEmpty != b.isEmpty { return !a.isEmpty }
            return a.localizedCaseInsensitiveCompare(b) == .orderedAscending
        }
    }

    /// The folder behind each strip name, for the chip's ×: the first root
    /// the daemon's `projects` gives that name.
    var openProjectRoots: [String: String] {
        var out: [String: String] = [:]
        for project in projects where !project.name.isEmpty && !project.root.isEmpty
            && out[project.name] == nil {
            out[project.name] = project.root
        }
        return out
    }

    /// The project switches' names: the projects the person added with +
    /// or a live session works in, minus the ones they removed with × (the
    /// daemon's `projects`), unique, non-empty, sorted.
    /// A project whose window closed drops off the strip even while its cards
    /// stay on the board under ALL; a stale tick is still drawn by
    /// `projectFilterItems`, so it can be cleared.
    var openProjectNames: [String] {
        var seen: [String] = []
        for project in projects where !project.name.isEmpty
            && !seen.contains(project.name) {
            seen.append(project.name)
        }
        return seen.sorted {
            $0.localizedCaseInsensitiveCompare($1) == .orderedAscending
        }
    }

    enum CodingKeys: String, CodingKey {
        case cards, counts, available, tools, installed, models, efforts, projects
        case localModels = "local_models"
        case localNote = "local_note"
        case routerModels = "router_models"
        case routerNote = "router_note"
        case defaultTool = "default_tool"
        case cardSourceSupported = "card_source_supported"
        case openCounts = "open_counts"
        case addableProjects = "addable_projects"
        case mergeTrips = "merge_trips"
        case speedUp = "speed_up"
        case speedUpStopWritable = "speed_up_stop_writable"
        case quietTime = "quiet_time"
        case quietTimeWritable = "quiet_time_writable"
        case doneClearToken = "done_clear_token"
        case doneViewToken = "done_view_token"
        case doneScopes = "done_scopes"
        case doneLive = "done_live"
        case generatedAt = "generated_at"
        case dispatchEnabled = "dispatch_enabled"
        case ownTerminalEnabled = "own_terminal_enabled"
        case launcher
        case autostartEnabled = "autostart_enabled"
        case parallelLimit = "parallel_limit"
        case parallelOverrides = "parallel_overrides"
        case parallelChoices = "parallel_choices"
        case isolationOverrides = "isolation_overrides"
        case deploy
        case live
        case cardsDelta = "cards_delta"
        case cardOrder = "card_order"
        case epics
        case epicRegroup = "epic_regroup"
        case startEpicSupported = "start_epic_supported"
        case planApprovalSupported = "plan_approval_supported"
        case partnerSupported = "partner_supported"
        case queueLines = "queue_lines"
        case queueColumnSupported = "queue_column_supported"
    }

    init(from decoder: Decoder) throws {
        try AreaWireFields.validate(decoder)
        let c = try decoder.container(keyedBy: CodingKeys.self)
        generatedAt = c.value(.generatedAt, 0)
        cards = c.value(.cards, [])
        cardsDelta = c.value(.cardsDelta, false)
        cardOrder = c.value(.cardOrder, [])
        let epicBoxes: [BoardEpic.Box] = c.value(.epics, [])
        epics = epicBoxes.compactMap { $0.epic }
        epicRegroup = c.value(.epicRegroup, EpicRegroupStatus())
        startEpicSupported = c.value(.startEpicSupported, false)
        planApprovalSupported = c.value(.planApprovalSupported, false)
        partnerSupported = c.value(.partnerSupported, false)
        queueLines = c.value(.queueLines, [])
        queueColumnSupported = c.value(.queueColumnSupported, false)
        counts = c.value(.counts, [:])
        openCounts = c.maybe(.openCounts)
        doneClearToken = c.value(.doneClearToken, "")
        doneViewToken = c.value(.doneViewToken, "")
        let scopeBoxes: [DoneScope.Box] = c.value(.doneScopes, [])
        doneScopes = scopeBoxes.compactMap { $0.scope }
        doneLive = c.maybe(.doneLive)
        dispatchEnabled = c.value(.dispatchEnabled, false)
        ownTerminalEnabled = c.value(.ownTerminalEnabled, false)
        launcher = c.value(.launcher, "")
        autostartEnabled = c.value(.autostartEnabled, false)
        // Tolerant helper *and* a floor: absent is an older daemon, and a
        // zero is a denominator no readout may draw.
        parallelLimit = max(1, c.value(.parallelLimit, 1))
        parallelOverrides = c.value(.parallelOverrides, [:])
        let choices: [Int] = c.value(.parallelChoices, [])
        parallelChoices = choices.filter { $0 >= 1 }
        if parallelChoices.isEmpty {
            parallelChoices = Board.fallbackParallelChoices
        }
        isolationOverrides = c.value(.isolationOverrides, [:])
        deploy = c.value(.deploy, DeployGroup())
        live = c.value(.live, LiveGroup())
        available = c.value(.available, false)
        tools = c.value(.tools, [])
        installed = c.value(.installed, [:])
        defaultTool = c.value(.defaultTool, "claude")
        cardSourceSupported = c.value(.cardSourceSupported, false)
        models = c.value(.models, [:])
        efforts = c.value(.efforts, [:])
        localModels = c.value(.localModels, [])
        localNote = c.value(.localNote, "")
        routerModels = c.value(.routerModels, [])
        routerNote = c.value(.routerNote, "")
        projects = c.value(.projects, [])
        addableProjects = c.value(.addableProjects, [])
        mergeTrips = c.value(.mergeTrips, [])
        speedUp = c.value(.speedUp, [])
        speedUpStopWritable = c.value(.speedUpStopWritable, false)
        quietTime = c.value(.quietTime, QuietTime())
        quietTimeWritable = c.value(.quietTimeWritable, false)
    }

    init() {}
}

/// One project's queue in figures: how many are queued of the limit, and how
/// many of its places are taken (the count the drain compares, which can be
/// above what In progress draws).
struct QueueLine: Decodable, Equatable {
    var project = ""
    var root = ""
    var queued = 0
    var queueLimit = 0
    var taken = 0
    var places = 0
    /// Queued cards that only wait on others; `queued` does not count them.
    var waiting = 0

    enum CodingKeys: String, CodingKey {
        case project, root, queued, taken, places, waiting
        case queueLimit = "queue_limit"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        project = c.value(.project, "")
        root = c.value(.root, "")
        queued = c.value(.queued, 0)
        queueLimit = c.value(.queueLimit, 0)
        taken = c.value(.taken, 0)
        places = c.value(.places, 0)
        waiting = c.value(.waiting, 0)
    }

    init(project: String = "", root: String = "", queued: Int = 0,
         queueLimit: Int = 0, taken: Int = 0, places: Int = 0,
         waiting: Int = 0) {
        self.project = project
        self.root = root
        self.queued = queued
        self.queueLimit = queueLimit
        self.taken = taken
        self.places = places
        self.waiting = waiting
    }
}

/// One project's speed-up (`docs/speed-up.md`): more agents at once for a
/// while, on the person's word to the Chief Agent. The daemon composes every
/// field, `line` included ("Sped up · 4 of 6 running · 1h12 left · budget
/// Half"); both clients draw it verbatim and count nothing themselves.
struct SpeedUp: Decodable, Equatable, Identifiable, Hashable {
    var project = ""
    var root = ""
    var running = 0
    var limit = 0
    var planning = 0
    var endsAt: Double = 0
    var budget = ""
    var line = ""

    var id: String { root }

    enum CodingKeys: String, CodingKey {
        case project, root, running, limit, planning, budget, line
        case endsAt = "ends_at"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        project = c.value(.project, "")
        root = c.value(.root, "")
        running = c.value(.running, 0)
        limit = c.value(.limit, 0)
        planning = c.value(.planning, 0)
        endsAt = c.value(.endsAt, 0)
        budget = c.value(.budget, "")
        line = c.value(.line, "")
    }

    init(project: String = "", root: String = "", running: Int = 0,
         limit: Int = 0, planning: Int = 0, endsAt: Double = 0,
         budget: String = "", line: String = "") {
        self.project = project
        self.root = root
        self.running = running
        self.limit = limit
        self.planning = planning
        self.endsAt = endsAt
        self.budget = budget
        self.line = line
    }
}

/// One project whose automatic starts are paused because three of its last
/// five merge attempts stopped on a conflict or failed checks. The daemon
/// composes every field, `line` included; both clients draw them verbatim.
struct MergeTrip: Decodable, Equatable, Identifiable, Hashable {
    var root = ""
    var project = ""
    /// UTC epoch of the pause; the whole second is the Needs you entry's
    /// fingerprint, so a dismissed entry returns only with a new trip.
    var trippedAt: Double = 0
    var bad = 0
    var window = 5
    var cards: [MergeTripCard] = []
    var line = ""

    var id: String { root }

    enum CodingKeys: String, CodingKey {
        case root, project, bad, window, cards, line
        case trippedAt = "tripped_at"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        root = c.value(.root, "")
        project = c.value(.project, "")
        trippedAt = c.value(.trippedAt, 0)
        bad = c.value(.bad, 0)
        window = c.value(.window, 5)
        cards = c.value(.cards, [])
        line = c.value(.line, "")
    }

    init(root: String = "", project: String = "", trippedAt: Double = 0,
         bad: Int = 0, window: Int = 5, cards: [MergeTripCard] = [],
         line: String = "") {
        self.root = root
        self.project = project
        self.trippedAt = trippedAt
        self.bad = bad
        self.window = window
        self.cards = cards
        self.line = line
    }

    /// The Needs you entry's fingerprint material, spelled as the daemon's
    /// `inbox_ack.merge_trip_material`: the root and the whole second.
    var material: String { "\(root):\(Int(trippedAt))" }
}

/// A card whose merge stopped, as the trip names it.
struct MergeTripCard: Decodable, Equatable, Hashable {
    var id = ""
    var title = ""
    var state = ""

    enum CodingKeys: String, CodingKey { case id, title, state }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        title = c.value(.title, "")
        state = c.value(.state, "")
    }

    init(id: String = "", title: String = "", state: String = "") {
        self.id = id
        self.title = title
        self.state = state
    }
}

/// The five board-wide facts a card face reads, and nothing else: whether
/// Start may be drawn, whether it opens Dark Army's own terminal, whether the
/// queue drains by itself, and which assistants are offered and installed.
/// Handed to every `BoardCardView` as a value so a card can be compared —
/// holding the whole `Board` (or the client) would make every card news
/// whenever any card moved.
struct BoardChrome: Equatable {
    var dispatchEnabled = false
    var ownTerminalEnabled = false
    var launcher = ""
    var autostartEnabled = false
    var tools: [String] = []
    var installed: [String: Bool] = [:]
    /// The local choices (`local:<tag>`), so the row can offer the Local tile.
    var localModels: [String] = []

    init(_ board: Board) {
        dispatchEnabled = board.dispatchEnabled
        ownTerminalEnabled = board.ownTerminalEnabled
        launcher = board.launcher
        autostartEnabled = board.autostartEnabled
        tools = board.tools
        installed = board.installed
        localModels = board.localModels
    }
}

/// One open project: what to call it, and the folder a card filed against
/// it would launch into.
struct BoardProject: Decodable, Equatable, Identifiable, Hashable {
    var name = ""
    var root = ""

    var id: String { root }

    enum CodingKeys: String, CodingKey { case name, root }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = c.value(.name, "")
        root = c.value(.root, "")
    }

    init() {}

    init(name: String, root: String) {
        self.name = name
        self.root = root
    }
}
