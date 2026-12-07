import AppKit
import Foundation

/// The suite's one run-loop wait: wait for the thing, not for the clock.
///
/// Three rules, stated once:
///
/// 1. **A quiet wait is for a negative check.** `quiet` returns once the probe
///    has held still for `hold`; that proves "nothing more happened", but it
///    can hold still at the *old* state before a deliberate change lands
///    (`BoardCollapseLayoutTests` learned this under load). Anything that
///    follows a deliberate change waits with `until`, on a predicate naming the
///    new state, before (or instead of) a quiet wait.
/// 2. **A negative check is only as long as its quiet window.** A redraw behind
///    a debounce longer than `hold` (`AgentFilterState` 250 ms,
///    `CommDrafts.persistDelay` 0.5 s, the terminal's resize 0.1 s) is missed
///    by a short window, so a check whose subject passes through one waits for
///    that debounce's *result* with `until`. A window that *is* the assertion
///    (`PanelIdleRedrawTests`' 1.5 s) is never shortened.
///
/// 3. **An expensive look is bounded by looks, not by the clock.** A look that
///    draws a window and runs text recognition costs seconds on a busy Mac, so
///    a deadline in seconds can end the poll after one or two looks. `looks`
///    gives up only after a minimum number of looks (and a floor in seconds).
///
/// All pump `RunLoop.main` on the main thread, the same mechanism the fixed
/// waits used, in small slices; nothing blocks on a semaphore.
@MainActor
enum PumpWait {
    /// One slice of the main run loop.
    static func turn(_ step: TimeInterval = 0.01) {
        RunLoop.main.run(until: Date().addingTimeInterval(step))
    }

    /// Pump until `done()` is true or `timeout` passes. Returns whether it held.
    @discardableResult
    static func until(timeout: TimeInterval = 10, step: TimeInterval = 0.01,
                      _ done: () -> Bool) -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        while true {
            if done() { return true }
            if Date() >= deadline { return false }
            turn(step)
        }
    }

    /// Look until `look(n)` holds. An expensive look (a text-recognition
    /// pass) is bounded by how many were taken, not by the clock: gives up
    /// only once `minimum` looks *and* `floor` seconds have passed, or at
    /// `timeout`. Pumps `step` between looks so a redraw can land.
    @discardableResult
    static func looks(minimum: Int, floor: TimeInterval = 10, timeout: TimeInterval = 90,
                      step: TimeInterval = 0.3, _ look: (Int) -> Bool) -> Bool {
        let start = Date()
        var n = 0
        while true {
            if look(n) { return true }
            n += 1
            let elapsed = Date().timeIntervalSince(start)
            if (n >= minimum && elapsed >= floor) || elapsed >= timeout { return false }
            turn(step)
        }
    }

    /// Pump, laying out and displaying `host` each slice, until `probe()` has
    /// been unchanged for `hold` seconds (after at least three slices).
    /// Returns false on the deadline.
    @discardableResult
    static func quiet<T: Equatable>(host: NSView? = nil, timeout: TimeInterval = 10,
                                    step: TimeInterval = 0.01, hold: TimeInterval = 0.05,
                                    probe: () -> T) -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        var last = probe()
        var since = Date()
        var slices = 0
        while Date() < deadline {
            turn(step)
            host?.layoutSubtreeIfNeeded()
            host?.window?.displayIfNeeded()
            slices += 1
            let now = probe()
            if now != last {
                last = now
                since = Date()
                continue
            }
            if slices >= 3, Date().timeIntervalSince(since) >= hold { return true }
        }
        return false
    }
}
