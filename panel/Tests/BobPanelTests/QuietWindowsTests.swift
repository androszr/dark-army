import AppKit
import QuietWindows
import XCTest

/// The suite's own manners: a window a test opens is real, keeps the level
/// and frame it was given, and never stands on the person's screen.
@MainActor
final class QuietWindowsTests: XCTestCase {
    func testATestWindowStandsUnderTheDesktopPicture() throws {
        guard quiet_windows_on() == 1 else { throw XCTSkip("the windows are shown on request") }
        _ = NSApplication.shared
        let frame = NSRect(x: 40, y: 40, width: 120, height: 80)
        let window = NSWindow(contentRect: frame, styleMask: [.borderless],
                              backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        defer { window.close() }
        window.makeKeyAndOrderFront(nil)
        XCTAssertTrue(window.isVisible)
        XCTAssertEqual(window.level, .normal)
        XCTAssertEqual(window.frame, frame)
        let desktop = Int(CGWindowLevelForKey(.desktopWindow))
        func layer() -> Int? {
            let rows = CGWindowListCopyWindowInfo([.optionIncludingWindow],
                                                  CGWindowID(window.windowNumber)) as? [[String: Any]]
            return rows?.first?[kCGWindowLayer as String] as? Int
        }
        guard PumpWait.until(timeout: 3, { layer() != nil }) else {
            throw XCTSkip("no window server session")
        }
        XCTAssertTrue(PumpWait.until { (layer() ?? 0) < desktop })
        window.level = .floating
        XCTAssertTrue(PumpWait.until { (layer() ?? 0) < desktop })
    }
}
