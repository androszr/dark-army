import SwiftUI

/// A press held for its five seconds, the rule every held press on the chat
/// screens keeps: Face ID is asked at the tap, before the hold, and declined
/// holds nothing; the ask is read again after it; the send is synchronous,
/// with no `Task` around it; the id names its action and its subject.
@MainActor
enum HeldPress {
    static func answerId(session: String, question: String) -> String {
        "answer:\(session):\(question)"
    }

    static func mergeId(card: String) -> String { "board:merge:\(card)" }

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
    @ObservedObject private var presses = LookPresses.shared
    @State private var note = ""

    private var row: (Agent, String)? { client.snapshot.agents.row(session: session) }
    private var question: AgentQuestion? { row?.0.questionList.first }

    var body: some View {
        ViewThatFits(in: .vertical) {
            content
            ScrollView { content }
        }
        .frame(maxHeight: max(160, limit))
        .lookGlass(in: RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous))
        .padding(.horizontal, 14)
        .padding(.vertical, 6)
        .onChange(of: question?.id ?? "") { _, _ in note = "" }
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
        let id = HeldPress.answerId(session: session, question: question.id)
        let options = question.options.enumerated().map { index, label in
            LookOption(id: String(index), label: CommChat.optionLabel(label),
                       detail: question.detail(at: index), recommended: index == 0)
        }
        Text(question.text)
            .lookFont(.lead)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
        if presses.current?.id == id, let press = presses.current {
            LookUndoBar(words: press.words, since: press.since) {
                presses.undo()
                PhoneAnalytics.shared.undoPressed("answer")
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
                    pick(Int(option.id) ?? 0, of: question, id: id, label: option.label)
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

    private func pick(_ index: Int, of question: AgentQuestion, id: String, label: String) {
        let session = session
        let client = client
        note = ""
        Task { @MainActor in
            let refusal = await HeldPress.press(
                id: id, words: "Answering \(label)", away: client.knowsItIsAway,
                still: {
                    client.snapshot.agents.row(session: session)?.0.questionList.first?.id
                        == question.id
                },
                send: {
                    let result = AnswerBox.sendHeld(index: index, question: question.id,
                                                    session: session, client: client)
                    if !result.ok { note = result.detail }
                })
            if !refusal.isEmpty { note = refusal }
        }
    }
}
