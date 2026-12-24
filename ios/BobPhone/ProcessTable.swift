import SwiftUI

/// Trailing tap affordance, reserved in both the row and the header so
/// STATE/CTX stay under their headings once List's own indicator is hidden.
private let kChevronWidth: CGFloat = 12

/// Scan-form age for a fleet row (`12s` / `5m` / `1h`); minutes past the
/// hour are dropped so the figure fits the column. Not `Format.duration`.
enum FleetAge {
    static let width: CGFloat = 36

    static func text(startedAt: Double?, now: Double) -> String {
        guard let start = startedAt, start > 0 else { return "—" }
        let s = Int(max(0, now - start))
        if s < 60 { return "\(s)s" }
        if s < 3600 { return "\(s / 60)m" }
        return "\(s / 3600)h"
    }

    static func spoken(startedAt: Double?, now: Double) -> String {
        guard let start = startedAt, start > 0 else { return "" }
        let s = Int(max(0, now - start))
        if s < 60 { return s == 1 ? "1 second" : "\(s) seconds" }
        if s < 3600 { return s / 60 == 1 ? "1 minute" : "\(s / 60) minutes" }
        return s / 3600 == 1 ? "1 hour" : "\(s / 3600) hours"
    }

    /// Where a row's age counts from: a finished row from the moment it
    /// finished (`finished_at`), every other row, and a finished row an older
    /// Mac sent no stamp for, from its start. Byte-equal in both apps.
    static func anchor(startedAt: Double?, finishedAt: Double, finished: Bool) -> Double? {
        finished && finishedAt > 0 ? finishedAt : startedAt
    }
}

/// One row in the htop-style process table, at phone measure.
///
/// Line 1 is face, NAME, STATE, AGE, CTX. Line 2 is the work description, wrapping,
/// drawn only when the agent has something to say. The work description is no
/// longer a column: NAME is flexible and the command takes a whole line of
/// its own. The Mac's six facts all survive — face, name, state, age, command,
/// context — they just no longer share one cramped line. A live helper line
/// sits between line 1 and the command when the agent has helpers; it is
/// extra, not a column.
///
/// Line 1 fixed = 20 + 42 + 36 + 44 = 142pt; with 32pt of gaps (4 × 8), 24pt of
/// padding, the tile's 24pt of margin (`tileMargin`, both sides) and a trailing
/// chevron (`kChevronWidth` + 8pt gap) that the header also reserves, so
/// STATE/CTX sit under their headings. NAME still has roughly 148pt on a
/// 390pt portrait screen.
/// A 12-char "Captcha-c3f9" (the longest name is now 7 letters) needs ≈94pt,
/// well inside NAME's ≈172pt; the
/// old fixed 76pt is why an 11-char overflow name once truncated.
/// Line 2 = 390 − 24 − chevron ≈ 346pt × up to 3 lines, against ≈19 today.
/// The CTX cell also carries a one-glyph pace marker (`100%↑`, five glyphs ≈
/// 33pt at 11pt mono), which fits the 44pt column without widening it.
///
/// The chevron is drawn here, not by List: a built-in disclosure steals
/// trailing width from the label and the header (a plain row) would miss it.
/// Past `dynamicTypeSize.isAccessibilitySize` the columns are abandoned
/// altogether: five cells that fit in 390pt at 13pt do not fit at 40pt, and a
/// column that cannot fit clips or ends in dots. `stacked` draws the same five
/// facts as labelled lines instead. `columns` is first in source order and
/// holds today's line verbatim, because three other test files count literals
/// in it — the CTX cell and its 44pt frame, the STATE cell and its 42pt one —
/// by finding the **first** occurrence in the file.
struct PhoneProcessRow: View {
    let agent: Agent
    let category: Category
    /// The bound board card's title, worded as the agent sheet words it
    /// (`AgentDetailView.cardLine`). Empty for no card.
    var cardLine: String = ""
    /// How far along the bound card's run probably is, judged against
    /// similar finished work (`RunEstimate`). nil draws no ring.
    var estimate: RunEstimate.Estimate? = nil

    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        Group {
            if dynamicTypeSize.isAccessibilitySize {
                stacked
            } else {
                columns
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .frame(minHeight: 44)
        // The board's card face (`PhoneBoardCard`): a raised, rounded tile
        // with a hairline edge, so Fleet and Board read as one app. The edge
        // takes the state mark's colour on a live row and the tile sinks to
        // the page's surface on a record, the way the board dims what is
        // finished — never colour alone: the STATE word still says it.
        .background(RoundedRectangle(cornerRadius: Theme.cardRadius).fill(tileFill))
        .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius)
            .strokeBorder(tileEdge, lineWidth: 1))
        .padding(.horizontal, Self.tileMargin)
        .padding(.vertical, Self.tileGap)
        .contentShape(Rectangle())
        // No edge on a waiting row: the `!` state mark beside the word says
        // it. A waiter is still never lifted to the top — order is by start
        // time, and status is not a term in it.
        // One element, one sentence. The fields are read out in the order a
        // person would say them rather than as five separate fragments.
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken)
        .accessibilityAddTraits(.isButton)
    }

    private var columns: some View {
        HStack(alignment: .center, spacing: 8) {
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 8) {
                    PixelMark(character: Cast.character(for: agent),
                              state: Cast.state(for: agent, category: category),
                              size: 20)
                    // Which assistant runs this session — the Mac's rail
                    // wears the same mark. Hidden here because the row is
                    // one spoken sentence, and `spoken` names the provider.
                    PhoneProviderMark(provider: agent.provider, size: 11)
                        .accessibilityHidden(true)
                    Text(name)
                        .font(Theme.Text.body.prose(.semibold))
                        .foregroundStyle(Theme.text)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .fixedSize(horizontal: false, vertical: true)
                    localChip
                    // The shared state mark in its own slot, mark or none, so
                    // STATE stays under its heading; hidden from VoiceOver
                    // because `spoken` names the state.
                    Group {
                        if let mark {
                            StateMarkView(mark: mark, size: 11)
                        } else {
                            Color.clear
                        }
                    }
                    .frame(width: Self.markSlot)
                    Text(stateLabel)
                        .font(Theme.Text.micro.mono(.medium))
                        .foregroundStyle(stateColor)
                        // The board's outlined mark on a live row; a
                        // record's word stays bare and faint.
                        .padding(.horizontal, mark == nil ? 0 : 4)
                        .padding(.vertical, mark == nil ? 0 : 1)
                        .overlay(Rectangle().strokeBorder(mark == nil ? Color.clear : stateColor,
                                                          lineWidth: 1))
                        .frame(width: 42, alignment: .leading)
                    ageCell(fixedWidth: true)
                    Text(ctxLabel)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(ctxColor)
                        .frame(width: 44, alignment: .trailing)
                        .accessibilityLabel(ctxSpoken)
                }
                helperLine
                estimateLine
                tabGoneLine
                commandLine
            }
            chevron
        }
    }

    /// The same five facts, one per line, each under its own heading — the
    /// column headings the table drops at these sizes, moved onto the row.
    private var stacked: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                PixelMark(character: Cast.character(for: agent),
                          state: Cast.state(for: agent, category: category),
                          size: 20)
                PhoneProviderMark(provider: agent.provider, size: 11)
                    .accessibilityHidden(true)
                Text(name)
                    .font(Theme.Text.body.prose(.semibold))
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                localChip
            }
            labelled("STATE", stateLabel, stateColor, mark: mark)
            labelledAge
            labelled("CTX", ctxLabel, ctxColor)
            helperLine
            estimateLine
            tabGoneLine
            commandLine
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// The LOCAL mark on a session the Mac says runs on the local model
    /// (`LocalMark`); hidden from VoiceOver because `spoken` says it.
    @ViewBuilder
    private var localChip: some View {
        if LocalMark.shown(agent) {
            Text(LocalMark.word(agent))
                .font(Theme.Text.micro.mono(.medium))
                .foregroundStyle(Theme.phosphor)
                .padding(.horizontal, 4)
                .padding(.vertical, 1)
                .overlay(Rectangle().strokeBorder(Theme.phosphor.opacity(0.6),
                                                  lineWidth: 1))
                .accessibilityHidden(true)
        }
    }

    /// One heading-over-value pair. No `.frame(width:)` and no line cap:
    /// the whole point of the stacked branch is that nothing is clipped.
    private func labelled(_ heading: String, _ value: String,
                          _ tint: Color, mark: AgentStateMark? = nil) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            self.heading(heading)
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                StateMarkView(mark: mark, size: 11)
                Text(value)
                    .font(Theme.Text.meta.mono())
                    .foregroundStyle(tint)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// The heading over a stacked cell. One builder, so no column caption is
    /// written as a second `Text("…")` literal in this file.
    private func heading(_ text: String) -> some View {
        Text(text)
            .font(Theme.Text.micro.mono(.medium))
            .foregroundStyle(Theme.dim)
            .tracking(0.6)
    }

    /// AGE keeps the row's one clock — `ageCell` is shared with `columns`, so
    /// the `TimelineView` stays at a single call site.
    private var labelledAge: some View {
        VStack(alignment: .leading, spacing: 1) {
            heading("AGE")
            ageCell(fixedWidth: false)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// Shared by both branches, so the helper summary is read at exactly one
    /// occurrence in this file. Uncapped at every size: it is prose on its
    /// own line and the dots were hiding it.
    @ViewBuilder
    private var helperLine: some View {
        if helpersVisible {
            Text(agent.subagentSummary)
                .font(Theme.Text.meta.mono())
                .foregroundStyle(Theme.phosphor)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityLabel(helpersSpoken)
        }
    }

    /// Shared by both branches: the estimated-progress ring and its words,
    /// on a line of their own so no column moves. Drawn only while the
    /// bound card is running and the daemon had enough similar finished
    /// work to judge it by.
    @ViewBuilder
    private var estimateLine: some View {
        if let estimate, let text = RunEstimate.line(estimate) {
            HStack(spacing: 6) {
                EstimateRing(fraction: RunEstimate.fraction(estimate),
                             over: estimate.over, size: 13)
                Text(text)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(estimate.over ? Theme.amber : Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .accessibilityLabel(RunEstimate.spoken(estimate))
        }
    }

    /// Shared by both branches. What an agent is working on is the whole
    /// point of line 2, so it runs to as many lines as it needs at every
    /// size; the row is variable-height and `minHeight: 44` is its floor.
    /// Its own line, like the helper summary: the row wraps, and a prefix
    /// on the title would be the title. The words are exactly `tab gone`.
    @ViewBuilder
    private var tabGoneLine: some View {
        if agent.tabGone {
            Text("tab gone")
                .font(Theme.Text.meta.mono())
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder
    private var commandLine: some View {
        let line = Self.workLine(command, withWho: agent.withWho)
        if line != "—" {
            // The work in the board's prose, like a card's summary line.
            Text(line)
                .font(Theme.Text.body.prose())
                .foregroundStyle(mark == nil ? Theme.dim : Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    /// The tap affordance. Decoration to a screen reader — the row already
    /// carries `.isButton` — and gone once the row is not a column.
    private var chevron: some View {
        Text(">")
            .font(Theme.Text.meta.mono())
            .foregroundStyle(Theme.faint)
            .frame(width: kChevronWidth, alignment: .trailing)
            .accessibilityHidden(true)
    }

    /// The whole row as one sentence, from the fields this row already draws
    /// and nothing else — no snapshot walk, no bucket re-derived.
    private var spoken: String {
        var parts = [name, PhoneProviderMark.label(for: agent.provider), spokenState]
        let age = FleetAge.spoken(startedAt: ageStart, now: Date().timeIntervalSince1970)
        if !age.isEmpty { parts.append(age) }
        parts.append(ctxSpoken)
        if helpersVisible { parts.append(helpersSpoken) }
        if estimate != nil { parts.append(RunEstimate.spoken(estimate)) }
        if command != "—" { parts.append(command) }
        if agent.tabGone { parts.append("tab gone") }
        // Where it came from, folded into the one sentence rather than added
        // as a second element: a row is one thing to hear about.
        if !agent.originLine.isEmpty { parts.append(agent.originLine) }
        if agent.modelOffPlan && !agent.modelLine.isEmpty { parts.append(agent.modelLine) }
        if LocalMark.shown(agent) { parts.append(LocalMark.spoken(agent)) }
        return parts.filter { !$0.isEmpty }.joined(separator: ", ")
    }

    /// `wait` / `slp` are scan-form, for a 42pt column. Said out loud they are
    /// not words, so VoiceOver gets the whole one.
    private var spokenState: String {
        if category == .sleeping && !agent.withWho.isEmpty {
            return Self.withWords(agent.withWho)
        }
        switch category {
        case .waiting: return "waiting"
        case .running: return "running"
        case .sleeping: return "sleeping"
        case .finished: return "finished"
        case .abandoned: return "stopped"
        }
    }

    /// The instant the age counts from: finish for a finished row, else start.
    private var ageStart: Double? {
        FleetAge.anchor(startedAt: agent.startedAt, finishedAt: agent.finishedAt,
                        finished: category == .finished)
    }

    private var dated: Bool {
        guard let start = ageStart else { return false }
        return start > 0
    }

    @ViewBuilder
    private func ageCell(fixedWidth: Bool) -> some View {
        if dated {
            TimelineView(.periodic(from: .now, by: 1)) { context in
                ageText(now: context.date.timeIntervalSince1970,
                        fixedWidth: fixedWidth)
            }
            .frame(width: fixedWidth ? FleetAge.width : nil, alignment: .trailing)
        } else {
            ageText(now: 0, fixedWidth: fixedWidth)
                .frame(width: fixedWidth ? FleetAge.width : nil, alignment: .trailing)
        }
    }

    private func ageText(now: Double, fixedWidth: Bool) -> some View {
        let label = FleetAge.text(startedAt: ageStart, now: now)
        let spoken = FleetAge.spoken(startedAt: ageStart, now: now)
        return Text(label)
            .font(Theme.mono(fixedWidth ? 11 : 13).monospacedDigit())
            .foregroundStyle(label == "—" ? Theme.faint : Theme.dim)
            // A fixed-width column, and `12s` never needs two lines.
            .lineLimit(1)
            .frame(width: fixedWidth ? FleetAge.width : nil,
                   alignment: fixedWidth ? .trailing : .leading)
            .accessibilityLabel(spoken)
            .accessibilityHidden(spoken.isEmpty)
    }

    private var name: String {
        agent.nickname.isEmpty ? String(agent.sessionId.prefix(6)) : agent.nickname
    }

    private var command: String {
        // The detail's own title line first, so the row names what tapping
        // it opens; then the daemon's card title, which it publishes only
        // beside its own non-empty placeholder name — a rung below `name`
        // never fires. A finished run's report headline is not put in
        // front: it hid the title (the Mac's `ProcessRow.baseTitle`).
        if !cardLine.isEmpty { return cardLine }
        if !agent.cardTitle.isEmpty { return agent.cardTitle }
        if !agent.name.isEmpty { return Self.headline(agent.name) }
        if !agent.currentTool.isEmpty { return agent.currentTool }
        return "—"
    }

    /// The longest a session's own name is drawn on the row.
    static let headlineLimit = 120

    /// A session the daemon has not titled yet is named by its whole first
    /// prompt — a review run's orders ran to thirty lines on the Fleet tab.
    /// The line stays uncapped (`test_phone_text_in_full.py`), so the words
    /// are cut here instead: the first line, then the first sentence, then
    /// at most `headlineLimit` characters ending on a whole word, with `…`.
    /// A short name passes through untouched; the sheet keeps the full text.
    static func headline(_ name: String) -> String {
        var text = name.trimmingCharacters(in: .whitespacesAndNewlines)
        if let newline = text.firstIndex(where: \.isNewline) {
            text = String(text[..<newline])
        }
        if let stop = text.range(of: ". ") {
            text = String(text[..<stop.lowerBound]) + "."
        }
        guard text.count > headlineLimit else { return text }
        let cut = text.prefix(headlineLimit)
        let word = cut.lastIndex(of: " ").map { cut[..<$0] } ?? cut
        return word.trimmingCharacters(in: .whitespaces.union(.punctuationCharacters)) + "…"
    }

    /// Live buckets only. Empty `subagentSummary` (count 0) draws nothing.
    private var helpersVisible: Bool {
        (category == .waiting || category == .running || category == .sleeping)
            && agent.subagents > 0
    }

    /// VoiceOver: "+5 · Explore" is terse, so this is the same fact in words.
    private var helpersSpoken: String {
        let noun = agent.subagents == 1 ? "helper" : "helpers"
        var spoken = "\(agent.subagents) \(noun)"
        if let newest = agent.subagentRows.last?.qualified, !newest.isEmpty {
            spoken += ", newest \(newest)"
        }
        return spoken
    }

    /// "with Bravo", or "" for a row whose question is nobody else's.
    static func withWords(_ withWho: String) -> String {
        withWho.isEmpty ? "" : "with \(withWho)"
    }

    /// The row's work line: the name of whoever has the question leads it.
    static func workLine(_ command: String, withWho: String) -> String {
        if withWho.isEmpty { return command }
        return command == "—" ? withWho : "\(withWho) · \(command)"
    }

    private var stateLabel: String {
        // The 42pt column says "with"; the work line starts with the name.
        if category == .sleeping && !agent.withWho.isEmpty { return "with" }
        switch category {
        case .waiting: return "wait"
        case .running: return "run"
        case .sleeping: return "slp"
        // The daemon's word, "done" only where a report says so; an older
        // daemon sends none and the column keeps its old word.
        case .finished: return agent.finishWord.isEmpty ? "done" : agent.finishWord
        case .abandoned: return "dead"
        }
    }

    /// The shared state mark for a live category; nil for a record.
    private var mark: AgentStateMark? { AgentStateMark(bucket: category.rawValue) }

    /// The width of the mark's slot — the header reserves the same.
    static let markSlot: CGFloat = 14

    /// The tile's distance from the screen edge, and half the air between
    /// two tiles. The header and section headings line up with these.
    static let tileMargin: CGFloat = 12
    static let tileGap: CGFloat = 3

    /// A live row is a raised card; a finished or dead one sits on the
    /// page's surface, a step back.
    private var tileFill: Color { mark == nil ? Theme.surface : Theme.card }

    /// The tile's edge: the state mark's colour while it is live (green at
    /// work, red waiting, the sleeping ink), the board's hairline otherwise.
    private var tileEdge: Color {
        guard let mark else { return Theme.line }
        return mark == .working ? Theme.phosphor.opacity(0.55)
            : StateMarkView.colour(mark).opacity(mark == .waiting ? 0.9 : 0.45)
    }

    /// The STATE column keeps telling the truth: the mark's own colour for a
    /// live category, faint for a record.
    private var stateColor: Color {
        guard let mark else { return Theme.faint }
        return StateMarkView.colour(mark)
    }

    private var ctxLabel: String {
        guard let pct = agent.metrics.ctxUsedPct else { return "—" }
        return "\(Int(pct.rounded()))%" + (agent.trend.pace?.marker ?? "")
    }

    /// The same fact in words, for VoiceOver: "62 percent, rising".
    private var ctxSpoken: String {
        guard let pct = agent.metrics.ctxUsedPct else { return "no context reading" }
        let base = "\(Int(pct.rounded())) percent"
        guard let pace = agent.trend.pace else { return base }
        return "\(base), \(pace.spoken)"
    }

    private var ctxColor: Color {
        guard let pct = agent.metrics.ctxUsedPct else { return Theme.faint }
        if agent.metrics.exceeds200k || pct >= 85 { return Theme.danger }
        if pct >= 75 { return Theme.attention }
        return Theme.dim
    }
}

/// The column headings, mirroring line 1's widths exactly. The work
/// description is no longer a column — it lives on line 2 of the row — so
/// the heading does not name it.
///
/// At an accessibility size it is **absent**: the rows below it are no longer
/// columns, and a column heading over a stacked row is noise. It is hidden
/// from VoiceOver at every size, because each row now speaks its own fields.
struct PhoneProcessHeader: View {
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        if !dynamicTypeSize.isAccessibilitySize {
            columns
        }
    }

    private var columns: some View {
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                // Height as well as width: a `Color` is greedy in every
                // direction it is not pinned in.
                Color.clear.frame(width: 20, height: 12)
                Text("NAME").frame(maxWidth: .infinity, alignment: .leading)
                Color.clear.frame(width: PhoneProcessRow.markSlot, height: 12)
                Text("STATE").frame(width: 42, alignment: .leading)
                Text("AGE").frame(width: FleetAge.width, alignment: .trailing)
                Text("CTX").frame(width: 44, alignment: .trailing)
                Color.clear.frame(width: kChevronWidth, height: 12)
            }
            .font(Theme.Text.micro.mono(.medium))
            // `dim`, not `faint`: the panel's own contrast note — `faint` is
            // under AA for text this small.
            .foregroundStyle(Theme.dim)
            .tracking(0.6)
            // Over the tiles' contents: the tile's margin plus its padding.
            .padding(.horizontal, PhoneProcessRow.tileMargin + 12)
            .padding(.vertical, 6)
            Rectangle().fill(Theme.hair).frame(height: 1)
                .padding(.horizontal, PhoneProcessRow.tileMargin)
        }
        .accessibilityHidden(true)
    }
}

/// A group heading over the finished and dead rows below the live table.
/// With a `provider` set it opens with that brand's mark, so a heading can
/// say whose readings sit under it.
struct PhoneSectionHeader: View {
    let title: String
    var provider: String? = nil

    var body: some View {
        HStack(spacing: 6) {
            if let provider = provider {
                PhoneProviderMark(provider: provider, size: 10)
                    // The heading beside it already says the name; without
                    // this the row reads "Claude, CLAUDE · SPENDERS".
                    .accessibilityHidden(true)
            }
            Text(title)
                .font(Theme.Text.micro.mono(.semibold))
                .tracking(0.8)
                .foregroundStyle(Theme.faint)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        // Flush with the tiles' edge, as the board's project headings sit
        // flush with its cards.
        .padding(.horizontal, PhoneProcessRow.tileMargin)
        .padding(.top, 14)
        .padding(.bottom, 4)
        // A heading is a landmark: the rotor's heading jump is how a screen
        // reader skips a group rather than swiping through it.
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }
}


/// A thin ring filled to an estimated fraction — never a measurement, so it
/// is drawn faint and never closes while the run is still going (the daemon
/// caps the fill). Amber once the run is longer than similar ones took.
struct EstimateRing: View {
    let fraction: Double
    var over = false
    var size: CGFloat = 13
    var lineWidth: CGFloat = 2

    var body: some View {
        ZStack {
            Circle()
                .stroke(Theme.hair, lineWidth: lineWidth)
            Circle()
                .trim(from: 0, to: max(0.02, min(1, fraction)))
                .stroke(over ? Theme.amber : Theme.phosphor,
                        style: StrokeStyle(lineWidth: lineWidth, lineCap: .round))
                .rotationEffect(.degrees(-90))
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}
