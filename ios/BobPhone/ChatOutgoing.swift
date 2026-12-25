import Foundation

/// What a message the person sent looks like until the journal has it: one
/// receipt record, one bubble. Foundation only, so the host suite runs it
/// under `swiftc`.
enum ChatOutgoing {
    /// The part of a ledger record a bubble reads. `state` is the record's
    /// raw state.
    struct Record: Equatable {
        var id: String
        var text: String
        var paths: [String] = []
        var state: String
        var lastError = ""
        var createdAt: Double
        var attempts = 0
        /// The phone stopped trying with no answer: it may have landed.
        var replyLost = false
        /// The session it was sent to, where the page now talks to another.
        var earlierSession = ""
        /// A send of it may have reached the Mac (`Receipt.mayHaveArrived`).
        var mayHaveArrived = false
        /// The first such send, where a RETRY has since moved `createdAt`.
        var since: Double?
    }

    enum Shape: Equatable {
        case sending
        case waitsForMac
        case sent
        case notSent(reason: String)
        /// From an earlier session, and a send of it may have landed there.
        case mayHaveArrived
        case unseen
    }

    struct Bubble: Equatable, Identifiable {
        var id: String
        var text: String
        var paths: [String]
        var shape: Shape
        var at: Double
    }

    static let sendingMark = CommChat.sendingMark
    static let waitsMark = "Waits for your Mac"
    static let unseenMark = "Sent, not seen in the chat yet"
    static let mayHaveArrivedMark = "May have arrived \u{2014} check before trying again"
    /// A sent record the journal never showed is dropped after this.
    static let forgotten: Double = 3600

    /// Whether the person's turns recorded this record. One turn records one
    /// record, so two equal messages need two turns.
    private static func landing(_ record: Record, turns: [CommChat.Turn],
                                used: inout Set<Int>) -> Bool {
        let want = CommChat.normalised(record.text)
        let file = record.paths.first.map { ($0 as NSString).lastPathComponent } ?? ""
        let needle = want.isEmpty ? file : want
        guard !needle.isEmpty else { return false }
        // The Mac turned it down: it is not in the chat, whatever reads alike.
        if record.state == "refused" || record.state == "stuck", !record.replyLost { return false }
        // Only a press the Mac took may be found inside a longer turn. With
        // no answer, only the same words are proof. A picture's file name is
        // its own.
        let taken = record.state == "accepted" || record.state == "done"
        for (index, turn) in turns.enumerated() where turn.kind == "user" && !used.contains(index) {
            if turn.ts > 0, turn.ts < record.createdAt - CommChat.clockSlack { continue }
            let have = CommChat.normalised(turn.text)
            if have == needle || ((taken || want.isEmpty) && have.contains(needle)) {
                used.insert(index)
                return true
            }
        }
        return false
    }

    static func shape(of record: Record, macSilent: Bool, now: Double) -> Shape {
        switch record.state {
        case "stuck", "refused": return .notSent(reason: record.lastError)
        case "queued", "sending": return macSilent ? .waitsForMac : .sending
        case "sent": return macSilent ? .waitsForMac : .sending
        default:
            return now - record.createdAt >= CommChat.echoLifetime ? .unseen : .sent
        }
    }

    /// The bubbles still to draw, oldest first. `elsewhere` holds the turns
    /// of the earlier sessions some records were sent to.
    static func bubbles(records: [Record], turns: [CommChat.Turn],
                        elsewhere: [String: [CommChat.Turn]] = [:], macSilent: Bool,
                        now: Double) -> [Bubble] {
        var used: Set<Int> = []
        var usedElsewhere: [String: Set<Int>] = [:]
        var out: [Bubble] = []
        for record in records.sorted(by: { $0.createdAt < $1.createdAt }) {
            // Words that may have landed in a session since replaced are
            // looked for there, and never offered as plainly unsent.
            if !record.earlierSession.isEmpty, record.mayHaveArrived {
                var sent = record
                sent.replyLost = true
                sent.createdAt = record.since ?? record.createdAt
                if landing(sent, turns: elsewhere[record.earlierSession] ?? [],
                           used: &usedElsewhere[record.earlierSession, default: []]) { continue }
                out.append(Bubble(id: record.id, text: record.text, paths: record.paths,
                                  shape: .mayHaveArrived, at: record.createdAt))
                continue
            }
            let taken = record.state == "accepted" || record.state == "done"
            // A transmit whose answer was lost may still have landed.
            if record.state != "queued", landing(record, turns: turns, used: &used) { continue }
            if taken, now - record.createdAt >= forgotten { continue }
            out.append(Bubble(id: record.id, text: record.text, paths: record.paths,
                              shape: shape(of: record, macSilent: macSilent, now: now),
                              at: record.createdAt))
        }
        return out
    }

    /// The reason over a field Edit filled again.
    static func returnedReason(_ reason: String, pictures: Int,
                               mayHaveArrived: Bool = false) -> String {
        let what: String
        switch pictures {
        case 0: what = "Your words are back in the field."
        case 1: what = "Your words and the picture are back in the field."
        case 2: what = "Your words and both pictures are back in the field."
        default: what = "Your words and all \(pictures) pictures are back in the field."
        }
        if mayHaveArrived { return "\(mayHaveArrivedMark). \(what)" }
        let why = reason.trimmingCharacters(in: CharacterSet(charactersIn: ". "))
        return "Not sent \u{2014} \(why.isEmpty ? "it did not reach your Mac" : why). \(what)"
    }
}
