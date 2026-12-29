import Foundation

// The Board shows one stage at a time (`docs/phone-contract.md`, *The Board
// shows one stage at a time*). Which stages there are, what order their cards
// stand in, what a swipe offers on each side, what a stage's menu holds and
// what an empty one says. Foundation only, so the host suite runs it under
// `swiftc` (`host/tests/test_phone_board_stages.py`); no view decides any of
// this a second time.

/// The five stages, left to right.
enum BoardStage: String, CaseIterable {
    case prep, backlog, queue, active, done

    /// Where the Board opens, each time the app is opened. Never stored.
    static let launch = BoardStage.active

    /// The daemon's column id; `queue` is a view of the queued cards and is
    /// never sent as one.
    var column: String { self == .active ? "in_progress" : rawValue }

    var title: String {
        switch self {
        case .prep: return "Prep"
        case .backlog: return "Backlog"
        case .queue: return "Queue"
        case .active: return "Active"
        case .done: return "Done"
        }
    }

    /// An older Mac publishes no places in the line: no Queue stage, and its
    /// queued cards stay in Backlog and Prep.
    static func shown(queue: Bool) -> [BoardStage] {
        queue ? allCases : allCases.filter { $0 != .queue }
    }

    /// The spoken half of a stage's number: "Queue, 8 cards".
    static func spokenCount(_ count: Int) -> String {
        count == 1 ? "1 card" : "\(count) cards"
    }
}

enum BoardStageRule {
    // MARK: - Order

    struct Group: Equatable {
        var epic: String
        /// Every card of the epic in this stage, waiting ones too.
        var ids: [String]
    }

    struct Sections: Equatable {
        var waiting: [String]
        var groups: [Group]
        var rest: [String]
    }

    /// The cards that wait for the person, then the others, each half in the
    /// order the Mac sent. Nothing else sorts.
    static func order(_ ids: [String], waiting: Set<String>) -> [String] {
        ids.filter { waiting.contains($0) } + ids.filter { !waiting.contains($0) }
    }

    /// One stage as it is drawn. Prep and Backlog fold an epic into one row
    /// (`BoardEpics.sections`); a card of it that waits is still listed
    /// first. Queue is never sorted: its order is the Mac's places alone.
    static func sections(_ stage: BoardStage, cards: [BoardEpics.Member],
                         waiting: Set<String>, epics: Set<String>,
                         bands: [Group] = []) -> Sections {
        let ids = cards.map(\.id)
        // Done stands in its bands (`CardStateRule.doneOrder`), each a group,
        // so `steady` holds it under a finger.
        if stage == .done && !bands.isEmpty {
            return Sections(waiting: [], groups: bands, rest: [])
        }
        if stage == .queue {
            return Sections(waiting: [], groups: [], rest: ids)
        }
        let first = ids.filter { waiting.contains($0) }
        guard BoardEpics.groups(stage.column), !epics.isEmpty else {
            return Sections(waiting: first, groups: [],
                            rest: ids.filter { !waiting.contains($0) })
        }
        var groups: [Group] = []
        var loose: [String] = []
        for section in BoardEpics.sections(cards, known: epics) {
            switch section {
            case .epic(let id, let members):
                groups.append(Group(epic: id, ids: members))
            case .loose(let members):
                loose = members.filter { !waiting.contains($0) }
            }
        }
        return Sections(waiting: first, groups: groups, rest: loose)
    }

    /// The layout drawn while a finger is on a card or a side is open: the
    /// one held, with the cards that have gone dropped and the new ones at
    /// the end. Nothing held is the live layout.
    static func steady(_ live: Sections, held: Sections?) -> Sections {
        guard let held else { return live }
        func ids(_ s: Sections) -> [String] { s.waiting + s.groups.flatMap(\.ids) + s.rest }
        let present = Set(ids(live)), known = Set(ids(held))
        let groups = held.groups.compactMap { group -> Group? in
            let kept = group.ids.filter { present.contains($0) }
            return kept.isEmpty ? nil : Group(epic: group.epic, ids: kept)
        }
        let epics = Set(groups.map(\.epic))
        var seen = Set<String>()
        let joined = ids(live).filter { !known.contains($0) && seen.insert($0).inserted }
        let inNewGroups = Set(live.groups.filter { !epics.contains($0.epic) }.flatMap(\.ids))
        return Sections(
            waiting: held.waiting.filter { present.contains($0) },
            groups: groups + live.groups.filter {
                !epics.contains($0.epic) && !$0.ids.contains(where: known.contains)
            },
            rest: held.rest.filter { present.contains($0) }
                + joined.filter { !inNewGroups.contains($0) })
    }

    // MARK: - The swipe

    /// What the left side of a card may offer.
    enum Rest: String, CaseIterable {
        case sooner, takeOut = "take_out", remove, clear
    }

    /// What the rule needs to know about one card.
    struct Facts {
        /// Its delete is out: nothing on either side.
        var leaving = false
        /// Prep, Backlog and Done: `PhoneCardSwipe.primary`, which equals
        /// `CardActionWeight`'s verb.
        var primary: PhoneCardSwipe.Primary? = nil
        /// Active: a decision waits and the answer is offered.
        var answer = false
        /// Active: the Mac's `being_worked`; unknown counts as worked on.
        var working: Bool? = nil
        /// There is a place to go sooner.
        var canSooner = false
        /// The Mac takes a removal for this card.
        var canRemove = false
        /// The Mac takes it out of the line.
        var canTakeOut = false
        /// Done: its branch is on main.
        var merged = false
    }

    /// The right side: the next step, or nothing.
    static func next(_ stage: BoardStage, _ facts: Facts) -> CardVerb? {
        guard !facts.leaving else { return nil }
        switch stage {
        case .queue:
            return nil
        case .active:
            let verb = CardActionWeight.primary(
                column: stage.column, answerOffered: facts.answer,
                working: !CardActionWeight.turnOver(beingWorked: facts.working))
            switch verb {
            case .answer?: return .answer
            case .done?: return .done
            default: return nil
            }
        case .prep, .backlog, .done:
            switch facts.primary {
            case .refine?: return .refine
            case .start?: return .start
            case .reviewMerge?: return .reviewMerge
            case .fix?: return .fix
            case .mergeNext?: return .mergeNext
            case .finish?, nil: return nil
            }
        }
    }

    /// The left side: the rest.
    static func rest(_ stage: BoardStage, _ facts: Facts) -> [Rest] {
        guard !facts.leaving else { return [] }
        var out: [Rest] = []
        switch stage {
        case .prep, .backlog:
            if facts.canSooner { out.append(.sooner) }
            if facts.canRemove { out.append(.remove) }
        case .queue:
            if facts.canSooner { out.append(.sooner) }
            if facts.canTakeOut { out.append(.takeOut) }
        case .active:
            break
        case .done:
            if facts.merged { out.append(.clear) }
        }
        return out
    }

    static func restTitle(_ rest: Rest) -> String {
        switch rest {
        case .sooner: return "Sooner"
        case .takeOut: return "Take out"
        case .remove: return "Remove"
        case .clear: return "Clear"
        }
    }

    static func restSymbol(_ rest: Rest) -> String {
        switch rest {
        case .sooner: return "arrow.up.to.line"
        case .takeOut: return "minus.circle"
        case .remove: return "trash.fill"
        case .clear: return "xmark.bin"
        }
    }

    /// The faint line under the first list of Prep and Backlog.
    static let swipeHint = "Swipe right for the next step, left for the rest"

    static func hinted(_ stage: BoardStage) -> Bool {
        stage == .prep || stage == .backlog
    }

    /// The stages whose cards a hold ticks.
    static func selects(_ stage: BoardStage) -> Bool {
        stage == .prep || stage == .backlog || stage == .done
    }

    // MARK: - The thin line

    struct Count: Equatable {
        var id: String
        var name: String
        var count: Int
    }

    /// Active's counter on an older Mac: one step each way, nil at an end.
    struct Parallel: Equatable {
        var root: String
        var name: String
        var fewer: Int?
        var more: Int?
    }

    struct MenuFacts {
        var parallel: [Parallel] = []
        var selectable = false
        /// Backlog: a project's planned cards, `id` its root.
        var startProjects: [Count] = []
        /// Queue (Active from an older Mac): the switch, nil where the Mac
        /// stores no preference.
        var autostart: Bool? = nil
        /// Projects with a number of their own, `id` the root, `count` the
        /// shared number.
        var sharedNumbers: [Count] = []
        /// Done: finished cards Review & merge all would reach.
        var mergeable = 0
        var cards = 0
        var newestFirst = false
        /// Epics with no card left in Prep or Backlog.
        var finishedEpics: [Count] = []
        /// Clear finished cards: `id` "" for every project.
        var clear: [Count] = []
    }

    enum Entry: Equatable {
        case selectCards
        case startProject(root: String, name: String, count: Int)
        case autostart(Bool)
        case sharedNumber(root: String, name: String, number: Int)
        case mergeAll(Int)
        case parallel(root: String, name: String, to: Int)
        case sortNewest
        case sortImportance
        case epics
        case clearFinished(root: String, name: String, count: Int)
    }

    /// The stage's menu; empty draws no thin line's button.
    static func menu(_ stage: BoardStage, _ facts: MenuFacts) -> [Entry] {
        var out: [Entry] = []
        let settings = {
            if let on = facts.autostart { out.append(.autostart(on)) }
            for one in facts.sharedNumbers {
                out.append(.sharedNumber(root: one.id, name: one.name, number: one.count))
            }
        }
        switch stage {
        case .prep:
            if facts.selectable { out.append(.selectCards) }
        case .backlog:
            if facts.selectable { out.append(.selectCards) }
            for one in facts.startProjects where one.count > 0 {
                out.append(.startProject(root: one.id, name: one.name, count: one.count))
            }
        case .queue:
            settings()
        case .active:
            settings()
            for one in facts.parallel {
                for to in [one.fewer, one.more].compactMap({ $0 }) {
                    out.append(.parallel(root: one.root, name: one.name, to: to))
                }
            }
        case .done:
            if facts.mergeable > 0 { out.append(.mergeAll(facts.mergeable)) }
            if facts.selectable { out.append(.selectCards) }
            if facts.cards > 1 {
                out.append(facts.newestFirst ? .sortImportance : .sortNewest)
            }
            if !facts.finishedEpics.isEmpty { out.append(.epics) }
            for one in facts.clear where one.count > 0 {
                out.append(.clearFinished(root: one.id, name: one.name, count: one.count))
            }
        }
        return out
    }

    static func title(_ entry: Entry) -> String {
        switch entry {
        case .selectCards: return "Select cards"
        case .startProject(_, let name, let count):
            return "Start all \(count) planned in \(name)\u{2026}"
        case .autostart: return "Start queued cards automatically"
        case .sharedNumber(_, let name, let number):
            return name.isEmpty ? "Use the shared number (\(number))"
                : "\(name): use the shared number (\(number))"
        case .mergeAll(let count): return "Merge all \(count) finished"
        case .parallel(_, let name, let to):
            let run = "run \(to) agent\(to == 1 ? "" : "s") at once"
            return name.isEmpty ? "R" + run.dropFirst() : "\(name): \(run)"
        case .sortNewest: return "Sort by newest"
        case .sortImportance: return "Sort by importance"
        case .epics: return "Epics"
        case .clearFinished(_, let name, let count):
            return name.isEmpty ? "Clear \(count) finished cards\u{2026}"
                : "Clear \(count) finished cards in \(name)\u{2026}"
        }
    }

    /// The thin line's one fact, "" for none.
    static func fact(_ stage: BoardStage, count: Int, mergeable: Int,
                     needsYou: Int = 0, inLine: Int = 0) -> String {
        switch stage {
        case .backlog: return count > 0 ? "\(count) planned" : ""
        case .done:
            if needsYou > 0 || inLine > 0 {
                return [needsYou > 0 ? "\(needsYou) need\(needsYou == 1 ? "s" : "") you" : "",
                        inLine > 0 ? "\(inLine) in line" : ""]
                    .filter { !$0.isEmpty }.joined(separator: ", ")
            }
            return mergeable > 0 ? "\(mergeable) ready to merge" : ""
        default: return ""
        }
    }

    /// Done sorted newest first, for this visit only; cards with no time keep
    /// the Mac's order at the end.
    static func newestFirst(_ ids: [String], doneAt: [String: Double]) -> [String] {
        ids.enumerated().sorted { a, b in
            let left = doneAt[a.element] ?? 0, right = doneAt[b.element] ?? 0
            return left == right ? a.offset < b.offset : left > right
        }.map(\.element)
    }

    // MARK: - Held, and an epic's page

    /// A held press on its card: the verb's word and the seconds left.
    static func heldLine(_ words: String, seconds: Int) -> String {
        let left = "\(seconds) second\(seconds == 1 ? "" : "s")"
        // "Starting starts in" says it twice.
        return words.lowercased().hasSuffix("starting")
            ? "\(words) in \(left)" : "\(words) starts in \(left)"
    }

    /// An epic's cards from done to idea, each stage in the epic's own order,
    /// unranked cards last.
    static func epicOrder(_ rows: [(id: String, column: String, rank: Int)]) -> [String] {
        let stages = ["done", "in_progress", "backlog", "prep"]
        func key(_ offset: Int) -> (Int, Int, Int) {
            let row = rows[offset]
            return (stages.firstIndex(of: row.column) ?? stages.count,
                    row.rank > 0 ? row.rank : Int.max, offset)
        }
        return rows.indices.sorted { key($0) < key($1) }.map { rows[$0].id }
    }

    // MARK: - Empty

    /// `onMac`: read to the end, and older finished cards stay on the Mac.
    enum DoneState: Equatable { case loading, ready, failed, onMac }

    /// Done past the Mac's limit: read to the end, and older ones remain.
    static let olderDone = "Older finished cards are on your Mac."

    enum EmptyAction: Equatable {
        case newIdea, open(BoardStage), allProjects, retryDone, retryMissing, refresh, none
    }

    struct Empty: Equatable {
        var symbol: String
        var title: String
        var button: String
        var action: EmptyAction
    }

    /// One sentence and one thing to do. `elsewhere` is a chosen project with
    /// no card here while other projects have some.
    /// `missing` is for Prep and Backlog: whether the Mac holds cards of this
    /// stage that are not here yet.
    static func empty(_ stage: BoardStage, elsewhere: Bool,
                      done: DoneState = .ready,
                      missing: DoneState = .ready) -> Empty {
        if missing == .loading {
            return Empty(symbol: "hourglass", title: "Reading your \(stage.title) cards",
                         button: "", action: .none)
        }
        if missing == .failed {
            return Empty(symbol: "exclamationmark.triangle",
                         title: "Your \(stage.title) cards are not here yet",
                         button: "Try again", action: .retryMissing)
        }
        if stage == .done && done == .loading {
            return Empty(symbol: "hourglass", title: "Reading your finished cards",
                         button: "", action: .none)
        }
        if stage == .done && done == .failed {
            return Empty(symbol: "exclamationmark.triangle",
                         title: "Your finished cards did not load",
                         button: "Try again", action: .retryDone)
        }
        if stage == .done && done == .onMac {
            return Empty(symbol: "desktopcomputer", title: olderDone,
                         button: "", action: .none)
        }
        if elsewhere {
            return Empty(symbol: "folder", title: "Nothing here for this project",
                         button: "Show all projects", action: .allProjects)
        }
        switch stage {
        case .prep:
            return Empty(symbol: "lightbulb", title: "No ideas waiting",
                         button: "New idea", action: .newIdea)
        case .backlog:
            return Empty(symbol: "tray", title: "Nothing planned yet",
                         button: "See your ideas", action: .open(.prep))
        case .queue:
            return Empty(symbol: "list.number", title: "Nothing is waiting",
                         button: "Choose a card", action: .open(.backlog))
        case .active:
            return Empty(symbol: "moon.zzz", title: "Nobody is working",
                         button: "Choose a card", action: .open(.backlog))
        case .done:
            return Empty(symbol: "checkmark.circle", title: "Nothing finished yet",
                         button: "See what is running", action: .open(.active))
        }
    }

    static let noBoardTitle = "The board is not here yet"

    static func lastHeard(_ time: String) -> String {
        time.isEmpty ? "" : "Your Mac was last heard at \(time)."
    }

    static func unsentIdeas(_ count: Int) -> String {
        count == 1 ? "1 idea not sent yet" : "\(count) ideas not sent yet"
    }
}
