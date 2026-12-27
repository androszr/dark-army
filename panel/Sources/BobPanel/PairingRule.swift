import Foundation

/// How a pairing stands, and its words. The window never closes by itself:
/// every way a code can end has an ending here.
enum PairingRule {
    enum State: Equatable {
        /// A code is live: the square, or the address and code to type.
        case scan, typed
        case paired(id: String, name: String)
        case ranOut, stopped

        /// No code may be on screen, or held, in these.
        var ended: Bool { self != .scan && self != .typed }

        /// `pairing_window_closed`'s `outcome`.
        var outcome: String {
            switch self {
            case .scan, .typed: return "closed"
            case .paired: return "paired"
            case .ranOut: return "ran_out"
            case .stopped: return "stopped"
            }
        }
    }

    /// How long the door may stand shut before the code counts as stopped:
    /// the new phone and the shut door can come in different frames.
    static let settleSeconds: Double = 2

    /// `shutAt` is when the door shut after it was seen open
    /// (`PairingSession.notePairingOpen`), or nil. A new phone wins whenever
    /// it arrives.
    static func state(typed: Bool, expiresAt: Double, shutAt: Double?, known: Set<String>,
                      devices: [(id: String, name: String)], now: Double) -> State {
        if let new = newcomer(known: known, devices: devices) { return new }
        if let shutAt, shutAt < expiresAt, now - shutAt >= settleSeconds { return .stopped }
        if now >= expiresAt { return .ranOut }
        return typed ? .typed : .scan
    }

    static func newcomer(known: Set<String>, devices: [(id: String, name: String)]) -> State? {
        devices.first { !known.contains($0.id) }.map { .paired(id: $0.id, name: $0.name) }
    }

    static func title(_ state: State) -> String {
        switch state {
        case .scan: return "Scan with the Dark Army app"
        case .typed: return "Type this on the phone instead of scanning."
        case .paired(_, let name):
            return name.isEmpty ? "Paired with a phone that gave no name" : "Paired with \(name)"
        case .ranOut: return "This code ran out"
        case .stopped: return "This code was stopped"
        }
    }

    static func detail(_ state: State) -> String {
        switch state {
        case .scan:
            return "On your phone, open Dark Army and point it at this square. It works once."
        case .typed: return "On your phone, press Type the code instead."
        case .paired: return "It can answer, start and merge from now on."
        case .ranOut: return "Codes last two minutes so nobody can use an old one."
        case .stopped:
            return "It ended before its two minutes were up. A wrong code typed too often does "
                + "that, and so does turning Phone access off."
        }
    }

    static func timeLeft(_ seconds: Int) -> String {
        String(format: "%d:%02d", max(0, seconds) / 60, max(0, seconds) % 60)
    }

    static func warning(_ seconds: Int) -> String {
        "Anyone who sees this code in the next \(timeLeft(seconds)) could pair. "
            + "Only type it on your own phone."
    }

    /// "ABCD EFGH", for reading aloud; the copy is the code itself.
    static func grouped(_ code: String) -> String {
        let size = code.count % 4 == 0 ? 4 : 3
        return stride(from: 0, to: code.count, by: size).map { start in
            String(code.dropFirst(start).prefix(size))
        }.joined(separator: " ")
    }

    static let newCode = "Show a new code"
    static let accessOff = "Turn on Phone access in Settings first."
    static let cannotScan = "This phone can't scan"
    static let nothingSecret =
        "Nothing secret crosses this Wi-Fi: the phone proves it knows the code, and both "
        + "sides work out the key by themselves."
}
