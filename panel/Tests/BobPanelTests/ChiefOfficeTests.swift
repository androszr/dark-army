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
}
