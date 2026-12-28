import SwiftUI

/// The journey rail's rule: where a card stands among five stages — Idea,
/// Plan, Build, Check, Done — and how long each passed stage took, read
/// from the board's own fields and the card's timeline (`card_timeline.py`).
///
/// **Where the card is now comes from the board card, never the clock.**
/// The column, the link, the refinement and the manual steps decide the
/// current stage; the timeline only times what already happened. A passed
/// stage's time runs from its first moment to the earliest later moment of
/// any stage after it, up to the current one, so a stage that was skipped (a scout's plan) or
/// never witnessed reads blank rather than guessed, and a figure that would
/// be negative — a reopened card's earlier Done — is dropped. The current
/// stage carries no figure: the Mac's own open line says how long, under
/// the rail. Pure: no view state, no network.
///
/// **Copied byte-equal from the phone** (`ios/BobPhone/AgentDetailView.swift`),
/// pinned by `host/tests/test_card_journey_parity.py`: edit one, paste the other.
enum CardJourney {
    enum Stage: Int, CaseIterable {
        case idea, plan, build, check, done

        var label: String {
            switch self {
            case .idea: return "IDEA"
            case .plan: return "PLAN"
            case .build: return "BUILD"
            case .check: return "CHECK"
            case .done: return "DONE"
            }
        }

        var spoken: String { label.capitalized }
    }

    /// `stopped` and `skipped` are the run rails' alone (below): the
    /// build's journey never draws either.
    enum Mark: Equatable { case passed, current, ahead, stopped, skipped }

    struct Step: Identifiable, Equatable {
        let stage: Stage
        let mark: Mark
        /// `"12m"` for a passed stage with both ends witnessed, else `""`.
        let time: String
        /// On Check alone, for a card in Done that is not done yet
        /// (`notDone`): why, and the rail turns down there instead of on
        /// to Done. Empty everywhere else.
        var diverted: [String] = []
        var id: Int { stage.rawValue }
    }

    /// Why a card in Done is not done yet: a hand check still due. Empty
    /// for a card that is done, and for every card outside Done. From the
    /// board card alone. **A branch not on main is not a reason** (14 Dec
    /// 2026): Review & merge is its own workflow with its own rail
    /// (`runRails`), and a card whose work is finished and waiting for that
    /// press has reached Done — turning it off at Check read as unfinished.
    static func notDone(_ card: BoardCard) -> [String] {
        guard card.column == "done" else { return [] }
        var why: [String] = []
        if card.manualCheckDue { why.append("manual check") }
        return why
    }

    /// The stage a timeline moment belongs to; nil for a moment that marks
    /// no stage (asks, queue moves, a refused start).
    static func stage(forKind kind: String) -> Stage? {
        switch kind {
        case "created": return .idea
        case "refine_started", "refine_ended", "plan_attached", "plan_approved":
            return .plan
        case "started", "picked_up", "restarted": return .build
        case "ended", "manual_flagged", "manual_cleared":
            return .check
        // `submitted` is an agent's own close, written at the instant it
        // moved the card to Done: the move into Done, not a check. A review
        // and an acceptance happen on a card already in Done.
        case "submitted", "moved_done", "reviewed", "accepted": return .done
        default: return nil
        }
    }

    /// Where the card stands now, from the board card alone.
    static func current(_ card: BoardCard) -> Stage {
        if card.isRefining { return .plan }
        switch card.column {
        case "prep":
            return .idea
        case "backlog":
            // A planned card is waiting to be built; an unplanned one (or a
            // scout, which has no plan) still has its plan ahead of it.
            return card.planPath.isEmpty && !card.isScout ? .plan : .build
        case "in_progress":
            if card.isInFlight || card.isQueued { return .build }
            let checking = card.linkState == "ended"
                || !card.manualSteps.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            return checking ? .check : .build
        case "done":
            return .done
        default:
            return .idea
        }
    }

    static func steps(card: BoardCard, report: CardTimelineReport?) -> [Step] {
        let now = current(card)
        let why = notDone(card)
        var first: [Stage: Double] = [:]
        for step in report?.steps ?? [] {
            guard step.observed, let at = step.at, at > 0,
                  let stage = stage(forKind: step.kind),
                  first[stage] == nil else { continue }
            first[stage] = at
        }
        return Stage.allCases.map { stage in
            let mark: Mark = stage.rawValue < now.rawValue ? .passed
                : (stage == now ? .current : .ahead)
            var time = ""
            if mark == .passed, let start = first[stage] {
                let next = Stage.allCases
                    .filter { $0.rawValue > stage.rawValue && $0.rawValue <= now.rawValue }
                    .compactMap { first[$0] }
                    // Strictly after: a stage whose next one began the same
                    // second took no witnessed time, and "0s" would be a
                    // guess; an earlier one (a reopened card) is not an end.
                    .filter { $0 > start }
                    .min()
                if let next {
                    time = CardTimeline.elapsed(next - start)
                }
            }
            // Not done yet: Check is where it turned off, Done is still
            // ahead — never ticked.
            if !why.isEmpty && stage == .done {
                return Step(stage: stage, mark: .ahead, time: "")
            }
            return Step(stage: stage, mark: mark, time: time,
                        diverted: stage == .check ? why : [])
        }
    }

    /// Everything the Mac's open line (`card_timeline.open_state`) reads
    /// off the card, as one string: when it changes, the timeline is worth
    /// asking for again. Never the minute, so an open sheet does not poll.
    static func fetchKey(_ card: BoardCard) -> String {
        [card.id, card.column, card.linkState, card.refineState,
         card.queueState, String(card.revision), card.planPath,
         String(card.manualSteps.isEmpty), card.closedBy,
         card.reviewedAt.map { String($0) } ?? "",
         card.queuedAt.map { String($0) } ?? "",
         card.outcomeStatus, String(card.outcomeRevision),
         String(card.runStepCount)]
            .joined(separator: "|")
    }

    /// What the run reported about itself, as the rail draws it
    /// (`card_run_steps.py`): a check's verdict, or a repair round. Declared
    /// by the run, never observed; an unknown verdict reads hollow.
    enum Tone: Equatable { case pass, warn, block, skipped, repair }

    struct CheckMark: Identifiable, Equatable {
        let id: Int
        let step: String
        let tone: Tone
        /// A repair round's digit; empty on every check.
        let text: String
        /// The daemon's own words for the mark.
        let label: String
    }

    /// One mark per reported check under Check, in the order they happened,
    /// from the timeline's `run_path` alone. The handoff is the summary
    /// line's, never a dot. Empty when the run reported nothing.
    static func checkMarks(_ report: CardTimelineReport?) -> [CheckMark] {
        var out: [CheckMark] = []
        for mark in report?.runPath?.marks ?? [] where mark.step != "handoff" {
            let tone: Tone
            switch mark.verdict {
            case "pass": tone = .pass
            case "warn": tone = .warn
            case "block": tone = .block
            case "repair": tone = .repair
            default: tone = .skipped
            }
            out.append(CheckMark(id: out.count, step: mark.step, tone: tone,
                                 text: tone == .repair ? String(mark.round) : "",
                                 label: mark.label))
        }
        return out
    }

    /// The marks as one sentence for a screen reader.
    static func spokenMarks(_ marks: [CheckMark]) -> String {
        guard !marks.isEmpty else { return "" }
        let parts = marks.map { mark -> String in
            let name = String(mark.step.prefix(1)).uppercased()
                + String(mark.step.dropFirst())
            switch mark.tone {
            case .pass: return name + " pass"
            case .warn: return name + " warn"
            case .block: return name + " block"
            case .skipped: return name + " skipped"
            case .repair: return "repair round " + mark.text
            }
        }
        return "Checks: " + parts.joined(separator: "; ")
    }

    /// The word under a stop: the passed stop's time, "now" on the current
    /// one — and a tick on Done, where the journey has ended, not paused.
    static func timeWords(_ step: Step) -> String {
        guard step.mark == .current else { return step.time }
        return step.stage == .done ? "✓" : "now"
    }

    /// The whole rail as one sentence for a screen reader.
    static func spoken(_ steps: [Step]) -> String {
        let parts = steps.map { step -> String in
            switch step.mark {
            case .passed:
                return step.stage.spoken + ", passed"
                    + (step.time.isEmpty ? "" : ", took " + step.time)
            case .current:
                return step.stage.spoken + (step.stage == .done ? ", reached" : ", now")
            case .ahead:
                return step.stage.spoken + ", ahead"
            case .stopped:
                return step.stage.spoken + ", stopped"
            case .skipped:
                return step.stage.spoken + ", skipped"
            }
        }
        let why = steps.flatMap(\.diverted)
        return "Journey. " + parts.joined(separator: "; ")
            + (why.isEmpty ? "" : "; not done: " + why.joined(separator: ", "))
    }

    // MARK: The other runs' rails

    /// The other runs a card goes through, each drawn as its own rail beside
    /// the build's journey and labelled by its kind: the planning run
    /// (Refine), Review & merge, and Deploy. A rail's stops are the steps
    /// Dark Army itself sees that run take — never a step only the
    /// assistant's own words could tell — and where it stands comes from the
    /// board card (for Deploy, the project's newest run), never a clock. A
    /// step the run passed by without taking (a merge nobody reviewed) is
    /// `.skipped`; the step a run ended on without finishing is `.stopped`.
    enum RunKind: String, CaseIterable {
        case prep, reviewMerge, deploy

        var title: String {
            switch self {
            case .prep: return "PREP"
            case .reviewMerge: return "REVIEW & MERGE"
            case .deploy: return "DEPLOY"
            }
        }
    }

    struct Stop: Identifiable, Equatable {
        let index: Int
        let label: String
        let mark: Mark
        var id: Int { index }
    }

    struct RunRail: Identifiable, Equatable {
        let kind: RunKind
        let stops: [Stop]
        /// One line under the rail: the daemon's own words where it wrote
        /// some (`merge_line`, the deploy run's line), else nil.
        let caption: String?
        var id: String { kind.rawValue }
    }

    static let prepLabels = ["START", "INTERVIEW", "PLAN", "FILED"]
    static let reviewMergeLabels = ["START", "REVIEW", "VERDICT", "MERGE", "MERGED"]
    static let deployLabels = ["REVIEW", "FIX", "SECURITY", "COMMIT", "PUSH"]

    /// The stops before `at` passed, `at` itself `mark`, the rest ahead; an
    /// index in `skipped` reads skipped wherever it falls.
    static func stops(_ labels: [String], at: Int, mark: Mark,
                      skipped: Set<Int> = []) -> [Stop] {
        labels.enumerated().map { index, label in
            let drawn: Mark
            if skipped.contains(index) {
                drawn = .skipped
            } else if index < at {
                drawn = .passed
            } else if index == at {
                drawn = mark
            } else {
                drawn = .ahead
            }
            return Stop(index: index, label: label, mark: drawn)
        }
    }

    /// The planning run's rail, on a Prep or Backlog card being or already
    /// planned: START (Refine pressed, the terminal opening) → INTERVIEW (the
    /// session live, no planner yet) → PLAN (`bc-planner` seen on the card's
    /// trail) → FILED (the plan attached). `planner` is whether the trail
    /// names the planner: the two clients keep the trail in different shapes.
    static func prepRail(card: BoardCard, planner: Bool,
                         report: CardTimelineReport?) -> RunRail? {
        guard !card.isScout, card.column == "prep" || card.column == "backlog" else {
            return nil
        }
        let labels = prepLabels
        if !card.planPath.isEmpty {
            return RunRail(kind: .prep, stops: stops(labels, at: 3, mark: .current),
                           caption: planningTook(report).map { "Planned in " + $0 })
        }
        let reached = planner ? 2 : 1
        switch card.refineState {
        case "dispatching":
            return RunRail(kind: .prep, stops: stops(labels, at: 0, mark: .current),
                           caption: nil)
        case "live":
            return RunRail(kind: .prep, stops: stops(labels, at: reached, mark: .current),
                           caption: nil)
        case "ended":
            return RunRail(kind: .prep, stops: stops(labels, at: reached, mark: .stopped),
                           caption: "Planning ended without a plan")
        default:
            return nil
        }
    }

    /// How long the planning took, where the timeline witnessed both its
    /// start and the plan's attaching; nil otherwise.
    static func planningTook(_ report: CardTimelineReport?) -> String? {
        let steps = report?.steps ?? []
        guard let start = steps.first(where: { $0.kind == "refine_started" && $0.observed })?.at,
              let end = steps.last(where: { $0.kind == "plan_attached" && $0.observed })?.at,
              end > start else { return nil }
        return CardTimeline.elapsed(end - start)
    }

    /// The Review & merge rail, on a Done card once a Review & merge or a
    /// merge has begun: START (pressed, waiting its turn or for the card's
    /// finished assistant to close) → REVIEW (the helper at work — the main
    /// line brought in, the review, its fixes and the tests, one terminal
    /// Dark Army sees as one step) → VERDICT (SHIP or STOP) → MERGE →
    /// MERGED. `review_merge_phase` names the step a running press is on;
    /// the stored merge state and verdict name the rest. A merge pressed
    /// with no review skips the first three.
    static func reviewMergeRail(card: BoardCard) -> RunRail? {
        guard card.column == "done" else { return nil }
        let labels = reviewMergeLabels
        let line: String? = card.mergeLine.isEmpty ? nil : card.mergeLine
        let verdict = card.reviewVerdict
        let unreviewed: Set<Int> = verdict.isEmpty ? [0, 1, 2] : []
        if card.mergeState == "merged" {
            return RunRail(kind: .reviewMerge,
                           stops: stops(labels, at: 4, mark: .current, skipped: unreviewed),
                           caption: line)
        }
        if card.mergeState == "merging" || card.mergeState == "queued" || card.mergeFixRunning {
            return RunRail(kind: .reviewMerge,
                           stops: stops(labels, at: 3, mark: .current, skipped: unreviewed),
                           caption: line)
        }
        switch card.reviewMergePhase {
        case "waiting":
            return RunRail(kind: .reviewMerge, stops: stops(labels, at: 0, mark: .current),
                           caption: line)
        case "reviewing":
            return RunRail(kind: .reviewMerge, stops: stops(labels, at: 1, mark: .current),
                           caption: line ?? "Bringing main in, reviewing, fixing and testing on the card branch")
        case "approved":
            return RunRail(kind: .reviewMerge, stops: stops(labels, at: 3, mark: .current),
                           caption: line)
        default:
            break
        }
        if verdict == "stop" {
            let approved = card.limitsStop == "approved" && card.mergeState.isEmpty
            return RunRail(kind: .reviewMerge,
                           stops: stops(labels, at: 2, mark: approved ? .current : .stopped),
                           caption: line ?? CardMerge.limitsReason(card.limitsStop)?.headline
                               ?? "The review said STOP")
        }
        if CardMerge.stopStates.contains(card.mergeState) {
            return RunRail(kind: .reviewMerge,
                           stops: stops(labels, at: 3, mark: .stopped, skipped: unreviewed),
                           caption: line)
        }
        if verdict == "ship" {
            return RunRail(kind: .reviewMerge, stops: stops(labels, at: 3, mark: .current),
                           caption: line ?? "The review said SHIP — ready to merge")
        }
        return nil
    }

    /// The Deploy rail, from a project's newest deploy run (docs/deploy.md):
    /// REVIEW → FIX (every BLOCK and FIX finding; skipped where the review
    /// found none) → SECURITY → COMMIT → PUSH, each the run's own step line.
    /// With no run yet every stop is ahead. The caption is the Deploy
    /// group's own line (`DeployRules.runLine`).
    static func deployRail(run: DeployRun) -> RunRail {
        let labels = deployLabels
        guard !run.id.isEmpty else {
            return RunRail(kind: .deploy, stops: stops(labels, at: -1, mark: .ahead),
                           caption: "Merged to main, not yet on the remote")
        }
        let security = run.steps.first(where: { $0.id == "security" })?.status ?? ""
        let commit = run.steps.first(where: { $0.id == "commit" })?.status ?? ""
        let push = run.steps.first(where: { $0.id == "push" })?.status ?? ""
        var at = 0
        if run.state != "reviewing" {
            if commit == "done" {
                at = 4
            } else if security == "done" {
                at = 3
            } else if security == "started" || security == "failed" || run.findings == 0 {
                at = 2
            } else {
                at = 1
            }
        }
        let failed = security == "failed" || commit == "failed" || commit == "skipped"
            || push == "failed" || push == "skipped"
        let working = run.state == "reviewing" || run.state == "fixing"
        let mark: Mark = push == "done" ? .current
            : (failed || !working ? .stopped : .current)
        let noFix: Set<Int> = at >= 2 && run.findings == 0 ? [1] : []
        return RunRail(kind: .deploy, stops: stops(labels, at: at, mark: mark, skipped: noFix),
                       caption: DeployRules.runLine(run))
    }

    /// Every run rail a card draws beside its journey, in the order the runs
    /// happen. `deploy` is the board's Deploy group: a card listed there
    /// draws its project's rail.
    static func runRails(card: BoardCard, planner: Bool,
                         report: CardTimelineReport?, deploy: DeployGroup) -> [RunRail] {
        var out: [RunRail] = []
        if let rail = prepRail(card: card, planner: planner, report: report) {
            out.append(rail)
        }
        if let rail = reviewMergeRail(card: card) {
            out.append(rail)
        }
        if let project = deploy.projects.first(where: { project in
            project.cards.contains(where: { $0.id == card.id })
        }) {
            // A listed card is not on the remote yet, so a finished run
            // that already pushed was not this card's deploy.
            let run = project.run
            let pushed = run.steps.contains { $0.id == "push" && $0.status == "done" }
            out.append(deployRail(run: pushed && !DeployRules.running(run) ? DeployRun() : run))
        }
        return out
    }

    /// The rail of a session that is itself a deploy run — its row's
    /// origin is `review`, naming the run — or nil.
    static func deployRail(runId: String, deploy: DeployGroup) -> RunRail? {
        guard !runId.isEmpty,
              let project = deploy.projects.first(where: { $0.run.id == runId })
        else { return nil }
        return deployRail(run: project.run)
    }

    /// The word under a run rail's stop: "now" on the current one, a tick
    /// where the run has reached its last stop, "stopped", a dash on a
    /// skipped stop, nothing on a passed or an ahead one.
    static func stopWords(_ stop: Stop, last: Bool) -> String {
        switch stop.mark {
        case .current: return last ? "✓" : "now"
        case .stopped: return "stopped"
        case .skipped: return "–"
        case .passed, .ahead: return ""
        }
    }

    /// A run rail as one sentence for a screen reader.
    static func spoken(_ rail: RunRail) -> String {
        let parts = rail.stops.map { stop -> String in
            let name = stop.label.capitalized
            switch stop.mark {
            case .passed: return name + ", passed"
            case .current:
                return name + (stop.index == rail.stops.count - 1 ? ", reached" : ", now")
            case .ahead: return name + ", ahead"
            case .stopped: return name + ", stopped"
            case .skipped: return name + ", skipped"
            }
        }
        return rail.kind.title.capitalized + ". " + parts.joined(separator: "; ")
    }
}


/// The phone's journey rail on the Mac's board: five stops on one line —
/// the passed ones filled and joined, the current one ringed, the rest
/// faint — each passed stop's time under its name, and the daemon's open
/// line ("Waiting for your review · 2d 4h") under the rail.
///
/// Drawn in the card window and an agent's detail: one card at a time, so
/// one timeline read at a time. The stage comes
/// from the board card at once; the times arrive with the card's timeline,
/// read again only when `CardJourney.fetchKey` changes, never on a clock.
///
/// Under it, each other run the card is going through draws its own rail,
/// labelled by kind (`CardJourney.runRails`: Prep, Review & merge, Deploy).
/// `held` is a timeline the caller already read (the card window's): with
/// `fetches` false the rail reads nothing and draws no open line, which the
/// caller draws itself.
struct CardJourneyRail: View {
    let client: DaemonClient
    let card: BoardCard
    var held: CardTimelineReport? = nil
    var fetches = true
    @ObservedObject private var feed: BoardFeed

    init(client: DaemonClient, card: BoardCard,
         held: CardTimelineReport? = nil, fetches: Bool = true) {
        self.client = client
        self.card = card
        self.held = held
        self.fetches = fetches
        _feed = ObservedObject(wrappedValue: client.boardFeed)
    }

    @State private var report: CardTimelineReport?
    @State private var reportCardId = ""
    /// The fetch key the held report was read under: the open line is
    /// drawn only while it still matches, so a caption from before a move
    /// is never shown after it; the stage times stay.
    @State private var heldKey = ""
    @State private var fetchedAt = Date.distantPast

    var body: some View {
        let key = CardJourney.fetchKey(card)
        let read = fetches ? (reportCardId == card.id ? report : nil) : held
        let current = fetches && heldKey == key ? read : nil
        VStack(alignment: .leading, spacing: 8) {
            TimelineView(.everyMinute) { context in
                JourneyRailFace(
                    steps: CardJourney.steps(card: card, report: read),
                    caption: current.flatMap { report in
                        report.generatedAt <= 0 ? nil : CardTimeline.openLine(
                            report,
                            now: report.generatedAt
                                + max(0, context.date.timeIntervalSince(fetchedAt)))
                    },
                    marks: CardJourney.checkMarks(read))
            }
            ForEach(CardJourney.runRails(card: card,
                                         planner: card.agentTrail.contains("bc-planner"),
                                         report: read, deploy: feed.board.deploy)) { rail in
                RunRailFace(rail: rail)
            }
        }
        .task(id: key) { if fetches { await load(key: key) } }
    }

    private func load(key: String) async {
        if reportCardId != card.id {
            report = nil
            heldKey = ""
            reportCardId = card.id
        }
        guard heldKey != key else { return }
        guard let fresh = await client.boardCardReport(card.id)?.timeline,
              !Task.isCancelled, fresh.available,
              reportCardId == card.id else { return }
        report = fresh
        heldKey = key
        fetchedAt = Date()
    }
}

/// The rail's drawing, words and marks only — the phone's `JourneyRail`
/// in the Mac's ink.
struct JourneyRailFace: View {
    let steps: [CardJourney.Step]
    let caption: String?
    var marks: [CardJourney.CheckMark] = []

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("JOURNEY")
                .font(Theme.mono(10))
                .tracking(0.8)
                .foregroundStyle(Theme.dim)
            HStack(alignment: .top, spacing: 0) {
                ForEach(steps) { step in
                    VStack(alignment: .leading, spacing: 3) {
                        HStack(spacing: 0) {
                            dot(step.mark)
                            if step.stage != CardJourney.Stage.allCases.last {
                                Rectangle()
                                    .fill(step.mark == .passed && step.diverted.isEmpty
                                          ? Theme.phosphor : Theme.hair)
                                    .frame(height: 2)
                            }
                        }
                        .frame(height: 12)
                        if step.diverted.isEmpty {
                            Text(step.stage.label)
                                .font(Theme.mono(10, weight: step.mark == .current ? .semibold : .regular))
                                .tracking(0.6)
                                .foregroundStyle(color(step.mark))
                            Text(CardJourney.timeWords(step))
                                .font(Theme.mono(10))
                                .foregroundStyle(step.mark == .current ? Theme.phosphorBright : Theme.dim)
                            if step.stage == .check && !marks.isEmpty {
                                CheckMarksRow(marks: marks)
                            }
                        } else {
                            // Turned off before Done: the stem runs down
                            // beside Check's words, then out to NOT DONE.
                            HStack(alignment: .top, spacing: 6) {
                                Rectangle().fill(Theme.amber)
                                    .frame(width: 2)
                                    .padding(.leading, 4)
                                VStack(alignment: .leading, spacing: 3) {
                                    Text(step.stage.label)
                                        .font(Theme.mono(10, weight: step.mark == .current ? .semibold : .regular))
                                        .tracking(0.6)
                                        .foregroundStyle(color(step.mark))
                                    Text(CardJourney.timeWords(step))
                                        .font(Theme.mono(10))
                                        .foregroundStyle(step.mark == .current ? Theme.phosphorBright : Theme.dim)
                                    if !marks.isEmpty { CheckMarksRow(marks: marks) }
                                }
                            }
                            .fixedSize(horizontal: false, vertical: true)
                            NotDoneBranch(reasons: step.diverted, size: 10)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            if let caption, !caption.isEmpty {
                Text("> " + caption)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.vertical, 4)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(CardJourney.spoken(steps)
                            + (marks.isEmpty ? "" : ". " + CardJourney.spokenMarks(marks))
                            + ((caption ?? "").isEmpty ? "" : ". " + (caption ?? "")))
    }

    @ViewBuilder private func dot(_ mark: CardJourney.Mark) -> some View {
        switch mark {
        case .passed:
            Circle().fill(Theme.phosphor).frame(width: 10, height: 10)
        case .current:
            Circle().stroke(Theme.phosphorBright, lineWidth: 2)
                .background(Circle().fill(Theme.bg))
                .frame(width: 12, height: 12)
        case .ahead, .skipped:
            Circle().stroke(Theme.faint, lineWidth: 1).frame(width: 10, height: 10)
        case .stopped:
            Circle().fill(Theme.amber).frame(width: 10, height: 10)
        }
    }

    private func color(_ mark: CardJourney.Mark) -> Color {
        switch mark {
        case .passed: return Theme.phosphor
        case .current: return Theme.phosphorBright
        case .ahead, .skipped: return Theme.faint
        case .stopped: return Theme.amber
        }
    }
}

/// The run's own marks under Check: a 6-pt dot per check, green for pass,
/// amber for a warning, red for a block and hollow for a skipped one, and a
/// small amber digit for each repair round. Wraps at six a line so Check's
/// column is never widened; draws nothing when the run reported nothing.
struct CheckMarksRow: View {
    let marks: [CardJourney.CheckMark]
    private let perLine = 6

    var body: some View {
        let lines = stride(from: 0, to: marks.count, by: perLine).map {
            Array(marks[$0..<min($0 + perLine, marks.count)])
        }
        VStack(alignment: .leading, spacing: 3) {
            ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
                HStack(spacing: 3) {
                    ForEach(line) { mark in glyph(mark) }
                }
            }
        }
    }

    @ViewBuilder private func glyph(_ mark: CardJourney.CheckMark) -> some View {
        switch mark.tone {
        case .pass: Circle().fill(Theme.phosphor).frame(width: 6, height: 6)
        case .warn: Circle().fill(Theme.amber).frame(width: 6, height: 6)
        case .block: Circle().fill(Theme.alarm).frame(width: 6, height: 6)
        case .skipped: Circle().stroke(Theme.faint, lineWidth: 1).frame(width: 6, height: 6)
        case .repair: Text(mark.text).font(Theme.mono(9)).foregroundStyle(Theme.amber)
        }
    }
}

/// Where a card in Done that is not done yet turns off the journey: the
/// stem under Check bends right into an amber stop, NOT DONE and why
/// (`CardJourney.notDone`) beside it. Laid out in no width of its own, so
/// the words run on under Done's column instead of widening Check's.
struct NotDoneBranch: View {
    let reasons: [String]
    let size: CGFloat

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            NotDoneElbow()
                .stroke(Theme.amber, lineWidth: 2)
                .frame(width: 14, height: 10)
                .padding(.leading, 4)
            Circle().fill(Theme.amber)
                .frame(width: 10, height: 10)
                .padding(.top, 4)
            VStack(alignment: .leading, spacing: 2) {
                Text("NOT DONE")
                    .font(Theme.mono(size, weight: .semibold))
                    .tracking(0.6)
                    .foregroundStyle(Theme.amber)
                ForEach(reasons, id: \.self) { reason in
                    Text(reason)
                        .font(Theme.mono(size))
                        .foregroundStyle(Theme.amber.opacity(0.8))
                }
            }
            .padding(.leading, 6)
            .padding(.top, 2)
            .fixedSize(horizontal: false, vertical: true)
        }
        // Wide enough for its words on a phone (two of Done's columns),
        // in no width of its own on the rail.
        .frame(width: 136, alignment: .leading)
        .frame(width: 0, alignment: .leading)
    }
}

/// The stem's bend: straight down from the top, then right along the
/// middle of the amber stop.
struct NotDoneElbow: Shape {
    func path(in rect: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: 1, y: 0))
        p.addLine(to: CGPoint(x: 1, y: rect.maxY - 1))
        p.addLine(to: CGPoint(x: rect.maxX, y: rect.maxY - 1))
        return p
    }
}

/// One other run's rail (`CardJourney.RunRail`) drawn as the journey is:
/// its kind as the heading, the stops on one line — passed filled and
/// joined, the current one ringed, a stopped one amber, skipped and ahead
/// faint — the stop's word under its name, and the run's own line under
/// the rail.
struct RunRailFace: View {
    let rail: CardJourney.RunRail

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(rail.kind.title)
                .font(Theme.mono(10))
                .tracking(0.8)
                .foregroundStyle(Theme.dim)
            HStack(alignment: .top, spacing: 0) {
                ForEach(rail.stops) { stop in
                    let last = stop.index == rail.stops.count - 1
                    VStack(alignment: .leading, spacing: 3) {
                        HStack(spacing: 0) {
                            dot(stop.mark)
                            if !last {
                                Rectangle()
                                    .fill(stop.mark == .passed ? Theme.phosphor : Theme.hair)
                                    .frame(height: 2)
                            }
                        }
                        .frame(height: 12)
                        Text(stop.label)
                            .font(Theme.mono(10, weight: stop.mark == .current ? .semibold : .regular))
                            .tracking(0.6)
                            .foregroundStyle(color(stop.mark))
                            .lineLimit(1)
                            .minimumScaleFactor(0.7)
                        Text(CardJourney.stopWords(stop, last: last))
                            .font(Theme.mono(10))
                            .foregroundStyle(stop.mark == .current ? Theme.phosphorBright
                                             : (stop.mark == .stopped ? Theme.amber : Theme.dim))
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            if let caption = rail.caption, !caption.isEmpty {
                Text("> " + caption)
                    .font(Theme.mono(11))
                    .foregroundStyle(rail.stops.contains { $0.mark == .stopped }
                                     ? Theme.amber : Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.vertical, 4)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(CardJourney.spoken(rail)
                            + ((rail.caption ?? "").isEmpty ? "" : ". " + (rail.caption ?? "")))
    }

    @ViewBuilder private func dot(_ mark: CardJourney.Mark) -> some View {
        switch mark {
        case .passed:
            Circle().fill(Theme.phosphor).frame(width: 10, height: 10)
        case .current:
            Circle().stroke(Theme.phosphorBright, lineWidth: 2)
                .background(Circle().fill(Theme.bg))
                .frame(width: 12, height: 12)
        case .ahead, .skipped:
            Circle().stroke(Theme.faint, lineWidth: 1).frame(width: 10, height: 10)
        case .stopped:
            Circle().fill(Theme.amber).frame(width: 10, height: 10)
        }
    }

    private func color(_ mark: CardJourney.Mark) -> Color {
        switch mark {
        case .passed: return Theme.phosphor
        case .current: return Theme.phosphorBright
        case .ahead, .skipped: return Theme.faint
        case .stopped: return Theme.amber
        }
    }
}
