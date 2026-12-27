import SwiftUI

/// The text field in the bar: a message, an answer, what went wrong, what is
/// different. Each use has its own binding, so one is never sent as another.
/// Step 7 replaces the inside, not the interface.
struct LookWriteBar: View {
    private let prompt: String
    private let text: Binding<String>
    private let mic: String?
    private let cancel: (() -> Void)?
    private let sendLabel: String
    private let send: () -> Void
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    init(prompt: String, text: Binding<String>, mic: String?,
         cancel: (() -> Void)?, sendLabel: String = "Send",
         send: @escaping () -> Void) {
        self.prompt = prompt
        self.text = text
        self.mic = mic
        self.cancel = cancel
        self.sendLabel = sendLabel
        self.send = send
    }

    private var empty: Bool {
        text.wrappedValue.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let cancel {
                HStack {
                    Text(prompt)
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.leading, 8)
                        .accessibilityAddTraits(.isHeader)
                    DecryptButton("Cancel", action: cancel)
                        .buttonStyle(.look(.plain, .small))
                }
            }
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 8) {
                TextField("", text: text, prompt: Text(prompt).foregroundStyle(Look.muted),
                          axis: .vertical)
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
                    .hidesKeyboard()
                    .padding(.horizontal, 14)
                    .padding(.vertical, 10)
                    .frame(maxWidth: .infinity, minHeight: Look.Size.main, alignment: .leading)
                    .background(RoundedRectangle(cornerRadius: Look.Size.main / 2,
                                                 style: .continuous).fill(Look.raised))
                    .accessibilityLabel(prompt)
                HStack(spacing: 8) {
                    if let mic { MicButton(id: mic, text: text) }
                    DecryptButton(action: send) {
                        Image(systemName: "arrow.up")
                            .accessibilityHidden(true)
                    }
                    .buttonStyle(.look(.main))
                    .disabled(empty)
                    .accessibilityLabel(sendLabel)
                }
            }
        }
    }
}
