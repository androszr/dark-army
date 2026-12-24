import Foundation

// The priority slider's words. Foundation only.

enum HowSoonRule {
    static let none = "No opinion"
    static let step = 5

    /// The number a typed or stored priority means, nil for "no opinion" or
    /// text that is not a whole number from 0 to 100.
    static func value(_ text: String) -> Int? {
        let trimmed = text.trimmingCharacters(in: .whitespaces)
        guard !trimmed.isEmpty,
              trimmed.allSatisfy({ $0.isASCII && $0.isNumber }),
              let number = Int(trimmed), number <= 100 else { return nil }
        return number
    }

    static func words(_ text: String) -> String {
        guard let number = value(text) else { return none }
        switch number {
        case ..<40: return "Later"
        case ..<70: return "Soon"
        case ..<90: return "Next"
        default: return "Now"
        }
    }

    /// The words beside the number: "Soon, 55".
    static func shown(_ text: String) -> String {
        guard let number = value(text) else { return none }
        return "\(words(text)), \(number)"
    }

    /// The text a slider position writes. The slider moves in steps, so it
    /// reports 57 as 55: a position on the held number's own step is nobody's
    /// move, and the number is never rewritten.
    static func text(at position: Double, current: String) -> String {
        let moved = snapped(position)
        if let held = value(current), snapped(Double(held)) == moved { return current }
        return String(moved)
    }

    private static func snapped(_ position: Double) -> Int {
        min(100, max(0, Int((position / Double(step)).rounded()) * step))
    }
}
