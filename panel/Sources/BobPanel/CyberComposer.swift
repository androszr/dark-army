import AppKit
import SwiftUI

/// The cyber composer on the Mac (5 Dec 2026,
/// `plans/2026-12-05-comm-cyber-composer.md`): the hosted terminal's cyber
/// cursor in the chat's field, every typed letter decrypting before it
/// settles, and on send the terminal's Enter episode over the whole dock.
/// The rules are `CyberField`'s (byte-equal with the phone); the ink and the
/// glyph drawing are the terminal's own (`CyberLook`, `CyberGlyph`).
///
/// The field is a real `NSTextView`, so typing, dictation, selection and
/// VoiceOver behave as before; its insertion point is clear and a layer
/// above it, which takes no click, draws the block caret and the glyphs.
/// Return sends; Shift- or Option-Return types a new line.

/// An `NSTextView` that sends on Return.
final class CyberNSTextView: NSTextView {
    var onSubmit: () -> Void = {}
    var onFocus: (Bool) -> Void = { _ in }
    /// Escape, offered before the panel's key monitor reads it as "back out"
    /// (`KeyMonitor`): true when the composer took it (a popover put away, a
    /// running turn stopped), so the press goes no further.
    var onEscape: () -> Bool = { false }
    /// A click in the field or an edit of it: the person is here
    /// (`CommEngagement`).
    var onEngage: () -> Void = {}
    /// Every edit, typed or pasted or dictated. Called from `didChangeText`
    /// itself, not from the delegate's `textDidChange`: that notification
    /// never reached the coordinator once the view fell back to TextKit 1,
    /// so the binding stayed empty and the next SwiftUI update wrote the
    /// empty draft back over the typed words.
    var onChange: () -> Void = {}
    /// The session's working folder (`Agent.cwd`): a dropped or pasted file
    /// inside it is named relative, by the terminal's rule.
    var dropFolder = ""
    var dropScope: String?

    override func mouseDown(with event: NSEvent) {
        onEngage()
        super.mouseDown(with: event)
    }

    override func didChangeText() {
        super.didChangeText()
        onEngage()
        onChange()
    }

    override func becomeFirstResponder() -> Bool {
        let ok = super.becomeFirstResponder()
        if ok { onFocus(true) }
        return ok
    }

    // A file, a screenshot or an image dropped or pasted in becomes its path
    // (`CommDrop`), as a terminal types a dragged file's path.

    override var acceptableDragTypes: [NSPasteboard.PasteboardType] {
        super.acceptableDragTypes + CommDrop.pasteTypes
    }

    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        CommDrop.holdsAttachment(sender.draggingPasteboard) ? .copy : super.draggingEntered(sender)
    }

    override func draggingUpdated(_ sender: NSDraggingInfo) -> NSDragOperation {
        CommDrop.holdsAttachment(sender.draggingPasteboard) ? .copy : super.draggingUpdated(sender)
    }

    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        let pb = sender.draggingPasteboard
        guard CommDrop.holdsAttachment(pb) else { return super.performDragOperation(sender) }
        let at = characterIndexForInsertion(at: convert(sender.draggingLocation, from: nil))
        window?.makeFirstResponder(self)
        Task { @MainActor in
            let text = await CommDrop.text(from: pb, folder: self.dropFolder,
                                           scope: self.dropScope)
            guard !text.isEmpty else { return }
            self.insertPath(text, at: at)
        }
        return true
    }

    override func paste(_ sender: Any?) {
        let pb = NSPasteboard.general
        // Words on the clipboard paste as words, even beside a file.
        guard pb.availableType(from: [.string]) == nil, CommDrop.holdsAttachment(pb) else {
            super.paste(sender)
            return
        }
        let at = selectedRange()
        Task { @MainActor in
            let text = await CommDrop.text(from: pb, folder: self.dropFolder,
                                           scope: self.dropScope)
            guard !text.isEmpty else { return }
            self.insertPath(text, at: at.location, replacing: at.length)
        }
    }

    /// Put `text` at `at`, a space either side where a word would touch it
    /// (`CommDrop.spaced`, the rule the dock's drop uses too).
    func insertPath(_ text: String, at: Int, replacing: Int = 0) {
        let whole = string as NSString
        let at = min(max(0, at), whole.length)
        let length = min(replacing, whole.length - at)
        let end = at + length
        let before = at > 0
            ? Character(whole.substring(with: whole.rangeOfComposedCharacterSequence(at: at - 1)))
            : nil
        let after = end < whole.length
            ? Character(whole.substring(with: whole.rangeOfComposedCharacterSequence(at: end)))
            : nil
        let piece = CommDrop.spaced(text, before: before, after: after)
        insertText(piece, replacementRange: NSRange(location: at, length: length))
    }

    override func resignFirstResponder() -> Bool {
        let ok = super.resignFirstResponder()
        if ok { onFocus(false) }
        return ok
    }
}

struct CyberTextFieldMac: NSViewRepresentable {
    @Binding var text: String
    var placeholder: String
    @Binding var focused: Bool
    var busy: Bool = false
    var sentAt: Double? = nil
    var font: NSFont = NSFont.systemFont(ofSize: 13)
    var textColor: NSColor = .labelColor
    var placeholderColor: NSColor = .secondaryLabelColor
    var fill: NSColor = .textBackgroundColor
    var maxLines: Int = 8
    var accessibilityLabel: String = "Message"
    /// The session's working folder, for drops and pastes (`CommDrop`).
    var dropFolder: String = ""
    /// The chat a dropped picture's `[image-N]` token belongs to
    /// (`CommImageRefs`); nil types the path itself.
    var dropScope: String? = nil
    var onSubmit: () -> Void = {}
    /// ↑ ↓ Tab Return Escape, offered before the field acts on them: true
    /// when taken (completion, recalling the last message, Stop).
    var onKey: (CyberKey) -> Bool = { _ in false }
    /// The person clicked in the field or edited it.
    var onEngage: () -> Void = {}
    /// Where the caret is, as a UTF-16 offset, on every selection change —
    /// so a drop beside the field can land there (`CommDrop.inserting`).
    var onCaret: (Int) -> Void = { _ in }

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeNSView(context: Context) -> CyberFieldNSView {
        let view = CyberFieldNSView()
        view.textView.delegate = context.coordinator
        context.coordinator.view = view
        apply(to: view, context: context)
        view.textView.string = text
        return view
    }

    #if DEBUG
    /// Tests: how many times SwiftUI updated the field (`CommChatRedrawTests`).
    @MainActor static var updates = 0
    #endif

    func updateNSView(_ view: CyberFieldNSView, context: Context) {
        #if DEBUG
        Self.updates += 1
        #endif
        let coordinator = context.coordinator
        coordinator.parent = self
        // What the placeholder and the overlay draw from: when none of it
        // moved — a frame that re-ran the composer for nothing it shows —
        // neither is touched (the overlay's own timer keeps the caret
        // breathing).
        let seen = Coordinator.Seen(text: text, focused: focused, busy: busy, sentAt: sentAt)
        let moved = coordinator.seen != seen
        coordinator.seen = seen
        apply(to: view, context: context)
        if sentAt != coordinator.lastSentAt {
            coordinator.lastSentAt = sentAt
            if let sentAt { view.overlay.scatter(at: sentAt) }
        }
        if view.textView.string != text {
            let old = view.textView.string
            view.textView.string = text
            view.overlay.typed(old: old, new: text)
            view.invalidateIntrinsicContentSize()
        }
        if moved { view.refreshPlaceholder() }
        // Push the binding to AppKit only when the binding itself moved. A
        // click makes the text view first responder at once but reaches the
        // binding a runloop later (`onFocus`); an update in between saw
        // "focused false, caret here", resigned the caret, and the two then
        // chased each other — the composer's glow and the whole panel (its
        // key monitor hangs off `onInputFocus`) flickering while typing.
        if focused != coordinator.lastFocused {
            coordinator.lastFocused = focused
            let isFirst = view.window?.firstResponder === view.textView
            if focused, !isFirst, let window = view.window {
                DispatchQueue.main.async { window.makeFirstResponder(view.textView) }
            } else if !focused, isFirst, let window = view.window {
                DispatchQueue.main.async { window.makeFirstResponder(nil) }
            }
        }
        if moved { view.overlay.wake() }
    }

    func sizeThatFits(_ proposal: ProposedViewSize, nsView view: CyberFieldNSView,
                      context: Context) -> CGSize? {
        let width = proposal.width ?? 320
        // SwiftUI also probes with zero and infinite widths; measure those at
        // the width the field really has, never at a 10-point column.
        let real = view.bounds.width > 0 ? view.bounds.width : 320
        let measure = width.isFinite && width > 40 ? width : real
        return CGSize(width: width, height: view.fittingHeight(width: measure))
    }

    private func apply(to view: CyberFieldNSView, context: Context) {
        let tv = view.textView
        if tv.font != font {
            tv.font = font
            view.forgetMeasure()
        }
        // Setting the colour re-attributes and re-lays the whole text, so
        // only when it changed — not on every keystroke's update.
        if tv.textColor != textColor { tv.textColor = textColor }
        if tv.insertionPointColor != .clear { tv.insertionPointColor = .clear }
        if tv.accessibilityLabel() != accessibilityLabel { tv.setAccessibilityLabel(accessibilityLabel) }
        tv.dropFolder = dropFolder
        tv.dropScope = dropScope
        tv.onSubmit = { context.coordinator.parent.onSubmit() }
        tv.onEscape = { context.coordinator.parent.onKey(.escape) }
        tv.onEngage = { context.coordinator.parent.onEngage() }
        tv.onChange = { [weak coordinator = context.coordinator] in coordinator?.edited() }
        tv.onFocus = { isFocused in
            DispatchQueue.main.async {
                if context.coordinator.parent.focused != isFocused {
                    context.coordinator.parent.focused = isFocused
                }
                view.refreshPlaceholder()
                view.overlay.wake()
            }
        }
        if view.placeholder.stringValue != placeholder { view.placeholder.stringValue = placeholder }
        if view.placeholder.font != font { view.placeholder.font = font }
        if view.placeholder.textColor != placeholderColor { view.placeholder.textColor = placeholderColor }
        if view.maxLines != maxLines {
            view.maxLines = maxLines
            view.forgetMeasure()
        }
        view.overlay.busy = busy
        view.overlay.fill = fill
    }

    final class Coordinator: NSObject, NSTextViewDelegate {
        var parent: CyberTextFieldMac
        weak var view: CyberFieldNSView?
        var lastSentAt: Double?
        /// The binding's focus as the last update saw it: AppKit is told
        /// only when the binding itself moves, never because it lags.
        var lastFocused: Bool
        /// The inputs the placeholder and the overlay draw from, as the last
        /// update saw them; nil before the first.
        struct Seen: Equatable {
            var text: String
            var focused: Bool
            var busy: Bool
            var sentAt: Double?
        }
        var seen: Seen?

        init(_ parent: CyberTextFieldMac) {
            self.parent = parent
            self.lastSentAt = parent.sentAt
            // A field born focused takes the caret on its first update.
            self.lastFocused = false
        }

        func edited() {
            guard let view else { return }
            let old = parent.text
            let new = view.textView.string
            parent.text = new
            view.overlay.typed(old: old, new: new)
            view.refreshPlaceholder()
            view.invalidateIntrinsicContentSize()
            view.revealCaret()
        }

        // `System.Notification`, never bare `Notification`: this module has
        // its own `Notification` model, and a delegate method declared
        // against it compiles and is never called.
        func textViewDidChangeSelection(_ notification: System.Notification) {
            view?.overlay.needsDisplay = true
            if let tv = view?.textView { parent.onCaret(tv.selectedRange().location) }
        }

        func textView(_ textView: NSTextView, doCommandBy selector: Selector) -> Bool {
            switch selector {
            case #selector(NSResponder.moveUp(_:)): return parent.onKey(.up)
            case #selector(NSResponder.moveDown(_:)): return parent.onKey(.down)
            case #selector(NSResponder.insertTab(_:)): return parent.onKey(.tab)
            case #selector(NSResponder.cancelOperation(_:)): return parent.onKey(.escape)
            case #selector(NSResponder.insertNewline(_:)):
                if parent.onKey(.enter) { return true }
            default: return false
            }
            let flags = NSApp.currentEvent?.modifierFlags ?? []
            if flags.contains(.shift) || flags.contains(.option) {
                textView.insertNewlineIgnoringFieldEditor(nil)
                return true
            }
            parent.onSubmit()
            return true
        }
    }
}

/// The container: the text view, its placeholder and the layer above both.
///
/// The text view sits in a borderless scroll view: the field grows a line at
/// a time up to `maxLines`, and past that the words scroll inside it, the
/// caret's line kept in sight — a long message is never typed blind.
final class CyberFieldNSView: NSView {
    let textView: CyberNSTextView
    let scrollView = NSScrollView()
    let placeholder = NSTextField(labelWithString: "")
    let overlay = CyberFieldOverlay()
    var maxLines = 8

    override var isFlipped: Bool { true }

    override init(frame: NSRect) {
        textView = CyberNSTextView(frame: .zero)
        super.init(frame: frame)
        textView.drawsBackground = false
        textView.isRichText = false
        textView.allowsUndo = true
        textView.textContainerInset = .zero
        textView.textContainer?.lineFragmentPadding = 0
        textView.textContainer?.widthTracksTextView = true
        textView.isVerticallyResizable = true
        textView.isHorizontallyResizable = false
        textView.autoresizingMask = [.width]
        textView.minSize = .zero
        textView.maxSize = NSSize(width: CGFloat.greatestFiniteMagnitude,
                                  height: CGFloat.greatestFiniteMagnitude)
        scrollView.drawsBackground = false
        scrollView.borderType = .noBorder
        scrollView.hasVerticalScroller = true
        scrollView.hasHorizontalScroller = false
        scrollView.autohidesScrollers = true
        scrollView.scrollerStyle = .overlay
        scrollView.verticalScrollElasticity = .none
        scrollView.documentView = textView
        scrollView.contentView.postsBoundsChangedNotifications = true
        NotificationCenter.default.addObserver(
            self, selector: #selector(scrolled), name: NSView.boundsDidChangeNotification,
            object: scrollView.contentView)
        textView.isAutomaticQuoteSubstitutionEnabled = false
        textView.isAutomaticDashSubstitutionEnabled = false
        placeholder.isBezeled = false
        placeholder.drawsBackground = false
        placeholder.isEditable = false
        placeholder.isSelectable = false
        placeholder.setAccessibilityElement(false)
        overlay.host = self
        scratchLayout.addTextContainer(scratchContainer)
        scratchStorage.addLayoutManager(scratchLayout)
        addSubview(scrollView)
        addSubview(placeholder)
        addSubview(overlay)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

    deinit { NotificationCenter.default.removeObserver(self) }

    /// The words scrolled inside the field: the caret and the decrypting
    /// letters move with them.
    @objc private func scrolled() { overlay.needsDisplay = true }

    /// Bring the caret's line into sight — after typing, and after the field
    /// changed height under it.
    func revealCaret() {
        textView.scrollRangeToVisible(textView.selectedRange())
    }

    var lineHeight: CGFloat {
        let font = textView.font ?? NSFont.systemFont(ofSize: 13)
        return (textView.layoutManager?.defaultLineHeight(for: font) ?? font.pointSize * 1.25).rounded(.up)
    }

    /// Remembered per font: every SwiftUI layout pass asks for the field's
    /// height, and measuring "M" and the line height each time was most of
    /// what a pass spent here (6 Dec 2026).
    var cell: CGSize {
        let font = textView.font ?? NSFont.systemFont(ofSize: 13)
        if let held = cellMemo, held.font == font { return held.size }
        let size = CGSize(width: ("M" as NSString).size(withAttributes: [.font: font]).width * 0.75,
                          height: lineHeight)
        cellMemo = (font, size)
        return size
    }

    private var cellMemo: (font: NSFont, size: CGSize)?

    /// The height the words need at `width`, measured on a scratch copy of
    /// the text and remembered per (words, width). Measuring on the live
    /// text view re-wrapped what is on screen at every width SwiftUI probed
    /// — several full layouts per keystroke, and the visible text jumping.
    /// A few widths are held: SwiftUI probes more than one per pass, and a
    /// single remembered width missed on every alternate probe.
    func fittingHeight(width: CGFloat) -> CGFloat {
        let size = cell
        let inner = max(10, width - size.width - 2)
        let text = textView.string
        if measuredText != text {
            measuredText = text
            measured.removeAll(keepingCapacity: true)
        }
        if let held = measured[inner] { return held }
        let font = textView.font ?? NSFont.systemFont(ofSize: 13)
        scratchContainer.containerSize = NSSize(width: inner, height: .greatestFiniteMagnitude)
        scratchStorage.setAttributedString(NSAttributedString(string: text, attributes: [.font: font]))
        scratchLayout.ensureLayout(for: scratchContainer)
        let used = scratchLayout.usedRect(for: scratchContainer).height
        let line = size.height
        let most = line * CGFloat(maxLines)
        let height = min(max(used, line), most).rounded(.up)
        if measured.count >= 4 { measured.removeAll(keepingCapacity: true) }
        measured[inner] = height
        return height
    }

    func forgetMeasure() {
        measured.removeAll()
        measuredText = nil
        cellMemo = nil
    }

    private var measuredText: String?
    private var measured: [CGFloat: CGFloat] = [:]
    private let scratchStorage = NSTextStorage()
    private let scratchLayout = NSLayoutManager()
    private let scratchContainer: NSTextContainer = {
        let tc = NSTextContainer(size: NSSize(width: 10, height: CGFloat.greatestFiniteMagnitude))
        tc.lineFragmentPadding = 0
        return tc
    }()

    override func layout() {
        super.layout()
        let inner = max(10, bounds.width - cell.width - 2)
        let height = max(bounds.height, lineHeight)
        let resized = scrollView.frame.size != NSSize(width: inner, height: height)
        scrollView.frame = NSRect(x: 0, y: 0, width: inner, height: height)
        textView.minSize = NSSize(width: inner, height: height)
        textView.textContainer?.containerSize = NSSize(width: inner, height: .greatestFiniteMagnitude)
        textView.sizeToFit()
        if resized { revealCaret() }
        overlay.frame = bounds.insetBy(dx: -8, dy: -6)
        refreshPlaceholder()
    }

    var hasCaret: Bool { window?.firstResponder === textView && window?.isKeyWindow == true }

    /// The window whose key changes this field follows. The caret is drawn
    /// only in the key window (`hasCaret`), and the field holds the first
    /// responder across a Cmd-Tab or another window taking key — so no
    /// focus change and no SwiftUI update (the composer is skipped when
    /// nothing about it moved) would ever restart the caret's breath or
    /// move the placeholder back. The window's own key changes do.
    private weak var keyWatched: NSWindow?

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        guard window !== keyWatched else { return }
        let center = NotificationCenter.default
        if let old = keyWatched {
            center.removeObserver(self, name: NSWindow.didBecomeKeyNotification, object: old)
            center.removeObserver(self, name: NSWindow.didResignKeyNotification, object: old)
        }
        keyWatched = window
        if let now = window {
            center.addObserver(self, selector: #selector(keyChanged),
                               name: NSWindow.didBecomeKeyNotification, object: now)
            center.addObserver(self, selector: #selector(keyChanged),
                               name: NSWindow.didResignKeyNotification, object: now)
        }
    }

    /// The window took or gave up key: the caret appears or goes, so the
    /// placeholder shifts and the overlay starts or stops its clock.
    @objc private func keyChanged() {
        refreshPlaceholder()
        overlay.wake()
    }

    func refreshPlaceholder() {
        placeholder.isHidden = !textView.string.isEmpty || overlay.scattering
        let shift = hasCaret ? cell.width + 4 : 0
        placeholder.frame = NSRect(x: shift, y: 0, width: max(0, bounds.width - shift), height: lineHeight)
    }

    /// Each letter's UTF-16 range in `text`, in order, walked once per text
    /// and remembered: a letter's box is then found without counting from
    /// the start of the words (which made a send's scatter and every
    /// decrypting frame quadratic in the message's length).
    func letterRanges(_ text: String) -> [NSRange] {
        if let held = letters, held.text == text { return held.ranges }
        var ranges: [NSRange] = []
        var at = 0
        for letter in text {
            let length = letter.utf16.count
            ranges.append(NSRange(location: at, length: length))
            at += length
        }
        letters = (text, ranges)
        return ranges
    }

    private var letters: (text: String, ranges: [NSRange])?

    /// A letter's box in the overlay's coordinates.
    func rect(ofCharacter index: Int, in text: String) -> CGRect? {
        let ranges = letterRanges(text)
        guard index >= 0, index < ranges.count else { return nil }
        return rect(of: ranges[index])
    }

    /// The box of a UTF-16 range (one letter) in the overlay's coordinates.
    func rect(of range: NSRange) -> CGRect? {
        guard let lm = textView.layoutManager, let tc = textView.textContainer else { return nil }
        let glyphs = lm.glyphRange(forCharacterRange: range, actualCharacterRange: nil)
        guard glyphs.length > 0 else { return nil }
        var r = lm.boundingRect(forGlyphRange: glyphs, in: tc)
        r.origin.x += textView.textContainerOrigin.x
        r.origin.y += textView.textContainerOrigin.y
        guard textView.visibleRect.intersects(r) else { return nil }
        return textView.convert(r, to: overlay)
    }

    /// The block caret's box in the overlay's coordinates, or nil.
    func caretBox() -> CGRect? {
        guard hasCaret, let lm = textView.layoutManager, let tc = textView.textContainer else { return nil }
        let location = textView.selectedRange().location + textView.selectedRange().length
        let c = cell
        var origin = CGPoint.zero
        let length = (textView.string as NSString).length
        if length == 0 {
            origin = CGPoint(x: 0, y: 0)
        } else if location >= length {
            let last = lm.glyphIndexForCharacter(at: length - 1)
            let lineRect = lm.lineFragmentRect(forGlyphAt: last, effectiveRange: nil)
            let box = lm.boundingRect(forGlyphRange: NSRange(location: last, length: 1), in: tc)
            if (textView.string as NSString).character(at: length - 1) == 10 {
                origin = CGPoint(x: 0, y: lineRect.maxY)
            } else {
                origin = CGPoint(x: box.maxX, y: lineRect.minY)
            }
        } else {
            let glyph = lm.glyphIndexForCharacter(at: location)
            let lineRect = lm.lineFragmentRect(forGlyphAt: glyph, effectiveRange: nil)
            let box = lm.boundingRect(forGlyphRange: NSRange(location: glyph, length: 1), in: tc)
            origin = CGPoint(x: box.minX, y: lineRect.minY)
        }
        let r = CGRect(x: origin.x + textView.textContainerOrigin.x,
                       y: origin.y + textView.textContainerOrigin.y,
                       width: c.width, height: c.height)
        // Scrolled out of the field's window: no caret drawn over the dock.
        guard textView.visibleRect.insetBy(dx: -c.width, dy: -1).contains(r) else { return nil }
        return textView.convert(r, to: overlay)
    }
}

/// The layer that draws the cyber caret, the decrypting letters and the
/// sent words scrambling away. Takes no click.
final class CyberFieldOverlay: NSView {
    weak var host: CyberFieldNSView?
    var busy = false
    var fill: NSColor = .textBackgroundColor
    private var decodes: [CyberField.Decode] = []
    private var scatterStart: Double?
    private var scatterRects: [CGRect] = []
    private var timer: Timer?

    override var isFlipped: Bool { true }
    override func hitTest(_ point: NSPoint) -> NSView? { nil }

    var scattering: Bool {
        guard let s = scatterStart else { return false }
        return CyberClockMac.now - s < CyberField.scatterTime
    }

    private var reduced: Bool { NSWorkspace.shared.accessibilityDisplayShouldReduceMotion }

    func typed(old: String, new: String) {
        decodes = CyberField.decodes(old: old, new: new, held: decodes, now: CyberClockMac.now,
                                     reduced: reduced)
        wake()
    }

    func scatter(at start: Double) {
        guard !reduced, let host else { return }
        scatterRects = host.letterRanges(host.textView.string).compactMap { host.rect(of: $0) }
        scatterStart = start
        decodes = []
        wake()
    }

    #if DEBUG
    /// Tests: how many times the overlay was woken (`CommChatRedrawTests`).
    @MainActor static var wakes = 0
    #endif

    func wake() {
        #if DEBUG
        Self.wakes += 1
        #endif
        let now = CyberClockMac.now
        decodes.removeAll { $0.end <= now }
        if let s = scatterStart, now - s >= CyberField.scatterTime {
            scatterStart = nil
            scatterRects = []
            host?.refreshPlaceholder()
        }
        let caret = host?.hasCaret ?? false
        let wanted = window != nil && (caret && !reduced || !decodes.isEmpty || scatterStart != nil)
        if wanted, timer == nil {
            // 30 a second: the caret's breath and the decrypting letters read
            // the same, and a field holding the caret all afternoon no longer
            // repaints at the display's full rate.
            let t = Timer(timeInterval: 1.0 / 30.0, repeats: true) { [weak self] _ in self?.wake() }
            RunLoop.main.add(t, forMode: .common)
            timer = t
        } else if !wanted, let t = timer {
            t.invalidate()
            timer = nil
        }
        needsDisplay = true
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        if window == nil { timer?.invalidate(); timer = nil } else { wake() }
    }

    #if DEBUG
    /// Tests: whether the overlay's clock is running (the caret breathing,
    /// letters decrypting).
    var ticking: Bool { timer != nil }
    #endif

    override func draw(_ dirtyRect: NSRect) {
        guard let ctx = NSGraphicsContext.current?.cgContext, let host else { return }
        let now = CyberClockMac.now
        if let s = scatterStart {
            let elapsed = now - s
            for (i, r) in scatterRects.enumerated() {
                let a = CyberField.scatterAlpha(index: i, elapsed: elapsed)
                guard a > 0 else { continue }
                ctx.setFillColor(fill.cgColor)
                ctx.fill(r)
                CyberGlyph.draw(CyberField.scatterGlyph(index: i, elapsed: elapsed),
                                in: r.insetBy(dx: r.width * 0.12, dy: r.height * 0.15),
                                color: CyberLook.rain, alpha: CGFloat(a), context: ctx)
            }
            return
        }
        let letters = host.letterRanges(host.textView.string)
        for d in decodes where d.end > now {
            guard d.index >= 0, d.index < letters.count,
                  let r = host.rect(of: letters[d.index]) else { continue }
            ctx.setFillColor(fill.cgColor)
            ctx.fill(r)
            CyberGlyph.draw(CyberField.decodeGlyph(d, now: now),
                            in: r.insetBy(dx: r.width * 0.12, dy: r.height * 0.15),
                            color: CyberLook.rain, alpha: CGFloat(CyberField.decodeAlpha(d, now: now)),
                            context: ctx)
        }
        if let c = host.caretBox() { drawCaret(c, now, ctx) }
    }

    /// The hosted terminal's cursor (`CyberCursor.drawCursor`), in the field.
    private func drawCaret(_ c: CGRect, _ t: Double, _ ctx: CGContext) {
        let glow = CyberField.glow(at: t, busy: busy, reduced: reduced)
        let step = max(1.5, c.height * 0.10)
        ctx.saveGState()
        for i in 1...4 {
            let falloff = 1 - Double(i - 1) / 4
            ctx.setStrokeColor(CyberLook.cursor.withAlphaComponent(
                CGFloat(glow * CyberField.glowCore * falloff * falloff)).cgColor)
            ctx.setLineWidth(step)
            ctx.stroke(c.insetBy(dx: -step * (CGFloat(i) - 0.5), dy: -step * (CGFloat(i) - 0.5)))
        }
        ctx.setFillColor(CyberLook.cursor.cgColor)
        ctx.fill(c)
        ctx.restoreGState()
        guard !reduced else { return }
        ctx.saveGState()
        ctx.clip(to: c)
        let scroll = (t * CyberField.cursorRain).truncatingRemainder(dividingBy: 1)
        let step0 = Int(floor(t * CyberField.cursorRain))
        let g = c.height * CGFloat(CyberField.glyphSize)
        for k in -1...1 {
            let y = c.minY + (CGFloat(k) + CGFloat(scroll)) * c.height + c.height * 0.5 - g / 2
            CyberGlyph.draw(CyberField.mask(seed: CyberField.hash(step0 &- k, 5, 1)),
                            in: CGRect(x: c.midX - g * 0.3, y: y, width: g * 0.6, height: g),
                            color: fill, alpha: CGFloat(CyberField.cursorShade + 0.25), context: ctx)
        }
        if let s = CyberField.scan(at: t) {
            ctx.setFillColor(CyberLook.rain.withAlphaComponent(0.8).cgColor)
            ctx.fill(CGRect(x: c.minX, y: c.minY + c.height * CGFloat(s) - 1, width: c.width, height: 2))
        }
        ctx.restoreGState()
    }
}

enum CyberClockMac {
    static var now: Double { Date().timeIntervalSinceReferenceDate }
}

/// The send: the terminal's Enter episode over the whole dock.
struct CyberDockRainMac: View {
    var sentAt: Double?
    var cell = CGSize(width: 7.8, height: 17.5)
    var ground: Color
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        if let sentAt, !reduceMotion {
            TimelineView(.animation) { context in
                Canvas { ctx, size in
                    Self.paint(&ctx, size: size, cell: cell, ground: ground,
                               elapsed: context.date.timeIntervalSinceReferenceDate - sentAt)
                }
                .accessibilityHidden(true)
            }
            .allowsHitTesting(false)
            .accessibilityHidden(true)
        }
    }

    static func paint(_ ctx: inout GraphicsContext, size: CGSize, cell: CGSize, ground: Color,
                      elapsed: Double) {
        let cols = Int((size.width / cell.width).rounded(.up))
        let rows = Int((size.height / cell.height).rounded(.up))
        let g = cell.height * CGFloat(CyberField.glyphSize)
        for rc in CyberField.rain(elapsed: elapsed, cols: cols, rows: rows) {
            let r = CGRect(x: CGFloat(rc.col) * cell.width, y: CGFloat(rc.row) * cell.height,
                           width: cell.width, height: cell.height)
            ctx.fill(Path(r), with: .color(ground.opacity(0.85 * rc.brightness)))
            let box = CGRect(x: r.midX - g * 0.3, y: r.midY - g / 2, width: g * 0.6, height: g)
            stroke(rc.glyph, in: box, ctx: &ctx,
                   color: rc.isHead ? .white : Color(nsColor: CyberLook.rain), opacity: rc.brightness)
            if !rc.isHead {
                stroke(rc.glyph, in: box, ctx: &ctx, color: Color(nsColor: CyberLook.trailColor),
                       opacity: rc.brightness * 0.5)
            }
        }
    }

    static func stroke(_ mask: UInt16, in rect: CGRect, ctx: inout GraphicsContext,
                       color: Color, opacity: Double) {
        guard opacity > 0.01 else { return }
        var path = Path()
        for (i, s) in CyberField.strokes.enumerated() where mask & (1 << UInt16(i)) != 0 {
            path.move(to: CGPoint(x: rect.minX + CGFloat(s.0) * rect.width,
                                  y: rect.maxY - CGFloat(s.1) * rect.height))
            path.addLine(to: CGPoint(x: rect.minX + CGFloat(s.2) * rect.width,
                                     y: rect.maxY - CGFloat(s.3) * rect.height))
        }
        ctx.stroke(path, with: .color(color.opacity(min(1, opacity))),
                   style: StrokeStyle(lineWidth: max(1, rect.height * 0.09), lineCap: .round))
    }
}

/// The bright bar along the field's top and bottom edges on send.
struct CyberEdgeSweepMac: View {
    var sentAt: Double?
    var cell: CGFloat = 7.8
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        if let sentAt, !reduceMotion {
            TimelineView(.animation) { context in
                Canvas { ctx, size in
                    Self.paint(&ctx, size: size, cell: cell,
                               elapsed: context.date.timeIntervalSinceReferenceDate - sentAt)
                }
                .accessibilityHidden(true)
            }
            .allowsHitTesting(false)
            .accessibilityHidden(true)
        }
    }

    static func paint(_ ctx: inout GraphicsContext, size: CGSize, cell: CGFloat, elapsed: Double) {
        guard let bar = CyberField.sweep(elapsed: elapsed, width: size.width, cell: cell) else { return }
        let fade = CyberField.episodeFade(elapsed)
        let ink = Color(nsColor: CyberLook.rain)
        let gradient = Gradient(colors: [ink.opacity(0), ink.opacity(0.95 * fade)])
        for y in [CGFloat(0), size.height] {
            let r = CGRect(x: bar.x0, y: y - 1.5, width: bar.x1 - bar.x0, height: 3)
            ctx.fill(Path(r), with: .linearGradient(gradient,
                                                    startPoint: CGPoint(x: r.minX, y: y),
                                                    endPoint: CGPoint(x: r.maxX, y: y)))
        }
    }
}
