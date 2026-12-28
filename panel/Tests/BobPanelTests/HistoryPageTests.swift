import XCTest
@testable import BobPanel

/// History's two reads as the page draws them, and the rules of its findings.
/// `StubHistory` answers `/api/history`, `StubInsights` the insights; nothing
/// opens a socket.
@MainActor
final class HistoryPageTests: XCTestCase {
    override func setUp() async throws {
        StubHistory.delay = 0
        StubInsights.status = 200
        StubInsights.delay = 0
        URLProtocol.registerClass(StubHistory.self)
        URLProtocol.registerClass(StubInsights.self)
    }

    override func tearDown() async throws {
        URLProtocol.unregisterClass(StubHistory.self)
        URLProtocol.unregisterClass(StubInsights.self)
        StubHistory.delay = 0
    }

    func testEachReadFailsAloneWithItsReason() async {
        let client = DaemonClient()
        StubInsights.status = 500
        await client.refreshHistory()
        guard case .failed(let reason) = client.insightsFetched.state else {
            return XCTFail("the findings should have failed")
        }
        XCTAssertTrue(reason.contains("500"), reason)
        XCTAssertNotNil(client.historyFetched.value, "the other half stays")
        XCTAssertTrue(client.historyFreshness.failed)
    }

    func testAFailureOverAHeldAnswerKeepsItAndSaysWhy() async {
        let client = DaemonClient()
        await client.refreshHistory()
        XCTAssertNil(oldCopy(client))
        StubInsights.status = 503
        await client.refreshHistory()
        XCTAssertEqual(client.insightsFetched.value?.headline, "Cards finish faster")
        XCTAssertNotNil(oldCopy(client))
        XCTAssertTrue(client.insightsFetched.reason.contains("503"))
        StubInsights.status = 200
        await client.refreshHistory()
        XCTAssertNil(oldCopy(client), "a good read takes the line away")
    }

    private func oldCopy(_ client: DaemonClient) -> Date? {
        if case .shown(_, let old) = client.insightsFetched.state { return old }
        return nil
    }

    func testLeavingDuringAReadIsNoFailure() async {
        let client = DaemonClient()
        StubHistory.delay = 0.4
        StubInsights.delay = 0.4
        let read = Task { await client.refreshHistory() }
        try? await Task.sleep(for: .milliseconds(80))
        read.cancel()
        await read.value
        XCTAssertEqual(client.historyFetched.state, .loading)
        XCTAssertEqual(client.insightsFetched.state, .loading)
        XCTAssertFalse(client.historyFreshness.failed)
    }

    func testRefreshReadsAgainInsideTheTenMinutes() async {
        let client = DaemonClient()
        await client.refreshHistory()
        let before = StubHistory.requests
        await client.refreshHistory()
        XCTAssertEqual(StubHistory.requests, before + 1)
    }

    func testNoDatabaseYetIsEmptyAndNoAnswerHasItsOwnWords() {
        let client = DaemonClient()
        client.historyLoad = .empty
        XCTAssertEqual(client.historyFetched.state, .empty)
        client.historyLoad = .failed("")
        XCTAssertEqual(client.historyFetched.state, .failed(reason: FetchedRule.noAnswer))
    }

    // MARK: the findings

    private func finding(_ kind: String, verb: String, cards: Int = 0) -> Insights.Finding {
        var out = Insights.Finding()
        out.kind = kind
        out.title = kind
        out.verb = verb
        out.verbLabel = verb.isEmpty ? "" : "Do it"
        out.cards = (0..<cards).map { index in
            var card = Insights.FindingCard()
            card.cardId = "\(kind)\(index)"
            return card
        }
        return out
    }

    func testTheFirstButtonIsTheFilledOneWhateverItsVerb() {
        let first = finding("a", verb: "mission_control")
        let second = finding("b", verb: "review_merge_all")
        XCTAssertEqual(InsightsFindingRules.filled([first, second], open: "")?.id, first.id)
        XCTAssertNil(InsightsFindingRules.filled([finding("c", verb: "")], open: ""))
    }

    func testTheFirstFindingShowsCardsAndAnyOtherOnlyWhenOpened() {
        let one = finding("a", verb: "show_cards", cards: 5)
        XCTAssertEqual(InsightsFindingRules.cards(one, first: true, open: "").count, 3)
        XCTAssertEqual(InsightsFindingRules.cards(one, first: false, open: "").count, 0)
        XCTAssertEqual(InsightsFindingRules.cards(one, first: false, open: one.id).count, 5)
        XCTAssertTrue(InsightsFindingRules.offers(one, first: true, open: ""))
        XCTAssertFalse(InsightsFindingRules.offers(finding("b", verb: "show_cards", cards: 2),
                                                   first: true, open: ""),
                       "nothing left to show")
    }

    // MARK: the bar and the charts

    func testTheLastAssistantCannotBeTurnedOff() {
        XCTAssertTrue(HistoryAssistants.picked("grok", claude: true, grok: true) == (true, false))
        XCTAssertTrue(HistoryAssistants.picked("claude", claude: true, grok: false) == (true, false))
    }

    func testPointingAtADayNamesIt() {
        var day = Insights.ChartDay()
        day.label = "11 Dec"
        day.finished = 2
        XCTAssertEqual(InsightsThroughput.words(day), "11 Dec · 2 finished")
        XCTAssertEqual(InsightsThroughput.index(x: 299, width: 300, count: 30), 29)
        XCTAssertNil(InsightsThroughput.index(x: 301, width: 300, count: 30))
        XCTAssertEqual([699, 700, 1_000].map { HistoryDeskLayout.columns($0) }, [1, 2, 3])
    }
}

/// Answers `/api/history-insights` in-process, as `StubHistory` does.
final class StubInsights: URLProtocol {
    static var status = 200
    static var delay: TimeInterval = 0

    override class func canInit(with request: URLRequest) -> Bool {
        request.url?.path == "/api/history-insights"
    }

    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        guard let url = request.url,
              let response = HTTPURLResponse(url: url, statusCode: Self.status,
                                             httpVersion: "HTTP/1.1", headerFields: nil)
        else { return }
        let body = Data(#"{"available": true, "headline": "Cards finish faster"}"#.utf8)
        let client = self.client
        DispatchQueue.global().asyncAfter(deadline: .now() + Self.delay) { [weak self] in
            guard let self else { return }
            client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: body)
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    override func stopLoading() {}
}
