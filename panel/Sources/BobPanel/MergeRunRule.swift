import Foundation

// What merging several cards has come to, in words. A byte copy of the
// phone's rule (`ios/BobPhone/MergeRunRule.swift`) from the enum down, pinned
// by `host/tests/test_mac_board_lines.py`: change both or neither. The Mac
// keeps its run in memory (`BoardMergeRun`), so the encoding is unused here.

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

    /// The saved refusals with this card's added, or nil where the card is
    /// no part of the run. Kept the moment the press stops, whatever screen
    /// is up: the queue forgets it later, or never shows it.
    static func keeping(_ notes: String, run: String, card: String,
                        why: String) -> String? {
        guard !why.isEmpty, decode(run).contains(card) else { return nil }
        var kept = decodeNotes(notes)
        kept[card] = why
        return encodeNotes(kept)
    }

    /// A new press joins the result on screen: its cards first, then every
    /// earlier one still not merged, so none leaves before the person closes it.
    static func carried(_ previous: [String], unmerged: Set<String>,
                        new: [String]) -> [String] {
        let fresh = Set(new)
        return new + previous.filter { unmerged.contains($0) && !fresh.contains($0) }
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
        /// Still offered Review & merge, not at work and with no press on
        /// its way: nothing is going to happen to it by itself.
        var idle = false
        /// The Done archive has arrived, so a card not held really is gone.
        var archiveReady = true
    }

    enum Outcome: Equatable { case merged, needsYou, working }

    /// Merged or gone, needs you, or still at work.
    static func outcome(_ card: Card) -> Outcome {
        if !card.present && !card.archiveReady { return .working }
        if !card.present || card.merged { return .merged }
        if card.needsYou || card.idle || !card.note.isEmpty { return .needsYou }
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
