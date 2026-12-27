import Foundation

/// History's own rules, Foundation only so the host test and
/// `HistoryRulesTests` run them without a view. Money arrives already worded
/// by the Mac's fold (`LedgerWeek`); nothing here adds a figure up.
enum HistoryRules {
    static let gone = "No longer on the board"
    static let notPriced = "not priced"
    static let notYet = "Name not on this phone yet"

    /// A card with no name is gone only when the whole finished column was
    /// read and it is not there.
    static func missingTitle(finishedKnown: Bool) -> String {
        finishedKnown ? gone : notYet
    }

    /// Whether the last whole read looked for this card. One that joined the
    /// week after that read is not known to be gone. `checked` is nil where
    /// nothing was looked up (a picture).
    static func lookedFor(_ id: String, known: Bool, checked: Set<String>?) -> Bool {
        known && (checked?.contains(id) ?? true)
    }

    // MARK: - The finished column, whole

    enum FinishedStep: Equatable {
        /// Ask again from this place.
        case fetch(Int)
        /// Every finished card has been read.
        case whole
        /// Cards were left out and there is no way on: not known.
        case short
    }

    static let finishedPageLimit = 40

    /// What follows one page of the `done` read.
    static func finishedStep(offset: Int, next: Int?, more: Bool,
                             pages: Int) -> FinishedStep {
        if let next {
            return next > offset && pages < finishedPageLimit ? .fetch(next) : .short
        }
        return more ? .short : .whole
    }

    /// The three times History can show, as the Mac's insights name them.
    static let week = "7d"

    static func rangeLabel(_ key: String) -> String {
        switch key {
        case "7d": return "Week"
        case "90d": return "3 months"
        default: return "Month"
        }
    }

    /// The time History opens on: Month, and Week alone where the Mac has no
    /// insights.
    static func opening(insights: Bool) -> String { insights ? "30d" : week }

    /// An answer for a time that is no longer chosen is dropped, never drawn
    /// under the wrong word.
    static func keeps(asked: String, chosen: String) -> Bool { asked == chosen }

    // MARK: - Names for ids

    struct Name: Equatable {
        var title: String
        var project: String
    }

    /// Titles by the exact id. A card that left the board has no entry and is
    /// never given a similar card's name.
    static func names(ids: [String],
                      cards: [(id: String, title: String, project: String)])
        -> [String: Name] {
        let wanted = Set(ids)
        var out: [String: Name] = [:]
        for card in cards where wanted.contains(card.id) && out[card.id] == nil {
            out[card.id] = Name(title: card.title.isEmpty ? "Untitled card" : card.title,
                                project: card.project)
        }
        return out
    }

    // MARK: - The week's sentence

    static func count(_ cards: Int) -> String {
        switch cards {
        case 0: return "No cards"
        case 1: return "1 card"
        default: return "\(cards) cards"
        }
    }

    /// "23 cards, $41 of work". `total` is the fold's own words; where nothing
    /// had a price it is never a $0.00.
    static func weekSentence(cards: Int, total: String, priced: Bool) -> String {
        if !priced {
            return cards == 0 ? "No cards this week" : "\(count(cards)), \(notPriced)"
        }
        return "\(count(cards)), \(total) of work"
    }

    /// "Thursday was the busiest day."; a tie names every day in it.
    static func busiestLine(_ days: [String]) -> String {
        switch days.count {
        case 0: return ""
        case 1: return "\(days[0]) was the busiest day."
        default:
            let head = days.dropLast().joined(separator: ", ")
            return "\(head) and \(days[days.count - 1]) were the busiest days."
        }
    }

    /// The days with the largest price; empty when no day had one.
    static func busiest(_ days: [(day: String, cost: Double, priced: Bool)]) -> [String] {
        let paid = days.filter { $0.priced && $0.cost > 0 }
        guard let top = paid.map(\.cost).max() else { return [] }
        return paid.filter { top - $0.cost < 0.005 }.map(\.day)
    }

    /// The day whose cards stand under the bars: the busiest (the latest of a
    /// tie), else the latest day with a card.
    static func shownDay(busiest: [String], cardDays: [String]) -> String? {
        busiest.last ?? cardDays.max()
    }

    /// "Thursday, 17 December" for a `yyyy-MM-dd` key; the key itself if it
    /// is not one.
    static func dayTitle(_ key: String, calendar: Calendar = .current,
                         locale: Locale = Locale(identifier: "en_GB")) -> String {
        format(key, "EEEE, d MMMM", calendar: calendar, locale: locale)
    }

    static func weekday(_ key: String, calendar: Calendar = .current,
                        locale: Locale = Locale(identifier: "en_GB")) -> String {
        format(key, "EEEE", calendar: calendar, locale: locale)
    }

    private static func format(_ key: String, _ pattern: String,
                               calendar: Calendar, locale: Locale) -> String {
        let parts = key.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3,
              let date = calendar.date(from: DateComponents(
                year: parts[0], month: parts[1], day: parts[2], hour: 12))
        else { return key }
        let formatter = DateFormatter()
        formatter.calendar = calendar
        formatter.timeZone = calendar.timeZone
        formatter.locale = locale
        formatter.dateFormat = pattern
        return formatter.string(from: date)
    }

    /// What makes the total a floor rather than the week, said in words.
    static func cautions(truncated: Bool, partial: Bool, codexPartial: Bool) -> [String] {
        var lines: [String] = []
        if truncated { lines.append("Some cards were left out.") }
        if partial { lines.append("The Mac's history is a partial read.") }
        if codexPartial { lines.append("Codex history is still being read.") }
        return lines
    }

    // MARK: - The slowest part

    /// The longest part by minutes; nil when the Mac sent none with time in it.
    static func longest(_ minutes: [Double]) -> Int? {
        var best: Int?
        for (index, value) in minutes.enumerated() where value > 0 {
            if best == nil || value > minutes[best!] { best = index }
        }
        return best
    }

    /// Every part of an average card's time, under the Mac's own lead; empty
    /// where the Mac sent neither.
    static func timeParts(lead: String,
                          parts: [(label: String, text: String)]) -> [String] {
        guard !lead.isEmpty || !parts.isEmpty else { return [] }
        return ["Where an average card's time goes"]
            + (lead.isEmpty ? [] : [lead])
            + parts.map { "\($0.label), \($0.text)" }
    }

    // MARK: - Did not load

    /// One "History did not load" for the whole page: only when the half on
    /// screen for the chosen time has nothing, and the other half has nothing
    /// either. `nil` is a half that was not asked.
    static func failsWhole(weekFailed: Bool?, figuresFailed: Bool?) -> Bool {
        let asked = [weekFailed, figuresFailed].compactMap { $0 }
        return !asked.isEmpty && asked.allSatisfy { $0 }
    }
}
