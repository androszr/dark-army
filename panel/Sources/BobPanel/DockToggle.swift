import Foundation

/// What a click on the menu-bar strip does — a pure rule, no AppKit
/// (`DockToggleTests`). A click on the Dock icon has no rule: it shows the
/// window, as it does in every Mac app, and never puts it away.
enum DockToggle {
    enum Verdict: Equatable {
        /// Nothing of ours is on screen, or it is behind another app: show it.
        case show
        /// The window is in front and the app was already active: put it away.
        case hide
    }

    /// The strip lives in another process, so its click never activates this
    /// app first — `active` is read honestly at the moment of the toggle. A
    /// window peeking out from behind another app is `seen` but not in front:
    /// that click brings it forward, never hides it (which used to cost a
    /// second click, the first one swallowed by the hide's click-echo guard).
    static func stripVerdict(seen: Bool, active: Bool, hidden: Bool) -> Verdict {
        guard seen, active, !hidden else { return .show }
        return .hide
    }
}
