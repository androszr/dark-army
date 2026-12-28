import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// Answers as the front window does, so AppKit draws its controls in colour.
private final class DemoFrontWindow: NSWindow {
    override var isKeyWindow: Bool { true }
    override var isMainWindow: Bool { true }
    @objc(hasKeyAppearance) var drawsAsKey: Bool { true }
    @objc(hasMainAppearance) var drawsAsMain: Bool { true }
}

// MARK: - The harness

/// A borderless window placed far off every screen, never key, holding one
/// SwiftUI view at a fixed point size, captured at 2x whatever the display.
@MainActor
final class DemoWindow {
    let window: NSWindow
    let host: NSView
    let size: NSSize

    /// `active` draws the controls as the front window's (a switch that is on
    /// is green, not grey); the window still never takes the keyboard.
    init<Content: View>(size: NSSize, appearance: NSAppearance.Name = .darkAqua,
                        active: Bool = false,
                        @ViewBuilder content: () -> Content) {
        self.size = size
        let kind = active ? DemoFrontWindow.self : NSWindow.self
        window = kind.init(contentRect: NSRect(x: -20_000, y: -20_000,
                                               width: size.width, height: size.height),
                           styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.isOpaque = false
        window.backgroundColor = .clear
        window.hasShadow = false
        window.appearance = NSAppearance(named: appearance)
        let hosting = NSHostingView(rootView: content()
            // Top-aligned: a layout taller than the window loses its foot,
            // as a real window would, never its title bar and top row.
            .frame(width: size.width, height: size.height, alignment: .top)
            .clipped()
            .environment(\.colorScheme, appearance == .aqua ? .light : .dark))
        hosting.frame = NSRect(origin: .zero, size: size)
        host = hosting
        window.contentView = hosting
        window.orderBack(nil)
    }

    func settle(_ seconds: TimeInterval) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
        host.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.2))
    }

    /// A test's process has no window on a screen, so macOS may slow it down as
    /// an app nobody looks at. It is held awake from here to its end.
    static func stayAwake() { awake.begin() }

    private static let awake = Awake()

    /// Ends with the test that took it: the next one runs as it always did.
    private final class Awake: NSObject, XCTestObservation {
        private var activity: NSObjectProtocol?

        override init() {
            super.init()
            XCTestObservationCenter.shared.addTestObserver(self)
        }

        func begin() {
            guard activity == nil else { return }
            activity = ProcessInfo.processInfo.beginActivity(
                options: [.userInitiatedAllowingIdleSystemSleep, .latencyCritical],
                reason: "a test waits for its window")
        }

        func testCaseDidFinish(_ testCase: XCTestCase) {
            if let activity { ProcessInfo.processInfo.endActivity(activity) }
            activity = nil
        }
    }

    /// Says that an assistive client reads before a window is drawn, so its
    /// first reading waits for no switch (`elements()`).
    static func startAccessibility() {
        stayAwake()
        guard NSApplication.shared.accessibilityAttributeValue(enhanced) as? Bool != true
        else { return }
        NSApp.accessibilitySetValue(true, forAttribute: enhanced)
    }

    /// Waits for the thing, not for the clock: until `ready()` holds. For a
    /// check that something is there; the caller still asserts it.
    @discardableResult
    func comes(timeout: TimeInterval = 5, _ ready: () -> Bool) -> Bool {
        Self.startAccessibility()
        PumpWait.turn(0.001)
        return PumpWait.until(timeout: timeout) {
            host.layoutSubtreeIfNeeded()
            return ready()
        }
    }

    /// `comes`, then until every element VoiceOver reads has stood still in
    /// its place for `hold` (`PumpWait`'s first rule). For a check that
    /// something is not there, and for one that measures.
    @discardableResult
    func rest(hold: TimeInterval = 0.03, timeout: TimeInterval = 5,
              until ready: () -> Bool = { true }) -> Bool {
        let came = comes(timeout: timeout, ready)
        // A reading walks the whole tree, so one is taken on each side of
        // `hold` and none between.
        func reading() -> [NSRect] {
            elements().map { $0.accessibilityFrame?() ?? .zero }
        }
        var last = reading()
        let still = PumpWait.until(timeout: timeout, step: 0) {
            let was = last
            for _ in 0..<3 {
                PumpWait.turn(hold / 3)
                host.layoutSubtreeIfNeeded()
            }
            last = reading()
            return last.count > 1 && last == was
        }
        return came && still
    }

    func write(to url: URL, rect: NSRect? = nil) throws {
        let area = rect ?? host.bounds
        let rep = try XCTUnwrap(NSBitmapImageRep(
            bitmapDataPlanes: nil, pixelsWide: Int(area.width * 2),
            pixelsHigh: Int(area.height * 2), bitsPerSample: 8, samplesPerPixel: 4,
            hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
            bytesPerRow: 0, bitsPerPixel: 0))
        rep.size = area.size
        if let composited = windowImage(area: area) {
            // Liquid Glass is composited by the window server: `cacheDisplay`
            // draws none of it (and, under a glass pane, none of the content
            // either), so the picture is the window's own composited image.
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
            NSGraphicsContext.current?.imageInterpolation = .high
            NSImage(cgImage: composited, size: area.size)
                .draw(in: NSRect(origin: .zero, size: area.size))
            NSGraphicsContext.restoreGraphicsState()
        } else {
            host.cacheDisplay(in: area, to: rep)
        }
        let srgb = rep.converting(to: .sRGB, renderingIntent: .default) ?? rep
        let data = try XCTUnwrap(srgb.representation(using: .png, properties: [:]))
        try data.write(to: url)
    }

    /// The whole window at the resolution it was drawn at.
    func picture() -> CGImage? { windowImage(area: host.bounds) }

    /// This window's image as the window server composited it, cropped to
    /// `area` (in the host view's coordinates), or nil where that is not
    /// available. `CGWindowListCreateImage` is marked unavailable to Swift
    /// in favour of ScreenCaptureKit, which needs a screen-recording grant;
    /// a process reading its own window needs none, so the C symbol is
    /// looked up directly. Only this test process's own window is read.
    private func windowImage(area: NSRect) -> CGImage? {
        typealias CreateImage = @convention(c) (CGRect, UInt32, UInt32, UInt32)
            -> Unmanaged<CGImage>?
        guard let symbol = dlsym(UnsafeMutableRawPointer(bitPattern: -2), // RTLD_DEFAULT
                                 "CGWindowListCreateImage") else { return nil }
        let create = unsafeBitCast(symbol, to: CreateImage.self)
        let includingWindow: UInt32 = 1 << 3       // kCGWindowListOptionIncludingWindow
        let options: UInt32 = (1 << 0) | (1 << 3)   // boundsIgnoreFraming | bestResolution
        guard let whole = create(.null, includingWindow, UInt32(window.windowNumber),
                                 options)?.takeRetainedValue(),
              whole.width > 1 else { return nil }
        let scale = CGFloat(whole.width) / size.width
        // The capture's origin is the window's top-left corner.
        let top = host.isFlipped ? area.minY : size.height - area.maxY
        let crop = CGRect(x: area.minX * scale, y: top * scale,
                          width: area.width * scale, height: area.height * scale).integral
        return whole.cropping(to: crop)
    }

    /// How many pixels of a window of this process are `hex` in sRGB, within
    /// six levels a channel, as the window server composited it. Nil where it
    /// hands no window image back (a CI runner with no screen session).
    static func pixels(of hex: UInt32, in window: NSWindow) throws -> Int? {
        typealias CreateImage = @convention(c) (CGRect, UInt32, UInt32, UInt32)
            -> Unmanaged<CGImage>?
        let symbol = try XCTUnwrap(dlsym(UnsafeMutableRawPointer(bitPattern: -2),
                                         "CGWindowListCreateImage"))
        let create = unsafeBitCast(symbol, to: CreateImage.self)
        guard let image = create(.null, 1 << 3, UInt32(window.windowNumber),
                                 (1 << 0) | (1 << 3))?.takeRetainedValue(),
              image.width > 1 else { return nil }
        var bytes = [UInt8](repeating: 0, count: image.width * image.height * 4)
        let drawn = bytes.withUnsafeMutableBytes { buffer -> Bool in
            guard let space = CGColorSpace(name: CGColorSpace.sRGB),
                  let context = CGContext(
                    data: buffer.baseAddress, width: image.width, height: image.height,
                    bitsPerComponent: 8, bytesPerRow: image.width * 4, space: space,
                    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
            else { return false }
            context.draw(image, in: CGRect(x: 0, y: 0, width: image.width,
                                           height: image.height))
            return true
        }
        XCTAssertTrue(drawn)
        let want = [Int((hex >> 16) & 0xFF), Int((hex >> 8) & 0xFF), Int(hex & 0xFF)]
        return stride(from: 0, to: bytes.count, by: 4).reduce(0) { count, at in
            let same = bytes[at + 3] > 242
                && (0..<3).allSatisfy { abs(want[$0] - Int(bytes[at + $0])) <= 6 }
            return count + (same ? 1 : 0)
        }
    }

    /// Scrolls the page's own scroll view: the tallest one in the window.
    func scroll(to y: CGFloat) {
        var queue: [NSView] = [host], tallest: NSScrollView?
        while !queue.isEmpty {
            let view = queue.removeFirst()
            if let scroll = view as? NSScrollView,
               (scroll.documentView?.frame.height ?? 0) > (tallest?.documentView?.frame.height ?? 0) {
                tallest = scroll
            }
            queue += view.subviews
        }
        guard let tallest else { return }
        tallest.contentView.scroll(to: NSPoint(x: 0, y: y))
        tallest.reflectScrolledClipView(tallest.contentView)
    }

    func close() { window.orderOut(nil); window.close() }

    /// A left click at a point measured from the window's top-left corner,
    /// delivered straight to the window — no cursor moves, nothing else on
    /// the screen is touched.
    func click(atTopLeft point: NSPoint) {
        let location = NSPoint(x: point.x, y: size.height - point.y)
        for type in [NSEvent.EventType.leftMouseDown, .leftMouseUp] {
            if let event = NSEvent.mouseEvent(
                with: type, location: location, modifierFlags: [],
                timestamp: ProcessInfo.processInfo.systemUptime,
                windowNumber: window.windowNumber, context: nil, eventNumber: 0,
                clickCount: 1, pressure: type == .leftMouseDown ? 1 : 0) {
                window.sendEvent(event)
            }
            RunLoop.main.run(until: Date().addingTimeInterval(0.05))
        }
    }

    /// Every accessibility element under the window, breadth first.
    ///
    /// SwiftUI builds its accessibility tree only once an assistive client
    /// has asked for it, so the walk first says it is one
    /// (`AXEnhancedUserInterface` on this test process's own application —
    /// nothing outside the process is touched). SwiftUI's nodes answer the
    /// `NSAccessibility` messages without formally adopting the protocol, so
    /// the walk sends them through `AnyObject`'s dynamic lookup.
    func elements() -> [AnyObject] {
        if NSApp.accessibilityAttributeValue(Self.enhanced) as? Bool != true {
            NSApp.accessibilitySetValue(true, forAttribute: Self.enhanced)
            settle(0.5)
        }
        var queue: [AnyObject] = [host]
        var out: [AnyObject] = []
        while !queue.isEmpty, out.count < 20_000 {
            let element = queue.removeFirst()
            out.append(element)
            queue += (element.accessibilityChildren?() ?? nil ?? []).map { $0 as AnyObject }
        }
        return out
    }

    private static let enhanced = NSAccessibility.Attribute(rawValue: "AXEnhancedUserInterface")

    /// Take back what `elements()` said, so later layers draw as before.
    static func stopAccessibility() {
        NSApp.accessibilitySetValue(false, forAttribute: enhanced)
    }

    /// Some SwiftUI nodes answer `accessibilityLabel` with an attributed
    /// string; bridging that through the `String?` the dynamic lookup
    /// promises throws, so the answer is read as a plain object first.
    static func label(_ element: AnyObject) -> String {
        ["accessibilityLabel", "accessibilityTitle"].compactMap { name -> String? in
            let selector = NSSelectorFromString(name)
            guard element.responds(to: selector),
                  let answer = element.perform(selector)?.takeUnretainedValue() else { return nil }
            if let text = answer as? NSAttributedString { return text.string }
            return answer as? String
        }.filter { !$0.isEmpty }.joined(separator: " ")
    }

    /// The first element that matches, breadth first, without reading on.
    func first(where matches: (AnyObject) -> Bool) -> AnyObject? {
        var queue: [AnyObject] = [host]
        var at = 0
        while at < queue.count, at < 20_000 {
            let element = queue[at]
            at += 1
            if matches(element) { return element }
            queue += (element.accessibilityChildren?() ?? nil ?? []).map { $0 as AnyObject }
        }
        return nil
    }

    /// Whether some element's label or value holds these words.
    func says(_ words: String) -> Bool {
        first { Self.label($0).contains(words) || Self.value($0).contains(words) } != nil
    }

    func labels() -> String {
        elements().map(Self.label).filter { !$0.isEmpty }.joined(separator: " | ")
    }

    /// Every label and every value: a still line of text answers its words
    /// as its value, not its label.
    func words() -> String {
        elements().map { element -> String in
            [Self.label(element), Self.value(element)].filter { !$0.isEmpty }
                .joined(separator: " ")
        }.filter { !$0.isEmpty }.joined(separator: " | ")
    }

    private static func value(_ element: AnyObject) -> String {
        let selector = NSSelectorFromString("accessibilityValue")
        guard element.responds(to: selector),
              let answer = element.perform(selector)?.takeUnretainedValue() else { return "" }
        return (answer as? NSAttributedString)?.string ?? (answer as? String) ?? ""
    }

    /// Press the first element whose label matches, as VoiceOver would.
    func press(_ matches: (String) -> Bool) -> Bool {
        for element in elements() where matches(Self.label(element)) {
            if element.accessibilityPerformPress?() == true { return true }
        }
        return false
    }

    /// Every answer button is as tall as the same button on its own at the
    /// same width, inside the window's sides, and none lies on another.
    func answersAreWhole(_ options: [LookOption], select: Bool, _ note: String,
                         file: StaticString = #filePath, line: UInt = #line) {
        let elements = self.elements()
        var frames: [NSRect] = []
        for option in options {
            guard let button = elements.first(where: {
                $0.accessibilityRole?() == .button && Self.label($0).contains(option.label)
            }), let frame: NSRect = button.accessibilityFrame?() else {
                XCTFail("\(note): no button for \(option.label)", file: file, line: line)
                continue
            }
            let filled = Self.label(button).contains(LookWords.recommended)
            let alone = NSHostingView(rootView: LookOptionButton(
                option: option, look: filled ? .filled : .plain, number: 1, keyed: false,
                action: {})
                .environment(\.lookWordsSelect, select)
                .frame(width: frame.width).fixedSize(horizontal: false, vertical: true))
            alone.layoutSubtreeIfNeeded()
            XCTAssertGreaterThanOrEqual(frame.height, alone.fittingSize.height - 1,
                                        "\(note): \(option.label) is squeezed",
                                        file: file, line: line)
            XCTAssertGreaterThanOrEqual(frame.minX, window.frame.minX, note, file: file, line: line)
            XCTAssertLessThanOrEqual(frame.maxX, window.frame.maxX, note, file: file, line: line)
            for other in frames {
                XCTAssertLessThan(frame.intersection(other).height, 1,
                                  "\(note): \(option.label) lies on another answer",
                                  file: file, line: line)
            }
            frames.append(frame)
        }
    }

    /// The accessibility value of the first element whose label matches —
    /// a fold row answers `shown` or `hidden`.
    func accessibilityValue(ofLabel matches: (String) -> Bool) -> String? {
        guard let element = elements().first(where: { matches(Self.label($0)) }) else { return nil }
        let value: (() -> Any?)? = element.accessibilityValue
        return (value?() ?? nil) as? String
    }
}
