import AppKit
import Combine
import SwiftUI

// Back to the newest message in every chat (`docs/comm-composer.md`, *Jump to
// the newest*). The numbers are `ChatJump`'s, the same on the iPhone; this
// file moves the Mac's scroll view by them and says which chat ⌘↓ is for.

/// The button on the line above the bar of a chat scrolled up: "↓ Newest", or
/// "↓ 2 new" once messages arrived.
struct ChatNewestButton: View {
    @ObservedObject var reader: CommReader

    var body: some View {
        let shape = Capsule(style: .continuous)
        Button { reader.press(via: "button") } label: {
            HStack(spacing: 6) {
                Text(CommChat.newestLabel(unseen: reader.unseen, needsOK: false))
                    .lookFont(.detail, .semibold)
                    .foregroundStyle(Look.accent)
                LookKeys(WindowCommands.glyph(.newestMessage))
                    .accessibilityHidden(true)
            }
            .padding(.leading, 12)
            .padding(.trailing, 6)
            .frame(height: ChatColumn.line)
            .fixedSize()
        }
        .buttonStyle(LookBareStyle(shape: shape))
        .lookGlass(in: shape, interactive: true)
        .help("Newest message · \(WindowCommands.glyph(.newestMessage))")
        .accessibilityLabel(CommChat.newestSpoken(unseen: reader.unseen, needsOK: false))
    }
}

/// Moves a chat to its end: at most `ChatJump.runwayScreens` of it are seen
/// gliding, in the same time from any distance, and every step sets the
/// scroll view's own offset, so what is on screen is always drawn.
@MainActor
final class ChatJumper: NSObject {
    private weak var scroll: NSScrollView?
    private var link: CADisplayLink?
    private var monitor: Any?
    /// Ends the glide where no display link ticks, and the listening after it.
    private var watchdog: Task<Void, Never>?
    private var started = 0.0
    /// How far above the end the glide began. The end is read on every step,
    /// so a message arriving meanwhile is still reached.
    private var runway = 0.0
    private var ended: (Bool) -> Void = { _ in }
    private(set) var running = false
    #if DEBUG
    /// Tests: each offset the glide stood at, with the end it was aimed at.
    var steps: [(at: Double, end: Double)] = []
    #endif

    static func end(_ scroll: NSScrollView) -> Double {
        max(0, Double((scroll.documentView?.frame.height ?? 0) - scroll.contentView.bounds.height))
    }

    static func distance(_ scroll: NSScrollView) -> String {
        let clip = scroll.contentView.bounds
        return ChatJump.distance(offset: Double(clip.origin.y), end: end(scroll),
                                 viewport: Double(clip.height))
    }

    /// `layout` lays the end of the chat out before the first step. `ended`
    /// is told whether the glide arrived, or a wheel or another chat ended it.
    func go(in scroll: NSScrollView, reduced: Bool, layout: () -> Void,
            ended: @escaping (Bool) -> Void) {
        guard !running else { return }
        let from = Double(scroll.contentView.bounds.origin.y)
        self.scroll = scroll
        self.ended = ended
        running = true
        listen()
        layout()
        let end = Self.end(scroll)
        let start = ChatJump.start(offset: from, end: end,
                                   viewport: Double(scroll.contentView.bounds.height),
                                   reduced: reduced)
        runway = max(0, end - start)
        #if DEBUG
        steps = []
        #endif
        guard runway >= 1 else { return arrive() }
        started = CACurrentMediaTime()
        stand(0)
        scroll.window?.contentView?.layoutSubtreeIfNeeded()
        let link = scroll.displayLink(target: self, selector: #selector(tick))
        link.add(to: .main, forMode: .common)
        self.link = link
        watch(after: ChatJump.glideSeconds + 0.05) { [weak self] in self?.arrive() }
    }

    /// Another conversation, or the chat went away.
    func cancel() { stop(landed: false) }

    /// A wheel turned over the chat. What still runs on from before the press
    /// is swallowed; the reader's own turn ends the glide and is theirs.
    func wheel(_ event: NSEvent) -> NSEvent? {
        guard let scroll, event.window === scroll.window,
              scroll.bounds.contains(scroll.convert(event.locationInWindow, from: nil))
        else { return event }
        guard event.momentumPhase.isEmpty else {
            if !running, event.momentumPhase.contains(.ended) { deafen() }
            return nil
        }
        if running { stop(landed: false) } else { deafen() }
        return event
    }

    @objc private func tick() {
        let elapsed = CACurrentMediaTime() - started
        if elapsed >= ChatJump.glideSeconds { arrive() } else { stand(elapsed) }
    }

    private func arrive() {
        guard running else { return }
        scroll?.window?.contentView?.layoutSubtreeIfNeeded()
        stand(ChatJump.glideSeconds)
        stop(landed: true)
    }

    private func stand(_ elapsed: Double) {
        guard let scroll else { return stop(landed: false) }
        let end = Self.end(scroll), clip = scroll.contentView
        let at = max(0, ChatJump.position(elapsed: elapsed, from: end - runway, end: end))
        #if DEBUG
        steps.append((at, end))
        #endif
        clip.scroll(to: NSPoint(x: clip.bounds.origin.x, y: at))
        scroll.reflectScrolledClipView(clip)
    }

    private func stop(landed: Bool) {
        guard running else { return deafen() }
        running = false
        link?.invalidate()
        link = nil
        watchdog?.cancel()
        // A wheel still running on after the landing would pull it away.
        if landed { watch(after: 1.5) { [weak self] in self?.deafen() } } else { deafen() }
        let tell = ended
        ended = { _ in }
        tell(landed)
    }

    private func watch(after seconds: Double, _ act: @escaping @MainActor () -> Void) {
        watchdog?.cancel()
        watchdog = Task { @MainActor in
            try? await Task.sleep(for: .seconds(seconds))
            if !Task.isCancelled { act() }
        }
    }

    private func listen() {
        guard monitor == nil else { return }
        monitor = NSEvent.addLocalMonitorForEvents(matching: .scrollWheel) { [weak self] event in
            guard let self else { return event }
            return MainActor.assumeIsolated { self.wheel(event) }
        }
    }

    private func deafen() {
        if let monitor { NSEvent.removeMonitor(monitor) }
        monitor = nil
    }
}

/// The chats on screen, for the one key that goes to the newest message.
@MainActor
final class ChatNewest {
    static let shared = ChatNewest()

    private struct Held {
        weak var reader: CommReader?
        weak var handle: FieldHandle?
        /// The Chief Agent's column, which gives way to the main pane.
        let column: Bool
        let watching: AnyCancellable
    }

    private var held: [Held] = []
    /// What the key would do moved: the menu gives it back or takes it.
    let changed = PassthroughSubject<Void, Never>()

    func join(_ reader: CommReader, _ handle: FieldHandle, column: Bool) {
        leave(reader)
        let watching = Publishers.Merge3(reader.$atBottom.removeDuplicates(),
                                         handle.$focused.removeDuplicates(),
                                         handle.$wordsAfterCaret.removeDuplicates())
            // Said before it is set; asked after.
            .receive(on: DispatchQueue.main)
            .sink { [weak self] _ in self?.changed.send() }
        held.append(Held(reader: reader, handle: handle, column: column, watching: watching))
        changed.send()
    }

    func leave(_ reader: CommReader) {
        held.removeAll { $0.reader == nil || $0.reader === reader }
        changed.send()
    }

    /// The chat with the caret, where no words stand after it; else the main
    /// pane's, else the column's. Nil where nothing is scrolled up.
    var target: CommReader? {
        if let own = held.first(where: { $0.handle?.focused == true }) {
            guard own.handle?.wordsAfterCaret == false else { return nil }
            return own.reader.flatMap { $0.atBottom ? nil : $0 }
        }
        return (held.filter { !$0.column } + held.filter(\.column))
            .compactMap(\.reader).first { !$0.atBottom }
    }

    var can: Bool { target != nil }

    /// ⌘↓. In any other field it is that field's own.
    func press() {
        if let text = NSApp.keyWindow?.firstResponder as? NSTextView, text.isEditable,
           !(text is CyberNSTextView) {
            text.moveToEndOfDocument(nil)
            return
        }
        target?.press(via: "key")
    }
}
