import SwiftUI

/// Scan-form age for a fleet row (`12s` / `5m` / `1h`); minutes past the
/// hour are dropped so the figure fits the column. Not `Format.duration`.
enum FleetAge {
    static let width: CGFloat = 32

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

/// `CodexReviewOutput` that parses its source only when the source changes:
/// the detail pane redraws at the daemon's frame cadence, and the review's
/// JSON decode ran on every one (`plans/2026-12-05-panel-redraw-speed.md`,
/// item 7). Used with `.equatable()`.
struct MemoizedCodexOutput: View, Equatable {
    let source: String
    var truncated = false
    var body: some View { CodexReviewOutput(source: source, truncated: truncated) }
}

/// One line in the htop-style process table. Compact on purpose: the
/// message, the reply and the wrap-up live on the agent's page,
/// `AgentDetailPane` in the board's place for the selected row, never
/// inside the row or under the table.
struct ProcessRow: View, Equatable {
    let agent: Agent
    let category: Category
    var selected: Bool = false
    /// The row needs a human for a reason its category cannot say — an open
    /// permission prompt or a notification card on a row still categorised
    /// `running`. It draws the red edge below on a row that is not `waiting`
    /// (a `waiting` row wears the `!` mark instead); the STATE column keeps
    /// telling the truth (`run` stays `run` on a prompt-blocked row).
    var attention: Bool = false
    /// Gate the 1s age clock on panel visibility — `TimelineView` does not
    /// stop because the window is ordered out.
    var ticking: Bool = true
    var onSelect: () -> Void = {}
    /// `⌗` — open this session's card in the card window,
    /// the same request the detail header's `card ⌗` chip makes. Nil where
    /// the session is bound to no card: the chip is absent, never inert.
    var onShowCard: (() -> Void)? = nil
    /// `↗` — raise the terminal this session runs in (an editor window, or
    /// the hosted pane where Dark Army owns the pty). Nil where there is
    /// none to raise; the caller checks `isJumpable`, the daemon's word.
    var onJump: (() -> Void)? = nil
    /// The bound board card's title, worded as the detail header words it
    /// (`AgentDetailHeader.cardLine`). Empty for no card.
    var cardLine: String = ""
    /// How far along the bound card's run probably is, judged against
    /// similar finished work (`RunEstimate`). nil leaves the slot empty.
    var estimate: RunEstimate.Estimate? = nil
    /// A goal pilot's small top line (`Board.pilotLine`): which of the
    /// goal's cards is running or next. Empty on every other row.
    var pilotLine: String = ""
    /// The project's name, where the list mixes several; else empty.
    var project: String = ""

    /// What a redraw depends on: the data and whether each chip is present.
    /// The closures are excluded — they capture the same row and the panel's
    /// own state, and an unchanged row must not redraw for a new closure.
    static func == (a: ProcessRow, b: ProcessRow) -> Bool {
        a.agent == b.agent && a.category == b.category && a.selected == b.selected
            && a.attention == b.attention && a.ticking == b.ticking
            && a.cardLine == b.cardLine && a.estimate == b.estimate
            && a.pilotLine == b.pilotLine && a.project == b.project
            && (a.onShowCard == nil) == (b.onShowCard == nil)
            && (a.onJump == nil) == (b.onJump == nil)
    }

    static let providerMarkSize: CGFloat = 10
    /// One chip's slot. Both slots are reserved on every row, chip or no
    /// chip, so the CTX column stays a straight edge down the table.
    static let chipSize: CGFloat = 16
    /// The estimated-progress ring's slot, reserved on every row like the
    /// chips so CTX stays a straight edge.
    static let estimateSize: CGFloat = 12
    /// The two chips' spoken labels, shared with the fleet's tiles.
    static let cardLabel = "Open this session's card"
    static let jumpLabel = "Jump to terminal"

    var body: some View {
        Button(action: onSelect) {
            HStack(spacing: 6) {
                PixelMark(character: Cast.character(for: agent),
                          state: Cast.state(for: agent, category: category),
                          size: 14)
                ProviderMark(provider: agent.provider, size: Self.providerMarkSize)
                    .accessibilityHidden(true)
                Text(name)
                    .font(Theme.prose(12, weight: .semibold))
                    .foregroundStyle(Theme.text)
                    .lineLimit(1)
                    .frame(width: 56, alignment: .leading)
                // The shared state mark in a fixed slot, mark or none, so the
                // STATE and CTX columns line up on every row and the header.
                Group {
                    if let mark {
                        StateMarkView(mark: mark, size: 10)
                    } else {
                        Color.clear
                    }
                }
                .frame(width: Self.markSlot)
                Text(stateLabel)
                    .font(Theme.mono(10, weight: .medium))
                    .foregroundStyle(stateColor)
                    // The board's outlined mark on a live row; a record's
                    // word stays bare and faint.
                    .padding(.horizontal, mark == nil ? 0 : 3)
                    .padding(.vertical, mark == nil ? 0 : 1)
                    .overlay(Rectangle().strokeBorder(mark == nil ? Color.clear : stateColor,
                                                      lineWidth: 1))
                    .frame(width: 36, alignment: .leading)
                ageCell
                commandCell
                chip("⌗", action: onShowCard, label: Self.cardLabel)
                chip("↗", action: onJump, label: Self.jumpLabel)
                estimateSlot
                Text(ctxLabel)
                    .font(Theme.mono(10))
                    .foregroundStyle(ctxColor)
                    .frame(width: 36, alignment: .trailing)
            }
            .padding(.horizontal, Self.tilePadding)
            .padding(.vertical, 6)
            .contentShape(Rectangle())
            // The board's card face (`BoardCardView`): a raised, rounded tile
            // with a hairline edge, green while it works as a live card is,
            // so the rail and the board read as one surface.
            .background {
                RoundedRectangle(cornerRadius: Theme.cardRadius)
                    .fill(mark == nil ? Theme.surface : Theme.card)
                if selected {
                    Theme.phosphor.opacity(0.12)
                }
            }
            .overlay(alignment: .leading) {
                if selected {
                    Rectangle().fill(Theme.phosphor).frame(width: 2)
                } else if attention && category != .waiting {
                    // The residual signal. On a `waiting` row the `!` state
                    // mark already says it, so no edge repeats it; the edge
                    // stays for an ask the three-state mark cannot say — an
                    // open prompt or card on a row still `running`, or the
                    // 5s dwell. The row keeps its slot in the arrival order
                    // and goes red right there.
                    Rectangle().fill(Theme.needsYou).frame(width: 2)
                }
            }
            // The edge strips and the selection wash follow the corners.
            .clipShape(RoundedRectangle(cornerRadius: Theme.cardRadius))
            .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius)
                .strokeBorder(tileEdge, lineWidth: selected ? 1.5 : 1))
            .padding(.horizontal, Self.tileMargin)
            .padding(.vertical, 2)
        }
        .buttonStyle(.plain)
        .clickable()
        .reportsKeyboardFocus()
        // Spoken content: the bare name and a three-letter state code say
        // almost nothing, and the red attention edge is colour-only. The
        // label carries the name, the provider and the state; the value is
        // the context figure.
        .accessibilityLabel(spokenLabel)
        .help(agent.areaLine)
        .accessibilityValue(ctxLabel == "—" ? "context not reported"
                                            : "context \(ctxLabel)")
    }

    /// The row as one sentence: name, provider, state, then whatever of
    /// needs-you, area, tab-gone and the estimate applies.
    private var spokenLabel: String {
        var text = "\(name), \(ProviderMark.displayName(agent.provider)), \(fullState)"
        if category == .waiting || attention { text += ", needs you" }
        if !project.isEmpty { text += ", " + project }
        if !agent.areaLine.isEmpty { text += ", " + agent.areaLine }
        if agent.tabGone { text += ", tab gone" }
        if !pilotLine.isEmpty { text += ", " + pilotLine }
        if estimate != nil { text += ", " + RunEstimate.spoken(estimate) }
        return text
    }

    /// The ring, or the empty slot. Its words are the ring's own tooltip.
    @ViewBuilder
    private var estimateSlot: some View {
        if let estimate {
            EstimateRing(fraction: RunEstimate.fraction(estimate),
                         over: estimate.over, size: Self.estimateSize)
                .help(RunEstimate.line(estimate) ?? "")
        } else {
            Color.clear.frame(width: Self.estimateSize, height: Self.estimateSize)
        }
    }

    /// A chip in its slot, or the empty slot. A nested `Button` inside the
    /// row's own: the press lands on the chip and never also selects the
    /// row, so `⌗` reveals the card with the board still in view.
    @ViewBuilder
    private func chip(_ glyph: String, action: (() -> Void)?,
                      label: String) -> some View {
        if let action {
            RowChip(glyph: glyph, label: label, action: action)
        } else {
            Color.clear.frame(width: Self.chipSize, height: Self.chipSize)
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
    private var ageCell: some View {
        if dated, ticking {
            TimelineView(Clocks.SecondHand()) { context in
                ageText(now: context.date.timeIntervalSince1970)
            }
            .frame(width: FleetAge.width, alignment: .trailing)
        } else if dated {
            ageText(now: Date().timeIntervalSince1970)
                .frame(width: FleetAge.width, alignment: .trailing)
        } else {
            ageText(now: 0)
                .frame(width: FleetAge.width, alignment: .trailing)
        }
    }

    private func ageText(now: Double) -> some View {
        let label = FleetAge.text(startedAt: ageStart, now: now)
        let spoken = FleetAge.spoken(startedAt: ageStart, now: now)
        return Text(label)
            .font(Theme.mono(10).monospacedDigit())
            .foregroundStyle(label == "—" ? Theme.faint : Theme.dim)
            .lineLimit(1)
            .frame(width: FleetAge.width, alignment: .trailing)
            .accessibilityLabel(spoken)
            .accessibilityHidden(spoken.isEmpty)
    }

    private var name: String {
        agent.nickname.isEmpty ? String(agent.sessionId.prefix(6)) : agent.nickname
    }

    /// The state in full words for the screen reader — `slp` is a column
    /// width decision, not a pronunciation.
    private var fullState: String {
        if category == .sleeping && !agent.withWho.isEmpty {
            return Self.withWords(agent.withWho)
        }
        switch category {
        case .waiting: return "waiting"
        case .running: return "running"
        case .sleeping: return "sleeping"
        case .finished: return "finished"
        case .abandoned: return "abandoned"
        }
    }

    /// The CMD column's words: the bound board card's title first — the
    /// same line the detail header leads with (`AgentDetailHeader.cardLine`),
    /// so the row a person clicks names what opens — then the daemon's
    /// `card_title`, the session's name, its tool. A finished run's report
    /// headline is **not** put in front: it pushed the title past the
    /// column's two lines, so the row read "Changed: …" over a detail
    /// titled something else. The headline stays in the detail's report.
    static func baseTitle(for agent: Agent, cardLine: String = "") -> String {
        // The daemon publishes a card title only beside its own non-empty
        // placeholder name — a rung below `name` never fires.
        if !cardLine.isEmpty { return cardLine }
        if !agent.cardTitle.isEmpty { return agent.cardTitle }
        if !agent.name.isEmpty { return agent.name }
        if !agent.currentTool.isEmpty { return agent.currentTool }
        return "—"
    }

    /// The CMD column as one line: the working helper leads the title,
    /// `tab gone` leads both. `category` is kept for callers; the column no
    /// longer changes with it.
    static func commandText(for agent: Agent, category: Category? = nil,
                            cardLine: String = "") -> String {
        let base = baseTitle(for: agent, cardLine: cardLine)
        // The column drops the tail, so the words have to lead.
        let work: String
        if agent.subagents > 0 {
            let helper = agent.subagentRows.last?.label ?? "\(agent.subagents) helpers"
            work = base == "—" ? helper : "\(helper) · \(base)"
        } else {
            work = base
        }
        if !agent.tabGone { return work }
        return work == "—" ? "tab gone" : "tab gone \(work)"
    }

    /// The CMD column as two lines: the helper (and `tab gone`) small on top,
    /// the title on its own line below with room for two lines of words —
    /// one shared line cut every title to its first few words.
    static func commandLines(for agent: Agent, category: Category? = nil,
                             cardLine: String = "",
                             pilotLine: String = "") -> (top: String, title: String) {
        let base = baseTitle(for: agent, cardLine: cardLine)
        var top = ""
        var title = base
        if agent.subagents > 0 {
            let helper = agent.subagentRows.last?.label ?? "\(agent.subagents) helpers"
            if base == "—" { title = helper } else { top = helper }
        }
        // A goal pilot names the card its autopilot is on; a working helper
        // keeps the lead, since that is what the session is doing this second.
        if !pilotLine.isEmpty { top = top.isEmpty ? pilotLine : "\(top) · \(pilotLine)" }
        if agent.tabGone { top = top.isEmpty ? "tab gone" : "tab gone · \(top)" }
        if !agent.withWho.isEmpty {
            top = top.isEmpty ? agent.withWho : "\(agent.withWho) · \(top)"
        }
        return (top, title)
    }

    private var commandCell: some View {
        var lines = Self.commandLines(for: agent, category: category, cardLine: cardLine,
                                      pilotLine: pilotLine)
        if !project.isEmpty {
            lines.top = lines.top.isEmpty ? project : "\(project) · \(lines.top)"
        }
        return VStack(alignment: .leading, spacing: 1) {
            if !lines.top.isEmpty {
                Text(lines.top)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                    .lineLimit(1)
            }
            // A session running on a model other than its role's says so on
            // its row, in amber; the words are the daemon's `model_line`.
            if agent.modelOffPlan {
                Text("model")
                    .font(Theme.mono(9, weight: .medium))
                    .foregroundStyle(Theme.amber)
                    .lineLimit(1)
                    .accessibilityLabel(agent.modelLine)
            }
            // The card's title in the board's prose.
            Text(lines.title)
                .font(Theme.prose(12))
                .foregroundStyle(mark == nil ? Theme.muted : Theme.text)
                .lineLimit(2)
                .truncationMode(.tail)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .help(lines.top.isEmpty ? lines.title : "\(lines.top) · \(lines.title)")
    }

    private var stateLabel: String {
        // The 36pt column says "with"; the work line starts with the name.
        if category == .sleeping && !agent.withWho.isEmpty { return "with" }
        switch category {
        // The daemon's word, "done" only where a report says so; an older
        // daemon sends none and the column keeps its old word.
        case .finished: return agent.finishWord.isEmpty ? "done" : agent.finishWord
        default: return Self.stateWord(category: category, finishWord: agent.finishWord)
        }
    }

    /// "with Bravo", or "" for a row whose question is nobody else's.
    static func withWords(_ withWho: String) -> String {
        withWho.isEmpty ? "" : "with \(withWho)"
    }

    /// The row's state word, the one the fleet's tiles draw too.
    static func stateWord(category: Category, finishWord: String) -> String {
        switch category {
        case .waiting: return "wait"
        case .running: return "run"
        case .sleeping: return "slp"
        case .finished: return finishWord.isEmpty ? "done" : finishWord
        case .abandoned: return "dead"
        }
    }

    /// The shared state mark for a live category; nil for a record.
    private var mark: AgentStateMark? { AgentStateMark(bucket: category.rawValue) }

    /// The mark's own colour for a live category, faint for a record.
    private var stateColor: Color {
        guard let mark else { return Theme.faint }
        return StateMarkView.colour(mark)
    }

    /// The width of the mark's slot — the header reserves the same.
    static let markSlot: CGFloat = 10

    /// The tile's distance from the rail's edge, and the room inside it
    /// before the face. The column headings sit at their sum.
    static let tileMargin: CGFloat = 8
    static let tilePadding: CGFloat = 10

    /// The tile's edge: green when selected or at work, the waiting red on
    /// a row that needs a person, the board's hairline otherwise.
    private var tileEdge: Color {
        if selected { return Theme.phosphor }
        switch mark {
        case .working: return Theme.phosphor.opacity(0.5)
        case .waiting: return StateMarkView.colour(.waiting).opacity(0.85)
        default: return attention ? Theme.needsYou.opacity(0.7) : Theme.hair
        }
    }

    private var ctxLabel: String {
        guard let pct = agent.metrics.ctxUsedPct else { return "—" }
        return "\(Int(pct.rounded()))%"
    }

    private var ctxColor: Color { Self.ctxColor(agent.metrics) }

    /// The CTX thresholds, one function: the row's figure and the fleet map's
    /// ring both read it (red from 85% or past 200k, amber from 75%).
    static func ctxColor(_ metrics: Metrics) -> Color {
        guard let pct = metrics.ctxUsedPct else { return Theme.faint }
        if metrics.exceeds200k || pct >= 85 { return Theme.danger }
        if pct >= 75 { return Theme.attention }
        return Theme.dim
    }
}

/// The row's small press (`⌗`, `↗`), drawn here once for the process table
/// and the fleet's tiles.
struct RowChip: View {
    let glyph: String
    let label: String
    let action: () -> Void

    @State private var hover = false

    var body: some View {
        Button(action: action) {
            Text(glyph)
                .font(Theme.mono(10, weight: .semibold))
                .foregroundStyle(hover ? Theme.phosphorBright : Theme.phosphor)
                .frame(width: ProcessRow.chipSize, height: ProcessRow.chipSize)
                .background(Theme.phosphor.opacity(hover ? 0.16 : 0.08))
                .overlay(Rectangle().strokeBorder(Theme.control, lineWidth: 1))
                // A 16pt square under a 26pt row is a miss-prone press:
                // the target reaches 6pt past the drawn chip, the slot
                // (and so the CTX edge) stays where it was.
                .contentShape(Rectangle().inset(by: -6))
        }
        .buttonStyle(.plain)
        .clickable()
        .reportsKeyboardFocus()
        .onHover { hover = $0 }
        .accessibilityLabel(label)
    }
}

struct ProcessTableHeader: View {
    var body: some View {
        HStack(spacing: 6) {
            // Height as well as width: a `Color` is greedy in every direction
            // it is not pinned in, so a width-only frame let this heading grow
            // to the whole rail — the column titles floated in the middle of a
            // screen of empty air with the rows squeezed to the bottom edge.
            // 14pt is the face column the rows below draw a `PixelMark` in.
            Color.clear.frame(width: 14, height: 14)
            Color.clear.frame(width: ProcessRow.providerMarkSize, height: 14)
            Text("NAME").frame(width: 56, alignment: .leading)
            Color.clear.frame(width: ProcessRow.markSlot, height: 14)
            Text("STATE").frame(width: 36, alignment: .leading)
            Text("AGE").frame(width: FleetAge.width, alignment: .trailing)
            Text("CMD").frame(maxWidth: .infinity, alignment: .leading)
            // The two chip slots (`⌗`, `↗`) the rows reserve; unnamed, like
            // the provider mark's.
            Color.clear.frame(width: ProcessRow.chipSize, height: 14)
            Color.clear.frame(width: ProcessRow.chipSize, height: 14)
            Color.clear.frame(width: ProcessRow.estimateSize, height: 14)
            Text("CTX").frame(width: 36, alignment: .trailing)
        }
        .font(Theme.mono(10, weight: .medium))
        // `Theme.faint` is 3.88:1 on the panel's background — under AA for
        // text this small, and these are the labels that say what each column
        // holds. `dim` is 8.11:1 and still reads as chrome next to the rows.
        .foregroundStyle(Theme.dim)
        .tracking(0.6)
        // Over the tiles' contents: the tile's margin plus its padding.
        .padding(.horizontal, ProcessRow.tileMargin + ProcessRow.tilePadding)
        .padding(.vertical, 5)
        .overlay(alignment: .bottom) {
            Rectangle().fill(Theme.hair).frame(height: 1)
                .padding(.horizontal, ProcessRow.tileMargin)
        }
    }
}

/// A thin ring filled to an estimated fraction — never a measurement, so it
/// never closes while the run is still going (the daemon caps the fill).
/// Amber once the run is longer than similar ones took.
struct EstimateRing: View {
    let fraction: Double
    var over = false
    var size: CGFloat = 12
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
