import SwiftUI

/// Counts the native blocks the Mac draws, once per document text and kind per
/// panel run, as the anonymous event `markdown_block_shown` (`kind`, and
/// `drawn`: `native`, or `fallback` for a fence that broke the grammar). No
/// text goes anywhere. The phone's copy is a no-op: it has no sender of its
/// own for a render.
enum MarkdownBlockSeen {
    @MainActor private static var seen = Set<Int>()

    @MainActor
    static func note(kind: String, native: Bool, source: String) {
        guard seen.insert(source.hashValue ^ kind.hashValue).inserted else { return }
        PanelAnalytics.track("markdown_block_shown",
                             ["kind": kind, "drawn": native ? "native" : "fallback"])
    }
}

/// Rendering the documents a board card points at.
///
/// The reader in `BoardCardSheet` opened a plan and drew it as one monospaced
/// `Text`, which is the file rather than the document: `# The specialist
/// agents` and `**Date:** 2026-08-22` read as punctuation, a fenced block is
/// indistinguishable from the prose around it, and the banner comments that
/// separate a plan's zones — sixty `=` characters inside an HTML comment —
/// take four lines of a 240pt pane to say nothing. Nearly every document a card
/// references is a plan, and a plan is written to be *read*.
///
/// **A parser rather than a library.** There is none available here: the panel
/// is a plain SwiftUI executable with no package dependencies, and the platform
/// gives only `AttributedString(markdown:)`, which handles the *inline* half
/// (bold, italic, inline code, links) and has no concept of a heading, a list
/// or a fence — it flattens a whole document into one run. So the block
/// structure is parsed here, line by line, and each block's text is handed to
/// the platform for its inline half. That split is also why this is small: the
/// hard part of Markdown is emphasis nesting, and it is not ours.
///
/// **Only web links are live.** A referenced document or a chat reply may have
/// been written by an agent, and `AttributedString` hands `Text` a live
/// `.link` that opens on a click. An `http`/`https` address opens in the
/// default browser, which is what a person clicking it wants; every other
/// scheme (`file:`, an app's own) is stripped to its label, so untrusted text
/// cannot aim the Mac at a local file or another app. Bare web addresses in
/// prose are made live too (`autolinkBareURLs`).
///
/// **Only `.md` is rendered.** A card can point at source, and source drawn as
/// Markdown is mangled — `# comment` becomes a headline, `*` becomes emphasis.
/// `BoardDocuments.isMarkdown` decides, and everything else keeps the
/// monospaced verbatim view it always had.
enum Markdown {

    /// One parsed block. `id` is the index, assigned on the way out: a document
    /// is re-parsed whole whenever it changes, so there is no identity to
    /// preserve across edits and a positional id is honest about that.
    struct Block: Identifiable {
        enum Kind {
            case heading(level: Int)
            /// `indent` is the source's leading spaces, floored into the same
            /// depths a bullet uses: a paragraph written under a list item —
            /// blank line, then indented text — is part of that item, and
            /// flattening it to the margin is what makes a plan's "How I'll
            /// build it" read as twice as many top-level points as it has.
            case paragraph(indent: Int)
            /// `marker` is what to draw in the gutter — a bullet, or the
            /// original number, which is kept rather than recomputed so a list
            /// starting at 3 still starts at 3.
            case bullet(depth: Int, marker: String)
            case code
            case quote
            case rule
            /// A run of `|`-delimited rows. Drawn as a real grid — header
            /// row, alignment row dropped from the cells (and read by
            /// `tableAlignments`), each cell rendered inline — because
            /// verbatim rows on a phone-wide pane were a wall of pipes with
            /// the backticks still in them. `tableRows` does the split.
            case table
        }
        let id: Int
        let kind: Kind
        let text: String
        /// A code block's info string (```swift → "swift"), else empty.
        var lang: String = ""
        /// A fence still open at the end of the document. It is a code block
        /// (as it always was), and never a native block: the agent may still
        /// be writing it.
        var unclosed: Bool = false
    }

    // MARK: - Parsing

    private static let fence = "```"
    private static let commentOpen = "<!--"
    private static let commentClose = "-->"

    // MARK: - Memo

    /// Both parses are pure functions of the source string and nothing
    /// else — `base` and `mono` are applied when the blocks are drawn — so
    /// each is remembered by its source. A chat row scrolled back into view,
    /// a reopened card and a revealing answer's settled prefix are drawn from
    /// what was already read rather than parsed again. `NSCache` evicts under
    /// memory pressure; a miss is a re-parse, never a wrong answer. If a
    /// parse ever reads anything but its text, the key must grow with it.
    private final class BlocksBox {
        let blocks: [Block]
        init(_ blocks: [Block]) { self.blocks = blocks }
    }
    private final class InlineBox {
        let text: AttributedString
        init(_ text: AttributedString) { self.text = text }
    }
    private static let blockMemo: NSCache<NSString, BlocksBox> = {
        let cache = NSCache<NSString, BlocksBox>()
        cache.countLimit = 512
        return cache
    }()
    private static let inlineMemo: NSCache<NSString, InlineBox> = {
        let cache = NSCache<NSString, InlineBox>()
        cache.countLimit = 4096
        return cache
    }()

    #if DEBUG
    /// Tests: how many documents and inline runs were actually parsed — a
    /// memo hit steps neither.
    nonisolated(unsafe) static var parses = 0
    nonisolated(unsafe) static var inlines = 0
    #endif

    /// The document as blocks, in order.
    static func blocks(_ source: String) -> [Block] {
        let key = source as NSString
        if let held = blockMemo.object(forKey: key) { return held.blocks }
        #if DEBUG
        parses += 1
        #endif
        let parsed = parseBlocks(source)
        blockMemo.setObject(BlocksBox(parsed), forKey: key)
        return parsed
    }

    private static func parseBlocks(_ source: String) -> [Block] {
        var out: [(Block.Kind, String)] = []
        var paragraph: [String] = []
        var paragraphIndent = 0
        var quote: [String] = []
        var code: [String] = []
        var codeLang = ""
        var langs: [Int: String] = [:]
        var table: [String] = []
        /// An ASCII CRT / box drawing (`.----.` / `| … |` / `'----'` plus the
        /// stand). Held separately from `table` because the same `|` ink is
        /// a bezel here and a cell break in a markdown table; flushing it as
        /// `.code` keeps the drawing one block.
        var art: [String] = []
        /// The list item still open. Held rather than emitted, because a
        /// Markdown list item continues onto every following line indented
        /// under it (the hanging indent), and those lines are the second half
        /// of the sentence the marker started.
        var item: (depth: Int, marker: String, lines: [String])?
        var inCode = false
        var inComment = false

        func flushItem() {
            if let open = item {
                out.append((.bullet(depth: open.depth, marker: open.marker),
                            open.lines.joined(separator: " ")))
                item = nil
            }
        }
        func flushParagraph() {
            if !paragraph.isEmpty {
                out.append((.paragraph(indent: paragraphIndent),
                            paragraph.joined(separator: " ")))
                paragraph = []
                paragraphIndent = 0
            }
        }
        func flushQuote() {
            if !quote.isEmpty {
                out.append((.quote, quote.joined(separator: " ")))
                quote = []
            }
        }
        func flushTable() {
            if !table.isEmpty {
                out.append((.table, table.joined(separator: "\n")))
                table = []
            }
        }
        func flushArt() {
            if !art.isEmpty {
                out.append((.code, art.joined(separator: "\n")))
                art = []
            }
        }
        /// Everything that is not the block about to be opened.
        func flushProse() {
            flushItem()
            flushParagraph()
            flushQuote()
            flushTable()
            flushArt()
        }

        for rawLine in source.components(separatedBy: .newlines) {
            let line = rawLine.replacingOccurrences(of: "\t", with: "    ")
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            let indent = line.prefix { $0 == " " }.count

            // A fence wins over everything, including a comment: inside a code
            // block `<!--` is text.
            if trimmed.hasPrefix(fence), !inComment {
                if inCode {
                    langs[out.count] = codeLang
                    out.append((.code, code.joined(separator: "\n")))
                    code = []
                    inCode = false
                } else {
                    flushProse()
                    inCode = true
                    codeLang = trimmed.dropFirst(fence.count)
                        .split(whereSeparator: { $0 == " " || $0 == "{" }).first.map(String.init) ?? ""
                }
                continue
            }
            if inCode { code.append(line); continue }

            // HTML comments are invisible in rendered Markdown, and that is the
            // whole point here — a plan's zone banners are comments, and they
            // are the noisiest thing in the file.
            if inComment {
                if let r = trimmed.range(of: commentClose) {
                    inComment = false
                    let tail = String(trimmed[r.upperBound...])
                        .trimmingCharacters(in: .whitespaces)
                    if !tail.isEmpty { paragraph.append(tail) }
                }
                continue
            }
            if trimmed.hasPrefix(commentOpen) {
                flushProse()
                if let r = trimmed.range(of: commentClose) {
                    let tail = String(trimmed[r.upperBound...])
                        .trimmingCharacters(in: .whitespaces)
                    if !tail.isEmpty { paragraph.append(tail) }
                } else {
                    inComment = true
                }
                continue
            }

            if trimmed.isEmpty { flushProse(); continue }

            if isRule(trimmed) {
                flushProse()
                out.append((.rule, ""))
                continue
            }

            if let heading = heading(trimmed) {
                flushProse()
                out.append((.heading(level: heading.0), heading.1))
                continue
            }

            // A CRT/box drawing is `|` ink, not a table. A top/bottom border
            // opens it; side and stand lines continue it, interior pipes
            // included. A markdown table never starts with `.----.`.
            if isBoxBorder(trimmed)
                || (!art.isEmpty && ((trimmed.hasPrefix("|") && trimmed.hasSuffix("|"))
                                     || isBoxStand(trimmed))) {
                flushItem()
                flushParagraph()
                flushQuote()
                flushTable()
                art.append(line)
                continue
            }
            flushArt()

            if trimmed.hasPrefix("|"), trimmed.hasSuffix("|") {
                flushItem()
                flushParagraph()
                flushQuote()
                table.append(trimmed)
                continue
            }
            flushTable()

            if trimmed.hasPrefix(">") {
                flushItem()
                flushParagraph()
                quote.append(String(trimmed.dropFirst())
                    .trimmingCharacters(in: .whitespaces))
                continue
            }
            flushQuote()

            if let parsed = bullet(line) {
                flushItem()
                flushParagraph()
                item = (parsed.depth, parsed.marker, [parsed.text])
                continue
            }

            // The hanging indent: a plain line under an open item continues it.
            if item != nil, indent >= 2 {
                item?.lines.append(trimmed)
                continue
            }
            flushItem()

            if paragraph.isEmpty { paragraphIndent = min(indent / 2, 3) }
            paragraph.append(trimmed)
        }

        var openFence: Int?
        if inCode, !code.isEmpty {
            langs[out.count] = codeLang
            openFence = out.count
            out.append((.code, code.joined(separator: "\n")))
        }
        flushProse()
        return out.enumerated().map { Block(id: $0.offset, kind: $0.element.0,
                                            text: $0.element.1,
                                            lang: langs[$0.offset] ?? "",
                                            unclosed: $0.offset == openFence) }
    }

    /// `###` through `######`, ATX only. Setext (`===` under a line) is not
    /// handled: it collides with the rule test and no plan in this repo uses it.
    private static func heading(_ trimmed: String) -> (Int, String)? {
        var level = 0
        for ch in trimmed {
            if ch == "#" { level += 1 } else { break }
        }
        guard level > 0, level <= 6 else { return nil }
        let rest = String(trimmed.dropFirst(level))
        // `#hashtag` is not a heading; the space is required.
        guard rest.isEmpty || rest.hasPrefix(" ") else { return nil }
        return (level, rest.trimmingCharacters(in: .whitespaces))
    }

    /// Three or more of `-`, `*` or `_`, and nothing else.
    private static func isRule(_ trimmed: String) -> Bool {
        for mark in ["-", "*", "_"] {
            let stripped = trimmed.replacingOccurrences(of: " ", with: "")
            if stripped.count >= 3,
               stripped.allSatisfy({ String($0) == mark }) { return true }
        }
        return false
    }

    /// Top or bottom of an ASCII CRT/box: `.----.`, `'----'`, `+----+`.
    /// A markdown rule is all dashes and is not this; a table row starts
    /// with `|`.
    private static func isBoxBorder(_ trimmed: String) -> Bool {
        guard trimmed.count >= 8,
              let first = trimmed.first, let last = trimmed.last else { return false }
        let corners: Set<Character> = [".", "'", "+"]
        guard corners.contains(first), corners.contains(last) else { return false }
        let inner = trimmed.dropFirst().dropLast()
        return inner.contains("-") && inner.allSatisfy({ $0 == "-" || $0 == " " })
    }

    /// The neck (`|||`) or plinth (`____|_|____` / `----_|_----`) under a
    /// CRT drawing. Only continues a screen already open. Both join spellings
    /// show up in banners: `|_|` (two pipes) and `_|_` (one).
    private static func isBoxStand(_ trimmed: String) -> Bool {
        if trimmed.isEmpty { return false }
        guard trimmed.contains("|") else { return false }
        return trimmed.allSatisfy({ $0 == "|" || $0 == "_" || $0 == "-" || $0 == " " })
    }

    private static func bullet(_ line: String)
        -> (depth: Int, marker: String, text: String)? {
        let indent = line.prefix { $0 == " " }.count
        let trimmed = line.trimmingCharacters(in: .whitespaces)
        let depth = min(indent / 2, 3)
        for mark in ["- ", "* ", "+ "] {
            if trimmed.hasPrefix(mark) {
                return (depth, "•", String(trimmed.dropFirst(2)))
            }
        }
        // `12. ` / `3) ` — the number is kept verbatim.
        let digits = trimmed.prefix { $0.isNumber }
        if !digits.isEmpty, digits.count <= 3 {
            let after = trimmed.dropFirst(digits.count)
            if after.hasPrefix(". ") || after.hasPrefix(") ") {
                return (depth, digits + ".", String(after.dropFirst(2)))
            }
        }
        return nil
    }

    // MARK: - Inline

    /// The inline half, handed to the platform. Falls back to the plain string
    /// on anything it refuses — a document that will not parse must still be
    /// readable, which is the whole reason this pane exists.
    static func inline(_ text: String) -> AttributedString {
        let key = text as NSString
        if let held = inlineMemo.object(forKey: key) { return held.text }
        #if DEBUG
        inlines += 1
        #endif
        let parsed = parseInline(text)
        inlineMemo.setObject(InlineBox(parsed), forKey: key)
        return parsed
    }

    private static func parseInline(_ text: String) -> AttributedString {
        guard var attributed = try? AttributedString(
            markdown: text,
            options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace))
        else { return AttributedString(text) }
        // See the type comment: a web link stays live and opens in the
        // default browser; any other destination is stripped to its label.
        for run in attributed.runs where run.link != nil {
            if !isWebLink(run.link) { attributed[run.range].link = nil }
            attributed[run.range].foregroundColor = .accentColor
        }
        // A bare `https://…` in prose is a link too — an agent pasting an
        // address writes it plain far more often than as `[label](url)`.
        // Code spans keep their text: a URL inside backticks is quoted.
        autolinkBareURLs(&attributed)
        // A code span in a pane that is already monospaced is invisible
        // without a tint: `HEAD` and HEAD drew the same. The platform keeps
        // the monospaced face; this adds the ground.
        for run in attributed.runs
        where run.inlinePresentationIntent?.contains(.code) == true {
            attributed[run.range].backgroundColor = Theme.muted.opacity(0.18)
        }
        return attributed
    }

    // MARK: - Links

    /// Only `http` and `https` may be live: a click hands the address to the
    /// default browser, and nothing else — `file:`, `x-apple…`, an app's own
    /// scheme — can be aimed by text an agent wrote.
    static func isWebLink(_ url: URL?) -> Bool {
        guard let scheme = url?.scheme?.lowercased() else { return false }
        return scheme == "http" || scheme == "https"
    }

    private static let linkDetector = try? NSDataDetector(
        types: NSTextCheckingResult.CheckingType.link.rawValue)

    /// Finds bare web addresses in the plain (not code, not already linked)
    /// runs and makes them live links.
    static func autolinkBareURLs(_ attributed: inout AttributedString) {
        guard let detector = linkDetector else { return }
        let plain = String(attributed.characters)
        guard plain.contains("://") else { return }
        let ns = plain as NSString
        for match in detector.matches(in: plain, range: NSRange(location: 0, length: ns.length)) {
            guard let url = match.url, isWebLink(url),
                  let textRange = Range(match.range, in: plain),
                  let lower = AttributedString.Index(textRange.lowerBound, within: attributed),
                  let upper = AttributedString.Index(textRange.upperBound, within: attributed)
            else { continue }
            let range = lower..<upper
            let untouched = attributed[range].runs.allSatisfy {
                $0.link == nil && $0.inlinePresentationIntent?.contains(.code) != true
            }
            guard untouched else { continue }
            attributed[range].link = url
            attributed[range].foregroundColor = .accentColor
        }
    }

    // MARK: - Tables

    /// A table block's rows as cells, header first. The `|---|:--:|`
    /// alignment row is syntax rather than content and is dropped from the
    /// cells (`tableAlignments` reads it); every
    /// cell is trimmed, so `| a | b |` and `|a|b|` are one row; and ragged
    /// rows are padded to the widest, because a `Grid` needs every row the
    /// same width. An escaped `\|` inside a cell is not handled.
    static func tableRows(_ text: String) -> [[String]] {
        var rows: [[String]] = []
        for line in text.components(separatedBy: "\n") {
            let cells = tableCells(line)
            if isAlignmentRow(cells) { continue }
            rows.append(cells)
        }
        let width = rows.map(\.count).max() ?? 0
        return rows.map { $0 + Array(repeating: "", count: width - $0.count) }
    }

    private static func tableCells(_ line: String) -> [String] {
        var body = Substring(line.trimmingCharacters(in: .whitespaces))
        if body.hasPrefix("|") { body = body.dropFirst() }
        if body.hasSuffix("|") { body = body.dropLast() }
        return body.split(separator: "|", omittingEmptySubsequences: false)
            .map { $0.trimmingCharacters(in: .whitespaces) }
    }

    /// Which side of its column a table's cells sit on.
    enum ColumnAlignment: Equatable { case leading, center, trailing }

    /// The side each cell of an alignment row asks for; `nil` for plain
    /// dashes, which ask for nothing. Call on a line `isAlignmentRow` accepts.
    static func alignmentRow(_ cells: [String]) -> [ColumnAlignment?] {
        cells.map { raw in
            let cell = raw.trimmingCharacters(in: .whitespaces)
            let head = cell.hasPrefix(":"), tail = cell.hasSuffix(":")
            if head && tail && cell.count > 1 { return .center }
            if head { return .leading }
            if tail { return .trailing }
            return nil
        }
    }

    private static let figureUnits: Set<String> = [
        "ms", "s", "sec", "m", "min", "mins", "h", "hr", "hrs", "d", "k", "tokens", "tok",
        "pt", "x", "×", "kb", "mb", "gb",
    ]

    /// A figure: a number, an amount, a percentage, or a count or duration
    /// with a short unit from a closed list (`$1.20`, `42 min`, `1h 42m`).
    /// Dates, versions, hashes, ranges and words are not.
    static func isNumberLike(_ raw: String) -> Bool {
        var cell = raw.trimmingCharacters(in: .whitespaces)
        for wrapper in ["**", "__", "*", "_", "`"] {
            while cell.count > 2 * wrapper.count, cell.hasPrefix(wrapper), cell.hasSuffix(wrapper) {
                cell = String(cell.dropFirst(wrapper.count).dropLast(wrapper.count))
                    .trimmingCharacters(in: .whitespaces)
            }
        }
        let groups = cell.split(separator: " ", omittingEmptySubsequences: false).map(String.init)
        guard !groups.isEmpty else { return false }
        var index = 0
        var first = true
        while index < groups.count {
            let chars = Array(groups[index])
            var i = 0
            if first {
                if i < chars.count, "+-−".contains(chars[i]) { i += 1 }
                if i < chars.count, "$€£¥".contains(chars[i]) { i += 1 }
            }
            let digitsStart = i
            while i < chars.count, chars[i].isASCII, chars[i].isNumber { i += 1 }
            let lead = i - digitsStart
            guard lead > 0 else { return false }
            if first, i < chars.count, chars[i] == "," {
                // Thousands: a 1-3 digit lead, then groups of exactly three.
                guard lead <= 3 else { return false }
                while i < chars.count, chars[i] == "," {
                    let start = i + 1
                    var j = start
                    while j < chars.count, chars[j].isASCII, chars[j].isNumber { j += 1 }
                    guard j - start == 3 else { return false }
                    i = j
                }
            }
            if first, i < chars.count, chars[i] == "." {
                let start = i + 1
                var j = start
                while j < chars.count, chars[j].isASCII, chars[j].isNumber { j += 1 }
                guard j > start else { return false }
                i = j
            }
            var rest = String(chars[i...]).lowercased()
            var unitFollows = false
            if rest.isEmpty, first, index + 1 < groups.count,
               figureUnits.contains(groups[index + 1].lowercased()) {
                // "42 min": the unit stands in the next space-separated word.
                unitFollows = true
            }
            if rest == "%" && first { rest = "" }
            if !rest.isEmpty {
                guard figureUnits.contains(rest) else { return false }
            } else if !first {
                return false
            }
            index += unitFollows ? 2 : 1
            first = false
        }
        return true
    }

    /// One alignment per column of `tableRows(text)`. The table's own alignment
    /// row wins (`:---`, `:---:`, `---:`); a column it leaves unmarked goes
    /// trailing when every filled body cell is a figure and leading otherwise.
    /// A dash or an empty cell is no evidence, the header is never tested.
    static func tableAlignments(_ text: String) -> [ColumnAlignment] {
        guard !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return [] }
        let rows = tableRows(text)
        guard let width = rows.first?.count else { return [] }
        var explicit: [ColumnAlignment?] = []
        for line in text.components(separatedBy: "\n") {
            let cells = tableCells(line)
            if isAlignmentRow(cells) { explicit = alignmentRow(cells); break }
        }
        return (0..<width).map { column in
            if column < explicit.count, let chosen = explicit[column] { return chosen }
            let cells = rows.dropFirst().map { $0[column] }
                .filter { !$0.isEmpty && !["—", "–", "-"].contains($0) }
            return !cells.isEmpty && cells.allSatisfy(isNumberLike) ? .trailing : .leading
        }
    }

    /// `---`, `:---`, `---:` or `:---:` in every cell, and at least one dash.
    private static func isAlignmentRow(_ cells: [String]) -> Bool {
        !cells.isEmpty && cells.allSatisfy { cell in
            cell.contains("-") && cell.allSatisfy { $0 == "-" || $0 == ":" }
        }
    }
}

/// A parsed Markdown document, drawn.
///
/// Sizes are relative to `base` (11pt, the reader's own size) so this can be
/// dropped into a denser or roomier pane later without a second table of
/// constants. Headings step down rather than shouting: an h1 at 16pt inside a
/// 240pt pane is already a third of a line of the visible document.
struct MarkdownText: View, Equatable {
    let source: String
    var base: CGFloat = 11

    /// Equatable on the three inputs, with `.equatable()` at every call site:
    /// `blocks` re-parses the whole document on each body pass, and the pane
    /// containing this redraws at snapshot cadence — the parse should run
    /// when the document changes, not when the fleet does.
    static func == (a: MarkdownText, b: MarkdownText) -> Bool {
        a.source == b.source && a.base == b.base && a.mono == b.mono
    }
    /// Draw the document in the rail's monospace face. The stdout pane is a
    /// terminal readout and a proportional paragraph in the middle of it reads
    /// as a different application; the block structure is the thing being
    /// rendered here, not the typeface.
    var mono: Bool = false
    /// Called when a code block's copy is pressed (never part of equality).
    var onCopyCode: (() -> Void)? = nil
    /// Called when an agent banner's monitor is opened, with what the chat
    /// knew of its helper (never part of equality).
    var onOpenBanner: ((AgentBanner.Live) -> Void)? = nil
    /// A chat's names for its codes, put into the parsed words (`CommChat.named`).
    @Environment(\.markdownNaming) private var naming

    private func words(_ text: String) -> AttributedString {
        let parsed = Markdown.inline(text)
        return naming?.apply(parsed) ?? parsed
    }

    private func face(_ size: CGFloat, _ weight: Font.Weight = .regular) -> Font {
        mono ? Theme.mono(size, weight: weight)
             : .system(size: size, weight: weight)
    }

    private var blocks: [Markdown.Block] { Markdown.blocks(source) }

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            ForEach(MarkdownPiece.group(blocks)) { piece in
                switch piece {
                case .block(let block):
                    view(for: block)
                case .wall(_, let banners):
                    AgentBannerWall(banners: banners, base: base, mono: mono,
                                    onCopy: onCopyCode, onOpen: onOpenBanner)
                case .native(_, let native, let source):
                    MarkdownNativeBlock(native: native, source: source, base: base,
                                        mono: mono, onCopy: onCopyCode)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .textSelection(.enabled)
    }

    @ViewBuilder
    private func view(for block: Markdown.Block) -> some View {
        switch block.kind {
        case .heading(let level):
            Text(words(block.text))
                .font(face(headingSize(level), level <= 2 ? .bold : .semibold))
                .padding(.top, level <= 2 ? 4 : 1)
        case .paragraph(let indent):
            Text(words(block.text))
                .font(face(base))
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.leading, CGFloat(indent) * 14)
        case .bullet(let depth, let marker):
            HStack(alignment: .firstTextBaseline, spacing: 5) {
                Text(marker)
                    .font(face(base))
                    .foregroundStyle(Theme.muted)
                    .monospacedDigit()
                Text(words(block.text))
                    .font(face(base))
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.leading, CGFloat(depth) * 14)
        case .code:
            MarkdownCodeBlock(text: block.text, lang: block.lang, base: base, mono: mono,
                              onCopy: onCopyCode)
                .onAppear {
                    // A block that fell back to code is counted as such; a
                    // fence still open is still being written, not a fallback.
                    if !block.unclosed, MarkdownBlocks.kinds.contains(block.lang) {
                        MarkdownBlockSeen.note(kind: block.lang, native: false,
                                               source: block.text)
                    }
                }
        case .table:
            // A table, not a scroll: a cell wraps rather than the row running
            // off the pane, which is the trade a table can make and a code
            // line cannot. The header row is the first. `MarkdownTableLayout`
            // measures each cell at the width its column is given — SwiftUI's
            // `Grid` measured a wrapping cell at another width than it drew it
            // at, so a long cell reported too short a row and painted over
            // whatever came after the table.
            let rows = Markdown.tableRows(block.text)
            let alignments = Markdown.tableAlignments(block.text)
            MarkdownTableLayout(columnSpacing: 12, rowSpacing: 5) {
                ForEach(Array(rows.enumerated()), id: \.offset) { index, row in
                    ForEach(Array(row.enumerated()), id: \.offset) { column, cell in
                        let align = column < alignments.count ? alignments[column] : .leading
                        Text(words(cell))
                            .font(face(base - 0.5, index == 0 ? .semibold : .regular))
                            .monospacedDigit(align == .trailing)
                            .multilineTextAlignment(align.text)
                            .frame(maxWidth: .infinity, alignment: align.frame)
                            .layoutValue(key: MarkdownTableSlot.self,
                                         value: MarkdownTableSlot.Value(row: index, column: column))
                    }
                    if index == 0 {
                        Divider()
                            .layoutValue(key: MarkdownTableSlot.self,
                                         value: MarkdownTableSlot.Value(row: index, column: -1))
                    }
                }
            }
            .padding(6)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 4)
                .fill(Theme.muted.opacity(0.10)))
        case .quote:
            HStack(alignment: .top, spacing: 7) {
                RoundedRectangle(cornerRadius: 1)
                    .fill(Theme.muted.opacity(0.45))
                    .frame(width: 2)
                Text(words(block.text))
                    .font(face(base))
                    .foregroundStyle(Theme.muted)
            }
            .fixedSize(horizontal: false, vertical: true)
        case .rule:
            Divider().padding(.vertical, 1)
        }
    }

    private func headingSize(_ level: Int) -> CGFloat {
        switch level {
        case 1: return base + 5
        case 2: return base + 3
        case 3: return base + 1.5
        default: return base + 0.5
        }
    }
}

/// A chat's way of putting names into parsed words. Equal by `key` (what it
/// names), so a new closure on each pass does not read as a change.
struct MarkdownNaming: Equatable {
    let key: String
    let apply: (AttributedString) -> AttributedString

    static func == (a: MarkdownNaming, b: MarkdownNaming) -> Bool { a.key == b.key }
}

private struct MarkdownNamingKey: EnvironmentKey {
    static let defaultValue: MarkdownNaming? = nil
}

extension EnvironmentValues {
    /// Nil everywhere but a chat.
    var markdownNaming: MarkdownNaming? {
        get { self[MarkdownNamingKey.self] }
        set { self[MarkdownNamingKey.self] = newValue }
    }
}

/// Where a subview sits in a markdown table: its row and column, or column -1
/// for the rule drawn under that row across the whole table.
struct MarkdownTableSlot: LayoutValueKey {
    struct Value: Equatable {
        let row: Int
        let column: Int
    }
    static let defaultValue = Value(row: 0, column: 0)
}

/// A markdown table's layout. Columns take their natural widths when they fit;
/// when they do not, every column keeps a floor and the rest of the width is
/// shared out in proportion to how much more each one wants. Each cell is then
/// measured at exactly the width it will be drawn at, so a row's height is the
/// height its tallest wrapped cell really needs and the table reports the
/// height it really draws.
struct MarkdownTableLayout: Layout {
    var columnSpacing: CGFloat
    var rowSpacing: CGFloat
    /// The narrowest a column is squeezed to before the others give way.
    static let columnFloor: CGFloat = 48

    struct Plan {
        var widths: [CGFloat] = []
        /// One entry per line of the table, top to bottom: a row of cells or a
        /// rule, its y and its height.
        var lines: [(row: Int, rule: Bool, y: CGFloat, height: CGFloat)] = []
        var size: CGSize = .zero
    }

    private func plan(_ proposal: ProposedViewSize, _ subviews: Subviews) -> Plan {
        let slots = subviews.map { $0[MarkdownTableSlot.self] }
        let columns = (slots.map(\.column).max() ?? -1) + 1
        guard columns > 0 else { return Plan() }
        var ideal = [CGFloat](repeating: 0, count: columns)
        for (view, slot) in zip(subviews, slots) where slot.column >= 0 {
            ideal[slot.column] = max(ideal[slot.column],
                                     ceil(view.sizeThatFits(.unspecified).width))
        }
        let gaps = columnSpacing * CGFloat(columns - 1)
        let wanted = ideal.reduce(0, +) + gaps
        var widths = ideal
        if let available = proposal.width, available.isFinite, wanted > available {
            let floors = ideal.map { min($0, Self.columnFloor) }
            let spare = max(0, available - gaps - floors.reduce(0, +))
            let extra = zip(ideal, floors).map { $0 - $1 }
            let extraTotal = extra.reduce(0, +)
            widths = zip(floors, extra).map { floor, more in
                extraTotal > 0 ? floor + (spare * more / extraTotal).rounded(.down) : floor
            }
        }
        let tableWidth = widths.reduce(0, +) + gaps

        var heights: [Int: CGFloat] = [:]
        var ruleHeights: [Int: CGFloat] = [:]
        for (view, slot) in zip(subviews, slots) {
            if slot.column < 0 {
                let h = view.sizeThatFits(ProposedViewSize(width: tableWidth, height: nil)).height
                ruleHeights[slot.row] = max(ruleHeights[slot.row] ?? 0, h)
            } else {
                let h = ceil(view.sizeThatFits(
                    ProposedViewSize(width: widths[slot.column], height: nil)).height)
                heights[slot.row] = max(heights[slot.row] ?? 0, h)
            }
        }
        var result = Plan(widths: widths)
        var y: CGFloat = 0
        for row in Set(heights.keys).union(ruleHeights.keys).sorted() {
            if let h = heights[row] {
                if !result.lines.isEmpty { y += rowSpacing }
                result.lines.append((row, false, y, h))
                y += h
            }
            if let h = ruleHeights[row] {
                if !result.lines.isEmpty { y += rowSpacing }
                result.lines.append((row, true, y, h))
                y += h
            }
        }
        result.size = CGSize(width: tableWidth, height: y)
        return result
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        plan(proposal, subviews).size
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews,
                       cache: inout ()) {
        let plan = plan(ProposedViewSize(width: bounds.width, height: nil), subviews)
        var xs: [CGFloat] = []
        var x = bounds.minX
        for width in plan.widths {
            xs.append(x)
            x += width + columnSpacing
        }
        for view in subviews {
            let slot = view[MarkdownTableSlot.self]
            let rule = slot.column < 0
            guard let line = plan.lines.first(where: { $0.row == slot.row && $0.rule == rule })
            else { continue }
            if rule {
                view.place(at: CGPoint(x: bounds.minX, y: bounds.minY + line.y), anchor: .topLeading,
                           proposal: ProposedViewSize(width: plan.size.width, height: line.height))
            } else {
                view.place(at: CGPoint(x: xs[slot.column], y: bounds.minY + line.y),
                           anchor: .topLeading,
                           proposal: ProposedViewSize(width: plan.widths[slot.column],
                                                      height: line.height))
            }
        }
    }
}

/// A fenced code block: a 22 pt header — the language, mono 9 subtle, left;
/// a copy glyph that turns to "copied" for a second, right — over the code,
/// which scrolls sideways rather than wrapping (a wrapped code line reads as
/// two statements, and an ASCII CRT needs its longest line's width). Well
/// fill, radius 8, a hairline. The phone's copy button keeps a 44 pt target.
struct MarkdownCodeBlock: View {
    let text: String
    let lang: String
    let base: CGFloat
    let mono: Bool
    var onCopy: (() -> Void)?
    /// Set on a native block's text view: the word on a quiet switch beside
    /// copy that returns to the picture.
    var switchLabel: String? = nil
    var onSwitch: (() -> Void)? = nil
    @State private var copied = false

    static let headerHeight: CGFloat = 22
    static let copiedHold = 1.0

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 6) {
                Text(lang)
                    .font(Theme.mono(9))
                    .foregroundStyle(Theme.subtle)
                Spacer(minLength: 0)
                if let switchLabel, let onSwitch {
                    MarkdownBlockSwitch(label: switchLabel, action: onSwitch)
                }
                DecryptButton(action: copy) {
                    Group {
                        if copied {
                            Text("copied")
                                .font(Theme.mono(9, weight: .semibold))
                                .foregroundStyle(Theme.accent)
                        } else {
                            Image(systemName: "doc.on.doc")
                                .font(.system(size: 10))
                                .foregroundStyle(Theme.subtle)
                        }
                    }
                    #if canImport(UIKit)
                    .frame(minWidth: 44, minHeight: Self.headerHeight, alignment: .trailing)
                    .contentShape(Rectangle().inset(by: -11))
                    #else
                    .frame(minHeight: Self.headerHeight)
                    .contentShape(Rectangle())
                    #endif
                }
                .buttonStyle(.plain)
                .accessibilityLabel(copied ? "Copied" : "Copy code")
                #if canImport(AppKit)
                .clickable()
                #endif
            }
            .padding(.horizontal, 8)
            .frame(height: Self.headerHeight)
            ScrollView(.horizontal, showsIndicators: false) {
                Text(text)
                    .font(mono ? Theme.mono(base - 0.5)
                               : .system(size: base - 0.5, design: .monospaced))
                    .fixedSize(horizontal: true, vertical: true)
                    .padding(.horizontal, 8)
                    .padding(.bottom, 8)
            }
        }
        .background(RoundedRectangle(cornerRadius: 8).fill(Theme.well))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(Theme.line, lineWidth: 1))
    }

    private func copy() {
        CommClipboard.copy(text)
        onCopy?()
        copied = true
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: UInt64(Self.copiedHold * 1_000_000_000))
            copied = false
        }
    }
}

// MARK: - Native blocks: chart, compare, checklist

/// The quiet switch in a block's corner: `text` on the picture, `block` on
/// the text. A 44 pt target on the phone.
struct MarkdownBlockSwitch: View {
    let label: String
    let action: () -> Void

    var body: some View {
        DecryptButton(action: action) {
            Text(label)
                .font(Theme.mono(9))
                .foregroundStyle(Theme.subtle)
                #if canImport(UIKit)
                .frame(minWidth: 44, minHeight: MarkdownCodeBlock.headerHeight)
                .contentShape(Rectangle().inset(by: -11))
                #else
                .frame(minHeight: MarkdownCodeBlock.headerHeight)
                .contentShape(Rectangle())
                #endif
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label == "text" ? "Show text" : "Show block")
        #if canImport(AppKit)
        .clickable()
        #endif
    }
}

/// One horizontal bar: a rounded rectangle at a fraction of the row's width,
/// over a faint track. Eight points tall, so the row's height never depends
/// on the window; no text sits inside it (a narrow bar would clip it).
struct MarkdownBar: View {
    let fraction: Double
    let tint: Color

    var body: some View {
        GeometryReader { proxy in
            ZStack(alignment: .leading) {
                RoundedRectangle(cornerRadius: 3).fill(Theme.line.opacity(0.4))
                RoundedRectangle(cornerRadius: 3).fill(tint)
                    .frame(width: fraction > 0 ? max(2, proxy.size.width * fraction) : 0)
            }
        }
        .frame(height: 8)
    }
}

/// A native block, drawn: a 22 pt header with the kind word and the text
/// switch, over a bar chart, a set of option cards or a ticked list. Same
/// well fill, radius and hairline as the code block it replaces; `source` is
/// the fence as written, and the switch shows it with its copy button.
struct MarkdownNativeBlock: View {
    let native: MarkdownBlocks.Native
    let source: Markdown.Block
    let base: CGFloat
    let mono: Bool
    var onCopy: (() -> Void)?
    @State private var showText = false

    /// Series tints, in a fixed order: the theme decides.
    private static let tints: [Color] = [Theme.accent, Theme.accent.opacity(0.55), Theme.muted]

    private func face(_ size: CGFloat, _ weight: Font.Weight = .regular) -> Font {
        mono ? Theme.mono(size, weight: weight) : .system(size: size, weight: weight)
    }

    var body: some View {
        Group {
            if showText {
                MarkdownCodeBlock(text: source.text, lang: source.lang, base: base,
                                  mono: mono, onCopy: onCopy, switchLabel: "block",
                                  onSwitch: { showText = false })
            } else {
                picture
            }
        }
        .onAppear {
            MarkdownBlockSeen.note(kind: native.kind, native: true, source: source.text)
        }
    }

    private var picture: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 6) {
                Text(native.kind)
                    .font(Theme.mono(9))
                    .foregroundStyle(Theme.subtle)
                Spacer(minLength: 0)
                MarkdownBlockSwitch(label: "text", action: { showText = true })
            }
            .padding(.horizontal, 8)
            .frame(height: MarkdownCodeBlock.headerHeight)
            VStack(alignment: .leading, spacing: 8) {
                content
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 8)
            .padding(.bottom, 8)
        }
        .background(RoundedRectangle(cornerRadius: 8).fill(Theme.well))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(Theme.line, lineWidth: 1))
    }

    @ViewBuilder
    private var content: some View {
        switch native {
        case .chart(let chart):
            caption(chart.caption)
            chartBody(chart)
        case .compare(let compare):
            caption(compare.caption)
            compareBody(compare)
        case .checklist(let list):
            caption(list.caption)
            checklistBody(list)
        }
    }

    @ViewBuilder
    private func caption(_ text: String) -> some View {
        if !text.isEmpty {
            Text(Markdown.inline(text))
                .font(face(base - 0.5))
                .foregroundStyle(Theme.muted)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    // MARK: chart

    @ViewBuilder
    private func chartBody(_ chart: MarkdownBlocks.Chart) -> some View {
        let peak = chart.rows.flatMap { $0.values }.max() ?? 1
        if chart.series.count > 1 {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 96), spacing: 8, alignment: .leading)],
                      alignment: .leading, spacing: 4) {
                ForEach(Array(chart.series.enumerated()), id: \.offset) { index, name in
                    HStack(spacing: 4) {
                        RoundedRectangle(cornerRadius: 2)
                            .fill(Self.tints[min(index, Self.tints.count - 1)])
                            .frame(width: 8, height: 8)
                        Text(Markdown.inline(name))
                            .font(face(base - 1.5))
                            .foregroundStyle(Theme.muted)
                    }
                }
            }
        }
        ForEach(Array(chart.rows.enumerated()), id: \.offset) { _, row in
            VStack(alignment: .leading, spacing: 3) {
                Text(Markdown.inline(row.label))
                    .font(face(base))
                    .frame(maxWidth: .infinity, alignment: .leading)
                ForEach(Array(row.values.enumerated()), id: \.offset) { index, value in
                    HStack(spacing: 8) {
                        MarkdownBar(fraction: peak > 0 ? value / peak : 0,
                                    tint: Self.tints[min(index, Self.tints.count - 1)])
                            .frame(maxWidth: .infinity)
                        Text(row.shown[index])
                            .font(face(base - 0.5))
                            .monospacedDigit()
                            .foregroundStyle(Theme.muted)
                            .multilineTextAlignment(.trailing)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: 120, alignment: .trailing)
                    }
                }
            }
            .accessibilityElement(children: .combine)
            .accessibilityLabel(chartLabel(chart, row))
        }
    }

    private func chartLabel(_ chart: MarkdownBlocks.Chart, _ row: MarkdownBlocks.ChartRow) -> String {
        let values = row.shown.enumerated().map { index, shown in
            chart.series.count > 1 ? "\(chart.series[index]) \(shown)" : shown
        }
        return ([row.label] + values).joined(separator: ", ")
    }

    // MARK: compare

    @ViewBuilder
    private func compareBody(_ compare: MarkdownBlocks.Compare) -> some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 172), spacing: 8, alignment: .top)],
                  alignment: .leading, spacing: 8) {
            ForEach(Array(compare.items.enumerated()), id: \.offset) { _, item in
                VStack(alignment: .leading, spacing: 3) {
                    Text(Markdown.inline(item.name))
                        .font(face(base, .semibold))
                        .frame(maxWidth: .infinity, alignment: .leading)
                    ForEach(Array(item.values.enumerated()), id: \.offset) { index, value in
                        if !value.isEmpty {
                            (Text(compare.columns[index] + ": ").foregroundStyle(Theme.muted)
                                + Text(Markdown.inline(value)))
                                .font(face(base - 0.5))
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                    }
                }
                .padding(8)
                .frame(maxWidth: .infinity, alignment: .topLeading)
                .overlay(RoundedRectangle(cornerRadius: 6).stroke(Theme.line, lineWidth: 1))
            }
        }
    }

    // MARK: checklist

    @ViewBuilder
    private func checklistBody(_ list: MarkdownBlocks.Checklist) -> some View {
        ForEach(Array(list.items.enumerated()), id: \.offset) { _, item in
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                if item.box != .absent {
                    Image(systemName: item.box == .done ? "checkmark.square" : "square")
                        .font(.system(size: base))
                        .foregroundStyle(Theme.muted)
                }
                if !item.marker.isEmpty {
                    Text(item.marker)
                        .font(face(base))
                        .monospacedDigit()
                        .foregroundStyle(Theme.muted)
                }
                Text(Markdown.inline(item.text))
                    .font(face(base))
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .accessibilityElement(children: .combine)
            .accessibilityLabel((item.box == .done ? "done, " : item.box == .open ? "not done, " : "")
                                + item.text)
        }
    }
}

// MARK: - Agent banners: the control room

/// An agent banner: the ASCII CRT a skill pastes, verbatim, before it starts
/// a helper (`.claude/skills/*/banners/*.txt`). In a chat it is drawn as a
/// small monitor in its role's colour, and banners that arrive together share
/// one row: three reviewers starting at once take one line of monitors, not
/// three screens of drawings. The source is never touched: opening a monitor
/// shows `text` exactly as written, and its copy gives back those bytes.
///
/// A code block is a banner when it holds the window buttons `[_][=][X]` and a
/// line opening `.---`, the screen's top edge. Anything else stays an ordinary
/// code block.
struct AgentBanner: Equatable {
    /// `BUG AUDITOR`, from the header line before ` -- `.
    var role = ""
    /// `Hex` or `bc-bug-auditor`: what the header names after ` -- `.
    var agent = ""
    /// `6.7`, from the header's `Phase 6.7`.
    var phase = ""
    /// `dark army // adversarial`, the title bar.
    var window = ""
    /// `YOUR TESTS ARE GREEN. SO WHAT.`, the `>` line without its caret.
    var tagline = ""
    /// `Bug scan (magpie)`, the caption under the stand.
    var work = ""
    /// The banner as written.
    var text = ""

    /// What the chat knows about the helper a banner announced.
    enum Live: Equatable {
        /// A helper of this banner's kind is running under the session.
        case running
        /// The session's helpers are known and none is this one.
        case done
        /// Nobody said: the screen is drawn lit and still.
        case unknown
    }

    static let buttons = "[_][=][X]"

    static func parse(_ text: String) -> AgentBanner? {
        guard text.contains(buttons) else { return nil }
        let lines = text.components(separatedBy: "\n")
        guard lines.contains(where: { $0.trimmingCharacters(in: .whitespaces).hasPrefix(".---") })
        else { return nil }
        var banner = AgentBanner(text: text)
        if let header = lines.first(where: { !$0.trimmingCharacters(in: .whitespaces).isEmpty }),
           !header.trimmingCharacters(in: .whitespaces).hasPrefix(".") {
            let parts = header.components(separatedBy: "|")
                .map { $0.trimmingCharacters(in: .whitespaces) }
            if let first = parts.first {
                let names = first.components(separatedBy: " -- ")
                banner.role = names[0].trimmingCharacters(in: .whitespaces)
                if names.count > 1 { banner.agent = names[1].trimmingCharacters(in: .whitespaces) }
            }
            if let phase = parts.first(where: { $0.hasPrefix("Phase ") }) {
                banner.phase = String(phase.dropFirst("Phase ".count))
            }
        }
        for line in lines {
            let inside = inner(line)
            if banner.window.isEmpty, line.contains(buttons),
               let open = inside.firstIndex(of: "["),
               let close = inside[open...].firstIndex(of: "]"),
               inside[inside.index(after: open)..<close] != "_" {
                banner.window = String(inside[inside.index(after: open)..<close])
            } else if banner.tagline.isEmpty, inside.hasPrefix("> ") {
                var said = String(inside.dropFirst(2)).trimmingCharacters(in: .whitespaces)
                if said.hasSuffix("_") { said.removeLast() }
                banner.tagline = said
            } else {
                let plain = line.trimmingCharacters(in: .whitespaces)
                if banner.work.isEmpty, plain.hasPrefix("Agent ") {
                    let said = plain.dropFirst("Agent ".count).components(separatedBy: " - ")
                    if banner.agent.isEmpty { banner.agent = said[0] }
                    banner.work = said.count > 1 ? said.dropFirst().joined(separator: " - ")
                                                 : ""
                }
            }
        }
        return banner
    }

    /// A screen line without its bezel: `|  > SO WHAT._   |` → `> SO WHAT._`.
    private static func inner(_ line: String) -> String {
        var s = line.trimmingCharacters(in: .whitespaces)
        if s.hasPrefix("|") { s.removeFirst() }
        if s.hasSuffix("|") { s.removeLast() }
        return s.trimmingCharacters(in: .whitespaces)
    }

    /// The name on the monitor's foot: the header's agent, else the role.
    var name: String {
        if !agent.isEmpty { return agent }
        return role.isEmpty ? "agent" : role.capitalized
    }

    /// Whether a helper of this banner's kind is among `helpers`, the session's
    /// running helper types (`subagent_type`). The header names the type
    /// itself in Dark Army's own banners (`bc-bug-auditor`) and a cast name in
    /// a project's (`Hex`), where the role (`BUG AUDITOR`) names it instead.
    /// Exact matches only: `reviewer` must not light the security reviewer.
    func live(_ helpers: [String]?) -> Live {
        guard let helpers else { return .unknown }
        let slug = role.lowercased().split(separator: " ").joined(separator: "-")
        let agent = agent.lowercased()
        let names: Set<String> = Set([agent, slug, "bc-" + slug].filter { !$0.isEmpty && $0 != "bc-" })
        return helpers.contains { names.contains($0.lowercased()) } ? .running : .done
    }

    /// The role's colour, as red, green and blue: auditor amber, reviewer cyan,
    /// security violet, integration blue, verifier lime, everyone else green.
    var tint: (Double, Double, Double) {
        let role = role.uppercased() + " " + window.uppercased()
        if role.contains("SECURITY") || role.contains("DOORS") { return (0.71, 0.61, 0.94) }
        if role.contains("AUDIT") || role.contains("ADVERSARIAL") { return (0.94, 0.71, 0.35) }
        if role.contains("INTEGRATION") { return (0.48, 0.64, 0.97) }
        if role.contains("REVIEW") { return (0.42, 0.78, 0.88) }
        if role.contains("VERIF") || role.contains("ACCEPTANCE") { return (0.76, 0.91, 0.55) }
        return (0.44, 0.89, 0.63)
    }
}

/// What a document is drawn as: its blocks, with each run of adjacent agent
/// banners gathered into one row of monitors.
enum MarkdownPiece: Identifiable {
    case block(Markdown.Block)
    case wall(id: Int, [AgentBanner])
    /// A fence named `chart`, `compare` or `checklist` that parsed as one.
    /// `source` is the code block it came from, kept so the text switch shows
    /// the verbatim bytes; every other reader still sees a code block.
    case native(id: Int, MarkdownBlocks.Native, source: Markdown.Block)

    var id: Int {
        switch self {
        case .block(let block): return block.id
        case .wall(let id, _): return id
        case .native(let id, _, _): return id
        }
    }

    static func group(_ blocks: [Markdown.Block]) -> [MarkdownPiece] {
        var pieces: [MarkdownPiece] = []
        var run: [AgentBanner] = []
        var runId = 0
        func close() {
            if !run.isEmpty { pieces.append(.wall(id: runId, run)) }
            run = []
        }
        for block in blocks {
            if case .code = block.kind, let banner = AgentBanner.parse(block.text) {
                if run.isEmpty { runId = block.id }
                run.append(banner)
            } else if case .code = block.kind, !block.unclosed,
                      MarkdownBlocks.kinds.contains(block.lang),
                      let native = MarkdownBlocks.parse(lang: block.lang, body: block.text) {
                close()
                pieces.append(.native(id: block.id, native, source: block))
            } else {
                close()
                pieces.append(.block(block))
            }
        }
        close()
        return pieces
    }
}

private struct AgentBannerHelpersKey: EnvironmentKey {
    static let defaultValue: [String]? = nil
}

extension EnvironmentValues {
    /// The running helper types (`subagent_type`) of the session whose words
    /// are drawn, or nil where the view does not know: a banner then draws
    /// lit and still. A chat sets it on its newest messages only, so an old
    /// banner never lights up for a new helper of the same kind.
    var agentBannerHelpers: [String]? {
        get { self[AgentBannerHelpersKey.self] }
        set { self[AgentBannerHelpersKey.self] = newValue }
    }
}

/// One row of monitors. Tiles reflow by width; every state draws the same
/// size, so a helper finishing never moves the conversation.
struct AgentBannerWall: View {
    let banners: [AgentBanner]
    let base: CGFloat
    let mono: Bool
    var onCopy: (() -> Void)?
    var onOpen: ((AgentBanner.Live) -> Void)?
    @Environment(\.agentBannerHelpers) private var helpers

    var body: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 172, maximum: 240), spacing: 10,
                                     alignment: .top)],
                  alignment: .leading, spacing: 10) {
            ForEach(Array(banners.enumerated()), id: \.offset) { index, banner in
                AgentBannerMonitor(banner: banner, live: banner.live(helpers), order: index,
                                   base: base, mono: mono, onCopy: onCopy, onOpen: onOpen)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// One small monitor. While its helper runs, a light sweeps the bar and the
/// caret blinks, under a `TimelineView` that pauses the moment it stops or
/// Reduce Motion is on; a monitor that arrives running slides in once, after
/// the ones beside it. Finished, the screen dims to `done` and holds still.
/// On a light page the screen stays dark and is not faded, so it reads.
struct AgentBannerMonitor: View {
    let banner: AgentBanner
    let live: AgentBanner.Live
    let order: Int
    let base: CGFloat
    let mono: Bool
    var onCopy: (() -> Void)?
    var onOpen: ((AgentBanner.Live) -> Void)?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.colorScheme) private var scheme
    @State private var landed = false
    @State private var open = false

    static let screenHeight: CGFloat = 84
    static let sweep = 1.6

    private var tint: Color {
        let (r, g, b) = banner.tint
        return Color(red: r, green: g, blue: b)
    }
    private var running: Bool { live == .running }
    private var rising: Bool { running && !reduceMotion && !landed }
    private var stateWord: String {
        switch live {
        case .running: return "running"
        case .done: return "done"
        case .unknown: return banner.phase.isEmpty ? "" : banner.phase
        }
    }

    var body: some View {
        DecryptButton(action: { open = true; onOpen?(live) }) {
            VStack(alignment: .leading, spacing: 6) {
                screen
                HStack(spacing: 5) {
                    Text(banner.name)
                        .font(Theme.mono(10.5, weight: .semibold))
                        .foregroundStyle(Theme.page(tint))
                    if !stateWord.isEmpty {
                        Text("· \(stateWord)")
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.subtle)
                    }
                }
                .lineLimit(1)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        #if canImport(AppKit)
        .clickable()
        #endif
        .accessibilityLabel("\(banner.name), \(banner.role.lowercased()), \(live == .unknown ? "started" : stateWord)")
        .accessibilityHint("Shows the full banner")
        .opacity(rising ? 0 : 1)
        .offset(y: rising ? 12 : 0)
        .onAppear {
            guard !landed else { return }
            if running && !reduceMotion {
                let rise = Animation.easeOut(duration: 0.35).delay(0.12 * Double(order))
                Motion.animate(rise, reduced: reduceMotion) { landed = true }
            } else {
                landed = true
            }
        }
        .popover(isPresented: $open) {
            MarkdownCodeBlock(text: banner.text, lang: banner.window, base: base, mono: mono,
                              onCopy: onCopy)
                .padding(10)
                .presentationCompactAdaptation(.popover)
        }
    }

    private var screen: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30, paused: !running || reduceMotion)) { context in
            let t = context.date.timeIntervalSinceReferenceDate
            let caretOn = !running || reduceMotion || t.truncatingRemainder(dividingBy: 1.1) < 0.55
            VStack(alignment: .leading, spacing: 4) {
                (Text("> " + banner.tagline)
                    + Text(caretOn && live != .done ? "_" : " "))
                    .font(Theme.mono(10.5, weight: .bold))
                    .foregroundStyle(tint)
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
                if !banner.work.isEmpty {
                    Text(banner.work)
                        .font(Theme.mono(9.5))
                        .foregroundStyle(tint.opacity(scheme == .light ? 0.85 : 0.7))
                        .lineLimit(1)
                }
                Spacer(minLength: 0)
                bar(t)
            }
            .padding(10)
            // Taller only where larger letters need it.
            .frame(maxWidth: .infinity, minHeight: Self.screenHeight, alignment: .topLeading)
            .fixedSize(horizontal: false, vertical: true)
            .background(RoundedRectangle(cornerRadius: 7).fill(Theme.screen))
            .overlay(RoundedRectangle(cornerRadius: 7)
                .stroke(live == .done ? Theme.line : tint.opacity(0.85), lineWidth: 1.5))
            .shadow(color: running ? tint.opacity(0.25) : .clear, radius: 6)
            .saturation(live == .done ? 0.35 : 1)
            .opacity(live == .done && scheme != .light ? 0.6 : 1)
        }
    }

    private func bar(_ t: TimeInterval) -> some View {
        GeometryReader { geo in
            ZStack(alignment: .leading) {
                Capsule().fill(tint.opacity(0.16))
                if running {
                    let phase = reduceMotion ? 0.5
                        : t.truncatingRemainder(dividingBy: Self.sweep) / Self.sweep
                    let width = geo.size.width * 0.4
                    Capsule()
                        .fill(LinearGradient(colors: [.clear, tint, .clear],
                                             startPoint: .leading, endPoint: .trailing))
                        .frame(width: width)
                        .offset(x: -width + (geo.size.width + width) * phase)
                } else if live == .unknown {
                    Capsule().fill(tint.opacity(0.55))
                }
            }
            .clipShape(Capsule())
        }
        .frame(height: 4)
    }
}

extension Markdown.ColumnAlignment {
    /// Where a cell sits inside the column it fills.
    var frame: Alignment {
        switch self {
        case .leading: return .topLeading
        case .center: return .top
        case .trailing: return .topTrailing
        }
    }

    /// Where a wrapped cell's lines sit against each other.
    var text: TextAlignment {
        switch self {
        case .leading: return .leading
        case .center: return .center
        case .trailing: return .trailing
        }
    }
}

private extension View {
    /// Equal-width digits when asked, so decimal points line up.
    @ViewBuilder func monospacedDigit(_ on: Bool) -> some View {
        if on { self.monospacedDigit() } else { self }
    }
}
