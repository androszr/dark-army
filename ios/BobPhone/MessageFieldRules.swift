import Foundation

/// What the one message field offers: its round button, its placeholder, the
/// plus menu's rows, how many lines it shows and what stands above it.
/// Foundation only, so the host suite runs it under `swiftc`
/// (`host/tests/test_phone_message_field.py`).
enum MessageFieldRules {
    // MARK: the round button

    enum Round: Equatable { case talk, send, stop, stopDictating }

    /// The round button: stop dictating while listening, Send as soon as
    /// there is something to send, Stop while he works and the field is
    /// empty, Talk when he is ready, and a dimmed Send where nothing can go.
    static func button(hasWords: Bool, hasPicture: Bool, status: String,
                       listening: Bool) -> Round {
        if listening { return .stopDictating }
        if hasWords || hasPicture { return .send }
        if status == "thinking" { return .stop }
        return status == "ready" ? .talk : .send
    }

    /// Whether a Send drawn now may be pressed.
    static func canSend(hasWords: Bool, hasPicture: Bool, status: String,
                        length: Int, uploading: Bool) -> Bool {
        (hasWords || hasPicture) && !uploading && length <= CommRules.maxChars
            && CommRules.canAsk(status: status)
    }

    /// The reason a filled field cannot be sent, drawn above it.
    static func blockedReason(length: Int, uploading: Bool) -> String? {
        if length > CommRules.maxChars { return CommRules.overCapLine(length: length) }
        if uploading { return "A picture is still going to your Mac." }
        return nil
    }

    // MARK: the words around it

    static func placeholder(name: String, chief: Bool, status: String,
                            questionOpen: Bool, macSilent: Bool) -> String {
        if macSilent { return "Will send when your Mac is back" }
        if questionOpen { return CommChat.ownWordsPlaceholder }
        if status == "starting" { return "Message \(name)" }
        if status == "off" || status == "ended" { return "\(name) is \(status)" }
        return chief ? "Message or hold to talk" : "Message \(name)"
    }

    /// Whether the empty field's hold-to-talk is on. Held on while a finger
    /// is in it, so the first words heard do not cancel the gesture.
    static func holdsToTalk(talks: Bool, focused: Bool, empty: Bool, pressing: Bool) -> Bool {
        talks && !focused && (empty || pressing)
    }

    static let unreadableLine = "That picture could not be read, so it was not attached."

    // MARK: the plus menu and "/"

    enum Row: Equatable {
        /// A quick phrase. `fills` puts it in the field instead of sending.
        case phrase(label: String, line: String, fills: Bool)
        case divider
        case addPhoto
        case takePicture
        case newCard
        case clearChat
    }

    /// The phrase the person finishes himself.
    static let fillKey = "fix"

    static func menu(chief: Bool, draftEmpty: Bool) -> [Row] {
        var rows: [Row] = []
        if chief {
            for chip in CommRules.chiefChips {
                let fills = chip.key == fillKey
                if fills, !draftEmpty { continue }
                rows.append(.phrase(label: fills ? chip.label + "\u{2026}" : chip.label,
                                    line: chip.question, fills: fills))
            }
        } else {
            rows = CommRules.menuLines(mission: true).map {
                .phrase(label: $0.label, line: $0.question, fills: false)
            }
        }
        rows += [.divider, .addPhoto, .takePicture, .newCard, .divider, .clearChat]
        return rows
    }

    /// An unchanged phrase sent from the field goes as a pressed line: it
    /// never answers his open question and is counted as a press.
    static func isPhrase(_ text: String) -> Bool {
        CommRules.chipLabel(for: text) != nil
    }

    // MARK: lines

    static let linesRoomy = 8
    static let linesShort = 4
    static let linesResting = 3
    /// Lines of chat that must stay beside eight lines of message.
    static let chatLines = 5

    /// How many lines the field may show. `available` is the height left
    /// above the keyboard for chat and field together, `extra` what the
    /// pictures and a refusal's reason take of it.
    static func lines(focused: Bool, hasDraft: Bool, accessibility: Bool, full: Bool,
                      available: Double, lineHeight: Double, extra: Double) -> Int {
        guard lineHeight > 0 else { return 1 }
        let room = max(0, available - extra)
        if full { return max(1, Int(room / lineHeight)) }
        if accessibility {
            let left = Int((room - 2 * lineHeight) / lineHeight)
            return max(2, left)
        }
        if !focused { return hasDraft ? linesResting : 1 }
        let eight = room - Double(linesRoomy) * lineHeight
        return eight >= Double(chatLines) * lineHeight ? linesRoomy : linesShort
    }

    // MARK: the count

    /// The count under the words: the plain number once they need more lines
    /// than the field shows, "n / 2,000" past 80 % of the cap.
    static func count(length: Int, lines: Int, shown: Int) -> String {
        let near = CommRules.counter(length: length)
        if !near.isEmpty { return near }
        return lines > shown ? "\(length)" : ""
    }
}
