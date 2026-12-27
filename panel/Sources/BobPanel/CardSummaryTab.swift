import AppKit
import SwiftUI

// The Summary page of a card window: where the card stands, what it asks and
// what it is.

extension CardWindowView {
    /// The seven readiness checks of a goal card waiting to start, right
    /// under the header where START is: the daemon's line, then each check
    /// as a mark, its label, its state in words, its detail and its fix. A
    /// warning that never gates; not a `CardSections` section.
    func readinessBlock(_ readiness: ProjectReadiness) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(readiness.line)
                .font(Theme.Text.meta.prose(.semibold))
                .foregroundStyle(readiness.warn ? Theme.amber : Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
            ForEach(readiness.items) { item in
                VStack(alignment: .leading, spacing: 1) {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text(item.passes ? "✓" : "✗")
                            .foregroundStyle(item.passes ? Theme.phosphor : Theme.amber)
                        Text("\(item.label) · \(item.stateWord)")
                            .foregroundStyle(Theme.text)
                    }
                    if !item.detail.isEmpty {
                        Text(item.detail)
                            .foregroundStyle(Theme.muted)
                            .padding(.leading, 18)
                    }
                    if !item.passes, !item.fix.isEmpty {
                        Text(item.fix)
                            .foregroundStyle(Theme.muted)
                            .padding(.leading, 18)
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityElement(children: .combine)
            }
            // The hard rules' line and the press that opens the list, the
            // same count the Settings row and the tile show.
            if let rules = readiness.rules, rules.hasLine {
                HardRulesLine(rules: rules) {
                    requestHardRules(root: readiness.root, via: "card_window")
                }
            }
        }
        .font(Theme.Text.meta.prose())
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 20)
        .padding(.vertical, 6)
    }

    /// The question a Reopen asks, or the words already waiting for the next
    /// Start with their Edit and Remove.
    @ViewBuilder
    func anotherPass(_ live: BoardCard) -> some View {
        if state.reopenAsk == live.id {
            ChangeRequestBox(card: live, state: state, client: client,
                             dictation: feed.dictation.available)
                .id(live.id)
        } else if !live.changeRequest.isEmpty,
                  live.column != BoardColumn.done.rawValue {
            VStack(alignment: .leading, spacing: 4) {
                Text(AnotherPass.waitingHeading)
                    .font(Theme.Text.meta.prose(.semibold))
                    .foregroundStyle(Theme.muted)
                WaitingWords(words: live.changeRequest)
                HStack(spacing: 12) {
                    Button("Edit") { state.askReopen(live) }
                        .buttonStyle(.link)
                        .clickable()
                        .reportsKeyboardFocus()
                    Button("Remove") {
                        state.reopenDrafts[live.id] = nil
                        state.sendChangeRequest(live, text: "", client: client)
                    }
                    .buttonStyle(.link)
                    .clickable()
                    .reportsKeyboardFocus()
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 20)
            .padding(.vertical, 8)
        }
    }

    /// Where an agent-filed bug report stands on GitHub: the daemon's own
    /// sentence verbatim, a link once it is open, and **Open as GitHub issue**
    /// (armed, then confirmed) while it still waits or failed. Absent for a
    /// card with no report; nothing here is derived from the card's state.
    @ViewBuilder
    func issueBlock(_ live: BoardCard, _ issue: CardIssue) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            if !issue.line.isEmpty {
                Text(issue.line)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let url = issue.link {
                Link(issue.number > 0 ? "GitHub issue #\(issue.number)" : "GitHub issue",
                     destination: url)
                    .font(Theme.mono(11))
                    .clickable()
            }
            if issue.canOpen {
                Button("Open as GitHub issue") { model.ask = publishAsk(live) }
                    .buttonStyle(.plain)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.phosphor)
                    .clickable()
                    .lookAsk($model.ask)
            }
            if !issueNote.isEmpty {
                Text(issueNote)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// `BoardCardView.canRetool`: the assistant is still the person's to
    /// choose until a session is bound or being bound.
    func canRetool(_ live: BoardCard) -> Bool {
        live.sessionId.isEmpty && !live.isDispatching
    }

    /// The inert word for the assistant where the marks cannot show the
    /// truth — nothing on offer, or a name no longer offered — and for a
    /// bound card whose assistant has no mark.
    func toolRecordChip(_ live: BoardCard) -> some View {
        Text(live.tool.isEmpty ? ProviderChoice.nobody : live.tool)
            .font(Theme.mono(10))
            .foregroundStyle(Theme.faint)
            .padding(.horizontal, 4)
            .padding(.vertical, 2)
            .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
            .accessibilityLabel(ProviderChoice.groupLabel)
            .accessibilityValue(ProviderChoice.value(
                selected: live.tool,
                name: ProviderMark.displayName))
    }

    /// The tile's `setTool`, on the live card: `tool` alone — the store
    /// clears a now-wrong model itself — **guarded at the draft's own
    /// revision**, through the one client seam that parses the reply's
    /// `revision` (`outcomeWrite`; `post()` does not). Then the footer's
    /// draft is brought up to date from **the reply**, because Save sends
    /// `draft.tool` at `draft.revision` and this write moved both; without
    /// that a Save after a pick is refused as somebody else's change.
    ///
    /// Never the snapshot's `now.revision`: that is the card's *latest*
    /// number, whatever the phone wrote since the window opened, and
    /// adopting it would carry the open-time title past the daemon's
    /// `CARD_CHANGED_REFUSAL` on the next Save. A pick judged against a
    /// moved card is refused the same way a Save is — `model.changedAt`
    /// arms **Save anyway**, the draft is left alone — and only a landed
    /// pick clears that arm.
    /// A press on the row, turned into the card's (tool, model) pair by
    /// `ProviderChoice.write`: Local is Claude on a local model.
    func pickAssistant(_ live: BoardCard, _ picked: String) {
        guard let write = ProviderChoice.write(picked: picked, tool: live.tool,
                                               model: live.model,
                                               localModels: board.localModels)
        else { return }
        setTool(live, write.tool, model: write.model)
    }

    func setTool(_ live: BoardCard, _ tool: String, model: String = "") {
        let retooled = tool != live.tool
        if !retooled && model == live.model { return }
        // `tool` alone for an ordinary pick — the store clears the model on
        // a retool. A local choice, or Claude from Local, names the model.
        if ProviderChoice.isLocalModel(model) {
            PanelAnalytics.track("local_model_chosen",
                                 ["surface": "card", "backend": "ollama"])
        }
        var sent: [String: String] = [:]
        if retooled { sent["tool"] = tool }
        if !retooled || !model.isEmpty { sent["model"] = model }
        state.disarm()
        Task { @MainActor in
            var result = await client.outcomeWrite(
                action: "board_update", cardId: live.id,
                fields: sent.merging(
                    ["expected_revision": String(editor.draft.revision)]) { a, _ in a })
            // A different field changed on the Mac: merge and resend once.
            if let second = await self.model.mergedResend(
                sent: sent, first: result, client: client) {
                result = second
            }
            await client.refresh()
            if result.ok { state.clearRefusal(live.id) } else { state.refuse(live.id, result.detail) }
            if result.isCardChangedRefusal {
                self.model.changedAt = result.currentRevision
                return
            }
            guard result.ok else { return }
            editor.draft.tool = tool
            editor.seeded["tool"] = tool
            editor.draft.model = model
            editor.draft.effort = ""
            if !editor.seeded.isEmpty {
                editor.seeded["tool"] = tool
                editor.seeded["model"] = model
                editor.seeded["effort"] = ""
            }
            if let revision = result.cardRevision {
                editor.draft.revision = revision
            }
            self.model.changedAt = nil
        }
    }

    /// One line about where the card stands, always present: the rule's
    /// sentence for the stage — the shared check line on a card waiting on
    /// one — then the session's own state while it runs. The dispatch
    /// refusal stays in the footer, where it already is.
    @ViewBuilder
    var statusSection: some View {
        if let live {
            Text(stage == .manualCheck ? CardSections.statusLine
                                       : CardSections.stateWords(
                                            for: stage, linked: !live.linkState.isEmpty,
                                            working: live.beingWorked != false))
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(stage == .manualCheck ? Theme.amber : Theme.phosphor)
                .fixedSize(horizontal: false, vertical: true)
            if live.noWorkDue {
                // The planner's own reason, under the state; Delete leads.
                Text("Nothing to do — \(live.noWorkNote)")
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // The daemon's words about the card's folder, and about the goal
            // it belongs to. The tile says one state, so these are read here.
            if !live.worktreeNote.isEmpty {
                Text(live.worktreeNote)
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !live.goalLine.isEmpty {
                Text(live.goalLine)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(Theme.accent)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !live.goalMark.isEmpty {
                Text(live.goalMark)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(live.goalMarkTone == "warn" ? Theme.amber
                                     : live.goalMarkTone == "quiet" ? Theme.muted
                                     : Theme.accent)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // In Done but not done: the root cause, first thing under the
            // state, so the journey's NOT DONE stop is never the only word.
            notDoneCallout(live)
            if stage == .running, let (row, bucket) = agent(for: live.sessionId) {
                HStack(spacing: 5) {
                    StateMarkView(mark: AgentStateMark(bucket: bucket), size: 12)
                    Text((row.nickname.isEmpty
                          ? String(row.sessionId.prefix(8)) : row.nickname)
                         + " — " + bucketLabel(row, bucket))
                        .font(.system(size: 12))
                        .foregroundStyle(AgentStateMark(bucket: bucket)
                            .map(StateMarkView.colour) ?? Theme.muted)
                }
            }
            // The tile's refining line, from the one rule on the model: the card
            // stays in Prep for the whole refinement and "Not planned yet" above
            // says nothing about it. Snapshot only — the window has no
            // optimistic press to draw. The caret is the tile's; `.id` pins the
            // wait to the card (`test_agent_chatter.py`).
            if !live.refiningLine.isEmpty {
                HStack(spacing: 5) {
                    AgentChatterView(.caret, wait: .refining, seed: live.id,
                                     spoken: "Refining this card")
                        .id(live.id)
                    Text(live.refiningLine)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            // Which card of a refinement batch this is — the tile's own
            // `batchPlanningLine`, gated on refining in Prep by the rule itself.
            // Never beside `batchLine`: the daemon's `batch` mark is absent on a
            // refining card. The unplanned note is `dispatchError`, drawn once in
            // the footer, where it already is.
            if !live.batchPlanningLine.isEmpty {
                Text(live.batchPlanningLine)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(live.batchPlanningLine)
            }
            // What the last MERGE press came to and the review's verdict —
            // the daemon's words, verbatim, as the card face draws them.
            // Where the work lives: its branch, or on main (kept or gone).
            if live.column == BoardColumn.done.rawValue, let line = CardMerge.branchLine(
                branch: CardMerge.workBranch(live.worktreeBranch, kind: live.kind), mergeState: live.mergeState) {
                Text(line)
                    .font(.system(size: 12, design: .monospaced))
                    .foregroundStyle(live.mergeState == "merged" ? Theme.phosphor : Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
            if live.mergeFixRunning {
                Text("Fixing… — the card's assistant is settling the merge")
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.phosphor)
            }
            if !live.mergeLine.isEmpty {
                Text(live.mergeLine)
                    .font(.system(size: 12))
                    .foregroundStyle(CardMerge.stopStates
                        .contains(live.mergeState) ? Theme.amber : Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // A merge nobody reviewed is a quiet button here and asks first;
            // the usual way is the row's Review & merge.
            if CardOffers(card: live, board: BoardChrome(board)).merge {
                Button(live.reviewVerdict.isEmpty ? "Merge without a review\u{2026}" : "Merge") {
                    actions.press(.merge, live, via: .cardWindow)
                }
                .controlSize(.small)
                .clickable()
            }
            if let verdict = CardMerge.verdictLine(
                verdict: live.reviewVerdict, running: live.reviewRunning,
                current: changes?.review.current ?? true) {
                Text(verdict)
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // The journey and each other run's own rail (Prep, Review &
            // merge, Deploy), the opened tile's drawing, timed off the
            // timeline this window already read; its open line is drawn
            // in the TIMELINE section, so the rail reads nothing itself.
            if live.isGoal {
                // A goal card draws its mission map instead: the route,
                // what runs now, what was done and what is ahead.
                GoalMissionBand(client: client, card: live)
            } else {
                CardJourneyRail(client: client, card: live, held: timeline, fetches: false)
                    .glassPlate()
            }
            // The card face's cost-and-time line, under the status here:
            // `RunFigures.line`, absent where the card has never run.
            // The SCOUT tag is the header's chip.
            if let figures = RunFigures.line(live.runFigures) {
                Text(figures)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(figures)
            }
            // And the tile's run-health line, for every stage where the
            // card carries a reading — the same `RunHealthLine.text`, the
            // same figures, amber on the daemon's `attention` bit.
            if let health = live.runHealth {
                Text(RunHealthLine.text(health))
                    .font(Theme.mono(11))
                    .foregroundStyle(health.attention ? Theme.amber : Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(RunHealthLine.spoken(health))
            }
            // How much the change can hurt — the same `ChangeRiskLabel.text`
            // as the tile, word first, amber on sensitive; absent when none.
            if let risk = ChangeRiskLabel.text(live.changeRisk) {
                Text(risk)
                    .font(Theme.mono(11))
                    .foregroundStyle(ChangeRiskLabel.warns(live.changeRisk) ? Theme.amber : Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(ChangeRiskLabel.spoken(live.changeRisk) ?? risk)
            }
            // Which Claude account ran it, verbatim; absent on a Main run.
            if !live.accountLine.isEmpty {
                Text(live.accountLine)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // The local model's own line, verbatim; absent on every other card.
            if !live.localLine.isEmpty {
                Text(live.localLine)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// Why a Done card is not done (`CardMerge.notDoneReasons`): an amber
    /// box, one block per cause — what is wrong, why, and what to press.
    @ViewBuilder
    func notDoneCallout(_ live: BoardCard) -> some View {
        let reasons = CardMerge.notDoneReasons(
            column: live.column, branch: CardMerge.workBranch(live.worktreeBranch, kind: live.kind),
            mergeState: live.mergeState, manualDue: live.manualCheckDue,
            fixRunning: live.mergeFixRunning,
            reviewMergeRunning: live.reviewMergeRunning,
            reviewMergePlace: live.reviewMergePlace,
            reviewRunning: live.reviewRunning, verdict: live.reviewVerdict,
            mergeIsYours: mergeOffered(live) && !reviewMergeOffered(live))
        if !reasons.isEmpty {
            VStack(alignment: .leading, spacing: 10) {
                Text("NOT DONE YET — WHY")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.amber)
                ForEach(reasons, id: \.headline) { reason in
                    VStack(alignment: .leading, spacing: 3) {
                        Text(reason.headline)
                            .font(.system(size: 14, weight: .semibold))
                            .foregroundStyle(Theme.text)
                        Text(reason.detail)
                            .font(.system(size: 12))
                            .foregroundStyle(Theme.muted)
                        Text("→ " + reason.next)
                            .font(.system(size: 12, weight: .medium))
                            .foregroundStyle(Theme.phosphor)
                    }
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
                    .accessibilityElement(children: .combine)
                }
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 8).fill(Theme.amber.opacity(0.08)))
            .overlay(RoundedRectangle(cornerRadius: 8)
                .strokeBorder(Theme.amber.opacity(0.6), lineWidth: 1))
            .padding(.vertical, 4)
        }
    }

    // MARK: - The one next action

    /// The assistant's own claim that the work is done, and the sentence it made
    /// it with.
    ///
    /// The sheet is where somebody goes to decide whether to press **Reopen**,
    /// and this note is the whole input to that decision — a card that reads
    /// "closed by a3f1c2d4" in the column and nothing more gives them nothing
    /// to weigh. Drawn only on a card an assistant closed; one a human dragged
    /// across shows nothing here, which is the difference worth seeing.
    ///
    /// Untrusted text, written by an agent through a socket that authenticates
    /// nothing: a plain `Text`, no link handling and no markdown, exactly the
    /// treatment the prompt preview already gets.
    @ViewBuilder
    var closeSignature: some View {
        if let live, live.isAgentClosed {
            VStack(alignment: .leading, spacing: 3) {
                let name = live.closedByName.isEmpty ? live.closedBy : live.closedByName
                HStack(spacing: 6) {
                    AvatarView(character: Cast.character(forNickname: name),
                               state: .sleep, size: 20)
                    Text("Closed by \(name)")
                        .font(.system(size: 11, weight: .semibold))
                }
                Text(live.closeNote)
                    .font(.system(size: 12))
                    .fixedSize(horizontal: false, vertical: true)
                // The run's own path, composed by the daemon from closed
                // words (`card_run_steps.run_path`): verbatim, plain text.
                if let line = timeline?.runPath?.line, !line.isEmpty {
                    Text(line)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if let evidence, evidence.available {
                    CardEvidenceView(evidence: evidence)
                }
                Text("The assistant that did this card said so itself. Dark Army "
                     + "checked nothing — Reopen sends it back and throws the "
                     + "claim away.")
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.subtle)
                    .fixedSize(horizontal: false, vertical: true)
                if live.awaitsReview {
                    // Reading and acting on a close are one surface, like
                    // Delete and Done: the same Reviewed press the card face
                    // offers, unarmed for the same reason — nothing is
                    // destroyed, the name and the note above stay drawn.
                    // On a Done card the band draws it instead, so this is
                    // the ended-stage copy under MORE.
                    Button(CardVerbWords.title(.markRead)) {
                        actions.press(.markRead, live, via: .cardWindow)
                    }
                        .buttonStyle(.link)
                        .font(.system(size: 11))
                        .clickable()
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    /// The partner switch shows on a build card that has not started: kind
    /// `""`, in Prep or Backlog, with no session yet.
    func canPartner(_ live: BoardCard) -> Bool {
        board.partnerSupported
            && live.kind.isEmpty
            && (live.column == BoardColumn.prep.rawValue
                || live.column == BoardColumn.backlog.rawValue)
            && live.sessionId.isEmpty
            && !live.isDispatching
    }

    func setStepModel(_ live: BoardCard, to model: String) {
        state.clearRefusal(live.id)
        if board.isLocal(model) {
            PanelAnalytics.track("local_model_chosen",
                                 ["surface": "goal_steps", "backend": "ollama"])
        }
        Task { @MainActor in
            let result = await client.boardStepModel(live.id, model: model)
            if !result.ok { state.refuse(live.id, result.detail) }
            await client.refresh()
        }
    }

    func setWithPartner(_ live: BoardCard, on: Bool) {
        state.clearRefusal(live.id)
        Task { @MainActor in
            let result = await client.boardWithPartner(live.id, on: on)
            if !result.ok { state.refuse(live.id, result.detail) }
            await client.refresh()
        }
    }

    /// The scout's report, `planSection`'s twin and the reason a scout card
    /// exists: the rendered document, its path, Open in editor, and — on a
    /// Done scout — Promote, the one verb a report asks for. Before the
    /// scout has come back the section says so in a sentence, so the wait
    /// between Start and the attach reads as expected rather than as a miss
    /// (the 21 Sep 2026 "Before open report" complaint). Reads through
    /// `BoardDocuments.resolve` / `read` exactly as the plan does: one rule
    /// for "read a file a card points at safely".
    @ViewBuilder
    var reportSection: some View {
        if let live, live.isScout {
            VStack(alignment: .leading, spacing: 6) {
                Text("Report")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                // The verdict the daemon stored at the attach, in full,
                // above the report — drawn even where the file has moved,
                // because the stored line is the point. `ScoutVerdictLine`
                // is the wording the tile and the phone share.
                if !live.reportPath.isEmpty,
                   let verdict = ScoutVerdictLine.text(
                       verdict: live.reportVerdict,
                       recommendation: live.reportRecommendation) {
                    Text(verdict)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.phosphor)
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                        .accessibilityLabel(ScoutVerdictLine.spoken(
                            verdict: live.reportVerdict,
                            recommendation: live.reportRecommendation))
                }
                if live.reportPath.isEmpty {
                    Text(live.column == BoardColumn.inProgress.rawValue
                         ? "Scouting — the report lands here when the investigation finishes."
                         : "No report yet — the scout writes one when it is started.")
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.muted)
                } else if let reportText {
                    ScrollView {
                        DocumentProseView(source: reportText, base: 11, reader: .cardReport)
                            .equatable()
                            .padding(8)
                    }
                    .frame(height: 240)
                    .overlay(Rectangle()
                        .strokeBorder(Theme.hair, lineWidth: 1))
                    HStack(spacing: 10) {
                        Button("Open in editor") { revealInEditor(live.reportPath) }
                            .buttonStyle(.borderless)
                            .controlSize(.small)
                            .font(.system(size: 10))
                            .clickable()
                        if CardOffers(card: live, board: BoardChrome(board)).promote {
                            Button(CardVerbWords.title(.promote)) {
                                actions.press(.promote, live, via: .cardWindow)
                            }
                                .buttonStyle(.borderless)
                                .controlSize(.small)
                                .font(.system(size: 10))
                                .clickable()
                                .accessibilityLabel("Promote this report to a build card")
                        }
                        Text(BoardDocuments.display(live.reportPath, root: live.root))
                            .font(.system(size: 10, design: .monospaced))
                            .foregroundStyle(Theme.muted)
                            .textSelection(.enabled)
                    }
                } else if reportMissing {
                    Text("The report file is not where the card says it is.")
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.attention)
                    Text(live.reportPath)
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundStyle(Theme.muted)
                        .textSelection(.enabled)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    /// Through the daemon (`GET /api/manual-checks?path=`), never a file
    /// read on the main thread: the daemon's read is non-blocking and
    /// refuses a FIFO or a link, and it applies the same place and shape
    /// rule the press does, so "cannot be read" here is exactly "Passed /
    /// Failed would be refused".
    func loadManualCheck() async {
        manualCheckText = nil
        manualCheckMissing = false
        manualCheckReason = ""
        manualCheckFetchFailed = false
        guard let live, !live.manualCheckPath.isEmpty else { return }
        let path = live.manualCheckPath
        let document = await client.manualCheckText(path: path)
        guard self.live?.manualCheckPath == path else { return }
        guard let document else {
            manualCheckFetchFailed = true
            return
        }
        if document.available {
            manualCheckText = document.text
        } else {
            manualCheckMissing = true
            manualCheckReason = document.reason
        }
    }

    func loadReport() {
        reportText = nil
        reportMissing = false
        guard let live, !live.reportPath.isEmpty else { return }
        guard let resolved = BoardDocuments.resolve(live.reportPath,
                                                    root: live.root),
              let text = BoardDocuments.read(resolved) else {
            reportMissing = true
            return
        }
        reportText = text
    }

    func bucketLabel(_ row: Agent, _ bucket: String) -> String {
        switch bucket {
        case "running", "waiting", "sleeping":
            return AgentStateMark(bucket: bucket)?.word ?? "idle"
        default: return row.alive == true ? "quiet" : "finished"
        }
    }

    /// Where this card sits in its project's pipeline, and the one way out.
    ///
    /// Unarmed, unlike Delete and Stop and Wrap up: taking a card out of the
    /// queue destroys nothing and the undo is pressing Start again. An arm on
    /// a reversible verb teaches people to press twice, which is what makes
    /// the arms on the irreversible ones stop working.
    ///
    /// What the card is waiting for is Dark Army's own sentence, through
    /// `BoardCard.queuedLine(autostart:)` — the one wording, shared with the
    /// tile, so the window and the board cannot say different things.
    @ViewBuilder
    var queueSection: some View {
        if let live, live.isQueued {
            VStack(alignment: .leading, spacing: 6) {
                Divider()
                CardSectionTitle("QUEUED", tint: Theme.muted)
                // Take out of line is the row's.
                Text(live.queuedLine(autostart: board.autostartEnabled))
                    .font(.system(size: 11))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// The cards this one waits on, one row each — the title, the daemon's
    /// met bit as a word, and ✕ to stop waiting on it — then the daemon's
    /// Unblocks line verbatim, then **Add…**: this project's other cards
    /// that are not Done and not already listed. Every change writes the
    /// whole list through `setDependencies`; the daemon refuses a loop, a
    /// self-wait and another project in words, drawn on the refusal line.
    @ViewBuilder
    var dependenciesSection: some View {
        if let live {
            VStack(alignment: .leading, spacing: 6) {
                Divider()
                CardSectionTitle(CardSections.Section.dependencies.rawValue, tint: Theme.muted)
                DependencyEditor(
                    selected: Binding(
                        get: { live.linkedIds.joined(separator: "\n") },
                        set: { setDependencies(live, BoardCard.stages($0)) }),
                    root: live.root, cards: board.cards, selfId: live.id,
                    resolved: live.dependencies,
                    canAdd: live.column != "done",
                    onOpen: { id in
                        guard let card = board.cards.first(where: { $0.id == id })
                        else { return }
                        state.openEditor(card, client: client)
                    },
                    canOpen: model.editedFields(live).isEmpty)
                if !live.dependentsLine.isEmpty {
                    Text(live.dependentsLine)
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if live.dependencies.isEmpty, live.dependents.isEmpty,
                   live.column == "done" || dependencyChoices(live).isEmpty {
                    Text("Waits on nothing.")
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.muted)
                }
            }
        }
    }

    /// What **Add…** offers: this project's other cards, none in Done, none
    /// already listed, and nothing once the list holds the store's eight.
    func dependencyChoices(_ live: BoardCard) -> [BoardCard] {
        BoardCard.dependencyChoices(for: live, in: board.cards)
    }

    /// Write this card's whole dependency list — `setTool`'s route exactly:
    /// `board_update` through `outcomeWrite`, guarded at the draft's own
    /// revision, the draft then brought up to date from the reply so the
    /// next Save is not refused as somebody else's change. The ids ride as
    /// one newline-joined string, the store's own shape.
    func setDependencies(_ live: BoardCard, _ ids: [String]) {
        state.disarm()
        Task { @MainActor in
            // `blocked_by` is not among the Mac's stated fields, so a
            // refusal here can never merge (the editor was seeded with no
            // copy of it). No `mergedResend` either: it would only count a
            // `collided` merge that was never possible.
            let result = await client.outcomeWrite(
                action: "board_update", cardId: live.id,
                fields: ["blocked_by": ids.joined(separator: "\n"),
                         "expected_revision": String(editor.draft.revision)])
            await client.refresh()
            if result.ok { state.clearRefusal(live.id) } else { state.refuse(live.id, result.detail) }
            if result.isCardChangedRefusal {
                model.changedAt = result.currentRevision
                return
            }
            guard result.ok else { return }
            if let revision = result.cardRevision {
                editor.draft.revision = revision
            }
            model.changedAt = nil
        }
    }

    /// The hand-check the session that did the work handed back, and the one
    /// press that ends it.
    ///
    /// Unarmed, `queueSection`'s reason: the person pressing this has just
    /// done the chore, and an arm on a verb that follows a chore teaches
    /// people to press twice — which is what makes the arms on Delete and Stop
    /// stop working. It does destroy a note, and the undo is that the session
    /// can say it again.
    ///
    /// Above the danger zone rather than below it: this is the reason the
    /// sheet was opened on a flagged card, and Delete stays last on every
    /// surface that offers it.
    /// The unconditional flag deliberately, never the card's `manualCheckDue`:
    /// the card and the rail hide the line while the assistant is working,
    /// but a person who opened the detail may read and clear a stale note at
    /// any time. The undo is the same one the button already has — the
    /// session can say it again.
    @ViewBuilder
    var manualCheckSection: some View {
        if let live, live.needsManualCheck {
            VStack(alignment: .leading, spacing: 6) {
                Divider()
                CardSectionTitle("MANUAL CHECK NEEDED", tint: Theme.amber)
                // As written, verbatim and unparsed. The steps are somebody's
                // sentences about their own work — numbering them again here,
                // or reflowing them into a list, would be this view inventing
                // structure it cannot know is there.
                Text(live.manualSteps)
                    .font(.system(size: 11))
                    .foregroundStyle(Theme.muted)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                if !live.manualCheckPath.isEmpty && !manualCheckMissing {
                    manualCheckFile(live)
                } else {
                    if !live.manualCheckPath.isEmpty {
                        // The file the card names cannot be served any
                        // more, so Passed / Failed would be refused: say
                        // why, and offer Mark checked instead.
                        Text(manualCheckReason.isEmpty
                             ? "The check file cannot be read."
                             : "The check file cannot be read — \(manualCheckReason).")
                            .font(.system(size: 11))
                            .foregroundStyle(Theme.attention)
                            .textSelection(.enabled)
                    }
                    manualClearRow(live)
                }
            }
        }
    }

    /// The one-way question a session parked on this card, at the top of the
    /// card: the question as written (selectable, unparsed), a multi-line
    /// field and **Answer** — one press, disabled while the field is empty.
    /// Once answered the section reads "You answered: …" dimmed, with no
    /// field. The press carries the question it drew, so an answer to a
    /// question that has since changed is refused rather than misapplied.
    /// Answering starts nothing: the person still presses Start. An answer the
    /// daemon says did not arrive carries its sentence and a quiet Send again.
    @ViewBuilder
    var decisionSection: some View {
        if let live, !live.decisionQuestion.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Divider()
                CardSectionTitle(live.decisionDue ? "DECISION NEEDED" : "DECISION",
                                 tint: live.decisionDue ? Theme.amber : Theme.dim)
                Text(live.decisionQuestion)
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.text)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                if live.decisionDue {
                    TextEditor(text: $model.answer)
                        .focused($answerFocused)
                        .font(.system(size: 12))
                        .frame(height: 56)
                        .scrollContentBackground(.hidden)
                        .padding(4)
                        .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
                        .accessibilityLabel("Your answer")
                    HStack(spacing: 10) {
                        Button("Answer") { answerDecision(live) }
                            .buttonStyle(AlarmOutline(variant: live.decisionDue ? .primary : .quiet))
                            .controlSize(.small)
                            .disabled(decisionSending
                                      || model.answer.trimmingCharacters(
                                          in: .whitespacesAndNewlines).isEmpty)
                            .clickable()
                        Text("Starts nothing — press Start when you are ready.")
                            .font(.system(size: 10))
                            .foregroundStyle(Theme.muted)
                        Spacer()
                    }
                } else if !live.decisionAnswer.isEmpty {
                    Text("You answered: \(live.decisionAnswer)")
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.dim)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                    if !live.decisionUndelivered.isEmpty {
                        Text(live.decisionUndelivered)
                            .font(.system(size: 11))
                            .foregroundStyle(Theme.amber)
                            .textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true)
                        Button("Send again") { resendDecision(live) }
                            .buttonStyle(AlarmOutline(variant: .quiet))
                            .controlSize(.small)
                            .disabled(decisionSending)
                            .clickable()
                    }
                }
            }
        }
    }

    func resendDecision(_ live: BoardCard) {
        let id = live.id
        let question = live.decisionQuestion
        let answer = live.decisionAnswer
        decisionSending = true
        state.clearRefusal(id)
        Task { @MainActor in
            let result = await client.resendDecision(
                cardId: id, answer: answer, expectedQuestion: question)
            decisionSending = false
            if !result.ok { state.refuse(id, result.detail) }
            await client.refresh()
        }
    }

    func answerDecision(_ live: BoardCard) {
        let id = live.id
        let question = live.decisionQuestion
        let answer = model.answer
        decisionSending = true
        Task { @MainActor in
            let result = await client.answerDecision(
                cardId: id, answer: answer, expectedQuestion: question)
            decisionSending = false
            if result.ok {
                model.answer = ""
                state.clearRefusal(id)
            } else {
                state.refuse(id, result.detail)
            }
            await client.refresh()
        }
    }

    /// Mark as checked, for a check with no file to pass or fail.
    func manualClearRow(_ live: BoardCard) -> some View {
        HStack(spacing: 10) {
            Button(CardVerbWords.title(.markChecked)) { actions.check(.markChecked, live) }
                .controlSize(.small)
                .clickable()
            Text("Clears the badge. The card does not move.")
                .font(.system(size: 10))
                .foregroundStyle(Theme.muted)
            Spacer()
        }
    }

    /// The check file under the card's manual-check section: the document
    /// (`reportSection`'s frame), Open in editor, Open in Checks, and
    /// unarmed **Passed** / **Failed** with a one-line note. The daemon
    /// writes the outcome into the file and clears this card's steps.
    @ViewBuilder
    func manualCheckFile(_ live: BoardCard) -> some View {
        if let manualCheckText {
            ScrollView {
                DocumentProseView(source: manualCheckText, base: 11, reader: .cardCheck)
                    .equatable()
                    .padding(8)
            }
            .frame(height: 200)
            .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
        } else if manualCheckFetchFailed {
            Text(ManualCheckRules.fetchFailedLine)
                .font(.system(size: 11))
                .foregroundStyle(Theme.attention)
        }
        HStack(spacing: 10) {
            ManualCheckButton(action: { revealInEditor(live.manualCheckPath) }) {
                Text("Open in editor").font(.system(size: 10))
            }
            ManualCheckButton(action: {
                state.onOpenManualCheck?(live.manualCheckPath)
            }) {
                Text("Open in Checks").font(.system(size: 10))
            }
            Text(BoardDocuments.display(live.manualCheckPath, root: live.root))
                .font(.system(size: 10, design: .monospaced))
                .foregroundStyle(Theme.muted)
                .textSelection(.enabled)
        }
        HStack(spacing: 10) {
            TextField("note (optional)", text: $model.checkNote, axis: .vertical)
                .wrappingBox(lines: 1...4)
                .controlSize(.small)
                .font(.system(size: 11))
            ManualCheckButton(action: { recordCheck(.passed, live) }) {
                Text("Passed")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
            }
            .disabled(manualCheckLoading)
            ManualCheckButton(action: { recordCheck(.failed, live) }) {
                Text("Failed")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(Theme.alarm)
            }
            .disabled(manualCheckLoading)
        }
    }

    /// The check file is still on its way: an outcome must not be recorded
    /// against steps the person has not been shown yet.
    var manualCheckLoading: Bool {
        manualCheckText == nil && !manualCheckFetchFailed
    }

    // MARK: - Deleting

    /// Publishing cannot be taken back, so it asks once.
    func publishAsk(_ live: BoardCard) -> LookAsk {
        let id = live.id
        return LookAsk(id: "card:\(id):publish", title: "Publish this report on GitHub?",
                       detail: "Anyone who can read the repository can read it.",
                       act: "Publish", keep: "Cancel") {
            LastSends.run {
                let result = await client.openIssue(cardId: id)
                issueNote = result.ok ? "" : result.detail
                await client.refresh()
            }
        }
    }

    func recordCheck(_ verb: CardVerb, _ live: BoardCard) {
        actions.check(verb, live, note: ManualCheckRules.clampedNote(model.checkNote)) { result in
            if result.ok { model.checkNote = "" }
            Task { @MainActor in await loadManualCheck() }
        }
    }

    /// Review & merge: offered on a Done card with a branch, also while its
    /// hand-check is still open (the daemon's `review_merge_offered`).
    func reviewMergeOffered(_ live: BoardCard) -> Bool {
        CardMerge.reviewMergeOffered(column: live.column, branch: live.worktreeBranch,
                                     running: live.reviewMergeRunning,
                                     daemonOffers: live.reviewMergeOffered)
    }

    /// MERGE is offered where the rule says so, which includes the daemon's
    /// own fact on the card (`merge_offered`: a Failed hand-check shows
    /// nowhere else).
    func mergeOffered(_ live: BoardCard) -> Bool {
        CardMerge.offered(column: live.column, branch: live.worktreeBranch,
                          mergeState: live.mergeState,
                          manualDue: live.needsManualCheck,
                          daemonOffers: live.mergeOffered)
    }

    // MARK: - The page

    var summaryPage: some View {
        VStack(alignment: .leading, spacing: 22) {
            if let live {
                if let readiness = live.readiness { readinessBlock(readiness) }
                VStack(alignment: .leading, spacing: 14) {
                    if !live.summary.isEmpty {
                        Text(live.summary)
                            .font(Theme.prose(14))
                            .foregroundStyle(Theme.muted)
                            .fixedSize(horizontal: false, vertical: true)
                            .textSelection(.enabled)
                    }
                    VStack(alignment: .leading, spacing: 10) {
                        statusSection
                        if live.isQueued { queueSection }
                        if let issue = live.issue { issueBlock(live, issue) }
                    }
                    .padding(14)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(RoundedRectangle(cornerRadius: 10).fill(Theme.card))
                    .overlay(RoundedRectangle(cornerRadius: 10)
                        .strokeBorder(Theme.hair, lineWidth: 1))
                }
                anotherPass(live)
                sections(.summary, without: [.status, .queue])
                detailsBlock(live)
            }
        }
    }

    // MARK: - Details

    /// What the card is, at the foot of Summary.
    func detailsBlock(_ live: BoardCard) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            CardSectionTitle("Details")
            property("Column", columnLabel(live.column))
            assistantRow(live)
            property("Model", live.model.isEmpty ? "Default" : Board.modelLabel(live.model))
            property("Priority", live.priority.isEmpty ? "None" : live.priority)
            property("Area", live.area.isEmpty ? "None" : live.area)
            property("Waits on", live.dependencies.isEmpty ? "Nothing"
                     : live.dependencies.map { $0.title.isEmpty ? $0.id : $0.title }
                        .joined(separator: ", "))
            property("Cost and time", RunFigures.line(live.runFigures) ?? "Not run yet")
            if live.isScout { property("Kind", "Scout") }
            if !writtenLine(live).isEmpty {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    property("Written by", writtenLine(live))
                    if live.isAgentAuthored {
                        AvatarView(character: Cast.character(forAuthor: live.author,
                                                             name: live.authorName),
                                   state: .sleep, size: 20)
                            .accessibilityHidden(true)
                    }
                }
            }
            if live.column == BoardColumn.prep.rawValue, let rules = feed.rules(for: live.root) {
                HardRulesLine(rules: rules) {
                    requestHardRules(root: live.root, via: "start_when_planned")
                }
            }
            partnerRow(live)
            stepsRow(live)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// Who wrote the card, how it came and when.
    func writtenLine(_ live: BoardCard) -> String {
        let name = live.isAgentAuthored
            ? (live.authorName.isEmpty ? live.author : live.authorName) : ""
        return [name, BoardFacets.addedLine(live.source), BoardFacets.addedWhen(live.createdAt)]
            .filter { !$0.isEmpty }.joined(separator: " \u{00B7} ")
    }

    func columnLabel(_ raw: String) -> String {
        (BoardColumn(rawValue: raw) ?? .backlog).title
    }

    func property(_ label: String, _ value: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text(label)
                .font(Theme.Text.meta.prose())
                .foregroundStyle(Theme.muted)
                .frame(width: 110, alignment: .leading)
            Text(value)
                .font(Theme.Text.meta.prose())
                .foregroundStyle(Theme.text)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
        }
        .accessibilityElement(children: .combine)
    }

    /// The tile's assistant row: it writes at once, never through Save, until
    /// a session is bound; then it is a record of what ran.
    @ViewBuilder
    func assistantRow(_ live: BoardCard) -> some View {
        let offered = ProviderChoice.offered(tools: board.tools, localModels: board.localModels,
                                             model: live.model)
        let shown = ProviderChoice.shown(tool: live.tool, model: live.model)
        HStack(alignment: .center, spacing: 12) {
            Text("Assistant")
                .font(Theme.Text.meta.prose())
                .foregroundStyle(Theme.muted)
                .frame(width: 110, alignment: .leading)
            if canRetool(live), !ProviderChoice.wordChipOnly(tools: offered, selected: shown) {
                ProviderSwitch(tools: offered, installed: board.installed, selected: shown,
                               interactive: true, showsNobody: true,
                               pick: { pickAssistant(live, $0) })
            } else if !canRetool(live),
                      let mark = ProviderSwitch.recordMark(selected: live.tool) {
                ProviderSwitch(tools: [mark], selected: mark, interactive: false,
                               showsNobody: false)
            } else {
                toolRecordChip(live)
            }
        }
        // Local chosen: which model Ollama runs, written at once like the row
        // above it.
        if canRetool(live), shown == ProviderChoice.local {
            let listed = board.localModels
            Picker("Local model", selection: Binding(
                get: { live.model }, set: { setTool(live, "claude", model: $0) })) {
                ForEach(listed.contains(live.model) || live.model.isEmpty
                        ? listed : [live.model] + listed, id: \.self) { model in
                    Text(Board.modelLabel(model)).tag(model)
                }
            }
            .clickable()
            if !board.localNote.isEmpty { caveat(board.localNote) }
        }
    }

    func caveat(_ words: String) -> some View {
        Text(words)
            .font(Theme.Text.micro.prose())
            .foregroundStyle(Theme.subtle)
            .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder
    func partnerRow(_ live: BoardCard) -> some View {
        if canPartner(live) {
            VStack(alignment: .leading, spacing: 6) {
                Toggle("Run with a partner", isOn: Binding(
                    get: { live.withPartner },
                    set: { setWithPartner(live, on: $0) }))
                    .toggleStyle(.checkbox)
                    .font(Theme.Text.meta.prose())
                    .disabled(live.tool != "claude")
                    .clickable(live.tool == "claude")
                Text(live.tool == "claude"
                     ? "The lead may hand fix-and-check loops to your cheap helper, within a budget."
                     : "A partner runs on Claude cards only.")
                    .font(Theme.Text.micro.prose())
                    .foregroundStyle(Theme.subtle)
            }
        }
    }

    @ViewBuilder
    func stepsRow(_ live: BoardCard) -> some View {
        // A goal's steps may run on the local model: every step card its
        // pilot files takes this choice (`docs/local-model.md`). Drawn on a
        // goal card only, and only where the daemon lists a local choice (or
        // one is already set, so it can be cleared).
        if live.kind == "goal",
           !board.localModels.isEmpty || !live.stepModel.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 8) {
                    Text("Steps run on")
                        .font(Theme.Text.meta.prose())
                    Picker("", selection: Binding(
                        get: { live.stepModel },
                        set: { setStepModel(live, to: $0) })) {
                        Text("Claude").tag("")
                        ForEach(Array(Set(board.localModels + (live.stepModel.isEmpty
                                                              ? [] : [live.stepModel]))).sorted(),
                                id: \.self) { model in
                            Text(Board.modelLabel(model)).tag(model)
                        }
                    }
                    .labelsHidden()
                    .clickable()
                }
                if !live.stepModel.isEmpty, !board.localNote.isEmpty {
                    Text(board.localNote)
                        .font(Theme.Text.micro.prose())
                        .foregroundStyle(Theme.subtle)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }
}

/// The words waiting for the next Start, in the banner outside the scroll:
/// five lines at most, the rest scrolled, so long words never push the
/// window's content and footer away.
struct WaitingWords: View {
    let words: String
    static let lines = 5

    var body: some View {
        Text(words)
            .font(Theme.Text.meta.prose())
            .lineLimit(Self.lines)
            .frame(maxWidth: .infinity, alignment: .leading)
            .hidden()
            .overlay {
                ScrollView {
                    Text(words)
                        .font(Theme.Text.meta.prose())
                        .foregroundStyle(Theme.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
    }
}

/// *What should change?* — one optional box under the card window's header.
/// The typed text is this view's own, mirrored into the unpublished
/// `reopenDrafts`, so a closed window keeps it and a keystroke redraws only
/// here. A refused send leaves it as typed.
struct ChangeRequestBox: View {
    let card: BoardCard
    let state: BoardState
    let client: DaemonClient
    let dictation: Bool
    @State private var text: String
    @FocusState private var focused: Bool

    init(card: BoardCard, state: BoardState, client: DaemonClient,
         dictation: Bool) {
        self.card = card
        self.state = state
        self.client = client
        self.dictation = dictation
        _text = State(initialValue: AnotherPass.prefill(
            draft: state.reopenDrafts[card.id], stored: card.changeRequest))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(AnotherPass.title)
                .font(Theme.Text.body.prose(.semibold))
                .foregroundStyle(Theme.text)
            HStack(alignment: .top, spacing: 8) {
                TextField(AnotherPass.title, text: $text, axis: .vertical)
                    .labelsHidden()
                    .wrappingBox(lines: 2...6)
                    .font(.system(size: 12))
                    .focused($focused)
                if dictation {
                    DictateButton(focus: { focused = true })
                }
            }
            Text(AnotherPass.example)
                .font(Theme.Text.micro.prose())
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 10) {
                if AnotherPass.over(text) {
                    Text("Keep it under \(AnotherPass.maxChars) characters.")
                        .font(Theme.Text.micro.prose())
                        .foregroundStyle(Theme.attention)
                }
                Spacer()
                Button("Cancel") { state.reopenAsk = nil }
                    .buttonStyle(AlarmOutline(variant: .quiet))
                    .keyboardShortcut(.cancelAction)
                    .clickable()
                Button(AnotherPass.button(text: text, column: card.column)) {
                    if card.column == BoardColumn.done.rawValue {
                        PanelUsage.shared.cardVerb(
                            .moveBacklog, via: .cardWindow,
                            column: card.column, source: card.source)
                    }
                    state.sendChangeRequest(card, text: text, client: client)
                }
                .buttonStyle(AlarmOutline(variant: .secondary))
                .clickable()
                .disabled(AnotherPass.over(text))
            }
        }
        .padding(.horizontal, 20)
        .padding(.vertical, 8)
        .onAppear { focused = true }
        .onChange(of: text) { _, new in
            state.reopenDrafts[card.id] = AnotherPass.Draft(
                text: new, over: card.changeRequest)
        }
        // The stored words changed under the box: the newer ones win.
        .onChange(of: card.changeRequest) { _, stored in
            text = stored
            state.reopenDrafts[card.id] = nil
        }
    }
}

/// The daemon's hard-rules line with **See the rules** beside it: amber
/// when a checkable rule is only asked for (the words say so, so colour is
/// never alone). A warning, never a gate.
struct HardRulesLine: View {
    let rules: HardRulesSummary
    let open: () -> Void

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(rules.line)
                .foregroundStyle(rules.proseOnly > 0 ? Theme.amber : Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
            Button("See the rules") { open() }
                .buttonStyle(.plain)
                .foregroundStyle(Theme.phosphor)
                .clickable()
        }
        .font(Theme.Text.micro.prose())
    }
}
