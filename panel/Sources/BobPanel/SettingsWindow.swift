import AppKit
import Combine
import SwiftUI

/// Size constants for the settings window: the size it first opens at, a
/// floor, because a window the user can resize must be honest about it, and
/// the sidebar's fixed width. Logical points: the window is deliberately
/// unscaled (`docs/panel-window-contract.md`, *One scale grows the whole
/// window*).
enum SettingsWindowMetrics {
    static let minWidth: CGFloat = 820
    static let minHeight: CGFloat = 560
    /// The first present's content size, clamped to the screen.
    static let defaultWidth: CGFloat = 960
    static let defaultHeight: CGFloat = 680
    /// The section list on the left; the page takes every point that is left.
    static let sidebarWidth: CGFloat = 236
    /// The rule between the sidebar and the page.
    static let dividerWidth: CGFloat = 1
    /// The page's inset on every side.
    static let pagePadding: CGFloat = 24

    /// The width a page's content gets in a window this wide.
    static func pageContentWidth(windowWidth: CGFloat) -> CGFloat {
        windowWidth - sidebarWidth - dividerWidth - 2 * pagePadding
    }
}

/// The one settings window, and the only thing that opens or closes it.
///
/// `CardWindowController`'s shape with the differences named. **No "what is
/// open" slot to follow**: there is nothing like `BoardState.editing` here, so
/// there is no Combine sink presenting it and the panel's `show()` never
/// re-presents it — the only ways in are the ⋯ button, the app menu's
/// Settings… item and ⌘,. **`windowShouldClose` is true unconditionally**:
/// every control writes through on press and the search query is scratch,
/// and so is the section, so nothing is half-typed; the one thing in flight can be a dictation shortcut
/// capture, and blocking a close on it would strand a window whose only exit
/// is the key the capture is eating — `windowWillClose` cancels the capture
/// instead.
@MainActor
final class SettingsWindowController: NSObject, NSWindowDelegate {
    private let client: DaemonClient
    let state: SettingsWindowState
    let actions: SettingsActions
    private var window: NSWindow?
    private var contextSink: AnyCancellable?
    /// Whether the window has ever been placed. First present takes the frame
    /// kept from last time, else centres it on the panel's screen; later
    /// presents keep whatever frame the user left it at (clamped).
    private var placed = false

    /// Called when the window's occlusion changes, so the delegate can
    /// recompute the SSE `visible`/`boardOpen` gate as a three-way union.
    var onOcclusionChange: (() -> Void)?
    /// The screen the window should first appear on — the panel's.
    var screenHint: (() -> NSScreen?)?

    init(client: DaemonClient) {
        self.client = client
        let state = SettingsWindowState()
        self.state = state
        self.actions = SettingsActions(client: client, state: state)
        super.init()
        state.onCloseRequest = { [weak self] in self?.close() }
        // `$context` is the menu-bar app's echo (or refusal) for a switch.
        // Cleared here and on nothing else: an agents snapshot arriving
        // between the press and the echo must not snap a switch back.
        contextSink = client.$context
            .dropFirst()
            .sink { [weak state] _ in
                DispatchQueue.main.async { state?.clearPendingToggles() }
            }
    }

    // MARK: - Presentation

    static var style: LookWindowStyle {
        LookWindowStyle(name: "settings", title: "Settings",
                        open: NSSize(width: SettingsWindowMetrics.defaultWidth,
                                     height: SettingsWindowMetrics.defaultHeight),
                        least: NSSize(width: SettingsWindowMetrics.minWidth,
                                      height: SettingsWindowMetrics.minHeight))
    }

    func present() {
        state.isOpen = true
        let win = ensureWindow()
        // A question a hand-off press left while nobody could see it must not
        // pop up, with Return on its act, at a later opening.
        if !win.isVisible {
            state.ask = nil
            state.dropSheet()
        }
        Self.style.place(win, on: screenHint?(), placed: placed)
        placed = true
        win.makeKeyAndOrderFront(nil)
        state.requestFocus()
        PanelAnalytics.track("settings_opened")
        PanelUsage.shared.settingsOpened(section: state.section.rawValue)
    }

    @discardableResult
    private func ensureWindow() -> NSWindow {
        if let window { return window }
        let win = Self.style.make(
            content: SettingsWindowDoor(client: client, state: state, actions: actions))
        win.delegate = self
        window = win
        return win
    }

    /// `PanelPlacement.clamped`'s rule with this window's own floor: that one
    /// floors at the panel's width, which is not this window's.
    static func clamped(_ frame: NSRect, to visibleFrame: NSRect) -> NSRect {
        LookWindowStyle.clamped(frame, to: visibleFrame, least: style.least)
    }

    // MARK: - Routing

    /// Whether this key press belongs to the settings window: the window
    /// itself or a pop-up hanging off it (the question).
    func owns(_ candidate: NSWindow?) -> Bool {
        LookWindowStyle.owns(candidate, window: window)
    }

    /// The settings window is key, so nothing typed anywhere is triage.
    var isKey: Bool { LookWindowStyle.isKey(window) }

    /// Anyone able to see it — the third term of the SSE `visible` gate.
    var isVisiblyOnScreen: Bool {
        guard let window, window.isVisible else { return false }
        return window.occlusionState.contains(.visible)
    }

    /// Test/inspection seam: the window, once it exists.
    var windowForTesting: NSWindow? { window }

    // MARK: - Closing

    /// Take the window off screen whatever it says — the panel-coupled path.
    /// `close()` rather than `orderOut` because `orderOut` leaves a minimised
    /// window's Dock tile behind.
    func forceClose() {
        close()
    }

    private func close() {
        // `close()` posts `windowWillClose` only for a window that is actually
        // on screen, so the put-away is called by hand as well.
        putAway()
        guard let window else { return }
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.close()
        onOcclusionChange?()
    }

    /// What closing does, whichever way it came: captures cancelled, an open
    /// question closed unanswered, a changed setting kept.
    private func putAway() {
        PanelUsage.shared.settingsClosed()
        actions.cancelShortcutRecording()
        actions.cancelTalkShortcutRecording()
        if let window, placed { Self.style.remember(window) }
        state.ask = nil
        // Ticks that were not installed go with the window.
        state.packTicks = [:]
        state.dropSheet()
        state.refusals = [:]
        actions.accessLog.rest()
        leaveToast()
        // A page belongs to this opening: the next one starts on the
        // settings themselves.
        state.page = nil
        state.undo.keep()
        // A flash left set would not flash again on the next jump to it.
        state.highlightedRowId = nil
        // After the close, so the window never goes away blank; a re-open in
        // the same breath keeps its page.
        DispatchQueue.main.async { [weak self] in
            guard let self, !(self.window?.isVisible ?? false),
                  !(self.window?.isMiniaturized ?? false) else { return }
            self.state.isOpen = false
        }
    }

    // MARK: - NSWindowDelegate

    // `System.Notification`, never bare `Notification`: this module has its own
    // `Notification` model (the daemon's alert cards), and a delegate method
    // declared against it merely *nearly* matches the protocol — it compiles,
    // warns, and is never called, which would silently kill the red button's
    // close route and leave the occlusion gate stuck open.

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        true
    }

    func windowWillClose(_ notification: System.Notification) {
        _ = notification
        putAway()
        onOcclusionChange?()
    }

    /// A held press is drawn once: in the window that has the keyboard.
    func windowDidBecomeKey(_ notification: System.Notification) {
        _ = notification
        LookPresses.shared.toastHost = LookPresses.settingsHost
    }

    func windowDidResignKey(_ notification: System.Notification) {
        _ = notification
        // A question's pop-up takes the keyboard and is still this window.
        DispatchQueue.main.async { [weak self] in
            if let self, !self.isKey { self.leaveToast() }
        }
    }

    /// Only its own name goes: the window that took the keyboard wrote its own.
    private func leaveToast() {
        if LookPresses.shared.toastHost == LookPresses.settingsHost {
            LookPresses.shared.toastHost = ""
        }
    }

    func windowDidMove(_ notification: System.Notification) {
        _ = notification
        if let window, window.isVisible { Self.style.remember(window) }
    }

    func windowDidEndLiveResize(_ notification: System.Notification) {
        _ = notification
        if let window { Self.style.remember(window) }
    }

    func windowDidChangeOcclusionState(_ notification: System.Notification) {
        _ = notification
        onOcclusionChange?()
    }

    func windowDidMiniaturize(_ notification: System.Notification) {
        _ = notification
        onOcclusionChange?()
    }

    func windowDidDeminiaturize(_ notification: System.Notification) {
        _ = notification
        onOcclusionChange?()
    }
}
