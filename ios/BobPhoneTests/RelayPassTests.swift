import XCTest
@testable import BobPhone

/// The relay pass the phone presents (`RelayPass.swift`) against the Mac's
/// cross-language vector (`host/tests/fixtures/relay-pass/vector.json`,
/// written by `relay.py`, pinned there byte for byte and verified by both
/// relays' `pass.js`), and the record's tolerance for a pass it never held.
@MainActor
final class RelayPassTests: XCTestCase {
    private static let when = Date(timeIntervalSince1970: 1765000000)

    private static let passes: [String: String] = [
        "00000000000000000000000000000001": "4b388aecba0b5494fd60d17800f5d403cfe408988c908642527addd7b3a6d7ed",
        "00000000000000000000000000000002": "73412bd88ee686fd4daacb6a81583b01d348d9fc039a07ab55bae28563982503",
    ]

    private static let rows: [(ch: String, lane: String, verb: String,
                                target: String, header: String)] = [
        ("00000000000000000000000000000001", "box", "GET", "to-mac", "1765000000.4e3d81e10c985df780728a2d814bc3eb638bced8624f9c74bc8842270c6a985f"),
        ("00000000000000000000000000000001", "box", "GET", "to-phone", "1765000000.84f7aa8867037aee5dc1cf283c59f3352d9b3188dc57bc7e0cfc5bbb11826e80"),
        ("00000000000000000000000000000001", "box", "POST", "to-mac", "1765000000.9804aeba8b57a9a86003f5059d5b1cae502ca8990f08e7cf3b353c9b7450460b"),
        ("00000000000000000000000000000001", "box", "POST", "to-phone", "1765000000.6669f93df65d557138a0a7ea054cbb4d06a7a524b479f5558b8950e79c976d48"),
        ("00000000000000000000000000000001", "ws", "GET", "mac", "1765000000.62943647ff4c77f7f91957c3672543079fae9d3c82db16299e9806d13baa080b"),
        ("00000000000000000000000000000001", "ws", "GET", "phone", "1765000000.cd54061160fdd375f0326094c8338ef34224e2be63cffb4b50ce9ec0f038b11a"),
        ("00000000000000000000000000000002", "box", "GET", "to-mac", "1765000000.d13ca3015c76d138c99d151ba650181bfc10234394234eec86fbbb44de530161"),
        ("00000000000000000000000000000002", "box", "GET", "to-phone", "1765000000.3f444c37d276cd32a7a5af1219593ae27dada54ba227f3b59ecfa8ccd36890d2"),
        ("00000000000000000000000000000002", "box", "POST", "to-mac", "1765000000.63adba34e4ae2857e33fcb3b38ca3bc33bd1016029b35aa311a026e02eadd243"),
        ("00000000000000000000000000000002", "box", "POST", "to-phone", "1765000000.7915b9535932ddb76436b3e4ed6d7c2b46d2aaed885854824b803b9d75b2f618"),
        ("00000000000000000000000000000002", "ws", "GET", "mac", "1765000000.d494f2b1f2086e9dfbf336e69a54dc0e5e57109c1f0cbcbb748370e6bd8d230a"),
        ("00000000000000000000000000000002", "ws", "GET", "phone", "1765000000.899c9d709d6f82d08fd9adf04514b15f8f3d256d5759cbd81ec99a4b301f3a32"),
    ]

    func testTheVectorsHeadersAreReproducedByteForByte() {
        for row in Self.rows {
            let pass = RelayPass.bytes(fromHex: Self.passes[row.ch] ?? "")
            XCTAssertEqual(pass.count, 32)
            XCTAssertEqual(
                RelayPass.header(pass: pass, lane: row.lane, verb: row.verb,
                                 channel: row.ch, target: row.target,
                                 now: Self.when),
                row.header, "\(row.lane) \(row.verb) \(row.target)")
        }
    }

    func testOnlySixtyFourLowercaseHexIsAPass() {
        XCTAssertTrue(RelayPass.isPassHex(String(repeating: "ab", count: 32)))
        XCTAssertFalse(RelayPass.isPassHex(""))
        XCTAssertFalse(RelayPass.isPassHex(String(repeating: "AB", count: 32)))
        XCTAssertFalse(RelayPass.isPassHex(String(repeating: "ab", count: 31)))
        XCTAssertFalse(RelayPass.isPassHex(String(repeating: "zz", count: 32)))
        XCTAssertTrue(RelayPass.bytes(fromHex: "nope").isEmpty)
    }

    func testARecordWithoutAPassDecodesWithAnEmptyOne() throws {
        let json = """
        {"token":"t","host":"10.0.0.2","port":19875,"deviceId":"d"}
        """
        let record = try JSONDecoder().decode(PairingRecord.self, from: Data(json.utf8))
        XCTAssertEqual(record.relayPass, "")
        var held = record
        held.relayPass = String(repeating: "ab", count: 32)
        let again = try JSONDecoder().decode(
            PairingRecord.self, from: JSONEncoder().encode(held))
        XCTAssertEqual(again.relayPass, held.relayPass)
    }

    func testARequestWithNoPassIsRefusedInWordsAndSendsNothing() async {
        // Port 1 would hang or fail if a request were built: the answer is
        // the sentence, at once, and the counter has not moved.
        let channel = RelayChannel(key: Data(repeating: 7, count: 32),
                                   base: "https://127.0.0.1:1",
                                   sendCtr: 5, recvCtr: 0)
        let answer = await channel.request(kind: "state", body: [:], timeout: 2)
        XCTAssertEqual(answer.failure, RelayChannel.Trouble.noPass)
        XCTAssertEqual(channel.sendCtr, 5)
    }

    func testARefusalIsWordedByItsBody() {
        let t = RelayChannel.Trouble.self
        XCTAssertEqual(t.forPassRefusal(code: 401, body: Data("unauthorized".utf8)), t.passRefused)
        XCTAssertEqual(t.forPassRefusal(code: 401, body: Data("clock".utf8)), t.clockRefused)
        XCTAssertEqual(t.forPassRefusal(code: 503, body: Data("unconfigured".utf8)), t.relayUnconfigured)
        XCTAssertNil(t.forPassRefusal(code: 503, body: Data("unavailable".utf8)))
        XCTAssertNil(t.forPassRefusal(code: 429, body: Data()))
    }
}
