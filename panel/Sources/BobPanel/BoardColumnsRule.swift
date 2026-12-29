import Foundation

/// Which of the board's five columns stand open, which are strips and when
/// the board shows one stage at a time. Nothing here ever scrolls sideways:
/// the columns get their width from the room, never from a card
/// (`docs/panel-window-contract.md`, *The board shows columns or one stage*).
enum BoardColumnsRule {
    /// The columns, left to right.
    static let order = ["prep", "backlog", "queue", "in_progress", "done"]
    /// What gives way when the room runs out, first to go first. In progress
    /// and Done never do.
    static let givesWay = ["prep", "backlog", "queue"]

    static let strip: Double = 44
    static let gap: Double = 10
    /// Below this no two columns stand beside three strips.
    static let stageBelow: Double = 672

    enum Shape: Equatable {
        case columns(open: [String], strips: [String])
        case stage
    }

    /// The least an open column is given while it can still give way.
    static func least(_ id: String) -> Double {
        id == "in_progress" || id == "done" ? 250 : 220
    }

    /// The room these columns need.
    static func needs(open: [String], strips: [String]) -> Double {
        open.reduce(0) { $0 + least($1) } + Double(strips.count) * strip
            + Double(max(0, open.count + strips.count - 1)) * gap
    }

    /// `folded` is the person's own folds; `lastOpened` the strip they pressed
    /// last, which stays open while the next in line gives way. `columns` is
    /// `order`, without Queue on a Mac that publishes no places.
    static func shape(width: Double, windowNarrow: Bool, folded: Set<String>,
                      lastOpened: String?, columns: [String] = order) -> Shape {
        if windowNarrow || width < stageBelow { return .stage }
        var strips = Set(columns.filter { folded.contains($0) })
        func open() -> [String] { columns.filter { !strips.contains($0) } }
        for id in givesWay where columns.contains(id) && id != lastOpened {
            if needs(open: open(), strips: Array(strips)) <= width { break }
            strips.insert(id)
        }
        return .columns(open: open(), strips: columns.filter { strips.contains($0) })
    }

    /// Each column's width, in `columns`' order. The open ones share what the
    /// strips and gaps leave, in the proportion of their least widths.
    static func widths(columns: [String], strips: Set<String>, room: Double) -> [Double] {
        let open = columns.filter { !strips.contains($0) }
        let spare = room - Double(columns.count - open.count) * strip
            - Double(max(0, columns.count - 1)) * gap
        let whole = open.reduce(0) { $0 + least($1) }
        return columns.map {
            strips.contains($0) ? strip : max(0, spare * least($0) / max(1, whole))
        }
    }

    /// What letting go of a card over a column does. `launching` is false
    /// where Dark Army may not start sessions, or the card has one already.
    static func dropWords(_ id: String, launching: Bool) -> String {
        switch id {
        case "in_progress": return launching ? "Drop to start" : "Move to In progress"
        case "queue": return "Add to the queue"
        case "done": return "Mark as done"
        case "backlog": return "Move to Backlog"
        default: return "Move to Prep"
        }
    }
}
