import Foundation

// The Scouting page's shapes — `GET /api/scouting` and the three writes'
// replies. **Every word is the daemon's** (`scouting.py`): a client draws
// `cardLine` and `line` verbatim and derives no state from them. The phone
// has a copy of this file (`ios/BobPhone/ScoutingModels.swift`). Foundation
// only; every field decodes through `value(_:_:)`, so one absent key never
// blanks the page.

/// One scouted idea.
struct ScoutingIdea: Decodable, Equatable, Identifiable {
    /// `<folder>/<id>`: what a press names.
    var key = ""
    var ideaId = ""
    var rank = 0
    /// `high`, `medium` or `low`.
    var priority = ""
    /// `direction`, `feature`, `polish`, or empty on an older list.
    var kind = ""
    var title = ""
    var summary = ""
    var insights: [String] = []
    var touches: [String] = []
    /// `S`, `M` or `L`.
    var effort = ""
    var evidence = ""
    /// `open` or `planned`.
    var state = "open"
    var cardId = ""
    var cardLine = ""
    /// From the Scout Agent's daily brief: `must` or `nice`, and the idea's own link.
    /// Empty on a page's list and from an older Mac.
    var bar = ""
    var url = ""
    var sourceTitle = ""

    var id: String { key }

    enum CodingKeys: String, CodingKey {
        case key, rank, priority, kind, title, summary, insights, touches, effort
        case evidence, state, bar, url
        case sourceTitle = "source_title"
        case ideaId = "id"
        case cardId = "card_id"
        case cardLine = "card_line"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        key = c.value(.key, "")
        ideaId = c.value(.ideaId, "")
        rank = c.value(.rank, 0)
        priority = c.value(.priority, "")
        kind = c.value(.kind, "")
        title = c.value(.title, "")
        summary = c.value(.summary, "")
        insights = c.value(.insights, [String]())
        touches = c.value(.touches, [String]())
        effort = c.value(.effort, "")
        evidence = c.value(.evidence, "")
        state = c.value(.state, "open")
        cardId = c.value(.cardId, "")
        cardLine = c.value(.cardLine, "")
        bar = c.value(.bar, "")
        url = c.value(.url, "")
        sourceTitle = c.value(.sourceTitle, "")
    }
}

/// One place the Scout Agent reads every day, and why it was not read if it was not.
struct ScoutSource: Decodable, Equatable, Identifiable {
    var id = ""
    var title = ""
    var url = ""
    var trouble = ""
    /// The day it was last read well, "" when never.
    var read = ""

    enum CodingKeys: String, CodingKey { case id, title, url, trouble, read }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        title = c.value(.title, "")
        url = c.value(.url, "")
        trouble = c.value(.trouble, "")
        read = c.value(.read, "")
    }
}

/// The Scout Agent's day (`docs/scout-agent.md`); `supported` false from an older Mac.
struct ScoutDay: Decodable, Equatable {
    var supported = false
    var on = false
    var orders = false
    var hour = 7
    var day = ""
    var line = ""
    var sources: [ScoutSource] = []

    enum CodingKeys: String, CodingKey { case supported, on, orders, hour, day, line, sources }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        supported = c.value(.supported, false)
        on = c.value(.on, false)
        orders = c.value(.orders, false)
        hour = c.value(.hour, 7)
        day = c.value(.day, "")
        line = c.value(.line, "")
        sources = c.value(.sources, [ScoutSource]())
    }
}

/// One scouted page and its ideas, ranked.
struct ScoutingSource: Decodable, Equatable, Identifiable {
    var id = ""
    var title = ""
    var url = ""
    var host = ""
    var fetched = ""
    /// The page's big picture: its bet and what it means for Dark Army.
    /// Empty on a list written before it existed.
    var inspiration = ""
    var open = 0
    var planned = 0
    var ideas: [ScoutingIdea] = []

    enum CodingKeys: String, CodingKey {
        case id, title, url, host, fetched, inspiration, open, planned, ideas
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        title = c.value(.title, "")
        url = c.value(.url, "")
        host = c.value(.host, "")
        fetched = c.value(.fetched, "")
        inspiration = c.value(.inspiration, "")
        open = c.value(.open, 0)
        planned = c.value(.planned, 0)
        ideas = c.value(.ideas, [ScoutingIdea]())
    }
}

/// A page still being read: its card and the daemon's words for where it is.
struct ScoutingPending: Decodable, Equatable, Identifiable {
    var cardId = ""
    var title = ""
    var line = ""

    var id: String { cardId }

    enum CodingKeys: String, CodingKey {
        case title, line
        case cardId = "card_id"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        cardId = c.value(.cardId, "")
        title = c.value(.title, "")
        line = c.value(.line, "")
    }
}

struct ScoutingList: Decodable, Equatable {
    var available = false
    var detail = ""
    var sources: [ScoutingSource] = []
    var pending: [ScoutingPending] = []
    var scout = ScoutDay()

    enum CodingKeys: String, CodingKey { case available, detail, sources, pending, scout }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        detail = c.value(.detail, "")
        sources = c.value(.sources, [ScoutingSource]())
        pending = c.value(.pending, [ScoutingPending]())
        scout = c.value(.scout, ScoutDay())
    }

    /// Every open idea's key, in the page's order: what a selection may hold.
    var openKeys: [String] {
        sources.flatMap { $0.ideas }.filter { $0.state == "open" }.map { $0.key }
    }
}

/// What a write answered: the daemon's words, whichever verb it was.
struct ScoutingReply: Decodable, Equatable {
    var ok = false
    var detail = ""
    var cardId = ""
    var started = false
    var created = 0
    var refineOk = false
    var deleted = 0

    enum CodingKeys: String, CodingKey {
        case ok, detail, started, created, deleted
        case cardId = "card_id"
        case refineOk = "refine_ok"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        ok = c.value(.ok, false)
        detail = c.value(.detail, "")
        cardId = c.value(.cardId, "")
        started = c.value(.started, false)
        created = c.value(.created, 0)
        refineOk = c.value(.refineOk, false)
        deleted = c.value(.deleted, 0)
    }
}
