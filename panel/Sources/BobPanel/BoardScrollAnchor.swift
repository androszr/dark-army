import SwiftUI

/// Keeps the reader where they were when a fold changes the board
/// (`BoardView.keepInPlace`), and says which row heading pins over it
/// (`pinned`). Every epic and row heading reports its frame in the board's
/// viewport (`AnchorProbe`); a press arms the pressed heading with the
/// viewport height it should come back to, and for a short while after the
/// fold each frame it reports yields the shift that puts it there. A plain
/// class: frames arrive on every scroll step and must never redraw anything.
final class BoardScrollAnchor {
    /// How long a press keeps correcting: the folded board settles over a
    /// few layout passes, and a single correction left the heading a little
    /// off. Short enough that the reader's own scroll is never fought.
    static let settle: TimeInterval = 0.6
    static func rowKey(_ column: BoardColumn) -> String { "row:\(column.rawValue)" }
    /// A zero-height probe where the last row ends, under Done.
    static let rowsEndKey = "row:end"
    /// A frame that decides the pinned row heading (`pinned`).
    static func isRowFrame(_ key: String) -> Bool { key.hasPrefix("row:") }

    /// Which row heading pins over the board, from each row heading's
    /// viewport top in row order and where the rows end: the last heading
    /// scrolled above the top whose row still reaches into the viewport,
    /// pushed up by however far the next heading has climbed into it. `nil`
    /// when the reader is at the top, or past the last row.
    static func pinned(tops: [CGRect?], end: CGFloat?) -> (index: Int, offset: CGFloat)? {
        var pick: (index: Int, offset: CGFloat)?
        for (index, frame) in tops.enumerated() {
            guard let frame, frame.minY < -0.5 else { continue }
            let next = tops.dropFirst(index + 1).compactMap { $0?.minY }.first ?? end ?? .infinity
            guard next > 0 else { continue }
            pick = (index, min(0, next - frame.height))
        }
        return pick
    }
    /// One epic's heading in one row. An epic draws a heading in every row
    /// holding its cards, all under the same id, and its fold is shared; the
    /// anchor must be the copy that was pressed. Keyed by the bare epic id,
    /// the last copy to report (another row's) won, and the board jumped to
    /// it (13 Dec 2026).
    static func epicKey(_ epicId: String, row column: BoardColumn) -> String {
        "epic:\(column.rawValue):\(epicId)"
    }
    static func scrollId(_ key: String) -> String { "anchor:\(key)" }

    private(set) var frames: [String: CGRect] = [:]
    private var pending: (key: String, y: CGFloat, until: Date)?
    private(set) var landed = false
    private let now: () -> Date

    init(now: @escaping () -> Date = Date.init) { self.now = now }

    var isPending: Bool {
        guard let pending else { return false }
        return now() < pending.until
    }

    func arm(_ key: String, y: CGFloat) {
        pending = (key, y, now().addingTimeInterval(Self.settle))
        landed = false
    }

    /// Remember the frame; while `key` is the armed heading, the distance
    /// the board must scroll to put it back (positive scrolls down).
    func report(_ key: String, _ frame: CGRect) -> CGFloat? {
        frames[key] = frame
        guard let p = pending, p.key == key else { return nil }
        guard now() < p.until else { pending = nil; return nil }
        landed = true
        return frame.minY - p.y
    }
}

/// A heading's viewport frame, handed to `onFrame` as it appears and as it
/// moves, plus a stable id per heading.
/// Headings only — a handful per board, never a tile (the tiles' one
/// `GeometryReader` is the reveal's, for the reason given there).
struct AnchorProbe: ViewModifier {
    let key: String
    let space: String
    let onFrame: (String, CGRect) -> Void

    func body(content: Content) -> some View {
        content
            .background {
                GeometryReader { geo in
                    let frame = geo.frame(in: .named(space))
                    Color.clear
                        .onAppear { onFrame(key, frame) }
                        .onChange(of: frame) { _, now in onFrame(key, now) }
                }
            }
            .id(BoardScrollAnchor.scrollId(key))
    }
}
