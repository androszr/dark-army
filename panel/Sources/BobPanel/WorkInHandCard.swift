import SwiftUI

/// The "Work in hand" card (`docs/comm-composer.md`, *Work in hand*): what
/// needs the person, what is being built, the merge line, the queue by what
/// each card waits for, what is ready to queue and being planned. Every fact
/// is composed by the Mac's daemon (`work_in_hand.py`) and every word by
/// `WorkInHand`. Its presses are Open, Answer and Open the board: nothing
/// here moves, starts or queues a card. Names are drawn as plain text, whole.
struct WorkInHandCard: View {
    let env: ChatCardEnv
    /// The counts Dark Army noted on the turn, for an older card.
    let counts: [String: Int]
    let newest: Bool
    let turnAt: Double

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// The questions unfolded under their rows, by the queue item's id, so a
    /// row that moves keeps its state.
    @State private var answering: Set<String> = []

    // MARK: the rules

    static func pulses(live: Bool, visible: Bool, reduceMotion: Bool) -> Bool {
        live && visible && !reduceMotion
    }

    static func fade(reduceMotion: Bool) -> Animation? {
        Motion.animation(.easeInOut(duration: 0.15), reduced: reduceMotion)
    }

    static func linkNote(newest: Bool, linkDown: Bool) -> String? {
        newest && linkDown ? WorkInHand.notReaching : nil
    }

    static func urgent(_ body: WorkInHandBody, newest: Bool) -> Bool {
        newest && !body.needs.isEmpty
    }

    /// The queue item a row's Answer unfolds: one question with options.
    static func entry(for askId: String,
                      among entries: [CommChat.QueueEntry]) -> CommChat.QueueEntry? {
        entries.first { $0.id == askId && $0.parts == 0 && !$0.options.isEmpty }
    }

    static func word(for row: WorkInHandRow) -> String {
        row.press == "answer" ? WorkInHand.answerWord : WorkInHand.openWord
    }

    /// Every word a press on this body carries.
    static func buttonWords(_ body: WorkInHandBody) -> [String] {
        let rows = body.needs + body.building + body.merging
            + body.queue.flatMap(\.rows) + body.ready + body.planning
        var out = rows.map(word(for:))
        if body.needsMore + body.buildingMore + body.mergingMore + body.queueMore
            + body.readyMore + body.planningMore > 0
            || body.empty != nil || !body.unreadable.isEmpty {
            out.append(WorkInHand.openBoardWord)
        }
        return out
    }

    // MARK: the card

    /// Live only for the newest card, with the link up and a reading still
    /// fresh at `now`.
    static func shownLive(_ reading: WorkInHandReading?, newest: Bool,
                          linkDown: Bool, now: Double) -> Bool {
        reading.map {
            !linkDown && WorkInHand.isLive(newest: newest, at: $0.at, now: now)
        } ?? false
    }

    var body: some View {
        // A page that stops carrying the card moves nothing else here, so the
        // minute is what ends "live".
        TimelineView(.everyMinute) { context in
            card(now: context.date.timeIntervalSince1970)
        }
    }

    private func card(now: Double) -> some View {
        let reading = newest ? env.work : nil
        let live = Self.shownLive(reading, newest: newest, linkDown: env.linkDown, now: now)
        let urgent = reading.map { Self.urgent($0.body, newest: newest) } ?? false
        return VStack(alignment: .leading, spacing: 10) {
            header(live: live, at: reading?.at ?? turnAt)
            if !newest {
                note(WorkInHand.foldedNote(at: turnAt))
            } else if let lost = Self.linkNote(newest: newest, linkDown: env.linkDown) {
                note(lost)
            }
            chips(reading?.body.counts ?? counts, stale: !newest)
            if let body = reading?.body { sections(body, now: now) }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10, style: .continuous)
            .fill(Theme.raised.opacity(newest ? 0.55 : 0.3)))
        .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous)
            .stroke(urgent ? Theme.needsYou.opacity(0.7) : Theme.line,
                    style: StrokeStyle(lineWidth: 1, dash: newest ? [] : [4, 3])))
        .animation(Motion.animation(.easeInOut(duration: 0.15), reduced: reduceMotion), value: reading?.rev ?? "")
    }

    private func header(live: Bool, at: Double) -> some View {
        HStack(spacing: 8) {
            if live {
                WorkLiveDot(pulsing: Self.pulses(live: live, visible: env.visible,
                                                 reduceMotion: reduceMotion))
            }
            Text(WorkInHand.title)
                .font(Theme.prose(13, weight: .semibold))
                .foregroundStyle(newest ? Theme.text : Theme.dim)
            Spacer(minLength: 0)
            Text(WorkInHand.stamp(live: live, at: at))
                .font(Theme.mono(10))
                .foregroundStyle(Theme.dim)
        }
        .accessibilityElement(children: .combine)
    }

    private func note(_ words: String) -> some View {
        Text(words)
            .font(Theme.mono(10, weight: .semibold))
            .foregroundStyle(Theme.text)
            .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder
    private func chips(_ counts: [String: Int], stale: Bool) -> some View {
        let chips = WorkInHand.chips(counts)
        if !chips.isEmpty {
            HStack(spacing: 6) {
                ForEach(chips, id: \.kind) { chip in
                    let tint = chip.kind == "needs" && !stale ? Theme.needsYou : Theme.dim
                    HStack(spacing: 4) {
                        Text(chip.label)
                        Text(chip.value).fontWeight(.bold)
                    }
                    .font(Theme.mono(10))
                    .foregroundStyle(tint)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 2)
                    .overlay(RoundedRectangle(cornerRadius: 6)
                        .stroke(chip.kind == "needs" && !stale ? Theme.needsYou : Theme.line,
                                lineWidth: 1))
                    .accessibilityElement(children: .combine)
                }
            }
        }
    }

    // MARK: sections

    @ViewBuilder
    private func sections(_ body: WorkInHandBody, now: Double) -> some View {
        if !body.unreadable.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text(body.unreadable)
                    .font(Theme.prose(12.5, weight: .semibold))
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
                openBoard(WorkInHand.openBoardWord, wide: false)
            }
        }
        if let empty = body.empty {
            VStack(alignment: .leading, spacing: 4) {
                Text(WorkInHand.emptyTitle)
                    .font(Theme.prose(12.5, weight: .semibold))
                    .foregroundStyle(Theme.text)
                Text(WorkInHand.emptyLine(empty))
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.dim)
                openBoard(WorkInHand.openBoardWord, wide: false)
            }
        }
        if !body.needs.isEmpty || body.needsMore > 0 {
            section(WorkInHand.needsHeading) {
                rows(body.needs, "needs", now: now)
                if body.needsMore > 0 { openBoard(WorkInHand.moreRows(body.needsMore), wide: true) }
            }
        }
        if !body.building.isEmpty || body.buildingMore > 0 {
            section(WorkInHand.buildingHeading(body.counts, free: body.free)) {
                rows(body.building, "building", now: now)
                if body.buildingMore > 0 {
                    openBoard(WorkInHand.moreRows(body.buildingMore), wide: true)
                }
            }
        }
        if !body.merging.isEmpty || body.mergingMore > 0 {
            section(WorkInHand.mergeHeading(body.counts["merging"] ?? body.merging.count)) {
                ForEach(Array(body.merging.enumerated()), id: \.offset) { index, row in
                    self.row(row, "merging", now: now, number: index + 1)
                }
                if body.mergingMore > 0 {
                    openBoard(WorkInHand.moreRows(body.mergingMore), wide: true)
                }
            }
        }
        if !body.queue.isEmpty {
            section(WorkInHand.queueHeading(body.counts["queued"] ?? 0)) {
                ForEach(Array(body.queue.enumerated()), id: \.offset) { _, group in
                    queueGroup(group, now: now)
                }
                if body.queueMore > 0 { openBoard(WorkInHand.moreQueue(body.queueMore), wide: true) }
            }
        }
        if !body.ready.isEmpty || body.readyMore > 0 {
            section(WorkInHand.readyHeading(body.counts["ready"] ?? body.ready.count,
                                            full: body.full)) {
                rows(body.ready, "ready", now: now)
                if body.readyMore > 0 { openBoard(WorkInHand.moreRows(body.readyMore), wide: true) }
            }
        }
        if !body.planning.isEmpty || body.planningMore > 0 {
            section(WorkInHand.planningHeading) {
                rows(body.planning, "planning", now: now)
                if body.planningMore > 0 {
                    openBoard(WorkInHand.moreRows(body.planningMore), wide: true)
                }
            }
        }
    }

    private func section<Content: View>(_ heading: String,
                                        @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Rectangle().fill(Theme.line).frame(height: 1)
            Text(heading.uppercased())
                .font(Theme.mono(10, weight: .bold))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 4)
                .accessibilityAddTraits(.isHeader)
            content()
        }
    }

    private func rows(_ rows: [WorkInHandRow], _ name: String, now: Double) -> some View {
        ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
            self.row(row, name, now: now)
        }
    }

    private func queueGroup(_ group: WorkInHandGroup, now: Double) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(WorkInHand.groupHeading(group))
                    .font(Theme.mono(10.5))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                let unblocks = WorkInHand.unblocks(group.unblocks)
                if !unblocks.isEmpty {
                    Text(unblocks)
                        .font(Theme.mono(10, weight: .bold))
                        .foregroundStyle(Theme.attention)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 1)
                        .overlay(RoundedRectangle(cornerRadius: 6)
                            .stroke(Theme.attention.opacity(0.6), lineWidth: 1))
                }
            }
            if !group.rows.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    rows(group.rows, "queue", now: now)
                }
                // The tree line: what these rows wait for, drawn, not coloured.
                .padding(.leading, 16)
                .overlay(alignment: .leading) {
                    Rectangle().fill(Theme.control).frame(width: 1).padding(.leading, 4)
                }
            }
        }
        .padding(.top, 4)
    }

    // MARK: rows

    private func row(_ row: WorkInHandRow, _ section: String, now: Double,
                     number: Int = 0) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .center, spacing: 10) {
                if number > 0 {
                    Text("\(number)")
                        .font(Theme.mono(10, weight: .bold))
                        .foregroundStyle(Theme.text)
                        .padding(.horizontal, 5)
                        .padding(.vertical, 2)
                        .overlay(RoundedRectangle(cornerRadius: 5)
                            .stroke(Theme.control, lineWidth: 1))
                }
                VStack(alignment: .leading, spacing: 3) {
                    Text(verbatim: row.title)
                        .font(Theme.prose(12.5, weight: .medium))
                        .foregroundStyle(Theme.text)
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        statePill(row.state, section: section)
                        let meta = WorkInHand.meta(row, section: section, now: now)
                        if !meta.isEmpty {
                            Text(verbatim: meta)
                                .font(Theme.mono(10.5))
                                .foregroundStyle(Theme.dim)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(WorkInHand.spoken(row, section: section, now: now))
                press(row)
            }
            if !row.askId.isEmpty, answering.contains(row.askId) {
                ChatQuestionBox(
                    key: "work|\(row.askId)", question: row.title, written: [],
                    entry: Self.entry(for: row.askId, among: env.entries),
                    note: WorkInHand.answerElsewhere, kind: "work", env: env)
            }
        }
        .padding(.vertical, 3)
        .transition(.opacity)
    }

    @ViewBuilder
    private func statePill(_ state: String, section: String) -> some View {
        let word = WorkInHand.stateWord(state)
        if !word.isEmpty, section != "needs" {
            let tint: Color = state == "needs" ? Theme.needsYou
                : state == "fixing" ? Theme.attention
                : state == "building" ? Theme.accent : Theme.dim
            HStack(spacing: 4) {
                Image(systemName: WorkInHand.symbol(state))
                Text(word)
            }
            .font(Theme.mono(10, weight: .bold))
            .foregroundStyle(tint)
            .padding(.horizontal, 6)
            .padding(.vertical, 1)
            .overlay(RoundedRectangle(cornerRadius: 6).stroke(tint.opacity(0.7), lineWidth: 1))
        }
    }

    private func press(_ row: WorkInHandRow) -> some View {
        let answer = row.press == "answer"
        let word = Self.word(for: row)
        return ChatCardButton {
            if answer {
                trackCard("work", "answer")
                if !row.askId.isEmpty {
                    if answering.contains(row.askId) {
                        answering.remove(row.askId)
                    } else {
                        answering.insert(row.askId)
                    }
                } else {
                    open(row, count: false)
                }
            } else {
                open(row, count: true)
            }
        } label: {
            Text(word)
                .font(Theme.prose(11.5, weight: .semibold))
                .foregroundStyle(answer ? Theme.accentInk : Theme.text)
                .padding(.horizontal, 10)
                .frame(minHeight: 24)
                .background(RoundedRectangle(cornerRadius: 8)
                    .fill(answer ? Theme.accent : Color.clear))
                .overlay(RoundedRectangle(cornerRadius: 8)
                    .stroke(answer ? Theme.accent : Theme.control, lineWidth: 1))
        }
        .accessibilityLabel("\(word) \(row.title)")
    }

    /// The card where there is one, else the session.
    private func open(_ row: WorkInHandRow, count: Bool) {
        if !row.cardId.isEmpty {
            if count { trackCard("work", "open_card") }
            env.openCard(row.cardId)
        } else if !row.sessionId.isEmpty {
            if count { trackCard("work", "open_agent") }
            env.openSession(row.sessionId)
        }
    }

    private func openBoard(_ words: String, wide: Bool) -> some View {
        ChatCardButton {
            trackCard("work", "open_board")
            env.openBoard()
        } label: {
            Text(words)
                .font(Theme.prose(11.5, weight: .semibold))
                .foregroundStyle(wide ? Theme.dim : Theme.text)
                .padding(.horizontal, 10)
                .frame(maxWidth: wide ? .infinity : nil, minHeight: 24, alignment: .leading)
                .overlay(RoundedRectangle(cornerRadius: 8)
                    .stroke(Theme.control,
                            style: StrokeStyle(lineWidth: 1, dash: wide ? [4, 3] : [])))
        }
    }
}

/// The live mark: a slow pulse, only while the panel is on screen.
private struct WorkLiveDot: View {
    let pulsing: Bool
    @State private var dim = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    private static let pulse = Animation.easeInOut(duration: 1).repeatForever(autoreverses: true)

    var body: some View {
        Circle()
            .fill(Theme.accent)
            .frame(width: 8, height: 8)
            .opacity(pulsing && dim ? 0.35 : 1)
            .animation(Motion.animation(Self.pulse, reduced: reduceMotion || !pulsing), value: dim)
            .onAppear { dim = pulsing }
            .onChange(of: pulsing) { _, now in dim = now }
            .accessibilityHidden(true)
    }
}
