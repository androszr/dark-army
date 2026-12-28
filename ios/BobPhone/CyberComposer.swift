import SwiftUI
import UIKit

/// The message field's text (`MessageField`): a real `UITextView`, so the
/// keyboard, dictation, selection and VoiceOver behave as they always do.
final class CyberTextView: UITextView {
    /// The field's scrolling rule (`FieldLines`): given where the text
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

    /// VoiceOver's escape puts the keyboard away from the field.
    override func accessibilityPerformEscape() -> Bool {
        guard lineRule != nil, isFirstResponder else { return false }
        resignFirstResponder()
        return true
    }
}

/// The field: text and placeholder in one view, the words over its whole
/// width, whole lines (`FieldLines`), and a line limit that may change while
/// it is on screen.
struct CyberTextField: UIViewRepresentable {
    @Binding var text: String
    var placeholder: String
    @Binding var focused: Bool
    /// Scaled with Dynamic Type (`scaledSystem`), and the text view follows a
    /// size change live (`adjustsFontForContentSizeCategory`).
    var font: UIFont = CyberTextField.scaledSystem(17)
    var textColor: UIColor = .label
    var placeholderColor: UIColor = .secondaryLabel
    var maxLines: Int = 6
    var accessibilityLabel: String = "Message"
    /// The field stands `maxLines` high however few words it holds.
    var fillHeight: Bool = false

    /// The system face at `size` for the default text size, scaled through
    /// `UIFontMetrics` with no ceiling. A font built here is one UIKit can
    /// rescale itself, which is what `adjustsFontForContentSizeCategory` needs.
    static func scaledSystem(_ size: CGFloat) -> UIFont {
        UIFontMetrics(forTextStyle: .body).scaledFont(for: UIFont.systemFont(ofSize: size))
    }

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> CyberFieldView {
        let view = CyberFieldView()
        view.textView.delegate = context.coordinator
        context.coordinator.view = view
        // Follow a Dynamic Type change live; `apply` sets the font only
        // when the caller hands in a different one, so UIKit's own
        // rescale is never undone on the next update.
        view.textView.adjustsFontForContentSizeCategory = true
        view.placeholder.adjustsFontForContentSizeCategory = true
        apply(to: view, coordinator: context.coordinator)
        view.textView.text = text
        view.textView.selectedRange = NSRange(location: (text as NSString).length, length: 0)
        return view
    }

    func updateUIView(_ view: CyberFieldView, context: Context) {
        let coordinator = context.coordinator
        coordinator.parent = self
        apply(to: view, coordinator: coordinator)
        if view.textView.text != text {
            view.textView.text = text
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
        tv.tintColor = Look.accent.uiColor
        tv.accessibilityLabel = accessibilityLabel
        view.placeholder.text = placeholder
        view.placeholder.textColor = placeholderColor
        if view.maxLines != maxLines || view.fill != fillHeight {
            view.maxLines = maxLines
            view.fill = fillHeight
            view.setNeedsLayout()
            view.invalidateIntrinsicContentSize()
        }
    }

    final class Coordinator: NSObject, UITextViewDelegate {
        var parent: CyberTextField
        weak var view: CyberFieldView?
        /// The font last handed in, so a re-render does not overwrite the
        /// size UIKit rescaled the text view to.
        var appliedFont: UIFont?

        init(_ parent: CyberTextField) { self.parent = parent }

        func textViewDidChange(_ textView: UITextView) {
            parent.text = textView.text ?? ""
            view?.refreshPlaceholder()
            view?.invalidateIntrinsicContentSize()
            view?.followCaret()
        }

        func textViewDidBeginEditing(_ textView: UITextView) {
            if !parent.focused { parent.focused = true }
            view?.refreshPlaceholder()
        }

        func textViewDidEndEditing(_ textView: UITextView) {
            if parent.focused { parent.focused = false }
            view?.refreshPlaceholder()
        }

        func textViewDidChangeSelection(_ textView: UITextView) {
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

/// The container: the text view and its placeholder.
final class CyberFieldView: UIView, NSLayoutManagerDelegate {
    var fill = false
    let textView = CyberTextView()
    let placeholder = UILabel()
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
        placeholder.numberOfLines = 0
        placeholder.isAccessibilityElement = false
        textView.showsVerticalScrollIndicator = false
        textView.layoutManager.delegate = self
        textView.lineRule = { [weak self] offset in self?.ruled(offset) ?? offset }
        addSubview(textView)
        addSubview(placeholder)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

    /// The line pitch: 22 pt at the default size.
    static var plainPitch: CGFloat { UIFontMetrics(forTextStyle: .body).scaledValue(for: 22) }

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
        textView.settling = false
        textView.contentOffset = CGPoint(x: 0, y: textView.contentOffset.y)
    }

    /// The finger let go: the nearest whole line.
    func settleLines() {
        let lines = liveLines()
        let got = FieldLines.settled(lines: lines, limit: maxLines,
                                     offset: Double(textView.contentOffset.y))
        // No glide, no end of one to hear about.
        guard abs(got.offset - Double(textView.contentOffset.y)) > 0.5 else { return }
        textView.settling = true
        textView.setContentOffset(CGPoint(x: 0, y: got.offset), animated: true)
    }

    func fittingHeight(width: CGFloat) -> CGFloat {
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

    override func layoutSubviews() {
        super.layoutSubviews()
        textView.frame = CGRect(x: 0, y: 0, width: max(10, bounds.width), height: bounds.height)
        refreshPlaceholder()
        followCaret()
    }

    func refreshPlaceholder() {
        placeholder.isHidden = !(textView.text ?? "").isEmpty
        placeholder.frame = bounds
    }
}
