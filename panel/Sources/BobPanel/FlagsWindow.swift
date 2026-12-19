import AppKit
import SwiftUI

enum FlagsWindowMetrics {
    static let minWidth: CGFloat = 760
    static let minHeight: CGFloat = 560
}

struct FlagsWindowRoot: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var state: FlagsWindowState

    var body: some View {
        FlagsView(client: client, state: state)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Theme.bg)
            .preferredColorScheme(.dark)
    }
}

/// The one reused Flags window (feature flags, `docs/feature-flags.md`).
/// `KnowledgeWindowController`'s shape: one window, never a second;
/// `forceClose` from both hide paths. The report is fetched while it is on
/// screen only.
@MainActor
final class FlagsWindowController: NSObject, NSWindowDelegate {
    private let client: DaemonClient
    let state = FlagsWindowState()
    private var window: NSWindow?
    private var isClosing = false
    private var placed = false
    private var scaleHost: ScaleHostView?

    var onOcclusionChange: (() -> Void)?
    var screenHint: (() -> NSScreen?)?

    init(client: DaemonClient) {
        self.client = client
        super.init()
    }

    func present() {
        let win = ensureWindow()
        win.title = "Flags"
        if win.isMiniaturized { win.deminiaturize(nil) }
        if !placed { placeCentred(win) } else { reclamp(win) }
        placed = true
        win.makeKeyAndOrderFront(nil)
        state.visible = true
        Task { await FlagsView.loadReport(client: client, state: state) }
    }

    @discardableResult
    private func ensureWindow() -> NSWindow {
        if let window { return window }
        let win = NSWindow(
            contentRect: NSRect(x: 0, y: 0,
                                width: FlagsWindowMetrics.minWidth,
                                height: FlagsWindowMetrics.minHeight),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered, defer: false)
        win.identifier = NSUserInterfaceItemIdentifier("bob-flags")
        let hosting = NSHostingView(
            rootView: FlagsWindowRoot(client: client, state: state).signalLook(client))
        let host = ScaleHostView(hosting: hosting)
        scaleHost = host
        win.contentView = host
        win.delegate = self
        win.level = .normal
        win.isReleasedWhenClosed = false
        let factor = PanelScale.factor(client.context.settings.panelScale)
        host.factor = factor
        setContentMinSize(win, factor: factor)
        win.backgroundColor = Theme.nsBg
        win.isOpaque = true
        win.collectionBehavior = [.moveToActiveSpace]
        win.appearance = NSAppearance(named: .darkAqua)
        window = win
        return win
    }

    private func placeCentred(_ win: NSWindow) {
        guard let screen = screenHint?() ?? win.screen ?? NSScreen.main else { return }
        let visible = screen.visibleFrame
        let factor = PanelScale.factor(client.context.settings.panelScale)
        let size = NSSize(width: FlagsWindowMetrics.minWidth * factor,
                          height: FlagsWindowMetrics.minHeight * factor)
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
        let minW = FlagsWindowMetrics.minWidth * factor
        let minH = FlagsWindowMetrics.minHeight * factor
        frame.size.width = max(frame.width, minW)
        frame.size.height = max(frame.height, minH)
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
        let wanted = NSSize(width: FlagsWindowMetrics.minWidth * factor,
                            height: FlagsWindowMetrics.minHeight * factor)
        let visible = (screenHint?() ?? win.screen ?? NSScreen.main)?
            .visibleFrame.size ?? wanted
        win.contentMinSize = PanelScale.cappedContentMinSize(wanted, visible: visible)
    }

    func owns(_ candidate: NSWindow?) -> Bool {
        guard let candidate, let window else { return false }
        return candidate === window
    }

    var isKey: Bool { window?.isKeyWindow == true }

    var isVisiblyOnScreen: Bool {
        guard let window, window.isVisible else { return false }
        return window.occlusionState.contains(.visible)
    }

    func forceClose() {
        close()
    }

    private func close() {
        guard let window else { return }
        isClosing = true
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.close()
        isClosing = false
    }

    func windowWillClose(_ notification: System.Notification) {
        _ = notification
        state.visible = false
        onOcclusionChange?()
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
