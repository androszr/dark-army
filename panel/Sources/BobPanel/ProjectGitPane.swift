import SwiftUI

/// One project's own git state, under the terminals' tabs: the toolbar's Git
/// button draws it in the terminal's place. One slim line (the branch, how far
/// from its upstream, an operation in progress, the stash), the changed files
/// with their counts on the left, the chosen file's diff against `HEAD` on the
/// right, the last commits under the files. Read on demand — when it appears,
/// on Refresh and when the project changes — never on a poll
/// (`GET /api/project-git`).
struct ProjectGitPane: View {
    @ObservedObject var client: DaemonClient
    let root: String
    var project = ""
    /// A page to draw without asking the daemon (the pictures).
    var still: ProjectGitPage?

    @State private var page: ProjectGitPage?
    @State private var loading = false
    @State private var chosen: Int?
    @State private var diff: ProjectGitDiff?
    @State private var diffLoading = false

    /// Nothing usable came: the title and the reason, or nil.
    static func failure(_ page: ProjectGitPage?, project: String)
        -> (title: String, detail: String)? {
        guard let page, !page.available else { return nil }
        return (project.isEmpty ? "Could not read this project's files"
                    : "Could not read \(project)'s files",
                page.reason.isEmpty ? "Dark Army gave no reason." : page.reason)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            if let page, page.available {
                HStack(spacing: 0) {
                    fileColumn(page)
                        .frame(width: 340)
                    Rectangle().fill(Look.line).frame(width: 1)
                    diffColumn
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            } else if let failed = Self.failure(page, project: project) {
                LookFailed(title: failed.title, detail: failed.detail, retry: {
                    // Back to loading at once, so the press is seen.
                    page = nil
                    Task { await load(resetChoice: true) }
                })
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                LookLoading("Reading the project's git")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .background(Look.canvas)
        .task(id: root) {
            if let still { page = still } else { await load(resetChoice: true) }
        }
    }

    private var headline: String {
        guard let page, page.available else { return "" }
        return ProjectGitRules.headline(branch: page.branch, detached: page.detached,
                                        upstream: page.upstream, ahead: page.ahead,
                                        behind: page.behind, operation: page.operation,
                                        stash: page.stash)
    }

    private var header: some View {
        HStack(spacing: 8) {
            Image(systemName: "arrow.triangle.branch")
                .accessibilityHidden(true)
                .foregroundStyle(Look.muted)
            Text("Git")
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.text)
            Text([project, headline].filter { !$0.isEmpty }.joined(separator: " \u{00B7} "))
                .foregroundStyle(page?.operation.isEmpty == false ? Look.warning : Look.muted)
                .lineLimit(1)
                .truncationMode(.middle)
                .textSelection(.enabled)
            Spacer(minLength: 8)
            LookVerbButton(verb: LookVerb(id: "git_refresh",
                                          title: loading ? "Reading…" : "Refresh",
                                          role: .quiet,
                                          spoken: "Read the project's git again",
                                          action: { Task { await load(resetChoice: false) } }),
                           size: .small)
                .disabled(loading)
        }
        .lookFont(.detail)
        .padding(.leading, 12)
        .padding(.trailing, 4)
        .frame(height: TerminalFrameView<EmptyView>.line)
        .background(Look.raised)
    }

    private func fileColumn(_ page: ProjectGitPage) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 2) {
                Text(ProjectGitRules.filesLine(total: page.filesTotal,
                                               truncated: page.truncated,
                                               shown: page.files.count))
                    .lookFont(.detail).monospaced()
                    .foregroundStyle(Look.muted)
                    .padding(.bottom, 4)
                ForEach(page.files) { file in
                    fileRow(file)
                }
                let groups = ProjectGitRules.commitGroups(
                    page.commits, pushed: { $0.pushed }, upstream: page.upstream)
                ForEach(groups, id: \.title) { group in
                    let local = group.commits.first?.pushed == false
                    Text(group.title)
                        .lookFont(.detail, .semibold).monospaced()
                        .foregroundStyle(local ? Look.warning : Look.muted)
                        .padding(.top, 12)
                    ForEach(group.commits) { commit in
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            Text(commit.sha)
                                .lookFont(.detail).monospaced()
                                .foregroundStyle(local ? Look.warning : Look.muted)
                            Text(commit.subject)
                                .lookFont(.detail).monospaced()
                                .foregroundStyle(local ? Look.text : Look.muted)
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
                    .lookFont(.detail, .semibold).monospaced()
                    .foregroundStyle(Self.colour(file.word))
                    .frame(width: 18, alignment: .leading)
                Text(file.path)
                    .lookFont(.detail, on ? .semibold : .regular).monospaced()
                    .foregroundStyle(Look.text)
                    .lineLimit(1)
                    .truncationMode(.head)
                Spacer(minLength: 4)
                Text(ProjectGitRules.counts(added: file.added, removed: file.removed))
                    .lookFont(.detail).monospaced()
                    .foregroundStyle(Look.muted)
            }
            .padding(.vertical, 3)
            .padding(.horizontal, 4)
            .background(Rectangle().fill(Look.selected).opacity(on ? 1 : 0))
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
                        .lookFont(.detail, .semibold).monospaced()
                        .foregroundStyle(Look.text)
                        .padding(.bottom, 6)
                    ForEach(Array(diff.text.split(separator: "\n",
                                                  omittingEmptySubsequences: false)
                                  .enumerated()), id: \.offset) { _, line in
                        Text(line.isEmpty ? " " : String(line))
                            .lookFont(.detail).monospaced()
                            .foregroundStyle(Self.lineColour(ProjectGitRules.kind(of: line)))
                            .fixedSize()
                    }
                    if diff.truncated {
                        Text("— the rest of this file's changes is not shown —")
                            .lookFont(.detail).monospaced()
                            .foregroundStyle(Look.muted)
                            .padding(.top, 6)
                    }
                }
                .padding(10)
                .textSelection(.enabled)
            }
        } else if diffLoading {
            LookLoading("Reading the changes")
                .padding(14)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        } else {
            Text(diff?.reason.isEmpty == false ? diff!.reason
                 : "Pick a file to see what changed.")
                .lookFont(.detail).monospaced()
                .foregroundStyle(Look.muted)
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
            p.reason = "Dark Army did not answer."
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

    static func colour(_ word: String) -> LookColor {
        switch word {
        case "conflict": return Look.danger
        case "untracked", "added": return Look.accent
        case "deleted": return Look.danger
        default: return Look.warning
        }
    }

    static func lineColour(_ kind: ProjectGitRules.LineKind) -> LookColor {
        switch kind {
        case .added: return Look.accent
        case .removed: return Look.danger
        case .hunk: return Look.warning
        case .meta: return Look.muted
        case .plain: return Look.text
        }
    }
}
