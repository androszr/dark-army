import SwiftUI

// The Details page: what left the card's first screen, in groups. Every line
// and every `*_supported` gate moved here from the status panel unchanged in
// what it says.

extension PhoneCardDetailView {
    private func group<Content: View>(_ title: String,
                                      @ViewBuilder _ content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title)
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.muted)
                .accessibilityAddTraits(.isHeader)
            LookCard {
                VStack(alignment: .leading, spacing: 10) { content() }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(title)
    }

    private func line(_ words: String, ink: LookColor = Look.text) -> some View {
        Text(words)
            .lookFont(.body)
            .foregroundStyle(ink)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// A group with nothing to say is not drawn.
    private var hasCostLines: Bool {
        (board.runFiguresSupported && RunFigures.line(card.runFigures) != nil)
            || (board.runHealthSupported && card.runHealth != nil)
            || RunEstimate.line(card.runEstimate) != nil
    }

    private var hasCrewLines: Bool {
        !Specialists.parse(card.workflow).isEmpty || !Specialists.parse(card.agentTrail).isEmpty
            || !Areas.anchor(card.area).isEmpty || !card.leadFace.isEmpty
            || client.snapshot.collaboration != nil
            || !card.accountLine.isEmpty || !card.localLine.isEmpty
    }

    @ViewBuilder
    var detailsPage: some View {
        if card.noWorkDue {
            line(PhoneInbox.nothingToDoDetail(card.noWorkNote), ink: Look.warning)
        }
        if hasCostLines { group("Cost and time") {
            // Drawn only where this Mac says it publishes the figures.
            if board.runFiguresSupported, let figures = RunFigures.line(card.runFigures) {
                line(figures)
            }
            // The Mac's own reading of the run, amber on its `attention` bit.
            if board.runHealthSupported, let health = card.runHealth {
                line(RunHealthLine.text(health),
                     ink: health.attention ? Look.warning : Look.text)
                    .accessibilityLabel(RunHealthLine.spoken(health))
            }
            if let estimate = RunEstimate.line(card.runEstimate) {
                line(estimate, ink: Look.muted)
            }
        } }
        if card.column == "done" || card.mergeFixRunning || !card.mergeLine.isEmpty
            || card.reviewRunning {
        group("Branch and merge") {
            notDoneCallout
            // Where the work lives: its branch, or on main.
            if card.column == "done", let branch = CardMerge.branchLine(
                branch: CardMerge.workBranch(card.worktreeBranch, kind: card.kind),
                mergeState: card.mergeState) {
                line(branch).accessibilityLabel(branch)
            }
            if card.mergeFixRunning {
                line("FIXING… — the card's assistant is settling the merge")
            }
            if board.mergeWritable, !card.mergeLine.isEmpty {
                line(card.mergeLine,
                     ink: CardMerge.stopStates.contains(card.mergeState)
                        ? Look.warning : Look.muted)
                    .accessibilityLabel(card.mergeLine)
            }
            if board.mergeWritable && card.column == "done" && card.reviewMergeRunning {
                PhoneReviewMergeRunning(card: card)
                    .lookFont(.body)
                    .foregroundStyle(Look.muted)
            }
            if board.reviewRunWritable, let verdict = CardMerge.verdictLine(
                verdict: card.reviewVerdict, running: card.reviewRunning,
                current: changes?.review.current ?? true) {
                line(verdict, ink: Look.muted)
            }
        } }
        group("How the run went") {
            // The journey with its check marks; a goal's map is on Summary.
            if card.kind != "goal" {
                JourneyRail(steps: CardJourney.steps(card: card, report: cardFull?.timeline),
                            caption: nil,
                            marks: CardJourney.checkMarks(cardFull?.timeline))
            }
            // Each other run the card goes through, as its own rail.
            ForEach(CardJourney.runRails(
                card: card,
                planner: Specialists.parse(card.agentTrail).contains("bc-planner"),
                report: cardFull?.timeline, deploy: board.deploy)) { rail in
                RunRailView(rail: rail)
            }
            // Its place in a batch — the Mac's line.
            if !card.batchLine.isEmpty {
                line(card.batchLine, ink: card.isBatchWaiting ? Look.muted : Look.text)
                    .accessibilityLabel(card.batchLine)
            }
            if !card.batchPlanningLine.isEmpty {
                line(card.batchPlanningLine, ink: Look.muted)
            }
            if card.isRefining {
                line(card.refineState == "live"
                     ? "refining — answer the interview in the terminal"
                     : "refining — waiting for the session to appear", ink: Look.muted)
            } else if card.linkState == "dispatching" {
                line("starting — waiting for the session to appear", ink: Look.muted)
            }
            preparation
        }
        if hasCrewLines { group("Who worked on it") {
            crewSection
            if client.snapshot.collaboration != nil {
                CollaborationView(client: client, focus: .card(card.id),
                                  initiallyExpanded: true)
            }
            // Which account ran it, the Mac's words; absent on a Main run.
            if !card.accountLine.isEmpty {
                line(card.accountLine, ink: Look.muted)
                    .accessibilityLabel(card.accountLine)
            }
            if !card.localLine.isEmpty {
                line(card.localLine, ink: Look.muted)
                    .accessibilityLabel(card.localLine)
            }
        } }
        group("Where it came from") {
            if card.isScout { LookTag(words: "Scout") }
            let meta = [card.project, card.model, card.effort]
                .filter { !$0.isEmpty }.joined(separator: " · ")
            if !meta.isEmpty { line(meta, ink: Look.muted) }
            if card.withPartner { line("Runs with a partner", ink: Look.muted) }
            if !BoardFacets.addedLine(card.source).isEmpty {
                HStack(spacing: 6) {
                    if !BoardFacets.authorFace(card.author).isEmpty {
                        // Dark Army's own card wears Dark Army's own face.
                        LookFace(slug: BoardFacets.authorFace(card.author),
                                 state: .quiet, size: 24)
                    }
                    line(BoardFacets.addedLine(card.source), ink: Look.muted)
                }
            }
            if !BoardFacets.addedWhen(card.createdAt).isEmpty {
                line(BoardFacets.addedWhen(card.createdAt), ink: Look.muted)
            }
            // How much the change can hurt, the word first.
            if let risk = ChangeRiskLabel.text(card.changeRisk) {
                line(risk, ink: ChangeRiskLabel.warns(card.changeRisk)
                     ? Look.warning : Look.muted)
                    .accessibilityLabel(ChangeRiskLabel.spoken(card.changeRisk) ?? risk)
            }
            // An agent-filed bug report's place on GitHub.
            if let issue = card.issue {
                if !issue.line.isEmpty { line(issue.line, ink: Look.muted) }
                if let url = issue.link {
                    Link(issue.number > 0 ? "GitHub issue #\(issue.number)" : "GitHub issue",
                         destination: url)
                        .lookFont(.body)
                        .frame(minHeight: Look.Size.target)
                }
            }
        }
        if !card.dependencies.isEmpty || !card.dependentsLine.isEmpty {
            group("Waits on") { dependenciesSection }
        }
    }

    /// Why a Done card is not done (`CardMerge.notDoneReasons`, byte-equal
    /// with the Mac's).
    @ViewBuilder
    private var notDoneCallout: some View {
        let reasons = CardMerge.notDoneReasons(
            column: card.column,
            branch: CardMerge.workBranch(card.worktreeBranch, kind: card.kind),
            mergeState: card.mergeState, manualDue: card.manualCheckDue,
            fixRunning: card.mergeFixRunning,
            reviewMergeRunning: card.reviewMergeRunning,
            reviewMergePlace: card.reviewMergePlace,
            reviewRunning: card.reviewRunning, verdict: card.reviewVerdict,
            mergeIsYours: showsMerge && !showsReviewMerge,
            limitsStop: card.limitsStop)
        if !reasons.isEmpty {
            line("Not done yet — why", ink: Look.warning)
            ForEach(reasons, id: \.headline) { reason in
                VStack(alignment: .leading, spacing: 3) {
                    line(reason.headline)
                    line(reason.detail, ink: Look.muted)
                    line("→ " + reason.next, ink: Look.accent)
                }
                .accessibilityElement(children: .combine)
            }
        }
    }

    /// Which preparation step the card is on, or where it stopped, and the
    /// dispatch refusal with its Retry.
    @ViewBuilder
    private var preparation: some View {
        if let prep = card.worktreePrepare, !prep.line.isEmpty {
            if !prep.failed, prep.stepStartedAt > 0 {
                TimelineView(.periodic(from: .now, by: 1)) { context in
                    let words = PrepareClock.line(
                        prep.line, running: true, startedAt: prep.stepStartedAt,
                        now: context.date.timeIntervalSince1970)
                    Text(words)
                        .lookFont(.body)
                        .monospacedDigit()
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityLabel(words)
                }
            } else {
                line(prep.line, ink: Look.muted)
                    .accessibilityLabel(prep.line)
            }
        }
        if !card.dispatchError.isEmpty {
            line(card.dispatchError, ink: Look.warning)
            if let prep = card.worktreePrepare, prep.failed, prep.retry {
                DecryptButton("Retry") { retryPreparation(ownTerminal: prep.ownTerminal) }
                    .buttonStyle(.look(.plain, .small))
                    .accessibilityLabel("Retry")
            }
        }
    }

    /// The crew with names, drawn nothing at all where the card has neither
    /// declared nor run anything.
    @ViewBuilder
    private var crewSection: some View {
        let workflow = Specialists.parse(card.workflow)
        let trail = Specialists.parse(card.agentTrail)
        if !workflow.isEmpty || !trail.isEmpty || !card.area.isEmpty {
            CrewBand(workflow: workflow, trail: trail, live: liveStageNames,
                     crew: card.crew, lead: card.area, promised: card.leadFace,
                     style: .grid)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(CrewBand.caption(workflow: workflow, trail: trail,
                                                     live: liveStageNames,
                                                     crew: card.crew, lead: card.area,
                                                     promised: card.leadFace))
        }
    }

    /// The cards this one waits on, one row each — the title, the Mac's met
    /// bit as a word, and a remove where this Mac takes the write — then the
    /// Mac's Unblocks line, verbatim.
    @ViewBuilder
    var dependenciesSection: some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(card.dependencies) { dep in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    line(dep.title.isEmpty ? "untitled" : dep.title)
                    Text(Self.dependencyWord(dep))
                        .lookFont(.fine)
                        .foregroundStyle(dep.met ? Look.accent : Look.muted)
                    if board.dependenciesSupported {
                        DecryptButton {
                            setDependencies(card.linkedIds.filter { $0 != dep.id })
                        } label: {
                            Image(systemName: "xmark")
                                .accessibilityHidden(true)
                                .frame(minWidth: Look.Size.target,
                                       minHeight: Look.Size.target)
                        }
                        .buttonStyle(.plain)
                        .foregroundStyle(Look.accent)
                        .disabled(sending)
                        .accessibilityLabel("Stop waiting on \(dep.title.isEmpty ? "untitled" : dep.title)")
                    }
                }
            }
            if !card.dependentsLine.isEmpty {
                line(card.dependentsLine, ink: Look.muted)
            }
        }
    }

    /// The Mac's word for the row; the fallback is for an older Mac that
    /// sends none. `met` is never re-derived here.
    static func dependencyWord(_ dep: CardDependency) -> String {
        if !dep.word.isEmpty { return dep.word }
        if dep.column == "done" { return "done" }
        return dep.met ? "check pending" : "not yet"
    }

    /// Write the whole list, guarded at the revision of the copy on screen.
    func setDependencies(_ ids: [String]) {
        let live = card
        Task {
            let result = await send(PhoneActions.boardUpdate,
                                    ["card_id": live.id,
                                     "blocked_by": ids.joined(separator: "\n"),
                                     "expected_revision": String(live.revision)],
                                    as: .dependencies)
            apply(result)
        }
    }
}
