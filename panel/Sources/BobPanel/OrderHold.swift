import Foundation

/// The order a list is drawn in while something holds it still: a row whose
/// tabs would slide under the pointer keeps its order until the last reason
/// to hold it ends. Free, `drawn` is the live order. Held, an id keeps its
/// group and place, a new one joins the end of its group, one that is gone
/// leaves at once and an emptied group goes.
struct OrderHold<ID: Hashable>: Equatable {
    enum Reason: Hashable, CaseIterable { case pointer, menu, question, undo, scroll }
    struct Group: Equatable {
        var key: String
        var ids: [ID]
    }

    private(set) var reasons: Set<Reason>
    private(set) var drawn: [Group]
    private var live: [Group]
    var isHeld: Bool { !reasons.isEmpty }

    init() {
        reasons = []
        drawn = []
        live = []
    }

    mutating func update(_ live: [Group]) {
        self.live = live
        guard isHeld else {
            drawn = live
            return
        }
        var placed = Set<ID>()
        var keys = Set<String>()
        var next: [Group] = []
        // An id that changed its group meanwhile stays where it is drawn.
        let present = Set(live.flatMap(\.ids))
        let held = Set(drawn.flatMap(\.ids))
        for group in drawn {
            var ids = group.ids.filter { present.contains($0) && !placed.contains($0) }
            placed.formUnion(ids)
            let now = live.first { $0.key == group.key }?.ids ?? []
            let joined = now.filter { !held.contains($0) && !placed.contains($0) }
            placed.formUnion(joined)
            ids += joined
            keys.insert(group.key)
            if !ids.isEmpty { next.append(Group(key: group.key, ids: ids)) }
        }
        for group in live where !keys.contains(group.key) {
            let ids = group.ids.filter { !placed.contains($0) }
            placed.formUnion(ids)
            if !ids.isEmpty { next.append(Group(key: group.key, ids: ids)) }
        }
        drawn = next
    }

    mutating func hold(_ reason: Reason, _ on: Bool) {
        if on {
            reasons.insert(reason)
        } else {
            reasons.remove(reason)
            if reasons.isEmpty { drawn = live }
        }
    }
}
