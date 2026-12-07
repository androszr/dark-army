import Foundation
import XCTest

/// The panel's half of the fast tier (`docs/context-development.md`, *Tests*).
/// A class whose tests draw real AppKit/SwiftUI hierarchies offscreen — the
/// four slowest in the bundle — calls `skipIfFast()` first in its `setUp`.
/// With `DARK_ARMY_FAST_TESTS=1` they are skipped; without it (the default,
/// and what CI's plain `swift test` and the gates run) they run as always.
enum PanelTestTier {
    static let variable = "DARK_ARMY_FAST_TESTS"

    static var isFast: Bool {
        ProcessInfo.processInfo.environment[variable] == "1"
    }

    static func skipIfFast() throws {
        if isFast {
            throw XCTSkip("\(variable)=1: an offscreen-drawing class, skipped in the fast tier")
        }
    }
}
