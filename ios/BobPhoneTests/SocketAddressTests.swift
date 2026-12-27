import Security
import XCTest
@testable import BobPhone

/// The live line's address, collected from a sealed home answer by a phone
/// paired while Socket link was off (`docs/relay-socket-contract.md`).
@MainActor
final class SocketAddressTests: XCTestCase {
    private var mac: PretendMac!

    override func setUp() async throws {
        mac = PretendMac()
        UserDefaults.standard.set(false, forKey: PhoneClient.lastKnownAwayKey)
    }

    private func home(_ client: PhoneClient) async {
        var lands = 0
        client.onLive = { lands += 1 }
        client.start(record: mac.record)
        await mac.run(20, until: { lands > 0 })
    }

    func testOnlyAPlainWSSAddressIsAccepted() {
        XCTAssertTrue(RelaySocket.accepts("wss://sock.example"))
        for bad in ["ws://sock.example", "https://sock.example", "wss://localhost",
                    "wss://127.0.0.1", "wss://me:pw@sock.example", "wss://me@sock.example",
                    "wss://" + String(repeating: "a", count: 600), "wss://", ""] {
            XCTAssertFalse(RelaySocket.accepts(bad), bad)
        }
    }

    func testAHomeReplyGivesTheAddressAndTheLineOpensOnceAway() async {
        mac.home = .reachable
        mac.offersSocket = true
        let client = PhoneClient(world: mac.world)
        var saved: [String] = []
        client.onSocketAddress = { _, address in saved.append(address) }
        await home(client)
        XCTAssertEqual(saved.first, PretendMac.socketAddress)
        XCTAssertEqual(client.lineAddress, PretendMac.socketAddress)
        XCTAssertEqual(client.lineState, .off, "closed while at home")
        mac.home = .silent
        mac.heard()
        await mac.run(30, until: { client.lineState == .open })
        XCTAssertEqual(client.lineState, .open)
        client.stop()
    }

    func testAHomeReplyUnpackedSlowlyStillGivesTheAddress() async {
        mac.home = .reachable
        mac.offersSocket = true
        mac.slowUnpack = 0.05
        let client = PhoneClient(world: mac.world)
        var saved: [String] = []
        client.onSocketAddress = { _, address in saved.append(address) }
        await home(client)
        XCTAssertEqual(saved.first, PretendMac.socketAddress)
        XCTAssertEqual(client.lineAddress, PretendMac.socketAddress)
        client.stop()
    }

    /// A picture that takes real time to read off the main actor lands in the
    /// pretend second it arrived in: the clock waits for the read.
    func testAPictureSlowToReadStillLandsAtOnce() async {
        mac.home = .reachable
        mac.offersSocket = true
        mac.board = #"{"padding": ["# + Array(repeating: "1", count: 400_000).joined(separator: ",") + "]}"
        let client = PhoneClient(world: mac.world)
        var lands = 0
        client.onLive = { lands += 1 }
        client.start(record: mac.record)
        let took = await mac.run(20, until: { lands > 0 })
        XCTAssertLessThan(took ?? 99, 2)
        XCTAssertEqual(client.lineAddress, PretendMac.socketAddress)
        client.stop()
    }

    func testAnAbsentKeyKeepsTheHeldOne() async {
        mac.home = .reachable
        let client = PhoneClient(world: mac.world)
        client.storedSocketAddress = { PretendMac.socketAddress }
        await home(client)
        await mac.run(10)
        XCTAssertEqual(client.lineAddress, PretendMac.socketAddress)
        client.stop()
    }

    func testAnUnsealedAnswerIsNeverRead() async {
        mac.home = .foreign
        let channel = HomeChannel(key: mac.homeKey, sendCtr: 0, recvCtr: 0, world: mac.world)
        let answer = await channel.request(kind: "state", body: [:], host: "10.0.0.2",
                                           port: 19875, timeout: 5)
        XCTAssertEqual(answer?.socketAddress, "")
        XCTAssertEqual(answer?.unverified, true)
    }

    func testARelayAnswerNeverCarriesAnAddress() async {
        mac.heard()
        let channel = mac.channel()
        var answer: RelayChannel.Answer?
        let task = Task { @MainActor in answer = await channel.request(kind: "state", body: [:]) }
        await mac.run(20, until: { answer != nil })
        await task.value
        XCTAssertEqual(answer?.socketAddress, "")
    }

    /// GitHub builds the app unsigned, and iOS refuses an unsigned app the
    /// Keychain, the one place these two tests' address is kept. Only that
    /// refusal skips them; a signed build, as on a Mac, always runs them.
    private func needKeychain() throws {
        let probe: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "socket-address-tests",
            kSecAttrAccount as String: "probe",
            kSecValueData as String: Data([1]),
        ]
        SecItemDelete(probe as CFDictionary)
        let status = SecItemAdd(probe as CFDictionary, nil)
        SecItemDelete(probe as CFDictionary)
        try XCTSkipIf(status == errSecMissingEntitlement,
                      "this build is unsigned, so iOS refuses it the Keychain (\(status))")
    }

    private func stored() throws -> (PairingStore, PairingRecord) {
        try needKeychain()
        let store = PairingStore()
        var record = mac.record
        record.host = "10.0.0.3"
        store.record = record
        store.promote(host: "10.0.0.2")
        store.persistSocketAddress(token: mac.token, address: PretendMac.socketAddress)
        return (store, record)
    }

    func testPromoteAndLearnHostsKeepIt() throws {
        let (store, _) = try stored()
        store.promote(host: "10.0.0.9")
        XCTAssertEqual(store.storedSocketAddress(), PretendMac.socketAddress)
        store.learnHosts(["10.0.0.11"])
        XCTAssertEqual(store.storedSocketAddress(), PretendMac.socketAddress)
        store.clear()
    }

    func testAnotherPairingsTokenDoesNotWriteIt() throws {
        let (store, _) = try stored()
        store.persistSocketAddress(token: "somebody-else", address: "wss://other.example")
        XCTAssertEqual(store.storedSocketAddress(), PretendMac.socketAddress)
        store.clear()
    }

    func testALearnedAddressDoesNotRestartThePoller() {
        var one = mac.record
        let before = one.identity
        one.relayWSURL = PretendMac.socketAddress
        XCTAssertEqual(before, one.identity)
    }

    func testAnAddressInThePictureIsNeverTaken() {
        let client = PhoneClient(world: mac.world)
        _ = client.applyStateForTests(
            Data(#"{"generated_at": 1, "devices": {"relay_ws_url": "wss://evil.example"}}"#.utf8),
            record: mac.record, route: .relay)
        XCTAssertNil(client.lineAddress)
    }
}
