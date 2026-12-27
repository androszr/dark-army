import AppKit
import SwiftUI

/// The one style of the app's extra windows: its size, its look and where it
/// was last left (`PanelPlacement.windowFrame`). Settings is the first; the
/// Devices and Checks windows take it next.
@MainActor
struct LookWindowStyle {
    /// The frame's key in `panel-position.json`.
    var name: String
    var title: String
    var open: NSSize
    var least: NSSize
    var resizable = true
    /// Whether the panel's size dial multiplies the sizes.
    var scaled = false

    func make(content: some View) -> NSWindow {
        var mask: NSWindow.StyleMask = [.titled, .closable, .miniaturizable,
                                        .fullSizeContentView]
        if resizable { mask.insert(.resizable) }
        let win = NSWindow(contentRect: NSRect(origin: .zero, size: open),
                           styleMask: mask, backing: .buffered, defer: false)
        win.identifier = NSUserInterfaceItemIdentifier("bob-" + name)
        win.title = title
        win.titleVisibility = .hidden
        win.titlebarAppearsTransparent = true
        win.contentView = NSHostingView(rootView: content)
        win.level = .normal
        // The red button puts it away; the object is reused for the next open.
        win.isReleasedWhenClosed = false
        win.contentMinSize = least
        win.isOpaque = true
        win.collectionBehavior = [.moveToActiveSpace]
        // Dark until the Appearance row arrives: the one line that says so.
        win.appearance = NSAppearance(named: .darkAqua)
        win.backgroundColor = NSColor(Look.canvas.color(.dark, moreContrast: false))
        return win
    }

    /// The kept frame, clamped to the screen; centred at `open` where none is
    /// kept or the kept one does not parse. A window already placed keeps its
    /// own frame, clamped.
    func place(_ window: NSWindow, on screen: NSScreen?, factor: CGFloat = 1,
               placed: Bool = false) {
        let scale = scaled ? factor : 1
        let kept = placed ? window.frame : PanelPlacement.windowFrame(name)
        let target = kept.flatMap { frame in
            NSScreen.screens.first { $0.visibleFrame.intersects(frame) }
        }
        guard let visible = (target ?? screen ?? window.screen ?? NSScreen.main)?.visibleFrame
        else { return }
        let least = NSSize(width: self.least.width * scale, height: self.least.height * scale)
        let frame: NSRect
        if let kept {
            frame = kept
        } else {
            // The opening size is a *content* size; the frame adds the title bar.
            let size = window.frameRect(forContentRect: NSRect(
                x: 0, y: 0, width: open.width * scale, height: open.height * scale)).size
            frame = NSRect(x: (visible.midX - size.width / 2).rounded(),
                           y: (visible.midY - size.height / 2).rounded(),
                           width: size.width, height: size.height)
        }
        let out = Self.clamped(frame, to: visible, least: least)
        if out != window.frame { window.setFrame(out, display: window.isVisible) }
    }

    func remember(_ window: NSWindow) {
        guard !window.isMiniaturized else { return }
        PanelPlacement.saveWindowFrame(window.frame, name: name)
    }

    /// Size floored at `least`, capped to the visible frame (the cap wins on a
    /// screen smaller than the floor), origin shifted until all of it shows.
    static func clamped(_ frame: NSRect, to visible: NSRect, least: NSSize) -> NSRect {
        var out = frame
        out.size.width = min(max(out.width, least.width), visible.width)
        out.size.height = min(max(out.height, least.height), visible.height)
        if out.maxX > visible.maxX { out.origin.x = visible.maxX - out.width }
        if out.minX < visible.minX { out.origin.x = visible.minX }
        if out.maxY > visible.maxY { out.origin.y = visible.maxY - out.height }
        if out.minY < visible.minY { out.origin.y = visible.minY }
        return out
    }

    /// This window, or a pop-up hanging off it: a key pressed in a pop-up
    /// question must not reach the panel's ladder.
    static func owns(_ candidate: NSWindow?, window: NSWindow?) -> Bool {
        guard let candidate, let window else { return false }
        return candidate === window || candidate.parent === window
    }

    static func isKey(_ window: NSWindow?) -> Bool {
        guard let window else { return false }
        return window.isKeyWindow || NSApp.keyWindow?.parent === window
    }
}
