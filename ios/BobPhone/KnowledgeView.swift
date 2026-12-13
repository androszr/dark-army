import SwiftUI

/// Read-only list of one enrolled project's notes. Picker over
/// `snapshot.enrollment.enrolled` only. No Confirm / Edit / Mark stale.
struct KnowledgeView: View {
    @Environment(\.decryptFeedback) private var decryptFeedback
    @ObservedObject var client: PhoneClient
    @State private var root = ""
    @State private var report = KnowledgeReport()
    @State private var loading = false
    @State private var detail = ""
    /// True while a pull-to-refresh is out.
    @State private var pulling = false
    /// The project whose entries are on screen.
    @State private var loadedRoot = ""

    private var enrolled: [EnrolledProject] {
        client.snapshot.enrollment.enrolled
    }

    var body: some View {
        List {
            if pulling {
                AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                 spoken: "Checking with the Mac")
                    .id("refresh")
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            if enrolled.isEmpty {
                Text("No project is enrolled")
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.faint)
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            } else {
                Picker(selection: $root.decrypting(decryptFeedback)) {
                    ForEach(enrolled) { project in
                        Text(project.label.isEmpty ? project.root : project.label)
                            .tag(project.root)
                    }
                } label: {
                    Text("project")
                        .font(Theme.mono(12))
                        .foregroundStyle(Theme.faint)
                }
                .accessibilityLabel("project")
                .font(Theme.mono(12))
                .tint(Theme.phosphor)
                .listRowInsets(EdgeInsets(top: 6, leading: 14, bottom: 6, trailing: 14))
                .listRowSeparator(.hidden)
                .listRowBackground(Theme.bg)

                if !detail.isEmpty {
                    Text(detail)
                        .font(Theme.mono(12))
                        .foregroundStyle(Theme.amber)
                        .listRowInsets(EdgeInsets(top: 6, leading: 14, bottom: 6, trailing: 14))
                        .listRowSeparator(.hidden)
                        .listRowBackground(Theme.bg)
                    RetryButton { Task { await load() } }
                        .listRowInsets(EdgeInsets(top: 0, leading: 14, bottom: 6, trailing: 14))
                        .listRowSeparator(.hidden)
                        .listRowBackground(Theme.bg)
                }

                ForEach(report.entries) { entry in
                    VStack(alignment: .leading, spacing: 6) {
                        HStack(spacing: 8) {
                            Text(entry.key)
                                .font(Theme.mono(12, weight: .semibold))
                                .foregroundStyle(Theme.phosphor)
                            Text(entry.sourceLabel)
                                .font(Theme.mono(11))
                                .foregroundStyle(Theme.dim)
                            if entry.isStale {
                                Text(entry.staleBadge)
                                    .font(Theme.mono(11, weight: .semibold))
                                    .foregroundStyle(Theme.amber)
                            }
                        }
                        if !entry.question.isEmpty {
                            Text(entry.question)
                                .font(Theme.mono(12))
                                .foregroundStyle(Theme.phosphorBright)
                        }
                        Text(entry.answer)
                            .font(Theme.mono(12))
                            .foregroundStyle(Theme.phosphor)
                            .fixedSize(horizontal: false, vertical: true)
                        Text(entry.isUnconfirmed
                             ? entry.unconfirmedLabel
                             : confirmedLine(entry.lastConfirmed))
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.faint)
                    }
                    .padding(.horizontal, 14)
                    .padding(.vertical, 8)
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
                }
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .background(Theme.bg)
        .navigationTitle("knowledge")
        .decryptSurface("KnowledgeView")
        .navigationBarTitleDisplayMode(.inline)
        .toolbarBackground(Theme.bar, for: .navigationBar)
        .toolbarBackground(.visible, for: .navigationBar)
        .task {
            if root.isEmpty { root = enrolled.first?.root ?? "" }
            await load()
        }
        .onChange(of: root) { _, _ in
            Task { await load() }
        }
        .refreshable {
            PhoneAnalytics.shared.pulled()
            pulling = true
            await load()
            pulling = false
        }
        .tint(Theme.phosphor)
    }

    private func confirmedLine(_ stamp: Double) -> String {
        let date = Date(timeIntervalSince1970: stamp)
        return "confirmed \(FormatterMemo.string(date, dateStyle: .medium, timeStyle: .short))"
    }

    private func load() async {
        guard !root.isEmpty else {
            report = KnowledgeReport()
            detail = ""
            return
        }
        let requested = root
        // Only a changed project blanks the list; a pull or RETRY keeps it.
        // A project last seen draws its held notes at once and revalidates.
        let held = client.heldKnowledgeReport(root: requested)
        if loadedRoot != requested { report = held ?? KnowledgeReport() }
        loading = true
        let fetched = await client.knowledgeReport(root: requested)
        guard let outcome = KnowledgeLoad.apply(
            requested: requested, current: root, fetched: fetched)
        else { return }
        loading = false
        if fetched != nil || (loadedRoot != requested && held == nil) {
            report = outcome.report
        }
        if fetched != nil { loadedRoot = requested }
        detail = outcome.detail
    }
}
