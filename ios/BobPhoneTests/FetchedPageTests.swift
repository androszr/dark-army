import XCTest
@testable import BobPhone

/// One loading, failed, old and empty rule for every fetched page.
final class FetchedPageTests: XCTestCase {
    private func take(_ fetch: inout Fetched<[Int]>, _ reply: [Int]?, _ why: String = "") {
        fetch.take(reply, reason: why, isEmpty: { $0.isEmpty },
                   now: Date(timeIntervalSince1970: 100))
    }

    func testTheFirstFailureSaysWhy() {
        var fetch = Fetched<[Int]>()
        XCTAssertEqual(fetch.state, .loading)
        take(&fetch, nil)
        XCTAssertEqual(fetch.state, .failed(reason: FetchedRule.noAnswer))
        take(&fetch, nil, "The Mac said no.")
        XCTAssertEqual(fetch.state, .failed(reason: "The Mac said no."))
        XCTAssertEqual(FetchedRule.failedTitle("The plans"), "The plans did not load")
    }

    func testAFailureAfterASuccessKeepsTheContentAndItsAge() {
        var fetch = Fetched<[Int]>()
        take(&fetch, [1])
        XCTAssertEqual(fetch.state, .shown([1], old: nil))
        take(&fetch, nil)
        XCTAssertEqual(fetch.state, .shown([1], old: Date(timeIntervalSince1970: 100)))
        take(&fetch, nil)
        XCTAssertEqual(fetch.state, .shown([1], old: Date(timeIntervalSince1970: 100)))
        take(&fetch, [2])
        XCTAssertEqual(fetch.state, .shown([2], old: nil))
    }

    func testEmptyIsAnAnswerAndAFailureAfterItIsSaid() {
        var fetch = Fetched<[Int]>()
        take(&fetch, [])
        XCTAssertEqual(fetch.state, .empty)
        take(&fetch, nil)
        XCTAssertEqual(fetch.state, .failed(reason: FetchedRule.noAnswer))
        take(&fetch, [3])
        XCTAssertEqual(fetch.state, .shown([3], old: nil))
    }

    func testTryAgainOnAFailedPageReadsAsLoading() {
        var fetch = Fetched<[Int]>()
        take(&fetch, nil, "The Mac said no.")
        fetch.retrying()
        XCTAssertEqual(fetch.state, .loading)
        XCTAssertEqual(fetch.reason, "")
        take(&fetch, [1])
        fetch.retrying()
        XCTAssertEqual(fetch.state, .shown([1], old: nil))
    }

    func testAHeldCopyShowsAtOnceWithNoLine() {
        var fetch = Fetched<[Int]>()
        fetch.hold([1], isEmpty: { $0.isEmpty })
        XCTAssertEqual(fetch.state, .shown([1], old: nil))
        take(&fetch, nil)
        XCTAssertEqual(fetch.state, .shown([1], old: .distantPast))
        XCTAssertEqual(FetchedRule.oldLine(.distantPast, reason: ""),
                       "An earlier copy. Your Mac did not answer.")
    }

    func testALateReplyForAnotherSubjectIsDroppedByTheLoadRules() {
        XCTAssertNil(PlansLoad.apply(requested: "a", current: "b", fetched: PlanIndex()))
        XCTAssertNil(ReportsLoad.apply(requested: "a", current: "b",
                                       fetched: ScoutReportIndex()))
        XCTAssertNil(KnowledgeLoad.apply(requested: "a", current: "b",
                                         fetched: KnowledgeReport()))
        var fetch = Fetched<[Int]>()
        take(&fetch, [1])
        fetch.reset()
        XCTAssertEqual(fetch.state, .loading)
    }
}
