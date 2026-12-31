import SwiftUI

// The answer comes first: one card for an ask, drawn the same on the
// Dashboard, in Needs you and in a notification that is opening
// (`docs/phone-contract.md`, *The answer comes first*). The words are
// `AskRules`', the presses are `AskPress`'s.

extension LookOption {
    /// A parked question's choices as buttons: the first is the recommended
    /// one, said in words and not only by the fill and the place.
    static func choices(_ choices: DecisionChoices) -> [LookOption] {
        choices.options.enumerated().map { index, choice in
            let why = index > 0 ? choice.detail
                : choice.detail.isEmpty ? "Recommended."
                : "Recommended. " + choice.detail
            return LookOption(id: String(index), label: choice.label,
                              detail: why, recommended: index == 0)
        }
    }
}

/// The words a card or row says about who waits, and where.
@MainActor
struct AskWho {
    let slug: String
    let name: String
    let agent: (Agent, Category)?

    init(_ item: PhoneInboxItem, snapshot: Snapshot) {
        let found = PhoneInbox.uniqueAgent(session: item.sessionId,
                                           agents: snapshot.agents)
        agent = found
        slug = found.map { Cast.character(for: $0.0) } ?? item.title
        let nickname = found?.0.nickname ?? ""
        name = nickname.isEmpty ? item.title : nickname
    }

    /// "pocket-weather · waiting 4 min"; a permission ask names its card
    /// after the project, as the Mac does.
    static func place(_ item: PhoneInboxItem, snapshot: Snapshot,
                      now: Double, waiting: Bool) -> String {
        let age = AskRules.waited(since: item.since, now: now)
        let card = item.wire == .permission
            ? snapshot.board.card(forSession: item.sessionId)?.title ?? "" : ""
        return [item.project.isEmpty ? "Other" : item.project, card,
                age.isEmpty ? "" : (waiting ? "waiting " + age : age)]
            .filter { !$0.isEmpty }.joined(separator: " · ")
    }

    /// A row's title where the row is not the card's own words.
    func title(_ item: PhoneInboxItem, snapshot: Snapshot) -> String {
        switch item.wire {
        case .permission:
            let tool = snapshot.permissions
                .first { $0.requestId == item.requestId }?.toolName ?? ""
            switch tool {
            case "Bash": return "\(name) wants to run a command"
            case "Edit", "Write", "MultiEdit", "NotebookEdit", "apply_patch":
                return "\(name) wants to change a file"
            default: return "\(name) asks permission"
            }
        case .question: return "\(name) asks a question"
        case .waiting: return "\(name) is waiting for you"
        default: return item.title
        }
    }
}

/// One entry that opens its own page: a face, or a glyph, in amber for a
/// hand check.
struct AskRow: View {
    let item: PhoneInboxItem
    @ObservedObject var client: PhoneClient
    /// Needs you says the detail and the Mac's own line too.
    var inFull = false
    var opens: (() -> Void)?

    private var snapshot: Snapshot { client.snapshot }

    var body: some View {
        ClockReader(clock: client.clock) {
            TimelineView(.periodic(from: .now, by: 30)) { context in
                row(now: context.date.timeIntervalSince1970)
            }
        }
    }

    private func row(now: Double) -> some View {
        let who = AskWho(item, snapshot: snapshot)
        let card = item.card(in: snapshot)
        var lines = [AskWho.place(item, snapshot: snapshot, now: now, waiting: false)]
        if inFull {
            if !item.detail.isEmpty { lines.append(item.detail) }
            let mac = PhoneInbox.sentence(for: item, refusal: card?.dispatchError ?? "",
                                          queueReason: card?.queueReason ?? "")
            if !mac.isEmpty { lines.append(mac) }
        }
        let face: (slug: String, state: LookFace.State)? =
            who.agent == nil ? nil : (who.slug, .needsYou)
        let spoken = PhoneInbox.spokenLabel(for: item, card: card)
        return LookRow(symbol: symbol, title: who.title(item, snapshot: snapshot),
                       detail: lines.filter { !$0.isEmpty }.joined(separator: "\n"),
                       opens: opens, face: face,
                       tone: item.wire == .manualCheck ? .warning : .good)
            .accessibilityLabel(spoken)
    }

    private var symbol: String {
        switch item.wire {
        case .manualCheck: return "checklist"
        case .reviewPicks: return "text.magnifyingglass"
        case .mergeTrip: return "pause.circle"
        case .decision: return "questionmark.circle"
        case .startAsked: return "play.circle"
        case .endedWork: return "stop.circle"
        default: return "hand.raised"
        }
    }
}

/// An ask, drawn by its shape and by what has been pressed.
struct AskCard: View {
    let item: PhoneInboxItem
    @ObservedObject var client: PhoneClient
    @ObservedObject var press: AskPress
    /// Off while a notification's first try runs.
    var answerable = true
    /// Said under the name instead of the project and age.
    var placeOverride: String? = nil
    var open: (() -> Void)? = nil
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    /// The one question before a risky parked answer.
    @State private var confirm: LookAsk?

    private var snapshot: Snapshot { client.snapshot }

    var body: some View {
        ClockReader(clock: client.clock) {
            TimelineView(.periodic(from: .now, by: 30)) { context in
                content(now: context.date.timeIntervalSince1970)
            }
        }
        .lookAsk($confirm)
        .onChange(of: press.state(item, client: client)) { _, state in
            announce(state)
        }
    }

    @ViewBuilder
    private func content(now: Double) -> some View {
        let who = AskWho(item, snapshot: snapshot)
        switch press.state(item, client: client) {
        case .held(let words, let since):
            AskHeldCard(face: who.slug, words: words, since: since) {
                press.undo(item, client: client)
            }
        case .sent(let words, let line):
            sent(who: who, words: words, line: line)
        case .open(let note):
            ask(who: who, now: now, note: note)
        }
    }

    private func announce(_ state: AskState) {
        let words: String
        switch state {
        case .held(let said, _): words = said + ". Undo is offered."
        case .sent(let said, let line): words = said + ". " + line
        case .open(let note): words = note
        }
        if !words.isEmpty { AccessibilityNotification.Announcement(words).post() }
    }

    private func sent(who: AskWho, words: String, line: String) -> some View {
        LookCard {
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 10) {
                LookFace(slug: who.slug, state: .quiet)
                VStack(alignment: .leading, spacing: 1) {
                    Text(words)
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(line)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .accessibilityElement(children: .combine)
        }
    }

    @ViewBuilder
    private func ask(who: AskWho, now: Double, note: String) -> some View {
        let question = AskPress.question(session: item.sessionId, snapshot: snapshot)
        let shape = AskPress.shape(item, snapshot: snapshot)
        let place = placeOverride
            ?? AskWho.place(item, snapshot: snapshot, now: now,
                           waiting: item.wire != .permission)
        VStack(alignment: .leading, spacing: 6) {
            switch shape {
            case .pickOne:
                if item.wire == .decision {
                    decision(who: who)
                } else if let question {
                    pickOne(question, who: who, place: place)
                }
            case .openAgent(let parts):
                openAgent(question, parts: parts, who: who, place: place)
            case .readOnly(let why):
                readOnly(question, why: why, who: who, place: place)
            case .permission:
                permission(who: who, place: place)
            case .row:
                AskRow(item: item, client: client, opens: open)
            }
            if !note.isEmpty {
                Text(note)
                    .lookFont(.detail)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 6)
                    .onAppear { readParked() }
                    .onChange(of: note) { _, _ in readParked() }
            }
        }
    }

    /// A parked answer's refusal is drawn here and nowhere else on this page:
    /// drawn is read, so it ages off the queue list.
    private func readParked() {
        if item.wire == .decision { client.readQueueNote(for: item.cardId) }
    }

    private func pickOne(_ question: AgentQuestion, who: AskWho, place: String) -> some View {
        let options = AskRules.options(question).enumerated().map { index, words in
            LookOption(id: String(index), label: words.label, detail: words.detail,
                       recommended: words.recommended)
        }
        return LookQuestionCard(
            face: who.slug, who: "\(who.name) asks", place: place,
            question: question.text, options: options,
            pick: { option in
                guard answerable, let index = Int(option.id) else { return }
                Task { await press.answer(item, question: question, index: index,
                                          client: client) }
            },
            open: open)
            .disabled(!answerable)
    }

    /// A question parked on a card, answered where it is listed. The card and
    /// its choices can be gone between two pictures: then it is a row.
    @ViewBuilder
    private func decision(who: AskWho) -> some View {
        if let card = client.boardCard(id: item.cardId), card.decisionDue,
           let choices = card.decisionChoices {
            LookQuestionCard(
                face: who.slug, who: item.title,
                place: placeOverride ?? (item.project.isEmpty ? "Other" : item.project),
                question: choices.question,
                options: LookOption.choices(choices),
                pick: { option in pickChoice(option, of: card) },
                writeOwn: open.map { open in
                    {
                        press.answerRequest = card.id
                        open()
                    }
                })
                .disabled(!answerable)
            if let open {
                LookVerbButton(verb: LookVerb(
                    id: "openCard", title: choices.more ? "Read all of it" : "Open the card",
                    role: .plain, action: open), wide: true)
            }
        } else {
            AskRow(item: item, client: client, opens: open)
        }
    }

    private func pickChoice(_ option: LookOption, of drawn: BoardCard) {
        guard answerable, let choices = drawn.decisionChoices,
              let index = Int(option.id), choices.options.indices.contains(index)
        else { return }
        let act = {
            _ = Task {
                await press.answerDecision(item, card: drawn, option: index,
                                           client: client)
            }
        }
        guard choices.risky else { return act() }
        confirm = LookAsk(id: "risky-answer", title: "Send this answer?",
                          detail: choices.options[index].answer,
                          act: "Send", keep: "Not yet", perform: act)
    }

    private func openAgent(_ question: AgentQuestion?, parts: Int, who: AskWho,
                           place: String) -> some View {
        LookCard(needsYou: true) {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                LookAskHeader(face: who.slug, who: "\(who.name) asks", place: place, open: open)
                questionText(question?.text ?? item.detail)
                if let open {
                    LookVerbButton(verb: LookVerb(
                        id: "answer",
                        title: parts > 1 ? "Answer \(parts) questions" : "Choose answers",
                        role: .main, action: open), wide: true)
                }
            }
        }
    }

    private func readOnly(_ question: AgentQuestion?, why: String, who: AskWho,
                          place: String) -> some View {
        LookCard(needsYou: true) {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                LookAskHeader(face: who.slug,
                              who: item.wire == .permission
                                  ? "\(who.name) asks permission" : "\(who.name) asks",
                              place: place, open: open)
                questionText(question?.text ?? item.detail)
                if item.wire != .permission, let question {
                    ForEach(Array(AskRules.options(question).enumerated()),
                            id: \.offset) { _, option in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(option.label)
                                .lookFont(.strong)
                                .foregroundStyle(Look.text)
                                .fixedSize(horizontal: false, vertical: true)
                            if !option.detail.isEmpty {
                                Text(option.detail)
                                    .lookFont(.fine)
                                    .foregroundStyle(Look.muted)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                    }
                }
                if !why.isEmpty {
                    Text(why)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    private func questionText(_ words: String) -> some View {
        Text(words)
            .lookFont(.lead)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
    }

    private func permission(who: AskWho, place: String) -> some View {
        let prompt = snapshot.permissions.first { $0.requestId == item.requestId }
        let words = AskRules.permission(tool: prompt?.toolName ?? "",
                                        detail: prompt?.detail ?? item.detail,
                                        preview: prompt?.inputPreview ?? "")
        return AskPermissionCard(
            face: who.slug, who: "\(who.name) asks permission", place: place,
            words: words, answerable: answerable,
            answer: { allow in
                Task { await press.verdict(item, behavior: allow ? "allow" : "deny",
                                           client: client) }
            },
            open: open)
    }
}

/// A tool call waiting for a yes or a no: what it wants to run, whole, then
/// Deny and Allow in equal halves.
struct AskPermissionCard: View {
    let face: String
    let who: String
    let place: String
    let words: PermissionWords
    var note = ""
    var answerable = true
    let answer: (Bool) -> Void
    var open: (() -> Void)? = nil
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        LookCard(needsYou: true) {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                LookAskHeader(face: face, who: who, place: place, open: open)
                Text(words.question)
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                if !words.block.isEmpty { block(words.block) }
                if !words.preview.isEmpty { block(words.preview) }
                if !words.cut.isEmpty { line(words.cut, ink: Look.warning) }
                if !note.isEmpty { line(note, ink: Look.muted) }
                AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: Look.Size.gap) {
                    LookVerbButton(verb: LookVerb(id: "deny", title: "Deny", role: .plain,
                                                  action: { answer(false) }), wide: true)
                        .accessibilityLabel(PhoneInboxVerdict.pressSpoken("deny"))
                    LookVerbButton(verb: LookVerb(id: "allow", title: "Allow", role: .main,
                                                  action: { answer(true) }), wide: true)
                        .accessibilityLabel(PhoneInboxVerdict.pressSpoken("allow"))
                }
                .disabled(!answerable)
            }
        }
    }

    private func block(_ text: String) -> some View {
        Text(text)
            .font(Theme.mono(14))
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(14)
            .background(RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
                .fill(Look.raised))
    }

    private func line(_ text: String, ink: LookColor) -> some View {
        Text(text)
            .lookFont(.detail)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// A press still on the phone: what was chosen, how long is left, Undo.
struct AskHeldCard: View {
    let face: String
    let words: String
    let since: Date
    let undo: () -> Void

    var body: some View {
        LookCard {
            LookUndoBar(words: words, since: since, face: face, wide: true, undo: undo)
        }
    }
}
