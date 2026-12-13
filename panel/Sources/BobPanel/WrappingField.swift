import SwiftUI

/// A text box that wraps its words and grows downwards, for any field that
/// holds a sentence or more.
///
/// On the Mac a `TextField(axis: .vertical)` in the `.roundedBorder` style
/// is drawn by a bezeled single-line field: it ignores the vertical axis
/// and the line limit, stays one line tall and scrolls sideways, so the
/// end of a sentence is cut off. The plain style honours the axis, so
/// `.wrappingBox(lines:)` draws the plain field and puts the border on it.
struct WrappingField: View {
    let prompt: String
    @Binding var text: String
    var lines: ClosedRange<Int>

    init(_ prompt: String, text: Binding<String>, lines: ClosedRange<Int> = 1...6) {
        self.prompt = prompt
        _text = text
        self.lines = lines
    }

    var body: some View {
        TextField(prompt, text: $text, axis: .vertical)
            .wrappingBox(lines: lines)
    }
}

extension View {
    /// The box around a `TextField(axis: .vertical)` that lets it wrap:
    /// the plain style, a line limit, and a drawn rounded border.
    func wrappingBox(lines: ClosedRange<Int>) -> some View {
        self
            .textFieldStyle(.plain)
            .lineLimit(lines)
            .padding(.horizontal, 7)
            .padding(.vertical, 5)
            .background(RoundedRectangle(cornerRadius: 5).fill(Theme.surface))
            .overlay(RoundedRectangle(cornerRadius: 5)
                .strokeBorder(Theme.control, lineWidth: 1))
    }
}
