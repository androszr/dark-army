import Foundation

/// One line of Magpie's Recent on the phone, and what the phone keeps of it.
struct MagpieRecentRow: Codable, Equatable, Identifiable {
    /// The `send_id`, else the Mac's row id (an older Mac, or a link sent
    /// from before it took ids).
    var id = ""
    var sendId = ""
    var url = ""
    var title = ""
    /// `sending`, `sent`, `waiting`, `queued`, `running`, `filed`, `failed`,
    /// `refused` or `lost`.
    var state = ""
    var detail = ""
    /// Seconds since 1970: when the link was sent.
    var time: Double = 0
    /// The Mac has listed it, so it is the Mac's word and not this phone's.
    var fromMac = false
}

/// The one rule that builds Recent from this phone's records, the Mac's live
/// section and the saved copy (`docs/phone-contract.md`, *Magpie*). Pure.
/// Rows merge on the send id only, never on the address, and **no answer
/// removes a row**: only the cap drops one.
enum MagpieRecent {
    static let cap = 20
    /// How long an unfinished send may be missing from a live list before
    /// the phone says it has no word of it.
    static let lostAfter: TimeInterval = 120
    /// The Mac's row times are whole seconds off its own clock.
    static let clockSkew: TimeInterval = 5
    static let lostLine =
        "No word from the Mac on this one. Look in Magpie before you try again."
    static let alreadyLine = "That link is already being sent."
    private static let unfinished: Set<String> = ["sent", "waiting", "queued", "running"]
    private static let failed: Set<String> = ["failed", "refused", "lost"]

    /// `sends` is nil when the picture proves nothing (no section, or Magpie
    /// switched off); `live` when an answer was applied since this launch;
    /// `answeredAt` when the last one was (0: none). Only an answer taken
    /// long after a send may call it lost — the clock alone never does.
    static func rows(records: [Receipt], sends: [MagpieSend]?,
                     saved: [MagpieRecentRow], live: Bool,
                     answeredAt: Double) -> [MagpieRecentRow] {
        var kept: [String: MagpieRecentRow] = [:]
        for row in saved { kept[row.id] = row }
        var main: [MagpieRecentRow] = []
        var seen = Set<String>()
        var listed = Set<String>()
        for send in sends ?? [] {
            let mac = row(send, savedTime: kept[send.sendId.isEmpty ? send.id : send.sendId]?.time)
            guard !mac.id.isEmpty, !seen.contains(mac.id) else { continue }
            seen.insert(mac.id)
            listed.insert(mac.id)
            // A restored picture is older than what the phone saved itself.
            if !live, let mine = kept[mac.id], mine.fromMac {
                main.append(mine)
            } else {
                main.append(mac)
            }
        }
        for row in saved where row.fromMac && !seen.contains(row.id) {
            seen.insert(row.id)
            main.append(row)
        }
        var top: [MagpieRecentRow] = []
        var inPlay = Set<String>()
        var accepted: [String: Double] = [:]
        let mine = records.filter { $0.action == PhoneActions.magpieAdd }
        for record in mine.reversed().sorted(by: { $0.createdAt > $1.createdAt }) {
            let sendId = record.fields["send_id"] ?? ""
            let key = sendId.isEmpty ? record.id : sendId
            if Receipt.unresolved.contains(record.state) { inPlay.insert(key) }
            accepted[key] = record.acceptedAt
            guard !seen.contains(key) else { continue }
            var row = MagpieRecentRow(id: key, sendId: sendId,
                                      url: record.fields["url"] ?? "",
                                      time: record.createdAt)
            switch record.state {
            case .queued, .sending, .sent:
                row.state = "sending"
                top.append(row)
            case .stuck, .refused:
                row.state = "failed"
                row.detail = record.lastError
                top.append(row)
            case .accepted, .done:
                if case .magpieSent = record.effect {
                    row.state = "sent"
                } else if main.contains(where: {
                    $0.fromMac && $0.url == row.url
                        && $0.time >= record.createdAt - clockSkew
                }) {
                    // No id to match on: the Mac's row for this address,
                    // listed since the tap, has taken over.
                    seen.insert(key)
                    continue
                } else {
                    // Nothing can prove it lost either.
                    inPlay.insert(key)
                    row.state = "sent"
                }
                main.append(row)
            }
            seen.insert(key)
        }
        // What the phone saved from a record that has since gone. A send
        // still on its way has a record; without one, nothing is sending.
        for row in saved where !row.fromMac && !seen.contains(row.id) && row.state != "sending" {
            seen.insert(row.id)
            main.append(row)
        }
        if live, sends != nil {
            for index in main.indices
            where !listed.contains(main[index].id) && !inPlay.contains(main[index].id)
                && unfinished.contains(main[index].state)
                && answeredAt - max(main[index].time, accepted[main[index].id] ?? 0) > lostAfter {
                main[index].state = "lost"
                main[index].detail = lostLine
            }
        }
        let ordered = main.enumerated().sorted {
            $0.element.time != $1.element.time
                ? $0.element.time > $1.element.time : $0.offset < $1.offset
        }.map(\.element)
        return Array((top + ordered).prefix(cap))
    }

    /// Try again is offered on a failed row until the same link is on its
    /// way, or has been sent, again.
    static func canRetry(_ row: MagpieRecentRow, in rows: [MagpieRecentRow]) -> Bool {
        guard failed.contains(row.state), !row.url.isEmpty else { return false }
        return !rows.contains {
            $0.id != row.id && $0.url == row.url
                && ($0.state == "sending" || $0.time > row.time)
        }
    }

    /// Any row whose end is not known yet.
    static func unsettled(_ rows: [MagpieRecentRow]) -> Bool {
        rows.contains { $0.state == "sending" || unfinished.contains($0.state) }
    }

    private static func row(_ send: MagpieSend, savedTime: Double?) -> MagpieRecentRow {
        MagpieRecentRow(id: send.sendId.isEmpty ? send.id : send.sendId,
                        sendId: send.sendId, url: send.url, title: send.title,
                        state: send.state, detail: send.detail,
                        time: ISO8601DateFormatter().date(from: send.at)?
                            .timeIntervalSince1970 ?? savedTime ?? 0,
                        fromMac: true)
    }
}
