import Foundation

// BoardFacets: who added a card, and what the board's Filter keeps.
//
// Foundation-only, and **byte-identical on both clients**: everything from the
// `enum BoardFacets {` line below to the end of the file is copied verbatim to
// `ios/BobPhone/BoardFacets.swift`, and `host/tests/test_board_facets.py`
// compares the two and runs the rule under `swiftc`. Change one copy and you
// change the other. The contract is `docs/card-sources.md`.
//
// The daemon composes a card's `source` once (`card_source.py`): `owner` for a
// card a person wrote, `workflow` for one an agent filed through the channel,
// `analytics` for one the daily analytics review filed, `papercut` for one an
// agent filed through its papercut report. Neither client
// re-derives it from `author`; an older Mac sends none and `""` reads as
// unknown, which draws no badge and matches no chosen source.

enum BoardFacets {
    /// The facets a person can choose by. The raw value is the analytics
    /// event's `facet` word.
    enum Facet: String, CaseIterable {
        case source, kind, area, tool
        case needsYou = "needs_you"
    }

    /// One removable choice, drawn as a chip.
    struct Chip: Equatable, Hashable {
        let facet: Facet
        let value: String
        let label: String
    }

    /// What the person has chosen. OR within a facet, AND across facets; an
    /// empty facet keeps everything.
    struct Selection: Equatable {
        var sources: Set<String> = []
        var kinds: Set<String> = []
        var areas: Set<String> = []
        var tools: Set<String> = []
        var needsYou = false

        var isEmpty: Bool {
            sources.isEmpty && kinds.isEmpty && areas.isEmpty
                && tools.isEmpty && !needsYou
        }

        /// How many choices are on, for the analytics `active` property.
        var activeCount: Int {
            sources.count + kinds.count + areas.count + tools.count
                + (needsYou ? 1 : 0)
        }

        func has(facet: Facet, value: String) -> Bool {
            switch facet {
            case .source: return sources.contains(value)
            case .kind: return kinds.contains(value)
            case .area: return areas.contains(value)
            case .tool: return tools.contains(value)
            case .needsYou: return needsYou
            }
        }

        /// Flip one choice; returns whether it is now on.
        @discardableResult
        mutating func toggle(facet: Facet, value: String) -> Bool {
            switch facet {
            case .source: return Self.flip(&sources, value)
            case .kind: return Self.flip(&kinds, value)
            case .area: return Self.flip(&areas, value)
            case .tool: return Self.flip(&tools, value)
            case .needsYou:
                needsYou.toggle()
                return needsYou
            }
        }

        mutating func clear() { self = Selection() }

        private static func flip(_ set: inout Set<String>, _ value: String) -> Bool {
            if set.contains(value) {
                set.remove(value)
                return false
            }
            set.insert(value)
            return true
        }
    }

    // MARK: who added it

    /// A card's `author` marker when Dark Army itself filed it (`card_source`'s
    /// `AUTHOR_DARK_ARMY`).
    static let darkArmyAuthor = "dark-army"

    /// Dark Army's own art-only face (`identity.ART_ONLY`).
    static let darkArmyFace = "overwatch"

    /// The face a card's author wears when Dark Army wrote it itself, else
    /// `""`, which means "the caller keeps its own choice". Exact and
    /// case-sensitive; `bob` is a message author and never a card's.
    static func authorFace(_ author: String) -> String {
        author == darkArmyAuthor ? darkArmyFace : ""
    }

    /// The four sources, in the order the menu lists them.
    static let sources = ["owner", "workflow", "analytics", "papercut"]

    /// The menu's and the chip's words for a source.
    static func sourceName(_ source: String) -> String {
        switch source {
        case "owner": return "Added by you"
        case "workflow": return "Dark Army workflow"
        case "analytics": return "Analytics review"
        case "papercut": return "Agent papercut"
        default: return ""
        }
    }

    /// The badge on a card's line: nothing for your own cards (most cards
    /// are yours, so no badge means yours) and for an unknown source.
    static func badge(_ source: String) -> String {
        switch source {
        case "workflow": return "FOLLOW-UP"
        case "analytics": return "ANALYTICS"
        case "papercut": return "PAPERCUT"
        default: return ""
        }
    }

    /// The card screen's sentence, or `""` for an unknown source (an older
    /// Mac): nothing is drawn rather than a guess.
    static func addedLine(_ source: String) -> String {
        switch source {
        case "owner": return "Added by you"
        case "workflow": return "Added by a Dark Army workflow"
        case "analytics": return "Added by the daily analytics review"
        case "papercut": return "Added by an agent's papercut report"
        default: return ""
        }
    }

    /// When the card was added, in full with its year and clock time, or `""`
    /// where the Mac sent no date: nothing is drawn rather than 1970.
    static func addedWhen(_ at: Double) -> String {
        guard at > 0 else { return "" }
        return "Added " + addedFormatter.string(from: Date(timeIntervalSince1970: at))
    }

    /// One formatter for every card; follows the system's zone and locale.
    private static let addedFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.timeZone = .autoupdatingCurrent
        formatter.locale = .autoupdatingCurrent
        formatter.setLocalizedDateFormatFromTemplate("d MMM yyyy HH:mm")
        return formatter
    }()

    // MARK: what the filter keeps

    /// The kinds, in the menu's order.
    static let kinds = ["build", "scout", "goal"]

    /// The areas, the daemon's own list (`areas.py`), in its order.
    static let areaSlugs = [
        "backbone", "desk", "pocket", "ledger", "play", "conductor", "gate",
        "universal",
    ]

    /// A card's kind as the menu names it: a build card's `""` (or the old
    /// `ship`) is `build`.
    static func kindValue(_ raw: String) -> String {
        (raw.isEmpty || raw == "ship") ? "build" : raw
    }

    /// Whether a card needs the person: a decision, a manual check, a review,
    /// a refused start or a start Lead Agents asked for.
    static func needsYou(decisionDue: Bool, manualCheckDue: Bool,
                         awaitsReview: Bool, refused: Bool,
                         startAsked: Bool) -> Bool {
        decisionDue || manualCheckDue || awaitsReview || refused || startAsked
    }

    /// The one rule: a card stays when every facet with a choice keeps it.
    /// An unknown (`""`) source never matches a chosen source.
    static func keeps(_ selection: Selection, source: String, kind: String,
                      area: String, tool: String, needsYou needs: Bool) -> Bool {
        if !selection.sources.isEmpty && !selection.sources.contains(source) {
            return false
        }
        if !selection.kinds.isEmpty
            && !selection.kinds.contains(kindValue(kind)) {
            return false
        }
        if !selection.areas.isEmpty && !selection.areas.contains(area) {
            return false
        }
        if !selection.tools.isEmpty && !selection.tools.contains(tool) {
            return false
        }
        if selection.needsYou && !needs { return false }
        return true
    }

    // MARK: chips and words

    /// The chip for a choice: the facet's own words, never a bare value.
    static func chipLabel(_ facet: Facet, _ value: String,
                          areaName: (String) -> String = { $0 }) -> String {
        switch facet {
        case .source: return sourceName(value)
        case .kind:
            switch value {
            case "build": return "Build"
            case "scout": return "Scout"
            case "goal": return "Goal"
            default: return value
            }
        case .area:
            let name = areaName(value)
            return name.isEmpty ? value : name
        case .tool: return value.prefix(1).uppercased() + String(value.dropFirst())
        case .needsYou: return "Needs you"
        }
    }

    /// Every active choice as a chip, in a fixed order.
    static func chips(_ selection: Selection,
                      areaName: (String) -> String = { $0 }) -> [Chip] {
        var out: [Chip] = []
        for value in sources where selection.sources.contains(value) {
            out.append(Chip(facet: .source, value: value,
                            label: chipLabel(.source, value)))
        }
        for value in kinds where selection.kinds.contains(value) {
            out.append(Chip(facet: .kind, value: value,
                            label: chipLabel(.kind, value)))
        }
        for value in areaSlugs where selection.areas.contains(value) {
            out.append(Chip(facet: .area, value: value,
                            label: chipLabel(.area, value, areaName: areaName)))
        }
        for value in selection.tools.sorted() {
            out.append(Chip(facet: .tool, value: value,
                            label: chipLabel(.tool, value)))
        }
        if selection.needsYou {
            out.append(Chip(facet: .needsYou, value: "needs_you",
                            label: chipLabel(.needsYou, "needs_you")))
        }
        return out
    }

    /// What an emptied board says when the filter alone emptied it.
    static func noMatchLine(_ selection: Selection) -> String {
        selection.isEmpty
            ? ""
            : "No card matches the filter. Remove a chip to see more."
    }

    // MARK: the analytics enum

    /// The `board_filter_changed` event's `facet` word.
    static func eventFacet(_ facet: Facet) -> String { facet.rawValue }

    /// The event's `value` word: only the closed lists, `other` for anything
    /// else, `none` where a facet has no value. Never a word anybody typed.
    static func eventValue(_ facet: Facet, _ value: String) -> String {
        switch facet {
        case .source: return sources.contains(value) ? value : "other"
        case .kind: return kinds.contains(value) ? value : "other"
        case .area: return areaSlugs.contains(value) ? value : "other"
        case .tool:
            return ["claude", "codex", "grok"].contains(value) ? value : "other"
        case .needsYou: return "none"
        }
    }

    /// `card_verb_pressed`'s `card_source` word: an unknown source is
    /// `unknown`.
    static func eventSource(_ source: String) -> String {
        sources.contains(source) ? source : "unknown"
    }
}
