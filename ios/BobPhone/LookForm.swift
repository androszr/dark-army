import SwiftUI

// The new look's form parts: a labelled text box, a "Name, value" row that
// opens a menu, and the priority slider.

struct LookField: View {
    private let label: String
    private let text: Binding<String>
    private let hint: String
    private let many: Bool
    /// The dictation id: a microphone in the label row, where given.
    private let mic: String?
    /// A field that grows only so far and then scrolls inside itself: so many
    /// lines at once, so many at most. Nil grows with its words.
    private let lines: ClosedRange<Int>?
    @ObservedObject private var dictation = DictationEngine.shared

    init(_ label: String, text: Binding<String>, hint: String = "", many: Bool = false,
         mic: String? = nil, lines: ClosedRange<Int>? = nil) {
        self.label = label
        self.text = text
        self.hint = hint
        self.many = many
        self.mic = mic
        self.lines = lines
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Text(label)
                    .lookFont(.detail, .semibold)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityHidden(true)
                if let mic {
                    Spacer(minLength: 0)
                    MicButton(id: mic, text: text)
                }
            }
            TextField("", text: text, axis: .vertical)
                .modifier(LookFieldLines(lines: lines))
                .lookFont(.body)
                .foregroundStyle(Look.text)
                .hidesKeyboard()
                .padding(12)
                .frame(maxWidth: .infinity, minHeight: many ? 140 : Look.Size.target,
                       alignment: .topLeading)
                .background(shape.fill(Look.card))
                .lookContrastEdge(shape)
                .accessibilityLabel(label)
                .accessibilityHint(hint)
            if let mic, dictation.noteField == mic, !dictation.note.isEmpty {
                Text(dictation.note)
                    .lookFont(.detail)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

/// A range of lines on the text field alone, so it never reaches the label.
private struct LookFieldLines: ViewModifier {
    let lines: ClosedRange<Int>?

    func body(content: Content) -> some View {
        if let lines {
            content.lineLimit(lines)
        } else {
            content
        }
    }
}

struct LookChoiceRow<Choices: View>: View {
    private let label: String
    private let value: String
    private let choices: Choices
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    init(_ label: String, value: String, @ViewBuilder choices: () -> Choices) {
        self.label = label
        self.value = value
        self.choices = choices()
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
        Menu {
            choices
        } label: {
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 8) {
                Text(label)
                    .lookFont(.body)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Text(value)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                Image(systemName: "chevron.up.chevron.down")
                    .accessibilityHidden(true)
                    .lookFont(.fine)
                    .foregroundStyle(Look.subtle)
            }
            .padding(12)
            .frame(minHeight: Look.Size.row)
            .background(shape.fill(Look.card))
            .lookContrastEdge(shape)
            .contentShape(shape)
        }
        .accessibilityLabel(label)
        .accessibilityValue(value)
    }
}

/// The priority slider. It moves in fives, shows the number, never rewrites a
/// number nobody moved, and "No opinion" is its own button.
struct LookHowSoon: View {
    private let priority: Binding<String>

    init(priority: Binding<String>) { self.priority = priority }

    private var position: Binding<Double> {
        Binding(get: { Double(HowSoonRule.value(priority.wrappedValue) ?? 50) },
                set: { priority.wrappedValue = HowSoonRule.text(at: $0,
                                                              current: priority.wrappedValue) })
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("How soon: \(HowSoonRule.shown(priority.wrappedValue))")
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            Slider(value: position, in: 0...100, step: Double(HowSoonRule.step))
                .tint(Look.accent.color(.dark, moreContrast: false))
                .frame(minHeight: Look.Size.target)
                .accessibilityLabel("How soon")
                .accessibilityValue(HowSoonRule.shown(priority.wrappedValue))
            DecryptButton(HowSoonRule.none) { priority.wrappedValue = "" }
                .buttonStyle(.look(.plain, .small))
                .accessibilityAddTraits(priority.wrappedValue.isEmpty ? .isSelected : [])
            if let problem = PriorityInput.problem(priority.wrappedValue) {
                Text(problem)
                    .lookFont(.fine)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel("Priority problem: " + problem)
            }
        }
    }
}
