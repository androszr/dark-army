import SwiftUI

/// What the pill and the sheet read: how long, what steps and which helpers.
@MainActor
struct WorkingNow {
    var seconds: Double?
    var helpers: [SubagentRow] = []
    var steps = ""
    /// Each step since the person last wrote, oldest first.
    var done: [String] = []

    init(client: PhoneClient, session: String, now: Date = Date()) {
        seconds = client.workingSeconds(session, now: now)
        let turns = client.conversationCache.turns(session).map {
            CommChat.Turn(seq: $0.seq, kind: $0.kind, ts: $0.ts, text: $0.text,
                          tool: $0.tool, brief: $0.brief, names: $0.names)
        }
        let step = CommChat.liveStep(turns)
        let asked = turns.filter {
            $0.kind == "user" && CommChat.drawsBubble(kind: $0.kind, text: $0.text)
        }.map(\.seq).max() ?? -1
        done = turns.filter { $0.kind == "tool" && $0.seq > asked }
            .sorted { $0.seq < $1.seq }
            .map { CommChat.liveStep([$0]).line }
        steps = step.count > 0 ? CommChat.stepCount(step.count) : ""
        helpers = client.snapshot.agents.row(session: session)?.0.subagentRows ?? []
    }
}

/// "Working · 1:12 · 2 helpers" over the field; opens what he is doing.
struct WorkingPill: View {
    @ObservedObject var client: PhoneClient
    let session: String
    let open: () -> Void

    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            let now = WorkingNow(client: client, session: session, now: context.date)
            DecryptButton(action: open) {
                Text(ChatPageRules.working(now.seconds, helpers: now.helpers.count))
                    .lookFont(.detail, .semibold)
                    .foregroundStyle(Look.text)
                    .padding(.horizontal, 14)
                    .frame(minHeight: Look.Size.target)
                    .lookGlass(in: Capsule(), interactive: true)
                    .contentShape(Capsule())
            }
            .buttonStyle(.plain)
            .accessibilityHint("Shows what he is doing")
        }
        .padding(.vertical, 2)
    }
}

/// The half sheet: the steps so far and each helper, which opens its own
/// conversation.
struct WorkingSheet: View {
    @ObservedObject var client: PhoneClient
    let session: String
    let openHelper: (String) -> Void
    @Environment(\.dismiss) private var dismiss

    static let title = "What he is doing"

    var body: some View {
        let now = WorkingNow(client: client, session: session)
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                Text(Self.title)
                    .lookFont(.headline)
                    .foregroundStyle(Look.text)
                    .accessibilityAddTraits(.isHeader)
                Text(ChatPageRules.working(now.seconds, helpers: now.helpers.count))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                if !now.steps.isEmpty {
                    Text(now.steps)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                }
                ForEach(Array(now.done.enumerated()), id: \.offset) { _, step in
                    Text(step)
                        .lookFont(.body)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
                ForEach(now.helpers) { helper in
                    LookRow(symbol: "person.2", title: helper.label,
                            detail: helper.activity) {
                        dismiss()
                        openHelper(helper.agentId)
                    }
                }
            }
            .padding(Look.Size.edge)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}
