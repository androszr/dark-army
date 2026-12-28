import AppKit
import SwiftUI

/// The Chief Agent column's width. The divider between the content and the
/// column is dragged between `min` and `max`; a double click puts it back to
/// `standard`. ⌥⌘0 and the toolbar's button open and close it
/// (`ChiefColumnState`).
///
/// The width is **panel-local** and lives in `panel-position.json`
/// (`PanelPlacement.fleetRailWidth`): absent, garbage or out-of-range reads
/// as the default, a width an older build saved between `max` and `oldMax`
/// reads as `max`, and writes merge.
enum FleetRailLayout {
    static let min: CGFloat = WindowLayout.columnMin
    static let max: CGFloat = WindowLayout.columnMax
    static let standard: CGFloat = WindowLayout.column
    /// The widest an earlier build saved.
    static let oldMax: CGFloat = 640

    /// The width a drag or a stored value lands on: inside the bounds,
    /// whole points.
    static func clamped(_ width: CGFloat) -> CGFloat {
        Swift.min(Swift.max(width.rounded(), min), max)
    }

    /// The width after a drag. The rail is on the right, so dragging the
    /// divider left (a negative translation) widens it.
    static func dragged(from start: CGFloat, by translation: CGFloat) -> CGFloat {
        clamped(start - translation)
    }

    /// The width the panel opens with: the stored one, or the standard.
    static func stored() -> CGFloat {
        PanelPlacement.fleetRailWidth() ?? standard
    }

    /// The divider's grab area, wider than the 1pt line it draws.
    static let grabWidth: CGFloat = 7

    /// The toolbar button's hover and spoken words.
    static func tooltip(hidden: Bool, at place: WindowPlace) -> String {
        (hidden ? "Show " : "Hide ")
            + (AgentSide(place)?.title ?? "the Chief Agent column") + " — ⌥⌘0"
    }
}

/// The hairline between the content and the Chief Agent column, and the
/// handle that resizes it: a 1pt line with a wider invisible grab area, the
/// left-right resize cursor over it, a drag that moves the width live and
/// saves it once on release, and a double click back to the standard width.
struct FleetRailDivider: View {
    @Binding var width: CGFloat
    let commit: (CGFloat) -> Void
    /// What stands right of it (`AgentSide.title(at:)`).
    let holds: String
    @State private var start: CGFloat?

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
                    .onTapGesture(count: 2) {
                        width = FleetRailLayout.standard
                        commit(width)
                    }
            }
            .zIndex(1)
            .accessibilityElement()
            .accessibilityLabel("\(holds) width")
            .accessibilityValue("\(Int(width)) points")
            .accessibilityAdjustableAction { direction in
                switch direction {
                case .increment: width = FleetRailLayout.clamped(width + 40)
                case .decrement: width = FleetRailLayout.clamped(width - 40)
                @unknown default: break
                }
                commit(width)
            }
    }

    private var drag: some Gesture {
        DragGesture(minimumDistance: 1, coordinateSpace: .global)
            .onChanged { value in
                let origin = start ?? width
                if start == nil { start = origin }
                width = FleetRailLayout.dragged(from: origin, by: value.translation.width)
            }
            .onEnded { _ in
                start = nil
                commit(width)
            }
    }
}

private struct FleetRailWidthKey: EnvironmentKey {
    static let defaultValue: CGFloat = FleetRailLayout.standard
}

extension EnvironmentValues {
    /// The fleet rail's drawn width, for what is sized off it (the map).
    var fleetRailWidth: CGFloat {
        get { self[FleetRailWidthKey.self] }
        set { self[FleetRailWidthKey.self] = newValue }
    }
}
