import SwiftUI

/// A check's steps as rows to tick. The ticks stay on the screen and send
/// nothing.
struct CardCheckSteps: View {
    let steps: [CardCheckRule.Step]
    @Binding var ticked: Set<Int>

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
        VStack(alignment: .leading, spacing: 6) {
            ForEach(steps) { step in
                let on = ticked.contains(step.id)
                DecryptButton {
                    if on { ticked.remove(step.id) } else { ticked.insert(step.id) }
                } label: {
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Image(systemName: on ? "checkmark.square.fill" : "square")
                            .foregroundStyle(on ? Look.accent : Look.muted)
                            .accessibilityHidden(true)
                        Text(Markdown.inline(step.text))
                            .foregroundStyle(Look.text)
                            .multilineTextAlignment(.leading)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .lookFont(.body)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 8)
                    .background(shape.fill(Look.raised))
                    .contentShape(shape)
                }
                .buttonStyle(LookBareStyle(shape: shape))
                .accessibilityAddTraits(on ? .isSelected : [])
                .accessibilityHint("Ticks this step on this screen only")
            }
        }
    }
}

/// One check by hand: its steps, a note, Failed… and Passed. Failed… first
/// asks what went wrong. The card's window and the checks window draw it.
struct CardCheckBlock: View {
    private let title: String
    private let detail: String
    private let steps: [CardCheckRule.Step]
    @Binding private var ticked: Set<Int>
    @Binding private var note: String
    private let open: (() -> Void)?
    private let openTitle: String
    /// Whether ⌘⏎ is Passed, for a window with one check on show.
    private let passedKey: Bool
    private let failed: (String) -> Void
    private let passed: () -> Void
    @State private var failing: Bool
    @FocusState private var typing: Bool
    @Environment(\.isEnabled) private var isEnabled

    init(title: String, detail: String, steps: [CardCheckRule.Step],
         ticked: Binding<Set<Int>>, note: Binding<String>,
         open: (() -> Void)? = nil, openTitle: String = "Open in Checks",
         passedKey: Bool = false,
         failed: @escaping (String) -> Void, passed: @escaping () -> Void) {
        self.init(title: title, detail: detail, steps: steps, ticked: ticked, note: note,
                  open: open, openTitle: openTitle, passedKey: passedKey, failing: false,
                  failed: failed, passed: passed)
    }

    /// `failing` opens it on its question, for a picture.
    init(title: String, detail: String, steps: [CardCheckRule.Step],
         ticked: Binding<Set<Int>>, note: Binding<String>, open: (() -> Void)?,
         openTitle: String = "Open in Checks", passedKey: Bool = false, failing: Bool, failed: @escaping (String) -> Void, passed: @escaping () -> Void) {
        self.title = title
        self.detail = detail
        self.steps = steps
        _ticked = ticked
        _note = note
        self.open = open
        self.openTitle = openTitle
        self.passedKey = passedKey
        self.failed = failed
        self.passed = passed
        _failing = State(initialValue: failing)
    }

    /// Whether Failed may be sent with these words.
    static func mayFail(_ note: String) -> Bool {
        !note.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// It goes while Failed asks its question, and a held key answers once.
    private var chord: some View {
        LookChord(character: "\r") { _ in
            if isEnabled, NSApp.currentEvent?.isARepeat != true { passed() }
            return true
        }
    }

    private var prompt: String { failing ? "What went wrong?" : "What did you see? (optional)" }

    var body: some View {
        LookCard(needsYou: true) {
            VStack(alignment: .leading, spacing: 10) {
                HStack(alignment: .top, spacing: 10) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(title)
                            .lookFont(.strong)
                            .foregroundStyle(Look.text)
                            .accessibilityAddTraits(.isHeader)
                        if !detail.isEmpty {
                            Text(detail).lookFont(.detail).foregroundStyle(Look.muted)
                        }
                    }
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    if let open {
                        LookVerbButton(verb: LookVerb(id: "checks", title: openTitle,
                                                      role: .quiet, action: open))
                    }
                }
                CardCheckSteps(steps: steps, ticked: $ticked)
                TextField("", text: $note, prompt: Text(prompt).foregroundStyle(Look.muted),
                          axis: .vertical)
                    .lineLimit(1...4)
                    .focused($typing)
                    .modifier(CardBox(on: typing))
                    .accessibilityLabel(prompt)
                HStack(spacing: 8) {
                    if failing {
                        LookVerbButton(verb: LookVerb(id: "failed", title: "Failed",
                                                      symbol: "xmark", role: .destructive) {
                            failed(note)
                            failing = false
                        })
                        .disabled(!Self.mayFail(note))
                        LookVerbButton(verb: LookVerb(id: "back", title: "Cancel",
                                                      role: .quiet) { failing = false })
                    } else {
                        LookVerbButton(verb: LookVerb(id: "failing", title: "Failed\u{2026}",
                                                      symbol: "xmark", role: .outlined) {
                            failing = true
                            typing = true
                        })
                    }
                    Spacer(minLength: 8)
                    if !failing {
                        LookVerbButton(verb: LookVerb(id: "passed", title: "Passed",
                                                      symbol: "checkmark", role: .main,
                                                      key: passedKey ? "⌘⏎" : nil,
                                                      action: passed))
                            .background { if passedKey { chord } }
                    }
                }
            }
        }
    }
}
