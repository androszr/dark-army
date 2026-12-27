import Foundation

// Settings' words and lines (`docs/phone-contract.md`, *Settings*). Foundation
// only, so the host suite runs it under `swiftc`. A time is handed in as words
// (`AwaySpan.until`), a count as a number: nothing here is worked out twice.

enum SettingsRules {

    // MARK: - where the old page went

    /// Every part of the page Settings replaced.
    enum OldPart: String, CaseIterable {
        case thisPhone, pairedMac, away, connection, linkTiming, queue
        case botAccess, prepare, widget, security, about, forget
    }

    /// The pages of today's Settings. `steps` counts presses from Settings.
    enum Place: String, CaseIterable {
        case connectionDetails, unsentSheet, botAccess, key, widget
        case accessLog, about, lastRow

        var steps: Int {
            switch self {
            case .lastRow: return 0
            case .connectionDetails, .botAccess, .accessLog, .about: return 1
            case .unsentSheet, .key, .widget: return 2
            }
        }
    }

    static func place(of part: OldPart) -> Place {
        switch part {
        case .thisPhone, .pairedMac, .away, .connection, .linkTiming:
            return .connectionDetails
        case .queue: return .unsentSheet
        case .botAccess: return .botAccess
        case .prepare: return .key
        case .widget: return .widget
        case .security: return .accessLog
        case .about: return .about
        case .forget: return .lastRow
        }
    }

    // MARK: - the first card

    struct Card: Equatable {
        var title = ""
        var detail = ""
        var warning = false
    }

    static let oldKeyLine = "Pair again: an older app sent this phone's key in the clear"

    static func unsentLine(_ count: Int) -> String {
        count == 1 ? "1 press not sent" : "\(count) presses not sent"
    }

    /// The row to the list itself, which can hold rows that are not unsent.
    static func pressesLine(unsent: Int) -> String {
        unsent > 0 ? unsentLine(unsent) : "Presses on this phone"
    }

    /// The most serious fact only, in this order: the old key, presses not
    /// sent, the away window. Not answering is the title's to say, once.
    static func connectionCard(silent: Bool, unpaired: Bool, oldKey: Bool, unsent: Int,
                               leaseExpiresAt: Double, now: Double,
                               until: String) -> Card {
        let title = unpaired ? "Not paired"
            : silent ? "Your Mac is not answering" : "Connected to your Mac"
        var card = Card(title: title, warning: silent || unpaired)
        if oldKey {
            card.detail = oldKeyLine
            card.warning = true
        } else if unsent > 0 {
            card.detail = unsentLine(unsent)
            card.warning = true
        } else if leaseExpiresAt > now {
            card.detail = "Away access until \(until)"
        } else if leaseExpiresAt > 0 {
            card.detail = "Away access has ended"
        } else if !card.warning {
            card.detail = "Address and connection facts"
        }
        return card
    }

    // MARK: - the rows

    /// The iPhone's own answer about notifications.
    enum Notices: Equatable { case unknown, notAsked, on, off }

    static func noticesTitle(_ notices: Notices) -> String {
        notices == .notAsked ? "Turn on notifications" : "Notifications"
    }

    static func noticesLine(_ notices: Notices) -> String {
        switch notices {
        case .unknown: return "What the iPhone lets through"
        case .notAsked: return "The iPhone asks you next"
        case .on: return "On"
        case .off: return "Off in the iPhone's settings"
        }
    }

    static let lookLine = "Solid bars, text size"
    static let faceLine = "Every time you open the app"
    static let advancedLine = "Key, widget"
    static let aboutLine = "Version, design system, New look"

    /// `known` is whether the Mac's picture has said anything yet.
    static func accessLine(known: Bool, open: Int) -> String {
        guard known else { return "Attempts your Mac refused" }
        if open <= 0 { return "No open alerts" }
        return alertsLine(open)
    }

    static func alertsLine(_ open: Int) -> String {
        open == 1 ? "1 alert to look at" : "\(open) alerts to look at"
    }

    // MARK: - the bot

    /// One side of the bot's access as the Mac publishes it.
    struct Side: Equatable {
        var mode = ""
        var until: Double = 0

        /// On as the Mac publishes it. The phone's clock never decides this:
        /// only the Mac says a grant has ended.
        var isOn: Bool { ["1h", "6h", "24h", "forever"].contains(mode) }
    }

    /// "Off", "Reading until 14:30", "Reading with no end, writing until 14:30",
    /// and "Reading ending" once a timer has run out here and not yet there.
    static func botLine(read: Side, write: Side, now: Double,
                        until: (Double) -> String) -> String {
        func part(_ name: String, _ side: Side) -> String? {
            guard side.isOn else { return nil }
            if side.mode == "forever" { return "\(name) with no end" }
            return side.until > now ? "\(name) until \(until(side.until))"
                                    : "\(name) ending"
        }
        let parts = [part("reading", read), part("writing", write)].compactMap { $0 }
        guard !parts.isEmpty else { return "Off" }
        let line = parts.joined(separator: ", ")
        return line.prefix(1).uppercased() + line.dropFirst()
    }

    /// Which sides *Turn off now* posts, writing first.
    static func sidesToTurnOff(read: Side, write: Side) -> [String] {
        [("write", write), ("read", read)].filter { $0.1.isOn }.map(\.0)
    }

    // MARK: - forgetting the Mac

    static let forgetTitle = "Forget this Mac?"

    static func forgetDetail(unsent: Int) -> String {
        var line = "The phone forgets its key; pair again from the Mac's Devices menu."
        if unsent == 1 {
            line += " 1 press that was not sent is lost."
        } else if unsent > 1 {
            line += " \(unsent) presses that were not sent are lost."
        }
        return line
    }

    // MARK: - an alert

    static func alertScope(_ id: String) -> String { "alert:\(id)" }

    /// What one alert's card shows: the held press, then the sender's record,
    /// then the Mac's words about the last refused press.
    enum AlertStand: Equatable {
        case idle, held
        case underWay(String)
        case refused(String)
    }

    static func alertStand(held: Bool, mark: String?, words: String?) -> AlertStand {
        if held { return .held }
        if let mark {
            switch mark {
            case "QUEUED": return .underWay("Waiting to be sent")
            case "SENDING…": return .underWay("Sending…")
            case "NO ANSWER": return .underWay("Your Mac has not answered yet.")
            default: return .underWay("Sent. Waiting for your Mac.")
            }
        }
        if let words, !words.isEmpty { return .refused(words) }
        return .idle
    }

    // MARK: - drawn words

    /// A hyphen inside a word, made non-breaking where it is drawn, so
    /// "Wi-Fi" never splits at the largest text.
    static func unbroken(_ text: String) -> String {
        text.replacingOccurrences(of: "(?<=\\p{L})-(?=\\p{L})", with: "\u{2011}",
                                  options: .regularExpression)
    }

    // MARK: - refusals by day

    struct Day<Item> {
        let id: String
        let title: String
        var items: [Item]
    }

    /// Grouped by local day, in the order sent (newest first).
    static func days<Item>(_ items: [Item], at: (Item) -> Double, now: Double,
                           calendar: Calendar = .current) -> [Day<Item>] {
        var groups: [Day<Item>] = []
        var index: [String: Int] = [:]
        for item in items {
            let ts = at(item)
            let title = dayTitle(ts, now: now, calendar: calendar)
            if let found = index[title] {
                groups[found].items.append(item)
            } else {
                index[title] = groups.count
                groups.append(Day(id: title, title: title, items: [item]))
            }
        }
        return groups
    }

    private static let dayFormatter: DateFormatter = {
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_US_POSIX")
        return format
    }()

    static func dayTitle(_ ts: Double, now: Double, calendar: Calendar = .current) -> String {
        guard ts > 0 else { return "No date" }
        let day = Date(timeIntervalSince1970: ts)
        let today = Date(timeIntervalSince1970: now)
        if calendar.isDate(day, inSameDayAs: today) { return "Today" }
        if let before = calendar.date(byAdding: .day, value: -1, to: today),
           calendar.isDate(day, inSameDayAs: before) { return "Yesterday" }
        let format = dayFormatter
        format.timeZone = calendar.timeZone
        format.dateFormat = calendar.component(.year, from: day)
            == calendar.component(.year, from: today) ? "d MMMM" : "d MMMM yyyy"
        return format.string(from: day)
    }

    // MARK: - the key

    enum KeyOutcome: Equatable { case none, saved, failed }

    static let keySavedTitle = "The key is saved"
    static let keySavedDetail =
        "Kept in this phone's secure storage. It is never sent to the Mac."
    static let keyFailedLine = "The key could not be saved on this phone"

    /// What a press on Save leaves: a failed save keeps what was typed.
    static func afterSave(ok: Bool, typed: String) -> (draft: String, outcome: KeyOutcome) {
        ok ? ("", .saved) : (typed, .failed)
    }
}
