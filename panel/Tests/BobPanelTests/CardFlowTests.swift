import XCTest
@testable import BobPanel

/// The Flow view's wire shape, places and words (`CardFlow.swift`).
final class CardFlowTests: XCTestCase {

    private func answer(_ json: String) throws -> CardFlow.Answer {
        try JSONDecoder().decode(CardFlow.Answer.self, from: Data(json.utf8))
    }

    private func lane(_ fields: String) throws -> CardFlow.Lane {
        try XCTUnwrap(answer(#"{"available":true,"lanes":[{\#(fields)}]}"#).lanes.first)
    }

    func testAnOlderOrBrokenAnswerBlanksNothing() throws {
        let got = try answer("""
        {"available":true,"say":7,"waiting":{"count":"three"},
         "lanes":[{"id":"a","title":"A card","state":"melting","column":"orbit",
                   "since":"soon","past":[{"column":"build"}]}]}
        """)
        XCTAssertEqual(got.say.tone, "empty")
        XCTAssertEqual(got.waiting.count, 0)
        XCTAssertEqual(got.sinceStart.merged, 0)
        XCTAssertEqual(got.lanes.map(\.title), ["A card"])
        XCTAssertEqual(got.lanes[0].state, "moving")
        XCTAssertEqual(got.lanes[0].column, "build")
        XCTAssertEqual(got.lanes[0].past.first?.seconds, 0)
    }

    func testAChangedStepGivesANewPlaceAndNoSlideUnderReduceMotion() throws {
        let building = try lane(#""column":"build","since":1000,"known":true,"half":600,"slow_at":1200"#)
        let checking = try lane(#""column":"check","since":1600,"known":true,"half":600,"slow_at":1200"#)
        XCTAssertGreaterThan(CardFlow.face(checking, now: 1600),
                             CardFlow.face(building, now: 1600))
        XCTAssertEqual(CardFlow.progress(building, now: 1600), 0.6, accuracy: 0.001)
        XCTAssertLessThan(CardFlow.face(building, now: 90_000), CardFlow.edges[2])
        XCTAssertTrue(CardFlow.slides(reduceMotion: false))
        XCTAssertFalse(CardFlow.slides(reduceMotion: true))
    }

    func testTheWordsWithAndWithoutAUsualTime() throws {
        let known = try lane(#""doing":"Building","since":1000,"known":true,"half":2160,"note":"in the test line 5 min""#)
        XCTAssertEqual(CardFlow.words(known, now: 1000 + 41 * 60),
                       "Building 41 min, usually 36 min, in the test line 5 min")
        let unknown = try lane(#""doing":"Checking","since":1000"#)
        XCTAssertEqual(CardFlow.words(unknown, now: 1000 + 125 * 60),
                       "Checking 2 h 05, No usual time yet")
        XCTAssertEqual(CardFlow.time(9 * 3600), "9 h")
    }
}
