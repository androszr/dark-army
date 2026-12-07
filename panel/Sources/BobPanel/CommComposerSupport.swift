import AppKit
import SwiftUI
import UniformTypeIdentifiers

// What the chat's composer needs beside the field itself (5 Dec 2026): the
// unsent draft kept per session, files and images dropped or pasted in as
// paths, and the conversation following its own bottom edge.

// MARK: drafts

/// Each session's unsent words, as a terminal keeps its input line: leaving
/// the chat — another tab, another project, the panel hidden — and coming
/// back finds them where they were. Kept in the panel's defaults so a
/// relaunch keeps them too; an empty draft is forgotten, and only the
/// newest `limit` sessions are kept. A keystroke changes what is held at
/// once and reaches the disk after a pause (`persistDelay`), never per
/// letter; a send, leaving the chat, a restore and the panel's exit write at
/// once (`flush`).
@MainActor
enum CommDrafts {
    static let key = "comm.drafts"
    static let limit = 40
    /// Tests point this at their own suite.
    static var defaults: UserDefaults = .standard
    #if DEBUG
    /// Tests: how many times the drafts were written to `defaults`.
    static var writes = 0
    #endif
    /// How long typing pauses before the drafts reach the disk.
    static let persistDelay = 0.5

    private static var cache: [String: Entry]?
    /// What is held differs from what was last written.
    private static var dirty = false
    /// The one write waiting out the pause, rescheduled by every keystroke.
    private static var pendingWrite: DispatchWorkItem?

    struct Entry: Codable, Equatable {
        var text: String
        var at: Double
    }

    private static func load() -> [String: Entry] {
        if let cache { return cache }
        let read = defaults.data(forKey: key)
            .flatMap { try? JSONDecoder().decode([String: Entry].self, from: $0) } ?? [:]
        cache = read
        return read
    }

    static func text(_ session: String) -> String {
        guard !session.isEmpty else { return "" }
        return load()[session]?.text ?? ""
    }

    static func set(_ session: String, _ text: String) {
        guard !session.isEmpty else { return }
        var all = load()
        if text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            guard all.removeValue(forKey: session) != nil else { return }
        } else {
            all[session] = Entry(text: text, at: Date().timeIntervalSince1970)
            if all.count > limit {
                let oldest = all.sorted { $0.value.at > $1.value.at }.dropFirst(limit).map(\.key)
                for gone in oldest { all.removeValue(forKey: gone) }
            }
        }
        cache = all
        dirty = true
        pendingWrite?.cancel()
        let write = DispatchWorkItem { MainActor.assumeIsolated { flush() } }
        pendingWrite = write
        DispatchQueue.main.asyncAfter(deadline: .now() + persistDelay, execute: write)
    }

    /// Write what is held now, if it changed since the last write.
    static func flush() {
        pendingWrite?.cancel()
        pendingWrite = nil
        guard dirty, let all = cache else { return }
        dirty = false
        if let data = try? JSONEncoder().encode(all) {
            defaults.set(data, forKey: key)
            #if DEBUG
            writes += 1
            #endif
        }
    }

    /// A refused message's words, put back: alone when the draft is empty,
    /// above what was typed since otherwise. The composer on screen hears
    /// `restored` and reloads.
    static let restored = Foundation.Notification.Name("CommDrafts.restored")

    static func restore(_ session: String, _ words: String) {
        let now = text(session)
        set(session, now.isEmpty ? words : words + "\n" + now)
        flush()
        NotificationCenter.default.post(name: restored, object: session)
    }

    /// Tests: forget what was read so the next read comes from `defaults`.
    /// A write still waiting is dropped with it.
    static func reset() {
        pendingWrite?.cancel()
        pendingWrite = nil
        dirty = false
        cache = nil
    }
}

// MARK: drops and pastes

/// Files, screenshots and images given to the chat — dropped on the dock or
/// the field, or pasted — become paths in the message, **by the hosted
/// terminal's rule** (`TerminalDrop`): escaped as it escapes, a file inside
/// the session's folder named relative, one anywhere else as it is, one in a
/// folder macOS guards typed as a readable copy. One difference, for the
/// phone: a **picture** (an image kind cards may carry) is copied into Dark
/// Army's attachments folder first, which Mission Control may read without a
/// prompt, which outlives the original being moved and which the phone's
/// thumbnails are served from; it keeps its full path. Image data with no
/// file behind it (a screenshot from the clipboard, a picture dragged out of
/// a browser) is written as a PNG and copied there the same way. A drop
/// only edits the draft; only the person's Send leaves the panel.
enum CommDrop {
    static let dropTypes: [UTType] = [.fileURL, .png, .tiff, .image]
    static let pasteTypes: [NSPasteboard.PasteboardType] = [.fileURL, .png, .tiff]

    /// The kinds copied into the attachments folder: the picture kinds
    /// cards may carry. Every other file is named in place.
    static let pictureExtensions: Set<String> =
        CardAttachments.allowedExtensions.intersection(
            TerminalDrop.imageExtensions.union(["heic"]))

    /// `text` with a space before it where the character before would touch
    /// it, and one after it where the character after would — the field's
    /// rule for a path landing among words.
    static func spaced(_ text: String, before: Character?, after: Character?) -> String {
        var piece = text
        if let before, !before.isWhitespace, piece.first?.isWhitespace != true {
            piece = " " + piece
        }
        if let after, !after.isWhitespace, piece.last?.isWhitespace != true {
            piece += " "
        }
        return piece
    }

    /// `text` put into `draft` at the caret (a UTF-16 offset, as the text
    /// view counts, clamped to the draft), spaced by `spaced`. No caret
    /// known keeps `appending`'s rule: at the end.
    static func inserting(_ text: String, into draft: String, at caret: Int?) -> String {
        guard let caret else { return appending(text, to: draft) }
        let whole = draft as NSString
        let at = min(max(0, caret), whole.length)
        let before = at > 0
            ? Character(whole.substring(with: whole.rangeOfComposedCharacterSequence(at: at - 1)))
            : nil
        let after = at < whole.length
            ? Character(whole.substring(with: whole.rangeOfComposedCharacterSequence(at: at)))
            : nil
        let piece = spaced(text, before: before, after: after)
        return whole.replacingCharacters(in: NSRange(location: at, length: 0), with: piece)
    }

    /// `text` after `draft`, one space between them, the draft's own
    /// trailing newline kept.
    static func appending(_ text: String, to draft: String) -> String {
        guard !draft.isEmpty else { return text }
        if draft.last?.isWhitespace == true { return draft + text }
        return draft + " " + text
    }

    /// Whether the pasteboard holds something this route turns into a path.
    static func holdsAttachment(_ pb: NSPasteboard) -> Bool {
        if pb.canReadObject(forClasses: [NSURL.self],
                            options: [.urlReadingFileURLsOnly: true]) { return true }
        return pb.availableType(from: [.png, .tiff]) != nil
    }

    /// The paths for whatever the pasteboard holds, `""` for nothing usable.
    /// `folder` is the session's working folder (`Agent.cwd`).
    /// With `scope` (the chat's session id), each picture reads as its
    /// `[image-N]` token (`CommImageRefs`), its path given back on send.
    @MainActor
    static func text(from pb: NSPasteboard, folder: String = "",
                     scope: String? = nil) async -> String {
        if let urls = pb.readObjects(forClasses: [NSURL.self],
                                     options: [.urlReadingFileURLsOnly: true]) as? [URL],
           !urls.isEmpty {
            return await paths(for: urls, folder: folder, scope: scope)
        }
        if let data = pb.data(forType: .png) ?? pb.data(forType: .tiff),
           let url = writeImage(data) {
            return await paths(for: [url], folder: folder, scope: scope)
        }
        return ""
    }

    /// The paths for a SwiftUI drop's providers.
    @MainActor
    static func text(from providers: [NSItemProvider], folder: String = "",
                     scope: String? = nil) async -> String {
        var urls: [URL] = []
        for provider in providers {
            if provider.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier),
               let url = await fileURL(from: provider) {
                urls.append(url)
            } else if let data = await imageData(from: provider), let url = writeImage(data) {
                urls.append(url)
            }
        }
        return urls.isEmpty ? "" : await paths(for: urls, folder: folder, scope: scope)
    }

    /// Copy the pictures into the attachments folder, name every other file
    /// by the terminal's rule against `folder`, then escape as it does. With
    /// `scope`, a copied picture is its `[image-N]` token instead of its path.
    @MainActor
    static func paths(for urls: [URL], root: URL? = nil, folder: String = "",
                      scope: String? = nil) async -> String {
        let copyable = urls.filter {
            pictureExtensions.contains($0.pathExtension.lowercased())
        }
        var stored: [URL: String] = [:]
        if !copyable.isEmpty {
            let folder = CardAttachments.mintStagingId()
            let result = await CardAttachments.stage(urls: copyable, into: folder, root: root)
            // `stage` keeps the order of what it accepted; match by name.
            for rel in result.staged {
                guard let abs = CardAttachments.resolve(rel, root: root) else { continue }
                let name = (rel as NSString).lastPathComponent
                if let source = copyable.first(where: {
                    stored[$0] == nil && CardAttachments.sanitize($0.lastPathComponent) == name
                }) {
                    stored[source] = abs
                }
            }
        }
        let home = NSHomeDirectory()
        return urls.map { url -> String in
            if let copy = stored[url] {
                let typed = TerminalDrop.escaped(copy)
                guard let scope else { return typed }
                return CommImageRefs.token(for: typed, scope: scope)
            }
            let typed = TerminalDrop.typedPaths(
                [url.path], home: home,
                inProject: { TerminalDrop.inProject($0, home: home) },
                stage: { TerminalDrop.stage($0) },
                folder: folder)
            return TerminalDrop.escaped(typed.first ?? url.path)
        }.joined(separator: " ")
    }

    /// Image bytes with no file behind them, as a PNG in a temporary folder
    /// (`paths(for:)` then copies it into the attachments folder).
    static func writeImage(_ data: Data) -> URL? {
        guard let png = pngData(data) else { return nil }
        let stamp = Int(Date().timeIntervalSince1970)
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent("dark-army-comm-\(stamp)-\(UUID().uuidString.prefix(6)).png")
        do { try png.write(to: url) } catch { return nil }
        return url
    }

    /// Picture bytes as PNG: PNG as it is, anything `NSBitmapImageRep` reads
    /// (TIFF, JPEG) re-encoded, `nil` for bytes that are no picture.
    static func pngData(_ data: Data) -> Data? {
        if data.starts(with: [0x89, 0x50, 0x4E, 0x47]) { return data }
        guard let rep = NSBitmapImageRep(data: data) else { return nil }
        return rep.representation(using: .png, properties: [:])
    }

    private static func fileURL(from provider: NSItemProvider) async -> URL? {
        await withCheckedContinuation { done in
            _ = provider.loadObject(ofClass: URL.self) { url, _ in
                done.resume(returning: url?.isFileURL == true ? url : nil)
            }
        }
    }

    private static func imageData(from provider: NSItemProvider) async -> Data? {
        for type in [UTType.png, .tiff, .image]
        where provider.hasItemConformingToTypeIdentifier(type.identifier) {
            let data: Data? = await withCheckedContinuation { done in
                provider.loadDataRepresentation(forTypeIdentifier: type.identifier) { data, _ in
                    done.resume(returning: data)
                }
            }
            if let data { return data }
        }
        return nil
    }
}

// MARK: following the bottom

/// Where the reader is in the conversation, from the scroll view's own
/// geometry (macOS 15): the content growing while they sit at the bottom —
/// a new message, an answer revealing itself — scrolls with it, smoothly;
/// scrolling up to read stops the following until they come back down.
/// Before macOS 15 the foot row's appearance is the only signal, as before.
struct CommFollowsBottom: ViewModifier {
    @Binding var atBottom: Bool
    @Binding var unseen: Int
    let follow: () -> Void

    /// Within this many points of the end counts as at the bottom.
    static let slack: CGFloat = 40

    struct Spot: Equatable {
        var height: CGFloat
        var gap: CGFloat
    }

    func body(content: Content) -> some View {
        if #available(macOS 15, *) {
            content.onScrollGeometryChange(for: Spot.self) { g in
                Spot(height: g.contentSize.height,
                     gap: g.contentSize.height - (g.contentOffset.y + g.containerSize.height))
            } action: { old, new in
                switch Self.step(old: old, new: new, following: atBottom) {
                case .follow:
                    follow()
                case .reader(let bottom):
                    if bottom != atBottom { atBottom = bottom }
                    if bottom, unseen != 0 { unseen = 0 }
                case .stay:
                    break
                }
            }
        } else {
            content
        }
    }

    enum Step: Equatable {
        case follow
        case reader(atBottom: Bool)
        case stay
    }

    /// The rule, pure for tests: content that grew under a reader who was
    /// following is followed; a move with the content unchanged is the
    /// reader's own and says where they now are — except a move *towards*
    /// the end that has not reached it, which is the follow's own animation
    /// under way and must not read as the reader leaving.
    static func step(old: Spot, new: Spot, following: Bool) -> Step {
        if new.height != old.height {
            return following ? .follow : .stay
        }
        if new.gap <= slack { return .reader(atBottom: true) }
        if new.gap > old.gap { return .reader(atBottom: false) }
        return .stay
    }
}

// MARK: working

/// The chat's sign of life while the session works (5 Dec 2026): the
/// speaker's mark, a small strip of green glyph rain — the cyber cursor's
/// katakana and digits falling through a few columns — a verb that changes
/// every few seconds and the seconds since the work began. Twelve frames a
/// second and a dozen glyphs, so it costs next to nothing; still under
/// Reduce Motion, where only the words and the clock move.
struct CommWorkingRow: View {
    let name: String
    /// Gate the redraw on panel visibility: `TimelineView` does not stop
    /// because the window is ordered out (`client.visible`).
    var ticking: Bool = true
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var since = Date()

    static let columns = 7
    static let rows = 3
    static let verbs = ["working", "thinking", "decrypting", "tracing", "compiling", "reading the board"]

    /// A tick paints and never lays out (6 Dec 2026). The row sits inside the
    /// chat's eager stack, and a `Text` whose words changed twelve times a
    /// second — the dots, the clock — re-measured the whole window on every
    /// tick: every bubble's markdown and the composer, with the panel's main
    /// thread busy two thirds of the time while the chat watched an agent
    /// work. The words are drawn into a fixed-size `Canvas`, whose layout is
    /// its frame and nothing it draws.
    static let wordsWidth: CGFloat = 220
    static let wordsHeight: CGFloat = 16

    var body: some View {
        TimelineView(AnimationTimelineSchedule(minimumInterval: 1.0 / 12, paused: !ticking)) { context in
            let t = context.date.timeIntervalSince(since)
            HStack(spacing: 10) {
                Self.rain(t, reduced: reduceMotion)
                Self.words(t)
            }
        }
        .padding(.top, 4)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(name) is working")
        .onAppear { since = Date() }
    }

    /// The glyph strip, shared with `CommHelperRow`: `scale` shrinks it
    /// for a helper's line.
    static func rain(_ t: Double, reduced reduceMotion: Bool, scale: CGFloat = 1) -> some View {
        Canvas { ctx, size in
            let cw = size.width / CGFloat(Self.columns)
            let ch = size.height / CGFloat(Self.rows)
            for col in 0..<Self.columns {
                // Each column falls at its own pace from its own offset.
                let speed = 2.0 + Double((col * 7) % 5) * 0.6
                let head = reduceMotion ? Double(col % Self.rows)
                    : (t * speed + Double(col * 3)).truncatingRemainder(dividingBy: Double(Self.rows + 2))
                for row in 0..<Self.rows {
                    let behind = head - Double(row)
                    guard behind >= 0, behind < 2.5 else { continue }
                    let alpha = row == Int(head) ? 1.0 : max(0.15, 0.8 - behind * 0.3)
                    let tick = reduceMotion ? 0 : Int(t * 10)
                    let pick = abs((col &* 31 &+ row &* 17 &+ tick &* 13) % CommChat.glyphs.count)
                    let glyph = Text(String(CommChat.glyphs[pick]))
                        .font(.system(size: ch * 0.85, weight: .bold, design: .monospaced))
                        .foregroundColor(CommChatLook.cyber.opacity(alpha))
                    ctx.draw(glyph, at: CGPoint(x: cw * (CGFloat(col) + 0.5),
                                                y: ch * (CGFloat(row) + 0.5)))
                }
            }
        }
        .frame(width: 44 * scale, height: 22 * scale)
        .background(RoundedRectangle(cornerRadius: 4).fill(Color.black.opacity(0.35)))
        .clipShape(RoundedRectangle(cornerRadius: 4))
        .shadow(color: CommChatLook.cyber.opacity(0.35), radius: 4)
    }

    /// The verb, its counting dots and the clock, painted. The verb's room is
    /// the widest verb + "...", so the clock never moves as the dots count or
    /// the verb changes.
    static func words(_ t: Double) -> some View {
        Canvas { ctx, size in
            let y = size.height / 2
            let room = ctx.resolve(Text("\(widestVerb)...").font(Theme.mono(11)))
                .measure(in: size).width
            ctx.draw(Text("\(verb(at: t))\(dots(at: t))")
                        .font(Theme.mono(11))
                        .foregroundColor(CommChatLook.cyber.opacity(0.9)),
                     at: CGPoint(x: 0, y: y), anchor: .leading)
            ctx.draw(Text(clock(t))
                        .font(Theme.mono(10).monospacedDigit())
                        .foregroundColor(Theme.faint),
                     at: CGPoint(x: room + 10, y: y), anchor: .leading)
        }
        .frame(width: wordsWidth, height: wordsHeight)
        .accessibilityHidden(true)
    }

    static let widestVerb = verbs.max { $0.count < $1.count } ?? ""

    /// A helper's clock, painted for the same reason as `words`.
    static func clockStrip(_ t: Double) -> some View {
        Canvas { ctx, size in
            ctx.draw(Text(clock(t))
                        .font(Theme.mono(10).monospacedDigit())
                        .foregroundColor(Theme.faint),
                     at: CGPoint(x: 0, y: size.height / 2), anchor: .leading)
        }
        .frame(width: 52, height: 14)
        .accessibilityHidden(true)
    }

    static func verb(at t: Double) -> String { verbs[Int(t / 4) % verbs.count] }

    static func dots(at t: Double) -> String { String(repeating: ".", count: Int(t * 2) % 4) }

    static func clock(_ t: Double) -> String {
        let s = Int(t)
        return s < 60 ? "\(s)s" : "\(s / 60)m \(String(format: "%02d", s % 60))s"
    }
}

/// One live subagent as its own working line under the chat (5 Dec 2026):
/// the working row's glyph rain at a smaller size, the helper's trade and
/// piece of work (`CommChat.helperLine`) and the seconds since the chat
/// first saw it. A click opens its facts (`CommChat.helperFacts`) beneath;
/// a nested helper is indented by its depth.
struct CommHelperRow: View {
    let helper: CommChat.Helper
    @Binding var open: Bool
    /// As `CommWorkingRow.ticking`: paused while the panel is hidden.
    var ticking: Bool = true
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var since = Date()

    private var schedule: AnimationTimelineSchedule {
        AnimationTimelineSchedule(minimumInterval: 1.0 / 12, paused: !ticking)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Button { open.toggle() } label: {
                // Only the painted pieces tick (`CommWorkingRow.words`): the
                // helper's line is laid out once, never per frame.
                HStack(spacing: 8) {
                    TimelineView(schedule) { context in
                        CommWorkingRow.rain(context.date.timeIntervalSince(since),
                                            reduced: reduceMotion, scale: 0.7)
                    }
                    Text(CommChat.helperLine(helper))
                        .font(Theme.mono(11))
                        .foregroundStyle(CommChatLook.cyber.opacity(0.85))
                        .lineLimit(1)
                        .truncationMode(.tail)
                    TimelineView(schedule) { context in
                        CommWorkingRow.clockStrip(context.date.timeIntervalSince(since))
                    }
                    Text(open ? "▾" : "▸")
                        .font(Theme.mono(9))
                        .foregroundStyle(Theme.faint)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .clickable()
            .accessibilityElement(children: .combine)
            .accessibilityLabel("Helper \(CommChat.helperLine(helper)) is working. "
                                + "\(open ? "Hide" : "Show") its details.")
            if open {
                VStack(alignment: .leading, spacing: 3) {
                    ForEach(Array(CommChat.helperFacts(helper).enumerated()), id: \.offset) { _, fact in
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Text(fact.first ?? "")
                                .font(Theme.mono(10))
                                .foregroundStyle(Theme.faint)
                                .frame(width: 78, alignment: .leading)
                            Text(fact.last ?? "")
                                .font(Theme.mono(10))
                                .foregroundStyle(Theme.dim)
                                .textSelection(.enabled)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 8)
                .background(RoundedRectangle(cornerRadius: 8).fill(Theme.raised))
                .overlay(RoundedRectangle(cornerRadius: 8).stroke(Theme.hair, lineWidth: 1))
                .padding(.leading, 18)
            }
        }
        .padding(.leading, CGFloat(min(helper.depth, 3)) * 16)
        .onAppear { since = Date() }
    }
}
