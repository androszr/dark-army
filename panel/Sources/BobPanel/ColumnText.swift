import SwiftUI
import AppKit

/// **One line or paragraph of the Chief column's words**: drawn verbatim (no
/// markdown) through the chat's own text view, so it can be selected and its
/// web addresses open (`plans/2026-12-22-queue-shares-one-scroll.md`, steps 7
/// to 9). It is as wide as its words and as tall as they wrap.
struct ColumnText: View {
    /// The letters: monospaced, or the proportional face sentences use.
    enum Face { case mono, prose }

    let text: String
    let size: CGFloat
    var weight: NSFont.Weight = .regular
    let color: Color
    var face: Face = .mono
    /// Nil wraps in full.
    var lineLimit: Int? = nil
    /// The link's colour where the accent would not read (an accent fill).
    var linkColor: Color? = nil
    /// A plain press on the words, for words that sit on a control
    /// (`ChatProseTextView.isPlainPress`).
    var onPress: (() -> Void)? = nil
    /// True while a press waits to fire, for the control's pressed look.
    var onPressing: ((Bool) -> Void)? = nil
    /// The press only changes what is shown (`ColumnPress.settle`).
    var pressIsLocal = false
    /// The question (or row) the press is about.
    var pressSubject = ""

    var body: some View {
        ChatProseRun(key: "\(size)|\(weight.rawValue)|\(face)|\(color)|\(lineLimit ?? 0)|" + text,
                     text: attributed, codes: [], messageId: 0, selection: nil,
                     lineLimit: lineLimit, hugs: true,
                     linkColor: linkColor.map { NSColor($0) },
                     onPlainPress: onPress, onPressing: onPressing,
                     pressIsLocal: pressIsLocal,
                     pressSubject: pressSubject)
    }

    private var attributed: NSAttributedString {
        let style = NSMutableParagraphStyle()
        style.lineBreakMode = .byWordWrapping
        let font = face == .mono
            ? NSFont.monospacedSystemFont(ofSize: size, weight: weight)
            : NSFont.systemFont(ofSize: size, weight: weight)
        let out = NSMutableAttributedString(string: text, attributes: [
            .font: font,
            .foregroundColor: NSColor(color),
            .paragraphStyle: style,
        ])
        for link in WebAddresses.find(in: text) {
            out.addAttributes([.link: link.url,
                               .foregroundColor: NSColor(linkColor ?? Theme.accent)],
                              range: link.range)
        }
        return out
    }
}
