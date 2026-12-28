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
        return LookCard(needsYou: urgent) {
            VStack(alignment: .leading, spacing: 10) {
                header(live: live, at: reading?.at ?? turnAt)
                if !newest {
                    note(WorkInHand.foldedNote(at: turnAt))
                } else if let lost = Self.linkNote(newest: newest, linkDown: env.linkDown) {
                    note(lost)
                }
                chips(reading?.body.counts ?? counts, stale: !newest)
                if let body = reading?.body { sections(body, now: now) }
            }
        }
        .animation(Motion.animation(.easeInOut(duration: 0.15), reduced: reduceMotion), value: reading?.rev ?? "")
    }

    private func header(live: Bool, at: Double) -> some View {
        HStack(spacing: 8) {
            if live {
                WorkLiveDot(pulsing: Self.pulses(live: live, visible: env.visible,
                                                 reduceMotion: reduceMotion))
            }
            Text(WorkInHand.title)
                .lookFont(.strong)
                .foregroundStyle(newest ? Look.text : Look.muted)
            Spacer(minLength: 0)
            Text(WorkInHand.stamp(live: live, at: at))
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
        }
        .accessibilityElement(children: .combine)
    }

    private func note(_ words: String) -> some View {
        Text(words)
            .lookFont(.detail, .semibold)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder
    private func chips(_ counts: [String: Int], stale: Bool) -> some View {
        let chips = WorkInHand.chips(counts)
        if !chips.isEmpty {
            HStack(spacing: 6) {
                ForEach(chips, id: \.kind) { chip in
                    LookTag(words: "\(chip.label) \(chip.value)",
                            tone: chip.kind == "needs" && !stale ? .needsYou : .plain)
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
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                openBoard(WorkInHand.openBoardWord, wide: false)
            }
        }
        if let empty = body.empty {
            VStack(alignment: .leading, spacing: 4) {
                Text(WorkInHand.emptyTitle)
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.text)
                Text(WorkInHand.emptyLine(empty))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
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
            Rectangle().fill(Look.line).frame(height: 1)
            Text(heading)
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.muted)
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
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                let unblocks = WorkInHand.unblocks(group.unblocks)
                if !unblocks.isEmpty {
                    LookTag(words: unblocks, tone: .warning)
                }
            }
            if !group.rows.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    rows(group.rows, "queue", now: now)
                }
                // The tree line: what these rows wait for, drawn, not coloured.
                .padding(.leading, 16)
                .overlay(alignment: .leading) {
                    Rectangle().fill(Look.line).frame(width: 1).padding(.leading, 4)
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
                        .lookFont(.fine, .semibold)
                        .foregroundStyle(Look.text)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(RoundedRectangle(cornerRadius: 6, style: .continuous)
                            .fill(Look.raised))
                }
                VStack(alignment: .leading, spacing: 3) {
                    Text(verbatim: row.title)
                        .lookFont(.body, .medium)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        statePill(row.state, section: section)
                        let meta = WorkInHand.meta(row, section: section, now: now)
                        if !meta.isEmpty {
                            Text(verbatim: meta)
                                .lookFont(.detail)
                                .foregroundStyle(Look.muted)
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
                    .answersQuestions([row.askId], at: .work)
            }
        }
        .padding(.vertical, 3)
        .transition(.opacity)
    }

    @ViewBuilder
    private func statePill(_ state: String, section: String) -> some View {
        let word = WorkInHand.stateWord(state)
        if !word.isEmpty, section != "needs" {
            LookTag(words: word, symbol: WorkInHand.symbol(state),
                    tone: state == "needs" ? .needsYou : state == "fixing" ? .warning
                        : state == "building" ? .good : .plain)
        }
    }

    private func press(_ row: WorkInHandRow) -> some View {
        let answer = row.press == "answer"
        let word = Self.word(for: row)
        return LookVerbButton(verb: LookVerb(
            id: "press", title: word, role: answer ? .main : .outlined,
            spoken: "\(word) \(row.title)") {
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
        }, size: .small)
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
        LookVerbButton(verb: LookVerb(id: "board", title: words, role: wide ? .quiet : .outlined) {
            trackCard("work", "open_board")
            env.openBoard()
        }, size: .small, wide: wide)
    }
}

/// The live mark: a slow pulse, only while the panel is on screen.
private struct WorkLiveDot: View {
    let pulsing: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        LayerLoop(kind: .breath(corner: 4, low: 0.35, seconds: 2),
                  tint: Theme.accent, moving: pulsing && !reduceMotion)
            .frame(width: 8, height: 8)
            .accessibilityHidden(true)
    }
}
