import AppKit

/// A run's markdown tables, with each column as wide as what is in it for the
/// width the run is drawn at. AppKit gives the columns of an `NSTextTable`
/// equal shares whatever they hold, so the widths are set here: the rule is
/// `MarkdownTableLayout`'s (natural widths where they fit, else every column
/// keeps a floor, its longest word, and the rest goes to who wants more).
///
/// The cells are this view's own copies: the parsed string is memoised and
/// shared, and two views of it may be drawn at two widths.
@MainActor
struct ChatTables {
    private struct Column {
        /// The widest cell on one line, and the longest word.
        var natural: CGFloat = 1
        var word: CGFloat = 1
    }

    private struct Table {
        var columns: [Column]
        var cells: [NSTextTableBlock] = []
    }

    private let tables: [Table]

    /// What a column is sure of once the longest words cannot all fit.
    static let longWord: CGFloat = 72

    /// Swaps the storage's table cells for fresh ones and measures what they
    /// hold; nil where there is no table.
    init?(owning storage: NSTextStorage) {
        var found: [(cell: NSTextTableBlock, range: NSRange)] = []
        storage.enumerateAttribute(.paragraphStyle,
                                   in: NSRange(location: 0, length: storage.length)) { value, range, _ in
            guard let cell = (value as? NSParagraphStyle)?.textBlocks.last as? NSTextTableBlock
            else { return }
            // Two cells' paragraphs never share a block, but one attribute run
            // may hold a cell in more than one piece.
            if let last = found.indices.last, found[last].cell === cell {
                found[last].range = NSUnionRange(found[last].range, range)
            } else {
                found.append((cell, range))
            }
        }
        guard !found.isEmpty else { return nil }

        var copies: [ObjectIdentifier: (table: NSTextTable, index: Int)] = [:]
        var tables: [Table] = []
        let text = storage.string as NSString
        storage.beginEditing()
        for (old, range) in found {
            let held = copies[ObjectIdentifier(old.table)] ?? {
                let table = NSTextTable()
                table.numberOfColumns = old.table.numberOfColumns
                table.setContentWidth(100, type: .percentageValueType)
                table.collapsesBorders = old.table.collapsesBorders
                tables.append(Table(columns: Array(repeating: Column(),
                                                   count: old.table.numberOfColumns)))
                let made = (table, tables.count - 1)
                copies[ObjectIdentifier(old.table)] = made
                return made
            }()
            let cell = Self.copy(old, into: held.table)
            let column = cell.startingColumn
            var words = range
            if words.length > 0, text.character(at: NSMaxRange(words) - 1) == 10 { words.length -= 1 }
            tables[held.index].cells.append(cell)
            tables[held.index].columns[column].natural = max(
                tables[held.index].columns[column].natural, Self.width(of: words, in: storage))
            var start = words.location
            for index in words.location...NSMaxRange(words) {
                guard index == NSMaxRange(words) || text.character(at: index) == 32 else { continue }
                if index > start {
                    let word = NSRange(location: start, length: index - start)
                    tables[held.index].columns[column].word = max(
                        tables[held.index].columns[column].word, Self.width(of: word, in: storage))
                }
                start = index + 1
            }
            if let style = (storage.attribute(.paragraphStyle, at: range.location,
                                              effectiveRange: nil) as? NSParagraphStyle)?
                .mutableCopy() as? NSMutableParagraphStyle {
                style.textBlocks = [cell]
                storage.addAttribute(.paragraphStyle, value: style, range: range)
            }
        }
        storage.endEditing()
        self.tables = tables
    }

    /// Sets every cell's width for a run drawn `width` wide, and has the
    /// storage lay out again.
    func fit(_ width: CGFloat, in storage: NSTextStorage) {
        for table in tables {
            let widths = Self.widths(table.columns.map(\.natural), table.columns.map(\.word),
                                     for: width - CGFloat(table.columns.count) * ChatProse.cellPadding * 2)
            for cell in table.cells {
                cell.setContentWidth(widths[cell.startingColumn], type: .absoluteValueType)
            }
        }
        storage.beginEditing()
        storage.edited(.editedAttributes, range: NSRange(location: 0, length: storage.length),
                       changeInLength: 0)
        storage.endEditing()
    }

    /// Each column's share of `space`, the room left once padding is taken.
    static func widths(_ natural: [CGFloat], _ word: [CGFloat], for space: CGFloat) -> [CGFloat] {
        let space = max(space, 0)
        let wanted = natural.reduce(0, +)
        // Room for all of it: the table still fills the run, in proportion.
        if wanted <= space { return natural.map { ($0 * space / wanted).rounded(.down) } }
        var floors = word
        if floors.reduce(0, +) > space {
            // Even the longest words do not fit. A long path or identifier
            // breaks then, and the room it would have held goes to whoever
            // has the most to say.
            floors = word.map { min($0, longWord) }
        }
        if floors.reduce(0, +) > space {
            // Narrower still: the short ones keep theirs and the rest share
            // what is left.
            var left = space
            for (n, index) in floors.indices.sorted(by: { floors[$0] < floors[$1] }).enumerated() {
                floors[index] = min(floors[index], (left / CGFloat(word.count - n)).rounded(.down))
                left -= floors[index]
            }
        }
        let spare = max(space - floors.reduce(0, +), 0)
        let more = zip(natural, floors).map { max($0 - $1, 0) }
        let total = max(more.reduce(0, +), 1)
        return zip(floors, more).map { $0 + (spare * $1 / total).rounded(.down) }
    }

    private static func width(of range: NSRange, in storage: NSTextStorage) -> CGFloat {
        ceil(storage.attributedSubstring(from: range).size().width) + 2
    }

    private static func copy(_ old: NSTextTableBlock, into table: NSTextTable) -> NSTextTableBlock {
        let cell = NSTextTableBlock(table: table, startingRow: old.startingRow, rowSpan: old.rowSpan,
                                    startingColumn: old.startingColumn, columnSpan: old.columnSpan)
        cell.backgroundColor = old.backgroundColor
        cell.setWidth(ChatProse.cellPadding, type: .absoluteValueType, for: .padding)
        let under = old.width(for: .border, edge: .maxY)
        if under > 0 {
            cell.setWidth(under, type: .absoluteValueType, for: .border, edge: .maxY)
            if let color = old.borderColor(for: .maxY) { cell.setBorderColor(color, for: .maxY) }
        }
        return cell
    }
}
