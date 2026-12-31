import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// The fade and the fitted question sheet, always; and pictures of the tabs,
/// the Menu, the search and the top bar's states beside their drawings
/// (`tools/phone_look_pictures.py --test TabsPicturesTests`), skipped unless
/// `DARK_ARMY_LOOK_OUT` is set. The client is never started and nothing is
/// paired, so nothing leaves the simulator.
@MainActor
final class TabsPicturesTests: XCTestCase {

    // MARK: - the fade

    private final class Frames {
        var first = CGRect.zero
        var second = CGRect.zero
    }

    private struct FadePage: View {
        let frames: Frames
        let solid: Bool
        var body: some View {
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    line { frames.first = $0 }
                    Color.clear.frame(height: 76)
                    line { frames.second = $0 }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, Look.Size.edge)
            }
            .background(Look.canvas)
            .lookBars(top: { LookTopBar(lead: .menu {}) }, bottom: { EmptyView() })
            .environment(\.lookOptions, LookOptions(solidBars: solid))
        }

        private func line(_ told: @escaping (CGRect) -> Void) -> some View {
            Text("HHHHHHHHHH")
                .font(.system(size: 17, weight: .bold))
                .foregroundStyle(Look.text)
                .frame(height: 24)
                .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { told($0) }
        }
    }

    func testTheFadeNeverLiesOnTheFirstLine() throws {
        for scheme in [UIUserInterfaceStyle.dark, .light] {
            for solid in [false, true] {
                let frames = Frames()
                let window = try show(FadePage(frames: frames, solid: solid), scheme: scheme)
                defer { close(window) }
                wait(1.0)
                let image = picture(window)
                let first = strongestInk(image, in: frames.first)
                let second = strongestInk(image, in: frames.second)
                XCTAssertGreaterThan(second, 100, "no ink found")
                XCTAssertLessThanOrEqual(abs(first - second), 8,
                    "\(scheme.rawValue) solid \(solid): \(first) against \(second)")
            }
        }
    }

    // MARK: - the fitted question

    private struct AskPage: View {
        let ask: LookAsk
        @State private var shown: LookAsk?
        var body: some View {
            Look.canvas.color(.dark, moreContrast: false)
                .ignoresSafeArea()
                .lookAsk($shown)
                .onAppear { shown = ask }
        }
    }

    private func measureAsk(detail: String, largest: Bool) throws -> (gap: CGFloat, height: CGFloat) {
        let ask = LookAsk(id: "q", title: "Remove this card?", detail: detail,
                          act: "Remove card", keep: "Keep it") {}
        // The size is set either way: the pictures' `text` run turns the
        // simulator's own up.
        let window = try show(AskPage(ask: ask), scheme: .dark,
                              size: largest ? .accessibilityExtraExtraExtraLarge : .large)
        defer { close(window) }
        wait(2.0)
        let sheet = try XCTUnwrap(window.rootViewController?.presentedViewController?.view)
        if largest, let scroll = scrolls(in: sheet).first {
            let end = scroll.contentSize.height - scroll.bounds.height
                + scroll.adjustedContentInset.bottom
            scroll.setContentOffset(CGPoint(x: 0, y: max(0, end)), animated: false)
            wait(0.8)
        }
        let frame = sheet.convert(sheet.bounds, to: window)
        let image = picture(window)
        // Up from the sheet's lower edge to the accent fill of the last button.
        let accent = Look.accent.color(.dark, moreContrast: false)
        var r: CGFloat = 0, g: CGFloat = 0, b: CGFloat = 0, a: CGFloat = 0
        UIColor(accent).getRed(&r, green: &g, blue: &b, alpha: &a)
        let want = [Int(r * 255), Int(g * 255), Int(b * 255)]
        let x = frame.minX + Look.Size.edge + 24
        var y = min(frame.maxY, window.bounds.maxY) - 1
        while y > frame.minY {
            let found = sample(image, x: x, y: y)
            if zip(found, want).allSatisfy({ abs($0 - $1) <= 30 }) { break }
            y -= 1
        }
        XCTAssertGreaterThan(y, frame.minY, "the last button was not found")
        return (min(frame.maxY, window.bounds.maxY) - (y + 1), frame.height)
    }

    func testTheQuestionSheetIsAsTallAsItsWords() throws {
        // The pictures' `text` run turns the whole simulator up, and a sheet
        // takes its size from there: this measures at an ordinary size only.
        try XCTSkipIf(UIApplication.shared.preferredContentSizeCategory.isAccessibilityCategory,
                      "measured at an ordinary text size")
        let short = try measureAsk(detail: "It leaves the board.", largest: false)
        let long = try measureAsk(detail: String(repeating: "It leaves the board for good. ",
                                                 count: 6), largest: false)
        let inset = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first?.windows.first).safeAreaInsets.bottom
        for measured in [short, long] {
            XCTAssertEqual(measured.gap, Look.Size.edge + inset, accuracy: 2)
        }
        XCTAssertGreaterThan(long.height, short.height)
        // Larger than the screen: full height, and the last button is reached.
        let large = try measureAsk(detail: String(repeating: "It leaves the board for good. ",
                                                  count: 12), largest: true)
        XCTAssertGreaterThan(large.height, long.height)
        XCTAssertLessThanOrEqual(large.gap, Look.Size.edge + inset + 24)
    }

    // MARK: - the solid tab bar's ground

    /// The app's two tab shapes over a list of full-width stripes that runs
    /// under the bar.
    private struct Striped: View {
        let floating: Bool
        let glass: Bool

        var body: some View {
            Group {
                if #available(iOS 26, *), floating {
                    TabView {
                        Tab("One", systemImage: "square") { page }
                        Tab("Two", systemImage: "circle") { page }
                    }
                } else {
                    TabView {
                        page.tabItem { Label("One", systemImage: "square") }
                        page.tabItem { Label("Two", systemImage: "circle") }
                    }
                }
            }
            .signalTabBarBackground()
            .environment(\.signalGlassAllowed, glass)
        }

        private var page: some View {
            NavigationStack {
                ScrollView {
                    VStack(spacing: 0) {
                        ForEach(0..<400, id: \.self) { line in
                            Rectangle()
                                .fill(line.isMultiple(of: 2) ? Look.text : Look.canvas)
                                .frame(height: 4)
                        }
                    }
                }
            }
            .signalTabBarGround()
        }
    }

    /// The furthest any point of the strip behind the tabs stands from `bar`,
    /// sampled beside the floating bar and under it, where no icon or word is.
    private func strayUnderTheBar(floating: Bool, glass: Bool,
                                  scheme: UIUserInterfaceStyle) throws -> Int {
        let window = try show(Striped(floating: floating, glass: glass), scheme: scheme)
        defer { close(window) }
        wait(1.5)
        let image = picture(window)
        let want = rgb(Look.bar.color(scheme == .light ? .light : .dark,
                                      moreContrast: UIAccessibility.isDarkerSystemColorsEnabled))
        let bounds = window.bounds
        var furthest = 0
        // Down the left and right margins across the bar's own height, and
        // along the row just above the screen's lower edge.
        var points: [CGPoint] = []
        for y in stride(from: bounds.maxY - 70, to: bounds.maxY - 2, by: 1) {
            points.append(CGPoint(x: 6, y: y))
            points.append(CGPoint(x: bounds.maxX - 7, y: y))
        }
        for x in stride(from: 40, to: bounds.maxX * 0.25, by: 3) {
            points.append(CGPoint(x: x, y: bounds.maxY - 4))
            points.append(CGPoint(x: bounds.maxX - x, y: bounds.maxY - 4))
        }
        for point in points {
            let found = sample(image, x: point.x, y: point.y)
            furthest = max(furthest, zip(found, want).map { abs($0 - $1) }.max() ?? 0)
        }
        return furthest
    }

    /// A folding iPhone keeps its tabs in a strip of their own beside the
    /// page: the list stripes the left edge and never reaches the right one.
    private func tabsStandBesideThePage() throws -> Bool {
        let window = try show(Striped(floating: true, glass: false), scheme: .dark)
        defer { close(window) }
        wait(1.5)
        let image = picture(window)
        let bounds = window.bounds
        func striped(_ x: CGFloat) -> Bool {
            let rows = stride(from: bounds.height * 0.25, to: bounds.height * 0.5, by: 1)
                .map { sample(image, x: x, y: $0).reduce(0, +) }
            return (rows.max() ?? 0) - (rows.min() ?? 0) > 24
        }
        XCTAssertTrue(striped(6), "the list was not drawn")
        return !striped(bounds.maxX - 7)
    }

    func testTheSolidTabBarHidesTheListUnderIt() throws {
        if try tabsStandBesideThePage() {
            throw XCTSkip("this iPhone's tabs stand in a clear strip beside the page: "
                          + "no list runs under them, so there is no bar to see through")
        }
        // The pictures' `contrast` run makes every bar solid, so there is no
        // glass to see the stripes through.
        let glassCanShow = Glass.systemHasGlass
            && !UIAccessibility.isDarkerSystemColorsEnabled
            && !UIAccessibility.isReduceTransparencyEnabled
        for floating in [true, false] {
            for scheme in [UIUserInterfaceStyle.dark, .light] {
                let solid = try strayUnderTheBar(floating: floating, glass: false, scheme: scheme)
                XCTAssertLessThanOrEqual(solid, 8,
                    "floating \(floating) \(scheme.rawValue): the list shows under the solid bar")
                // With glass the same stripes show through: the sampling sees them.
                if glassCanShow {
                    let through = try strayUnderTheBar(floating: floating, glass: true, scheme: scheme)
                    XCTAssertGreaterThan(through, 8,
                        "floating \(floating) \(scheme.rawValue): the stripes were not seen")
                }
            }
        }
    }

    private func rgb(_ color: Color) -> [Int] {
        var r: CGFloat = 0, g: CGFloat = 0, b: CGFloat = 0, a: CGFloat = 0
        UIColor(color).getRed(&r, green: &g, blue: &b, alpha: &a)
        return [Int((r * 255).rounded()), Int((g * 255).rounded()), Int((b * 255).rounded())]
    }

    // MARK: - a lock on the Search tab

    private final class Gate: ObservableObject { @Published var unlocked = true }

    /// The app's own shape: the hierarchy goes away on a lock.
    private struct Locking: View {
        @ObservedObject var gate: Gate
        let client: PhoneClient
        var body: some View {
            if gate.unlocked {
                ContentView(client: client, pairing: PairingStore(), outbox: OutboxStore())
                    .environment(\.phoneSearchSeed, PhoneSearchSeed(query: "trail"))
            } else {
                Text("locked")
            }
        }
    }

    func testALockOnTheSearchTabTearsItDownCleanly() throws {
        let client = PhoneClient()
        client.snapshot = try DemoShotsTests.mainFrame()
        client.status = .live
        for size in [UIContentSizeCategory.large, .accessibilityExtraExtraExtraLarge] {
            let gate = Gate()
            let window = try show(Locking(gate: gate, client: client), scheme: .dark, size: size)
            defer { close(window) }
            wait(1.0)
            PhoneRouter.shared.go(.search)
            wait(2.5)
            gate.unlocked = false
            wait(1.5)
        }
    }

    // MARK: - a lock right after typing in Search

    private final class GlassSwitch: ObservableObject { @Published var solid = false }

    /// The app's own root, cut to the two branches a lock moves between, on
    /// the real `LockGate`. Glass as shipped unless `DARK_ARMY_LOCK_LOOK` is
    /// `solid`.
    private struct AppLock: View {
        @ObservedObject var lock: LockGate
        let client: PhoneClient
        @ObservedObject var glass: GlassSwitch
        @State private var decryptFeedback = DecryptFeedback()

        var body: some View {
            Group {
                if !lock.unlocked {
                    LockedView(busy: lock.busy, error: lock.error) {}
                } else {
                    ContentView(client: client, pairing: PairingStore(), outbox: OutboxStore())
                }
            }
            .environment(\.decryptFeedback, decryptFeedback)
            .environment(\.signalGlassAllowed, !glass.solid)
            .preferredColorScheme(.dark)
            .background(Theme.bg)
        }
    }

    /// This test's own walk to every search controller on a navigation page,
    /// so the assertion does not lean on the app's helper.
    private func searchControllers(_ controller: UIViewController?) -> [UISearchController] {
        guard let controller else { return [] }
        let own = (controller as? UINavigationController)?
            .viewControllers.compactMap { $0.navigationItem.searchController } ?? []
        return own + controller.children.flatMap { searchControllers($0) }
    }

    private func searchIsOpen(_ window: UIWindow) -> Bool {
        searchControllers(window.rootViewController).contains { $0.isActive }
    }

    /// The app unlocked, on Search, three letters typed and the keyboard up.
    /// The board holds 300 more made-up cards the three letters find. Nothing
    /// is searched before the first letter, and each letter searches once or
    /// twice.
    private func typeInSearch(
        _ body: (LockGate, UIWindow, UISearchTextField, GlassSwitch) throws -> Void) throws {
        let solid = ProcessInfo.processInfo.environment["DARK_ARMY_LOCK_LOOK"] == "solid"
        print("ZZLOCK look: \(solid ? "solid" : "glass")")
        let client = PhoneClient()
        client.snapshot = try DemoShotsTests.mainFrame()
        client.status = .live
        let sample = try XCTUnwrap(client.snapshot.board.cards.first)
        client.snapshot.board.cards += (0..<300).map { number in
            var card = sample
            card.id = "trail-\(number)"
            card.title = "Trail \(number)"
            return card
        }
        let lock = LockGate()
        lock.unlocked = true
        let glass = GlassSwitch()
        glass.solid = solid
        let unsearched = SearchRules.searches
        let window = try show(AppLock(lock: lock, client: client, glass: glass), scheme: .dark)
        defer { close(window) }
        func fields(_ view: UIView) -> [UISearchTextField] {
            (view as? UISearchTextField).map { [$0] } ?? view.subviews.flatMap(fields)
        }
        wait(1.0)
        PhoneRouter.shared.go(.dashboard)
        wait(0.5)
        PhoneRouter.shared.go(.search)
        // Until it is so, not a fixed pause: a CI runner is slower than a Mac.
        wait(upTo: 20) { !fields(window).isEmpty }
        wait(1.0)
        let field = try XCTUnwrap(fields(window).first, "no search field")
        XCTAssertTrue(field.isFirstResponder || field.becomeFirstResponder())
        wait(upTo: 20) { field.isFirstResponder && searchIsOpen(window) }
        wait(1.0)
        // A check-in that changed nothing draws the page again.
        client.snapshot = client.snapshot
        wait(0.3)
        XCTAssertEqual(SearchRules.searches - unsearched, 0, "searched with nothing typed")
        for letter in ["t", "r", "a"] {
            let before = SearchRules.searches
            field.insertText(letter)
            // Until it is so: a CI runner is slower than a Mac. Then a moment
            // for any further search the letter causes.
            wait(upTo: 20) { SearchRules.searches > before }
            wait(0.15)
            let made = SearchRules.searches - before
            XCTAssertTrue((1...2).contains(made), "\(letter): \(made) searches")
        }
        XCTAssertTrue(field.isFirstResponder)
        XCTAssertTrue(field.text?.hasSuffix("tra") == true, "typed: \(field.text ?? "")")
        try body(lock, window, field, glass)
    }

    private func lockAfterTyping(dropKeyboard: Bool) throws {
        try typeInSearch { lock, window, field, _ in
            if dropKeyboard {
                field.resignFirstResponder()
                wait(0.05)
            }
            XCTAssertTrue(searchIsOpen(window), "no search was open to end")
            lock.lock()
            // No wait: the lock and the end of the search are one turn.
            XCTAssertFalse(lock.unlocked)
            XCTAssertFalse(searchIsOpen(window), "a search was still open when lock() returned")
            wait(1.5)
        }
    }

    /// The element a screen reader would press, by the start of its words.
    private func spoken(_ prefix: String, in element: Any) -> NSObject? {
        var found: NSObject?
        BoardStageScreenTests.elements(element) { object in
            if found == nil, object.accessibilityLabel?.hasPrefix(prefix) == true,
               object.accessibilityTraits.contains(.button) { found = object }
        }
        return found
    }

    private func tabBar(under controller: UIViewController?) -> UITabBarController? {
        guard let controller else { return nil }
        if let found = controller as? UITabBarController { return found }
        return controller.children.lazy.compactMap { self.tabBar(under: $0) }.first
    }

    /// Words typed over hundreds of results: *Show all* builds only the rows
    /// near the screen. The bar turning solid leaves the tabs standing (built
    /// anew under an open search, UIKit crashes). A lock then ends the search
    /// in the same turn, and, though ending a search can send the tab bar back
    /// to the earlier tab, the saved place still says Search.
    func testALockWhileTypingInSearch() throws {
        let place = PhonePlaceStore.shared
        place.adopt(identity: "lock-from-search-test")
        defer { place.forget() }
        let wasSpoken = SpokenScreen.set(true)
        defer { SpokenScreen.set(wasSpoken ?? false) }
        try typeInSearch { lock, window, field, glass in
            // The button stands under the eight rows, past the keyboard.
            let page = try XCTUnwrap(scrolls(in: window)
                .filter { $0.contentSize.height > $0.contentSize.width }
                .max { $0.contentSize.height < $1.contentSize.height })
            SpokenScreen.wait {
                if spoken("Show all 3", in: window) != nil { return true }
                let end = max(0, page.contentSize.height - page.bounds.height
                              + page.adjustedContentInset.bottom)
                page.setContentOffset(CGPoint(x: 0, y: min(end, page.contentOffset.y + 120)),
                                      animated: false)
                return false
            }
            wait(0.5)
            let button = try XCTUnwrap(spoken("Show all 3", in: window), "no Show all")
            let built = SearchView.rowsBuilt
            XCTAssertTrue(button.accessibilityActivate())
            wait(1.5)
            let drawn = SearchView.rowsBuilt - built
            XCTAssertGreaterThan(drawn, 8, "Show all drew nothing more")
            XCTAssertLessThanOrEqual(drawn, 40, "rows built far off the screen")
            let tabs = try XCTUnwrap(tabBar(under: window.rootViewController))
            glass.solid.toggle()
            wait(1.0)
            XCTAssertTrue(tabBar(under: window.rootViewController) === tabs,
                          "the tabs were built anew under an open search")
            place.flushNow()
            XCTAssertEqual(place.record?.tab, "search")
            XCTAssertTrue(searchIsOpen(window), "no search was open to end")
            XCTAssertTrue(field.isFirstResponder, "the keyboard was down before the lock")
            lock.lock()
            // No wait: the lock and the end of the search are one turn.
            XCTAssertFalse(lock.unlocked)
            XCTAssertFalse(searchIsOpen(window), "a search was still open when lock() returned")
            wait(1.5)
            XCTAssertEqual(place.record?.tab, "search")
        }
    }

    func testALockJustAfterTheSearchKeyboardDrops() throws {
        try lockAfterTyping(dropKeyboard: true)
    }

    // MARK: - where a project press lands

    /// A tab root with the Menu closed or open over it, the way
    /// `ContentView.page` builds one, on a project choice the test holds.
    private struct Page: View {
        let client: PhoneClient
        @StateObject var sheets = PhoneSheetRouter()
        @ObservedObject var choice: PhoneProjectChoice
        var menu = false
        var section: MenuSection?
        var menuNeedsYou = false
        /// Set once the Menu is up: the app never makes two pushes at once.
        @State private var open: MenuSection?

        var body: some View {
            NavigationStack {
                if menuNeedsYou {
                    // Pushed the way the mask pushes it, with its label pressed.
                    Color.clear.navigationDestination(isPresented: .constant(true)) {
                        MenuView(client: client, pairing: PairingStore(), outbox: OutboxStore(),
                                 onForget: {}, open: .constant(nil), settings: .constant(false),
                                 front: .constant(.chief), host: .chief, close: {})
                            .environment(\.phoneBarOpens, .needsYou)
                    }
                } else {
                    root
                }
            }
            .phoneSheets(sheets)
            .environmentObject(choice)
        }

        private var root: some View {
                PhoneTabRoot(tab: .chief, client: client, pairing: PairingStore(),
                             outbox: OutboxStore(), onForget: {},
                             menuShown: .constant(menu), onMask: {},
                             menu: {
                    MenuView(client: client, pairing: PairingStore(), outbox: OutboxStore(),
                             onForget: {}, open: $open, settings: .constant(false),
                             front: .constant(.chief), host: .chief, close: {})
                }) { Color.clear }
                .environment(\.phoneBarOpens, menu ? nil : .needsYou)
                .task {
                    try? await Task.sleep(for: .seconds(0.8))
                    open = section
                }
        }
    }

    /// The navigation titles on the first stack found, bottom first.
    private func titles(_ window: UIWindow) -> [String] {
        func find(_ controller: UIViewController) -> UINavigationController? {
            if let stack = controller as? UINavigationController { return stack }
            return controller.children.lazy.compactMap(find).first
        }
        return window.rootViewController.flatMap(find)?
            .viewControllers.map { $0.navigationItem.title ?? "" } ?? []
    }

    func testAProjectPressPushesOnThePageThatShowsIt() throws {
        let client = PhoneClient()
        client.snapshot = try DemoShotsTests.mainFrame()
        client.status = .live
        let name = try XCTUnwrap(client.snapshot.board.projects.first?.name)
        let cases: [(menu: Bool, section: MenuSection?, needs: Bool, slot: PhoneTab)] = [
            (false, nil, false, .chief),      // Needs you from the Chief tab's label
            (true, nil, true, .menu),         // Needs you from the Menu's label
        ]
        for one in cases {
            let choice = PhoneProjectChoice(defaults: UserDefaults(suiteName: "push-landing")!)
            let window = try show(Page(client: client, choice: choice, menu: one.menu,
                                       section: one.section, menuNeedsYou: one.needs),
                                  scheme: .dark)
            defer { close(window) }
            // Until it is so, not a fixed pause: a busy Mac draws a push late.
            wait(upTo: 60) { titles(window).count > 1 }
            wait(2.0)
            choice.handle(.open(name), on: one.slot)
            wait(upTo: 60) { titles(window).last == "project" }
            wait(0.5)
            XCTAssertEqual(titles(window).last, "project", "\(one): \(titles(window))")
        }
    }

    /// Needs you pressed once: a Menu pushed afterwards must not press it too.
    private struct Pressed: View {
        @ObservedObject var gate: Gate
        let client: PhoneClient

        var body: some View {
            ContentView(client: client, pairing: PairingStore(), outbox: OutboxStore())
                .environment(\.phoneBarOpens, gate.unlocked ? .needsYou : nil)
        }
    }

    func testASectionLinkLandsOnTheSectionEvenOverAPushedPage() throws {
        let client = PhoneClient()
        client.snapshot = try DemoShotsTests.mainFrame()
        client.status = .live
        for pressed in [false, true] {
            let gate = Gate()
            gate.unlocked = pressed
            let window = try show(Pressed(gate: gate, client: client), scheme: .dark)
            defer { close(window) }
            // Until it is so, not a fixed pause: a busy Mac draws a push late.
            let bottom = pressed ? 2 : 1
            wait(upTo: 60) { titles(window).count >= bottom }
            XCTAssertGreaterThanOrEqual(titles(window).count, bottom,
                                        "pressed \(pressed): the page under the link never came")
            wait(2.0)
            gate.unlocked = false
            wait(0.5)
            PhoneRouter.shared.open(try XCTUnwrap(URL(string: "bobphone://designSystem")))
            wait(upTo: 60) { titles(window).last == "Design system" }
            // Still there once everything settled, not only passed through.
            wait(1.0)
            XCTAssertEqual(titles(window).last, "Design system", "pressed \(pressed): \(titles(window))")
        }
    }

    // MARK: - the pictures

    private enum Link { case live, away, silent }

    private struct Shot {
        let name: String
        var tab = PhoneTab.dashboard
        var link = Link.live
        var needsNothing = false
        var unsent = false
        var opens: PhoneBarOpens?
        var query: String?
    }

    private static let glass: [Shot] = [
        Shot(name: "dashboard"),
        Shot(name: "chief", tab: .chief),
        Shot(name: "board", tab: .board),
        Shot(name: "agents", tab: .fleet),
        Shot(name: "search-empty", tab: .search, query: ""),
        Shot(name: "search-results", tab: .search, query: "trail"),
        Shot(name: "search-nothing", tab: .search, query: "zeppelin"),
        Shot(name: "menu", tab: .menu),
        Shot(name: "link-panel", link: .silent, opens: .link),
        Shot(name: "not-sent", needsNothing: true, unsent: true, opens: .unsent),
        Shot(name: "label-clear", needsNothing: true),
        Shot(name: "label-not-sent", needsNothing: true, unsent: true),
        Shot(name: "label-away", link: .away, needsNothing: true),
        Shot(name: "label-not-answering", link: .silent),
    ]

    private static let repeated = ["dashboard", "menu", "search-results"]

    func testRenderTheTabs() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to draw the tabs.")
        }
        let variant = env["DARK_ARMY_LOOK_VARIANT"] ?? "glass"
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        UIView.setAnimationsEnabled(false)
        defer { UIView.setAnimationsEnabled(true) }

        let shots = variant == "glass"
            ? Self.glass : Self.glass.filter { Self.repeated.contains($0.name) }
        for light in [false, true] {
            for shot in shots {
                try render(shot, light: light, solid: variant == "solid",
                           to: out.appendingPathComponent(name(shot.name, light, variant)))
            }
            if variant == "glass" {
                try renderQuestion(light: light,
                                   to: out.appendingPathComponent(name("confirm", light, variant)))
            }
        }
    }

    private func name(_ shot: String, _ light: Bool, _ variant: String) -> String {
        "\(shot)--\(light ? "light" : "dark")--\(variant).png"
    }

    private func renderQuestion(light: Bool, to url: URL) throws {
        let ask = LookAsk(id: "clear", title: "Clear 9 finished cards?",
                          detail: "They leave the board for good. The merged work itself stays.",
                          act: "Clear 9 cards", keep: "Keep them") {}
        let window = try show(AskPage(ask: ask), scheme: light ? .light : .dark)
        defer { close(window) }
        wait(2.0)
        try XCTUnwrap(picture(window).pngData()).write(to: url)
    }

    private func render(_ shot: Shot, light: Bool, solid: Bool, to url: URL) throws {
        let client = PhoneClient()
        client.snapshot = try DemoShotsTests.mainFrame()
        if shot.needsNothing {
            client.snapshot = try JSONDecoder().decode(
                Snapshot.self,
                from: Data("{\"generated_at\": \(Date().timeIntervalSince1970)}".utf8))
        }
        client.status = shot.link == .silent ? .unreachable : .live
        client.clock.lastHeard = Date().addingTimeInterval(shot.link == .silent ? -120 : 0)
        if shot.link == .away {
            AwayState.shared.via = .relay
            AwayState.shared.leaseExpiresAt = Date().timeIntervalSince1970 + 3600
        }
        defer {
            AwayState.shared.via = .lan
            AwayState.shared.leaseExpiresAt = 0
        }
        if shot.unsent {
            let receipt = client.receipts.open(action: "sample", scope: "sample",
                                               fields: [:], effect: .rowGone(sessionId: "sample"),
                                               pairingToken: "sample")
            client.receipts.refuse(receipt.id, detail: "Your Mac did not take this press.")
        }
        defer { client.receipts.receipts.forEach { client.receipts.remove($0.id) } }

        let seed = shot.query.map {
            PhoneSearchSeed(query: $0, plans: Self.plans, reports: Self.reports)
        }
        let content = ContentView(client: client, pairing: PairingStore(), outbox: OutboxStore())
            .environment(\.phoneBarOpens, shot.opens)
            .environment(\.phoneSearchSeed, seed)
            // The solid run is what the phone draws without glass: the new
            // parts opaque, the app's glass switch off (which the tab bar
            // reads) and the older branch with Search an ordinary fifth tab.
            .environment(\.lookOptions, LookOptions(solidBars: solid))
            .environment(\.signalGlassAllowed, !solid)
            .environment(\.phoneClassicTabs, solid)
        let window = try show(content, scheme: light ? .light : .dark)
        defer { close(window) }
        wait(0.5)
        // The Dashboard is where a fresh root stands, and a link closes the
        // panel or sheet a shot opened.
        if shot.tab != .dashboard { PhoneRouter.shared.go(shot.tab) }
        wait(DecryptMotion.screenDuration + DecryptMotion.finalHold + 1.2)
        try XCTUnwrap(picture(window).pngData()).write(to: url)
    }

    private static var plans: [PlanRow] {
        [made("Trail search plan", path: "/sample/plan.md")]
    }

    private static var reports: [ScoutReportRow] {
        [made("Where the trail goes", path: "/sample/report.md")]
    }

    private static func made<Row: Decodable>(_ title: String, path: String) -> Row {
        let at = Date().timeIntervalSince1970 - 3600
        let raw = "{\"title\":\"\(title)\",\"path\":\"\(path)\",\"written_at\":\(at)}"
        return try! JSONDecoder().decode(Row.self, from: Data(raw.utf8))
    }

    // MARK: - the window

    private func show(_ view: some View, scheme: UIUserInterfaceStyle,
                      size: UIContentSizeCategory? = nil) throws -> UIWindow {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = scheme
        if let size { window.traitOverrides.preferredContentSizeCategory = size }
        window.rootViewController = UIHostingController(rootView: AnyView(view))
        window.makeKeyAndVisible()
        return window
    }

    /// Taken off the scene: a window left behind keeps its hierarchy, which
    /// would answer the next shot's link.
    private func close(_ window: UIWindow) {
        // Emptied first, the way a lock takes the app's tree away: UIKit
        // asserts when a window holding the Search tab is thrown out whole.
        (window.rootViewController as? UIHostingController<AnyView>)?.rootView = AnyView(EmptyView())
        wait(0.5)
        window.rootViewController?.dismiss(animated: false)
        window.isHidden = true
        window.rootViewController = nil
        wait(0.3)
    }

    private func wait(_ seconds: TimeInterval) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }

    private func wait(upTo limit: TimeInterval, until ready: () -> Bool) {
        let end = Date().addingTimeInterval(limit)
        while !ready(), Date() < end { wait(0.1) }
    }

    private func scrolls(in view: UIView) -> [UIScrollView] {
        (view as? UIScrollView).map { [$0] } ?? view.subviews.flatMap { scrolls(in: $0) }
    }

    private func picture(_ window: UIWindow) -> UIImage {
        let format = UIGraphicsImageRendererFormat()
        format.scale = window.screen.scale
        format.preferredRange = .standard
        return UIGraphicsImageRenderer(bounds: window.bounds, format: format).image { _ in
            _ = window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
    }

    /// How far the darkest or lightest point of `rect` stands from the canvas
    /// beside it.
    private func strongestInk(_ image: UIImage, in rect: CGRect) -> Int {
        let canvas = sample(image, x: 3, y: rect.midY).reduce(0, +)
        var strongest = 0
        for x in stride(from: rect.minX, to: rect.maxX, by: 1) {
            for y in stride(from: rect.minY, to: rect.maxY, by: 1) {
                strongest = max(strongest, abs(sample(image, x: x, y: y).reduce(0, +) - canvas))
            }
        }
        return strongest
    }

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
