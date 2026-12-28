import SwiftUI
import AppKit

/// A chat message as one run of selectable text (21 Dec 2026,
/// `plans/2026-12-21-chat-select-across-lines.md`).
///
/// SwiftUI's `.textSelection(.enabled)` makes every `Text` selectable on its
/// own and a selection never crosses from one `Text` into the next, so a reply
/// drawn as a stack of them could be copied one paragraph at a time. Here the
/// parsed blocks (`Markdown.blocks`, read, never changed: the parser is
/// byte-pinned with the phone) become one attributed string in one
/// `NSTextView`, so a drag runs across paragraphs, bullets, headings, quotes,
/// tables and code. Charts, comparison cards, checklists and the agent
/// banners stay their SwiftUI views and split the run.
enum ChatProse {
    /// One code fence inside a text segment: where it sits, what it says and
    /// the text block that draws its box (the copy glyph sits at its corner).
    struct Code {
        let range: NSRange
        let text: String
        let lang: String
        let block: NSTextBlock
        /// A fence named like a native block that did not parse as one.
        let fallback: Bool
    }

    enum Segment {
        case text(NSAttributedString, codes: [Code])
        case wall(id: Int, [AgentBanner])
        case native(id: Int, MarkdownBlocks.Native, source: Markdown.Block)
    }

    #if DEBUG
    /// Builds that missed the memo, and lookups that hit it (tests).
    nonisolated(unsafe) static var builds = 0
    nonisolated(unsafe) static var hits = 0
    #endif

    private final class Box {
        let segments: [Segment]
        init(_ segments: [Segment]) { self.segments = segments }
    }

    private nonisolated(unsafe) static let memo: NSCache<NSString, Box> = {
        let cache = NSCache<NSString, Box>()
        cache.countLimit = 400
        return cache
    }()

    /// The message as segments, memoised per `(base, plain, source, names)`: a
    /// settled message is never parsed or styled twice.
    static func segments(_ source: String, base: CGFloat, plain: Bool,
                         names: [CommChat.NameRef] = [],
                         titles: [String: String] = [:]) -> [Segment] {
        let key = ("\(base)|\(plain)|\(nameKey(names, titles))|" + source) as NSString
        if let held = memo.object(forKey: key) {
            #if DEBUG
            hits += 1
            #endif
            return held.segments
        }
        #if DEBUG
        builds += 1
        #endif
        var built = plain ? plainSegments(source, base: base) : build(source, base: base)
        if !names.isEmpty {
            built = built.map { segment in
                guard case .text(let text, let codes) = segment,
                      let mutable = text.mutableCopy() as? NSMutableAttributedString
                else { return segment }
                let shifted = applyNames(mutable, codes: codes, plain: plain,
                                         names: names, titles: titles)
                return .text(mutable, codes: shifted)
            }
        }
        memo.setObject(Box(built), forKey: key)
        return built
    }

    // MARK: - Names

    static func nameKey(_ names: [CommChat.NameRef], _ titles: [String: String]) -> String {
        names.map { "\($0.code)=\($0.name)=\($0.id)=\(titles[$0.id] ?? "")" }.joined(separator: ";")
    }

    /// What a drawn message's size depends on: its words and the names in them,
    /// so a renamed card is measured again (`measuredOnce`).
    static func measureKey(_ source: String, _ names: [CommChat.NameRef],
                           _ titles: [String: String]) -> String {
        names.isEmpty ? source : nameKey(names, titles) + "|" + source
    }

    /// The names put into one run of text, in place of their codes. Edits are
    /// applied from the end backwards, so a selection or link range before one
    /// stays where it was; a fence's range moves with what was cut above it.
    static func applyNames(_ text: NSMutableAttributedString, codes: [Code], plain: Bool,
                           names: [CommChat.NameRef], titles: [String: String]) -> [Code] {
        let ns = text.string as NSString
        var edits: [CommChat.NameEdit] = []
        if plain {
            edits = CommChat.nameEdits(text.string, names: names, titles: titles)
        } else {
            ns.enumerateSubstrings(in: NSRange(location: 0, length: ns.length),
                                   options: [.byParagraphs]) { line, range, _, _ in
                guard let line,
                      !codes.contains(where: { NSIntersectionRange($0.range, range).length > 0 })
                else { return }
                var inline: [NSRange] = []
                text.enumerateAttribute(.chatCode, in: range) { value, at, _ in
                    if value != nil {
                        inline.append(NSRange(location: at.location - range.location, length: at.length))
                    }
                }
                for var edit in CommChat.nameEdits(line, code: inline, names: names, titles: titles) {
                    edit.location += range.location
                    edits.append(edit)
                }
            }
        }
        var moved = codes
        for edit in edits.reversed() {
            let range = NSRange(location: edit.location, length: edit.length)
            var attrs = text.attributes(at: edit.location, effectiveRange: nil)
            // A name that was a code span reads in the face of the words
            // beside it.
            if attrs[.chatCode] != nil {
                for at in [edit.location - 1, NSMaxRange(range)]
                where at >= 0 && at < text.length
                    && text.attribute(.chatCode, at: at, effectiveRange: nil) == nil {
                    attrs[.font] = text.attribute(.font, at: at, effectiveRange: nil)
                    break
                }
            }
            attrs[.chatCode] = nil
            attrs[.backgroundColor] = nil
            if let url = CommChat.cardLink(edit.cardId) {
                attrs[.link] = url
                attrs[.chatCard] = edit.cardId
                attrs[.foregroundColor] = NSColor(Theme.accent)
            }
            text.replaceCharacters(in: range,
                                   with: NSAttributedString(string: edit.text, attributes: attrs))
            let delta = (edit.text as NSString).length - edit.length
            moved = moved.map { code in
                guard code.range.location > edit.location else { return code }
                return Code(range: NSRange(location: code.range.location + delta,
                                           length: code.range.length),
                            text: code.text, lang: code.lang, block: code.block,
                            fallback: code.fallback)
            }
        }
        return moved
    }

    // MARK: - Faces and colours

    struct Face {
        var size: CGFloat
        var weight: NSFont.Weight = .regular
        var mono = false
        var italic = false
        var digits = false

        var font: NSFont {
            var font: NSFont
            if mono {
                font = .monospacedSystemFont(ofSize: size, weight: weight)
            } else if digits {
                font = .monospacedDigitSystemFont(ofSize: size, weight: weight)
            } else {
                font = .systemFont(ofSize: size, weight: weight)
            }
            if italic { font = NSFontManager.shared.convert(font, toHaveTrait: .italicFontMask) }
            return font
        }
    }

    private static var textColor: NSColor { NSColor(Theme.text) }

    /// The padding round a table cell's words.
    static let cellPadding: CGFloat = 6

    /// `MarkdownText.headingSize`, restated: the original is private.
    static func headingSize(_ level: Int, base: CGFloat) -> CGFloat {
        switch level {
        case 1: return base + 5
        case 2: return base + 3
        case 3: return base + 1.5
        default: return base + 0.5
        }
    }

    // MARK: - Building

    private static func plainSegments(_ source: String, base: CGFloat) -> [Segment] {
        guard !source.isEmpty else { return [] }
        let style = NSMutableParagraphStyle()
        style.lineBreakMode = .byWordWrapping
        let text = NSMutableAttributedString(string: source, attributes: [
            .font: NSFont.systemFont(ofSize: base),
            .foregroundColor: textColor,
            .paragraphStyle: style,
        ])
        linkAddresses(text)
        return [.text(text, codes: [])]
    }

    private static func build(_ source: String, base: CGFloat) -> [Segment] {
        var out: [Segment] = []
        var run: [Markdown.Block] = []
        func flush() {
            guard !run.isEmpty else { return }
            let (text, codes) = attributed(run, base: base)
            out.append(.text(text, codes: codes))
            run = []
        }
        for piece in MarkdownPiece.group(Markdown.blocks(source)) {
            switch piece {
            case .block(let block):
                run.append(block)
            case .wall(let id, let banners):
                flush()
                out.append(.wall(id: id, banners))
            case .native(let id, let native, let block):
                flush()
                out.append(.native(id: id, native, source: block))
            }
        }
        flush()
        return out
    }

    /// A run of blocks as one attributed string, one paragraph per line, the
    /// last paragraph of each block carrying the gap to the next.
    static func attributed(_ blocks: [Markdown.Block], base: CGFloat)
        -> (NSAttributedString, [Code]) {
        let out = NSMutableAttributedString()
        var codes: [Code] = []
        let gap: CGFloat = 7

        for block in blocks {
            switch block.kind {
            case .heading(let level):
                let face = Face(size: headingSize(level, base: base),
                                weight: level <= 2 ? .bold : .semibold)
                let body = inline(block.text, face: face, color: textColor)
                append(out, body) { _, last in
                    let s = NSMutableParagraphStyle()
                    s.paragraphSpacing = last ? gap : 0
                    s.paragraphSpacingBefore = level <= 2 ? 4 : 1
                    return s
                }

            case .paragraph(let indent):
                let body = inline(block.text, face: Face(size: base), color: textColor)
                append(out, body) { _, last in
                    let s = NSMutableParagraphStyle()
                    s.firstLineHeadIndent = CGFloat(indent) * 14
                    s.headIndent = CGFloat(indent) * 14
                    s.paragraphSpacing = last ? gap : 0
                    return s
                }

            case .bullet(let depth, let marker):
                let face = Face(size: base)
                let markerFace = Face(size: base, digits: true)
                let markerWidth = ceil((marker as NSString)
                    .size(withAttributes: [.font: markerFace.font]).width)
                let lead = CGFloat(depth) * 14
                let textStart = lead + markerWidth + 5
                let body = NSMutableAttributedString(
                    string: marker + "\t",
                    attributes: [.font: markerFace.font, .foregroundColor: NSColor(Theme.muted)])
                body.append(inline(block.text, face: face, color: textColor))
                append(out, body) { index, last in
                    let s = NSMutableParagraphStyle()
                    s.firstLineHeadIndent = index == 0 ? lead : textStart
                    s.headIndent = textStart
                    s.tabStops = [NSTextTab(textAlignment: .left, location: textStart)]
                    s.paragraphSpacing = last ? gap : 0
                    return s
                }

            case .quote:
                let bar = wideBlock()
                bar.setWidth(2, type: .absoluteValueType, for: .border, edge: .minX)
                bar.setBorderColor(NSColor(Theme.muted.opacity(0.45)), for: .minX)
                bar.setWidth(7, type: .absoluteValueType, for: .padding, edge: .minX)
                let body = inline(block.text, face: Face(size: base), color: NSColor(Theme.muted))
                append(out, body) { _, last in
                    let s = NSMutableParagraphStyle()
                    s.textBlocks = [bar]
                    s.paragraphSpacing = last ? gap : 0
                    return s
                }

            case .rule:
                let line = wideBlock()
                line.setWidth(1, type: .absoluteValueType, for: .border, edge: .maxY)
                line.setBorderColor(NSColor(Theme.line), for: .maxY)
                // A space, so a rule that ends the message has a character
                // left once the trailing newline goes.
                let body = NSMutableAttributedString(
                    string: " ", attributes: [.font: NSFont.systemFont(ofSize: 2),
                                             .foregroundColor: textColor])
                append(out, body) { _, last in
                    let s = NSMutableParagraphStyle()
                    s.textBlocks = [line]
                    s.paragraphSpacing = last ? gap : 0
                    return s
                }

            case .table:
                appendTable(block, base: base, to: out, gap: gap)

            case .code:
                if let code = appendCode(block, base: base, to: out, gap: gap) {
                    codes.append(code)
                }
            }
        }

        // No gap after the last paragraph, and no trailing newline: a message
        // ends where its words do, and a text block would draw an extra
        // empty line after it.
        if out.length > 0 {
            if out.string.hasSuffix("\n") {
                out.deleteCharacters(in: NSRange(location: out.length - 1, length: 1))
            }
            if out.length > 0 {
                let last = (out.string as NSString)
                    .paragraphRange(for: NSRange(location: out.length - 1, length: 0))
                if let style = out.attribute(.paragraphStyle, at: last.location,
                                             effectiveRange: nil) as? NSParagraphStyle,
                   let tail = style.mutableCopy() as? NSMutableParagraphStyle {
                    tail.paragraphSpacing = 0
                    out.addAttribute(.paragraphStyle, value: tail, range: last)
                }
            }
        }
        return (out, codes)
    }

    /// A block as wide as the column. Without a width AppKit draws nothing:
    /// no box, bar or rule, and no bounds to put the copy glyph on. The
    /// padding and border come out of this width.
    private static func wideBlock() -> NSTextBlock {
        let block = NSTextBlock()
        block.setContentWidth(100, type: .percentageValueType)
        return block
    }

    /// `body` plus a newline, then a paragraph style per paragraph of it.
    private static func append(_ out: NSMutableAttributedString,
                               _ body: NSMutableAttributedString,
                               style: (_ index: Int, _ last: Bool) -> NSParagraphStyle) {
        body.append(NSAttributedString(string: "\n", attributes: newlineAttributes(body)))
        let start = out.length
        out.append(body)
        var ranges: [NSRange] = []
        let text = body.string as NSString
        text.enumerateSubstrings(in: NSRange(location: 0, length: text.length),
                                 options: [.byParagraphs, .substringNotRequired]) { _, _, enclosing, _ in
            ranges.append(enclosing)
        }
        if ranges.isEmpty { ranges = [NSRange(location: 0, length: text.length)] }
        for (index, range) in ranges.enumerated() {
            out.addAttribute(.paragraphStyle,
                             value: style(index, index == ranges.count - 1),
                             range: NSRange(location: start + range.location, length: range.length))
        }
    }

    /// The newline takes the last character's font and colour, so an empty
    /// paragraph keeps the height of its neighbours.
    private static func newlineAttributes(_ body: NSAttributedString) -> [NSAttributedString.Key: Any] {
        guard body.length > 0 else {
            return [.font: NSFont.systemFont(ofSize: 13), .foregroundColor: textColor]
        }
        var attrs = body.attributes(at: body.length - 1, effectiveRange: nil)
        attrs[.link] = nil
        attrs[.backgroundColor] = nil
        attrs[.chatCode] = nil
        return attrs
    }

    // MARK: - Inline

    /// `Markdown.inline`'s SwiftUI attributed string as AppKit attributes:
    /// bold, italic and code from the presentation intent, a web link in the
    /// accent colour (any other destination was stripped by the parser), a
    /// code span on a tinted ground.
    static func inline(_ text: String, face: Face, color: NSColor) -> NSMutableAttributedString {
        let parsed = Markdown.inline(text)
        let out = NSMutableAttributedString()
        var code: [NSRange] = []
        for run in parsed.runs {
            let words = String(parsed[run.range].characters)
            var look = face
            var attrs: [NSAttributedString.Key: Any] = [.foregroundColor: color]
            if let intent = run.inlinePresentationIntent {
                if intent.contains(.stronglyEmphasized) { look.weight = .bold }
                if intent.contains(.emphasized) { look.italic = true }
                if intent.contains(.code) {
                    look.mono = true
                    attrs[.chatCode] = true
                    attrs[.backgroundColor] = NSColor(Theme.muted.opacity(0.18))
                }
                if intent.contains(.strikethrough) {
                    attrs[.strikethroughStyle] = NSUnderlineStyle.single.rawValue
                }
            }
            if let link = run.link, Markdown.isWebLink(link) {
                attrs[.link] = link
                attrs[.foregroundColor] = NSColor(Theme.accent)
            }
            attrs[.font] = look.font
            if run.inlinePresentationIntent?.contains(.code) == true {
                code.append(NSRange(location: out.length, length: (words as NSString).length))
            }
            out.append(NSAttributedString(string: words, attributes: attrs))
        }
        linkAddresses(out, skipping: code)
        return out
    }

    /// Link the addresses `WebAddresses` finds, attributes only; a code span
    /// keeps its text, and words already linked keep their link.
    private static func linkAddresses(_ text: NSMutableAttributedString,
                                      skipping code: [NSRange] = []) {
        for link in WebAddresses.find(in: text.string) {
            guard !code.contains(where: { NSIntersectionRange($0, link.range).length > 0 })
            else { continue }
            var linked = false
            text.enumerateAttribute(.link, in: link.range) { value, _, stop in
                if value != nil { linked = true; stop.pointee = true }
            }
            guard !linked else { continue }
            text.addAttributes([.link: link.url,
                                .foregroundColor: NSColor(Theme.accent)], range: link.range)
        }
    }

    // MARK: - Tables and code

    private static func appendTable(_ block: Markdown.Block, base: CGFloat,
                                    to out: NSMutableAttributedString, gap: CGFloat) {
        let rows = Markdown.tableRows(block.text)
        let alignments = Markdown.tableAlignments(block.text)
        let width = rows.map(\.count).max() ?? 0
        guard width > 0 else { return }
        let table = NSTextTable()
        table.numberOfColumns = width
        table.setContentWidth(100, type: .percentageValueType)
        table.collapsesBorders = true
        for (r, row) in rows.enumerated() {
            for c in 0..<width {
                let cell = NSTextTableBlock(table: table, startingRow: r, rowSpan: 1,
                                            startingColumn: c, columnSpan: 1)
                cell.backgroundColor = NSColor(Theme.muted.opacity(0.10))
                cell.setWidth(cellPadding, type: .absoluteValueType, for: .padding)
                if r == 0 {
                    // The line under the header row, as `MarkdownText` draws.
                    cell.setWidth(1, type: .absoluteValueType, for: .border, edge: .maxY)
                    cell.setBorderColor(NSColor(Theme.line), for: .maxY)
                }
                let align = c < alignments.count ? alignments[c] : .leading
                let face = Face(size: base - 0.5, weight: r == 0 ? .semibold : .regular,
                                digits: align == .trailing)
                let words = (c < row.count ? row[c] : "")
                    .replacingOccurrences(of: "\n", with: " ")
                let body = inline(words, face: face, color: textColor)
                let last = r == rows.count - 1 && c == width - 1
                // A blank cell that ends the message keeps a character once the
                // trailing newline goes, or it is not drawn (the rule's space).
                if last, body.length == 0 {
                    body.append(NSAttributedString(string: " ", attributes: [
                        .font: face.font, .foregroundColor: textColor]))
                }
                append(out, body) { _, _ in
                    let s = NSMutableParagraphStyle()
                    s.textBlocks = [cell]
                    switch align {
                    case .leading: s.alignment = .left
                    case .center: s.alignment = .center
                    case .trailing: s.alignment = .right
                    }
                    s.paragraphSpacing = last ? gap : 0
                    return s
                }
            }
        }
    }

    private static func appendCode(_ block: Markdown.Block, base: CGFloat,
                                   to out: NSMutableAttributedString, gap: CGFloat) -> Code? {
        let box = wideBlock()
        box.backgroundColor = NSColor(Theme.well)
        box.setBorderColor(NSColor(Theme.line))
        box.setWidth(1, type: .absoluteValueType, for: .border)
        box.setWidth(8, type: .absoluteValueType, for: .padding)
        let start = out.length

        let header = NSMutableAttributedString(
            string: block.lang,
            attributes: [.font: NSFont.monospacedSystemFont(ofSize: 9, weight: .regular),
                         .foregroundColor: NSColor(Theme.subtle)])
        append(out, header) { _, _ in
            let s = NSMutableParagraphStyle()
            s.textBlocks = [box]
            s.minimumLineHeight = 14
            s.paragraphSpacing = 0
            return s
        }

        var lines = block.text.components(separatedBy: "\n")
        if lines.count > 1, lines.last == "" { lines.removeLast() }
        let codeFace = Face(size: base - 0.5, mono: true)
        for (index, line) in lines.enumerated() {
            let body = NSMutableAttributedString(
                string: line,
                attributes: [.font: codeFace.font, .foregroundColor: textColor])
            let last = index == lines.count - 1
            append(out, body) { _, _ in
                let s = NSMutableParagraphStyle()
                s.textBlocks = [box]
                s.lineBreakMode = .byCharWrapping
                s.paragraphSpacing = last ? gap : 0
                return s
            }
        }
        let range = NSRange(location: start, length: out.length - start)
        return Code(range: range, text: block.text, lang: block.lang, block: box,
                    fallback: !block.unclosed && MarkdownBlocks.kinds.contains(block.lang))
    }
}

// MARK: - The view

/// A message drawn as runs of selectable text between its pictures.
/// Equatable on what is drawn, never on the closures: `.equatable()` at the
/// call site keeps a settled message from being rebuilt when the pane redraws.
struct ChatProseView: View, Equatable {
    let source: String
    var base: CGFloat = 13
    /// A person's words: verbatim, never parsed as markdown.
    var plain = false
    /// A chat message's place in the pane's cross-message selection. A
    /// document has neither: its runs select on their own.
    var messageId: Int = 0
    var selection: CommTranscriptSelection? = nil
    var onCopyCode: (() -> Void)? = nil
    /// Called with what a Copy took from a run (never part of equality).
    var onCopied: ((String) -> Void)? = nil
    var onOpenBanner: ((AgentBanner.Live) -> Void)? = nil
    /// What the codes stand for, the app's own titles, and a name's press.
    var names: [CommChat.NameRef] = []
    var titles: [String: String] = [:]
    var onOpenCard: ((String) -> Void)? = nil
    /// Be as wide as the words: the person's own bubble.
    var hugs = false

    static func == (a: ChatProseView, b: ChatProseView) -> Bool {
        a.source == b.source && a.base == b.base && a.plain == b.plain
            && a.messageId == b.messageId && a.selection === b.selection
            && a.names == b.names && a.titles == b.titles && a.hugs == b.hugs
    }

    var body: some View {
        let segments = ChatProse.segments(source, base: base, plain: plain,
                                          names: names, titles: titles)
        let naming = ChatProse.nameKey(names, titles)
        VStack(alignment: .leading, spacing: 7) {
            ForEach(Array(segments.enumerated()), id: \.offset) { index, segment in
                switch segment {
                case .text(let text, let codes):
                    ChatProseRun(key: "\(base)|\(plain)|\(index)|\(naming)|" + source, text: text,
                                 codes: codes, messageId: messageId, selection: selection,
                                 onCopyCode: onCopyCode, onCopied: onCopied,
                                 hugs: hugs, onOpenCard: onOpenCard)
                case .wall(_, let banners):
                    AgentBannerWall(banners: banners, base: base, mono: false,
                                    onCopy: onCopyCode, onOpen: onOpenBanner)
                case .native(_, let native, let block):
                    MarkdownNativeBlock(native: native, source: block, base: base,
                                        mono: false, onCopy: onCopyCode)
                }
            }
        }
        .frame(maxWidth: hugs ? nil : .infinity, alignment: .leading)
        .onAppear {
            for case .text(_, let codes) in segments {
                for code in codes where code.fallback {
                    MarkdownBlockSeen.note(kind: code.lang, native: false, source: code.text)
                }
            }
        }
    }
}

/// The `NSTextView` behind one run: read-only, selectable, TextKit 1 (a text
/// block's box and a table's cells are drawn by a layout manager only).
struct ChatProseRun: NSViewRepresentable {
    let key: String
    let text: NSAttributedString
    let codes: [ChatProse.Code]
    let messageId: Int
    /// The chat's cross-message selection; nil for a run that stands alone.
    let selection: CommTranscriptSelection?
    var onCopyCode: (() -> Void)?
    var onCopied: ((String) -> Void)? = nil
    /// Nil wraps in full.
    var lineLimit: Int? = nil
    /// Be as wide as the words, not as wide as proposed (`ColumnText`).
    var hugs = false
    var linkColor: NSColor? = nil
    var onPlainPress: (() -> Void)? = nil
    var onPressing: ((Bool) -> Void)? = nil
    var pressIsLocal = false
    var pressSubject = ""
    /// A press on a card's name.
    var onOpenCard: ((String) -> Void)? = nil

    /// Widest the chat's column gets; an unproposed width is laid out at it.
    static let widest: CGFloat = 860

    @MainActor
    final class Coordinator: NSObject, NSTextViewDelegate {
        var key = ""
        var onOpenCard: ((String) -> Void)?
        var sizes: [CGFloat: CGSize] = [:]
        #if DEBUG
        /// Layouts this view ran for a size (tests).
        var layouts = 0
        #endif

        func textView(_ textView: NSTextView, clickedOnLink link: Any, at charIndex: Int) -> Bool {
            let url = (link as? URL) ?? (link as? String).flatMap { URL(string: $0) }
            // A name Dark Army drew carries its own attribute; otherwise only
            // a web address opens, whatever the attribute says.
            if let storage = textView.textStorage, charIndex < storage.length,
               let card = storage.attribute(.chatCard, at: charIndex, effectiveRange: nil) as? String {
                onOpenCard?(card)
                return true
            }
            if let url, Markdown.isWebLink(url) { ChatProseTextView.open(url) }
            return true
        }

        func size(of view: ChatProseTextView, width: CGFloat) -> CGSize {
            if let held = sizes[width] { return held }
            guard let layout = view.layoutManager, let container = view.textContainer else { return .zero }
            #if DEBUG
            layouts += 1
            #endif
            // The container tracks the view's width: give the view the width
            // first, or a view not yet sized lays out at zero.
            if view.frame.width != width {
                view.setFrameSize(NSSize(width: width, height: max(view.frame.height, 1)))
            }
            view.fitTables(width)
            container.containerSize = NSSize(width: width, height: .greatestFiniteMagnitude)
            layout.ensureLayout(for: container)
            let used = layout.usedRect(for: container)
            let size = CGSize(width: width, height: ceil(used.height))
            if sizes.count >= 8 { sizes.removeAll() }
            sizes[width] = size
            return size
        }
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> ChatProseTextView {
        let view = ChatProseTextView(usingTextLayoutManager: false)
        view.isEditable = false
        view.isSelectable = true
        view.drawsBackground = false
        view.isRichText = true
        view.importsGraphics = false
        view.isVerticallyResizable = false
        view.isHorizontallyResizable = false
        view.textContainerInset = .zero
        view.textContainer?.lineFragmentPadding = 0
        view.textContainer?.widthTracksTextView = true
        view.textContainer?.heightTracksTextView = false
        view.isAutomaticLinkDetectionEnabled = false
        view.linkTextAttributes = [
            .foregroundColor: linkColor ?? NSColor(Theme.accent),
            .underlineStyle: NSUnderlineStyle.single.rawValue,
            .cursor: NSCursor.pointingHand,
        ]
        view.delegate = context.coordinator
        apply(to: view, context: context)
        return view
    }

    func updateNSView(_ view: ChatProseTextView, context: Context) {
        context.coordinator.onOpenCard = onOpenCard
        view.messageId = messageId
        view.selection = selection
        view.onCopyCode = onCopyCode
        view.onCopied = onCopied
        view.onPlainPress = onPlainPress
        view.onPressing = onPressing
        view.pressIsLocal = pressIsLocal
        view.pressSubject = pressSubject
        selection?.register(messageId, view)
        if context.coordinator.key != key {
            // Other words: a press still waiting was not on these. After
            // this pass, since cancelling writes the row's pressed look.
            RunLoop.main.perform(inModes: [.common]) { [weak view] in
                MainActor.assumeIsolated { view?.cancelPress() }
            }
            apply(to: view, context: context)
        }
    }

    @MainActor
    private func apply(to view: ChatProseTextView, context: Context) {
        context.coordinator.onOpenCard = onOpenCard
        context.coordinator.key = key
        context.coordinator.sizes.removeAll()
        view.messageId = messageId
        view.selection = selection
        view.onCopyCode = onCopyCode
        view.onCopied = onCopied
        view.onPlainPress = onPlainPress
        view.onPressing = onPressing
        view.pressIsLocal = pressIsLocal
        view.pressSubject = pressSubject
        selection?.register(messageId, view)
        view.textContainer?.maximumNumberOfLines = lineLimit ?? 0
        view.textContainer?.lineBreakMode = lineLimit == nil ? .byWordWrapping : .byTruncatingTail
        view.setProse(text)
        view.codes = codes
        view.needsLayout = true
    }

    func sizeThatFits(_ proposal: ProposedViewSize, nsView: ChatProseTextView,
                      context: Context) -> CGSize? {
        if hugs { return huggedSize(proposal.width) }
        if let width = proposal.width, width.isFinite, width > 1 {
            return context.coordinator.size(of: nsView, width: width)
        }
        let natural = context.coordinator.size(of: nsView, width: Self.widest)
        guard let layout = nsView.layoutManager, let container = nsView.textContainer else {
            return natural
        }
        let used = layout.usedRect(for: container)
        return CGSize(width: min(ceil(used.width), Self.widest), height: natural.height)
    }

    /// The words' own size within `proposed`, measured off the view: the
    /// view's frame is SwiftUI's to set, never a probe's.
    private func huggedSize(_ proposed: CGFloat?) -> CGSize {
        let limit = proposed.map { $0.isFinite ? min($0, Self.widest) : Self.widest }
            ?? Self.widest
        let storage = NSTextStorage(attributedString: text)
        let layout = NSLayoutManager()
        let container = NSTextContainer(size: NSSize(width: max(limit, 1),
                                                     height: .greatestFiniteMagnitude))
        container.lineFragmentPadding = 0
        container.maximumNumberOfLines = lineLimit ?? 0
        container.lineBreakMode = lineLimit == nil ? .byWordWrapping : .byTruncatingTail
        layout.addTextContainer(container)
        storage.addLayoutManager(layout)
        // A minimum-width probe: claim no width, so a row never grows to fit.
        if limit < 1 {
            container.size.width = Self.widest
            layout.ensureLayout(for: container)
            return CGSize(width: 0, height: ceil(layout.usedRect(for: container).height))
        }
        layout.ensureLayout(for: container)
        let used = layout.usedRect(for: container)
        return CGSize(width: min(limit, ceil(used.maxX)), height: ceil(used.height))
    }
}

/// **The one press waiting in the column.** A press on words waits for a
/// second click; a newer press, or a verb that reads what is picked, settles it
/// first, so an older press can never land after a newer one. A waiting answer
/// is dropped only for something newer about its own question (its
/// **subject**); anything else sends it first.
@MainActor
enum ColumnPress {
    private(set) static weak var view: NSView?
    private static var timer: Timer?
    /// A press that only changes what the column shows (a part's pick, a Lead
    /// row), against one that sends an answer.
    private static var local = false
    private static var subject = ""
    private static var done: ((Bool) -> Void)?

    /// Hold a press for `delay`; `then` hears whether to act.
    static func wait(on view: NSView, subject: String, local: Bool, delay: TimeInterval,
                     then: @escaping (Bool) -> Void) {
        settle([subject])
        self.view = view
        self.subject = subject
        self.local = local
        done = then
        let held = Timer(timeInterval: delay, repeats: false) { _ in
            MainActor.assumeIsolated { finish(true) }
        }
        timer = held
        RunLoop.main.add(held, forMode: .common)
    }

    /// Forget the waiting press.
    static func drop() { finish(false) }

    /// Something newer happened about `subjects`: a local press acts now,
    /// before it, and so does an answer to another question; an answer to one
    /// of these is not sent.
    static func settle(_ subjects: Set<String>) {
        finish(local || !subjects.contains(subject))
    }

    private static func finish(_ act: Bool) {
        guard let then = done else { return }
        timer?.invalidate()
        timer = nil
        done = nil
        // Words no longer on screen fire nothing.
        let shown = view?.window != nil
        view = nil
        then(act && shown)
    }
}

/// The message's text view. It lays itself out only for the width it is
/// given, never resizes itself and never sets SwiftUI state.
final class ChatProseTextView: NSTextView {
    var messageId = 0
    var selection: CommTranscriptSelection?
    var onCopyCode: (() -> Void)?
    /// Set where a Copy is heard about: a document.
    var onCopied: ((String) -> Void)?
    /// Set on words that sit on a control: a plain press on them, and only
    /// that, presses it.
    var onPlainPress: (() -> Void)?
    var onPressing: ((Bool) -> Void)?
    var pressIsLocal = false
    /// The question (or row) these words press.
    var pressSubject = ""
    /// Who held the keyboard before a click on these words took it.
    private weak var heldBefore: NSResponder?
    /// Its caret, when it was a field: taking the keyboard back selects all.
    private var heldRange: NSRange?

    /// The one opener of a clicked link (a test seam).
    nonisolated(unsafe) static var open: (URL) -> Void = { _ = NSWorkspace.shared.open($0) }
    /// How long a press waits for a second click (a test seam).
    nonisolated(unsafe) static var clickWait: () -> TimeInterval = { NSEvent.doubleClickInterval }
    /// Where a heard Copy writes (a test seam).
    nonisolated(unsafe) static var pasteboard: NSPasteboard = .general
    /// Tests turn the context menu off: it runs its own event loop.
    nonisolated(unsafe) static var showsContextMenu = true

    private var tables: ChatTables?
    private var tablesWidth: CGFloat = 0

    /// The run's words, its table cells made this view's own.
    func setProse(_ text: NSAttributedString) {
        guard let storage = textStorage else { return }
        storage.setAttributedString(text)
        tables = ChatTables(owning: storage)
        tablesWidth = 0
        if frame.width > 1 { fitTables(frame.width) }
    }

    /// Table columns for the width the run is drawn at.
    func fitTables(_ width: CGFloat) {
        guard let tables, let storage = textStorage, width > 1, width != tablesWidth else { return }
        tablesWidth = width
        tables.fit(width, in: storage)
    }

    var codes: [ChatProse.Code] = [] {
        didSet { rebuildButtons() }
    }

    /// Where the pointer is, in window coordinates, while a drag is in
    /// progress (a test seam).
    nonisolated(unsafe) static var pointer: (NSWindow) -> NSPoint = {
        $0.mouseLocationOutsideOfEventStream
    }

    /// A drag leaving its message by more than this selects whole messages.
    private static let slack: CGFloat = 4

    private var buttons: [NSButton] = []

    // MARK: copy glyphs

    private func rebuildButtons() {
        buttons.forEach { $0.removeFromSuperview() }
        buttons = codes.indices.map { index in
            let glyph = NSButton()
            glyph.isBordered = false
            glyph.imagePosition = .imageOnly
            glyph.tag = index
            glyph.target = self
            glyph.action = #selector(copyCode(_:))
            glyph.setAccessibilityLabel("Copy code")
            showGlyph(glyph)
            addSubview(glyph)
            return glyph
        }
        needsLayout = true
    }

    private func showGlyph(_ glyph: NSButton) {
        let config = NSImage.SymbolConfiguration(pointSize: 10, weight: .regular)
        glyph.image = NSImage(systemSymbolName: "doc.on.doc", accessibilityDescription: "Copy code")?
            .withSymbolConfiguration(config)
        glyph.attributedTitle = NSAttributedString(string: "")
        glyph.imagePosition = .imageOnly
        glyph.contentTintColor = NSColor(Theme.subtle)
        glyph.sizeToFit()
        needsLayout = true
    }

    @objc private func copyCode(_ sender: NSButton) {
        guard codes.indices.contains(sender.tag) else { return }
        CommClipboard.copy(codes[sender.tag].text)
        onCopyCode?()
        sender.image = nil
        sender.imagePosition = .noImage
        sender.attributedTitle = NSAttributedString(string: "copied", attributes: [
            .font: NSFont.monospacedSystemFont(ofSize: 9, weight: .semibold),
            .foregroundColor: NSColor(Theme.accent),
        ])
        sender.sizeToFit()
        needsLayout = true
        DispatchQueue.main.asyncAfter(deadline: .now() + CommChat.copiedHold) { [weak self, weak sender] in
            guard let self, let sender, self.buttons.contains(sender) else { return }
            self.showGlyph(sender)
        }
    }

    override func layout() {
        super.layout()
        guard let layout = layoutManager, !buttons.isEmpty else { return }
        for (index, glyph) in buttons.enumerated() where codes.indices.contains(index) {
            let code = codes[index]
            let length = (string as NSString).length
            guard code.range.location < length else { continue }
            let glyphs = layout.glyphRange(
                forCharacterRange: NSIntersectionRange(code.range, NSRange(location: 0, length: length)),
                actualCharacterRange: nil)
            let box = layout.boundsRect(for: code.block, glyphRange: glyphs)
            glyph.frame.origin = NSPoint(x: box.maxX - 8 - glyph.frame.width,
                                         y: box.minY + 4)
        }
        window?.invalidateCursorRects(for: self)
    }

    override func setFrameSize(_ newSize: NSSize) {
        super.setFrameSize(newSize)
        fitTables(newSize.width)
        needsLayout = true
    }

    override func resetCursorRects() {
        super.resetCursorRects()
        for glyph in buttons { addCursorRect(glyph.frame, cursor: .pointingHand) }
        if onPlainPress != nil { addCursorRect(bounds, cursor: .pointingHand) }
    }

    // The text view sets an I-beam of its own; words on a control keep the hand.
    override func mouseMoved(with event: NSEvent) {
        super.mouseMoved(with: event)
        if onPlainPress != nil { NSCursor.pointingHand.set() }
    }

    override func cursorUpdate(with event: NSEvent) {
        super.cursorUpdate(with: event)
        if onPlainPress != nil { NSCursor.pointingHand.set() }
    }

    // MARK: pressing

    /// A press on words is a press only when nothing says it was anything
    /// else. A second click inside the wait cancels it (`mouseDown`).
    static func isPlainPress(clickCount: Int, modifiers: NSEvent.ModifierFlags, dragged: Bool,
                             hadSelection: Bool, hasSelection: Bool, onLink: Bool) -> Bool {
        clickCount == 1
            && modifiers.intersection([.shift, .control, .option, .command]).isEmpty
            && !dragged && !hadSelection && !hasSelection && !onLink
    }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool {
        onPlainPress != nil || super.acceptsFirstMouse(for: event)
    }

    override func menu(for event: NSEvent) -> NSMenu? {
        guard Self.showsContextMenu else { return nil }
        return ownMenu(over: super.menu(for: event))
    }

    /// The message's own rows first, then the system's; words that stand
    /// alone keep the system's menu.
    func ownMenu(over system: NSMenu?) -> NSMenu? {
        let rows = selection?.rows(messageId) ?? []
        guard !rows.isEmpty else { return system }
        let menu = NSMenu()
        for (index, row) in rows.enumerated() {
            let item = NSMenuItem(title: row.title, action: #selector(pickRow(_:)),
                                  keyEquivalent: row.key.character)
            item.keyEquivalentModifierMask = row.key.option ? [.command, .option] : .command
            item.target = self
            item.tag = index
            item.representedObject = row
            menu.addItem(item)
        }
        let others = (system?.items ?? []).filter { $0.action != #selector(NSText.copy(_:)) }
        if !others.isEmpty { menu.addItem(.separator()) }
        for item in others {
            system?.removeItem(item)
            menu.addItem(item)
        }
        return menu
    }

    @objc private func pickRow(_ item: NSMenuItem) {
        guard let row = item.representedObject as? ChatMenuRow, let selection else { return }
        switch row {
        // What is marked is what is copied, as with the keys.
        case .copy where selection.range != nil || selectedRange().length > 0: copy(item)
        case .copyMarkdown where selection.range != nil: selection.copy(markdown: true)
        default: selection.act(row, messageId)
        }
    }

    /// ⌥⌘C, where ⌘C copies: selected messages, as Markdown.
    override func performKeyEquivalent(with event: NSEvent) -> Bool {
        let chord = event.modifierFlags.intersection([.command, .shift, .option, .control])
        if chord == [.command, .option], event.keyCode == 8, window?.firstResponder === self,
           let selection, selection.range != nil || selectedRange().length > 0 {
            if selection.range != nil { selection.copy(markdown: true) }
            else { selection.act(.copyMarkdown, messageId) }
            return true
        }
        return super.performKeyEquivalent(with: event)
    }

    func cancelPress() {
        if ColumnPress.view === self { ColumnPress.drop() }
    }

    // The window moves the keyboard here before `mouseDown`; the hit test
    // just ahead of it still sees who had it.
    override func hitTest(_ point: NSPoint) -> NSView? {
        let hit = super.hitTest(point)
        if hit === self, onPlainPress != nil, let held = window?.firstResponder, held !== self {
            // A field's editor is not a responder to hand back to; its field is.
            let editor = held as? NSTextView
            let field = editor?.isFieldEditor == true
            heldBefore = field ? editor?.delegate as? NSResponder : held
            heldRange = field ? editor?.selectedRange() : nil
        }
        return hit
    }

    /// A press is not typing: the composer keeps its caret.
    private func giveBackTheKeyboard() {
        guard let window, window.firstResponder === self, let held = heldBefore else { return }
        window.makeFirstResponder(held)
        if let range = heldRange { (held as? NSControl)?.currentEditor()?.selectedRange = range }
    }

    override func viewWillMove(toWindow newWindow: NSWindow?) {
        if newWindow == nil { cancelPress() }
        super.viewWillMove(toWindow: newWindow)
    }

    private func isOnLink(_ event: NSEvent) -> Bool {
        guard let layout = layoutManager, let container = textContainer, let storage = textStorage,
              storage.length > 0 else { return false }
        let point = convert(event.locationInWindow, from: nil)
        let glyph = layout.glyphIndex(for: point, in: container)
        guard layout.boundingRect(forGlyphRange: NSRange(location: glyph, length: 1),
                                  in: container).contains(point) else { return false }
        let index = layout.characterIndexForGlyph(at: glyph)
        return index < storage.length
            && storage.attribute(.link, at: index, effectiveRange: nil) != nil
    }

    /// `super.mouseDown` tracks the pointer until the button is let go, so
    /// what the press turned out to be is read after it returns.
    private func pressed(_ down: NSEvent, hadSelection: Bool) {
        guard let press = onPlainPress, let window else { return }
        let up = NSApp.currentEvent.flatMap { $0.type == .leftMouseUp ? $0.locationInWindow : nil }
            ?? Self.pointer(window)
        let from = down.locationInWindow
        guard Self.isPlainPress(clickCount: down.clickCount, modifiers: down.modifierFlags,
                                dragged: hypot(up.x - from.x, up.y - from.y) > Self.slack,
                                hadSelection: hadSelection, hasSelection: selectedRange().length > 0,
                                onLink: isOnLink(down)) else { return }
        giveBackTheKeyboard()
        // The action and the look of the words as they were pressed.
        let pressing = onPressing
        pressing?(true)
        ColumnPress.wait(on: self, subject: pressSubject, local: pressIsLocal,
                         delay: Self.clickWait()) { act in
            pressing?(false)
            if act { press() }
        }
    }

    // MARK: selecting

    /// A bare text view hands the wheel up to the chat's scroll view.
    override func scrollWheel(with event: NSEvent) {
        nextResponder?.scrollWheel(with: event)
    }

    override func mouseDown(with event: NSEvent) {
        // A second click on these words cancels; a press on another option
        // settles the one waiting.
        if ColumnPress.view === self {
            ColumnPress.drop()
        } else if onPlainPress != nil {
            ColumnPress.settle([pressSubject])
        }
        let hadSelection = selectedRange().length > 0
        defer { pressed(event, hadSelection: hadSelection) }
        if let selection {
            if event.modifierFlags.contains(.shift),
               let anchor = selection.anchor, anchor != messageId {
                window?.makeFirstResponder(self)
                selection.extend(to: messageId, via: .shift)
                selection.collapseSelections()
                collapse()
                return
            }
            selection.click(messageId, from: self)
        }
        super.mouseDown(with: event)
    }

    private func collapse() {
        let at = selectedRange().location
        super.setSelectedRanges([NSValue(range: NSRange(location: at == NSNotFound ? 0 : at, length: 0))],
                                affinity: .downstream, stillSelecting: false)
    }

    override func setSelectedRanges(_ ranges: [NSValue], affinity: NSSelectionAffinity,
                                    stillSelecting flag: Bool) {
        if let selection, let window {
            let started = selection.anchor == messageId
            if flag {
                let local = convert(Self.pointer(window), from: nil)
                let outside = local.y < -Self.slack || local.y > bounds.height + Self.slack
                if outside, started,
                   let target = selection.messageId(atWindowPoint: Self.pointer(window)),
                   target != messageId {
                    selection.extend(to: target, via: .drag)
                    selection.collapseSelections(except: self)
                    let at = ranges.first?.rangeValue.location ?? 0
                    super.setSelectedRanges([NSValue(range: NSRange(location: at, length: 0))],
                                            affinity: affinity, stillSelecting: flag)
                    return
                }
                if !outside, started, selection.range != nil, selection.via == .drag {
                    selection.clearRange()
                }
            } else if started, selection.range != nil, selection.via == .drag {
                // The drag ended in another message: this one keeps no marks.
                let at = ranges.first?.rangeValue.location ?? 0
                super.setSelectedRanges([NSValue(range: NSRange(location: at, length: 0))],
                                        affinity: affinity, stillSelecting: false)
                return
            }
        }
        super.setSelectedRanges(ranges, affinity: affinity, stillSelecting: flag)
    }

    override func selectAll(_ sender: Any?) {
        guard let selection else { return super.selectAll(sender) }
        selection.selectAll()
        collapse()
    }

    override func copy(_ sender: Any?) {
        if let selection, selection.range != nil {
            selection.copy()
        } else if let onCopied, selectedRange().length > 0 {
            // Rich text for apps that take it, plain for the rest.
            // `writablePasteboardTypes` are the view's own names for the
            // two; it writes nothing under `.rtf` and `.string`.
            Self.pasteboard.clearContents()
            guard writeSelection(to: Self.pasteboard, types: writablePasteboardTypes)
            else { return }
            let words = string as NSString
            onCopied(selectedRanges.map { words.substring(with: $0.rangeValue) }
                .joined(separator: "\n"))
        } else {
            super.copy(sender)
            if selectedRange().length > 0 { selection?.copied() }
        }
    }

    // A range of whole messages leaves this view's own selection empty, and
    // the Edit menu's Copy is off for an empty selection.
    override func validateUserInterfaceItem(_ item: any NSValidatedUserInterfaceItem) -> Bool {
        if item.action == #selector(NSText.copy(_:)), selection?.range != nil { return true }
        return super.validateUserInterfaceItem(item)
    }

    override func validateMenuItem(_ menuItem: NSMenuItem) -> Bool {
        if menuItem.action == #selector(pickRow(_:)) { return true }
        if menuItem.action == #selector(NSText.copy(_:)), selection?.range != nil { return true }
        return super.validateMenuItem(menuItem)
    }
}

extension NSAttributedString.Key {
    /// Inline code as markdown parsed it: a name only replaces the whole span.
    static let chatCode = NSAttributedString.Key("darkarmy.chat.code")
    /// The card a drawn name opens; only Dark Army's own names carry it.
    static let chatCard = NSAttributedString.Key("darkarmy.chat.card")
}
