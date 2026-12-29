import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The New look window opens; every part of its page is drawn on the page's own
/// ground in dark and in light, and none is wider than the smallest window.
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
        XCTAssertEqual(NewLookState.Part.allCases.map(\.title),
                       ["Toolbar", "Buttons", "Question", "Messages", "Undo", "Look"])
        let page = try XCTUnwrap(window.contentView)
        let state = controller.state
        state.options.solidBars = true
        let least = NewLookWindowMetrics.minWidth
        for part in NewLookState.Part.allCases {
            let alone = NewLookState()
            alone.part = part
            let size = NSHostingController(rootView: NewLookView(
                state: alone, scrolls: false, setAlwaysDark: { _ in }))
                .sizeThatFits(in: NSSize(width: least, height: 20_000))
            XCTAssertLessThanOrEqual(size.width, least, "\(part)")
            XCTAssertGreaterThan(size.height, 200, "\(part) has something on it")
            guard size.height > 200 else { continue }
            state.part = part
            for dark in [true, false] {
                state.dark = dark
                PumpWait.turn(0.001)
                let picture = try drawn(page)
                let said = "\(part), dark \(dark)"
                // The left margin holds nothing, from the top to the foot.
                XCTAssertEqual(count(Look.canvas, dark, in: picture, x: 4...4),
                               (picture.pixelsHigh + 2) / 3, "\(said): that set's ground")
                // From under the words and the segments to the part's own foot.
                let own = 100...min(picture.pixelsHigh - 1, Int(size.height))
                let all = (own.count + 2) / 3 * ((picture.pixelsWide + 2) / 3)
                let bare = count(Look.canvas, dark, in: picture, y: own)
                XCTAssertGreaterThan(all - bare, 120, "\(said): something is drawn")
                XCTAssertGreaterThan(bare * 100, all * ground(part), "\(said): it stands on the ground")
                if part == .toolbar {
                    XCTAssertGreaterThan(count(Look.bar, dark, in: picture, y: own), 120,
                                         "\(said): a solid bar is the set's bar colour")
                }
            }
        }
    }

    /// The least of a part, in a hundred, that is bare ground: a little under
    /// what each part shows today (52, 87, 47, 34, 83 and 83).
    private func ground(_ part: NewLookState.Part) -> Int {
        switch part {
        case .toolbar: return 45
        case .buttons: return 80
        case .question: return 40
        case .messages: return 28
        case .undo, .look: return 76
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

    /// How many of every third pixel each way are `colour`, within three
    /// levels a channel. Increase Contrast has two sets of its own.
    private func count(_ colour: LookColor, _ dark: Bool, in picture: NSBitmapImageRep,
                       x: ClosedRange<Int>? = nil, y: ClosedRange<Int>? = nil) -> Int {
        let more = NSWorkspace.shared.accessibilityDisplayShouldIncreaseContrast
        let hex = Int((more ? (dark ? colour.darkContrast : colour.lightContrast)
                            : (dark ? colour.dark : colour.light)).hex)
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
