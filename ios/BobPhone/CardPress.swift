import Foundation

/// A card press held for five seconds with Undo. Face ID is asked **before**
/// the hold when the phone is away, so nothing is asked five seconds late or
/// while the app is leaving. The held closure carries only its fields and the
/// client, never a view, so it outlives the card screen; every guard on the
/// Mac runs again when it arrives.
@MainActor
enum CardPress {
    static var presses = LookPresses.shared
    static var isAway: (PhoneClient) -> Bool = { $0.knowsItIsAway }
    static var authorise: () async -> Bool = { await RemoteAuth.shared.authorize() }

    static func id(_ verb: CardVerb, card: String) -> String {
        "card:\(card):\(verb.rawValue)"
    }

    /// False when Face ID was declined: nothing is held.
    @discardableResult
    static func hold(_ verb: CardVerb, card: String, title: String, client: PhoneClient,
                     send: @escaping @MainActor () -> Void) async -> Bool {
        if isAway(client) {
            guard await authorise() else { return false }
        }
        let held = CardVerbWords.held(verb)
        presses.press(id: id(verb, card: card),
                      words: title.isEmpty ? held : "\(held): \(title)", send: send)
        return true
    }

    /// The held press of this card, if it is the one on screen.
    static func held(card: String) -> LookPresses.Press? {
        guard let press = presses.current,
              press.id.hasPrefix("card:\(card):") else { return nil }
        return press
    }

    static func verb(of press: LookPresses.Press) -> CardVerb? {
        press.id.split(separator: ":").last.flatMap { CardVerb(rawValue: String($0)) }
    }

    /// This card's held press goes now.
    static func flush(card: String) {
        guard held(card: card) != nil else { return }
        presses.flush()
    }

    static func undo(card: String) {
        guard held(card: card) != nil else { return }
        presses.undo()
    }
}
