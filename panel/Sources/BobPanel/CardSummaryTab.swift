import AppKit
import SwiftUI

// The Summary page of a card window: what it needs from the person first,
// then where it stands, what is wanted, who works on it and what it is
// (`docs/panel-window-contract.md`, *A card's three pages*).

extension CardWindowView {
    // MARK: - The page

    /// How wide the page is beside the messages.
    var pageWidth: CGFloat {
        windowWidth - (messagesVisible && messagesBeside ? messagesWidth : 0)
    }

    var wide: Bool { CardRoad.isWide(pageWidth) }

    /// What the page asks for, in the order it is asked.
    enum Need: Equatable { case reopen, question, decision, check }

    var needs: [Need] {
        guard let live else { return [] }
        var out: [Need] = []
        if state.reopenAsk == live.id { out.append(.reopen) }
        if feed.ask != nil { out.append(.question) }
        if live.decisionDue, !live.decisionQuestion.isEmpty { out.append(.decision) }
        if live.needsManualCheck { out.append(.check) }
        return out
    }

    var summaryPage: some View {
        VStack(alignment: .leading, spacing: 14) {
            if let live {
                ForEach(needs, id: \.self) { need in
                    switch need {
                    case .reopen:
                        ChangeRequestBox(card: live, state: state, client: client,
                                         dictation: feed.dictation.available)
                            .id(live.id)
                    case .question: questionBlock
                    case .decision: decisionSection
                    case .check: manualCheckSection
                    }
                }
                CardStatePanel(reading) {
                    doorsLine
                    statusSection
                    road(live)
                }
                if live.isGoal { GoalMissionBand(client: client, card: live) }
                if let readiness = live.readiness { readinessBlock(readiness) }
                waitingWords(live)
                if !needs.contains(.decision) { decisionSection }
                closeSignature
                reportSection
                CardPart("Is this what you wanted?") {
                    OutcomeEditor(client: client, state: state, model: model, card: live,
                                  part: .reading)
                }
                wanted(live)
                if hasContent(.session) || hasContent(.collaboration) {
                    CardPart("Who works on it") {
                        sessionSection
                        if hasContent(.collaboration) { collaboration }
                    }
                }
                detailsBlock(live)
            }
        }
    }

    /// The question the card's own session is stopped on. One holder of the
    /// answer for every place that draws it (`AskPresses`): the question is
    /// read again by its id when the press fires.
    @ViewBuilder
    private var questionBlock: some View {
        if let ask = feed.ask {
            AskCard(ask: ask, from: .agent, keyboard: false, open: { asked in
                NotificationCenter.default.post(name: .panelShowSession, object: asked.session,
                                                userInfo: ["front": true])
            })
        }
    }

    /// The road the card came, and each other run's (Prep, Review & merge,
    /// Deploy) under it, timed off the timeline this window already read.
    @ViewBuilder
    private func road(_ live: BoardCard) -> some View {
        if !live.isGoal {
            let steps = CardJourney.steps(card: live, report: timeline)
            let marks = CardJourney.checkMarks(timeline)
            CardRoad(stops: CardRoad.stops(steps, marks: marks), wide: wide,
                     spoken: CardJourney.spoken(steps)
                        + (marks.isEmpty ? "" : ". " + CardJourney.spokenMarks(marks)))
            ForEach(CardJourney.runRails(card: live,
                                         planner: live.agentTrail.contains("bc-planner"),
                                         report: timeline, deploy: board.deploy)) { rail in
                CardRoad(stops: CardRoad.stops(rail), wide: wide,
                         spoken: CardJourney.spoken(rail),
                         title: rail.kind.title.capitalized, caption: rail.caption ?? "")
            }
        }
    }

    // MARK: - Where it stands

    /// The daemon's own lines about the state, under its sentence. No
    /// sentence about the state is written here.
    @ViewBuilder
    var statusSection: some View {
        if let live {
            if live.noWorkDue {
                CardLine("Nothing to do — \(live.noWorkNote)", ink: Look.warning)
            }
            notDoneCallout(live)
            // The tile's refining line; the caret is the tile's, and `.id`
            // pins the wait to the card (`test_agent_chatter.py`).
            if !live.refiningLine.isEmpty {
                HStack(spacing: 6) {
                    AgentChatterView(.caret, wait: .refining, seed: live.id,
                                     spoken: "Refining this card")
                        .id(live.id)
                    CardLine(live.refiningLine)
                }
            }
            if !live.batchPlanningLine.isEmpty { CardLine(live.batchPlanningLine) }
            if live.isQueued {
                CardLine(live.queuedLine(autostart: board.autostartEnabled))
            }
            if !live.worktreeNote.isEmpty { CardLine(live.worktreeNote) }
            if !live.goalLine.isEmpty { CardLine(live.goalLine, ink: Look.accent) }
            if !live.goalMark.isEmpty {
                CardLine(live.goalMark,
                         ink: live.goalMarkTone == "warn" ? Look.warning
                            : live.goalMarkTone == "quiet" ? Look.muted : Look.accent)
            }
            if live.mergeFixRunning {
                CardLine("Fixing… — the card's assistant is settling the merge")
            }
            if !live.mergeLine.isEmpty {
                CardLine(live.mergeLine, ink: CardMerge.stopStates.contains(live.mergeState)
                         ? Look.warning : Look.muted)
            }
            if let verdict = CardMerge.verdictLine(
                verdict: live.reviewVerdict, running: live.reviewRunning,
                current: changes?.review.current ?? true) {
                CardLine(verdict)
            }
            // A merge nobody reviewed is a quiet button here and asks first;
            // the usual way is the row's Review & merge.
            if CardOffers(card: live, board: BoardChrome(board)).merge {
                LookVerbButton(verb: LookVerb(
                    id: "merge",
                    title: live.reviewVerdict.isEmpty ? "Merge without a review\u{2026}" : "Merge",
                    role: .plain) { actions.press(.merge, live, via: .cardWindow) })
            }
        }
    }

    /// Why a Done card is not done (`CardMerge.notDoneReasons`): what is
    /// wrong, why, and what to press.
    @ViewBuilder
    func notDoneCallout(_ live: BoardCard) -> some View {
        let reasons = CardMerge.notDoneReasons(
            column: live.column, branch: CardMerge.workBranch(live.worktreeBranch, kind: live.kind),
            mergeState: live.mergeState, manualDue: live.manualCheckDue,
            fixRunning: live.mergeFixRunning,
            reviewMergeRunning: live.reviewMergeRunning,
            reviewMergePlace: live.reviewMergePlace,
            reviewRunning: live.reviewRunning, verdict: live.reviewVerdict,
            mergeIsYours: mergeOffered(live) && !reviewMergeOffered(live),
            limitsStop: live.limitsStop)
        ForEach(reasons, id: \.headline) { reason in
            VStack(alignment: .leading, spacing: 2) {
                CardLine(reason.headline, ink: Look.warning, style: .strong)
                CardLine(reason.detail)
                CardLine("→ " + reason.next, ink: Look.text)
            }
            .accessibilityElement(children: .combine)
        }
    }

    /// The seven readiness checks of a goal card waiting to start: the
    /// daemon's line, then each check, its state in words and its fix. A
    /// warning that never gates.
    func readinessBlock(_ readiness: ProjectReadiness) -> some View {
        LookCard {
            VStack(alignment: .leading, spacing: 8) {
                CardLine(readiness.line, ink: readiness.warn ? Look.warning : Look.muted)
                ForEach(readiness.items) { item in
                    VStack(alignment: .leading, spacing: 1) {
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            Text(item.passes ? "\u{2713}" : "\u{2717}")
                                .foregroundStyle(item.passes ? Look.accent : Look.warning)
                            Text("\(item.label) \u{00B7} \(item.stateWord)")
                                .foregroundStyle(Look.text)
                        }
                        .lookFont(.detail)
                        if !item.detail.isEmpty {
                            CardLine(item.detail, style: .fine).padding(.leading, 18)
                        }
                        if !item.passes, !item.fix.isEmpty {
                            CardLine(item.fix, style: .fine).padding(.leading, 18)
                        }
                    }
                    .accessibilityElement(children: .combine)
                }
                if let rules = readiness.rules, rules.hasLine {
                    HardRulesLine(rules: rules) {
                        requestHardRules(root: readiness.root, via: "card_window")
                    }
                }
            }
        }
    }

    /// The words already waiting for the next Start, with their Edit and
    /// Remove. The question a Reopen asks is `ChangeRequestBox`.
    @ViewBuilder
    func waitingWords(_ live: BoardCard) -> some View {
        if state.reopenAsk != live.id, !live.changeRequest.isEmpty,
           live.column != BoardColumn.done.rawValue {
            CardPart(AnotherPass.waitingHeading) {
                WaitingWords(words: live.changeRequest)
                HStack(spacing: 8) {
                    LookVerbButton(verb: LookVerb(id: "edit", title: "Edit", role: .plain) {
                        state.askReopen(live)
                    })
                    .reportsKeyboardFocus()
                    LookVerbButton(verb: LookVerb(id: "remove", title: "Remove", role: .quiet) {
                        state.reopenDrafts[live.id] = nil
                        state.sendChangeRequest(live, text: "", client: client)
                    })
                    .reportsKeyboardFocus()
                }
            }
        }
    }

    // MARK: - What it needs

    /// The question a session parked on this card, as written, with a box and
    /// **Answer**. The press carries the question it drew, so an answer to
    /// one that has since changed is refused. An answered one says what was
    /// said; an answer that did not arrive carries its sentence and Send
    /// again. A question that came with choices is answered with one press.
    @ViewBuilder
    var decisionSection: some View {
        if let live, !live.decisionQuestion.isEmpty {
            if live.decisionDue {
                LookCard(needsYou: true) {
                    VStack(alignment: .leading, spacing: 10) {
                        if let choices = live.decisionChoices {
                            CardLine(choices.question, ink: Look.text, style: .strong)
                            if choices.more && choices.risky {
                                // What would be lost is never left folded away.
                                CardLine(live.decisionQuestion, ink: Look.text, style: .body)
                            } else if choices.more {
                                CardFold("Read all of it", open: fold("decision")) {
                                    CardLine(live.decisionQuestion, ink: Look.text, style: .body)
                                }
                            }
                            decisionButtons(choices, of: live)
                        } else {
                            CardLine(live.decisionQuestion, ink: Look.text, style: .strong)
                        }
                        TextField("", text: $model.answer,
                                  prompt: Text("Your answer").foregroundStyle(Look.muted),
                                  axis: .vertical)
                            .lineLimit(2...8)
                            .focused($answerFocused)
                            .modifier(CardBox(on: answerFocused))
                            .accessibilityLabel("Your answer")
                        HStack(spacing: 10) {
                            LookVerbButton(verb: LookVerb(
                                id: "answer", title: "Answer",
                                // The recommended choice is the filled one.
                                role: live.decisionChoices == nil ? .main : .plain) {
                                    answerDecision(live)
                                })
                                .disabled(decisionSending
                                          || model.answer.trimmingCharacters(
                                              in: .whitespacesAndNewlines).isEmpty)
                            CardLine("Starts nothing — press Start when you are ready.",
                                     style: .fine)
                        }
                    }
                }
            } else if !live.decisionAnswer.isEmpty {
                CardPart("Decision") {
                    CardLine(live.decisionQuestion, ink: Look.text, style: .body)
                    CardLine("You answered: \(live.decisionAnswer)")
                    if !live.decisionUndelivered.isEmpty {
                        CardLine(live.decisionUndelivered, ink: Look.warning)
                        LookVerbButton(verb: LookVerb(id: "again", title: "Send again",
                                                      role: .plain) { resendDecision(live) })
                            .disabled(decisionSending)
                    }
                }
            }
        }
    }

    /// One button for each choice, the recommended one first. The press
    /// answers the question these buttons were drawn under.
    private func decisionButtons(_ choices: DecisionChoices, of drawn: BoardCard) -> some View {
        let options = choices.options.enumerated().map { index, choice in
            LookOption(id: String(index), label: choice.label,
                       detail: choice.detail, recommended: index == 0)
        }
        return VStack(spacing: 6) {
            ForEach(Array(options.enumerated()), id: \.element.id) { index, option in
                LookOptionButton(option: option,
                                 look: LookOptionButton.look(of: option, in: options,
                                                             chosen: nil),
                                 number: index + 1, keyed: false) {
                    choose(choices.options[index].answer, of: drawn, risky: choices.risky)
                }
                .reportsKeyboardFocus()
            }
        }
        .lookAsk($decisionAsk)
    }

    private func choose(_ words: String, of drawn: BoardCard, risky: Bool) {
        let act = { actions.answer(drawn, words: words) }
        guard risky else { return act() }
        decisionAsk = LookAsk(id: "risky-answer", title: "Send this answer?",
                              detail: words, act: "Send", keep: "Not yet", perform: act)
    }

    /// The hand-check the session left, first on the page. Drawn on the
    /// flag itself: a person who opened the card may read and clear a note
    /// whatever its session is doing.
    @ViewBuilder
    var manualCheckSection: some View {
        if let live, live.needsManualCheck {
            if !live.manualCheckPath.isEmpty, !manualCheckMissing {
                manualCheckFile(live)
            } else {
                LookCard(needsYou: true) {
                    VStack(alignment: .leading, spacing: 10) {
                        CardLine("A check for you", ink: Look.text, style: .strong)
                        CardCheckSteps(steps: CardCheckRule.steps(live.manualSteps),
                                       ticked: $checkTicks)
                        checkReason(live.manualSteps)
                        if !live.manualCheckPath.isEmpty {
                            // Passed and Failed would be refused: say why, and
                            // offer Mark as checked instead.
                            CardLine(manualCheckReason.isEmpty
                                     ? "The check file cannot be read."
                                     : "The check file cannot be read — \(manualCheckReason).",
                                     ink: Look.warning)
                        }
                        HStack(spacing: 10) {
                            LookVerbButton(verb: LookVerb(
                                id: "checked", title: CardVerbWords.title(.markChecked),
                                role: .main) { actions.check(.markChecked, live) })
                            CardLine("Clears the badge. The card does not move.", style: .fine)
                        }
                    }
                }
            }
        }
    }

    /// The check with its file: the steps to tick, a note, Failed… and
    /// Passed, and the file itself behind one row.
    @ViewBuilder
    private func manualCheckFile(_ live: BoardCard) -> some View {
        let text = manualCheckText ?? live.manualSteps
        VStack(alignment: .leading, spacing: 8) {
            CardCheckBlock(
                title: Self.checkName(text), detail: checkDetail(text), steps: CardCheckRule.steps(text),
                ticked: $checkTicks, note: $model.checkNote,
                open: { state.onOpenManualCheck?(live.manualCheckPath) },
                failed: { _ in recordCheck(.failed, live) },
                passed: { recordCheck(.passed, live) })
                .disabled(manualCheckLoading)
            if manualCheckFetchFailed {
                CardLine(ManualCheckRules.fetchFailedLine, ink: Look.warning)
            }
            checkReason(text)
            if let manualCheckText {
                CardFold("The whole check",
                         note: BoardDocuments.display(live.manualCheckPath, root: live.root),
                         open: fold("check")) {
                    VStack(alignment: .leading, spacing: 8) {
                        LookProse(manualCheckText, reader: .cardCheck)
                        openInEditor(live.manualCheckPath)
                    }
                }
            }
        }
    }

    /// The file's own heading, or plain words.
    static func checkName(_ text: String) -> String {
        guard let line = text.components(separatedBy: "\n").first(where: { $0.hasPrefix("# ") })
        else { return "A check for you" }
        return line.dropFirst(2).trimmingCharacters(in: .whitespaces)
    }

    private func checkDetail(_ text: String) -> String {
        if manualCheckLoading { return "Reading the check\u{2026}" }
        let count = CardCheckRule.steps(text).count
        return count == 1 ? "1 step" : "\(count) steps"
    }

    @ViewBuilder
    private func checkReason(_ text: String) -> some View {
        let reason = CardCheckRule.reason(text)
        if !reason.isEmpty { CardLine(reason, style: .fine) }
    }

    /// The check file is still on its way: an outcome must not be recorded
    /// against steps the person has not been shown yet.
    var manualCheckLoading: Bool {
        manualCheckText == nil && !manualCheckFetchFailed
    }

    func openInEditor(_ path: String) -> some View {
        LookVerbButton(verb: LookVerb(id: "editor", title: "Open in editor",
                                      symbol: "arrow.up.forward.square", role: .quiet) {
            revealInEditor(path)
        })
    }

    /// One fold of the window's pages, open for as long as the window is.
    func fold(_ name: String) -> Binding<Bool> {
        Binding(get: { openFolds.contains(name) },
                set: { if $0 { openFolds.insert(name) } else { openFolds.remove(name) } })
    }

    // MARK: - How it was closed

    /// The assistant's own claim that the work is done, and the sentence it
    /// made it with: the whole input to a Reopen. Untrusted text: plain
    /// `Text`, no links and no markdown.
    @ViewBuilder
    var closeSignature: some View {
        if let live, live.isAgentClosed {
            let name = live.closedByName.isEmpty ? live.closedBy : live.closedByName
            CardPart("Closed by \(name)") {
                HStack(alignment: .top, spacing: 10) {
                    LookFace(slug: Cast.character(forNickname: name), state: .quiet, size: 24)
                        .accessibilityHidden(true)
                    CardLine(live.closeNote, ink: Look.text, style: .body)
                }
                // The run's own path, the daemon's words.
                if let line = timeline?.runPath?.line, !line.isEmpty { CardLine(line) }
                if let evidence, evidence.available { CardEvidenceView(evidence: evidence) }
                CardLine("The assistant that did this card said so itself. Dark Army "
                         + "checked nothing — Reopen sends it back and throws the "
                         + "claim away.", style: .fine)
                if live.awaitsReview {
                    LookVerbButton(verb: LookVerb(
                        id: "read", title: CardVerbWords.title(.markRead), role: .plain) {
                            actions.press(.markRead, live, via: .cardWindow)
                        })
                }
            }
        }
    }

    /// A scout's report with its verdict, and where an agent's bug report
    /// stands on GitHub. The stored verdict is drawn even where the file has
    /// moved.
    @ViewBuilder
    var reportSection: some View {
        if let live, live.isScout || live.issue != nil {
            CardPart("Report") {
                if live.isScout { scoutReport(live) }
                if let issue = live.issue { issueBlock(live, issue) }
            }
        }
    }

    @ViewBuilder
    private func scoutReport(_ live: BoardCard) -> some View {
        if !live.reportPath.isEmpty,
           let verdict = ScoutVerdictLine.text(
               verdict: live.reportVerdict, recommendation: live.reportRecommendation) {
            CardLine(verdict, ink: Look.accent, style: .body)
                .accessibilityLabel(ScoutVerdictLine.spoken(
                    verdict: live.reportVerdict, recommendation: live.reportRecommendation))
        }
        if live.reportPath.isEmpty {
            CardLine(live.column == BoardColumn.inProgress.rawValue
                     ? "Scouting — the report lands here when the investigation finishes."
                     : "No report yet — the scout writes one when it is started.")
        } else if let reportText {
            ScrollView {
                LookProse(reportText, reader: .cardReport)
            }
            .frame(height: 320)
            HStack(spacing: 8) {
                openInEditor(live.reportPath)
                if CardOffers(card: live, board: BoardChrome(board)).promote {
                    LookVerbButton(verb: LookVerb(
                        id: "promote", title: CardVerbWords.title(.promote), role: .plain,
                        spoken: "Promote this report to a build card") {
                            actions.press(.promote, live, via: .cardWindow)
                        })
                }
            }
            CardLine(BoardDocuments.display(live.reportPath, root: live.root), style: .fine)
        } else if reportMissing {
            CardLine("The report file is not where the card says it is.", ink: Look.warning)
            CardLine(live.reportPath, style: .fine)
        }
    }

    /// The daemon's own sentence, a link once the issue is open, and the one
    /// press while it still waits or failed.
    @ViewBuilder
    func issueBlock(_ live: BoardCard, _ issue: CardIssue) -> some View {
        if !issue.line.isEmpty { CardLine(issue.line) }
        if let url = issue.link {
            Link(issue.number > 0 ? "GitHub issue #\(issue.number)" : "GitHub issue",
                 destination: url)
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.accent)
                .clickable()
        }
        if issue.canOpen {
            LookVerbButton(verb: LookVerb(id: "publish",
                                          title: "Publish as a GitHub issue\u{2026}",
                                          symbol: "square.and.arrow.up", role: .plain) {
                model.ask = publishAsk(live)
            })
            .lookAsk($model.ask)
        }
        if !issueNote.isEmpty { CardLine(issueNote, ink: Look.warning) }
    }

    // MARK: - What it is

    /// What the card is for, in full: the row cuts a long title.
    private func wanted(_ live: BoardCard) -> some View {
        let objective = editor.draft.outcomeAsLoaded
        return CardPart("What is wanted") {
            CardLine(live.title.isEmpty ? "untitled" : live.title, ink: Look.text, style: .body)
            if !live.summary.isEmpty {
                CardLine(model.openedDraft(for: live).summary, style: .body)
            }
            if !objective.beneficiary.isEmpty {
                CardFact("Who benefits") { CardLine(objective.beneficiary, ink: Look.text) }
            }
            if !objective.intendedBenefit.isEmpty {
                CardFact("Intended benefit") {
                    CardLine(objective.intendedBenefit, ink: Look.text)
                }
            }
            if !objective.successCriterion.isEmpty {
                CardFact("Success criterion") {
                    CardLine(objective.successCriterion, ink: Look.text)
                }
            }
            if !objective.checkOn.isEmpty { CardLine(objective.checkLabel()) }
        }
    }

    /// What the card is, at the foot of Summary.
    func detailsBlock(_ live: BoardCard) -> some View {
        CardPart("Details") {
            property("Column", columnLabel(live.column))
            assistantRow(live)
            property("Model", live.model.isEmpty ? "Default" : Board.modelLabel(live.model))
            if !live.accountLine.isEmpty { property("Account", live.accountLine) }
            if !live.localLine.isEmpty { property("Local model", live.localLine) }
            property("Priority", live.priority.isEmpty ? "None"
                     : "\(live.priority) \u{00B7} \(HowSoonRule.words(live.priority))")
            property("Area", live.area.isEmpty ? "None" : live.area)
            dependenciesSection
            if live.column == BoardColumn.done.rawValue, let line = CardMerge.branchLine(
                branch: CardMerge.workBranch(live.worktreeBranch, kind: live.kind),
                mergeState: live.mergeState) {
                property("Branch", line)
            }
            if let risk = ChangeRiskLabel.text(live.changeRisk) {
                CardFact("Risk") {
                    CardLine(risk, ink: ChangeRiskLabel.warns(live.changeRisk)
                             ? Look.warning : Look.text)
                        .accessibilityLabel(ChangeRiskLabel.spoken(live.changeRisk) ?? risk)
                }
            }
            property("Cost and time", RunFigures.line(live.runFigures) ?? "Not run yet")
            if let health = live.runHealth {
                CardFact("Run") {
                    CardLine(RunHealthLine.text(health),
                             ink: health.attention ? Look.warning : Look.text)
                        .accessibilityLabel(RunHealthLine.spoken(health))
                }
            }
            if live.isScout { property("Kind", "Scout") }
            if !writtenLine(live).isEmpty {
                CardFact("Written by") {
                    HStack(spacing: 8) {
                        if live.isAgentAuthored {
                            LookFace(slug: Cast.character(forAuthor: live.author,
                                                          name: live.authorName),
                                     state: .quiet, size: 20)
                                .accessibilityHidden(true)
                        }
                        CardLine(writtenLine(live), ink: Look.text)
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
    }

    func property(_ label: String, _ value: String) -> some View {
        CardFact(label) { CardLine(value, ink: Look.text) }
            .accessibilityElement(children: .combine)
    }

    /// The cards this one waits on, one row each — the title, the daemon's
    /// met bit as a word and Open — then its Unblocks line verbatim. The
    /// list is changed in the form.
    @ViewBuilder
    var dependenciesSection: some View {
        if let live {
            CardFact("Waits on") {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(live.dependencies) { dep in
                        HStack(spacing: 8) {
                            CardLine(dep.title.isEmpty ? "untitled" : dep.title, ink: Look.text)
                            LookTag(words: DependencyEditor.word(dep),
                                    tone: dep.met ? .good : .plain)
                            if board.cards.contains(where: { $0.id == dep.id }) {
                                LookVerbButton(verb: LookVerb(
                                    id: "open-\(dep.id)", title: "Open", role: .quiet,
                                    spoken: "Open \(dep.title)") { openWaited(dep.id) })
                            }
                        }
                    }
                    if live.dependencies.isEmpty { CardLine("Nothing", ink: Look.text) }
                    if !live.dependentsLine.isEmpty { CardLine(live.dependentsLine) }
                }
            }
        }
    }

    /// The tile's assistant row: it writes at once, never through Save, until
    /// a session is bound; then it is a record of what ran.
    @ViewBuilder
    func assistantRow(_ live: BoardCard) -> some View {
        let offered = ProviderChoice.offered(tools: board.tools, localModels: board.localModels,
                                             model: live.model)
        let shown = ProviderChoice.shown(tool: live.tool, model: live.model)
        CardFact("Assistant") {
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
            LookChoiceRow("Local model", value: Binding(
                get: { live.model }, set: { setTool(live, "claude", model: $0) }),
                choices: (listed.contains(live.model) || live.model.isEmpty
                          ? listed : [live.model] + listed)
                    .map { (id: $0, title: Board.modelLabel($0)) })
            if !board.localNote.isEmpty { CardLine(board.localNote, style: .fine) }
        }
    }

    /// The word for the assistant where the marks cannot show the truth:
    /// nothing on offer, or a name no longer offered.
    func toolRecordChip(_ live: BoardCard) -> some View {
        LookTag(words: live.tool.isEmpty ? ProviderChoice.nobody : live.tool)
            .accessibilityLabel(ProviderChoice.groupLabel)
            .accessibilityValue(ProviderChoice.value(
                selected: live.tool, name: ProviderMark.displayName))
    }

    @ViewBuilder
    func partnerRow(_ live: BoardCard) -> some View {
        if canPartner(live) {
            VStack(alignment: .leading, spacing: 4) {
                Toggle("Run with a partner", isOn: Binding(
                    get: { live.withPartner },
                    set: { setWithPartner(live, on: $0) }))
                    .toggleStyle(.checkbox)
                    .lookFont(.detail)
                    .foregroundStyle(Look.text)
                    .disabled(live.tool != "claude")
                    .clickable(live.tool == "claude")
                CardLine(live.tool == "claude"
                         ? "The lead may hand fix-and-check loops to your cheap helper, within a budget."
                         : "A partner runs on Claude cards only.", style: .fine)
            }
        }
    }

    /// A goal's steps may run on the local model: every step card its pilot
    /// files takes this choice (`docs/local-model.md`). On a goal card only,
    /// where the daemon lists a local choice or one is already set.
    @ViewBuilder
    func stepsRow(_ live: BoardCard) -> some View {
        if live.kind == "goal",
           !board.localModels.isEmpty || !live.stepModel.isEmpty {
            LookChoiceRow("Steps run on", value: Binding(
                get: { live.stepModel }, set: { setStepModel(live, to: $0) }),
                choices: [(id: "", title: "Claude")]
                    + Array(Set(board.localModels
                                + (live.stepModel.isEmpty ? [] : [live.stepModel]))).sorted()
                    .map { (id: $0, title: Board.modelLabel($0)) })
            if !live.stepModel.isEmpty, !board.localNote.isEmpty {
                CardLine(board.localNote, style: .fine)
            }
        }
    }

    // MARK: - The writes and the reads

    /// `BoardCardView.canRetool`: the assistant is still the person's to
    /// choose until a session is bound or being bound.
    func canRetool(_ live: BoardCard) -> Bool {
        live.sessionId.isEmpty && !live.isDispatching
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

    /// Through the daemon (`GET /api/manual-checks?path=`), never a file
    /// read on the main thread: the daemon's read is non-blocking and
    /// refuses a FIFO or a link, and it applies the same place and shape
    /// rule the press does, so "cannot be read" here is exactly "Passed /
    /// Failed would be refused".
    func loadManualCheck() async {
        checkTicks = []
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
        // The typed words win over a choice still waiting out its Undo.
        actions.dropHeldAnswer(id)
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
}

/// The words waiting for the next Start: five lines at most, the rest
/// scrolled, so long words never push the page away.
struct WaitingWords: View {
    let words: String
    static let lines = 5

    var body: some View {
        Text(words)
            .lookFont(.body)
            .lineLimit(Self.lines)
            .frame(maxWidth: .infinity, alignment: .leading)
            .hidden()
            .overlay {
                ScrollView {
                    CardLine(words, ink: Look.text, style: .body)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
    }
}

/// *What should change?* — one optional box, first on the page. The typed
/// text is this view's own, mirrored into the unpublished `reopenDrafts`, so
/// a closed window keeps it and a keystroke redraws only here. A refused send
/// leaves it as typed.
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
        CardPart(AnotherPass.title) {
            HStack(alignment: .top, spacing: 8) {
                TextField("", text: $text, axis: .vertical)
                    .lineLimit(2...6)
                    .focused($focused)
                    .modifier(CardBox(on: focused))
                    .accessibilityLabel(AnotherPass.title)
                if dictation { DictateButton(focus: { focused = true }) }
            }
            CardLine(AnotherPass.example, style: .fine)
            HStack(spacing: 8) {
                if let excess = AnotherPass.tooLong(text) {
                    CardLine(excess, ink: Look.warning, style: .fine)
                }
                Spacer(minLength: 8)
                LookVerbButton(verb: LookVerb(id: "cancel", title: "Cancel", role: .quiet) {
                    state.reopenAsk = nil
                })
                LookVerbButton(verb: LookVerb(
                    id: "send", title: AnotherPass.button(text: text, column: card.column),
                    role: .main) {
                        if card.column == BoardColumn.done.rawValue {
                            PanelUsage.shared.cardVerb(
                                .moveBacklog, via: .cardWindow,
                                column: card.column, source: card.source)
                        }
                        state.sendChangeRequest(card, text: text, client: client)
                    })
                    .disabled(AnotherPass.over(text))
            }
        }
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
            CardLine(rules.line, ink: rules.proseOnly > 0 ? Look.warning : Look.muted,
                     style: .fine)
            LookVerbButton(verb: LookVerb(id: "rules", title: "See the rules", role: .quiet,
                                          action: open))
        }
    }
}
