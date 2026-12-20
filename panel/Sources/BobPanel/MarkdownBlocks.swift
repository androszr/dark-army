import Foundation

/// The three native blocks an agent may write into any reply or report:
/// a fence named `chart`, `compare` or `checklist`, whose body is a Markdown
/// table or a short list, so the same text still reads as an ordinary table
/// or list anywhere else.
///
/// **A copy on the phone, and one parser.** This file is byte-identical to
/// `ios/BobPhone/MarkdownBlocks.swift` from the line `enum MarkdownBlocks {`
/// down (`host/tests/test_markdown_blocks.py`), and both copies are run under
/// `swiftc` over one case table, so the two clients draw the same blocks from
/// the same text. Foundation only: the drawing is `MarkdownNativeBlock`, in
/// `Markdown.swift`.
///
/// **A block is good or it is code.** `parse` returns nil for an unknown kind,
/// a body over a cap or anything malformed, and the caller then draws the
/// ordinary code block it always did. It never truncates (a cut chart would
/// state a wrong picture) and never repairs (the splitter here is stricter
/// than the prose reader's `Markdown.tableRows`, which pads ragged rows).
/// The grammar is written once in `docs/agent-pack.md`, *Native blocks*.
enum MarkdownBlocks {

    static let kinds = ["chart", "compare", "checklist"]

    static let maxBodyBytes = 8_000
    static let maxCellChars = 160
    static let maxChartRows = 24
    static let maxSeries = 3
    static let maxCompareRows = 12
    static let maxCompareColumns = 6
    static let maxChecklistItems = 40

    /// A checklist item's box: none where the agent wrote none.
    enum Box: Equatable { case absent, open, done }

    struct ChartRow: Equatable {
        let label: String
        let values: [Double]
        /// Each value as it was written (`$1,200`, `45%`), drawn beside its bar.
        let shown: [String]
    }

    struct Chart: Equatable {
        let caption: String
        let series: [String]
        let rows: [ChartRow]
    }

    struct CompareItem: Equatable {
        let name: String
        let values: [String]
    }

    struct Compare: Equatable {
        let caption: String
        /// The header's cells after the first (the first names the options).
        let columns: [String]
        let items: [CompareItem]
    }

    struct ChecklistItem: Equatable {
        /// `1.` where the agent numbered the line, else empty.
        let marker: String
        let box: Box
        let text: String
    }

    struct Checklist: Equatable {
        let caption: String
        let items: [ChecklistItem]
    }

    enum Native: Equatable {
        case chart(Chart)
        case compare(Compare)
        case checklist(Checklist)

        var kind: String {
            switch self {
            case .chart: return "chart"
            case .compare: return "compare"
            case .checklist: return "checklist"
            }
        }
    }

    // MARK: - Memo

    private final class NativeBox {
        let native: Native?
        init(_ native: Native?) { self.native = native }
    }

    /// Keyed by the kind and the body: the parse is a pure function of both,
    /// and the kind is in the key so a fallback is never served as a block.
    private static let memo: NSCache<NSString, NativeBox> = {
        let cache = NSCache<NSString, NativeBox>()
        cache.countLimit = 256
        return cache
    }()

    /// The block a fence holds, or nil when it is to be drawn as code.
    static func parse(lang: String, body: String) -> Native? {
        guard kinds.contains(lang) else { return nil }
        let key = (lang + "\u{0}" + body) as NSString
        if let held = memo.object(forKey: key) { return held.native }
        let parsed = build(lang: lang, body: body)
        memo.setObject(NativeBox(parsed), forKey: key)
        return parsed
    }

    private static func build(lang: String, body: String) -> Native? {
        guard body.utf8.count <= maxBodyBytes else { return nil }
        let text = body.replacingOccurrences(of: "\r\n", with: "\n")
            .replacingOccurrences(of: "\t", with: "    ")
        let lines = text.components(separatedBy: "\n")
        switch lang {
        case "chart": return chart(lines).map { .chart($0) }
        case "compare": return compare(lines).map { .compare($0) }
        case "checklist": return checklist(lines).map { .checklist($0) }
        default: return nil
        }
    }

    // MARK: - Tables

    private struct Table {
        let caption: String
        let header: [String]
        let rows: [[String]]
    }

    private static func isRow(_ line: String) -> Bool {
        line.count >= 2 && line.hasPrefix("|") && line.hasSuffix("|")
    }

    /// The cells between the outer pipes; `\|` is a literal pipe.
    private static func cells(_ line: String) -> [String] {
        var out: [String] = []
        var current = ""
        var escaped = false
        let inner = Array(line.dropFirst().dropLast())
        for ch in inner {
            if escaped {
                if ch != "|" { current.append("\\") }
                current.append(ch)
                escaped = false
            } else if ch == "\\" {
                escaped = true
            } else if ch == "|" {
                out.append(current.trimmingCharacters(in: .whitespaces))
                current = ""
            } else {
                current.append(ch)
            }
        }
        if escaped { current.append("\\") }
        out.append(current.trimmingCharacters(in: .whitespaces))
        return out
    }

    private static func isAlignment(_ cell: String) -> Bool {
        var body = Substring(cell)
        if body.hasPrefix(":") { body = body.dropFirst() }
        if body.hasSuffix(":") { body = body.dropLast() }
        return !body.isEmpty && body.allSatisfy { $0 == "-" }
    }

    /// Strict: a header, the alignment row, at least one data row, every row
    /// opened and closed by a pipe with the header's cell count, no blank line
    /// inside, at most one caption line before it and nothing after it.
    private static func table(_ lines: [String]) -> Table? {
        let trimmed = lines.map { $0.trimmingCharacters(in: .whitespaces) }
        guard let first = trimmed.firstIndex(where: { $0.hasPrefix("|") }) else { return nil }
        let before = trimmed[..<first].filter { !$0.isEmpty }
        guard before.count <= 1 else { return nil }
        var last = trimmed.count - 1
        while last > first, trimmed[last].isEmpty { last -= 1 }
        let span = Array(trimmed[first...last])
        guard span.count >= 3, span.allSatisfy(isRow) else { return nil }
        let header = cells(span[0])
        let align = cells(span[1])
        guard header.count >= 2, align.count == header.count, align.allSatisfy(isAlignment)
        else { return nil }
        var rows: [[String]] = []
        for line in span.dropFirst(2) {
            let row = cells(line)
            guard row.count == header.count else { return nil }
            rows.append(row)
        }
        let all = header + rows.flatMap { $0 } + [before.first ?? ""]
        guard all.allSatisfy({ $0.count <= maxCellChars }) else { return nil }
        return Table(caption: before.first ?? "", header: header, rows: rows)
    }

    // MARK: - chart

    private static func chart(_ lines: [String]) -> Chart? {
        guard let table = table(lines) else { return nil }
        let series = Array(table.header.dropFirst())
        guard (1...maxSeries).contains(series.count),
              table.rows.count <= maxChartRows else { return nil }
        var rows: [ChartRow] = []
        var positive = false
        for row in table.rows {
            var values: [Double] = []
            for cell in row.dropFirst() {
                guard let value = number(cell) else { return nil }
                if value > 0 { positive = true }
                values.append(value)
            }
            rows.append(ChartRow(label: row[0], values: values, shown: Array(row.dropFirst())))
        }
        guard positive else { return nil }
        return Chart(caption: table.caption, series: series, rows: rows)
    }

    /// A value cell: one optional `$`, `€` or `£`; digits with `,` thousands
    /// separators and at most one `.`; then nothing, `%` or a unit of one to
    /// three ASCII letters, one space allowed before it. Never negative,
    /// never `inf` or `nan`.
    static func number(_ cell: String) -> Double? {
        let chars = Array(cell)
        var i = 0
        if i < chars.count, "$€£".contains(chars[i]) { i += 1 }
        var digits = ""
        var dot = false
        while i < chars.count {
            let c = chars[i]
            if c >= "0" && c <= "9" {
                digits.append(c)
            } else if c == ",", !dot, !digits.isEmpty, i + 1 < chars.count,
                      chars[i + 1] >= "0" && chars[i + 1] <= "9" {
                // a thousands separator: dropped
            } else if c == ".", !dot, !digits.isEmpty, i + 1 < chars.count,
                      chars[i + 1] >= "0" && chars[i + 1] <= "9" {
                dot = true
                digits.append(c)
            } else {
                break
            }
            i += 1
        }
        guard !digits.isEmpty else { return nil }
        var rest = Substring(String(chars[i...]))
        let spaced = rest.hasPrefix(" ")
        if spaced { rest = rest.dropFirst() }
        if rest.isEmpty {
            guard !spaced else { return nil }
        } else if rest != "%" {
            guard (1...3).contains(rest.count),
                  rest.allSatisfy({ ($0 >= "a" && $0 <= "z") || ($0 >= "A" && $0 <= "Z") })
            else { return nil }
        }
        guard let value = Double(digits), value.isFinite else { return nil }
        return value
    }

    // MARK: - compare

    private static func compare(_ lines: [String]) -> Compare? {
        guard let table = table(lines),
              table.header.count <= maxCompareColumns,
              table.rows.count <= maxCompareRows else { return nil }
        return Compare(
            caption: table.caption,
            columns: Array(table.header.dropFirst()),
            items: table.rows.map { CompareItem(name: $0[0], values: Array($0.dropFirst())) })
    }

    // MARK: - checklist

    private static func checklist(_ lines: [String]) -> Checklist? {
        var caption: String?
        var items: [ChecklistItem] = []
        for raw in lines {
            let trimmed = raw.trimmingCharacters(in: .whitespaces)
            if trimmed.isEmpty { continue }
            let indent = raw.prefix { $0 == " " }.count
            if indent >= 2 {
                // The hanging indent: the line carries on the previous item.
                guard let last = items.last else { return nil }
                items[items.count - 1] = ChecklistItem(
                    marker: last.marker, box: last.box, text: last.text + " " + trimmed)
            } else if let item = item(trimmed) {
                items.append(item)
            } else if items.isEmpty, caption == nil {
                caption = trimmed
            } else {
                return nil
            }
        }
        guard !items.isEmpty, items.count <= maxChecklistItems,
              items.allSatisfy({ !$0.text.isEmpty && $0.text.count <= maxCellChars }),
              (caption ?? "").count <= maxCellChars else { return nil }
        return Checklist(caption: caption ?? "", items: items)
    }

    /// `- `, `* ` or `N. `, then optionally `[ ]`, `[x]` or `[X]`, then text.
    private static func item(_ line: String) -> ChecklistItem? {
        var rest = Substring(line)
        var marker = ""
        if rest.hasPrefix("- ") || rest.hasPrefix("* ") {
            rest = rest.dropFirst(2)
        } else {
            let digits = rest.prefix { $0 >= "0" && $0 <= "9" }
            guard !digits.isEmpty, digits.count <= 6 else { return nil }
            let after = rest.dropFirst(digits.count)
            guard after.hasPrefix(". ") else { return nil }
            marker = digits + "."
            rest = after.dropFirst(2)
        }
        rest = rest.drop { $0 == " " }
        var box = Box.absent
        for (token, state) in [("[ ]", Box.open), ("[x]", Box.done), ("[X]", Box.done)]
        where rest.hasPrefix(token) {
            let tail = rest.dropFirst(token.count)
            if tail.isEmpty || tail.hasPrefix(" ") {
                box = state
                rest = tail
            }
            break
        }
        let text = rest.trimmingCharacters(in: .whitespaces)
        guard !text.isEmpty else { return nil }
        return ChecklistItem(marker: marker, box: box, text: text)
    }
}
