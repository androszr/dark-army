import Foundation

// The scanner's rules (`docs/phone-contract.md`, *Pairing*): which code the
// camera read is sent on, and what the note over the live scanner says when
// one did not connect. Foundation only, so the host suite runs both under
// `swiftc`.

/// The camera reads one code many times a second, so a code is marked in
/// flight in the same call that lets it through. Memory only, and never
/// written down or logged: a payload holds the pairing key.
final class ScanGate {
    private var inFlight: String?
    private var refused: Set<String> = []

    /// True when this code is to be sent now: none is in flight and this one
    /// has not been refused.
    func take(_ payload: String) -> Bool {
        guard !payload.isEmpty, inFlight == nil, !refused.contains(payload) else { return false }
        inFlight = payload
        return true
    }

    /// The attempt ended without a pairing: this code is not tried by itself
    /// again.
    func refuse(_ payload: String) {
        refused.insert(payload)
        release(payload)
    }

    /// Let go of a code that was never tried (another pairing was running).
    func release(_ payload: String) {
        if inFlight == payload { inFlight = nil }
    }

    /// **Try again**: frees that one code.
    func free(_ payload: String) {
        refused.remove(payload)
    }

    /// Paired, or the page is gone.
    func clear() {
        inFlight = nil
        refused = []
    }
}

/// What the note over the scanner says. The matched sentences are the Mac's
/// (`devices.py`) and this phone's own; `test_phone_outside_app.py` holds
/// them there.
struct ScanNote: Equatable {
    static let expired = "that pairing code has expired"
    static let used = "that pairing code has already been used"
    static let notOurs = "That code is not a Dark Army pairing QR."
    static let unreached = "Could not reach the Mac."
    static let stillLooking = "Make a new one on your Mac. I am still looking."

    let title: String
    /// Offered only when the Mac did not answer.
    let retry: Bool

    static func about(_ error: String) -> ScanNote {
        switch error {
        case expired: return ScanNote(title: "That code is too old", retry: false)
        case used: return ScanNote(title: "That code was already used", retry: false)
        case notOurs: return ScanNote(title: "That is not a Dark Army code", retry: false)
        case unreached: return ScanNote(title: "Your Mac did not answer", retry: true)
        default: return ScanNote(title: error, retry: false)
        }
    }
}
