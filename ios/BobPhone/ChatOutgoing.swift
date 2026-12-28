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

    /// The ids of the records the person's turns recorded (`CommChat.heard`:
    /// one turn records one record, so two equal messages need two turns).
    private static func landed(_ records: [Record], turns: [CommChat.Turn]) -> Set<String> {
        Set(zip(records, heard(records, turns: turns))
            .compactMap { record, found in found == nil ? nil : record.id })
    }

    private static func heard(_ records: [Record], turns: [CommChat.Turn]) -> [CommChat.Heard?] {
        let sent = records.map { record -> CommChat.Sent in
            let want = CommChat.normalised(record.text)
            let file = record.paths.first.map { ($0 as NSString).lastPathComponent } ?? ""
            // The Mac turned it down: it is not in the chat, whatever reads alike.
            let down = (record.state == "refused" || record.state == "stuck") && !record.replyLost
            // Only a press the Mac took may be found inside a longer turn, or
            // damaged. With no answer, only the same words are proof. A
            // picture's file name is its own.
            let taken = record.state == "accepted" || record.state == "done"
            return CommChat.Sent(needle: down ? "" : want.isEmpty ? file : want,
                                 at: record.createdAt, loose: taken || want.isEmpty)
        }
        return CommChat.heard(sent, turns: turns)
    }

    /// The messages the Mac took that this session recorded with their words
    /// in another order: drawn as a mark under the turn, never at the foot.
    static func changed(records: [Record], turns: [CommChat.Turn],
                        now: Double) -> [CommChat.Changed] {
        let here = records.filter {
            !($0.mayHaveArrived && !$0.earlierSession.isEmpty) && $0.state != "queued"
        }
        let found = heard(here, turns: turns)
        let recorded = Set(zip(here, found).compactMap { $1 == nil ? nil : $0.id })
        // Still waiting for its turn: queued or sending, or taken and
        // not older than a long turn.
        let waiting = records.compactMap { record -> CommChat.Echo? in
            let taken = record.state == "accepted" || record.state == "done"
            guard !recorded.contains(record.id),
                  ["queued", "sending", "sent"].contains(record.state)
                    || (taken && now - record.createdAt < CommChat.resendHold)
            else { return nil }
            return CommChat.Echo(id: record.id, text: record.text, sentAt: record.createdAt)
        }
        return zip(here, found).compactMap { record, found in
            guard let found, found.changed,
                  record.state == "accepted" || record.state == "done" else { return nil }
            let turn = turns[found.turn]
            guard !CommChat.madeGood(record.text, after: turn.seq, turns: turns) else { return nil }
            return CommChat.Changed(
                id: record.id, seq: turn.seq, typed: record.text, arrived: turn.text,
                resending: CommChat.resending(record.text, after: record.createdAt, in: waiting))
        }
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
        // Words that may have landed in a session since replaced are looked
        // for there, and never offered as plainly unsent.
        let moved = { (r: Record) in !r.earlierSession.isEmpty && r.mayHaveArrived }
        // A transmit whose answer was lost may still have landed.
        var found = landed(records.filter { !moved($0) && $0.state != "queued" }, turns: turns)
        for (session, group) in Dictionary(grouping: records.filter(moved), by: \.earlierSession) {
            let sent = group.map { record -> Record in
                var sent = record
                sent.replyLost = true
                sent.createdAt = record.since ?? record.createdAt
                return sent
            }
            found.formUnion(landed(sent, turns: elsewhere[session] ?? []))
        }
        var out: [Bubble] = []
        for record in records.sorted(by: { $0.createdAt < $1.createdAt })
        where !found.contains(record.id) {
            let taken = record.state == "accepted" || record.state == "done"
            if !moved(record), taken, now - record.createdAt >= forgotten { continue }
            out.append(Bubble(id: record.id, text: record.text, paths: record.paths,
                              shape: moved(record) ? .mayHaveArrived
                                  : shape(of: record, macSilent: macSilent, now: now),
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

/// *It is fine*, remembered across a relaunch: the last 64 record ids.
enum ChatChangedKept {
    private static let key = "chat_changed_kept"

    static func all() -> Set<String> {
        Set(UserDefaults.standard.stringArray(forKey: key) ?? [])
    }

    static func add(_ id: String) -> Set<String> {
        var list = (UserDefaults.standard.stringArray(forKey: key) ?? []).filter { $0 != id }
        list.append(id)
        UserDefaults.standard.set(Array(list.suffix(64)), forKey: key)
        return all()
    }
}
