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

/// One question a delegate put to the Chief Agent that waits on the person
/// (`mission.chief_asks`). `id` is the daemon's short handle; no session id
/// rides the wire.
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

    enum CodingKeys: String, CodingKey { case id, who, question, about, options, at }

    init(id: String, who: String, question: String, about: String = "",
         options: [Option] = [], at: Double = 0) {
        self.id = id
        self.who = who
        self.question = question
        self.about = about
        self.options = options
        self.at = at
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

/// The words the Actions tab types, and how it counts (pure, so a test pins
/// them).
enum ChiefAsks {
    /// The person's answer, typed into the Chief Agent's conversation. The
    /// brief tells him to hand a message that starts so down at once.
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

    static let emptyLine = "Nothing is waiting for the Chief Agent."
    static let openFirstLine = "Open the Chief Agent first (the rail's chief tile); answers go into his conversation."
}

struct ChiefAsksList: View {
    let asks: [ChiefAsk]
    /// False while the Chief Agent's conversation is not open: the option
    /// buttons are disabled and a line says to open him.
    let canAnswer: Bool
    let onOption: (ChiefAsk, String) -> Void
    let onChat: (ChiefAsk) -> Void
    let onDismiss: (ChiefAsk) -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) {
                if asks.isEmpty {
                    Text(ChiefAsks.emptyLine)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                } else if !canAnswer {
                    Text(ChiefAsks.openFirstLine)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.attention)
                        .fixedSize(horizontal: false, vertical: true)
                }
                ForEach(asks) { ask in
                    VStack(alignment: .leading, spacing: 6) {
                        Text(ask.who)
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.dim)
                        if !ask.about.isEmpty {
                            Text(ask.about)
                                .font(Theme.mono(11))
                                .foregroundStyle(Theme.muted)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        Text(ask.question)
                            .font(Theme.mono(12))
                            .foregroundStyle(Theme.text)
                            .fixedSize(horizontal: false, vertical: true)
                        ForEach(Array(ask.options.enumerated()), id: \.offset) { _, option in
                            Button { onOption(ask, option.label) } label: {
                                // Wrapped, never truncated: an option is read
                                // whole before it is pressed.
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(option.label).font(Theme.mono(11))
                                        .multilineTextAlignment(.leading)
                                        .fixedSize(horizontal: false, vertical: true)
                                    if !option.detail.isEmpty {
                                        Text(option.detail)
                                            .font(Theme.mono(10))
                                            .foregroundStyle(Theme.dim)
                                            .multilineTextAlignment(.leading)
                                            .fixedSize(horizontal: false, vertical: true)
                                    }
                                }
                                .frame(maxWidth: .infinity, alignment: .leading)
                            }
                            .buttonStyle(.bordered)
                            .disabled(!canAnswer)
                            .clickable()
                        }
                        HStack(spacing: 12) {
                            Button("Answer in chat") { onChat(ask) }
                            Button("Dismiss") { onDismiss(ask) }
                        }
                        .buttonStyle(.plain)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.dim)
                        .clickable()
                    }
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(Theme.hair.opacity(0.4))
                    .clipShape(RoundedRectangle(cornerRadius: 6))
                }
            }
            .padding(12)
            // Fill the pane: without this the scroll view shrinks to its
            // text and the pane centres a narrow dark strip.
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
    }
}
