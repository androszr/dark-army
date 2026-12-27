import Foundation

/// The terminal tabs' rules on the Mac: the one close question, the menu, the
/// names a person gives a tab and the few sums the row needs. Foundation
/// only; nothing here ends anything.

/// What a press on a tab's × (or its menu, ⇧⌘W, ⌘W) asks before it acts.
enum TerminalCloseRule {
    struct Words: Equatable {
        var title: String
        var detail: String
        var verb: String
    }

    enum Ask: Equatable {
        /// Close the terminal (`close_terminal`, the existing close).
        case close(Words)
        /// Stop the session (`stop_session`): a working one, or one asking.
        case stop(Words)
        /// Neither can be done; the words say why.
        case refuse(String)
        /// It has ended and no card waits for it: closed without a question.
        case now
    }

    static let keep = "Keep it"
    static let cannot = "Dark Army cannot close this session's terminal "
        + "\u{2014} it was not started by Dark Army."

    static func gone(name: String) -> String {
        "\(name)'s session has already ended. Nothing was sent."
    }

    /// One rule for every way in. `permissionOpen` is the daemon's: an open
    /// tool-approval prompt on this session.
    /// `ended` is the terminal's own word that its session is over.
    static func ask(agent: Agent, card: BoardCard?, permissionOpen: Bool,
                    name: String, ended: Bool = false) -> Ask {
        if agent.canClose {
            if ended, card == nil { return .now }
            let detail: String
            if let card, card.column == "in_progress" {
                detail = card.isGoal
                    ? "The session ends. The goal stays in In progress. This cannot be undone."
                    : "The session ends. Its card is finished with it, or goes back to Backlog "
                        + "if nothing was built. This cannot be undone."
            } else if card != nil {
                detail = "The session ends. Its card stays where it is. This cannot be undone."
            } else {
                detail = "The session ends. This cannot be undone."
            }
            return .close(Words(title: "Close \(name)'s terminal?", detail: detail,
                                verb: "Close terminal"))
        }
        if agent.canStop {
            return .stop(Words(
                title: permissionOpen ? "\(name) is waiting for your answer"
                                      : "\(name) is still working",
                detail: "Stopping ends the session where it is. Its card stays where it is "
                    + "and can be started again.",
                verb: "Stop \(name)"))
        }
        return .refuse(cannot)
    }
}

/// A tab's right-click menu: one list that the menu, VoiceOver and the tests
/// read.
enum TerminalTabMenu {
    enum Action: Equatable {
        case openAgent, openCard, rename, resetName, newWindow, chat, terminal, close
    }

    /// A nil action is a dividing line.
    struct Item: Equatable {
        var action: Action?
        var title: String
    }

    static let line = Item(action: nil, title: "")
    static let closeTitle = "Close terminal\u{2026}"
    private static let rename = Item(action: .rename, title: "Rename\u{2026}")
    private static let reset = Item(action: .resetName, title: "Reset name")

    static func items(hasCard: Bool, renamed: Bool) -> [Item] {
        var out = [Item(action: .openAgent, title: "Open agent")]
        if hasCard { out.append(Item(action: .openCard, title: "Open card")) }
        out.append(rename)
        if renamed { out.append(reset) }
        return out + [line, Item(action: .newWindow, title: "Move to a new window"),
                      line, Item(action: .close, title: closeTitle)]
    }

    /// Lead Agents' tabs. `closable` is an extra tab: main and the Chief
    /// Agent's never close.
    static func leadItems(renamed: Bool, closable: Bool) -> [Item] {
        var out = [rename]
        if renamed { out.append(reset) }
        out += [line, Item(action: .chat, title: "Chat"),
                Item(action: .terminal, title: "Terminal")]
        if closable { out += [line, Item(action: .close, title: closeTitle)] }
        return out
    }
}

/// What a tab says.
enum TerminalTabWords {
    /// The tab's words: the person's own name, else nickname and card title.
    static func label(custom: String, nickname: String, title: String) -> String {
        if !custom.isEmpty { return custom }
        if nickname.isEmpty || nickname == title { return title }
        return "\(nickname) \u{00B7} \(title)"
    }

    /// The short name a question or a refusal uses.
    static func who(custom: String, nickname: String, title: String) -> String {
        if !custom.isEmpty { return custom }
        return nickname.isEmpty ? title : nickname
    }

    static func more(_ count: Int) -> String { "\(count) more" }
}

/// The names a person gave terminal tabs, kept on this Mac
/// (`terminal_tab_names` in `panel-position.json`), keyed by session id.
enum TerminalTabNames {
    static let maxLength = 40

    /// One line, trimmed, at most `maxLength`. Empty means the default.
    static func cleaned(_ typed: String) -> String {
        let one = typed.components(separatedBy: .newlines).joined(separator: " ")
        let trimmed = one.trimmingCharacters(in: .whitespacesAndNewlines)
        return String(trimmed.prefix(maxLength))
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// The name to keep for what was typed: none when it is the default, so
    /// a field left untouched never hides the card's title.
    static func chosen(_ typed: String, default name: String) -> String {
        let one = cleaned(typed)
        return one == cleaned(name) ? "" : one
    }

    /// A missing or wrong value reads as empty; a wrong entry is dropped.
    static func decode(_ raw: Any?) -> [String: String] {
        guard let raw = raw as? [String: Any] else { return [:] }
        return raw.compactMapValues { $0 as? String }
    }

    /// Drop ids no longer listed, except while the picture is old or none
    /// has come.
    static func pruned(_ names: [String: String], listed: Set<String>,
                       pictureLive: Bool) -> [String: String] {
        pictureLive ? names.filter { listed.contains($0.key) } : names
    }
}

enum TerminalTabOrder {
    /// The tab to show when `id` leaves: the one to its right, else its left.
    static func neighbor(of id: String, old: [String], new: [String]) -> String? {
        guard let at = old.firstIndex(of: id) else { return new.first }
        let present = Set(new)
        return old[(at + 1)...].first { present.contains($0) }
            ?? old[..<at].last { present.contains($0) }
    }
}

/// Which tabs stand out of view on the right, behind "N more".
enum TerminalTabOverflow {
    static let width: Double = 196
    static let gap: Double = 3

    static func hidden(count: Int, viewport: Double, offset: Double) -> [Int] {
        guard viewport > 0 else { return [] }
        return (0..<max(count, 0)).filter {
            Double($0) * (width + gap) + width - offset > viewport + 0.5
        }
    }
}
