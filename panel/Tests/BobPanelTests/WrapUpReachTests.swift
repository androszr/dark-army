import XCTest
@testable import BobPanel

/// The wrap-up button's reach is `canClose`, defaulting false so an older
/// daemon draws no button rather than one that types `/clear`.
final class WrapUpReachTests: XCTestCase {

    private func decode(_ json: String) throws -> Agent {
        try JSONDecoder().decode(Agent.self, from: Data(json.utf8))
    }

    func testCanCloseTrue() throws {
        let agent = try decode(#"{"session_id":"s1","can_close":true}"#)
        XCTAssertTrue(agent.canClose)
    }

    func testCanCloseFalse() throws {
        let agent = try decode(#"{"session_id":"s1","can_close":false}"#)
        XCTAssertFalse(agent.canClose)
    }

    func testCanCloseAbsentIsFalse() throws {
        let agent = try decode(#"{"session_id":"s1"}"#)
        XCTAssertFalse(agent.canClose)
    }

    func testCanCloseOnACodexRow() throws {
        let agent = try decode(
            #"{"session_id":"codex:abc","provider":"codex","can_close":true}"#)
        XCTAssertEqual(agent.provider, "codex")
        XCTAssertTrue(agent.canClose)
        XCTAssertFalse(agent.canType)
    }

    func testWrapUpBarCaptionsNameTheCloseAndNotAClear() {
        let captions = [
            WrapUpBar.prompt,
            WrapUpBar.armedPrompt,
            WrapUpBar.button,
            WrapUpBar.armedButton,
        ]
        for caption in captions {
            let lower = caption.lowercased()
            XCTAssertTrue(lower.contains("close") || lower.contains("terminal"),
                          "\(caption) should name the close")
            XCTAssertFalse(lower.contains("clear"),
                           "\(caption) must not mention a clear")
        }
    }
}

/// `closeTerminal`, one press: one `close_terminal`, no second while the first
/// is on the wire, none where the daemon offers no close, and a refusal kept
/// with its code. A recording transport stands in for the daemon.
@MainActor
final class WrapUpReachTestsCloseTerminal: XCTestCase {
    override func setUp() async throws {
        CloseRecorder.reset()
        URLProtocol.registerClass(CloseRecorder.self)
    }

    override func tearDown() async throws {
        URLProtocol.unregisterClass(CloseRecorder.self)
    }

    private func closable(_ canClose: Bool = true) -> Agent {
        var agent = Agent.stub(sessionId: "s1")
        agent.canClose = canClose
        return agent
    }

    private func wait(until done: @escaping () -> Bool) async {
        for _ in 0..<200 where !done() {
            try? await Task.sleep(nanoseconds: 20_000_000)
        }
    }

    private var closes: [[String: Any]] {
        CloseRecorder.bodies.filter { $0["action"] as? String == "close_terminal" }
    }

    func testOnePressSendsOneCloseAndASecondInFlightNone() async {
        let actions = RowActions()
        let client = DaemonClient()
        actions.closeTerminal(closable(), client: client)
        actions.closeTerminal(closable(), client: client)
        await wait { !self.closes.isEmpty }
        try? await Task.sleep(nanoseconds: 100_000_000)
        XCTAssertEqual(closes.count, 1)
        XCTAssertEqual(closes.first?["session_id"] as? String, "s1")
        XCTAssertEqual(closes.first?["by_person"] as? String, "1")
    }

    func testNoCanCloseSendsNothing() async {
        let actions = RowActions()
        actions.closeTerminal(closable(false), client: DaemonClient())
        try? await Task.sleep(nanoseconds: 200_000_000)
        XCTAssertEqual(closes.count, 0)
    }

    func testARefusalKeepsItsWordsAndItsCode() async {
        CloseRecorder.status = 409
        let actions = RowActions()
        actions.closeTerminal(closable(), client: DaemonClient())
        await wait { !actions.refusals.isEmpty }
        XCTAssertEqual(actions.refusals["s1"], "a merge is running")
        XCTAssertEqual(actions.refusalCodes["s1"], "busy")
        XCTAssertFalse(actions.isWrappingUp(closable()), "a refused row is usable again")
    }
}

private final class CloseRecorder: URLProtocol {
    nonisolated(unsafe) static var bodies: [[String: Any]] = []
    nonisolated(unsafe) static var status = 200

    static func reset() {
        bodies = []
        status = 200
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        var data = request.httpBody ?? Data()
        if data.isEmpty, let stream = request.httpBodyStream {
            stream.open()
            var buffer = [UInt8](repeating: 0, count: 4096)
            while stream.hasBytesAvailable {
                let n = stream.read(&buffer, maxLength: buffer.count)
                if n <= 0 { break }
                data.append(contentsOf: buffer[0..<n])
            }
            stream.close()
        }
        let post = request.httpMethod == "POST"
        if post, let body = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] {
            Self.bodies.append(body)
        }
        let response = HTTPURLResponse(url: request.url!, statusCode: post ? Self.status : 503,
                                       httpVersion: "HTTP/1.1", headerFields: [:])!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        let refused = #"{"ok":false,"detail":"a merge is running","refusal_code":"busy"}"#
        client?.urlProtocol(self, didLoad: Data((Self.status == 200 ? "{}" : refused).utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
