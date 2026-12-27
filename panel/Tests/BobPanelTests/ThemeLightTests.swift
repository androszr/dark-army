import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// Every old colour name has a light partner that can be read, dark has not
/// moved, and the places that stay dark stay dark in a light window.
@MainActor
final class ThemeLightTests: XCTestCase {

    private func prepare() {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
    }

    // MARK: - reading a colour

    /// `color` as AppKit draws it under `name`, as sRGB bytes and alpha.
    private func rgba(_ color: NSColor, _ name: NSAppearance.Name) -> [Int] {
        var out: [Int] = []
        NSAppearance(named: name)!.performAsCurrentDrawingAppearance {
            if let c = color.usingColorSpace(.sRGB) {
                out = [c.redComponent, c.greenComponent, c.blueComponent, c.alphaComponent]
                    .map { Int(($0 * 255).rounded()) }
            }
        }
        return out
    }

    private func rgba(_ color: Color, _ name: NSAppearance.Name) -> [Int] {
        rgba(NSColor(color), name)
    }

    private func want(_ value: LookRGBA) -> [Int] {
        [Int((value.hex >> 16) & 0xFF), Int((value.hex >> 8) & 0xFF), Int(value.hex & 0xFF),
         Int((Double(value.percent) * 2.55).rounded())]
    }

    private func assertSame(_ got: [Int], _ expected: [Int], _ what: String,
                            file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertEqual(got.count, 4, what, file: file, line: line)
        for (a, b) in zip(got, expected) {
            XCTAssertLessThanOrEqual(abs(a - b), 1, "\(what): \(got) is not \(expected)",
                                     file: file, line: line)
        }
    }

    private func luminance(_ c: [Int]) -> Double {
        let l = c.prefix(3).map { channel -> Double in
            let s = Double(channel) / 255
            return s <= 0.04045 ? s / 12.92 : pow((s + 0.055) / 1.055, 2.4)
        }
        return 0.2126 * l[0] + 0.7152 * l[1] + 0.0722 * l[2]
    }

    private func contrast(_ a: [Int], _ b: [Int]) -> Double {
        let pair = [luminance(a), luminance(b)].sorted()
        return (pair[1] + 0.05) / (pair[0] + 0.05)
    }

    // MARK: - the table

    /// Old name, its value in dark, its partner in light.
    private var table: [(String, Color, Color, LookColor)] {
        let t = SignalTokens.self
        return [
            ("canvas", Theme.canvas, t.canvas, Look.canvas),
            ("bg", Theme.bg, t.canvas, Look.canvas),
            ("nsBg", Color(nsColor: Theme.nsBg), t.canvas, Look.canvas),
            ("surface", Theme.surface, t.surface, Look.card),
            ("bar", Theme.bar, t.surface, Look.card),
            ("card", Theme.card, t.raised, Look.card),
            ("raised", Theme.raised, t.raised, Look.raised),
            ("field", Theme.field, t.well, Look.raised),
            ("well", Theme.well, t.well, Look.raised),
            ("text", Theme.text, t.text, Look.text),
            ("phosphorBright", Theme.phosphorBright, t.text, Look.text),
            ("muted", Theme.muted, t.muted, Look.muted),
            ("dim", Theme.dim, t.muted, Look.muted),
            ("subtle", Theme.subtle, t.subtle, Look.subtle),
            ("faint", Theme.faint, t.subtle, Look.subtle),
            ("accent", Theme.accent, t.accent, Look.accent),
            ("phosphor", Theme.phosphor, t.accent, Look.accent),
            ("accentInk", Theme.accentInk, t.accentInk, Look.accentInk),
            ("line", Theme.line, t.line, Look.line),
            ("hair", Theme.hair, t.line, Look.line),
            ("rule", Theme.rule, t.line, Look.line),
            ("control", Theme.control, t.control, Look.subtle),
            ("attention", Theme.attention, t.attention, Look.warning),
            ("amber", Theme.amber, t.attention, Look.warning),
            ("danger", Theme.danger, t.danger, Look.danger),
            ("alarm", Theme.alarm, t.danger, Look.danger),
            ("needsYou", Theme.needsYou, t.needsYou, Look.needsYou),
            ("onNeedsYou", Theme.onNeedsYou, t.onNeedsYou, Look.needsFillInk),
        ]
    }

    func testOnlyLightAndItsContrastTwinAreLight() {
        XCTAssertEqual(ThemeShade.of(.darkAqua), .dark)
        XCTAssertEqual(ThemeShade.of(.accessibilityHighContrastDarkAqua), .dark)
        XCTAssertEqual(ThemeShade.of(.aqua), .light)
        XCTAssertEqual(ThemeShade.of(.accessibilityHighContrastAqua), .lightContrast)
        XCTAssertEqual(ThemeShade.of(nil), .dark)
    }

    func testEveryOldNameIsItsTokenInDark() {
        prepare()
        for (name, colour, token, _) in table {
            assertSame(rgba(colour, .darkAqua), rgba(NSColor(token), .darkAqua), "\(name) in dark")
        }
    }

    func testEveryOldNameHasItsPartnerInLight() {
        prepare()
        for (name, colour, _, look) in table {
            assertSame(rgba(colour, .aqua), want(look.light), "\(name) in light")
        }
    }

    /// The name is passed in: a made look cannot carry more contrast.
    func testMoreContrastByName() {
        prepare()
        for (base, high) in [(SignalTokens.muted, SignalTokens.text),
                             (SignalTokens.line, SignalTokens.control)] {
            let quiet = NSColor(base), loud = NSColor(high)
            for name: NSAppearance.Name in [.accessibilityHighContrastDarkAqua,
                                            .accessibilityHighContrastAqua] {
                XCTAssertEqual(Color.contrastPick(name, base: quiet, high: loud), loud)
            }
            for name: NSAppearance.Name? in [.darkAqua, .aqua, nil] {
                XCTAssertEqual(Color.contrastPick(name, base: quiet, high: loud), quiet)
            }
        }
        // The dark set keeps its own contrast answer; light has its own two.
        XCTAssertEqual(ThemeShade.of(.accessibilityHighContrastDarkAqua), .dark)
        XCTAssertEqual(ThemeShade.of(.accessibilityHighContrastAqua), .lightContrast)
    }

    func testAColourKeptInAppKitFollowsAChangeOfLook() {
        prepare()
        let kept = NSColor(Theme.text)
        let dark = rgba(kept, .darkAqua)
        let light = rgba(kept, .aqua)
        XCTAssertNotEqual(dark, light)
        assertSame(light, want(Look.text.light), "kept text in light")
        assertSame(rgba(kept, .darkAqua), dark, "and back again")
    }

    func testFilledInksReadInLight() {
        prepare()
        for (ink, fill, what) in [(Theme.onNeedsYou, Theme.needsYou, "onNeedsYou"),
                                  (Theme.accentInk, Theme.accent, "accentInk")] {
            let ratio = contrast(rgba(ink, .aqua), rgba(fill, .aqua))
            XCTAssertGreaterThanOrEqual(ratio, 4.5, "\(what) is \(ratio):1")
        }
    }

    func testTheWordsOfAHelperMonitorReadOnItsScreenInLight() {
        prepare()
        let screen = rgba(Theme.screen, .aqua)
        assertSame(screen, want(Look.canvas.dark), "the screen stays dark on a light page")
        assertSame(rgba(Theme.screen, .darkAqua),
                   rgba(NSColor(Color.black.opacity(0.55)), .darkAqua), "the screen in dark")
        var banner = AgentBanner()
        for role in ["SECURITY", "AUDIT", "INTEGRATION", "REVIEW", "VERIFY", "OTHER"] {
            banner.role = role
            let (r, g, b) = banner.tint
            let tint = Color(red: r, green: g, blue: b)
            let ratio = contrast(rgba(tint, .aqua), screen)
            XCTAssertGreaterThanOrEqual(ratio, 4.5, "\(role) is \(ratio):1")
            assertSame(rgba(Theme.page(tint), .aqua), want(Look.text.light),
                       "\(role) under the screen is the page's words")
            assertSame(rgba(Theme.page(tint), .darkAqua), rgba(tint, .darkAqua),
                       "\(role) in dark is its own tint")
        }
    }

    func testTheOlderGlassAndTheChatMarksHaveLightPartners() {
        prepare()
        for (name, colour, look) in [
            ("smoke", Glass.smoke, Look.glassSmoke),
            ("plain", GlassTint.none.color!, Look.glassFill),
            ("well", GlassTint.well.color!, Look.glassFill),
            ("accent", GlassTint.accent.color!, Look.accentSoft),
            ("needsYou", GlassTint.needsYou.color!, Look.needsSoft),
            ("cyber", CommChatLook.cyber, Look.accent),
            ("turn", CommChatLook.turn, Look.text),
        ] {
            assertSame(rgba(colour, .aqua), want(look.light), "\(name) in light")
        }
        // Dark: the numbers as typed.
        assertSame(rgba(Glass.smoke, .darkAqua),
                   rgba(NSColor(SignalTokens.canvas.opacity(0.55)), .darkAqua), "smoke in dark")
        assertSame(rgba(CommChatLook.cyber, .darkAqua), [0x50, 0xE0, 0x80, 255], "cyber in dark")
        assertSame(rgba(CommChatLook.turn, .darkAqua), [0x7C, 0xB4, 0xFF, 255], "turn in dark")
    }

    // MARK: - what stays dark

    private func every(_ view: NSView) -> [NSView] {
        [view] + view.subviews.flatMap(every)
    }

    private func isDark(_ view: NSView) -> Bool {
        view.effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
    }

    func testTheTerminalInALightWindowIsDark() throws {
        prepare()
        let client = DaemonClient()
        let size = NSSize(width: 640, height: 360)
        let window = DemoWindow(size: size, appearance: .aqua) {
            TerminalPane(agent: Agent.stub(sessionId: "theme-light"), client: client)
                .background(Theme.canvas)
        }
        defer { window.close() }
        window.settle(0.6)
        let terminals = every(window.host).compactMap { $0 as? PaneTerminalView }
        XCTAssertFalse(terminals.isEmpty, "the pane drew no terminal")
        for terminal in terminals {
            XCTAssertTrue(isDark(terminal), "the terminal reports light")
        }
        // Its words stand on the terminal's ground: the header is the dark well.
        let well = rgba(NSColor(SignalTokens.well), .darkAqua)
        // Drawn when the window server gets to it, which a busy Mac delays.
        var dark = 0
        PumpWait.looks(minimum: 5, floor: 5, timeout: 30, step: 0.1) { _ in
            dark = (try? pixels(of: well, in: window)) ?? 0
            return dark > 500
        }
        XCTAssertGreaterThan(dark, 500, "the pane's header is not drawn dark")
    }

    func testTheFullSizePictureInALightWindowIsDark() throws {
        prepare()
        ChatPictureViewer.shared.open(["/nonexistent/theme-light.png"], at: 0,
                                      from: "agent", guarded: [])
        defer { ChatPictureViewer.shared.close() }
        let window = DemoWindow(size: NSSize(width: 640, height: 420), appearance: .aqua) {
            ChatPictureLayer()
        }
        defer { window.close() }
        window.settle(0.6)
        let scrolls = every(window.host).compactMap { $0 as? NSScrollView }
        XCTAssertFalse(scrolls.isEmpty, "the stage drew no scroll view")
        for scroll in scrolls {
            XCTAssertTrue(isDark(scroll), "the picture stage reports light")
        }
    }

    /// How many pixels of the window, drawn by its own view, are `value`.
    private func pixels(of value: [Int], in window: DemoWindow) throws -> Int {
        let file = FileManager.default.temporaryDirectory
            .appendingPathComponent("theme-light-\(UUID().uuidString).png")
        defer { try? FileManager.default.removeItem(at: file) }
        try window.write(to: file)
        let rep = try XCTUnwrap(NSBitmapImageRep(data: Data(contentsOf: file)))
        var count = 0
        for y in stride(from: 0, to: rep.pixelsHigh, by: 2) {
            for x in stride(from: 0, to: rep.pixelsWide, by: 2) {
                var pixel = [Int](repeating: 0, count: 5)
                rep.getPixel(&pixel, atX: x, y: y)
                if (0..<3).allSatisfy({ abs(pixel[$0] - value[$0]) <= 3 }) { count += 1 }
            }
        }
        return count
    }

    private func bytes<V: View>(_ view: V, _ scheme: ColorScheme) throws -> Data {
        let renderer = ImageRenderer(content: view.environment(\.colorScheme, scheme))
        renderer.scale = 2
        let image = try XCTUnwrap(renderer.cgImage)
        return try XCTUnwrap(image.dataProvider?.data) as Data
    }

    func testAFaceOnItsSquareIsTheSameInBothLooks() throws {
        prepare()
        for character in ["cipher", "nobody-has-this-face"] {
            for state: Cast.State in [.work, .sleep, .alert] {
                let mark = PixelMark(character: character, state: state, size: 40)
                // A few levels of anti-aliasing are the renderer's own; the
                // light set differs by a hundred and more.
                let light = try bytes(mark, .light), dark = try bytes(mark, .dark)
                XCTAssertEqual(light.count, dark.count, "\(character) \(state)")
                let worst = zip(light, dark).map { abs(Int($0) - Int($1)) }.max() ?? 0
                XCTAssertLessThanOrEqual(worst, 6, "\(character) \(state)")
            }
        }
    }

    // MARK: - the falling letters

    /// The colour of the most opaque pixel of one kept picture.
    private func ink(_ picture: Image) throws -> [Int] {
        let renderer = ImageRenderer(content: picture)
        renderer.scale = 2
        let image = try XCTUnwrap(renderer.cgImage)
        let rep = NSBitmapImageRep(cgImage: image)
        var best = [0, 0, 0, 0]
        for y in 0..<rep.pixelsHigh {
            for x in 0..<rep.pixelsWide {
                guard let c = rep.colorAt(x: x, y: y)?.usingColorSpace(.sRGB),
                      Int(c.alphaComponent * 255) > best[3] else { continue }
                best = [c.redComponent, c.greenComponent, c.blueComponent, c.alphaComponent]
                    .map { Int(($0 * 255).rounded()) }
            }
        }
        return best
    }

    func testTheFallingLettersKeepTheirDarkColoursInDark() throws {
        prepare()
        let atlas = CommMatrixRain.atlas(font: Theme.mono(CommMatrixRain.glyphSize),
                                         head: Theme.text, trail: CommChatLook.cyber,
                                         scheme: .dark)
        let head = try ink(atlas.bright[0])
        let text = rgba(Theme.text, .darkAqua)
        XCTAssertGreaterThan(head[3], 150, "the letter drew nothing")
        XCTAssertGreaterThan(luminance(head), 0.6, "the brightest letter is \(head), not \(text)")
    }
}
