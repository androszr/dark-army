import Foundation

// What the one message field offers (`docs/comm-composer.md`, *One message
// field*): its button, the words in it, its phrases, the briefcase's rows and
// how many lines it shows. Foundation only; no view decides any of it.

/// How a message leaves the field for one conversation.
enum MessageRoute: Equatable {
    /// Typed into the terminal Dark Army hosts.
    case terminal
    /// Handed to a stopped agent by the way the daemon names (`reply_via`).
    case reply(via: String)
    /// Not yet: words can be written and kept, Send waits, and why.
    case later(reason: String)
    /// Never from here: the field is read only, and why.
    case none(reason: String)

    var sends: Bool {
        switch self {
        case .terminal, .reply: return true
        case .later, .none: return false
        }
    }

    var writes: Bool {
        if case .none = self { return false }
        return true
    }

    static let elsewhere = "This agent runs in another app — write to it there"
    static let ended = "This agent has ended"
    static let tabGone = "This agent's tab is gone, so there is nowhere to write to it"
    static let working = "Working — you can write to it when it stops"
    static let questionFirst = "Answer the question above first"

    /// An agent's route. `replyReaches` is whether a reply can answer what
    /// stands open; `note` is the daemon's own sentence about answering here.
    static func of(terminal: Bool, channel: Bool, replyVia: String, stopped: Bool,
                   asking: Bool, replyReaches: Bool, gone: Bool,
                   note: String) -> MessageRoute {
        if terminal { return .terminal }
        if gone { return .none(reason: ended) }
        if channel {
            if asking, !replyReaches { return .later(reason: questionFirst) }
            return stopped ? .reply(via: replyVia) : .later(reason: working)
        }
        if asking { return .later(reason: note.isEmpty ? questionFirst : note) }
        return .none(reason: note.isEmpty ? elsewhere : note)
    }

    /// What Send does, for its help.
    var help: String {
        switch self {
        case .terminal: return "Typed into this agent's terminal"
        case .reply(let via) where via == "codex":
            return "Sent directly to this Codex session"
        case .reply(let via) where via == "typed":
            return "Typed onto this session's own input line"
        case .reply: return "Sent through Dark Army's channel"
        case .later(let reason), .none(let reason): return reason
        }
    }
}

enum MessageFieldDesk {
    /// Whose conversation the field stands under; `rawValue` is the
    /// analytics `surface`.
    enum Chat: String { case chief, lead, agent }

    // MARK: the button

    enum Button: Equatable {
        /// An empty field: the microphone alone.
        case none
        case send
        /// Drawn, and it cannot be pressed.
        case waits
        case stop
    }

    static func button(words: Bool, over: Bool, working: Bool,
                       route: MessageRoute) -> Button {
        if words { return route.sends && !over ? .send : .waits }
        return working && route == .terminal ? .stop : .none
    }

    // MARK: the words in it

    /// A name without its provider: "Vex · Claude" is written to as Vex.
    static func short(_ name: String) -> String {
        name.components(separatedBy: " · ").first ?? name
    }

    static let notConnected = "Not connected — a message now will be refused"

    static func words(chat: Chat, name: String, route: MessageRoute, linkDown: Bool,
                      ownWords: Bool) -> String {
        switch route {
        case .later(let reason), .none(let reason): return reason
        case .terminal, .reply: break
        }
        if linkDown { return notConnected }
        if ownWords { return CommChat.ownWordsPlaceholder }
        return "Message \(chat == .chief ? "the Chief" : short(name)), or / for phrases"
    }

    /// The line under a message that is too long.
    static func overLine(length: Int) -> String {
        "\(max(0, length - CommRules.maxChars)) characters over. "
            + "Attach it as a file from the briefcase instead."
    }

    /// The count beside the button: the plain number once the words need more
    /// lines than the field shows, "1,840 / 2,000" from 80 %.
    static func count(length: Int, scrolls: Bool) -> String {
        let near = CommRules.counter(length: length)
        return near.isEmpty && scrolls ? "\(length)" : near
    }

    // MARK: how high

    static let linesInColumn = 12
    static let linesElsewhere = 14
    static let fewestLines = 3
    /// The large field's share of the pane.
    static let largeShare = 0.6

    /// How many lines before the words scroll inside: fewer in a short pane,
    /// where the open question may take its share and two lines of the chat
    /// stay in view.
    static func lines(column: Bool, pane: Double, line: Double, asking: Bool) -> Int {
        let most = column ? linesInColumn : linesElsewhere
        guard pane > 0, line > 0 else { return most }
        let question = asking ? pane * CommChat.askDockMaxFraction : 0
        // The top line, two lines of the chat, and the field's own edges.
        let free = pane - question - 40 - 2 * line - 60
        return min(most, max(fewestLines, Int(free / line)))
    }

    // MARK: phrases

    struct Phrase: Equatable {
        var key: String
        var label: String
        var line: String
        /// What it does, beside its name.
        var about: String
        /// It is put in the field to finish instead of being sent.
        var fills = false
    }

    static let fillKey = "fix"

    static func phrases(chat: Chat) -> [Phrase] {
        if chat == .chief {
            return CommRules.chiefChips.map {
                Phrase(key: $0.key, label: $0.label, line: $0.question,
                       about: about[$0.key] ?? $0.question, fills: $0.key == fillKey)
            }
        }
        return CommRules.menuLines(mission: chat == .lead).map {
            let key = $0.label.lowercased().replacingOccurrences(of: " ", with: "_")
            return Phrase(key: key, label: $0.label, line: $0.question,
                          about: about[key] ?? $0.question)
        }
    }

    private static let about = [
        "status": "What is moving and what waits",
        "go": "Take the step he recommends",
        "fix": "Puts the words in the field to finish",
        "leads": "Whether a lead is stuck or idle",
        "lineup": "Which agent works on what",
        "needs_me": "Only the things waiting on you",
        "continue": "Carry on from where it stopped",
    ]

    /// The phrases for the "/" word under the caret, offered only while that
    /// word is everything in the field, so none throws other words away.
    static func phrases(in draft: String, caret: Int, chat: Chat) -> [Phrase] {
        guard let query = CommRules.phraseQuery(in: draft),
              caret == (draft as NSString).length else { return [] }
        let wanted = query.lowercased()
        return phrases(chat: chat).filter { phrase in
            wanted.isEmpty || phrase.label.lowercased().split(separator: " ")
                .contains { $0.hasPrefix(wanted) }
        }
    }

    /// The one phrase on show above the Chief's field.
    static func showsStatus(chat: Chat, empty: Bool, asking: Bool, route: MessageRoute) -> Bool {
        chat == .chief && empty && !asking && route.sends
    }

    /// The agent's named answers above an empty field, where the question
    /// itself draws none.
    static func answers(_ options: [String], empty: Bool, asking: Bool, stopped: Bool,
                        route: MessageRoute) -> [String] {
        guard empty, !asking, stopped, route.sends else { return [] }
        return Array(options.filter { !$0.isEmpty }.prefix(3))
    }

    // MARK: the briefcase

    /// An unsent message in another conversation.
    struct Draft: Equatable {
        var session: String
        var text: String
        /// Who it is for; empty when that agent is gone, and picking it moves
        /// the words here.
        var who: String
    }

    enum Row: Equatable {
        case file, picture
        case paste(on: Bool)
        case divider
        case heading(String)
        case draft(Draft)

        var title: String {
            switch self {
            case .file: return "Attach a file…"
            case .picture: return "Add a picture…"
            case .paste: return "Paste screenshot"
            case .divider: return ""
            case .heading(let words): return words
            case .draft(let draft):
                return "“\(MessageFieldDesk.opening(draft.text))” — "
                    + (draft.who.isEmpty ? "an agent that is gone" : draft.who)
            }
        }
    }

    static let mostDrafts = 5

    static func briefcase(canPaste: Bool, drafts: [Draft]) -> [Row] {
        let rows: [Row] = [.file, .picture, .paste(on: canPaste)]
        guard !drafts.isEmpty else { return rows }
        return rows + [.divider, .heading("Drafts")] + drafts.prefix(mostDrafts).map(Row.draft)
    }

    /// A draft's first words, on one line.
    static func opening(_ text: String, most: Int = 32) -> String {
        let line = CommRules.line(from: text)
        return line.count > most
            ? line.prefix(most).trimmingCharacters(in: .whitespaces) + "…" : line
    }
}
