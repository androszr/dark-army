import SwiftUI

/// **The Chief Agent's own question, on the Chief tab.** The tab's list is the
/// queue of questions delegates put to him (`mission.chief_asks`); his own
/// question to the person — a question card, a dialog, a turn that ends on a
/// question — lives in his session row instead (`agents.waiting`). The banner
/// alerts on that row, so the tab draws it too, on top: before this the
/// banner said "has a question for you" while the tab said nothing waits.
enum ChiefOwnQuestionRules {
    /// His session's waiting row, when one of the Chief tabs is waiting.
    static func row(waiting: [Agent], chiefIds: Set<String>) -> Agent? {
        guard !chiefIds.isEmpty else { return nil }
        return waiting.first { chiefIds.contains($0.sessionId) }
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

/// The card itself: his question and its options to read, and one press
/// that opens his conversation, where the answer goes.
struct ChiefOwnQuestionCard: View {
    let text: String
    let options: [String]
    let onOpen: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(ChiefOwnQuestionRules.heading)
                .font(Theme.mono(10))
                .foregroundStyle(Theme.needsYou)
            Text(text)
                .font(Theme.mono(12))
                .foregroundStyle(Theme.text)
                .fixedSize(horizontal: false, vertical: true)
            ForEach(Array(options.enumerated()), id: \.offset) { index, option in
                Text("\(index + 1). \(option)")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Button(ChiefOwnQuestionRules.openLabel, action: onOpen)
                .buttonStyle(.bordered)
                .font(Theme.mono(11))
                .clickable()
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.needsYou.opacity(0.10))
        .overlay(RoundedRectangle(cornerRadius: 6).stroke(Theme.needsYou, lineWidth: 1))
        .clipShape(RoundedRectangle(cornerRadius: 6))
    }
}
