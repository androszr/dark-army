import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The Autopilot page and a goal's card in a window far off every screen, read
/// as VoiceOver reads them.
@MainActor
final class AutopilotFrameTests: XCTestCase {
    private typealias F = AutopilotFixtures

    override func setUp() async throws { _ = NSApplication.shared }
    override func tearDown() async throws { DemoWindow.stopAccessibility() }

    static func pane(_ page: AutopilotPageState, _ client: DaemonClient,
                     needs: [InboxItem] = []) -> AutopilotPane {
        AutopilotPane(client: client, page: page, needs: needs, scope: [], reads: false)
    }

    private func draw<V: View>(_ view: V, width: CGFloat, height: CGFloat,
                               solid: Bool = false, says: String = "") -> DemoWindow {
        DemoWindow.startAccessibility()
        var look = LookOptions()
        look.solidBars = solid
        let window = DemoWindow(size: NSSize(width: width, height: height)) {
            view.environment(\.lookOptions, look)
        }
        window.rest { says.isEmpty || window.says(says) }
        return window
    }

    private func staysInside(_ window: DemoWindow, _ note: String) {
        let page = window.window.frame
        for element in window.elements() {
            guard let frame: NSRect = element.accessibilityFrame?(), frame.width > 0 else { continue }
            XCTAssertGreaterThanOrEqual(frame.minX, page.minX - 1, note)
            XCTAssertLessThanOrEqual(frame.maxX, page.maxX + 1, note)
        }
    }

    /// 724 is the page in the smallest window, 510 with the Chief column open.
    func testNothingLeavesTheSmallestPageWithTwelveGoalsAndLongTitles() throws {
        let page = try F.state(try F.page(needs: [F.need("stop", "s2", "The review said STOP")],
                                          long: true), extra: 8, long: true)
        let client = F.client(try F.snapshot(long: true))
        for (width, solid) in [(CGFloat(724), false), (510, false), (1_180, true)] {
            let window = draw(Self.pane(page, client, needs: [F.asking]),
                              width: width, height: 544, solid: solid,
                              says: "Lessons for every pilot")
            staysInside(window, "\(width)")
            let words = window.words()
            XCTAssertTrue(words.contains("Needs you"), words)
            XCTAssertTrue(words.contains("Lessons for every pilot"))
            window.close()
        }
    }

    func testAGoalWithNoDataAndAPageThatDidNotLoadSayWhatTheyAre() throws {
        let bare = draw(Self.pane(try F.state(try F.page(bare: true)), F.client(try F.snapshot())),
                        width: 724, height: 544, says: "The pilot has not filed any steps yet.")
        XCTAssertTrue(bare.words().contains("The pilot has not filed any steps yet."), bare.words())
        bare.close()
        let failed = AutopilotPageState(presses: LibraryFixtures.presses())
        failed.apply(list: nil)
        let window = draw(Self.pane(failed, F.client(try F.snapshot())), width: 724, height: 544,
                          says: "The goals did not load")
        defer { window.close() }
        XCTAssertTrue(window.words().contains("The goals did not load"), window.words())
        XCTAssertTrue(window.press { $0 == LookWords.tryAgain })
        XCTAssertEqual(failed.goalsRead.state, .loading)
    }

    func testAGoalsCardFitsTheCardWindowAndTheAgentsPage() throws {
        let snapshot = try F.snapshot(long: true)
        let client = F.client(snapshot)
        let card = try XCTUnwrap(snapshot.board.cards.first { $0.id == "g1" })
        let page = try F.state(try F.page(long: true))
        for width in [CGFloat(380), 640] {
            let window = draw(ScrollView { GoalMissionBand(client: client, card: card, page: page) },
                              width: width, height: 700, says: "2 of 5 steps done")
            staysInside(window, "\(width)")
            let words = window.words()
            XCTAssertTrue(words.contains("2 of 5 steps done"), words)
            XCTAssertTrue(words.contains("Done when"))
            window.close()
        }
        // Too little room for the whole card: the answers keep their height.
        let ask = try XCTUnwrap(AskModel.ask(session: "cipher-1", in: snapshot))
        XCTAssertGreaterThan(ask.options.count, 1)
        let tight = draw(GoalMissionBand(client: client, card: card, page: page)
            .frame(maxHeight: .infinity, alignment: .top), width: 380, height: 420)
        defer { tight.close() }
        tight.answersAreWhole(ask.options.map {
            LookOption(id: $0.label, label: $0.label, detail: $0.detail, recommended: false)
        }, select: false, "goal card")
    }
}
