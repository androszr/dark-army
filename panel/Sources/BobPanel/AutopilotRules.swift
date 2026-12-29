import Foundation

// The Autopilot page's own rules (`docs/panel-window-contract.md`, *The
// Autopilot page*): the groups of its list, which Needs you entries belong
// to a goal and what each of the daemon's needs is pressed with. The words
// stay the daemon's; whether a goal needs the person is `NeedsYou`'s alone.

enum AutopilotRules {
    enum Group: String, CaseIterable {
        case needsYou, running, paused, finished

        var title: String {
            switch self {
            case .needsYou: return "Needs you"
            case .running: return "Running"
            case .paused: return "Paused"
            case .finished: return "Finished"
            }
        }
    }

    /// A goal's card, its steps and the sessions that work on them.
    struct Subjects: Equatable {
        var cards: Set<String>
        var sessions: Set<String>
    }

    static func subjects(goal id: String, steps: [String] = [],
                         board cards: [BoardCard]) -> Subjects {
        var out = Subjects(cards: Set([id] + steps.filter { !$0.isEmpty }), sessions: [])
        for card in cards where card.goalId == id { out.cards.insert(card.id) }
        for card in cards where out.cards.contains(card.id) && !card.sessionId.isEmpty {
            out.sessions.insert(card.sessionId)
        }
        return out
    }

    /// Of `asks`, this goal's: by the session that asked, or by the card a
    /// parked question sits on.
    static func asks(_ asks: [Ask], of subjects: Subjects) -> [Ask] {
        asks.filter { ask in
            if case .decision(let card) = ask.id { return subjects.cards.contains(card) }
            return !ask.session.isEmpty && subjects.sessions.contains(ask.session)
        }
    }

    /// The Needs you entries of one goal, in the inbox's own order.
    static func entries(for subjects: Subjects, in items: [InboxItem]) -> [InboxItem] {
        items.filter { item in
            subjects.cards.contains(item.cardId)
                || (!item.sessionId.isEmpty && subjects.sessions.contains(item.sessionId))
        }
    }

    /// The daemon's needs no entry says already. A renewal and a pause are
    /// about the goal itself, so an entry of its card never hides them.
    static func rest(_ needs: [AutopilotNeed], entries: [InboxItem],
                     board cards: [BoardCard]) -> [AutopilotNeed] {
        needs.filter { need in
            guard !["renew", "paused"].contains(need.kind), !need.cardId.isEmpty else { return true }
            let session = cards.first { $0.id == need.cardId }?.sessionId ?? ""
            return !entries.contains {
                $0.cardId == need.cardId || (!session.isEmpty && $0.sessionId == session)
            }
        }
    }

    static func group(state: String, needsYou: Bool) -> Group {
        if needsYou { return .needsYou }
        switch state {
        case "finished": return .finished
        case "paused", "lapsed", "idle": return .paused
        default: return .running
        }
    }

    /// The groups with a goal in them, the daemon's order kept inside each.
    static func groups(_ goals: [AutopilotGoalRow], needing: Set<String>)
        -> [(group: Group, goals: [AutopilotGoalRow])] {
        Group.allCases.compactMap { group in
            let rows = goals.filter {
                self.group(state: $0.state, needsYou: needing.contains($0.id)) == group
            }
            return rows.isEmpty ? nil : (group, rows)
        }
    }

    static func steps(done: Int, total: Int) -> String {
        total > 0 ? "\(done) of \(total) steps done" : "no steps yet"
    }

    /// Where a step stands on the route, then how its card fared where that
    /// says more, its run and its figures.
    static func stepWords(_ row: AutopilotCardRow, stop: String?) -> String {
        let place = stop ?? (row.routeWords.isEmpty ? row.chipWords : row.routeWords)
        let chip = place.localizedCaseInsensitiveContains(row.chipWords) ? "" : row.chipWords
        return [place, chip, row.runHealth, row.figures].filter { !$0.isEmpty }
            .joined(separator: " · ")
    }

    static func second(_ goal: AutopilotGoalRow) -> String {
        [steps(done: goal.done, total: goal.total), goal.stateWords]
            .filter { !$0.isEmpty }.joined(separator: " · ")
    }

    static func matches(_ goal: AutopilotGoalRow, query: String) -> Bool {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return needle.isEmpty || goal.displayTitle.lowercased().contains(needle)
            || goal.project.lowercased().contains(needle)
    }

    /// What one of the daemon's needs is pressed with.
    enum Press: Equatable { case openCard, fix, renew, goOn }

    static func press(_ kind: String) -> Press {
        switch kind {
        case "stop", "conflict", "checks_failed", "blocked", "stalled": return .fix
        case "renew": return .renew
        case "paused": return .goOn
        default: return .openCard
        }
    }
}
