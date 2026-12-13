import Foundation

/// Notes left on the changed lines of a card's own diff
/// (`docs/card-worktrees.md`, *Notes on changed lines*). Foundation only: the
/// numbering of a unified diff, a line's anchor, a held note and its wire
/// payload. Colour is `ProjectGitRules.kind(of:)`'s, read and never copied.
enum DiffNotes {
    /// One line of a file's diff with the numbers it carries: `old` for a
    /// removed or context line, `new` for an added or context line. A hunk
    /// header, a meta line and a `\ No newline at end of file` line carry none.
    struct Line: Equatable {
        var kind: ProjectGitRules.LineKind
        var old: Int?
        var new: Int?
        var text: Substring
    }

    /// A note the person wrote on one line, held until the press.
    struct Note: Equatable, Identifiable {
        var path: String
        /// `new` for an added or context line, `old` for a removed one.
        var side: String
        var line: Int
        var text: String
        var tip: String

        var id: String { "\(path)|\(side)|\(line)|\(text)" }
    }

    /// Numbers every line of `diff`. Each `@@ -a[,b] +c[,d] @@` header opens a
    /// hunk of `b` old and `d` new lines (one when the count is absent); inside
    /// it `+` takes the next new number, `-` the next old, anything else both.
    /// A header that does not parse numbers nothing until the next good one.
    static func lines(_ diff: String) -> [Line] {
        var out: [Line] = []
        var old = 0, new = 0
        var oldLeft = 0, newLeft = 0
        var inHunk = false
        for raw in diff.split(separator: "\n", omittingEmptySubsequences: false) {
            let line = raw.hasSuffix("\r") ? raw.dropLast() : raw
            if line.hasPrefix("@@") {
                if let h = header(line) {
                    old = h.old; new = h.new
                    oldLeft = h.oldCount; newLeft = h.newCount
                    inHunk = true
                } else {
                    inHunk = false
                }
                out.append(Line(kind: .hunk, old: nil, new: nil, text: line))
                continue
            }
            var kind = ProjectGitRules.kind(of: line)
            if inHunk && (oldLeft > 0 || newLeft > 0) {
                if line.hasPrefix("\\") {
                    out.append(Line(kind: .plain, old: nil, new: nil, text: line))
                } else if line.hasPrefix("+") {
                    kind = .added
                    out.append(Line(kind: kind, old: nil, new: new, text: line))
                    new += 1; newLeft -= 1
                } else if line.hasPrefix("-") {
                    kind = .removed
                    out.append(Line(kind: kind, old: old, new: nil, text: line))
                    old += 1; oldLeft -= 1
                } else {
                    out.append(Line(kind: kind == .meta ? .plain : kind,
                                    old: old, new: new, text: line))
                    old += 1; new += 1; oldLeft -= 1; newLeft -= 1
                }
            } else {
                // Outside any hunk — a file header, or a diff cut short.
                inHunk = false
                out.append(Line(kind: kind, old: nil, new: nil, text: line))
            }
        }
        return out
    }

    private static func header(_ line: Substring)
        -> (old: Int, oldCount: Int, new: Int, newCount: Int)? {
        // "@@ -a[,b] +c[,d] @@ ..."
        let parts = line.split(separator: " ", maxSplits: 4,
                               omittingEmptySubsequences: true)
        guard parts.count >= 3, parts[0] == "@@",
              let o = range(parts[1], sign: "-"),
              let n = range(parts[2], sign: "+") else { return nil }
        return (o.start, o.count, n.start, n.count)
    }

    private static func range(_ token: Substring, sign: Character)
        -> (start: Int, count: Int)? {
        guard token.first == sign else { return nil }
        let pieces = token.dropFirst().split(separator: ",", omittingEmptySubsequences: false)
        guard pieces.count == 1 || pieces.count == 2,
              let start = Int(pieces[0]), start >= 0 else { return nil }
        if pieces.count == 2 {
            guard let count = Int(pieces[1]), count >= 0 else { return nil }
            return (start, count)
        }
        return (start, 1)
    }

    /// What a note on `line` is pinned to: added and context lines on the new
    /// file, removed lines on the old one; nothing for the rest.
    static func anchor(_ line: Line) -> (side: String, number: Int)? {
        switch line.kind {
        case .added, .plain:
            if let n = line.new { return ("new", n) }
            return nil
        case .removed:
            if let o = line.old { return ("old", o) }
            return nil
        case .hunk, .meta:
            return nil
        }
    }

    /// The wire form of the held notes: `path`, `side`, `line`, `text`, `tip`.
    static func payload(_ notes: [Note]) -> [[String: Any]] {
        notes.map { ["path": $0.path, "side": $0.side, "line": $0.line,
                     "text": $0.text, "tip": $0.tip] }
    }

    static func buttonTitle(count: Int) -> String {
        "SEND \(count) NOTE\(count == 1 ? "" : "S")"
    }
}
