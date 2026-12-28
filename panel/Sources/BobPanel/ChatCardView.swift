import AppKit
import SwiftUI

/// The chat cards (`docs/comm-composer.md`, *Chat cards*): a turn whose page
/// carries a `shape` is drawn as a card, every word of it read by the daemon
/// (`chat_cards.py`). A question in the queue is drawn by the one question
/// view and answered by its one press (`AskPresses`): no card has another way
/// to answer. A report on one card offers that card's own Review & merge
/// (`ChatMerge`); no chip pushes or starts anything. `{}` on every card shows
/// the words the agent received.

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
    /// The queue item as it is now, for the question view.
    let ask: @MainActor (String) -> Ask?
    /// What the turn's codes stand for, the panel's own titles and each
    /// card's column, for the names in the card and its buttons.
    var names: [CommChat.NameRef] = []
    var titles: [String: String] = [:]
    var columns: [String: String] = [:]

    func linked(_ text: String) -> AttributedString {
        CommChat.linked(text, names: names, titles: titles)
    }

    /// Every card the words name, once each.
    func cardsNamed(in text: String) -> [CommChat.ShapeCard] {
        var out: [CommChat.ShapeCard] = []
        for id in linked(text).runs.compactMap({ $0.link.flatMap(CommChat.linkedCard) })
        where !out.contains(where: { $0.id == id }) {
            out.append(CommChat.ShapeCard(id: id, title: titles[id] ?? ""))
        }
        return out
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
        LookCard(needsYou: urgent) {
            VStack(alignment: .leading, spacing: 8) { content() }
        }
    }
}

private struct ChatFace: View {
    let lead: String

    var body: some View {
        let slug = Cast.leadFaces.contains(lead.lowercased())
            ? lead.lowercased() : Cast.character(forNickname: lead)
        HStack(spacing: 6) {
            LookFace(slug: slug, state: .needsYou, size: 20)
                .accessibilityHidden(true)
            Text(lead)
                .lookFont(.body, .semibold)
                .foregroundStyle(Look.text)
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
                    .lookFont(.detail)
                    .foregroundStyle(Look.text)
                    .lineLimit(2)
                    .truncationMode(.tail)
                    .multilineTextAlignment(.leading)
                let state = CommChat.cardState(env.columns[cardId] ?? "")
                if !state.isEmpty {
                    Text(state).lookFont(.fine).foregroundStyle(Look.muted)
                }
            }
                .padding(.horizontal, 9)
                .padding(.vertical, 4)
                .background(RoundedRectangle(cornerRadius: Look.Radius.field, style: .continuous)
                    .fill(Look.raised))
        }
        .accessibilityLabel("Open card \(title)\(CommChat.cardState(env.columns[cardId] ?? "").isEmpty ? "" : ", " + CommChat.cardState(env.columns[cardId] ?? ""))")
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
                        .lookFont(.detail)
                        .lineLimit(2)
                        .multilineTextAlignment(.leading)
                    Text(commit.hash).font(Theme.mono(10)).foregroundStyle(Look.muted)
                }
                if !word.isEmpty {
                    Text(word).lookFont(.fine).foregroundStyle(Look.muted)
                }
            }
            .foregroundStyle(commit.state == "merged" ? Look.accent : Look.text)
            .padding(.horizontal, 8)
            .padding(.vertical, 4)
            .background {
                let shape = RoundedRectangle(cornerRadius: Look.Radius.field, style: .continuous)
                // Not pushed yet: outlined, with nothing filled in.
                if local {
                    shape.strokeBorder(Look.line, style: StrokeStyle(lineWidth: 1, dash: [3, 2]))
                } else {
                    shape.fill(Look.raised)
                }
            }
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
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// The quiet `{}`: under the pointer only, and lit while the words are out.
private struct ChatRawButton: View {
    let shown: Bool
    let raw: Bool
    let toggle: () -> Void

    var body: some View {
        ChatCardButton(action: toggle) {
            Text("{}")
                .font(Theme.mono(11, weight: .semibold))
                .foregroundStyle(raw ? Look.accent : Look.muted)
                .frame(width: 24, height: 20)
        }
        .opacity(shown || raw ? 1 : 0)
        .help(raw ? ChatMenuRow.hideReceived.title : ChatMenuRow.received.title)
        .accessibilityLabel(raw ? ChatMenuRow.hideReceived.title : ChatMenuRow.received.title)
    }
}

// MARK: the question

/// What was answered from a card, for as long as the panel runs: the queue
/// forgets an answered item, and the card still says what was picked.
@MainActor
enum ChatGiven {
    static var words: [String: String] = [:]

    /// The words to keep as an answer moves from `old` to `new`; nil leaves
    /// them. A question open again while it is still queued was not answered.
    static func keep(_ old: AskPresses.State, _ new: AskPresses.State, queued: Bool,
                     had: String?) -> String? {
        if case .held(let words, _) = new { return words }
        if case .refused = new { return "" }
        if new == .open, queued, had != nil { return "" }
        return nil
    }
}

/// **Which queued questions are answerable where**, so that one question has
/// one set of answers on a page. A place lists the ids whose answers it draws
/// and takes the list back when it leaves the screen. Each place lists under
/// a key of its own: a new copy of a view may appear before the old one goes.
@MainActor
final class QuestionPlaces: ObservableObject {
    static let shared = QuestionPlaces()

    enum Place { case queue, work }
    private struct Claim: Equatable {
        var place: Place
        var ids: Set<String>
    }

    @Published private var claims: [UUID: Claim] = [:]

    func claim(_ ids: Set<String>, at place: Place, by owner: UUID) {
        let next = ids.isEmpty ? nil : Claim(place: place, ids: ids)
        if claims[owner] != next { claims[owner] = next }
    }

    func answers(_ id: String, at place: Place) -> Bool {
        claims.values.contains { $0.place == place && $0.ids.contains(id) }
    }
}

private struct ClaimsQuestions: ViewModifier {
    let ids: Set<String>
    let place: QuestionPlaces.Place
    let places: QuestionPlaces
    @State private var owner = UUID()

    func body(content: Content) -> some View {
        content
            .onAppear { places.claim(ids, at: place, by: owner) }
            .onChange(of: ids) { _, now in places.claim(now, at: place, by: owner) }
            .onDisappear { places.claim([], at: place, by: owner) }
    }
}

extension View {
    /// The answers to `ids` are drawn here while this is on screen.
    @MainActor
    func answersQuestions(_ ids: Set<String>, at place: QuestionPlaces.Place,
                          places: QuestionPlaces = .shared) -> some View {
        modifier(ClaimsQuestions(ids: ids, place: place, places: places))
    }
}

/// The question and its answers, shared by the question card, a briefing's
/// asking row and the work card. While the queue holds it, it is the one
/// question view; after that, the words with what was answered.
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
    @ObservedObject private var presses = AskPresses.shared
    @ObservedObject private var places = QuestionPlaces.shared
    @State private var given = ""

    static let answerBelow = "Answer this under Work in hand"

    /// Where the question is answered instead, nil for here: one question has
    /// one set of answers on a page. The queue leads where it draws the
    /// answers (not while it is folded), then the work card's unfolded row,
    /// then the chat's own card.
    static func elsewhere(_ id: String, kind: String, _ places: QuestionPlaces) -> String? {
        if places.answers(id, at: .queue) { return CommChat.answerInQueueLine }
        return kind != "work" && places.answers(id, at: .work) ? answerBelow : nil
    }

    var body: some View {
        let ask = entry.flatMap { env.ask($0.id) }
        let away = ask == nil ? nil : entry.flatMap { Self.elsewhere($0.id, kind: kind, places) }
        VStack(alignment: .leading, spacing: 8) {
            if let ask, away == nil {
                AgentAskView(ask: ask, from: .chat, keyboard: false, ownWords: .hidden)
                    .equatable()
                Text(CommChat.otherAnswersLine)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                Text(env.linked(entry?.question ?? question))
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                if given.isEmpty || away != nil {
                    plain(away ?? note)
                } else {
                    Label(given, systemImage: "checkmark")
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(Look.accent)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .onChange(of: ask.map { presses.state(of: $0) } ?? .open) { old, new in
            moved(old, new, queued: entry.map { env.ask($0.id) != nil } ?? false, here: away == nil)
        }
        .onAppear { given = ChatGiven.words[key] ?? "" }
    }

    private func moved(_ old: AskPresses.State, _ new: AskPresses.State, queued: Bool,
                       here: Bool) {
        if here, new == .sending { trackCard(kind, "option") }
        if here, case .held = old, new == .open, queued { trackCard(kind, "undo") }
        guard let words = ChatGiven.keep(old, new, queued: queued, had: ChatGiven.words[key])
        else { return }
        ChatGiven.words[key] = words.isEmpty ? nil : words
        given = words
    }

    @ViewBuilder
    private func plain(_ note: String) -> some View {
        ForEach(Array(written.enumerated()), id: \.offset) { index, option in
            VStack(alignment: .leading, spacing: 1) {
                Text(env.linked("\(index + 1). \(option.label)"))
                    .lookFont(.body, .semibold)
                if !option.detail.isEmpty {
                    Text(env.linked(option.detail)).lookFont(.detail)
                }
            }
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
        }
        if cut {
            Text(CommChat.optionsCutLine)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
        Text(note)
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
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
    /// The words as received, asked for by `{}` or the message's own menu.
    var raw = false
    var toggleRaw: () -> Void = {}

    @ObservedObject private var places = QuestionPlaces.shared
    @State private var hovering = false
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
        .tint(Look.accent)
        .onHover { hovering = $0 }
        .environment(\.markdownNaming, env.naming)
        .environment(\.openURL, OpenURLAction { url in
            guard let id = CommChat.linkedCard(url) else { return .systemAction }
            if env.columns[id] != nil { trackCard(kindWord, "open_name") }
            env.openCard(id)
            return .handled
        })
    }

    private var kindWord: String { Self.word(shape.kind) }

    static func word(_ kind: CommChat.CardKind) -> String {
        switch kind {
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

    private var rawButton: some View {
        ChatRawButton(shown: hovering, raw: raw, toggle: toggleRaw)
    }

    private var rawText: some View {
        ChatRawText(text: bubble.text, messageId: bubble.id, selection: env.selection)
    }

    private func prose(_ text: String) -> some View {
        MarkdownText(source: text, base: 13)
            .equatable()
            .foregroundStyle(Look.text)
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
                            .lookFont(.fine, .semibold)
                        Text(words)
                            .lookFont(.detail)
                            .lineLimit(1)
                            .truncationMode(.tail)
                        Spacer(minLength: 0)
                    }
                    .foregroundStyle(Look.muted)
                }
                .accessibilityLabel("\(words), \(updatesOpen ? "open" : "folded")")
                rawButton
            }
            if raw {
                rawText
            } else if updatesOpen {
                ForEach(Array(shape.rows.enumerated()), id: \.offset) { _, row in
                    updateRow(row)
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
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.text)
                Text(CommChat.clock(bubble.ts))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                Spacer(minLength: 0)
                if !header.needs.isEmpty { LookTag(words: header.needs, symbol: "hand.raised.fill", tone: .needsYou) }
                if !header.updates.isEmpty {
                    Text(header.updates).lookFont(.detail).foregroundStyle(Look.muted)
                }
                rawButton
            }
            if raw {
                rawText
            } else {
                ForEach(Array(shape.rows.enumerated()), id: \.offset) { index, row in
                    if row.needs { needsRow(row, index: index) }
                }
                if !line.isEmpty {
                    ChatCardButton { updatesOpen.toggle() } label: {
                        HStack(spacing: 5) {
                            Image(systemName: updatesOpen ? "chevron.down" : "chevron.right")
                                .lookFont(.fine, .semibold)
                            Text(line).lookFont(.detail)
                        }
                        .foregroundStyle(Look.muted)
                    }
                    .accessibilityLabel("\(line), \(updatesOpen ? "open" : "folded")")
                    if updatesOpen {
                        ForEach(Array(shape.rows.enumerated()), id: \.offset) { _, row in
                            if !row.needs { updateRow(row) }
                        }
                    }
                }
            }
        }
    }

    private func updateRow(_ row: CommChat.ShapeRow) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Image(systemName: CommChat.markSymbol(row.mark))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                Text(env.linked(row.text))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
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
                    .lookFont(.detail, .semibold)
                    .foregroundStyle(Look.needsYou)
                if !row.lead.isEmpty { ChatFace(lead: row.lead) }
                Spacer(minLength: 0)
                let tag = CommChat.markTag(row.mark)
                if !tag.isEmpty { LookTag(words: tag, tone: .needsYou) }
            }
            ChatCardList(cards: CommChat.cardButtons(row.cards, cardId: row.cardId,
                                                     cardTitle: row.cardTitle),
                         kind: kind, env: env)
            if row.mark == "\u{2753}" && !row.who.isEmpty {
                if !row.about.isEmpty {
                    Text(env.linked(row.about))
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                ChatQuestionBox(
                    key: "\(env.session)|\(bubble.id)|\(index)", question: row.ask,
                    written: row.options, cut: row.optionsCut,
                    entry: CommChat.queueMatch(question: row.ask, who: row.who,
                                               prefix: true, among: env.entries),
                    note: CommChat.unmatchedLine(question: row.ask, who: row.who,
                                                 prefix: true, among: env.entries),
                    kind: "question", env: env)
            } else if row.mark == "\u{21A9}" && !row.who.isEmpty {
                answer(row, index: index)
            } else {
                Text(env.linked(row.text))
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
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
                    .lookFont(.detail)
                    .foregroundStyle(Look.accent)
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
        let entry = CommChat.queueMatch(question: shape.question, who: shape.who,
                                        prefix: false, among: env.entries)
        // The question view names who asks by itself.
        let live = entry.flatMap { entry in
            ChatQuestionBox.elsewhere(entry.id, kind: "question", places) == nil
                ? env.ask(entry.id) : nil
        }
        return VStack(alignment: .leading, spacing: 8) {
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
                    .foregroundStyle(Look.text)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            ChatCardFrame(urgent: live != nil) {
                if raw || live == nil {
                    HStack(spacing: 8) {
                        Text("\(env.speaker) asked")
                            .lookFont(.body, .semibold)
                            .foregroundStyle(Look.text)
                        Spacer(minLength: 0)
                        rawButton
                    }
                }
                if raw {
                    rawText
                } else {
                    if !shape.about.isEmpty {
                        Text(env.linked(shape.about))
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    ChatQuestionBox(
                        key: "\(env.session)|\(bubble.id)", question: shape.question,
                        written: shape.options,
                        entry: entry,
                        note: CommChat.unmatchedLine(question: shape.question, who: shape.who,
                                                     prefix: false, among: env.entries),
                        kind: "question", env: env)
                    .overlay(alignment: .topTrailing) { if live != nil { rawButton } }
                    // The question view draws plain words, so the cards it
                    // names are buttons under it.
                    if live != nil {
                        ChatCardList(cards: env.cardsNamed(in: shape.question),
                                     kind: "question", env: env)
                    }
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
                        .lookFont(.body, .semibold)
                        .foregroundStyle(Look.text)
                    ForEach(shape.verdicts, id: \.self) { verdict in
                        LookTag(words: verdict == "merged" ? "Merged" : verdict,
                                tone: verdict == "SHIP" || verdict == "merged" ? .good : .warning)
                    }
                    Spacer(minLength: 0)
                    rawButton
                }
                if !raw {
                    ForEach(Array(shape.commits.filter { !$0.title.isEmpty }.enumerated()),
                            id: \.offset) { _, commit in
                        HStack(spacing: 8) {
                            Text(env.linked(commit.title))
                                .lookFont(.body)
                                .foregroundStyle(Look.text)
                                .fixedSize(horizontal: false, vertical: true)
                            Spacer(minLength: 0)
                            if !commit.verdict.isEmpty {
                                LookTag(words: commit.verdict,
                                        tone: commit.verdict == "SHIP" ? .good : .warning)
                            }
                            ChatCommitChip(commit: commit, kind: "report",
                                           name: commitName(commit))
                        }
                    }
                    let bare = shape.commits.filter { $0.title.isEmpty }
                    if !bare.isEmpty { commitList(bare, kind: "report") }
                    ChatCardList(cards: shape.cards, kind: "report", env: env)
                    ChatMergeVerb(cards: shape.cards)
                    ForEach(Array(shape.checks.enumerated()), id: \.offset) { _, check in
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            Image(systemName: "checkmark")
                                .lookFont(.fine, .semibold)
                                .foregroundStyle(Look.accent)
                            Text(env.linked(check))
                                .lookFont(.detail)
                                .foregroundStyle(Look.muted)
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
                    .foregroundStyle(Look.text)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    // MARK: hand-off and milestone

    private var titled: some View {
        let handoff = shape.kind == .handoff
        let fold = bubble.fold ?? CommChat.Fold(kind: handoff ? .handoff : .milestone, changes: 0)
        let line = CommChat.named(CommChat.titledLine(fold, title: shape.title),
                                  names: env.names, titles: env.titles)
        return VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                ChatCardButton(action: toggleOpen) {
                    HStack(spacing: 5) {
                        Image(systemName: open ? "chevron.down" : "chevron.right")
                            .lookFont(.fine, .semibold)
                        Text(line)
                            .lookFont(.detail)
                            .lineLimit(1)
                            .truncationMode(.tail)
                        Text(CommChat.clock(bubble.ts)).lookFont(.detail)
                        Spacer(minLength: 0)
                    }
                    .foregroundStyle(Look.muted)
                }
                .accessibilityLabel("\(line), from Dark Army, \(open ? "open" : "folded")")
                rawButton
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
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
        if shape.tasks.isEmpty {
            prose(shape.body)
        } else {
            ForEach(Array(shape.tasks.enumerated()), id: \.offset) { index, task in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text("\(index + 1).").lookFont(.detail).foregroundStyle(Look.muted)
                    prose(task)
                }
            }
        }
        if !shape.rules.isEmpty {
            ChatCardButton { rulesOpen.toggle() } label: {
                LookTag(words: CommChat.rulesWord)
            }
            if rulesOpen {
                Text(env.linked(shape.rules))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    @ViewBuilder
    private var milestoneBody: some View {
        let step = CommChat.milestoneStep(shape.step)
        if !step.isEmpty {
            Text(step).lookFont(.body, .semibold).foregroundStyle(Look.text)
        }
        if !shape.ask.isEmpty { prose(shape.ask) }
        if !shape.cardId.isEmpty {
            ChatCardChip(title: shape.title, kind: "milestone", cardId: shape.cardId, env: env)
        }
    }
}
