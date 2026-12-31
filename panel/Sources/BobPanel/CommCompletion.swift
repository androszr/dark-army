import AppKit
import SwiftUI

// The chat composer's keeping up with the terminal (13 Dec 2026): `/` and
// `@` completion, ↑ recalling the last message, and the thumbnails of
// pictures given to the draft. Mac only; the rules are pure so the tests
// drive them without a window.

/// One row of the completion popover.
struct CommCompletionItem: Equatable, Identifiable {
    let name: String
    let detail: String
    /// The phrase this row stands for (`MessageFieldDesk.Phrase.key`); empty
    /// for a command or a file, which are inserted.
    var phrase = ""
    /// A phrase that is put in the field to finish, not sent.
    var fills = false
    var id: String { name }
}

/// The keys the composer's field hands up before it acts on them.
enum CyberKey: Equatable { case up, down, tab, enter, escape }

enum CommComplete {
    enum Kind: String { case slash, file }

    /// What is being completed: the word under the caret and where it sits
    /// (UTF-16 offsets, as `NSTextView` counts).
    struct Trigger: Equatable {
        let kind: Kind
        let query: String
        let range: NSRange
        var key: String { "\(kind.rawValue)|\(range.location)|\(query)" }
    }

    /// `/` at the very start of the field, or `@` after whitespace (or at
    /// the start), with the caret at the end of that word. Nil otherwise.
    static func trigger(in text: String, caret: Int) -> Trigger? {
        let whole = text as NSString
        let end = min(max(0, caret), whole.length)
        var start = end
        while start > 0 {
            let ch = whole.character(at: start - 1)
            if let scalar = Unicode.Scalar(ch),
               CharacterSet.whitespacesAndNewlines.contains(scalar) { break }
            start -= 1
        }
        guard end > start else { return nil }
        let range = NSRange(location: start, length: end - start)
        let word = whole.substring(with: range)
        if word.hasPrefix("/"), start == 0 {
            return Trigger(kind: .slash, query: String(word.dropFirst()), range: range)
        }
        if word.hasPrefix("@") {
            return Trigger(kind: .file, query: String(word.dropFirst()), range: range)
        }
        return nil
    }

    /// The words an item puts in the trigger's place: `/name `, `@path `
    /// (a folder keeps its slash and no space, so the walk goes on).
    static func insertion(_ item: CommCompletionItem, kind: Kind) -> String {
        switch kind {
        case .slash: return item.name + " "
        case .file: return "@" + item.name + (item.name.hasSuffix("/") ? "" : " ")
        }
    }

    /// `text` with the trigger's word replaced, and where the caret goes.
    static func applying(_ item: CommCompletionItem, trigger: Trigger,
                         to text: String) -> (text: String, caret: Int) {
        let whole = text as NSString
        let range = NSRange(location: min(trigger.range.location, whole.length),
                            length: 0)
        let safe = NSRange(location: range.location,
                           length: min(trigger.range.length, whole.length - range.location))
        let piece = insertion(item, kind: trigger.kind)
        let out = whole.replacingCharacters(in: safe, with: piece)
        return (out, safe.location + (piece as NSString).length)
    }

    /// The "/" list's rows: a command typed in full, then the phrases, then
    /// the other commands, eight at most. A command a phrase already names
    /// is left out: the phrase stands for it, and is sent rather than
    /// inserted.
    static func merged(phrases: [CommCompletionItem], commands: [CommCompletionItem],
                       query: String) -> [CommCompletionItem] {
        let typed = "/" + query.lowercased()
        let named = Set(phrases.map { $0.name.lowercased() })
        let others = commands.filter { !named.contains($0.name.lowercased()) }
        let exact = query.isEmpty ? [] : others.filter { $0.name.lowercased() == typed }
        let rest = others.filter { !exact.contains($0) }
        return Array((exact + phrases + rest).prefix(8))
    }

    /// Whether `key` takes the selected row: Return takes any, Tab never a
    /// phrase, which would be sent rather than inserted.
    static func accepts(_ key: CyberKey, _ item: CommCompletionItem?) -> Bool {
        key == .enter || (key == .tab && (item?.phrase.isEmpty != false || item?.fills == true))
    }

    /// The heading above row `index`, where a new kind of row begins.
    static func heading(_ items: [CommCompletionItem], at index: Int, kind: Kind) -> String? {
        func name(_ item: CommCompletionItem) -> String {
            kind == .file ? "Files" : item.phrase.isEmpty ? "Commands" : "Phrases"
        }
        let own = name(items[index])
        return index > 0 && name(items[index - 1]) == own ? nil : own
    }

    static let filesHint = "Files — type @"

    static func noMatch(_ trigger: Trigger) -> String {
        "No phrase, command or file matches “\(trigger.kind == .slash ? "/" : "@")\(trigger.query)”"
    }

    /// The selected row after a ↑ (−1) or ↓ (+1), wrapping.
    static func moved(_ index: Int, by step: Int, count: Int) -> Int {
        guard count > 0 else { return 0 }
        return ((index + step) % count + count) % count
    }
}

extension DaemonClient {
    /// What the popover lists (`GET /api/comm/complete`, loopback, the desk
    /// token on `request(_:)`). The folder is the daemon's own record of the
    /// session; nothing here names a path. Failure is an empty list.
    func commComplete(session: String, kind: String, q: String) async -> [CommCompletionItem] {
        guard let s = session.addingPercentEncoding(withAllowedCharacters: .alphanumerics),
              let query = q.addingPercentEncoding(withAllowedCharacters: .alphanumerics)
        else { return [] }
        var req = request("/api/comm/complete?session=\(s)&kind=\(kind)&q=\(query)")
        req.timeoutInterval = 5
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            return []
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        noteAuthRefused(code)
        guard code == 200,
              let json = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let rows = json["items"] as? [[String: Any]]
        else { return [] }
        return rows.prefix(8).compactMap { row in
            guard let name = row["name"] as? String, !name.isEmpty else { return nil }
            return CommCompletionItem(name: name, detail: (row["detail"] as? String) ?? "")
        }
    }
}

/// The popover's state: the word being completed, what the daemon listed
/// for it, the selected row. Held by the composer, which feeds it the draft
/// and the caret and the daemon's read.
@MainActor
final class CommCompletionModel: ObservableObject {
    @Published private(set) var items: [CommCompletionItem] = []
    @Published private(set) var selected = 0
    private(set) var trigger: CommComplete.Trigger?
    /// A word Escape put away stays away until the word changes.
    private var dismissed: String?
    private var task: Task<Void, Never>?
    /// The phrases the standing word was offered with.
    private var offered: [CommCompletionItem] = []

    var isOpen: Bool { trigger != nil && !items.isEmpty }
    /// The read for the standing word came back with nothing.
    @Published private(set) var found = true
    /// A word was typed that nothing matches: said, never silent.
    var isEmptyHanded: Bool { !found && trigger?.query.isEmpty == false }

    /// `phrases` join a `/` word's rows; a file word ignores them.
    func update(text: String, caret: Int, phrases: [CommCompletionItem] = [],
                fetch: @escaping (String, String) async -> [CommCompletionItem]) {
        let next = CommComplete.trigger(in: text, caret: caret)
        // No word under the caret ends Escape's hold on the last one, even
        // when the popover was already shut (the early return below).
        if next == nil { dismissed = nil }
        guard next?.key != trigger?.key || phrases != offered else { return }
        offered = phrases
        task?.cancel()
        // A new word never shows the old word's rows: Tab or Return in the
        // 70 ms before the read lands would insert a stale one.
        if !items.isEmpty { items = [] }
        if !found { found = true }
        selected = 0
        guard let next, next.key != dismissed else {
            trigger = nil
            return
        }
        trigger = next
        task = Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(70))
            guard !Task.isCancelled else { return }
            let read = await fetch(next.kind.rawValue, next.query)
            guard !Task.isCancelled, let self, self.trigger?.key == next.key else { return }
            // One publish: a list that reordered under Return could send
            // the wrong line.
            self.items = next.kind == .slash
                ? CommComplete.merged(phrases: phrases, commands: read, query: next.query)
                : read
            self.found = !self.items.isEmpty
            self.selected = 0
        }
    }

    func move(_ step: Int) {
        selected = CommComplete.moved(selected, by: step, count: items.count)
    }

    func select(_ index: Int) { selected = index }

    var chosen: CommCompletionItem? {
        items.indices.contains(selected) ? items[selected] : nil
    }

    /// Escape: put the popover away for this word.
    func dismiss() {
        dismissed = trigger?.key
        close()
    }

    func close() {
        task?.cancel()
        trigger = nil
        if !items.isEmpty { items = [] }
        if !found { found = true }
    }
}

/// The list over the field: phrases, commands and files under their own
/// headings, the row Return takes marked, and the keys at the foot. Solid
/// inside, since it is words to read.
struct CommCompletionPopover: View {
    let items: [CommCompletionItem]
    let selected: Int
    var kind: CommComplete.Kind = .slash
    let choose: (Int) -> Void

    /// What Return does to the selected row.
    static func verb(for item: CommCompletionItem?) -> String {
        item?.phrase.isEmpty == false && item?.fills != true ? "send" : "insert"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(items.prefix(8).enumerated()), id: \.element.id) { index, item in
                if let heading = CommComplete.heading(items, at: index, kind: kind) {
                    title(heading)
                }
                row(item, index)
            }
            if kind == .slash { title(CommComplete.filesHint) }
            Rectangle().fill(Look.line).frame(height: 1).padding(.top, 6)
            HStack(spacing: 6) {
                LookKeys("↑", "↓")
                Text("choose")
                LookKeys("⏎")
                Text(Self.verb(for: items.indices.contains(selected) ? items[selected] : nil))
                LookKeys("esc")
                Text("close")
            }
            .lookFont(.fine)
            .foregroundStyle(Look.muted)
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .accessibilityHidden(true)
        }
        .padding(.top, 4)
        .modifier(FieldListGround(radius: Look.Radius.card))
    }

    private func title(_ words: String) -> some View {
        Text(words)
            .lookFont(.fine, .semibold)
            .foregroundStyle(Look.muted)
            .padding(.horizontal, 10)
            .padding(.top, 6)
            .padding(.bottom, 2)
            .accessibilityAddTraits(.isHeader)
    }

    private func row(_ item: CommCompletionItem, _ index: Int) -> some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.field, style: .continuous)
        let on = index == selected
        return Button { choose(index) } label: {
            HStack(spacing: 8) {
                Text(item.name)
                    .font(item.phrase.isEmpty ? Theme.mono(12) : LookType.body.font(.semibold))
                    .foregroundStyle(Look.text)
                    .truncationMode(.middle)
                    .layoutPriority(1)
                Text(item.detail)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                Spacer(minLength: 4)
                if on { LookKeys("⏎") }
            }
            .lineLimit(1)
            .padding(.horizontal, 6)
            .frame(maxWidth: .infinity, minHeight: Look.Size.row, alignment: .leading)
            .background { if on { shape.fill(Look.selected) } }
        }
        .buttonStyle(LookBareStyle(shape: shape))
        .padding(.horizontal, 4)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// "No phrase, command or file matches …", in the list's place.
struct CommCompletionNone: View {
    let words: String

    var body: some View {
        Label(words, systemImage: "magnifyingglass")
            .lookFont(.body)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 14)
            .padding(.vertical, 9)
            .frame(maxWidth: .infinity, alignment: .leading)
            .modifier(FieldListGround(radius: 20))
    }
}

private struct FieldListGround: ViewModifier {
    let radius: CGFloat

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        content
            .background(shape.fill(Look.card))
            .overlay(shape.strokeBorder(Look.line, lineWidth: 1))
            .clipShape(shape)
            .frame(maxWidth: 560)
    }
}

// MARK: ↑ recalls the last message

/// The last message sent in each chat, kept for the session of the panel:
/// ↑ in an empty field puts it back, ↓ empties the field again.
@MainActor
enum CommRecall {
    private static var last: [String: String] = [:]

    static func set(_ session: String, _ text: String) {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty, !session.isEmpty else { return }
        last[session] = text
    }

    static func text(_ session: String) -> String { last[session] ?? "" }

    static func reset() { last = [:] }

    /// What ↑ / ↓ do to `draft`: nil leaves the key to the field.
    static func step(_ key: CyberKey, draft: String, session: String) -> String? {
        let held = text(session)
        switch key {
        case .up:
            return draft.isEmpty && !held.isEmpty ? held : nil
        case .down:
            return !held.isEmpty && draft == held ? "" : nil
        default:
            return nil
        }
    }
}

// MARK: pictures in the draft

/// The `[image-N]` tokens of a draft, as the tiles above the pill.
@MainActor
enum CommThumbs {
    static func numbers(in draft: String) -> [Int] {
        guard draft.contains("[image-"),
              let rx = try? NSRegularExpression(pattern: #"\[image-(\d+)\]"#) else { return [] }
        let whole = draft as NSString
        var seen: [Int] = []
        for m in rx.matches(in: draft, range: NSRange(location: 0, length: whole.length)) {
            if let n = Int(whole.substring(with: m.range(at: 1))), !seen.contains(n) {
                seen.append(n)
            }
        }
        return seen
    }

    /// `draft` without the token for picture `number`, and the one space
    /// that stood beside it.
    static func removing(_ number: Int, from draft: String) -> String {
        let token = CommImageRefs.label(number)
        var out = draft
        for gap in [" " + token, token + " ", token] where out.contains(gap) {
            out = out.replacingOccurrences(of: gap, with: "")
            break
        }
        return out
    }

    private static let cache = NSCache<NSString, NSImage>()

    /// A 2× 44 pt thumbnail of the picture's file, nil when it cannot be read.
    static func image(_ path: String) -> NSImage? {
        if let hit = cache.object(forKey: path as NSString) { return hit }
        let url = URL(fileURLWithPath: path)
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
              let cg = CGImageSourceCreateThumbnailAtIndex(source, 0, [
                kCGImageSourceCreateThumbnailFromImageAlways: true,
                kCGImageSourceCreateThumbnailWithTransform: true,
                kCGImageSourceThumbnailMaxPixelSize: 88,
              ] as CFDictionary) else { return nil }
        let image = NSImage(cgImage: cg, size: NSSize(width: cg.width / 2, height: cg.height / 2))
        cache.setObject(image, forKey: path as NSString)
        return image
    }
}

/// The strip of 44 pt tiles above the composer pill; × takes the picture
/// and its `[image-N]` token out of the draft. The words still send as
/// before: the token expands to the path on send (`CommImageRefs.expand`).
struct CommImageStrip: View {
    let session: String
    let numbers: [Int]
    let remove: (Int) -> Void

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(numbers, id: \.self) { number in
                    tile(number)
                }
            }
            .padding(.vertical, 4)
            .padding(.trailing, 6)
        }
        .frame(height: 52)
    }

    private func tile(_ number: Int) -> some View {
        let path = CommImageRefs.path(number, scope: session)
        return ZStack(alignment: .topTrailing) {
            Group {
                if let path, let image = CommThumbs.image(path) {
                    Image(nsImage: image).resizable().scaledToFill()
                } else {
                    Image(systemName: "photo").foregroundStyle(Theme.faint)
                }
            }
            .frame(width: 44, height: 44)
            .background(Theme.well)
            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous)
                .stroke(Theme.hair, lineWidth: 1))
            Button { remove(number) } label: {
                Image(systemName: "xmark")
                    .font(.system(size: 7, weight: .bold))
                    .foregroundStyle(Theme.text)
                    .frame(width: 16, height: 16)
                    .background(Circle().fill(Theme.raised))
                    .overlay(Circle().stroke(Theme.hair, lineWidth: 1))
            }
            .buttonStyle(.plain)
            .clickable()
            .accessibilityLabel("Remove picture \(number)")
            .offset(x: 5, y: -5)
        }
        .padding(.top, 5)
        .padding(.trailing, 5)
    }
}
