import CoreGraphics
import Foundation

/// What the strip's menu shows and what closes it
/// (`docs/panel-window-contract.md`, *The strip's menu*). No view, no clock
/// of its own.
enum StripMenuRules {
    static let width: CGFloat = 360
    /// Cards drawn before "Show all".
    static let cards = 3
    static let faces = 4
    /// How long "Loading…" stands before the menu says why it cannot read.
    static let loadSeconds: TimeInterval = 5
    /// *Stop everything…* waits this long for its second press: the menu bar
    /// app's `KILL_SWITCH_ARM_SECONDS`.
    static let armSeconds: TimeInterval = 10
    /// A press this soon after the first is the same double-click.
    static let armGuardSeconds: TimeInterval = 1

    static let silentTitle = "Dark Army is not answering"
    static let silentDetail = "It restarts itself within a minute."
    static let openWord = "Open in window"
    static let armedStop = "Click again to stop everything"

    static func pauseTitle(until: Double) -> String {
        until > 0 ? "Resume notifications" : "Pause notifications for an hour"
    }

    static func pauseNote(until: Double) -> String {
        until > 0 ? "until \(WindowLinkRule.stamp(Date(timeIntervalSince1970: until)))" : ""
    }

    enum Page: Equatable { case loading, failed, ready }

    /// `live`: the stream has brought its first picture since it was opened.
    /// Never "ready" on an older one, so the menu cannot say "All clear" from
    /// what it was told an hour ago.
    static func page(live: Bool, askedAt: Date, now: Date) -> Page {
        if live { return .ready }
        return now.timeIntervalSince(askedAt) >= loadSeconds ? .failed : .loading
    }

    /// The cards drawn, in the list's order: the first three, and every one
    /// with something to say (held, sending or refused), which is never cut.
    static func shown(_ asks: [Ask], speaks: (Ask) -> Bool) -> [Ask] {
        var room = cards - asks.filter(speaks).count
        return asks.filter { ask in
            if speaks(ask) { return true }
            room -= 1
            return room >= 0
        }
    }

    static func showAll(count: Int, shown: Int) -> String? {
        count > shown ? "Show all \(count)" : nil
    }

    /// The card that has the keyboard when the menu opens: the first question
    /// answered here. Never a permission: Return there would allow it.
    /// Named by its proof, so the question that replaces it is not it.
    static func keyboardCard(_ asks: [Ask]) -> String? {
        asks.first { $0.answerableHere && $0.shape == .pickOne }?.proof
    }

    /// "4 working · next done in 12 min".
    static func working(_ count: Int, nextFinish seconds: Int) -> String {
        guard count > 0 else { return "Nobody is working" }
        guard seconds > 0 else { return "\(count) working" }
        let minutes = max(1, Int((Double(seconds) / 60).rounded()))
        let time = minutes < 60 ? "\(minutes) min"
            : "\(Int((Double(minutes) / 60).rounded())) h"
        return "\(count) working · next done in \(time)"
    }

    /// A click that puts the menu away. One on the strip is not "elsewhere":
    /// its own press arrives a moment later, and would open what this closed.
    static func closes(click: CGPoint, frame: CGRect, anchor: CGRect?) -> Bool {
        !frame.contains(click) && !(anchor?.contains(click) ?? false)
    }

    enum Key: Equatable { case close, settings, quit, undo, other }

    /// The keys the menu takes itself; every other one is a card's.
    static func key(characters: String?, escape: Bool, command: Bool,
                    others: Bool) -> Key {
        if escape, !command, !others { return .close }
        guard command, !others else { return .other }
        switch characters?.lowercased() {
        case ",": return .settings
        case "q": return .quit
        case "z": return .undo
        default: return .other
        }
    }

    /// What the Undo notification says was pressed.
    static func heldTitle(who: String, words: String) -> String {
        let plain = AskRules.heldAnswer(label: "")
        let said = words.hasPrefix(plain) && !who.isEmpty
            ? "You answered \(who): " + words.dropFirst(plain.count) : words
        return said.count > heldCap ? said.prefix(heldCap - 1) + "…" : said
    }

    static let heldCap = 160
}
