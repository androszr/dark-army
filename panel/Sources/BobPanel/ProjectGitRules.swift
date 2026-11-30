import Foundation

/// The words the git page is drawn with — Foundation only, copied
/// **byte-equal** into `ios/BobPhone/ProjectGitRules.swift`
/// (`test_project_git.py`).
enum ProjectGitRules {
    /// `main · ↑2 ↓1 from origin/main · merging · 3 stashed`.
    static func headline(branch: String, detached: Bool, upstream: String,
                         ahead: Int, behind: Int, operation: String,
                         stash: Int) -> String {
        var parts: [String] = [detached ? "detached HEAD" : (branch.isEmpty ? "no branch" : branch)]
        if !upstream.isEmpty {
            if ahead == 0 && behind == 0 {
                parts.append("level with \(upstream)")
            } else {
                var counts: [String] = []
                if ahead > 0 { counts.append("↑\(ahead)") }
                if behind > 0 { counts.append("↓\(behind)") }
                parts.append(counts.joined(separator: " ") + " from \(upstream)")
            }
        } else if !detached && !branch.isEmpty {
            parts.append("no upstream")
        }
        if !operation.isEmpty { parts.append(operation) }
        if stash > 0 { parts.append("\(stash) stashed") }
        return parts.joined(separator: " · ")
    }

    /// `+12 −3`, or `binary`, or nothing for a file with no line counts.
    static func counts(added: Int, removed: Int) -> String {
        if added < 0 || removed < 0 { return "binary" }
        if added == 0 && removed == 0 { return "" }
        return "+\(added) −\(removed)"
    }

    /// `3 changed files` / `clean`.
    static func filesLine(total: Int, truncated: Bool, shown: Int) -> String {
        if total == 0 { return "clean — nothing changed since the last commit" }
        let noun = total == 1 ? "changed file" : "changed files"
        return truncated ? "\(total) \(noun), first \(shown) shown" : "\(total) \(noun)"
    }

    /// The kind of a diff line, for its colour.
    enum LineKind { case added, removed, hunk, meta, plain }

    static func kind(of line: Substring) -> LineKind {
        if line.hasPrefix("+++") || line.hasPrefix("---") || line.hasPrefix("diff ")
            || line.hasPrefix("index ") || line.hasPrefix("new file") { return .meta }
        if line.hasPrefix("@@") { return .hunk }
        if line.hasPrefix("+") { return .added }
        if line.hasPrefix("-") { return .removed }
        return .plain
    }
}
