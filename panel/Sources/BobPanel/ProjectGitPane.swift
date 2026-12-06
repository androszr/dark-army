import SwiftUI

/// One project's own git state, beside its terminals: the Terminals view's
/// **git** switch draws this in the session strip's place. A headline (the
/// branch, how far from its upstream, an operation in progress, the stash),
/// the changed files with their counts on the left, the chosen file's diff
/// against `HEAD` on the right, the last commits under the files. Read on
/// demand — when it appears, on Refresh and when the project changes —
/// never on a poll (`GET /api/project-git`).
struct ProjectGitPane: View {
    @ObservedObject var client: DaemonClient
    let root: String

    @State private var page: ProjectGitPage?
    @State private var loading = false
    @State private var chosen: Int?
    @State private var diff: ProjectGitDiff?
    @State private var diffLoading = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Rectangle().fill(Theme.hair).frame(height: 1)
            if let page, page.available {
                HStack(spacing: 0) {
                    fileColumn(page)
                        .frame(width: 340)
                    Rectangle().fill(Theme.hair).frame(width: 1)
                    diffColumn
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            } else if page?.reason.isEmpty == false {
                Text(page?.reason ?? "")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .padding(14)
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            } else if loading {
                LoadingLine(text: "Reading the project's git…", font: Theme.mono(11),
                            color: Theme.dim)
                    .padding(14)
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            } else {
                Text("Nothing to show yet.")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .padding(14)
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            }
        }
        .background(Theme.bg)
        .task(id: root) { await load(resetChoice: true) }
    }

    private var header: some View {
        HStack(spacing: 10) {
            Text(page.map {
                ProjectGitRules.headline(branch: $0.branch, detached: $0.detached,
                                         upstream: $0.upstream, ahead: $0.ahead,
                                         behind: $0.behind, operation: $0.operation,
                                         stash: $0.stash)
            } ?? " ")
                .font(Theme.mono(11, weight: .semibold))
                .foregroundStyle(page?.operation.isEmpty == false ? Theme.amber : Theme.phosphor)
                .lineLimit(1)
                .truncationMode(.middle)
                .textSelection(.enabled)
            Spacer(minLength: 8)
            Button(loading ? "reading…" : "refresh") { Task { await load(resetChoice: false) } }
                .buttonStyle(AlarmOutline(color: Theme.dim, size: 10))
                .disabled(loading)
                .clickable(!loading)
                .accessibilityLabel("Read the project's git again")
        }
        .padding(.horizontal, 12)
        .frame(height: 32)
    }

    private func fileColumn(_ page: ProjectGitPage) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 2) {
                Text(ProjectGitRules.filesLine(total: page.filesTotal,
                                               truncated: page.truncated,
                                               shown: page.files.count))
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                    .padding(.bottom, 4)
                ForEach(page.files) { file in
                    fileRow(file)
                }
                let groups = ProjectGitRules.commitGroups(
                    page.commits, pushed: { $0.pushed }, upstream: page.upstream)
                ForEach(groups, id: \.title) { group in
                    let local = group.commits.first?.pushed == false
                    Text(group.title)
                        .font(Theme.mono(10, weight: .semibold))
                        .foregroundStyle(local ? Theme.amber : Theme.faint)
                        .padding(.top, 12)
                    ForEach(group.commits) { commit in
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            Text(commit.sha)
                                .font(Theme.mono(10))
                                .foregroundStyle(local ? Theme.amber : Theme.faint)
                            Text(commit.subject)
                                .font(Theme.mono(10))
                                .foregroundStyle(local ? Theme.phosphor : Theme.dim)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .textSelection(.enabled)
                    }
                }
            }
            .padding(10)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func fileRow(_ file: ProjectGitPage.File) -> some View {
        let on = chosen == file.index
        return Button {
            chosen = file.index
            Task { await loadDiff(file.index) }
        } label: {
            HStack(spacing: 6) {
                Text((file.x.isEmpty ? " " : file.x) + (file.y.isEmpty ? " " : file.y))
                    .font(Theme.mono(10, weight: .semibold))
                    .foregroundStyle(Self.colour(file.word))
                    .frame(width: 18, alignment: .leading)
                Text(file.path)
                    .font(Theme.mono(11, weight: on ? .semibold : .regular))
                    .foregroundStyle(on ? Theme.phosphorBright : Theme.phosphor)
                    .lineLimit(1)
                    .truncationMode(.head)
                Spacer(minLength: 4)
                Text(ProjectGitRules.counts(added: file.added, removed: file.removed))
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
            }
            .padding(.vertical, 3)
            .padding(.horizontal, 4)
            .background(on ? Color.primary.opacity(0.08) : .clear)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel("\(file.path), \(file.word)")
    }

    @ViewBuilder
    private var diffColumn: some View {
        if let diff, diff.available {
            ScrollView([.vertical, .horizontal]) {
                VStack(alignment: .leading, spacing: 0) {
                    Text(diff.path)
                        .font(Theme.mono(11, weight: .semibold))
                        .foregroundStyle(Theme.phosphorBright)
                        .padding(.bottom, 6)
                    ForEach(Array(diff.text.split(separator: "\n",
                                                  omittingEmptySubsequences: false)
                                  .enumerated()), id: \.offset) { _, line in
                        Text(line.isEmpty ? " " : String(line))
                            .font(Theme.mono(11))
                            .foregroundStyle(Self.lineColour(ProjectGitRules.kind(of: line)))
                            .fixedSize()
                    }
                    if diff.truncated {
                        Text("— the rest of this file's changes is not shown —")
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.faint)
                            .padding(.top, 6)
                    }
                }
                .padding(10)
                .textSelection(.enabled)
            }
        } else if diffLoading {
            LoadingLine(text: "Reading the diff…", font: Theme.mono(11), color: Theme.dim)
                .padding(14)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        } else {
            Text(diff?.reason.isEmpty == false ? diff!.reason
                 : "Pick a file to see what changed.")
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
                .padding(14)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
    }

    private func load(resetChoice: Bool) async {
        loading = true
        let next = await client.projectGit(root: root)
        loading = false
        page = next ?? {
            var p = ProjectGitPage()
            p.reason = "Dark Army did not answer — press refresh."
            return p
        }()
        if resetChoice {
            chosen = nil
            diff = nil
        } else if let chosen {
            if page?.files.contains(where: { $0.index == chosen }) == true {
                await loadDiff(chosen)
            } else {
                self.chosen = nil
                diff = nil
            }
        }
    }

    private func loadDiff(_ index: Int) async {
        diffLoading = true
        let next = await client.projectGitDiff(root: root, file: index)
        diffLoading = false
        guard chosen == index else { return }
        diff = next
    }

    static func colour(_ word: String) -> Color {
        switch word {
        case "conflict": return Theme.danger
        case "untracked", "added": return Theme.phosphor
        case "deleted": return Theme.attention
        default: return Theme.amber
        }
    }

    static func lineColour(_ kind: ProjectGitRules.LineKind) -> Color {
        switch kind {
        case .added: return Theme.phosphor
        case .removed: return Theme.attention
        case .hunk: return Theme.amber
        case .meta: return Theme.faint
        case .plain: return Theme.dim
        }
    }
}
