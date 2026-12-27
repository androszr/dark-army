import SwiftUI
import AppKit

/// Several whole messages selected in a Mac chat (21 Dec 2026,
/// `plans/2026-12-21-chat-select-across-lines.md`).
///
/// One message is one text view (`ChatProse.swift`), so a drag runs from any
/// line to any other line inside it. A drag that leaves its message, a
/// shift-click on another message or Select All turns the selection into a
/// range of whole messages, drawn as a soft highlight behind each row and
/// copied as plain text, oldest first, each part headed by who said it.
/// Bubble ids are the first turn's `seq` and increase with position, so a
/// range of messages is a range of ids.

/// The range the person holds. A reference the pane keeps without observing
/// it: only the highlight marks behind each row watch it, so a drag redraws
/// them and never the conversation.
@MainActor
final class CommTranscriptSelection: ObservableObject {
    enum Via: String { case drag, shift, all }

    @Published private(set) var range: ClosedRange<Int>?
    private(set) var anchor: Int?
    private(set) var via: Via = .drag

    /// What the chat holds now; set by the pane when it appears.
    var source: () -> (bubbles: [CommChat.Bubble], name: String) = { ([], "") }
    /// The board's title per card id, which the drawn names prefer.
    var titles: () -> [String: String] = { [:] }
    /// Where a copy goes (a test seam).
    var write: (String) -> Void = CommClipboard.copy
    /// A message's right-click rows, what one does, and a copy's word to the
    /// person. Set by the pane.
    var rows: (Int) -> [ChatMenuRow] = { _ in [] }
    var act: (ChatMenuRow, Int) -> Void = { _, _ in }
    var copied: () -> Void = {}

    private struct Held { weak var view: NSView? }
    /// Every run of every message: a message split by a chart or a banner
    /// has several text views.
    private var views: [Int: [Held]] = [:]

    /// A plain press in a message: it anchors a later shift-click and clears
    /// any range, and every other text view gives up its own marks (a
    /// read-only view keeps them after losing focus). `view` is the one
    /// pressed, which tracks its own selection.
    func click(_ id: Int, from view: NSView? = nil) {
        anchor = id
        clearRange()
        collapseSelections(except: view)
    }

    /// The conversation changed under the pane: nothing is held.
    func reset() {
        anchor = nil
        clearRange()
    }

    /// Empty the native selection of every registered text view but `view`.
    func collapseSelections(except view: NSView? = nil) {
        for held in views.values.joined() {
            guard let text = held.view as? NSTextView, text !== view,
                  text.selectedRange().length > 0 else { continue }
            text.setSelectedRange(NSRange(location: text.selectedRange().location, length: 0))
        }
    }

    /// The range from the anchor to `id`, in either direction. With no anchor
    /// the message pressed first anchors.
    func extend(to id: Int, via how: Via) {
        let from = anchor ?? id
        if anchor == nil { anchor = id }
        let next = min(from, id)...max(from, id)
        via = how
        if range != next { range = next }
    }

    /// Every message the chat holds, first to last.
    func selectAll() {
        let bubbles = source().bubbles
        guard let first = bubbles.first?.id, let last = bubbles.last?.id else { return }
        anchor = first
        via = .all
        range = first...last
    }

    func clearRange() {
        if range != nil { range = nil }
    }

    func contains(_ id: Int) -> Bool { range?.contains(id) ?? false }

    func register(_ id: Int, _ view: NSView) {
        var held = (views[id] ?? []).filter { $0.view != nil && $0.view !== view }
        held.append(Held(view: view))
        views[id] = held
        if views.count > 600 {
            views = views.compactMapValues { runs in
                let live = runs.filter { $0.view != nil }
                return live.isEmpty ? nil : live
            }
        }
    }

    /// The message under a point in window coordinates: the one whose runs,
    /// taken together, hold its vertical position, else the nearest message.
    func messageId(atWindowPoint point: NSPoint) -> Int? {
        var nearest: (id: Int, gap: CGFloat)?
        for (id, runs) in views {
            var low = CGFloat.infinity, high = -CGFloat.infinity
            for held in runs {
                guard let view = held.view, view.window != nil else { continue }
                let frame = view.convert(view.bounds, to: nil)
                low = min(low, frame.minY)
                high = max(high, frame.maxY)
            }
            guard low <= high else { continue }
            if point.y >= low && point.y <= high { return id }
            let gap = point.y < low ? low - point.y : point.y - high
            if nearest == nil || gap < nearest!.gap { nearest = (id, gap) }
        }
        return nearest?.id
    }

    /// Copy the held range, as plain text or as it was written, and count it.
    /// Nothing without one.
    func copy(markdown: Bool = false) {
        guard let range else { return }
        let held = source()
        let count = held.bubbles.filter {
            ($0.role == .person || $0.role == .agent) && range.contains($0.id)
        }.count
        guard count > 0 else { return }
        write(CommTranscript.copyText(held.bubbles, in: range, name: held.name,
                                      titles: titles(), markdown: markdown))
        copied()
        PanelAnalytics.track("comm_selection_copied",
                             ["surface": "mac", "messages": count, "via": via.rawValue])
    }
}

enum CommTranscript {
    /// The messages in `range` as plain text, oldest first. A header line
    /// (`You · 14:07`, `Chief · 14:08`) opens each change of speaker, a
    /// person's words stay verbatim and an agent's lose their markdown marks
    /// (`CommChat.plainText`); parts are separated by a blank line. A folded
    /// or shortened message is copied from its full text, and the steps and
    /// notes between messages are left out.
    static func copyText(_ bubbles: [CommChat.Bubble], in range: ClosedRange<Int>,
                         name: String, titles: [String: String] = [:],
                         markdown: Bool = false) -> String {
        var parts: [String] = []
        var speaker: CommChat.Role?
        for bubble in bubbles.sorted(by: { $0.id < $1.id }) where range.contains(bubble.id) {
            guard bubble.role == .person || bubble.role == .agent else { continue }
            let words = Self.words(bubble, titles: titles)
            if bubble.role == .person && words.isEmpty { continue }
            if speaker != bubble.role {
                speaker = bubble.role
                let who = bubble.role == .person ? "You" : name
                let at = CommChat.clock(bubble.ts)
                parts.append(at.isEmpty ? who : "\(who) · \(at)")
            }
            parts.append(markdown || bubble.role == .person ? words : CommChat.plainText(words))
        }
        return parts.joined(separator: "\n\n")
    }

    /// One message's words as they stand on screen, marks and all: the names
    /// whole (`CommChat.named`), and no path for a picture the person sent,
    /// which is drawn.
    static func words(_ bubble: CommChat.Bubble, titles: [String: String] = [:]) -> String {
        let typed = bubble.role == .person && bubble.shape == nil && bubble.fold == nil
            ? SentPictures.split(bubble.text).words : bubble.text
        return CommChat.named(typed, names: bubble.names, titles: titles, full: true)
    }
}

/// The rows a right-click on a message offers.
enum ChatMenuRow: Hashable {
    case copy, copyMarkdown, quote, received, hideReceived

    var title: String {
        switch self {
        case .copy: return "Copy"
        case .copyMarkdown: return "Copy as Markdown"
        case .quote: return "Quote in reply"
        case .received: return "Show what was received"
        case .hideReceived: return "Hide what was received"
        }
    }

    /// The character, or "" for none, and whether ⌥ goes with ⌘.
    var key: (character: String, option: Bool) {
        switch self {
        case .copy: return ("c", false)
        case .copyMarkdown: return ("c", true)
        default: return ("", false)
        }
    }

    static func rows(quotes: Bool, received: Bool) -> [ChatMenuRow] {
        [.copy, .copyMarkdown] + (quotes ? [.quote] : [])
            + [received ? .hideReceived : .received]
    }
}

/// The soft highlight behind a row inside the range.
struct CommRangeMark: View {
    let id: Int
    @ObservedObject var selection: CommTranscriptSelection

    var body: some View {
        if selection.contains(id) {
            RoundedRectangle(cornerRadius: 6)
                .fill(Theme.accent.opacity(0.16))
                .padding(.horizontal, -6)
                .padding(.vertical, -3)
                .allowsHitTesting(false)
                .accessibilityAddTraits(.isSelected)
        } else {
            Color.clear.allowsHitTesting(false)
        }
    }
}
