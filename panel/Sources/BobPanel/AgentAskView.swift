import SwiftUI

/// What an agent asks, on its own page: Summary, Chat, Terminal and the docks
/// of the standing chats draw this one view (`docs/panel-window-contract.md`,
/// *One agent, four tabs*). It has no frame of its own: the host gives it a
/// card, a dock or a strip. It keeps no answer and sends nothing; every press
/// is `AskPresses`', so an answer held anywhere shows as held here.
struct AgentAskView: View, Equatable {
    /// Where an answer in own words is written: a line in the view, the
    /// host's own field, or nowhere here.
    enum OwnWords {
        case field, host(() -> Void), hidden

        fileprivate var kind: Int {
            switch self {
            case .field: return 0
            case .host: return 1
            case .hidden: return 2
            }
        }
    }

    let ask: Ask
    let from: AskPresses.Place
    /// Every part of the question (`parts(of:ask:)`); empty for one question
    /// with one choice.
    var parts: [AgentQuestion]
    /// False: no key is taken and no key cap is drawn.
    var keyboard: Bool
    var ownWords: OwnWords
    /// The way to the terminal, where the ask is answered there.
    var jump: (() -> Void)?
    var wantsKeys = false
    var onHold: ((Bool) -> Void)?
    /// Told while the line for own words is open.
    var onField: ((Bool) -> Void)?
    @ObservedObject var presses: AskPresses

    @MainActor
    init(ask: Ask, from: AskPresses.Place, parts: [AgentQuestion] = [],
         keyboard: Bool, ownWords: OwnWords = .field, jump: (() -> Void)? = nil,
         wantsKeys: Bool = false, onHold: ((Bool) -> Void)? = nil,
         onField: ((Bool) -> Void)? = nil, presses: AskPresses? = nil) {
        self.ask = ask
        self.from = from
        self.parts = parts
        self.keyboard = keyboard
        self.ownWords = ownWords
        self.jump = jump
        self.wantsKeys = wantsKeys
        self.onHold = onHold
        self.onField = onField
        self.presses = presses ?? .shared
    }

    static func == (l: AgentAskView, r: AgentAskView) -> Bool {
        l.ask == r.ask && l.from == r.from && l.parts == r.parts
            && l.keyboard == r.keyboard && l.wantsKeys == r.wantsKeys
            && l.ownWords.kind == r.ownWords.kind
            && (l.jump == nil) == (r.jump == nil)
            && l.presses === r.presses
    }

    static let elsewhere =
        "Answer it in the terminal it runs in. Dark Army can't type into that terminal."

    /// The parts a page hands the view: all of them, to answer where Dark
    /// Army can type them and to read where it cannot.
    static func parts(of agent: Agent, ask: Ask?) -> [AgentQuestion] {
        switch ask?.shape {
        case .openAgent where agent.canType: return agent.questionList
        case .readOnly where agent.questionList.count > 1: return agent.questionList
        default: return []
        }
    }

    @State private var steps = AskSteps()
    @State private var holds = false
    /// The answers were sent while the question had the keyboard, so what
    /// stands there next keeps it. Sent from anywhere else, it takes nothing.
    @State private var sentHolding = false

    private var stepping: Bool {
        guard case .openAgent = ask.shape else { return false }
        return !parts.isEmpty && parts.allSatisfy { !$0.options.isEmpty }
    }

    var body: some View {
        content
            .onAppear {
                if let kept = AskStepsKept.byProof[ask.proof] { steps = kept }
                presses.showing(from, true)
            }
            .onDisappear { presses.showing(from, false) }
            .onChange(of: steps) { _, now in AskStepsKept.byProof[ask.proof] = now }
            .onChange(of: ask.proof) { old, _ in
                AskStepsKept.byProof[old] = nil
                steps = AskSteps()
                sentHolding = false
            }
    }

    @ViewBuilder
    private var content: some View {
        switch (stepping, presses.state(of: ask)) {
        case (true, .open):
            stepper(refusal: nil)
        case (true, .refused(let why)):
            stepper(refusal: why)
        default:
            if ask.answerableHere || presses.state(of: ask) != .open || ask.permission != nil {
                VStack(alignment: .leading, spacing: 8) {
                    AskCard(ask: ask, from: from, framed: false, keyboard: keyboard,
                            wantsKeys: wantsKeys, ownWords: ownWords,
                            takesKeysOver: stepping && sentHolding, onHold: onHold, onField: onField, presses: presses)
                    if !ask.answerableHere, presses.state(of: ask) == .open { jumpVerb }
                }
            } else {
                read
            }
        }
    }

    private func stepper(refusal: String?) -> some View {
        AskStepper(ask: ask, parts: parts, steps: $steps, keyboard: keyboard,
                   wantsKeys: wantsKeys, onHold: {
                       holds = $0
                       onHold?($0)
                   },
                   send: {
                       sentHolding = holds
                       presses.answer(ask, picks: $0, from: from)
                   },
                   below: refusal.map { why in
                       AnyView(HStack(spacing: 8) {
                           LookRefused(words: why, retry: presses.canRetry(ask.id)
                                       ? { presses.retry(ask.id) } : nil)
                           LookVerbButton(verb: LookVerb(
                               id: "putaway", title: "Put away", role: .quiet,
                               action: { presses.putAway(ask.id) }))
                       })
                   })
    }

    /// Read only: every word and every option, dimmed, why, and the way there.
    private var read: some View {
        VStack(alignment: .leading, spacing: 9) {
            LookAskHead(face: ask.slug, who: "\(ask.who) asks", place: ask.place,
                        since: ask.since)
            ForEach(Array(readParts.enumerated()), id: \.offset) { _, part in
                Text(part.question)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                ForEach(Array(part.options.enumerated()), id: \.offset) { index, option in
                    VStack(alignment: .leading, spacing: 1) {
                        Text("\(index + 1). \(option.label)")
                            .lookFont(.body)
                        if !option.detail.isEmpty {
                            Text(option.detail).lookFont(.detail)
                        }
                    }
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                }
            }
            if ask.shape != .row || !ask.note.isEmpty {
                Text(ask.note.isEmpty ? Self.elsewhere : ask.note)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            jumpVerb
        }
        .textSelection(.enabled)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var readParts: [(question: String, options: [LookOptionWords])] {
        guard parts.count > 1 else { return [(ask.question, ask.options)] }
        return parts.map { (AskSteps.title($0), AskRules.options($0)) }
    }

    @ViewBuilder
    private var jumpVerb: some View {
        if let jump {
            LookVerbButton(verb: LookVerb(id: "jump", title: "Jump to terminal",
                                          symbol: "arrow.up.forward.square",
                                          role: .outlined, action: jump))
        }
    }
}

/// The picks made so far, by the ask's proof: they come back with a view that
/// was taken off screen (the Chief Agent's other side), and after Undo or a
/// refusal. Dropped once the answer is taken or the question has left.
@MainActor
enum AskStepsKept {
    static var byProof: [String: AskSteps] = [:]
}

/// The picks of a question in several parts, one part on screen at a time.
struct AskSteps: Equatable {
    var at = 0
    /// Ticked 0-based options per part; a pick-one part holds at most one.
    var picks: [Int: Set<Int>] = [:]

    static func title(_ part: AgentQuestion) -> String {
        part.header.isEmpty ? part.text : "\(part.header): \(part.text)"
    }

    /// One part is sent from its own page; several are read back first.
    static func reviews(_ parts: [AgentQuestion]) -> Bool { parts.count > 1 }

    func reviewing(_ parts: [AgentQuestion]) -> Bool {
        Self.reviews(parts) && at >= parts.count
    }

    func answered(_ index: Int) -> Bool { !(picks[index] ?? []).isEmpty }

    mutating func press(_ option: Int, in parts: [AgentQuestion]) {
        guard parts.indices.contains(at), parts[at].options.indices.contains(option)
        else { return }
        if parts[at].multiSelect {
            picks[at, default: []].formSymmetricDifference([option])
        } else {
            picks[at] = [option]
        }
    }

    mutating func next(_ parts: [AgentQuestion]) {
        guard answered(at), at < parts.count - (Self.reviews(parts) ? 0 : 1) else { return }
        at += 1
    }

    mutating func back() { at = max(0, at - 1) }

    /// What is sent: one ascending group per part, nil until each has one.
    func answer(_ parts: [AgentQuestion]) -> [[Int]]? {
        let groups = parts.indices.map { (picks[$0] ?? []).sorted() }
        return groups.contains(where: \.isEmpty) ? nil : groups
    }

    func chosen(_ index: Int, _ part: AgentQuestion) -> String {
        (picks[index] ?? []).sorted().filter(part.options.indices.contains)
            .map { CommChat.optionLabel(part.options[$0]) }.joined(separator: ", ")
    }
}

private struct AskStepper: View {
    let ask: Ask
    let parts: [AgentQuestion]
    @Binding var steps: AskSteps
    let keyboard: Bool
    let wantsKeys: Bool
    let onHold: ((Bool) -> Void)?
    let send: ([[Int]]) -> Void
    let below: AnyView?

    private var reviewing: Bool { steps.reviewing(parts) }
    private var last: Bool { reviewing || !AskSteps.reviews(parts) }

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            LookAskHead(face: ask.slug, who: "\(ask.who) asks", place: ask.place,
                        since: ask.since)
            if reviewing { review } else if parts.indices.contains(steps.at) {
                part(parts[steps.at])
            }
            if let below { below }
            foot
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .modifier(LookCardKeys(keyboard: keyboard, wantsKeys: wantsKeys,
                               guardSeconds: 0.5, framed: false, onHold: onHold, press: key))
    }

    @ViewBuilder
    private func part(_ part: AgentQuestion) -> some View {
        if parts.count > 1 || part.multiSelect {
            Text([parts.count > 1 ? "Question \(steps.at + 1) of \(parts.count)" : "",
                  part.multiSelect ? "Pick any that apply" : ""]
                .filter { !$0.isEmpty }.joined(separator: " · "))
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
        }
        Text(AskSteps.title(part))
            .lookFont(.strong)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
        let options = AskRules.options(part)
        VStack(spacing: 6) {
            ForEach(Array(options.enumerated()), id: \.offset) { index, option in
                let on = steps.picks[steps.at]?.contains(index) == true
                LookOptionButton(
                    option: LookOption(id: String(index), label: option.label,
                                       detail: option.detail, recommended: option.recommended),
                    look: on ? .chosen : .plain, number: index + 1, checked: on,
                    keyed: keyboard) { steps.press(index, in: parts) }
            }
        }
    }

    private var review: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Your answers")
                .lookFont(.strong)
                .foregroundStyle(Look.text)
                .accessibilityAddTraits(.isHeader)
            ForEach(Array(parts.enumerated()), id: \.offset) { index, part in
                VStack(alignment: .leading, spacing: 1) {
                    Text(AskSteps.title(part))
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                    Text(steps.chosen(index, part))
                        .lookFont(.body, .semibold)
                        .foregroundStyle(Look.text)
                }
                .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private var foot: some View {
        HStack(spacing: 6) {
            if steps.at > 0 {
                LookVerbButton(verb: LookVerb(id: "back", title: "Back", role: .plain,
                                              action: { steps.back() }))
            }
            LookVerbButton(verb: LookVerb(id: "next", title: last ? "Send" : "Next",
                                          role: last ? .main : .outlined,
                                          key: keyboard ? "⏎" : nil, action: onward))
                .disabled(last ? steps.answer(parts) == nil : !steps.answered(steps.at))
            Spacer(minLength: 0)
        }
    }

    private func onward() {
        guard last else { return steps.next(parts) }
        if let picks = steps.answer(parts) { send(picks) }
    }

    private func key(_ press: KeyPress) -> KeyPress.Result {
        if press.key == .return {
            onward()
            return .handled
        }
        guard !reviewing, parts.indices.contains(steps.at),
              let character = press.characters.first,
              let index = LookDesk.mark(character, count: parts[steps.at].options.count)
        else { return .ignored }
        steps.press(index, in: parts)
        return .handled
    }
}
