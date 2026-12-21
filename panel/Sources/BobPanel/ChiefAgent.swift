import AppKit
import SwiftUI

/// **Bob, the Chief Agent** (`plans/2026-12-20-chief-agent.md`): the
/// one conversation the person delegates through. He is a Lead Agents
/// tab of his own kind (`MissionTab.chief`), opened by the rail's top tile
/// (`ProjectRail.chiefTile`, `DaemonClient.chiefOpen`). Every word a person
/// reads about him lives here: the persona's name may stand only in the
/// closed list of files `test_product_name.py` keeps.
enum ChiefAgent {
    static let persona = "Bob"
    static let role = "Chief Agent"
    static let title = "Bob \u{2014} Chief Agent"
    /// The rail tile's icon, in the idiom of Lead Agents' and Support
    /// Agents' doors; his portrait is for his rows, never the rail.
    static let railSymbol = "crown"
    /// The rail tile's two-line caption.
    static let caption = "chief\nagent"
    static let help = "Bob, your Chief Agent \u{2014} delegate everything through him"
    static let openHint = "Opens your conversation with Bob, the Chief Agent"
    static let closeHint = "Closes Bob's conversation and shows the board"
    static let refusedTitle = "Could not open Bob"
    static let refusedNote = "Dark Army refused to open the Chief Agent."

    static func accessibilityLabel(needsYou: Int) -> String {
        needsYou > 0
            ? "Bob, Chief Agent, \(needsYou) need\(needsYou == 1 ? "s" : "") you"
            : "Bob, Chief Agent"
    }

    /// His portrait, the brand folder's `chief-agent.png`
    /// (`tools/chief_portrait_bake.py`), through the cast's own cache.
    static var portrait: NSImage? { Cast.portrait("chief") }
}

// MARK: the questions waiting on the person

/// One question waiting on the person in the queue (`mission.chief_asks`,
/// `plans/2026-12-21-chief-question-queue.md`): the Chief Agent's own Next, a
/// Lead's closing question or a card waiting on a decision. `id` is the
/// daemon's short handle; no session id rides the wire. The daemon decides
/// the order and the lane; the panel never re-derives either.
struct ChiefAsk: Decodable, Equatable, Identifiable {
    struct Option: Decodable, Equatable {
        var label = ""
        var detail = ""

        init(label: String = "", detail: String = "") {
            self.label = label
            self.detail = detail
        }

        enum CodingKeys: String, CodingKey { case label, detail }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            label = c.value(.label, "")
            detail = c.value(.detail, "")
        }
    }

    var id = ""
    var who = ""
    var question = ""
    /// One sentence of what the asker's work was about (`chief.gist`);
    /// empty from an older daemon.
    var about = ""
    var options: [Option] = []
    var at: Double = 0
    /// `blocking`, `risky` or `next`; `blocking` from an older daemon.
    var lane = "blocking"
    /// `chief`, `delegate` or `card`; `delegate` from an older daemon.
    var source = "delegate"
    /// What the item sits with: the asker, or `card:<id>`; `""` from an
    /// older daemon (the item then stands alone).
    var group = ""
    var groupLabel = ""
    /// Whether the group may be answered together with the first option.
    var groupBulk = false
    /// When a Next lapses (a UTC epoch), `0` for an item that never does.
    var expiresAt: Double = 0
    var cardId = ""

    enum CodingKeys: String, CodingKey {
        case id, who, question, about, options, at, lane, source, group
        case groupLabel = "group_label"
        case groupBulk = "group_bulk"
        case expiresAt = "expires_at"
        case cardId = "card_id"
    }

    init(id: String, who: String, question: String, about: String = "",
         options: [Option] = [], at: Double = 0, lane: String = "blocking",
         source: String = "delegate", group: String = "", groupLabel: String = "",
         groupBulk: Bool = false, expiresAt: Double = 0, cardId: String = "") {
        self.id = id
        self.who = who
        self.question = question
        self.about = about
        self.options = options
        self.at = at
        self.lane = lane
        self.source = source
        self.group = group
        self.groupLabel = groupLabel
        self.groupBulk = groupBulk
        self.expiresAt = expiresAt
        self.cardId = cardId
    }

    /// An entry with no id or no question is no entry: it throws, and the
    /// section's lossy decode skips it.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        who = c.value(.who, "")
        question = c.value(.question, "")
        about = c.value(.about, "")
        at = c.value(.at, 0)
        lane = c.value(.lane, "blocking")
        source = c.value(.source, "delegate")
        group = c.value(.group, "")
        groupLabel = c.value(.groupLabel, "")
        groupBulk = c.value(.groupBulk, false)
        expiresAt = c.value(.expiresAt, 0)
        cardId = c.value(.cardId, "")
        let raw: [ChiefAskOptionLossy] = c.value(.options, [])
        options = raw.compactMap(\.option).filter { !$0.label.isEmpty }
        guard !id.isEmpty, !question.isEmpty else {
            throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath,
                                                    debugDescription: "an empty ask"))
        }
    }
}

struct ChiefAskLossy: Decodable {
    let ask: ChiefAsk?
    init(from decoder: Decoder) throws { ask = try? ChiefAsk(from: decoder) }
}

struct ChiefAskOptionLossy: Decodable {
    let option: ChiefAsk.Option?
    init(from decoder: Decoder) throws { option = try? ChiefAsk.Option(from: decoder) }
}

/// The words **Answer in chat** prefills, and how the queue counts (pure, so
/// a test pins them).
enum ChiefAsks {
    /// The words a typed answer takes in his conversation. The brief tells him
    /// to hand a message that starts so down at once.
    static func answer(_ ask: ChiefAsk, _ label: String) -> String {
        "\(prefix(ask))\(label)"
    }

    /// What **Answer in chat** prefills.
    static func prefix(_ ask: ChiefAsk) -> String {
        "Answer to \(ask.who)'s question \"\(ask.question)\": "
    }

    /// The badge: the queue's length, the conversation's own open
    /// `AskUserQuestion` card never counted.
    static func count(_ asks: [ChiefAsk]) -> Int { asks.count }

    static let emptyLine = "Nothing is waiting for you."
}
