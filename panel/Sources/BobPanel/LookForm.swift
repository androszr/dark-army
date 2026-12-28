import SwiftUI

// The new look's form parts: a labelled text box and a labelled choice.
// Used first by the card's Edit page.

/// A text box under its own small label. The words beside the box are its
/// name and its help for a screen reader too.
struct LookField: View {
    private let label: String
    @Binding private var text: String
    private let hint: String
    private let many: Bool
    private let secure: Bool
    private let mono: Bool
    private let problem: String
    /// Draws the hold-to-dictate button beside the label.
    private let dictates: Bool
    /// A box of this height that scrolls and takes Return as a new line, for
    /// words of several paragraphs.
    private let tall: CGFloat?
    /// The keyboard starts here.
    private let starts: Bool
    @FocusState private var focused: Bool

    init(_ label: String, text: Binding<String>, hint: String = "", many: Bool = false,
         secure: Bool = false, mono: Bool = false, problem: String = "",
         dictates: Bool = false, tall: CGFloat? = nil, starts: Bool = false) {
        self.label = label
        _text = text
        self.hint = hint
        self.many = many
        self.secure = secure
        self.mono = mono
        self.problem = problem
        self.dictates = dictates
        self.tall = tall
        self.starts = starts
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.field, style: .continuous)
        VStack(alignment: .leading, spacing: 5) {
            HStack(spacing: 8) {
                LookFormLabel(label)
                if dictates {
                    Spacer(minLength: 0)
                    DictateButton(focus: { focused = true })
                }
            }
            field
                .textFieldStyle(.plain)
                .font(mono ? .system(size: Look.TypeSize.body, design: .monospaced)
                           : LookType.body.font())
                .foregroundStyle(Look.text)
                .focused($focused)
                .padding(.horizontal, 10)
                .padding(.vertical, 6)
                .frame(maxWidth: .infinity, minHeight: Look.Size.control, alignment: .leading)
                .background(shape.fill(Look.well))
                .overlay(shape.strokeBorder(problem.isEmpty ? Look.line : Look.warning,
                                            lineWidth: 1))
                .lookContrastEdge(shape)
                .lookFocusRing(shape, on: focused)
                .accessibilityLabel(label)
                .accessibilityHint(hint)
            if !problem.isEmpty {
                Text(problem)
                    .lookFont(.detail)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(label + ": " + problem)
            } else if !hint.isEmpty {
                Text(hint)
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityHidden(true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .onAppear {
            // After the window has taken the keys.
            if starts { DispatchQueue.main.async { focused = true } }
        }
    }

    @ViewBuilder
    private var field: some View {
        if secure {
            SecureField("", text: $text)
        } else if let tall {
            // The editor insets its own words by five points.
            TextEditor(text: $text)
                .scrollContentBackground(.hidden)
                .padding(.horizontal, -5)
                .frame(height: tall)
        } else if many {
            TextField("", text: $text, axis: .vertical).lineLimit(2...40)
        } else {
            TextField("", text: $text)
        }
    }
}

/// The small words over a box or a choice.
extension View {
    /// Words VoiceOver stops at where this view begins, a heading or not.
    /// They lie behind it: nothing is drawn and nothing moves.
    func spokenHere(_ words: String, heading: Bool = false) -> some View {
        background(alignment: .topLeading) {
            if !words.isEmpty {
                Color.clear
                    .frame(width: 1, height: 1)
                    .accessibilityElement()
                    .accessibilityLabel(words)
                    .accessibilityAddTraits(heading ? .isHeader : .isStaticText)
                    .allowsHitTesting(false)
            }
        }
    }
}

struct LookFormLabel: View {
    private let words: String

    init(_ words: String) { self.words = words }

    var body: some View {
        Text(words)
            .lookFont(.detail, .semibold)
            .foregroundStyle(Look.muted)
    }
}

/// One choice out of a list, on one line: its label, and what is chosen.
struct LookChoiceRow<Choices: View>: View {
    private let label: String
    private let value: String
    private let choices: Choices

    /// `value` is what the row reads; `choices` is the menu under it.
    init(_ label: String, value: String, @ViewBuilder choices: () -> Choices) {
        self.label = label
        self.value = value
        self.choices = choices()
    }

    var body: some View {
        let shape = Capsule(style: .continuous)
        HStack(spacing: 8) {
            LookFormLabel(label)
            Spacer(minLength: 8)
            Menu {
                choices
            } label: {
                HStack(spacing: 5) {
                    Text(value).lineLimit(1)
                    Image(systemName: "chevron.up.chevron.down")
                        .font(.system(size: 9, weight: .semibold))
                        .foregroundStyle(Look.muted)
                        .accessibilityHidden(true)
                }
                .lookFont(.body, .medium)
                .foregroundStyle(Look.text)
                .padding(.horizontal, 11)
                .frame(minHeight: Look.Size.small)
                .background(shape.fill(Look.raised))
                .contentShape(shape)
            }
            .menuStyle(.button)
            .buttonStyle(.plain)
            .menuIndicator(.hidden)
            .clickable()
            .accessibilityLabel(label)
            .accessibilityValue(value)
        }
        .frame(minHeight: Look.Size.row)
    }
}

/// A list to pick one of, with its tick; a value no choice names stands as
/// it is.
struct LookChoiceList: View {
    let label: String
    @Binding var value: String
    let choices: [(id: String, title: String)]

    var body: some View {
        Picker(label, selection: $value) {
            ForEach(choices, id: \.id) { Text($0.title).tag($0.id) }
        }
        .pickerStyle(.inline)
        .labelsHidden()
    }
}

extension LookChoiceRow where Choices == LookChoiceList {
    init(_ label: String, value: Binding<String>, choices: [(id: String, title: String)]) {
        self.init(label, value: choices.first { $0.id == value.wrappedValue }?.title
                  ?? value.wrappedValue) {
            LookChoiceList(label: label, value: value, choices: choices)
        }
    }
}
