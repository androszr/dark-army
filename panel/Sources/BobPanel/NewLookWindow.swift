import AppKit
import Combine
import SwiftUI

enum NewLookWindowMetrics {
    static let minWidth: CGFloat = 900
    static let minHeight: CGFloat = 700
}

struct NewLookWindowRoot: View {
    let client: DaemonClient
    let state: NewLookState
    let setAlwaysDark: (Bool) -> Void

    var body: some View {
        NewLookView(state: state, setAlwaysDark: setAlwaysDark)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .onReceive(client.$context.map(\.settings.alwaysDark).removeDuplicates()) {
                state.alwaysDark = $0
            }
    }
}

/// The one reused New look window (`docs/panel-window-contract.md`, *The new
/// look's shared parts*). `FlagsWindowController`'s shape: one window, never
/// a second; `forceClose` from both hide paths. It shows no live data, so it
/// does **not** join `publishSeen()`: it must never hold the live stream open.
@MainActor
final class NewLookWindowController: NSObject, NSWindowDelegate {
    private let client: DaemonClient
    let state = NewLookState()
    private(set) var window: NSWindow?
    private var placed = false
    private var scaleHost: ScaleHostView?
    private var appearance: AnyCancellable?

    var screenHint: (() -> NSScreen?)?
    /// Sends the *Always dark* switch to the menu bar.
    var setAlwaysDark: ((Bool) -> Void)?

    init(client: DaemonClient) {
        self.client = client
        super.init()
        state.systemDark = { Self.systemDark }
    }

    private static var systemDark: Bool {
        UserDefaults.standard.string(forKey: "AppleInterfaceStyle") == "Dark"
    }

    func present() {
        let win = ensureWindow()
        if !win.isVisible && !win.isMiniaturized {
            let always = client.context.settings.alwaysDark
            state.reset(dark: LookDesk.opensDark(alwaysDark: always,
                                                 systemDark: Self.systemDark),
                        alwaysDark: always)
        }
        if win.isMiniaturized { win.deminiaturize(nil) }
        if !placed { placeCentred(win) } else { reclamp(win) }
        placed = true
        state.onScreen = true
        win.makeKeyAndOrderFront(nil)
    }

    @discardableResult
    private func ensureWindow() -> NSWindow {
        if let window { return window }
        let win = NSWindow(
            contentRect: NSRect(x: 0, y: 0,
                                width: NewLookWindowMetrics.minWidth,
                                height: NewLookWindowMetrics.minHeight),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered, defer: false)
        win.title = "New look"
        win.identifier = NSUserInterfaceItemIdentifier("dark-army-new-look")
        let root = NewLookWindowRoot(client: client, state: state) { [weak self] value in
            self?.setAlwaysDark?(value)
        }
        let hosting = NSHostingView(rootView: root.signalLook(client))
        let host = ScaleHostView(hosting: hosting)
        scaleHost = host
        win.contentView = host
        win.delegate = self
        win.level = .normal
        win.isReleasedWhenClosed = false
        let factor = PanelScale.factor(client.context.settings.panelScale)
        host.factor = factor
        setContentMinSize(win, factor: factor)
        win.isOpaque = true
        win.collectionBehavior = [.moveToActiveSpace]
        window = win
        // The window's own appearance follows the page, so its title bar and
        // pop-ups do too.
        appearance = state.$dark.sink { [weak win] dark in
            win?.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
            win?.backgroundColor = NSColor(
                Look.canvas.color(dark ? .dark : .light, moreContrast: false))
        }
        return win
    }

    private func placeCentred(_ win: NSWindow) {
        guard let screen = screenHint?() ?? win.screen ?? NSScreen.main else { return }
        let visible = screen.visibleFrame
        let factor = PanelScale.factor(client.context.settings.panelScale)
        let size = NSSize(width: NewLookWindowMetrics.minWidth * factor,
                          height: NewLookWindowMetrics.minHeight * factor)
        let frame = NSRect(x: (visible.midX - size.width / 2).rounded(),
                           y: (visible.midY - size.height / 2).rounded(),
                           width: size.width, height: size.height)
        win.setFrame(PanelPlacement.clamped(frame, to: visible, scale: factor),
                     display: false)
    }

    private func reclamp(_ win: NSWindow) {
        guard let screen = win.screen ?? NSScreen.main else { return }
        let factor = PanelScale.factor(client.context.settings.panelScale)
        var frame = win.frame
        frame.size.width = max(frame.width, NewLookWindowMetrics.minWidth * factor)
        frame.size.height = max(frame.height, NewLookWindowMetrics.minHeight * factor)
        let clamped = PanelPlacement.clamped(frame, to: screen.visibleFrame,
                                             scale: factor)
        if clamped != win.frame { win.setFrame(clamped, display: win.isVisible) }
    }

    func applyScale(_ percent: Int) {
        let factor = PanelScale.factor(percent)
        let changed = (scaleHost?.factor ?? -1) != factor
        guard changed else { return }
        scaleHost?.factor = factor
        guard let win = window else { return }
        setContentMinSize(win, factor: factor)
        if win.isVisible || placed { reclamp(win) }
    }

    private func setContentMinSize(_ win: NSWindow, factor: CGFloat) {
        let wanted = NSSize(width: NewLookWindowMetrics.minWidth * factor,
                            height: NewLookWindowMetrics.minHeight * factor)
        let visible = (screenHint?() ?? win.screen ?? NSScreen.main)?
            .visibleFrame.size ?? wanted
        win.contentMinSize = PanelScale.cappedContentMinSize(wanted, visible: visible)
    }

    /// This window, or a pop-up hanging off it: Esc in the pop-up question
    /// must not reach the panel's ladder and hide it.
    func owns(_ candidate: NSWindow?) -> Bool {
        guard let candidate, let window else { return false }
        return candidate === window || candidate.parent === window
    }

    var isKey: Bool {
        guard let window else { return false }
        return window.isKeyWindow || NSApp.keyWindow?.parent === window
    }

    func forceClose() {
        guard let window else { return }
        state.question = nil
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.close()
    }

    func windowWillClose(_ notification: System.Notification) {
        _ = notification
        state.presses.undo()
        state.onScreen = false
    }

    func windowDidChangeOcclusionState(_ notification: System.Notification) {
        _ = notification
        state.onScreen = window?.occlusionState.contains(.visible) ?? false
    }
}
