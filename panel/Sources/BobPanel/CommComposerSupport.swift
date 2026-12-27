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

    /// The unsent messages of every other conversation, newest first.
    static func others(than session: String) -> [(session: String, text: String)] {
        load().filter { $0.key != session }
            .sorted { $0.value.at > $1.value.at }
            .map { ($0.key, $0.value.text) }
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
/// Army's attachments folder first, which Lead Agents may read without a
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

// MARK: holding the place

/// Keeps the words a scrolled-up reader is reading where they are on screen,
/// whatever changes above them or around the pane (22 Dec 2026). Each drawn
/// message carries a `CommPlaceMark`; while the reader is up, the topmost
/// visible one is held at its height in the window (inside an outer scroll,
/// at its place in that scroll's content, so the person's scroll of the
/// column is never fought). Any layout change is undone on the inner scroll
/// just before the frame is committed: no animation, no second frame. A move
/// with nothing resized is the reader's own, and becomes the new place.
@MainActor
final class CommPlaceKeeper {
    /// Whether the reader is scrolled up: only then is the place held.
    var reading: () -> Bool = { false }
    /// A reader scrolled up whose chat has come to rest at the end, whatever
    /// was heard on the way; `behind` when the end has moved on since
    /// (`confirmRest`). Unset before macOS 15.
    var rested: ((_ behind: Bool) -> Void)?

    private final class Held {
        weak var mark: CommPlaceMarkView?
        var y: CGFloat
        init(_ mark: CommPlaceMarkView, _ y: CGFloat) {
            self.mark = mark
            self.y = y
        }
    }

    /// What tells a layout change from a scroll.
    private struct Shape: Equatable {
        var content: CGFloat = 0
        var frame: CGFloat = 0
        var top: CGFloat = 0
        var anchor: CGFloat = 0
    }

    private let marks = NSHashTable<CommPlaceMarkView>.weakObjects()
    private weak var scroll: NSScrollView?
    private var held: [Held] = []
    private var shape = Shape()
    private var correcting = false
    /// A reader the geometry says has reached the end, to be asked again
    /// once the place is put back, with the sizes that were read from
    /// (`whenSettled`).
    private var arrival: (content: CGFloat, frame: CGFloat, then: () -> Void)?
    /// What the last capture saw: at the bottom an idle turn with nothing
    /// moved does no work.
    private var seen: [CGFloat] = []
    /// Whether the reader's own moves have reached the end
    /// (`CommChat.reachedEnd`), and where the chat was last seen.
    private var reachedEnd = false
    private var lastGap: CGFloat = 0
    private var lastTop: CGFloat = 0
    private var boundsWatch: NSObjectProtocol?
    private var commitWatch: CFRunLoopObserver?

    func add(_ mark: CommPlaceMarkView) { marks.add(mark) }

    func attach(_ scroll: NSScrollView) {
        guard self.scroll !== scroll else { return }
        detach()
        self.scroll = scroll
        scroll.contentView.postsBoundsChangedNotifications = true
        boundsWatch = NotificationCenter.default.addObserver(
            forName: NSView.boundsDidChangeNotification, object: scroll.contentView,
            queue: nil) { [weak self] _ in
                MainActor.assumeIsolated { self?.scrolled() }
            }
        // Just before Core Animation commits (its observer is 2000000): the
        // layout is settled here, and nothing of it is on screen yet.
        let watch = CFRunLoopObserverCreateWithHandler(
            nil, CFRunLoopActivity.beforeWaiting.rawValue, true, 1_999_000) { [weak self] _, _ in
                MainActor.assumeIsolated { self?.settle() }
            }
        CFRunLoopAddObserver(CFRunLoopGetMain(), watch, .commonModes)
        commitWatch = watch
    }

    func detach() {
        if let boundsWatch { NotificationCenter.default.removeObserver(boundsWatch) }
        if let commitWatch { CFRunLoopRemoveObserver(CFRunLoopGetMain(), commitWatch, .commonModes) }
        boundsWatch = nil
        commitWatch = nil
        scroll = nil
        held = []
        arrival = nil
        reachedEnd = false
    }

    /// Forget the place: the pane is about to scroll on purpose.
    func release() {
        held = []
        arrival = nil
        reachedEnd = false
    }

    /// The geometry says a reader who was not following has reached the
    /// end. It is read before the place is put back, so content folding
    /// above them reads the same: `arrived` runs after a settle, and only if
    /// the end is still within reach. `content` and `frame` are the heights
    /// that geometry was read with. The scroll view can take them after the
    /// next settle, so the arrival waits until it has them; it is dropped
    /// when it has them and the end is out of reach, when the reader
    /// scrolls, and by `release`.
    func whenSettled(content: CGFloat, frame: CGFloat, _ arrived: @escaping () -> Void) {
        arrival = (content, frame, arrived)
        // A turn of the run loop, in case this one has already settled.
        DispatchQueue.main.async {}
    }

    /// How far the reader is from the end.
    private var gap: CGFloat {
        guard let scroll, let document = scroll.documentView else { return 0 }
        return document.frame.height - scroll.contentView.bounds.maxY
    }

    private func scrolled() {
        guard !correcting else { return }
        let own = measure() == shape
        // A new size alone tells the bounds too, and is no move.
        let at = scroll?.contentView.bounds.origin.y ?? 0
        if own || abs(at - lastTop) > 0.25 {
            reachedEnd = CommChat.reachedEnd(reachedEnd, gap: Double(gap), from: Double(lastGap),
                                             resized: !own)
        }
        lastGap = gap
        lastTop = at
        guard own else { return }
        arrival = nil
        capture()
    }

    private func confirmArrival() {
        guard let waiting = arrival, let scroll, let document = scroll.documentView else { return }
        let clip = scroll.contentView.bounds
        if document.frame.height - clip.maxY <= CommChat.bottomSlack {
            arrival = nil
            DispatchQueue.main.async { waiting.then() }
        } else if abs(document.frame.height - waiting.content) < 1,
                  abs(clip.height - waiting.frame) < 1 {
            arrival = nil
        }
    }

    /// The chat has settled: where it rests decides, so an arrival that was
    /// missed (a message or a resize in the same turn) is put right. Asked
    /// again a turn later, outside the layout pass.
    private func confirmRest() {
        lastGap = gap
        lastTop = scroll?.contentView.bounds.origin.y ?? 0
        guard rested != nil, restsAtEnd else { return }
        DispatchQueue.main.async { [weak self] in
            guard let self, self.restsAtEnd else { return }
            self.rested?(Double(self.gap) > CommChat.bottomSlack)
        }
    }

    private var restsAtEnd: Bool {
        scroll?.window != nil && reading()
            && CommChat.restsAtEnd(gap: Double(gap), reachedEnd: reachedEnd)
    }

    private func settle() {
        guard let scroll, let window = scroll.window else { return }
        defer {
            confirmArrival()
            confirmRest()
        }
        guard reading(), !held.isEmpty else {
            let now = [scroll.documentView?.frame.height ?? 0, scroll.contentView.bounds.height,
                       scroll.contentView.bounds.origin.y, top(of: scroll)]
            if held.isEmpty || now != seen {
                capture()
                seen = now
            }
            return
        }
        window.contentView?.layoutSubtreeIfNeeded()
        guard let kept = held.first(where: { $0.mark?.window != nil }), let mark = kept.mark else {
            capture()
            return
        }
        let moved = top(of: mark) - kept.y
        if abs(moved) > 0.25 {
            let clip = scroll.contentView
            let end = max(0, (scroll.documentView?.frame.height ?? 0) - clip.bounds.height)
            let flipped = scroll.documentView?.isFlipped ?? true
            let wanted = clip.bounds.origin.y + (flipped ? moved : -moved)
            let to = min(end, max(0, wanted))
            correcting = true
            clip.scroll(to: NSPoint(x: clip.bounds.origin.x, y: to))
            scroll.reflectScrolledClipView(clip)
            window.contentView?.layoutSubtreeIfNeeded()
            correcting = false
            // No room to correct near an end: hold what was possible.
            if abs(to - wanted) > 0.25 {
                capture()
                return
            }
        }
        shape = measure()
    }

    /// Hold what is on screen now: the messages from the top of the view
    /// down, then the one the top cuts through.
    private func capture() {
        guard let scroll else { return }
        let ceiling = top(of: scroll)
        let floor = ceiling + scroll.frame.height
        let visible = marks.allObjects.filter { $0.window != nil && $0.isDescendant(of: scroll) }
            .map { (mark: $0, y: top(of: $0), height: $0.bounds.height) }
            .filter { $0.y < floor && $0.y + $0.height > ceiling }
            .sorted { $0.y < $1.y }
        let ordered = visible.filter { $0.y >= ceiling - 0.5 } + visible.filter { $0.y < ceiling - 0.5 }
        held = ordered.map { Held($0.mark, $0.y) }
        shape = measure()
    }

    private func measure() -> Shape {
        guard let scroll, let document = scroll.documentView else { return Shape() }
        var out = Shape(content: document.frame.height, frame: scroll.contentView.bounds.height,
                        top: top(of: scroll))
        if let mark = held.first(where: { $0.mark?.window != nil })?.mark {
            out.anchor = mark.convert(mark.bounds, to: document).minY
        }
        return out
    }

    /// A view's top, measured downwards in the frame of reference.
    private func top(of view: NSView) -> CGFloat {
        guard let reference = scroll?.enclosingScrollView?.documentView
                ?? scroll?.window?.contentView else { return 0 }
        let rect = view.convert(view.bounds, to: reference)
        return reference.isFlipped ? rect.minY : reference.bounds.height - rect.maxY
    }
}

/// Behind one message: where it is, for `CommPlaceKeeper`. Takes no press.
final class CommPlaceMarkView: NSView {
    override func hitTest(_ point: NSPoint) -> NSView? { nil }
}

struct CommPlaceMark: NSViewRepresentable {
    let keeper: CommPlaceKeeper

    func makeNSView(context: Context) -> CommPlaceMarkView {
        let view = CommPlaceMarkView()
        keeper.add(view)
        return view
    }

    func updateNSView(_ view: CommPlaceMarkView, context: Context) { keeper.add(view) }
}

/// Inside the conversation's scroll content: hands the keeper its scroll view.
struct CommPlaceProbe: NSViewRepresentable {
    let keeper: CommPlaceKeeper

    final class View: NSView {
        var keeper: CommPlaceKeeper?
        override func hitTest(_ point: NSPoint) -> NSView? { nil }
        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            if window == nil {
                keeper?.detach()
            } else {
                join()
            }
        }
        override func layout() {
            super.layout()
            join()
        }
        private func join() {
            if window != nil, let scroll = enclosingScrollView { keeper?.attach(scroll) }
        }
    }

    func makeNSView(context: Context) -> View {
        let view = View()
        view.keeper = keeper
        return view
    }

    func updateNSView(_ view: View, context: Context) { view.needsLayout = true }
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
    let keeper: CommPlaceKeeper
    let follow: () -> Void

    /// The rule and its geometry are the chat's shared one, on both apps.
    typealias Spot = CommChat.BottomSpot
    typealias Step = CommChat.BottomStep

    func body(content: Content) -> some View {
        if #available(macOS 15, *) {
            content.onScrollGeometryChange(for: Spot.self) { g in
                Spot(height: Double(g.contentSize.height),
                     gap: Double(g.contentSize.height - (g.contentOffset.y + g.containerSize.height)),
                     frame: Double(g.containerSize.height))
            } action: { old, new in
                switch Self.step(old: old, new: new, following: atBottom) {
                case .follow:
                    follow()
                case .reader(let bottom):
                    if bottom, !atBottom {
                        keeper.whenSettled(content: new.height, frame: new.frame) {
                            atBottom = true
                            if unseen != 0 { unseen = 0 }
                        }
                        return
                    }
                    if bottom != atBottom { atBottom = bottom }
                    if bottom, unseen != 0 { unseen = 0 }
                case .stay:
                    break
                }
            }
            // The arrival above is only the quick way: once the chat has
            // settled, where it rests decides.
            .onAppear {
                keeper.rested = { behind in
                    guard !atBottom else { return }
                    atBottom = true
                    if unseen != 0 { unseen = 0 }
                    if behind { follow() }
                }
            }
            // The closure holds this view, and so the keeper: let it go.
            .onDisappear { keeper.rested = nil }
        } else {
            content
        }
    }

    static func step(old: Spot, new: Spot, following: Bool) -> Step {
        CommChat.bottomStep(old: old, new: new, following: following)
    }
}

// MARK: working

/// The chat's sign of life while the session works (5 Dec 2026): a verb
/// that changes every few seconds and the seconds since the work began.
/// The glyph-rain box that once sat to its left was dropped (7 Dec 2026).
///
/// Since 19 Dec 2026 it names the step under way when there is one
/// (`CommChat.liveStep`): "Read · CommChat.swift", then "step 7 · 1m 42s"
/// counted from the person's message. The verb stays for the moment before
/// the first tool call.
struct CommWorkingRow: View {
    let name: String
    var step: CommChat.LiveStep = CommChat.LiveStep(line: "", count: 0, since: 0)
    /// Gate the redraw on panel visibility: `TimelineView` does not stop
    /// because the window is ordered out (`client.visible`).
    var ticking: Bool = true
    @State private var since = Date()

    /// When the turn began: the person's message, else when the row appeared.
    private var start: Date {
        step.since > 0 ? Date(timeIntervalSince1970: step.since) : since
    }

    static let verbs = ["working", "thinking", "decrypting", "tracing", "compiling", "reading the board"]

    /// A tick paints and never lays out (6 Dec 2026). The row sits inside the
    /// chat's eager stack, and a `Text` whose words changed twelve times a
    /// second — the dots, the clock — re-measured the whole window on every
    /// tick: every bubble's markdown and the composer, with the panel's main
    /// thread busy two thirds of the time while the chat watched an agent
    /// work. The words are drawn into a fixed-size `Canvas`, whose layout is
    /// its frame and nothing it draws.
    /// The dots change twice a second and the clock once, so that is how
    /// often it ticks: even a painted tick has SwiftUI look the window over
    /// (twelve a second were half a core, 26 Dec 2026).
    static let tick: TimeInterval = 0.5
    static let wordsWidth: CGFloat = 220
    static let wordsHeight: CGFloat = 16

    var body: some View {
        Group {
            if step.line.isEmpty {
                TimelineView(AnimationTimelineSchedule(minimumInterval: Self.tick, paused: !ticking)) { context in
                    Self.words(context.date.timeIntervalSince(start))
                }
            } else {
                // The line is laid out once per step; only the clock paints.
                HStack(spacing: 10) {
                    CommCaret(size: 11)
                    Text(step.line)
                        .font(Theme.mono(11))
                        .foregroundStyle(CommChatLook.cyber.opacity(0.9))
                        .lineLimit(1)
                        .truncationMode(.middle)
                    TimelineView(AnimationTimelineSchedule(minimumInterval: Self.tick, paused: !ticking)) { context in
                        Self.stepStrip(count: step.count, t: context.date.timeIntervalSince(start))
                    }
                }
            }
        }
        .padding(.top, 4)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(step.line.isEmpty ? "\(name) is working"
                            : "\(name) is working: \(step.line), \(CommChat.stepCount(step.count))")
        .onAppear { since = Date() }
    }

    /// "step 7 · 1m 42s", painted, in a fixed frame wide enough for
    /// "step 999 · 59m 59s".
    static let stepStripWidth: CGFloat = 130

    static func stepStrip(count: Int, t: Double) -> some View {
        Canvas { ctx, size in
            ctx.draw(Text("step \(count) · \(clock(t))")
                        .font(Theme.mono(10).monospacedDigit())
                        .foregroundColor(Theme.faint),
                     at: CGPoint(x: 0, y: size.height / 2), anchor: .leading)
        }
        .frame(width: stepStripWidth, height: 14)
        .accessibilityHidden(true)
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

// MARK: where the chat stands

/// The chat's state at a glance (19 Dec 2026), on top of every chat pane:
/// a pill with a dot and the phase's word (`CommChat.phaseWord`), its
/// detail beside it, and under it a thin line that sweeps while the agent
/// works and holds the alarm colour while it waits on a person.
struct CommPhaseBar: View {
    let phase: CommChat.Phase
    let detail: String
    var ticking: Bool = true
    /// *Clear chat…*, in the `···` at the end; nil draws no `···`.
    var clear: (() -> Void)? = nil
    var name = ""
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    static func tint(_ phase: CommChat.Phase) -> Color {
        switch phase {
        case .working, .starting: return CommChatLook.cyber
        case .needsYou: return Theme.needsYou
        case .yourTurn: return CommChatLook.turn
        case .ended: return Theme.faint
        }
    }

    var body: some View {
        let tint = Self.tint(phase)
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                HStack(spacing: 7) {
                    Circle()
                        .fill(phase == .ended ? Color.clear : tint)
                        .overlay(Circle().stroke(tint, lineWidth: 1.5))
                        .frame(width: 7, height: 7)
                    Text(CommChat.phaseWord(phase))
                        .font(Theme.mono(10, weight: .bold))
                        .foregroundStyle(tint)
                    if !detail.isEmpty {
                        Text(detail)
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.dim)
                            .lineLimit(1)
                            .truncationMode(.tail)
                    }
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 4)
                .modifier(PhasePillLook(tint: tint, needsYou: phase == .needsYou))
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(detail.isEmpty ? CommChat.phaseWord(phase).capitalized
                                    : "\(CommChat.phaseWord(phase).capitalized), \(detail)")
                Spacer(minLength: 0)
                if let clear { more(clear) }
            }
            .padding(.horizontal, 18)
            .padding(.vertical, 6)
            sweep(tint)
        }
    }

    private func more(_ clear: @escaping () -> Void) -> some View {
        Menu {
            Button("Clear chat…", role: .destructive, action: clear)
        } label: {
            Image(systemName: "ellipsis")
                .foregroundStyle(Look.muted)
                .frame(width: Look.Size.small, height: Look.Size.small)
                .contentShape(Rectangle())
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .clickable()
        .accessibilityLabel("More for \(name)")
    }

    /// Two points: a moving glow while working (still under Reduce Motion
    /// or a hidden panel), solid while waiting, nothing otherwise. Played by
    /// Core Animation (`LayerLoop`), never by the window's own layout.
    @ViewBuilder
    private func sweep(_ tint: Color) -> some View {
        switch phase {
        case .working where !reduceMotion:
            LayerLoop(kind: .sweep, tint: tint, moving: ticking)
                .frame(height: 2)
        case .working:
            Rectangle().fill(tint.opacity(0.6)).frame(height: 2)
        case .needsYou:
            Rectangle().fill(tint).frame(height: 2)
        default:
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
    }
}

/// The receipt under a finished exchange's last reply (`CommChat.receipts`):
/// "✓ Finished 14:32 · 3m 05s · 12 steps", quiet, so scrolling back every
/// turn has a visible end.
struct CommReceiptRow: View {
    let text: String

    var body: some View {
        Text(text)
            .font(Theme.mono(10))
            .foregroundStyle(CommChatLook.turn.opacity(0.85))
            .padding(.top, 2)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityLabel(text.replacingOccurrences(of: "✓ ", with: ""))
    }
}

/// One live subagent as its own working line under the chat (5 Dec 2026):
/// the helper's trade and
/// piece of work (`CommChat.helperLine`) and the seconds since the chat
/// first saw it. A click opens its facts (`CommChat.helperFacts`) beneath;
/// a nested helper is indented by its depth.
struct CommHelperRow: View {
    let helper: CommChat.Helper
    @Binding var open: Bool
    /// As `CommWorkingRow.ticking`: paused while the panel is hidden.
    var ticking: Bool = true
    @State private var since = Date()

    private var schedule: AnimationTimelineSchedule {
        AnimationTimelineSchedule(minimumInterval: CommWorkingRow.tick, paused: !ticking)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Button { open.toggle() } label: {
                // Only the painted pieces tick (`CommWorkingRow.words`): the
                // helper's line is laid out once, never per frame.
                HStack(spacing: 8) {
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

/// The phase pill: a glass capsule where glass is on (tinted only while the
/// agent needs the person), the tinted outline it always was where it is off.
private struct PhasePillLook: ViewModifier {
    let tint: Color
    let needsYou: Bool

    func body(content: Content) -> some View {
        GlassReader { on in
            if on {
                content.glassOnly(in: Capsule(style: .continuous),
                                  tint: needsYou ? .needsYou : .none)
            } else {
                content
                    .background(Capsule().fill(tint.opacity(0.10)))
                    .overlay(Capsule().stroke(tint.opacity(0.7), lineWidth: 1))
            }
        }
    }
}
