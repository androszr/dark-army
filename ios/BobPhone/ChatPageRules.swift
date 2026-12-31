import Foundation

/// The words and small decisions of the chat screens: the header's state,
/// the empty chat, the working sign, what stands in the field's place and
/// when a report offers Merge. Foundation only, so the host suite runs it
/// under `swiftc` (`host/tests/test_phone_message_field.py`).
enum ChatPageRules {
    /// Whether a typed message's record is drawn on this page: the session
    /// it went to, or, for unsent words, the page that session served (the
    /// Chief restarts and a lead's tab closes under them). A closed lead
    /// tab's words go to the main lead's page.
    static func showsMessage(sentTo: String, session: String, holdsWords: Bool,
                             home: String?, page: String, pages: [String]) -> Bool {
        if !session.isEmpty, sentTo == session { return true }
        guard holdsWords, let home else { return false }
        if pages.contains(home) { return home == page }
        return !ChatDrafts.ownPages.contains(home) && page == ChatDrafts.leadKey("")
    }

    /// A chat's state line while the Mac is silent: "Last heard 12 min ago".
    /// `age` is `PillRule.ageWords`, the pages' own wording of the same time.
    static func lastHeard(_ age: String) -> String {
        age.hasPrefix("As of ") ? "Last heard " + age.dropFirst("As of ".count) : age
    }

    /// The bar's second line. `silent` is the Mac's silence in words, `""`
    /// while it answers; `working` is how long he has worked, nil where
    /// nothing says.
    static func stateWords(status: String, waiting: Bool, silent: String,
                           working: Double?) -> String {
        if !silent.isEmpty { return silent }
        switch status {
        case "ready": return waiting ? "Waiting for you" : "Ready"
        case "thinking":
            if waiting { return "Waiting for you" }
            guard let working else { return "Working" }
            return "Working \u{00B7} \(clock(working))"
        case "compacting": return waiting ? "Waiting for you" : "Compacting"
        case "starting": return "Starting"
        case "off": return "Off"
        case "ended": return "Ended"
        default: return "Older Mac"
        }
    }

    /// `1:12` for seventy-two seconds, `1:02:03` past an hour.
    static func clock(_ seconds: Double) -> String {
        let all = max(0, Int(seconds))
        let (h, m, s) = (all / 3600, all / 60 % 60, all % 60)
        return h > 0 ? String(format: "%d:%02d:%02d", h, m, s) : String(format: "%d:%02d", m, s)
    }

    /// The Mac's words while a session has written nothing yet
    /// (`conversation.NO_TRANSCRIPT_REASON`): a new chat, not a failed one.
    static let notWrittenYet = "Dark Army has not found this session's transcript yet"

    /// Why the chat could not be shown, nil while it is loading, empty or new.
    static func loadFailure(reason: String, settled: Bool, unreachable: Bool) -> String? {
        if !reason.isEmpty { return reason == notWrittenYet ? nil : reason }
        return !settled && unreachable ? "Can't reach the Mac" : nil
    }

    static func working(_ seconds: Double?, helpers: Int) -> String {
        var parts = ["Working"]
        if let seconds { parts.append(clock(seconds)) }
        if helpers > 0 { parts.append(helpers == 1 ? "1 helper" : "\(helpers) helpers") }
        return parts.joined(separator: " \u{00B7} ")
    }

    static func greeting(hour: Int) -> String {
        switch hour {
        case 5..<12: return "Good morning"
        case 12..<18: return "Good afternoon"
        default: return "Good evening"
        }
    }

    /// One line made only from what the phone holds.
    static func emptyLine(questions: Int, needs: Int) -> String {
        if questions > 0 {
            return questions == 1 ? "1 question waits for you." : "\(questions) questions wait for you."
        }
        if needs > 0 {
            return needs == 1 ? "1 thing needs you." : "\(needs) things need you."
        }
        return "Nothing waits for you."
    }

    /// Whom the field and the ask belong to. The Chief Agent's screen has
    /// nobody until he has a tab: never the main lead.
    static func activeSession(chief: Bool, chiefTab: String?, extra: String?,
                              main: String) -> String {
        chief ? (chiefTab ?? "") : (extra ?? main)
    }

    /// The strip's jump at the largest text sizes: the arrow and the number.
    static func shortJump(_ label: String) -> String {
        let number = label.filter(\.isNumber)
        return number.isEmpty ? "\u{2193}" : "\u{2193} \(number)"
    }

    static func otherNeeds(_ count: Int) -> String {
        count == 1 ? "1 other thing needs you" : "\(count) other things need you"
    }

    /// What stands where the field stands.
    enum Ask: Equatable {
        case none
        /// One pick-one question, drawn with its own buttons.
        case single
        /// Several parts or several choices: the answer box draws them.
        case several
        case permission
    }

    /// A permission first: the agent is blocked on it. `dismissed` is the
    /// question the person chose to answer in their own words.
    static func ask(permission: Bool, questions: Int, multiSelect: Bool, options: Int,
                    id: String, dismissed: String) -> Ask {
        if permission { return .permission }
        guard questions > 0 else { return .none }
        if !id.isEmpty, id == dismissed { return .none }
        if questions > 1 || multiSelect { return .several }
        return options > 0 ? .single : .none
    }

    /// Whether the Chief Agent's Queue | Chat switch stands: not at full
    /// height, nor with the message field's caret at the largest text sizes.
    static func showsSwitch(fullHeight: Bool, typing: Bool, largestText: Bool) -> Bool {
        !fullHeight && !(typing && largestText)
    }

    /// The line over the queue while the Chief Agent himself waits for the
    /// person, `""` while he does not. A permission first.
    static func hisLine(permission: Bool, questions: Int) -> String {
        if permission { return "The Chief Agent needs your permission" }
        return questions > 0 ? "The Chief Agent asks you something" : ""
    }

    /// What a talk link does with what stands in the field's place.
    enum TalkArrival: Equatable {
        case listen
        /// One question: the field comes back, and the words answer it.
        case bringFieldBack
        case refuse(String)
    }

    static let notListening = "Not listening: "

    static func talkArrival(over ask: Ask) -> TalkArrival {
        switch ask {
        case .none: return .listen
        case .single: return .bringFieldBack
        case .several:
            return .refuse(notListening + "he asked more than one thing. Answer that first, then talk.")
        case .permission:
            return .refuse(notListening + "he is waiting for a permission. Answer that first, then talk.")
        }
    }

    /// Merge is offered when the report names exactly one board card and the
    /// Mac offers it for that card.
    static func mergeCard(named: [String], offered: Set<String>) -> String? {
        let ids = Array(Set(named.filter { !$0.isEmpty }))
        guard ids.count == 1, offered.contains(ids[0]) else { return nil }
        return ids[0]
    }
}
