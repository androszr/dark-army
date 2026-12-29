import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// The new look's rules, colours and control sizes
/// (`docs/phone-contract.md`, *The new look's shared parts*).
@MainActor
final class LookRulesTests: XCTestCase {

    // MARK: - solid or glass

    func testEverySolidOrGlassCombination() {
        for bits in 0..<32 {
            let has = bits & 1 != 0
            let transparency = bits & 2 != 0
            let contrast = bits & 4 != 0
            let classic = bits & 8 != 0
            let forced = bits & 16 != 0
            XCTAssertEqual(
                LookRules.solid(systemHasGlass: has, reduceTransparency: transparency,
                                moreContrast: contrast, classic: classic, forced: forced),
                !has || transparency || contrast || classic || forced, "case \(bits)")
        }
    }

    // MARK: - the wait

    func testUndoWait() {
        XCTAssertEqual(LookRules.undoWait(expiresIn: nil, seconds: 5), 5)
        XCTAssertEqual(LookRules.undoWait(expiresIn: 9, seconds: 5), 0)
        XCTAssertEqual(LookRules.undoWait(expiresIn: 10, seconds: 5), 0)
        XCTAssertEqual(LookRules.undoWait(expiresIn: 11, seconds: 5), 5)
        XCTAssertEqual(LookRules.undoWait(expiresIn: 60, seconds: 5), 5)
    }

    func testSecondsLeftNeverBelowZero() {
        let start = Date(timeIntervalSince1970: 1_000)
        func left(_ after: TimeInterval) -> Int {
            LookRules.undoLeft(since: start, now: start.addingTimeInterval(after), seconds: 5)
        }
        XCTAssertEqual(left(0), 5)
        XCTAssertEqual(left(0.5), 5)
        XCTAssertEqual(left(4.5), 1)
        XCTAssertEqual(left(5), 0)
        XCTAssertEqual(left(100), 0)
        XCTAssertEqual(left(-3), 5)
    }

    // MARK: - colours

    private func rgba(_ color: Color) -> [Int] {
        var r: CGFloat = 0, g: CGFloat = 0, b: CGFloat = 0, a: CGFloat = 0
        UIColor(color).getRed(&r, green: &g, blue: &b, alpha: &a)
        return [r, g, b].map { Int(($0 * 255).rounded()) } + [Int((a * 100).rounded())]
    }

    private func expected(_ hex: UInt32, _ percent: Int = 100) -> [Int] {
        [Int((hex >> 16) & 0xFF), Int((hex >> 8) & 0xFF), Int(hex & 0xFF), percent]
    }

    /// name: dark, light, dark with more contrast, light with more contrast.
    private let colours: [(String, LookColor, [UInt32])] = [
        ("canvas", Look.canvas, [0x0A0F0D, 0xEEF3EE, 0x000000, 0xFFFFFF]),
        ("glow", Look.glow, [0x10201A, 0xD3E8D8, 0x000000, 0xFFFFFF]),
        ("card", Look.card, [0x16201B, 0xFFFFFF, 0x16201B, 0xFFFFFF]),
        ("raised", Look.raised, [0x1F2B25, 0xE8EEE9, 0x1F2B25, 0xE8EEE9]),
        ("bar", Look.bar, [0x22302A, 0xFFFFFF, 0x111A16, 0xFFFFFF]),
        ("text", Look.text, [0xF1F6F2, 0x0E1B14, 0xF1F6F2, 0x0A140F]),
        ("muted", Look.muted, [0xA9B8AE, 0x4C5E54, 0xD5E2D9, 0x2F3F36]),
        ("subtle", Look.subtle, [0x84958A, 0x5A6C61, 0xC2D1C7, 0x3D4D44]),
        ("accent", Look.accent, [0x9BE8A8, 0x156B37, 0xB6F7C1, 0x0E5529]),
        ("accentInk", Look.accentInk, [0x07170C, 0xFFFFFF, 0x07170C, 0xFFFFFF]),
        ("needsYou", Look.needsYou, [0xFF7A6D, 0xAE2B1F, 0xFF9A90, 0x931F14]),
        ("needsFill", Look.needsFill, [0xB93A2D, 0xB93A2D, 0xB3261E, 0x931F14]),
        ("needsFillInk", Look.needsFillInk, [0xFFFFFF, 0xFFFFFF, 0xFFFFFF, 0xFFFFFF]),
        ("warning", Look.warning, [0xF2C078, 0x805305, 0xF2C078, 0x653F02]),
        ("danger", Look.danger, [0xFF9898, 0xB3261E, 0xFF9898, 0x8F1812]),
    ]

    func testEveryColourInBothSchemesAndBothContrasts() {
        for (name, colour, hexes) in colours {
            XCTAssertEqual(rgba(colour.color(.dark, moreContrast: false)), expected(hexes[0]), name)
            XCTAssertEqual(rgba(colour.color(.light, moreContrast: false)), expected(hexes[1]), name)
            XCTAssertEqual(rgba(colour.color(.dark, moreContrast: true)), expected(hexes[2]), name)
            XCTAssertEqual(rgba(colour.color(.light, moreContrast: true)), expected(hexes[3]), name)
        }
    }

    func testEveryFillCarriesItsPercent() {
        XCTAssertEqual(rgba(Look.line.color(.dark, moreContrast: false)), expected(0xFFFFFF, 8))
        XCTAssertEqual(rgba(Look.line.color(.light, moreContrast: true)), expected(0x0E1B14, 55))
        XCTAssertEqual(rgba(Look.glassFill.color(.light, moreContrast: false)), expected(0x0A2816, 7))
        XCTAssertEqual(rgba(Look.glassSmoke.color(.dark, moreContrast: false)), expected(0x10201A, 72))
        XCTAssertEqual(rgba(Look.accentSoft.color(.dark, moreContrast: false)), expected(0x9BE8A8, 14))
        XCTAssertEqual(rgba(Look.needsSoft.color(.light, moreContrast: false)), expected(0xAE2B1F, 11))
        XCTAssertEqual(rgba(Look.warningSoft.color(.dark, moreContrast: true)), expected(0xF2C078, 15))
    }

    func testTheEnvironmentPicksTheSet() {
        var environment = EnvironmentValues()
        environment.colorScheme = .light
        XCTAssertEqual(rgba(Look.canvas.color(in: environment)), expected(0xEEF3EE))
        environment.lookOptions = LookOptions(moreContrast: true)
        XCTAssertEqual(rgba(Look.canvas.color(in: environment)), expected(0xFFFFFF))
        XCTAssertEqual(rgba(Look.canvas.resolve(in: environment)), expected(0xFFFFFF))
    }

    // MARK: - type

    func testProseWithoutAStyleIsUnchanged() {
        let scaled = UIFontMetrics(forTextStyle: .body).scaledValue(for: 20)
        XCTAssertEqual(Theme.prose(20), .system(size: scaled, weight: .regular, design: .default))
        let title = UIFontMetrics(forTextStyle: .largeTitle).scaledValue(for: 33)
        XCTAssertEqual(Theme.prose(33, weight: .bold, as: .largeTitle),
                       .system(size: title, weight: .bold, design: .default))
    }

    // MARK: - Undo and the second press

    /// Past the wait, then up to ten seconds more for a send that is due: a
    /// busy CI runner fires the timer late.
    private func settle(until done: () -> Bool = { true }) async {
        try? await Task.sleep(nanoseconds: UInt64((PhoneUndo.seconds + 0.5) * 1_000_000_000))
        for _ in 0..<100 where !done() {
            try? await Task.sleep(nanoseconds: 100_000_000)
        }
    }

    /// Three bars of their own share one wait: what was undone, replaced or
    /// already sent is not sent when the time is up.
    func testASecondPressSendsTheFirstOnceAndFlushSendsOnce() async {
        let undone = LookPresses()
        var dropped = 0
        undone.press(id: "a", words: "Sample") { dropped += 1 }
        XCTAssertEqual(undone.current?.id, "a")
        undone.undo()
        XCTAssertNil(undone.current)

        // A second press sends the first once, and flush sends once.
        let presses = LookPresses()
        var first = 0, second = 0
        presses.press(id: "a", words: "One") { first += 1 }
        presses.press(id: "b", words: "Two") { second += 1 }
        XCTAssertEqual(first, 1)
        XCTAssertEqual(second, 0)
        XCTAssertEqual(presses.current?.id, "b")
        presses.flush()
        presses.flush()
        XCTAssertNil(presses.current)
        XCTAssertEqual(second, 1)

        // The same id about to expire goes at once and still drops the first.
        let expiring = LookPresses()
        var replaced = 0, urgent = 0
        expiring.press(id: "a", words: "One") { replaced += 1 }
        expiring.press(id: "a", words: "Two", expiresIn: 9) { urgent += 1 }
        XCTAssertEqual(urgent, 1)
        XCTAssertNil(expiring.current)

        await settle()
        XCTAssertEqual(dropped, 0)
        XCTAssertEqual(first, 1)
        XCTAssertEqual(second, 1)
        XCTAssertEqual(replaced, 0)
        XCTAssertEqual(urgent, 1)
    }

    func testTheSameIdPressedAgainDropsTheFirstAndTheWaitSendsTheSecond() async {
        // The app's own press waits the five seconds Undo stands; the course of
        // events below is the same at any wait.
        let own = Mirror(reflecting: LookPresses()).descendant("hold") as? VerdictHold
        XCTAssertEqual(own?.seconds, 5)
        let presses = LookPresses(hold: VerdictHold(seconds: 0.05))
        var first = 0, second = 0
        presses.press(id: "a", words: "One") { first += 1 }
        presses.press(id: "a", words: "Two", expiresIn: 60) { second += 1 }
        XCTAssertEqual(first, 0)
        XCTAssertEqual(second, 0)
        XCTAssertEqual(presses.current?.words, "Two")
        for _ in 0..<1_000 where second == 0 { try? await Task.sleep(nanoseconds: 10_000_000) }
        try? await Task.sleep(nanoseconds: 100_000_000)
        XCTAssertEqual(first, 0)
        XCTAssertEqual(second, 1)
        XCTAssertNil(presses.current)
    }

    // MARK: - the cover's Light

    private final class Cover: ObservableObject {
        @Published var shown = true
        var scheme: ColorScheme?
    }

    private struct Probe: View {
        let cover: Cover
        @Environment(\.colorScheme) private var scheme

        var body: some View {
            let _ = (cover.scheme = scheme)
            Color(uiColor: .systemBackground).ignoresSafeArea()
        }
    }

    private struct Root: View {
        @ObservedObject var cover: Cover

        var body: some View {
            Probe(cover: cover)
                .fullScreenCover(isPresented: $cover.shown) { NewLookView(light: true) }
                .preferredColorScheme(.dark)
        }
    }

    func testTheAppIsDarkAgainAfterALightPageCloses() throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let cover = Cover()
        let window = UIWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        let host = UIHostingController(rootView: Root(cover: cover))
        window.rootViewController = host
        window.makeKeyAndVisible()
        defer { window.isHidden = true }
        // Up to 15 seconds each: a CI runner presents slowly.
        func wait(until done: () -> Bool) {
            let limit = Date().addingTimeInterval(15)
            while !done(), Date() < limit {
                RunLoop.main.run(until: Date().addingTimeInterval(0.1))
            }
        }
        wait { host.presentedViewController?.traitCollection.userInterfaceStyle == .light }
        let page = try XCTUnwrap(host.presentedViewController, "the page never opened")
        XCTAssertEqual(page.traitCollection.userInterfaceStyle, .light,
                       "the page never turned light, so closing it proves nothing")
        cover.shown = false
        wait {
            host.presentedViewController == nil && cover.scheme == .dark
                && host.traitCollection.userInterfaceStyle == .dark
                && window.traitCollection.userInterfaceStyle == .dark
        }
        XCTAssertNil(host.presentedViewController)
        XCTAssertEqual(cover.scheme, .dark)
        XCTAssertEqual(host.traitCollection.userInterfaceStyle, .dark)
        XCTAssertEqual(window.traitCollection.userInterfaceStyle, .dark)
    }

    // MARK: - bars over a page that stays dark

    func testBarsOverADarkPageWearTheAppsLookAndAreSolidOnlyInLight() {
        XCTAssertTrue(LookOptions().overDark(app: .light).solidBars)
        XCTAssertEqual(LookOptions().overDark(app: .dark), LookOptions())
        let more = LookOptions(solidBars: false, moreContrast: true)
        XCTAssertTrue(more.overDark(app: .light).moreContrast)
        XCTAssertEqual(more.overDark(app: .dark), more)

        struct Seen: View {
            @Environment(\.colorScheme) var scheme
            @Environment(\.lookOptions) var options
            let note: (ColorScheme, Bool) -> Void
            var body: some View {
                note(scheme, options.solidBars)
                return Color.clear
            }
        }
        for app in [ColorScheme.light, .dark] {
            var seen: (ColorScheme, Bool)?
            // Drawn, not measured: a view that only takes what it is offered
            // can be measured without its body being read.
            _ = ImageRenderer(content: Seen { seen = ($0, $1) }.lookBarsOverDark(app: app)
                .environment(\.colorScheme, .dark).frame(width: 20, height: 20)).uiImage
            XCTAssertEqual(seen?.0, app)
            XCTAssertEqual(seen?.1, app == .light)
        }
    }

    // MARK: - sizes

    private func size<V: View>(_ view: V) -> CGSize {
        UIHostingController(rootView: view).sizeThatFits(in: CGSize(width: 370, height: 2_000))
    }

    func testEveryControlIsAtLeastFortyFourPoints() {
        let verb = LookVerb(id: "v", title: "Go", role: .main) {}
        let option = LookOption(id: "o", label: "Yes", detail: "", recommended: false)
        let controls: [(String, AnyView)] = [
            ("main", AnyView(Button("A") {}.buttonStyle(.look(.main)))),
            ("main small", AnyView(Button("A") {}.buttonStyle(.look(.main, .small)))),
            ("plain small", AnyView(Button("A") {}.buttonStyle(.look(.plain, .small)))),
            ("destructive", AnyView(Button("A") {}.buttonStyle(.look(.destructive, wide: true)))),
            ("segments", AnyView(LookSegments(items: [("a", "A"), ("b", "B")],
                                              choice: .constant("a")))),
            ("round", AnyView(LookRoundButton(symbol: "plus", label: "Add") {})),
            ("pill", AnyView(LookPillView(pill: LookPill(kind: .clear) {}))),
            ("verbs", AnyView(LookActionBar(state: .verbs(main: verb, more: [verb])))),
            ("waiting", AnyView(LookActionBar(state: .waiting(words: "Later")))),
            ("holding", AnyView(LookUndoBar(words: "Sent", since: Date()) {})),
            ("option", AnyView(LookOptionButton(option: option, look: .plain) {})),
            ("row", AnyView(LookRow(symbol: "star", title: "A", detail: "", opens: {}))),
        ]
        for (name, control) in controls {
            let fitted = size(control)
            XCTAssertGreaterThanOrEqual(fitted.height, 44, name)
            XCTAssertGreaterThanOrEqual(fitted.width, 44, name)
        }
    }
}
