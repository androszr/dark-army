import AppKit
import SwiftUI

/// The words of a message field: a real `NSTextView`, so typing, dictation,
/// selection, undo and VoiceOver behave as everywhere on the Mac. It draws the
/// system's caret and nothing over the letters. Return sends; Shift- or
/// Option-Return types a new line; Tab leaves.
///
/// It shows whole lines only (`FieldLines`): AppKit's own scrolling is taken
/// over in `scrollRangeToVisible`, so no line is ever cut in half and the one
/// being written is always in view.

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
    /// AppKit asks for a place in view (after a key, a paste, a moved caret):
    /// the field answers in whole lines.
    var onReveal: (NSRange) -> Void = { _ in }
    /// A drop or a paste became paths (`comm_attach_used`).
    var onAttach: (String) -> Void = { _ in }

    override func scrollRangeToVisible(_ range: NSRange) { onReveal(range) }

    override func mouseDown(with event: NSEvent) {
        onEngage()
        // Returns when the button is up: a drag may have left half a line.
        super.mouseDown(with: event)
        onReveal(selectedRange())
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
            self.onAttach("drop")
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
            self.onAttach("paste")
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
    var font: NSFont = NSFont.systemFont(ofSize: 14)
    var textColor: NSColor = .labelColor
    var placeholderColor: NSColor = .secondaryLabelColor
    var caretColor: NSColor = .controlAccentColor
    /// How many lines before the words scroll inside.
    var maxLines: Int = 8
    /// The large field's height; nil grows with the words.
    var fixedHeight: CGFloat? = nil
    /// False where nothing can be written: the words stay, read only.
    var editable: Bool = true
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
    var onAttach: (String) -> Void = { _ in }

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
        apply(to: view, context: context)
        if view.textView.string != text {
            view.textView.string = text
            view.invalidateIntrinsicContentSize()
            view.refreshPlaceholder()
        }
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
    }

    func sizeThatFits(_ proposal: ProposedViewSize, nsView view: CyberFieldNSView,
                      context: Context) -> CGSize? {
        let width = proposal.width ?? 320
        // SwiftUI also probes with zero and infinite widths; measure those at
        // the width the field really has, never at a 10-point column.
        let real = view.bounds.width > 0 ? view.bounds.width : 320
        let measure = width.isFinite && width > 40 ? width : real
        return CGSize(width: width, height: fixedHeight ?? view.fittingHeight(width: measure))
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
        if tv.insertionPointColor != caretColor { tv.insertionPointColor = caretColor }
        if tv.isEditable != editable { tv.isEditable = editable }
        if tv.accessibilityLabel() != accessibilityLabel { tv.setAccessibilityLabel(accessibilityLabel) }
        tv.dropFolder = dropFolder
        tv.dropScope = dropScope
        tv.onSubmit = { context.coordinator.parent.onSubmit() }
        tv.onEscape = { context.coordinator.parent.onKey(.escape) }
        tv.onEngage = { context.coordinator.parent.onEngage() }
        tv.onAttach = { context.coordinator.parent.onAttach($0) }
        tv.onReveal = { [weak view] range in view?.reveal(range) }
        tv.onChange = { [weak coordinator = context.coordinator] in coordinator?.edited() }
        tv.onFocus = { isFocused in
            DispatchQueue.main.async {
                if context.coordinator.parent.focused != isFocused {
                    context.coordinator.parent.focused = isFocused
                }
            }
        }
        if view.placeholder.stringValue != placeholder { view.placeholder.stringValue = placeholder }
        if view.placeholder.font != font { view.placeholder.font = font }
        if view.placeholder.textColor != placeholderColor { view.placeholder.textColor = placeholderColor }
        if view.maxLines != maxLines {
            view.maxLines = maxLines
            view.needsLayout = true
        }
        if view.fixedHeight != fixedHeight {
            view.fixedHeight = fixedHeight
            view.needsLayout = true
        }
    }

    final class Coordinator: NSObject, NSTextViewDelegate {
        var parent: CyberTextFieldMac
        weak var view: CyberFieldNSView?
        /// The binding's focus as the last update saw it: AppKit is told
        /// only when the binding itself moves, never because it lags.
        var lastFocused: Bool

        init(_ parent: CyberTextFieldMac) {
            self.parent = parent
            // A field born focused takes the caret on its first update.
            self.lastFocused = false
        }

        func edited() {
            guard let view else { return }
            parent.text = view.textView.string
            view.refreshPlaceholder()
            view.invalidateIntrinsicContentSize()
            view.reveal(view.textView.selectedRange())
        }

        // `System.Notification`, never bare `Notification`: this module has
        // its own `Notification` model, and a delegate method declared
        // against it compiles and is never called.
        func textViewDidChangeSelection(_ notification: System.Notification) {
            if let tv = view?.textView { parent.onCaret(tv.selectedRange().location) }
        }

        func textView(_ textView: NSTextView, doCommandBy selector: Selector) -> Bool {
            switch selector {
            case #selector(NSResponder.moveUp(_:)): return parent.onKey(.up)
            case #selector(NSResponder.moveDown(_:)): return parent.onKey(.down)
            case #selector(NSResponder.insertTab(_:)):
                // A message holds no tab: the key walks on to the buttons.
                if !parent.onKey(.tab) { textView.window?.selectNextKeyView(nil) }
                return true
            case #selector(NSResponder.insertBacktab(_:)):
                textView.window?.selectPreviousKeyView(nil)
                return true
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

/// Measures words on a copy of the text, never on the view on screen: a probe
/// at another width would re-wrap what is being read. The last few widths are
/// held, since one layout pass asks for more than one.
@MainActor
final class CyberFieldMeter {
    /// One laid-out line and the letters it holds (UTF-16).
    struct Row {
        var line: FieldLines.Line
        var letters: NSRange
    }

    private let storage = NSTextStorage()
    private let layout = NSLayoutManager()
    private let container = NSTextContainer(size: NSSize(width: 10, height: CGFloat.greatestFiniteMagnitude))
    private var held: [CGFloat: [Row]] = [:]
    private var heldText: String?
    private var heldFont: NSFont?

    init() {
        container.lineFragmentPadding = 0
        layout.addTextContainer(container)
        storage.addLayoutManager(layout)
    }

    func rows(_ text: String, font: NSFont, width: CGFloat) -> [Row] {
        let width = max(10, width)
        if heldText != text || heldFont != font {
            heldText = text
            heldFont = font
            held.removeAll(keepingCapacity: true)
        }
        if let rows = held[width] { return rows }
        container.containerSize = NSSize(width: width, height: .greatestFiniteMagnitude)
        storage.setAttributedString(NSAttributedString(string: text, attributes: [.font: font]))
        let rows = Self.rows(layout, container, font: font)
        if held.count >= 4 { held.removeAll(keepingCapacity: true) }
        held[width] = rows
        return rows
    }

    /// The boxes a layout really has: an emoji's line is taller, and a
    /// trailing newline has an empty line of its own.
    static func rows(_ layout: NSLayoutManager, _ container: NSTextContainer,
                     font: NSFont) -> [Row] {
        layout.ensureLayout(for: container)
        var out: [Row] = []
        var glyph = 0
        while glyph < layout.numberOfGlyphs {
            var range = NSRange()
            let box = layout.lineFragmentRect(forGlyphAt: glyph, effectiveRange: &range)
            guard range.length > 0 else { break }
            out.append(Row(line: .init(top: box.minY, height: box.height),
                           letters: layout.characterRange(forGlyphRange: range,
                                                          actualGlyphRange: nil)))
            glyph = NSMaxRange(range)
        }
        let extra = layout.extraLineFragmentRect
        if extra.height > 0 || out.isEmpty {
            let end = out.last.map { NSMaxRange($0.letters) } ?? 0
            let height = extra.height > 0 ? extra.height : layout.defaultLineHeight(for: font)
            out.append(Row(line: .init(top: extra.height > 0 ? extra.minY : 0, height: height),
                           letters: NSRange(location: end, length: 0)))
        }
        return out
    }

    /// The row the letter position `at` stands on.
    static func row(of at: Int, in rows: [Row]) -> Int {
        rows.firstIndex { at < NSMaxRange($0.letters) } ?? max(0, rows.count - 1)
    }
}

/// The container: the text view in a borderless scroll view, and its
/// placeholder. The field grows a line at a time up to `maxLines` (or keeps
/// `fixedHeight`); past that the words scroll inside it by whole lines.
final class CyberFieldNSView: NSView {
    let textView: CyberNSTextView
    let scrollView: NSScrollView = CyberFieldScroller()
    let placeholder = NSTextField(labelWithString: "")
    var maxLines = 8
    var fixedHeight: CGFloat?
    private let meter = CyberFieldMeter()
    /// The end of the selection that moved last: the one ⇧ and an arrow drag.
    private var lastSelection = NSRange()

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
        (scrollView as? CyberFieldScroller)?.onRest = { [weak self] in self?.settle() }
        NotificationCenter.default.addObserver(
            self, selector: #selector(rested), name: NSScrollView.didEndLiveScrollNotification,
            object: scrollView)
        textView.isAutomaticQuoteSubstitutionEnabled = false
        textView.isAutomaticDashSubstitutionEnabled = false
        placeholder.isBezeled = false
        placeholder.drawsBackground = false
        placeholder.isEditable = false
        placeholder.isSelectable = false
        placeholder.lineBreakMode = .byTruncatingTail
        placeholder.setAccessibilityElement(false)
        addSubview(placeholder)
        addSubview(scrollView)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

    deinit { NotificationCenter.default.removeObserver(self) }

    private var font: NSFont { textView.font ?? NSFont.systemFont(ofSize: 14) }

    private var lineMemo: (font: NSFont, height: CGFloat)?
    var lineHeight: CGFloat {
        if let held = lineMemo, held.font == font { return held.height }
        let height = (textView.layoutManager?.defaultLineHeight(for: font)
                      ?? font.pointSize * 1.25).rounded(.up)
        lineMemo = (font, height)
        return height
    }

    // MARK: the lines on screen

    /// How many whole lines the field may show.
    var limit: Int {
        guard let fixedHeight else { return max(1, maxLines) }
        return max(1, Int(fixedHeight / lineHeight))
    }

    private var offset: Double { Double(scrollView.contentView.bounds.origin.y) }

    private var liveRows: [CyberFieldMeter.Row] {
        guard let layout = textView.layoutManager, let box = textView.textContainer else { return [] }
        return CyberFieldMeter.rows(layout, box, font: font)
    }

    /// The height the words need at `width`: whole lines, `limit` at most.
    func fittingHeight(width: CGFloat) -> CGFloat {
        let rows = meter.rows(textView.string, font: font, width: width)
        let at = CyberFieldMeter.row(of: textView.selectedRange().location, in: rows)
        let window = FieldLines.window(lines: rows.map(\.line), limit: limit, caret: at,
                                       offset: offset)
        return max(CGFloat(window.height), lineHeight).rounded(.up)
    }

    /// Bring `range` into view by whole lines, moving as little as it takes.
    func reveal(_ range: NSRange) {
        // A drag scrolls by itself; the press's end settles it.
        guard NSEvent.pressedMouseButtons & 1 == 0 else { return }
        let rows = liveRows
        guard !rows.isEmpty else { return }
        let startMoved = range.length > 0 && range.location != lastSelection.location
        lastSelection = range
        let at = startMoved ? range.location : NSMaxRange(range)
        show(FieldLines.window(lines: rows.map(\.line), limit: limit,
                               caret: CyberFieldMeter.row(of: at, in: rows), offset: offset),
             scrolls: rows.count > limit)
    }

    /// A scroll came to rest: on the nearest whole line.
    func settle() {
        let rows = liveRows
        guard rows.count > limit else { return }
        show(FieldLines.settled(lines: rows.map(\.line), limit: limit, offset: offset),
             scrolls: true)
    }

    @objc private func rested() { settle() }

    private func show(_ window: FieldLines.Window, scrolls: Bool) {
        // The large field shows whole lines too: what is left stays empty.
        let height = fixedHeight != nil && scrolls ? min(bounds.height, CGFloat(window.height))
            : max(bounds.height, lineHeight)
        if abs(scrollView.frame.height - height) > 0.5 {
            scrollView.frame.size.height = height
        }
        guard abs(offset - window.offset) > 0.25 else { return }
        scrollView.contentView.scroll(to: NSPoint(x: 0, y: window.offset))
        scrollView.reflectScrolledClipView(scrollView.contentView)
    }

    func forgetMeasure() { lineMemo = nil }

    override func layout() {
        super.layout()
        let height = max(bounds.height, lineHeight)
        scrollView.frame = NSRect(x: 0, y: 0, width: bounds.width, height: height)
        textView.minSize = NSSize(width: bounds.width, height: height)
        textView.textContainer?.containerSize = NSSize(width: bounds.width,
                                                       height: .greatestFiniteMagnitude)
        textView.sizeToFit()
        reveal(textView.selectedRange())
        refreshPlaceholder()
    }

    func refreshPlaceholder() {
        placeholder.isHidden = !textView.string.isEmpty
        placeholder.frame = NSRect(x: 0, y: 0, width: bounds.width, height: lineHeight)
    }
}

/// A wheel with no gesture tells nobody when it stops: every notch is an end.
private final class CyberFieldScroller: NSScrollView {
    var onRest: () -> Void = {}

    override func scrollWheel(with event: NSEvent) {
        super.scrollWheel(with: event)
        if event.phase.isEmpty, event.momentumPhase.isEmpty { onRest() }
    }
}
