import Foundation

/// A small, capped, newest-last map of answers already read
/// (`plans/2026-12-05-panel-redraw-speed.md`, item 9) — `historyHeld`'s rule
/// for the card window: a card reopened shows what it last held at once while
/// the daemon is asked again, and a refresh that fails keeps the held value.
///
/// The key names everything the fetch reads: each of the four fetches below
/// reads exactly one id (the card's, or the run's session's), so the id is the
/// whole key. Never put a value in here that a different key's fetch could
/// also have produced.
struct HeldMap<Value> {
    let capacity: Int
    private(set) var order: [String] = []
    private var items: [String: Value] = [:]

    init(capacity: Int) { self.capacity = max(1, capacity) }

    func value(for key: String) -> Value? { items[key] }

    /// Stores `value`, making `key` the newest; the oldest key goes when the
    /// map is over `capacity`.
    mutating func store(_ value: Value, for key: String) {
        order.removeAll { $0 == key }
        order.append(key)
        items[key] = value
        while order.count > capacity {
            items.removeValue(forKey: order.removeFirst())
        }
    }
}

/// The card window's four per-card reads, held in memory for the run of the
/// app — never persisted. Owned by `DaemonClient` (`cardHold`).
@MainActor
final class CardFetchHold {
    /// Keyed on the card id *and* the headline's run stamp
    /// (`workRecordKey`): a card's record belongs to one run.
    var workRecord = HeldMap<WorkRecord>(capacity: 24)
    static func workRecordKey(id: String, at: Double?) -> String {
        "\(id)\u{1}\(at ?? 0)"
    }

    /// Keyed on the run's session id.
    var runRecord = HeldMap<SessionRecordReport>(capacity: 24)
    /// Keyed on the card id.
    var thread = HeldMap<[CardMessage]>(capacity: 24)
    /// Keyed on the card id.
    var timeline = HeldMap<CardTimelineReport>(capacity: 24)

    /// Forget everything held: it came from a daemon that is not ours.
    func reset() {
        workRecord = HeldMap(capacity: 24)
        runRecord = HeldMap(capacity: 24)
        thread = HeldMap(capacity: 24)
        timeline = HeldMap(capacity: 24)
    }
}
