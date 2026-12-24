import SwiftUI

/// A long document (a plan, a scout report, a check, a referenced file, a Work
/// report) drawn as the chat draws a message, so a selection runs across it
/// (`plans/2026-12-21-doc-readers-select-across.md`). One renderer for both:
/// `ChatProseView` with no message range.
enum DocumentProse {
    /// Which reader a copy came from; the raw values are
    /// `panel_analytics.DOCUMENT_READERS`, in its order.
    enum Reader: String, CaseIterable {
        case plan
        case cardReport = "card_report"
        case reportsPane = "reports_pane"
        case cardCheck = "card_check"
        case checksWindow = "checks_window"
        case cardReference = "card_reference"
        case cardWork = "card_work"
    }

    /// What a copy is counted as, or nil where nothing but space was taken.
    /// Never a word of the text: the reader and a number of lines.
    static func copiedProps(reader: Reader, selected: String) -> [String: Any]? {
        let paragraphs = selected.components(separatedBy: .newlines)
            .filter { !$0.trimmingCharacters(in: .whitespaces).isEmpty }.count
        guard paragraphs > 0 else { return nil }
        return ["reader": reader.rawValue, "paragraphs": min(paragraphs, 500)]
    }

    /// Where a count goes (a test seam).
    @MainActor static var track: (String, [String: Any]) -> Void = { PanelAnalytics.track($0, $1) }
}

/// Equatable on what is drawn, with `.equatable()` at every call site, so a
/// snapshot-cadence redraw of the window around it rebuilds nothing.
struct DocumentProseView: View, Equatable {
    let source: String
    var base: CGFloat = 11
    let reader: DocumentProse.Reader

    static func == (a: DocumentProseView, b: DocumentProseView) -> Bool {
        a.source == b.source && a.base == b.base && a.reader == b.reader
    }

    var body: some View {
        ChatProseView(source: source, base: base, onCopied: { selected in
            guard let props = DocumentProse.copiedProps(reader: reader, selected: selected)
            else { return }
            DocumentProse.track("document_text_copied", props)
        })
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
