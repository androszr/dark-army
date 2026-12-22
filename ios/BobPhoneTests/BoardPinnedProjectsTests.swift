import SwiftUI
import XCTest
@testable import BobPhone

/// The Board tab, hosted in a window the size of a phone: the project row is
/// pinned above the one scroll, a change of project lands at the top with the
/// folds kept, and the chosen chip is brought into view.
@MainActor
final class BoardPinnedProjectsTests: XCTestCase {
    private static let foldKey = "board.rowFlips"
    private static let suite = "BoardPinnedProjectsTests"
    private var savedFolds: Any?
    private var windows: [UIWindow] = []

    override func setUp() async throws {
        savedFolds = UserDefaults.standard.object(forKey: Self.foldKey)
        UserDefaults.standard.set("backlog", forKey: Self.foldKey)
        UserDefaults().removePersistentDomain(forName: Self.suite)
    }

    override func tearDown() async throws {
        windows.forEach { $0.isHidden = true }
        windows = []
        if let savedFolds {
            UserDefaults.standard.set(savedFolds, forKey: Self.foldKey)
        } else {
            UserDefaults.standard.removeObject(forKey: Self.foldKey)
        }
        UserDefaults().removePersistentDomain(forName: Self.suite)
    }

    // MARK: - Fixtures

    private func snapshot(projects: [String],
                          cards: [(project: String, count: Int)]) throws -> Snapshot {
        let listed = projects.map { ["name": $0, "root": "/\($0)"] }
        var rows: [[String: String]] = []
        for entry in cards {
            for n in 0..<entry.count {
                rows.append(["id": "\(entry.project)-\(n)", "column_name": "prep",
                             "title": "Card \(n) of \(entry.project)",
                             "project": entry.project, "root": "/\(entry.project)"])
            }
        }
        let body: [String: Any] = ["board": ["available": true, "projects": listed,
                                             "cards": rows]]
        let data = try JSONSerialization.data(withJSONObject: body)
        return try JSONDecoder().decode(Snapshot.self, from: data)
    }

    private func choice(_ name: String = "") throws -> PhoneProjectChoice {
        let defaults = try XCTUnwrap(UserDefaults(suiteName: Self.suite))
        let choice = PhoneProjectChoice(defaults: defaults)
        choice.name = name
        return choice
    }

    private func window<Content: View>(_ root: Content) throws -> UIWindow {
        let host = UIHostingController(rootView: root)
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 375, height: 812)
        window.rootViewController = host
        window.makeKeyAndVisible()
        windows.append(window)
        settle(window)
        return window
    }

    private func settle(_ window: UIWindow, for seconds: TimeInterval = 0.5) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
        window.layoutIfNeeded()
    }

    /// Runs the loop until `done` holds. The bound is only for a failure, so
    /// a slow CI runner gets the time it needs; the caller asserts after.
    private func wait(in window: UIWindow, upTo seconds: TimeInterval = 15,
                      until done: () -> Bool) {
        let deadline = Date().addingTimeInterval(seconds)
        while !done() && Date() < deadline { settle(window, for: 0.05) }
    }

    private func board(_ snapshot: Snapshot, choice: PhoneProjectChoice) throws -> UIWindow {
        let client = PhoneClient()
        client.snapshot = snapshot
        let window = try window(BoardView(client: client, outbox: OutboxStore())
            .environmentObject(PhoneSheetRouter())
            .environmentObject(choice)
            .environment(\.dynamicTypeSize, .large))
        wait(in: window) { (try? strip(in: window)) != nil }
        return window
    }

    private func scrollViews(in view: UIView) -> [UIScrollView] {
        var found: [UIScrollView] = []
        if let scroll = view as? UIScrollView { found.append(scroll) }
        for child in view.subviews { found += scrollViews(in: child) }
        return found
    }

    /// The Board's list: the tallest scroll view on screen.
    private func list(in window: UIWindow) throws -> UIScrollView {
        try XCTUnwrap(scrollViews(in: window).max { $0.bounds.height < $1.bounds.height })
    }

    /// The project row's sideways scroll: its content is one chip high. Its
    /// frame may reach into a safe area above it, so the content is what
    /// names it.
    private func strip(in window: UIWindow) throws -> UIScrollView {
        try XCTUnwrap(scrollViews(in: window).first {
            $0.contentSize.height > 0 && $0.contentSize.height <= 60
        })
    }

    private func end(of list: UIScrollView) -> CGFloat {
        list.contentSize.height - list.bounds.height + list.adjustedContentInset.bottom
    }

    private func scrollToEnd(_ list: UIScrollView, in window: UIWindow) {
        // The rows are lazy: the height is an estimate until they are built.
        for _ in 0..<4 {
            list.setContentOffset(CGPoint(x: 0, y: end(of: list)), animated: false)
            settle(window, for: 0.2)
        }
        wait(in: window) { list.contentOffset.y > 500 }
    }

    // MARK: - Height

    func testThePinnedStripIsAsTallAsTheRowItReplaced() throws {
        let choice = try choice()
        func height(pinned: Bool) -> CGFloat {
            let strip = PhoneProjectStrip(names: ["dark-army", "magpie"], active: "",
                                          total: 3, counts: ["dark-army": 2, "magpie": 1],
                                          noun: (one: "open card", many: "open cards"),
                                          pinned: pinned, press: { _ in })
                .environmentObject(choice)
                .environment(\.dynamicTypeSize, .large)
            return UIHostingController(rootView: strip)
                .sizeThatFits(in: CGSize(width: 375, height: 1000)).height
        }
        XCTAssertEqual(height(pinned: true), 44, accuracy: 0.5)
        XCTAssertEqual(height(pinned: false), 56, accuracy: 0.5)
    }

    // MARK: - The Board

    func testTheProjectRowStaysAboveTheListWhileScrolled() throws {
        let window = try board(snapshot(projects: ["alpha", "beta"],
                                        cards: [("alpha", 60), ("beta", 1)]),
                               choice: choice())
        let list = try list(in: window)
        let strip = try strip(in: window)
        let listFrame = list.convert(list.bounds, to: window)
        let stripFrame = strip.convert(strip.bounds, to: window)
        XCTAssertGreaterThan(end(of: list), 500, "the fixture must scroll")
        XCTAssertLessThanOrEqual(stripFrame.maxY, listFrame.minY + 0.5)

        scrollToEnd(list, in: window)
        XCTAssertGreaterThan(list.contentOffset.y, 500)
        let after = list.convert(list.bounds, to: window)
        XCTAssertEqual(after.minY, listFrame.minY, accuracy: 0.5)
        XCTAssertEqual(strip.convert(strip.bounds, to: window).minY,
                       stripFrame.minY, accuracy: 0.5)
    }

    func testChoosingAnotherProjectLandsAtTheTopAndKeepsTheFolds() throws {
        let choice = try choice()
        let window = try board(snapshot(projects: ["alpha", "beta"],
                                        cards: [("alpha", 60), ("beta", 1)]),
                               choice: choice)
        let list = try list(in: window)
        let top = list.contentOffset.y
        let folds = UserDefaults.standard.string(forKey: Self.foldKey)
        scrollToEnd(list, in: window)
        XCTAssertGreaterThan(list.contentOffset.y, 500)

        choice.name = "beta"
        wait(in: window) { abs(list.contentOffset.y - top) <= 1 }
        // And it stays there once the shorter list is laid out.
        settle(window)

        XCTAssertEqual(list.contentOffset.y, top, accuracy: 1)
        XCTAssertLessThanOrEqual(list.contentOffset.y, max(top, end(of: list)) + 1)
        XCTAssertEqual(UserDefaults.standard.string(forKey: Self.foldKey), folds)
    }

    // MARK: - The chosen chip

    private let many = (0..<15).map { String(format: "project-%02d", $0) }

    func testTheChosenChipIsScrolledIntoView() throws {
        let window = try board(snapshot(projects: many, cards: [("project-00", 1)]),
                               choice: choice("project-14"))
        let strip = try strip(in: window)
        wait(in: window) { strip.contentOffset.x > 1 }
        XCTAssertGreaterThan(strip.contentOffset.x, 1)
    }

    func testAChipAlreadyOnScreenDoesNotMove() throws {
        let window = try board(snapshot(projects: many, cards: [("project-00", 1)]),
                               choice: choice("project-00"))
        XCTAssertEqual(try strip(in: window).contentOffset.x, 0, accuracy: 0.5)
    }

    func testAChoiceMadeElsewhereBringsItsChipIntoView() throws {
        let choice = try choice()
        let window = try board(snapshot(projects: many, cards: [("project-00", 1)]),
                               choice: choice)
        XCTAssertEqual(try strip(in: window).contentOffset.x, 0, accuracy: 0.5)
        choice.name = "project-14"
        let strip = try strip(in: window)
        wait(in: window) { strip.contentOffset.x > 1 }
        XCTAssertGreaterThan(strip.contentOffset.x, 1)
    }
}
