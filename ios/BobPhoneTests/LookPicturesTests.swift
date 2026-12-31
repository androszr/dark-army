import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// The looks a picture set takes, set on its own window, so no setting of the
/// simulated phone is changed: `simctl ui` breaks CoreSimulator on a busy Mac.
/// Every set behind the picture tool calls `dress` before it shows a window.
@MainActor
enum LookVariant {
    nonisolated static var name: String {
        ProcessInfo.processInfo.environment["DARK_ARMY_LOOK_VARIANT"] ?? "glass"
    }

    static func dress(_ window: UIWindow, _ variant: String = name) {
        if variant == "contrast" { window.traitOverrides.accessibilityContrast = .high }
        if variant == "text" {
            window.traitOverrides.preferredContentSizeCategory = .accessibilityExtraExtraExtraLarge
            large = window
            _ = swapMetrics
        }
    }

    private static weak var large: UIWindow?

    /// A large window is up: the next test's windows get the real sizes.
    fileprivate static var isLargeUp: Bool { large.map { !$0.isHidden } ?? false }

    /// `Theme.prose` and `Theme.mono` size themselves by
    /// `UIFontMetrics.scaledValue(for:)`, which follows the device's setting
    /// and not a window's, so it is swapped, once, for the whole test run.
    private static let swapMetrics: Void = {
        let real = #selector(
            UIFontMetrics.scaledValue(for:) as (UIFontMetrics) -> (CGFloat) -> CGFloat)
        guard let from = class_getInstanceMethod(UIFontMetrics.self, real),
              let to = class_getInstanceMethod(
                UIFontMetrics.self, #selector(UIFontMetrics.lookScaledValue(for:)))
        else { return }
        method_exchangeImplementations(from, to)
    }()
}

private extension UIFontMetrics {
    /// After the swap the call to itself below reaches the real one.
    @objc func lookScaledValue(for value: CGFloat) -> CGFloat {
        guard Thread.isMainThread, MainActor.assumeIsolated({ LookVariant.isLargeUp })
        else { return lookScaledValue(for: value) }
        return scaledValue(for: value, compatibleWith: UITraitCollection(
            preferredContentSizeCategory: .accessibilityExtraExtraExtraLarge))
    }
}

/// Pictures of the New look page, for judging it beside the drawings
/// (`tools/phone_look_pictures.py`). Skipped unless `DARK_ARMY_LOOK_OUT` is
/// set (as `TEST_RUNNER_DARK_ARMY_LOOK_OUT`); `DARK_ARMY_LOOK_VARIANT` names
/// the run: `glass`, `solid`, `contrast` or `text`. The last two are set on
/// the window (`LookVariant`). The page takes no client and no pairing, so
/// nothing leaves the simulator.
@MainActor
final class LookPicturesTests: XCTestCase {

    private struct Shot {
        let name: String
        let part: NewLookView.Part
        var answer: String? = nil
        var asking = false
    }

    private let shots = [
        Shot(name: "ask", part: .ask),
        Shot(name: "ask-undo", part: .ask, answer: "open-meteo"),
        Shot(name: "act", part: .act),
        Shot(name: "act-question", part: .act, asking: true),
        Shot(name: "lists", part: .lists),
        Shot(name: "empty", part: .empty),
        Shot(name: "look", part: .look),
    ]

    /// How Profile presents the page: a cover over the app's dark root.
    private struct Presenter: View {
        let page: NewLookView
        @State private var shown = true
        var body: some View {
            Color.black.ignoresSafeArea()
                .fullScreenCover(isPresented: $shown) { page }
                .preferredColorScheme(.dark)
        }
    }

    func testRenderTheNewLook() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to draw the New look page.")
        }
        let variant = LookVariant.name
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        UIView.setAnimationsEnabled(false)
        defer { UIView.setAnimationsEnabled(true) }

        for light in [false, true] {
            for shot in shots {
                let page = NewLookView(
                    part: shot.part,
                    options: LookOptions(solidBars: variant == "solid"),
                    light: light, answer: shot.answer, asking: shot.asking)
                let window = UIWindow(windowScene: scene)
                window.windowLevel = .alert + 1
                window.rootViewController = UIHostingController(rootView: Presenter(page: page))
                LookVariant.dress(window, variant)
                window.makeKeyAndVisible()
                defer {
                    window.rootViewController?.dismiss(animated: false)
                    window.isHidden = true
                }
                wait(1.5)
                let stem = "\(shot.name)--\(light ? "light" : "dark")--\(variant)"
                let scroll = largestScroll(in: window)
                if variant == "text", let scroll {
                    XCTAssertLessThanOrEqual(scroll.contentSize.width,
                                             window.bounds.width + 0.5, stem)
                }
                let first = try draw(window, to: out.appendingPathComponent("\(stem).png"))
                if light {
                    // The canvas, at the left edge below the middle.
                    let pixel = sample(first, x: 3, y: window.bounds.height * 0.62)
                    if !shot.asking {
                        XCTAssertGreaterThan(pixel.reduce(0, +), 600, "\(stem) canvas \(pixel)")
                    }
                }
                if variant == "solid", !shot.asking {
                    // Inside the close button, beside its glyph: the solid bar.
                    let y = window.safeAreaInsets.top + LookTopBar.verticalPadding
                        + Look.Size.round / 2
                    let pixel = sample(first, x: Look.Size.edge + 7, y: y)
                    let bar = light ? [255, 255, 255] : [34, 48, 42]
                    for (found, want) in zip(pixel, bar) {
                        XCTAssertLessThanOrEqual(abs(found - want), 4, "\(stem) bar \(pixel)")
                    }
                }
                // Further pages of a screen that scrolls.
                guard let scroll, !shot.asking else { continue }
                let visible = scroll.bounds.height - scroll.adjustedContentInset.top
                    - scroll.adjustedContentInset.bottom
                guard visible > 100 else { continue }
                let end = scroll.contentSize.height - scroll.bounds.height
                    + scroll.adjustedContentInset.bottom
                var index = 2
                var offset = -scroll.adjustedContentInset.top
                while offset < end - 8, index <= 8 {
                    offset = min(offset + visible, end)
                    scroll.setContentOffset(CGPoint(x: 0, y: offset), animated: false)
                    wait(0.6)
                    try draw(window, to: out.appendingPathComponent("\(stem)-\(index).png"))
                    index += 1
                }
            }
        }
    }

    private func wait(_ seconds: TimeInterval) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }

    /// The page's vertical scroll view: the largest one that scrolls down.
    private func largestScroll(in window: UIWindow) -> UIScrollView? {
        var found: [UIScrollView] = []
        func walk(_ view: UIView) {
            if let scroll = view as? UIScrollView { found.append(scroll) }
            view.subviews.forEach(walk)
        }
        walk(window)
        return found.max { $0.bounds.height < $1.bounds.height }
    }

    @discardableResult
    private func draw(_ window: UIWindow, to url: URL) throws -> UIImage {
        let format = UIGraphicsImageRendererFormat()
        format.scale = window.screen.scale
        format.preferredRange = .standard
        let renderer = UIGraphicsImageRenderer(bounds: window.bounds, format: format)
        let image = renderer.image { _ in
            _ = window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        try XCTUnwrap(image.pngData()).write(to: url)
        return image
    }

    /// Red, green and blue at one point of the picture.
    private func sample(_ image: UIImage, x: CGFloat, y: CGFloat) -> [Int] {
        var pixel = [UInt8](repeating: 0, count: 4)
        guard let cg = image.cgImage,
              let crop = cg.cropping(to: CGRect(x: x * image.scale, y: y * image.scale,
                                                width: 1, height: 1)),
              let context = CGContext(data: &pixel, width: 1, height: 1,
                                      bitsPerComponent: 8, bytesPerRow: 4,
                                      space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else { return [0, 0, 0] }
        context.draw(crop, in: CGRect(x: 0, y: 0, width: 1, height: 1))
        return pixel.prefix(3).map(Int.init)
    }
}
