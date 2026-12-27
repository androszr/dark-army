import AppKit
import SwiftUI

// The board's columns: what holds them side by side, one column's ground, its
// heading, the strip it folds to, the choice of one stage in a narrow window
// and the line under the columns (`docs/panel-window-contract.md`, *The board
// shows columns or one stage*). What stands in a column is `BoardView`'s.

/// The columns side by side, as wide as the room: `BoardColumnsRule.widths`
/// is the only thing that sizes one, never a card in it.
struct BoardColumnsLayout: Layout {
    let columns: [String]
    let strips: Set<String>

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        proposal.replacingUnspecifiedDimensions(
            by: CGSize(width: BoardColumnsRule.stageBelow, height: 400))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize,
                       subviews: Subviews, cache: inout ()) {
        let widths = BoardColumnsRule.widths(columns: columns, strips: strips,
                                             room: bounds.width)
        var x = bounds.minX
        for (view, width) in zip(subviews, widths) {
            view.place(at: CGPoint(x: x, y: bounds.minY), anchor: .topLeading,
                       proposal: ProposedViewSize(width: width, height: bounds.height))
            x += width + BoardColumnsRule.gap
        }
    }
}

/// One column's name, its number, how many in it wait for the person, and
/// what stands at the right edge. A press folds it.
struct BoardColumnHeading<Controls: View>: View {
    let title: String
    /// The cards under it, or "…" while the number is not known.
    let count: String
    let waiting: Int
    let fold: () -> Void
    @ViewBuilder let controls: Controls

    var body: some View {
        HStack(spacing: 6) {
            Text(title)
                .lookFont(.body, .semibold)
                .foregroundStyle(Look.text)
            Text(count)
                .lookFont(.body)
                .monospacedDigit()
                .foregroundStyle(Look.muted)
            if waiting > 0 { LookWaitingCount(count: waiting) }
            Spacer(minLength: 4)
            controls
        }
        .padding(.leading, 12)
        .padding(.trailing, 8)
        .frame(minHeight: 40)
        .contentShape(Rectangle())
        .onTapGesture(perform: fold)
        .clickable()
        .accessibilityElement(children: .contain)
        .accessibilityLabel(BoardColumnWords.spoken(title, count, waiting: waiting,
                                                    folded: false))
        .accessibilityHint("Hides the cards")
        .accessibilityAddTraits([.isHeader, .isButton])
        .accessibilityAction { fold() }
    }
}

enum BoardColumnWords {
    /// "In progress, 5 cards, 1 waiting for you, open".
    static func spoken(_ title: String, _ count: String, waiting: Int,
                       folded: Bool) -> String {
        "\(title), \(count) cards, "
            + (waiting > 0 ? "\(waiting) waiting for you, " : "")
            + (folded ? "folded" : "open")
    }
}

/// A folded column: its name, number and coral number turned on their side.
/// A press opens it, and so does a card held over it for half a second.
struct BoardColumnStrip: View {
    let title: String
    let count: String
    let waiting: Int
    /// A dragged card is over it.
    let lit: Bool
    let open: () -> Void

    static let holdBeforeOpening: Duration = .milliseconds(500)

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        Button(action: open) {
            VStack(spacing: 10) {
                Image(systemName: "chevron.right")
                    .lookFont(.fine, .bold)
                    .foregroundStyle(Look.muted)
                if waiting > 0 { LookWaitingCount(count: waiting, hand: false) }
                BoardTurned {
                    HStack(spacing: 8) {
                        Text(title)
                            .lookFont(.body, .semibold)
                            .foregroundStyle(lit ? Look.accent : Look.text)
                        Text(count)
                            .lookFont(.body)
                            .monospacedDigit()
                            .foregroundStyle(Look.muted)
                    }
                    .fixedSize()
                    .rotationEffect(.degrees(90))
                }
                Spacer(minLength: 0)
            }
            .padding(.vertical, 14)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .background { shape.fill(lit ? Look.accentSoft : Look.raised) }
            .overlay {
                if lit { shape.strokeBorder(Look.accent, lineWidth: 2) }
            }
        }
        .buttonStyle(LookBareStyle(shape: shape))
        .accessibilityLabel(BoardColumnWords.spoken(title, count, waiting: waiting,
                                                    folded: true))
        .accessibilityHint("Shows the cards")
        .task(id: lit) {
            guard lit else { return }
            try? await Task.sleep(for: Self.holdBeforeOpening)
            guard !Task.isCancelled else { return }
            open()
        }
    }
}

/// The room a child takes once it is turned a quarter: its height across, its
/// width down.
private struct BoardTurned: Layout {
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        let size = subviews.first?.sizeThatFits(.unspecified) ?? .zero
        return CGSize(width: size.height, height: size.width)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize,
                       subviews: Subviews, cache: inout ()) {
        subviews.first?.place(at: CGPoint(x: bounds.midX, y: bounds.midY),
                              anchor: .center, proposal: .unspecified)
    }
}

/// What letting go here does, over the top of a column while a card from
/// elsewhere is held above it.
struct BoardDropWords: View {
    let words: String

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        Text(words)
            .lookFont(.body, .semibold)
            .foregroundStyle(Look.accent)
            .multilineTextAlignment(.center)
            .padding(8)
            .frame(maxWidth: .infinity, minHeight: 52)
            .background { shape.fill(Look.accentSoft) }
            .background { shape.fill(Look.card) }
            .overlay {
                shape.strokeBorder(Look.accent, style: StrokeStyle(lineWidth: 1.5, dash: [5, 4]))
            }
            .padding(.horizontal, 8)
            .allowsHitTesting(false)
    }
}

/// The five stages as one row of choices; where the row does not fit, one
/// button that names the chosen stage and lists the five.
struct BoardStageChoice: View {
    struct Stage: Equatable {
        var column: BoardColumn
        var count: String
        var waiting: Int
        var words: String { "\(column.title) \(count)" }
    }

    let stages: [Stage]
    let chosen: BoardColumn
    let choose: (BoardColumn) -> Void
    /// Each choice as it stands on the board: a card can be let go on it.
    var over: ((BoardColumn, AnyView) -> AnyView)? = nil

    var body: some View {
        ViewThatFits(in: .horizontal) {
            LookSegments(
                items: stages.map { ($0.column.rawValue, $0.words) },
                choice: Binding(
                    get: { chosen.rawValue },
                    set: { if let column = BoardColumn(rawValue: $0) { choose(column) } }),
                waiting: Dictionary(uniqueKeysWithValues:
                    stages.map { ($0.column.rawValue, $0.waiting) }),
                wrap: over.map { over in
                    { id, face in BoardColumn(rawValue: id).map { over($0, face) } ?? face }
                })
            Menu {
                ForEach(stages, id: \.column) { stage in
                    Toggle(isOn: Binding(get: { stage.column == chosen },
                                         set: { _ in choose(stage.column) })) {
                        Text(stage.waiting > 0
                             ? "\(stage.words), \(stage.waiting) waiting for you" : stage.words)
                    }
                }
            } label: {
                HStack(spacing: 6) {
                    Text(stages.first { $0.column == chosen }?.words ?? chosen.title)
                        .lookFont(.body, .semibold)
                    Image(systemName: "chevron.down").lookFont(.fine, .bold)
                }
                .foregroundStyle(Look.text)
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
            .clickable()
            .accessibilityLabel("Stage")
        }
    }
}

/// The line under the columns that opens what is merged and not sent out, and
/// what is live, at the board's full width.
struct BoardShipLine: View {
    let words: String
    let open: Bool
    let press: () -> Void

    /// Its words, or nil where there is nothing to open: how many wait to go
    /// out, else what is live, else what went out lately.
    static func words(deploy: DeployGroup, live: Int) -> String? {
        let waiting = deploy.available ? DeployRules.count(deploy) : 0
        if waiting > 0 { return "Merged, not sent out \u{00B7} \(waiting)" }
        if live > 0 { return "\(LiveRules.title) \u{00B7} \(live)" }
        let sent = deploy.available ? deploy.releases.count : 0
        return sent > 0 ? "Sent out \u{00B7} \(sent)" : nil
    }

    var body: some View {
        Button(action: press) {
            HStack(spacing: 6) {
                Image(systemName: open ? "chevron.down" : "chevron.right")
                    .lookFont(.fine, .bold)
                Text(words)
                    .lookFont(.detail, .semibold)
                    .monospacedDigit()
                Spacer(minLength: 0)
            }
            .foregroundStyle(Look.muted)
            .padding(.horizontal, 12)
            .frame(maxWidth: .infinity, minHeight: Look.Size.control, alignment: .leading)
        }
        .buttonStyle(LookBareStyle(shape: RoundedRectangle(
            cornerRadius: Look.Radius.field, style: .continuous)))
        .accessibilityLabel(words)
        .accessibilityValue(open ? "shown" : "hidden")
    }
}

/// Where one scroll of the board is and what it is held to. A reference,
/// never observed: a frame reported on every scroll step redraws nothing.
@MainActor
final class BoardScrolls {
    @MainActor
    final class Place {
        weak var scroller: NSScrollView?
        let anchor = BoardScrollAnchor()
        var foot: BoardFoot?

        func toStart() {
            if let foot { foot.toFoot(); return }
            guard let scroller else { return }
            let clip = scroller.contentView
            clip.setBoundsOrigin(NSPoint(x: clip.bounds.origin.x, y: 0))
            scroller.reflectScrolledClipView(clip)
        }
    }

    private(set) var places: [String: Place] = [:]
    /// A revealed card laid out before its scroll was there.
    var landed: (id: String, frame: CGRect)?
    /// The board's width as last laid out, read when its shape is worked out.
    var width: Double = 0

    func at(_ key: String) -> Place {
        if let place = places[key] { return place }
        let place = Place()
        places[key] = place
        return place
    }
}

/// Keeps a list by its foot: it opens at the bottom, where the next card
/// stands, and a card that joins above moves nothing under the reader. One
/// that fits is left at the top, under its heading.
@MainActor
final class BoardFoot {
    private weak var scroller: NSScrollView?
    private var below: CGFloat = 0
    private var size = CGSize.zero
    private var watches: [NSObjectProtocol] = []

    init(_ scroller: NSScrollView) {
        self.scroller = scroller
        scroller.contentView.postsBoundsChangedNotifications = true
        scroller.documentView?.postsFrameChangedNotifications = true
        let center = NotificationCenter.default
        for (name, object) in [(NSView.boundsDidChangeNotification, scroller.contentView),
                               (NSView.frameDidChangeNotification, scroller.documentView)]
                as [(NSNotification.Name, NSView?)] {
            guard let object else { continue }
            watches.append(center.addObserver(forName: name, object: object, queue: nil) {
                [weak self] _ in MainActor.assumeIsolated { self?.check() }
            })
        }
        check()
    }

    deinit { watches.forEach { NotificationCenter.default.removeObserver($0) } }

    func toFoot() {
        below = 0
        restore()
    }

    /// The same list in the same room moved: the reader scrolled. A list or a
    /// room that changed goes back to the same distance from the foot.
    private func check() {
        guard let scroller, let document = scroller.documentView else { return }
        let clip = scroller.contentView.bounds
        let now = CGSize(width: clip.height, height: document.frame.height)
        if now == size {
            below = max(0, document.frame.height - clip.maxY)
        } else {
            size = now
            restore()
        }
    }

    private func restore() {
        guard let scroller, let document = scroller.documentView else { return }
        let clip = scroller.contentView
        let y = max(0, document.frame.height - clip.bounds.height - below)
        guard abs(y - clip.bounds.origin.y) > 0.5 else { return }
        clip.setBoundsOrigin(NSPoint(x: clip.bounds.origin.x, y: y))
        scroller.reflectScrolledClipView(clip)
    }
}

/// Whether a menu is open anywhere in the app: a card's list hangs from the
/// place it was opened at, so the cards under it hold still.
@MainActor
final class BoardMenuWatch {
    static let shared = BoardMenuWatch()
    private(set) var open = false

    private init() {
        let center = NotificationCenter.default
        for (name, now) in [(NSMenu.didBeginTrackingNotification, true),
                            (NSMenu.didEndTrackingNotification, false)] {
            center.addObserver(forName: name, object: nil, queue: nil) { [weak self] _ in
                MainActor.assumeIsolated { self?.open = now }
            }
        }
    }
}

/// The board over its Ship line: what the line opens takes at most half the
/// height, the board the rest.
struct BoardShipLayout: Layout {
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        proposal.replacingUnspecifiedDimensions(by: CGSize(width: 600, height: 400))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize,
                       subviews: Subviews, cache: inout ()) {
        guard subviews.count == 2 else { return }
        let ideal = subviews[1].sizeThatFits(
            ProposedViewSize(width: bounds.width, height: nil)).height
        let foot = min(ideal, bounds.height / 2)
        subviews[0].place(at: bounds.origin, anchor: .topLeading,
                          proposal: ProposedViewSize(width: bounds.width,
                                                     height: bounds.height - foot))
        subviews[1].place(at: CGPoint(x: bounds.minX, y: bounds.maxY - foot),
                          anchor: .topLeading,
                          proposal: ProposedViewSize(width: bounds.width, height: foot))
    }
}
