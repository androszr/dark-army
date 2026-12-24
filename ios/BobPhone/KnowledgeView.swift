import SwiftUI

/// *What agents should know* about one enrolled project: one card per note,
/// its question (else its key) small, its answer at body size, and a tag only
/// for "archived" and "not yet confirmed". Read-only: no Confirm, Edit or
/// Mark stale.
struct KnowledgeView: View {
    @ObservedObject var client: PhoneClient
    let root: String
    let name: String
    @Environment(\.dismiss) private var dismiss
    @State private var fetch: Fetched<KnowledgeReport>
    private let handed: Bool

    init(client: PhoneClient, root: String, name: String, report: KnowledgeReport? = nil) {
        self.client = client
        self.root = root
        self.name = name
        handed = report != nil
        _fetch = State(initialValue: report.map {
            Fetched(state: $0.entries.isEmpty ? .empty : .shown($0, old: nil))
        } ?? Fetched())
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                FetchedPage(
                    thing: "The notes", state: fetch,
                    empty: LookEmptyPage(symbol: "note.text", title: "No notes yet",
                                         detail: "What your agents learn shows here."),
                    retry: { fetch.retrying(); Task { await load() } }) { report in
                        ForEach(report.entries) { entry in note(entry) }
                        if report.truncated {
                            Text(report.truncatedLine)
                                .lookFont(.detail)
                                .foregroundStyle(Look.muted)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
            }
            .padding(Look.Size.edge)
        }
        .background(Look.canvas)
        .lookBars(top: { LookTopBar(lead: .back { dismiss() },
                                    title: "What agents should know", detail: name) },
                  bottom: { EmptyView() })
        .toolbar(.hidden, for: .navigationBar)
        .decryptSurface("KnowledgeView")
        .task { await load() }
        .refreshable {
            PhoneAnalytics.shared.pulled()
            await load()
        }
    }

    private func note(_ entry: KnowledgeEntry) -> some View {
        LookCard {
            VStack(alignment: .leading, spacing: 6) {
                Text(entry.question.isEmpty ? entry.key : entry.question)
                    .lookFont(.detail, .semibold)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                Text(entry.answer)
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                if entry.isStale { LookTag(words: "archived", tone: .warning) }
                if entry.isUnconfirmed { LookTag(words: "not yet confirmed", tone: .warning) }
            }
            .accessibilityElement(children: .combine)
        }
    }

    private static func isEmpty(_ report: KnowledgeReport) -> Bool { report.entries.isEmpty }

    private func load() async {
        guard !handed, !root.isEmpty else { return }
        // A project last seen draws its held notes at once and revalidates.
        fetch.hold(client.heldKnowledgeReport(root: root), isEmpty: Self.isEmpty)
        let fetched = await client.knowledgeReport(root: root)
        guard !Task.isCancelled,
              let outcome = KnowledgeLoad.apply(requested: root, current: root,
                                                fetched: fetched) else { return }
        let good = fetched?.available == true
        fetch.take(good ? outcome.report : nil, reason: good ? "" : outcome.detail,
                   isEmpty: Self.isEmpty)
    }
}
