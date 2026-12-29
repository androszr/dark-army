import AppKit
import SwiftUI

/// The chat cards (`docs/comm-composer.md`, *Chat cards*): a turn whose page
/// carries a `shape` is drawn as a card, every word of it read by the daemon
/// (`chat_cards.py`). A question's buttons are the question queue's own
/// options and a press is the queue's own answer (`chiefQueueAnswer`); no
/// card has another way to answer, and no chip merges, pushes or starts
/// anything. **Raw** on every card shows the words the agent received.

// MARK: the hold

/// A pressed option waits `CommChat.answerHold` seconds with Undo before it is
/// sent. One shared object, not view state: hiding the panel or changing tabs
/// cancels nothing; quitting within the wait sends nothing and the question
/// stays in the queue.
@MainActor
final class ChatAnswerHold: ObservableObject {
    static let shared = ChatAnswerHold()

    @Published private(set) var hold = CommChat.AnswerHold()
    private let delay: Double
    private var seq: [String: Int] = [:]

    init(delay: Double = CommChat.answerHold) { self.delay = delay }

    func state(_ key: String) -> CommChat.AnswerHold.State? { hold.states[key] }

    /// `live` is the queue's ids when the wait ends; `send` answers one and
    /// returns the refusal's words, "" when it landed.
    func press(_ key: String, itemId: String, option: Int, label: String,
               live: @escaping @MainActor () -> [String],
               send: @escaping @MainActor (String, Int) async -> String,
               sent: @escaping @MainActor () -> Void = {}) {
        guard hold.press(key, itemId: itemId, option: option, label: label,
                         now: Date().timeIntervalSince1970) else { return }
        let mine = (seq[key] ?? 0) + 1
        seq[key] = mine
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: UInt64(self.delay * 1_000_000_000))
            guard self.seq[key] == mine,
                  let pick = self.hold.release(key, now: Date().timeIntervalSince1970,
                                               live: live(), force: true) else { return }
            sent()
            let refusal = await send(pick.itemId, pick.option)
            self.hold.settle(key, refusal: refusal)
        }
    }

    func undo(_ key: String) {
        seq[key] = (seq[key] ?? 0) + 1
        hold.undo(key)
    }
}

// MARK: what a card needs from its pane

struct ChatCardEnv {
    /// The queue items a card may answer. The work card is the queue as it
    /// is now, so a later question in the chat takes nothing from it.
    static func entries(for shape: CommChat.Shape, all: [CommChat.QueueEntry],
                        after id: Int, in bubbles: [CommChat.Bubble]) -> [CommChat.QueueEntry] {
        shape.kind == .work ? all : CommChat.openEntries(all, after: id, in: bubbles)
    }

    let session: String
    /// The name of the tab the chat belongs to, for a hand-off's header.
    let speaker: String
    let entries: [CommChat.QueueEntry]
    let selection: CommTranscriptSelection
    let openCard: (String) -> Void
    let live: @MainActor () -> [String]
    let answer: @MainActor (String, Int) async -> String
    /// What the turn's codes stand for, the panel's own titles and each
    /// card's column, for the names in the card and its buttons.
    var names: [CommChat.NameRef] = []
    var titles: [String: String] = [:]
    var columns: [String: String] = [:]

    func linked(_ text: String) -> AttributedString {
        CommChat.linked(text, names: names, titles: titles)
    }

    var naming: MarkdownNaming {
        let names = self.names, titles = self.titles
        return MarkdownNaming(key: CommChat.namingKey(names, titles: titles)) {
            CommChat.named($0, names: names, titles: titles)
        }
    }

    func buttonTitle(_ card: CommChat.ShapeCard) -> String {
        let own = CommChat.plainName(titles[card.id] ?? "")
        return own.isEmpty ? CommChat.plainName(card.title) : own
    }

    /// The work card's live reading and what its presses need
    /// (`WorkInHandCard.swift`).
    var work: WorkInHandReading? = nil
    var newestWork: Int? = nil
    var linkDown = false
    var visible = false
    var openSession: (String) -> Void = { _ in }
    var openBoard: () -> Void = {}
    /// The questions the Chief Agent still has, filtered like `entries`.
    var held: [CommChat.QueueEntry] = []

    static func heldEntries(_ held: [ChiefHeld.Waiting]) -> [CommChat.QueueEntry] {
        held.map {
            CommChat.QueueEntry(id: $0.id, who: $0.who, question: $0.question, options: [])
        }
    }

    static func entries(_ asks: [ChiefAsk]) -> [CommChat.QueueEntry] {
        asks.map { ask in
            CommChat.QueueEntry(
                id: ask.id, who: ask.who, question: ask.question,
                options: ask.options.map { CommChat.ShapeOption(label: $0.label, detail: $0.detail) },
                parts: ask.questions.count)
        }
    }
}

@MainActor
func trackCard(_ kind: String, _ action: String) {
    PanelAnalytics.track("comm_card_action",
                         ["surface": "mac", "kind": kind, "action": action])
}

// MARK: the one button

/// Every press on a card, and the card's one pointing hand.
struct ChatCardButton<Label: View>: View {
    let action: () -> Void
    @ViewBuilder let label: () -> Label

    var body: some View {
        Button(action: action) { label().contentShape(Rectangle()) }
            .buttonStyle(.plain)
            .clickable()
    }
}

// MARK: small parts

struct ChatCardFrame<Content: View>: View {
    var urgent = false
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) { content() }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 10, style: .continuous)
                .fill(Theme.raised.opacity(0.55)))
            .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous)
                .stroke(urgent ? Theme.needsYou.opacity(0.7) : Theme.line, lineWidth: 1))
    }
}

private struct ChatFace: View {
    let lead: String

    var body: some View {
        let slug = Cast.leadFaces.contains(lead.lowercased())
            ? lead.lowercased() : Cast.character(forNickname: lead)
        HStack(spacing: 5) {
            if let image = Cast.portrait(slug) {
                Image(nsImage: image)
                    .resizable()
                    .interpolation(.high)
                    .scaledToFill()
                    .frame(width: 18, height: 18)
                    .clipShape(Circle())
            }
            Text(lead)
                .font(Theme.prose(12, weight: .semibold))
                .foregroundStyle(Theme.text)
        }
    }
}

/// Every card a row or a report names, one button under another.
private struct ChatCardList: View {
    let cards: [CommChat.ShapeCard]
    let kind: String
    let env: ChatCardEnv

    var body: some View {
        if !cards.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                ForEach(Array(cards.enumerated()), id: \.offset) { _, card in
                    ChatCardChip(title: env.buttonTitle(card), kind: kind,
                                 cardId: card.id, env: env)
                }
            }
        }
    }
}

private struct ChatCardChip: View {
    let title: String
    let kind: String
    let cardId: String
    let env: ChatCardEnv

    var body: some View {
        ChatCardButton {
            if env.columns[cardId] != nil { trackCard(kind, "open_card") }
            env.openCard(cardId)
        } label: {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(title)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.dim)
                    .lineLimit(2)
                    .truncationMode(.tail)
                    .multilineTextAlignment(.leading)
                let state = CommChat.cardState(env.columns[cardId] ?? "")
                if !state.isEmpty {
                    Text(state).font(Theme.mono(9)).foregroundStyle(Theme.faint)
                }
            }
                .padding(.horizontal, 6)
                .padding(.vertical, 2)
                .overlay(RoundedRectangle(cornerRadius: 6).stroke(Theme.line, lineWidth: 1))
        }
        .accessibilityLabel("Open card \(title)\(CommChat.cardState(env.columns[cardId] ?? "").isEmpty ? "" : ", " + CommChat.cardState(env.columns[cardId] ?? ""))")
    }
}

private struct ChatTag: View {
    let word: String
    var tint = Theme.needsYou

    var body: some View {
        Text(word)
            .font(Theme.mono(9, weight: .bold))
            .foregroundStyle(tint)
            .padding(.horizontal, 7)
            .padding(.vertical, 2)
            .overlay(Capsule().stroke(tint.opacity(0.7), lineWidth: 1))
    }
}

private struct ChatCommitChip: View {
    let commit: CommChat.ShapeCommit
    let kind: String
    var name = ""

    var body: some View {
        let local = commit.state == "local"
        let word = CommChat.commitState(commit.state)
        ChatCardButton {
            trackCard(kind, "copy_hash")
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(commit.hash, forType: .string)
        } label: {
            HStack(alignment: .firstTextBaseline, spacing: 5) {
                if name.isEmpty {
                    Text(commit.hash).font(Theme.mono(11))
                } else {
                    Text(CommChat.clippedName(name))
                        .font(Theme.mono(11))
                        .lineLimit(2)
                        .multilineTextAlignment(.leading)
                    Text(commit.hash).font(Theme.mono(8)).foregroundStyle(Theme.faint)
                }
                if !word.isEmpty {
                    Text(word).font(Theme.mono(9)).foregroundStyle(Theme.dim)
                }
            }
            .foregroundStyle(commit.state == "merged" ? Theme.accent : Theme.text)
            .padding(.horizontal, 7)
            .padding(.vertical, 3)
            .overlay(RoundedRectangle(cornerRadius: 6)
                .stroke(commit.state == "merged" ? Theme.accent : Theme.control,
                        style: StrokeStyle(lineWidth: 1, dash: local ? [3, 2] : [])))
        }
        .accessibilityLabel("Copy commit \(name.isEmpty ? "" : name + ", ")\(commit.hash)\(word.isEmpty ? "" : ", \(word)")")
    }
}

/// The verbatim words, in the view the fold row draws them.
private struct ChatRawText: View {
    let text: String
    let messageId: Int
    let selection: CommTranscriptSelection

    var body: some View {
        ChatProseView(source: text, base: 12, plain: true,
                      messageId: messageId, selection: selection)
            .equatable()
            .foregroundStyle(Theme.dim)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}

private struct ChatRawButton: View {
    let kind: String
    @Binding var raw: Bool

    var body: some View {
        ChatCardButton {
            raw.toggle()
            if raw { trackCard(kind, "raw") }
        } label: {
            Text(CommChat.rawWord)
                .font(Theme.mono(10))
                .foregroundStyle(raw ? Theme.accent : Theme.faint)
        }
        .accessibilityLabel(raw ? "Hide the raw words" : "Show the raw words")
    }
}

// MARK: the question

/// The question and its buttons, shared by the question card and a briefing's
/// asking row. The buttons drawn are the queue item's options.
struct ChatQuestionBox: View {
    let key: String
    /// What the card says when the queue holds no such item.
    let question: String
    let written: [CommChat.ShapeOption]
    /// The briefing line carrying `written` stopped short.
    var cut = false
    let entry: CommChat.QueueEntry?
    /// Said under the plain options when there is no button to draw.
    let note: String
    let kind: String
    let env: ChatCardEnv
    @ObservedObject private var holds = ChatAnswerHold.shared

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(env.linked(entry?.question ?? question))
                .font(Theme.prose(13, weight: .semibold))
                .foregroundStyle(Theme.text)
                .fixedSize(horizontal: false, vertical: true)
            switch holds.state(key) {
            case .held(let pick):
                HStack(spacing: 10) {
                    Text("Answering: \(pick.label)")
                        .font(Theme.prose(12))
                        .foregroundStyle(Theme.accent)
                        .fixedSize(horizontal: false, vertical: true)
                    ChatCardButton {
                        holds.undo(key)
                        trackCard(kind, "undo")
                    } label: {
                        Text("Undo")
                            .font(Theme.mono(11, weight: .semibold))
                            .foregroundStyle(Theme.attention)
                    }
                }
            case .sending(let pick), .sent(let pick):
                Text("\u{2713} \(pick.label)")
                    .font(Theme.prose(12))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            case .refused(let words):
                buttons
                Text(words)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.attention)
                    .fixedSize(horizontal: false, vertical: true)
            case nil:
                buttons
            }
        }
        // An answered card greys out and keeps the pick.
        .opacity(answered ? 0.6 : 1)
    }

    private var answered: Bool {
        switch holds.state(key) {
        case .sending, .sent: return true
        default: return false
        }
    }

    @ViewBuilder
    private var buttons: some View {
        if let entry {
            ForEach(Array(entry.options.enumerated()), id: \.offset) { index, option in
                optionButton(entry, index: index, option: option)
            }
            Text(CommChat.otherAnswersLine)
                .font(Theme.mono(10))
                .foregroundStyle(Theme.faint)
        } else {
            ForEach(Array(written.enumerated()), id: \.offset) { index, option in
                VStack(alignment: .leading, spacing: 1) {
                    Text(env.linked("\(index + 1). \(option.label)"))
                        .font(Theme.prose(12, weight: .semibold))
                    if !option.detail.isEmpty {
                        Text(env.linked(option.detail)).font(Theme.prose(11))
                    }
                }
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
            }
            if cut {
                Text(CommChat.optionsCutLine)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Text(note)
                .font(Theme.mono(10))
                .foregroundStyle(Theme.faint)
        }
    }

    private func optionButton(_ entry: CommChat.QueueEntry, index: Int,
                              option: CommChat.ShapeOption) -> some View {
        let first = index == 0
        let label = first ? CommChat.optionLabel(option.label) : option.label
        let detail = first ? CommChat.optionLabel(option.detail) : option.detail
        return ChatCardButton {
            let kind = self.kind
            holds.press(key, itemId: entry.id, option: index + 1, label: option.label,
                        live: env.live, send: env.answer,
                        sent: { trackCard(kind, "option") })
        } label: {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("\(index + 1)").font(Theme.mono(11, weight: .bold))
                VStack(alignment: .leading, spacing: 2) {
                    Text(label).font(Theme.prose(12, weight: .semibold))
                    if !detail.isEmpty {
                        Text(detail).font(Theme.prose(11)).opacity(0.8)
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
                if first {
                    Text(CommChat.recommendedMark).font(Theme.mono(9, weight: .bold))
                }
            }
            .foregroundStyle(first ? Theme.accentInk : Theme.text)
            .padding(.horizontal, 10)
            .padding(.vertical, 7)
            .background(RoundedRectangle(cornerRadius: 8).fill(first ? Theme.accent : Color.clear))
            .overlay(RoundedRectangle(cornerRadius: 8)
                .stroke(first ? Theme.accent : Theme.control, lineWidth: 1))
        }
        .accessibilityLabel("Answer \(index + 1): \(label)\(first ? ", recommended" : "")\(detail.isEmpty ? "" : ". \(detail)")")
    }
}

// MARK: the card

struct ChatCardView: View {
    let bubble: CommChat.Bubble
    let shape: CommChat.Shape
    let env: ChatCardEnv
    /// A hand-off's or milestone's row, held by the pane with the fold rows.
    var open = false
    var toggleOpen: () -> Void = {}
    /// A report's own words as the chat draws every reply, below its card.
    var prose: AnyView? = nil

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
        .tint(Theme.accent)
        .environment(\.markdownNaming, env.naming)
        .environment(\.openURL, OpenURLAction { url in
            guard let id = CommChat.linkedCard(url) else { return .systemAction }
            if env.columns[id] != nil { trackCard(kindWord, "open_name") }
            env.openCard(id)
            return .handled
        })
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

    // MARK: work

    /// The reply's own line, then the card. Only the chat's newest one takes
    /// the live reading; an older one folds.
    private var work: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !shape.above.isEmpty { prose(shape.above) }
            WorkInHandCard(env: env, counts: shape.counts,
                           newest: env.newestWork.map { $0 == bubble.id } ?? true,
                           turnAt: bubble.ts)
        }
    }

    private var rawText: some View {
        ChatRawText(text: bubble.text, messageId: bubble.id, selection: env.selection)
    }

    private func prose(_ text: String) -> some View {
        MarkdownText(source: text, base: 13)
            .equatable()
            .foregroundStyle(Theme.text)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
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
        let words = "\(CommChat.briefingTitle) \(CommChat.clock(bubble.ts)) \u{00B7} \(line)"
        return VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                ChatCardButton { updatesOpen.toggle() } label: {
                    HStack(spacing: 5) {
                        Image(systemName: updatesOpen ? "chevron.down" : "chevron.right")
                            .font(Theme.mono(9, weight: .semibold))
                        Text(words)
                            .font(Theme.mono(11))
                            .lineLimit(1)
                            .truncationMode(.tail)
                        Spacer(minLength: 0)
                    }
                    .foregroundStyle(Theme.faint)
                }
                .accessibilityLabel("\(words), \(updatesOpen ? "open" : "folded")")
                ChatRawButton(kind: "briefing", raw: $raw)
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
        return ChatCardFrame(urgent: true) {
            HStack(spacing: 8) {
                Text(CommChat.briefingTitle)
                    .font(Theme.prose(12, weight: .semibold))
                    .foregroundStyle(Theme.text)
                Text(CommChat.clock(bubble.ts))
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                Spacer(minLength: 0)
                if !header.needs.isEmpty { ChatTag(word: header.needs) }
                if !header.updates.isEmpty {
                    Text(header.updates).font(Theme.mono(10)).foregroundStyle(Theme.dim)
                }
                ChatRawButton(kind: "briefing", raw: $raw)
            }
            if raw {
                rawText
            } else {
                ForEach(Array(shape.rows.enumerated()), id: \.offset) { index, row in
                    if row.needs { needsRow(row, index: index) }
                }
                quietAsks
                if !line.isEmpty {
                    ChatCardButton { updatesOpen.toggle() } label: {
                        HStack(spacing: 5) {
                            Image(systemName: updatesOpen ? "chevron.down" : "chevron.right")
                                .font(Theme.mono(9, weight: .semibold))
                            Text(line).font(Theme.mono(11))
                        }
                        .foregroundStyle(Theme.faint)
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
        CommChat.quietAsk(row, among: env.entries, held: env.held)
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
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                Text(env.linked(row.text))
                    .font(Theme.prose(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            ChatCardList(cards: CommChat.cardButtons(row.cards, cardId: row.cardId,
                                                     cardTitle: row.cardTitle),
                         kind: "briefing", env: env)
        }
    }

    @ViewBuilder
    private func needsRow(_ row: CommChat.ShapeRow, index: Int) -> some View {
        let kind = row.mark == "\u{21A9}" ? "answer" : "briefing"
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                Image(systemName: CommChat.markSymbol(row.mark))
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(row.needs ? Theme.needsYou : Theme.dim)
                if !row.lead.isEmpty { ChatFace(lead: row.lead) }
                Spacer(minLength: 0)
                let tag = row.needs ? CommChat.markTag(row.mark) : ""
                if !tag.isEmpty { ChatTag(word: tag) }
            }
            ChatCardList(cards: CommChat.cardButtons(row.cards, cardId: row.cardId,
                                                     cardTitle: row.cardTitle),
                         kind: kind, env: env)
            if row.mark == "\u{2753}" && !row.who.isEmpty {
                if !row.about.isEmpty {
                    Text(env.linked(row.about))
                        .font(Theme.prose(11))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                ChatQuestionBox(
                    key: "\(env.session)|\(bubble.id)|\(index)", question: row.ask,
                    written: row.options, cut: row.optionsCut,
                    entry: CommChat.queueMatch(question: row.ask, who: row.who,
                                               prefix: true, among: env.entries),
                    note: CommChat.unmatchedLine(question: row.ask, who: row.who,
                                                 prefix: true, among: env.entries,
                                                 held: env.held),
                    kind: "question", env: env)
            } else if row.mark == "\u{21A9}" && !row.who.isEmpty {
                answer(row, index: index)
            } else {
                Text(env.linked(row.text))
                    .font(Theme.prose(12))
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.vertical, 4)
    }

    @ViewBuilder
    private func answer(_ row: CommChat.ShapeRow, index: Int) -> some View {
        let whole = row.full.isEmpty ? row.quote : row.full
        let cut = CommChat.preview(whole)
        let all = shownAll.contains(index)
        prose(all ? whole : (cut ?? whole))
        if cut != nil {
            ChatCardButton {
                if all {
                    shownAll.remove(index)
                } else {
                    shownAll.insert(index)
                    trackCard("answer", "show_all")
                }
            } label: {
                Text(all ? CommChat.showLessWord : CommChat.showAllWord)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.accent)
            }
        }
        if !row.commits.isEmpty { commitList(row.commits, kind: "answer") }
    }

    private func chips(_ commits: [CommChat.ShapeCommit], kind: String) -> some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 130), alignment: .leading)],
                  alignment: .leading, spacing: 6) {
            ForEach(Array(commits.enumerated()), id: \.offset) { _, commit in
                ChatCommitChip(commit: commit, kind: kind)
            }
        }
    }

    private func commitName(_ commit: CommChat.ShapeCommit) -> String {
        CommChat.commitName(commit.hash, names: env.names, titles: env.titles)
    }

    /// Commits that have a name stand one under another; bare codes in a grid.
    @ViewBuilder
    private func commitList(_ commits: [CommChat.ShapeCommit], kind: String) -> some View {
        let named = commits.filter { !commitName($0).isEmpty }
        let bare = commits.filter { commitName($0).isEmpty }
        VStack(alignment: .leading, spacing: 4) {
            ForEach(Array(named.enumerated()), id: \.offset) { _, commit in
                ChatCommitChip(commit: commit, kind: kind, name: commitName(commit))
            }
            if !bare.isEmpty { chips(bare, kind: kind) }
        }
    }

    // MARK: question

    private var question: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !raw, !shape.above.isEmpty {
                ChatProseView(source: shape.above, base: 13, messageId: bubble.id,
                              selection: env.selection, onCopyCode: {
                    PanelAnalytics.track("comm_copy_pressed", ["surface": "mac", "what": "code"])
                }, names: env.names, titles: env.titles,
                   onOpenCard: {
                              if env.columns[$0] != nil { trackCard("question", "open_name") }
                              env.openCard($0)
                          })
                    .equatable()
                    .foregroundStyle(Theme.text)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            ChatCardFrame(urgent: true) {
                HStack(spacing: 8) {
                    Image(systemName: "questionmark.circle")
                        .font(Theme.mono(11, weight: .semibold))
                        .foregroundStyle(Theme.needsYou)
                    Text("\(env.speaker) asks")
                        .font(Theme.prose(12, weight: .semibold))
                        .foregroundStyle(Theme.text)
                    Spacer(minLength: 0)
                    ChatRawButton(kind: "question", raw: $raw)
                }
                if raw {
                    rawText
                } else {
                    if !shape.about.isEmpty {
                        Text(env.linked(shape.about))
                            .font(Theme.prose(11))
                            .foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    ChatQuestionBox(
                        key: "\(env.session)|\(bubble.id)", question: shape.question,
                        written: shape.options,
                        entry: CommChat.queueMatch(question: shape.question, who: shape.who,
                                                   prefix: false, among: env.entries),
                        note: CommChat.unmatchedLine(question: shape.question, who: shape.who,
                                                     prefix: false, among: env.entries,
                                                     held: env.held),
                        kind: "question", env: env)
                }
            }
        }
    }

    // MARK: report

    private var report: some View {
        VStack(alignment: .leading, spacing: 8) {
            ChatCardFrame {
                HStack(spacing: 8) {
                    Text("\(env.speaker) reports")
                        .font(Theme.prose(12, weight: .semibold))
                        .foregroundStyle(Theme.text)
                    ForEach(shape.verdicts, id: \.self) { verdict in
                        ChatTag(word: verdict.uppercased(),
                                tint: verdict == "SHIP" || verdict == "merged"
                                    ? Theme.accent : Theme.needsYou)
                    }
                    Spacer(minLength: 0)
                    ChatRawButton(kind: "report", raw: $raw)
                }
                if !raw {
                    ForEach(Array(shape.commits.filter { !$0.title.isEmpty }.enumerated()),
                            id: \.offset) { _, commit in
                        HStack(spacing: 8) {
                            Text(env.linked(commit.title))
                                .font(Theme.prose(12))
                                .foregroundStyle(Theme.text)
                                .fixedSize(horizontal: false, vertical: true)
                            Spacer(minLength: 0)
                            if !commit.verdict.isEmpty {
                                ChatTag(word: commit.verdict.uppercased(),
                                        tint: commit.verdict == "SHIP" ? Theme.accent : Theme.needsYou)
                            }
                            ChatCommitChip(commit: commit, kind: "report",
                                           name: commitName(commit))
                        }
                    }
                    let bare = shape.commits.filter { $0.title.isEmpty }
                    if !bare.isEmpty { commitList(bare, kind: "report") }
                    ChatCardList(cards: shape.cards, kind: "report", env: env)
                    ForEach(Array(shape.checks.enumerated()), id: \.offset) { _, check in
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            Image(systemName: "checkmark")
                                .font(Theme.mono(9, weight: .bold))
                                .foregroundStyle(Theme.accent)
                            Text(env.linked(check))
                                .font(Theme.prose(11))
                                .foregroundStyle(Theme.dim)
                                .fixedSize(horizontal: false, vertical: true)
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
                ChatProseView(source: bubble.text, base: 13, messageId: bubble.id,
                              selection: env.selection, names: env.names, titles: env.titles,
                              onOpenCard: {
                                  if env.columns[$0] != nil { trackCard("report", "open_name") }
                                  env.openCard($0)
                              })
                    .equatable()
                    .foregroundStyle(Theme.text)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    // MARK: hand-off and milestone

    private var titled: some View {
        let handoff = shape.kind == .handoff
        let kind = handoff ? "handoff" : "milestone"
        let fold = bubble.fold ?? CommChat.Fold(kind: handoff ? .handoff : .milestone, changes: 0)
        let line = CommChat.named(CommChat.titledLine(fold, title: shape.title),
                                  names: env.names, titles: env.titles)
        return VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                ChatCardButton(action: toggleOpen) {
                    HStack(spacing: 5) {
                        Image(systemName: open ? "chevron.down" : "chevron.right")
                            .font(Theme.mono(9, weight: .semibold))
                        Text(line)
                            .font(Theme.mono(11))
                            .lineLimit(1)
                            .truncationMode(.tail)
                        Text(CommChat.clock(bubble.ts)).font(Theme.mono(10))
                        Spacer(minLength: 0)
                    }
                    .foregroundStyle(Theme.faint)
                }
                .accessibilityLabel("\(line), from Dark Army, \(open ? "open" : "folded")")
                ChatRawButton(kind: kind, raw: $raw)
            }
            if raw {
                rawText
            } else if open {
                ChatCardFrame {
                    if handoff { handoffBody } else { milestoneBody }
                }
            }
        }
    }

    @ViewBuilder
    private var handoffBody: some View {
        Text("Chief Agent to \(env.speaker), on your behalf")
            .font(Theme.prose(11))
            .foregroundStyle(Theme.dim)
        if shape.tasks.isEmpty {
            prose(shape.body)
        } else {
            ForEach(Array(shape.tasks.enumerated()), id: \.offset) { index, task in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text("\(index + 1).").font(Theme.mono(11)).foregroundStyle(Theme.dim)
                    prose(task)
                }
            }
        }
        if !shape.rules.isEmpty {
            ChatCardButton { rulesOpen.toggle() } label: {
                ChatTag(word: CommChat.rulesWord, tint: Theme.dim)
            }
            if rulesOpen {
                Text(env.linked(shape.rules))
                    .font(Theme.prose(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    @ViewBuilder
    private var milestoneBody: some View {
        let step = CommChat.milestoneStep(shape.step)
        if !step.isEmpty {
            Text(step).font(Theme.prose(12, weight: .semibold)).foregroundStyle(Theme.text)
        }
        if !shape.ask.isEmpty { prose(shape.ask) }
        if !shape.cardId.isEmpty {
            ChatCardChip(title: shape.title, kind: "milestone", cardId: shape.cardId, env: env)
        }
    }
}
