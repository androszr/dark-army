import AppKit

/// When the chat composer may take the caret by itself, and what Escape in it
/// means (13 Dec 2026, `docs/comm-composer.md`, *The caret is asked for*).
///
/// A composer that grabbed the caret on every mount cancelled a running
/// agent's turn when the person opened its chat and pressed Escape to leave
/// (Escape in a focused composer with a running turn and an empty field is
/// Stop), stole the caret from the reply strip and the board search, switched
/// the j/k keys off through `keys.editing`, and fired on remounts nobody
/// asked for and while the panel was hidden. So: the caret is taken only
/// after a person's gesture, only with the panel key and no other field
/// holding a caret, and Escape stops a turn only in a field the person has
/// typed or clicked in.
enum CommFocusRules {
    /// How long after a gesture a mount still counts as its result.
    static let gestureWindow: TimeInterval = 2
    /// How long a gesture that mounted a composer which could not ask yet
    /// (the session was starting) may still hand it the caret.
    static let retryWindow: TimeInterval = 8

    /// The panel's window identifier (`main.swift`).
    static let panelIdentifier = "bob-panel"

    /// True when a gesture at `armedAt` is still the reason for a mount at
    /// `now`, within `window`.
    static func gestureIsFresh(armedAt: Date?, now: Date,
                               window: TimeInterval = gestureWindow) -> Bool {
        guard let armedAt else { return false }
        let age = now.timeIntervalSince(armedAt)
        return age >= 0 && age <= window
    }

    /// May the composer take the caret on its own?
    static func mayAutoFocus(armedAt: Date?, now: Date, panelIsKey: Bool,
                             otherFieldHasCaret: Bool,
                             window: TimeInterval = gestureWindow) -> Bool {
        panelIsKey && !otherFieldHasCaret
            && gestureIsFresh(armedAt: armedAt, now: now, window: window)
    }

    enum Escape: Equatable {
        /// Send Stop: a running turn, an empty field, a person in it.
        case stop
        /// The caret was never the person's: give it up and let the ladder go on.
        case blur
        /// The ladder's own first rung.
        case pass
    }

    /// What Escape does in the field with no popover open.
    static func escape(stopShown: Bool, engaged: Bool) -> Escape {
        if !engaged { return .blur }
        return stopShown ? .stop : .pass
    }
}

/// The last gesture that asked for a chat: opening Mission Control from the
/// rail, switching its tabs, flipping a chat on. Held, never observed.
@MainActor
enum CommFocusGesture {
    private(set) static var armedAt: Date?

    static func arm(_ now: Date = Date()) { armedAt = now }

    static func mayAutoFocus(now: Date = Date(),
                             window: TimeInterval = CommFocusRules.gestureWindow) -> Bool {
        CommFocusRules.mayAutoFocus(armedAt: armedAt, now: now,
                                    panelIsKey: panelIsKey(),
                                    otherFieldHasCaret: otherFieldHasCaret(),
                                    window: window)
    }

    /// The panel is the key window of an active app.
    static func panelIsKey() -> Bool {
        guard NSApp.isActive, let key = NSApp.keyWindow, key.isVisible,
              key.attachedSheet == nil else { return false }
        return key.identifier?.rawValue == CommFocusRules.panelIdentifier
    }

    /// Some text view other than a chat composer holds the caret.
    static func otherFieldHasCaret() -> Bool {
        guard let key = NSApp.keyWindow, DictationFocus.isEditing(key) else { return false }
        return !(key.firstResponder is CyberNSTextView)
    }
}

/// Whether the person has typed or clicked in the composer during this
/// mount. A reference, so setting it redraws nothing.
final class CommEngagement {
    var engaged = false
}
