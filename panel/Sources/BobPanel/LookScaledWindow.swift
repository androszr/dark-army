import AppKit
import SwiftUI

/// A window of the family that grows with the window size setting: Checks
/// and Flags. One window, never a second; it opens where it was left; both
/// hide paths of the main window close it; its occlusion feeds the panel's
/// live-update gate; a held press is drawn in it while it has the keyboard.
@MainActor
class LookScaledWindowController: NSObject, NSWindowDelegate {
    let client: DaemonClient
    let style: LookWindowStyle
    private(set) var window: NSWindow?
    private var placed = false
    private var scaleHost: ScaleHostView?

    var onOcclusionChange: (() -> Void)?
    var screenHint: (() -> NSScreen?)?

    init(client: DaemonClient, style: LookWindowStyle) {
        self.client = client
        self.style = style
        super.init()
    }

    /// What the window shows.
    func content() -> AnyView { AnyView(EmptyView()) }

    /// After the window went, whichever way.
    func didClose() {}

    /// `front` false builds and places it without showing it (a test).
    func show(title: String, front: Bool = true) {
        let win = window ?? make()
        win.title = title
        if win.isMiniaturized { win.deminiaturize(nil) }
        style.place(win, on: screenHint?(), factor: factor, placed: placed)
        placed = true
        if front { win.makeKeyAndOrderFront(nil) }
    }

    private var factor: CGFloat {
        PanelScale.factor(client.context.settings.panelScale)
    }

    private func make() -> NSWindow {
        let win = style.make(content: EmptyView())
        let host = ScaleHostView(hosting: NSHostingView(
            rootView: content().signalLook(client)))
        host.factor = factor
        scaleHost = host
        win.contentView = host
        win.delegate = self
        setLeast(win, factor: factor)
        window = win
        return win
    }

    func applyScale(_ percent: Int) {
        let factor = PanelScale.factor(percent)
        guard (scaleHost?.factor ?? -1) != factor else { return }
        scaleHost?.factor = factor
        guard let win = window else { return }
        setLeast(win, factor: factor)
        if placed { style.place(win, on: screenHint?(), factor: factor, placed: true) }
    }

    private func setLeast(_ win: NSWindow, factor: CGFloat) {
        let wanted = NSSize(width: style.least.width * factor,
                            height: style.least.height * factor)
        let visible = (screenHint?() ?? win.screen ?? NSScreen.main)?
            .visibleFrame.size ?? wanted
        win.contentMinSize = PanelScale.cappedContentMinSize(wanted, visible: visible)
    }

    // MARK: - Routing

    /// The window itself, or a question hanging off it.
    func owns(_ candidate: NSWindow?) -> Bool {
        LookWindowStyle.owns(candidate, window: window)
    }

    var isKey: Bool { LookWindowStyle.isKey(window) }

    var isVisiblyOnScreen: Bool {
        guard let window, window.isVisible else { return false }
        return window.occlusionState.contains(.visible)
    }

    // MARK: - Closing

    func forceClose() { close() }

    func close() {
        // `close()` posts `windowWillClose` only for a window on screen.
        putAway()
        guard let window else { return }
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.close()
        onOcclusionChange?()
    }

    private func putAway() {
        if let window, placed { style.remember(window) }
        leaveToast()
        didClose()
    }

    private func leaveToast() {
        if LookPresses.shared.toastHost == style.name { LookPresses.shared.toastHost = "" }
    }

    // MARK: - NSWindowDelegate (`System.Notification`: this module has its own)

    func windowShouldClose(_ sender: NSWindow) -> Bool { true }

    func windowWillClose(_ notification: System.Notification) {
        _ = notification
        putAway()
        onOcclusionChange?()
    }

    func windowDidBecomeKey(_ notification: System.Notification) {
        _ = notification
        LookPresses.shared.toastHost = style.name
    }

    func windowDidResignKey(_ notification: System.Notification) {
        _ = notification
        // A question's pop-up takes the keyboard and is still this window.
        DispatchQueue.main.async { [weak self] in
            if let self, !self.isKey { self.leaveToast() }
        }
    }

    func windowDidMove(_ notification: System.Notification) {
        _ = notification
        if let window, window.isVisible { style.remember(window) }
    }

    func windowDidEndLiveResize(_ notification: System.Notification) {
        _ = notification
        if let window { style.remember(window) }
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

/// The held press in a window that has the keyboard (`toastHost`).
struct LookHostToast: View {
    let host: String
    @ObservedObject var presses: LookPresses

    var body: some View {
        if presses.toastHost == host, let press = presses.current {
            LookUndoToast(press: press, seconds: presses.seconds,
                          emptyFieldUndoes: true) { presses.undo() }
                .padding(.bottom, 14)
        }
    }
}

/// The room the red, yellow and green buttons take at the head of a title bar.
enum LookTitleBar {
    static let lights: CGFloat = 66
}

/// Escape in a window, as a button nobody sees. A question's pop-up takes its
/// own Escape first.
struct LookEscapeKey: View {
    let press: () -> Void

    var body: some View {
        DecryptButton(action: press) { EmptyView() }
            .keyboardShortcut(.cancelAction)
            .frame(width: 0, height: 0)
            .opacity(0)
            .accessibilityHidden(true)
    }
}
