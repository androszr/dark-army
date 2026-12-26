import XCTest
@testable import BobPanel

final class FetchedPageTests: XCTestCase {
    private func taken(_ fetched: inout Fetched<[Int]>, _ reply: [Int]?, reason: String = "") {
        fetched.take(reply, reason: reason, isEmpty: { $0.isEmpty })
    }

    func testAFirstReadShowsOrIsEmpty() {
        var fetched = Fetched<[Int]>()
        XCTAssertEqual(fetched.state, .loading)
        taken(&fetched, [1])
        XCTAssertEqual(fetched.value, [1])
        var none = Fetched<[Int]>()
        taken(&none, [])
        XCTAssertEqual(none.state, .empty)
    }

    func testAFailedFirstReadSaysWhy() {
        var fetched = Fetched<[Int]>()
        taken(&fetched, nil)
        XCTAssertEqual(fetched.state, .failed(reason: "Dark Army did not answer."))
        var told = Fetched<[Int]>()
        taken(&told, nil, reason: "No such plan.")
        XCTAssertEqual(told.state, .failed(reason: "No such plan."))
    }

    func testAFailedLaterReadKeepsTheCopyAndItsTime() {
        var fetched = Fetched<[Int]>()
        fetched.take([1], isEmpty: { $0.isEmpty }, now: Date(timeIntervalSince1970: 100))
        taken(&fetched, nil)
        XCTAssertEqual(fetched.state, .shown([1], old: Date(timeIntervalSince1970: 100)))
        // A second failure keeps the first copy's time.
        taken(&fetched, nil)
        XCTAssertEqual(fetched.state, .shown([1], old: Date(timeIntervalSince1970: 100)))
        XCTAssertEqual(fetched.value, [1])
    }

    func testTryAgainReadsAsLoadingAndASubjectChangeForgets() {
        var fetched = Fetched<[Int]>()
        taken(&fetched, nil)
        fetched.retrying()
        XCTAssertEqual(fetched.state, .loading)
        taken(&fetched, [2])
        fetched.retrying()
        XCTAssertEqual(fetched.value, [2])
        fetched.reset()
        XCTAssertEqual(fetched.state, .loading)
    }

    func testTheOldLineAndTheTitle() {
        XCTAssertEqual(FetchedRule.failedTitle("The plans"), "The plans did not load")
        XCTAssertEqual(FetchedRule.oldLine(.distantPast, reason: ""),
                       "Showing an earlier copy. Dark Army did not answer.")
        XCTAssertTrue(FetchedRule.oldLine(Date(), reason: "")
            .hasPrefix("Showing what was read at "))
    }

    @MainActor
    func testASilentLinkWarnsOnce() {
        XCTAssertFalse(FetchedPage<[Int], Never>.warns(.silent(since: Date())))
        XCTAssertTrue(FetchedPage<[Int], Never>.warns(.live))
    }
}
