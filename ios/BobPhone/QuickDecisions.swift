import Foundation

/// Quick decisions: the walk through what is the person's to decide and is
/// not already a Needs you row, one card at a time — a Done card the board
/// offers Review & merge on, then a planned Backlog card waiting for START.
/// Plus the readable change digest each page (and a Done card's screen) draws.
///
/// **Pure.** No view, no clock, no request: it reads the snapshot the phone
/// already holds and whatever the page has fetched by the existing reads
/// (`card`, `work_record`), and every piece may be absent. Each verb is the
/// Board's own (`PhoneCardSwipe.primary`, `CardMerge`) and sends the Board's
/// own action with the Board's own fields; nothing new crosses either door.
///
/// Contract: `docs/phone-contract.md`, *Quick decisions walks Done and
/// planned cards one at a time*. Pinned by `host/tests/test_phone_quick_decisions.py`
/// and `ios/BobPhoneTests/QuickDecisionsTests.swift`.
enum QuickDecisions {
    // MARK: - Which cards

    /// The one verb a page's button wears.
    enum Verb: Equatable {
        case reviewMerge
        case fix
        case start
    }

    /// Which group the card belongs to; Done walks first.
    enum Group: Int, Equatable {
        case done = 0
        case backlog = 1
    }

    struct Item: Equatable, Identifiable {
        var card: BoardCard
        var verb: Verb
        var group: Group
        var id: String { card.id }
    }

    /// Every card that is a quick decision, Done first, each group in the
    /// order the board lists it (the snapshot's own order).
    ///
    /// - Done: the Mac takes the verb (`merge_writable`) and the card offers
    ///   Review & merge — or Fix where a merge stopped — through
    ///   `PhoneCardSwipe.primary`, the Board's own rule.
    /// - Backlog: a plan, and `PhoneCardSwipe.canStart`, the card screen's
    ///   own Start gate (a batch-held, queued, running or tool-less card
    ///   is not offered). A scout has no plan to approve and is left to its
    ///   own row.
    /// - Never a card that is already a Needs you row (`needsYouIds`, or one
    ///   of the flags that make it one): that row carries its decision.
    static func items(board: Board, needsYouIds: Set<String>) -> [Item] {
        var done: [Item] = []
        var backlog: [Item] = []
        var seen = Set<String>()
        for card in board.cards {
            guard !card.id.isEmpty, !seen.contains(card.id) else { continue }
            seen.insert(card.id)
            if needsYouIds.contains(card.id) || card.needsYou
                || card.manualCheckDue || !card.startAskId.isEmpty { continue }
            switch card.column {
            case "done":
                guard board.mergeWritable else { continue }
                let primary = PhoneCardSwipe.primary(
                    column: "done", canRefine: false, canStart: false,
                    reviewMerge: CardMerge.reviewMergeOffered(
                        column: card.column, branch: card.worktreeBranch,
                        running: card.reviewMergeRunning || card.reviewRunning,
                        daemonOffers: card.reviewMergeOffered),
                    fix: CardMerge.fixOffered(mergeState: card.mergeState,
                                              daemonOffers: card.mergeOffered,
                                              fixRunning: card.mergeFixRunning))
                switch primary {
                case .reviewMerge?: done.append(Item(card: card, verb: .reviewMerge, group: .done))
                case .fix?: done.append(Item(card: card, verb: .fix, group: .done))
                default: continue
                }
            case "backlog":
                guard !card.planPath.isEmpty, !card.isScout,
                      PhoneCardSwipe.canStart(card: card,
                                              dispatchEnabled: board.dispatchEnabled)
                else { continue }
                backlog.append(Item(card: card, verb: .start, group: .backlog))
            default:
                continue
            }
        }
        return done + backlog
    }

    // MARK: - The walk

    /// `"3 of 7"`, 1-based; `""` for an empty list.
    static func counter(index: Int, count: Int) -> String {
        guard count > 0 else { return "" }
        return "\(clamp(index, count: count) + 1) of \(count)"
    }

    /// The page to show when the list shrinks under the person (a press that
    /// landed, a card the Mac moved): the same place, never past the end.
    static func clamp(_ index: Int, count: Int) -> Int {
        guard count > 0 else { return 0 }
        return min(max(index, 0), count - 1)
    }

    /// Whether Skip has a next page to go to.
    static func canSkip(index: Int, count: Int) -> Bool {
        index + 1 < count
    }

    static let emptyLine =
        "Nothing is waiting on you here. No finished card needs a review and no planned card is ready to start."
    static let skipLabel = "Skip"
    static let skipSpoken = "Skip this card; nothing is sent"
    static let openCardLabel = "Open card"
    static let entryTitle = "Quick decisions"
    static let groupWords: [Group: String] = [
        .done: "FINISHED · WAITING FOR REVIEW",
        .backlog: "PLANNED · WAITING FOR START",
    ]

    /// The entry on the Needs you tab: the title and how many are waiting.
    static func entryLine(count: Int) -> String {
        "\(entryTitle) · \(count)"
    }

    // MARK: - The verb

    /// The button's resting word: the Board's own.
    static func label(_ verb: Verb) -> String {
        switch verb {
        case .reviewMerge: return PhoneCardSwipe.reviewMergeShort
        case .fix: return PhoneCardSwipe.fixShort
        case .start: return PhoneCardSwipe.startLabel
        }
    }

    static func spoken(_ verb: Verb) -> String {
        switch verb {
        case .reviewMerge: return PhoneCardSwipe.reviewMergeSpoken
        case .fix: return PhoneCardSwipe.fixSpoken
        case .start: return "Start"
        }
    }

    /// The Board's own wire for each verb: the same action and the same
    /// fields as the Board's line button, enqueued under the card's scope.
    /// A planless non-scout Start skips the plan gate there, so it does here.
    static func send(_ verb: Verb, card: BoardCard) -> (action: String, fields: [String: String]) {
        switch verb {
        case .reviewMerge:
            return (PhoneActions.boardReviewMerge, ["card_id": card.id])
        case .fix:
            return (PhoneActions.boardMergeFix, ["card_id": card.id])
        case .start:
            var fields = ["card_id": card.id]
            if card.planPath.isEmpty && !card.isScout { fields["skip_plan_gate"] = "true" }
            return (PhoneActions.boardDispatch, fields)
        }
    }

    /// Approve this plan, where the Mac takes an approval, the plan's digest
    /// is in hand and the card is not already approved at that digest — the
    /// card screen's own `PlanApprovalStatus.offersButton`.
    static func approveOffered(supported: Bool, planDigest: String, approved: String) -> Bool {
        supported && !planDigest.isEmpty && approved != planDigest
    }

    static func approveFields(card: BoardCard, planPath: String,
                              planDigest: String) -> [String: String] {
        ["card_id": card.id, "plan_path": planPath, "plan_digest": planDigest]
    }

    // MARK: - The change digest

    enum Kind: String, Equatable {
        case asked, changed, verified, unchecked, risks, manualCheck, review
        case cost, health
    }

    struct Section: Equatable, Identifiable {
        var kind: Kind
        var title: String
        /// Items, one per line, each drawn in full.
        var lines: [String]
        var openByDefault: Bool
        var id: String { kind.rawValue }
    }

    struct Digest: Equatable {
        /// The one-sentence lead, `""` when the card carries none.
        var headline: String
        var sections: [Section]

        var isEmpty: Bool { headline.isEmpty && sections.isEmpty }
    }

    /// A list part this short is drawn open; a longer one folds.
    static let shortList = 3

    static let nothingYet = "No report is held for this card yet."

    /// The digest from what the card already carries. Every input but the
    /// card may be nil, and every key of each may be absent: a missing piece
    /// leaves its section out, and never blanks another.
    ///
    /// - report: the finished agent's labelled `## Work done` (`Agent.workReport`)
    /// - record: the sealed `work_record` read, for the files line
    /// - planText: the plan's text from the `card` read, for its Risks
    static func digest(card: BoardCard, report: WorkReport.Parsed?,
                       record: WorkRecord?, planText: String?) -> Digest {
        var sections: [Section] = []

        let headline = firstNonEmpty([report?.headline, card.summary])

        if let report, report.labelled || !report.asked.isEmpty {
            if !report.asked.isEmpty {
                sections.append(Section(kind: .asked, title: "Asked",
                                        lines: [report.asked], openByDefault: false))
            }
        }

        var changed = report?.changed ?? []
        if let report {
            let more = WorkReport.more(shown: report.changed.count,
                                       total: WorkReport.total(report, .changed))
            if !more.isEmpty { changed.append(more) }
        }
        if let files = filesLine(card: card, record: record) { changed.append(files) }
        if !changed.isEmpty {
            sections.append(Section(kind: .changed, title: "Changed", lines: changed,
                                    openByDefault: changed.count <= shortList))
        }

        if let report, !report.verified.isEmpty {
            var lines = report.verified
            let more = WorkReport.more(shown: report.verified.count,
                                       total: WorkReport.total(report, .verified))
            if !more.isEmpty { lines.append(more) }
            sections.append(Section(kind: .verified, title: "Verified", lines: lines,
                                    openByDefault: lines.count <= shortList))
        }

        if let report, let unchecked = uncheckedLines(report) {
            sections.append(Section(kind: .unchecked, title: "Unchecked", lines: unchecked,
                                    openByDefault: true))
        }

        if let planText {
            let risks = risks(inPlan: planText)
            if !risks.isEmpty {
                sections.append(Section(kind: .risks, title: "Risks in the plan",
                                        lines: risks, openByDefault: true))
            }
        }

        let manual = manualCheckLines(card)
        if !manual.isEmpty {
            sections.append(Section(kind: .manualCheck, title: "Manual check",
                                    lines: manual, openByDefault: true))
        }

        let review = reviewLines(card)
        if !review.isEmpty {
            sections.append(Section(kind: .review, title: "Merge and review",
                                    lines: review, openByDefault: true))
        }

        if let cost = RunFigures.line(card.runFigures) {
            sections.append(Section(kind: .cost, title: "Cost and time", lines: [cost],
                                    openByDefault: false))
        }

        if let health = card.runHealth {
            var lines = [RunHealthLine.text(health)]
            if health.attention { lines.append("The Mac marks this run as needing a look.") }
            sections.append(Section(kind: .health, title: "How the run went", lines: lines,
                                    openByDefault: health.attention))
        }

        return Digest(headline: headline, sections: sections)
    }

    private static func firstNonEmpty(_ values: [String?]) -> String {
        for value in values {
            let trimmed = (value ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            if !trimmed.isEmpty { return trimmed }
        }
        return ""
    }

    /// `"3 files changed, +40 −2"` from the sealed record where it holds the
    /// files, else from the card's own record head; nil where neither does.
    static func filesLine(card: BoardCard, record: WorkRecord?) -> String? {
        if let record, record.filesAvailable {
            let line = WorkRecordFormat.summary(record)
            return line.isEmpty ? nil : line
        }
        if let head = card.workRecord, head.filesAvailable {
            if head.filesTotal == 0 { return "No files changed." }
            let noun = head.filesTotal == 1 ? "file" : "files"
            return "\(head.filesTotal) \(noun) changed, +\(head.added) −\(head.removed)."
        }
        return nil
    }

    /// The Unchecked part: numbered steps, the reason they are by hand, or
    /// the words for "every check ran". nil where the report says nothing.
    static func uncheckedLines(_ report: WorkReport.Parsed) -> [String]? {
        var lines: [String] = []
        if !report.unchecked.isEmpty {
            lines += WorkReport.numbered(report.unchecked)
            let more = WorkReport.more(shown: report.unchecked.count,
                                       total: WorkReport.total(report, .unchecked))
            if !more.isEmpty { lines.append(more) }
        } else if report.nothingUnchecked {
            lines.append(WorkReport.nothingUnchecked)
        }
        if !report.whyNotAutomated.isEmpty {
            lines.append("Why not automated: " + report.whyNotAutomated)
        }
        return lines.isEmpty ? nil : lines
    }

    /// The card's hand-check, where the Mac says one is due.
    static func manualCheckLines(_ card: BoardCard) -> [String] {
        guard card.manualCheckDue else { return [] }
        var lines = ["A check is waiting for a person."]
        let steps = card.manualSteps.trimmingCharacters(in: .whitespacesAndNewlines)
        if !steps.isEmpty { lines.append(steps) }
        return lines
    }

    /// Where the card's branch stands and what a review said, in the Mac's
    /// own words (`merge_line` verbatim).
    static func reviewLines(_ card: BoardCard) -> [String] {
        var lines: [String] = []
        if let branch = CardMerge.branchLine(branch: CardMerge.workBranch(card.worktreeBranch, kind: card.kind),
                                             mergeState: card.mergeState) {
            lines.append(branch)
        }
        if let word = CardMerge.statusWord(mergeState: card.mergeState,
                                           fixRunning: card.mergeFixRunning) {
            lines.append(String(word.prefix(1)) + word.dropFirst().lowercased())
        }
        if !card.mergeLine.isEmpty { lines.append(card.mergeLine) }
        if let verdict = CardMerge.verdictLine(verdict: card.reviewVerdict,
                                               running: card.reviewRunning,
                                               current: true) {
            lines.append(verdict)
        }
        return lines
    }

    /// The lines under a plan's Risks heading, bullets stripped, up to the
    /// next heading of the same or a higher level. A plan with no such
    /// heading, or an empty one, gives `[]`.
    static func risks(inPlan text: String) -> [String] {
        var level = 0
        var out: [String] = []
        for raw in text.components(separatedBy: "\n") {
            let line = raw.trimmingCharacters(in: .whitespaces)
            if let depth = headingDepth(line) {
                if level > 0 {
                    if depth <= level { break }
                } else if isRisksHeading(line, depth: depth) {
                    level = depth
                    continue
                }
            }
            guard level > 0, !line.isEmpty else { continue }
            out.append(stripBullet(line))
        }
        return out
    }

    private static func headingDepth(_ line: String) -> Int? {
        var n = 0
        for ch in line {
            if ch == "#" { n += 1 } else { break }
        }
        guard n > 0, n <= 6 else { return nil }
        let rest = line.dropFirst(n)
        guard rest.isEmpty || rest.first == " " || rest.first == "\t" else { return nil }
        return n
    }

    private static func isRisksHeading(_ line: String, depth: Int) -> Bool {
        let title = line.dropFirst(depth).trimmingCharacters(in: .whitespaces).lowercased()
        return title == "risks" || title.hasPrefix("risks ") || title.hasPrefix("risks and")
            || title.hasPrefix("risks &") || title.hasPrefix("risks:")
    }

    private static func stripBullet(_ line: String) -> String {
        for marker in ["- ", "* ", "• "] where line.hasPrefix(marker) {
            return String(line.dropFirst(marker.count))
                .trimmingCharacters(in: .whitespaces)
        }
        return line
    }
}
