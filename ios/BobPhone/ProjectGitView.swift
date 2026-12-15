import SwiftUI

/// The phone's Files screen: one project's own git state — the branch and
/// how far from its upstream, an operation in progress, the changed files
/// with their counts, the last commits — and a changed file's diff one tap
/// away. The Mac's Terminals view draws the same page beside the terminals
/// (`ProjectGitPane`); the words are `ProjectGitRules`, byte-equal. Read on
/// demand only: on appear, on pull and on a project change.
struct ProjectGitView: View {
    @ObservedObject var client: PhoneClient
    @State private var project = ""
    @State private var page: ProjectGitPage?
    @State private var loading = false
    /// The file opened in place, and its diff once read.
    @State private var opened: Int?
    @State private var diff: ProjectGitDiff?

    private var projects: [BoardProject] {
        var seen = Set<String>()
        return client.snapshot.board.projects
            .filter { !$0.root.isEmpty && seen.insert($0.root).inserted }
            .sorted { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
    }

    private var root: String {
        projects.first { $0.root == project }?.root ?? projects.first?.root ?? ""
    }

    var body: some View {
        List {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 6) {
                    ForEach(projects) { item in
                        let on = item.root == root
                        DecryptButton(action: { project = item.root }) {
                            Text(item.name)
                                .font(Theme.mono(12, weight: on ? .semibold : .regular))
                                .foregroundStyle(on ? Theme.phosphorBright : Theme.dim)
                                .padding(.horizontal, 10)
                                .frame(minHeight: 44)
                                .overlay(Rectangle().stroke(on ? Theme.phosphor : Theme.hair,
                                                            lineWidth: 1).padding(.vertical, 6))
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel(item.name)
                        .accessibilityAddTraits(on ? .isSelected : [])
                    }
                }
                .padding(.horizontal, 14)
            }
            .listRowInsets(EdgeInsets())
            .listRowSeparator(.hidden)
            .listRowBackground(Theme.bg)
            if let page, page.available {
                Text(ProjectGitRules.headline(
                    branch: page.branch, detached: page.detached, upstream: page.upstream,
                    ahead: page.ahead, behind: page.behind, operation: page.operation,
                    stash: page.stash))
                    .font(Theme.mono(13, weight: .semibold))
                    .foregroundStyle(page.operation.isEmpty ? Theme.phosphorBright : Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
                    .listRowBackground(Theme.bg)
                Text(ProjectGitRules.filesLine(total: page.filesTotal,
                                               truncated: page.truncated,
                                               shown: page.files.count))
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .listRowBackground(Theme.bg)
                ForEach(page.files) { file in
                    fileRow(file)
                        .listRowBackground(Theme.bg)
                }
                let groups = ProjectGitRules.commitGroups(
                    page.commits, pushed: { $0.pushed }, upstream: page.upstream)
                ForEach(groups, id: \.title) { group in
                    let local = group.commits.first?.pushed == false
                    Text(group.title)
                        .font(Theme.mono(11, weight: .semibold))
                        .foregroundStyle(local ? Theme.amber : Theme.faint)
                        .accessibilityAddTraits(.isHeader)
                        .listRowBackground(Theme.bg)
                    ForEach(group.commits) { commit in
                        Text("\(commit.sha)  \(commit.subject)")
                            .font(Theme.mono(11))
                            .foregroundStyle(local ? Theme.phosphor : Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                            .listRowBackground(Theme.bg)
                    }
                }
            } else if loading {
                AgentChatterView(.line, wait: .refreshing, seed: "files",
                                 spoken: "Reading the project's git")
                    .id("files")
                    .listRowBackground(Theme.bg)
            } else {
                Text(page?.reason.isEmpty == false ? page!.reason
                     : "Pull to read the project's git.")
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                    .listRowBackground(Theme.bg)
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .background(Theme.bg)
        .overlay(ScanlineOverlay())
        .tint(Theme.phosphor)
        .refreshable { PhoneAnalytics.shared.pulled(); await load() }
        .task(id: root) { await load() }
    }

    /// A changed file: a tap opens its diff in place, a second tap folds it.
    @ViewBuilder
    private func fileRow(_ file: ProjectGitPage.File) -> some View {
        let isOpen = opened == file.index
        VStack(alignment: .leading, spacing: 6) {
            DecryptButton(action: { toggle(file) }) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(file.path)
                        .font(Theme.mono(12, weight: isOpen ? .semibold : .regular))
                        .foregroundStyle(Theme.phosphor)
                        .fixedSize(horizontal: false, vertical: true)
                    Text([file.word, ProjectGitRules.counts(added: file.added,
                                                            removed: file.removed)]
                        .filter { !$0.isEmpty }.joined(separator: " · "))
                        .font(Theme.mono(11))
                        .foregroundStyle(file.word == "conflict" ? Theme.danger : Theme.dim)
                }
                .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("\(file.path), \(file.word)")
            .accessibilityHint(isOpen ? "Folds the changes" : "Shows the changes")
            if isOpen {
                ProjectGitDiffText(diff: diff)
            }
        }
    }

    private func toggle(_ file: ProjectGitPage.File) {
        if opened == file.index {
            opened = nil
            diff = nil
            return
        }
        opened = file.index
        diff = nil
        let wanted = (root, file.index)
        Task {
            let next = await client.fetchProjectGitDiff(root: wanted.0, file: wanted.1)
            if opened == wanted.1 && root == wanted.0 { diff = next ?? ProjectGitDiff() }
        }
    }

    private func load() async {
        guard !root.isEmpty else { return }
        opened = nil
        diff = nil
        loading = true
        let wanted = root
        let next = await client.fetchProjectGit(root: wanted)
        loading = false
        guard wanted == root else { return }
        page = next ?? {
            var p = ProjectGitPage()
            p.reason = "The Mac did not answer — pull to try again."
            return p
        }()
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
                        .foregroundStyle(Theme.faint)
                        .padding(.top, 6)
                }
            } else {
                Text(diff == nil ? "Reading the changes…"
                     : (diff!.reason.isEmpty ? "The Mac did not answer — tap again."
                                             : diff!.reason))
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(8)
        .overlay(Rectangle().stroke(Theme.hair, lineWidth: 1))
        .textSelection(.enabled)
    }

    static func colour(_ kind: ProjectGitRules.LineKind) -> Color {
        switch kind {
        case .added: return Theme.phosphor
        case .removed: return Theme.attention
        case .hunk: return Theme.amber
        case .meta: return Theme.faint
        case .plain: return Theme.dim
        }
    }
}
