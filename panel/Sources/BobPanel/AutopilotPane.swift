import SwiftUI

/// The Autopilot page's wide pane: the chosen goal's progress bar, what
/// needs the person (each with a button that opens the card), the cards in
/// the order they were filed, what went wrong and the charter's outcomes.
/// Every word is the daemon's (`autopilot_view.py`); nothing is derived
/// here beyond a tone for a chip and a bar's width.
///
/// Reads the list and the chosen goal's page when it appears, on Refresh
/// (`loadKey`), when the choice changes and every `pollSeconds` while it
/// is on screen, since a running goal moves while nobody watches.
struct AutopilotPane: View {
    let client: DaemonClient
    @ObservedObject var page: AutopilotPageState
    let loadKey: String
    var onOpenCard: (String) -> Void = { _ in }
    /// Fix with an agent: in flight, and the daemon's words after the press.
    @State private var fixWorking = false
    @State private var fixWords = ""
    /// Keep going for a week: in flight, and the daemon's words after.
    @State private var renewWorking = false
    @State private var renewWords = ""

    /// How often the page re-reads while shown.
    static let pollSeconds: UInt64 = 15

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                if page.selectedRow == nil {
                    emptyPage
                } else {
                    header
                    needsYou
                    if page.detail.loop.isLoop {
                        readings
                    }
                    cards
                    trouble
                    charter
                }
            }
            .padding(.horizontal, 22)
            .padding(.top, 6)
            .padding(.bottom, 18)
            // One column under the goal strip (`AutopilotRail`), across the
            // pane's full width.
            .frame(maxWidth: .infinity, alignment: .topLeading)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Theme.bg)
        .task(id: loadKey) { await keepReading() }
        .onChange(of: page.selected) { _, _ in
            Task { await readPage() }
        }
    }

    // MARK: reading

    private func keepReading() async {
        while !Task.isCancelled {
            await readList()
            await readPage()
            try? await Task.sleep(nanoseconds: Self.pollSeconds * 1_000_000_000)
        }
    }

    private func readList() async {
        page.loading = true
        let fetched = await client.autopilotList()
        guard !Task.isCancelled else { return }
        page.loading = false
        guard let fetched else { return }
        page.readAt = Date()
        page.apply(list: fetched)
    }

    private func readPage() async {
        let goal = page.selected
        guard !goal.isEmpty else { return }
        let fetched = await client.autopilotPage(goal: goal)
        guard !Task.isCancelled, let fetched else { return }
        page.apply(page: fetched, for: goal)
    }

    // MARK: sections

    private var emptyPage: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Autopilot")
                .font(Theme.Text.heading.prose(.semibold))
                .foregroundStyle(Theme.text)
            Text(!page.listed ? "Reading the goals…"
                 : page.goals.isEmpty
                 ? "No goal has run yet. File a goal card, then press START: its progress, trouble and what needs you appear here."
                 : "No goal has run for the project chosen on the left. File a goal card there and press START, or choose All to see every goal.")
                .font(Theme.Text.body.prose())
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func heading(_ words: String, count: Int? = nil) -> some View {
        HStack(spacing: 8) {
            Text(words.uppercased())
                .font(Theme.mono(11, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
            if let count, count > 0 {
                Text("\(count)")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
            }
            Rectangle().fill(Theme.rule).frame(height: 1)
        }
    }

    private var header: some View {
        let h = page.detail.header
        let row = page.selectedRow
        let title = h.title.isEmpty ? (row?.displayTitle ?? "") : h.title
        let state = h.state.isEmpty ? (row?.state ?? "") : h.state
        let stateWords = h.stateWords.isEmpty ? (row?.stateWords ?? "") : h.stateWords
        let done = h.total > 0 || h.done > 0 ? h.done : (row?.done ?? 0)
        let total = h.total > 0 ? h.total : (row?.total ?? 0)
        let line = h.goalLine.isEmpty ? (row?.goalLine ?? "") : h.goalLine
        return VStack(alignment: .leading, spacing: 10) {
            Text(title)
                .font(Theme.Text.heading.prose(.semibold))
                .foregroundStyle(Theme.text)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 8) {
                AutopilotChip(words: stateWords, tone: AutopilotTone.state(state))
                let project = h.project.isEmpty ? (row?.project ?? "") : h.project
                if !project.isEmpty {
                    Text(project)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                }
            }
            if !h.goalFor.isEmpty {
                Text(h.goalFor)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack(alignment: .firstTextBaseline) {
                Text(AutopilotProgress.words(done: done, total: total))
                    .font(Theme.mono(13, weight: .semibold))
                    .foregroundStyle(Theme.text)
                if h.running > 0 {
                    Text("\(h.running) building")
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                }
                Spacer()
                if total > 0 {
                    Text("\(Int((AutopilotProgress.fraction(done: done, total: total) * 100).rounded()))%")
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                }
            }
            AutopilotBar(fraction: AutopilotProgress.fraction(done: done, total: total),
                         tone: AutopilotTone.state(state), height: 9)
            VStack(alignment: .leading, spacing: 3) {
                ForEach([h.deadlineWords, h.daysWords, h.budgetWords]
                    .filter { !$0.isEmpty }, id: \.self) { words in
                    Text(words)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                }
                if !line.isEmpty {
                    Text(line)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !h.routeWords.isEmpty {
                    Text(h.routeWords)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !page.note.isEmpty {
                    Text(page.note)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.amber)
                }
            }
            if !h.id.isEmpty {
                cardLink("Open goal card", id: h.id)
            }
        }
    }

    private var needsYou: some View {
        let items = page.detail.needsYou
        return VStack(alignment: .leading, spacing: 8) {
            heading("Needs you", count: items.count)
            if items.isEmpty {
                Text("Nothing needs you.")
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.faint)
            }
            ForEach(items) { item in
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    Rectangle()
                        .fill(AutopilotChip.color(AutopilotTone.need(item.kind)))
                        .frame(width: 3)
                    Text(item.words)
                        .font(Theme.Text.body.prose())
                        .foregroundStyle(Theme.text)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 8)
                    if !item.cardId.isEmpty {
                        cardLink(item.buttonTitle, id: item.cardId)
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// A standing loop's number, its limit, the last two weeks of daily
    /// readings (newest first, each marked in line or over), the open cards
    /// against its cap, when the week ends and the one button that renews
    /// it. Every word is the daemon's (`autopilot_view._loop_block`).
    private var readings: some View {
        let loop = page.detail.loop
        return VStack(alignment: .leading, spacing: 8) {
            heading("Readings", count: loop.readings.count)
            if !loop.numberWords.isEmpty {
                Text("Keeps " + loop.numberWords)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            VStack(alignment: .leading, spacing: 3) {
                Text("\(loop.unitWords.isEmpty ? "Number" : loop.unitWords): \(loop.latestWords) · keep at most \(loop.bound)")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
                Text("\(loop.open) of \(loop.cap) cards open")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                if !loop.renewsWords.isEmpty {
                    Text(loop.renewsWords)
                        .font(Theme.mono(11))
                        .foregroundStyle(loop.lapsed ? Theme.amber : Theme.faint)
                }
            }
            if loop.readings.isEmpty {
                Text("No reading yet. Dark Army takes one with the daily analytics review.")
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
            ForEach(Array(loop.readings.enumerated()), id: \.offset) { _, reading in
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    Text(reading.dayWords)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                        .frame(width: 60, alignment: .leading)
                    Text("\(reading.value)")
                        .font(Theme.mono(12, weight: .semibold))
                        .foregroundStyle(Theme.text)
                        .frame(width: 36, alignment: .trailing)
                    AutopilotChip(words: reading.inLine ? "in line" : "over",
                                  tone: reading.inLine ? .good : .waiting)
                    Spacer(minLength: 0)
                }
            }
            if loop.renewOffered {
                renewControl
            }
        }
    }

    /// **Keep going for a week**: the person's own press, the one thing that
    /// extends a loop. The panel sends the goal's id and draws the words the
    /// daemon sends back, then re-reads the page.
    private var renewControl: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Button {
                pressRenew()
            } label: {
                Text(renewWorking ? "Keeping going…" : "Keep going for a week")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 4)
                    .overlay(Rectangle().strokeBorder(Theme.phosphor, lineWidth: 1))
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .clickable(!renewWorking)
            .disabled(renewWorking)
            .accessibilityLabel("Keep going for a week. Renews this loop to a week from today.")
            if !renewWords.isEmpty {
                Text(renewWords)
                    .font(Theme.Text.meta.prose())
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func pressRenew() {
        let goal = page.selected
        guard !goal.isEmpty, !renewWorking else { return }
        renewWorking = true
        renewWords = ""
        Task { @MainActor in
            let result = await client.renewLoop(goal: goal)
            renewWorking = false
            renewWords = result.detail
            await client.refresh()
            await readPage()
        }
    }

    private var cards: some View {
        let rows = page.detail.cards
        return VStack(alignment: .leading, spacing: 8) {
            heading(page.detail.header.routeWords.isEmpty ? "Cards" : "Route",
                    count: rows.filter { $0.chip != "replaced" }.count)
            if rows.isEmpty {
                Text("The pilot has not filed any cards yet.")
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.faint)
            }
            ForEach(rows) { row in cardRow(row) }
            if page.detail.cardsHidden > 0 {
                Text("+\(page.detail.cardsHidden) more cards not shown")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
            }
        }
    }

    private func cardRow(_ row: AutopilotCardRow) -> some View {
        Button {
            if !row.cardId.isEmpty { onOpenCard(row.cardId) }
        } label: {
            VStack(alignment: .leading, spacing: 4) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(String(format: "%02d", row.number))
                        .font(Theme.mono(11, weight: .semibold))
                        .foregroundStyle(Theme.faint)
                    Text(row.title)
                        .font(Theme.Text.body.prose(.medium))
                        .foregroundStyle(Theme.text)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 6)
                    AutopilotChip(words: row.chipWords, tone: AutopilotTone.chip(row.chip))
                }
                if !row.routeWords.isEmpty {
                    Text(row.routeWords)
                        .font(Theme.mono(10))
                        .foregroundStyle(row.routeState == "held" ? Theme.amber : Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                let meta = [row.runHealth, row.figures].filter { !$0.isEmpty }
                if !meta.isEmpty {
                    Text(meta.joined(separator: " · "))
                        .font(Theme.mono(10))
                        .foregroundStyle(row.attention ? Theme.amber : Theme.faint)
                }
                if !row.verdict.isEmpty || !row.door.isEmpty {
                    HStack(spacing: 6) {
                        if !row.verdict.isEmpty {
                            AutopilotChip(words: "review " + row.verdict,
                                          tone: row.verdict == "SHIP" ? .good : .bad)
                        }
                        if !row.door.isEmpty {
                            AutopilotChip(words: row.door,
                                          tone: row.door == "one-way" ? .waiting : .neutral)
                        }
                    }
                }
                if !row.risk.isEmpty {
                    labelled("Risk", row.risk)
                }
                if !row.recap.isEmpty {
                    labelled("What it did", row.recap)
                }
                if !row.note.isEmpty {
                    labelled("Note", row.note)
                }
            }
            .padding(10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.card)
            .overlay(Rectangle().strokeBorder(Theme.rule, lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable(!row.cardId.isEmpty)
        .accessibilityLabel("Card \(row.number), \(row.title), \(row.chipWords)"
            + (row.routeWords.isEmpty ? "" : ", \(row.routeWords)") + ". Opens the card.")
    }

    private func labelled(_ label: String, _ words: String) -> some View {
        (Text(label + "  ").font(Theme.mono(10, weight: .semibold)).foregroundColor(Theme.faint)
            + Text(words).font(Theme.Text.meta.prose()).foregroundColor(Theme.dim))
            .fixedSize(horizontal: false, vertical: true)
    }

    private var trouble: some View {
        let items = page.detail.trouble
        return VStack(alignment: .leading, spacing: 8) {
            heading("Trouble", count: items.filter { $0.severity != "note" }.count)
            if !items.isEmpty {
                fixControl
            }
            if items.isEmpty {
                Text("No trouble so far.")
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.faint)
            }
            ForEach(items) { item in
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    Text(item.whenWords)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                        .frame(width: 92, alignment: .leading)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(item.words)
                            .font(Theme.Text.body.prose())
                            .foregroundStyle(item.severity == "note" ? Theme.dim : Theme.text)
                            .fixedSize(horizontal: false, vertical: true)
                        if let held = item.heldMinutes, held > 0 {
                            Text("held the goal up about \(held) min")
                                .font(Theme.mono(10))
                                .foregroundStyle(Theme.amber)
                        }
                    }
                    Spacer(minLength: 8)
                    if !item.cardId.isEmpty {
                        cardLink("Open card", id: item.cardId)
                    }
                }
            }
        }
    }

    /// One button that hands the goal's Trouble to an agent in the goal's own
    /// project. The daemon composes the prompt and picks the folder; the
    /// panel sends the goal's id and draws the words that come back.
    private var fixControl: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Button {
                pressFix()
            } label: {
                Text(fixWorking ? "Opening…" : "Fix with an agent")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 4)
                    .overlay(Rectangle().strokeBorder(Theme.phosphor, lineWidth: 1))
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .clickable(!fixWorking)
            .disabled(fixWorking)
            .accessibilityLabel("Fix with an agent. Opens an assistant in the goal's project to work out why this went wrong.")
            if !fixWords.isEmpty {
                Text(fixWords)
                    .font(Theme.Text.meta.prose())
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func pressFix() {
        let goal = page.selected
        guard !goal.isEmpty, !fixWorking else { return }
        fixWorking = true
        fixWords = ""
        Task { @MainActor in
            let result = await client.autopilotFix(goal: goal)
            fixWorking = false
            PanelAnalytics.track("autopilot_fix_pressed", ["ok": result.ok])
            fixWords = result.ok
                ? "An agent is starting in the project."
                : result.detail
            if result.ok { await client.refresh() }
        }
    }

    private var charter: some View {
        let c = page.detail.charter
        return VStack(alignment: .leading, spacing: 8) {
            heading("Charter")
            if c.outcomes.isEmpty && c.next.isEmpty {
                Text("The charter could not be read.")
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.faint)
            }
            if !c.outcomes.isEmpty {
                Text("Done when")
                    .font(Theme.mono(10, weight: .semibold))
                    .foregroundStyle(Theme.faint)
                ForEach(c.outcomes) { outcome in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(outcome.met == true ? "✓" : "○")
                            .font(Theme.mono(12, weight: .semibold))
                            .foregroundStyle(outcome.met == true ? Theme.phosphor : Theme.faint)
                        Text(outcome.words)
                            .font(Theme.Text.body.prose())
                            .foregroundStyle(Theme.text)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            if !c.next.isEmpty {
                Text("Next")
                    .font(Theme.mono(10, weight: .semibold))
                    .foregroundStyle(Theme.faint)
                    .padding(.top, 4)
                ForEach(Array(c.next.enumerated()), id: \.offset) { _, line in
                    Text("· " + line)
                        .font(Theme.Text.body.prose())
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    private func cardLink(_ title: String, id: String) -> some View {
        Button { onOpenCard(id) } label: {
            Text(title)
                .font(Theme.mono(11, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .overlay(Rectangle().strokeBorder(Theme.phosphor, lineWidth: 1))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel(title)
    }
}
