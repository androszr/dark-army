import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Pictures of the pages before the app opens, beside their drawings
/// (`tools/phone_look_pictures.py --test OutsidePictures`), skipped unless
/// `DARK_ARMY_LOOK_OUT` is set. Made-up data, nothing paired, nothing sent.
@MainActor
final class OutsidePicturesTests: XCTestCase {

    private enum Shot: String, CaseIterable {
        case lock, connecting, pairing
        case refused
        case cameraOff = "camera-off"
        case badCode = "bad-code"
        case notify = "notification-page"
        case unpaired = "un-paired"
    }

    func testRenderOutside() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to draw the pages outside the app.")
        }
        let variant = env["DARK_ARMY_LOOK_VARIANT"] ?? "glass"
        let out = URL(fileURLWithPath: outPath)
        // Every page in glass; three of them again in each other variant.
        let shots: [Shot] = variant == "glass" ? Shot.allCases : [.lock, .pairing, .notify]
        for shot in shots {
            for light in [false, true] {
                let window = try show(page(shot), scheme: light ? .light : .dark,
                                      solid: variant == "solid")
                RunLoop.main.run(until: Date().addingTimeInterval(1.5))
                let name = "\(shot.rawValue)--\(light ? "light" : "dark")--\(variant).png"
                try XCTUnwrap(picture(window).pngData()).write(to: out.appendingPathComponent(name))
                window.isHidden = true
                window.rootViewController = nil
            }
        }
    }

    private func page(_ shot: Shot) -> AnyView {
        switch shot {
        case .lock:
            return AnyView(LockedView(busy: false, error: "") {})
        case .connecting:
            return AnyView(ConnectingView(phase: "Trying home Wi-Fi", onRetry: {}))
        case .refused:
            var link = LinkAttempt()
            link.failures = 2
            return AnyView(ConnectingView(link: link, sentence: DoorRefusal.words,
                                          onRetry: {}, doorRefuses: true, onForget: {}))
        case .pairing:
            return AnyView(PairingView(store: PairingStore(),
                                       still: Image(systemName: "qrcode.viewfinder")))
        case .cameraOff:
            return AnyView(PairingView(store: PairingStore()))
        case .badCode:
            let store = PairingStore()
            store.error = ScanNote.expired
            return AnyView(PairingView(store: store,
                                       still: Image(systemName: "qrcode.viewfinder")))
        case .notify:
            return AnyView(NotifyAskView(turnOn: {}, notNow: {}))
        case .unpaired:
            return AnyView(GeometryReader { geometry in
                VStack(spacing: 0) {
                    Color.black.opacity(0.45)
                    UnpairedSheet {}
                        .frame(height: geometry.size.height / 2)
                        .background(Look.canvas)
                }
            }
            .ignoresSafeArea())
        }
    }

    private func show(_ view: AnyView, scheme: UIUserInterfaceStyle,
                      solid: Bool) throws -> UIWindow {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = scheme
        LookVariant.dress(window)
        window.rootViewController = UIHostingController(rootView: view
            .environment(\.lookOptions, LookOptions(solidBars: solid))
            .environment(\.signalGlassAllowed, !solid))
        window.makeKeyAndVisible()
        return window
    }

    private func picture(_ window: UIWindow) -> UIImage {
        let format = UIGraphicsImageRendererFormat()
        format.scale = window.screen.scale
        format.preferredRange = .standard
        return UIGraphicsImageRenderer(bounds: window.bounds, format: format).image { _ in
            _ = window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
    }
}
