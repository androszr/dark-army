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

    /// Fixtures are JSON, so one file draws the note an older build wrote
    /// (unknown keys ignored) and today's.
    private func decoded<T: Decodable>(_ type: T.Type, _ object: [String: Any]) throws -> T {
        try JSONDecoder().decode(type, from: JSONSerialization.data(withJSONObject: object))
    }

    /// Main's five-hour bar is stale beside a fresh one on the account the
    /// agents run on. A build that keeps no account writes Main's.
    private func bars(fresh: Bool) throws -> [[String: Any]] {
        let busy: [String: Any] = ["provider": "claude", "label": "5h", "percent": 61,
                                   "stale": false, "account": "bob", "window": "5 hours"]
        let main: [String: Any] = ["provider": "claude", "label": "5h", "percent": 0,
                                   "stale": true]
        let kept = try JSONEncoder().encode(decoded(FleetSummary.Bar.self, busy))
        let knows = String(decoding: kept, as: UTF8.self).contains("account")
        return [fresh && knows ? busy : main]
    }

    private let work = [("ledger", "Ledger", "Faster trail search on long routes"),
                        ("cipher", "Cipher", "Offline map tiles"),
                        ("vex", "Vex", "Export a ride as a file"),
                        ("relay", "Relay", "Quieter turn alerts")]

    private func rows(_ count: Int, waiting: Int) -> [[String: Any]] {
        work.prefix(count).enumerated().map { index, one in
            ["slug": one.0, "name": one.1, "doing": "trails \u{00B7} " + one.2,
             "project": "trails", "sessionId": one.0,
             "rule": index < waiting ? "alert" : "work"]
        }
    }

    private enum State { case permission, question, several, one, nobody, unread, old }

    private func note(_ state: State) throws -> FleetSummary {
        let asking = state == .permission || state == .question || state == .old
        let agents = state == .one ? 1 : (state == .nobody ? 0 : 4)
        let fleet = rows(agents, waiting: asking ? 3 : 0)
        var object: [String: Any] = [
            "needsYou": asking ? 3 : 0, "working": asking ? 1 : agents, "todo": 14,
            "generatedAt": state == .old ? Self.now - 7200 : Self.now,
            "bars": try bars(fresh: state != .unread),
            "fleet": fleet,
            "faces": fleet.isEmpty ? [["slug": "overwatch", "name": "Overwatch"]] : fleet,
            "stages": [["column": "prep", "name": "Prep", "count": 9],
                       ["column": "backlog", "name": "Backlog", "count": 5],
                       ["column": "in_progress", "name": "Run", "count": 3],
                       ["column": "done", "name": "Done", "count": 54, "warn": true]],
            "toReview": 8,
            "nextUp": [["id": "c1", "title": "Show the climb ahead", "queued": false],
                       ["id": "c2", "title": "Remember the last map", "queued": false],
                       ["id": "c3", "title": "Night colours for the map", "queued": true]],
            "chiefWaiting": 3,
        ]
        if asking {
            let question = state == .question
            object["top"] = ["kind": question ? "question" : "permission", "session_id": "ledger",
                             "request_id": question ? "" : "r1", "name": "Ledger",
                             "slug": "ledger", "tool_class": question ? "" : "bash",
                             "since": Self.now - 120]
        }
        return try decoded(FleetSummary.self, object)
    }

    private func card(_ kind: String) throws -> NeedsYouAttributes.ContentState {
        var object: [String: Any] = ["working": 4, "standing_by": 2, "updated_at": Self.now,
                                     "needs_you": 0]
        if !kind.isEmpty {
            object.merge(["nickname": "Ledger", "slug": "ledger", "kind": kind,
                          "work": "Faster trail search on long routes", "needs_you": 1,
                          "since": Self.now - 120, "session_id": "s-1"]) { $1 }
            if kind == "permission" {
                object["request_id"] = "r-1"
                object["tool_class"] = "bash"
            }
        }
        return try decoded(NeedsYouAttributes.ContentState.self, object)
    }

    private func chief(_ note: FleetSummary?) -> AnyView {
        let entry = ChiefTalkWidget.entries(note: note, now: Date())[0]
        return AnyView(ChiefTalkWidget.Face(waiting: entry.waiting, heard: entry.heard,
                                            old: entry.old))
    }

    private func shots() throws -> [(String, AnyView, CGSize)] {
        let small = CGSize(width: 170, height: 170)
        let medium = CGSize(width: 364, height: 170)
        let large = CGSize(width: 364, height: 382)
        let circle = CGSize(width: 76, height: 76)
        let wide = CGSize(width: 172, height: 76)
        let lock = CGSize(width: 364, height: 160)
        let states: [(String, State)] = [
            ("asking-permission", .permission), ("asking-question", .question),
            ("quiet-several", .several), ("quiet-one", .one), ("nobody", .nobody),
            ("no-limits", .unread), ("old", .old)]
        var out: [(String, AnyView, CGSize)] = []
        for (name, state) in states {
            let summary = try note(state)
            let stale = state == .old
            out.append(("small-\(name)",
                        AnyView(SmallFleetView(summary: summary, stale: stale)), small))
            out.append(("medium-\(name)", AnyView(MediumFleetView(
                summary: summary, stale: stale, face: summary.faces.first)), medium))
            out.append(("large-\(name)",
                        AnyView(LargeFleetView(summary: summary, stale: stale)), large))
        }
        out.append(("small-not-connected", AnyView(NotConnectedView()), small))
        out.append(("medium-not-connected", AnyView(NotConnectedView()), medium))
        out.append(("large-not-connected", AnyView(NotConnectedView()), large))
        for (name, state) in [("asking", State.permission), ("quiet", .several),
                              ("nobody", .nobody), ("old", .old)] {
            let summary = try note(state)
            out.append(("circle-\(name)", AnyView(CircularFleetView(
                summary: summary, stale: state == .old)), circle))
            out.append(("wide-\(name)", AnyView(WideFleetView(
                summary: summary, stale: state == .old)), wide))
        }
        out.append(("circle-not-connected", AnyView(CircularEmptyView()), circle))
        out.append(("wide-not-connected", AnyView(NotConnectedView(wide: true)), wide))
        var none = try note(.several)
        none.chiefWaiting = 0
        out.append(("chief-questions", chief(try note(.several)), small))
        out.append(("chief-none", chief(none), small))
        out.append(("chief-old", chief(try note(.old)), small))
        out.append(("chief-not-connected", chief(nil), small))
        for (name, kind, stale) in [("permission", "permission", false),
                                    ("question", "question", false), ("quiet", "", false),
                                    ("old-quiet", "", true), ("old-asking", "permission", true)] {
            var state = try card(kind)
            if stale { state.updatedAt = Self.now - 2400 }
            let view = AnyView(NeedsYouLockScreenView(state: state, stale: stale))
            out.append(("card-\(name)", view, lock))
            out.append(("island-expanded-\(name)", view, lock))
        }
        for (name, kind, stale) in [("asking", "permission", false), ("quiet", "", false),
                                    ("old", "", true)] {
            let state = try card(kind)
            out.append(("island-compact-\(name)", AnyView(HStack(spacing: 0) {
                IslandCompactLeading(state: state, stale: stale)
                Spacer(minLength: 0)
                IslandCompactTrailing(state: state, stale: stale)
            }.padding(.horizontal, 12).frame(width: 250, height: 37)), medium))
            out.append(("island-minimal-\(name)",
                        AnyView(IslandMinimal(state: state, stale: stale)), small))
        }
        return out
    }

    func testRenderTheTiles() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to draw the tiles.")
        }
        // The app's pictures draw the other variants; a tile has one.
        guard (env["DARK_ARMY_LOOK_VARIANT"] ?? "glass") == "glass" else { return }
        let out = URL(fileURLWithPath: outPath)
        for (shot, tile, size) in try shots() {
            // The system gives the cards no margin and an accessory almost none.
            let island = shot.hasPrefix("island")
            let bare = shot.hasPrefix("card") || island
            let accessory = shot.hasPrefix("wide") || shot.hasPrefix("circle")
            let padding: CGFloat = bare ? 0 : (accessory ? 4 : 14)
            let framed = tile
                .padding(padding)
                .frame(width: size.width, height: size.height)
                .background(island ? Color.black : WidgetTheme.bg)
                .clipShape(RoundedRectangle(cornerRadius: 24, style: .continuous))
            try picture(framed, size: size, style: .dark)
                .write(to: out.appendingPathComponent("\(shot)--dark--glass.png"))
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
