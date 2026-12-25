import SwiftUI

/// A press held for its five seconds, the rule every held press on the chat
/// screens keeps: Face ID is asked at the tap, before the hold, and declined
/// holds nothing; the ask is read again after it; the send is synchronous,
/// with no `Task` around it; the id names its action and its subject. The
/// single question's answer is not here: `AskPress` holds it, as it does on
/// the Dashboard and in Needs you, so one question is held once.
@MainActor
enum ChatHeldPress {
    /// The card screen's own id for this press, so one card is held once
    /// wherever Merge was pressed.
    static func mergeId(card: String) -> String { CardPress.id(.reviewMerge, card: card) }

    /// `""` once held (or sent), else why nothing is.
    @discardableResult
    static func press(id: String, words: String, expiresIn: TimeInterval? = nil, away: Bool,
                      presses: LookPresses? = nil,
                      authorise: (() async -> Bool)? = nil,
                      still: () -> Bool = { true },
                      send: @escaping @MainActor () -> Void) async -> String {
        if away {
            let passed: Bool
            if let authorise {
                passed = await authorise()
            } else {
                passed = await RemoteAuth.shared.authorize()
            }
            guard passed else { return ReceiptLedger.faceNeededLine }
        }
        guard still() else { return "That is no longer being asked." }
        (presses ?? .shared).press(id: id, words: words, expiresIn: expiresIn, send: send)
        return ""
    }
}

/// A question or a permission standing where the message field stands. The
/// draft and its pictures stay behind it (`ChatDrafts`) and come back.
struct MessageAsk: View {
    let kind: ChatPageRules.Ask
    let session: String
    @ObservedObject var client: PhoneClient
    /// The height it may take before it scrolls inside.
    let limit: CGFloat
    /// "Say something else…": bring the field back.
    let dismiss: (String) -> Void
    @ObservedObject private var press = AskPress.shared
    @State private var height: CGFloat?

    private var row: (Agent, String)? { client.snapshot.agents.row(session: session) }
    /// The first question with anything in it, as `CommView.ask` counts them.
    private var question: AgentQuestion? {
        row?.0.questionList.first { !$0.text.isEmpty || !$0.options.isEmpty }
    }

    var body: some View {
        // The content's own height, up to the limit: a `maxHeight` frame
        // takes all of its allowance and leaves the chat a sliver.
        ScrollView {
            content.onGeometryChange(for: CGFloat.self) { $0.size.height } action: { height = $0 }
        }
        .scrollBounceBehavior(.basedOnSize)
        .frame(height: height.map { min($0, max(160, limit)) })
        .lookGlass(in: RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous))
        .padding(.horizontal, 14)
        .padding(.vertical, 6)
    }

    @ViewBuilder
    private var content: some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            switch kind {
            case .permission:
                ForEach(client.snapshot.permissions.filter { $0.sessionId == session }) { prompt in
                    ChatPermissionCard(prompt: prompt, client: client)
                }
            case .several:
                if let row {
                    AnswerBox(agent: row.0, stopped: row.1 != "running", client: client,
                              part: .choices)
                        // The box is drawn for the old dark screens: it
                        // brings its own dark ground.
                        .padding(10)
                        .background(Theme.bg, in: RoundedRectangle(
                            cornerRadius: Look.Radius.option, style: .continuous))
                        .environment(\.colorScheme, .dark)
                }
            case .single:
                if let question { single(question) }
            case .none:
                EmptyView()
            }
        }
        .padding(Look.Size.edge)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private func single(_ question: AgentQuestion) -> some View {
        let id = PressID.answer(session: session, question: question.id)
        let note = press.answerNote(session: session, question: question.id, client: client)
        let options = question.options.enumerated().map { index, label in
            LookOption(id: String(index), label: CommChat.optionLabel(label),
                       detail: question.detail(at: index), recommended: index == 0)
        }
        Text(question.text)
            .lookFont(.lead)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
        if let held = press.answers.behavior(for: id),
           let since = press.answers.since(for: id) {
            let label = options.first { $0.id == held }?.label
            LookUndoBar(words: "Answering \(label ?? "")", since: since) {
                press.undoAnswer(session: session, question: question.id)
            }
        } else if let mark = client.queueMark(for: session) {
            Text(mark)
                .lookFont(.strong)
                .foregroundStyle(Look.muted)
        } else {
            ForEach(options) { option in
                LookOptionButton(option: option,
                                 look: LookOptionButton.look(of: option, in: options,
                                                             chosen: nil)) {
                    pick(Int(option.id) ?? 0, of: question)
                }
            }
            LookOptionButton(option: LookOption(id: "other", label: "Say something else\u{2026}",
                                                detail: "", recommended: false),
                             look: .plain) { dismiss(question.id) }
        }
        if !note.isEmpty {
            Text(note)
                .lookFont(.fine)
                .foregroundStyle(Look.warning)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func pick(_ index: Int, of question: AgentQuestion) {
        let session = session
        let client = client
        Task { @MainActor in
            await AskPress.shared.answer(session: session, question: question,
                                         index: index, client: client)
        }
    }
}
