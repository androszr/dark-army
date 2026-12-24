import SwiftUI

/// What the pill and the sheet read: how long, what steps and which helpers.
@MainActor
struct WorkingNow {
    var seconds: Double?
    var helpers: [SubagentRow] = []
    var steps = ""
    var line = ""

    init(client: PhoneClient, session: String, now: Date = Date()) {
        seconds = client.workingSeconds(session, now: now)
        let turns = client.conversationCache.turns(session).map {
            CommChat.Turn(seq: $0.seq, kind: $0.kind, ts: $0.ts, text: $0.text)
        }
        let step = CommChat.liveStep(turns)
        line = step.line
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
                if !now.line.isEmpty {
                    Text(now.line)
                        .lookFont(.body)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !now.steps.isEmpty {
                    Text(now.steps)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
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
