import Combine
import SwiftUI

/// What one ask is drawn as besides its buttons.
enum AskState: Equatable {
    /// Buttons, and the line under them where there is one.
    case open(note: String)
    /// Held with Undo; nothing has left the phone.
    case held(words: String, since: Date)
    /// Written down: only the record decides what is drawn, and there are no
    /// buttons until the Mac refuses or the phone gives up.
    case sent(words: String, line: String)
}

/// Holds, sends and undoes a press made on the Dashboard or in Needs you, and
/// the chat's single question (`MessageAsk`)
/// (`docs/phone-contract.md`, *The answer comes first*). The only sender for
/// them: a press waits five seconds in a `VerdictHold`, then is written
/// down synchronously, so nothing can lock the app between the two. Face ID
/// is asked at the press, never when the wait ends.
@MainActor
final class AskPress: ObservableObject {
    static let shared = AskPress()

    /// One dismissed row, stamped at its press: what the person dismissed,
    /// not what is listed five seconds later.
    struct Dismissal {
        let item: PhoneInboxItem
        let fields: [String: String]
        let scope: String
    }

    /// Allow and Deny, keyed by request id, as everywhere else.
    let verdicts: VerdictHold
    /// Answers, keyed by `PressID.answer`.
    let answers: VerdictHold
    let presses: LookPresses
    private let authorize: @MainActor () async -> Bool

    /// A line under one ask or row, by `noteKey`: it belongs to the ask it
    /// was about, never to the next one from the same agent.
    @Published private(set) var notes: [String: String] = [:]
    /// A parked question's note keeps its item's id as the card's question
    /// changes, so each remembers the question it is shown under: by note
    /// key, and by receipt id for the Mac's refusal.
    private var shownUnder: [String: String] = [:]
    /// The answer a held id stands for, in its label's words.
    private var labels: [String: String] = [:]
    /// The rows the held Dismiss hides.
    @Published private(set) var dismissing: [String: Dismissal] = [:]
    /// Rows just sent, hidden until the refreshed list drops them.
    @Published private var sent: Set<String> = []
    private var watching: [AnyCancellable] = []
    /// The card whose screen opens with its answer box: set by *Something
    /// else…*, read and cleared by that screen. Publishes nothing.
    var answerRequest = ""
    /// How long an answer the Mac has taken still reads as sent: the next
    /// picture can still list the question.
    static let settledFor: TimeInterval = 15
    var clock: () -> Double = { Date().timeIntervalSince1970 }

    init(verdicts: VerdictHold? = nil, answers: VerdictHold? = nil,
         presses: LookPresses? = nil,
         authorize: @escaping @MainActor () async -> Bool = {
             await RemoteAuth.shared.authorize()
         }) {
        self.verdicts = verdicts ?? .shared
        self.answers = answers ?? .answers
        self.presses = presses ?? .shared
        self.authorize = authorize
        // Pages observe this one object, so a hold made anywhere redraws both.
        for publisher in [self.verdicts.objectWillChange, self.answers.objectWillChange,
                          self.presses.objectWillChange] {
            watching.append(publisher.sink { [weak self] _ in
                self?.objectWillChange.send()
            })
        }
    }

    // MARK: - what an item is

    /// The question this entry's agent is stopped on, as the Mac lists it now.
    static func question(session: String, snapshot: Snapshot) -> AgentQuestion? {
        guard let (agent, _) = PhoneInbox.uniqueAgent(session: session,
                                                     agents: snapshot.agents)
        else { return nil }
        return agent.questionList.first { !$0.text.isEmpty }
    }

    static func shape(_ item: PhoneInboxItem, snapshot: Snapshot) -> AskShape {
        let found = PhoneInbox.uniqueAgent(session: item.sessionId, agents: snapshot.agents)
        let listed = found?.0.questionList.filter { !$0.text.isEmpty } ?? []
        let note = found?.0.interactionNote ?? ""
        return AskRules.shape(item, question: listed.first, parts: listed.count,
                              canType: found?.0.canType ?? false,
                              note: note.isEmpty ? AskRules.cannotType : note)
    }

    private static func scope(_ item: PhoneInboxItem) -> String {
        item.sessionId.isEmpty ? item.cardId : item.sessionId
    }

    /// The ask an item stands for now: its request, else its question, else
    /// the item itself.
    func noteKey(_ item: PhoneInboxItem, snapshot: Snapshot) -> String {
        // Before any reading by session: a card's session may ask something
        // of its own.
        if item.wire == .decision { return item.id }
        if !item.requestId.isEmpty { return "request:" + item.requestId }
        if let question = Self.question(session: item.sessionId, snapshot: snapshot) {
            return PressID.answer(session: item.sessionId, question: question.id)
        }
        return item.id
    }

    func note(_ item: PhoneInboxItem, snapshot: Snapshot) -> String? {
        let key = noteKey(item, snapshot: snapshot)
        if item.wire == .decision, shownUnder[key] != Self.parked(item, snapshot) {
            return nil
        }
        return notes[key]
    }

    private static func parked(_ item: PhoneInboxItem, _ snapshot: Snapshot) -> String {
        snapshot.board.cards.first { $0.id == item.cardId }?.decisionQuestion ?? ""
    }

    /// Writes a row's line, under the question the card asks now.
    private func say(_ words: String?, _ item: PhoneInboxItem, client: PhoneClient) {
        let key = noteKey(item, snapshot: client.snapshot)
        if item.wire == .decision { shownUnder[key] = Self.parked(item, client.snapshot) }
        notes[key] = words
    }

    /// The line a Needs you row or card carries below itself. A row says the
    /// press's and the Mac's; an ask says its own answer's line on the card,
    /// so only another verb's refusal (Stop, Close, Dismiss) is added here.
    func rowNote(_ item: PhoneInboxItem, client: PhoneClient) -> String? {
        let row = Self.shape(item, snapshot: client.snapshot) == .row
        if row, let own = note(item, snapshot: client.snapshot) { return own }
        // A parked question's answer is scoped to its card; Stop, Close and
        // Dismiss on the same row to its session.
        let onCard = item.wire == .decision ? client.queueNote(for: item.cardId) : nil
        guard let queued = onCard ?? client.queueNote(for: Self.scope(item))
        else { return nil }
        let action = client.receipts.receipts.first { $0.id == queued.id }?.action ?? ""
        let answers = [PhoneActions.answerQuestion, PhoneActions.answerQuestions,
                       PhoneActions.permissionVerdict, PhoneActions.boardDecisionAnswer]
        return row || !answers.contains(action) ? queued.text : nil
    }

    /// The line `rowNote` drew has been read, under the scope it came from: a
    /// parked answer's refusal is the card's, any other press's the session's.
    func readNote(_ item: PhoneInboxItem, client: PhoneClient) {
        let onCard = item.wire == .decision && client.queueNote(for: item.cardId) != nil
        client.readQueueNote(for: onCard ? item.cardId : Self.scope(item))
    }

    // MARK: - what is drawn

    func state(_ item: PhoneInboxItem, client: PhoneClient) -> AskState {
        if item.wire == .decision { return decisionState(item, client: client) }
        if item.wire == .permission {
            return permissionState(requestId: item.requestId,
                                   note: note(item, snapshot: client.snapshot) ?? "",
                                   client: client)
        }
        guard let question = Self.question(session: item.sessionId,
                                           snapshot: client.snapshot)
        else { return .open(note: note(item, snapshot: client.snapshot) ?? "") }
        return answerState(session: item.sessionId, question: question,
                           note: note(item, snapshot: client.snapshot) ?? "",
                           client: client)
    }

    /// A parked question: the card screen's own hold, then the newest answer
    /// written down for the question the card asks now.
    private func decisionState(_ item: PhoneInboxItem,
                               client: PhoneClient) -> AskState {
        if let held = presses.current,
           held.id == CardPress.id(.answer, card: item.cardId) {
            return .held(words: held.words, since: held.since)
        }
        var note = self.note(item, snapshot: client.snapshot) ?? ""
        guard let card = client.boardCard(id: item.cardId) else {
            return .open(note: note)
        }
        let mine = client.receipts.receipts.filter {
            $0.action == PhoneActions.boardDecisionAnswer && $0.fields["card_id"] == card.id
        }
        // A refusal is said under the first question it is seen with, the
        // one that replaced it included, and not under the next. That is
        // remembered only until a restart, so only a recent refusal goes to
        // a question other than its own.
        if let last = mine.max(by: { $0.createdAt < $1.createdAt }),
           last.state == .refused || last.state == .stuck {
            if shownUnder[last.id] == nil,
               last.fields["expected_decision_question"] == card.decisionQuestion
                || clock() - last.createdAt <= ReceiptLedger.refusedShown {
                shownUnder[last.id] = card.decisionQuestion
            }
            if shownUnder[last.id] == card.decisionQuestion, !last.lastError.isEmpty {
                note = last.lastError
            }
            return .open(note: note)
        }
        let receipt = mine
            .filter { $0.fields["expected_decision_question"] == card.decisionQuestion }
            .max { $0.createdAt < $1.createdAt }
        let answer = receipt?.fields["answer"] ?? ""
        let label = card.decisionChoices?.options.first { $0.answer == answer }?.label
        let words = AskRules.heldAnswer(label: label ?? answer)
        // Past the settling time the buttons come back, so the same question
        // asked again is never stuck.
        if let receipt, receipt.state == .done,
           Date().timeIntervalSince1970 - receipt.acceptedAt < Self.settledFor {
            return .sent(words: words, line: AskRules.sentWaiting)
        }
        return recorded(receipt, words: words, note: note)
    }

    /// The same by its session, for a screen with no inbox entry.
    func answerState(session: String, question: AgentQuestion, note: String = "",
                     client: PhoneClient) -> AskState {
        let id = PressID.answer(session: session, question: question.id)
        if let index = answers.behavior(for: id), let since = answers.since(for: id) {
            return .held(words: AskRules.heldAnswer(label: labels[id]
                            ?? label(question, index: index)), since: since)
        }
        let receipt = client.receipts.receipts
            .filter {
                $0.scope == session
                    && ($0.action == PhoneActions.answerQuestion
                        || $0.action == PhoneActions.answerQuestions)
                    && $0.fields["question_id"] == question.id
            }
            .max { $0.createdAt < $1.createdAt }
        let words = AskRules.heldAnswer(
            label: label(question, index: receipt?.fields["option_index"] ?? ""))
        return recorded(receipt, words: words, note: note)
    }

    /// The line under the chat's question: the press's own, else why the last
    /// answer to it did not go, in the Mac's words where the Mac said no.
    func answerNote(session: String, question: String, client: PhoneClient) -> String {
        let id = PressID.answer(session: session, question: question)
        if let own = notes[id], !own.isEmpty { return own }
        let last = client.receipts.receipts
            .filter {
                $0.scope == session
                    && ($0.action == PhoneActions.answerQuestion
                        || $0.action == PhoneActions.answerQuestions)
                    && $0.fields["question_id"] == question
            }
            .max { $0.createdAt < $1.createdAt }
        guard let last, last.state == .refused || last.state == .stuck else { return "" }
        return last.lastError
    }

    /// A permission by its request id: the sheet's and the cards' one state.
    func permissionState(requestId: String, note: String = "",
                         client: PhoneClient) -> AskState {
        let tool = client.snapshot.permissions
            .first { $0.requestId == requestId }?.toolName ?? ""
        if let behavior = verdicts.behavior(for: requestId),
           let since = verdicts.since(for: requestId) {
            return .held(words: AskRules.heldPermission(behavior: behavior, tool: tool),
                         since: since)
        }
        let receipt = client.receipts.receipts
            .filter {
                $0.action == PhoneActions.permissionVerdict
                    && $0.fields["request_id"] == requestId
            }
            .max { $0.createdAt < $1.createdAt }
        let words = AskRules.heldPermission(
            behavior: receipt?.fields["behavior"] ?? "", tool: tool)
        return recorded(receipt, words: words,
                        note: note.isEmpty ? notes["request:" + requestId] ?? "" : note)
    }

    private func recorded(_ receipt: Receipt?, words: String,
                          note: String) -> AskState {
        guard let receipt else { return .open(note: note) }
        switch receipt.state {
        case .queued: return .sent(words: words, line: AskRules.notGoneYet)
        case .sending, .sent: return .sent(words: words, line: AskRules.goingOut)
        case .accepted: return .sent(words: words, line: AskRules.sentWaiting)
        case .refused, .stuck:
            return .open(note: receipt.lastError.isEmpty ? note : receipt.lastError)
        case .done: return .open(note: note)
        }
    }

    private func label(_ question: AgentQuestion, index: String) -> String {
        let options = AskRules.options(question)
        guard let at = Int(index), options.indices.contains(at) else {
            return "your answer"
        }
        return options[at].label
    }

    // MARK: - the presses

    /// False where a press from away was declined at the sheet. The chat's
    /// permission card asks through this too, before its hold.
    func passes(_ client: PhoneClient) async -> Bool {
        if !client.knowsItIsAway { return true }
        return await authorize()
    }

    func answer(_ item: PhoneInboxItem, question: AgentQuestion, index: Int,
                client: PhoneClient) async {
        await answer(session: item.sessionId, under: item.id, question: question,
                     index: index, client: client)
    }

    /// The same press by its session: the chat's question has no inbox entry,
    /// so `itemId` is empty there. One hold for every screen that asks it.
    func answer(session: String, under itemId: String = "", question: AgentQuestion,
                index: Int, client: PhoneClient) async {
        let id = PressID.answer(session: session, question: question.id)
        guard answers.behavior(for: id) == nil else { return }
        let key = id
        guard await passes(client) else {
            notes[key] = ReceiptLedger.faceNeededLine
            return
        }
        // Read again: the sheet may have stood while the Mac moved on.
        guard answers.behavior(for: id) == nil,
              Self.stillAsks(question, session: session, client: client)
        else { return }
        notes[key] = nil
        notes[itemId] = nil
        labels[id] = label(question, index: String(index))
        answers.hold(requestId: id, behavior: String(index)) { [weak self, weak client] in
            guard let self, let client else { return }
            guard Self.stillAsks(question, session: session, client: client) else {
                // Under the item only while nothing new is asked; a newer
                // question never wears the old one's line.
                let gone = Self.question(session: session,
                                         snapshot: client.snapshot) == nil
                self.notes[gone ? itemId : key] = AskRules.answeredAlready
                return
            }
            let result = AnswerBox.sendHeld(index: index, question: question.id,
                                            session: session, client: client)
            self.notes[key] = result.ok ? nil : result.detail
        }
    }

    /// One press on a parked question's choice, under the card screen's own
    /// hold. `card` is the one the button was drawn from: its question is the
    /// echo, and nothing is sent where the card asks something else by then.
    func answerDecision(_ item: PhoneInboxItem, card: BoardCard, option: Int,
                        client: PhoneClient) async {
        guard let choices = card.decisionChoices,
              choices.options.indices.contains(option) else { return }
        let key = item.id, choice = choices.options[option]
        guard await passes(client) else {
            say(ReceiptLedger.faceNeededLine, item, client: client)
            return
        }
        // Read again: the sheet may have stood while the Mac moved on.
        guard Self.stillParked(card, client: client) else {
            say(AskRules.answeredAlready, item, client: client)
            return
        }
        notes[key] = nil
        PhoneAnalytics.shared.cardVerbPressed(.answer, from: "needs_you",
                                              state: .needsAnswer)
        let fields = PhoneCardAck.decisionAnswerFields(card, answer: choice.answer)
        presses.press(id: CardPress.id(.answer, card: card.id),
                      words: AskRules.heldAnswer(label: choice.label)) {
            [weak self, weak client] in
            guard let self, let client else { return }
            guard Self.stillParked(card, client: client) else {
                self.say(AskRules.answeredAlready, item, client: client)
                return
            }
            let result = client.enqueueHeld(action: PhoneActions.boardDecisionAnswer,
                                            fields: fields, scope: card.id)
            self.say(result.ok ? nil : result.detail, item, client: client)
        }
    }

    private static func stillParked(_ drawn: BoardCard, client: PhoneClient) -> Bool {
        guard let now = client.boardCard(id: drawn.id) else { return false }
        return now.decisionDue && now.decisionQuestion == drawn.decisionQuestion
    }

    /// Every answer of a walked dialog, held once and sent as one request.
    func answerAll(session: String, question: AgentQuestion, indexes: String,
                   count: Int, client: PhoneClient) async {
        let id = PressID.answer(session: session, question: question.id)
        guard answers.behavior(for: id) == nil else { return }
        guard await passes(client) else {
            notes[id] = ReceiptLedger.faceNeededLine
            return
        }
        guard answers.behavior(for: id) == nil,
              Self.stillAsks(question, session: session, client: client)
        else { return }
        notes[id] = nil
        labels[id] = count == 1 ? "1 answer" : "\(count) answers"
        answers.hold(requestId: id, behavior: indexes) { [weak self, weak client] in
            guard let self, let client else { return }
            guard Self.stillAsks(question, session: session, client: client) else {
                self.notes[id] = AskRules.answeredAlready
                return
            }
            let result = AnswerBox.sendHeldAll(indexes: indexes, question: question.id,
                                               session: session, client: client)
            self.notes[id] = result.ok ? nil : result.detail
            if result.ok {
                client.answerDrafts.clear(AnswerDrafts.key(sessionId: session,
                                                           questionId: question.id))
            }
        }
    }

    private static func stillAsks(_ question: AgentQuestion, session: String,
                                  client: PhoneClient) -> Bool {
        guard let now = Self.question(session: session, snapshot: client.snapshot)
        else { return false }
        return now.id == question.id && now.text == question.text
    }

    func verdict(_ item: PhoneInboxItem, behavior: String,
                 client: PhoneClient) async {
        // Under the agent's key: the ask's own entry goes with the ask.
        await verdict(requestId: item.requestId, under: item.target.key,
                      scope: Self.scope(item), behavior: behavior, client: client)
    }

    /// The same press by its request, for the agent sheet.
    func verdict(requestId: String, under itemId: String = "", scope: String,
                 behavior: String, client: PhoneClient) async {
        guard verdicts.behavior(for: requestId) == nil else { return }
        let key = "request:" + requestId
        guard await passes(client) else {
            notes[key] = ReceiptLedger.faceNeededLine
            return
        }
        guard verdicts.behavior(for: requestId) == nil,
              client.snapshot.permissions.contains(where: { $0.requestId == requestId })
        else { return }
        notes[key] = nil
        notes[itemId] = nil
        verdicts.hold(requestId: requestId, behavior: behavior) { [weak self, weak client] in
            guard let self, let client else { return }
            guard client.snapshot.permissions.contains(where: { $0.requestId == requestId })
            else {
                self.notes[itemId.isEmpty ? key : itemId] = AskRules.answeredAlready
                return
            }
            let result = client.enqueueHeld(
                action: PhoneActions.permissionVerdict,
                fields: ["request_id": requestId, "behavior": behavior],
                scope: scope)
            self.notes[key] = result.ok ? nil : result.detail
        }
    }

    /// Undo on a held permission, by its request.
    func undoVerdict(requestId: String) {
        guard let behavior = verdicts.behavior(for: requestId) else { return }
        verdicts.undo(requestId: requestId)
        PhoneAnalytics.shared.undoPressed(behavior == "allow" ? "allow" : "deny")
    }

    /// Undo on a held card: the press is dropped unsent.
    func undo(_ item: PhoneInboxItem, client: PhoneClient) {
        if item.wire == .decision {
            guard presses.current?.id == CardPress.id(.answer, card: item.cardId)
            else { return }
            presses.undo()
            PhoneAnalytics.shared.undoPressed("answer")
            return
        }
        if item.wire == .permission {
            undoVerdict(requestId: item.requestId)
            return
        }
        guard let question = Self.question(session: item.sessionId,
                                           snapshot: client.snapshot) else { return }
        undoAnswer(session: item.sessionId, question: question.id)
    }

    /// Undo on a held answer, by the question it was for.
    func undoAnswer(session: String, question: String) {
        let id = PressID.answer(session: session, question: question)
        guard answers.behavior(for: id) != nil else { return }
        answers.undo(requestId: id)
        PhoneAnalytics.shared.undoPressed("answer")
    }

    // MARK: - dismiss

    /// Hides `items` behind one Undo. A second dismiss within the wait joins
    /// the first under the same id, with a fresh five seconds.
    func dismiss(_ items: [PhoneInboxItem], client: PhoneClient) async {
        // Stamped at the press, before any sheet.
        let fresh = items.map { item in
            Dismissal(item: item,
                      fields: ["key": item.target.key, "kind": item.wire.name,
                               "fingerprint": PhoneInbox.fingerprint(
                                   item, snapshot: client.snapshot)],
                      scope: Self.scope(item))
        }
        guard !fresh.isEmpty else { return }
        guard await passes(client) else {
            for row in fresh {
                say(ReceiptLedger.faceNeededLine, row.item, client: client)
            }
            return
        }
        if presses.current?.id != PressID.dismiss { dismissing = [:] }
        for row in fresh {
            dismissing[row.item.id] = row
            notes[noteKey(row.item, snapshot: client.snapshot)] = nil
        }
        let batch = Array(dismissing.values)
        let words = batch.count == 1 ? "Hidden: 1 item" : "Hidden: \(batch.count) items"
        presses.press(id: PressID.dismiss, words: words) { [weak self, weak client] in
            guard let self, let client else { return }
            self.send(batch, client: client)
        }
    }

    private func send(_ batch: [Dismissal], client: PhoneClient) {
        dismissing = [:]
        var landed: Set<String> = []
        for row in batch {
            let result = client.enqueueHeld(action: PhoneActions.inboxAck,
                                            fields: row.fields, scope: row.scope)
            if result.ok {
                landed.insert(row.item.id)
            } else {
                say(result.detail, row.item, client: client)
            }
        }
        guard !landed.isEmpty else { return }
        // One tap for the whole batch.
        Haptics.success()
        sent.formUnion(landed)
        Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: 3_000_000_000)
            self?.sent.subtract(landed)
        }
    }

    func undoDismiss() {
        guard presses.current?.id == PressID.dismiss else { return }
        presses.undo()
        dismissing = [:]
        PhoneAnalytics.shared.undoPressed("dismiss")
    }

    /// How many entries still wait: the one list less what a Dismiss hides,
    /// so a page never counts an entry it does not draw.
    func waitingCount(_ client: PhoneClient) -> Int {
        client.needsYouCount
            - client.decisionItems.filter { isHidden($0, client: client) }.count
    }

    func isHidden(_ item: PhoneInboxItem, client: PhoneClient) -> Bool {
        if presses.current?.id == PressID.dismiss, dismissing[item.id] != nil { return true }
        if sent.contains(item.id) { return true }
        let acks = client.receipts.receipts.filter {
            $0.action == PhoneActions.inboxAck && $0.fields["key"] == item.target.key
        }
        guard let last = acks.max(by: { $0.createdAt < $1.createdAt }),
              Receipt.unresolved.contains(last.state) || last.state == .accepted
        else { return false }
        return last.fields["fingerprint"]
            == PhoneInbox.fingerprint(item, snapshot: client.snapshot)
    }
}
