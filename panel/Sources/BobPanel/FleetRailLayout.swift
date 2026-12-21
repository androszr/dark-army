import AppKit
import SwiftUI

/// The fleet rail's width and whether it is drawn at all (UI audit B4,
/// 6 Dec 2026). The divider between the wide pane and the rail is dragged
/// between `min` and `max`; a double click puts it back to `standard`, the
/// 520pt `PanelMetrics.width` the rail was fixed at before. ⌥⌘0 and the
/// brand bar's rail button hide it, and the wide pane takes the room.
///
/// Both facts are **panel-local** and live in `panel-position.json` beside
/// the frames and the board's folds (`PanelPlacement.fleetRailWidth`,
/// `fleetRailHidden`): new keys, a default on read — an absent, garbage or
/// out-of-range value reads as the default — and merge writes, so an older
/// build keeps its own keys and ignores these.
enum FleetRailLayout {
    static let min: CGFloat = 360
    static let max: CGFloat = 640
    /// The Chief column's default width (400pt; it was the 520pt rail).
    static let standard: CGFloat = 400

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

    /// The brand bar button's hover and spoken words.
    static func tooltip(hidden: Bool) -> String {
        (hidden ? "Show the fleet rail" : "Hide the fleet rail") + " — ⌥⌘0"
    }
}

/// The hairline between the wide pane and the fleet rail, and the handle
/// that resizes the rail: a 1pt line with a wider invisible grab area, the
/// left-right resize cursor over it, a drag that moves the width live and
/// saves it once on release, and a double click back to the standard width.
struct FleetRailDivider: View {
    @Binding var width: CGFloat
    let commit: (CGFloat) -> Void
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
            .accessibilityLabel("Fleet rail width")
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
