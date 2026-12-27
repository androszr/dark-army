import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// Changes: one project's own git state, under the terminals' tabs: the toolbar's Git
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
    /// A page to draw without asking the daemon, with its first file's
    /// changes (the pictures).
    var still: ProjectGitPage?
    var stillDiff: ProjectGitDiff?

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
                        .frame(minWidth: 220, idealWidth: 340, maxWidth: 340)
                    Rectangle().fill(Look.line).frame(width: 1)
                    diffColumn
                        .frame(minWidth: 220, maxWidth: .infinity, maxHeight: .infinity)
                }
            } else if let failed = Self.failure(page, project: project) {
                LookFailed(title: failed.title, detail: failed.detail, retry: {
                    // Back to loading at once, so the press is seen.
                    page = nil
                    Task { await load(resetChoice: true) }
                }, openLog: { Panel.send(action: "open_log") })
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                LookLoading("Reading the project's git")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .background(Look.canvas)
        .task(id: root) {
            if let still {
                page = still
                diff = stillDiff
                chosen = stillDiff?.index
            } else {
                await load(resetChoice: true)
            }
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
            Text("Changes")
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
                                          symbol: "arrow.clockwise",
                                          role: .quiet,
                                          spoken: "Read the project's changes again",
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
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                if !page.files.isEmpty || page.filesTotal > 0 {
                    listed(page.truncated
                           ? ProjectGitRules.filesLine(total: page.filesTotal, truncated: true,
                                                       shown: page.files.count)
                           : "Not committed \u{00B7} \(page.filesTotal)", ink: Look.text) {
                        ForEach(page.files) { file in fileRow(file) }
                    }
                }
                ForEach(ProjectGitRules.commitGroups(
                    page.commits, pushed: { $0.pushed }, upstream: page.upstream),
                        id: \.title) { group in
                    let local = group.commits.first?.pushed == false
                    listed(CardSectionTitle.sentence(group.title),
                           ink: local ? Look.warning : Look.muted) {
                        ForEach(group.commits) { commit in commitRow(commit, local: local) }
                    }
                }
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func listed<Rows: View>(_ title: String, ink: LookColor,
                                    @ViewBuilder rows: () -> Rows) -> some View {
        LookCard {
            VStack(alignment: .leading, spacing: 4) {
                Text(title)
                    .lookFont(.detail, .semibold)
                    .foregroundStyle(ink)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                rows()
            }
        }
    }

    private func commitRow(_ commit: ProjectGitPage.Commit, local: Bool) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(commit.sha)
                .lookFont(.fine).monospaced()
                .foregroundStyle(local ? Look.warning : Look.muted)
            Text(commit.subject)
                .lookFont(.detail)
                .foregroundStyle(local ? Look.text : Look.muted)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
            if commit.at > 0 {
                Text(DeployRules.ago(seconds: Date().timeIntervalSince1970 - commit.at))
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .fixedSize()
            }
        }
        .padding(.vertical, 2)
        .textSelection(.enabled)
    }

    private func fileRow(_ file: ProjectGitPage.File) -> some View {
        let on = chosen == file.index
        let shape = RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
        return Button {
            chosen = file.index
            Task { await loadDiff(file.index) }
        } label: {
            HStack(spacing: 6) {
                LookTag(words: file.word, tone: Self.tone(file.word))
                Text(file.path)
                    .lookFont(.detail, on ? .semibold : .regular).monospaced()
                    .foregroundStyle(Look.text)
                    .lineLimit(1)
                    .truncationMode(.head)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Text(ProjectGitRules.counts(added: file.added, removed: file.removed))
                    .lookFont(.fine).monospacedDigit()
                    .foregroundStyle(Look.muted)
                    .fixedSize()
            }
            .padding(.vertical, 4)
            .padding(.horizontal, 6)
            .background(shape.fill(Look.selected).opacity(on ? 1 : 0))
            .contentShape(shape)
        }
        .buttonStyle(.plain)
        .clickable()
        // The path the row cuts, and what is staged: git's own two letters.
        .help(file.path + "\n" + ProjectGitDiffRows.staged(x: file.x, y: file.y))
        .accessibilityLabel("\(file.path), \(file.word)")
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    @ViewBuilder
    private var diffColumn: some View {
        if let diff, diff.available {
            VStack(alignment: .leading, spacing: 0) {
                diffHead(diff)
                Rectangle().fill(Look.line).frame(height: 1)
                ScrollView(.vertical) {
                    LazyVStack(alignment: .leading, spacing: 0) {
                        ForEach(ProjectGitDiffRows.rows(diff.text)) { row in
                            ProjectGitDiffLine(row: row)
                        }
                        if diff.truncated {
                            Text("The rest of this file's changes is not shown.")
                                .lookFont(.detail)
                                .foregroundStyle(Look.muted)
                                .padding(12)
                        }
                    }
                    .textSelection(.enabled)
                }
            }
        } else if diffLoading {
            LookLoading("Reading the changes")
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else if let reason = diff?.reason, !reason.isEmpty {
            words(reason)
        } else if page?.filesTotal == 0 {
            LookEmptyPage(symbol: "checkmark", title: "Nothing changed yet",
                          detail: "Every file matches the last commit"
                            + (page?.branch.isEmpty == false ? " on \(page!.branch)." : "."))
        } else {
            words("Pick a file to see what changed.")
        }
    }

    private func words(_ text: String) -> some View {
        Text(text)
            .lookFont(.body)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
            .textSelection(.enabled)
            .padding(14)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private func diffHead(_ diff: ProjectGitDiff) -> some View {
        let file = page?.files.first { $0.index == diff.index }
        let counts = file.map { ProjectGitRules.counts(added: $0.added, removed: $0.removed) } ?? ""
        let path = URL(fileURLWithPath: root).appendingPathComponent(diff.path).path
        // One line, cut in the middle: beside its counts where it fits whole,
        // else over them.
        let name = Text(diff.path)
            .lookFont(.detail, .semibold).monospaced()
            .foregroundStyle(Look.text)
            .lineLimit(1)
            .truncationMode(.middle)
            .help(diff.path)
            .textSelection(.enabled)
        let rest = Group {
            Text([file?.word ?? "", counts].filter { !$0.isEmpty }
                .joined(separator: " \u{00B7} "))
                .lookFont(.detail).monospacedDigit()
                .foregroundStyle(Look.muted)
                .fixedSize()
            Spacer(minLength: 4)
            if file?.word != "deleted" {
                LookVerbButton(verb: LookVerb(id: "git_editor", title: "Open in editor",
                                              role: .quiet) { ProjectGitEditor.open(path) },
                               size: .small)
                    .fixedSize()
            }
        }
        return ViewThatFits(in: .horizontal) {
            HStack(alignment: .firstTextBaseline, spacing: 8) { name; rest }
            VStack(alignment: .leading, spacing: 0) {
                name
                HStack(alignment: .firstTextBaseline, spacing: 8) { rest }
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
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

    static func tone(_ word: String) -> LookTag.Tone {
        switch word {
        case "conflict", "deleted": return .failed
        case "untracked", "added": return .good
        default: return .plain
        }
    }
}

/// A file's diff as rows with their line numbers, before and after.
enum ProjectGitDiffRows {
    struct Row: Identifiable, Equatable {
        let id: Int
        let kind: ProjectGitRules.LineKind
        var old: Int?
        var new: Int?
        let text: String
    }

    static func rows(_ text: String) -> [Row] {
        var old = 0, new = 0, left = 0, right = 0
        var out: [Row] = []
        for (id, line) in text.split(separator: "\n", omittingEmptySubsequences: false).enumerated() {
            // Git writes an empty line of the file as one space.
            if line.isEmpty { continue }
            // Inside a hunk its own counts say how many lines are the file's,
            // so a removed line that starts with dashes is never a heading.
            if left > 0 || right > 0 {
                let words = String(line.dropFirst())
                switch line.first {
                case "+":
                    out.append(Row(id: id, kind: .added, new: new, text: words))
                    new += 1; right -= 1
                case "-":
                    out.append(Row(id: id, kind: .removed, old: old, text: words))
                    old += 1; left -= 1
                case "\\":
                    out.append(Row(id: id, kind: .meta, text: String(line)))
                default:
                    out.append(Row(id: id, kind: .plain, old: old, new: new, text: words))
                    old += 1; new += 1; left -= 1; right -= 1
                }
                continue
            }
            // A file git does not know yet comes as one heading and its lines.
            if id == 0, line.hasPrefix("new file, ") { (new, right) = (1, .max) }
            let kind = ProjectGitRules.kind(of: line)
            if kind == .hunk, let at = starts(line) {
                (old, left, new, right) = at
            }
            out.append(Row(id: id, kind: kind, text: String(line)))
        }
        return out
    }

    /// `@@ -12,3 +14 @@` as 12, 3, 14, 1.
    private static func starts(_ line: Substring) -> (Int, Int, Int, Int)? {
        let parts = line.split(separator: " ")
        guard parts.count >= 3, let a = side(parts[1], "-"), let b = side(parts[2], "+")
        else { return nil }
        return (a.0, a.1, b.0, b.1)
    }

    private static func side(_ word: Substring, _ mark: Character) -> (Int, Int)? {
        guard word.first == mark else { return nil }
        let numbers = word.dropFirst().split(separator: ",").map { Int($0) }
        guard let from = numbers.first ?? nil else { return nil }
        return (from, numbers.count > 1 ? numbers[1] ?? 1 : 1)
    }

    /// Git's two letters in words: what the next commit already takes.
    static func staged(x: String, y: String) -> String {
        let index = x.trimmingCharacters(in: .whitespaces)
        let tree = y.trimmingCharacters(in: .whitespaces)
        if index.isEmpty || index == "?" { return "Not staged" }
        return tree.isEmpty ? "Staged" : "Staged, with later changes that are not"
    }
}

/// One line of the diff: its numbers, its mark and its words, whole.
private struct ProjectGitDiffLine: View {
    let row: ProjectGitDiffRows.Row

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            if row.kind == .hunk || row.kind == .meta {
                Text(row.text)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                Text(number(row.old)).frame(width: 34, alignment: .trailing)
                    .foregroundStyle(Look.muted)
                    .accessibilityHidden(true)
                Text(number(row.new)).frame(width: 34, alignment: .trailing)
                    .foregroundStyle(Look.muted)
                    .accessibilityHidden(true)
                Text(mark).frame(width: 8)
                    .foregroundStyle(row.kind == .added ? Look.accent : Look.danger)
                Text(row.text.isEmpty ? " " : row.text)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
        }
        .lookFont(.detail).monospaced()
        .padding(.horizontal, 10)
        .padding(.vertical, row.kind == .hunk ? 5 : 1)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background { ground }
    }

    private var mark: String {
        switch row.kind {
        case .added: return "+"
        case .removed: return "\u{2212}"
        default: return " "
        }
    }

    private func number(_ line: Int?) -> String { line.map(String.init) ?? "" }

    @ViewBuilder
    private var ground: some View {
        switch row.kind {
        case .added: Rectangle().fill(Look.accentSoft)
        case .removed: Rectangle().fill(Look.dangerSoft)
        case .hunk: Rectangle().fill(Look.raised)
        case .meta, .plain: EmptyView()
        }
    }
}

/// Opens a changed file to be read and edited, never run: VS Code where it is
/// installed, else the Mac's own text editor.
@MainActor
enum ProjectGitEditor {
    static func open(_ path: String) {
        let code = URL(fileURLWithPath: "/Applications/Visual Studio Code.app")
        let editor = FileManager.default.fileExists(atPath: code.path) ? code
            : NSWorkspace.shared.urlForApplication(toOpen: .plainText)
        guard let editor else { return }
        NSWorkspace.shared.open([URL(fileURLWithPath: path)], withApplicationAt: editor,
                                configuration: NSWorkspace.OpenConfiguration()) { _, error in
            guard error == nil else { return }
            DispatchQueue.main.async {
                NotificationCenter.default.post(name: .panelDidJump, object: nil)
            }
        }
    }
}
