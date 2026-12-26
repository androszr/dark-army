import Foundation

/// The jump to the newest message: its numbers, one rule for every chat
/// (`docs/phone-contract.md`, *The jump to the newest*). Foundation only,
/// written to be copied byte for byte to the Mac (Mac step 7).
enum ChatJump {
    static let glideSeconds = 0.25
    static let runwayScreens = 0.75

    /// Where the glide starts: `runwayScreens` above the end, or where the
    /// reader is when that is nearer. `end` itself with reduced motion.
    static func start(offset: Double, end: Double, viewport: Double, reduced: Bool) -> Double {
        if reduced { return end }
        return max(offset, end - runwayScreens * viewport)
    }

    /// The offset after `elapsed` seconds, easing out; exactly `end` from
    /// `glideSeconds` on.
    static func position(elapsed: Double, from: Double, end: Double) -> Double {
        if elapsed >= glideSeconds { return end }
        let left = 1 - max(0, elapsed) / glideSeconds
        return end - (end - from) * left * left * left
    }

    /// For the event: "near" up to three visible heights from the end, else
    /// "far".
    static func distance(offset: Double, end: Double, viewport: Double) -> String {
        end - offset <= 3 * viewport ? "near" : "far"
    }
}
