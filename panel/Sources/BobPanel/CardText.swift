import Foundation

/// Pure helpers for words an agent wrote on a card (a work report, a review's
/// reply): "Key: value" lines read as a label and a value, and a labelled
/// line starts its own block instead of being joined to the line above by
/// markdown. Not a Markdown rule — `Markdown` is byte-pinned and untouched;
/// this runs before it. The phone carries a copy (`PhoneCardText`,
/// `ios/BobPhone/WorkRecordView.swift`); both move together.
enum CardText {
    /// A line that opens with `Label:` — optionally bold (`**Label:**`) — one
    /// to three words, capitalised, at most 24 characters. Prose that merely
    /// contains a colon never matches: the label must be the line's start.
    static func labelled(_ line: String) -> (label: String, value: String)? {
        var rest = Substring(line)
        let bold = rest.hasPrefix("**")
        if bold { rest = rest.dropFirst(2) }
        guard let colon = rest.firstIndex(of: ":") else { return nil }
        var label = String(rest[rest.startIndex..<colon])
        var after = rest[rest.index(after: colon)...]
        if bold {
            // `**Label:** value` or `**Label**: value`.
            if label.hasSuffix("**") { label.removeLast(2) }
            if after.hasPrefix("**") { after = after.dropFirst(2) }
        }
        guard let first = label.unicodeScalars.first,
              CharacterSet.uppercaseLetters.contains(first),
              label.count <= 24,
              label.split(separator: " ").count <= 3,
              label.unicodeScalars.allSatisfy({
                  CharacterSet.alphanumerics.contains($0) || $0 == " " || $0 == "-"
              })
        else { return nil }
        // `https://…` and `a:b` are not labels: a colon is followed by a
        // space or ends the line.
        guard after.isEmpty || after.hasPrefix(" ") || after.hasPrefix("\t") else { return nil }
        let value = after.trimmingCharacters(in: .whitespaces)
        return (label.trimmingCharacters(in: .whitespaces), value)
    }

    private static func isListItem(_ line: String) -> Bool {
        let t = line.drop(while: { $0 == " " })
        if t.hasPrefix("- ") || t.hasPrefix("* ") || t.hasPrefix("• ") { return true }
        let digits = t.prefix(while: { $0.isNumber })
        return !digits.isEmpty && t.dropFirst(digits.count).hasPrefix(". ")
    }

    /// The markdown source with a blank line before every labelled line that
    /// follows text, and after a labelled line that a list follows — so each
    /// field is its own block. Fenced code is left as written.
    static func separated(_ text: String) -> String {
        let lines = text.components(separatedBy: "\n")
        var out: [String] = []
        var fenced = false
        for (i, line) in lines.enumerated() {
            if line.trimmingCharacters(in: .whitespaces).hasPrefix("```") { fenced.toggle() }
            if !fenced, labelled(line) != nil, let prev = out.last,
               !prev.trimmingCharacters(in: .whitespaces).isEmpty {
                out.append("")
            }
            if !fenced, i > 0, isListItem(line), let prev = out.last,
               labelled(prev) != nil {
                out.append("")
            }
            out.append(line)
        }
        return out.joined(separator: "\n")
    }

    enum Part: Equatable {
        /// Consecutive `Label: value` lines, each with a value.
        case fields([Field])
        case markdown(String)
    }

    struct Field: Equatable {
        let label: String
        let value: String
    }

    /// A message split into runs of label/value lines and the markdown
    /// between them. A label with no value (`Review findings:`) stays in the
    /// markdown, where the list under it belongs.
    static func parts(_ text: String) -> [Part] {
        var parts: [Part] = []
        var fields: [Field] = []
        var prose: [String] = []
        var fenced = false
        func flushFields() {
            if !fields.isEmpty { parts.append(.fields(fields)); fields = [] }
        }
        func flushProse() {
            let joined = prose.joined(separator: "\n")
                .trimmingCharacters(in: .whitespacesAndNewlines)
            if !joined.isEmpty { parts.append(.markdown(joined)) }
            prose = []
        }
        for line in text.components(separatedBy: "\n") {
            if line.trimmingCharacters(in: .whitespaces).hasPrefix("```") { fenced.toggle() }
            if !fenced, let f = labelled(line), !f.value.isEmpty {
                flushProse()
                fields.append(Field(label: f.label, value: f.value))
            } else {
                if !fields.isEmpty, line.trimmingCharacters(in: .whitespaces).isEmpty {
                    flushFields()
                    continue
                }
                flushFields()
                prose.append(line)
            }
        }
        flushFields()
        flushProse()
        return parts
    }
}
