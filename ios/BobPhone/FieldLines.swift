import Foundation

/// The message field's shape and scrolling: when the buttons go under the
/// words, and which line stands at the top. Foundation only, written to be
/// copied byte for byte to the Mac (Mac step 7).
enum FieldLines {
    /// One laid-out line in the text's own coordinates. An emoji makes a line
    /// taller, so the boxes are real, never a multiple of one height.
    struct Line: Equatable {
        var top: Double
        var height: Double
    }

    /// The part of the text on screen: where it starts and how high it is.
    struct Window: Equatable {
        var offset: Double
        var height: Double
        /// The index of the line at the top.
        var first: Int
    }

    /// Room left clear between the words and the controls under them.
    static let clearance = 8.0

    /// Whether the words stand above the controls: they need more than one
    /// line at the one-row width. Measured at that one width only, never at
    /// the width now on screen, so the two shapes cannot chase each other.
    static func controlsUnder(linesAtOneRowWidth: Int, accessibility: Bool) -> Bool {
        accessibility || linesAtOneRowWidth > 1
    }

    /// The line `offset` stands on: the one whose top is nearest it.
    static func nearest(lines: [Line], offset: Double) -> Int {
        var best = 0
        var gap = Double.greatestFiniteMagnitude
        for (index, line) in lines.enumerated() where abs(line.top - offset) < gap {
            best = index
            gap = abs(line.top - offset)
        }
        return best
    }

    /// The window after typing, pasting, dictation, a moved caret or a change
    /// of size: whole lines only, the caret's line inside, moved by the
    /// smallest number of lines that does it.
    static func window(lines: [Line], limit: Int, caret: Int, offset: Double) -> Window {
        guard !lines.isEmpty else { return Window(offset: 0, height: 0, first: 0) }
        let limit = max(1, limit)
        let caret = min(max(0, caret), lines.count - 1)
        var first = nearest(lines: lines, offset: offset)
        if caret < first { first = caret }
        if caret >= first + limit { first = caret - limit + 1 }
        // Never leave empty rows under the last line after a deletion.
        first = min(first, max(0, lines.count - limit))
        return at(lines: lines, limit: limit, first: first)
    }

    /// Where a finger left the field: the nearest whole line.
    static func settled(lines: [Line], limit: Int, offset: Double) -> Window {
        guard !lines.isEmpty else { return Window(offset: 0, height: 0, first: 0) }
        let first = min(nearest(lines: lines, offset: offset), max(0, lines.count - max(1, limit)))
        return at(lines: lines, limit: max(1, limit), first: first)
    }

    private static func at(lines: [Line], limit: Int, first: Int) -> Window {
        let last = min(lines.count, first + limit) - 1
        let top = lines[first].top
        return Window(offset: top, height: lines[last].top + lines[last].height - top, first: first)
    }
}
