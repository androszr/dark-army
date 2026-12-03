import Foundation
#if canImport(UIKit)
import UIKit
#endif

/// The phone's one place for feedback taps. Every call is main-actor and
/// cheap; the generators are made per call, which UIKit handles and which
/// keeps nothing alive between presses.
///
/// Where the taps come from — central places, never a screen of their own:
/// `Arm.arm` (light), `Arm.confirm` returning true (medium),
/// `ReceiptLedger.accept` (success) and `ReceiptLedger.refuse` (error), and
/// the live poll when the Needs you count rises (warning). The Board's one
/// `.sensoryFeedback(.selection, …)` stays the only SwiftUI one there.
@MainActor
enum Haptics {
    // `canImport(UIKit)`: the host suite compiles `Arm.swift` and
    // `Receipts.swift` alone with `swiftc` on macOS, where there is no
    // UIKit and a tap is nothing. The phone target always has it.
    #if canImport(UIKit)
    static func light() {
        UIImpactFeedbackGenerator(style: .light).impactOccurred()
    }

    static func medium() {
        UIImpactFeedbackGenerator(style: .medium).impactOccurred()
    }

    static func success() {
        UINotificationFeedbackGenerator().notificationOccurred(.success)
    }

    static func error() {
        UINotificationFeedbackGenerator().notificationOccurred(.error)
    }

    static func warning() {
        UINotificationFeedbackGenerator().notificationOccurred(.warning)
    }
    #else
    static func light() {}
    static func medium() {}
    static func success() {}
    static func error() {}
    static func warning() {}
    #endif
}

/// When a new Needs you arrival earns a tap: only on a **rise** from a count
/// the app has already seen live. The first live reading is a baseline and
/// gives nothing, so opening the app onto a full list is silent.
enum NeedsYouHaptic {
    static func rises(previous: Int?, current: Int) -> Bool {
        guard let previous else { return false }
        return current > previous
    }
}
