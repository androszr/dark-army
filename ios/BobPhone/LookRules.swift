import Foundation

// The new look's pure rules (`docs/phone-contract.md`, *The new look's shared
// parts*): when a bar is solid, how long a press can be taken back and how
// many seconds are left. Foundation only.

enum LookRules {
    /// A press that would expire this soon is sent at once: five seconds of
    /// Undo would eat the answer it was meant to protect.
    static let tooLateForUndo: TimeInterval = 10

    /// Solid instead of glass: the system has no glass, the person asked for
    /// less transparency or more contrast, Classic look is on, or the page's
    /// own *Solid bars* switch is.
    static func solid(systemHasGlass: Bool, reduceTransparency: Bool,
                      moreContrast: Bool, classic: Bool, forced: Bool = false) -> Bool {
        !systemHasGlass || reduceTransparency || moreContrast || classic || forced
    }

    /// How long a press waits with Undo before it is sent; zero sends now.
    static func undoWait(expiresIn: TimeInterval?, seconds: TimeInterval) -> TimeInterval {
        if let expiresIn, expiresIn <= tooLateForUndo { return 0 }
        return seconds
    }

    /// Whole seconds still left to undo, from `seconds` down to zero.
    static func undoLeft(since: Date, now: Date, seconds: TimeInterval) -> Int {
        let left = seconds - max(0, now.timeIntervalSince(since))
        return max(0, Int(left.rounded(.up)))
    }
}
