import SwiftUI
import UIKit
import XCTest

/// Pictures of the tiles and the Lock Screen card, skipped unless
/// `DARK_ARMY_LOOK_OUT` is set (`tools/phone_look_pictures.py`). Each on a
/// dark and on a light iPhone: a tile is dark in both appearances
/// (`WidgetTileTests` compares them). Drawn in a window, because glass is
/// missing from an offscreen render. Made-up data throughout.
@MainActor
final class OutsideTilePicturesTests: XCTestCase {

    private static let now = Date().timeIntervalSince1970

    private var faces: [FleetSummary.Face] {
        [("ledger", "Ledger", "alert"), ("cipher", "Cipher", "work"),
         ("vex", "Vex", "work"), ("relay", "Relay", "work")].map {
            FleetSummary.Face(slug: $0.0, name: $0.1, doing: "Faster trail search",
                              rule: $0.2, sessionId: $0.0)
        }
    }

    private var asking: FleetSummary {
        var note = FleetSummary(needsYou: 3, working: 4, generatedAt: Self.now,
                                faces: faces, fleet: faces)
        note.top = FleetSummary.Top(kind: "permission", sessionId: "ledger", requestId: "r1",
                                    name: "Ledger", slug: "ledger", toolClass: "bash",
                                    since: Self.now - 120)
        return note
    }

    private var quiet: FleetSummary {
        FleetSummary(working: 4, generatedAt: Self.now,
                     bars: [FleetSummary.Bar(provider: "claude", label: "5h",
                                             percent: 34, stale: false)],
                     faces: faces.map {
                         FleetSummary.Face(slug: $0.slug, name: $0.name, rule: "work")
                     })
    }

    private var card: NeedsYouAttributes.ContentState {
        .init(nickname: "Ledger", slug: "ledger", kind: "permission", work: "Run the tests",
              since: Self.now - 120, sessionId: "s-1", requestId: "r-1", toolClass: "bash",
              working: 3, needsYou: 1, standingBy: 0, updatedAt: Self.now)
    }

    func testRenderTheTiles() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to draw the tiles.")
        }
        // The app's pictures draw the other variants; a tile has one.
        guard (env["DARK_ARMY_LOOK_VARIANT"] ?? "glass") == "glass" else { return }
        var old = asking
        old.generatedAt = Self.now - 7200
        let small = CGSize(width: 170, height: 170)
        let medium = CGSize(width: 364, height: 170)
        let lockCard = CGSize(width: 364, height: 160)
        let shots: [(String, AnyView, CGSize)] = [
            ("small-asking", AnyView(SmallFleetView(summary: asking, stale: false)), small),
            ("medium-asking", AnyView(MediumFleetView(summary: asking, stale: false,
                                                      face: faces.first)), medium),
            ("large-asking", AnyView(LargeFleetView(summary: asking, stale: false)),
             CGSize(width: 364, height: 382)),
            ("small-quiet", AnyView(SmallFleetView(summary: quiet, stale: false)), small),
            ("medium-quiet", AnyView(MediumFleetView(summary: quiet, stale: false,
                                                     face: quiet.faces.first)), medium),
            ("old-numbers", AnyView(MediumFleetView(summary: old, stale: true, face: nil)), medium),
            ("not-connected", AnyView(NotConnectedView()), medium),
            ("circle", AnyView(CircularFleetView(summary: asking, stale: false)),
             CGSize(width: 76, height: 76)),
            ("wide", AnyView(WideFleetView(summary: asking, stale: false)),
             CGSize(width: 172, height: 76)),
            ("chief", AnyView(ChiefTalkWidget.Face(waiting: 3)), small),
            ("card-asking", AnyView(NeedsYouLockScreenView(state: card, stale: false)), lockCard),
            ("card-quiet", AnyView(NeedsYouLockScreenView(
                state: .init(working: 4, needsYou: 0, standingBy: 2, updatedAt: Self.now),
                stale: false)), lockCard),
            ("island-expanded", AnyView(NeedsYouLockScreenView(state: card, stale: false)),
             lockCard),
        ]
        let out = URL(fileURLWithPath: outPath)
        for (shot, tile, size) in shots {
            // The system gives the cards no margin and an accessory almost none.
            let bare = shot.hasPrefix("card") || shot.hasPrefix("island")
            let padding: CGFloat = bare ? 0 : (shot == "wide" || shot == "circle" ? 4 : 14)
            let framed = tile
                .padding(padding)
                .frame(width: size.width, height: size.height)
                .background(shot.hasPrefix("island") ? Color.black : WidgetTheme.bg)
                .clipShape(RoundedRectangle(cornerRadius: 24, style: .continuous))
            for (scheme, style) in [("dark", UIUserInterfaceStyle.dark), ("light", .light)] {
                try picture(framed, size: size, style: style)
                    .write(to: out.appendingPathComponent("\(shot)--\(scheme)--glass.png"))
            }
        }
    }

    private func picture(_ view: some View, size: CGSize,
                         style: UIUserInterfaceStyle) throws -> Data {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(origin: .zero, size: size)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = style
        let host = UIHostingController(rootView: view.ignoresSafeArea())
        window.rootViewController = host
        window.makeKeyAndVisible()
        defer {
            window.isHidden = true
            window.rootViewController = nil
        }
        RunLoop.main.run(until: Date().addingTimeInterval(1.0))
        let format = UIGraphicsImageRendererFormat()
        format.scale = window.screen.scale
        format.preferredRange = .standard
        let image = UIGraphicsImageRenderer(bounds: window.bounds, format: format).image { _ in
            _ = window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        return try XCTUnwrap(image.pngData())
    }
}
