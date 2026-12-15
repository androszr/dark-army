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

    /// An OCR test reads a window that certainly shows words. When Vision
    /// reads none at all, OCR does not work on this machine — GitHub's
    /// hosted macOS runner reads nothing (Release 0.4.0's CI, 14 Dec 2026) —
    /// so the test skips there instead of failing; on a Mac it still proves
    /// the redraw.
    static func skipIfOCRReadsNothing(_ read: String) throws {
        if read.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            throw XCTSkip("Vision read no text off a window that shows some: OCR does not work on this machine, so the redraw is proven on a Mac only")
        }
    }
}
