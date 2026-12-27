import AppKit
import SwiftUI

// The Work page of a card window: what changed, what ran and how it went.

extension CardWindowView {
    /// The moments in the card's life, in the daemon's order, three columns:
    /// when / what (and its note) / the time since the previous row. Words
    /// only — a moment the daemon never saw reads "not observed" in the
    /// time column and the gap after it says so too. Beneath a hairline,
    /// one line saying where the card is now, formatted once against the
    /// report's own clock so nothing here ticks.
    @ViewBuilder
    var timelineSection: some View {
        if let report = timeline {
            VStack(alignment: .leading, spacing: 6) {
                if !report.available {
                    Text(report.reason.isEmpty ? "the timeline could not be read"
                                               : report.reason)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.amber)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    let rows = CardTimeline.rows(report)
                    if rows.isEmpty {
                        Text("nothing recorded yet")
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.dim)
                    }
                    Grid(alignment: .leading, horizontalSpacing: 12, verticalSpacing: 3) {
                        ForEach(rows) { row in
                            GridRow {
                                Text(row.when)
                                    .font(Theme.mono(11))
                                    .foregroundStyle(row.when == CardTimeline.notObserved
                                                     ? Theme.dim : Theme.phosphor)
                                    .gridColumnAlignment(.leading)
                                VStack(alignment: .leading, spacing: 1) {
                                    Text(row.label)
                                        .font(Theme.mono(11, weight: row.durable ? .medium : .regular))
                                        .foregroundStyle(Theme.phosphor)
                                    if !row.note.isEmpty {
                                        Text(row.note)
                                            .font(Theme.mono(10))
                                            .foregroundStyle(Theme.dim)
                                    }
                                }
                                .fixedSize(horizontal: false, vertical: true)
                                Text(row.gap ?? "")
                                    .font(Theme.mono(11))
                                    .foregroundStyle(Theme.dim)
                                    .gridColumnAlignment(.trailing)
                            }
                            .accessibilityElement(children: .ignore)
                            .accessibilityLabel(timelineSpoken(row))
                        }
                    }
                    if report.truncated {
                        Text("older moments not listed")
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.dim)
                    }
                    if !report.recentOnlyNote.isEmpty {
                        Text(report.recentOnlyNote)
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if let line = CardTimeline.openLine(report, now: report.generatedAt) {
                        Rectangle().fill(Theme.hair).frame(height: 1)
                            .padding(.vertical, 2)
                        Text(line)
                            .font(Theme.mono(11, weight: .medium))
                            .foregroundStyle(Theme.phosphor)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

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

    /// Durable record of the bound session, fetched once per open. Absence
    /// is words, never a blank pane or a zero standing in for unknown.
    @ViewBuilder
    var runSection: some View {
        if let live, !live.sessionId.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                CardSectionTitle("WHAT RAN", tint: Theme.phosphor)
                if let line = SessionRecordFormat.absenceLine(
                    report: runReport, fetchFailed: runFetchFailed) {
                    // Still loading: the sentence wears `LoadingLine`'s
                    // caret (Q9); every other absence is a plain fact.
                    if runReport == nil && !runFetchFailed {
                        LoadingLine(text: line, font: .system(size: 12), color: Theme.muted)
                    } else {
                        Text(line)
                            .font(.system(size: 12))
                            .foregroundStyle(Theme.muted)
                    }
                } else if let rec = runReport?.session {
                    runRecordRows(rec, live: runReport?.live == true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder
    func runRecordRows(_ rec: SessionRecord, live: Bool) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            if live {
                Text("Still working — figures so far.")
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.muted)
            }
            runDetail("Duration", SessionRecordFormat.durationText(
                firstSeen: rec.firstSeen, endedAt: rec.endedAt,
                lastSeen: rec.lastSeen))
            runDetail("Steps", rec.turns > 0 ? "\(rec.turns)" : "—")
            runDetail("Cost", SessionRecordFormat.costText(
                usd: rec.costUsd, source: rec.costSource))
            runDetail("Tokens", rec.tokens.map(Format.count) ?? "—")
            if let model = runModelLine(rec) {
                runDetail("Model", model)
            }
            if rec.subagents > 0 {
                runDetail("Helpers", "\(rec.subagents)")
            }
            if !SessionRecordFormat.toolsLine(rec.tools).isEmpty {
                Text(SessionRecordFormat.toolsLine(rec.tools))
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !rec.attribution.isEmpty {
                Text(rec.attribution.joined(separator: " · "))
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !rec.title.isEmpty {
                Text(rec.title)
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    func runModelLine(_ rec: SessionRecord) -> String? {
        let bits = [rec.provider,
                    rec.primaryModel.isEmpty ? "" : Format.model(rec.primaryModel)]
            .filter { !$0.isEmpty }
        return bits.isEmpty ? nil : bits.joined(separator: " · ")
    }

    func runDetail(_ label: String, _ value: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(label)
                .font(.system(size: 11))
                .foregroundStyle(Theme.subtle)
                .frame(width: 72, alignment: .leading)
            Text(value)
                .font(.system(size: 12))
        }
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

    func loadChanges() async {
        guard changesOpen, let live, showsChanges(live) else {
            changes = nil
            changesFailed = false
            changeFile = nil
            changeDiff = nil
            changeLines = []
            return
        }
        if let report = await client.cardChanges(live.id) {
            changes = report
            changesFailed = false
        } else {
            changesFailed = changes == nil
        }
        changeFile = nil
        changeDiff = nil
        changeLines = []
    }

    func openChange(_ index: Int) {
        guard let live, let tip = changes?.branchTip, !tip.isEmpty else { return }
        if changeFile == index {
            changeFile = nil
            changeDiff = nil
            changeLines = []
            return
        }
        changeFile = index
        changeDiff = nil
        changeLines = []
        if let report = changes, index >= 0, index < report.files.count {
            PanelAnalytics.track("card_change_opened", [
                "is_test": report.files[index].isTest,
                "position": min(index, 200),
                "tests": min(report.files.filter { $0.isTest }.count, 200)])
        }
        Task {
            let fetched = await client.cardChangeDiff(live.id, file: index, tip: tip)
            guard changeFile == index else { return }
            let diff = fetched ?? CardChangeDiff.unreadable
            changeLines = diff.available ? DiffNotes.lines(diff.text) : []
            changeDiff = diff
        }
    }

    /// The branch against the main line: commits, then files with their
    /// added and removed lines, a file's changes on a tap, the review's
    /// verdict and the three buttons. Every sentence is the daemon's or the
    /// rule's; this view composes none.
    @ViewBuilder
    var changesSection: some View {
        if let live, showsChanges(live) {
            VStack(alignment: .leading, spacing: 6) {
                CardSectionTitle("CHANGES", tint: Theme.phosphor)
                if let report = changes {
                    changesBody(report)
                } else if changesFailed {
                    Text("Dark Army could not read this branch's changes.")
                        .font(.system(size: 12))
                        .foregroundStyle(Theme.attention)
                } else {
                    LoadingLine(text: "Reading the branch…",
                                font: .system(size: 12), color: Theme.muted)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder
    func changesBody(_ report: CardChangesReport) -> some View {
        if !report.available {
            Text(report.reason)
                .font(.system(size: 12))
                .foregroundStyle(Theme.attention)
                .fixedSize(horizontal: false, vertical: true)
        } else {
            // The review's pull-request rubric, the daemon's words verbatim,
            // only while the verdict is for the branch as it stands.
            if report.review.current {
                ForEach(Array(report.review.rubricLines.enumerated()), id: \.offset) { pair in
                    Text(pair.element)
                        .font(.system(size: 12))
                        .foregroundStyle(Theme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                }
            }
            Text("\(report.ahead) ahead of \(report.trunk), \(report.behind) behind")
                .font(.system(size: 12))
                .foregroundStyle(Theme.muted)
            ForEach(report.commits) { commit in
                HStack(spacing: 8) {
                    Text(commit.sha8)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.muted)
                    Text(commit.subject)
                        .font(.system(size: 12))
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            if report.commitsTruncated {
                Text("· more commits than are listed")
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.subtle)
            }
            changeGroups(report)
            if report.filesTruncated {
                Text("· \(report.filesTotal) files changed, not all listed")
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.subtle)
            }
            lineNotesBar
            if !report.mergeOffered, !report.mergeRefusal.isEmpty {
                Text(report.mergeRefusal)
                    .font(.system(size: 11))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// Tests first under their own heading, everything else under a second;
    /// no tests says so once. Every row keeps its listing index.
    @ViewBuilder
    func changeGroups(_ report: CardChangesReport) -> some View {
        let groups = CardChangeGroups.split(report.files)
        if !groups.tests.isEmpty {
            Text(CardChangeGroups.testsTitle(groups.tests.count))
                .font(Theme.mono(10))
                .foregroundStyle(Theme.muted)
            ForEach(groups.tests, id: \.index) { row in
                changeFileRow(row.index, row.file)
            }
            if !groups.rest.isEmpty {
                Text(CardChangeGroups.restTitle(groups.rest.count))
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.muted)
            }
        } else if !report.files.isEmpty {
            Text(CardChangeGroups.noTestsLine)
                .font(Theme.mono(10))
                .foregroundStyle(Theme.muted)
        }
        ForEach(groups.rest, id: \.index) { row in
            changeFileRow(row.index, row.file)
        }
    }

    @ViewBuilder
    func changeFileRow(_ index: Int, _ file: CardChangeFile) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 8) {
                Text(file.path)
                    .font(Theme.mono(11))
                    .frame(maxWidth: .infinity, alignment: .leading)
                Text(file.binary ? "binary" : "+\(file.added) \u{2212}\(file.removed)")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.muted)
            }
            .contentShape(Rectangle())
            .onTapGesture { openChange(index) }
            .clickable()
            if changeFile == index {
                if let diff = changeDiff {
                    if diff.available {
                        ChangeDiffNotesView(
                            path: file.path, tip: changes?.branchTip ?? "",
                            lines: changeLines, notes: $model.lineNotes)
                        if diff.truncated {
                            Text("· cut short")
                                .font(.system(size: 10))
                                .foregroundStyle(Theme.subtle)
                        }
                    } else {
                        Text(diff.reason)
                            .font(.system(size: 11))
                            .foregroundStyle(Theme.attention)
                    }
                } else {
                    LoadingLine(text: "Reading that file…",
                                font: .system(size: 11), color: Theme.muted)
                }
            }
        }
    }

    /// The held notes' one button, under the file list, and the daemon's own
    /// words when it refuses. A success clears the notes and re-reads the
    /// thread, where the daemon says whether they were typed or are waiting.
    @ViewBuilder
    var lineNotesBar: some View {
        if !model.lineNotes.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                Button(DiffNotes.buttonTitle(count: model.lineNotes.count)) { sendLineNotes() }
                    .buttonStyle(.plain)
                    .font(Theme.mono(11))
                    .foregroundStyle(lineNotesSending ? Theme.faint : Theme.phosphorBright)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .overlay(Rectangle().strokeBorder(Theme.phosphor, lineWidth: 1))
                    .disabled(lineNotesSending)
                    .clickable(!lineNotesSending)
                if !lineNotesRefusal.isEmpty {
                    Text(lineNotesRefusal)
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.attention)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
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

    /// The assistant, if one is bound — identity and Jump only. Asking a
    /// question about the card is the thread below, not a one-way send at
    /// the session.
    /// The subject ladder, matching the card face's one-chip rule: the session
    /// doing the work first, the one refining it second, and the one that
    /// filed the card only while neither of the others exists. The author
    /// variant is drawn only when the author still resolves in the fleet, so
    /// every old card whose author is long gone adds no noise.
    @ViewBuilder
    var sessionSection: some View {
        if let live, !live.sessionId.isEmpty {
            sessionDetails(for: live.sessionId,
                           heading: "The assistant on this card")
        } else if let live, live.refineState == "live",
                  !live.refineSessionId.isEmpty {
            sessionDetails(for: live.refineSessionId,
                           heading: "The session refining this card")
        } else if let live, live.isAgentAuthored,
                  agent(for: live.author) != nil {
            sessionDetails(for: live.author,
                           heading: "The session that added this card")
        }
    }

    /// One named session's terminal; a refusal in words lands under the row.
    func jump(_ row: Agent) {
        if row.ownTerminal {
            NotificationCenter.default.post(
                name: .panelShowSession, object: row.sessionId,
                userInfo: ["terminal": true])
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

    @ViewBuilder
    func sessionDetails(for sessionId: String, heading: String) -> some View {
        let found = agent(for: sessionId)
        VStack(alignment: .leading, spacing: 8) {
            Text(heading)
                .font(Theme.mono(11, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
            HStack(spacing: 8) {
                if let (row, bucket) = found {
                    Text(row.nickname.isEmpty
                         ? String(row.sessionId.prefix(8)) : row.nickname)
                        .font(.system(size: 12, weight: .medium))
                    StateMarkView(mark: AgentStateMark(bucket: bucket), size: 11)
                    Text(bucketLabel(row, bucket))
                        .font(.system(size: 11))
                        .foregroundStyle(AgentStateMark(bucket: bucket)
                            .map(StateMarkView.colour) ?? Theme.muted)
                    Spacer()
                    if row.isJumpable {
                        Button("Jump to it") { jump(row) }
                            .controlSize(.small)
                            .clickable()
                    }
                } else {
                    Text("session \(String(sessionId.prefix(8))) — "
                         + "the fleet no longer lists it")
                        .font(.system(size: 11))
                        .foregroundStyle(Theme.muted)
                    Spacer()
                }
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

    func loadWorkRecord() async {
        workRecord = nil
        openFile = nil
        fileDiff = nil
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
        if let full = await client.boardCard(id)?.workRecordFull {
            client.cardHold.workRecord.store(full, for: held)
            if !Task.isCancelled { workRecord = full }
            return
        }
        // An older per-card reply carried no record; the dedicated route is
        // the fallback rather than a second normal path.
        if let fresh = await client.workRecordReport(id)?.record {
            client.cardHold.workRecord.store(fresh, for: held)
            if !Task.isCancelled { workRecord = fresh }
        }
    }

    func openDiff(_ index: Int) {
        guard let live else { return }
        if openFile == index {
            openFile = nil
            fileDiff = nil
            return
        }
        openFile = index
        fileDiff = nil
        Task {
            let fetched = await client.workRecordDiff(live.id, file: index)
            guard openFile == index else { return }
            fileDiff = fetched
        }
    }

    /// What Dark Army observed the run do, under WHAT RAN.
    ///
    /// Every sentence here is the daemon's, drawn verbatim: the caption, the
    /// verdict line and the reason a file list is missing. This view composes
    /// no wording of its own about what happened — that rule is what keeps
    /// the Mac and the phone saying the same thing about the same record.
    @ViewBuilder
    var workRecordSection: some View {
        if let live, live.workRecord != nil {
            VStack(alignment: .leading, spacing: 10) {
                CardSectionTitle("WHAT CHANGED", tint: Theme.phosphor)
                Text("Dark Army watched this run and wrote this down; nothing here is the assistant's own claim. The files are what changed in this project since the work started, which can include another agent working in the same folder.")
                    .font(Theme.Text.micro.prose())
                    .foregroundStyle(Theme.subtle)
                    .fixedSize(horizontal: false, vertical: true)
                if let record = workRecord {
                    workRecordBody(record)
                } else {
                    LoadingLine(text: "Dark Army is fetching what it wrote down…",
                                font: .system(size: 12), color: Theme.muted)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder
    func workRecordBody(_ record: WorkRecord) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            if !verdictWords(record.verdict).isEmpty {
                Text(verdictWords(record.verdict))
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !record.report.isEmpty {
                // The report is somebody else's words: rendered through the
                // existing markdown copy with its link-stripping rule intact,
                // never parsed and never used to decide anything. Each
                // labelled line (**Asked:**, **Changed:** …) is its own block.
                VStack(alignment: .leading, spacing: 6) {
                    workRecordLabel("Report")
                    DocumentProseView(source: CardText.separated(record.report), base: 13,
                                      reader: .cardWork)
                        .equatable()
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            Text(WorkRecordFormat.summary(record))
                .font(Theme.Text.body.prose())
                .foregroundStyle(record.filesAvailable
                                 ? Theme.muted : Theme.attention)
                .fixedSize(horizontal: false, vertical: true)
            // What the shunt helper did — the daemon's own sentence
            // (`shuntWords`), drawn only where something was delegated.
            if record.shuntDelegations > 0 && !record.shuntWords.isEmpty {
                Text(record.shuntWords)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // What the partner did, apart from the helper's line: the
            // daemon's sentence, drawn only where a hand-off ran.
            if record.partnerHandoffs > 0 && !record.partnerWords.isEmpty {
                Text(record.partnerWords)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // Which procedure rules the run kept: the daemon's sentence,
            // one quiet line, absent for a run that was not checked.
            if !record.procedureWords.isEmpty {
                Text(record.procedureWords)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !record.files.isEmpty {
                VStack(alignment: .leading, spacing: 0) {
                    workRecordLabel("Files changed")
                        .padding(.bottom, 6)
                    ForEach(Array(record.files.enumerated()), id: \.offset) { pair in
                        if pair.offset > 0 {
                            Rectangle().fill(Theme.hair).frame(height: 1)
                        }
                        workRecordFileRow(pair.offset, pair.element)
                            .padding(.vertical, 5)
                    }
                }
            }
        }
    }

    func workRecordLabel(_ text: String) -> some View {
        Text(text)
            .font(Theme.Text.meta.prose(.semibold))
            .foregroundStyle(Theme.dim)
    }

    @ViewBuilder
    func workRecordFileRow(_ index: Int, _ file: WorkRecordFile) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                // The whole path, wrapped rather than clipped; the counts
                // keep one right-aligned column.
                Text(file.path)
                    .font(Theme.mono(11))
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Text(WorkRecordFormat.counts(file))
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.muted)
                    .lineLimit(1)
                    .fixedSize()
                    .frame(minWidth: 72, alignment: .trailing)
            }
            .contentShape(Rectangle())
            .onTapGesture { openDiff(index) }
            .clickable()
            if openFile == index {
                if let diff = fileDiff {
                    if diff.available {
                        // A diff is not markdown. Plain monospaced text, and
                        // its own horizontal scroll so a long line never makes
                        // the sheet scroll sideways.
                        ScrollView(.horizontal) {
                            Text(diff.text)
                                .font(Theme.mono(10))
                                .textSelection(.enabled)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .frame(maxHeight: 320)
                        if diff.truncated {
                            Text("· cut short")
                                .font(.system(size: 10))
                                .foregroundStyle(Theme.subtle)
                        }
                    } else {
                        Text(diff.reason)
                            .font(.system(size: 11))
                            .foregroundStyle(Theme.attention)
                    }
                } else {
                    LoadingLine(text: "Reading that file…",
                                font: .system(size: 11), color: Theme.muted)
                }
            }
        }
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

    // MARK: - The queue
}
