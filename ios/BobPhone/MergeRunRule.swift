import Foundation

// What a "Merge all finished" has come to, in words. The pressed cards' ids
// are kept in this phone's settings, so the result is still there after the
// person looks away, until they close it. Foundation only.

enum MergeRunRule {
    static let key = "board.mergeRun"
    static let cap = 200

    static func encode(_ ids: [String]) -> String {
        ids.filter(valid).prefix(cap).joined(separator: ",")
    }

    /// An absent or damaged value reads as no run.
    static func decode(_ text: String) -> [String] {
        var seen = Set<String>()
        return text.split(separator: ",").map(String.init)
            .filter { valid($0) && seen.insert($0).inserted }
            .prefix(cap).map { $0 }
    }

    /// The Mac's refusals of the run's cards, kept beside the ids: the queue
    /// forgets its own after ten minutes and the result stays.
    static let notesKey = "board.mergeRun.notes"

    static func encodeNotes(_ notes: [String: String]) -> String {
        guard let data = try? JSONEncoder().encode(notes.filter { valid($0.key) })
        else { return "" }
        return String(decoding: data, as: UTF8.self)
    }

    static func decodeNotes(_ text: String) -> [String: String] {
        (try? JSONDecoder().decode([String: String].self, from: Data(text.utf8))) ?? [:]
    }

    /// A card that is being tried again keeps no old refusal.
    static func without(_ notes: [String: String], _ ids: Set<String>) -> [String: String] {
        notes.filter { !ids.contains($0.key) }
    }

    /// Its own reading says a review, a merge or a fix is under way.
    static func underWay(_ kind: CardStateKind) -> Bool {
        kind == .reviewing || kind == .merging || kind == .fixing
    }

    private static func valid(_ id: String) -> Bool {
        !id.isEmpty && id.count <= 64
            && id.allSatisfy { $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-" || $0 == "_") }
    }

    /// One pressed card as the board holds it now.
    struct Card {
        /// Still in Done on the board.
        var present = true
        var merged = false
        /// The card's own reading says it waits for the person, for anything
        /// but being ready to merge.
        var needsYou = false
        /// The Mac refused the press, in its words.
        var note = ""
        /// The Done archive has arrived, so a card not held really is gone.
        var archiveReady = true
    }

    enum Outcome: Equatable { case merged, needsYou, working }

    /// Merged or gone, needs you, or still at work.
    static func outcome(_ card: Card) -> Outcome {
        if !card.present && !card.archiveReady { return .working }
        if !card.present || card.merged { return .merged }
        if card.needsYou || !card.note.isEmpty { return .needsYou }
        return .working
    }

    /// "3 merged, 1 needs you".
    static func headline(_ outcomes: [Outcome]) -> String {
        let merged = outcomes.filter { $0 == .merged }.count
        let you = outcomes.filter { $0 == .needsYou }.count
        let working = outcomes.count - merged - you
        var parts: [String] = []
        if merged > 0 { parts.append("\(merged) merged") }
        if you > 0 { parts.append("\(you) \(you == 1 ? "needs" : "need") you") }
        if working > 0 { parts.append("\(working) still going") }
        return parts.joined(separator: ", ")
    }
}
