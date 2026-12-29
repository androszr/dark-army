import AppKit
import XCTest
@testable import BobPanel

/// The links sent to Magpie, as the daemon's section says them.
@MainActor
final class MagpieLinksTests: XCTestCase {
    private func send(_ extra: [String: Any] = [:]) throws -> MagpieSend {
        var row: [String: Any] = ["id": "s-1", "url": "https://www.example.org/guide",
                                  "at": "2026-12-27T13:20:00+01:00", "state": "failed",
                                  "title": "A field guide", "detail": "It took too long."]
        row.merge(extra) { _, new in new }
        return try LibraryFixtures.decode(row)
    }

    func testEveryStateHasItsMarkAndAnUnknownOneIsQuiet() {
        for state in ["waiting", "queued", "running"] {
            XCTAssertEqual(MagpieRules.mark(state).tone, .plain, state)
            XCTAssertFalse(MagpieRules.mark(state).word.isEmpty, state)
        }
        XCTAssertEqual(MagpieRules.mark("filed").tone, .good)
        XCTAssertEqual(MagpieRules.mark("failed").tone, .failed)
        XCTAssertEqual(MagpieRules.mark("refused").tone, .failed)
        XCTAssertEqual(MagpieRules.mark("teleported").tone, .plain)
        XCTAssertEqual(MagpieRules.mark("teleported").word, "")
    }

    func testALinkWithNoTitleIsNamedByItsAddress() throws {
        XCTAssertEqual(MagpieRules.title(try send(["title": ""])), "example.org")
        XCTAssertEqual(MagpieRules.title(try send(["title": "", "url": "not an address"])),
                       "not an address")
    }

    func testOnlyAWebAddressIsEverOpened() {
        for raw in ["file:///etc/passwd", "javascript:alert(1)", "ssh://host", "", "words"] {
            XCTAssertNil(MagpieRules.link(raw), raw)
        }
        XCTAssertNotNil(MagpieRules.link("https://example.org"))
    }

    func testTheTimeIsTheHourTodayAndTheDayBefore() throws {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = try XCTUnwrap(TimeZone(secondsFromGMT: 3_600))
        let at = "2026-12-27T13:20:00+01:00"
        let day = try XCTUnwrap(ISO8601DateFormatter().date(from: at))
        XCTAssertEqual(MagpieRules.when(at, now: day, calendar: calendar), "13:20")
        XCTAssertEqual(MagpieRules.when(at, now: day.addingTimeInterval(86_400 * 3),
                                        calendar: calendar), "27 Dec, 13:20")
        XCTAssertEqual(MagpieRules.when("soon", now: day), "")
    }

    func testAnEmptySectionDecodesAndASlimFrameKeepsTheLast() throws {
        let empty: MagpieSection = try LibraryFixtures.decode([String: Any]())
        XCTAssertFalse(empty.supported)
        XCTAssertEqual(empty.sends, [])
        let slim: Snapshot = try LibraryFixtures.decode(["generated_at": 5])
        XCTAssertTrue(slim.carried.contains(.magpie))
        var held = Snapshot()
        held.magpie = try LibraryFixtures.magpie([["id": "s-1", "url": "https://example.org"]])
        var frame = slim
        DaemonClient.copy(.magpie, from: held, into: &frame)
        XCTAssertEqual(frame.magpie.sends.map(\.id), ["s-1"])
    }

    func testSearchReadsTheTitleTheAddressAndTheSentence() throws {
        let sends = [try send(), try send(["id": "s-2", "title": "Maps", "url": "https://a.net",
                                           "detail": "Saved."])]
        XCTAssertEqual(MagpieRules.shown(sends, query: "guide").map(\.id), ["s-1"])
        XCTAssertEqual(MagpieRules.shown(sends, query: "saved").map(\.id), ["s-2"])
        XCTAssertEqual(MagpieRules.shown(sends, query: " ").count, 2)
    }

    func testThePageSaysWhenItIsOffOrNotInstalled() throws {
        DemoWindow.startAccessibility()
        defer { DemoWindow.stopAccessibility() }
        let client = DaemonClient()
        let state = LibraryState(source: .magpie, presses: LibraryFixtures.presses(), isPage: false)
        for (section, phrase) in [
            (try LibraryFixtures.magpie([], enabled: false), "Open Settings"),
            (try LibraryFixtures.magpie([]), "Open Magpie"),
            (try LibraryFixtures.magpie([], installed: false), "No links yet"),
        ] {
            client.snapshot.magpie = section
            let window = DemoWindow(size: NSSize(width: 1_200, height: 700)) {
                LibraryView(state: state, client: client, scope: [], reads: false)
            }
            window.comes { window.says(phrase) }
            XCTAssertTrue(window.labels().contains(phrase), window.labels())
            window.close()
        }
    }
}
