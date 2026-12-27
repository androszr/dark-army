import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Every old palette name in light, in dark and with more contrast, and the
/// places that stay dark on a light phone (`Theme.swift`,
/// `docs/design-system.md`, *The phone's new look*).
@MainActor
final class ThemeLightTests: XCTestCase {

    private func traits(_ style: UIUserInterfaceStyle, more: Bool = false) -> UITraitCollection {
        UITraitCollection { t in
            t.userInterfaceStyle = style
            t.accessibilityContrast = more ? .high : .normal
        }
    }

    private struct RGBA: Equatable, CustomStringConvertible {
        var r, g, b, a: Double
        var description: String { String(format: "(%.3f %.3f %.3f %.2f)", r, g, b, a) }
    }

    private func rgba(_ color: UIColor, _ traits: UITraitCollection) -> RGBA {
        var r: CGFloat = 0, g: CGFloat = 0, b: CGFloat = 0, a: CGFloat = 0
        color.resolvedColor(with: traits).getRed(&r, green: &g, blue: &b, alpha: &a)
        func q(_ v: CGFloat) -> Double { (Double(v) * 1000).rounded() / 1000 }
        return RGBA(r: q(r), g: q(g), b: q(b), a: q(a))
    }

    private func rgba(_ color: Color, _ traits: UITraitCollection) -> RGBA {
        rgba(UIColor(color), traits)
    }

    /// The old name, what it draws now, its dark value, its dark value with
    /// more contrast, and its light partner.
    private var names: [(String, Color, Color, Color, LookColor)] {
        let text = SignalTokens.text, control = SignalTokens.control
        func same(_ name: String, _ drawn: Color, _ dark: Color, _ light: LookColor)
            -> (String, Color, Color, Color, LookColor) {
            (name, drawn, dark, dark, light)
        }
        return [
            same("canvas", Theme.canvas, SignalTokens.canvas, Look.canvas),
            same("bg", Theme.bg, SignalTokens.canvas, Look.canvas),
            same("surface", Theme.surface, SignalTokens.surface, Look.card),
            same("bar", Theme.bar, SignalTokens.surface, Look.card),
            same("raised", Theme.raised, SignalTokens.raised, Look.raised),
            same("card", Theme.card, SignalTokens.raised, Look.card),
            same("field", Theme.field, SignalTokens.well, Look.raised),
            same("well", Theme.well, SignalTokens.well, Look.raised),
            same("text", Theme.text, text, Look.text),
            same("phosphorBright", Theme.phosphorBright, text, Look.text),
            ("muted", Theme.muted, SignalTokens.muted, text, Look.muted),
            ("dim", Theme.dim, SignalTokens.muted, text, Look.muted),
            same("subtle", Theme.subtle, SignalTokens.subtle, Look.subtle),
            same("faint", Theme.faint, SignalTokens.subtle, Look.subtle),
            same("accent", Theme.accent, SignalTokens.accent, Look.accent),
            same("phosphor", Theme.phosphor, SignalTokens.accent, Look.accent),
            same("accentInk", Theme.accentInk, SignalTokens.accentInk, Look.accentInk),
            ("line", Theme.line, SignalTokens.line, control, Look.line),
            ("hair", Theme.hair, SignalTokens.line, control, Look.line),
            ("rule", Theme.rule, SignalTokens.line, control, Look.line),
            same("control", Theme.control, control, Look.subtle),
            same("attention", Theme.attention, SignalTokens.attention, Look.warning),
            same("amber", Theme.amber, SignalTokens.attention, Look.warning),
            same("danger", Theme.danger, SignalTokens.danger, Look.danger),
            same("alarm", Theme.alarm, SignalTokens.danger, Look.danger),
            same("needsYou", Theme.needsYou, SignalTokens.needsYou, Look.needsYou),
            same("onNeedsYou", Theme.onNeedsYou, SignalTokens.onNeedsYou, Look.needsFillInk),
        ]
    }

    func testEveryOldNameIsUnchangedInDarkAndUnspecified() {
        for (name, drawn, dark, darkMore, _) in names {
            for style in [UIUserInterfaceStyle.dark, .unspecified] {
                XCTAssertEqual(rgba(drawn, traits(style)), rgba(dark, traits(.dark)),
                               "\(name), \(style.rawValue)")
                XCTAssertEqual(rgba(drawn, traits(style, more: true)),
                               rgba(darkMore, traits(.dark)), "\(name) more contrast")
            }
        }
    }

    func testEveryOldNameTakesItsPartnerInLight() {
        for (name, drawn, _, _, look) in names {
            XCTAssertEqual(rgba(drawn, traits(.light)),
                           rgba(look.color(.light, moreContrast: false), traits(.light)), name)
            XCTAssertEqual(rgba(drawn, traits(.light, more: true)),
                           rgba(look.color(.light, moreContrast: true), traits(.light)),
                           "\(name) more contrast")
        }
    }

    func testTheCameraGroundIsTheSameInBoth() {
        XCTAssertEqual(rgba(Theme.uiBg, traits(.light)), rgba(Theme.uiBg, traits(.dark)))
    }

    private func luminance(_ c: RGBA) -> Double {
        func lin(_ v: Double) -> Double {
            v <= 0.04045 ? v / 12.92 : pow((v + 0.055) / 1.055, 2.4)
        }
        return 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b)
    }

    private func over(_ top: RGBA, _ ground: RGBA) -> RGBA {
        func mix(_ a: Double, _ b: Double) -> Double { a * top.a + b * (1 - top.a) }
        return RGBA(r: mix(top.r, ground.r), g: mix(top.g, ground.g), b: mix(top.b, ground.b), a: 1)
    }

    private func contrast(_ fg: RGBA, _ bg: RGBA) -> Double {
        let a = luminance(over(fg, bg)), b = luminance(bg)
        return (max(a, b) + 0.05) / (min(a, b) + 0.05)
    }

    func testTheWordsReadOnTheirGroundsInLight() {
        for more in [false, true] {
            let light = traits(.light, more: more)
            for (ink, inkName) in [(Theme.text, "text"), (Theme.muted, "muted"),
                                   (Theme.subtle, "subtle"), (Theme.accent, "accent"),
                                   (Theme.attention, "attention"), (Theme.danger, "danger"),
                                   (Theme.needsYou, "needsYou")] {
                for (ground, groundName) in [(Theme.canvas, "canvas"), (Theme.card, "card"),
                                             (Theme.surface, "surface"), (Theme.raised, "raised")] {
                    XCTAssertGreaterThanOrEqual(
                        contrast(rgba(ink, light), rgba(ground, light)), 4.5,
                        "\(inkName) on \(groundName), more \(more)")
                }
            }
            XCTAssertGreaterThanOrEqual(
                contrast(rgba(Theme.onNeedsYou, light), rgba(Theme.needsYou, light)), 4.5)
            XCTAssertGreaterThanOrEqual(
                contrast(rgba(Theme.accentInk, light), rgba(Theme.accent, light)), 4.5)
        }
    }

    func testAlarmIsStillDangerAndStillDestructive() {
        XCTAssertEqual(Theme.alarm, Theme.danger)
        XCTAssertEqual(AlarmOutline(variant: .danger).color, Theme.danger)
        XCTAssertEqual(AlarmOutline(color: Theme.alarm).color, Theme.danger)
        XCTAssertNotEqual(AlarmOutline(variant: .secondary).color, Theme.danger)
    }

    /// The six monitor tints on the monitor's own ground, the work line's
    /// 0.85 included, and the name under it on the page.
    func testTheMonitorTintsReadOnTheirScreen() {
        let banners = ["SECURITY", "AUDIT", "INTEGRATION", "REVIEW", "VERIF", "SCOUT"]
            .map { AgentBanner(role: $0) }
        XCTAssertEqual(Set(banners.map { "\($0.tint)" }).count, 6)
        for more in [false, true] {
            let light = traits(.light, more: more)
            let screen = over(rgba(Theme.screen, light), rgba(Theme.canvas, light))
            for banner in banners {
                let (r, g, b) = banner.tint
                let tint = Color(red: r, green: g, blue: b)
                let ink = rgba(tint, light)
                XCTAssertGreaterThanOrEqual(contrast(ink, screen), 4.5, banner.role)
                var work = ink
                work.a = 0.85
                XCTAssertGreaterThanOrEqual(contrast(work, screen), 4.5, "\(banner.role) work")
                XCTAssertGreaterThanOrEqual(
                    contrast(rgba(Theme.page(tint), light), rgba(Theme.canvas, light)), 4.5,
                    "\(banner.role) name")
                // Dark keeps the tint itself.
                XCTAssertEqual(rgba(Theme.page(tint), traits(.dark)), ink)
            }
        }
        XCTAssertEqual(rgba(Theme.screen, traits(.dark)).a, 0.55, accuracy: 0.01)
        XCTAssertEqual(rgba(Theme.screen, traits(.dark)),
                       rgba(Color.black.opacity(0.55), traits(.dark)))
    }

    func testTheGlassAndTheTypingFollowTheLook() {
        let dark = traits(.dark), light = traits(.light)
        for (name, drawn, was) in [
            ("smoke", Glass.smoke, SignalTokens.canvas.opacity(0.55)),
            ("well", GlassTint.well.color!,
             Color.black.opacity(Double(SignalTokens.Glass.tintWell) / 100)),
            ("accent", GlassTint.accent.color!,
             SignalTokens.accent.opacity(Double(SignalTokens.Glass.tintAccent) / 100))] {
            XCTAssertEqual(rgba(drawn, dark), rgba(was, dark), name)
            XCTAssertNotEqual(rgba(drawn, light), rgba(drawn, dark), name)
        }
        XCTAssertEqual(rgba(Glass.smoke, light),
                       rgba(Look.glassSmoke.color(.light, moreContrast: false), light))
        XCTAssertEqual(rgba(Glass.deepGreen, light),
                       rgba(Look.glassFill.color(.light, moreContrast: false), light))
        XCTAssertEqual(rgba(GlassTint.accent.color!, light),
                       rgba(Look.accentSoft.color(.light, moreContrast: false), light))
        XCTAssertEqual(rgba(CyberInk.cursor, light),
                       rgba(Look.accent.color(.light, moreContrast: false), light))
        XCTAssertEqual(rgba(CyberInk.rain, light), rgba(CyberInk.cursor, light))
        XCTAssertEqual(rgba(CyberInk.trail, light),
                       rgba(Look.muted.color(.light, moreContrast: false), light))
        XCTAssertEqual(rgba(CyberInk.head, light),
                       rgba(Look.text.color(.light, moreContrast: false), light))
        XCTAssertEqual(rgba(CyberInk.head, dark), rgba(UIColor.white, dark))
        XCTAssertEqual(rgba(CyberInk.cursor, dark),
                       rgba(UIColor(red: 0x50 / 255, green: 0xe0 / 255, blue: 0x80 / 255,
                                    alpha: 1), dark))
    }

    /// A colour resolved too early would keep the look of that moment.
    func testTheRefreshControlsTintStillFollowsTheLook() {
        let tint = UIColor(Theme.phosphor)
        XCTAssertNotEqual(rgba(tint, traits(.light)), rgba(tint, traits(.dark)))
    }

    // MARK: - the places that stay dark

    private func hosted(_ view: some View, then: (UIWindow) throws -> Void) throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let before = scene.windows.first(where: \.isKeyWindow)
        let window = UIWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = .light
        window.rootViewController = UIHostingController(rootView: view)
        window.makeKeyAndVisible()
        defer {
            window.isHidden = true
            window.rootViewController = nil
            before?.makeKey()
        }
        RunLoop.main.run(until: Date().addingTimeInterval(1.0))
        try then(window)
    }

    private func all<T: UIView>(_ type: T.Type, in view: UIView,
                                subviews: Bool = false) -> [T] {
        if let found = view as? T, !subviews { return [found] }
        return ((view as? T).map { [$0] } ?? [])
            + view.subviews.flatMap { all(type, in: $0, subviews: subviews) }
    }

    /// The colour drawn at a point of the window.
    private func drawn(_ window: UIWindow, at point: CGPoint) throws -> RGBA {
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.preferredRange = .standard
        let image = UIGraphicsImageRenderer(bounds: window.bounds, format: format).image { _ in
            _ = window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        let cg = try XCTUnwrap(image.cgImage?.cropping(to: CGRect(origin: point,
                                                                 size: CGSize(width: 1, height: 1))))
        var bytes = [UInt8](repeating: 0, count: 4)
        bytes.withUnsafeMutableBytes { buffer in
            let context = CGContext(data: buffer.baseAddress, width: 1, height: 1,
                                    bitsPerComponent: 8, bytesPerRow: 4,
                                    space: CGColorSpaceCreateDeviceRGB(),
                                    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
            context?.draw(cg, in: CGRect(x: 0, y: 0, width: 1, height: 1))
        }
        return RGBA(r: Double(bytes[0]) / 255, g: Double(bytes[1]) / 255,
                    b: Double(bytes[2]) / 255, a: 1)
    }

    func testTheTerminalPaneStaysDarkInALightWindow() throws {
        let client = PhoneClient()
        client.snapshot.board.terminalStreamSupported = true
        let agent = try JSONDecoder().decode(Agent.self, from: Data(
            #"{"session_id":"sample","nickname":"Mira"}"#.utf8))
        try hosted(PhoneTerminalPane(agent: agent, client: client, keyboardOnOpen: false)) { window in
            // By class name: only `TerminalFramingTests` links SwiftTerm.
            let terminals = all(UIView.self, in: window, subviews: true)
                .filter { String(describing: type(of: $0)) == "TerminalView" }
            XCTAssertFalse(terminals.isEmpty, "no terminal view was hosted")
            for view in terminals {
                XCTAssertEqual(view.traitCollection.userInterfaceStyle, .dark)
            }
            // The header's ground, drawn from the SwiftUI content.
            let header = try drawn(window, at: CGPoint(x: 4, y: window.safeAreaInsets.top + 4))
            XCTAssertLessThan(luminance(header), 0.05, "header is light: \(header)")
        }
    }

    func testThePicturePopupStaysDarkInALightWindow() throws {
        let client = PhoneClient()
        var preview = ImagePreview()
        preview.available = true
        preview.format = "png"
        preview.width = 40
        preview.height = 20
        preview.data = UIGraphicsImageRenderer(size: CGSize(width: 40, height: 20)).pngData {
            UIColor.gray.setFill()
            $0.fill(CGRect(x: 0, y: 0, width: 40, height: 20))
        }.base64EncodedString()
        client.imageMemo.put(preview, session: "s", path: "shot.png")
        let pick = PicturePick(sessionId: "s", path: "shot.png")
        try hosted(PicturePopup(client: client, pick: pick)) { window in
            let pictures = all(UIScrollView.self, in: window)
            XCTAssertFalse(pictures.isEmpty, "no picture view was hosted")
            for view in pictures {
                XCTAssertEqual(view.traitCollection.userInterfaceStyle, .dark)
            }
            let ground = try drawn(window, at: CGPoint(x: 4, y: window.safeAreaInsets.top + 4))
            XCTAssertLessThan(luminance(ground), 0.05, "ground is light: \(ground)")
        }
    }
}
