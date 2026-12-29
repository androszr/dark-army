import SwiftUI
import XCTest
@testable import BobPanel

/// The strip's menu: its rules, a press from it, and what closes it. The
/// windows are built and never put on the screen; the client is never started.
@MainActor
final class StripMenuTests: XCTestCase {
    private final class Desk {
        var picture = Snapshot()
        var sent: [AskWire] = []
        var result = ActionResult(ok: true, detail: "")
        var lines: [(name: String, value: [String: Any])] = []
        var ways: [StripMenuModel.Way] = []

        func lines(_ name: String) -> [[String: Any]] {
            lines.filter { $0.name == name }.map(\.value)
        }
    }

    private let anchor = CGRect(x: 900, y: 1000, width: 80, height: 24)

    private func menu(seconds: Double = 0.3) throws
        -> (StripMenuWindowController, AskPresses, DaemonClient, Desk) {
        let desk = Desk()
        desk.picture = try AskFixtures.snapshot()
        let presses = AskPresses(
            seconds: seconds,
            send: { wire in
                desk.sent.append(wire)
                return desk.result
            },
            snapshot: { desk.picture }, now: { 1_000 }, track: { _, _ in },
            countUndo: { _ in })
        let client = DaemonClient()
        client.visible = false
        let menu = StripMenuWindowController(
            client: client, presses: presses, onScreen: false,
            send: { desk.lines.append(($0, $1 as? [String: Any] ?? [:])) },
            track: { _, _ in })
        menu.onLeave = { desk.ways.append($0) }
        return (menu, presses, client, desk)
    }

    private func question(_ desk: Desk) -> Ask {
        AskModel.asks([AskFixtures.question], in: desk.picture)[0]
    }

    private func permission(_ desk: Desk) -> Ask {
        AskModel.asks([AskFixtures.permission], in: desk.picture)[0]
    }

    private func pass(_ seconds: Double) async throws {
        try await Task.sleep(for: .seconds(seconds))
    }

    func testAnAnswerFromTheMenuGoesOnceAfterItsWait() async throws {
        let (menu, presses, _, desk) = try menu()
        menu.open(anchor: anchor)
        presses.answer(question(desk), option: 0, from: .menu, byKey: true)
        XCTAssertEqual(desk.sent, [])
        try await pass(0.6)
        XCTAssertEqual(desk.sent, [.option(session: "cipher-1", questionId: "q-forecast",
                                           index: 0)])
        XCTAssertEqual(desk.lines.map(\.name), [], "the menu shows its own Undo")
        menu.close()
    }

    func testAnswersHeldWhenItClosesAreToldOnceEachAndUndoIsAnId() async throws {
        let (menu, presses, client, desk) = try menu(seconds: 0.6)
        menu.open(anchor: anchor)
        presses.answer(question(desk), option: 0, from: .menu, byKey: false)
        presses.permit(permission(desk), allow: true, from: .menu, byKey: false)
        menu.close()
        menu.close()
        let told = desk.lines("held_press")
        XCTAssertEqual(told.map { $0["words"] as? String },
                       ["You answered Cipher: Open-Meteo", "You allowed: run a command"])
        XCTAssertEqual(Set(told.compactMap { $0["id"] as? String }).count, 2)
        XCTAssertTrue(client.stripMenuOpen, "what it is compared with stays today's")
        menu.undo(id: "nobody")
        menu.undo(id: try XCTUnwrap(told[0]["id"] as? String))
        try await pass(1)
        XCTAssertEqual(desk.sent.count, 1, "the one taken back sends nothing")
        XCTAssertEqual(desk.lines("held_press_ended").map { $0["outcome"] as? String },
                       ["undone", "sent"])
        XCTAssertFalse(client.stripMenuOpen)
    }

    func testAnAnswerThatIsGoneSaysSoAfterTheMenuClosed() async throws {
        let (menu, presses, _, desk) = try menu()
        menu.open(anchor: anchor)
        presses.answer(question(desk), option: 0, from: .menu, byKey: false)
        menu.close()
        desk.picture.agents = Agents()
        try await pass(0.6)
        XCTAssertEqual(desk.sent, [])
        let ended = try XCTUnwrap(desk.lines("held_press_ended").last)
        XCTAssertEqual(ended["outcome"] as? String, "refused")
        XCTAssertEqual(ended["sentence"] as? String, AskRules.answeredAlready)
    }

    func testOpenAgainTheMenuTakesItsUndoBack() throws {
        let (menu, presses, _, desk) = try menu(seconds: 5)
        menu.open(anchor: anchor)
        desk.picture = try AskFixtures.parked(session: "s-9")
        presses.answer(AskModel.asks([AskFixtures.parkedItem], in: desk.picture)[0],
                       option: 1, from: .menu, byKey: false)
        menu.close()
        let told = desk.lines("held_press")
        XCTAssertEqual([told.first?["session_id"] as? String, told.first?["words"] as? String],
                       ["s-9", "You answered: Files"], "the card's title is not who was told")
        menu.open(anchor: anchor)
        XCTAssertEqual(desk.lines("held_press_ended").last?["outcome"] as? String, "shown")
        XCTAssertEqual(presses.held.count, 1)
        presses.dropHeld()
        menu.close()
    }

    func testStopEverythingArmsFirstAndSendsNoHeldAnswer() async throws {
        let (menu, presses, _, desk) = try menu()
        menu.open(anchor: anchor)
        presses.answer(question(desk), option: 0, from: .menu, byKey: false)
        var now = Date()
        var sent = 0
        menu.clock = { now }
        LookPresses.shared.press(id: "stop-test", words: "Done", counts: nil) { sent += 1 }
        menu.model?.onStop?()
        XCTAssertEqual(menu.model?.armed, true)
        now += StripMenuRules.armGuardSeconds - 0.1
        menu.model?.onStop?()
        XCTAssertEqual(desk.lines("kill_all").count, 0, "a double-click confirms nothing")
        XCTAssertEqual(menu.model?.armed, true)
        now += 0.2
        menu.model?.onStop?()
        XCTAssertEqual(desk.lines("kill_all").count, 1)
        XCTAssertNil(LookPresses.shared.current, "the window's own held press goes too")
        LookPresses.shared.flush()
        try await pass(0.6)
        XCTAssertEqual(desk.sent, [])
        XCTAssertEqual(sent, 0)
    }

    func testTheNextQuestionOfASessionDoesNotInheritTheKeyboard() throws {
        let desk = Desk()
        desk.picture = try AskFixtures.snapshot()
        let first = question(desk)
        let keyed = StripMenuRules.keyboardCard([first])
        XCTAssertEqual(keyed, first.proof)
        var next = first
        next.proof = "q-next"
        XCTAssertEqual(next.id, first.id, "the session is the same one")
        XCTAssertNotEqual(keyed, next.proof, "what the view compares")
    }

    func testWhatClosesIt() throws {
        let (menu, _, client, desk) = try menu()
        menu.toggle(anchor: anchor)
        XCTAssertTrue(menu.isOpen)
        XCTAssertTrue(client.stripMenuOpen)
        XCTAssertFalse(client.visible, "a menu is not the window being seen")
        menu.clicked(at: CGPoint(x: anchor.midX, y: anchor.midY))
        XCTAssertTrue(menu.isOpen, "a click on the strip brings its own answer")
        menu.toggle(anchor: anchor)
        XCTAssertFalse(menu.isOpen, "a second right-click")
        XCTAssertFalse(client.stripMenuOpen)
        menu.open(anchor: anchor)
        menu.clicked(at: CGPoint(x: -9_000, y: -9_000))
        XCTAssertFalse(menu.isOpen, "a click elsewhere")
        menu.open(anchor: anchor)
        menu.model?.onLeave?(.need("q"))
        XCTAssertFalse(menu.isOpen)
        XCTAssertEqual(desk.ways, [.need("q")])
        menu.open(anchor: anchor)
        menu.model?.onLeave?(.quit)
        XCTAssertEqual(desk.lines.last?.name, "quit_app")
    }

    func testTheKeysItTakes() {
        func key(_ characters: String?, escape: Bool = false, command: Bool = false,
                 others: Bool = false) -> StripMenuRules.Key {
            StripMenuRules.key(characters: characters, escape: escape, command: command,
                               others: others)
        }
        XCTAssertEqual(key(nil, escape: true), .close)
        XCTAssertEqual(key(",", command: true), .settings)
        XCTAssertEqual(key("q", command: true), .quit)
        XCTAssertEqual(key("z", command: true), .undo)
        XCTAssertEqual(key("z", command: true, others: true), .other)
        XCTAssertEqual(key("1"), .other)
    }

    func testNeverReadyBeforeALivePicture() {
        let asked = Date(timeIntervalSince1970: 100)
        func page(_ live: Bool, _ after: Double) -> StripMenuRules.Page {
            StripMenuRules.page(live: live, askedAt: asked,
                                now: asked.addingTimeInterval(after))
        }
        XCTAssertEqual(page(false, 1), .loading)
        XCTAssertEqual(page(false, 5), .failed)
        XCTAssertEqual(page(true, 9), .ready)
    }

    func testWhatIsDrawn() throws {
        let desk = Desk()
        desk.picture = try AskFixtures.snapshot()
        let row = AskModel.asks([AskFixtures.check], in: desk.picture)[0]
        var rows = (0..<5).map { index -> Ask in
            var ask = row
            ask.id = .item(id: "\(index)")
            return ask
        }
        XCTAssertEqual(StripMenuRules.shown(rows) { _ in false }.count, 3)
        XCTAssertEqual(StripMenuRules.shown(rows) { $0.id == .item(id: "4") }.map(\.id),
                       [.item(id: "0"), .item(id: "1"), .item(id: "4")])
        XCTAssertEqual(StripMenuRules.showAll(count: 5, shown: 3), "Show all 5")
        XCTAssertNil(StripMenuRules.showAll(count: 3, shown: 3))
        rows = [permission(desk), question(desk)]
        XCTAssertEqual(StripMenuRules.keyboardCard(rows), question(desk).proof,
                       "Return must never allow what nobody chose")
        XCTAssertEqual(StripMenuRules.working(4, nextFinish: 720),
                       "4 working · next done in 12 min")
        XCTAssertEqual(StripMenuRules.working(0, nextFinish: 0), "Nobody is working")
        XCTAssertEqual(StripMenuRules.pauseTitle(until: 0), "Pause notifications for an hour")
        XCTAssertEqual(StripMenuRules.pauseNote(until: 0), "")
        XCTAssertEqual(StripMenuRules.pauseTitle(until: 1_000), "Resume notifications")
        XCTAssertTrue(StripMenuRules.pauseNote(until: 1_000).hasPrefix("until "))
    }

    func testTheListIsTheWindowsOwn() throws {
        let picture = try AskFixtures.snapshot()
        let needs = NeedsYou.waiting(in: picture, now: picture.agentsStamp)
        XCTAssertFalse(needs.items.isEmpty)
        XCTAssertEqual(needs.section.count, picture.needsYou.count)
    }
}
