import SwiftUI

/// **The Chief Agent's own question, on the Chief tab.** The tab's list is the
/// queue of questions delegates put to him (`mission.chief_asks`); his own
/// question to the person — a question card, a dialog, a turn that ends on a
/// question — lives in his session row instead (`agents.waiting`). It stands
/// above the column's Queue | Chat switch, and is asked once there
/// (`MissionChatPane.showsAskDock`); his own page asks it in the chat's dock,
/// or first on the Queue side.
enum ChiefOwnQuestionRules {
    /// His session's waiting row, when one of the Chief tabs is waiting.
    static func row(waiting: [Agent], chiefIds: Set<String>) -> Agent? {
        guard !chiefIds.isEmpty else { return nil }
        return waiting.first { chiefIds.contains($0.sessionId) }
    }

    static func row(in snapshot: Snapshot) -> Agent? {
        row(waiting: snapshot.agents.waiting,
            chiefIds: Set(snapshot.mission.tabs.filter(\.chief).map(\.sessionId)
                .filter { !$0.isEmpty }))
    }

    /// His question as the question card draws it, nil where his turn ended
    /// on words alone.
    static func ask(in snapshot: Snapshot) -> Ask? {
        guard let row = row(in: snapshot),
              var ask = AskModel.ask(session: row.sessionId, in: snapshot) else { return nil }
        ask.who = "The Chief Agent"
        return ask
    }

    /// The words to show: the dialog's question, else the permission note,
    /// else his own one-line summary, else the tail of his closing words.
    static func text(question: String, askNote: String, summary: String,
                     lastText: String) -> String {
        for candidate in [question, askNote, summary] {
            let t = candidate.trimmingCharacters(in: .whitespacesAndNewlines)
            if !t.isEmpty { return t }
        }
        let tail = lastText.trimmingCharacters(in: .whitespacesAndNewlines)
        if tail.isEmpty { return fallback }
        return tail.count > maxTail ? "\u{2026}" + String(tail.suffix(maxTail)) : tail
    }

    static func text(_ agent: Agent) -> String {
        text(question: agent.question.text, askNote: agent.askNote,
             summary: agent.lastSummary, lastText: agent.lastText)
    }

    static let maxTail = 400
    static let heading = "The Chief Agent is waiting on you"
    static let fallback = "He is waiting on you in his conversation."
    static let openLabel = "Answer in his conversation"
}

/// His question at the top of his column: the one question card, or the
/// words he ended on and the way to his conversation.
struct ChiefOwnQuestion: View {
    @ObservedObject var client: DaemonClient
    let onOpen: () -> Void
    @ObservedObject var presses: AskPresses = .shared
    @ObservedObject var desk: ChiefQueueDesk = .shared

    var body: some View {
        if let agent = ChiefOwnQuestionRules.row(in: client.snapshot) {
            Group {
                if let ask = ChiefOwnQuestionRules.ask(in: client.snapshot) {
                    AskCard(ask: ask, from: .queue, open: { _ in onOpen() },
                            draft: Binding(get: { desk.words[ask.proof] ?? "" },
                                           set: { desk.words[ask.proof] = $0 }),
                            presses: presses)
                        .id(ask.proof)
                } else {
                    LookCard(needsYou: true) {
                        VStack(alignment: .leading, spacing: 9) {
                            LookAskHead(face: Cast.character(for: agent),
                                        who: ChiefOwnQuestionRules.heading, place: agent.project)
                            LookReadWords(ChiefOwnQuestionRules.text(agent))
                                .lookFont(.body)
                                .foregroundStyle(Look.text)
                                .fixedSize(horizontal: false, vertical: true)
                            LookVerbButton(verb: LookVerb(
                                id: "own-open", title: ChiefOwnQuestionRules.openLabel,
                                role: .outlined, action: onOpen))
                        }
                    }
                }
            }
            .environment(\.lookWordsSelect, true)
            .padding(.horizontal, 12)
            .padding(.top, 12)
        }
    }
}

/// His question, and each answer of his that its question did not wait for,
/// wherever either side of the switch shows. With `room` it takes at most that
/// much height and scrolls within itself past it, so the switch stays in the
/// window.
struct ChiefQuestionSlot: View {
    @ObservedObject var client: DaemonClient
    let shows: Bool
    let onOpen: () -> Void
    var room: CGFloat?
    @ObservedObject var presses: AskPresses = .shared

    @State private var tall: CGFloat = 0

    private var own: Ask? { ChiefOwnQuestionRules.ask(in: client.snapshot) }

    /// Answers given to his own question that is no longer the one asked.
    private var leftBehind: [Ask] {
        let now = own.map { [$0.id] } ?? []
        return presses.kept(besides: Set(now), inQueue: true).filter {
            if case .queue = $0.id { return false } else { return true }
        }
    }

    var body: some View {
        let left = leftBehind
        if shows || !left.isEmpty {
            if let room {
                ScrollView(.vertical) {
                    cards(left)
                        .onGeometryChange(for: CGFloat.self) { $0.size.height }
                            action: { tall = $0 }
                }
                .scrollBounceBehavior(.basedOnSize)
                .frame(height: min(tall, room))
            } else {
                cards(left)
            }
        }
    }

    private func cards(_ left: [Ask]) -> some View {
        VStack(spacing: 0) {
            if shows {
                ChiefOwnQuestion(client: client, onOpen: onOpen, presses: presses)
                    .modifier(AskOnScreen(key: own?.id, presses: presses))
            }
            ForEach(left) { ask in
                AskCard(ask: ask, from: .queue, live: false, presses: presses)
                    .padding(.horizontal, 12)
                    .padding(.top, 12)
                    .modifier(AskOnScreen(key: ask.id, presses: presses))
            }
        }
        .padding(.bottom, 6)
    }
}

/// Says that one ask's own card is on screen, so its Undo stands there and
/// not in the window's toast as well (`AskPresses.awayHeld`).
private struct AskOnScreen: ViewModifier {
    let key: Ask.Key?
    let presses: AskPresses

    func body(content: Content) -> some View {
        content
            .onAppear { if let key { presses.showing(key, true) } }
            .onDisappear { if let key { presses.showing(key, false) } }
            .onChange(of: key) { old, new in
                if let old { presses.showing(old, false) }
                if let new { presses.showing(new, true) }
            }
    }
}
