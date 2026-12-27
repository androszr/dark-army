import XCTest
@testable import BobPanel

final class ChiefOfficeTests: XCTestCase {
    func testSceneFollowsHisMood() {
        XCTAssertEqual(ChiefOffice.scene(.working), .working)
        XCTAssertEqual(ChiefOffice.scene(.browsing), .working)
        XCTAssertEqual(ChiefOffice.scene(.coffee), .waiting)
        XCTAssertEqual(ChiefOffice.scene(.needsYou), .waiting)
        XCTAssertEqual(ChiefOffice.scene(.offDuty), .away)
    }

    func testFramesArePureAndDrawSomething() {
        for scene in [ChiefOffice.Scene.waiting, .working, .away] {
            let a = ChiefOffice.frame(scene, t: 2.9), b = ChiefOffice.frame(scene, t: 2.9)
            XCTAssertEqual(a, b)
            XCTAssertGreaterThan(a.figure.count, 100)
            XCTAssertGreaterThan(a.skyline.count, 20)
            XCTAssertEqual(a.figure.w, ChiefOffice.columns)
            XCTAssertEqual(a.figure.h, ChiefOffice.rows)
        }
    }

    func testWaitingAndWorkingDiffer() {
        let wait = ChiefOffice.frame(.waiting, t: 1), work = ChiefOffice.frame(.working, t: 1)
        XCTAssertNotEqual(wait.figure, work.figure)
        // Working, the screen throws more light toward him than it does idle.
        XCTAssertGreaterThan(work.soft.count, ChiefOffice.frame(.away, t: 1).soft.count)
    }

    func testTheSceneMoves() {
        XCTAssertNotEqual(ChiefOffice.frame(.working, t: 0), ChiefOffice.frame(.working, t: 0.5))
        XCTAssertNotEqual(ChiefOffice.frame(.waiting, t: 0), ChiefOffice.frame(.waiting, t: 2.9))
    }

    func testTheEmptyOfficeHasNoOneInIt() {
        let away = ChiefOffice.frame(.away, t: 3)
        XCTAssertEqual(away.soft.count, 0)
    }

    /// The clock is the view's own, so a tick never lays the window out: it
    /// rests off a window and under Reduce Motion, and a click passes through.
    @MainActor
    func testTheDrawingKeepsItsOwnClockAndDraws() throws {
        let view = ChiefOfficeNSView(frame: NSRect(x: 0, y: 0, width: 288, height: 84))
        view.show(.working, still: true)
        XCTAssertFalse(view.ticking)
        XCTAssertNil(view.hitTest(NSPoint(x: 10, y: 10)))
        let rep = try XCTUnwrap(view.bitmapImageRepForCachingDisplay(in: view.bounds))
        view.cacheDisplay(in: view.bounds, to: rep)
        var inked = 0
        for x in stride(from: 0, to: rep.pixelsWide, by: 2) {
            for y in stride(from: 0, to: rep.pixelsHigh, by: 2)
            where (rep.colorAt(x: x, y: y)?.alphaComponent ?? 0) > 0.1 { inked += 1 }
        }
        XCTAssertGreaterThan(inked, 200)
    }
}
