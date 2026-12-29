import SwiftUI

// One ask as a card, wherever it is read (`docs/panel-window-contract.md`,
// *Answering in place*). Every answer goes through `AskPresses`.

/// The verb of an entry that is opened rather than answered.
enum AskRowVerb {
    static func word(for wire: InboxWireKind) -> String {
        switch wire {
        case .permission, .question, .startAsked, .decision, .settingProposed:
            return "Answer"
        case .endedWork, .reviewPicks: return "Review"
        case .manualCheck: return "Check"
        case .waiting, .mergeTrip: return "Open"
        }
    }

    static func symbol(for wire: InboxWireKind) -> String {
        switch word(for: wire) {
        case "Answer": return CardActionWeight.icon(.answer)
        case "Review": return "eye"
        case "Check": return "checklist"
        default: return "arrow.up.right"
        }
    }
}

struct AskCard: View {
    let ask: Ask
    let from: AskPresses.Place
    var framed = true
    var keyboard = true
    var wantsKeys = false
    /// The wire of a row that is only opened; it names the verb.
    var wire: InboxWireKind?
    /// False where the ask has left the picture: only what was said stays.
    var live = true
    var guardSeconds = 0.5
    /// Where "Something else…" is written, where the ask takes own words.
    var ownWords: AgentAskView.OwnWords = .field
    /// The answer came from a view this card replaces while it waits.
    var takesKeysOver = false
    var onHold: ((Bool) -> Void)?
    /// Told while "Something else…" is open.
    var onField: ((Bool) -> Void)?
    /// The dismiss control, where the entry may be dismissed.
    var dismiss: AnyView?
    /// Apply, on a proposed setting (`SettingProposalNeeds`).
    var apply: LookVerb?
    var open: ((Ask) -> Void)?
    /// The strip's menu: what its way into the window is called. It has no
    /// field, so "Something else…" goes there too, and Escape is the menu's,
    /// never Deny.
    var openWord: String?
    /// Where a half-typed answer lives when the card may be folded away.
    var draft: Binding<String>?
    @ObservedObject var presses: AskPresses = .shared

    @State private var writing = false
    @State private var words = ""
    @State private var confirm: LookAsk?
    @State private var cardHolds = false
    /// The answer was given while this card had the keyboard: it keeps it
    /// while the answer waits, so a second Return reaches nothing else.
    @State private var keepsKeys = false
    @FocusState private var fieldHolds: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            content
            if live, let note = presses.note(for: ask) { earlier(note) }
        }
            .lookAsk($confirm)
            .onChange(of: cardHolds) { _, now in onHold?(now || fieldHolds) }
            .onChange(of: fieldHolds) { _, now in onHold?(now || cardHolds) }
            .onChange(of: writing) { _, now in onField?(now) }
            .onAppear { if draft?.wrappedValue.isEmpty == false { writing = true } }
            .onDisappear {
                if writing { onField?(false) }
                if fieldHolds || cardHolds { onHold?(false) }
            }
    }

    @ViewBuilder
    private var content: some View {
        switch presses.state(of: ask) {
        case .held(let said, let since):
            frame { held(said, since: since) }
                .modifier(LookCardKeys(
                    keyboard: keyboard && (keepsKeys || takesKeysOver), wantsKeys: true, guardSeconds: 0,
                    framed: framed,
                    onHold: { cardHolds = $0 },
                    press: { $0.key == .return ? .handled : .ignored }))
        case .sending:
            frame {
                head
                questionLine
                LookLoading("Sending to Dark Army")
            }
            // No keyboard stop is drawn while it sends.
            .onAppear { cardHolds = false }
        case .refused(let why):
            // The answers come back under the daemon's words.
            if live && answersOnCard {
                pickOne(below: AnyView(VStack(alignment: .leading, spacing: 6) {
                    readAll
                    if writing { field }
                    refusal(why)
                }))
            } else {
                frame {
                    if live {
                        shaped
                    } else {
                        head
                        questionLine
                    }
                    refusal(why)
                }
            }
        case .open:
            if answersOnCard {
                pickOne(below: writing || ask.more ? AnyView(VStack(alignment: .leading,
                                                                   spacing: 6) {
                    readAll
                    if writing { field }
                }) : nil)
            } else if ask.shape == .row {
                frame {
                    row
                    if let apply { verbs(apply) }
                }
            } else {
                frame { shaped }
            }
        }
    }

    /// About the question that stood here before; this one is untouched by it.
    private func earlier(_ note: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(note)
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            LookVerbButton(verb: LookVerb(id: "putaway", title: "Put away", role: .quiet,
                                          action: { presses.putAway(ask.id) }))
        }
    }

    private var answersOnCard: Bool {
        ask.shape == .pickOne && ask.answerableHere && !ask.options.isEmpty
    }

    @ViewBuilder
    private func refusal(_ why: String) -> some View {
        LookRefused(words: why, retry: presses.canRetry(ask.id)
                    ? { presses.retry(ask.id) } : nil)
        LookVerbButton(verb: LookVerb(id: "putaway", title: "Put away", role: .quiet,
                                      action: { presses.putAway(ask.id) }))
    }

    private func frame<Body: View>(@ViewBuilder _ body: () -> Body) -> some View {
        let column = VStack(alignment: .leading, spacing: 9) { body() }
        return Group {
            if framed {
                LookCard(needsYou: true) { column }
            } else {
                column.frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    // MARK: - the head

    private var title: String {
        if let permission = ask.permission {
            switch permission.question {
            case "Run this command?": return "\(ask.who) wants to run a command"
            case "Change this file?": return "\(ask.who) wants to change a file"
            default: return "\(ask.who) wants to use \(ask.tool.isEmpty ? "a tool" : ask.tool)"
            }
        }
        // A card's title is not somebody who asks.
        if case .decision = ask.id { return ask.who }
        return ask.shape == .row ? ask.who : "\(ask.who) asks"
    }

    private var corner: AnyView {
        AnyView(HStack(spacing: 4) {
            if let open, openWord == nil, !ask.session.isEmpty || isDecision {
                Button { open(ask) } label: {
                    Image(systemName: "arrow.up.forward.square")
                        .foregroundStyle(Look.muted)
                        .frame(width: NeedsDismissButton.side, height: NeedsDismissButton.side)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help(isDecision ? "Open this card" : "Open this agent")
                .clickable()
                .accessibilityLabel("Open, \(ask.who)")
            }
            // The entry standing there now is another one: this card may not
            // dismiss it.
            if live, let dismiss { dismiss }
        })
    }

    private var isDecision: Bool {
        if case .decision = ask.id { return true }
        return false
    }

    private var head: some View {
        LookAskHead(face: ask.slug, who: title, place: ask.place, since: ask.since,
                    corner: corner)
    }

    private var questionLine: some View {
        LookReadWords(ask.question)
            .lookFont(.strong)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
    }

    private var noteLine: some View {
        Text(ask.note)
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
    }

    // MARK: - one question, one choice

    private func pickOne(below: AnyView?) -> some View {
        LookQuestionCard(
            face: ask.slug, who: title, place: ask.place, question: ask.question,
            options: ask.options.enumerated().map {
                // The card says "Recommended" above the answer already.
                LookOption(id: String($0.offset), label: $0.element.label,
                           detail: $0.element.detail
                               .replacingOccurrences(of: "Recommended.", with: "")
                               .trimmingCharacters(in: .whitespaces),
                           recommended: $0.element.recommended)
            },
            risk: ask.risky ? "Asks once more before it is sent" : nil,
            pick: { choose($0, byKey: false) },
            writeOwn: writeOwn,
            snooze: ask.canSnooze ? { presses.snooze(ask) } : nil,
            framed: framed, keyboard: keyboard, wantsKeys: wantsKeys,
            guardSeconds: guardSeconds, onHold: { cardHolds = $0 },
            pickByKey: { choose($0, byKey: true) }, since: ask.since, about: ask.about,
            corner: corner, below: below, subject: subject)
    }

    /// The queue's own verbs name an item by its id (`ColumnPress.settle`).
    private var subject: String {
        if case .queue(let id) = ask.id { return id }
        return "\(ask.id)"
    }

    private var writeOwn: (() -> Void)? {
        guard ask.takesWords else { return nil }
        if openWord != nil, let open { return { open(ask) } }
        switch ownWords {
        case .field: return { write() }
        case .host(let open): return open
        case .hidden: return nil
        }
    }

    /// A parked question that was shortened: the card has every word.
    @ViewBuilder
    private var readAll: some View {
        if ask.more, let open {
            LookVerbButton(verb: LookVerb(id: "readAll", title: "Read all of it",
                                          role: .quiet, action: { open(ask) }))
        }
    }

    private func write() {
        writing = true
        DispatchQueue.main.async { fieldHolds = true }
    }

    /// A queued question with no choices: its answer is typed.
    private var onlyWords: Bool {
        ask.takesWords && ask.options.isEmpty && ask.answerableHere
    }

    private var typed: Binding<String> { draft ?? $words }

    private var field: some View {
        HStack(spacing: 6) {
            TextField("Your answer", text: typed)
                .textFieldStyle(.roundedBorder)
                .lookFont(.body)
                .focused($fieldHolds)
                .onSubmit { sendWords() }
                .onExitCommand { writing = false }
            LookVerbButton(verb: LookVerb(id: "send", title: "Send", role: .outlined,
                                          action: { sendWords() }))
        }
    }

    private func choose(_ option: LookOption, byKey: Bool) {
        guard let index = Int(option.id) else { return }
        keepsKeys = byKey || cardHolds
        let asked = ask
        let act = { presses.answer(asked, option: index, from: from, byKey: byKey) }
        guard asked.risky else { return act() }
        confirm = LookAsk(id: "risky", title: riskyTitle, detail: option.label,
                          act: "Send", keep: "Keep", perform: act)
    }

    private func sendWords() {
        let text = typed.wrappedValue.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        let asked = ask
        let act = {
            presses.answer(asked, words: text, from: from)
            writing = false
        }
        guard asked.risky else { return act() }
        confirm = LookAsk(id: "risky", title: riskyTitle, detail: text,
                          act: "Send", keep: "Keep", perform: act)
    }

    // MARK: - the other shapes

    @ViewBuilder
    private var shaped: some View {
        head
        if let permission = ask.permission {
            command(permission)
        } else {
            if !ask.about.isEmpty {
                LookReadWords(ask.about)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            questionLine
            ForEach(Array(ask.options.enumerated()), id: \.offset) { index, option in
                Text("\(index + 1). \(option.label)")
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !ask.note.isEmpty { noteLine }
            if onlyWords { field }
            openVerb
        }
    }

    @ViewBuilder
    private var openVerb: some View {
        if let open {
            LookVerbButton(verb: LookVerb(id: "open", title: openTitle, role: .outlined,
                                          action: { open(ask) }))
        }
    }

    private var openTitle: String {
        if let openWord { return openWord }
        if case .openAgent(let parts) = ask.shape, parts > 1 {
            return "Answer \(parts) questions"
        }
        return "Open"
    }

    @ViewBuilder
    private func command(_ permission: PermissionWords) -> some View {
        let block = RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
        // Every line of it: a command a person allows is never cut here.
        Text(permission.block)
            .lookFont(.body)
            .monospaced()
            .foregroundStyle(Look.text)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 10)
            .padding(.vertical, 7)
            .background(block.fill(Look.raised))
        if !permission.preview.isEmpty {
            Text(permission.preview)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
        if !permission.cut.isEmpty {
            LookTag(words: permission.cut, symbol: "scissors", tone: .warning)
        }
        if ask.answerableHere {
            HStack(spacing: 6) {
                LookVerbButton(verb: LookVerb(
                    id: "allow", title: "Allow", role: .main, key: keyboard ? "⏎" : nil,
                    action: { presses.permit(ask, allow: true, from: from, byKey: false) }))
                LookVerbButton(verb: LookVerb(
                    id: "deny", title: "Deny", role: .plain,
                    key: keyboard && openWord == nil ? "esc" : nil,
                    action: { presses.permit(ask, allow: false, from: from, byKey: false) }))
                Spacer(minLength: 0)
                if let openWord, let open {
                    LookVerbButton(verb: LookVerb(id: "open", title: openWord, role: .quiet,
                                                  action: { open(ask) }))
                }
            }
            // A permission takes the keyboard only when the person gives it.
            .background {
                Color.clear
                    .modifier(LookCardKeys(keyboard: keyboard, wantsKeys: wantsKeys,
                                           guardSeconds: guardSeconds,
                                           onHold: { cardHolds = $0 },
                                           press: { permissionKey($0) }))
            }
        } else {
            if !ask.note.isEmpty { noteLine }
            openVerb
        }
    }

    private func permissionKey(_ press: KeyPress) -> KeyPress.Result {
        let allow: Bool
        if press.key == .return {
            allow = true
        } else if press.key == .escape, openWord == nil {
            allow = false
        } else {
            return .ignored
        }
        keepsKeys = true
        presses.permit(ask, allow: allow, from: from, byKey: true)
        return .handled
    }

    /// A proposed setting's presses, under its words.
    private func verbs(_ apply: LookVerb) -> some View {
        HStack(spacing: 6) {
            LookVerbButton(verb: apply)
            if let dismiss { dismiss }
            Spacer(minLength: 0)
            if let open {
                LookVerbButton(verb: LookVerb(id: "open", title: "Open", role: .quiet,
                                              spoken: "Open, \(ask.who)",
                                              action: { open(ask) }))
            }
        }
    }

    private var row: some View {
        HStack(alignment: .top, spacing: 8) {
            if ask.slug.isEmpty {
                Image(systemName: wire.map(AskRowVerb.symbol) ?? "hand.raised.fill")
                    .foregroundStyle(Look.needsYou)
                    .frame(width: 32, height: 32)
                    .background(RoundedRectangle(cornerRadius: Look.Radius.icon,
                                                 style: .continuous).fill(Look.needsSoft))
                    .accessibilityHidden(true)
            } else {
                LookFace(slug: ask.slug, state: .needsYou)
            }
            VStack(alignment: .leading, spacing: 1) {
                Text(ask.who)
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                if !ask.question.isEmpty {
                    Text(ask.question)
                        .lookFont(.detail)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
                LookPlaceLine(place: ask.place, since: ask.since)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if apply == nil, let open {
                let word = openWord ?? wire.map(AskRowVerb.word) ?? "Open"
                let heard = "\(word), \(ask.who)"
                LookVerbButton(verb: LookVerb(id: "open", title: word, role: .outlined,
                                              spoken: heard,
                                              action: { open(ask) }))
                    .fixedSize()
            }
            if apply == nil, let dismiss { dismiss }
        }
    }

    // MARK: - held

    /// A parked question's `who` is its card's title, not a recipient.
    private var riskyTitle: String {
        if case .decision = ask.id { return "Send this answer?" }
        return "Send this answer to \(goesTo)?"
    }

    /// Who gets the answer, inside a sentence.
    private var goesTo: String {
        ask.who.hasPrefix("The ") ? "the " + ask.who.dropFirst(4) : ask.who
    }

    private func waitWords(_ left: Int) -> String {
        from == .queue ? "Answer goes to \(goesTo) in \(left) s" : LookWords.undoLeft(left)
    }

    @ViewBuilder
    private func held(_ said: String, since: Date) -> some View {
        head
        Text(said)
            .lookFont(.strong)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
        HStack(spacing: 8) {
            TimelineView(.periodic(from: since, by: 1)) { context in
                Text(waitWords(LookRules.undoLeft(since: since, now: context.date,
                                                  seconds: presses.seconds)))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
            }
            LookVerbButton(verb: LookVerb(id: "undo", title: LookWords.undo, role: .outlined,
                                          key: keyboard ? "⌘Z" : nil,
                                          action: { presses.undo(ask.id) }))
            Spacer(minLength: 0)
        }
    }
}
