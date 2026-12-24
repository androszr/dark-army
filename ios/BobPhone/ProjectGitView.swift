import SwiftUI

/// One project's **Changes**: the files changed and not yet saved to the
/// project's history, each opening one page with its coloured lines, then the
/// branch line and the recent saves. The words are `ProjectGitRules`,
/// byte-equal with the Mac's. Read-only, and read on demand only: on appear
/// and on a pull.
struct ProjectGitView: View {
    @ObservedObject var client: PhoneClient
    let root: String
    let name: String
    @Environment(\.dismiss) private var dismiss
    @State private var fetch: Fetched<ProjectGitPage>
    @State private var opened: Int?
    private let handed: Bool

    static let readOnlyLine = "Read-only. These changes are on your Mac and not saved to "
        + "the project's history yet."

    init(client: PhoneClient, root: String, name: String, page: ProjectGitPage? = nil) {
        self.client = client
        self.root = root
        self.name = name
        handed = page != nil
        _fetch = State(initialValue: page.map { Fetched(state: .shown($0, old: nil)) }
                       ?? Fetched())
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                FetchedPage(
                    thing: "The changes", state: fetch,
                    empty: LookEmptyPage(symbol: "checkmark", title: "No changes",
                                         detail: "Everything is saved."),
                    retry: { Task { await load() } }) { page in
                        content(page)
                    }
            }
            .padding(Look.Size.edge)
        }
        .background(Look.canvas)
        .lookBars(top: { LookTopBar(lead: .back { dismiss() }, title: "Changes",
                                    detail: name) },
                  bottom: { EmptyView() })
        .toolbar(.hidden, for: .navigationBar)
        .decryptSurface("ProjectGitView")
        .navigationDestination(item: $opened) { index in
            ProjectChangeView(client: client, root: root, file: file(index))
        }
        .task(id: root) { await load() }
        .refreshable { PhoneAnalytics.shared.pulled(); await load() }
    }

    private func file(_ index: Int) -> ProjectGitPage.File? {
        fetch.value?.files.first { $0.index == index }
    }

    @ViewBuilder
    private func content(_ page: ProjectGitPage) -> some View {
        if !page.files.isEmpty {
            LookCard {
                VStack(spacing: 0) {
                    ForEach(page.files) { item in fileRow(item) }
                }
            }
        }
        Text(ProjectGitRules.filesLine(total: page.filesTotal, truncated: page.truncated,
                                       shown: page.files.count))
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
        Text(Self.readOnlyLine)
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
        Text(ProjectGitRules.headline(
            branch: page.branch, detached: page.detached, upstream: page.upstream,
            ahead: page.ahead, behind: page.behind, operation: page.operation,
            stash: page.stash))
            .font(Theme.mono(13, weight: .semibold))
            .foregroundStyle(page.operation.isEmpty ? Look.text : Look.warning)
            .fixedSize(horizontal: false, vertical: true)
        let groups = ProjectGitRules.commitGroups(
            page.commits, pushed: { $0.pushed }, upstream: page.upstream)
        ForEach(groups, id: \.title) { group in
            let local = group.commits.first?.pushed == false
            Text(group.title)
                .lookFont(.fine, .semibold)
                .foregroundStyle(local ? Look.warning : Look.muted)
                .accessibilityAddTraits(.isHeader)
            ForEach(group.commits) { commit in
                Text("\(commit.sha)  \(commit.subject)")
                    .font(Theme.mono(11))
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    static func amount(_ file: ProjectGitPage.File) -> String {
        if file.word == "untracked" || file.word == "added" || file.word == "new" {
            return "new"
        }
        if file.word == "conflict" { return "conflict" }
        let counts = ProjectGitRules.counts(added: file.added, removed: file.removed)
        return counts.isEmpty ? file.word : counts
    }

    private func fileRow(_ file: ProjectGitPage.File) -> some View {
        let folder = (file.path as NSString).deletingLastPathComponent
        let base = (file.path as NSString).lastPathComponent
        return DecryptButton {
            opened = file.index
        } label: {
            HStack(alignment: .center, spacing: 8) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(base)
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    if !folder.isEmpty {
                        Text(folder)
                            .lookFont(.fine)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                Text(Self.amount(file))
                    .lookFont(.detail, .semibold)
                    .foregroundStyle(file.word == "conflict" ? Look.danger : Look.accent)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(.vertical, 8)
            .frame(minHeight: Look.Size.row)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityHint("Shows the changes")
    }

    private func load() async {
        guard !handed, !root.isEmpty else { return }
        let next = await client.fetchProjectGit(root: root)
        guard !Task.isCancelled else { return }
        let good = next?.available == true
        fetch.take(good ? next : nil, reason: good ? "" : (next?.reason ?? ""),
                   isEmpty: { $0.files.isEmpty && $0.commits.isEmpty })
    }
}

/// One changed file's page: its coloured lines, read when it opens.
struct ProjectChangeView: View {
    @ObservedObject var client: PhoneClient
    let root: String
    let file: ProjectGitPage.File?
    @Environment(\.dismiss) private var dismiss
    @State private var diff: ProjectGitDiff?
    private let handed: Bool

    init(client: PhoneClient, root: String, file: ProjectGitPage.File?,
         diff: ProjectGitDiff? = nil) {
        self.client = client
        self.root = root
        self.file = file
        handed = diff != nil
        _diff = State(initialValue: diff)
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                Text(file?.path ?? "")
                    .font(Theme.mono(13, weight: .semibold))
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                ProjectGitDiffText(diff: diff)
                if diff != nil && diff?.available != true {
                    LookVerbButton(verb: LookVerb(id: "retry", title: "Try again",
                                                  symbol: "arrow.clockwise", role: .plain) {
                        PhoneAnalytics.shared.retryPressed(refusal: diff?.reason ?? "")
                        diff = nil
                        Task { await load() }
                    })
                }
            }
            .padding(Look.Size.edge)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Look.canvas)
        .lookBars(top: { LookTopBar(lead: .back { dismiss() }, title: "Change") },
                  bottom: { EmptyView() })
        .toolbar(.hidden, for: .navigationBar)
        .task { await load() }
    }

    private func load() async {
        guard !handed, let file, diff == nil else { return }
        let next = await client.fetchProjectGitDiff(root: root, file: file.index)
        guard !Task.isCancelled else { return }
        diff = next ?? ProjectGitDiff()
    }
}

/// *Changes* from the Menu or an old link: the chosen project's, else the
/// list of projects.
struct ProjectChangesEntry: View {
    @ObservedObject var client: PhoneClient
    @EnvironmentObject private var choice: PhoneProjectChoice
    @Environment(\.dismiss) private var dismiss
    @State private var picked: String?

    private var projects: [BoardProject] {
        var seen = Set<String>()
        return client.snapshot.board.projects
            .filter { !$0.root.isEmpty && seen.insert($0.root).inserted }
            .sorted { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
    }

    var body: some View {
        let chosen = choice.active(board: client.snapshot.board)
        if let project = projects.first(where: { $0.name == chosen }) {
            ProjectGitView(client: client, root: project.root, name: project.name)
        } else {
            list
        }
    }

    private var list: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                if projects.isEmpty {
                    LookEmptyPage(symbol: "folder", title: "No projects yet",
                                  detail: "Projects on your Mac show here.")
                        .frame(minHeight: 280)
                } else {
                    LookCard {
                        VStack(spacing: 0) {
                            ForEach(projects) { item in
                                LookRow(symbol: "folder", title: item.name,
                                        detail: "Changes not saved yet") {
                                    picked = item.root
                                }
                            }
                        }
                    }
                }
            }
            .padding(Look.Size.edge)
        }
        .background(Look.canvas)
        .lookBars(top: { LookTopBar(lead: .back { dismiss() }, title: "Changes") },
                  bottom: { EmptyView() })
        .toolbar(.hidden, for: .navigationBar)
        .navigationDestination(item: $picked) { root in
            ProjectGitView(client: client, root: root,
                           name: projects.first { $0.root == root }?.name ?? "")
        }
    }
}

/// One changed file's diff, coloured by line, wrapped to the phone's width.
struct ProjectGitDiffText: View {
    let diff: ProjectGitDiff?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let diff, diff.available {
                ForEach(Array(diff.text.split(separator: "\n",
                                              omittingEmptySubsequences: false)
                              .enumerated()), id: \.offset) { _, line in
                    Text(line.isEmpty ? " " : String(line))
                        .font(Theme.mono(11))
                        .foregroundStyle(Self.colour(ProjectGitRules.kind(of: line)))
                        .fixedSize(horizontal: false, vertical: true)
                }
                if diff.truncated {
                    Text("— the rest of this file's changes is not shown —")
                        .font(Theme.mono(11))
                        .foregroundStyle(Look.muted)
                        .padding(.top, 6)
                }
            } else {
                Text(diff == nil ? "Reading the changes…"
                     : (diff!.reason.isEmpty ? "Your Mac did not answer."
                                             : diff!.reason))
                    .font(Theme.mono(11))
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
            .fill(Look.card))
        .textSelection(.enabled)
    }

    static func colour(_ kind: ProjectGitRules.LineKind) -> LookColor {
        switch kind {
        case .added: return Look.accent
        case .removed: return Look.danger
        case .hunk: return Look.warning
        case .meta: return Look.subtle
        case .plain: return Look.muted
        }
    }
}
