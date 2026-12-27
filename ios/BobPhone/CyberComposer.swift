import SwiftUI
import UIKit

/// The cyber composer on the phone (5 Dec 2026,
/// `plans/2026-12-05-comm-cyber-composer.md`): the hosted terminal's cyber
/// cursor in the field a person types into, every typed letter decrypting
/// before it settles, and on send the terminal's Enter episode over the
/// whole dock. The rules are `CyberField`'s, shared byte-equal with the Mac.
///
/// The field is a real `UITextView`, so the keyboard, dictation, selection
/// and VoiceOver behave as they always did; the system caret is hidden
/// (`CyberTextView.caretRect`) and a layer above the text, which takes no
/// touch, draws the block caret and the glyphs. It ticks only while the
/// field is focused, a letter is decrypting or the sent words scramble away.
enum CyberInk {
    // Neon reads on black alone: each has the look's ink as its light partner.
    static let cursor = UIColor(red: 0x50 / 255, green: 0xe0 / 255, blue: 0x80 / 255, alpha: 1)
        .inLight(Look.accent)
    /// `CyberLook.rain`: (0.35, 1.0, 0.55) linear, in sRGB.
    static let rain = UIColor(red: 0.626, green: 1.0, blue: 0.767, alpha: 1)
        .inLight(Look.accent)
    /// `CyberLook.trailColor`: (0.0, 0.55, 0.45) linear, in sRGB.
    static let trail = UIColor(red: 0.0, green: 0.767, blue: 0.701, alpha: 1)
        .inLight(Look.muted)
    /// The leading letter of the rain.
    static let head = UIColor.white.inLight(Look.text)

    static func draw(_ mask: UInt16, in rect: CGRect, color: UIColor, alpha: CGFloat,
                     context ctx: CGContext) {
        guard alpha > 0.01, rect.width > 1, rect.height > 1 else { return }
        ctx.saveGState()
        ctx.setStrokeColor(color.withAlphaComponent(min(1, alpha)).cgColor)
        ctx.setLineWidth(max(1, rect.height * 0.09))
        ctx.setLineCap(.round)
        for (i, s) in CyberField.strokes.enumerated() where mask & (1 << UInt16(i)) != 0 {
            // The strokes are y-up; UIKit is y-down.
            ctx.move(to: CGPoint(x: rect.minX + CGFloat(s.0) * rect.width,
                                 y: rect.maxY - CGFloat(s.1) * rect.height))
            ctx.addLine(to: CGPoint(x: rect.minX + CGFloat(s.2) * rect.width,
                                    y: rect.maxY - CGFloat(s.3) * rect.height))
        }
        ctx.strokePath()
        ctx.restoreGState()
    }
}

/// The clock every cyber piece reads, so the field and the dock agree.
enum CyberClock {
    static var now: Double { Date().timeIntervalSinceReferenceDate }
}

/// A `UITextView` whose own caret is hidden: the cyber layer draws it.
final class CyberTextView: UITextView {
    var hidesCaret = true
    /// The plain field's scrolling rule (`FieldLines`): given where the text
    /// view wants to stand, where it does. The system brings the caret into
    /// view by itself, to half a line, so every offset is read through it.
    var lineRule: ((CGFloat) -> CGFloat)?
    /// The glide to a whole line after a finger's scroll. The rule keeps the
    /// caret in view, and would pull the words the finger found away again.
    var settling = false

    override var contentOffset: CGPoint {
        get { super.contentOffset }
        set {
            guard let lineRule, !settling, !isTracking, !isDragging, !isDecelerating else {
                super.contentOffset = newValue
                return
            }
            super.contentOffset = CGPoint(x: newValue.x, y: lineRule(newValue.y))
        }
    }

    /// VoiceOver's escape puts the keyboard away from the plain field.
    override func accessibilityPerformEscape() -> Bool {
        guard lineRule != nil, isFirstResponder else { return false }
        resignFirstResponder()
        return true
    }

    override func caretRect(for position: UITextPosition) -> CGRect {
        hidesCaret ? .zero : super.caretRect(for: position)
    }

    /// Where the caret really is, for the layer.
    func realCaretRect() -> CGRect? {
        guard let end = selectedTextRange?.end else { return nil }
        return super.caretRect(for: end)
    }
}

/// The field: text, placeholder and the cyber layer in one view.
struct CyberTextField: UIViewRepresentable {
    @Binding var text: String
    var placeholder: String
    @Binding var focused: Bool
    /// The agent is working: the caret breathes faster.
    var busy: Bool = false
    /// When the last message went out (`CyberClock`), nil at rest: the
    /// words in the field scramble away from that moment.
    var sentAt: Double? = nil
    /// Scaled with Dynamic Type (`scaledMono`), and the text view follows a
    /// size change live (`adjustsFontForContentSizeCategory`).
    var font: UIFont = CyberTextField.scaledMono(13)
    var textColor: UIColor = .label
    var placeholderColor: UIColor = .secondaryLabel
    /// The well behind the text: a decrypting letter is hidden behind it.
    var fill: UIColor = .systemBackground
    var maxLines: Int = 6
    var accessibilityLabel: String = "Message"
    /// The message field (`MessageField`): the system's caret, the words over
    /// the whole width, no letter effects, whole lines (`FieldLines`), and a
    /// line limit that may change while it is on screen.
    var plain: Bool = false
    /// The plain field stands `maxLines` high however few words it holds.
    var fillHeight: Bool = false

    /// The system face at `size` for the default text size, scaled through
    /// `UIFontMetrics` like `scaledMono`.
    static func scaledSystem(_ size: CGFloat) -> UIFont {
        UIFontMetrics(forTextStyle: .body).scaledFont(for: UIFont.systemFont(ofSize: size))
    }

    /// The UIKit face of `Theme.mono`: a monospaced font at `size` for the
    /// system's default text size, scaled through `UIFontMetrics` like every
    /// SwiftUI role (13pt rides `.footnote`, `Theme`'s nearest style), with
    /// no ceiling. A font built here is one UIKit can rescale itself, which
    /// is what `adjustsFontForContentSizeCategory` needs.
    static func scaledMono(_ size: CGFloat, weight: UIFont.Weight = .regular) -> UIFont {
        let style: UIFont.TextStyle = size < 14 ? .footnote : (size < 16 ? .subheadline : .body)
        return UIFontMetrics(forTextStyle: style)
            .scaledFont(for: UIFont.monospacedSystemFont(ofSize: size, weight: weight))
    }

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> CyberFieldView {
        let view = CyberFieldView()
        view.textView.delegate = context.coordinator
        context.coordinator.view = view
        if plain { view.makePlain() }
        // Follow a Dynamic Type change live; `apply` sets the font only
        // when the caller hands in a different one, so UIKit's own
        // rescale is never undone on the next update.
        view.textView.adjustsFontForContentSizeCategory = true
        view.placeholder.adjustsFontForContentSizeCategory = true
        apply(to: view, coordinator: context.coordinator)
        view.textView.text = text
        if plain {
            view.textView.selectedRange = NSRange(location: (text as NSString).length, length: 0)
        }
        return view
    }

    func updateUIView(_ view: CyberFieldView, context: Context) {
        let coordinator = context.coordinator
        coordinator.parent = self
        apply(to: view, coordinator: coordinator)
        // A send first: the words still in the field are captured before
        // the cleared draft replaces them, so they can scramble away.
        if sentAt != coordinator.lastSentAt {
            coordinator.lastSentAt = sentAt
            if let sentAt { view.layer2.scatter(from: view, at: sentAt) }
        }
        if view.textView.text != text {
            let old = view.textView.text ?? ""
            view.textView.text = text
            if !view.plain { view.layer2.typed(old: old, new: text) }
            view.setNeedsLayout()
            view.invalidateIntrinsicContentSize()
            view.followCaret()
        }
        view.refreshPlaceholder()
        if focused, !view.textView.isFirstResponder, view.window != nil {
            DispatchQueue.main.async { view.textView.becomeFirstResponder() }
        } else if !focused, view.textView.isFirstResponder {
            // The caret may be arriving while this is drawn (a slow phone, the
            // keyboard still loading): ask again before dropping it.
            DispatchQueue.main.async {
                if !coordinator.parent.focused { view.textView.resignFirstResponder() }
            }
        }
        if !view.plain { view.layer2.wake() }
    }

    func sizeThatFits(_ proposal: ProposedViewSize, uiView view: CyberFieldView,
                      context: Context) -> CGSize? {
        let width = proposal.width ?? 240
        return CGSize(width: width, height: view.fittingHeight(width: width))
    }

    private func apply(to view: CyberFieldView, coordinator: Coordinator) {
        let tv = view.textView
        if coordinator.appliedFont != font {
            coordinator.appliedFont = font
            tv.font = font
            view.placeholder.font = font
        }
        tv.textColor = textColor
        tv.tintColor = plain ? Look.accent.uiColor : CyberInk.cursor
        tv.accessibilityLabel = accessibilityLabel
        view.placeholder.text = placeholder
        view.placeholder.textColor = placeholderColor
        if view.maxLines != maxLines || view.fill != fillHeight {
            view.maxLines = maxLines
            view.fill = fillHeight
            view.setNeedsLayout()
            view.invalidateIntrinsicContentSize()
        }
        view.layer2.busy = busy
        view.layer2.fill = fill
    }

    final class Coordinator: NSObject, UITextViewDelegate {
        var parent: CyberTextField
        weak var view: CyberFieldView?
        var lastSentAt: Double?
        /// The font last handed in, so a re-render does not overwrite the
        /// size UIKit rescaled the text view to.
        var appliedFont: UIFont?

        init(_ parent: CyberTextField) {
            self.parent = parent
            self.lastSentAt = parent.sentAt
        }

        func textViewDidChange(_ textView: UITextView) {
            let old = parent.text
            let new = textView.text ?? ""
            parent.text = new
            if view?.plain == false { view?.layer2.typed(old: old, new: new) }
            view?.refreshPlaceholder()
            view?.invalidateIntrinsicContentSize()
            view?.followCaret()
        }

        func textViewDidBeginEditing(_ textView: UITextView) {
            if !parent.focused { parent.focused = true }
            view?.refreshPlaceholder()
            view?.layer2.wake()
        }

        func textViewDidEndEditing(_ textView: UITextView) {
            if parent.focused { parent.focused = false }
            view?.refreshPlaceholder()
            view?.layer2.wake()
        }

        func textViewDidChangeSelection(_ textView: UITextView) {
            view?.layer2.setNeedsDisplay()
            view?.followCaret()
        }

        func scrollViewDidEndDragging(_ scrollView: UIScrollView, willDecelerate: Bool) {
            if !willDecelerate { view?.settleLines() }
        }

        func scrollViewDidEndDecelerating(_ scrollView: UIScrollView) {
            view?.settleLines()
        }

        func scrollViewWillBeginDragging(_ scrollView: UIScrollView) {
            view?.textView.settling = false
        }

        func scrollViewDidEndScrollingAnimation(_ scrollView: UIScrollView) {
            view?.textView.settling = false
        }
    }
}

/// The container: the text view, its placeholder and the layer above both.
final class CyberFieldView: UIView, NSLayoutManagerDelegate {
    private(set) var plain = false
    var fill = false
    let textView = CyberTextView()
    let placeholder = UILabel()
    let layer2 = CyberFieldLayer()
    var maxLines = 6

    override init(frame: CGRect) {
        super.init(frame: frame)
        backgroundColor = .clear
        textView.backgroundColor = .clear
        textView.textContainerInset = .zero
        textView.textContainer.lineFragmentPadding = 0
        textView.isScrollEnabled = false
        textView.autocapitalizationType = .sentences
        textView.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        placeholder.numberOfLines = 1
        placeholder.isAccessibilityElement = false
        layer2.isUserInteractionEnabled = false
        layer2.isAccessibilityElement = false
        layer2.backgroundColor = .clear
        layer2.isOpaque = false
        layer2.host = self
        addSubview(textView)
        addSubview(placeholder)
        addSubview(layer2)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

    var lineHeight: CGFloat { textView.font?.lineHeight ?? 16 }

    /// The plain field's line pitch: 22 pt at the default size.
    static var plainPitch: CGFloat { UIFontMetrics(forTextStyle: .body).scaledValue(for: 22) }

    func makePlain() {
        plain = true
        textView.hidesCaret = false
        layer2.isHidden = true
        textView.showsVerticalScrollIndicator = false
        textView.layoutManager.delegate = self
        textView.lineRule = { [weak self] offset in self?.ruled(offset) ?? offset }
        placeholder.numberOfLines = 0
    }

    func layoutManager(_ layoutManager: NSLayoutManager, lineSpacingAfterGlyphAt glyphIndex: Int,
                       withProposedLineFragmentRect rect: CGRect) -> CGFloat {
        max(0, Self.plainPitch - (textView.font?.lineHeight ?? Self.plainPitch))
    }

    /// The boxes `text` lays out to at `width`, in the text's own coordinates.
    static func lines(of text: String, font: UIFont, width: CGFloat) -> [FieldLines.Line] {
        let storage = NSTextStorage(string: text, attributes: [.font: font])
        let manager = NSLayoutManager()
        let container = NSTextContainer(size: CGSize(width: max(10, width),
                                                     height: .greatestFiniteMagnitude))
        container.lineFragmentPadding = 0
        manager.addTextContainer(container)
        storage.addLayoutManager(manager)
        let spacing = max(0, plainPitch - font.lineHeight)
        var out: [FieldLines.Line] = []
        var shift: CGFloat = 0
        manager.ensureLayout(for: container)
        manager.enumerateLineFragments(forGlyphRange: manager.glyphRange(for: container)) {
            rect, _, _, _, _ in
            out.append(FieldLines.Line(top: Double(rect.minY + shift), height: Double(rect.height + spacing)))
            shift += spacing
        }
        if text.isEmpty || text.hasSuffix("\n") {
            let top = out.last.map { $0.top + $0.height } ?? 0
            out.append(FieldLines.Line(top: top, height: Double(max(plainPitch, font.lineHeight))))
        }
        return out
    }

    /// The boxes the text view itself holds now.
    func liveLines() -> [FieldLines.Line] {
        let manager = textView.layoutManager
        manager.ensureLayout(for: textView.textContainer)
        var out: [FieldLines.Line] = []
        manager.enumerateLineFragments(
            forGlyphRange: manager.glyphRange(for: textView.textContainer)) { rect, _, _, _, _ in
            out.append(FieldLines.Line(top: Double(rect.minY), height: Double(rect.height)))
        }
        let extra = manager.extraLineFragmentRect
        if extra.height > 0 {
            out.append(FieldLines.Line(top: Double(extra.minY), height: Double(extra.height)))
        }
        return out
    }

    /// The line the caret stands on.
    func caretLine(of lines: [FieldLines.Line]) -> Int {
        guard let end = textView.selectedTextRange?.end else { return max(0, lines.count - 1) }
        let rect = textView.caretRect(for: end)
        guard !rect.isNull, !rect.isInfinite else { return max(0, lines.count - 1) }
        let middle = Double(rect.midY)
        return lines.lastIndex { $0.top <= middle + 0.5 } ?? 0
    }

    private func ruled(_ offset: CGFloat) -> CGFloat {
        guard textView.bounds.height > 1 else { return offset }
        let lines = liveLines()
        guard lines.count > 1 else { return 0 }
        return CGFloat(FieldLines.window(lines: lines, limit: maxLines,
                                         caret: caretLine(of: lines),
                                         offset: Double(offset)).offset)
    }

    /// After typing, a moved caret, dictation or a change of size.
    func followCaret() {
        guard plain else { return }
        textView.settling = false
        textView.contentOffset = CGPoint(x: 0, y: textView.contentOffset.y)
    }

    /// The finger let go: the nearest whole line.
    func settleLines() {
        guard plain else { return }
        let lines = liveLines()
        let got = FieldLines.settled(lines: lines, limit: maxLines,
                                     offset: Double(textView.contentOffset.y))
        // No glide, no end of one to hear about.
        guard abs(got.offset - Double(textView.contentOffset.y)) > 0.5 else { return }
        textView.settling = true
        textView.setContentOffset(CGPoint(x: 0, y: got.offset), animated: true)
    }

    private func plainHeight(width: CGFloat) -> CGFloat {
        let font = textView.font ?? .systemFont(ofSize: 17)
        let lines = Self.lines(of: textView.text ?? "", font: font, width: width)
        let limit = max(1, maxLines)
        textView.isScrollEnabled = lines.count > limit
        if fill { return (CGFloat(limit) * Self.plainPitch).rounded(.up) }
        // An empty field is as high as its placeholder, so none of it is cut.
        if (textView.text ?? "").isEmpty {
            let line = max(Self.plainPitch, placeholder.font.lineHeight)
            let wanted = placeholder.sizeThatFits(
                CGSize(width: width, height: .greatestFiniteMagnitude)).height
            return max(line, min(wanted, 4 * line)).rounded(.up)
        }
        let at = lines.count > limit ? lines.count - limit : 0
        let window = FieldLines.window(lines: lines, limit: limit,
                                       caret: min(lines.count - 1, at + limit - 1),
                                       offset: Double(textView.contentOffset.y))
        return CGFloat(window.height).rounded(.up)
    }
    /// One cell of the caret: the font's "M" advance by its line height.
    var cell: CGSize {
        let font = textView.font ?? .monospacedSystemFont(ofSize: 13, weight: .regular)
        return CGSize(width: ("M" as NSString).size(withAttributes: [.font: font]).width,
                      height: font.lineHeight)
    }

    func fittingHeight(width: CGFloat) -> CGFloat {
        if plain { return plainHeight(width: width) }
        let inner = max(10, width - cell.width - 2)
        let fit = textView.sizeThatFits(CGSize(width: inner, height: .greatestFiniteMagnitude)).height
        let most = lineHeight * CGFloat(maxLines)
        textView.isScrollEnabled = fit > most + 1
        return min(max(fit, lineHeight), most).rounded(.up)
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        // Room on the right for the block caret after the last letter.
        textView.frame = CGRect(x: 0, y: 0,
                                width: max(10, plain ? bounds.width : bounds.width - cell.width - 2),
                                height: bounds.height)
        layer2.frame = bounds.insetBy(dx: -8, dy: -6)
        refreshPlaceholder()
        followCaret()
    }

    func refreshPlaceholder() {
        placeholder.isHidden = !(textView.text ?? "").isEmpty || layer2.scattering
        // Focused, the block caret sits where the first letter will be.
        let shift = textView.isFirstResponder && !plain ? cell.width + 4 : 0
        placeholder.frame = CGRect(x: shift, y: 0, width: max(0, bounds.width - shift),
                                   height: plain ? bounds.height : lineHeight)
    }

    /// A letter's box in the layer's own coordinates.
    func rect(ofCharacter index: Int, in text: String) -> CGRect? {
        guard index >= 0, index < text.count else { return nil }
        let start = text.index(text.startIndex, offsetBy: index)
        let range = NSRange(start..<text.index(after: start), in: text)
        let lm = textView.layoutManager
        let glyphs = lm.glyphRange(forCharacterRange: range, actualCharacterRange: nil)
        guard glyphs.length > 0 else { return nil }
        var r = lm.boundingRect(forGlyphRange: glyphs, in: textView.textContainer)
        // Container coordinates → the text view's content; `convert` then
        // accounts for any scroll (a scroll view's bounds origin).
        r.origin.x += textView.textContainerInset.left
        r.origin.y += textView.textContainerInset.top
        return textView.convert(r, to: layer2)
    }

    /// The block caret's box in the layer's coordinates, or nil.
    func caretBox() -> CGRect? {
        guard textView.isFirstResponder, let caret = textView.realCaretRect(),
              !caret.isNull, !caret.isInfinite else { return nil }
        let c = cell
        let inLayer = textView.convert(caret, to: layer2)
        return CGRect(x: inLayer.minX, y: inLayer.midY - c.height / 2,
                      width: c.width, height: c.height)
    }
}

/// The layer that draws the cyber caret, the decrypting letters and the
/// sent words scrambling away. No touch, no accessibility element.
final class CyberFieldLayer: UIView {
    weak var host: CyberFieldView?
    var busy = false
    var fill: UIColor = .systemBackground
    private var decodes: [CyberField.Decode] = []
    private var scatterStart: Double?
    private var scatterRects: [CGRect] = []
    private var link: CADisplayLink?

    var scattering: Bool {
        guard let s = scatterStart else { return false }
        return CyberClock.now - s < CyberField.scatterTime
    }

    private var reduced: Bool { UIAccessibility.isReduceMotionEnabled }

    /// `draw` takes each ink's `cgColor`, the look of that moment, so a
    /// change of look or contrast has to draw again.
    override init(frame: CGRect) {
        super.init(frame: frame)
        registerForTraitChanges([UITraitUserInterfaceStyle.self,
                                 UITraitAccessibilityContrast.self]) {
            (layer: CyberFieldLayer, _: UITraitCollection) in layer.setNeedsDisplay()
        }
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

    func typed(old: String, new: String) {
        decodes = CyberField.decodes(old: old, new: new, held: decodes, now: CyberClock.now,
                                     reduced: reduced)
        wake()
    }

    func scatter(from host: CyberFieldView, at start: Double) {
        guard !reduced else { return }
        let text = host.textView.text ?? ""
        scatterRects = (0..<text.count).compactMap { host.rect(ofCharacter: $0, in: text) }
        scatterStart = start
        decodes = []
        wake()
    }

    /// Start or stop the frame clock and draw once.
    func wake() {
        let now = CyberClock.now
        decodes.removeAll { $0.end <= now }
        if let s = scatterStart, now - s >= CyberField.scatterTime {
            scatterStart = nil
            scatterRects = []
            host?.refreshPlaceholder()
        }
        let caret = host?.textView.isFirstResponder ?? false
        let wanted = window != nil && (caret && !reduced || !decodes.isEmpty || scatterStart != nil)
        if wanted, link == nil {
            let l = CADisplayLink(target: self, selector: #selector(tick))
            l.preferredFrameRateRange = CAFrameRateRange(minimum: 15, maximum: 60, preferred: 60)
            l.add(to: .main, forMode: .common)
            link = l
        } else if !wanted, let l = link {
            l.invalidate()
            link = nil
        }
        setNeedsDisplay()
    }

    @objc private func tick() { wake() }

    override func didMoveToWindow() {
        super.didMoveToWindow()
        if window == nil { link?.invalidate(); link = nil } else { wake() }
    }

    override func draw(_ rect: CGRect) {
        guard let ctx = UIGraphicsGetCurrentContext(), let host else { return }
        let now = CyberClock.now
        let text = host.textView.text ?? ""
        // The sent words scrambling away.
        if let s = scatterStart {
            let elapsed = now - s
            for (i, r) in scatterRects.enumerated() {
                let a = CyberField.scatterAlpha(index: i, elapsed: elapsed)
                guard a > 0 else { continue }
                ctx.setFillColor(fill.cgColor)
                ctx.fill(r)
                CyberInk.draw(CyberField.scatterGlyph(index: i, elapsed: elapsed),
                              in: r.insetBy(dx: r.width * 0.12, dy: r.height * 0.15),
                              color: CyberInk.rain, alpha: CGFloat(a), context: ctx)
            }
            return
        }
        // Letters still decrypting: hidden behind the well, a glyph on top.
        for d in decodes where d.end > now {
            guard let r = host.rect(ofCharacter: d.index, in: text) else { continue }
            ctx.setFillColor(fill.cgColor)
            ctx.fill(r)
            CyberInk.draw(CyberField.decodeGlyph(d, now: now),
                          in: r.insetBy(dx: r.width * 0.12, dy: r.height * 0.15),
                          color: CyberInk.rain, alpha: CGFloat(CyberField.decodeAlpha(d, now: now)),
                          context: ctx)
        }
        if let c = host.caretBox() { drawCaret(c, now, ctx) }
    }

    /// The hosted terminal's cursor: breathing glow, the green block, three
    /// glyphs falling inside it and the scanline (`CyberCursor.drawCursor`).
    private func drawCaret(_ c: CGRect, _ t: Double, _ ctx: CGContext) {
        let glow = CyberField.glow(at: t, busy: busy, reduced: reduced)
        let step = max(1.5, c.height * 0.10)
        ctx.saveGState()
        for i in 1...4 {
            let falloff = 1 - Double(i - 1) / 4
            ctx.setStrokeColor(CyberInk.cursor.withAlphaComponent(
                CGFloat(glow * CyberField.glowCore * falloff * falloff)).cgColor)
            ctx.setLineWidth(step)
            ctx.stroke(c.insetBy(dx: -step * (CGFloat(i) - 0.5), dy: -step * (CGFloat(i) - 0.5)))
        }
        ctx.setFillColor(CyberInk.cursor.cgColor)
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
            let seed = CyberField.hash(step0 &- k, 5, 1)
            CyberInk.draw(CyberField.mask(seed: seed),
                          in: CGRect(x: c.midX - g * 0.3, y: y, width: g * 0.6, height: g),
                          color: fill, alpha: CGFloat(CyberField.cursorShade + 0.25), context: ctx)
        }
        if let s = CyberField.scan(at: t) {
            ctx.setFillColor(CyberInk.rain.withAlphaComponent(0.8).cgColor)
            ctx.fill(CGRect(x: c.minX, y: c.minY + c.height * CGFloat(s) - 1, width: c.width, height: 2))
        }
        ctx.restoreGState()
    }
}

/// The send: the terminal's Enter episode over the whole dock — glyph rain
/// down the columns, a white head and a fading tail. Draws nothing at rest
/// or under Reduce Motion, and takes no touch.
struct CyberDockRain: View {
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
                   color: Color(rc.isHead ? CyberInk.head : CyberInk.rain), opacity: rc.brightness)
            if !rc.isHead {
                stroke(rc.glyph, in: box, ctx: &ctx, color: Color(CyberInk.trail),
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

/// The bright bar that runs along the field's top and bottom edges on send.
struct CyberEdgeSweep: View {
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
        let ink = Color(CyberInk.rain)
        let gradient = Gradient(colors: [ink.opacity(0), ink.opacity(0.95 * fade)])
        for y in [CGFloat(0), size.height] {
            let r = CGRect(x: bar.x0, y: y - 1.5, width: bar.x1 - bar.x0, height: 3)
            ctx.fill(Path(r), with: .linearGradient(gradient,
                                                    startPoint: CGPoint(x: r.minX, y: y),
                                                    endPoint: CGPoint(x: r.maxX, y: y)))
        }
    }
}
