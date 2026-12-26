import SwiftUI

/// The "Work in hand" card on the phone (`docs/comm-composer.md`, *Work in
/// hand*): the Mac's card at phone width, on a solid surface. Every fact is
/// composed by the Mac's daemon and every word by `WorkInHand`; its presses
/// are Open, Answer and Open the board. Targets are at least 44 pt, names are
/// drawn as plain text, whole, and at accessibility sizes a row's button goes
/// under its name.
struct WorkInHandCard: View {
    let reading: WorkInHandReading?
    /// The counts Dark Army noted on the turn, for an older card.
    let counts: [String: Int]
    let newest: Bool
    let turnAt: Double
    let linkDown: Bool
    let entries: [CommChat.QueueEntry]
    let session: String
    var records = ChatQueueRecords()
    let openCard: (String) -> Void
    let openSession: (String) -> Void
    let openBoard: () -> Void
    let live: @MainActor () -> [String]
    let answer: @MainActor (String, Int) -> String

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.dynamicTypeSize) private var typeSize
    /// The questions unfolded under their rows, by the queue item's id, so a
    /// row that moves keeps its state.
    @State private var answering: Set<String> = []

    // MARK: the rules

    static let minTarget: CGFloat = 44

    static func pulses(live: Bool, reduceMotion: Bool) -> Bool { live && !reduceMotion }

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

    var body: some View {
        TimelineView(.everyMinute) { context in
            card(now: context.date.timeIntervalSince1970)
        }
    }

    private func card(now: Double) -> some View {
        let shown = newest ? reading : nil
        let isLive = shown.map {
            !linkDown && WorkInHand.isLive(newest: newest, at: $0.at, now: now)
        } ?? false
        let urgent = shown.map { Self.urgent($0.body, newest: newest) } ?? false
        return VStack(alignment: .leading, spacing: 10) {
            header(isLive: isLive, at: shown?.at ?? turnAt)
            if !newest {
                note(WorkInHand.foldedNote(at: turnAt))
            } else if let lost = Self.linkNote(newest: newest, linkDown: linkDown) {
                note(lost)
            }
            chips(shown?.body.counts ?? counts, stale: !newest)
            if let body = shown?.body { sections(body, now: now) }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
            .fill(newest ? ChatInk.raised : ChatInk.surface))
        .overlay(RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
            .stroke(urgent ? ChatInk.needsYou.opacity(0.7) : ChatInk.line,
                    style: StrokeStyle(lineWidth: 1, dash: newest ? [] : [4, 3])))
        .animation(Motion.animation(.easeInOut(duration: 0.15), reduced: reduceMotion), value: shown?.rev ?? "")
    }

    private func header(isLive: Bool, at: Double) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            if isLive {
                WorkPhoneLiveDot(pulsing: Self.pulses(live: isLive, reduceMotion: reduceMotion))
            }
            Text(WorkInHand.title)
                .font(Theme.Text.body.prose())
                .fontWeight(.semibold)
                .foregroundStyle(newest ? ChatInk.text : ChatInk.dim)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            Text(WorkInHand.stamp(live: isLive, at: at))
                .font(Theme.Text.micro.mono())
                .foregroundStyle(ChatInk.dim)
        }
        .accessibilityElement(children: .combine)
    }

    private func note(_ words: String) -> some View {
        Text(words)
            .font(Theme.Text.meta.mono(.semibold))
            .foregroundStyle(ChatInk.text)
            .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder
    private func chips(_ counts: [String: Int], stale: Bool) -> some View {
        let chips = WorkInHand.chips(counts)
        if !chips.isEmpty {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: typeSize.isAccessibilitySize
                                                        ? 220 : 110), alignment: .leading)],
                      alignment: .leading, spacing: 6) {
                ForEach(chips, id: \.kind) { chip in
                    let urgent = chip.kind == "needs" && !stale
                    HStack(spacing: 4) {
                        Text(chip.label)
                        Text(chip.value).fontWeight(.bold)
                    }
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(urgent ? ChatInk.needsYou : ChatInk.dim)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 2)
                    .overlay(RoundedRectangle(cornerRadius: 6)
                        .stroke(urgent ? ChatInk.needsYou : ChatInk.line, lineWidth: 1))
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
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(ChatInk.text)
                    .fixedSize(horizontal: false, vertical: true)
                boardButton(WorkInHand.openBoardWord, wide: false)
            }
        }
        if let empty = body.empty {
            VStack(alignment: .leading, spacing: 6) {
                Text(WorkInHand.emptyTitle)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(ChatInk.text)
                    .fixedSize(horizontal: false, vertical: true)
                Text(WorkInHand.emptyLine(empty))
                    .font(Theme.Text.meta.mono())
                    .foregroundStyle(ChatInk.dim)
                    .fixedSize(horizontal: false, vertical: true)
                boardButton(WorkInHand.openBoardWord, wide: false)
            }
        }
        if !body.needs.isEmpty || body.needsMore > 0 {
            section(WorkInHand.needsHeading) {
                rows(body.needs, "needs", now: now)
                if body.needsMore > 0 {
                    boardButton(WorkInHand.moreRows(body.needsMore), wide: true)
                }
            }
        }
        if !body.building.isEmpty || body.buildingMore > 0 {
            section(WorkInHand.buildingHeading(body.counts, free: body.free)) {
                rows(body.building, "building", now: now)
                if body.buildingMore > 0 {
                    boardButton(WorkInHand.moreRows(body.buildingMore), wide: true)
                }
            }
        }
        if !body.merging.isEmpty || body.mergingMore > 0 {
            section(WorkInHand.mergeHeading(body.counts["merging"] ?? body.merging.count)) {
                ForEach(Array(body.merging.enumerated()), id: \.offset) { index, row in
                    self.row(row, "merging", now: now, number: index + 1)
                }
                if body.mergingMore > 0 {
                    boardButton(WorkInHand.moreRows(body.mergingMore), wide: true)
                }
            }
        }
        if !body.queue.isEmpty {
            section(WorkInHand.queueHeading(body.counts["queued"] ?? 0)) {
                ForEach(Array(body.queue.enumerated()), id: \.offset) { _, group in
                    queueGroup(group, now: now)
                }
                if body.queueMore > 0 {
                    boardButton(WorkInHand.moreQueue(body.queueMore), wide: true)
                }
            }
        }
        if !body.ready.isEmpty || body.readyMore > 0 {
            section(WorkInHand.readyHeading(body.counts["ready"] ?? body.ready.count,
                                            full: body.full)) {
                rows(body.ready, "ready", now: now)
                if body.readyMore > 0 {
                    boardButton(WorkInHand.moreRows(body.readyMore), wide: true)
                }
            }
        }
        if !body.planning.isEmpty || body.planningMore > 0 {
            section(WorkInHand.planningHeading) {
                rows(body.planning, "planning", now: now)
                if body.planningMore > 0 {
                    boardButton(WorkInHand.moreRows(body.planningMore), wide: true)
                }
            }
        }
    }

    private func section<Content: View>(_ heading: String,
                                        @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Rectangle().fill(ChatInk.line).frame(height: 1)
            Text(heading.uppercased())
                .font(Theme.Text.micro.mono(.semibold))
                .foregroundStyle(ChatInk.dim)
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
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(WorkInHand.groupHeading(group))
                    .font(Theme.Text.meta.mono())
                    .foregroundStyle(ChatInk.dim)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                let unblocks = WorkInHand.unblocks(group.unblocks)
                if !unblocks.isEmpty {
                    Text(unblocks)
                        .font(Theme.Text.micro.mono(.semibold))
                        .foregroundStyle(ChatInk.attention)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 1)
                        .overlay(RoundedRectangle(cornerRadius: 6)
                            .stroke(ChatInk.attention.opacity(0.6), lineWidth: 1))
                }
            }
            if !group.rows.isEmpty {
                VStack(alignment: .leading, spacing: 6) {
                    rows(group.rows, "queue", now: now)
                }
                // The tree line: what these rows wait for, drawn, not coloured.
                .padding(.leading, 16)
                .overlay(alignment: .leading) {
                    Rectangle().fill(ChatInk.control).frame(width: 1).padding(.leading, 4)
                }
            }
        }
        .padding(.top, 4)
    }

    // MARK: rows

    @ViewBuilder
    private func row(_ row: WorkInHandRow, _ section: String, now: Double,
                     number: Int = 0) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            if typeSize.isAccessibilitySize {
                VStack(alignment: .leading, spacing: 4) {
                    facts(row, section, now: now, number: number)
                    press(row)
                }
            } else {
                HStack(alignment: .center, spacing: 10) {
                    facts(row, section, now: now, number: number)
                    press(row)
                }
            }
            if !row.askId.isEmpty, answering.contains(row.askId) {
                ChatPhoneQuestionBox(
                    key: "work|\(row.askId)", question: row.title, written: [],
                    entry: Self.entry(for: row.askId, among: entries),
                    note: WorkInHand.answerElsewhere, kind: "work",
                    records: records,
                    live: live, answer: answer)
            }
        }
        .padding(.vertical, 2)
        .transition(.opacity)
    }

    private func facts(_ row: WorkInHandRow, _ section: String, now: Double,
                       number: Int) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            if number > 0 {
                Text("\(number)")
                    .font(Theme.Text.micro.mono(.semibold))
                    .foregroundStyle(ChatInk.text)
                    .padding(.horizontal, 5)
                    .padding(.vertical, 2)
                    .overlay(RoundedRectangle(cornerRadius: 5).stroke(ChatInk.control, lineWidth: 1))
            }
            VStack(alignment: .leading, spacing: 4) {
                Text(verbatim: row.title)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(ChatInk.text)
                    .fixedSize(horizontal: false, vertical: true)
                statePill(row.state, section: section)
                let meta = WorkInHand.meta(row, section: section, now: now)
                if !meta.isEmpty {
                    Text(verbatim: meta)
                        .font(Theme.Text.meta.mono())
                        .foregroundStyle(ChatInk.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(WorkInHand.spoken(row, section: section, now: now))
    }

    @ViewBuilder
    private func statePill(_ state: String, section: String) -> some View {
        let word = WorkInHand.stateWord(state)
        if !word.isEmpty, section != "needs" {
            let tint: Color = state == "needs" ? ChatInk.needsYou
                : state == "fixing" ? ChatInk.attention
                : state == "building" ? ChatInk.accent : ChatInk.dim
            HStack(spacing: 4) {
                Image(systemName: WorkInHand.symbol(state))
                    .accessibilityHidden(true)
                Text(word)
            }
            .font(Theme.Text.micro.mono(.semibold))
            .foregroundStyle(tint)
            .padding(.horizontal, 6)
            .padding(.vertical, 1)
            .overlay(RoundedRectangle(cornerRadius: 6).stroke(tint.opacity(0.7), lineWidth: 1))
        }
    }

    private func press(_ row: WorkInHandRow) -> some View {
        let answers = row.press == "answer"
        let word = Self.word(for: row)
        return ChatPhoneButton {
            if answers {
                count("answer")
                if !row.askId.isEmpty {
                    if answering.contains(row.askId) {
                        answering.remove(row.askId)
                    } else {
                        answering.insert(row.askId)
                    }
                } else {
                    open(row, counted: false)
                }
            } else {
                open(row, counted: true)
            }
        } label: {
            Text(word)
                .font(Theme.Text.meta.prose())
                .fontWeight(.semibold)
                .foregroundStyle(answers ? ChatInk.accentInk : ChatInk.text)
                .padding(.horizontal, 14)
                .frame(minWidth: Self.minTarget, minHeight: Self.minTarget)
                .background(RoundedRectangle(cornerRadius: 8)
                    .fill(answers ? ChatInk.accent : Color.clear))
                .overlay(RoundedRectangle(cornerRadius: 8)
                    .stroke(answers ? ChatInk.accent : ChatInk.control, lineWidth: 1))
        }
        .accessibilityLabel("\(word) \(row.title)")
    }

    private func count(_ action: String) {
        PhoneAnalytics.shared.chatCardAction(kind: "work", action: action)
    }

    /// The card where there is one, else the session.
    private func open(_ row: WorkInHandRow, counted: Bool) {
        if !row.cardId.isEmpty {
            if counted { count("open_card") }
            openCard(row.cardId)
        } else if !row.sessionId.isEmpty {
            if counted { count("open_agent") }
            openSession(row.sessionId)
        }
    }

    private func boardButton(_ words: String, wide: Bool) -> some View {
        ChatPhoneButton {
            count("open_board")
            openBoard()
        } label: {
            Text(words)
                .font(Theme.Text.meta.prose())
                .fontWeight(.semibold)
                .foregroundStyle(wide ? ChatInk.dim : ChatInk.text)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 12)
                .frame(maxWidth: wide ? .infinity : nil, minHeight: Self.minTarget,
                       alignment: .leading)
                .overlay(RoundedRectangle(cornerRadius: 8)
                    .stroke(ChatInk.control,
                            style: StrokeStyle(lineWidth: 1, dash: wide ? [4, 3] : [])))
        }
    }
}

/// The live mark: a slow pulse.
private struct WorkPhoneLiveDot: View {
    let pulsing: Bool
    @State private var dim = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    private static let pulse = Animation.easeInOut(duration: 1).repeatForever(autoreverses: true)

    var body: some View {
        Circle()
            .fill(ChatInk.accent)
            .frame(width: 8, height: 8)
            .opacity(pulsing && dim ? 0.35 : 1)
            .animation(Motion.animation(Self.pulse, reduced: reduceMotion || !pulsing), value: dim)
            .onAppear { dim = pulsing }
            .onChange(of: pulsing) { _, now in dim = now }
            .accessibilityHidden(true)
    }
}
