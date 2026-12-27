import Foundation

/// The place, count and tally of one walk through Quick decisions. Held by the
/// page, new each time it opens; nothing is sent or saved from here. Place is
/// a card's id, never a number, because the Board's list shrinks under the
/// person. Pinned by `DecisionWalkTests` and `test_phone_decide_bars.py`.
struct DecisionWalk: Equatable {
    enum Outcome: String { case merged, fixed, started, skipped }

    /// Every card of this walk, in the order first seen.
    private(set) var ids: [String] = []
    private(set) var outcomes: [String: Outcome] = [:]
    /// The card in front; nil before the first card and past the last.
    private(set) var current: String?
    /// Cards pressed once: kept even when the Board drops them, so a press can
    /// still be undone or brought back.
    private var pressed: Set<String> = []

    /// New cards join at the end. A card that left without a press from here
    /// is dropped, and the one after it takes its place.
    mutating func sync(_ listed: [String]) {
        let fresh = ids.isEmpty
        let present = Set(listed)
        func stays(_ id: String) -> Bool { present.contains(id) || pressed.contains(id) }
        if let at = current.flatMap({ ids.firstIndex(of: $0) }), !stays(ids[at]) {
            current = ids[(at + 1)...].first(where: stays)
                ?? ids[..<at].last(where: stays)
        }
        ids.removeAll { !stays($0) }
        for id in listed where !ids.contains(id) { ids.append(id) }
        if fresh { current = ids.first }
    }

    mutating func decide(_ id: String, _ outcome: Outcome) {
        outcomes[id] = outcome
        pressed.insert(id)
    }

    /// Undo, or the Mac's refusal. The page does not move.
    mutating func takeBack(_ id: String) {
        outcomes[id] = nil
    }

    /// Put this card in front; nil is the end of the walk.
    mutating func show(_ id: String?) {
        current = id
    }

    func next(after id: String) -> String? {
        guard let at = ids.firstIndex(of: id), at + 1 < ids.count else { return nil }
        return ids[at + 1]
    }

    func previous(before id: String) -> String? {
        guard let at = ids.firstIndex(of: id), at > 0 else { return nil }
        return ids[at - 1]
    }

    /// `"3 of 7"`, `""` with no card in front.
    var counter: String {
        guard let current, let at = ids.firstIndex(of: current) else { return "" }
        return "\(at + 1) of \(ids.count)"
    }

    var finished: Bool { current == nil && !ids.isEmpty }

    func count(_ outcome: Outcome) -> Int {
        outcomes.values.filter { $0 == outcome }.count
    }

    /// Cards with no press and no Skip.
    var left: Int { ids.filter { outcomes[$0] == nil }.count }

    /// `"You sent 5 to merge, started 1 and skipped 1."`
    var tally: String {
        var parts: [String] = []
        let merged = count(.merged), fixed = count(.fixed)
        let started = count(.started), skipped = count(.skipped)
        if merged > 0 { parts.append("sent \(merged) to merge") }
        if fixed > 0 { parts.append("sent \(fixed) to be fixed") }
        if started > 0 { parts.append("started \(started)") }
        if skipped > 0 { parts.append("skipped \(skipped)") }
        guard let last = parts.popLast() else { return "You pressed nothing here." }
        let lead = parts.isEmpty ? "" : parts.joined(separator: ", ") + " and "
        return "You \(lead)\(last)."
    }

    /// Whether a receipt says the Mac, or the phone, turned a press down.
    /// `unconfirmed` is the words of a press accepted and never seen to land,
    /// which is not a refusal.
    static func refused(state: String, words: String, unconfirmed: String) -> Bool {
        state == "refused" || (state == "stuck" && words != unconfirmed)
    }
}
