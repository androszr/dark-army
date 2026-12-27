import Foundation

/// One held line, as `RelaySocket` uses it.
@MainActor
protocol LinkLine: AnyObject {
    func resume()
    func send(_ text: String) async throws
    /// One message; nil for a message that is not text.
    func receive(_ done: @escaping @MainActor (Result<String?, Error>) -> Void)
    func ping(_ done: @escaping @MainActor (Bool) -> Void)
    func cancel()
}

/// Everything the away path touches outside the process: the time, a sleep,
/// the mailbox, the home address, the live line and the network path. `.live`
/// is the phone; the tests hand in a pretend one (`PretendMac.swift`).
@MainActor
struct LinkWorld {
    var now: () -> Date
    var sleep: (TimeInterval) async throws -> Void
    /// A mailbox request. The second closure runs when the answer **begins**
    /// to arrive; the value returns once the whole body has.
    var mailbox: (URLRequest, @escaping @MainActor () -> Void) async throws -> (Data, URLResponse)
    var home: (URLRequest) async throws -> (Data, URLResponse)
    var line: (URLRequest) -> LinkLine
    /// Watch the network path until the returned closure is called.
    var watchPath: (@escaping @MainActor (PathState) -> Void) -> (() -> Void)
    var defaults: UserDefaults
    /// An answer unpacked off the main actor, always `StateFrame.offMain` on
    /// the phone. Here so a test's clock can see the work and wait for it.
    var unpack: (Data) async -> StateFrame = { await StateFrame.offMain($0) }

    static var live: LinkWorld {
        LinkWorld(
            now: { Date() },
            sleep: { try await Task.sleep(nanoseconds: UInt64(max(0, $0) * 1_000_000_000)) },
            mailbox: { try await LinkFetch.streamed($0, began: $1) },
            home: { try await URLSession.shared.data(for: $0) },
            line: { URLSessionLine($0) },
            watchPath: { NetworkWatch.start($0) },
            defaults: .standard)
    }
}

private enum LinkFetch {
    /// Off the main actor: the body is read byte by byte, and a whole
    /// picture is hundreds of kilobytes.
    static func streamed(_ request: URLRequest,
                         began: @escaping @MainActor () -> Void) async throws -> (Data, URLResponse) {
        let (bytes, response) = try await URLSession.shared.bytes(for: request)
        await began()
        var data = Data()
        // The length is the server's word (-1 when unsaid): never reserve
        // more than a frame can be.
        data.reserveCapacity(min(max(0, Int(response.expectedContentLength)),
                                 RelayTransport.frameMaxBytes))
        for try await byte in bytes { data.append(byte) }
        return (data, response)
    }
}

/// `URLSessionWebSocketTask` behind `LinkLine`.
@MainActor
private final class URLSessionLine: LinkLine {
    private let task: URLSessionWebSocketTask

    init(_ request: URLRequest) { task = URLSession.shared.webSocketTask(with: request) }

    func resume() { task.resume() }
    func send(_ text: String) async throws { try await task.send(.string(text)) }

    func receive(_ done: @escaping @MainActor (Result<String?, Error>) -> Void) {
        task.receive { result in
            let mapped: Result<String?, Error> = result.map { message in
                if case .string(let text) = message { return text }
                return nil
            }
            Task { @MainActor in done(mapped) }
        }
    }

    func ping(_ done: @escaping @MainActor (Bool) -> Void) {
        task.sendPing { error in
            let ok = error == nil
            Task { @MainActor in done(ok) }
        }
    }

    func cancel() { task.cancel(with: .goingAway, reason: nil) }
}
