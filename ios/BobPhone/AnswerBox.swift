import SwiftUI

/// The one place that decides how a waiting agent is answered.
///
/// The agent sheet and its chat draw this box; the Dashboard and Needs you
/// draw `AskCard` and send a held answer through `sendHeld`, so this stays the
/// one file that posts an answer. What it draws, on the new look:
///
/// 1. A one-question `AskUserQuestion` dialog **and** a terminal the Mac can
///    type into (`can_type`): the question, the offered answers and
///    "Something else…", which opens a box for the person's own words. A tap
///    is held five seconds with Undo where the options stood (`AskPress`).
/// 2. A dialog of **several** questions, or one that takes several answers:
///    one question at a time ("1 of 3"), Back to change a pick, tick rows and
///    Next where several may be right, and **one** "Send answers" at the end.
///    The terminal's dialog advances on Enter and digits address the question
///    currently shown, so the only meaningful act is every answer, in order,
///    in one burst (the plural answer verb). That send is held with Undo too.
/// 3. Either dialog with `can_type` false: the answers as words and one line
///    saying why there is no button. A button that would be refused every
///    time is worse than no button.
/// 4. A turn that ended offering `reply_options` (`bob-actions`): those
///    labels as buttons, sent through `reply`. A different mechanism from the
///    dialog options entirely, a channel push with its own caps.
///
/// Free text to an agent is typed in its chat, never here.
///
/// The refusal note is the Mac's own sentence, verbatim: the refusals in
/// both of `BobDaemon`'s answer verbs are written for a human to read.
@MainActor
struct AnswerBox: View {
    enum Part { case sheet }

    let agent: Agent
    /// Whether this session is at the end of a turn in the *current* snapshot.
    /// Gates the reply buttons only: a live dialog is answerable regardless.
    let stopped: Bool
    @ObservedObject var client: PhoneClient
    /// The dialog picks, shared across every box drawing this question, so
    /// picks made on one screen show on the other.
    @ObservedObject private var drafts: AnswerDrafts
    @ObservedObject private var press = AskPress.shared
    let part: Part

    init(agent: Agent, stopped: Bool, client: PhoneClient, part: Part = .sheet) {
        self.agent = agent
        self.stopped = stopped
        self.client = client
        self.part = part
        self.drafts = client.answerDrafts
    }

    /// This box's own sentence: an immediate refusal, the Mac's later one, or
    /// that the question was already answered.
    @State private var note = ""
    /// Which of the reply buttons made the press that is in play.
    @State private var sendingKey: String?
    /// The options' own height, which the Undo bar keeps while they are held.
    @State private var optionsHeight: CGFloat = 0
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    private var draftKey: String {
        AnswerDrafts.key(sessionId: agent.sessionId, questionId: agent.question.id)
    }

    /// "Something else…" is open.
    private var writing: Bool { drafts.entry(draftKey).writing }
    private var choices: [Int: Set<Int>] { drafts.entry(draftKey).choices }
    private var questions: [AgentQuestion] { agent.questionList }
    /// Whether this dialog is walked one question at a time.
    private var walked: Bool { questions.count > 1 || agent.question.multiSelect }
    private var step: Int {
        min(max(0, drafts.entry(draftKey).step), max(0, questions.count - 1))
    }
    private var pressId: String {
        PressID.answer(session: agent.sessionId, question: agent.question.id)
    }
    /// The question this box draws, for "it changed under a held answer".
    private var asked: AskedQuestion {
        AskedQuestion(id: agent.question.id, text: agent.question.text)
    }

    private struct AskedQuestion: Equatable {
        let id: String
        let text: String
    }

    private var busy: Bool { client.queueMark(for: agent.sessionId) != nil }

    /// The word the pressed control wears while its press is in play.
    private var mark: String { client.queueMark(for: agent.sessionId) ?? "SENDING…" }
    private var spokenMark: String { Receipt.spoken(mark: mark) }

    /// Which control a press in play belongs to: the box's own memory, else
    /// the queued press itself (`AnswerPressKey`), so a rebuilt box still
    /// marks the button that was pressed.
    private var pressedKey: String? {
        if let sendingKey { return sendingKey }
        guard let receipt = client.queuedReceipt(for: agent.sessionId) else { return nil }
        return AnswerPressKey.key(action: receipt.action, fields: receipt.fields,
                                  questionId: agent.question.id,
                                  replyOptions: agent.replyOptions)
    }

    private func sending(_ key: String) -> Bool { pressedKey == key && busy }

    /// The line under the answers: this box's own, else why the last answer
    /// to this question did not go.
    private var shownNote: String {
        if !note.isEmpty { return note }
        guard !agent.question.text.isEmpty else { return "" }
        return press.answerNote(session: agent.sessionId, question: agent.question.id,
                                client: client)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            sheetParts
            if !shownNote.isEmpty { line(shownNote, ink: Look.warning) }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .onChange(of: asked) { old, new in
            if old != new { questionChanged(from: old) }
        }
        .onChange(of: busy) { _, inPlay in
            if !inPlay { sendingKey = nil }
            takeNote()
        }
        .onAppear {
            client.restoreOwnWords(session: agent.sessionId, question: agent.question.id)
            // A refusal that landed while this box was not on screen is
            // still the Mac's last word about this agent: drawn is read.
            takeNote()
        }
    }

    /// A new question replaced the one drawn. A press still held for the old
    /// one is dropped unsent and said so.
    private func questionChanged(from old: AskedQuestion) {
        let id = PressID.answer(session: agent.sessionId, question: old.id)
        if press.answers.behavior(for: id) != nil {
            press.answers.undo(requestId: id)
            note = AskRules.answeredAlready
        } else {
            note = ""
        }
        drafts.reset(sessionId: agent.sessionId, keepingQuestionId: agent.question.id)
    }

    @ViewBuilder
    private var sheetParts: some View {
        let question = agent.question
        if !question.options.isEmpty {
            if !agent.canType {
                captions
            } else {
                switch press.answerState(session: agent.sessionId, question: question,
                                         client: client) {
                case .held(let words, let since):
                    if !walked { questionText(question.text) }
                    LookUndoBar(words: words, since: since) {
                        press.undoAnswer(session: agent.sessionId, question: question.id)
                    }
                    .frame(minHeight: optionsHeight, alignment: .center)
                case .sent(let words, let sentLine):
                    questionText(question.text)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(words)
                            .lookFont(.strong)
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                        line(sentLine, ink: Look.muted)
                    }
                    .accessibilityElement(children: .combine)
                case .open:
                    if walked {
                        walk
                    } else {
                        single
                    }
                }
            }
        } else if !question.text.isEmpty {
            questionText(question.text)
        }
        if question.options.isEmpty, stopped, agent.channel, !agent.replyOptions.isEmpty {
            replyButtons
        }
        if !question.text.isEmpty, !agent.interactionNote.isEmpty {
            line(agent.interactionNote, ink: Look.muted)
        }
        if !agent.askNote.isEmpty { line(agent.askNote, ink: Look.muted) }
    }

    private func questionText(_ words: String) -> some View {
        Text(words)
            .lookFont(.lead, .bold)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityAddTraits(.isHeader)
            .lookProbe("agent.question")
    }

    private func line(_ words: String, ink: LookColor) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
    }

    private static func offered(_ question: AgentQuestion) -> [LookOption] {
        AskRules.options(question).enumerated().map { index, words in
            LookOption(id: String(index), label: words.label, detail: words.detail,
                       recommended: words.recommended)
        }
    }

    // MARK: - One question, one answer

    @ViewBuilder
    private var single: some View {
        let question = agent.question
        let options = Self.offered(question)
        questionText(question.text)
        if writing {
            ownWordsBox
        } else {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                ForEach(Array(options.enumerated()), id: \.offset) { index, option in
                    LookOptionButton(option: option,
                                     look: LookOptionButton.look(of: option, in: options,
                                                                 chosen: nil)) {
                        choose(index, of: question)
                    }
                    .lookProbe("agent.option.\(index)")
                }
                LookOptionButton(option: LookOption(id: "other",
                                                    label: "Something else\u{2026}",
                                                    detail: "", recommended: false),
                                 look: .plain) { drafts.setWriting(draftKey, true) }
                    .lookProbe("agent.other")
            }
            .onGeometryChange(for: CGFloat.self) { $0.size.height } action: {
                optionsHeight = $0
            }
        }
    }

    private func choose(_ index: Int, of question: AgentQuestion) {
        let session = agent.sessionId
        let client = client
        note = ""
        Task { @MainActor in
            await AskPress.shared.answer(session: session, question: question,
                                         index: index, client: client)
        }
    }

    /// The typed words live beside the picks, not in this view: the sheet is
    /// rebuilt when a page behind it closes. `setOwnWords` saves them too.
    private var ownWords: String { drafts.entry(draftKey).words }
    private var ownWordsText: Binding<String> {
        let key = draftKey
        let drafts = drafts
        let client = client
        let session = agent.sessionId
        let question = agent.question.id
        return Binding(get: { drafts.entry(key).words },
                       set: { client.setOwnWords($0, session: session, question: question) })
    }

    private var trimmedWords: String {
        ownWords.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private var ownWordsBox: some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            LookField("Your answer", text: ownWordsText, many: true,
                      mic: "answer:\(agent.sessionId)")
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: Look.Size.gap) {
                DecryptButton("Show the options") {
                    DictationEngine.shared.stop()
                    drafts.setWriting(draftKey, false)
                }
                .buttonStyle(.look(.plain, wide: true))
                DecryptButton("Send") { sendOwnWords() }
                    .buttonStyle(.look(.main, wide: true))
                    .disabled(trimmedWords.isEmpty)
                    .accessibilityLabel("Send this answer")
            }
        }
    }

    private func sendOwnWords() {
        // The microphone is never left running behind a sent answer.
        DictationEngine.shared.stop()
        let text = trimmedWords
        guard !text.isEmpty else { return }
        let question = agent.question
        let session = agent.sessionId
        let client = client
        Task { @MainActor in
            let refused = await Self.answerInOwnWords(text: text, question: question,
                                                      session: session, client: client)
            note = refused
            if refused.isEmpty {
                client.clearOwnWords(session: session, question: question.id)
            }
        }
    }

    // MARK: - Several questions, or several answers

    @ViewBuilder
    private var walk: some View {
        let list = questions
        let index = step
        if list.indices.contains(index) {
            let question = list[index]
            let options = Self.offered(question)
            let picked = choices[index] ?? []
            let last = index == list.count - 1
            let parts = [list.count > 1 ? AgentSheetLead.step(index, of: list.count) : "",
                         question.header,
                         question.multiSelect ? Self.multiSelectHint : ""]
            let heading = parts.filter { !$0.isEmpty }.joined(separator: " · ")
            if !heading.isEmpty { line(heading, ink: Look.muted) }
            questionText(question.text)
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                ForEach(Array(options.enumerated()), id: \.offset) { at, option in
                    let ticked = picked.contains(at)
                    LookOptionButton(option: option, look: ticked ? .chosen : .plain,
                                     checked: ticked) {
                        note = ""
                        drafts.pick(draftKey, question: index, option: at,
                                    multi: question.multiSelect)
                        if !question.multiSelect, !last {
                            drafts.setStep(draftKey, index + 1)
                        }
                    }
                    .lookProbe("agent.option.\(at)")
                }
            }
            .onGeometryChange(for: CGFloat.self) { $0.size.height } action: {
                optionsHeight = $0
            }
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: Look.Size.gap) {
                if index > 0 {
                    DecryptButton("Back") { drafts.setStep(draftKey, index - 1) }
                        .buttonStyle(.look(.plain, wide: true))
                        .accessibilityLabel("Back to the question before")
                }
                if last {
                    DecryptButton("Send answers") { sendAnswers() }
                        .buttonStyle(.look(.main, wide: true))
                        .disabled(!complete)
                        .lookProbe("agent.send")
                } else if question.multiSelect || !picked.isEmpty {
                    DecryptButton("Next") { drafts.setStep(draftKey, index + 1) }
                        .buttonStyle(.look(.main, wide: true))
                        .disabled(picked.isEmpty)
                }
            }
        }
    }

    /// The words on a multi-select question's heading; `NeedsYouView` draws
    /// the same ones.
    static let multiSelectHint = "pick any that apply"

    /// Every question has at least one pick.
    private var complete: Bool {
        questions.indices.allSatisfy { !(choices[$0] ?? []).isEmpty }
    }

    /// One group per question in dialog order, each ascending, comma-joined,
    /// a multi-select question's picks `+`-joined. The Mac re-checks the
    /// count, every index and every group's shape before typing.
    static func optionIndexes(_ choices: [Int: Set<Int>], count: Int) -> String? {
        let ordered: [[Int]] = (0..<count).map { (choices[$0] ?? []).sorted() }
        guard count > 0, ordered.allSatisfy({ !$0.isEmpty }) else { return nil }
        return ordered.map { $0.map(String.init).joined(separator: "+") }
            .joined(separator: ",")
    }

    private func sendAnswers() {
        let question = agent.question
        let count = questions.count
        guard let indexes = Self.optionIndexes(choices, count: count) else { return }
        let session = agent.sessionId
        let client = client
        note = ""
        Task { @MainActor in
            await AskPress.shared.answerAll(session: session, question: question,
                                            indexes: indexes, count: count,
                                            client: client)
        }
    }

    // MARK: - No way to type

    @ViewBuilder
    private var captions: some View {
        ForEach(Array(questions.enumerated()), id: \.offset) { at, question in
            if questions.count > 1 {
                line(AgentSheetLead.step(at, of: questions.count), ink: Look.muted)
            }
            questionText(question.text)
            ForEach(Array(Self.offered(question).enumerated()),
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
                .accessibilityElement(children: .combine)
            }
        }
        if agent.interactionNote.isEmpty {
            line(AskRules.cannotType, ink: Look.muted)
        }
    }

    // MARK: - Reply buttons

    private var replyButtons: some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            ForEach(agent.replyOptions, id: \.self) { label in
                DecryptButton(sending("reply:\(label)") ? mark : label) {
                    sendReply(label)
                }
                .buttonStyle(.look(.plain, wide: true))
                .accessibilityLabel(sending("reply:\(label)")
                                    ? spokenMark : "Reply: \(label)")
            }
        }
    }

    private func sendReply(_ label: String) {
        let session = agent.sessionId
        let client = client
        Task { @MainActor in
            let result = await Self.queue(client: client, action: PhoneActions.reply,
                                          fields: ["session_id": session, "text": label],
                                          scope: session)
            if result.ok {
                sendingKey = busy ? "reply:\(label)" : nil
                note = ""
            } else if !result.detail.isEmpty {
                note = result.detail
            }
        }
    }

    /// The session's note is one per scope: this box takes the refusal of an
    /// **answer or reply** (`QueueNote.isAnswer`) and leaves every other
    /// verb's to the screen around it. Reading is drawing.
    private func takeNote() {
        guard let queued = client.queueNote(for: agent.sessionId),
              queued.isAnswer else { return }
        client.keepRefusedWords(queued, agent: agent)
        note = queued.text
        client.readQueueNote(for: agent.sessionId)
    }
}


extension AnswerBox {
    /// The one seam every press of this box rides: queued, scoped to the
    /// session.
    @MainActor
    static func queue(client: PhoneClient, action: String, fields: [String: String],
                      scope: String) async -> PhoneActionResult {
        // The later press wins: an answer still held on the Dashboard or in
        // Needs you is dropped unsent, so two answers never leave.
        if action == PhoneActions.answerQuestion || action == PhoneActions.answerQuestions {
            VerdictHold.answers.drop(prefix: PressID.answerPrefix(session: scope))
        }
        return await client.enqueue(action: action, fields: fields, scope: scope)
    }

    /// A held list answer whose five seconds are over (`AskPress`):
    /// synchronous, so it is written while the unlock is in force.
    @MainActor
    static func sendHeld(index: Int, question: String, session: String,
                         client: PhoneClient) -> PhoneActionResult {
        client.enqueueHeld(action: PhoneActions.answerQuestion,
                           fields: pickFields(index: index, question: question,
                                              session: session),
                           scope: session)
    }

    /// The same for every answer of a walked dialog, one request.
    @MainActor
    static func sendHeldAll(indexes: String, question: String, session: String,
                            client: PhoneClient) -> PhoneActionResult {
        client.enqueueHeld(action: PhoneActions.answerQuestions,
                           fields: ["session_id": session, "question_id": question,
                                    "option_indexes": indexes],
                           scope: session)
    }

    /// A spoken pick in the Chief Agent's chat (`ChiefTalkRules`): the very
    /// press an option button makes, so this stays the one file that posts
    /// the verb. Answers the Mac's refusal in words, `""` when it went.
    @MainActor
    static func pickByVoice(index: Int, question: AgentQuestion, session: String,
                            client: PhoneClient) async -> String {
        let result = await queue(
            client: client, action: PhoneActions.answerQuestion,
            fields: pickFields(index: index, question: question.id, session: session),
            scope: session)
        return result.ok ? "" : result.detail
    }

    private static func pickFields(index: Int, question: String,
                                   session: String) -> [String: String] {
        ["session_id": session, "question_id": question,
         "option_index": String(index)]
    }

    /// Whether a press on a session's scope is an answer to its question.
    static func isAnswer(_ action: String?) -> Bool {
        action == PhoneActions.answerQuestion
    }

    /// The same pick from a press held with Undo (the card's bar): sent with
    /// no wait, and dropped where the session has moved on to another
    /// question, because `option_index` belongs to `question_id`. An answer
    /// to the same question held or written down elsewhere since this press
    /// is the later one and wins: this one is dropped, said by nobody.
    @MainActor
    @discardableResult
    static func pick(index: Int, question: AgentQuestion, session: String,
                     client: PhoneClient) -> PhoneActionResult {
        guard let (agent, _) = client.fleetRow(session: session),
              agent.question.id == question.id,
              agent.question.options == question.options else {
            return PhoneActionResult(ok: false, detail: "This was already answered.")
        }
        let answered = client.receipts.receipts.contains {
            $0.scope == session && isAnswer($0.action)
                && $0.fields["question_id"] == question.id
                && (Receipt.unresolved.contains($0.state) || $0.state == .accepted)
        }
        if answered || VerdictHold.answers.holds(prefix: PressID.answerPrefix(session: session)) {
            return PhoneActionResult(ok: true, detail: "")
        }
        return sendHeld(index: index, question: question.id, session: session,
                        client: client)
    }

    /// A line that matches none of his options, answered in the person's own
    /// words: the same verb with `other_text` and no `option_index`. The Mac
    /// types it into the dialog's free-text row after re-checking the
    /// question. Answers the Mac's refusal in words, `""` when it went.
    @MainActor
    static func answerInOwnWords(text: String, question: AgentQuestion, session: String,
                                 client: PhoneClient) async -> String {
        let result = await queue(
            client: client, action: PhoneActions.answerQuestion,
            fields: ["session_id": session, "question_id": question.id,
                     "other_text": text],
            scope: session)
        return result.ok ? "" : result.detail
    }
}

/// The control a queued press belongs to, read off the press itself. Pure. A
/// press for another question, or a verb this box does not draw, belongs to
/// none of its controls.
enum AnswerPressKey {
    static func key(action: String, fields: [String: String],
                    questionId: String, replyOptions: [String]) -> String? {
        switch action {
        case PhoneActions.answerQuestion:
            guard fields["question_id"] == questionId,
                  let index = fields["option_index"], Int(index) != nil
            else { return nil }
            return "opt:\(index)"
        case PhoneActions.answerQuestions:
            return "all"
        case PhoneActions.reply:
            let text = fields["text"] ?? ""
            return replyOptions.contains(text) ? "reply:\(text)" : "send"
        default:
            return nil
        }
    }
}
