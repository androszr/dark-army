import SwiftUI

/// The one number the microphone's loudness goes through, 0 (silence) to 1.
/// Only `TalkLevelBars` observes it, so a report redraws the bars and nothing
/// else.
@MainActor
final class TalkLevel: ObservableObject {
    static let shared = TalkLevel()

    @Published private(set) var value: Double = 0

    func set(_ level: Double) {
        let clamped = level.isFinite ? min(1, max(0, level)) : 0
        if clamped != value { value = clamped }
    }
}

/// Five bars that move with the voice. At silence they rest at their least
/// height; with Reduce Motion they stand still at middle height. A picture of
/// the sound, so they are hidden from spoken descriptions.
struct TalkLevelBars: View {
    @ObservedObject var level: TalkLevel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    static let least: CGFloat = 4
    static let most: CGFloat = 18
    static let weights: [Double] = [0.45, 0.75, 1, 0.7, 0.5]

    init(level: TalkLevel = .shared) {
        self.level = level
    }

    static func heights(level: Double, reduceMotion: Bool) -> [CGFloat] {
        if reduceMotion {
            return weights.map { _ in (least + most) / 2 }
        }
        let loud = level.isFinite ? min(1, max(0, level)) : 0
        return weights.map { least + (most - least) * CGFloat(loud * $0) }
    }

    var body: some View {
        HStack(alignment: .center, spacing: 2) {
            ForEach(Array(Self.heights(level: level.value, reduceMotion: reduceMotion)
                            .enumerated()), id: \.offset) { _, height in
                Capsule().fill(Look.accent).frame(width: 2.5, height: height)
            }
        }
        .frame(height: Self.most)
        .accessibilityHidden(true)
    }
}
