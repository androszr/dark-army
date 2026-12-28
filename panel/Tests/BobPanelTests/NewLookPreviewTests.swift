import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The New look window opens and draws its page on that page's own ground; no
/// part of the page is empty, or wider than the smallest window.
@MainActor
final class NewLookPreviewTests: XCTestCase {
    func testThePreviewOpensDrawsItsPageAndEveryPartFits() throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let controller = NewLookWindowController(client: DaemonClient())
        controller.present()
        defer { controller.forceClose() }
        let window = try XCTUnwrap(controller.window, "the window opens")
        XCTAssertTrue(window.isVisible, "the window opens")
        controller.state.dark = false
        controller.state.options.solidBars = true
        PumpWait.turn(0.001)
        let picture = try drawn(try XCTUnwrap(window.contentView))
        // The left margin holds nothing, from the top to the foot.
        XCTAssertEqual(count(Look.canvas, in: picture, x: 4...4), (picture.pixelsHigh + 2) / 3,
                       "the page stands on the light set's ground")
        // Some of the first part's words and controls, and its solid bar.
        let own = 100...(picture.pixelsHigh - 1)
        let all = (own.count + 2) / 3 * ((picture.pixelsWide + 2) / 3)
        XCTAssertGreaterThan(all - count(Look.canvas, in: picture, y: own), 120)
        XCTAssertGreaterThan(count(Look.bar, in: picture, y: own), 120,
                             "a solid bar is the light set's bar colour")

        let least = NewLookWindowMetrics.minWidth
        for part in NewLookState.Part.allCases {
            let state = NewLookState()
            state.part = part
            let size = NSHostingController(rootView: NewLookView(
                state: state, scrolls: false, setAlwaysDark: { _ in }))
                .sizeThatFits(in: NSSize(width: least, height: 20_000))
            XCTAssertLessThanOrEqual(size.width, least, "\(part)")
            // The words and the segments above every part take half of this.
            XCTAssertGreaterThan(size.height, 200, "\(part) has something on it")
        }
    }

    /// The page, one pixel for each point, in sRGB.
    private func drawn(_ page: NSView) throws -> NSBitmapImageRep {
        page.layoutSubtreeIfNeeded()
        let wide = Int(page.bounds.width), tall = Int(page.bounds.height)
        let rep = try XCTUnwrap(NSBitmapImageRep(
            bitmapDataPlanes: nil, pixelsWide: wide, pixelsHigh: tall, bitsPerSample: 8,
            samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
            colorSpaceName: .calibratedRGB, bytesPerRow: wide * 4,
            bitsPerPixel: 32)?.retagging(with: .sRGB))
        page.cacheDisplay(in: page.bounds, to: rep)
        return rep
    }

    /// How many of every third pixel each way are the light `colour`, within
    /// three levels a channel. Increase Contrast has a set of its own.
    private func count(_ colour: LookColor, in picture: NSBitmapImageRep,
                       x: ClosedRange<Int>? = nil, y: ClosedRange<Int>? = nil) -> Int {
        let more = NSWorkspace.shared.accessibilityDisplayShouldIncreaseContrast
        let hex = Int((more ? colour.lightContrast : colour.light).hex)
        let want = [(hex >> 16) & 0xFF, (hex >> 8) & 0xFF, hex & 0xFF]
        guard let bytes = picture.bitmapData else { return 0 }
        let columns = x ?? 0...(picture.pixelsWide - 1)
        let rows = y ?? 0...(picture.pixelsHigh - 1)
        var count = 0
        for row in stride(from: rows.lowerBound, through: rows.upperBound, by: 3) {
            for column in stride(from: columns.lowerBound, through: columns.upperBound, by: 3) {
                let at = row * picture.bytesPerRow + column * 4
                if abs(Int(bytes[at]) - want[0]) <= 3, abs(Int(bytes[at + 1]) - want[1]) <= 3,
                   abs(Int(bytes[at + 2]) - want[2]) <= 3 { count += 1 }
            }
        }
        return count
    }
}
