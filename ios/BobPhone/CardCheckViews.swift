import SwiftUI

/// A check's steps as rows to tick. The ticks stay on the screen and send
/// nothing.
struct CardCheckSteps: View {
    private let steps: [CardCheckRule.Step]
    @Binding private var ticked: Set<Int>

    init(steps: [CardCheckRule.Step], ticked: Binding<Set<Int>>) {
        self.steps = steps
        self._ticked = ticked
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(steps) { step in
                let on = ticked.contains(step.id)
                DecryptButton {
                    if on { ticked.remove(step.id) } else { ticked.insert(step.id) }
                } label: {
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Image(systemName: on ? "checkmark.circle.fill" : "circle")
                            .accessibilityHidden(true)
                            .foregroundStyle(on ? Look.accent : Look.subtle)
                        Text(Markdown.inline(step.text))
                            .foregroundStyle(Look.text)
                            .multilineTextAlignment(.leading)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .lookFont(.body)
                    .padding(.vertical, 8)
                    .frame(minHeight: Look.Size.target)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(on ? .isSelected : [])
                .accessibilityHint("Ticks this step on this screen only")
            }
        }
    }
}

/// The goal card's readiness checks, all the Mac's words: its line, then each
/// check, its state said in words, its detail and its fix.
struct CardReadinessList: View {
    let readiness: ProjectReadiness

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(readiness.line)
                .lookFont(.detail, .semibold)
                .foregroundStyle(readiness.warn ? Look.warning : Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            ForEach(readiness.items) { item in
                VStack(alignment: .leading, spacing: 2) {
                    Text("\(item.passes ? "\u{2713}" : "\u{2717}") \(item.label) \u{00B7} \(item.stateWord)")
                        .lookFont(.detail)
                        .foregroundStyle(Look.text)
                    if !item.detail.isEmpty {
                        Text(item.detail).lookFont(.fine).foregroundStyle(Look.muted)
                    }
                    if !item.passes, !item.fix.isEmpty {
                        Text(item.fix).lookFont(.fine).foregroundStyle(Look.muted)
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityElement(children: .combine)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
