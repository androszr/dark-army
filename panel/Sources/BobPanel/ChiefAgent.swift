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
    static let railSymbol = "briefcase"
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

/// The link a queued item may open: https, a host, no user part, no control
/// character, at most 500 characters. The daemon checked it
/// (`chief.clean_link`); an agent wrote it, so it is checked again here.
enum ChiefLink {
    static func url(_ link: String) -> URL? {
        guard !link.isEmpty, link.unicodeScalars.count <= 500,
              !link.unicodeScalars.contains(where: {
                  $0.value <= 32 || $0.value == 127
                      || $0.properties.isWhitespace || $0 == "\\"
              }),
              let parts = URLComponents(string: link),
              parts.scheme?.lowercased() == "https",
              let host = parts.host, !host.isEmpty,
              parts.user == nil, parts.password == nil,
              // `host` arrives percent-decoded, so the written one is read.
              let rest = link.components(separatedBy: "://").dropFirst().first,
              !rest.prefix(while: { !"/?#".contains($0) }).contains("%"),
              let url = parts.url else { return nil }
        return url
    }

    /// `Open \u{00B7} example.com`: the host is always shown.
    static func label(_ url: URL) -> String {
        "Open \u{00B7} \(url.host ?? "")"
    }

    static let cardLabel = "Open the card"
}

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
    /// An https link to what is ready, `""` for none and from an older
    /// daemon; drawn only through `ChiefLink.url`.
    var link = ""
    /// `design`, `plan` or `merge` for something ready for the person's
    /// pick, `""` for a question.
    var ready = ""
    /// The several-part shape (`plans/2026-12-21-question-queue-snooze-multi.md`):
    /// up to four related questions answered together, `[]` for a single
    /// question and from an older daemon. Part 1 is also mirrored into
    /// `question` / `options`.
    var questions: [ChiefAskPart] = []
    /// When a snoozed item returns (a UTC epoch), `0` while it is awake. The
    /// panel never compares it with the clock: "snoozed" is `> 0` as the
    /// daemon sent it.
    var snoozedUntil: Double = 0

    enum CodingKeys: String, CodingKey {
        case id, who, question, about, options, at, lane, source, group, questions
        case snoozedUntil = "snoozed_until"
        case groupLabel = "group_label"
        case groupBulk = "group_bulk"
        case expiresAt = "expires_at"
        case cardId = "card_id"
        case link, ready
    }

    init(id: String, who: String, question: String, about: String = "",
         options: [Option] = [], at: Double = 0, lane: String = "blocking",
         source: String = "delegate", group: String = "", groupLabel: String = "",
         groupBulk: Bool = false, expiresAt: Double = 0, cardId: String = "",
         questions: [ChiefAskPart] = [], snoozedUntil: Double = 0,
         link: String = "", ready: String = "") {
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
        self.questions = questions
        self.snoozedUntil = snoozedUntil
        self.link = link
        self.ready = ready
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
        link = c.value(.link, "")
        ready = c.value(.ready, "")
        snoozedUntil = c.value(.snoozedUntil, 0)
        let parts: [ChiefAskPartLossy] = c.value(.questions, [])
        questions = parts.compactMap(\.part)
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

/// One part of a several-question item: its own short heading, question and
/// two to four options. A part with no question or no option is no part: it
/// throws and the item's lossy decode skips it.
struct ChiefAskPart: Decodable, Equatable {
    var question = ""
    var header = ""
    var options: [ChiefAsk.Option] = []

    init(question: String = "", header: String = "",
         options: [ChiefAsk.Option] = []) {
        self.question = question
        self.header = header
        self.options = options
    }

    enum CodingKeys: String, CodingKey { case question, header, options }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        question = c.value(.question, "")
        header = c.value(.header, "")
        let raw: [ChiefAskOptionLossy] = c.value(.options, [])
        options = raw.compactMap(\.option).filter { !$0.label.isEmpty }
        guard !question.isEmpty, !options.isEmpty else {
            throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath,
                                                    debugDescription: "an empty part"))
        }
    }
}

struct ChiefAskPartLossy: Decodable {
    let part: ChiefAskPart?
    init(from decoder: Decoder) throws { part = try? ChiefAskPart(from: decoder) }
}

/// One Snooze choice the daemon offers (`mission.chief_queue_snooze_choices`):
/// its key and its words. The panel draws them and computes nothing.
struct ChiefSnoozeChoice: Decodable, Equatable {
    var key = ""
    var label = ""

    init(key: String = "", label: String = "") {
        self.key = key
        self.label = label
    }

    enum CodingKeys: String, CodingKey { case key, label }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        key = c.value(.key, "")
        label = c.value(.label, "")
        guard !key.isEmpty, !label.isEmpty else {
            throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath,
                                                    debugDescription: "an empty choice"))
        }
    }
}

struct ChiefSnoozeChoiceLossy: Decodable {
    let choice: ChiefSnoozeChoice?
    init(from decoder: Decoder) throws { choice = try? ChiefSnoozeChoice(from: decoder) }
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

    /// The badge: the awake questions in the queue (a snoozed one is not
    /// counted until it returns), the conversation's own open
    /// `AskUserQuestion` card never counted.
    static func count(_ asks: [ChiefAsk]) -> Int { ChiefQueueRules.awakeCount(asks) }

    static let emptyLine = "Nothing is waiting for you."
}
