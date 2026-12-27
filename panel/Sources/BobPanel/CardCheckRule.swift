import Foundation

// A check's steps as rows. A byte copy of the phone's rule
// (`ios/BobPhone/CardCheckRule.swift`) from the first enum down, pinned by
// `host/tests/test_mac_board_cards.py`.

enum CardCheckRule {
    struct Step: Equatable, Identifiable {
        let id: Int
        let text: String
    }

    private static func isHeading(_ line: String) -> Bool { line.hasPrefix("#") }

    /// The text of a numbered or bulleted line without its mark, else nil.
    private static func item(_ line: String) -> String? {
        for mark in ["- ", "* ", "• "] where line.hasPrefix(mark) {
            return String(line.dropFirst(mark.count))
        }
        let digits = line.prefix(while: { $0.isNumber })
        guard !digits.isEmpty else { return nil }
        let rest = line.dropFirst(digits.count)
        guard rest.hasPrefix(". ") || rest.hasPrefix(") ") else { return nil }
        return String(rest.dropFirst(2))
    }

    private static func isReason(_ line: String) -> Bool {
        line.lowercased().hasPrefix("why not automated")
    }

    /// A `## Why not automated` heading, the reason under it.
    private static func isReasonHeading(_ line: String) -> Bool {
        isHeading(line) && isReason(String(line.drop(while: { $0 == "#" || $0 == " " })))
    }

    /// The rows of a check file's `## Steps`, or of the card's own numbered or
    /// arrowed `manual_steps`; the whole text as one row when it has neither.
    static func steps(_ text: String) -> [Step] {
        let lines = text.components(separatedBy: "\n")
            .map { $0.trimmingCharacters(in: .whitespaces) }
        var body = Array(lines.prefix(while: { !isReasonHeading($0) }))
        if let at = lines.firstIndex(where: {
            isHeading($0) && $0.drop(while: { $0 == "#" || $0 == " " })
                .lowercased() == "steps"
        }) {
            body = Array(lines[(at + 1)...].prefix(while: { !isHeading($0) }))
        }
        var rows: [String] = []
        for line in body where !isReason(line) {
            if let found = item(line) {
                rows.append(found)
            } else if !line.isEmpty, !rows.isEmpty, !isHeading(line) {
                rows[rows.count - 1] += " " + line
            }
        }
        if rows.count < 2 {
            let joined = rows.first ?? body.filter { !isReason($0) && !isHeading($0) }
                .joined(separator: " ")
            let arrows = joined.components(separatedBy: "→")
                .map { $0.trimmingCharacters(in: .whitespaces) }
                .filter { !$0.isEmpty }
            if arrows.count > 1 {
                rows = arrows.map { item($0) ?? $0 }
            } else if rows.isEmpty {
                let whole = text.trimmingCharacters(in: .whitespacesAndNewlines)
                rows = whole.isEmpty ? [] : [whole]
            }
        }
        return rows.enumerated().map { Step(id: $0.offset, text: $0.element) }
    }

    /// The "Why not automated:" line, or "".
    static func reason(_ text: String) -> String {
        let lines = text.components(separatedBy: "\n")
            .map { $0.trimmingCharacters(in: .whitespaces) }
        if let line = lines.first(where: isReason) { return line }
        guard let at = lines.firstIndex(where: isReasonHeading) else { return "" }
        let said = lines[(at + 1)...].prefix(while: { !isHeading($0) })
            .filter { !$0.isEmpty }
            .joined(separator: " ")
        return said.isEmpty ? "" : "Why not automated: " + said
    }
}
