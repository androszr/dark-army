import AppKit
import SwiftUI

// The Work page of a card window: what changed, what ran and when
// (`docs/panel-window-contract.md`, *A card's three pages*).

/// The three parts of the Work page.
enum CardWorkPart: String, CaseIterable {
    case changes, ran, timeline

    var title: String {
        switch self {
        case .changes: return "Changes"
        case .ran: return "What ran"
        case .timeline: return "Timeline"
        }
    }
}

/// What the Work page says about changes it cannot show, one sentence each.
enum CardWorkWords {
    static let reading = "Reading the branch\u{2026}"
    static let unreadable = "Dark Army could not read this branch's changes."
    static let cutShort = "Only the first part of this file's changes is shown: they are cut short."
    static let binary = "This file is not text, so there are no lines to show."
    static let none = "No changes yet"
    static let readingFile = "Reading that file\u{2026}"
    static let watched = "Dark Army watched this run and wrote this down; nothing here is the assistant's own claim. The files are what changed in this project since the work started, which can include another agent working in the same folder."

    static func files(_ count: Int) -> String {
        count == 1 ? "1 file changed" : "\(count) files changed"
    }

    /// The bar under the diff.
    static func notes(_ count: Int, for name: String) -> String {
        count == 1 ? "1 note for \(name)"
            : "\(count) notes for \(name) \u{2014} they go as one message"
    }
}

/// One file of a list of changes, whichever read it came from.
struct CardWorkFile: Identifiable, Equatable {
    let id: Int
    let path: String
    let counts: String
    /// `new` or `changed`; empty where the read does not say.
    var tag = ""
    var isTest = false

    static func rows(_ files: [CardChangeFile]) -> [CardWorkFile] {
        files.enumerated().map { index, file in
            CardWorkFile(id: index, path: file.path,
                         counts: file.binary ? "binary"
                            : "+\(file.added) \u{2212}\(file.removed)",
                         isTest: file.isTest)
        }
    }

    static func rows(_ files: [WorkRecordFile]) -> [CardWorkFile] {
        files.enumerated().map { index, file in
            CardWorkFile(id: index, path: file.path, counts: WorkRecordFormat.counts(file),
                         tag: file.isNew ? "new" : "changed")
        }
    }

    /// The file that stands open without a press: the one read before where
    /// it is still listed, else the first drawn (tests stand first).
    static func opened(_ files: [CardWorkFile], kept: String? = nil) -> Int? {
        (files.first { $0.path == kept } ?? files.first(where: \.isTest) ?? files.first)?.id
    }
}

extension CardWindowView {
    // MARK: - The page

    @ViewBuilder
    var workPage: some View {
        if hasWork {
            VStack(alignment: .leading, spacing: 14) {
                HStack(alignment: .center, spacing: 12) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(workHeadline)
                            .lookFont(.lead)
                            .foregroundStyle(Look.text)
                            .accessibilityAddTraits(.isHeader)
                        if !workDetail.isEmpty { CardLine(workDetail) }
                    }
                    Spacer(minLength: 8)
                    LookSegments(items: CardWorkPart.allCases.map { ($0.rawValue, $0.title) },
                                 choice: Binding(
                                    get: { model.workPart.rawValue },
                                    set: { model.workPart = CardWorkPart(rawValue: $0) ?? .changes }))
                }
                switch model.workPart {
                case .changes: changesPart
                case .ran: ranPart
                case .timeline: timelineSection
                }
            }
        } else {
            LookEmptyPage(symbol: "hammer", title: "No work yet",
                          detail: "What the agent does stands here once the card starts.")
            if timeline != nil { timelineSection }
        }
    }

    private var hasWork: Bool {
        guard let live else { return false }
        return showsChanges(live) || live.workRecord != nil || !live.sessionId.isEmpty
    }

    /// The branch's own list; nil where the run's record stands in for it.
    private var branchReport: CardChangesReport? {
        guard let live, showsChanges(live), let changes, changes.available else { return nil }
        return changes
    }

    private var workHeadline: String {
        if let branchReport {
            return branchReport.filesTotal == 0 ? CardWorkWords.none
                : CardWorkWords.files(branchReport.filesTotal)
        }
        if let head = live?.workRecord, head.filesAvailable, head.filesTotal > 0 {
            return CardWorkWords.files(head.filesTotal)
        }
        return CardWorkWords.none
    }

    /// What the checks said and how many lines, in one line.
    private var workDetail: String {
        var parts: [String] = []
        let marks = CardJourney.checkMarks(timeline)
        if let tests = marks.last(where: { $0.step.contains("test") }), !tests.label.isEmpty {
            parts.append(tests.label)
        }
        if let branchReport, !branchReport.files.isEmpty {
            let added = branchReport.files.reduce(0) { $0 + $1.added }
            let removed = branchReport.files.reduce(0) { $0 + $1.removed }
            parts.append("+\(added) \u{2212}\(removed)")
        }
        return parts.joined(separator: " \u{00B7} ")
    }

    // MARK: - Changes

    /// The branch wins where it can be read, else the run's own record.
    @ViewBuilder
    private var changesPart: some View {
        if let live {
            if showsChanges(live), changes == nil, !changesFailed {
                LookLoading(CardWorkWords.reading)
            } else if let branchReport {
                branchChanges(branchReport)
            } else {
                if showsChanges(live) {
                    let why = changes?.reason ?? ""
                    CardLine(why.isEmpty ? CardWorkWords.unreadable : why, ink: Look.warning)
                }
                recordChanges(live)
            }
        }
    }

    @ViewBuilder
    private func branchChanges(_ report: CardChangesReport) -> some View {
        CardFold("The branch",
                 note: "\(report.ahead) ahead of \(report.trunk), \(report.behind) behind",
                 open: fold("branch")) {
            VStack(alignment: .leading, spacing: 6) {
                // The review's rubric, the daemon's words verbatim, only
                // while the verdict is for the branch as it stands.
                if report.review.current {
                    ForEach(Array(report.review.rubricLines.enumerated()), id: \.offset) { pair in
                        CardLine(pair.element)
                    }
                }
                ForEach(report.commits) { commit in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(commit.sha8).lookFont(.fine).monospaced()
                            .foregroundStyle(Look.muted)
                        CardLine(commit.subject, ink: Look.text)
                    }
                }
                if report.commitsTruncated {
                    CardLine("More commits than are listed.", style: .fine)
                }
            }
        }
        if report.files.isEmpty {
            CardLine(CardWorkWords.none)
        } else {
            CardWorkFiles(files: CardWorkFile.rows(report.files), chosen: changeFile,
                          wide: wide, tests: true, more: report.filesTruncated
                            ? "\(report.filesTotal) files changed, not all listed" : "",
                          pick: openChange) { branchDiff(report) }
        }
        lineNotesBar
        if !report.mergeOffered, !report.mergeRefusal.isEmpty { CardLine(report.mergeRefusal) }
    }

    @ViewBuilder
    private func branchDiff(_ report: CardChangesReport) -> some View {
        if let at = changeFile, at < report.files.count {
            let file = report.files[at]
            if file.binary {
                CardLine(CardWorkWords.binary)
            } else if let diff = changeDiff {
                if diff.available {
                    ChangeDiffNotesView(path: file.path, tip: report.branchTip,
                                        lines: changeLines, notes: $model.lineNotes,
                                        at: $model.noteAt, words: model.noteWords,
                                        write: { model.noteWords = $0 })
                    if diff.truncated { CardLine(CardWorkWords.cutShort, style: .fine) }
                } else {
                    CardLine(diff.reason, ink: Look.warning)
                }
            } else {
                LookLoading(CardWorkWords.readingFile)
            }
        }
    }

    @ViewBuilder
    private func recordChanges(_ live: BoardCard) -> some View {
        if live.workRecord == nil {
            CardLine(CardWorkWords.none)
        } else if let record = workRecord {
            CardLine(CardWorkWords.watched, style: .fine)
            CardLine(WorkRecordFormat.summary(record),
                     ink: record.filesAvailable ? Look.muted : Look.warning)
            if !record.files.isEmpty {
                CardWorkFiles(files: CardWorkFile.rows(record.files), chosen: openFile,
                              wide: wide, tests: false, more: "",
                              pick: openDiff) { recordDiff(record) }
            }
        } else {
            LookLoading("Dark Army is fetching what it wrote down\u{2026}")
        }
    }

    @ViewBuilder
    private func recordDiff(_ record: WorkRecord) -> some View {
        if let at = openFile, at < record.files.count {
            if record.files[at].binary {
                CardLine(CardWorkWords.binary)
            } else if let diff = fileDiff {
                if diff.available {
                    ChangeDiffNotesView(path: record.files[at].path, tip: "",
                                        lines: fileLines, notes: .constant([]),
                                        at: .constant(nil), words: "", write: { _ in },
                                        takesNotes: false)
                    if diff.truncated { CardLine(CardWorkWords.cutShort, style: .fine) }
                } else {
                    CardLine(diff.reason, ink: Look.warning)
                }
            } else {
                LookLoading(CardWorkWords.readingFile)
            }
        }
    }

    func openDiff(_ index: Int) {
        guard let live, let record = workRecord, index < record.files.count else { return }
        openFile = index
        fileDiff = nil
        fileLines = []
        // The page says so itself.
        if record.files[index].binary { return }
        Task {
            let fetched = await client.workRecordDiff(live.id, file: index)
            guard openFile == index else { return }
            var diff = fetched ?? WorkRecordDiff()
            if fetched == nil { diff.reason = CardChangeDiff.unreadable.reason }
            fileLines = diff.available ? DiffNotes.lines(diff.text) : []
            fileDiff = diff
        }
    }

    /// The record's first file, once its list is the one on show.
    func openFirstOfRecord() {
        guard changesOpen, let live, openFile == nil, let record = workRecord,
              !showsChanges(live) || changesFailed || changes?.available == false,
              let first = CardWorkFile.opened(CardWorkFile.rows(record.files)) else { return }
        openDiff(first)
    }

    /// The notes not sent yet, whom they go to and their one button. A
    /// success clears the ones that went and re-reads the thread, where the
    /// daemon says whether they were typed or are waiting.
    @ViewBuilder
    var lineNotesBar: some View {
        if !model.lineNotes.isEmpty {
            LookCard {
                VStack(alignment: .leading, spacing: 6) {
                    HStack(spacing: 10) {
                        CardLine(CardWorkWords.notes(model.lineNotes.count, for: workerName),
                                 ink: Look.text)
                        Spacer(minLength: 8)
                        LookVerbButton(verb: LookVerb(
                            id: "send-notes",
                            title: DiffNotes.buttonTitle(count: model.lineNotes.count),
                            symbol: "paperplane", role: .main,
                            key: WindowCommands.row(.sendNotes)?.key.glyph) { sendLineNotes() })
                            .disabled(lineNotesSending)
                    }
                    if !lineNotesRefusal.isEmpty {
                        LookRefused(words: lineNotesRefusal, retry: { sendLineNotes() })
                    }
                }
            }
        }
    }

    /// Who reads the notes.
    var workerName: String {
        guard let live else { return "the assistant" }
        if let (row, _) = agent(for: live.sessionId), !row.nickname.isEmpty { return row.nickname }
        return live.closedByName.isEmpty ? "the assistant" : live.closedByName
    }

    // MARK: - What ran

    @ViewBuilder
    private var ranPart: some View {
        if let live {
            if !live.sessionId.isEmpty { runSection }
            if live.workRecord != nil { workRecordSection }
            if hasContent(.session) {
                CardPart("Who works on it") { sessionSection }
            }
            if live.sessionId.isEmpty, live.workRecord == nil {
                CardLine("Nothing ran yet.")
            }
        }
    }

    /// Durable record of the bound session, fetched once per open. Absence
    /// is words, never a blank pane or a zero standing in for unknown.
    private var runSection: some View {
        CardPart("The run") {
            if let line = SessionRecordFormat.absenceLine(
                report: runReport, fetchFailed: runFetchFailed) {
                if runReport == nil && !runFetchFailed { LookLoading(line) } else { CardLine(line) }
            } else if let rec = runReport?.session {
                runRecordRows(rec, live: runReport?.live == true)
            }
        }
    }

    @ViewBuilder
    private func runRecordRows(_ rec: SessionRecord, live: Bool) -> some View {
        if live { CardLine("Still working — figures so far.") }
        property("Duration", SessionRecordFormat.durationText(
            firstSeen: rec.firstSeen, endedAt: rec.endedAt, lastSeen: rec.lastSeen))
        property("Steps", rec.turns > 0 ? "\(rec.turns)" : "—")
        property("Cost", SessionRecordFormat.costText(usd: rec.costUsd, source: rec.costSource))
        property("Tokens", rec.tokens.map(Format.count) ?? "—")
        if let model = runModelLine(rec) { property("Model", model) }
        if rec.subagents > 0 { property("Helpers", "\(rec.subagents)") }
        if !SessionRecordFormat.toolsLine(rec.tools).isEmpty {
            CardLine(SessionRecordFormat.toolsLine(rec.tools))
        }
        if !rec.attribution.isEmpty { CardLine(rec.attribution.joined(separator: " · ")) }
        if !rec.title.isEmpty { CardLine(rec.title) }
    }

    /// What Dark Army observed the run do. Every sentence is the daemon's,
    /// drawn verbatim, so the Mac and the phone say the same thing about the
    /// same record.
    private var workRecordSection: some View {
        CardPart("What Dark Army wrote down") {
            CardLine(CardWorkWords.watched, style: .fine)
            if let record = workRecord {
                workRecordBody(record)
            } else {
                LookLoading("Dark Army is fetching what it wrote down\u{2026}")
            }
        }
    }

    @ViewBuilder
    private func workRecordBody(_ record: WorkRecord) -> some View {
        if !verdictWords(record.verdict).isEmpty { CardLine(verdictWords(record.verdict)) }
        if !record.report.isEmpty {
            // Somebody else's words: rendered with their links stripped,
            // never parsed and never used to decide anything.
            LookProse(CardText.separated(record.report), reader: .cardWork)
        }
        CardLine(WorkRecordFormat.summary(record),
                 ink: record.filesAvailable ? Look.muted : Look.warning)
        // The helper, the partner and the procedure rules: the daemon's own
        // sentences, only where there is something to say.
        if record.shuntDelegations > 0 && !record.shuntWords.isEmpty { CardLine(record.shuntWords) }
        if record.partnerHandoffs > 0 && !record.partnerWords.isEmpty { CardLine(record.partnerWords) }
        if !record.procedureWords.isEmpty { CardLine(record.procedureWords) }
    }

    // MARK: - Who works on it

    /// The subject ladder, matching the card face's one-chip rule: the session
    /// doing the work first, the one refining it second, and the one that
    /// filed the card only while neither of the others exists and it still
    /// resolves in the fleet.
    @ViewBuilder
    var sessionSection: some View {
        if let live, !live.sessionId.isEmpty {
            sessionDetails(for: live.sessionId, heading: "The assistant on this card")
        } else if let live, live.refineState == "live", !live.refineSessionId.isEmpty {
            sessionDetails(for: live.refineSessionId, heading: "The session refining this card")
        } else if let live, live.isAgentAuthored, agent(for: live.author) != nil {
            sessionDetails(for: live.author, heading: "The session that added this card")
        }
    }

    @ViewBuilder
    private func sessionDetails(for sessionId: String, heading: String) -> some View {
        HStack(spacing: 10) {
            if let (row, bucket) = agent(for: sessionId) {
                let name = row.nickname.isEmpty ? String(row.sessionId.prefix(8)) : row.nickname
                LookFace(slug: Cast.character(for: row),
                         state: bucket == "running" ? .working
                            : bucket == "waiting" ? .needsYou : .quiet)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    CardLine(name, ink: Look.text, style: .body)
                    CardLine(heading, style: .fine)
                }
                Spacer(minLength: 8)
                StateMarkView(mark: AgentStateMark(bucket: bucket), size: 11)
                CardLine(bucketLabel(row, bucket))
                if row.isJumpable {
                    LookVerbButton(verb: LookVerb(id: "jump-\(sessionId)", title: "Jump to it",
                                                  role: .plain) { jump(row) })
                }
            } else {
                CardLine("session \(String(sessionId.prefix(8))) — the fleet no longer lists it")
            }
        }
    }

    // MARK: - Timeline

    /// The moments in the card's life, in the daemon's order: when, what and
    /// its note, and the time since the row before. A moment the daemon never
    /// saw reads "not observed". Under them, where the card is now, against
    /// the report's own clock, so nothing here ticks.
    @ViewBuilder
    var timelineSection: some View {
        if let report = timeline {
            LookCard {
                VStack(alignment: .leading, spacing: 8) {
                    if !report.available {
                        CardLine(report.reason.isEmpty ? "the timeline could not be read"
                                                       : report.reason, ink: Look.warning)
                    } else {
                        timelineRows(report)
                    }
                }
            }
        } else {
            LookLoading("Reading the timeline\u{2026}")
        }
    }

    @ViewBuilder
    private func timelineRows(_ report: CardTimelineReport) -> some View {
        let rows = CardTimeline.rows(report)
        if rows.isEmpty { CardLine("nothing recorded yet") }
        Grid(alignment: .leadingFirstTextBaseline, horizontalSpacing: 14, verticalSpacing: 8) {
            ForEach(rows) { row in
                GridRow {
                    Text(row.when)
                        .foregroundStyle(row.when == CardTimeline.notObserved
                                         ? Look.subtle : Look.muted)
                        .monospacedDigit()
                    VStack(alignment: .leading, spacing: 1) {
                        CardLine(row.label, ink: Look.text, style: .body)
                        if !row.note.isEmpty { CardLine(row.note, style: .fine) }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    Text(row.gap ?? "")
                        .foregroundStyle(Look.muted)
                        .monospacedDigit()
                        .gridColumnAlignment(.trailing)
                }
                .lookFont(.detail)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(timelineSpoken(row))
            }
        }
        if report.truncated { CardLine("older moments not listed", style: .fine) }
        if !report.recentOnlyNote.isEmpty { CardLine(report.recentOnlyNote, style: .fine) }
        if let line = CardTimeline.openLine(report, now: report.generatedAt) {
            Rectangle().fill(Look.line).frame(height: 1)
            CardLine(line, ink: Look.text)
        }
    }

    // MARK: - The reads

    func timelineSpoken(_ row: CardTimeline.Row) -> String {
        var parts = [row.label]
        if !row.note.isEmpty { parts.append(row.note) }
        parts.append(row.when)
        if let gap = row.gap, !gap.isEmpty { parts.append("after " + gap) }
        return parts.joined(separator: ", ")
    }

    func loadTimeline() async {
        guard let live else {
            timeline = nil; evidence = nil; decisionsRead = nil; return
        }
        let id = live.id
        // Held answer first (`CardFetchHold`); a failed read keeps it.
        timeline = client.cardHold.timeline.value(for: id)
        guard let report = await client.boardCardReport(id) else { return }
        if !Task.isCancelled {
            evidence = report.evidence
            decisionsRead = report.decisions.map { (cardId: id, rows: $0) }
        }
        guard let fresh = report.timeline else { return }
        client.cardHold.timeline.store(fresh, for: id)
        if !Task.isCancelled { timeline = fresh }
    }

    func runModelLine(_ rec: SessionRecord) -> String? {
        let bits = [rec.provider,
                    rec.primaryModel.isEmpty ? "" : Format.model(rec.primaryModel)]
            .filter { !$0.isEmpty }
        return bits.isEmpty ? nil : bits.joined(separator: " · ")
    }

    /// CHANGES is drawn on a Done or ended card that remembers a branch.
    func showsChanges(_ live: BoardCard) -> Bool {
        !live.worktreeBranch.isEmpty && (stage == .done || stage == .ended)
    }

    var changesOpen: Bool {
        shownTab == .work
    }

    /// One request per open and per moment the page can go stale — never
    /// per frame, and never while the section is closed.
    var changesFetchKey: String {
        guard changesOpen, let live else { return "closed" }
        return "\(live.id)-\(live.mergeState)-\(live.reviewVerdict)-\(live.reviewRunning)-\(live.reviewMergeRunning)"
    }

    func sendLineNotes() {
        guard let live, !model.lineNotes.isEmpty, !lineNotesSending else { return }
        let sentId = live.id
        let sent = model.lineNotes
        lineNotesSending = true
        lineNotesRefusal = ""
        Task { @MainActor in
            let result = await client.boardLineNotes(cardId: sentId, notes: sent)
            lineNotesSending = false
            // The window is reused: a swap already cleared the notes, and the
            // outcome belongs to the card it was sent for.
            if result.ok {
                model.lineNotes.removeAll { held in sent.contains(held) }
                await loadThread()
            } else {
                lineNotesRefusal = result.detail
            }
        }
    }

    /// One named session's terminal; a refusal in words lands under the row.
    func jump(_ row: Agent) {
        if row.ownTerminal {
            NotificationCenter.default.post(
                name: .panelShowSession, object: row.sessionId,
                userInfo: ["terminal": true, "front": true, "raw": true])
            return
        }
        let id = card.id
        Task { @MainActor in
            let result = await client.act("reveal_session", session: row.sessionId)
            if result.ok {
                NotificationCenter.default.post(name: .panelDidJump, object: nil)
            } else {
                state.refuse(id, result.detail.isEmpty ? "No terminal to jump to."
                                                       : result.detail)
            }
        }
    }

    /// One request per open and per stage change, not per frame: a card
    /// that moved has a new moment to list.
    var timelineFetchKey: String {
        "\(live?.id ?? "")-\(stage)-\(live?.runStepCount ?? 0)"
    }

    /// Re-fetched when the record changes, not on every frame: the headline
    /// on the snapshot carries the stamp of when Dark Army wrote it down, so the
    /// key moves exactly once per finished run.
    var workRecordFetchKey: String {
        "\(live?.id ?? "")-\(live?.workRecord?.at ?? 0)"
    }

    /// The daemon's own sentence for a verdict. Kept here rather than fetched
    /// so an older daemon's record still reads as words; a verdict this build
    /// does not know draws **nothing** rather than an invented line.
    func verdictWords(_ verdict: String) -> String {
        switch verdict {
        case "closed": return "The assistant said it had finished this card."
        case "manual": return "The assistant left a check for somebody to do by hand."
        case "quiet": return "The run ended without the assistant saying anything."
        default: return ""
        }
    }

    func loadRunRecord() async {
        runReport = nil
        runFetchFailed = false
        guard let sid = live?.sessionId, !sid.isEmpty else { return }
        // Held answer first (`CardFetchHold`); a failed read keeps it and
        // says nothing was lost.
        let held = client.cardHold.runRecord.value(for: sid)
        runReport = held
        if let report = await client.sessionRecord(sid) {
            client.cardHold.runRecord.store(report, for: sid)
            if !Task.isCancelled { runReport = report }
        } else if held == nil {
            runFetchFailed = true
        }
    }

    func loadChanges() async {
        guard changesOpen, let live, showsChanges(live) else {
            changes = nil
            changesFailed = false
            changeFile = nil
            changeDiff = nil
            changeLines = []
            openFirstOfRecord()
            return
        }
        let report = await client.cardChanges(live.id)
        guard !Task.isCancelled else { return }
        guard let report else {
            // What was read before stays, with its open file.
            changesFailed = changes == nil
            openFirstOfRecord()
            return
        }
        let before = changes
        changes = report
        changesFailed = false
        let kept = changeFile.flatMap { at in
            before.flatMap { at < $0.files.count ? $0.files[at].path : nil }
        }
        let first = CardWorkFile.opened(CardWorkFile.rows(report.files), kept: kept)
        // The same branch and the same file: what is on screen still holds.
        if let first, first == changeFile, before?.branchTip == report.branchTip { return }
        changeFile = nil
        changeDiff = nil
        changeLines = []
        if let first { readChange(first) }
        openFirstOfRecord()
    }

    /// A file a person pressed.
    func openChange(_ index: Int) {
        if let report = changes, index >= 0, index < report.files.count {
            PanelAnalytics.track("card_change_opened", [
                "is_test": report.files[index].isTest,
                "position": min(index, 200),
                "tests": min(report.files.filter { $0.isTest }.count, 200)])
        }
        readChange(index)
    }

    private func readChange(_ index: Int) {
        guard let live, let report = changes, index < report.files.count else { return }
        let tip = report.branchTip
        changeFile = index
        changeDiff = tip.isEmpty ? .unreadable : nil
        changeLines = []
        // The page says so itself.
        if tip.isEmpty || report.files[index].binary { return }
        Task {
            let fetched = await client.cardChangeDiff(live.id, file: index, tip: tip)
            guard changeFile == index, changes?.branchTip == tip else { return }
            let diff = fetched ?? CardChangeDiff.unreadable
            changeLines = diff.available ? DiffNotes.lines(diff.text) : []
            changeDiff = diff
        }
    }

    func loadWorkRecord() async {
        workRecord = nil
        openFile = nil
        fileDiff = nil
        fileLines = []
        guard let live else { return }
        // Absent on the card means there is nothing to fetch. Fetching anyway
        // would turn "no record" into a request per open for every card that
        // has never been run.
        guard live.workRecord != nil else { return }
        let id = live.id
        // Held answer first (`CardFetchHold`); a failed read keeps it. It is
        // keyed on the card *and* the run's stamp: a new run is a new record,
        // and the last run's is never drawn under this one's headline.
        let held = CardFetchHold.workRecordKey(id: id, at: live.workRecord?.at)
        workRecord = client.cardHold.workRecord.value(for: held)
        openFirstOfRecord()
        if let full = await client.boardCard(id)?.workRecordFull {
            client.cardHold.workRecord.store(full, for: held)
            if !Task.isCancelled {
                workRecord = full
                openFirstOfRecord()
            }
            return
        }
        // An older per-card reply carried no record; the dedicated route is
        // the fallback rather than a second normal path.
        if let fresh = await client.workRecordReport(id)?.record {
            client.cardHold.workRecord.store(fresh, for: held)
            if !Task.isCancelled {
                workRecord = fresh
                openFirstOfRecord()
            }
        }
    }
}

/// The files beside the open one's changes: a column in a wide page, a list
/// to press above them in a narrow one. Tests stand first, under their own
/// heading; one file is open at a time.
struct CardWorkFiles<Diff: View>: View {
    static var listWidth: CGFloat { 240 }
    static var height: CGFloat { 460 }
    let files: [CardWorkFile]
    let chosen: Int?
    let wide: Bool
    /// Whether the read says which files are tests.
    let tests: Bool
    let more: String
    let pick: (Int) -> Void
    @ViewBuilder let diff: Diff

    private struct Group: Identifiable {
        let id: String
        let files: [CardWorkFile]
    }

    private var groups: [Group] {
        guard tests else { return [Group(id: "", files: files)] }
        let checks = files.filter(\.isTest), rest = files.filter { !$0.isTest }
        return [Group(id: checks.isEmpty ? CardChangeGroups.noTestsLine
                        : CardChangeGroups.testsTitle(checks.count), files: checks),
                Group(id: checks.isEmpty ? "" : CardChangeGroups.restTitle(rest.count),
                      files: rest)]
            .filter { !$0.files.isEmpty || !$0.id.isEmpty && checks.isEmpty }
    }

    var body: some View {
        if wide {
            HStack(alignment: .top, spacing: 14) {
                LookCard {
                    ScrollView {
                        LazyVStack(alignment: .leading, spacing: 4) {
                            ForEach(groups) { group in
                                if !group.id.isEmpty { heading(group.id) }
                                ForEach(group.files) { row($0) }
                            }
                            if !more.isEmpty { heading(more) }
                        }
                    }
                    .frame(maxHeight: Self.height)
                }
                .frame(width: Self.listWidth)
                open
            }
        } else {
            VStack(alignment: .leading, spacing: 10) {
                Menu {
                    ForEach(groups) { group in
                        Section(group.id) {
                            ForEach(group.files) { file in
                                Button("\(file.path)  \(file.counts)") { choose(file.id) }
                            }
                        }
                    }
                } label: {
                    HStack(spacing: 6) {
                        Text(files.first { $0.id == chosen }?.path ?? CardWorkWords.files(files.count))
                            .lineLimit(1)
                            .truncationMode(.middle)
                        Image(systemName: "chevron.up.chevron.down")
                            .foregroundStyle(Look.muted)
                            .accessibilityHidden(true)
                    }
                    .lookFont(.detail, .medium)
                    .foregroundStyle(Look.text)
                    .padding(.horizontal, 12)
                    .frame(minHeight: Look.Size.control)
                    .background(Capsule().fill(Look.raised))
                    .contentShape(Capsule())
                }
                .menuStyle(.button)
                .buttonStyle(.plain)
                .menuIndicator(.hidden)
                .clickable()
                .accessibilityLabel("The changed files")
                if !more.isEmpty { heading(more) }
                open
            }
        }
    }

    private var open: some View {
        VStack(alignment: .leading, spacing: 8) { diff }
            .frame(maxWidth: .infinity, alignment: .topLeading)
    }

    private func heading(_ words: String) -> some View {
        CardLine(words, style: .fine).padding(.top, 4)
    }

    /// Pressing the open one again leaves it open.
    private func choose(_ id: Int) { if id != chosen { pick(id) } }

    private func row(_ file: CardWorkFile) -> some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
        return DecryptButton { choose(file.id) } label: {
            VStack(alignment: .leading, spacing: 2) {
                Text(file.path)
                    .lookFont(.detail, chosen == file.id ? .semibold : .regular)
                    .foregroundStyle(Look.text)
                    .lineLimit(1)
                    .truncationMode(.middle)
                HStack(spacing: 6) {
                    if !file.tag.isEmpty { Text(file.tag) }
                    Text(file.counts).monospacedDigit()
                }
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 6)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background { if chosen == file.id { shape.fill(Look.selected) } }
            .contentShape(shape)
        }
        .buttonStyle(LookBareStyle(shape: shape))
        .help(file.path)
        .accessibilityLabel([file.path, file.tag, file.counts].filter { !$0.isEmpty }
            .joined(separator: ", "))
        .accessibilityAddTraits(chosen == file.id ? .isSelected : [])
    }
}
