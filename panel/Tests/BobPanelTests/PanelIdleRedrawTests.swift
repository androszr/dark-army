import AppKit
import Combine
import SwiftUI
import XCTest
@testable import BobPanel

/// An idle panel settles. `PanelView` re-syncs its Escape rungs on every
/// pass, some passes come from `.onReceive` subscriptions that replay their
/// current value, and the rungs live on `KeyRouter`, which the panel
/// observes. If a rung announced an unchanged value, the panel would redraw
/// itself forever (measured at ~13,000 announcements a second before the
/// fix, 5 Dec 2026). This hosts the real window and counts.
final class PanelIdleRedrawTests: XCTestCase {
    @MainActor
    func testAnIdlePanelStopsAnnouncingKeyFlags() {
        _ = NSApplication.shared
        let client = DaemonClient()
        let keys = KeyRouter()
        let board = BoardState()
        var count = 0
        let bag = keys.objectWillChange.sink { count += 1 }
        let host = NSHostingView(rootView: PanelView(client: client, keys: keys, board: board))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 800),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFront(nil)
        // The warm-up: until the announcements hold still (at most 3 s), not
        // a fixed second. A panel that never settles stays in the 1.5 s
        // window below and fails there.
        PumpWait.quiet(timeout: 3, hold: 0.15) { count }
        let settled = count
        RunLoop.main.run(until: Date().addingTimeInterval(1.5))
        window.close()
        _ = bag
        XCTAssertLessThan(settled, 200, "the first second of an idle panel")
        XCTAssertLessThanOrEqual(count - settled, 2, "an idle panel kept redrawing")
    }

    @MainActor
    func testARungAnnouncesOnlyARealChange() {
        let keys = KeyRouter()
        var count = 0
        let bag = keys.objectWillChange.sink { count += 1 }
        keys.historyOpen = false
        keys.reportsOpen = false
        XCTAssertEqual(count, 0)
        keys.historyOpen = true
        XCTAssertEqual(count, 1)
        keys.historyOpen = true
        XCTAssertEqual(count, 1)
        _ = bag
    }
}

/// Typing in the Agents filter reaches the panel at once — the hook that
/// drops a selection the filter hid — and not only after the 250 ms pause
/// the window's own redraw waits for.
final class AgentFilterImmediateTests: XCTestCase {
    @MainActor
    func testTheRailHearsEachKeystrokeBeforeTheWindowSettles() {
        _ = NSApplication.shared
        let filter = AgentFilterState()
        var heard: [String] = []
        let rail = AgentFilterRail(filter: filter, onText: { heard.append($0) }) {
            Text("rail")
        }
        let host = NSHostingView(rootView: rail)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 300, height: 200),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFront(nil)
        RunLoop.main.run(until: Date().addingTimeInterval(0.05))
        filter.text = "aud"
        RunLoop.main.run(until: Date().addingTimeInterval(0.05))
        XCTAssertEqual(heard, ["aud"], "the rail heard the keystroke at once")
        XCTAssertEqual(filter.settled.value, "", "the window's settle is still waiting")
        // The 250 ms settle's result, not a padded guess at it.
        XCTAssertTrue(PumpWait.until(timeout: 3) { filter.settled.value == "aud" },
                      "the filter never settled")
        XCTAssertEqual(filter.settled.value, "aud")
        window.close()
    }
}
