import Foundation
import UserNotifications

/// Allow, Deny and Acknowledge on the banner itself.
///
/// The Mac's per-phone switch ("Answer from the lock screen", the Devices
/// menu) puts an `act` word and one or two opaque ids on the buzz — never
/// the ask's words — and names the category iOS draws the buttons for.
/// Each button is `.authenticationRequired`, so iOS asks for the unlock
/// before the action runs; the press then makes **one** write through
/// `PhoneClient.lockScreenWrite` — `permission_verdict` for Allow / Deny,
/// `dismiss` for Acknowledge, the verbs the app posts — and the Mac
/// re-checks the pairing, the lease and the verb as it does for any press.
/// A question buzz (`act: "question"`) carries **Reply** (a text field)
/// and, when the agent offered named choices, a `choices` count that draws
/// **Option 1..3**, beside which the typed field is called **Something
/// else…**: each is one `reply` write, the typed line or the
/// option's number, which the Mac resolves against the agent's current offer.
/// A picks buzz also carries **Open review**, a `.foreground` button that
/// writes nothing: it asks for the unlock and opens the app on Needs you,
/// where the run's entry is listed (`opens`), on every paired phone.
/// A buzz without the fields (the switch off, an older Mac) carries no
/// category and taps open the app exactly as before.
enum LockScreenActions {
    static let permissionCategory = "bob.permission"
    static let acknowledgeCategory = "bob.acknowledge"
    static let allow = "bob.allow"
    static let deny = "bob.deny"
    static let acknowledge = "bob.acknowledge.press"
    static let questionCategory = "bob.question"
    static let replyText = "bob.question.reply"
    static let optionPrefix = "bob.question.option."
    /// The longest line a banner reply writes: `BobDaemon.MAX_REPLY_CHARS`.
    static let replyMaxChars = 2000
    /// `relay_client.PUSH_CHOICES_MAX`.
    static let choicesMax = 3
    static let reviewCategory = "bob.review"
    static let openReview = "bob.review.open"

    struct Press: Equatable {
        let action: String
        let fields: [String: String]
    }

    static func register() {
        let allowAction = UNNotificationAction(
            identifier: allow, title: "Allow", options: [.authenticationRequired])
        let denyAction = UNNotificationAction(
            identifier: deny, title: "Deny",
            options: [.authenticationRequired, .destructive])
        let ackAction = UNNotificationAction(
            identifier: acknowledge, title: "Acknowledge",
            options: [.authenticationRequired])
        let permission = UNNotificationCategory(
            identifier: permissionCategory, actions: [allowAction, denyAction],
            intentIdentifiers: [], options: [])
        let ack = UNNotificationCategory(
            identifier: acknowledgeCategory, actions: [ackAction],
            intentIdentifiers: [], options: [])
        // A question the agent asked: type a reply or tap a numbered choice
        // (the words never ride the buzz; the Mac resolves the number against
        // the agent's current offer when the press lands), or acknowledge.
        func typed(_ title: String) -> UNTextInputNotificationAction {
            UNTextInputNotificationAction(
                identifier: replyText, title: title,
                options: [.authenticationRequired],
                textInputButtonTitle: "Send", textInputPlaceholder: "Reply")
        }
        let replyAction = typed("Reply")
        // Beside named choices the typed answer is the other one.
        let otherAction = typed("Something else…")
        var questions = [UNNotificationCategory(
            identifier: questionCategory, actions: [replyAction, ackAction],
            intentIdentifiers: [], options: [])]
        for count in 1...choicesMax {
            let options = (1...count).map {
                UNNotificationAction(identifier: optionPrefix + String($0),
                                     title: "Option \($0)",
                                     options: [.authenticationRequired])
            }
            questions.append(UNNotificationCategory(
                identifier: "\(questionCategory).c\(count)",
                actions: options + [otherAction, ackAction],
                intentIdentifiers: [], options: []))
        }
        let openAction = UNNotificationAction(
            identifier: openReview, title: "Open review",
            options: [.foreground, .authenticationRequired])
        let review = UNNotificationCategory(
            identifier: reviewCategory, actions: [openAction],
            intentIdentifiers: [], options: [])
        UNUserNotificationCenter.current().setNotificationCategories(Set([permission, ack, review] + questions))
    }

    /// The one write a button means, or nil for a tap on the banner body
    /// or a payload that does not carry what the button needs. Pure.
    /// `text` is what the person typed into a Reply button (empty for the
    /// others); it is passed in so this stays pure.
    static func press(actionIdentifier: String, userInfo: [AnyHashable: Any],
                      text: String = "") -> Press? {
        let act = userInfo["act"] as? String ?? ""
        let session = userInfo["session_id"] as? String ?? ""
        let request = userInfo["request_id"] as? String ?? ""
        guard idOK(session) else { return nil }
        switch actionIdentifier {
        case allow, deny:
            guard act == "permission", idOK(request) else { return nil }
            return Press(action: PhoneActions.permissionVerdict,
                         fields: ["request_id": request,
                                  "behavior": actionIdentifier == allow ? "allow" : "deny"])
        case acknowledge:
            guard act == "acknowledge" || act == "question" else { return nil }
            return Press(action: PhoneActions.dismiss, fields: ["session_id": session])
        case replyText:
            guard act == "question" else { return nil }
            let line = String(text.trimmingCharacters(in: .whitespacesAndNewlines)
                .prefix(replyMaxChars))
            guard !line.isEmpty else { return nil }
            return Press(action: PhoneActions.reply,
                         fields: ["session_id": session, "text": line])
        case _ where actionIdentifier.hasPrefix(optionPrefix):
            guard act == "question",
                  let n = Int(actionIdentifier.dropFirst(optionPrefix.count)),
                  let count = (userInfo["choices"] as? NSNumber)?.intValue,
                  (1...choicesMax).contains(count), (1...count).contains(n),
                  let offer = userInfo["offer"] as? String, idOK(offer)
            else { return nil }
            return Press(action: PhoneActions.reply,
                         fields: ["session_id": session, "option": String(n),
                                  "choices": String(count), "offer": offer])
        default:
            return nil
        }
    }

    /// The review run an **Open review** press names, or nil for anything
    /// else (the body tap, another button, an out-of-shape id). Pure.
    static func opens(actionIdentifier: String, userInfo: [AnyHashable: Any]) -> String? {
        guard actionIdentifier == openReview,
              userInfo["act"] as? String == "review",
              let run = userInfo["run_id"] as? String, idOK(run) else { return nil }
        return run
    }

    /// `relay_client.PUSH_ID_SHAPE`.
    static func idOK(_ id: String) -> Bool {
        guard !id.isEmpty, id.count <= 120 else { return false }
        return id.unicodeScalars.allSatisfy {
            ($0.value >= 48 && $0.value <= 57) || ($0.value >= 65 && $0.value <= 90)
                || ($0.value >= 97 && $0.value <= 122) || ".-_:".unicodeScalars.contains($0)
        }
    }

    /// True when the Mac took the write. A `reply` carries a one-time
    /// `command_token` minted here, so a walk that retries another host or
    /// the relay after a timeout the Mac had already answered is the same
    /// press to the Mac's receipt ledger, never a second line typed.
    @MainActor @discardableResult
    static func perform(_ press: Press) async -> Bool {
        let pairing = PairingStore()
        pairing.load()
        guard let record = pairing.record else { return false }
        let client = PhoneClient()
        client.onPromote = { host in pairing.promote(host: host) }
        client.onCounters = { token, send, recv in
            pairing.persistCounters(token: token, send: send, recv: recv)
        }
        client.storedCounters = { pairing.storedCounters() }
        client.onHomeCounters = { token, send, recv in
            pairing.persistHomeCounters(token: token, send: send, recv: recv)
        }
        client.storedHomeCounters = { pairing.storedHomeCounters() }
        var fields = press.fields
        if press.action == PhoneActions.reply, fields["command_token"] == nil {
            fields["command_token"] = UUID().uuidString
        }
        return await client.lockScreenWrite(record: record, action: press.action,
                                            fields: fields)
    }
}
