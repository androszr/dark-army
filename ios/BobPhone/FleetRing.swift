import SwiftUI

// The Map's one ring: every face wears it. Its colour says what the agent is
// doing (working, waiting on you, failing, asleep), its fill says how much of
// the agent's context is used, and `FleetRingLegend` names both. It is still:
// no animation, no clock, and none of the usage dial's two marks (the white
// time tick and the figure in the middle), so the two ring families are never
// mistaken for each other. `docs/fleet-map-contract.md`, *Rings*.
//
// Byte-copied to `ios/BobPhone/FleetRing.swift` and pinned equal by
// `host/tests/test_phone_fleet_map.py`; only `Theme` tokens both clients have.

struct FleetRing: View {
    let state: FleetRingState
    let fill: Double
    let size: CGFloat
    var width: CGFloat = FleetRing.lineWidth
    var badge = true

    /// `UsageDialRings.innerWidth`'s weight.
    static let lineWidth: CGFloat = 3

    /// The only place a Map ring's colour is chosen.
    static func colour(_ state: FleetRingState) -> Color {
        switch state {
        case .working: return Theme.accent
        case .waiting: return Theme.attention
        case .failing: return Theme.danger
        case .asleep: return Theme.subtle
        }
    }

    var body: some View {
        ZStack {
            if state == .asleep {
                Circle()
                    .stroke(Self.colour(.asleep),
                            style: StrokeStyle(lineWidth: width, dash: [3, 2]))
            } else {
                Circle()
                    .stroke(Theme.hair.opacity(0.45), lineWidth: width)
                Circle()
                    .trim(from: 0, to: max(0.015, min(1, fill)))
                    .stroke(Self.colour(state),
                            style: StrokeStyle(lineWidth: width, lineCap: .round))
                    .rotationEffect(.degrees(-90))
            }
        }
        .frame(width: size, height: size)
        .overlay(alignment: .topTrailing) {
            // A failing ring also carries a form, so colour is never alone.
            if state == .failing && badge {
                Text(FleetMap.symbol(for: .failed))
                    .font(Theme.mono(8, weight: .bold))
                    .foregroundStyle(Theme.danger)
                    .offset(x: 4, y: -4)
            }
        }
        .accessibilityHidden(true)
    }
}

/// The key above the Map: the four ring colours, then what the fill means.
struct FleetRingLegend: View {
    var font: CGFloat

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 6) {
                ForEach(FleetMap.legendStates, id: \.self) { state in
                    HStack(spacing: 3) {
                        FleetRing(state: state, fill: 1, size: 9, width: 2, badge: false)
                        Text(FleetMap.ringWord(state))
                            .font(Theme.mono(font))
                            .foregroundStyle(Theme.dim)
                    }
                }
            }
            Text(FleetMap.legendFill + " · dots = helpers")
                .font(Theme.mono(font))
                .foregroundStyle(Theme.subtle)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }
}
