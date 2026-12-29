import SwiftUI

/// The chat cards on the phone (`docs/comm-composer.md`, *Chat cards*): a turn
/// whose page carries a `shape` is drawn as a card, read by the Mac's daemon.
/// A question's buttons are the question queue's own options and a press is
/// the queue's own answer (`PhoneActions.chiefQueueAnswer`); no card has
/// another way to answer, and no chip merges, pushes or starts anything.
/// Nothing is clipped, and **Raw** shows the words the agent received.

// MARK: the hold

/// A pressed option waits `CommChat.answerHold` seconds with Undo before it is
/// sent: one shared object, so a view leaving the screen cancels nothing.
@MainActor
final class ChatAnswerHold: ObservableObject {
    static let shared = ChatAnswerHold()

    @Published private(set) var hold = CommChat.AnswerHold()
    private var seq: [String: Int] = [:]
    /// Each held answer's send, so `flush` can send it early.
    private var sends: [String: @MainActor (Bool) -> Void] = [:]

    func state(_ key: String) -> CommChat.AnswerHold.State? { hold.states[key] }

    /// The queue item each held key answers.
    private var items: [String: String] = [:]

    /// Whether a chat card is holding an answer to this question now.
    func holds(item: String) -> Bool { hold.heldKeys.contains { items[$0] == item } }

    /// `live` is the queue's ids when the wait ends; `send` answers one and
    /// returns the refusal's words, "" when it landed.
    func press(_ key: String, itemId: String, option: Int, label: String,
               live: @escaping @MainActor () -> [String],
               send: @escaping @MainActor (String, Int) -> String,
               sent: @escaping @MainActor () -> Void) {
        guard hold.press(key, itemId: itemId, option: option, label: label,
                         now: Date().timeIntervalSince1970) else { return }
        items[key] = itemId
        let mine = (seq[key] ?? 0) + 1
        seq[key] = mine
        sends[key] = { [weak self] _ in
            guard let self, self.seq[key] == mine,
                  let pick = self.hold.release(key, now: Date().timeIntervalSince1970,
                                               live: live(), force: true) else { return }
            self.sends[key] = nil
            sent()
            // Synchronous: written while the unlock is in force.
            self.hold.settle(key, refusal: send(pick.itemId, pick.option))
        }
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: UInt64(PhoneUndo.seconds * 1_000_000_000))
            if self.seq[key] == mine { self.sends[key]?(false) }
        }
    }

    func undo(_ key: String) {
        seq[key] = (seq[key] ?? 0) + 1
        sends[key] = nil
        hold.undo(key)
    }

    func reopen(_ key: String) { hold.reopen(key) }

    /// The app is leaving the foreground, where the timer pauses: send every
    /// held answer now.
    func flush() {
        for key in hold.heldKeys { sends[key]?(true) }
    }
}

// MARK: a report's one verb

/// Merge where the report names exactly one board card the Mac offers Review &
/// merge for, else Open card where it names exactly one. Merge is held for
/// five seconds with its Undo (`ChatHeldPress`).
struct ReportVerb: View {
    @ObservedObject var client: PhoneClient
    let named: [String]
    let open: (String) -> Void
    @ObservedObject private var presses = LookPresses.shared
    @State private var note = ""

    /// The cards the Mac offers Review & merge for just now.
    static func offered(_ board: Board) -> Set<String> {
        guard board.mergeWritable else { return [] }
        return Set(board.cards.filter {
            CardMerge.reviewMergeOffered(
                column: $0.column, branch: $0.worktreeBranch,
                running: $0.reviewMergeRunning || $0.reviewRunning,
                daemonOffers: $0.reviewMergeOffered)
        }.map(\.id))
    }

    private var card: String? {
        ChatPageRules.mergeCard(named: named, offered: Self.offered(client.snapshot.board))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let card {
                let id = ChatHeldPress.mergeId(card: card)
                if presses.current?.id == id, let press = presses.current {
                    LookUndoBar(words: press.words, since: press.since) {
                        presses.undo()
                        PhoneAnalytics.shared.undoPressed("merge")
                    }
                } else if let mark = client.queueMark(for: card) {
                    Text(mark).lookFont(.strong).foregroundStyle(Look.muted)
                } else {
                    DecryptButton("Merge") { merge(card, id: id) }
                        .buttonStyle(.look(.main, wide: true))
                }
            } else if Set(named).count == 1, let one = named.first, !one.isEmpty {
                DecryptButton("Open card") { open(one) }
                    .buttonStyle(.look(.plain, wide: true))
            }
            if !note.isEmpty {
                Text(note)
                    .lookFont(.fine)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func merge(_ card: String, id: String) {
        let client = client
        note = ""
        Task { @MainActor in
            let refusal = await ChatHeldPress.press(
                id: id, words: "Merging", away: client.knowsItIsAway,
                still: { Self.offered(client.snapshot.board).contains(card) },
                send: {
                    let result = client.enqueueHeld(action: PhoneActions.boardReviewMerge,
                                                    fields: ["card_id": card], scope: card)
                    if !result.ok { note = result.detail }
                })
            if !refusal.isEmpty { note = refusal }
        }
    }
}

// MARK: small parts

struct ChatPhoneFrame<Content: View>: View {
    var urgent = false
    @ViewBuilder let content: () -> Content

    var body: some View {
        LookCard(needsYou: urgent) {
            VStack(alignment: .leading, spacing: 10) { content() }
        }
    }
}

private struct ChatPhoneTag: View {
    let word: String
    var tint = ChatInk.needsYou

    var body: some View {
        LookTag(words: word, tone: tint == ChatInk.accent ? .good : .needsYou)
    }
}

private struct ChatPhoneFace: View {
    let lead: String

    var body: some View {
        let slug = Cast.leadFaces.contains(lead.lowercased())
            ? lead.lowercased() : Cast.character(forNickname: lead)
        HStack(spacing: 5) {
            if let image = Cast.portrait(slug) {
                Image(uiImage: image)
                    .resizable()
                    .interpolation(.high)
                    .aspectRatio(contentMode: .fill)
                    .frame(width: 22, height: 22)
                    .clipShape(Circle())
                    .accessibilityHidden(true)
            }
            Text(lead)
                .font(Theme.Text.meta.prose())
                .foregroundStyle(ChatInk.text)
        }
    }
}

/// Every press on a card: a 44pt target.
struct ChatPhoneButton<Label: View>: View {
    let action: () -> Void
    @ViewBuilder let label: () -> Label

    var body: some View {
        DecryptButton(action: action) {
            label()
                .frame(minHeight: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}

// MARK: the card

struct ChatCardPhoneView: View {
    @ObservedObject var client: PhoneClient
    let session: String
    /// The name of the tab the chat belongs to.
    let speaker: String
    let bubble: CommChat.Bubble
    let shape: CommChat.Shape
    /// The whole chat, for the questions asked after this one.
    var chat: [CommChat.Bubble] = []
    /// A hand-off's or milestone's row, held by the chat with the fold rows.
    var open = false
    var toggleOpen: () -> Void = {}
    /// A report's own words as the chat draws every reply, below its card.
    var prose: AnyView? = nil
    /// A press on a card's name or button: the chat opens it (`id`, the
    /// shape's kind and the press counted).
    var openCard: (String, String, String) -> Void = { _, _, _ in }

    @EnvironmentObject private var sheets: PhoneSheetRouter
    @State private var raw = false
    @State private var updatesOpen = false
    @State private var rulesOpen = false
    @State private var shownAll: Set<Int> = []

    var body: some View {
        Group {
            switch shape.kind {
            case .briefing: briefing
            case .question: question
            case .report: report
            case .handoff, .milestone: titled
            case .work: work
            }
        }
        .environment(\.markdownNaming, naming)
        .environment(\.openURL, OpenURLAction { url in
            guard let id = CommChat.linkedCard(url) else { return .systemAction }
            openBoardCard(id, kind: kindWord, action: "open_name")
            return .handled
        })
    }

    // MARK: work

    /// The reply's own line, then the card (`WorkInHandCard`). Only the
    /// chat's newest one takes the live reading; an older one folds.
    private var work: some View {
        let client = self.client
        let newest = CommChat.newestWork(in: chat).map { $0 == bubble.id } ?? true
        return VStack(alignment: .leading, spacing: 8) {
            if !shape.above.isEmpty { formatted(shape.above) }
            WorkInHandCard(
                reading: newest ? client.workReadings[session] : nil, counts: shape.counts,
                newest: newest, turnAt: bubble.ts,
                linkDown: client.status == .unreachable,
                entries: client.snapshot.mission.chiefAsks.map { ask in
                    CommChat.QueueEntry(
                        id: ask.id, who: ask.who, question: ask.question,
                        options: ask.options.map {
                            CommChat.ShapeOption(label: $0.label, detail: $0.detail)
                        },
                        parts: ask.questions.count)
                },
                session: session, records: ChatQueueRecords(client),
                openCard: { id in
                    guard let card = client.snapshot.board.cards.first(where: { $0.id == id })
                    else { return }
                    sheets.show(.card(card))
                },
                openSession: { id in
                    guard let (agent, category) = PhoneInbox.uniqueAgent(
                        session: id, agents: client.snapshot.agents) else { return }
                    sheets.show(.agent(agent, category))
                },
                openBoard: { PhoneRouter.shared.go(.board) },
                live: { client.snapshot.mission.chiefAsks.map(\.id) },
                answer: { id, number in client.answerFromChat(id: id, option: number) })
        }
    }

    private var kindWord: String {
        switch shape.kind {
        case .briefing: return "briefing"
        case .question: return "question"
        case .report: return "report"
        case .handoff: return "handoff"
        case .milestone: return "milestone"
        case .work: return "work"
        }
    }

    /// The phone's own title for each card the names and buttons point at.
    private var titles: [String: String] {
        var ids = Set(bubble.names.map(\.id))
        ids.formUnion(shape.cards.map(\.id))
        for row in shape.rows { ids.formUnion(row.cards.map(\.id)) }
        var out: [String: String] = [:]
        for card in client.snapshot.board.cards where ids.contains(card.id) {
            out[card.id] = card.title
        }
        return out
    }

    private var naming: MarkdownNaming {
        let names = bubble.names, own = titles
        return MarkdownNaming(key: CommChat.namingKey(names, titles: own)) {
            CommChat.named($0, names: names, titles: own)
        }
    }

    private func linked(_ text: String) -> AttributedString {
        CommChat.linked(text, names: bubble.names, titles: titles)
    }

    private func openBoardCard(_ id: String, kind: String, action: String) {
        openCard(id, kind, action)
    }

    private func count(_ kind: String, _ action: String) {
        PhoneAnalytics.shared.chatCardAction(kind: kind, action: action)
    }

    private func formatted(_ text: String) -> some View {
        MarkdownText(source: text, base: 15).equatable()
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func words(_ text: String, _ color: Color = ChatInk.text) -> some View {
        Text(linked(text))
            .font(Theme.Text.meta.prose())
            .foregroundStyle(color)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var rawText: some View {
        Text(bubble.text)
            .font(Theme.Text.micro.mono())
            .foregroundStyle(ChatInk.dim)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func rawButton(_ kind: String) -> some View {
        ChatPhoneButton {
            raw.toggle()
            if raw { count(kind, "raw") }
        } label: {
            Text(CommChat.rawWord)
                .font(Theme.Text.micro.mono())
                .foregroundStyle(raw ? ChatInk.accent : ChatInk.faint)
                .frame(minWidth: 44)
        }
        .accessibilityLabel(raw ? "Hide the raw words" : "Show the raw words")
    }

    @ViewBuilder
    private func cardChip(_ title: String, id: String, kind: String) -> some View {
        if !id.isEmpty {
            let own = CommChat.plainName(titles[id] ?? "")
            let shown = own.isEmpty ? CommChat.plainName(title) : own
            let state = CommChat.cardState(
                client.snapshot.board.cards.first(where: { $0.id == id })?.column ?? "")
            ChatPhoneButton {
                openBoardCard(id, kind: kind, action: "open_card")
            } label: {
                VStack(alignment: .leading, spacing: 2) {
                    Text(shown)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(ChatInk.dim)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    if !state.isEmpty {
                        Text(state).font(Theme.Text.micro.mono()).foregroundStyle(ChatInk.faint)
                    }
                }
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .overlay(RoundedRectangle(cornerRadius: 6).stroke(ChatInk.line, lineWidth: 1))
            }
            .accessibilityLabel("Open card \(shown)\(state.isEmpty ? "" : ", " + state)")
        }
    }

    /// Every card a row or a report names, one button under another.
    private func cardList(_ cards: [CommChat.ShapeCard], kind: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(Array(cards.enumerated()), id: \.offset) { _, card in
                cardChip(card.title, id: card.id, kind: kind)
            }
        }
    }

    private func commitChip(_ commit: CommChat.ShapeCommit, kind: String) -> some View {
        let state = CommChat.commitState(commit.state)
        let local = commit.state == "local"
        let name = commitName(commit)
        return ChatPhoneButton {
            count(kind, "copy_hash")
            CommClipboard.copy(commit.hash)
        } label: {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                if name.isEmpty {
                    Text(commit.hash).font(Theme.Text.micro.mono(.semibold))
                } else {
                    Text(CommChat.clippedName(name))
                        .font(Theme.Text.micro.mono(.semibold))
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(commit.hash).font(Theme.Text.micro.mono()).foregroundStyle(ChatInk.faint)
                }
                if !state.isEmpty {
                    Text(state).font(Theme.Text.micro.mono()).foregroundStyle(ChatInk.dim)
                }
            }
            .foregroundStyle(commit.state == "merged" ? ChatInk.accent : ChatInk.text)
            .padding(.horizontal, 8)
            .padding(.vertical, 5)
            .overlay(RoundedRectangle(cornerRadius: 6)
                .stroke(commit.state == "merged" ? ChatInk.accent : ChatInk.control,
                        style: StrokeStyle(lineWidth: 1, dash: local ? [3, 2] : [])))
        }
        .accessibilityLabel("Copy commit \(name.isEmpty ? "" : name + ", ")\(commit.hash)\(state.isEmpty ? "" : ", \(state)")")
    }

    private func commitName(_ commit: CommChat.ShapeCommit) -> String {
        CommChat.commitName(commit.hash, names: bubble.names, titles: titles)
    }

    private func chips(_ commits: [CommChat.ShapeCommit], kind: String) -> some View {
        // Commits that have a name stand one under another; bare codes in a grid.
        let named = commits.filter { !commitName($0).isEmpty }
        let bare = commits.filter { commitName($0).isEmpty }
        return VStack(alignment: .leading, spacing: 4) {
            ForEach(Array(named.enumerated()), id: \.offset) { _, commit in
                commitChip(commit, kind: kind)
            }
            if !bare.isEmpty { grid(bare, kind: kind) }
        }
    }

    private func grid(_ commits: [CommChat.ShapeCommit], kind: String) -> some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 140), alignment: .leading)],
                  alignment: .leading, spacing: 6) {
            ForEach(Array(commits.enumerated()), id: \.offset) { _, commit in
                commitChip(commit, kind: kind)
            }
        }
    }

    // MARK: the question box

    private var entries: [CommChat.QueueEntry] {
        CommChat.openEntries(client.snapshot.mission.chiefAsks.map { ask in
            CommChat.QueueEntry(
                id: ask.id, who: ask.who, question: ask.question,
                options: ask.options.map { CommChat.ShapeOption(label: $0.label, detail: $0.detail) },
                parts: ask.questions.count)
        }, after: bubble.id, in: chat)
    }

    /// What the Chief Agent still has: such a card says so.
    private var heldEntries: [CommChat.QueueEntry] {
        CommChat.openEntries(client.snapshot.mission.chiefHeld.waiting.map { ask in
            CommChat.QueueEntry(id: ask.id, who: ask.who, question: ask.question,
                                options: [])
        }, after: bubble.id, in: chat)
    }

    private func questionBox(key: String, question: String, written: [CommChat.ShapeOption],
                             cut: Bool = false,
                             entry: CommChat.QueueEntry?, note: String) -> some View {
        let client = self.client
        return ChatPhoneQuestionBox(
            key: key, question: question, written: written, cut: cut, entry: entry, note: note,
            kind: "question", records: ChatQueueRecords(client),
            live: { client.snapshot.mission.chiefAsks.map(\.id) },
            answer: { id, number in client.answerFromChat(id: id, option: number) },
            linked: { linked($0) })
    }

    // MARK: briefing

    /// With nothing that needs the person the briefing is one header line.
    @ViewBuilder
    private var briefing: some View {
        if shape.rows.contains(where: \.needs) {
            fullBriefing
        } else {
            quietBriefing
        }
    }

    private var quietBriefing: some View {
        let line = CommChat.updateLine(shape.rows, more: shape.more)
        let text = "\(CommChat.briefingTitle) \(CommChat.clock(bubble.ts)) \u{00B7} \(line)"
        return VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                ChatPhoneButton { updatesOpen.toggle() } label: {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Image(systemName: updatesOpen ? "chevron.down" : "chevron.right")
                            .accessibilityHidden(true)
                            .font(Theme.Text.micro.mono())
                        Text(text)
                            .font(Theme.Text.micro.mono())
                            .multilineTextAlignment(.leading)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 0)
                    }
                    .foregroundStyle(ChatInk.subtle)
                }
                .accessibilityLabel("\(text), \(updatesOpen ? "open" : "folded")")
                rawButton("briefing")
            }
            if raw {
                rawText
            } else {
                quietAsks
                if updatesOpen {
                    ForEach(Array(shape.rows.enumerated()), id: \.offset) { _, row in
                        if !quietAsk(row) { updateRow(row) }
                    }
                }
            }
        }
    }

    private var fullBriefing: some View {
        let header = CommChat.cardHeader(shape.rows, more: shape.more)
        let line = CommChat.updateLine(shape.rows, more: shape.more)
        return ChatPhoneFrame(urgent: true) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(CommChat.briefingTitle)
                    .font(Theme.Text.meta.prose())
                    .foregroundStyle(ChatInk.text)
                Text(CommChat.clock(bubble.ts))
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(ChatInk.faint)
                Spacer(minLength: 0)
                rawButton("briefing")
            }
            HStack(spacing: 8) {
                if !header.needs.isEmpty { ChatPhoneTag(word: header.needs) }
                if !header.updates.isEmpty {
                    Text(header.updates).font(Theme.Text.micro.mono()).foregroundStyle(ChatInk.dim)
                }
            }
            if raw {
                rawText
            } else {
                ForEach(Array(shape.rows.enumerated()), id: \.offset) { index, row in
                    if row.needs { needsRow(row, index: index) }
                }
                quietAsks
                if !line.isEmpty {
                    ChatPhoneButton { updatesOpen.toggle() } label: {
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            Image(systemName: updatesOpen ? "chevron.down" : "chevron.right")
                                .accessibilityHidden(true)
                                .font(Theme.Text.micro.mono())
                            Text(line)
                                .font(Theme.Text.micro.mono())
                                .multilineTextAlignment(.leading)
                            Spacer(minLength: 0)
                        }
                        .foregroundStyle(ChatInk.subtle)
                    }
                    .accessibilityLabel("\(line), \(updatesOpen ? "open" : "folded")")
                    if updatesOpen {
                        ForEach(Array(shape.rows.enumerated()), id: \.offset) { _, row in
                            if !row.needs && !quietAsk(row) { updateRow(row) }
                        }
                    }
                }
            }
        }
    }

    private func quietAsk(_ row: CommChat.ShapeRow) -> Bool {
        CommChat.quietAsk(row, among: entries, held: heldEntries)
    }

    /// Questions that call nobody, drawn with their box and no alarm.
    private var quietAsks: some View {
        ForEach(Array(shape.rows.enumerated()), id: \.offset) { index, row in
            if quietAsk(row) { needsRow(row, index: index) }
        }
    }

    private func updateRow(_ row: CommChat.ShapeRow) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Image(systemName: CommChat.markSymbol(row.mark))
                    .accessibilityHidden(true)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(ChatInk.faint)
                words(row.text, ChatInk.dim)
            }
            cardList(CommChat.cardButtons(row.cards, cardId: row.cardId,
                                          cardTitle: row.cardTitle), kind: "briefing")
        }
    }

    @ViewBuilder
    private func needsRow(_ row: CommChat.ShapeRow, index: Int) -> some View {
        let kind = row.mark == "\u{21A9}" ? "answer" : "briefing"
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                Image(systemName: CommChat.markSymbol(row.mark))
                    .accessibilityHidden(true)
                    .font(Theme.Text.meta.mono(.semibold))
                    .foregroundStyle(row.needs ? ChatInk.needsYou : ChatInk.dim)
                if !row.lead.isEmpty { ChatPhoneFace(lead: row.lead) }
                Spacer(minLength: 0)
                let tag = row.needs ? CommChat.markTag(row.mark) : ""
                if !tag.isEmpty { ChatPhoneTag(word: tag) }
            }
            cardList(CommChat.cardButtons(row.cards, cardId: row.cardId,
                                          cardTitle: row.cardTitle), kind: kind)
            if row.mark == "\u{2753}" && !row.who.isEmpty {
                if !row.about.isEmpty { words(row.about, ChatInk.dim) }
                questionBox(
                    key: "\(session)|\(bubble.id)|\(index)", question: row.ask,
                    written: row.options, cut: row.optionsCut,
                    entry: CommChat.queueMatch(question: row.ask, who: row.who,
                                               prefix: true, among: entries),
                    note: CommChat.unmatchedLine(question: row.ask, who: row.who,
                                                 prefix: true, among: entries,
                                                 held: heldEntries))
            } else if row.mark == "\u{21A9}" && !row.who.isEmpty {
                answer(row, index: index)
            } else {
                words(row.text)
            }
        }
    }

    @ViewBuilder
    private func answer(_ row: CommChat.ShapeRow, index: Int) -> some View {
        let whole = row.full.isEmpty ? row.quote : row.full
        let cut = CommChat.preview(whole)
        let all = shownAll.contains(index)
        formatted(all ? whole : (cut ?? whole))
        if cut != nil {
            ChatPhoneButton {
                if all {
                    shownAll.remove(index)
                } else {
                    shownAll.insert(index)
                    count("answer", "show_all")
                }
            } label: {
                Text(all ? CommChat.showLessWord : CommChat.showAllWord)
                    .font(Theme.Text.meta.mono())
                    .foregroundStyle(ChatInk.accent)
            }
        }
        if !row.commits.isEmpty { chips(row.commits, kind: "answer") }
    }

    // MARK: question

    private var question: some View {
        VStack(alignment: .leading, spacing: 10) {
            if !raw, !shape.above.isEmpty { formatted(shape.above) }
            ChatPhoneFrame(urgent: true) {
                HStack(spacing: 6) {
                    Image(systemName: "questionmark.circle")
                        .accessibilityHidden(true)
                        .font(Theme.Text.meta.mono(.semibold))
                        .foregroundStyle(ChatInk.needsYou)
                    words("\(speaker) asks")
                    rawButton("question")
                }
                if raw {
                    rawText
                } else {
                    if !shape.about.isEmpty { words(shape.about, ChatInk.dim) }
                    questionBox(
                        key: "\(session)|\(bubble.id)", question: shape.question,
                        written: shape.options,
                        entry: CommChat.queueMatch(question: shape.question, who: shape.who,
                                                   prefix: false, among: entries),
                        note: CommChat.unmatchedLine(question: shape.question, who: shape.who,
                                                     prefix: false, among: entries,
                                                     held: heldEntries))
                }
            }
        }
    }

    // MARK: report

    private var report: some View {
        VStack(alignment: .leading, spacing: 10) {
            ChatPhoneFrame {
                HStack(spacing: 6) {
                    words("\(speaker) reports")
                    rawButton("report")
                }
                if !raw {
                    HStack(spacing: 6) {
                        ForEach(shape.verdicts, id: \.self) { verdict in
                            ChatPhoneTag(word: verdict.uppercased(), tint: tint(verdict))
                        }
                    }
                    ForEach(Array(shape.commits.filter { !$0.title.isEmpty }.enumerated()),
                            id: \.offset) { _, commit in
                        VStack(alignment: .leading, spacing: 4) {
                            words(commit.title)
                            HStack(spacing: 8) {
                                commitChip(commit, kind: "report")
                                if !commit.verdict.isEmpty {
                                    ChatPhoneTag(word: commit.verdict.uppercased(),
                                                 tint: tint(commit.verdict))
                                }
                            }
                        }
                    }
                    let bare = shape.commits.filter { $0.title.isEmpty }
                    if !bare.isEmpty { chips(bare, kind: "report") }
                    cardList(shape.cards, kind: "report")
                    ReportVerb(client: client, named: shape.cards.map(\.id),
                               open: { openBoardCard($0, kind: "report", action: "open_card") })
                    ForEach(Array(shape.checks.enumerated()), id: \.offset) { _, check in
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            Image(systemName: "checkmark")
                                .accessibilityHidden(true)
                                .font(Theme.Text.micro.mono())
                                .foregroundStyle(ChatInk.accent)
                            words(check, ChatInk.dim)
                        }
                    }
                }
            }
            // The report's own words, whole.
            if raw {
                rawText
            } else if let prose {
                prose
            } else {
                formatted(bubble.text)
            }
        }
    }

    private func tint(_ verdict: String) -> Color {
        verdict == "SHIP" || verdict == "merged" ? ChatInk.accent : ChatInk.needsYou
    }

    // MARK: hand-off and milestone

    private var titled: some View {
        let handoff = shape.kind == .handoff
        let kind = handoff ? "handoff" : "milestone"
        let fold = bubble.fold ?? CommChat.Fold(kind: handoff ? .handoff : .milestone, changes: 0)
        let line = CommChat.named(CommChat.titledLine(fold, title: shape.title),
                                  names: bubble.names, titles: titles)
        return VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                ChatPhoneButton(action: toggleOpen) {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Image(systemName: open ? "chevron.down" : "chevron.right")
                            .accessibilityHidden(true)
                            .font(Theme.Text.micro.mono())
                        Text(line + (bubble.ts > 0 ? " \u{00B7} " + CommChat.clock(bubble.ts) : ""))
                            .font(Theme.Text.micro.mono())
                            .multilineTextAlignment(.leading)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 0)
                    }
                    .foregroundStyle(ChatInk.subtle)
                }
                .accessibilityLabel("\(line), from Dark Army, \(open ? "open" : "folded")")
                rawButton(kind)
            }
            if raw {
                rawText
            } else if open {
                ChatPhoneFrame {
                    if handoff { handoffBody } else { milestoneBody }
                }
            }
        }
    }

    @ViewBuilder
    private var handoffBody: some View {
        words("Chief Agent to \(speaker), on your behalf", ChatInk.dim)
        if shape.tasks.isEmpty {
            formatted(shape.body)
        } else {
            ForEach(Array(shape.tasks.enumerated()), id: \.offset) { index, task in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text("\(index + 1).")
                        .font(Theme.Text.meta.mono())
                        .foregroundStyle(ChatInk.dim)
                    formatted(task)
                }
            }
        }
        if !shape.rules.isEmpty {
            ChatPhoneButton { rulesOpen.toggle() } label: {
                ChatPhoneTag(word: CommChat.rulesWord, tint: ChatInk.dim)
            }
            if rulesOpen { words(shape.rules, ChatInk.dim) }
        }
    }

    @ViewBuilder
    private var milestoneBody: some View {
        let step = CommChat.milestoneStep(shape.step)
        if !step.isEmpty { words(step) }
        if !shape.ask.isEmpty { formatted(shape.ask) }
        cardChip(shape.title, id: shape.cardId, kind: "milestone")
    }
}

// MARK: the question box

/// The press records an open question is read against, and the Mac's time on
/// the picture that lists it (`ChiefQueueSend`).
struct ChatQueueRecords {
    var receipts: [Receipt] = []
    var pictureStamp: Double = 0
    /// Whether an answer would travel the relay, which asks Face ID.
    var away = false
    /// Each listed question's group, by id: a held *Answer all* covers them.
    var groups: [String: String] = [:]

    init() {}

    @MainActor
    init(_ client: PhoneClient) {
        receipts = client.receipts.receipts
        pictureStamp = client.snapshot.generatedAt
        away = client.knowsItIsAway
        groups = Dictionary(client.snapshot.mission.chiefAsks.map { ($0.id, $0.group) },
                            uniquingKeysWith: { first, _ in first })
    }
}

/// The question and its buttons, shared by the question card, a briefing's
/// asking row and the work card. A press is held with Undo, keyed by `key`.
struct ChatPhoneQuestionBox: View {
    let key: String
    /// What the card says when the queue holds no such item.
    let question: String
    let written: [CommChat.ShapeOption]
    /// The briefing line carrying `written` stopped short.
    var cut = false
    let entry: CommChat.QueueEntry?
    /// Said under the plain options when there is no button to draw.
    let note: String
    /// The card kind a press is counted under.
    let kind: String
    let records: ChatQueueRecords
    let live: @MainActor () -> [String]
    let answer: @MainActor (String, Int) -> String
    /// The words with their codes as names.
    var linked: (String) -> AttributedString = { AttributedString($0) }
    @ObservedObject private var holds = ChatAnswerHold.shared

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(linked(entry?.question ?? question))
                .font(Theme.Text.body.prose())
                .foregroundStyle(ChatInk.text)
                .fixedSize(horizontal: false, vertical: true)
            switch holds.state(key) {
            case .held(let pick):
                words("Answering: \(pick.label)", ChatInk.accent)
                ChatPhoneButton {
                    holds.undo(key)
                    PhoneAnalytics.shared.chatCardAction(kind: kind, action: "undo")
                } label: {
                    Text("Undo")
                        .font(Theme.Text.meta.mono(.semibold))
                        .foregroundStyle(ChatInk.attention)
                        .frame(minWidth: 44)
                }
            case .sending(let pick), .sent(let pick):
                if let reason = unlanded(key, entry) {
                    options
                    words(reason, ChatInk.attention)
                } else {
                    words(ChiefQueueSend.heldAnswerWords(pick.label, state: queueState(entry)),
                          ChatInk.faint)
                }
            case .refused(let refusal):
                options
                // A press still going out, or since confirmed, is no refusal.
                if ChiefQueueSend.showsHeldRefusal(
                    itemId: entry?.id, receipts: records.receipts,
                    pictureStamp: records.pictureStamp) {
                    words(refusal, ChatInk.attention)
                }
            case nil:
                options
            }
        }
        // An answered card greys out and keeps the pick.
        .opacity(answered && unlanded(key, entry) == nil ? 0.6 : 1)
    }

    /// Why a sent answer has to be given again: the Mac still lists the
    /// question and its record failed. Nil while the tick stands.
    private func unlanded(_ key: String, _ entry: CommChat.QueueEntry?) -> String? {
        guard case .sent = holds.state(key),
              case .failed(let reason, _) = queueState(entry) else { return nil }
        return reason
    }

    /// The record of an answer to this question, the queue's own reading.
    private func queueState(_ entry: CommChat.QueueEntry?) -> ChiefQueueSend.State {
        guard let entry else { return .idle }
        return ChiefQueueSend.state(itemId: entry.id, receipts: records.receipts,
                                    pictureStamp: records.pictureStamp)
    }

    private var answered: Bool {
        switch holds.state(key) {
        case .sending, .sent: return true
        default: return false
        }
    }

    private func words(_ text: String, _ color: Color) -> some View {
        Text(linked(text))
            .font(Theme.Text.meta.prose())
            .foregroundStyle(color)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private var options: some View {
        if let entry {
            let record = queueState(entry)
            ForEach(Array(entry.options.enumerated()), id: \.offset) { index, option in
                optionButton(entry, index: index, option: option)
                    .disabled(record.isSending)
                    .opacity(record.isSending ? 0.6 : 1)
            }
            if case .sending(let word, _) = record { words(word, ChatInk.faint) }
            words(CommChat.otherAnswersLine, ChatInk.faint)
        } else {
            ForEach(Array(written.enumerated()), id: \.offset) { index, option in
                VStack(alignment: .leading, spacing: 1) {
                    words("\(index + 1). \(option.label)", ChatInk.dim)
                        .fontWeight(.semibold)
                    if !option.detail.isEmpty {
                        words(option.detail, ChatInk.dim)
                    }
                }
            }
            if cut { words(CommChat.optionsCutLine, ChatInk.faint) }
            words(note, ChatInk.faint)
        }
    }

    private func optionButton(_ entry: CommChat.QueueEntry, index: Int,
                              option: CommChat.ShapeOption) -> some View {
        let first = index == 0
        let label = first ? CommChat.optionLabel(option.label) : option.label
        let detail = first ? CommChat.optionLabel(option.detail) : option.detail
        let kind = self.kind
        return ChatPhoneButton {
            // The Questions page holds this one: it is not answered twice.
            guard !ChiefQueueSend.inPlay(id: entry.id, groupKey: records.groups[entry.id] ?? "",
                                         held: LookPresses.shared.current?.id,
                                         receipts: records.receipts,
                                         pictureStamp: records.pictureStamp)
            else { return }
            if unlanded(key, entry) != nil { holds.reopen(key) }
            Task { @MainActor in
                // Face ID at the tap, before the hold; declined holds nothing.
                if records.away, !(await RemoteAuth.shared.authorize()) { return }
                holds.press(
                    key, itemId: entry.id, option: index + 1, label: option.label,
                    live: live, send: answer,
                    sent: { PhoneAnalytics.shared.chatCardAction(kind: kind, action: "option") })
            }
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text("\(index + 1)").font(Theme.Text.meta.mono(.semibold))
                    Text(label)
                        .font(Theme.Text.body.prose())
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 0)
                }
                if !detail.isEmpty {
                    Text(detail)
                        .font(Theme.Text.meta.prose())
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                        .opacity(0.8)
                }
                if first {
                    Text(CommChat.recommendedMark).font(Theme.Text.micro.mono(.semibold))
                }
            }
            .foregroundStyle(first ? ChatInk.accentInk : ChatInk.text)
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 10).fill(first ? ChatInk.accent : Color.clear))
            .overlay(RoundedRectangle(cornerRadius: 10)
                .stroke(first ? ChatInk.accent : ChatInk.control, lineWidth: 1))
        }
        .accessibilityLabel("Answer \(index + 1): \(label)\(first ? ", recommended" : "")\(detail.isEmpty ? "" : ". \(detail)")")
    }
}

extension PhoneClient {
    /// The queue's own answer, written down at once ("" once it is). The
    /// queue's own scope: one question, one subject.
    func answerFromChat(id: String, option: Int) -> String {
        let result = enqueueHeld(action: PhoneActions.chiefQueueAnswer,
                                 fields: ["id": id, "option": String(option)],
                                 scope: ReceiptLedger.queueScope(id))
        return result.ok ? "" : result.detail
    }
}
