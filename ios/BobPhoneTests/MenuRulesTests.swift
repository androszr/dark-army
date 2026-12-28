import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// The Menu's rows, their groups and their lines (`MenuRules`).
final class MenuRulesTests: XCTestCase {
    private let sections = Set(MenuSection.allCases.map(\.rawValue))
    private let utc = TimeZone(identifier: "UTC")!
    private let now = 1_800_000_000.0

    private func ids(_ facts: MenuRules.Facts, _ known: Set<String>? = nil) -> [[String]] {
        MenuRules.groups(facts, sections: known ?? sections, now: now, timeZone: utc)
            .map { $0.map(\.id) }
    }

    private func line(_ id: String, _ facts: MenuRules.Facts) -> String? {
        MenuRules.groups(facts, sections: sections, now: now, timeZone: utc)
            .flatMap { $0 }.first { $0.id == id }?.line
    }

    private func full() -> MenuRules.Facts {
        var f = MenuRules.Facts(macLine: "Connected")
        f.library = true
        f.goals = true
        f.checks = true
        f.magpie = true
        f.history = true
        f.ideas = true
        f.ideasLine = "Ideas from articles you shared"
        f.map = true
        f.comm = true
        return f
    }

    func testTheOrderAndTheGroups() {
        XCTAssertEqual(ids(full()), [
            ["plans", "autopilot", "checks", "magpie"],
            ["history", "scouting", "map"],
            ["yourMac", "settings"],
        ])
    }

    func testAMacWithNothingShowsOnlyYourMacAndSettings() {
        XCTAssertEqual(ids(MenuRules.Facts(macLine: "Connected")), [["yourMac", "settings"]])
    }

    func testEachRowHidesByItsOwnFact() {
        let changes: [(String, (inout MenuRules.Facts) -> Void)] = [
            ("plans", { $0.library = false }), ("autopilot", { $0.goals = false }),
            ("checks", { $0.checks = false }), ("magpie", { $0.magpie = false }),
            ("history", { $0.history = false }), ("scouting", { $0.ideas = false }),
            ("map", { $0.map = false }),
            ("comm", { $0.comm = false }),
        ]
        for (id, change) in changes {
            var f = full()
            change(&f)
            XCTAssertFalse(ids(f).flatMap { $0 }.contains(id), id)
        }
    }

    func testTheLinesWithAndWithoutANumber() {
        var f = full()
        XCTAssertEqual(line("plans", f), "Plans, reports and notes")
        XCTAssertEqual(line("autopilot", f), "Long work, step by step")
        XCTAssertEqual(line("checks", f), "Things only you can check")
        XCTAssertEqual(line("magpie", f), "Send a link or ask")
        XCTAssertEqual(line("history", f), "What the work took")
        f.waitingPlans = 2
        f.runningGoals = 1
        f.openChecks = 2
        f.weekCards = 1
        f.lastLinkAt = now - 60
        XCTAssertEqual(line("plans", f), "2 plans wait for approval")
        XCTAssertEqual(line("autopilot", f), "1 running")
        XCTAssertEqual(line("checks", f), "2 open")
        XCTAssertEqual(line("history", f), "1 card this week")
        XCTAssertEqual(line("magpie", f), "Last link sent 07:59")
    }

    func testALinkSentOnAnEarlierDaySaysTheDay() {
        var f = full()
        f.lastLinkAt = now - 3 * 86_400
        XCTAssertEqual(line("magpie", f), "Last link sent 12 Jan")
    }

    /// Map goes by its landing alone. Comm and Terminals have gone: their
    /// words open Agents.
    func testARowGoesWhenItsWordStopsOpeningAMenuPage() {
        XCTAssertFalse(MenuRules.stillAPage("terminals", sections: sections))
        XCTAssertFalse(MenuRules.stillAPage("comm", sections: sections))
        XCTAssertFalse(MenuRules.stillAPage("fleet", sections: sections))
        XCTAssertFalse(MenuRules.stillAPage("usage", sections: sections))
        XCTAssertFalse(MenuRules.stillAPage("accounts", sections: sections))
        XCTAssertFalse(ids(full(), sections.subtracting(["map"])).flatMap { $0 }.contains("map"))
    }

    func testTheTitlesAreTheSectionsTitles() {
        let items = MenuRules.groups(full(), sections: sections, now: now, timeZone: utc)
            .flatMap { $0 }
        for item in items where item.id != "settings" {
            XCTAssertEqual(item.title, MenuSection(rawValue: item.id)?.title, item.id)
        }
    }
}

/// The Menu's rows as the person presses them, in a window, on a client that
/// is never started, so nothing leaves the simulator.
@MainActor
final class MenuPressTests: XCTestCase {
    private var spokenBefore: Bool?
    private var window: UIWindow?

    override func setUp() async throws {
        spokenBefore = SpokenScreen.set(true)
        XCTAssertNotNil(spokenBefore, "the screen's labels cannot be read")
        UIView.setAnimationsEnabled(false)
    }

    override func tearDown() async throws {
        window?.isHidden = true
        window?.rootViewController = nil
        window = nil
        UIView.setAnimationsEnabled(true)
        SpokenScreen.set(spokenBefore ?? false)
    }

    /// What `ContentView` holds for the Menu.
    private final class Held: ObservableObject {
        @Published var shown = true
        @Published var open: MenuSection?
        @Published var settings = false
    }

    /// The Menu pushed as `PhoneTabRoot` pushes it.
    private struct Tab: View {
        @ObservedObject var held: Held
        let menu: (Binding<MenuSection?>, Binding<Bool>) -> MenuView

        var body: some View {
            NavigationStack {
                Color.clear.navigationDestination(isPresented: $held.shown) {
                    menu($held.open, $held.settings)
                }
            }
        }
    }

    private func mount<V: View>(_ view: V) throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        window.rootViewController = UIHostingController(rootView: view)
        window.makeKeyAndVisible()
        self.window = window
    }

    /// Short turns until `done`, or ten seconds: a CI Mac is slow.
    private func wait(_ done: () -> Bool) -> Bool {
        let end = Date().addingTimeInterval(10)
        while !done() {
            if Date() > end { return false }
            RunLoop.current.run(until: Date().addingTimeInterval(0.02))
        }
        return true
    }

    private func buttons() -> [NSObject] {
        var found: [NSObject] = []
        BoardStageScreenTests.elements(window as Any) {
            if $0.accessibilityTraits.contains(.button),
               !found.contains($0) { found.append($0) }
        }
        return found
    }

    private func button(_ prefix: String) -> NSObject? {
        buttons().first { $0.accessibilityLabel?.hasPrefix(prefix) == true }
    }

    private func press(_ prefix: String) throws {
        _ = wait { button(prefix) != nil }
        let found = try XCTUnwrap(button(prefix),
                                  "no button \(prefix): \(buttons().compactMap(\.accessibilityLabel))")
        XCTAssertTrue(found.accessibilityActivate(), prefix)
    }

    private func navigation(_ controller: UIViewController?) -> UINavigationController? {
        guard let controller else { return nil }
        if let found = controller as? UINavigationController { return found }
        return controller.children.lazy.compactMap { self.navigation($0) }.first
    }

    private func pages() -> Int {
        navigation(window?.rootViewController)?.viewControllers.count ?? 0
    }

    private let rows: [(title: String, section: MenuSection?)] = [
        ("Library", .plans), ("Goals", .autopilot), ("Checks for you", .checks),
        ("Magpie", .magpie), ("History", .history), ("Ideas to borrow", .scouting),
        ("Map", .map), ("Your Mac", .yourMac), ("Settings", nil),
    ]

    private func pressRow(_ row: (title: String, section: MenuSection?),
                          _ held: Held) throws {
        let before = pages()
        try press(row.title)
        XCTAssertTrue(wait {
            held.open == row.section && held.settings == (row.section == nil)
                && pages() == before + 1
        }, "\(row.title): \(String(describing: held.open)) \(held.settings) \(pages())")
        // Back, as the page's own dismissal does it: the binding is cleared.
        held.open = nil
        held.settings = false
        XCTAssertTrue(wait { pages() == before },
                      "back from \(row.title): \(pages())")
    }

    func testEveryMenuRowOpensItsPageOnTheFirstPress() throws {
        let client = PhoneClient()
        client.snapshot.board.plansSupported = true
        client.snapshot.board.autopilotSupported = true
        client.snapshot.board.manualChecksSupported = true
        client.snapshot.board.historyWeekSupported = true
        client.snapshot.board.scoutReportsSupported = true
        client.snapshot.magpie.supported = true
        client.snapshot.fleetActivity.available = true
        let pairing = PairingStore()
        let outbox = OutboxStore()
        let held = Held()
        let tab = Tab(held: held) { open, settings in
            MenuView(client: client, pairing: pairing, outbox: outbox, onForget: {},
                     open: open, settings: settings, front: .constant(.dashboard),
                     host: .dashboard, close: {})
        }
            .environmentObject(PhoneSheetRouter())
            .environmentObject(BoardStageScreenTests.freshChoice())
        try mount(tab)
        XCTAssertTrue(wait { pages() == 2 }, "the Menu is not pushed: \(pages())")
        for row in rows {
            try pressRow(row, held)
        }
        for _ in 0..<2 {
            held.shown = false
            XCTAssertTrue(wait { pages() == 1 }, "the Menu did not close: \(pages())")
            held.shown = true
            XCTAssertTrue(wait { pages() == 2 }, "the Menu did not open: \(pages())")
            try pressRow(rows[0], held)
            try pressRow(rows[rows.count - 1], held)
        }
    }

    func testARowAndItsNoteAreTwoPresses() throws {
        var pressed: [String] = []
        try mount(VStack {
            LookRow(symbol: "person", title: "Plain", detail: "line") {
                pressed.append("plain")
            }
        })
        try press("Plain")
        XCTAssertEqual(pressed, ["plain"])

        pressed = []
        window?.isHidden = true
        var facts = AgentRowFacts(title: "Ghost", detail: "line", face: "wraith",
                                  state: .quiet)
        facts.note = "It did not go"
        try mount(AgentRow(facts: facts, opens: { pressed.append("row") },
                           putAway: { pressed.append("note") }))
        XCTAssertTrue(wait { buttons().count == 2 },
                      "\(buttons().compactMap(\.accessibilityLabel))")
        // The row's words start with the face's, so it is the other button.
        let row = try XCTUnwrap(buttons().first {
            $0.accessibilityLabel?.contains("Ghost") == true
        })
        XCTAssertTrue(row.accessibilityActivate())
        XCTAssertEqual(pressed, ["row"])
        try press("It did not go")
        XCTAssertEqual(pressed, ["row", "note"])

        window?.isHidden = true
        facts.note = ""
        try mount(AgentRow(facts: facts, opens: {}))
        XCTAssertTrue(wait { buttons().count == 1 },
                      "\(buttons().compactMap(\.accessibilityLabel))")
    }
}
