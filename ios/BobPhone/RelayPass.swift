// RelayPass.swift — the relay's credential, as the phone presents it.
//
// Both relays (`relay/api/box.js`, `relay-ws/server.js`) turn a request away
// before they touch storage or a held line unless it carries
// `X-Dark-Army-Pass: <t>.<tag>`. The pass itself (32 bytes, kept in the
// pairing record as 64 hex, collected from the Mac over the home door) never
// crosses the relay: each request carries a tag, an HMAC-SHA256 under the
// pass of `dark-army relay tag v1|lane|verb|channel|target|t`, good for one
// channel, one method and one target for five minutes either side of `t`.
//
// Foundation and CryptoKit only, so the file compiles alone under `swiftc`:
// `host/tests/test_relay_pass.py` checks it against the shared vector.
import Foundation
import CryptoKit

enum RelayPass {
    static let headerName = "X-Dark-Army-Pass"
    private static let tagInfo = "dark-army relay tag v1|"

    /// 64 lowercase hex — the one shape a pass travels and is stored in.
    static func isPassHex(_ text: String) -> Bool {
        guard text.utf8.count == 64 else { return false }
        return text.utf8.allSatisfy { ($0 >= 0x30 && $0 <= 0x39) || ($0 >= 0x61 && $0 <= 0x66) }
    }

    /// The 32 pass bytes for a stored hex string; empty when it is not one.
    static func bytes(fromHex text: String) -> Data {
        guard isPassHex(text) else { return Data() }
        var out = Data(capacity: 32)
        var index = text.startIndex
        while index < text.endIndex {
            let next = text.index(index, offsetBy: 2)
            out.append(UInt8(text[index..<next], radix: 16) ?? 0)
            index = next
        }
        return out
    }

    /// `<t>.<tag hex>` for one request. `lane` is `box` or `ws`; `verb`
    /// GET or POST; `target` the mailbox direction or the socket side.
    static func header(pass: Data, lane: String, verb: String, channel: String,
                       target: String, now: Date = Date()) -> String {
        let t = Int(now.timeIntervalSince1970)
        let message = "\(tagInfo)\(lane)|\(verb)|\(channel)|\(target)|\(t)"
        let mac = HMAC<SHA256>.authenticationCode(
            for: Data(message.utf8), using: SymmetricKey(data: pass))
        return "\(t)." + mac.map { String(format: "%02x", $0) }.joined()
    }
}
