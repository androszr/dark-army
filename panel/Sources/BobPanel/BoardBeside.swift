import SwiftUI

/// **An agent beside the Board** (`docs/panel-window-contract.md`, *The
/// window's frame*). The wide pane's views stay one stack, mounted once;
/// only where each is placed changes, so an agent moving between beside the
/// Board and over it keeps its one terminal and the Board keeps its state.
struct BoardBeside: Layout {
    /// What a child is, when the two stand side by side.
    enum Slot: Equatable { case whole, board, agent, divider }

    struct Frames: Equatable {
        var board: CGRect
        var agent: CGRect
        var divider: CGRect
    }

    /// The agent stands beside the Board.
    let beside: Bool
    /// The agent's width as the divider was last left.
    let dragged: CGFloat

    static func frames(in bounds: CGRect, dragged: CGFloat) -> Frames {
        let agent = WindowLayout.agentWidth(dragged: dragged, content: bounds.width)
        let board = max(bounds.width - agent - 1, 0)
        return Frames(
            board: CGRect(x: bounds.minX, y: bounds.minY, width: board, height: bounds.height),
            agent: CGRect(x: bounds.minX + board + 1, y: bounds.minY,
                          width: agent, height: bounds.height),
            divider: CGRect(x: bounds.minX + board, y: bounds.minY,
                            width: 1, height: bounds.height))
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        proposal.replacingUnspecifiedDimensions()
    }

    /// No guide of its own: nothing outside lines up with a pane's insides.
    /// The default asks every child, and to answer the Board measured every
    /// row it holds, on every frame of a scroll (26 Dec 2026).
    func explicitAlignment(of guide: HorizontalAlignment, in bounds: CGRect,
                           proposal: ProposedViewSize, subviews: Subviews,
                           cache: inout ()) -> CGFloat? { nil }

    func explicitAlignment(of guide: VerticalAlignment, in bounds: CGRect,
                           proposal: ProposedViewSize, subviews: Subviews,
                           cache: inout ()) -> CGFloat? { nil }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize,
                       subviews: Subviews, cache: inout ()) {
        let parts = Self.frames(in: bounds, dragged: dragged)
        for view in subviews {
            let frame: CGRect
            switch beside ? view[BoardBesideSlot.self] : .whole {
            case .whole: frame = bounds
            case .board: frame = parts.board
            case .agent: frame = parts.agent
            case .divider: frame = parts.divider
            }
            view.place(at: CGPoint(x: frame.midX, y: frame.midY), anchor: .center,
                       proposal: ProposedViewSize(frame.size))
        }
    }
}

private struct BoardBesideSlot: LayoutValueKey {
    static let defaultValue: BoardBeside.Slot = .whole
}

extension View {
    func besideSlot(_ slot: BoardBeside.Slot) -> some View {
        layoutValue(key: BoardBesideSlot.self, value: slot)
    }
}

/// The wide pane's width, kept outside view state: a resize redraws nothing
/// until the two stop or start fitting.
final class BoardBesideMeasure {
    var width: CGFloat = 0
}

/// The draggable line between the Board and the agent beside it.
struct BoardBesideDivider: View {
    @Binding var width: CGFloat
    let measure: BoardBesideMeasure
    @State private var start: CGFloat?

    private func clamped(_ value: CGFloat) -> CGFloat {
        WindowLayout.agentWidth(dragged: value, content: measure.width)
    }

    private func settle(_ value: CGFloat) {
        width = clamped(value)
        PanelPlacement.saveAgentPaneWidth(width)
    }

    var body: some View {
        Rectangle()
            .fill(Theme.rule)
            .frame(width: 1)
            .frame(maxHeight: .infinity)
            .overlay {
                Color.clear
                    .frame(width: FleetRailLayout.grabWidth)
                    .contentShape(Rectangle())
                    .resizableHorizontally()
                    .gesture(drag)
                    .onTapGesture(count: 2) { settle(WindowLayout.agentBeside) }
            }
            .zIndex(1)
            .accessibilityElement()
            .accessibilityLabel("Agent width")
            .accessibilityValue("\(Int(clamped(width))) points")
            .accessibilityAdjustableAction { direction in
                switch direction {
                case .increment: settle(clamped(width) + 40)
                case .decrement: settle(clamped(width) - 40)
                @unknown default: break
                }
            }
    }

    private var drag: some Gesture {
        DragGesture(minimumDistance: 1, coordinateSpace: .global)
            .onChanged { value in
                let origin = start ?? clamped(width)
                if start == nil { start = origin }
                width = clamped(origin - value.translation.width)
            }
            .onEnded { _ in
                start = nil
                settle(width)
            }
    }
}
